"""Domain models matching Lab 4 Domain Model (Class Diagram) and Lab 3 SRS."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import StrEnum


class UserRole(StrEnum):
    BUILDING_RESIDENT = "building_resident"
    HVAC_TECHNICIAN = "hvac_technician"


class MeasurementType(StrEnum):
    TEMPERATURE = "temperature"
    CO2 = "co2"
    HUMIDITY = "humidity"
    SOUND_LEVEL = "sound_level"


CONTROLLABLE_MEASUREMENTS: frozenset[MeasurementType] = frozenset(
    {MeasurementType.TEMPERATURE, MeasurementType.CO2, MeasurementType.HUMIDITY}
)

MEASUREMENT_UNITS: dict[MeasurementType, str] = {
    MeasurementType.TEMPERATURE: "°C",
    MeasurementType.CO2: "ppm",
    MeasurementType.HUMIDITY: "%",
    MeasurementType.SOUND_LEVEL: "dB",
}

MAX_ZONES_PER_BUILDING = 20
MIN_REPEAT_INTERVAL_MINUTES = 1
MAX_REPEAT_INTERVAL_MINUTES = 60
DEFAULT_REPEAT_INTERVAL_MINUTES = 10
REPORTING_INTERVAL_SECONDS = 60
MISSED_INTERVALS_FOR_UNAVAILABLE = 3
DEFAULT_RATED_POWER_KW = 3.5
MIN_RATED_POWER_KW = 0.5
MAX_RATED_POWER_KW = 50.0


class ZoneStatus(StrEnum):
    NORMAL = "normal"
    WARNING = "warning"
    CRITICAL = "critical"
    UNAVAILABLE = "unavailable"


class HVACState(StrEnum):
    IDLE = "idle"
    COOLING = "cooling"
    HEATING = "heating"
    VENTILATING = "ventilating"
    DEHUMIDIFYING = "dehumidifying"
    HUMIDIFYING = "humidifying"


class SensorAvailability(StrEnum):
    AVAILABLE = "available"
    UNAVAILABLE = "unavailable"


class AlertSeverity(StrEnum):
    WARNING = "warning"
    CRITICAL = "critical"


class NotificationDisposition(StrEnum):
    ALERT_SHOWN = "alert_shown"
    SUPPRESSED_REPEAT = "suppressed_repeat"


class ProposalStatus(StrEnum):
    PROPOSED = "Proposed"
    APPROVED = "Approved"
    REJECTED = "Rejected"
    SENT = "Sent"
    EXECUTED = "Executed"
    FAILED = "Failed"


class DecisionChoice(StrEnum):
    APPROVED = "approved"
    REJECTED = "rejected"


class MaintenanceStatus(StrEnum):
    OPEN = "open"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    ESCALATED = "escalated"


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass(frozen=True)
class AlertEvent:
    """In-process domain event published by AlertManager to AlertObservers (Lab 5)."""

    alert_id: str
    zone_id: str
    zone_name: str
    measurement: MeasurementType
    value: float
    severity: AlertSeverity
    disposition: NotificationDisposition
    timestamp: datetime = field(default_factory=utc_now)
    suppressed_repeat_id: str | None = None
    priority_score: int = 50
