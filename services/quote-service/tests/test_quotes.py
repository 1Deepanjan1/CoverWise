import pytest

from app.logic import calculate_premium
from coverwise_common.errors import ApiError
from coverwise_common.testing import auth_header, internal_header
from tests.conftest import PLANS

H = auth_header(5)


def test_premium_engine_health_baseline():
    r = calculate_premium(PLANS[1], {"age": 30})
    assert r["annual_premium"] == 10000
    assert r["tax_amount"] == 1800
    assert r["total_premium"] == 11800


def test_premium_engine_loadings():
    base = calculate_premium(PLANS[1], {"age": 30})["annual_premium"]
    smoker = calculate_premium(PLANS[1], {"age": 30, "smoker": True})["annual_premium"]
    older = calculate_premium(PLANS[1], {"age": 50})["annual_premium"]
    family = calculate_premium(PLANS[1], {"age": 30, "members": 3})["annual_premium"]
    assert smoker > base and older > base and family > base
    two_year = calculate_premium(PLANS[1], {"age": 30, "term_years": 2})
    assert two_year["total_premium"] == round(10000 * 2 * 0.95 * 1.18, 2)


def test_premium_engine_rejects_out_of_range():
    with pytest.raises(ApiError):
        calculate_premium(PLANS[1], {"age": 70})
    with pytest.raises(ApiError):
        calculate_premium(PLANS[1], {"age": 30, "sum_insured": 10_000_000})
    with pytest.raises(ApiError):
        calculate_premium(PLANS[3], {"age": 30, "term_years": 5})


def test_motor_and_travel_factors():
    new_car = calculate_premium(PLANS[4], {"age": 30, "vehicle_age": 0})["annual_premium"]
    old_car = calculate_premium(PLANS[4], {"age": 30, "vehicle_age": 5})["annual_premium"]
    assert old_car < new_car
    week = calculate_premium(PLANS[5], {"age": 30, "trip_days": 7})["annual_premium"]
    month = calculate_premium(PLANS[5], {"age": 30, "trip_days": 30})["annual_premium"]
    assert month > week


def test_create_and_get_quote_ownership(client):
    r = client.post("/quotes", json={"plan_id": 1, "age": 30}, headers=H)
    assert r.status_code == 201, r.text
    q = r.json()
    assert q["status"] == "ACTIVE" and q["total_premium"] == 11800 and q["quote_number"].startswith("QT-")
    assert client.get(f"/quotes/{q['id']}", headers=H).status_code == 200
    assert client.get(f"/quotes/{q['id']}", headers=auth_header(6)).status_code == 404
    assert [x["id"] for x in client.get("/quotes", headers=H).json()] == [q["id"]]


def test_quote_requires_auth_and_valid_input(client):
    assert client.post("/quotes", json={"plan_id": 1, "age": 30}).status_code == 401
    assert client.post("/quotes", json={"plan_id": 1, "age": 10}, headers=H).status_code == 422
    assert client.post("/quotes", json={"plan_id": 999, "age": 30}, headers=H).status_code == 404


def test_compare(client):
    r = client.get("/quotes/compare", params={"plan_ids": "1,2"})
    assert r.status_code == 200
    h = r.json()["highlights"]
    assert h["lowest_premium"] == 2 and h["highest_cover"] == 2 and h["best_rating"] == 1
    assert client.get("/quotes/compare", params={"plan_ids": "1"}).status_code == 400
    assert client.get("/quotes/compare", params={"plan_ids": "1,3"}).status_code == 400
    assert client.get("/quotes/compare", params={"plan_ids": "1;drop"}).status_code == 422


def test_internal_endpoints(client):
    q = client.post("/quotes", json={"plan_id": 1, "age": 30}, headers=H).json()
    assert client.get(f"/internal/quotes/{q['id']}").status_code == 403
    data = client.get(f"/internal/quotes/{q['id']}", headers=internal_header()).json()
    assert data["is_expired"] is False and data["user_id"] == 5
    assert client.post(f"/internal/quotes/{q['id']}/mark-used", headers=internal_header()).json()["status"] == "USED"
