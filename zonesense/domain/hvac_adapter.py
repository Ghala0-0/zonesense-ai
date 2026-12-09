"""Adapter Pattern: HVAC control integration (Lab 5 Pattern 3, FR9-FR13)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass(frozen=True)
class HVACExecutionResult:
    success: bool
    message: str
    adapter_name: str


class HVACController(ABC):
    """Target interface used by ApprovalService so vendor APIs never leak into approval logic."""

    @abstractmethod
    def send_command(self, zone_id: str, action: str) -> HVACExecutionResult:
        """Send an approved HVAC command for the given zone and return execution result."""


class VendorHVACApi:
    """Simulated third-party vendor HVAC API with an incompatible method signature (Lab 5)."""

    def __init__(self, fail_next: bool = False) -> None:
        self.fail_next = fail_next

    def set_setpoint(self, zone_code: int, parameter: str, value: float) -> dict[str, object]:
        if self.fail_next:
            self.fail_next = False
            return {"zone": zone_code, "param": parameter, "value": value, "ack": False}
        return {"zone": zone_code, "param": parameter, "value": value, "ack": True}


class VendorHVACAdapter(HVACController):
    """Adapter wrapping VendorHVACApi behind the ZoneSense HVACController interface."""

    ACTIONS: dict[str, tuple[str, float]] = {
        "increase_ventilation": ("fan_speed", 80.0),
        "increase_cooling": ("temp_setpoint", 21.0),
        "increase_heating": ("temp_setpoint", 23.0),
        "reduce_cooling": ("temp_setpoint", 24.0),
        "activate_dehumidifier": ("humidity_setpoint", 45.0),
        "activate_humidifier": ("humidity_setpoint", 45.0),
    }

    def __init__(self, api: VendorHVACApi | None = None) -> None:
        self._api = api or VendorHVACApi()

    @staticmethod
    def _extract_zone_code(zone_id: str) -> int:
        digits = "".join(ch for ch in zone_id if ch.isdigit())
        return int(digits) if digits else 1

    def send_command(self, zone_id: str, action: str) -> HVACExecutionResult:
        if action not in self.ACTIONS:
            return HVACExecutionResult(
                success=False,
                message=f"Unsupported vendor HVAC action: '{action}'",
                adapter_name="VendorHVACAdapter",
            )
        param, value = self.ACTIONS[action]
        response = self._api.set_setpoint(self._extract_zone_code(zone_id), param, value)
        ack = bool(response.get("ack", False))
        return HVACExecutionResult(
            success=ack,
            message=f"vendor ack={ack} ({param}={value})",
            adapter_name="VendorHVACAdapter",
        )


class SimulatedHVACAdapter(HVACController):
    """Prototype adapter simulating HVAC execution without physical equipment (Lab 1 & Lab 5)."""

    def __init__(self, simulate_failure: bool = False) -> None:
        self.simulate_failure = simulate_failure

    def send_command(self, zone_id: str, action: str) -> HVACExecutionResult:
        if self.simulate_failure:
            return HVACExecutionResult(
                success=False,
                message=f"simulated failure executing '{action}' on {zone_id}",
                adapter_name="SimulatedHVACAdapter",
            )
        return HVACExecutionResult(
            success=True,
            message=f"simulated '{action}' applied to {zone_id}",
            adapter_name="SimulatedHVACAdapter",
        )
