"""Unit tests for Lab 5 Design Patterns (Strategy, Observer, Adapter) and FR6 priority rules."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from zonesense.application.alert_manager import AlertManager, AlertObserver
from zonesense.domain.hvac_adapter import (
    SimulatedHVACAdapter,
    VendorHVACAdapter,
    VendorHVACApi,
)
from zonesense.domain.models import (
    AlertEvent,
    AlertSeverity,
    MeasurementType,
    NotificationDisposition,
    SensorAvailability,
    ZoneStatus,
)
from zonesense.domain.rules import (
    RangeRule,
    UpperLimitRule,
    ZoneStatusEvaluator,
    compute_zone_status,
)


def test_strategy_range_rule_and_upper_limit_rule():
    evaluator = ZoneStatusEvaluator(
        {
            MeasurementType.TEMPERATURE: RangeRule(20.0, 26.0, 18.0, 30.0),
            MeasurementType.CO2: UpperLimitRule(1000.0, 1500.0),
        }
    )

    assert evaluator.evaluate_measurement(MeasurementType.TEMPERATURE, 22.5) == ZoneStatus.NORMAL
    assert evaluator.evaluate_measurement(MeasurementType.TEMPERATURE, 27.5) == ZoneStatus.WARNING
    assert evaluator.evaluate_measurement(MeasurementType.TEMPERATURE, 19.0) == ZoneStatus.WARNING
    assert evaluator.evaluate_measurement(MeasurementType.TEMPERATURE, 31.0) == ZoneStatus.CRITICAL
    assert evaluator.evaluate_measurement(MeasurementType.TEMPERATURE, 17.0) == ZoneStatus.CRITICAL

    assert evaluator.evaluate_measurement(MeasurementType.CO2, 640.0) == ZoneStatus.NORMAL
    assert evaluator.evaluate_measurement(MeasurementType.CO2, 1100.0) == ZoneStatus.WARNING
    assert evaluator.evaluate_measurement(MeasurementType.CO2, 1620.0) == ZoneStatus.CRITICAL


def test_fr6_zone_status_priority_never_hides_critical_or_warning():
    # Critical overrides unavailable and warning
    assert (
        compute_zone_status(
            [
                (SensorAvailability.UNAVAILABLE, None),
                (SensorAvailability.AVAILABLE, ZoneStatus.CRITICAL),
                (SensorAvailability.AVAILABLE, ZoneStatus.NORMAL),
                (SensorAvailability.AVAILABLE, ZoneStatus.WARNING),
            ]
        )
        == ZoneStatus.CRITICAL
    )

    # Warning overrides unavailable
    assert (
        compute_zone_status(
            [
                (SensorAvailability.UNAVAILABLE, None),
                (SensorAvailability.AVAILABLE, ZoneStatus.WARNING),
                (SensorAvailability.AVAILABLE, ZoneStatus.NORMAL),
                (SensorAvailability.AVAILABLE, ZoneStatus.NORMAL),
            ]
        )
        == ZoneStatus.WARNING
    )

    # Unavailable if no critical/warning and any sensor is unavailable
    assert (
        compute_zone_status(
            [
                (SensorAvailability.UNAVAILABLE, None),
                (SensorAvailability.AVAILABLE, ZoneStatus.NORMAL),
                (SensorAvailability.AVAILABLE, ZoneStatus.NORMAL),
                (SensorAvailability.AVAILABLE, ZoneStatus.NORMAL),
            ]
        )
        == ZoneStatus.UNAVAILABLE
    )

    # Normal only when all available and normal
    assert (
        compute_zone_status(
            [
                (SensorAvailability.AVAILABLE, ZoneStatus.NORMAL),
                (SensorAvailability.AVAILABLE, ZoneStatus.NORMAL),
                (SensorAvailability.AVAILABLE, ZoneStatus.NORMAL),
                (SensorAvailability.AVAILABLE, ZoneStatus.NORMAL),
            ]
        )
        == ZoneStatus.NORMAL
    )


def test_observer_isolation_and_fr22_repeat_suppression(app):
    repo = app.extensions["zonesense"]["repo"]
    manager = AlertManager(repo)

    received: list[AlertEvent] = []

    class FailingObserver(AlertObserver):
        def update(self, event: AlertEvent) -> None:
            raise RuntimeError("Simulated observer failure")

    class RecordingObserver(AlertObserver):
        def update(self, event: AlertEvent) -> None:
            received.append(event)

    manager.subscribe(FailingObserver())
    manager.subscribe(RecordingObserver())

    t0 = datetime(2026, 11, 25, 10, 0, 0, tzinfo=timezone.utc)
    # 1. First violation -> shown & observer notified despite FailingObserver (NFR8)
    e1 = manager.raise_alert("Z01", "Main Lobby", MeasurementType.CO2, 1200.0, AlertSeverity.WARNING, now=t0)
    assert e1.disposition == NotificationDisposition.ALERT_SHOWN
    assert len(received) == 1

    # 2. Same severity 2 minutes later (inside 10-min interval) -> suppressed & stored in history (FR22)
    e2 = manager.raise_alert(
        "Z01", "Main Lobby", MeasurementType.CO2, 1250.0, AlertSeverity.WARNING, now=t0 + timedelta(minutes=2)
    )
    assert e2.disposition == NotificationDisposition.SUPPRESSED_REPEAT
    assert e2.suppressed_repeat_id is not None
    assert len(received) == 1

    # 3. Severity change (warning -> critical) inside interval -> BYPASSES suppression (FR22)
    e3 = manager.raise_alert(
        "Z01", "Main Lobby", MeasurementType.CO2, 1600.0, AlertSeverity.CRITICAL, now=t0 + timedelta(minutes=3)
    )
    assert e3.disposition == NotificationDisposition.ALERT_SHOWN
    assert len(received) == 2

    # 4. Same critical severity after 10-min interval expires -> shown again (FR22)
    e4 = manager.raise_alert(
        "Z01", "Main Lobby", MeasurementType.CO2, 1620.0, AlertSeverity.CRITICAL, now=t0 + timedelta(minutes=14)
    )
    assert e4.disposition == NotificationDisposition.ALERT_SHOWN
    assert len(received) == 3

    # 5. Normal reading clears episode -> immediate next violation treated as first violation (FR22)
    manager.clear_episode("Z01", MeasurementType.CO2)
    e5 = manager.raise_alert(
        "Z01", "Main Lobby", MeasurementType.CO2, 1630.0, AlertSeverity.CRITICAL, now=t0 + timedelta(minutes=15)
    )
    assert e5.disposition == NotificationDisposition.ALERT_SHOWN
    assert len(received) == 4


def test_adapter_simulated_and_vendor_hvac():
    sim = SimulatedHVACAdapter()
    r1 = sim.send_command("Z03", "increase_ventilation")
    assert r1.success is True
    assert "simulated" in r1.message

    vendor = VendorHVACAdapter(VendorHVACApi())
    r2 = vendor.send_command("Z03", "increase_ventilation")
    assert r2.success is True
    assert "fan_speed=80.0" in r2.message

    failing_vendor = VendorHVACAdapter(VendorHVACApi(fail_next=True))
    r3 = failing_vendor.send_command("Z03", "increase_ventilation")
    assert r3.success is False
