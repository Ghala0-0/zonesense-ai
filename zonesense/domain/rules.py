"""Strategy Pattern: Threshold evaluation and zone status computation (FR5, FR6, NFR11)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterable, Mapping

from zonesense.domain.models import MeasurementType, SensorAvailability, ZoneStatus


class ThresholdRule(ABC):
    """Strategy interface for evaluating a single environmental measurement."""

    @abstractmethod
    def evaluate(self, value: float) -> ZoneStatus:
        """Return ZoneStatus.NORMAL, WARNING, or CRITICAL for the measured value."""


class RangeRule(ThresholdRule):
    """Two-sided threshold rule for temperature and humidity (Lab 5 Pattern 1)."""

    def __init__(
        self,
        warning_low: float,
        warning_high: float,
        critical_low: float,
        critical_high: float,
    ) -> None:
        if not (critical_low <= warning_low < warning_high <= critical_high):
            raise ValueError(
                "RangeRule requires critical_low <= warning_low < warning_high <= critical_high"
            )
        self.warning_low = warning_low
        self.warning_high = warning_high
        self.critical_low = critical_low
        self.critical_high = critical_high

    def evaluate(self, value: float) -> ZoneStatus:
        if value < self.critical_low or value > self.critical_high:
            return ZoneStatus.CRITICAL
        if value < self.warning_low or value > self.warning_high:
            return ZoneStatus.WARNING
        return ZoneStatus.NORMAL


class UpperLimitRule(ThresholdRule):
    """Upper-bound threshold rule for CO2 and sound level (Lab 5 Pattern 1)."""

    def __init__(self, warning: float, critical: float) -> None:
        if not (0 <= warning < critical):
            raise ValueError("UpperLimitRule requires 0 <= warning < critical")
        self.warning = warning
        self.critical = critical

    def evaluate(self, value: float) -> ZoneStatus:
        if value >= self.critical:
            return ZoneStatus.CRITICAL
        if value >= self.warning:
            return ZoneStatus.WARNING
        return ZoneStatus.NORMAL


class ZoneStatusEvaluator:
    """Context class selecting the configured ThresholdRule strategy per measurement."""

    def __init__(self, rules: Mapping[MeasurementType, ThresholdRule]) -> None:
        self._rules = dict(rules)

    def evaluate_measurement(self, measurement: MeasurementType, value: float) -> ZoneStatus:
        rule = self._rules.get(measurement)
        if rule is None:
            raise KeyError(f"No threshold rule configured for measurement '{measurement}'")
        return rule.evaluate(value)


def compute_zone_status(
    sensor_states: Iterable[tuple[SensorAvailability, ZoneStatus | None]],
) -> ZoneStatus:
    """
    Compute exactly one zone status using FR6 strict priority:
      1. critical    if ANY available sensor is critical
      2. warning     if ANY available sensor is warning
      3. unavailable if ANY configured sensor is unavailable
      4. normal      otherwise

    Missing data NEVER hides a known critical or warning condition (FR6, FR23, NFR9).
    """
    states = list(sensor_states)
    if not states:
        return ZoneStatus.UNAVAILABLE

    has_critical = False
    has_warning = False
    has_unavailable = False

    for availability, severity in states:
        if availability == SensorAvailability.UNAVAILABLE or severity is None:
            has_unavailable = True
            continue
        if severity == ZoneStatus.CRITICAL:
            has_critical = True
        elif severity == ZoneStatus.WARNING:
            has_warning = True

    if has_critical:
        return ZoneStatus.CRITICAL
    if has_warning:
        return ZoneStatus.WARNING
    if has_unavailable:
        return ZoneStatus.UNAVAILABLE
    return ZoneStatus.NORMAL


def build_rule_from_config(
    measurement: MeasurementType,
    warning_low: float | None,
    warning_high: float,
    critical_low: float | None,
    critical_high: float,
) -> ThresholdRule:
    """Construct the appropriate ThresholdRule Strategy from stored DB configuration."""
    if measurement in (MeasurementType.TEMPERATURE, MeasurementType.HUMIDITY):
        if warning_low is None or critical_low is None:
            raise ValueError(f"{measurement.value} requires warning_low and critical_low")
        return RangeRule(
            warning_low=warning_low,
            warning_high=warning_high,
            critical_low=critical_low,
            critical_high=critical_high,
        )
    return UpperLimitRule(warning=warning_high, critical=critical_high)


DEFAULT_THRESHOLDS: dict[MeasurementType, dict[str, float | int | None]] = {
    MeasurementType.TEMPERATURE: {
        "warning_low": 20.0,
        "warning_high": 26.0,
        "critical_low": 18.0,
        "critical_high": 30.0,
        "repeat_interval_minutes": 10,
    },
    MeasurementType.CO2: {
        "warning_low": None,
        "warning_high": 1000.0,
        "critical_low": None,
        "critical_high": 1500.0,
        "repeat_interval_minutes": 10,
    },
    MeasurementType.HUMIDITY: {
        "warning_low": 30.0,
        "warning_high": 60.0,
        "critical_low": 20.0,
        "critical_high": 75.0,
        "repeat_interval_minutes": 10,
    },
    MeasurementType.SOUND_LEVEL: {
        "warning_low": None,
        "warning_high": 70.0,
        "critical_low": None,
        "critical_high": 85.0,
        "repeat_interval_minutes": 10,
    },
}


class EnergyEstimator:
    """
    Domain rule for zone-level HVAC energy efficiency estimation & waste flagging (FR24, FR25).
    All values are clearly labeled as prototype estimates derived from rated_power_kw.
    """

    PROLONGED_HIGH_LOAD_MINUTES = 45.0
    EXCESSIVE_CYCLING_THRESHOLD = 6

    ACTION_LOAD_FACTORS: dict[str, tuple[float, float]] = {
        # action_name -> (load_factor, typical_duration_hours)
        "increase_cooling": (0.92, 0.5),
        "increase_heating": (0.88, 0.5),
        "increase_ventilation": (0.55, 0.4),
        "activate_dehumidifier": (0.65, 0.5),
        "activate_humidifier": (0.40, 0.4),
        "reduce_cooling": (-0.35, 1.0),
    }

    @staticmethod
    def estimate_kwh(
        rated_power_kw: float,
        runtime_minutes: float,
        load_factor: float = 0.82,
    ) -> float:
        hours = max(0.0, float(runtime_minutes)) / 60.0
        kw = max(0.0, float(rated_power_kw))
        return round(kw * hours * max(0.0, load_factor), 2)

    @classmethod
    def estimate_action_kwh_impact(cls, action_name: str, rated_power_kw: float) -> float:
        factor, hours = cls.ACTION_LOAD_FACTORS.get(action_name, (0.6, 0.5))
        return round(max(0.5, float(rated_power_kw)) * factor * hours, 2)

    @classmethod
    def detect_waste(
        cls,
        runtime_minutes: float,
        cycle_count: int = 1,
        hvac_state: str = "idle",
        current_temp: float | None = None,
        warning_low_temp: float = 20.0,
    ) -> tuple[bool, str]:
        """Flag energy-inefficient operating conditions (FR25)."""
        if runtime_minutes >= cls.PROLONGED_HIGH_LOAD_MINUTES and hvac_state in (
            "cooling",
            "heating",
            "ventilating",
            "dehumidifying",
        ):
            if hvac_state == "cooling" and current_temp is not None and current_temp < warning_low_temp + 1.0:
                return (
                    True,
                    f"Overcooling detected: {runtime_minutes:.0f} min continuous cooling at {current_temp:.1f}°C.",
                )
            return (
                True,
                f"Prolonged high-load {hvac_state} ({runtime_minutes:.0f} min/hr exceeds {cls.PROLONGED_HIGH_LOAD_MINUTES:.0f} min limit).",
            )
        if cycle_count >= cls.EXCESSIVE_CYCLING_THRESHOLD:
            return (
                True,
                f"Excessive HVAC cycling ({cycle_count} cycles/hr exceeds {cls.EXCESSIVE_CYCLING_THRESHOLD} cycles/hr limit).",
            )
        return False, ""


def compute_priority_score(
    severity: str,
    measurement: MeasurementType,
    value: float,
    warning_high: float,
    critical_high: float,
    warning_low: float | None = None,
    critical_low: float | None = None,
    abnormal_sensor_count: int = 1,
    waste_flag: bool = False,
) -> int:
    """
    Compute a deterministic 0-100 operational priority score for abnormal zones/alerts (FR26).
    Guarantees critical conditions always rank above warning conditions.
    """
    sev = severity.lower()
    if sev == ZoneStatus.CRITICAL.value:
        base = 72
    elif sev == ZoneStatus.WARNING.value:
        base = 42
    elif sev == ZoneStatus.UNAVAILABLE.value:
        base = 20
    else:
        return 0

    # Overshoot magnitude bonus (0..12)
    overshoot = 0.0
    if value >= critical_high and critical_high > 0:
        overshoot = min(12.0, ((value - critical_high) / max(1.0, critical_high - warning_high)) * 6.0 + 4.0)
    elif critical_low is not None and value <= critical_low:
        span = max(1.0, (warning_low or critical_low + 1.0) - critical_low)
        overshoot = min(12.0, ((critical_low - value) / span) * 6.0 + 4.0)
    elif value >= warning_high and critical_high > warning_high:
        overshoot = min(8.0, ((value - warning_high) / (critical_high - warning_high)) * 8.0)
    elif warning_low is not None and value <= warning_low and critical_low is not None:
        span = max(1.0, warning_low - critical_low)
        overshoot = min(8.0, ((warning_low - value) / span) * 8.0)

    # Multi-sensor compound hazard bonus (+6 per extra abnormal sensor, max +12)
    multi_bonus = min(12, max(0, abnormal_sensor_count - 1) * 6)
    # Energy waste bonus (+4)
    waste_bonus = 4 if waste_flag else 0

    return int(max(1, min(100, round(base + overshoot + multi_bonus + waste_bonus))))
