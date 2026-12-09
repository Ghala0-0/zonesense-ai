"""Sensor Ingestion Service: validates, stores readings, enforces NFR3/NFR7/NFR8/NFR10."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from math import isfinite

from zonesense.application.audit_logger import AuditLogger
from zonesense.application.monitoring_service import MonitoringService
from zonesense.data.repository import ZoneSenseRepository
from zonesense.domain.models import (
    MISSED_INTERVALS_FOR_UNAVAILABLE,
    REPORTING_INTERVAL_SECONDS,
    AlertEvent,
    MeasurementType,
    SensorAvailability,
    ZoneStatus,
    utc_now,
)

FORBIDDEN_AUDIO_KEYS = frozenset(
    {"audio", "audio_data", "recording", "pcm", "wav", "mp3", "transcript", "voice"}
)


@dataclass(frozen=True)
class IngestionResult:
    reading_id: str
    zone_id: str
    sensor_type: MeasurementType
    value: float
    timestamp: datetime
    measurement_severity: ZoneStatus
    zone_status: ZoneStatus
    alert_event: AlertEvent | None


class SensorIngestionService:
    """
    Validates and persists environmental readings (FR2, FR3, NFR7, NFR10)
    and tracks 3 consecutive missed 60s reporting intervals (NFR3).
    """

    def __init__(
        self,
        repo: ZoneSenseRepository,
        monitoring_service: MonitoringService,
        audit_logger: AuditLogger,
    ) -> None:
        self._repo = repo
        self._monitoring = monitoring_service
        self._audit = audit_logger

    @staticmethod
    def _parse_timestamp(raw_ts: datetime | str | None) -> datetime:
        if raw_ts is None:
            raise ValueError("Missing required attribute 'timestamp' (NFR7).")
        if isinstance(raw_ts, datetime):
            return raw_ts.astimezone(timezone.utc) if raw_ts.tzinfo else raw_ts.replace(tzinfo=timezone.utc)
        if isinstance(raw_ts, str) and raw_ts.strip():
            parsed = datetime.fromisoformat(raw_ts.replace("Z", "+00:00"))
            return parsed.astimezone(timezone.utc) if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
        raise ValueError("Invalid 'timestamp' format (NFR7).")

    def ingest_reading(
        self,
        zone_id: str | None,
        sensor_type: str | None,
        value: float | int | None,
        timestamp: datetime | str | None,
        extra_payload_keys: set[str] | None = None,
    ) -> IngestionResult:
        # NFR10: Privacy by design — reject any payload containing audio recordings
        if extra_payload_keys:
            forbidden = {k.lower() for k in extra_payload_keys} & FORBIDDEN_AUDIO_KEYS
            if forbidden:
                raise ValueError(
                    f"Audio payloads are forbidden by privacy policy (NFR10): {sorted(forbidden)}. "
                    "Only numeric sound_level values in dB are accepted."
                )

        # NFR7: Data Integrity — all 4 attributes must be present and valid
        if not zone_id or not str(zone_id).strip():
            raise ValueError("Missing required attribute 'zone_id' (NFR7).")
        if not sensor_type or not str(sensor_type).strip():
            raise ValueError("Missing required attribute 'sensor_type' (NFR7).")
        if value is None or isinstance(value, bool):
            raise ValueError("Missing required attribute 'value' (NFR7).")

        try:
            numeric_value = float(value)
        except (TypeError, ValueError) as exc:
            raise ValueError("Attribute 'value' must be numeric (NFR7).") from exc
        if not isfinite(numeric_value):
            raise ValueError("Attribute 'value' must be finite (NFR7).")

        try:
            measurement = MeasurementType(str(sensor_type).strip().lower())
        except ValueError as exc:
            raise ValueError(
                f"Unsupported sensor_type '{sensor_type}'. Must be one of: "
                f"{[m.value for m in MeasurementType]}"
            ) from exc

        parsed_ts = self._parse_timestamp(timestamp)
        normalized_zone_id = str(zone_id).strip().upper()
        zone = self._repo.get_zone(normalized_zone_id)
        if zone is None:
            raise KeyError(f"Monitoring zone '{normalized_zone_id}' not found.")

        # FR5: Evaluate threshold immediately on arrival
        severity = self._monitoring.evaluate_value(
            normalized_zone_id, measurement, numeric_value
        )

        # FR3 & NFR7: Store 100% of readings with all 4 attributes and restore availability
        reading = self._repo.store_sensor_reading(
            zone_id=normalized_zone_id,
            sensor_type=measurement,
            value=numeric_value,
            timestamp=parsed_ts,
            severity=severity,
        )

        # FR6, FR7, FR22: Recompute zone status and handle alerts
        zone_status, alert_event = self._monitoring.process_evaluated_reading(
            zone_id=normalized_zone_id,
            zone_name=zone.name,
            measurement=measurement,
            value=numeric_value,
            severity=severity,
            timestamp=parsed_ts,
        )

        return IngestionResult(
            reading_id=reading.reading_id,
            zone_id=normalized_zone_id,
            sensor_type=measurement,
            value=numeric_value,
            timestamp=parsed_ts,
            measurement_severity=severity,
            zone_status=zone_status,
            alert_event=alert_event,
        )

    def check_sensor_availability(self, now: datetime | None = None) -> list[str]:
        """
        NFR3: If a configured sensor fails to provide data for 3 consecutive 60-second
        reporting intervals (>= 180 seconds), mark that sensor unavailable, clear stale
        value, and recompute zone status using FR6 without affecting other sensors (NFR8).
        """
        current = now or utc_now()
        threshold_seconds = REPORTING_INTERVAL_SECONDS * MISSED_INTERVALS_FOR_UNAVAILABLE
        marked_unavailable: list[str] = []
        affected_zones: set[str] = set()

        for sensor in self._repo.list_all_sensors():
            if sensor.availability_status != SensorAvailability.AVAILABLE.value:
                continue
            if sensor.last_reading_at is None:
                continue
            last_ts = (
                sensor.last_reading_at
                if sensor.last_reading_at.tzinfo
                else sensor.last_reading_at.replace(tzinfo=timezone.utc)
            )
            elapsed = (current - last_ts).total_seconds()
            if elapsed >= threshold_seconds:
                missed = int(elapsed // REPORTING_INTERVAL_SECONDS)
                self._repo.mark_sensor_unavailable(
                    zone_id=sensor.zone_id,
                    sensor_type=MeasurementType(sensor.sensor_type),
                    missed_intervals=missed,
                )
                marked_unavailable.append(sensor.sensor_id)
                affected_zones.add(sensor.zone_id)
                self._audit.log(
                    event_type="SENSOR_UNAVAILABLE",
                    user_id="SYSTEM",
                    zone_id=sensor.zone_id,
                    action_or_decision=(
                        f"Sensor {sensor.sensor_id} missed {missed} reporting intervals"
                    ),
                    result="marked_unavailable",
                )

        for zid in affected_zones:
            self._monitoring.recompute_zone_status(zid)

        return marked_unavailable

    def force_sensor_unavailable(
        self, zone_id: str, sensor_type: MeasurementType, missed_intervals: int = 3
    ) -> ZoneStatus:
        """Simulator helper to demonstrate NFR3 (3 missed intervals -> sensor unavailable)."""
        zone_id = zone_id.strip().upper()
        self._repo.mark_sensor_unavailable(zone_id, sensor_type, missed_intervals)
        self._audit.log(
            event_type="SENSOR_UNAVAILABLE",
            user_id="SIMULATOR",
            zone_id=zone_id,
            action_or_decision=(
                f"Simulated {missed_intervals} missed intervals on {zone_id}-{sensor_type.value}"
            ),
            result="marked_unavailable",
        )
        return self._monitoring.recompute_zone_status(zone_id)
