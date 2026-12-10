import json
import os
import re
import sys
import tempfile
from pathlib import Path

import pytest

# Isolated data folder BEFORE the app is imported (config reads it on import).
_TMP = tempfile.mkdtemp(prefix="orderbridge-test-")
os.environ["DATA_DIR"] = _TMP
os.environ["LLM_PROVIDER"] = "off"
os.environ.pop("ADMIN_USERNAME", None)
os.environ.pop("INITIAL_SETTINGS_FILE", None)

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
FIXTURES = ROOT / "tests" / "fixtures"
ORDERS = FIXTURES / "orders"


def pytest_configure(config):
    if not (ORDERS / "fake_de_hsm.pdf").is_file():
        import subprocess

        subprocess.run([sys.executable, str(ROOT / "scripts" / "make_fake_orders.py")], check=True)


@pytest.fixture
def fake_settings():
    from app.settings_store import DEFAULTS

    s = dict(DEFAULTS)
    s.update(json.loads((FIXTURES / "settings_fake.json").read_text(encoding="utf-8")))
    return s


@pytest.fixture
def fake_customers():
    from app.customers import parse_customer_file

    rows = parse_customer_file("customers_fake.xlsx", (FIXTURES / "customers_fake.xlsx").read_bytes())
    by_code = {c["code"]: c for c in rows}
    return by_code.get


def pdf_bytes(name: str) -> bytes:
    return (ORDERS / name).read_bytes()


def truth(name: str) -> dict:
    return json.loads((FIXTURES / "ground_truth" / (Path(name).stem + ".json")).read_text(encoding="utf-8"))


class FakeModel:
    """Pretends to be an AI model: answers with the rule reader's values plus overrides."""

    name = "fake:model"

    def __init__(self, overrides=None, fail=False):
        self.overrides = overrides or {}
        self.fail = fail
        self.calls = 0

    def complete_json(self, system, user_text, images=None):
        from app.llm.client import LLMError, LLMResponse

        self.calls += 1
        if self.fail:
            raise LLMError("simulated timeout")
        data = {"short_fault": "laite rikki", "manufacturer": "", "uncertain_fields": []}
        data.update(self.overrides)
        return LLMResponse(data=data, raw_text=json.dumps(data), model=self.name, latency_ms=5, cost_usd=0.0001)


@pytest.fixture(scope="session")
def app_client():
    from fastapi.testclient import TestClient

    from app.main import app
    from app.pipeline import run

    # Process uploads synchronously in tests
    run.submit = lambda order_id: run.process_order(order_id)
    with TestClient(app) as client:
        r = client.get("/setup")
        token = re.search(r'name="csrf_token" value="([^"]+)"', r.text).group(1)
        client.post("/setup", data={"csrf_token": token, "username": "admin", "password": "adminpass123",
                                    "password2": "adminpass123", "workspace_name": "Test"})
        client.csrf = token
        yield client


def csrf_of(client) -> str:
    r = client.get("/orders")
    return re.search(r'name="csrf-token" content="([^"]+)"', r.text).group(1)
