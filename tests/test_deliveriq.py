"""Automated pytest suite verifying DeliverIQ ML, operations, idempotency, RBAC & webhooks."""
import os
import sys
from pathlib import Path
import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# Use isolated test SQLite DB
TEST_DB = ROOT / "test_deliveriq.db"
if TEST_DB.exists():
    TEST_DB.unlink()
os.environ["DATABASE_URL"] = f"sqlite:///{TEST_DB.as_posix()}"
os.environ["WORKER_ENABLED"] = "false"

from app.main import app  # noqa: E402
from ml.features import haversine_km, parse_excel_or_hhmm_minutes  # noqa: E402


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c
    if TEST_DB.exists():
        try:
            TEST_DB.unlink()
        except PermissionError:
            pass


def test_haversine_and_time_parsing():
    d = haversine_km(19.0760, 72.8777, 19.1260, 72.9277)
    assert 7.0 < d < 8.5
    assert parse_excel_or_hhmm_minutes("19:30") == 1170.0
    assert parse_excel_or_hhmm_minutes("0.5") == 720.0
    assert parse_excel_or_hhmm_minutes("0.458333333") == 660.0
    assert parse_excel_or_hhmm_minutes("NaN") is None


def test_health_and_models_loaded(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["ml_loaded"] is True

    m = client.get("/api/models")
    assert m.status_code == 200
    md = m.json()
    assert len(md["models"]) == 4
    names = {x["model_name"] for x in md["models"]}
    assert "Linear Regression" in names
    assert "XGBoost Regressor" in names
    # Leakage sanity: target must not be in feature list
    for model in md["models"]:
        assert "Time_taken (min)" not in model["features"]
        assert "actual_delivery_time_min" not in model["features"]
        assert 0.0 < model["r2"] < 1.0
        assert model["mae"] > 0


def test_live_prediction_and_local_factors(client):
    rests = client.get("/api/restaurants").json()
    rid = rests[0]["id"]
    resp = client.post("/api/models/predict", json={
        "restaurant_id": rid,
        "customer_lat": rests[0]["latitude"] + 0.065,
        "customer_lon": rests[0]["longitude"] + 0.055,
        "weather": "Stormy",
        "traffic": "Jam",
        "multiple_deliveries": 2,
        "rider_rating": 4.0,
        "rider_age": 34,
        "vehicle_condition": 0,
        "promised_eta_min": 28,
        "order_hour": 20,
    })
    assert resp.status_code == 200
    data = resp.json()
    assert data["confidence_low_min"] <= data["predicted_eta_min"] <= data["confidence_high_min"]
    assert data["risk_level"] == "HIGH"
    assert len(data["top_factors"]) >= 1


def test_order_creation_idempotent_alerts_and_actual_outcome(client):
    rests = client.get("/api/restaurants").json()
    rest = rests[0]

    create = client.post("/api/orders", json={
        "restaurant_id": rest["id"],
        "customer_name": "Pytest Customer",
        "customer_lat": rest["latitude"] + 0.072,
        "customer_lon": rest["longitude"] + 0.062,
        "weather": "Stormy",
        "traffic": "Jam",
        "multiple_deliveries": 2,
        "promised_eta_min": 25,
        "order_hour": 20,
    })
    assert create.status_code == 201
    oid = create.json()["order"]["id"]
    assert create.json()["alert"] is not None

    alerts_before = [a for a in client.get(f"/api/alerts?restaurant_id={rest['id']}").json() if a["order_id"] == oid]
    assert len(alerts_before) == 1

    # Re-predict 3 times — MUST remain idempotent (no duplicate alerts!)
    for _ in range(3):
        rp = client.post(f"/api/orders/{oid}/predict")
        assert rp.status_code == 200

    alerts_after = [a for a in client.get(f"/api/alerts?restaurant_id={rest['id']}").json() if a["order_id"] == oid]
    assert len(alerts_after) == 1

    # Action the alert: assign recommended rider + update promised ETA
    aid = alerts_after[0]["id"]
    act = client.post(f"/api/alerts/{aid}/action", json={
        "status": "ACTIONED",
        "assign_recommended_rider": True,
        "update_promised_eta_to_suggested": True,
    })
    assert act.status_code == 200
    assert act.json()["alert"]["status"] == "ACTIONED"

    # Mark delivered with actual delivery time and verify error calculation
    upd = client.patch(f"/api/orders/{oid}", json={"status": "DELIVERED", "actual_eta_min": 41.0})
    assert upd.status_code == 200
    ord_out = upd.json()["order"]
    assert ord_out["status"] == "DELIVERED"
    assert ord_out["actual_eta_min"] == 41.0
    assert ord_out["prediction_error_min"] is not None


def test_inbound_pos_webhook_auth_and_idempotency(client):
    rest = client.get("/api/restaurants").json()[0]
    payload = {
        "external_order_id": "POS-TEST-9001",
        "customer_name": "Webhook Tester",
        "customer_lat": rest["latitude"] + 0.04,
        "customer_lon": rest["longitude"] + 0.035,
        "weather": "Cloudy",
        "traffic": "High",
        "promised_eta_min": 30,
    }
    # Missing API key rejected
    assert client.post("/api/integrations/webhook/order", json=payload).status_code == 401
    # Invalid API key rejected
    assert client.post("/api/integrations/webhook/order", json=payload, headers={"X-API-Key": "bad"}).status_code == 401

    # Valid API key succeeds
    ok = client.post("/api/integrations/webhook/order", json=payload, headers={"X-API-Key": rest["api_key"]})
    assert ok.status_code == 201
    assert ok.json()["status"] == "accepted"
    assert ok.json()["recommended_rider"] is not None

    # Idempotent replay on same external_order_id
    rep = client.post("/api/integrations/webhook/order", json=payload, headers={"X-API-Key": rest["api_key"]})
    assert rep.status_code == 201
    assert rep.json()["idempotent_replay"] is True


def test_rbac_multi_restaurant_isolation(client):
    login = client.post("/api/auth/login", json={
        "email": "manager@pizzahub.in",
        "password": "manager123",
    })
    assert login.status_code == 200
    token = login.json()["access_token"]
    mgr_rest_id = login.json()["user"]["restaurant_id"]
    headers = {"Authorization": f"Bearer {token}"}

    # Manager only sees own restaurant
    rests = client.get("/api/restaurants", headers=headers).json()
    assert len(rests) == 1
    assert rests[0]["id"] == mgr_rest_id

    # Accessing another tenant is forbidden
    other_id = 2 if mgr_rest_id != 2 else 1
    forbidden = client.get(f"/api/restaurants/{other_id}", headers=headers)
    assert forbidden.status_code == 403


def test_simulator_replay(client):
    rest = client.get("/api/restaurants").json()[0]
    res = client.post("/api/simulator/run", json={
        "restaurant_id": rest["id"],
        "scenario": "rainy_heavy_traffic",
        "order_count": 4,
    })
    assert res.status_code == 200
    data = res.json()
    assert data["is_simulated"] is True
    assert data["summary"]["total_orders"] == 4
    assert all(e["is_simulated"] is True for e in data["events"])
