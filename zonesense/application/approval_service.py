"""Approval Service: human-in-the-loop approval & HVAC execution via Adapter (FR10-FR14, Lab 4 State Machine)."""

from __future__ import annotations

from dataclasses import dataclass

from zonesense.application.audit_logger import AuditLogger
from zonesense.data.repository import ZoneSenseRepository
from zonesense.domain.hvac_adapter import (
    HVACController,
    SimulatedHVACAdapter,
    VendorHVACAdapter,
    VendorHVACApi,
)
from zonesense.domain.models import DecisionChoice, ProposalStatus


@dataclass(frozen=True)
class ApprovalOutcome:
    proposal_id: str
    decision_id: str
    decision: DecisionChoice
    final_status: ProposalStatus
    action_id: str | None
    execution_message: str


class ApprovalService:
    """
    Enforces FR10-FR14 and the Lab 4 Control Action State Machine:
      Proposed -> Rejected (0 HVAC commands sent)
      Proposed -> Approved -> Sent -> Executed | Failed
    """

    def __init__(
        self,
        repo: ZoneSenseRepository,
        hvac_controller: HVACController,
        audit_logger: AuditLogger,
    ) -> None:
        self._repo = repo
        self._controller = hvac_controller
        self._audit = audit_logger

    @property
    def controller(self) -> HVACController:
        return self._controller

    def set_adapter_mode(self, mode: str) -> str:
        normalized = mode.strip().lower()
        if normalized == "vendor":
            self._controller = VendorHVACAdapter(VendorHVACApi())
            return "vendor"
        self._controller = SimulatedHVACAdapter()
        return "simulated"

    def decide_proposal(
        self,
        proposal_id: str,
        resident_id: str,
        decision: DecisionChoice,
        notes: str = "",
    ) -> ApprovalOutcome:
        proposal = self._repo.get_proposal(proposal_id)
        if proposal is None:
            raise KeyError(f"Control proposal '{proposal_id}' not found.")

        if decision == DecisionChoice.REJECTED:
            # FR13: Execute 0% of rejected actions and mark rejected within 2s
            dec_orm = self._repo.record_decision(
                proposal_id=proposal_id,
                resident_id=resident_id,
                decision=DecisionChoice.REJECTED.value,
                new_status=ProposalStatus.REJECTED,
                notes=notes,
            )
            self._audit.log(
                event_type="CONTROL_DECISION",
                user_id=resident_id,
                zone_id=proposal.zone_id,
                action_or_decision=f"REJECTED proposal {proposal_id} ({proposal.proposed_action})",
                result="no_hvac_command_sent",
            )
            return ApprovalOutcome(
                proposal_id=proposal_id,
                decision_id=dec_orm.decision_id,
                decision=DecisionChoice.REJECTED,
                final_status=ProposalStatus.REJECTED,
                action_id=None,
                execution_message="Rejected by Building Resident — 0 HVAC commands sent (FR13).",
            )

        # FR10 & FR11: Record approval FIRST before sending any command
        dec_orm = self._repo.record_decision(
            proposal_id=proposal_id,
            resident_id=resident_id,
            decision=DecisionChoice.APPROVED.value,
            new_status=ProposalStatus.APPROVED,
            notes=notes,
        )
        self._audit.log(
            event_type="CONTROL_DECISION",
            user_id=resident_id,
            zone_id=proposal.zone_id,
            action_or_decision=f"APPROVED proposal {proposal_id} ({proposal.proposed_action})",
            result=f"decision_id={dec_orm.decision_id}",
        )

        # State transition: Approved -> Sent (FR12: within 2 seconds of approval)
        self._repo.update_proposal_status(proposal_id, ProposalStatus.SENT)

        # Execute via HVACController Adapter (Lab 5 Pattern 3)
        exec_result = self._controller.send_command(proposal.zone_id, proposal.proposed_action)
        final_status = ProposalStatus.EXECUTED if exec_result.success else ProposalStatus.FAILED

        action_orm = self._repo.record_control_action(
            proposal_id=proposal_id,
            zone_id=proposal.zone_id,
            action_name=proposal.proposed_action,
            adapter_name=exec_result.adapter_name,
            execution_status=final_status,
            execution_message=exec_result.message,
        )

        # UC-4 Postcondition & FR24, FR25: Update zone HVAC state & energy runtime tracking
        if final_status == ProposalStatus.EXECUTED:
            from zonesense.domain.rules import EnergyEstimator

            action_state_map = {
                "increase_cooling": "cooling",
                "increase_heating": "heating",
                "increase_ventilation": "ventilating",
                "activate_dehumidifier": "dehumidifying",
                "activate_humidifier": "humidifying",
                "reduce_cooling": "idle",
            }
            new_hvac_state = action_state_map.get(proposal.proposed_action, "ventilating")
            self._repo.update_zone_hvac_state(proposal.zone_id, new_hvac_state)

            zone_orm = self._repo.get_zone(proposal.zone_id)
            if zone_orm is not None:
                latest_energy = self._repo.get_latest_energy_metric(proposal.zone_id)
                new_runtime = (latest_energy.runtime_minutes if latest_energy else 0.0) + 15.0
                new_cycles = (latest_energy.cycle_count if latest_energy else 0) + 1
                est_kwh = EnergyEstimator.estimate_kwh(zone_orm.rated_power_kw, new_runtime)
                waste_flag, waste_reason = EnergyEstimator.detect_waste(
                    runtime_minutes=new_runtime,
                    cycle_count=new_cycles,
                    hvac_state=new_hvac_state,
                )
                self._repo.record_energy_metric(
                    zone_id=proposal.zone_id,
                    runtime_minutes=new_runtime,
                    estimated_kwh=est_kwh,
                    cycle_count=new_cycles,
                    waste_flag=waste_flag,
                    waste_reason=waste_reason,
                )

        self._audit.log(
            event_type="CONTROL_ACTION_EXECUTION",
            user_id=resident_id,
            zone_id=proposal.zone_id,
            action_or_decision=(
                f"{proposal.proposed_action} via {exec_result.adapter_name}"
            ),
            result=f"{final_status.value}: {exec_result.message}",
        )

        return ApprovalOutcome(
            proposal_id=proposal_id,
            decision_id=dec_orm.decision_id,
            decision=DecisionChoice.APPROVED,
            final_status=final_status,
            action_id=action_orm.action_id,
            execution_message=exec_result.message,
        )
