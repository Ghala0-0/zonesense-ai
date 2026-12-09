"""REST API Controllers (Flask Blueprint) implementing UC-1 through UC-6 (Lab 5 C4 Level 3)."""

from __future__ import annotations

from flask import Blueprint, abort, current_app, g, jsonify, redirect, render_template, request, session, url_for

from zonesense.data.database import (
    ControlProposalORM,
    EnvironmentalAlertORM,
    MonitoringZoneORM,
)
from zonesense.domain.models import (
    MAX_ZONES_PER_BUILDING,
    MEASUREMENT_UNITS,
    DecisionChoice,
    MeasurementType,
    UserRole,
    utc_now,
)
from zonesense.presentation.auth import (
    issue_auth_token,
    require_auth,
    require_sensor_gateway_or_resident,
    resolve_authenticated_user,
    verify_password,
)

web_bp = Blueprint("web", __name__)
api_bp = Blueprint("api", __name__, url_prefix="/api")
DASHBOARD_VIEWS = {"monitoring", "insights", "twin", "alerts", "maintenance", "config", "audit"}


def _services() -> dict[str, object]:
    return current_app.extensions["zonesense"]


def _serialize_zone(
    zone: MonitoringZoneORM,
    energy: dict[str, object] | None = None,
    priority_score: int = 0,
    priority_rank: int | None = None,
) -> dict[str, object]:
    sensor_order = [m.value for m in MeasurementType]
    sensors_by_type = {s.sensor_type: s for s in zone.sensors}
    thresholds_by_type = {t.measurement_type: t for t in zone.thresholds}

    sensors_payload = []
    for stype in sensor_order:
        s = sensors_by_type.get(stype)
        t = thresholds_by_type.get(stype)
        if s is None:
            continue
        mtype = MeasurementType(stype)
        sensors_payload.append(
            {
                "sensor_id": s.sensor_id,
                "sensor_type": s.sensor_type,
                "unit": MEASUREMENT_UNITS[mtype],
                "availability_status": s.availability_status,
                "last_value": s.last_value,
                "last_severity": s.last_severity,
                "last_reading_at": s.last_reading_at.isoformat() if s.last_reading_at else None,
                "missed_intervals": s.missed_intervals,
                "threshold": (
                    {
                        "warning_low": t.warning_low,
                        "warning_high": t.warning_high,
                        "critical_low": t.critical_low,
                        "critical_high": t.critical_high,
                        "repeat_interval_minutes": t.repeat_interval_minutes,
                    }
                    if t
                    else None
                ),
            }
        )

    return {
        "zone_id": zone.zone_id,
        "building_id": zone.building_id,
        "name": zone.name,
        "floor": zone.floor,
        "rated_power_kw": zone.rated_power_kw,
        "hvac_state": zone.hvac_state,
        "status": zone.status,
        "priority_score": priority_score,
        "priority_rank": priority_rank,
        "energy": energy
        or {
            "estimated_kwh": 0.0,
            "runtime_minutes": 0.0,
            "cycle_count": 0,
            "waste_flag": False,
            "waste_reason": "",
            "is_estimate": True,
        },
        "updated_at": zone.updated_at.isoformat(),
        "sensors": sensors_payload,
    }


def _serialize_proposal(p: ControlProposalORM) -> dict[str, object]:
    return {
        "proposal_id": p.proposal_id,
        "alert_id": p.alert_id,
        "zone_id": p.zone_id,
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


def _serialize_alert(a: EnvironmentalAlertORM) -> dict[str, object]:
    mtype = MeasurementType(a.abnormal_measurement)
    return {
        "alert_id": a.alert_id,
        "zone_id": a.zone_id,
        "zone_name": a.zone.name if a.zone else a.zone_id,
        "abnormal_measurement": a.abnormal_measurement,
        "unit": MEASUREMENT_UNITS[mtype],
        "current_reading": a.current_reading,
        "severity": a.severity,
        "priority_score": a.priority_score,
        "disposition": a.disposition,
        "timestamp": a.timestamp.isoformat(),
        "suppressed_repeats_count": len(a.suppressed_repeats),
        "suppressed_repeats": [
            {
                "repeat_id": r.repeat_id,
                "reading": r.reading,
                "severity": r.severity,
                "timestamp": r.timestamp.isoformat(),
            }
            for r in sorted(a.suppressed_repeats, key=lambda x: x.timestamp, reverse=True)
        ],
        "proposal": _serialize_proposal(a.proposal) if a.proposal else None,
        "maintenance_count": len(a.maintenance_records),
    }


# ----------------------------------------------------------------------
# Web Dashboard Route
# ----------------------------------------------------------------------
@web_bp.route("/")
def index():
    return render_template("index.html")


@web_bp.route("/login")
def login_page():
    user = resolve_authenticated_user()
    view = request.args.get("view", "monitoring")
    if user is not None:
        if view not in DASHBOARD_VIEWS:
            view = "monitoring"
        if view == "config" and user.role != UserRole.BUILDING_RESIDENT.value:
            view = "monitoring"
        return redirect(url_for("web.dashboard", view=view))
    return render_template("login.html")


@web_bp.route("/dashboard", defaults={"view": "monitoring"})
@web_bp.route("/dashboard/<view>")
def dashboard(view):
    if view not in DASHBOARD_VIEWS:
        abort(404)
    user = resolve_authenticated_user()
    if user is None:
        return redirect(url_for("web.login_page", **({"view": view} if view != "monitoring" else {})))
    if view == "config" and user.role != UserRole.BUILDING_RESIDENT.value:
        return redirect(url_for("web.dashboard"))
    return render_template("dashboard.html", initial_view=view, user_role=user.role)


@api_bp.route("/health", methods=["GET"])
def health():
    repo = _services()["repo"]
    approval_svc = _services()["approval_service"]
    return jsonify(
        {
            "status": "ok",
            "service": "ZoneSense Smart Zone Environmental Monitoring & HVAC Control System",
            "zones_configured": repo.count_zones(),
            "max_zones": MAX_ZONES_PER_BUILDING,
            "hvac_adapter": type(approval_svc.controller).__name__,
            "timestamp": utc_now().isoformat(),
        }
    )


# ----------------------------------------------------------------------
# Authentication (FR20, FR21, NFR4, NFR5)
# ----------------------------------------------------------------------
@api_bp.route("/auth/login", methods=["POST"])
def login():
    data = request.get_json(silent=True) or {}
    username = str(data.get("username", "")).strip()
    password = str(data.get("password", ""))
    if not username or not password:
        return jsonify({"error": "Username and password are required."}), 400

    repo = _services()["repo"]
    audit = _services()["audit_logger"]
    user = repo.get_user_by_username(username)
    if user is None or not verify_password(user.password_hash, password):
        audit.log(
            event_type="AUTH_LOGIN_FAILED",
            user_id=username,
            action_or_decision="Login attempt",
            result="invalid_credentials",
        )
        return jsonify({"error": "Invalid username or password."}), 401

    session.clear()
    session["user_id"] = user.user_id
    session["role"] = user.role
    session.permanent = True
    token = issue_auth_token(user)

    audit.log(
        event_type="AUTH_LOGIN",
        user_id=user.user_id,
        action_or_decision=f"Authenticated as {user.role}",
        result="granted",
    )
    return jsonify(
        {
            "token": token,
            "user": {
                "user_id": user.user_id,
                "username": user.username,
                "full_name": user.full_name,
                "role": user.role,
            },
        }
    )


@api_bp.route("/auth/logout", methods=["POST"])
def logout():
    user = resolve_authenticated_user()
    if user is not None:
        audit = _services()["audit_logger"]
        audit.log(
            event_type="AUTH_LOGOUT",
            user_id=user.user_id,
            action_or_decision="Logout",
            result="session_cleared",
        )
    session.clear()
    return jsonify({"status": "logged_out"})


@api_bp.route("/auth/me", methods=["GET"])
def me():
    user = resolve_authenticated_user()
    if user is None:
        return jsonify({"authenticated": False, "user": None}), 200
    return jsonify(
        {
            "authenticated": True,
            "user": {
                "user_id": user.user_id,
                "username": user.username,
                "full_name": user.full_name,
                "role": user.role,
            },
        }
    )


# ----------------------------------------------------------------------
# UC-1 & UC-2: Zones, Thresholds & Live Monitoring (FR1-FR6, FR22, NFR11)
# ----------------------------------------------------------------------
@api_bp.route("/zones", methods=["GET"])
@require_auth(UserRole.BUILDING_RESIDENT, UserRole.HVAC_TECHNICIAN)
def list_zones():
    repo = _services()["repo"]
    ingestion = _services()["ingestion_service"]
    twin_svc = _services()["digital_twin_service"]
    # Ensure any sensor that missed 3 intervals is reflected accurately (FR23)
    ingestion.check_sensor_availability()
    zones = repo.list_zones()
    summary = {"normal": 0, "warning": 0, "critical": 0, "unavailable": 0}
    total_kwh = 0.0
    total_runtime = 0.0
    waste_zones_count = 0

    enriched: list[tuple[MonitoringZoneORM, dict[str, object], int]] = []
    for z in zones:
        if z.status in summary:
            summary[z.status] += 1
        latest_energy = repo.get_latest_energy_metric(z.zone_id)
        energy_dict = {
            "estimated_kwh": latest_energy.estimated_kwh if latest_energy else 0.0,
            "runtime_minutes": latest_energy.runtime_minutes if latest_energy else 0.0,
            "cycle_count": latest_energy.cycle_count if latest_energy else 0,
            "waste_flag": bool(latest_energy.waste_flag) if latest_energy else False,
            "waste_reason": latest_energy.waste_reason if latest_energy else "",
            "is_estimate": True,
        }
        total_kwh += float(energy_dict["estimated_kwh"])
        total_runtime += float(energy_dict["runtime_minutes"])
        if energy_dict["waste_flag"]:
            waste_zones_count += 1
        pscore = twin_svc.compute_zone_priority(z, waste_flag=bool(energy_dict["waste_flag"]))
        enriched.append((z, energy_dict, pscore))

    # Rank abnormal zones by priority score descending (FR26)
    abnormal_ranked = sorted(
        [(z.zone_id, pscore) for z, _, pscore in enriched if pscore > 0],
        key=lambda x: (-x[1], x[0]),
    )
    rank_map = {zid: idx for idx, (zid, _) in enumerate(abnormal_ranked, start=1)}

    serialized_zones = [
        _serialize_zone(z, energy=energy_dict, priority_score=pscore, priority_rank=rank_map.get(z.zone_id))
        for z, energy_dict, pscore in enriched
    ]
    return jsonify(
        {
            "building_id": "BLDG-01",
            "building_name": "Effat Smart Academic Building",
            "max_zones": MAX_ZONES_PER_BUILDING,
            "count": len(zones),
            "status_summary": summary,
            "energy_summary": {
                "total_estimated_kwh": round(total_kwh, 2),
                "total_runtime_minutes": round(total_runtime, 1),
                "waste_zones_count": waste_zones_count,
                "is_estimate": True,
            },
            "zones": serialized_zones,
        }
    )


@api_bp.route("/zones", methods=["POST"])
@require_auth(UserRole.BUILDING_RESIDENT)
def create_zone():
    data = request.get_json(silent=True) or {}
    zone_id = str(data.get("zone_id", "")).strip()
    name = str(data.get("name", "")).strip()
    floor = str(data.get("floor", "Floor 1")).strip()
    rated_power_kw = data.get("rated_power_kw", 3.5)

    repo = _services()["repo"]
    audit = _services()["audit_logger"]
    try:
        zone = repo.create_zone(
            zone_id=zone_id,
            name=name,
            floor=floor,
            rated_power_kw=float(rated_power_kw),
        )
    except (ValueError, TypeError) as exc:
        return jsonify({"error": str(exc)}), 400

    audit.log(
        event_type="ZONE_CONFIG",
        user_id=g.current_user.user_id,
        zone_id=zone.zone_id,
        action_or_decision=f"Created zone {zone.zone_id} ({zone.name}, {zone.rated_power_kw} kW)",
        result="created",
    )
    hydrated = repo.get_zone(zone.zone_id)
    return jsonify({"zone": _serialize_zone(hydrated)}), 201


@api_bp.route("/zones/<zone_id>", methods=["GET"])
@require_auth(UserRole.BUILDING_RESIDENT, UserRole.HVAC_TECHNICIAN)
def get_zone(zone_id: str):
    repo = _services()["repo"]
    twin_svc = _services()["digital_twin_service"]
    zone = repo.get_zone(zone_id.upper())
    if zone is None:
        return jsonify({"error": f"Zone '{zone_id}' not found."}), 404
    latest_energy = repo.get_latest_energy_metric(zone.zone_id)
    energy_dict = (
        {
            "estimated_kwh": latest_energy.estimated_kwh,
            "runtime_minutes": latest_energy.runtime_minutes,
            "cycle_count": latest_energy.cycle_count,
            "waste_flag": latest_energy.waste_flag,
            "waste_reason": latest_energy.waste_reason,
            "is_estimate": True,
        }
        if latest_energy
        else None
    )
    pscore = twin_svc.compute_zone_priority(zone, waste_flag=bool(latest_energy.waste_flag) if latest_energy else False)
    return jsonify({"zone": _serialize_zone(zone, energy=energy_dict, priority_score=pscore)})


@api_bp.route("/zones/<zone_id>", methods=["PUT", "PATCH"])
@require_auth(UserRole.BUILDING_RESIDENT)
def update_zone(zone_id: str):
    data = request.get_json(silent=True) or {}
    repo = _services()["repo"]
    audit = _services()["audit_logger"]
    try:
        rated_kw = float(data["rated_power_kw"]) if data.get("rated_power_kw") is not None else None
        zone = repo.update_zone(
            zone_id=zone_id.upper(),
            name=data.get("name"),
            floor=data.get("floor"),
            rated_power_kw=rated_kw,
        )
    except KeyError as exc:
        return jsonify({"error": str(exc)}), 404
    except (ValueError, TypeError) as exc:
        return jsonify({"error": str(exc)}), 400

    audit.log(
        event_type="ZONE_CONFIG",
        user_id=g.current_user.user_id,
        zone_id=zone.zone_id,
        action_or_decision=f"Updated zone {zone.zone_id} ({zone.name}, {zone.floor}, {zone.rated_power_kw} kW)",
        result="updated",
    )
    hydrated = repo.get_zone(zone.zone_id)
    return jsonify({"zone": _serialize_zone(hydrated)})


@api_bp.route("/zones/<zone_id>", methods=["DELETE"])
@require_auth(UserRole.BUILDING_RESIDENT)
def delete_zone(zone_id: str):
    repo = _services()["repo"]
    audit = _services()["audit_logger"]
    zid = zone_id.upper()
    deleted = repo.delete_zone(zid)
    if not deleted:
        return jsonify({"error": f"Zone '{zid}' not found."}), 404
    audit.log(
        event_type="ZONE_CONFIG",
        user_id=g.current_user.user_id,
        zone_id=zid,
        action_or_decision=f"Deleted zone {zid}",
        result="deleted",
    )
    return jsonify({"deleted": True, "zone_id": zid})


@api_bp.route("/zones/<zone_id>/thresholds/<measurement_type>", methods=["PUT"])
@require_auth(UserRole.BUILDING_RESIDENT)
def update_threshold(zone_id: str, measurement_type: str):
    """NFR11 & FR22: Update thresholds and repeat-notification interval (1-60 min) live."""
    data = request.get_json(silent=True) or {}
    repo = _services()["repo"]
    monitoring = _services()["monitoring_service"]
    audit = _services()["audit_logger"]

    try:
        mtype = MeasurementType(measurement_type.strip().lower())
    except ValueError:
        return jsonify({"error": f"Invalid measurement_type '{measurement_type}'."}), 400

    try:
        warning_low = (
            float(data["warning_low"]) if data.get("warning_low") is not None else None
        )
        warning_high = float(data["warning_high"])
        critical_low = (
            float(data["critical_low"]) if data.get("critical_low") is not None else None
        )
        critical_high = float(data["critical_high"])
        repeat_minutes = int(data.get("repeat_interval_minutes", 10))
    except (KeyError, TypeError, ValueError) as exc:
        return jsonify({"error": f"Invalid numeric threshold payload: {exc}"}), 400

    zid = zone_id.upper()
    try:
        setting = repo.update_threshold(
            zone_id=zid,
            measurement_type=mtype,
            warning_low=warning_low,
            warning_high=warning_high,
            critical_low=critical_low,
            critical_high=critical_high,
            repeat_interval_minutes=repeat_minutes,
        )
    except KeyError as exc:
        return jsonify({"error": str(exc)}), 404
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    # NFR11: Become active immediately (<= 5s)
    new_status = monitoring.reevaluate_zone_after_config_change(zid)
    audit.log(
        event_type="THRESHOLD_CONFIG",
        user_id=g.current_user.user_id,
        zone_id=zid,
        action_or_decision=(
            f"Updated {mtype.value} thresholds (warn={warning_low}..{warning_high}, "
            f"crit={critical_low}..{critical_high}, repeat={repeat_minutes}m)"
        ),
        result=f"zone_status={new_status.value}",
    )

    return jsonify(
        {
            "zone_id": zid,
            "measurement_type": setting.measurement_type,
            "warning_low": setting.warning_low,
            "warning_high": setting.warning_high,
            "critical_low": setting.critical_low,
            "critical_high": setting.critical_high,
            "repeat_interval_minutes": setting.repeat_interval_minutes,
            "zone_status": new_status.value,
        }
    )


# ----------------------------------------------------------------------
# Sensor Ingestion (FR2, FR3, FR5, FR6, NFR3, NFR7, NFR10)
# ----------------------------------------------------------------------
@api_bp.route("/readings", methods=["POST"])
@require_sensor_gateway_or_resident
def ingest_reading():
    data = request.get_json(silent=True) or {}
    ingestion = _services()["ingestion_service"]
    try:
        result = ingestion.ingest_reading(
            zone_id=data.get("zone_id"),
            sensor_type=data.get("sensor_type"),
            value=data.get("value"),
            timestamp=data.get("timestamp") or utc_now().isoformat(),
            extra_payload_keys=set(data.keys()),
        )
    except KeyError as exc:
        return jsonify({"error": str(exc)}), 404
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    return (
        jsonify(
            {
                "reading_id": result.reading_id,
                "zone_id": result.zone_id,
                "sensor_type": result.sensor_type.value,
                "value": result.value,
                "timestamp": result.timestamp.isoformat(),
                "measurement_severity": result.measurement_severity.value,
                "zone_status": result.zone_status.value,
                "alert": (
                    {
                        "alert_id": result.alert_event.alert_id,
                        "severity": result.alert_event.severity.value,
                        "disposition": result.alert_event.disposition.value,
                        "suppressed_repeat_id": result.alert_event.suppressed_repeat_id,
                    }
                    if result.alert_event
                    else None
                ),
            }
        ),
        201,
    )


# ----------------------------------------------------------------------
# UC-3 & UC-4: Alerts, Control Proposals & Human Approval (FR7-FR14, FR22)
# ----------------------------------------------------------------------
@api_bp.route("/alerts", methods=["GET"])
@require_auth(UserRole.BUILDING_RESIDENT, UserRole.HVAC_TECHNICIAN)
def list_alerts():
    repo = _services()["repo"]
    zone_id = request.args.get("zone_id")
    limit = min(200, max(1, int(request.args.get("limit", 100))))
    alerts = repo.list_alerts(zone_id=zone_id.upper() if zone_id else None, limit=limit)
    return jsonify({"count": len(alerts), "alerts": [_serialize_alert(a) for a in alerts]})


@api_bp.route("/proposals", methods=["GET"])
@require_auth(UserRole.BUILDING_RESIDENT, UserRole.HVAC_TECHNICIAN)
def list_proposals():
    repo = _services()["repo"]
    zone_id = request.args.get("zone_id")
    status = request.args.get("status")
    proposals = repo.list_proposals(
        zone_id=zone_id.upper() if zone_id else None,
        status=status,
    )
    return jsonify(
        {
            "count": len(proposals),
            "proposals": [_serialize_proposal(p) for p in proposals],
        }
    )


@api_bp.route("/proposals/<proposal_id>/decision", methods=["POST"])
@require_auth(UserRole.BUILDING_RESIDENT)
def decide_proposal(proposal_id: str):
    """FR10-FR14: Only authorized Building Resident can approve or reject proposed actions."""
    data = request.get_json(silent=True) or {}
    raw_decision = str(data.get("decision", "")).strip().lower()
    notes = str(data.get("notes", ""))

    try:
        choice = DecisionChoice(raw_decision)
    except ValueError:
        return jsonify({"error": "decision must be 'approved' or 'rejected'."}), 400

    approval_svc = _services()["approval_service"]
    try:
        outcome = approval_svc.decide_proposal(
            proposal_id=proposal_id,
            resident_id=g.current_user.user_id,
            decision=choice,
            notes=notes,
        )
    except KeyError as exc:
        return jsonify({"error": str(exc)}), 404
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 409

    return jsonify(
        {
            "proposal_id": outcome.proposal_id,
            "decision_id": outcome.decision_id,
            "decision": outcome.decision.value,
            "final_status": outcome.final_status.value,
            "action_id": outcome.action_id,
            "execution_message": outcome.execution_message,
        }
    )


# ----------------------------------------------------------------------
# UC-5: Zone History (FR18, FR19)
# ----------------------------------------------------------------------
@api_bp.route("/zones/<zone_id>/history", methods=["GET"])
@require_auth(UserRole.BUILDING_RESIDENT, UserRole.HVAC_TECHNICIAN)
def zone_history(zone_id: str):
    svc = _services()["maintenance_history_service"]
    try:
        history = svc.get_zone_history(zone_id)
    except KeyError as exc:
        return jsonify({"error": str(exc)}), 404
    return jsonify(history)


@api_bp.get("/zones/<zone_id>/forecast/<measurement>")
@require_auth(UserRole.BUILDING_RESIDENT, UserRole.HVAC_TECHNICIAN)
def zone_forecast(zone_id: str, measurement: str):
    try:
        sensor_type = MeasurementType(measurement)
    except ValueError:
        return jsonify({"error": "Unsupported measurement."}), 400
    try:
        forecast = _services()["forecast_service"].forecast(zone_id.upper(), sensor_type)
    except KeyError:
        return jsonify({"error": "Monitoring zone not found."}), 404
    return jsonify(forecast)


# ----------------------------------------------------------------------
# UC-6: Technician Incident View & Maintenance Documentation (FR16, FR17)
# ----------------------------------------------------------------------
@api_bp.route("/incidents/<alert_id>", methods=["GET"])
@require_auth(UserRole.HVAC_TECHNICIAN, UserRole.BUILDING_RESIDENT)
def get_incident(alert_id: str):
    svc = _services()["maintenance_history_service"]
    try:
        details = svc.get_incident_details(alert_id)
    except KeyError as exc:
        return jsonify({"error": str(exc)}), 404
    return jsonify(details)


@api_bp.route("/incidents/<alert_id>/maintenance", methods=["POST"])
@require_auth(UserRole.HVAC_TECHNICIAN)
def record_maintenance(alert_id: str):
    """FR17: Only HVAC Maintenance Technician records maintenance work, status, and resolution."""
    data = request.get_json(silent=True) or {}
    work_performed = str(data.get("work_performed", "")).strip()
    status = str(data.get("status", "completed")).strip()
    resolved = bool(data.get("resolved", False))

    svc = _services()["maintenance_history_service"]
    try:
        record = svc.record_maintenance(
            alert_id=alert_id,
            technician_id=g.current_user.user_id,
            work_performed=work_performed,
            status=status,
            resolved=resolved,
        )
    except KeyError as exc:
        return jsonify({"error": str(exc)}), 404
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    return (
        jsonify(
            {
                "record_id": record.record_id,
                "alert_id": record.alert_id,
                "zone_id": record.zone_id,
                "technician_id": record.technician_id,
                "work_performed": record.work_performed,
                "status": record.status,
                "resolved": record.resolved,
                "timestamp": record.timestamp.isoformat(),
            }
        ),
        201,
    )


@api_bp.route("/maintenance", methods=["GET"])
@require_auth(UserRole.HVAC_TECHNICIAN, UserRole.BUILDING_RESIDENT)
def list_maintenance():
    repo = _services()["repo"]
    zone_id = request.args.get("zone_id")
    records = repo.list_maintenance_records(zone_id=zone_id.upper() if zone_id else None)
    return jsonify(
        {
            "count": len(records),
            "records": [
                {
                    "record_id": r.record_id,
                    "alert_id": r.alert_id,
                    "zone_id": r.zone_id,
                    "technician_id": r.technician_id,
                    "work_performed": r.work_performed,
                    "status": r.status,
                    "resolved": r.resolved,
                    "timestamp": r.timestamp.isoformat(),
                }
                for r in records
            ],
        }
    )


# ----------------------------------------------------------------------
# Audit Log (NFR6)
# ----------------------------------------------------------------------
@api_bp.route("/audit", methods=["GET"])
@require_auth(UserRole.BUILDING_RESIDENT, UserRole.HVAC_TECHNICIAN)
def list_audit():
    repo = _services()["repo"]
    zone_id = request.args.get("zone_id")
    events = repo.list_audit_events(zone_id=zone_id.upper() if zone_id else None, limit=150)
    return jsonify(
        {
            "count": len(events),
            "events": [
                {
                    "event_id": e.event_id,
                    "event_type": e.event_type,
                    "user_id": e.user_id,
                    "zone_id": e.zone_id,
                    "action_or_decision": e.action_or_decision,
                    "result": e.result,
                    "timestamp": e.timestamp.isoformat(),
                }
                for e in events
            ],
        }
    )


# ----------------------------------------------------------------------
# Prototype Simulator Controls (Lab 1 & Lab 5)
# ----------------------------------------------------------------------
@api_bp.route("/simulator/inject", methods=["POST"])
@require_auth(UserRole.BUILDING_RESIDENT)
def simulator_inject():
    """Inject a reading or simulate sensor dropout/recovery to test all SRS workflows live."""
    data = request.get_json(silent=True) or {}
    action = str(data.get("action", "reading")).strip().lower()
    zone_id = str(data.get("zone_id", "")).strip().upper()
    sensor_type = str(data.get("sensor_type", "")).strip().lower()

    ingestion = _services()["ingestion_service"]
    simulator = _services()["simulator"]

    if action == "normal_tick":
        count = simulator.emit_normal_tick()
        return jsonify({"status": "ok", "readings_emitted": count})

    if action == "dropout":
        try:
            mtype = MeasurementType(sensor_type)
        except ValueError:
            return jsonify({"error": f"Invalid sensor_type '{sensor_type}'."}), 400
        simulator.pause_sensor(zone_id, mtype)
        new_status = ingestion.force_sensor_unavailable(zone_id, mtype, missed_intervals=3)
        return jsonify(
            {
                "status": "sensor_marked_unavailable",
                "zone_id": zone_id,
                "sensor_type": mtype.value,
                "zone_status": new_status.value,
            }
        )

    if action == "restore":
        try:
            mtype = MeasurementType(sensor_type)
        except ValueError:
            return jsonify({"error": f"Invalid sensor_type '{sensor_type}'."}), 400
        simulator.resume_sensor(zone_id, mtype)
        low, high = simulator.NORMAL_RANGES[mtype]
        val = round((low + high) / 2.0, 1)
        res = ingestion.ingest_reading(zone_id, mtype.value, val, utc_now())
        return jsonify(
            {
                "status": "sensor_restored",
                "zone_id": zone_id,
                "sensor_type": mtype.value,
                "value": val,
                "zone_status": res.zone_status.value,
            }
        )

    # Default: inject specific reading
    try:
        res = ingestion.ingest_reading(
            zone_id=zone_id,
            sensor_type=sensor_type,
            value=data.get("value"),
            timestamp=utc_now(),
            extra_payload_keys=set(data.keys()),
        )
    except (KeyError, ValueError) as exc:
        return jsonify({"error": str(exc)}), 400

    return jsonify(
        {
            "reading_id": res.reading_id,
            "zone_id": res.zone_id,
            "sensor_type": res.sensor_type.value,
            "value": res.value,
            "measurement_severity": res.measurement_severity.value,
            "zone_status": res.zone_status.value,
            "alert": (
                {
                    "alert_id": res.alert_event.alert_id,
                    "severity": res.alert_event.severity.value,
                    "disposition": res.alert_event.disposition.value,
                }
                if res.alert_event
                else None
            ),
        }
    )


@api_bp.route("/simulator/hvac-adapter", methods=["POST"])
@require_auth(UserRole.BUILDING_RESIDENT)
def switch_hvac_adapter():
    """Switch between SimulatedHVACAdapter and VendorHVACAdapter live (Lab 5 Pattern 3)."""
    data = request.get_json(silent=True) or {}
    mode = str(data.get("mode", "simulated"))
    approval_svc = _services()["approval_service"]
    audit = _services()["audit_logger"]
    active = approval_svc.set_adapter_mode(mode)
    audit.log(
        event_type="HVAC_ADAPTER_SWITCH",
        user_id=g.current_user.user_id,
        action_or_decision=f"Switched HVAC adapter to {active}",
        result=type(approval_svc.controller).__name__,
    )
    return jsonify(
        {
            "mode": active,
            "adapter_class": type(approval_svc.controller).__name__,
        }
    )


# ----------------------------------------------------------------------
# UC-7: 2D Building Digital Twin, Energy Efficiency & What-If Simulation
# (FR24–FR29, NFR14)
# ----------------------------------------------------------------------
@api_bp.route("/twin", methods=["GET"])
@require_auth(UserRole.BUILDING_RESIDENT, UserRole.HVAC_TECHNICIAN)
def get_digital_twin():
    """FR28 & NFR14: Synchronized 2D building digital twin (read-only for Technicians)."""
    ingestion = _services()["ingestion_service"]
    twin_svc = _services()["digital_twin_service"]
    ingestion.check_sensor_availability()
    can_simulate = g.current_user.role == UserRole.BUILDING_RESIDENT.value
    snapshot = twin_svc.get_digital_twin_snapshot(can_simulate=can_simulate)
    return jsonify(snapshot)


@api_bp.route("/energy", methods=["GET"])
@require_auth(UserRole.BUILDING_RESIDENT, UserRole.HVAC_TECHNICIAN)
def list_energy_metrics():
    """FR24, FR25: Per-zone HVAC energy summaries (kWh, runtime, waste flags) labeled as estimates."""
    repo = _services()["repo"]
    zone_id = request.args.get("zone_id")
    limit = min(200, max(1, int(request.args.get("limit", 100))))
    metrics = repo.list_energy_metrics(
        zone_id=zone_id.upper() if zone_id else None,
        limit=limit,
        since_months=12,
    )
    return jsonify(
        {
            "is_estimate": True,
            "count": len(metrics),
            "metrics": [
                {
                    "metric_id": m.metric_id,
                    "zone_id": m.zone_id,
                    "runtime_minutes": m.runtime_minutes,
                    "estimated_kwh": m.estimated_kwh,
                    "cycle_count": m.cycle_count,
                    "waste_flag": m.waste_flag,
                    "waste_reason": m.waste_reason,
                    "recorded_at": m.recorded_at.isoformat(),
                    "is_estimate": True,
                }
                for m in metrics
            ],
        }
    )


@api_bp.route("/twin/simulate", methods=["POST"])
@require_auth(UserRole.BUILDING_RESIDENT)
def run_twin_simulation():
    """
    FR29 & NFR14: Isolated 'what-if' simulation strictly for authorized Building Residents.
    HVAC Maintenance Technicians receive HTTP 403 (UC-7 Extension 4a, FR21).
    Sends 0 commands to live HVAC interfaces and inserts 0 rows into sensor_readings.
    """
    data = request.get_json(silent=True) or {}
    zone_id = str(data.get("zone_id", "")).strip()
    if not zone_id:
        return jsonify({"error": "zone_id is required for simulation."}), 400

    twin_svc = _services()["digital_twin_service"]
    try:
        result = twin_svc.run_what_if_simulation(
            user_id=g.current_user.user_id,
            zone_id=zone_id,
            candidate_hvac_action=data.get("candidate_hvac_action"),
            candidate_thresholds=data.get("candidate_thresholds"),
            simulated_readings=data.get("simulated_readings"),
            persist_sandbox=bool(data.get("persist_sandbox", True)),
        )
    except KeyError as exc:
        return jsonify({"error": str(exc)}), 404
    except (ValueError, TypeError) as exc:
        return jsonify({"error": str(exc)}), 400

    return jsonify(result), 200


@api_bp.route("/twin/simulations", methods=["GET"])
@require_auth(UserRole.BUILDING_RESIDENT)
def list_twin_simulations():
    repo = _services()["repo"]
    zone_id = request.args.get("zone_id")
    sims = repo.list_twin_simulations(zone_id=zone_id.upper() if zone_id else None, limit=30)
    return jsonify(
        {
            "count": len(sims),
            "simulations": [
                {
                    "simulation_id": s.simulation_id,
                    "zone_id": s.zone_id,
                    "user_id": s.user_id,
                    "scenario_json": s.scenario_json,
                    "projected_status": s.projected_status,
                    "projected_kwh": s.projected_kwh,
                    "kwh_delta": s.kwh_delta,
                    "created_at": s.created_at.isoformat(),
                }
                for s in sims
            ],
        }
    )
