from coverwise_common.testing import auth_header

ADMIN = auth_header(1, "admin")


def test_categories_seeded_with_counts(client):
    cats = client.get("/catalog/categories").json()
    assert {c["slug"] for c in cats} == {"health", "life", "motor", "travel"}
    assert all(c["plan_count"] >= 3 for c in cats)


def test_list_filter_and_sort(client):
    plans = client.get("/catalog/plans", params={"category": "health", "sort": "premium_asc"}).json()
    assert plans and all(p["category"]["slug"] == "health" for p in plans)
    premiums = [p["base_premium"] for p in plans]
    assert premiums == sorted(premiums)
    cheap = client.get("/catalog/plans", params={"max_premium": 3000}).json()
    assert all(p["base_premium"] <= 3000 for p in cheap)
    assert client.get("/catalog/plans", params={"sort": "evil"}).status_code == 422


def test_plan_detail_and_404(client):
    plan = client.get("/catalog/plans").json()[0]
    detail = client.get(f"/catalog/plans/{plan['id']}").json()
    assert detail["provider"]["name"] and detail["benefits"]
    r = client.get("/catalog/plans/99999")
    assert r.status_code == 404 and r.json()["error"]["code"] == "NOT_FOUND"


def test_admin_crud_and_soft_delete(client):
    providers = client.get("/catalog/providers").json()
    body = {
        "provider_id": providers[0]["id"],
        "category_slug": "health",
        "name": "Test <script>Plan</script>",
        "base_premium": 5000,
        "sum_insured": 400000,
        "term_years": 1,
        "benefits": ["Benefit A", "<b>"],
    }
    assert client.post("/catalog/plans", json=body, headers=auth_header(2)).status_code == 403
    r = client.post("/catalog/plans", json=body, headers=ADMIN)
    assert r.status_code == 201, r.text
    plan = r.json()
    assert "<" not in plan["name"] and plan["benefits"] == ["Benefit A"]
    r = client.put(f"/catalog/plans/{plan['id']}", json={"base_premium": 5500}, headers=ADMIN)
    assert r.json()["base_premium"] == 5500
    assert client.delete(f"/catalog/plans/{plan['id']}", headers=ADMIN).json()["is_active"] is False
    ids = [p["id"] for p in client.get("/catalog/plans").json()]
    assert plan["id"] not in ids
    assert plan["id"] in [p["id"] for p in client.get("/catalog/admin/plans", headers=ADMIN).json()]


def test_admin_validation(client):
    bad = {
        "provider_id": 1,
        "category_slug": "pets",
        "name": "X Plan",
        "base_premium": -1,
        "sum_insured": 1,
        "term_years": 1,
    }
    assert client.post("/catalog/plans", json=bad, headers=ADMIN).status_code == 422
