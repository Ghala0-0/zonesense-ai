"""Monitoring Service: evaluates thresholds using Strategy pattern and computes FR6 zone status."""

from __future__ import annotations

from datetime import datetime

from zonesense.application.alert_manager import AlertManager
from zonesense.data.repository import ZoneSenseRepository
from zonesense.domain.models import (
    AlertEvent,
    AlertSeverity,
    MeasurementType,
    SensorAvailability,
    ZoneStatus,
)
from zonesense.domain.rules import (
    ThresholdRule,
    ZoneStatusEvaluator,
    build_rule_from_config,
    compute_zone_status,
)


class MonitoringService:
    """Evaluates environmental readings against configured Strategy rules (FR5, FR6, NFR11)."""

    def __init__(self, repo: ZoneSenseRepository, alert_manager: AlertManager) -> None:
        self._repo = repo
        self._alert_manager = alert_manager

    def build_evaluator(self, zone_id: str) -> ZoneStatusEvaluator:
        thresholds = self._repo.get_thresholds_for_zone(zone_id)
        rules: dict[MeasurementType, ThresholdRule] = {}
        for t in thresholds:
            mtype = MeasurementType(t.measurement_type)
            rules[mtype] = build_rule_from_config(
                measurement=mtype,
                warning_low=t.warning_low,
                warning_high=t.warning_high,
                critical_low=t.critical_low,
                critical_high=t.critical_high,
            )
        return ZoneStatusEvaluator(rules)

    def evaluate_value(
        self, zone_id: str, measurement: MeasurementType, value: float
    ) -> ZoneStatus:
        evaluator = self.build_evaluator(zone_id)
        return evaluator.evaluate_measurement(measurement, value)

    def recompute_zone_status(self, zone_id: str) -> ZoneStatus:
        """Recompute and persist exactly one zone status using FR6 priority."""
        sensors = self._repo.list_sensors_for_zone(zone_id)
        states = [
            (
                SensorAvailability(s.availability_status),
                ZoneStatus(s.last_severity) if s.last_severity else None,
            )
            for s in sensors
        ]
        status = compute_zone_status(states)
        self._repo.update_zone_status(zone_id, status)
        return status

    def reevaluate_zone_after_config_change(self, zone_id: str) -> ZoneStatus:
        """Immediately apply saved threshold changes to current sensor readings (NFR11 <= 5s)."""
        evaluator = self.build_evaluator(zone_id)
        sensors = self._repo.list_sensors_for_zone(zone_id)
        for sensor in sensors:
            if (
                sensor.availability_status == SensorAvailability.AVAILABLE.value
                and sensor.last_value is not None
            ):
                mtype = MeasurementType(sensor.sensor_type)
                new_severity = evaluator.evaluate_measurement(mtype, sensor.last_value)
                self._repo.update_sensor_severity(zone_id, mtype, new_severity)
        return self.recompute_zone_status(zone_id)

    def process_evaluated_reading(
        self,
        zone_id: str,
        zone_name: str,
        measurement: MeasurementType,
        value: float,
        severity: ZoneStatus,
        timestamp: datetime,
    ) -> tuple[ZoneStatus, AlertEvent | None]:
        """Recompute zone status and raise/clear alerts based on reading severity."""
        zone_status = self.recompute_zone_status(zone_id)
        alert_event: AlertEvent | None = None

        if severity in (ZoneStatus.WARNING, ZoneStatus.CRITICAL):
            alert_severity = (
                AlertSeverity.CRITICAL
                if severity == ZoneStatus.CRITICAL
                else AlertSeverity.WARNING
            )
            alert_event = self._alert_manager.raise_alert(
                zone_id=zone_id,
                zone_name=zone_name,
                measurement=measurement,
                value=value,
                severity=alert_severity,
                now=timestamp,
            )
        else:
            # FR22: Normal reading ends the abnormal episode
            self._alert_manager.clear_episode(zone_id, measurement)

        return zone_status, alert_event
