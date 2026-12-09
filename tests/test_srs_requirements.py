"""End-to-end integration tests verifying SRS Functional (FR1-FR22) & Non-Functional (NFR1-NFR13) requirements."""

from __future__ import annotations

from datetime import timedelta

from tests.conftest import login_as
from zonesense.domain.models import MeasurementType, utc_now


def test_fr20_fr21_nfr4_nfr5_authentication_and_rbac(client):
    # Unauthenticated access to protected routes must be denied (401)
    assert client.get("/api/zones").status_code == 401
    assert client.get("/api/alerts").status_code == 401
    assert client.post("/api/zones", json={"zone_id": "Z99", "name": "Test"}).status_code == 401

    # Invalid credentials must fail
    bad = client.post("/api/auth/login", json={"username": "resident", "password": "wrong"})
    assert bad.status_code == 401

    # HVAC Technician can view zones & incidents, but CANNOT configure zones or approve proposals (FR21/NFR5)
    tech_token = login_as(client, "technician", "tech123")
    tech_headers = {"Authorization": f"Bearer {tech_token}"}

    assert client.get("/api/zones", headers=tech_headers).status_code == 200
    assert (
        client.post(
            "/api/zones",
            json={"zone_id": "Z19", "name": "Unauthorized Zone"},
            headers=tech_headers,
        ).status_code
        == 403
    )

    proposals = client.get("/api/proposals", headers=tech_headers).get_json()["proposals"]
    assert len(proposals) >= 1
    assert (
        client.post(
            f"/api/proposals/{proposals[0]['proposal_id']}/decision",
            json={"decision": "approved"},
            headers=tech_headers,
        ).status_code
        == 403
    )


def test_nfr13_passwords_are_hashed_never_plaintext(app):
    repo = app.extensions["zonesense"]["repo"]
    resident = repo.get_user_by_username("resident")
    assert resident is not None
    assert resident.password_hash != "resident123"
    assert resident.password_hash.startswith("pbkdf2:sha256:")


def test_fr1_nfr12_configure_up_to_20_zones_and_reject_21st(client):
    token = login_as(client, "resident", "resident123")
    headers = {"Authorization": f"Bearer {token}"}

    # 6 default zones exist; add Z07..Z20 (14 more = 20 total)
    for idx in range(7, 21):
        res = client.post(
            "/api/zones",
            json={"zone_id": f"Z{idx:02d}", "name": f"Zone {idx}", "floor": "Floor 3"},
            headers=headers,
        )
        assert res.status_code == 201

    # Duplicate ID rejected
    dup = client.post(
        "/api/zones",
        json={"zone_id": "Z01", "name": "Duplicate"},
        headers=headers,
    )
    assert dup.status_code == 400

    # 21st zone rejected (FR1 cap of 20 zones)
    overflow = client.post(
        "/api/zones",
        json={"zone_id": "Z21", "name": "Overflow Zone"},
        headers=headers,
    )
    assert overflow.status_code == 400
    assert "20" in overflow.get_json()["error"]


def test_nfr7_data_integrity_and_nfr10_no_audio_privacy(client):
    gw_headers = {"X-Sensor-Gateway-Key": "test-gateway-key"}

    # Missing required attribute rejected (NFR7)
    missing_val = client.post(
        "/api/readings",
        json={"zone_id": "Z01", "sensor_type": "co2", "timestamp": utc_now().isoformat()},
        headers=gw_headers,
    )
    assert missing_val.status_code == 400

    # Audio payload rejected (NFR10)
    audio_attempt = client.post(
        "/api/readings",
        json={
            "zone_id": "Z01",
            "sensor_type": "sound_level",
            "value": 82.0,
            "audio_data": "base64-voice-recording",
            "timestamp": utc_now().isoformat(),
        },
        headers=gw_headers,
    )
    assert audio_attempt.status_code == 400
    assert "NFR10" in audio_attempt.get_json()["error"]

    # Numeric sound_level accepted, triggers alert, and produces 0 HVAC proposals (Lab 1 & FR9)
    ok_sound = client.post(
        "/api/readings",
        json={
            "zone_id": "Z01",
            "sensor_type": "sound_level",
            "value": 88.0,
            "timestamp": utc_now().isoformat(),
        },
        headers=gw_headers,
    )
    assert ok_sound.status_code == 201
    alert_id = ok_sound.get_json()["alert"]["alert_id"]

    token = login_as(client, "resident", "resident123")
    incident = client.get(
        f"/api/incidents/{alert_id}", headers={"Authorization": f"Bearer {token}"}
    ).get_json()
    assert incident["control_proposal"] is None


def test_uc3_uc4_approve_and_reject_control_proposals(client):
    gw_headers = {"X-Sensor-Gateway-Key": "test-gateway-key"}
    res_token = login_as(client, "resident", "resident123")
    res_headers = {"Authorization": f"Bearer {res_token}"}

    # Trigger controllable CO2 critical alert on Z03
    r = client.post(
        "/api/readings",
        json={
            "zone_id": "Z03",
            "sensor_type": "co2",
            "value": 1680.0,
            "timestamp": utc_now().isoformat(),
        },
        headers=gw_headers,
    )
    assert r.status_code == 201
    alert_id = r.get_json()["alert"]["alert_id"]

    # Proposal must start in Proposed state with 0 actions executed before approval (FR10)
    incident = client.get(f"/api/incidents/{alert_id}", headers=res_headers).get_json()
    proposal = incident["control_proposal"]
    assert proposal is not None
    assert proposal["status"] == "Proposed"
    assert proposal["control_action"] is None

    # Approve proposal -> Executed (FR11, FR12, FR14)
    dec = client.post(
        f"/api/proposals/{proposal['proposal_id']}/decision",
        json={"decision": "approved", "notes": "Verified occupied hall"},
        headers=res_headers,
    )
    assert dec.status_code == 200
    body = dec.get_json()
    assert body["final_status"] == "Executed"
    assert body["action_id"] is not None

    # Trigger controllable temperature alert on Z06 and REJECT it -> 0 HVAC commands sent (FR13)
    r2 = client.post(
        "/api/readings",
        json={
            "zone_id": "Z06",
            "sensor_type": "temperature",
            "value": 31.5,
            "timestamp": utc_now().isoformat(),
        },
        headers=gw_headers,
    )
    alert2_id = r2.get_json()["alert"]["alert_id"]
    prop2 = client.get(f"/api/incidents/{alert2_id}", headers=res_headers).get_json()[
        "control_proposal"
    ]
    rej = client.post(
        f"/api/proposals/{prop2['proposal_id']}/decision",
        json={"decision": "rejected", "notes": "Maintenance already on-site"},
        headers=res_headers,
    )
    assert rej.status_code == 200
    rej_body = rej.get_json()
    assert rej_body["final_status"] == "Rejected"
    assert rej_body["action_id"] is None


def test_fr23_three_missed_intervals_and_recovery(app):
    ingestion = app.extensions["zonesense"]["ingestion_service"]
    repo = app.extensions["zonesense"]["repo"]

    # Send normal readings for Z01 at T0
    t0 = utc_now()
    for mtype, val in [
        (MeasurementType.TEMPERATURE, 22.0),
        (MeasurementType.CO2, 500.0),
        (MeasurementType.HUMIDITY, 45.0),
        (MeasurementType.SOUND_LEVEL, 42.0),
    ]:
        ingestion.ingest_reading("Z01", mtype.value, val, t0)

    assert repo.get_zone("Z01").status == "normal"

    # At T0 + 185s (>= 3 missed 60s intervals), check_sensor_availability marks sensors unavailable
    marked = ingestion.check_sensor_availability(now=t0 + timedelta(seconds=185))
    assert any(sid.startswith("Z01-") for sid in marked)
    z01 = repo.get_zone("Z01")
    assert z01.status == "unavailable"
    # Stale readings cleared (NFR3)
    assert all(s.last_value is None for s in z01.sensors)

    # Fresh data restores sensor availability
    t1 = t0 + timedelta(seconds=200)
    for mtype, val in [
        (MeasurementType.TEMPERATURE, 22.5),
        (MeasurementType.CO2, 520.0),
        (MeasurementType.HUMIDITY, 44.0),
        (MeasurementType.SOUND_LEVEL, 40.0),
    ]:
        ingestion.ingest_reading("Z01", mtype.value, val, t1)
    assert repo.get_zone("Z01").status == "normal"


def test_uc5_uc6_maintenance_and_zone_history_and_nfr11_threshold_config(client):
    res_token = login_as(client, "resident", "resident123")
    res_headers = {"Authorization": f"Bearer {res_token}"}
    tech_token = login_as(client, "technician", "tech123")
    tech_headers = {"Authorization": f"Bearer {tech_token}"}

    # NFR11: Resident updates CO2 threshold live without code changes
    upd = client.put(
        "/api/zones/Z02/thresholds/co2",
        json={
            "warning_low": None,
            "warning_high": 900,
            "critical_low": None,
            "critical_high": 1400,
            "repeat_interval_minutes": 15,
        },
        headers=res_headers,
    )
    assert upd.status_code == 200
    assert upd.get_json()["repeat_interval_minutes"] == 15

    # FR22: Repeat interval outside 1..60 rejected
    bad_repeat = client.put(
        "/api/zones/Z02/thresholds/co2",
        json={
            "warning_low": None,
            "warning_high": 900,
            "critical_low": None,
            "critical_high": 1400,
            "repeat_interval_minutes": 90,
        },
        headers=res_headers,
    )
    assert bad_repeat.status_code == 400

    # UC-6 (FR16, FR17): Technician opens Z02 incident and records maintenance
    alerts = client.get("/api/alerts?zone_id=Z02", headers=tech_headers).get_json()["alerts"]
    assert len(alerts) >= 1
    alert_id = alerts[0]["alert_id"]

    mnt = client.post(
        f"/api/incidents/{alert_id}/maintenance",
        json={
            "work_performed": "Cleaned intake damper and recalibrated CO2 NDIR sensor.",
            "status": "completed",
            "resolved": True,
        },
        headers=tech_headers,
    )
    assert mnt.status_code == 201
    assert mnt.get_json()["resolved"] is True

    # UC-5 (FR19): Resident retrieves complete zone history for Z02
    hist = client.get("/api/zones/Z02/history", headers=res_headers)
    assert hist.status_code == 200
    hist_body = hist.get_json()
    assert len(hist_body["alerts"]) >= 1
    assert len(hist_body["maintenance_records"]) >= 1
    assert len(hist_body["audit_events"]) >= 1
    assert len(hist_body["energy_metrics"]) >= 1


def test_fr24_fr25_zone_energy_and_waste_flags(client):
    res_token = login_as(client, "resident", "resident123")
    res_headers = {"Authorization": f"Bearer {res_token}"}

    # Resident can configure rated_power_kw without code edits (FR24, NFR11)
    upd = client.put(
        "/api/zones/Z03",
        json={"rated_power_kw": 4.5},
        headers=res_headers,
    )
    assert upd.status_code == 200
    assert upd.get_json()["zone"]["rated_power_kw"] == 4.5

    # Invalid rated_power_kw rejected
    bad_kw = client.put("/api/zones/Z03", json={"rated_power_kw": 120.0}, headers=res_headers)
    assert bad_kw.status_code == 400

    # Energy endpoint returns per-zone hourly kWh summaries clearly labeled as estimates (TC-7.2)
    eng_res = client.get("/api/energy", headers=res_headers)
    assert eng_res.status_code == 200
    body = eng_res.get_json()
    assert body["is_estimate"] is True
    assert body["count"] >= 6
    waste_items = [m for m in body["metrics"] if m["waste_flag"]]
    assert len(waste_items) >= 1
    assert all(m["waste_reason"] for m in waste_items)


def test_fr26_fr27_priority_ranking_and_decision_support(client):
    res_token = login_as(client, "resident", "resident123")
    res_headers = {"Authorization": f"Bearer {res_token}"}

    # Z02 is seeded critical (CO2=1620), Z04 is seeded warning (Temp=27.6)
    zones_res = client.get("/api/zones", headers=res_headers).get_json()
    zones_by_id = {z["zone_id"]: z for z in zones_res["zones"]}
    assert zones_by_id["Z02"]["status"] == "critical"
    assert zones_by_id["Z04"]["status"] == "warning"
    # Critical zone must strictly outrank warning zone (TC-2.3 / FR26)
    assert zones_by_id["Z02"]["priority_score"] > zones_by_id["Z04"]["priority_score"]
    assert zones_by_id["Z02"]["priority_rank"] == 1

    # 100% of proposed HVAC actions include rationale, expected_recovery, and est_kwh_impact (TC-3.1 / FR27)
    proposals = client.get("/api/proposals", headers=res_headers).get_json()["proposals"]
    assert len(proposals) >= 2
    for p in proposals:
        assert p["rationale"] and len(p["rationale"]) > 10
        assert p["expected_recovery"] and len(p["expected_recovery"]) > 10
        assert isinstance(p["est_kwh_impact"], (int, float))
        assert p["est_kwh_impact"] != 0.0


def test_fr28_fr29_nfr14_digital_twin_and_what_if(app, client):
    res_token = login_as(client, "resident", "resident123")
    res_headers = {"Authorization": f"Bearer {res_token}"}
    tech_token = login_as(client, "technician", "tech123")
    tech_headers = {"Authorization": f"Bearer {tech_token}"}

    # Both Resident and Technician can view the synchronized 2D digital twin (UC-7)
    res_twin = client.get("/api/twin", headers=res_headers)
    assert res_twin.status_code == 200
    assert res_twin.get_json()["can_simulate"] is True

    tech_twin = client.get("/api/twin", headers=tech_headers)
    assert tech_twin.status_code == 200
    assert tech_twin.get_json()["can_simulate"] is False

    # UC-7 Extension 4a & FR21: Technician is denied What-If simulation execution (HTTP 403)
    tech_sim = client.post(
        "/api/twin/simulate",
        json={"zone_id": "Z02", "candidate_hvac_action": "increase_ventilation"},
        headers=tech_headers,
    )
    assert tech_sim.status_code == 403

    # TC-7.3 & NFR14: Resident runs What-If simulation -> 0 live HVAC commands & 0 live sensor_readings rows added
    repo = app.extensions["zonesense"]["repo"]
    readings_before = repo.count_sensor_readings()
    actions_before = len(repo.list_proposals(status="Executed"))

    sim_res = client.post(
        "/api/twin/simulate",
        json={
            "zone_id": "Z02",
            "candidate_hvac_action": "increase_ventilation",
        },
        headers=res_headers,
    )
    assert sim_res.status_code == 200
    sim_body = sim_res.get_json()
    assert sim_body["sandbox_isolated"] is True
    assert sim_body["live_hvac_commands_sent"] == 0
    assert sim_body["live_sensor_rows_written"] == 0
    assert sim_body["baseline"]["status"] == "critical"
    assert sim_body["projected"]["status"] in ("warning", "normal")
    assert sim_body["projected"]["kwh_delta"] > 0

    # Verify zero contamination of live operational tables (NFR14)
    assert repo.count_sensor_readings() == readings_before
    assert len(repo.list_proposals(status="Executed")) == actions_before

