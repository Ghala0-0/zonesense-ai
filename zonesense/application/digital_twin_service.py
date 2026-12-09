"""Digital Twin & Energy Efficiency Service (UC-7, UC-9, FR24–FR26, FR28, FR29, NFR14).

Architectural Guarantee (C4 Level 3 & NFR14):
  This service reads live zone state from Repository/MonitoringService and runs
  isolated in-memory "what-if" simulations with ZERO reference to HVACController
  or ApprovalService. It sends 0 commands to live HVAC interfaces and inserts 0
  rows into sensor_readings.
"""

from __future__ import annotations

import json
from typing import Any

from zonesense.application.audit_logger import AuditLogger
from zonesense.application.monitoring_service import MonitoringService
from zonesense.data.database import MonitoringZoneORM
from zonesense.data.repository import ZoneSenseRepository
from zonesense.domain.models import (
    MEASUREMENT_UNITS,
    MeasurementType,
    SensorAvailability,
    ZoneStatus,
    utc_now,
)
from zonesense.domain.rules import (
    EnergyEstimator,
    build_rule_from_config,
    compute_priority_score,
    compute_zone_status,
)

# Deterministic comfort effects for isolated what-if HVAC action previews
ACTION_RECOVERY_DELTAS: dict[str, dict[str, float]] = {
    "increase_cooling": {"temperature": -3.2, "humidity": -3.0},
    "increase_heating": {"temperature": 3.0, "humidity": -2.0},
    "increase_ventilation": {"co2": -580.0, "temperature": -0.6},
    "activate_dehumidifier": {"humidity": -14.0},
    "activate_humidifier": {"humidity": 12.0},
    "reduce_cooling": {"temperature": 1.8},
}

ACTION_TO_HVAC_STATE: dict[str, str] = {
    "increase_cooling": "cooling",
    "increase_heating": "heating",
    "increase_ventilation": "ventilating",
    "activate_dehumidifier": "dehumidifying",
    "activate_humidifier": "humidifying",
    "reduce_cooling": "idle",
}


class DigitalTwinEnergyService:
    """
    Coordinates UC-7:
      - Per-zone HVAC runtime, estimated kWh, and energy-waste flagging (FR24, FR25)
      - Priority-ranked abnormal zones (FR26)
      - Live 2D Building Digital Twin snapshot synchronized <= 8s (FR28, NFR14)
      - Isolated "What-If" sandbox simulations with 0 live HVAC commands (FR29, NFR14)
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

    # ------------------------------------------------------------------
    # FR24, FR25: Zone Energy Efficiency Tracking & Seeding
    # ------------------------------------------------------------------
    def record_zone_energy(
        self,
        zone_id: str,
        runtime_minutes: float,
        cycle_count: int = 1,
        hvac_state: str | None = None,
    ) -> dict[str, Any]:
        zone = self._repo.get_zone(zone_id.upper())
        if zone is None:
            raise KeyError(f"Zone '{zone_id}' not found.")

        state_str = (hvac_state or zone.hvac_state or "idle").lower()
        temp_sensor = next((s for s in zone.sensors if s.sensor_type == MeasurementType.TEMPERATURE.value), None)
        temp_threshold = next(
            (t for t in zone.thresholds if t.measurement_type == MeasurementType.TEMPERATURE.value),
            None,
        )
        warn_low = temp_threshold.warning_low if temp_threshold and temp_threshold.warning_low is not None else 20.0
        current_temp = temp_sensor.last_value if temp_sensor else None

        est_kwh = EnergyEstimator.estimate_kwh(zone.rated_power_kw, runtime_minutes)
        waste_flag, waste_reason = EnergyEstimator.detect_waste(
            runtime_minutes=runtime_minutes,
            cycle_count=cycle_count,
            hvac_state=state_str,
            current_temp=current_temp,
            warning_low_temp=warn_low,
        )

        metric = self._repo.record_energy_metric(
            zone_id=zone.zone_id,
            runtime_minutes=runtime_minutes,
            estimated_kwh=est_kwh,
            cycle_count=cycle_count,
            waste_flag=waste_flag,
            waste_reason=waste_reason,
        )
        return {
            "metric_id": metric.metric_id,
            "zone_id": metric.zone_id,
            "runtime_minutes": metric.runtime_minutes,
            "estimated_kwh": metric.estimated_kwh,
            "cycle_count": metric.cycle_count,
            "waste_flag": metric.waste_flag,
            "waste_reason": metric.waste_reason,
            "recorded_at": metric.recorded_at.isoformat(),
            "is_estimate": True,
        }

    def seed_initial_energy_metrics(self) -> None:
        """Seed realistic baseline hourly energy summaries for default zones if none exist."""
        seed_profiles: dict[str, tuple[float, int, str]] = {
            # zone_id -> (runtime_minutes, cycle_count, hvac_state)
            "Z01": (24.0, 2, "cooling"),
            "Z02": (52.0, 4, "ventilating"),  # Prolonged high-load -> waste_flag True
            "Z03": (18.0, 1, "idle"),
            "Z04": (48.0, 7, "cooling"),  # Prolonged cooling + excessive cycling -> waste_flag True
            "Z05": (22.0, 2, "idle"),
            "Z06": (36.0, 3, "cooling"),
        }
        for zone in self._repo.list_zones():
            if self._repo.get_latest_energy_metric(zone.zone_id) is not None:
                continue
            runtime, cycles, hvac_state = seed_profiles.get(zone.zone_id, (20.0, 2, "idle"))
            self._repo.update_zone_hvac_state(zone.zone_id, hvac_state)
            self.record_zone_energy(
                zone_id=zone.zone_id,
                runtime_minutes=runtime,
                cycle_count=cycles,
                hvac_state=hvac_state,
            )

    # ------------------------------------------------------------------
    # FR26: Priority Scoring Helper for Live Zones
    # ------------------------------------------------------------------
    def compute_zone_priority(self, zone: MonitoringZoneORM, waste_flag: bool = False) -> int:
        if zone.status == ZoneStatus.NORMAL.value:
            return 0
        if zone.status == ZoneStatus.UNAVAILABLE.value:
            return 20

        thresholds_by_type = {t.measurement_type: t for t in zone.thresholds}
        abnormal_sensors = [
            s
            for s in zone.sensors
            if s.availability_status == SensorAvailability.AVAILABLE.value
            and s.last_severity in (ZoneStatus.CRITICAL.value, ZoneStatus.WARNING.value)
            and s.last_value is not None
        ]
        if not abnormal_sensors:
            return 72 if zone.status == ZoneStatus.CRITICAL.value else 42

        best_score = 0
        for s in abnormal_sensors:
            t = thresholds_by_type.get(s.sensor_type)
            if t is None or s.last_value is None:
                continue
            score = compute_priority_score(
                severity=s.last_severity or zone.status,
                measurement=MeasurementType(s.sensor_type),
                value=float(s.last_value),
                warning_high=t.warning_high,
                critical_high=t.critical_high,
                warning_low=t.warning_low,
                critical_low=t.critical_low,
                abnormal_sensor_count=len(abnormal_sensors),
                waste_flag=waste_flag,
            )
            best_score = max(best_score, score)
        return best_score

    # ------------------------------------------------------------------
    # FR28 & NFR14: Live 2D Building Digital Twin Snapshot
    # ------------------------------------------------------------------
    def get_digital_twin_snapshot(self, can_simulate: bool = True) -> dict[str, Any]:
        zones = self._repo.list_zones()
        zone_items: list[dict[str, Any]] = []
        total_kwh = 0.0
        total_runtime = 0.0
        waste_zones_count = 0

        for z in zones:
            latest_energy = self._repo.get_latest_energy_metric(z.zone_id)
            est_kwh = latest_energy.estimated_kwh if latest_energy else 0.0
            runtime_min = latest_energy.runtime_minutes if latest_energy else 0.0
            cycle_count = latest_energy.cycle_count if latest_energy else 0
            waste_flag = latest_energy.waste_flag if latest_energy else False
            waste_reason = latest_energy.waste_reason if latest_energy else ""

            total_kwh += est_kwh
            total_runtime += runtime_min
            if waste_flag:
                waste_zones_count += 1

            priority_score = self.compute_zone_priority(z, waste_flag=waste_flag)
            sensors_map = {}
            for s in z.sensors:
                mtype = MeasurementType(s.sensor_type)
                sensors_map[s.sensor_type] = {
                    "sensor_id": s.sensor_id,
                    "value": s.last_value,
                    "unit": MEASUREMENT_UNITS[mtype],
                    "severity": s.last_severity,
                    "availability_status": s.availability_status,
                }

            zone_items.append(
                {
                    "zone_id": z.zone_id,
                    "name": z.name,
                    "floor": z.floor,
                    "status": z.status,
                    "hvac_state": z.hvac_state,
                    "rated_power_kw": z.rated_power_kw,
                    "priority_score": priority_score,
                    "priority_rank": None,
                    "updated_at": z.updated_at.isoformat(),
                    "sensors": sensors_map,
                    "energy": {
                        "estimated_kwh": round(est_kwh, 2),
                        "runtime_minutes": round(runtime_min, 1),
                        "cycle_count": cycle_count,
                        "waste_flag": waste_flag,
                        "waste_reason": waste_reason,
                        "is_estimate": True,
                    },
                }
            )

        # Rank abnormal zones by priority_score descending (FR26)
        abnormal_sorted = sorted(
            [item for item in zone_items if item["priority_score"] > 0],
            key=lambda x: (-x["priority_score"], x["zone_id"]),
        )
        for rank_idx, item in enumerate(abnormal_sorted, start=1):
            item["priority_rank"] = rank_idx

        return {
            "building_id": "BLDG-01",
            "building_name": "Effat Smart Academic Building",
            "synchronized_at": utc_now().isoformat(),
            "sync_target_seconds": 8,
            "simulation_isolated": True,
            "can_simulate": can_simulate,
            "energy_summary": {
                "total_estimated_kwh": round(total_kwh, 2),
                "total_runtime_minutes": round(total_runtime, 1),
                "waste_zones_count": waste_zones_count,
                "active_hvac_zones": sum(1 for item in zone_items if item["hvac_state"] != "idle"),
                "is_estimate": True,
            },
            "priority_queue": [
                {
                    "rank": item["priority_rank"],
                    "zone_id": item["zone_id"],
                    "name": item["name"],
                    "status": item["status"],
                    "priority_score": item["priority_score"],
                    "waste_flag": item["energy"]["waste_flag"],
                }
                for item in abnormal_sorted
            ],
            "zones": zone_items,
        }

    # ------------------------------------------------------------------
    # FR29 & NFR14: Isolated "What-If" Simulation (0 live HVAC commands)
    # ------------------------------------------------------------------
    def run_what_if_simulation(
        self,
        user_id: str,
        zone_id: str,
        candidate_hvac_action: str | None = None,
        candidate_thresholds: dict[str, dict[str, float | None]] | None = None,
        simulated_readings: dict[str, float] | None = None,
        persist_sandbox: bool = True,
    ) -> dict[str, Any]:
        """
        Execute an isolated in-memory what-if simulation for a zone (FR29, NFR14).
        Strictly sends 0 commands to live HVAC interfaces and inserts 0 rows into sensor_readings.
        """
        zid = zone_id.strip().upper()
        zone = self._repo.get_zone(zid)
        if zone is None:
            raise KeyError(f"Zone '{zid}' not found.")

        latest_energy = self._repo.get_latest_energy_metric(zid)
        baseline_kwh = latest_energy.estimated_kwh if latest_energy else 0.0
        baseline_runtime = latest_energy.runtime_minutes if latest_energy else 0.0
        baseline_waste = latest_energy.waste_flag if latest_energy else False

        thresholds_by_type = {t.measurement_type: t for t in zone.thresholds}
        baseline_readings: dict[str, float | None] = {}
        projected_readings: dict[str, float | None] = {}
        projected_states: list[tuple[SensorAvailability, ZoneStatus | None]] = []
        sensor_projections: dict[str, dict[str, Any]] = {}

        action_key = (candidate_hvac_action or "").strip().lower() or None
        action_deltas = ACTION_RECOVERY_DELTAS.get(action_key, {}) if action_key else {}

        for s in zone.sensors:
            stype = s.sensor_type
            mtype = MeasurementType(stype)
            avail = SensorAvailability(s.availability_status)
            base_val = s.last_value
            baseline_readings[stype] = base_val

            # Determine simulated reading value (override > action delta > live baseline)
            proj_val = base_val
            if simulated_readings and stype in simulated_readings and simulated_readings[stype] is not None:
                proj_val = float(simulated_readings[stype])
                avail = SensorAvailability.AVAILABLE
            elif proj_val is not None and stype in action_deltas:
                proj_val = round(proj_val + action_deltas[stype], 1)
                if mtype == MeasurementType.CO2:
                    proj_val = max(420.0, proj_val)
                elif mtype == MeasurementType.HUMIDITY:
                    proj_val = max(20.0, min(90.0, proj_val))
            projected_readings[stype] = proj_val

            # Build candidate or existing ThresholdRule Strategy
            t = thresholds_by_type.get(stype)
            override = (candidate_thresholds or {}).get(stype)
            w_low = (
                float(override["warning_low"])
                if override and override.get("warning_low") is not None
                else (t.warning_low if t else None)
            )
            w_high = (
                float(override["warning_high"])
                if override and override.get("warning_high") is not None
                else (t.warning_high if t else 100.0)
            )
            c_low = (
                float(override["critical_low"])
                if override and override.get("critical_low") is not None
                else (t.critical_low if t else None)
            )
            c_high = (
                float(override["critical_high"])
                if override and override.get("critical_high") is not None
                else (t.critical_high if t else 150.0)
            )

            rule = build_rule_from_config(
                measurement=mtype,
                warning_low=w_low,
                warning_high=w_high,
                critical_low=c_low,
                critical_high=c_high,
            )
            proj_sev = rule.evaluate(proj_val) if (avail == SensorAvailability.AVAILABLE and proj_val is not None) else None
            projected_states.append((avail, proj_sev))

            sensor_projections[stype] = {
                "unit": MEASUREMENT_UNITS[mtype],
                "baseline_value": base_val,
                "projected_value": proj_val,
                "baseline_severity": s.last_severity,
                "projected_severity": proj_sev.value if proj_sev else "unavailable",
            }

        projected_zone_status = compute_zone_status(projected_states)
        kwh_delta = (
            EnergyEstimator.estimate_action_kwh_impact(action_key, zone.rated_power_kw)
            if action_key
            else 0.0
        )
        projected_kwh = round(max(0.0, baseline_kwh + kwh_delta), 2)
        projected_hvac_state = ACTION_TO_HVAC_STATE.get(action_key, zone.hvac_state) if action_key else zone.hvac_state

        scenario_payload = {
            "candidate_hvac_action": action_key,
            "candidate_thresholds": candidate_thresholds or {},
            "simulated_readings": simulated_readings or {},
        }

        simulation_id = "SANDBOX-EPHEMERAL"
        if persist_sandbox:
            sim_orm = self._repo.record_twin_simulation(
                zone_id=zid,
                user_id=user_id,
                scenario_json=json.dumps(scenario_payload),
                projected_status=projected_zone_status.value,
                projected_kwh=projected_kwh,
                kwh_delta=kwh_delta,
            )
            simulation_id = sim_orm.simulation_id

        summary_parts = [f"Zone status {zone.status} → {projected_zone_status.value}"]
        if action_key:
            summary_parts.append(
                f"Est. energy impact {kwh_delta:+.2f} kWh (projected {projected_kwh:.2f} kWh/hr)"
            )
        if candidate_thresholds:
            summary_parts.append("Candidate threshold rules applied in sandbox")

        return {
            "simulation_id": simulation_id,
            "zone_id": zid,
            "zone_name": zone.name,
            "sandbox_isolated": True,
            "live_hvac_commands_sent": 0,
            "live_sensor_rows_written": 0,
            "baseline": {
                "status": zone.status,
                "hvac_state": zone.hvac_state,
                "estimated_kwh": baseline_kwh,
                "runtime_minutes": baseline_runtime,
                "waste_flag": baseline_waste,
                "readings": baseline_readings,
            },
            "projected": {
                "status": projected_zone_status.value,
                "hvac_state": projected_hvac_state,
                "estimated_kwh": projected_kwh,
                "kwh_delta": kwh_delta,
                "readings": projected_readings,
                "sensors": sensor_projections,
            },
            "summary": " · ".join(summary_parts),
            "timestamp": utc_now().isoformat(),
        }
