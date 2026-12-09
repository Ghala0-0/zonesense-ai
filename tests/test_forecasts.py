"""Forecasts work on a fresh database and refit as sensor readings arrive."""


def test_demo_forecasts_use_seeded_history_without_writing(client, app):
    endpoint = "/api/zones/Z02/forecast/co2"
    assert client.get(endpoint).status_code == 401
    assert client.get("/dashboard/insights").headers["Location"].endswith("/login?view=insights")
    assert client.post("/api/auth/login", json={"username": "resident", "password": "resident123"}).status_code == 200
    assert client.get("/login?view=insights").headers["Location"].endswith("/dashboard/insights")
    assert client.get("/dashboard/insights").status_code == 200

    repo = app.extensions["zonesense"]["repo"]
    reading_count = repo.count_sensor_readings()
    proposal_count = len(repo.list_proposals())
    forecast = client.get(endpoint).get_json()
    assert forecast["status"] == "ready"
    assert forecast["sample_count"] == 13
    assert forecast["suggested_action"] == "increase_ventilation"
    assert forecast["prediction_interval"] == 0.95
    assert [point["minute"] for point in forecast["points"]] == [1, 2, 3, 4, 5]
    assert all(point["lower"] <= point["value"] <= point["upper"] for point in forecast["points"])

    sound = client.get("/api/zones/Z05/forecast/sound_level").get_json()
    assert sound["suggested_action"] is None
    assert "Investigate" in sound["recommendation"]
    assert repo.count_sensor_readings() == reading_count
    assert len(repo.list_proposals()) == proposal_count

    assert client.post("/api/simulator/inject", json={"zone_id": "Z02", "sensor_type": "co2", "value": 480}).status_code == 200
    refit = client.get(endpoint).get_json()
    assert refit["sample_count"] == 14
    assert refit["history"][-1]["value"] == 480
    assert refit["points"][0]["value"] < forecast["points"][0]["value"]

    dropout = {"zone_id": "Z02", "sensor_type": "co2", "action": "dropout"}
    assert client.post("/api/simulator/inject", json=dropout).status_code == 200
    assert client.get(endpoint).get_json()["status"] == "unavailable"


def test_forecast_supports_technicians_and_validates_selection(client):
    assert client.post("/api/auth/login", json={"username": "technician", "password": "tech123"}).status_code == 200
    for measurement in ("temperature", "humidity", "co2", "sound_level"):
        assert client.get(f"/api/zones/z01/forecast/{measurement}").get_json()["status"] == "ready"
    assert client.get("/api/zones/Z02/forecast/unknown").status_code == 400
    assert client.get("/api/zones/Z99/forecast/co2").status_code == 404


def test_new_zone_collects_readings_before_forecasting(client):
    assert client.post("/api/auth/login", json={"username": "resident", "password": "resident123"}).status_code == 200
    assert client.post("/api/zones", json={"zone_id": "Z07", "name": "Studio", "floor": "Floor 1"}).status_code == 201
    endpoint = "/api/zones/Z07/forecast/temperature"
    assert client.get(endpoint).get_json()["status"] == "unavailable"
    assert client.post("/api/readings", json={"zone_id": "Z07", "sensor_type": "temperature", "value": 23}).status_code == 201
    result = client.get(endpoint).get_json()
    assert result["status"] == "collecting"
    assert result["sample_count"] == 1
    assert result["points"] == []
