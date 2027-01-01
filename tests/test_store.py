"""The case store keeps facts, states and evidence across requests and restarts."""
from __future__ import annotations

import json

import pytest

from engine.model import Evidence, FactSet, FactState
from store import SQLiteStore, StoreError, load_facts, new_case_id, open_store, reset_store_cache


def sample_facts() -> FactSet:
    fs = FactSet()
    fs.set("breadwinner_deceased", True, Evidence(kind="audio", ref="intake", quote="मेरे पति की मृत्यु हो गई"))
    fs.set("breadwinner_age_at_death", 45)
    fs.propose("children_count", 2)
    fs.get("bpl_status")
    return fs


@pytest.fixture()
def store(tmp_path):
    return SQLiteStore(tmp_path / "cases.db")


def test_roundtrip_keeps_values_states_and_evidence(store):
    store.save("case-a", sample_facts())
    loaded = store.load("case-a")
    assert loaded.confirmed_value("breadwinner_deceased") is True
    assert loaded.confirmed_value("breadwinner_age_at_death") == 45
    assert loaded.get("children_count").state is FactState.CANDIDATE
    assert loaded.get("children_count").candidates == [2]
    assert loaded.get("bpl_status").state is FactState.MISSING
    assert loaded.get("breadwinner_deceased").evidence[0].quote.startswith("मेरे")


def test_unknown_case_is_none(store):
    assert store.load("never-written") is None


def test_two_cases_do_not_share_facts(store):
    store.save("case-a", sample_facts())
    other = FactSet()
    other.set("bpl_status", False)
    store.save("case-b", other)
    assert store.load("case-a").confirmed_value("bpl_status") is None
    assert store.load("case-b").confirmed_value("bpl_status") is False


def test_saving_again_replaces_the_row(store):
    store.save("case-a", sample_facts())
    edited = sample_facts()
    edited.unset("breadwinner_age_at_death")
    store.save("case-a", edited)
    assert store.load("case-a").get("breadwinner_age_at_death").state is FactState.MISSING


def test_removing_a_fact_survives_a_reload(store):
    store.save("case-a", sample_facts())
    loaded = store.load("case-a")
    loaded.unset("bpl_status")
    store.save("case-a", loaded)
    assert store.load("case-a").get("bpl_status").state is FactState.MISSING


def test_cases_survive_a_new_connection(tmp_path):
    path = tmp_path / "cases.db"
    SQLiteStore(path).save("case-a", sample_facts())
    reopened = SQLiteStore(path)
    assert reopened.load("case-a").confirmed_value("breadwinner_age_at_death") == 45


def test_events_are_appended_newest_first(store):
    store.log("case-a", "fact_removed", {"field": "bpl_status"})
    store.log("case-a", "reset")
    events = store.events("case-a")
    assert [e["kind"] for e in events] == ["reset", "fact_removed"]
    assert events[1]["detail"] == {"field": "bpl_status"}


def test_events_are_scoped_to_their_case(store):
    store.log("case-a", "reset")
    assert store.events("case-b") == []


def test_healthy_reports_the_store(store):
    assert store.healthy() is True
    assert store.backend() == "sqlite"


def test_case_ids_are_unguessable():
    ids = {new_case_id() for _ in range(50)}
    assert len(ids) == 50
    assert all(len(i) >= 30 for i in ids)


def test_snapshot_roundtrip_is_lossless():
    facts = sample_facts()
    restored = load_facts(json.dumps(facts.snapshot()))
    assert restored.snapshot() == facts.snapshot()


def test_open_store_uses_the_sqlite_path_from_the_environment(tmp_path, monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("CLAUSE_DATABASE_URL", raising=False)
    monkeypatch.setenv("CLAUSE_SQLITE", str(tmp_path / "env.db"))
    reset_store_cache()
    store = open_store()
    assert store.backend() == "sqlite"
    store.save("case-a", sample_facts())
    assert store.load("case-a") is not None
    reset_store_cache()


def test_open_store_picks_postgres_when_a_database_url_is_set(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:pass@example.invalid/db")
    reset_store_cache()
    store = open_store()
    assert store.backend() == "postgres"
    # No network here: an unreachable host reports unhealthy rather than raising
    # out of the health check.
    assert store.healthy() is False
    reset_store_cache()


def test_store_error_is_a_runtime_error(tmp_path):
    store = SQLiteStore(tmp_path / "cases.db")
    store.path = str(tmp_path / "missing-dir" / "nested" / "cases.db")
    with pytest.raises(StoreError):
        store.load("case-a")


def test_building_a_postgres_store_does_not_connect(monkeypatch):
    """On a serverless host the store is built at import; that must not raise."""
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:pass@127.0.0.1:1/db")
    reset_store_cache()
    store = open_store()
    assert store.backend() == "postgres"
    with pytest.raises(StoreError):
        store.load("case-a")
    reset_store_cache()


def test_postgres_store_speaks_the_http_api(monkeypatch):
    """No driver, no TCP: one POST per query, and the secret stays in the header."""
    import urllib.request

    from store import PostgresStore

    calls = []

    class FakeResponse:
        def __init__(self, body):
            self._body = json.dumps(body).encode()

        def read(self):
            return self._body

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def fake_urlopen(request, timeout=None):
        payload = json.loads(request.data.decode())
        calls.append({"url": request.full_url, "query": payload["query"],
                      "params": payload["params"],
                      "header": request.get_header("Neon-connection-string")})
        if payload["query"].strip().upper().startswith("SELECT FACTS"):
            return FakeResponse({"rows": [{"facts": {"bpl_status": {"value": True, "state": "confirmed"}}}]})
        return FakeResponse({"rows": []})

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    store = PostgresStore("postgresql://neondb_owner:topsecret@ep-test.ap-southeast-1.aws.neon.tech/neondb?sslmode=require")
    assert store.endpoint == "https://ep-test.ap-southeast-1.aws.neon.tech/sql"
    assert store.backend() == "postgres"

    facts = store.load("case-a")
    assert facts.confirmed_value("bpl_status") is True
    store.save("case-a", sample_facts())
    store.log("case-a", "fact_removed", {"field": "bpl_status"})

    assert calls and all(c["url"] == store.endpoint for c in calls)
    assert all(c["header"] == store.url for c in calls)
    assert any("CREATE TABLE IF NOT EXISTS cases" in c["query"] for c in calls)
    assert any("INSERT INTO cases" in c["query"] for c in calls)
    assert all("topsecret" not in c["query"] for c in calls)
    # the facts travel as a jsonb parameter, not spliced into the statement
    insert = next(c for c in calls if "INSERT INTO cases" in c["query"])
    assert insert["params"][0] == "case-a"
    assert json.loads(insert["params"][1])["breadwinner_deceased"]["value"] is True
