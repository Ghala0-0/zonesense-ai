"""Local time-series forecasting for the dashboard's read-only AI Insights view."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from math import hypot, isfinite, sqrt
from statistics import mean

from zonesense.application.control_proposal_service import ControlProposalService
from zonesense.application.monitoring_service import MonitoringService
from zonesense.data.repository import ZoneSenseRepository
from zonesense.domain.models import (
    MEASUREMENT_UNITS,
    MISSED_INTERVALS_FOR_UNAVAILABLE,
    REPORTING_INTERVAL_SECONDS,
    MeasurementType,
    SensorAvailability,
    ZoneStatus,
    utc_now,
)

MIN_SAMPLES = 8
HORIZON_MINUTES = 5
HISTORY_WINDOW = timedelta(minutes=30)
STALE_AFTER = timedelta(seconds=REPORTING_INTERVAL_SECONDS * MISSED_INTERVALS_FOR_UNAVAILABLE)

# Two-sided 95% Student's t critical values for 6, 10, 20, and 60 degrees of freedom.
T_CRITICAL = ((60, 2.00), (20, 2.086), (10, 2.229), (6, 2.447))


def _as_utc(timestamp: datetime) -> datetime:
    # SQLite returns naive timestamps while PostgreSQL preserves the timezone.
    return timestamp.astimezone(UTC) if timestamp.tzinfo else timestamp.replace(tzinfo=UTC)


class ForecastService:
    def __init__(self, repo: ZoneSenseRepository, monitoring: MonitoringService,
                 proposals: ControlProposalService) -> None:
        self._repo = repo
        self._monitoring = monitoring
        self._proposals = proposals

    def forecast(self, zone_id: str, measurement: MeasurementType) -> dict:
        zone = self._repo.get_zone(zone_id)
        if zone is None:
            raise KeyError(zone_id)

        now = utc_now()
        readings = self._repo.list_recent_readings(
            zone_id, measurement, limit=120, since=now - HISTORY_WINDOW, until=now,
        )
        # A burst of repeated timestamps supplies a single observation to the fit.
        samples = {
            _as_utc(reading.timestamp): reading.value
            for reading in readings if isfinite(reading.value)
        }
        ordered = sorted(samples.items())
        result = {
            "zone_id": zone_id,
            "measurement": measurement.value,
            "unit": MEASUREMENT_UNITS[measurement],
            "sample_count": len(ordered),
            "minimum_samples": MIN_SAMPLES,
            "history": [{"time": ts.isoformat(), "value": value} for ts, value in ordered[-20:]],
            "points": [],
        }
        sensor = next((s for s in zone.sensors if s.sensor_type == measurement.value), None)
        if not sensor or sensor.availability_status != SensorAvailability.AVAILABLE.value:
            return {**result, "status": "unavailable"}
        last_reading = ordered[-1][0] if ordered else sensor.last_reading_at
        if last_reading is None or not now - STALE_AFTER < _as_utc(last_reading) <= now:
            return {**result, "status": "unavailable"}
        if len(ordered) < MIN_SAMPLES:
            return {**result, "status": "collecting"}

        times = [(ts - now).total_seconds() / 60 for ts, _ in ordered]
        values = [value for _, value in ordered]
        center_time = mean(times)
        center_value = mean(values)
        spread = sum((time - center_time) ** 2 for time in times)
        slope = sum((time - center_time) * (value - center_value)
                    for time, value in zip(times, values)) / spread
        degrees = len(values) - 2
        residuals = (value - (center_value + slope * (time - center_time))
                     for time, value in zip(times, values))
        error = hypot(*residuals) / sqrt(degrees)
        multiplier = next(t for minimum_df, t in T_CRITICAL if degrees >= minimum_df)
        evaluator = self._monitoring.build_evaluator(zone_id)

        points = []
        for minute in range(1, HORIZON_MINUTES + 1):
            offset = minute - center_time
            prediction = center_value + slope * offset
            margin = multiplier * error * sqrt(1 + 1 / len(values) + offset ** 2 / spread)
            bounds = (prediction - margin, prediction, prediction + margin)
            if not all(isfinite(value) for value in bounds):
                return {**result, "status": "unavailable"}
            lower, expected, upper = (round(value, 2) for value in bounds)
            points.append({
                "minute": minute,
                "time": (now + timedelta(minutes=minute)).isoformat(),
                "lower": lower, "value": expected, "upper": upper,
                "severity": evaluator.evaluate_measurement(measurement, expected).value,
                "band_crosses_threshold": any(
                    evaluator.evaluate_measurement(measurement, bound) != ZoneStatus.NORMAL
                    for bound in (lower, upper)
                ),
            })

        risk = next((point for point in points if point["severity"] == ZoneStatus.CRITICAL), None)
        if risk is None:
            risk = next((point for point in points if point["severity"] == ZoneStatus.WARNING), None)
        action = None
        if risk is not None:
            proposal = self._proposals.determine_proposal(zone_id, measurement, risk["value"], risk["severity"])
            if proposal:
                action = proposal[0]
                recommendation = f"Projected {risk['severity']} reading in {risk['minute']} min. Review live readings and consider the suggested action."
            else:
                recommendation = f"Projected {risk['severity']} sound level in {risk['minute']} min. Investigate the source of the noise."
        elif any(point["band_crosses_threshold"] for point in points):
            recommendation = "The prediction band crosses a threshold. Monitor incoming readings and verify the trend."
        else:
            recommendation = "Forecast and prediction band stay within configured thresholds. Continue monitoring."

        return {
            **result, "status": "ready", "points": points, "prediction_interval": 0.95,
            "recommendation": recommendation, "suggested_action": action,
        }
