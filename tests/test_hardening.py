"""Guards on the signing key, the ingest server, API timeouts and the worker's shutdown."""
from __future__ import annotations

import http.client
import os
import shutil
import socket
import subprocess
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import kopf
import pytest

from lifeboat import ingest, operator
from lifeboat.config import Config
from lifeboat.k8s_actions import K8sActions
from lifeboat.k8s_plan_store import K8sPlanStore
from lifeboat.lease import LeaseElector
from lifeboat.models import Reading, Step, step_key
from lifeboat.override_store import K8sOverrideStore
from lifeboat.voter import latest_per_source

ROOT = Path(__file__).resolve().parents[1]


# ---- signing key: a key anyone can read in this repository must not protect /override
@pytest.mark.parametrize("secret", [None, "", "  ", "dev-secret-change-me", "replace-with-a-long-random-string"])
def test_operator_refuses_to_start_without_a_private_key(secret, monkeypatch):
    monkeypatch.delenv("LIFEBOAT_HMAC_SECRET", raising=False)
    if secret is not None:
        monkeypatch.setenv("LIFEBOAT_HMAC_SECRET", secret)
    with patch.object(operator, "Lifeboat") as app, pytest.raises(kopf.PermanentError):
        operator.startup(settings=MagicMock())
    app.assert_not_called()


def test_operator_starts_with_a_private_key(monkeypatch):
    monkeypatch.setenv("LIFEBOAT_HMAC_SECRET", "3f9c-private")
    with patch.object(operator, "Lifeboat") as app:
        operator.startup(settings=MagicMock())
    app.return_value.start.assert_called_once()


# ---- ingest: the body length comes from the caller, so it is checked before reading
@pytest.fixture
def server():
    srv = ingest.serve(0, "s", ingest.ReadingBook(), lambda lvl, who: None)
    yield srv.server_address[1]
    srv.shutdown()
    srv.server_close()


def status_for_length(port: int, length: str) -> int:
    with socket.create_connection(("127.0.0.1", port), timeout=5) as s:
        s.sendall(f"POST /readings HTTP/1.1\r\nHost: x\r\nContent-Length: {length}\r\n\r\n".encode())
        resp = http.client.HTTPResponse(s)
        resp.begin()
        return resp.status


@pytest.mark.parametrize("length, status", [
    (str(ingest.MAX_BODY_BYTES + 1), 413), ("-1", 400), ("abc", 400), ("0", 400)])
def test_ingest_checks_the_body_length(server, length, status):
    assert status_for_length(server, length) == status


# ---- LIFEBOAT_API_TIMEOUT_S reaches every Kubernetes client, not only discovery
def test_api_timeout_is_passed_to_every_call():
    step = Step(step_key("suspend_job", "ns", "j"), "suspend_job", "ns", "j")
    actions = K8sActions(Config(api_timeout_s=1.5), MagicMock())
    actions.batch = MagicMock()
    actions.read_original(step)
    actions.apply(step)
    lease = LeaseElector("me", "l", "ns", 15, timeout_s=1.5)
    lease.api = MagicMock()
    lease.api.read_namespaced_lease.return_value.spec.holder_identity = "me"
    lease.try_acquire_or_renew()
    plans = K8sPlanStore("ns", timeout_s=1.5)
    plans.api = MagicMock()
    plans.get()
    overrides = K8sOverrideStore("ns", timeout_s=1.5)
    overrides.core = MagicMock()
    overrides.core.read_namespaced_config_map.return_value.data = {}
    overrides.get()
    overrides.set(None, "op")
    calls = [c for api in (actions.batch, lease.api, plans.api, overrides.core) for c in api.mock_calls
             if "_namespaced_" in c[0] and "." not in c[0]]      # not mock internals
    assert len(calls) >= 6
    assert {c.kwargs.get("_request_timeout") for c in calls} == {1.5}


def test_latest_per_source_keeps_the_newest():
    old, new, other = Reading("S1", 2, 1.0, 9.0), Reading("S1", 0, 2.0, 9.0), Reading("S2", 1, 1.0, 9.0)
    assert latest_per_source([new, old, other]) == {"S1": new, "S2": other}


# ---- worker: SIGTERM while it is still starting must be handled, or the pod waits to be killed
def test_worker_handles_sigterm_before_its_first_store_call(tmp_path):
    for src in ("lifeboat/checkpoint.py", "workloads/worker/worker.py"):   # same layout as its image
        shutil.copy(ROOT / src, tmp_path)
    probe = (
        "import signal, sys\n"
        "import checkpoint\n"
        "def record_event(self, name, kind, unit):\n"
        "    print('handler ready' if callable(signal.getsignal(signal.SIGTERM)) else 'no handler', flush=True)\n"
        "    sys.exit(0)\n"
        "checkpoint.CheckpointStore.record_event = record_event\n"
        "import worker\n")
    env = {**os.environ, "WORK_NAME": "w", "LIFEBOAT_CHECKPOINT_DIR": str(tmp_path),
           "LIFEBOAT_CHECKPOINT_BACKEND": "file",
           "PYTHONPATH": str(tmp_path)}
    out = subprocess.run([sys.executable, "-c", probe], env=env, capture_output=True, text=True,
                         timeout=60, cwd=tmp_path)
    assert "handler ready" in out.stdout, out.stdout + out.stderr
