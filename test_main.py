import pytest
from fastapi.testclient import TestClient
import main

@pytest.fixture(autouse=True)
def clean(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    main.REPORTS.clear()
    main.CASES.clear()
    main.MATCHED_SIGNATURES.clear()

client = TestClient(main.app)

def post(kind, text, location="Secunderabad Station", lat=17.4344, lng=78.5013, time="2026-12-10T09:00", contact="a@b.co", imei=None):
    data = {"type": kind, "text": text, "location": location, "lat": str(lat), "lng": str(lng), "time": time, "contact": contact}
    if imei:
        data["imei"] = imei
    return client.post("/api/reports", data=data)

def test_pii_is_masked():
    res = post("LOST", "Lost ID card 21B01A0501 email me at user@test.com")
    assert res.status_code == 201
    assert "[hidden]" in res.json()["text"]

def test_rejects_bad_input():
    assert post("LOST", "x").status_code == 422
    assert post("LOST", "black water bottle", lat=999).status_code == 422
    assert post("LOST", "black water bottle", contact="nope").status_code == 422
    assert post("LOST", "lost samsung phone", imei="12345").status_code == 422

def test_global_match_beyond_campus_and_no_duplicates():
    post("FOUND", "black steel bottle with blue dragon sticker", location="Hyderabad Airport", lat=17.2403, lng=78.4294, time="2026-12-10T10:00")
    post("LOST", "black steel bottle", location="Gachibowli Circle", lat=17.4401, lng=78.3489, time="2026-12-10T09:00")
    # Re-submitting the identical lost report must NOT produce duplicate 80% cards
    post("LOST", "black steel bottle", location="Gachibowli Circle", lat=17.4401, lng=78.3489, time="2026-12-10T09:00")
    cases = client.get("/api/cases").json()
    assert len(cases) == 1
    assert "criteria" not in cases[0] and "dragon" not in cases[0]["question"].lower()

def test_valid_imei_hardware_match():
    valid_sample_imei = "356938035643809"
    res = post("LOST", "Lost black Galaxy S24 phone", imei=valid_sample_imei, time="2026-12-10T09:00")
    assert res.status_code == 201
    assert res.json()["imei_registered"] is True
    post("FOUND", "Found black Samsung smartphone near metro", imei=valid_sample_imei, time="2026-12-10T10:00")
    cases = client.get("/api/cases").json()
    assert len(cases) == 1
    assert cases[0]["score"] == 0.99


def test_found_before_lost_is_not_matched():
    post("FOUND", "black steel bottle", time="2026-12-10T08:00")
    post("LOST", "black steel bottle", time="2026-12-10T09:00")
    assert client.get("/api/cases").json() == []

def test_claim_flow_and_lockout():
    post("FOUND", "black steel bottle with blue dragon sticker", time="2026-12-10T10:00")
    post("LOST", "black steel bottle", time="2026-12-10T09:00")
    cid = client.get("/api/cases").json()[0]["id"]
    assert client.post(f"/api/cases/{cid}/claim", json={"answer": "no idea"}).json()["verified"] is False
    assert client.post(f"/api/cases/{cid}/claim", json={"answer": "a dragon sticker"}).json()["verified"] is True

