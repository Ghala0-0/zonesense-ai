"""Repository layer: clean data access for all 12 ZoneSense entities (Lab 5 C4 Level 3)."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import desc, func, insert, select
from sqlalchemy.orm import joinedload

from zonesense.data.database import (
    ApprovalDecisionORM,
    BuildingORM,
    ControlActionORM,
    ControlProposalORM,
    Database,
    EnergyMetricORM,
    EnvironmentalAlertORM,
    EnvironmentalSensorORM,
    MaintenanceRecordORM,
    MonitoringZoneORM,
    SensorReadingORM,
    SuppressedRepeatORM,
    SystemEventLogORM,
    ThresholdSettingORM,
    TwinSimulationORM,
    UserORM,
    utc_now,
)
from zonesense.domain.models import (
    DEFAULT_RATED_POWER_KW,
    DEFAULT_REPEAT_INTERVAL_MINUTES,
    MAX_RATED_POWER_KW,
    MAX_REPEAT_INTERVAL_MINUTES,
    MAX_ZONES_PER_BUILDING,
    MIN_RATED_POWER_KW,
    MIN_REPEAT_INTERVAL_MINUTES,
    MeasurementType,
    ProposalStatus,
    SensorAvailability,
    ZoneStatus,
)
from zonesense.domain.rules import DEFAULT_THRESHOLDS, build_rule_from_config


def new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:10].upper()}"


class ZoneSenseRepository:
    """Encapsulates all relational persistence operations for ZoneSense."""

    def __init__(self, db: Database) -> None:
        self.db = db

    # ------------------------------------------------------------------
    # Buildings & Users
    # ------------------------------------------------------------------
    def ensure_building(self, building_id: str, name: str) -> BuildingORM:
        with self.db.session() as session:
            building = session.get(BuildingORM, building_id)
            if building is None:
                building = BuildingORM(building_id=building_id, name=name)
                session.add(building)
                session.commit()
                session.refresh(building)
            return building

    def get_user_by_username(self, username: str) -> UserORM | None:
        with self.db.session() as session:
            return session.scalar(select(UserORM).where(UserORM.username == username))

    def get_user_by_id(self, user_id: str) -> UserORM | None:
        with self.db.session() as session:
            return session.get(UserORM, user_id)

    def create_user(
        self,
        user_id: str,
        username: str,
        full_name: str,
        password_hash: str,
        role: str,
    ) -> UserORM:
        with self.db.session() as session:
            existing = session.scalar(select(UserORM).where(UserORM.username == username))
            if existing is not None:
                return existing
            user = UserORM(
                user_id=user_id,
                username=username,
                full_name=full_name,
                password_hash=password_hash,
                role=role,
            )
            session.add(user)
            session.commit()
            session.refresh(user)
            return user

    def list_users(self) -> list[UserORM]:
        with self.db.session() as session:
            return list(session.scalars(select(UserORM).order_by(UserORM.username)))

    # ------------------------------------------------------------------
    # Zones, Sensors & Thresholds (FR1, FR22, NFR11, NFR12)
    # ------------------------------------------------------------------
    def count_zones(self, building_id: str = "BLDG-01") -> int:
        with self.db.session() as session:
            result = session.scalar(
                select(func.count()).select_from(MonitoringZoneORM).where(
                    MonitoringZoneORM.building_id == building_id
                )
            )
            return int(result or 0)

    def create_zone(
        self,
        zone_id: str,
        name: str,
        floor: str = "Floor 1",
        building_id: str = "BLDG-01",
        rated_power_kw: float = DEFAULT_RATED_POWER_KW,
    ) -> MonitoringZoneORM:
        zone_id = zone_id.strip().upper()
        name = name.strip()
        if not zone_id or not name:
            raise ValueError("Zone ID and name are required.")
        rated_kw = float(rated_power_kw)
        if not (MIN_RATED_POWER_KW <= rated_kw <= MAX_RATED_POWER_KW):
            raise ValueError(
                f"rated_power_kw must be between {MIN_RATED_POWER_KW} and {MAX_RATED_POWER_KW} kW (FR24)."
            )

        with self.db.session() as session:
            count = session.scalar(
                select(func.count()).select_from(MonitoringZoneORM).where(
                    MonitoringZoneORM.building_id == building_id
                )
            )
            if int(count or 0) >= MAX_ZONES_PER_BUILDING:
                raise ValueError(
                    f"Maximum of {MAX_ZONES_PER_BUILDING} monitoring zones per building reached (FR1)."
                )
            if session.get(MonitoringZoneORM, zone_id) is not None:
                raise ValueError(f"Zone ID '{zone_id}' already exists (FR1 requires unique ID).")

            zone = MonitoringZoneORM(
                zone_id=zone_id,
                building_id=building_id,
                name=name,
                floor=floor.strip() or "Floor 1",
                rated_power_kw=round(rated_kw, 2),
                hvac_state="idle",
                status=ZoneStatus.UNAVAILABLE.value,
                updated_at=utc_now(),
            )
            session.add(zone)

            # Provision all 4 environmental sensors and default thresholds
            for mtype in MeasurementType:
                sensor = EnvironmentalSensorORM(
                    sensor_id=f"{zone_id}-{mtype.value.upper()}",
                    zone_id=zone_id,
                    sensor_type=mtype.value,
                    availability_status=SensorAvailability.UNAVAILABLE.value,
                )
                session.add(sensor)

                defaults = DEFAULT_THRESHOLDS[mtype]
                threshold = ThresholdSettingORM(
                    zone_id=zone_id,
                    measurement_type=mtype.value,
                    warning_low=defaults["warning_low"],  # type: ignore[arg-type]
                    warning_high=float(defaults["warning_high"]),  # type: ignore[arg-type]
                    critical_low=defaults["critical_low"],  # type: ignore[arg-type]
                    critical_high=float(defaults["critical_high"]),  # type: ignore[arg-type]
                    repeat_interval_minutes=int(
                        defaults["repeat_interval_minutes"] or DEFAULT_REPEAT_INTERVAL_MINUTES
                    ),
                )
                session.add(threshold)

            session.commit()
            session.refresh(zone)
            return zone

    def update_zone(
        self,
        zone_id: str,
        name: str | None = None,
        floor: str | None = None,
        rated_power_kw: float | None = None,
    ) -> MonitoringZoneORM:
        with self.db.session() as session:
            zone = session.get(MonitoringZoneORM, zone_id)
            if zone is None:
                raise KeyError(f"Zone '{zone_id}' not found.")
            if name is not None and name.strip():
                zone.name = name.strip()
            if floor is not None and floor.strip():
                zone.floor = floor.strip()
            if rated_power_kw is not None:
                kw = float(rated_power_kw)
                if not (MIN_RATED_POWER_KW <= kw <= MAX_RATED_POWER_KW):
                    raise ValueError(
                        f"rated_power_kw must be between {MIN_RATED_POWER_KW} and {MAX_RATED_POWER_KW} kW (FR24)."
                    )
                zone.rated_power_kw = round(kw, 2)
            zone.updated_at = utc_now()
            session.commit()
            session.refresh(zone)
            return zone

    def update_zone_hvac_state(self, zone_id: str, hvac_state: str) -> None:
        with self.db.session() as session:
            zone = session.get(MonitoringZoneORM, zone_id)
            if zone is not None:
                zone.hvac_state = hvac_state.strip().lower()
                zone.updated_at = utc_now()
                session.commit()

    def delete_zone(self, zone_id: str) -> bool:
        with self.db.session() as session:
            zone = session.get(MonitoringZoneORM, zone_id)
            if zone is None:
                return False
            session.delete(zone)
            session.commit()
            return True

    def list_zones(self) -> list[MonitoringZoneORM]:
        with self.db.session() as session:
            stmt = (
                select(MonitoringZoneORM)
                .options(
                    joinedload(MonitoringZoneORM.sensors),
                    joinedload(MonitoringZoneORM.thresholds),
                )
                .order_by(MonitoringZoneORM.zone_id)
            )
            return list(session.scalars(stmt).unique())

    def get_zone(self, zone_id: str) -> MonitoringZoneORM | None:
        with self.db.session() as session:
            stmt = (
                select(MonitoringZoneORM)
                .options(
                    joinedload(MonitoringZoneORM.sensors),
                    joinedload(MonitoringZoneORM.thresholds),
                )
                .where(MonitoringZoneORM.zone_id == zone_id)
            )
            return session.scalars(stmt).unique().first()

    def update_zone_status(self, zone_id: str, status: ZoneStatus) -> None:
        with self.db.session() as session:
            zone = session.get(MonitoringZoneORM, zone_id)
            if zone is not None:
                zone.status = status.value
                zone.updated_at = utc_now()
                session.commit()

    def update_threshold(
        self,
        zone_id: str,
        measurement_type: MeasurementType,
        warning_low: float | None,
        warning_high: float,
        critical_low: float | None,
        critical_high: float,
        repeat_interval_minutes: int,
    ) -> ThresholdSettingORM:
        if not (MIN_REPEAT_INTERVAL_MINUTES <= repeat_interval_minutes <= MAX_REPEAT_INTERVAL_MINUTES):
            raise ValueError(
                f"repeat_interval_minutes must be between {MIN_REPEAT_INTERVAL_MINUTES} and {MAX_REPEAT_INTERVAL_MINUTES} (FR22)."
            )
        # Validate rule invariants using Strategy constructor before saving
        build_rule_from_config(
            measurement=measurement_type,
            warning_low=warning_low,
            warning_high=warning_high,
            critical_low=critical_low,
            critical_high=critical_high,
        )

        with self.db.session() as session:
            setting = session.scalar(
                select(ThresholdSettingORM).where(
                    ThresholdSettingORM.zone_id == zone_id,
                    ThresholdSettingORM.measurement_type == measurement_type.value,
                )
            )
            if setting is None:
                raise KeyError(f"Threshold setting for {zone_id}/{measurement_type.value} not found.")
            setting.warning_low = warning_low
            setting.warning_high = warning_high
            setting.critical_low = critical_low
            setting.critical_high = critical_high
            setting.repeat_interval_minutes = repeat_interval_minutes
            setting.updated_at = utc_now()
            session.commit()
            session.refresh(setting)
            return setting

    def get_thresholds_for_zone(self, zone_id: str) -> list[ThresholdSettingORM]:
        with self.db.session() as session:
            return list(
                session.scalars(
                    select(ThresholdSettingORM).where(ThresholdSettingORM.zone_id == zone_id)
                )
            )

    def get_threshold(self, zone_id: str, measurement_type: MeasurementType) -> ThresholdSettingORM | None:
        with self.db.session() as session:
            return session.scalar(
                select(ThresholdSettingORM).where(
                    ThresholdSettingORM.zone_id == zone_id,
                    ThresholdSettingORM.measurement_type == measurement_type.value,
                )
            )

    # ------------------------------------------------------------------
    # Sensors & Readings (FR2, FR3, NFR3, NFR7, NFR10)
    # ------------------------------------------------------------------
    def store_sensor_reading(
        self,
        zone_id: str,
        sensor_type: MeasurementType,
        value: float,
        timestamp: datetime,
        severity: ZoneStatus,
    ) -> SensorReadingORM:
        with self.db.session() as session:
            sensor = session.scalar(
                select(EnvironmentalSensorORM).where(
                    EnvironmentalSensorORM.zone_id == zone_id,
                    EnvironmentalSensorORM.sensor_type == sensor_type.value,
                )
            )
            if sensor is None:
                raise KeyError(f"Sensor for zone '{zone_id}' and type '{sensor_type.value}' not found.")

            reading = SensorReadingORM(
                reading_id=new_id("RD"),
                sensor_id=sensor.sensor_id,
                zone_id=zone_id,
                sensor_type=sensor_type.value,
                value=float(value),
                timestamp=timestamp,
            )
            session.add(reading)

            # Fresh reading restores sensor availability (NFR3)
            sensor.availability_status = SensorAvailability.AVAILABLE.value
            sensor.last_value = float(value)
            sensor.last_severity = severity.value
            sensor.last_reading_at = timestamp
            sensor.missed_intervals = 0

            session.commit()
            session.refresh(reading)
            return reading

    def mark_sensor_unavailable(
        self, zone_id: str, sensor_type: MeasurementType, missed_intervals: int
    ) -> EnvironmentalSensorORM | None:
        with self.db.session() as session:
            sensor = session.scalar(
                select(EnvironmentalSensorORM).where(
                    EnvironmentalSensorORM.zone_id == zone_id,
                    EnvironmentalSensorORM.sensor_type == sensor_type.value,
                )
            )
            if sensor is None:
                return None
            sensor.availability_status = SensorAvailability.UNAVAILABLE.value
            sensor.missed_intervals = missed_intervals
            # NFR3: stale readings must not be used as current readings
            sensor.last_value = None
            sensor.last_severity = None
            session.commit()
            session.refresh(sensor)
            return sensor

    def update_sensor_severity(
        self, zone_id: str, sensor_type: MeasurementType, severity: ZoneStatus
    ) -> None:
        with self.db.session() as session:
            sensor = session.scalar(
                select(EnvironmentalSensorORM).where(
                    EnvironmentalSensorORM.zone_id == zone_id,
                    EnvironmentalSensorORM.sensor_type == sensor_type.value,
                )
            )
            if sensor is not None and sensor.availability_status == SensorAvailability.AVAILABLE.value:
                sensor.last_severity = severity.value
                session.commit()

    def list_sensors_for_zone(self, zone_id: str) -> list[EnvironmentalSensorORM]:
        with self.db.session() as session:
            return list(
                session.scalars(
                    select(EnvironmentalSensorORM).where(EnvironmentalSensorORM.zone_id == zone_id)
                )
            )

    def list_all_sensors(self) -> list[EnvironmentalSensorORM]:
        with self.db.session() as session:
            return list(session.scalars(select(EnvironmentalSensorORM)))

    def list_recent_readings(
        self,
        zone_id: str,
        sensor_type: MeasurementType | None = None,
        limit: int = 100,
        *,
        since: datetime | None = None,
        until: datetime | None = None,
    ) -> list[SensorReadingORM]:
        with self.db.session() as session:
            stmt = select(SensorReadingORM).where(SensorReadingORM.zone_id == zone_id)
            if sensor_type is not None:
                stmt = stmt.where(SensorReadingORM.sensor_type == sensor_type.value)
            if since is not None:
                stmt = stmt.where(SensorReadingORM.timestamp >= since)
            if until is not None:
                stmt = stmt.where(SensorReadingORM.timestamp <= until)
            stmt = stmt.order_by(desc(SensorReadingORM.timestamp)).limit(limit)
            return list(session.scalars(stmt))

    def seed_demo_reading_history(
        self, zone: MonitoringZoneORM, samples: list[tuple[datetime, dict[str, float]]]
    ) -> None:
        """Store starter history in an empty zone without changing its live state."""
        with self.db.session() as session:
            existing = select(SensorReadingORM.reading_id).where(
                SensorReadingORM.zone_id == zone.zone_id
            ).limit(1)
            if session.scalar(existing) is not None:
                return
            session.execute(insert(SensorReadingORM), [
                dict(reading_id=new_id("RDG"), sensor_id=sensor.sensor_id,
                     zone_id=zone.zone_id, sensor_type=sensor.sensor_type,
                     value=values[sensor.sensor_type], timestamp=timestamp)
                for timestamp, values in samples for sensor in zone.sensors
            ])
            session.commit()

    # ------------------------------------------------------------------
    # Alerts & Suppressed Repeats (FR7, FR8, FR18, FR22)
    # ------------------------------------------------------------------
    def create_alert(
        self,
        zone_id: str,
        measurement: MeasurementType,
        current_reading: float,
        severity: str,
        disposition: str,
        timestamp: datetime,
        priority_score: int = 50,
    ) -> EnvironmentalAlertORM:
        with self.db.session() as session:
            alert = EnvironmentalAlertORM(
                alert_id=new_id("ALT"),
                zone_id=zone_id,
                severity=severity,
                priority_score=int(priority_score),
                abnormal_measurement=measurement.value,
                current_reading=float(current_reading),
                disposition=disposition,
                timestamp=timestamp,
            )
            session.add(alert)
            session.commit()
            session.refresh(alert)
            return alert

    def create_suppressed_repeat(
        self,
        alert_id: str,
        zone_id: str,
        measurement: MeasurementType,
        severity: str,
        reading: float,
        timestamp: datetime,
    ) -> SuppressedRepeatORM:
        with self.db.session() as session:
            repeat = SuppressedRepeatORM(
                repeat_id=new_id("SUP"),
                alert_id=alert_id,
                zone_id=zone_id,
                measurement=measurement.value,
                severity=severity,
                reading=float(reading),
                timestamp=timestamp,
            )
            session.add(repeat)
            session.commit()
            session.refresh(repeat)
            return repeat

    def list_alerts(
        self,
        zone_id: str | None = None,
        limit: int = 100,
        since_months: int = 12,
    ) -> list[EnvironmentalAlertORM]:
        cutoff = utc_now() - timedelta(days=30 * since_months)
        with self.db.session() as session:
            stmt = (
                select(EnvironmentalAlertORM)
                .options(
                    joinedload(EnvironmentalAlertORM.zone),
                    joinedload(EnvironmentalAlertORM.suppressed_repeats),
                    joinedload(EnvironmentalAlertORM.proposal).joinedload(
                        ControlProposalORM.decision
                    ),
                    joinedload(EnvironmentalAlertORM.proposal).joinedload(
                        ControlProposalORM.control_action
                    ),
                    joinedload(EnvironmentalAlertORM.maintenance_records),
                )
                .where(EnvironmentalAlertORM.timestamp >= cutoff)
            )
            if zone_id:
                stmt = stmt.where(EnvironmentalAlertORM.zone_id == zone_id)
            stmt = stmt.order_by(desc(EnvironmentalAlertORM.timestamp)).limit(limit)
            return list(session.scalars(stmt).unique())

    def get_alert(self, alert_id: str) -> EnvironmentalAlertORM | None:
        with self.db.session() as session:
            stmt = (
                select(EnvironmentalAlertORM)
                .options(
                    joinedload(EnvironmentalAlertORM.zone),
                    joinedload(EnvironmentalAlertORM.suppressed_repeats),
                    joinedload(EnvironmentalAlertORM.proposal).joinedload(
                        ControlProposalORM.decision
                    ),
                    joinedload(EnvironmentalAlertORM.proposal).joinedload(
                        ControlProposalORM.control_action
                    ),
                    joinedload(EnvironmentalAlertORM.maintenance_records),
                )
                .where(EnvironmentalAlertORM.alert_id == alert_id)
            )
            return session.scalars(stmt).unique().first()

    # ------------------------------------------------------------------
    # Control Proposals, Decisions & Actions (FR9-FR14, FR18, FR27)
    # ------------------------------------------------------------------
    def create_proposal(
        self,
        alert_id: str,
        zone_id: str,
        proposed_action: str,
        description: str,
        rationale: str = "",
        expected_recovery: str = "",
        est_kwh_impact: float = 0.0,
    ) -> ControlProposalORM:
        with self.db.session() as session:
            proposal = ControlProposalORM(
                proposal_id=new_id("PROP"),
                alert_id=alert_id,
                zone_id=zone_id,
                proposed_action=proposed_action,
                description=description,
                rationale=rationale,
                expected_recovery=expected_recovery,
                est_kwh_impact=round(float(est_kwh_impact), 2),
                status=ProposalStatus.PROPOSED.value,
                created_at=utc_now(),
            )
            session.add(proposal)
            session.commit()
            session.refresh(proposal)
            return proposal

    def get_proposal(self, proposal_id: str) -> ControlProposalORM | None:
        with self.db.session() as session:
            stmt = (
                select(ControlProposalORM)
                .options(
                    joinedload(ControlProposalORM.alert),
                    joinedload(ControlProposalORM.decision),
                    joinedload(ControlProposalORM.control_action),
                )
                .where(ControlProposalORM.proposal_id == proposal_id)
            )
            return session.scalars(stmt).unique().first()

    def list_proposals(
        self,
        zone_id: str | None = None,
        status: str | None = None,
        limit: int = 100,
    ) -> list[ControlProposalORM]:
        with self.db.session() as session:
            stmt = select(ControlProposalORM).options(
                joinedload(ControlProposalORM.alert),
                joinedload(ControlProposalORM.decision),
                joinedload(ControlProposalORM.control_action),
            )
            if zone_id:
                stmt = stmt.where(ControlProposalORM.zone_id == zone_id)
            if status:
                stmt = stmt.where(ControlProposalORM.status == status)
            stmt = stmt.order_by(desc(ControlProposalORM.created_at)).limit(limit)
            return list(session.scalars(stmt).unique())

    def record_decision(
        self,
        proposal_id: str,
        resident_id: str,
        decision: str,
        new_status: ProposalStatus,
        notes: str = "",
    ) -> ApprovalDecisionORM:
        with self.db.session() as session:
            proposal = session.get(ControlProposalORM, proposal_id)
            if proposal is None:
                raise KeyError(f"Proposal '{proposal_id}' not found.")
            if proposal.status != ProposalStatus.PROPOSED.value:
                raise ValueError(
                    f"Proposal '{proposal_id}' is already in state '{proposal.status}' and cannot be decided again."
                )

            record = ApprovalDecisionORM(
                decision_id=new_id("DEC"),
                proposal_id=proposal_id,
                resident_id=resident_id,
                decision=decision,
                notes=notes.strip(),
                timestamp=utc_now(),
            )
            proposal.status = new_status.value
            session.add(record)
            session.commit()
            session.refresh(record)
            return record

    def update_proposal_status(self, proposal_id: str, status: ProposalStatus) -> None:
        with self.db.session() as session:
            proposal = session.get(ControlProposalORM, proposal_id)
            if proposal is not None:
                proposal.status = status.value
                session.commit()

    def record_control_action(
        self,
        proposal_id: str,
        zone_id: str,
        action_name: str,
        adapter_name: str,
        execution_status: ProposalStatus,
        execution_message: str,
    ) -> ControlActionORM:
        with self.db.session() as session:
            proposal = session.get(ControlProposalORM, proposal_id)
            if proposal is None:
                raise KeyError(f"Proposal '{proposal_id}' not found.")
            action = ControlActionORM(
                action_id=new_id("ACT"),
                proposal_id=proposal_id,
                zone_id=zone_id,
                action_name=action_name,
                adapter_name=adapter_name,
                execution_status=execution_status.value,
                execution_message=execution_message,
                timestamp=utc_now(),
            )
            proposal.status = execution_status.value
            session.add(action)
            session.commit()
            session.refresh(action)
            return action

    # ------------------------------------------------------------------
    # Maintenance Records (FR16, FR17, FR18)
    # ------------------------------------------------------------------
    def create_maintenance_record(
        self,
        alert_id: str,
        zone_id: str,
        technician_id: str,
        work_performed: str,
        status: str,
        resolved: bool,
    ) -> MaintenanceRecordORM:
        with self.db.session() as session:
            record = MaintenanceRecordORM(
                record_id=new_id("MNT"),
                alert_id=alert_id,
                zone_id=zone_id,
                technician_id=technician_id,
                work_performed=work_performed.strip(),
                status=status,
                resolved=bool(resolved),
                timestamp=utc_now(),
            )
            session.add(record)
            session.commit()
            session.refresh(record)
            return record

    def list_maintenance_records(
        self,
        zone_id: str | None = None,
        limit: int = 100,
    ) -> list[MaintenanceRecordORM]:
        with self.db.session() as session:
            stmt = select(MaintenanceRecordORM)
            if zone_id:
                stmt = stmt.where(MaintenanceRecordORM.zone_id == zone_id)
            stmt = stmt.order_by(desc(MaintenanceRecordORM.timestamp)).limit(limit)
            return list(session.scalars(stmt))

    # ------------------------------------------------------------------
    # System Event Audit Log (NFR6, FR18)
    # ------------------------------------------------------------------
    def create_audit_event(
        self,
        event_type: str,
        action_or_decision: str,
        result: str,
        user_id: str | None = None,
        zone_id: str | None = None,
    ) -> SystemEventLogORM:
        with self.db.session() as session:
            event = SystemEventLogORM(
                event_id=new_id("AUD"),
                event_type=event_type,
                user_id=user_id,
                zone_id=zone_id,
                action_or_decision=action_or_decision,
                result=result,
                timestamp=utc_now(),
            )
            session.add(event)
            session.commit()
            session.refresh(event)
            return event

    def list_audit_events(
        self,
        zone_id: str | None = None,
        limit: int = 150,
    ) -> list[SystemEventLogORM]:
        with self.db.session() as session:
            stmt = select(SystemEventLogORM)
            if zone_id:
                stmt = stmt.where(SystemEventLogORM.zone_id == zone_id)
            stmt = stmt.order_by(desc(SystemEventLogORM.timestamp)).limit(limit)
            return list(session.scalars(stmt))

    # ------------------------------------------------------------------
    # Energy Efficiency Metrics (FR24) & Isolated Twin Simulations (FR29, NFR14)
    # ------------------------------------------------------------------
    def count_sensor_readings(self) -> int:
        with self.db.session() as session:
            res = session.scalar(select(func.count()).select_from(SensorReadingORM))
            return int(res or 0)

    def record_energy_metric(
        self,
        zone_id: str,
        runtime_minutes: float,
        estimated_kwh: float,
        cycle_count: int = 1,
        waste_flag: bool = False,
        waste_reason: str = "",
        recorded_at: datetime | None = None,
    ) -> EnergyMetricORM:
        with self.db.session() as session:
            metric = EnergyMetricORM(
                metric_id=new_id("ENG"),
                zone_id=zone_id,
                runtime_minutes=round(float(runtime_minutes), 1),
                estimated_kwh=round(float(estimated_kwh), 2),
                cycle_count=int(cycle_count),
                waste_flag=bool(waste_flag),
                waste_reason=waste_reason.strip(),
                recorded_at=recorded_at or utc_now(),
            )
            session.add(metric)
            session.commit()
            session.refresh(metric)
            return metric

    def list_energy_metrics(
        self,
        zone_id: str | None = None,
        limit: int = 100,
        since_months: int = 12,
    ) -> list[EnergyMetricORM]:
        cutoff = utc_now() - timedelta(days=30 * since_months)
        with self.db.session() as session:
            stmt = select(EnergyMetricORM).where(EnergyMetricORM.recorded_at >= cutoff)
            if zone_id:
                stmt = stmt.where(EnergyMetricORM.zone_id == zone_id)
            stmt = stmt.order_by(desc(EnergyMetricORM.recorded_at)).limit(limit)
            return list(session.scalars(stmt))

    def get_latest_energy_metric(self, zone_id: str) -> EnergyMetricORM | None:
        with self.db.session() as session:
            stmt = (
                select(EnergyMetricORM)
                .where(EnergyMetricORM.zone_id == zone_id)
                .order_by(desc(EnergyMetricORM.recorded_at))
                .limit(1)
            )
            return session.scalars(stmt).first()

    def record_twin_simulation(
        self,
        zone_id: str,
        user_id: str,
        scenario_json: str,
        projected_status: str,
        projected_kwh: float,
        kwh_delta: float,
    ) -> TwinSimulationORM:
        with self.db.session() as session:
            sim = TwinSimulationORM(
                simulation_id=new_id("SIM"),
                zone_id=zone_id,
                user_id=user_id,
                scenario_json=scenario_json,
                projected_status=projected_status,
                projected_kwh=round(float(projected_kwh), 2),
                kwh_delta=round(float(kwh_delta), 2),
                created_at=utc_now(),
            )
            session.add(sim)
            session.commit()
            session.refresh(sim)
            return sim

    def list_twin_simulations(
        self,
        zone_id: str | None = None,
        limit: int = 50,
    ) -> list[TwinSimulationORM]:
        with self.db.session() as session:
            stmt = select(TwinSimulationORM)
            if zone_id:
                stmt = stmt.where(TwinSimulationORM.zone_id == zone_id)
            stmt = stmt.order_by(desc(TwinSimulationORM.created_at)).limit(limit)
            return list(session.scalars(stmt))
