"""Offline safeguards for the experimental single-order contract probe."""

import asyncio
import json
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from test_session_restore import binding, config

from ebinex_sdk import Balance, Order, OrderRequest
from ebinex_sdk._realtime import ReceivedEvent
from ebinex_sdk.models.enums import Direction
from ebinex_sdk.storage import JournalEntry, ProtectedStore
from tools import native_demo_order_probe as probe


def entry() -> JournalEntry:
    return JournalEntry(
        signal_id="diagnostic-single-order-v1",
        client_order_id="synthetic-client-order",
        intent_hash="a" * 64,
        state="INTENDED",
        generation=1,
        intended_entry_at=datetime(2026, 11, 14, 12, 1, tzinfo=UTC),
        request=OrderRequest(
            symbol="BTCUSDX", direction=Direction.CALL, investment="1", timeframe="M1"
        ),
    )


def test_flags_fail_before_credentials_or_report(tmp_path: Path) -> None:
    result = subprocess.run(
        [
            sys.executable,
            "tools/native_demo_order_probe.py",
            "--live-demo-order",
            "--report",
            str(tmp_path / "report.json"),
        ],
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    assert result.returncode == 2
    assert "Email" not in result.stderr
    assert not (tmp_path / "report.json").exists()


@pytest.mark.parametrize(
    "alter",
    [
        ("--environment", "REAL"),
        ("--investment", "2"),
        ("--max-orders", "2"),
        ("--symbol", "ETHUSDX"),
    ],
)
def test_any_scope_expansion_rejected_before_prompt(tmp_path: Path, alter: tuple[str, str]) -> None:
    arguments = [
        "--live-demo-order",
        "--allow-unverified-order-contract",
        "--environment",
        "TEST",
        "--symbol",
        "BTCUSDX",
        "--investment",
        "1",
        "--max-orders",
        "1",
        "--data-directory",
        str(tmp_path / "data"),
        "--key-file",
        str(tmp_path / "key"),
        "--report",
        str(tmp_path / "report.json"),
    ]
    arguments[arguments.index(alter[0]) + 1] = alter[1]
    result = subprocess.run(
        [sys.executable, "tools/native_demo_order_probe.py", *arguments],
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    assert result.returncode == 2
    assert "Email" not in result.stderr


async def test_journal_dispatching_is_durable_before_single_sdk_transport_send(
    tmp_path: Path,
) -> None:
    settings = config(tmp_path).auth_persistence.storage
    assert settings is not None
    store = ProtectedStore(settings)
    await store.open()
    calls: list[str] = []

    class Transport:
        async def send(self, message: str) -> None:
            durable = await store.read_journal(binding(), entry().signal_id)
            assert durable is not None and durable.state == "DISPATCHING"
            calls.append(message)

    try:
        await probe.dispatch_once(
            store,
            binding(),
            entry(),
            {"clientOrderId": "synthetic-client-order"},
            Transport(),
            lambda: None,
        )
        assert len(calls) == 1
        durable = await store.read_journal(binding(), entry().signal_id)
        assert durable is not None and durable.state == "UNKNOWN"
        with pytest.raises(probe.ProbeBlocked):
            await probe.dispatch_once(store, binding(), entry(), {}, Transport(), lambda: None)
        assert len(calls) == 1
    finally:
        await store.close()


async def test_persistence_failure_prevents_every_byte(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = config(tmp_path).auth_persistence.storage
    assert settings is not None
    store = ProtectedStore(settings)
    await store.open()
    sent = False

    class Transport:
        async def send(self, message: str) -> None:
            nonlocal sent
            sent = True

    async def fail(*args: Any) -> None:
        raise OSError("synthetic-private-storage")

    monkeypatch.setattr(store, "write_journal", fail)
    try:
        with pytest.raises(OSError):
            await probe.dispatch_once(store, binding(), entry(), {}, Transport(), lambda: None)
        assert not sent
    finally:
        await store.close()


@pytest.mark.parametrize("cancelled", [False, True])
async def test_ambiguous_send_is_unknown_without_retry(tmp_path: Path, cancelled: bool) -> None:
    settings = config(tmp_path).auth_persistence.storage
    assert settings is not None
    store = ProtectedStore(settings)
    await store.open()
    calls = 0

    class Transport:
        async def send(self, message: str) -> None:
            nonlocal calls
            calls += 1
            if cancelled:
                raise asyncio.CancelledError
            raise OSError("synthetic-private-send")

    try:
        with pytest.raises(asyncio.CancelledError if cancelled else OSError):
            await probe.dispatch_once(store, binding(), entry(), {}, Transport(), lambda: None)
        durable = await store.read_journal(binding(), entry().signal_id)
        assert durable is not None and durable.state == "UNKNOWN"
        assert calls == 1
    finally:
        await store.close()


@pytest.mark.parametrize(
    "body",
    [
        {"receipt-id": "synthetic-client-order"},
        {"clientOrderId": "wrong", "id": "broker", "status": "PENDING"},
        {
            "clientOrderId": "synthetic-client-order",
            "id": "broker",
            "status": "PENDING",
            "accountId": "wrong",
        },
    ],
)
def test_receipts_or_mismatched_orders_are_never_acceptance(body: dict[str, object]) -> None:
    assert probe.correlate(json.dumps(body), entry(), binding()) is None


async def test_second_preflight_failure_after_journal_prevents_bytes(tmp_path: Path) -> None:
    settings = config(tmp_path).auth_persistence.storage
    assert settings is not None
    store = ProtectedStore(settings)
    await store.open()
    calls = 0
    checks = 0

    class Transport:
        async def send(self, message: str) -> None:
            nonlocal calls
            calls += 1

    def preflight() -> None:
        nonlocal checks
        checks += 1
        if checks == 2:
            raise probe.ProbeBlocked("price_expired")

    try:
        with pytest.raises(probe.ProbeBlocked):
            await probe.dispatch_once(store, binding(), entry(), {}, Transport(), preflight)
        assert calls == 0
        durable = await store.read_journal(binding(), entry().signal_id)
        assert durable is not None and durable.state == "UNKNOWN"
    finally:
        await store.close()
    await store.open()
    try:
        with pytest.raises(probe.ProbeBlocked):
            await probe.dispatch_once(store, binding(), entry(), {}, Transport(), lambda: None)
        assert calls == 0
    finally:
        await store.close()


async def test_missing_dispatching_readback_prevents_bytes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = config(tmp_path).auth_persistence.storage
    assert settings is not None
    store = ProtectedStore(settings)
    await store.open()
    sent = False

    class Transport:
        async def send(self, message: str) -> None:
            nonlocal sent
            sent = True

    async def unreadable(*args: object) -> None:
        return None

    monkeypatch.setattr(store, "read_journal", unreadable)
    try:
        with pytest.raises(probe.ProbeBlocked):
            await probe.dispatch_once(store, binding(), entry(), {}, Transport(), lambda: None)
        assert not sent
    finally:
        await store.close()


def test_exact_client_id_and_full_intent_are_required_for_acceptance() -> None:
    body = {
        "id": "synthetic-broker",
        "accountId": binding().account_id,
        "clientOrderId": entry().client_order_id,
        "symbol": "BTCUSDX",
        "binaryOrderType": "OPTION",
        "candleTimeFrame": "M1",
        "direction": "BULL",
        "invest": 1,
        "status": "PENDING",
        "environment": "TEST",
    }
    assert probe.correlate(json.dumps(body), entry(), binding()) is not None
    assert (
        probe.correlate(
            json.dumps({"data": {"event": "single_user_order", "payload": body}}),
            entry(),
            binding(),
        )
        is not None
    )
    wrong_case = {**body, "clientOrderID": body["clientOrderId"]}
    del wrong_case["clientOrderId"]
    assert probe.correlate(json.dumps(wrong_case), entry(), binding()) is None
    assert probe.correlate(json.dumps({**body, "environment": "REAL"}), entry(), binding()) is None
    assert probe.correlate(json.dumps({**body, "invest": True}), entry(), binding()) is None


def test_preview_writes_safe_concrete_scope_without_credentials_or_store(tmp_path: Path) -> None:
    report = tmp_path / "preview.json"
    result = subprocess.run(
        [
            sys.executable,
            "tools/native_demo_order_probe.py",
            "--live-demo-order",
            "--allow-unverified-order-contract",
            "--environment",
            "TEST",
            "--symbol",
            "BTCUSDX",
            "--investment",
            "1",
            "--max-orders",
            "1",
            "--data-directory",
            str(tmp_path / "data"),
            "--key-file",
            str(tmp_path / "key"),
            "--report",
            str(report),
            "--preview",
        ],
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    assert result.returncode == 0
    assert "Email" not in result.stderr
    result_report = json.loads(report.read_text(encoding="utf-8"))
    assert result_report["preview_only"] is True
    assert result_report["proof_omitted"] is True
    assert result_report["public_orders_place_used"] is False
    assert result_report["transport_send_invoked"] is False
    assert not (tmp_path / "data").exists()
    assert str(tmp_path) not in report.read_text(encoding="utf-8")


@pytest.mark.parametrize("location", ["key", "data/report.json"])
def test_report_must_not_overwrite_key_or_private_store(tmp_path: Path, location: str) -> None:
    report = tmp_path / location
    report.parent.mkdir(exist_ok=True)
    report.write_text("synthetic-private-preserved", encoding="utf-8")
    result = subprocess.run(
        [
            sys.executable,
            "tools/native_demo_order_probe.py",
            "--live-demo-order",
            "--allow-unverified-order-contract",
            "--environment",
            "TEST",
            "--symbol",
            "BTCUSDX",
            "--investment",
            "1",
            "--max-orders",
            "1",
            "--data-directory",
            str(tmp_path / "data"),
            "--key-file",
            str(tmp_path / "key"),
            "--report",
            str(report),
            "--preview",
        ],
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    assert result.returncode == 2
    assert "Email" not in result.stderr
    assert report.read_text(encoding="utf-8") == "synthetic-private-preserved"


def test_parameters_collection_is_indexed_by_key_before_default_coin_selection() -> None:
    assert (
        probe._asset(
            [
                {"key": "UNRELATED_SETTING", "value": "synthetic-private-ignored"},
                {"key": "DEFAULT_COIN", "value": "usd"},
            ]
        )
        == "USD"
    )


def test_native_usdt_wire_asset_is_supported_without_changing_balance_display_label() -> None:
    wire_asset = probe._asset([{"key": "DEFAULT_COIN", "value": "USDT"}])
    assert wire_asset == "USDT"
    probe.validate_balance(
        Balance(account_id="synthetic-test", amount="10", currency="USD"), "synthetic-test"
    )


@pytest.mark.parametrize("account_id,amount", [("wrong-account", "10"), ("synthetic-test", "0.9")])
def test_balance_requires_same_account_and_sufficient_amount(account_id: str, amount: str) -> None:
    with pytest.raises(probe.ProbeBlocked):
        probe.validate_balance(
            Balance(account_id=account_id, amount=amount, currency="USD"), "synthetic-test"
        )


@pytest.mark.parametrize(
    "document",
    [
        [{"key": "DEFAULT_COIN", "value": "USD"}, {"key": "DEFAULT_COIN", "value": "USD"}],
        [{"key": "DEFAULT_COIN", "value": "synthetic-secret"}],
        [{"key": "DEFAULT_COIN", "value": {"value": "USD"}}],
        [{"key": "NOT_DEFAULT_COIN", "value": "USD"}],
        {"DEFAULT_COIN": {"value": "USD"}},
    ],
)
def test_parameter_shape_or_ambiguity_fails_without_guessing(document: Any) -> None:
    with pytest.raises(probe.ProbeBlocked):
        probe._asset(document)


@pytest.mark.parametrize("historical_status", ["PENDING", "WIN", "LOSE"])
@pytest.mark.parametrize("frame", ["M1", "M5", "M15"])
@pytest.mark.parametrize("schedule_offset", [0, 60])
async def test_terminal_event_requires_history_and_never_regresses_journal(
    tmp_path: Path,
    historical_status: str,
    frame: str,
    schedule_offset: int,
) -> None:
    settings = config(tmp_path).auth_persistence.storage
    assert settings is not None
    store = ProtectedStore(settings)
    await store.open()
    from datetime import timedelta

    duration = probe.OPTION_DURATION[frame]
    request = entry().request.model_copy(
        update={"timeframe": frame, "symbol": "BTCUSDX" if frame == "M1" else "CRXUSDT"}
    )
    attempt = entry().model_copy(update={"request": request})
    queue: asyncio.Queue[ReceivedEvent] = asyncio.Queue()
    queue.put_nowait(
        ReceivedEvent(
            "/user/topic/execute",
            json.dumps(
                {
                    "id": "synthetic-broker",
                    "accountId": binding().account_id,
                    "clientOrderId": attempt.client_order_id,
                    "symbol": request.symbol,
                    "binaryOrderType": "OPTION",
                    "candleTimeFrame": frame,
                    "direction": "BULL",
                    "invest": 1,
                    "status": "WIN",
                    "environment": "TEST",
                    "candleStartTime": (
                        attempt.intended_entry_at + timedelta(seconds=schedule_offset)
                    ).isoformat(),
                    "candleEndTime": (
                        attempt.intended_entry_at + timedelta(seconds=duration + schedule_offset)
                    ).isoformat(),
                }
            ),
            1,
        )
    )
    now = 0.0
    history_calls = 0

    async def reconcile(**kwargs: Any) -> SimpleNamespace:
        nonlocal now, history_calls
        assert kwargs["client_order_id"] == attempt.client_order_id
        assert kwargs["timeframes"] == (frame,)
        history_calls += 1
        now = duration * 2 + 30
        return SimpleNamespace(
            order=Order(
                id="synthetic-broker",
                account_id=binding().account_id,
                client_order_id=attempt.client_order_id,
                status=historical_status,
                request=attempt.request,
                accepted_entry_at=attempt.intended_entry_at,
                accepted_duration=duration,
            )
        )

    client = SimpleNamespace(
        _context=SimpleNamespace(clock=SimpleNamespace(monotonic=lambda: now)),
        orders=SimpleNamespace(reconcile=reconcile),
    )
    report: dict[str, object] = {}
    try:
        if historical_status == "LOSE":
            with pytest.raises(probe.ProbeBlocked):
                await probe._observe_attempt(client, store, binding(), attempt, queue, report)
        else:
            await probe._observe_attempt(client, store, binding(), attempt, queue, report)
        assert history_calls == 1
        durable = await store.read_journal(binding(), attempt.signal_id)
        assert durable is not None and durable.state == "TERMINAL"
        assert report["status"] == "WIN"
        assert bool(report.get("native_test_confirmed")) is (
            historical_status == "WIN" and not schedule_offset
        )
    finally:
        await store.close()
