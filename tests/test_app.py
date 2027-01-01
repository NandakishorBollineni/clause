"""The demo app must show the same decisions the engine makes, and must pause when a fact goes."""
import pytest
from fastapi.testclient import TestClient

from app.server import app, state


@pytest.fixture
def client():
    state.clear()
    with TestClient(app) as c:
        yield c
    state.clear()


def test_case_page_shows_a_decision(client):
    r = client.get("/")
    assert r.status_code == 200
    assert "Likely eligible" in r.text
    assert "Confirmed facts" in r.text


def test_removing_a_fact_pauses_the_case(client):
    assert client.post("/facts/breadwinner_age_at_death/remove", follow_redirects=True).status_code == 200
    page = client.get("/").text
    assert "Paused, nothing decided" in page
    assert "breadwinner_age_at_death" in page
    assert "Likely eligible" not in page
    api = client.get("/api/case").json()
    assert api["verdict"] == "needs_review"
    assert "breadwinner_age_at_death" in api["missing"]


def test_reset_restores_the_case(client):
    client.post("/facts/breadwinner_age_at_death/remove", follow_redirects=True)
    client.post("/reset", follow_redirects=True)
    assert "Likely eligible" in client.get("/").text


def test_clause_page_shows_the_quote_and_source(client):
    r = client.get("/clause/nfbs.c1.loss_and_age")
    assert r.status_code == 200
    assert "Bereaved households that have lost the bread-winner" in r.text
    assert "sha256" in r.text and "darpg.gov.in" in r.text


def test_clause_image_is_a_png(client):
    r = client.get("/clause/nfbs.c1.loss_and_age.png")
    assert r.status_code == 200
    assert r.headers["content-type"] == "image/png"
    assert r.content[:8] == b"\x89PNG\r\n\x1a\n"


def test_what_if_shows_the_flip_and_keeps_the_original(client):
    r = client.post("/what-if", data={"field": "breadwinner_age_at_death", "value": "60"})
    assert r.status_code == 200
    assert "likely_eligible" in r.text and "likely_ineligible" in r.text
    assert "The original case is untouched" in r.text
    # the live case is unchanged
    assert "Likely eligible" in client.get("/").text


def test_unknown_clause_is_a_404(client):
    assert client.get("/clause/does.not.exist").status_code == 404


def test_serverless_prefix_is_stripped(client):
    # Vercel forwards /api/index<original path>; the app must still answer at the original path
    r = client.get("/api/index/api/case")
    assert r.status_code == 200
    assert r.json()["verdict"] in {"likely_eligible", "likely_ineligible", "needs_review"}


def test_vercel_rewrite_keeps_the_path():
    """Vercel must append the original path, or every route collapses to the root page."""
    import json, pathlib
    cfg = json.loads(pathlib.Path("vercel.json").read_text())
    dest = cfg["rewrites"][0]["destination"]
    assert dest.endswith("/$1"), dest
