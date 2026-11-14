"""Offline process boundaries and sanitization; no native session is authenticated."""

import asyncio
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import httpx
import pytest
from test_realtime import FakeTransport
from test_session_restore import account_rows, config, seed

from ebinex_sdk import ClientConfig, Credentials, EbinexClient
from ebinex_sdk.storage import ProtectedStore
from ebinex_sdk.transports.http import HttpxTransport
from tools import native_process_restart_probe as restart


def test_child_without_opt_in_never_reads_store_or_prompts(tmp_path: Path) -> None:
    result = subprocess.run(
        [
            sys.executable,
            "tools/native_process_restart_probe.py",
            "--restore-child",
            "--data-directory",
            str(tmp_path / "data"),
            "--key-file",
            str(tmp_path / "key"),
        ],
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    assert result.returncode == 2
    assert "requires --live-read-only" in result.stderr
    assert "Email" not in result.stderr
    assert list(tmp_path.iterdir()) == []


async def test_real_subprocess_result_is_sanitized_and_pid_is_compared(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    child = tmp_path / "child.py"
    child.write_text(
        "import os, sys\n"
        "assert 'EBINEX_PASSWORD' not in os.environ\n"
        "assert 'synthetic-secret-environment' not in ' '.join(sys.argv)\n"
        'print(\'{"ok": true, "restored": true, "test_account_confirmed": true, '
        '"query_connected": true, "inventory_queried": true, "orders_ready": false, '
        '"category": null}\')',
        encoding="utf-8",
    )
    monkeypatch.setenv("EBINEX_PASSWORD", "synthetic-secret-environment")
    monkeypatch.setattr(restart, "__file__", str(child))
    result = await restart.run_child(tmp_path / "data", tmp_path / "key", budget_seconds=5)
    assert result["ok"] is True
    assert result["different_process"] is True
    assert "pid" not in result


async def test_child_creation_failure_is_sanitized(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fail_create(*args: object, **kwargs: object) -> asyncio.subprocess.Process:
        raise OSError("synthetic-secret-startup")

    monkeypatch.setattr(restart.asyncio, "create_subprocess_exec", fail_create)
    result = await restart.run_child(tmp_path / "data", tmp_path / "key", budget_seconds=5)
    assert result["ok"] is False
    assert result["category"] == "startup"
    assert "synthetic-secret" not in json.dumps(result)


async def test_nonzero_exit_cannot_claim_success(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    child = tmp_path / "nonzero_child.py"
    child.write_text(
        'print(\'{"ok": true, "restored": true, "test_account_confirmed": true, '
        '"query_connected": true, "inventory_queried": true, "orders_ready": false, '
        '"category": null}\')\nraise SystemExit(4)',
        encoding="utf-8",
    )
    monkeypatch.setattr(restart, "__file__", str(child))
    result = await restart.run_child(tmp_path / "data", tmp_path / "key", budget_seconds=5)
    assert result["ok"] is False
    assert result["category"] == "child_exit"


@pytest.mark.parametrize(
    "payload",
    [
        '{"ok": true, "token": "synthetic-secret"}',
        '{"ok": false, "category": "synthetic-secret"}',
        "synthetic-secret",
    ],
)
async def test_unexpected_child_output_never_reaches_report(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    payload: str,
) -> None:
    child = tmp_path / "invalid_child.py"
    child.write_text(f"print({payload!r})", encoding="utf-8")
    monkeypatch.setattr(restart, "__file__", str(child))
    result = await restart.run_child(tmp_path / "data", tmp_path / "key", budget_seconds=5)
    assert result["ok"] is False
    assert result["category"] == "invalid_child_output"
    assert "synthetic-secret" not in json.dumps(result)


async def test_timeout_stops_child_before_returning(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    child = tmp_path / "slow_child.py"
    marker = tmp_path / "finished"
    child.write_text(
        f"import time\nfrom pathlib import Path\ntime.sleep(1)\n"
        f"Path({str(marker)!r}).write_text('unexpected')\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(restart, "__file__", str(child))
    result = await restart.run_child(tmp_path / "data", tmp_path / "key", budget_seconds=0.01)
    assert result["category"] == "timeout"
    assert result["child_stopped"] is True
    assert not marker.exists()


async def test_cancellation_waits_for_child_shutdown(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    child = tmp_path / "waiting_child.py"
    child.write_text("import time\ntime.sleep(30)\n", encoding="utf-8")
    monkeypatch.setattr(restart, "__file__", str(child))
    created = asyncio.Event()
    processes: list[asyncio.subprocess.Process] = []
    create = asyncio.create_subprocess_exec

    async def capture_process(*args: object, **kwargs: object) -> asyncio.subprocess.Process:
        process = await create(*args, **kwargs)  # type: ignore[arg-type]
        processes.append(process)
        created.set()
        return process

    monkeypatch.setattr(restart.asyncio, "create_subprocess_exec", capture_process)
    task = asyncio.create_task(
        restart.run_child(tmp_path / "data", tmp_path / "key", budget_seconds=5)
    )
    await asyncio.wait_for(created.wait(), timeout=5)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert processes[0].returncode is not None


def test_parent_without_opt_in_does_not_prompt_or_create_report(tmp_path: Path) -> None:
    report = tmp_path / "report.json"
    result = subprocess.run(
        [sys.executable, "tools/native_process_restart_probe.py", "--report", str(report)],
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    assert result.returncode == 2
    assert "Email" not in result.stderr
    assert not report.exists()


@pytest.mark.parametrize("different_identity", [False, True])
async def test_query_restore_checks_real_sdk_binding_and_releases_store(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    different_identity: bool,
) -> None:
    settings = config(tmp_path)
    await seed(settings)
    paths: list[str] = []

    def respond(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.path)
        assert request.url.path != "/auth/login"
        if request.url.path == "/users":
            identity = "different-private-identity" if different_identity else "synthetic-principal"
            return httpx.Response(200, json={"id": identity})
        assert request.url.path == "/users/listAccounts"
        return httpx.Response(200, json=account_rows())

    clients: list[EbinexClient] = []

    def client_factory(credentials: Credentials | None, options: ClientConfig) -> EbinexClient:
        assert credentials is None
        client = EbinexClient(
            config=options,
            websocket=FakeTransport(),
            http=HttpxTransport(options, transport=httpx.MockTransport(respond)),
        )

        async def inventory() -> tuple[object, ...]:
            return ()

        monkeypatch.setattr(client.market, "list_assets", inventory)
        clients.append(client)
        return client

    monkeypatch.setattr(restart, "EbinexClient", client_factory)
    result = await restart.query(settings)
    assert result.ok is not different_identity
    assert result.restored is not different_identity
    assert result.category == ("authentication" if different_identity else None)
    assert "/users" in paths
    assert not clients[0].is_connected
    assert clients[0]._context._owned_stores == []
    serialized = result.model_dump_json()
    for private in (
        "synthetic-principal",
        "synthetic-test",
        "synthetic-token",
        "different-private",
    ):
        assert private not in serialized
    assert settings.auth_persistence.storage is not None
    reopened = ProtectedStore(settings.auth_persistence.storage)
    await reopened.open()
    await reopened.close()


@pytest.mark.parametrize("cleanup_failure", [False, True])
def test_main_confirms_cleanup_only_after_context_exit_succeeds(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    cleanup_failure: bool,
) -> None:
    report = tmp_path / "report.json"
    private = tmp_path / "private"
    private.mkdir()
    exits: list[bool] = []

    class Temporary:
        def __init__(self, **kwargs: Any) -> None:
            pass

        def __enter__(self) -> str:
            return str(private)

        def __exit__(self, *args: object) -> None:
            exits.append(True)
            if cleanup_failure:
                raise OSError("synthetic-secret-cleanup")
            private.rmdir()

    async def synthetic_probe(*args: object, **kwargs: Any) -> None:
        kwargs["report"].update(
            process_restart_confirmed=True,
            temporary_storage_removed_after_run=False,
        )

    prompts = iter(("synthetic@example.invalid", "synthetic-password"))
    monkeypatch.setattr(restart.getpass, "getpass", lambda _: next(prompts))
    monkeypatch.setattr(restart.tempfile, "TemporaryDirectory", Temporary)
    monkeypatch.setattr(restart, "probe", synthetic_probe)
    monkeypatch.setattr(restart.logging, "disable", lambda _: None)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "native_process_restart_probe.py",
            "--live-read-only",
            "--report",
            str(report),
        ],
    )
    if cleanup_failure:
        with pytest.raises(SystemExit) as stopped:
            restart.main()
        assert stopped.value.code == 1
    else:
        restart.main()
    assert exits == [True]
    result = json.loads(report.read_text(encoding="utf-8"))
    assert result["temporary_storage_removed_after_run"] is not cleanup_failure
    assert "synthetic-secret" not in report.read_text(encoding="utf-8")
    assert private.exists() is cleanup_failure
