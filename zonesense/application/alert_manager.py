"""Observer Pattern: AlertManager subject & AlertObserver interface (Lab 5 Pattern 2, FR7, FR8, FR22, NFR2, NFR8)."""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from datetime import datetime

from zonesense.data.repository import ZoneSenseRepository
from zonesense.domain.models import (
    DEFAULT_REPEAT_INTERVAL_MINUTES,
    AlertEvent,
    AlertSeverity,
    MeasurementType,
    NotificationDisposition,
    utc_now,
)

logger = logging.getLogger(__name__)


class AlertObserver(ABC):
    """Observer interface for internal subscribers reacting to newly displayed alerts."""

    @abstractmethod
    def update(self, event: AlertEvent) -> None:
        """Handle a displayed AlertEvent. Exceptions are isolated by AlertManager (NFR8)."""


class AlertManager:
    """
    Observer Subject managing environmental alerts and FR22 repeat-notification suppression.

    FR22 rules implemented exactly:
    - Repeat interval per (zone, measurement) configurable from 1..60 minutes (default 10).
    - Continuing abnormal condition of UNCHANGED severity inside the interval:
      * suppresses repeat notification
      * stores the violation in alert history as SuppressedRepeat
    - Severity change (e.g. warning -> critical or critical -> warning):
      * bypasses suppression and immediately displays a new alert
    - Normal reading ends the abnormal episode:
      * next violation is treated as a first violation
    """

    def __init__(self, repo: ZoneSenseRepository) -> None:
        self._repo = repo
        self._observers: list[AlertObserver] = []
        # Key: (zone_id, measurement) -> (last_shown_timestamp, last_severity, last_alert_id)
        self._active_episodes: dict[
            tuple[str, MeasurementType], tuple[datetime, AlertSeverity, str]
        ] = {}

    def subscribe(self, observer: AlertObserver) -> None:
        if observer not in self._observers:
            self._observers.append(observer)

    def unsubscribe(self, observer: AlertObserver) -> None:
        if observer in self._observers:
            self._observers.remove(observer)

    def clear_episode(self, zone_id: str, measurement: MeasurementType) -> None:
        """FR22: A normal reading ends the abnormal episode."""
        self._active_episodes.pop((zone_id, measurement), None)

    def raise_alert(
        self,
        zone_id: str,
        zone_name: str,
        measurement: MeasurementType,
        value: float,
        severity: AlertSeverity,
        now: datetime | None = None,
    ) -> AlertEvent:
        timestamp = now or utc_now()
        key = (zone_id, measurement)
        threshold = self._repo.get_threshold(zone_id, measurement)
        repeat_minutes = (
            threshold.repeat_interval_minutes
            if threshold is not None
            else DEFAULT_REPEAT_INTERVAL_MINUTES
        )
        interval_seconds = repeat_minutes * 60

        episode = self._active_episodes.get(key)
        if episode is not None:
            last_ts, last_severity, last_alert_id = episode
            elapsed = (timestamp - last_ts).total_seconds()
            if last_severity == severity and elapsed < interval_seconds:
                # FR22: Suppress notification, but ALWAYS record violation in history
                repeat = self._repo.create_suppressed_repeat(
                    alert_id=last_alert_id,
                    zone_id=zone_id,
                    measurement=measurement,
                    severity=severity.value,
                    reading=value,
                    timestamp=timestamp,
                )
                return AlertEvent(
                    alert_id=last_alert_id,
                    zone_id=zone_id,
                    zone_name=zone_name,
                    measurement=measurement,
                    value=value,
                    severity=severity,
                    disposition=NotificationDisposition.SUPPRESSED_REPEAT,
                    timestamp=timestamp,
                    suppressed_repeat_id=repeat.repeat_id,
                )

        # Compute operational priority score (FR26)
        from zonesense.domain.models import SensorAvailability, ZoneStatus
        from zonesense.domain.rules import compute_priority_score

        sensors = self._repo.list_sensors_for_zone(zone_id)
        abnormal_count = sum(
            1
            for s in sensors
            if s.availability_status == SensorAvailability.AVAILABLE.value
            and s.last_severity in (ZoneStatus.WARNING.value, ZoneStatus.CRITICAL.value)
        )
        latest_energy = self._repo.get_latest_energy_metric(zone_id)
        waste_flag = bool(latest_energy.waste_flag) if latest_energy else False

        priority_score = compute_priority_score(
            severity=severity.value,
            measurement=measurement,
            value=value,
            warning_high=threshold.warning_high if threshold else 100.0,
            critical_high=threshold.critical_high if threshold else 150.0,
            warning_low=threshold.warning_low if threshold else None,
            critical_low=threshold.critical_low if threshold else None,
            abnormal_sensor_count=max(1, abnormal_count),
            waste_flag=waste_flag,
        )

        # First violation, severity change, or repeat interval expired -> display alert
        alert_orm = self._repo.create_alert(
            zone_id=zone_id,
            measurement=measurement,
            current_reading=value,
            severity=severity.value,
            disposition=NotificationDisposition.ALERT_SHOWN.value,
            timestamp=timestamp,
            priority_score=priority_score,
        )
        self._active_episodes[key] = (timestamp, severity, alert_orm.alert_id)

        event = AlertEvent(
            alert_id=alert_orm.alert_id,
            zone_id=zone_id,
            zone_name=zone_name,
            measurement=measurement,
            value=value,
            severity=severity,
            disposition=NotificationDisposition.ALERT_SHOWN,
            timestamp=timestamp,
            priority_score=priority_score,
        )

        # Notify subscribers with per-observer exception isolation (Lab 5 & NFR8)
        for observer in list(self._observers):
            try:
                observer.update(event)
            except Exception as exc:  # noqa: BLE001
                logger.exception(
                    "AlertObserver %s failed on alert %s: %s",
                    type(observer).__name__,
                    event.alert_id,
                    exc,
                )

        return event
