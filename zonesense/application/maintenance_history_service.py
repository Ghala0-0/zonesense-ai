"""Maintenance and History Service: UC-5 Review Zone History & UC-6 Document Maintenance (FR16-FR19)."""

from __future__ import annotations

from zonesense.application.audit_logger import AuditLogger
from zonesense.data.database import MaintenanceRecordORM
from zonesense.data.repository import ZoneSenseRepository
from zonesense.domain.models import MaintenanceStatus


class MaintenanceHistoryService:
    """Provides incident views for technicians (FR16), maintenance logging (FR17), and 12-month history (FR18-FR19)."""

    def __init__(self, repo: ZoneSenseRepository, audit_logger: AuditLogger) -> None:
        self._repo = repo
        self._audit = audit_logger

    def get_incident_details(self, alert_id: str) -> dict[str, object]:
        """FR16: Return affected zone, abnormal condition, readings, alert details, and control info."""
        alert = self._repo.get_alert(alert_id)
        if alert is None:
            raise KeyError(f"Environmental incident/alert '{alert_id}' not found.")

        zone = self._repo.get_zone(alert.zone_id)
        recent_readings = self._repo.list_recent_readings(alert.zone_id, limit=20)

        proposal_info: dict[str, object] | None = None
        if alert.proposal is not None:
            p = alert.proposal
            proposal_info = {
                "proposal_id": p.proposal_id,
                "proposed_action": p.proposed_action,
                "description": p.description,
                "rationale": p.rationale,
                "expected_recovery": p.expected_recovery,
                "est_kwh_impact": p.est_kwh_impact,
                "status": p.status,
                "created_at": p.created_at.isoformat(),
                "decision": (
                    {
                        "decision_id": p.decision.decision_id,
                        "resident_id": p.decision.resident_id,
                        "decision": p.decision.decision,
                        "notes": p.decision.notes,
                        "timestamp": p.decision.timestamp.isoformat(),
                    }
                    if p.decision
                    else None
                ),
                "control_action": (
                    {
                        "action_id": p.control_action.action_id,
                        "action_name": p.control_action.action_name,
                        "adapter_name": p.control_action.adapter_name,
                        "execution_status": p.control_action.execution_status,
                        "execution_message": p.control_action.execution_message,
                        "timestamp": p.control_action.timestamp.isoformat(),
                    }
                    if p.control_action
                    else None
                ),
            }

        latest_energy = self._repo.get_latest_energy_metric(alert.zone_id)
        return {
            "alert_id": alert.alert_id,
            "zone_id": alert.zone_id,
            "zone_name": zone.name if zone else alert.zone_id,
            "zone_status": zone.status if zone else "unavailable",
            "hvac_state": zone.hvac_state if zone else "idle",
            "rated_power_kw": zone.rated_power_kw if zone else 3.5,
            "abnormal_measurement": alert.abnormal_measurement,
            "current_reading": alert.current_reading,
            "severity": alert.severity,
            "priority_score": alert.priority_score,
            "disposition": alert.disposition,
            "timestamp": alert.timestamp.isoformat(),
            "suppressed_repeats_count": len(alert.suppressed_repeats),
            "control_proposal": proposal_info,
            "energy": (
                {
                    "runtime_minutes": latest_energy.runtime_minutes,
                    "estimated_kwh": latest_energy.estimated_kwh,
                    "cycle_count": latest_energy.cycle_count,
                    "waste_flag": latest_energy.waste_flag,
                    "waste_reason": latest_energy.waste_reason,
                    "recorded_at": latest_energy.recorded_at.isoformat(),
                    "is_estimate": True,
                }
                if latest_energy
                else None
            ),
            "current_sensors": [
                {
                    "sensor_id": s.sensor_id,
                    "sensor_type": s.sensor_type,
                    "availability_status": s.availability_status,
                    "last_value": s.last_value,
                    "last_severity": s.last_severity,
                    "last_reading_at": s.last_reading_at.isoformat() if s.last_reading_at else None,
                }
                for s in (zone.sensors if zone else [])
            ],
            "recent_readings": [
                {
                    "reading_id": r.reading_id,
                    "sensor_type": r.sensor_type,
                    "value": r.value,
                    "timestamp": r.timestamp.isoformat(),
                }
                for r in recent_readings
            ],
            "maintenance_records": [
                {
                    "record_id": m.record_id,
                    "technician_id": m.technician_id,
                    "work_performed": m.work_performed,
                    "status": m.status,
                    "resolved": m.resolved,
                    "timestamp": m.timestamp.isoformat(),
                }
                for m in sorted(alert.maintenance_records, key=lambda x: x.timestamp, reverse=True)
            ],
        }

    def record_maintenance(
        self,
        alert_id: str,
        technician_id: str,
        work_performed: str,
        status: str,
        resolved: bool,
    ) -> MaintenanceRecordORM:
        """FR17: Store maintenance work performed, status, and whether the problem was resolved."""
        alert = self._repo.get_alert(alert_id)
        if alert is None:
            raise KeyError(f"Incident/alert '{alert_id}' not found.")
        if not work_performed or not work_performed.strip():
            raise ValueError("work_performed description is required (FR17).")

        try:
            validated_status = MaintenanceStatus(status.strip().lower())
        except ValueError as exc:
            raise ValueError(
                f"Invalid maintenance status '{status}'. Must be one of: "
                f"{[s.value for s in MaintenanceStatus]}"
            ) from exc

        record = self._repo.create_maintenance_record(
            alert_id=alert_id,
            zone_id=alert.zone_id,
            technician_id=technician_id,
            work_performed=work_performed,
            status=validated_status.value,
            resolved=resolved,
        )
        self._audit.log(
            event_type="MAINTENANCE_RECORD",
            user_id=technician_id,
            zone_id=alert.zone_id,
            action_or_decision=(
                f"Maintenance on {alert_id}: {validated_status.value} (resolved={resolved})"
            ),
            result=f"record_id={record.record_id}",
        )
        return record

    def get_zone_history(self, zone_id: str) -> dict[str, object]:
        """FR18 & FR19: Retrieve alerts, suppressed repeats, decisions, actions, and maintenance for a zone."""
        zone_id = zone_id.strip().upper()
        zone = self._repo.get_zone(zone_id)
        if zone is None:
            raise KeyError(f"Zone '{zone_id}' not found.")

        alerts = self._repo.list_alerts(zone_id=zone_id, limit=200, since_months=12)
        readings = self._repo.list_recent_readings(zone_id=zone_id, limit=80)
        maintenance = self._repo.list_maintenance_records(zone_id=zone_id, limit=100)
        audit = self._repo.list_audit_events(zone_id=zone_id, limit=100)
        energy_metrics = self._repo.list_energy_metrics(zone_id=zone_id, limit=100, since_months=12)

        alert_items = []
        for a in alerts:
            p = a.proposal
            alert_items.append(
                {
                    "alert_id": a.alert_id,
                    "zone_id": a.zone_id,
                    "abnormal_measurement": a.abnormal_measurement,
                    "current_reading": a.current_reading,
                    "severity": a.severity,
                    "priority_score": a.priority_score,
                    "disposition": a.disposition,
                    "timestamp": a.timestamp.isoformat(),
                    "suppressed_repeats": [
                        {
                            "repeat_id": r.repeat_id,
                            "reading": r.reading,
                            "severity": r.severity,
                            "timestamp": r.timestamp.isoformat(),
                        }
                        for r in a.suppressed_repeats
                    ],
                    "proposal": (
                        {
                            "proposal_id": p.proposal_id,
                            "proposed_action": p.proposed_action,
                            "description": p.description,
                            "rationale": p.rationale,
                            "expected_recovery": p.expected_recovery,
                            "est_kwh_impact": p.est_kwh_impact,
                            "status": p.status,
                            "decision": (
                                {
                                    "decision_id": p.decision.decision_id,
                                    "resident_id": p.decision.resident_id,
                                    "decision": p.decision.decision,
                                    "notes": p.decision.notes,
                                    "timestamp": p.decision.timestamp.isoformat(),
                                }
                                if p.decision
                                else None
                            ),
                            "control_action": (
                                {
                                    "action_id": p.control_action.action_id,
                                    "action_name": p.control_action.action_name,
                                    "adapter_name": p.control_action.adapter_name,
                                    "execution_status": p.control_action.execution_status,
                                    "execution_message": p.control_action.execution_message,
                                    "timestamp": p.control_action.timestamp.isoformat(),
                                }
                                if p.control_action
                                else None
                            ),
                        }
                        if p
                        else None
                    ),
                }
            )

        return {
            "zone_id": zone.zone_id,
            "zone_name": zone.name,
            "floor": zone.floor,
            "rated_power_kw": zone.rated_power_kw,
            "hvac_state": zone.hvac_state,
            "status": zone.status,
            "alerts": alert_items,
            "energy_metrics": [
                {
                    "metric_id": em.metric_id,
                    "runtime_minutes": em.runtime_minutes,
                    "estimated_kwh": em.estimated_kwh,
                    "cycle_count": em.cycle_count,
                    "waste_flag": em.waste_flag,
                    "waste_reason": em.waste_reason,
                    "recorded_at": em.recorded_at.isoformat(),
                    "is_estimate": True,
                }
                for em in energy_metrics
            ],
            "maintenance_records": [
                {
                    "record_id": m.record_id,
                    "alert_id": m.alert_id,
                    "technician_id": m.technician_id,
                    "work_performed": m.work_performed,
                    "status": m.status,
                    "resolved": m.resolved,
                    "timestamp": m.timestamp.isoformat(),
                }
                for m in maintenance
            ],
            "recent_readings": [
                {
                    "reading_id": r.reading_id,
                    "sensor_type": r.sensor_type,
                    "value": r.value,
                    "timestamp": r.timestamp.isoformat(),
                }
                for r in readings
            ],
            "audit_events": [
                {
                    "event_id": e.event_id,
                    "event_type": e.event_type,
                    "user_id": e.user_id,
                    "action_or_decision": e.action_or_decision,
                    "result": e.result,
                    "timestamp": e.timestamp.isoformat(),
                }
                for e in audit
            ],
        }
