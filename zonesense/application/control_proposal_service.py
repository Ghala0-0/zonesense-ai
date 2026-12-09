"""Control Proposal Service: Observer proposing one supported HVAC action for controllable conditions (FR9)."""

from __future__ import annotations

from zonesense.application.alert_manager import AlertObserver
from zonesense.data.repository import ZoneSenseRepository
from zonesense.domain.models import (
    CONTROLLABLE_MEASUREMENTS,
    DEFAULT_RATED_POWER_KW,
    AlertEvent,
    MeasurementType,
)
from zonesense.domain.rules import EnergyEstimator


class ControlProposalService(AlertObserver):
    """
    Determines and persists one proposed HVAC control action for abnormal
    temperature, CO2, or humidity conditions (FR9) with explainable
    decision-support rationale, expected recovery, and estimated kWh impact (FR27).

    Abnormal sound_level conditions NEVER generate an HVAC control proposal
    (Lab 1 & Lab 3: sound monitoring measures environmental noise for investigation only).
    """

    def __init__(self, repo: ZoneSenseRepository) -> None:
        self._repo = repo

    def determine_proposal(
        self, zone_id: str, measurement: MeasurementType, value: float, severity: str = "warning"
    ) -> tuple[str, str, str, str, float] | None:
        if measurement not in CONTROLLABLE_MEASUREMENTS:
            return None

        threshold = self._repo.get_threshold(zone_id, measurement)
        zone = self._repo.get_zone(zone_id)
        rated_kw = zone.rated_power_kw if zone is not None else DEFAULT_RATED_POWER_KW
        sev_label = severity.lower()

        if measurement == MeasurementType.CO2:
            limit_val = (
                threshold.critical_high
                if (threshold and sev_label == "critical")
                else (threshold.warning_high if threshold else 1000.0)
            )
            action = "increase_ventilation"
            est_kwh = EnergyEstimator.estimate_action_kwh_impact(action, rated_kw)
            return (
                action,
                f"Increase ventilation fan speed to 80% in {zone_id} to reduce elevated CO2 ({value:.0f} ppm).",
                f"UpperLimitRule violated: CO2 reading {value:.0f} ppm exceeded {sev_label} threshold ({limit_val:.0f} ppm).",
                "Expected to reduce CO2 by ~450–580 ppm within 12–18 minutes.",
                est_kwh,
            )

        if measurement == MeasurementType.TEMPERATURE:
            if threshold is not None and threshold.warning_low is not None and value < threshold.warning_low:
                limit_val = (
                    threshold.critical_low
                    if (sev_label == "critical" and threshold.critical_low is not None)
                    else threshold.warning_low
                )
                action = "increase_heating"
                est_kwh = EnergyEstimator.estimate_action_kwh_impact(action, rated_kw)
                return (
                    action,
                    f"Raise HVAC heating setpoint to 23.0°C in {zone_id} (current {value:.1f}°C).",
                    f"RangeRule violated: Temperature {value:.1f}°C fell below {sev_label} lower limit ({limit_val:.1f}°C).",
                    "Expected to restore zone temperature by +2.5–3.0°C within 15–20 minutes.",
                    est_kwh,
                )
            limit_val = (
                threshold.critical_high
                if (threshold and sev_label == "critical")
                else (threshold.warning_high if threshold else 26.0)
            )
            action = "increase_cooling"
            est_kwh = EnergyEstimator.estimate_action_kwh_impact(action, rated_kw)
            return (
                action,
                f"Lower HVAC cooling setpoint to 21.0°C in {zone_id} (current {value:.1f}°C).",
                f"RangeRule violated: Temperature {value:.1f}°C exceeded {sev_label} upper limit ({limit_val:.1f}°C).",
                "Expected to cool zone by ~2.5–3.2°C within 15–20 minutes.",
                est_kwh,
            )

        if measurement == MeasurementType.HUMIDITY:
            if threshold is not None and threshold.warning_low is not None and value < threshold.warning_low:
                limit_val = (
                    threshold.critical_low
                    if (sev_label == "critical" and threshold.critical_low is not None)
                    else threshold.warning_low
                )
                action = "activate_humidifier"
                est_kwh = EnergyEstimator.estimate_action_kwh_impact(action, rated_kw)
                return (
                    action,
                    f"Activate zone humidifier targeting 45% RH in {zone_id} (current {value:.1f}%).",
                    f"RangeRule violated: Humidity {value:.1f}% fell below {sev_label} lower limit ({limit_val:.1f}%).",
                    "Expected to increase relative humidity by +10–12% within 20 minutes.",
                    est_kwh,
                )
            limit_val = (
                threshold.critical_high
                if (threshold and sev_label == "critical")
                else (threshold.warning_high if threshold else 60.0)
            )
            action = "activate_dehumidifier"
            est_kwh = EnergyEstimator.estimate_action_kwh_impact(action, rated_kw)
            return (
                action,
                f"Activate zone dehumidifier targeting 45% RH in {zone_id} (current {value:.1f}%).",
                f"RangeRule violated: Humidity {value:.1f}% exceeded {sev_label} upper limit ({limit_val:.1f}%).",
                "Expected to reduce relative humidity by ~12–14% within 20–25 minutes.",
                est_kwh,
            )

        return None

    def update(self, event: AlertEvent) -> None:
        proposal_spec = self.determine_proposal(
            zone_id=event.zone_id,
            measurement=event.measurement,
            value=event.value,
            severity=event.severity.value,
        )
        if proposal_spec is None:
            return
        action_name, description, rationale, expected_recovery, est_kwh_impact = proposal_spec
        self._repo.create_proposal(
            alert_id=event.alert_id,
            zone_id=event.zone_id,
            proposed_action=action_name,
            description=description,
            rationale=rationale,
            expected_recovery=expected_recovery,
            est_kwh_impact=est_kwh_impact,
        )
