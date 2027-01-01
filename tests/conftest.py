import json, os, sys, tempfile
from pathlib import Path

import pytest

# The app opens its case store at import time. Point every test run at a throwaway
# SQLite file so tests never touch a real database or a previous run's cases.
os.environ.pop("DATABASE_URL", None)
os.environ.pop("CLAUSE_DATABASE_URL", None)
os.environ["CLAUSE_SQLITE"] = str(Path(tempfile.mkdtemp(prefix="clause-tests-")) / "cases.db")

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from engine import load_policy  # noqa: E402
from engine.policy import Policy  # noqa: E402


@pytest.fixture
def draft_policy_path() -> Path:
    return ROOT / "policies" / "nsap-nfbs.json"


@pytest.fixture
def approved_policy(draft_policy_path) -> Policy:
    """The pinned NFBS policy with a reviewer sign-off applied for evaluation tests.

    The shipped file stays in draft: nothing may be decided from it until a human
    reviewer approves the wording, which is what this fixture simulates.
    """
    policy = load_policy(str(draft_policy_path))
    policy.version = {**policy.version, "label": "v1-test", "status": "approved",
                      "reviewer": "test-reviewer", "approved_at": "2027-01-01T00:00:00+05:30"}
    return policy


@pytest.fixture
def draft_policy(draft_policy_path) -> Policy:
    return load_policy(str(draft_policy_path))
