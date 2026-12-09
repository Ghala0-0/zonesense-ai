"""Simulated Environmental Sensors external system for prototype operation (Lab 1 & Lab 5)."""

from __future__ import annotations

import csv
import logging
import random
import threading
from datetime import datetime, timedelta
from pathlib import Path

from zonesense.application.sensor_ingestion_service import SensorIngestionService
from zonesense.data.repository import ZoneSenseRepository
from zonesense.domain.models import MeasurementType, SensorAvailability, utc_now

logger = logging.getLogger(__name__)
DEMO_HISTORY = Path(__file__).resolve().parents[1] / "data" / "demo_sensor_history.csv"


class SimulatedSensorGateway:
    """
    Simulates periodic environmental sensor readings (<= 60s per FR2) across configured zones.
    Respects sensors manually paused to demonstrate NFR3 (unavailable after 3 missed intervals).
    """

    NORMAL_RANGES: dict[MeasurementType, tuple[float, float]] = {
        MeasurementType.TEMPERATURE: (21.2, 24.4),
        MeasurementType.CO2: (460.0, 740.0),
        MeasurementType.HUMIDITY: (38.0, 52.0),
        MeasurementType.SOUND_LEVEL: (38.0, 58.0),
    }

    def __init__(
        self,
        repo: ZoneSenseRepository,
        ingestion_service: SensorIngestionService,
        interval_seconds: int = 15,
    ) -> None:
        self._repo = repo
        self._ingestion = ingestion_service
        self._interval = max(5, min(60, interval_seconds))
        self._paused_sensors: set[tuple[str, MeasurementType]] = set()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    def pause_sensor(self, zone_id: str, sensor_type: MeasurementType) -> None:
        self._paused_sensors.add((zone_id.upper(), sensor_type))

    def resume_sensor(self, zone_id: str, sensor_type: MeasurementType) -> None:
        self._paused_sensors.discard((zone_id.upper(), sensor_type))

    def emit_normal_tick(self, now: datetime | None = None) -> int:
        """Emit one fresh normal reading for every non-paused sensor across all zones."""
        ts = now or utc_now()
        count = 0
        for zone in self._repo.list_zones():
            for mtype in MeasurementType:
                if (zone.zone_id, mtype) in self._paused_sensors:
                    continue
                low, high = self.NORMAL_RANGES[mtype]
                value = round(random.uniform(low, high), 1)
                try:
                    self._ingestion.ingest_reading(
                        zone_id=zone.zone_id,
                        sensor_type=mtype.value,
                        value=value,
                        timestamp=ts,
                    )
                    count += 1
                except Exception as exc:  # noqa: BLE001
                    logger.warning(
                        "Simulator failed reading for %s/%s: %s",
                        zone.zone_id,
                        mtype.value,
                        exc,
                    )
        self._ingestion.check_sensor_availability(now=ts)
        return count

    def seed_initial_readings(self) -> None:
        """Populate realistic initial readings on first startup so the dashboard is immediately alive."""
        ts = utc_now()
        zones = self._repo.list_zones()
        with DEMO_HISTORY.open(encoding="utf-8", newline="") as source:
            samples = list(csv.DictReader(source))
        for idx, zone in enumerate(zones):
            # Skip if already has available sensors
            if any(s.availability_status == SensorAvailability.AVAILABLE.value for s in zone.sensors):
                continue
            history = []
            for row in samples:
                minutes_ago = int(row["minutes_ago"])
                values = {mtype.value: float(row[mtype.value]) for mtype in MeasurementType}
                values["temperature"] += idx * 0.2
                values["co2"] += idx * 13
                values["humidity"] += idx * 0.8
                values["sound_level"] += idx * 0.7
                if zone.zone_id == "Z02":
                    values["co2"] += 940 - 52 * minutes_ago
                elif zone.zone_id == "Z04":
                    values["temperature"] += 3.4 - 0.25 * minutes_ago
                elif zone.zone_id == "Z05":
                    values["sound_level"] += 19 - 1.1 * minutes_ago
                history.append((ts - timedelta(minutes=minutes_ago), values))
            self._repo.seed_demo_reading_history(zone, history)

            for mtype in MeasurementType:
                val = round(history[-1][1][mtype.value], 1)
                # Seed two realistic demo incidents on startup:
                # Z02 elevated CO2 (critical -> triggers controllable HVAC proposal)
                # Z04 elevated temperature (warning -> triggers controllable HVAC proposal)
                if zone.zone_id == "Z02" and mtype == MeasurementType.CO2:
                    val = 1620.0
                elif zone.zone_id == "Z04" and mtype == MeasurementType.TEMPERATURE:
                    val = 27.6
                elif zone.zone_id == "Z05" and mtype == MeasurementType.SOUND_LEVEL:
                    val = 76.5
                self._ingestion.ingest_reading(
                    zone_id=zone.zone_id,
                    sensor_type=mtype.value,
                    value=val,
                    timestamp=ts,
                )

    def start_background(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()

        def _loop() -> None:
            while not self._stop_event.wait(self._interval):
                try:
                    self.emit_normal_tick()
                except Exception as exc:  # noqa: BLE001
                    logger.warning("Background simulator tick error: %s", exc)

        self._thread = threading.Thread(target=_loop, name="ZoneSense-Simulator", daemon=True)
        self._thread.start()

    def stop_background(self) -> None:
        self._stop_event.set()
