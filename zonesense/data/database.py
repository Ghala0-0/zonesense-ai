"""SQLAlchemy relational schema matching Lab 4 Domain Model (12 entities) & FR3/FR18/NFR7."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    create_engine,
)
from sqlalchemy.orm import (
    DeclarativeBase,
    Mapped,
    Session,
    mapped_column,
    relationship,
    sessionmaker,
)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class BuildingORM(Base):
    __tablename__ = "buildings"

    building_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)

    zones: Mapped[list[MonitoringZoneORM]] = relationship(
        back_populates="building", cascade="all, delete-orphan"
    )


class MonitoringZoneORM(Base):
    __tablename__ = "monitoring_zones"

    zone_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    building_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("buildings.building_id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    floor: Mapped[str] = mapped_column(String(32), default="Floor 1", nullable=False)
    rated_power_kw: Mapped[float] = mapped_column(Float, default=3.5, nullable=False)
    hvac_state: Mapped[str] = mapped_column(String(32), default="idle", nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="unavailable", nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)

    building: Mapped[BuildingORM] = relationship(back_populates="zones")
    sensors: Mapped[list[EnvironmentalSensorORM]] = relationship(
        back_populates="zone", cascade="all, delete-orphan"
    )
    thresholds: Mapped[list[ThresholdSettingORM]] = relationship(
        back_populates="zone", cascade="all, delete-orphan"
    )
    alerts: Mapped[list[EnvironmentalAlertORM]] = relationship(
        back_populates="zone", cascade="all, delete-orphan"
    )
    energy_metrics: Mapped[list[EnergyMetricORM]] = relationship(
        back_populates="zone", cascade="all, delete-orphan"
    )
    twin_simulations: Mapped[list[TwinSimulationORM]] = relationship(
        back_populates="zone", cascade="all, delete-orphan"
    )


class EnvironmentalSensorORM(Base):
    __tablename__ = "environmental_sensors"
    __table_args__ = (
        UniqueConstraint("zone_id", "sensor_type", name="uq_zone_sensor_type"),
    )

    sensor_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    zone_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("monitoring_zones.zone_id", ondelete="CASCADE"), nullable=False
    )
    sensor_type: Mapped[str] = mapped_column(String(24), nullable=False)
    availability_status: Mapped[str] = mapped_column(String(20), default="unavailable", nullable=False)
    last_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    last_severity: Mapped[str | None] = mapped_column(String(20), nullable=True)
    last_reading_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    missed_intervals: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    zone: Mapped[MonitoringZoneORM] = relationship(back_populates="sensors")
    readings: Mapped[list[SensorReadingORM]] = relationship(
        back_populates="sensor", cascade="all, delete-orphan"
    )


class SensorReadingORM(Base):
    """Stores 100% of readings with all 4 required attributes (FR3, NFR7, NFR10)."""

    __tablename__ = "sensor_readings"
    __table_args__ = (
        Index("ix_readings_zone_type_ts", "zone_id", "sensor_type", "timestamp"),
    )

    reading_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    sensor_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("environmental_sensors.sensor_id", ondelete="CASCADE"), nullable=False
    )
    zone_id: Mapped[str] = mapped_column(String(32), nullable=False)
    sensor_type: Mapped[str] = mapped_column(String(24), nullable=False)
    value: Mapped[float] = mapped_column(Float, nullable=False)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    sensor: Mapped[EnvironmentalSensorORM] = relationship(back_populates="readings")


class ThresholdSettingORM(Base):
    """Configurable thresholds and FR22 repeat-alert interval (1..60 min, default 10)."""

    __tablename__ = "threshold_settings"
    __table_args__ = (
        UniqueConstraint("zone_id", "measurement_type", name="uq_zone_measurement_threshold"),
        CheckConstraint(
            "repeat_interval_minutes >= 1 AND repeat_interval_minutes <= 60",
            name="ck_repeat_interval_1_60",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    zone_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("monitoring_zones.zone_id", ondelete="CASCADE"), nullable=False
    )
    measurement_type: Mapped[str] = mapped_column(String(24), nullable=False)
    warning_low: Mapped[float | None] = mapped_column(Float, nullable=True)
    warning_high: Mapped[float] = mapped_column(Float, nullable=False)
    critical_low: Mapped[float | None] = mapped_column(Float, nullable=True)
    critical_high: Mapped[float] = mapped_column(Float, nullable=False)
    repeat_interval_minutes: Mapped[int] = mapped_column(Integer, default=10, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)

    zone: Mapped[MonitoringZoneORM] = relationship(back_populates="thresholds")


class UserORM(Base):
    """Authenticated users with hashed passwords only (FR20, FR21, NFR4, NFR5, NFR13)."""

    __tablename__ = "users"

    user_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    full_name: Mapped[str] = mapped_column(String(120), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(256), nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class EnvironmentalAlertORM(Base):
    """Alert history record for displayed alerts (FR7, FR8, FR18, FR22)."""

    __tablename__ = "environmental_alerts"
    __table_args__ = (Index("ix_alerts_zone_ts", "zone_id", "timestamp"),)

    alert_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    zone_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("monitoring_zones.zone_id", ondelete="CASCADE"), nullable=False
    )
    severity: Mapped[str] = mapped_column(String(20), nullable=False)
    priority_score: Mapped[int] = mapped_column(Integer, default=50, nullable=False)
    abnormal_measurement: Mapped[str] = mapped_column(String(24), nullable=False)
    current_reading: Mapped[float] = mapped_column(Float, nullable=False)
    disposition: Mapped[str] = mapped_column(String(24), default="alert_shown", nullable=False)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)

    zone: Mapped[MonitoringZoneORM] = relationship(back_populates="alerts")
    suppressed_repeats: Mapped[list[SuppressedRepeatORM]] = relationship(
        back_populates="alert", cascade="all, delete-orphan"
    )
    proposal: Mapped[ControlProposalORM | None] = relationship(
        back_populates="alert", uselist=False, cascade="all, delete-orphan"
    )
    maintenance_records: Mapped[list[MaintenanceRecordORM]] = relationship(
        back_populates="alert", cascade="all, delete-orphan"
    )


class SuppressedRepeatORM(Base):
    """Stores repeats suppressed under FR22 so 100% of violations are preserved in history."""

    __tablename__ = "suppressed_repeats"

    repeat_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    alert_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("environmental_alerts.alert_id", ondelete="CASCADE"), nullable=False
    )
    zone_id: Mapped[str] = mapped_column(String(32), nullable=False)
    measurement: Mapped[str] = mapped_column(String(24), nullable=False)
    severity: Mapped[str] = mapped_column(String(20), nullable=False)
    reading: Mapped[float] = mapped_column(Float, nullable=False)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)

    alert: Mapped[EnvironmentalAlertORM] = relationship(back_populates="suppressed_repeats")


class ControlProposalORM(Base):
    """Proposed HVAC control action awaiting explicit Building Resident approval (FR9-FR13, FR27)."""

    __tablename__ = "control_proposals"

    proposal_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    alert_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("environmental_alerts.alert_id", ondelete="CASCADE"), nullable=False, unique=True
    )
    zone_id: Mapped[str] = mapped_column(String(32), nullable=False)
    proposed_action: Mapped[str] = mapped_column(String(64), nullable=False)
    description: Mapped[str] = mapped_column(String(256), nullable=False)
    rationale: Mapped[str] = mapped_column(Text, default="", nullable=False)
    expected_recovery: Mapped[str] = mapped_column(String(256), default="", nullable=False)
    est_kwh_impact: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="Proposed", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)

    alert: Mapped[EnvironmentalAlertORM] = relationship(back_populates="proposal")
    decision: Mapped[ApprovalDecisionORM | None] = relationship(
        back_populates="proposal", uselist=False, cascade="all, delete-orphan"
    )
    control_action: Mapped[ControlActionORM | None] = relationship(
        back_populates="proposal", uselist=False, cascade="all, delete-orphan"
    )


class ApprovalDecisionORM(Base):
    """Building Resident approval or rejection record (FR10, FR11, FR13, FR14)."""

    __tablename__ = "approval_decisions"

    decision_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    proposal_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("control_proposals.proposal_id", ondelete="CASCADE"), nullable=False, unique=True
    )
    resident_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=False
    )
    decision: Mapped[str] = mapped_column(String(20), nullable=False)
    notes: Mapped[str] = mapped_column(Text, default="", nullable=False)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)

    proposal: Mapped[ControlProposalORM] = relationship(back_populates="decision")


class ControlActionORM(Base):
    """Executed HVAC control action created strictly after recorded approval (FR10, FR12, FR18)."""

    __tablename__ = "control_actions"

    action_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    proposal_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("control_proposals.proposal_id", ondelete="CASCADE"), nullable=False, unique=True
    )
    zone_id: Mapped[str] = mapped_column(String(32), nullable=False)
    action_name: Mapped[str] = mapped_column(String(64), nullable=False)
    adapter_name: Mapped[str] = mapped_column(String(64), nullable=False)
    execution_status: Mapped[str] = mapped_column(String(24), nullable=False)
    execution_message: Mapped[str] = mapped_column(String(256), nullable=False)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)

    proposal: Mapped[ControlProposalORM] = relationship(back_populates="control_action")


class MaintenanceRecordORM(Base):
    """Maintenance activity documented by HVAC Maintenance Technician (FR16, FR17, FR18)."""

    __tablename__ = "maintenance_records"

    record_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    alert_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("environmental_alerts.alert_id", ondelete="CASCADE"), nullable=False
    )
    zone_id: Mapped[str] = mapped_column(String(32), nullable=False)
    technician_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=False
    )
    work_performed: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    resolved: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)

    alert: Mapped[EnvironmentalAlertORM] = relationship(back_populates="maintenance_records")


class SystemEventLogORM(Base):
    """Immutable audit log for alerts, decisions, actions, and maintenance (NFR6, FR18)."""

    __tablename__ = "system_event_logs"
    __table_args__ = (Index("ix_audit_timestamp", "timestamp"),)

    event_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    user_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    zone_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    action_or_decision: Mapped[str] = mapped_column(String(256), nullable=False)
    result: Mapped[str] = mapped_column(String(256), nullable=False)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class EnergyMetricORM(Base):
    """Hourly per-zone HVAC runtime, estimated kWh consumption, and waste flags (FR24)."""

    __tablename__ = "energy_metrics"
    __table_args__ = (Index("ix_energy_zone_recorded", "zone_id", "recorded_at"),)

    metric_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    zone_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("monitoring_zones.zone_id", ondelete="CASCADE"), nullable=False
    )
    runtime_minutes: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    estimated_kwh: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    cycle_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    waste_flag: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    waste_reason: Mapped[str] = mapped_column(String(256), default="", nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)

    zone: Mapped[MonitoringZoneORM] = relationship(back_populates="energy_metrics")


class TwinSimulationORM(Base):
    """Isolated sandbox table for 2D digital twin what-if simulations (FR29, NFR14)."""

    __tablename__ = "twin_simulations"
    __table_args__ = (Index("ix_sim_zone_created", "zone_id", "created_at"),)

    simulation_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    zone_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("monitoring_zones.zone_id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=False
    )
    scenario_json: Mapped[str] = mapped_column(Text, nullable=False)
    projected_status: Mapped[str] = mapped_column(String(20), nullable=False)
    projected_kwh: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    kwh_delta: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)

    zone: Mapped[MonitoringZoneORM] = relationship(back_populates="twin_simulations")


class Database:
    """Engine & session factory supporting PostgreSQL (with TLS) and SQLite."""

    def __init__(self, database_url: str) -> None:
        connect_args: dict[str, object] = {}
        if database_url.startswith("sqlite"):
            connect_args["check_same_thread"] = False
        self.engine = create_engine(
            database_url,
            echo=False,
            future=True,
            connect_args=connect_args,
            pool_pre_ping=True,
        )
        self.SessionLocal = sessionmaker(
            bind=self.engine,
            autoflush=False,
            autocommit=False,
            expire_on_commit=False,
            class_=Session,
        )

    def create_tables(self) -> None:
        Base.metadata.create_all(self.engine)
        self._apply_additive_migrations()

    def _apply_additive_migrations(self) -> None:
        """Safely add newly introduced SRS columns to pre-existing local databases."""
        from sqlalchemy import inspect, text

        insp = inspect(self.engine)
        additions = [
            ("monitoring_zones", "rated_power_kw", "FLOAT DEFAULT 3.5 NOT NULL"),
            ("monitoring_zones", "hvac_state", "VARCHAR(32) DEFAULT 'idle' NOT NULL"),
            ("environmental_alerts", "priority_score", "INTEGER DEFAULT 50 NOT NULL"),
            ("control_proposals", "rationale", "TEXT DEFAULT '' NOT NULL"),
            ("control_proposals", "expected_recovery", "VARCHAR(256) DEFAULT '' NOT NULL"),
            ("control_proposals", "est_kwh_impact", "FLOAT DEFAULT 0.0 NOT NULL"),
        ]
        with self.engine.begin() as conn:
            for table_name, col_name, col_def in additions:
                if not insp.has_table(table_name):
                    continue
                existing_cols = {c["name"] for c in insp.get_columns(table_name)}
                if col_name not in existing_cols:
                    conn.execute(text(f"ALTER TABLE {table_name} ADD COLUMN {col_name} {col_def}"))

    def session(self) -> Session:
        return self.SessionLocal()
