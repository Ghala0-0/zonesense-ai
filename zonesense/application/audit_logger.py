"""Audit Logger: Observer & NFR6 immutable audit trail for alerts, decisions, actions, maintenance."""

from __future__ import annotations

from zonesense.application.alert_manager import AlertObserver
from zonesense.data.repository import ZoneSenseRepository
from zonesense.domain.models import AlertEvent


class AuditLogger(AlertObserver):
    """Subscribes to AlertManager and provides explicit audit logging for all protected actions."""

    def __init__(self, repo: ZoneSenseRepository) -> None:
        self._repo = repo

    def update(self, event: AlertEvent) -> None:
        self._repo.create_audit_event(
            event_type="ENVIRONMENTAL_ALERT",
            user_id="SYSTEM",
            zone_id=event.zone_id,
            action_or_decision=(
                f"{event.severity.value.upper()} {event.measurement.value}={event.value}"
            ),
            result=f"alert_id={event.alert_id} ({event.disposition.value})",
        )

    def log(
        self,
        event_type: str,
        action_or_decision: str,
        result: str,
        user_id: str | None = None,
        zone_id: str | None = None,
    ) -> None:
        self._repo.create_audit_event(
            event_type=event_type,
            user_id=user_id,
            zone_id=zone_id,
            action_or_decision=action_or_decision,
            result=result,
        )
