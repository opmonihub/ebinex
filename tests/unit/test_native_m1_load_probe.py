"""TEST load-run scheduling and safety, with synthetic SDK responses and real encryption."""

import asyncio
import hashlib
import json
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from ebinex_sdk import Order, OrderRequest, OrderTiming, ProtectedStorageConfig
from ebinex_sdk.exceptions import OrderError, OrderSubmissionUnknownError
from ebinex_sdk.models import ConnectionState, ReadinessSnapshot
from ebinex_sdk.models.reconciliation import ReconciliationResult, ReconciliationStatus
from ebinex_sdk.services._execution import ExecutionDiagnostics
from ebinex_sdk.storage import JournalEntry, ProtectedStore, StorageBinding, protect_private_path
from tools._m1_load_log import LoadOutput
from tools.native_m1_load_probe import LoadProbe, signal_id


def cli_arguments(tmp_path: Path) -> list[str]:
    return [
        "--live-demo-orders",
        "--environment",
        "TEST",
        "--investment",
        "1",
        "--max-orders",
        "50",
        "--batch-size",
        "10",
        "--run-id",
        "synthetic-run",
        "--data-directory",
        str(tmp_path / "data"),
        "--key-file",
        str(tmp_path / "key"),
        "--report",
        str(tmp_path / "report.json"),
        "--events",
        str(tmp_path / "events.jsonl"),
    ]


def test_preview_has_no_network_prompts_or_private_storage(tmp_path: Path) -> None:
    result = subprocess.run(
        [sys.executable, "tools/native_m1_load_probe.py", *cli_arguments(tmp_path), "--preview"],
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    report = json.loads((tmp_path / "report.json").read_text())
    assert report["preview_only"] is True
    assert report["counts"]["planned"] == 50
    assert report["counts"]["started"] == 0
    assert not (tmp_path / "data").exists()
    assert not (tmp_path / "key").exists()
    assert "Email" not in result.stdout + result.stderr


def test_small_diagnostic_preview_stays_within_explicit_bounds(tmp_path: Path) -> None:
    args = cli_arguments(tmp_path)
    args[args.index("--max-orders") + 1] = "2"
    args[args.index("--batch-size") + 1] = "1"
    result = subprocess.run(
        [sys.executable, "tools/native_m1_load_probe.py", *args, "--preview"],
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    report = json.loads((tmp_path / "report.json").read_text())
    assert report["counts"]["planned"] == 2
    assert report["batch_size"] == 1
    assert len(report["orders"]) == 2


@pytest.mark.parametrize("option,value", [("--max-orders", "0"), ("--batch-size", "0")])
def test_diagnostic_zero_bounds_are_rejected(tmp_path: Path, option: str, value: str) -> None:
    args = cli_arguments(tmp_path)
    args[args.index(option) + 1] = value
    result = subprocess.run(
        [sys.executable, "tools/native_m1_load_probe.py", *args, "--preview"],
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    assert result.returncode == 2


@pytest.mark.parametrize(
    "option,value",
    [
        ("--environment", "REAL"),
        ("--investment", "2"),
        ("--max-orders", "51"),
        ("--batch-size", "11"),
        ("--run-id", "../unsafe"),
    ],
)
def test_invalid_scope_fails_before_any_prompt_or_output(
    tmp_path: Path, option: str, value: str
) -> None:
    args = cli_arguments(tmp_path)
    args[args.index(option) + 1] = value
    result = subprocess.run(
        [sys.executable, "tools/native_m1_load_probe.py", *args, "--preview"],
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    assert result.returncode == 2
    assert not (tmp_path / "report.json").exists()


@pytest.fixture
async def harness(tmp_path: Path):
    key = tmp_path / "key"
    key.write_bytes(bytes(range(32)))
    protect_private_path(key, directory=False)
    store = ProtectedStore(ProtectedStorageConfig(data_directory=tmp_path / "data", key_file=key))
    await store.open()
    binding = StorageBinding(identity="synthetic-user", account_id="synthetic-account")
    sdk = SyntheticSDK(store, binding)
    writer = LoadOutput(tmp_path / "report.json", tmp_path / "events.jsonl", tmp_path / "data", key)
    await writer.open()
    probe = LoadProbe(sdk, writer, "synthetic-run")
    sdk.probe = probe
    target = datetime(2030, 1, 1, tzinfo=UTC)

    async def prepare() -> datetime:
        nonlocal target
        target += timedelta(minutes=3)
        return target

    probe.prepare_target = prepare
    try:
        yield probe, sdk, writer, store, binding
    finally:
        await writer.close()
        await store.close()


class SyntheticSDK:
    def __init__(self, store: ProtectedStore, binding: StorageBinding) -> None:
        self._context = SimpleNamespace(
            journal_storage=store,
            _auth_binding=binding,
            account=SimpleNamespace(id=binding.account_id),
        )
        self.readiness = ReadinessSnapshot(
            state=ConnectionState.READY,
            generation=1,
            authenticated=True,
            test_account_confirmed=True,
            stomp_connected=True,
            heartbeat_ready=True,
            clock_ready=True,
            subscriptions_ready=True,
            handshake_ready=True,
            reconciliation_ready=True,
            journal_available=True,
            authorization_ready=True,
        )
        self.is_connected = True
        self.rows: dict[str, Order] = {}
        self.calls: list[OrderTiming] = []
        self.inflight = 0
        self.peak = 0
        self.fail_position = 0
        self.ambiguous = False
        self.bad_history = False
        self.cancel_gate: asyncio.Event | None = None
        self.entered = asyncio.Event()
        self.probe: LoadProbe | None = None
        self.orders = SimpleNamespace(
            place=self.place,
            wait_result=self.wait_result,
            reconcile=self.reconcile,
            _search=self.search,
            diagnostics=ExecutionDiagnostics(),
        )
        self.market = SimpleNamespace(
            list_assets=AsyncMock(
                return_value=[
                    SimpleNamespace(symbol="BTCUSDX"),
                    SimpleNamespace(symbol="ETHUSDX"),
                ]
            )
        )
        self.accounts = SimpleNamespace(
            balance=AsyncMock(
                return_value=SimpleNamespace(
                    amount=Decimal(100),
                    account_id=binding.account_id,
                )
            )
        )

    async def place(self, request: OrderRequest, *, timing: OrderTiming) -> Order:
        self.calls.append(timing)
        position = len(self.calls)
        self.inflight += 1
        self.peak = max(self.peak, self.inflight)
        binding = self._context._auth_binding
        entry = JournalEntry(
            signal_id=timing.signal_id,
            client_order_id=f"synthetic-client-{position}",
            intent_hash=hashlib.sha256(str(position).encode()).hexdigest(),
            state="INTENDED",
            request=request,
            intended_entry_at=timing.entry_at,
            generation=1,
        )
        try:
            await self._context.journal_storage.write_journal(binding, entry)
            self.entered.set()
            if self.cancel_gate is not None:
                await self.cancel_gate.wait()
            if position == self.fail_position:
                state = "UNKNOWN" if self.ambiguous else "NOT_SENT"
                await self._context.journal_storage.write_journal(
                    binding, entry.model_copy(update={"state": state})
                )
                if self.ambiguous:
                    raise OrderSubmissionUnknownError("synthetic-secret")
                raise OrderError("synthetic-private-refusal")
            accepted = Order(
                id=f"synthetic-broker-{position}",
                account_id=binding.account_id,
                client_order_id=entry.client_order_id,
                request=request,
                status="PENDING",
                intended_entry_at=timing.entry_at,
                accepted_entry_at=timing.entry_at,
                accepted_duration=60,
            )
            self.rows[accepted.id] = accepted
            await self._context.journal_storage.write_journal(
                binding,
                entry.model_copy(
                    update={
                        "state": "ACCEPTED",
                        "broker_order_id": accepted.id,
                        "order_snapshot": accepted,
                    }
                ),
            )
            return accepted
        except asyncio.CancelledError:
            await self._context.journal_storage.write_journal(
                binding, entry.model_copy(update={"state": "NOT_SENT"})
            )
            raise
        finally:
            self.inflight -= 1

    async def wait_result(self, order_id: str, **kwargs: object) -> Order:
        row = self.rows[order_id].model_copy(update={"status": "LOSE"})
        self.rows[order_id] = row
        entries = await self._context.journal_storage.list_journal(self._context._auth_binding)
        entry = next(item for item in entries if item.broker_order_id == order_id)
        await self._context.journal_storage.write_journal(
            self._context._auth_binding,
            entry.model_copy(update={"state": "TERMINAL", "order_snapshot": row}),
        )
        return row

    async def reconcile(
        self,
        *,
        broker_order_id: str | None = None,
        client_order_id: str | None = None,
        **kwargs: object,
    ) -> ReconciliationResult:
        row = self.rows.get(broker_order_id or "") or next(
            (row for row in self.rows.values() if row.client_order_id == client_order_id), None
        )
        if row is not None and self.bad_history:
            row = row.model_copy(update={"client_order_id": "synthetic-wrong-client"})
        return ReconciliationResult(
            status=ReconciliationStatus.CONFIRMED if row else ReconciliationStatus.INCONCLUSIVE,
            reason="authoritative_match" if row else "no_authoritative_match",
            order=row,
        )

    async def search(self, **kwargs: object):
        return SimpleNamespace(orders=tuple(self.rows.values()), complete=True, pages=1)


@pytest.mark.asyncio
async def test_fifty_attempts_use_five_distinct_targets_and_maximum_ten_inflight(harness) -> None:
    probe, sdk, writer, store, binding = harness
    await probe.run()
    assert len(sdk.calls) == 50
    assert sdk.peak == 10
    assert len({call.signal_id for call in sdk.calls}) == 50
    assert len({call.entry_at for call in sdk.calls}) == 5
    assert probe.report["passed"] is True
    assert probe.report["counts"]["confirmed"] == 50
    entries = await store.list_journal(binding)
    assert len(entries) == 50
    assert all(entry.state == "TERMINAL" for entry in entries)
    second = LoadProbe(sdk, writer, "synthetic-run", allow_prior_unknown=True)
    await second.run()
    assert len(sdk.calls) == 50
    assert second.report["counts"]["confirmed"] == 50
    assert (
        second.report["passed"] is False
    )  # Reconciliation cannot certify earlier error-free execution.


@pytest.mark.asyncio
async def test_conclusive_not_sent_failure_continues_without_replacement(harness) -> None:
    probe, sdk, *_ = harness
    sdk.fail_position = 3
    await probe.run()
    assert len(sdk.calls) == 50
    assert probe.report["counts"]["not_sent"] == 1
    assert probe.report["counts"]["confirmed"] == 49
    assert probe.report["passed"] is False


@pytest.mark.asyncio
async def test_unknown_blocks_following_batches_and_never_retries(harness) -> None:
    probe, sdk, *_ = harness
    sdk.fail_position, sdk.ambiguous = 3, True
    await probe.run()
    assert len(sdk.calls) <= 10
    assert probe.report["counts"]["unknown"] == 1
    assert probe.report["counts"]["not_started"] >= 40
    assert probe.report["passed"] is False


@pytest.mark.asyncio
async def test_reused_run_only_observes_and_does_not_fill_missing_attempts(harness) -> None:
    probe, sdk, writer, store, binding = harness
    sdk.fail_position, sdk.ambiguous = 3, True
    await probe.run()
    previous_calls = len(sdk.calls)
    second = LoadProbe(sdk, writer, "synthetic-run", allow_prior_unknown=True)
    await second.run()
    assert len(sdk.calls) == previous_calls
    assert second.report["observation_only"] is True
    assert second.report["counts"]["not_started"] >= 40


@pytest.mark.asyncio
async def test_exact_history_mismatch_cannot_pass_and_stops_new_batches(harness) -> None:
    probe, sdk, *_ = harness
    sdk.bad_history = True
    await probe.run()
    assert len(sdk.calls) <= 10
    assert probe.report["counts"]["confirmed"] == 0
    assert probe.report["passed"] is False


@pytest.mark.asyncio
async def test_cancellation_preserves_partial_output_and_private_journal(harness) -> None:
    probe, sdk, writer, store, binding = harness
    sdk.cancel_gate = asyncio.Event()
    task = asyncio.create_task(probe.run())
    await sdk.entered.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert probe.report["interrupted"] is True
    assert len(sdk.calls) <= 10
    assert await store.list_journal(binding)
    assert json.loads(writer.report_path.read_text())["interrupted"] is True


def test_signal_identity_is_stable_but_private() -> None:
    assert signal_id("synthetic-run", 1) == signal_id("synthetic-run", 1)
    assert signal_id("synthetic-run", 1) != signal_id("synthetic-run", 2)
    assert signal_id("synthetic-run", 1) != signal_id("another-run", 1)


@pytest.mark.asyncio
async def test_log_failure_prevents_more_places_and_preserves_existing_checkpoint(
    harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    probe, sdk, writer, *_ = harness
    checkpoint = writer._checkpoint

    def fail_after_first_place(encoded: str) -> None:
        if sdk.calls:
            raise OSError("synthetic-secret-filesystem")
        checkpoint(encoded)

    monkeypatch.setattr(writer, "_checkpoint", fail_after_first_place)
    await probe.run()
    assert writer.failed
    assert 1 <= len(sdk.calls) <= 10
    assert probe.report["passed"] is False
    assert json.loads(writer.report_path.read_text())["passed"] is False


@pytest.mark.asyncio
async def test_result_timeout_stops_following_batches(harness) -> None:
    probe, sdk, *_ = harness
    sdk.orders.wait_result = AsyncMock(side_effect=TimeoutError("synthetic-private-timeout"))
    await probe.run()
    assert len(sdk.calls) <= 10
    assert probe.report["passed"] is False
    assert any(error["category"] == "timeout" for row in probe.rows for error in row["errors"])


@pytest.mark.asyncio
async def test_lost_test_confirmation_prevents_any_dispatch(harness) -> None:
    probe, sdk, *_ = harness
    sdk.readiness = sdk.readiness.model_copy(update={"test_account_confirmed": False})
    await probe.run()
    assert not sdk.calls
    assert not probe.report["passed"]


@pytest.mark.asyncio
@pytest.mark.parametrize("state", ["UNKNOWN", "INTENDED", "DISPATCHING", "ACCEPTED"])
@pytest.mark.parametrize("allow_prior_unknown", [False, True])
async def test_prior_unknown_opt_in_only_allows_independent_new_signals(
    harness, state: str, allow_prior_unknown: bool
) -> None:
    probe, sdk, writer, store, binding = harness
    probe.allow_prior_unknown = allow_prior_unknown
    await store.write_journal(
        binding,
        JournalEntry(
            signal_id="synthetic-unrelated-signal",
            client_order_id="synthetic-other-client",
            intent_hash="0" * 64,
            state=state,
            request=OrderRequest(
                symbol="BTCUSDX",
                direction="CALL",
                investment=Decimal(1),
                timeframe="M1",
            ),
            intended_entry_at=datetime(2030, 1, 1, tzinfo=UTC),
            generation=1,
        ),
    )
    original = await store.read_journal(binding, "synthetic-unrelated-signal")
    await probe.run()
    if allow_prior_unknown and state == "UNKNOWN":
        assert len(sdk.calls) == 50
        assert probe.report["counts"]["confirmed"] == 50
        assert probe.report["isolated_previous_unknown"] == 1
        assert all(call.signal_id != "synthetic-unrelated-signal" for call in sdk.calls)
    else:
        assert not sdk.calls
        assert probe.report["errors"][0]["category"] == "previous_unresolved_attempts"
    assert await store.read_journal(binding, "synthetic-unrelated-signal") == original


@pytest.mark.asyncio
async def test_reducing_run_size_never_dispatches_missing_positions(harness) -> None:
    probe, sdk, writer, store, binding = harness
    await store.write_journal(
        binding,
        JournalEntry(
            signal_id=signal_id("synthetic-run", 50),
            client_order_id="synthetic-old-client",
            intent_hash="0" * 64,
            state="UNKNOWN",
            request=OrderRequest(
                symbol="ETHUSDX",
                direction="CALL",
                investment=Decimal(1),
                timeframe="M1",
            ),
            intended_entry_at=datetime(2030, 1, 1, tzinfo=UTC),
            generation=1,
        ),
    )
    smaller = LoadProbe(
        sdk, writer, "synthetic-run", allow_prior_unknown=True, total=2, batch_size=1
    )
    await smaller.run()
    assert not sdk.calls
    assert smaller.report["observation_only"] is True
    assert smaller.report["passed"] is False


@pytest.mark.asyncio
async def test_replayed_run_must_match_planned_symbol_allocation(harness) -> None:
    probe, sdk, writer, store, binding = harness
    # A previous implementation attached the same run label to a different intent.
    request = OrderRequest(
        symbol="ETHUSDX", direction="CALL", investment=Decimal(1), timeframe="M1"
    )
    await sdk.place(
        request,
        timing=OrderTiming(
            signal_id=signal_id("synthetic-run", 1),
            entry_at=datetime(2030, 1, 1, tzinfo=UTC),
        ),
    )
    await sdk.wait_result(next(iter(sdk.rows)))
    await probe.run()
    assert len(sdk.calls) == 1
    assert probe.report["counts"]["confirmed"] == 0
    assert any(
        error["category"] == "persisted_intent_mismatch" for error in probe.rows[0]["errors"]
    )


@pytest.mark.asyncio
async def test_cleanup_failure_returns_failure_even_after_fifty_confirmations(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from argparse import Namespace

    import tools.native_m1_load_probe as module

    fake = SimpleNamespace(
        disconnect=AsyncMock(side_effect=OSError("synthetic-private-close")),
        orders=SimpleNamespace(diagnostics=ExecutionDiagnostics()),
    )
    monkeypatch.setattr(module, "connect", AsyncMock(return_value=fake))

    class FinishedProbe:
        def __init__(self, client, output, run, **kwargs):
            self.report = module.new_report(run)

        async def run(self):
            self.report["passed"] = True

        async def finish_observer(self):
            pass

    monkeypatch.setattr(module, "LoadProbe", FinishedProbe)
    args = Namespace(
        report=tmp_path / "report.json",
        events=tmp_path / "events.jsonl",
        data_directory=tmp_path / "data",
        key_file=tmp_path / "key",
        run_id="synthetic-run",
        preview=False,
        no_prompt=True,
        allow_prior_unknown=False,
    )
    assert await module.execute(args) is False
    report = json.loads(args.report.read_text())
    assert report["passed"] is False
    assert report["errors"][-1]["phase"] == "cleanup"


@pytest.mark.asyncio
async def test_execution_event_arriving_during_disconnect_is_persisted(
    harness, tmp_path, monkeypatch
):
    from argparse import Namespace

    import tools.native_m1_load_probe as module
    from ebinex_sdk._realtime import ReceivedEvent

    _, sdk, *_ = harness

    def original(event):
        return False

    supervisor = SimpleNamespace(order_handler=original)
    sdk._context.realtime = supervisor
    sdk.orders._execution = SimpleNamespace(_by_client={})

    async def disconnect():
        supervisor.order_handler(
            ReceivedEvent("/user/topic/execute", '{"event":"order_creation_error","code":429}', 1)
        )

    async def target(self):
        return datetime(2030, 1, 1, tzinfo=UTC)

    sdk.disconnect = disconnect
    monkeypatch.setattr(module, "connect", AsyncMock(return_value=sdk))
    monkeypatch.setattr(module.LoadProbe, "prepare_target", target)
    args = Namespace(
        report=tmp_path / "late-report.json",
        events=tmp_path / "late-events.jsonl",
        data_directory=tmp_path / "data",
        key_file=tmp_path / "key",
        run_id="synthetic-late",
        preview=False,
        no_prompt=True,
        allow_prior_unknown=False,
        max_orders=1,
        batch_size=1,
    )
    await module.execute(args)
    events = [json.loads(line) for line in args.events.read_text().splitlines()]
    assert any(row.get("reason_category") == "rate_limit_hint" for row in events)
    assert supervisor.order_handler is original


@pytest.mark.asyncio
async def test_cancelled_final_monitor_wait_restores_observer_and_drains_events(
    harness, tmp_path, monkeypatch
):
    from argparse import Namespace

    import tools.native_m1_load_probe as module
    from ebinex_sdk._realtime import ReceivedEvent

    _, sdk, *_ = harness

    def original(event):
        return False

    supervisor = SimpleNamespace(order_handler=original)
    sdk._context.realtime = supervisor
    sdk.orders._execution = SimpleNamespace(_by_client={})
    final_wait_started = asyncio.Event()
    base_probe = module.LoadProbe

    class WaitingProbe(base_probe):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)

        async def prepare_target(self):
            return datetime(2030, 1, 1, tzinfo=UTC)

        async def monitor(self):
            await self._monitor_stop.wait()
            final_wait_started.set()
            await asyncio.Event().wait()

    async def disconnect():
        supervisor.order_handler(
            ReceivedEvent("/user/topic/execute", '{"event":"order_creation_error","code":429}', 1)
        )

    sdk.disconnect = disconnect
    monkeypatch.setattr(module, "connect", AsyncMock(return_value=sdk))
    monkeypatch.setattr(module, "LoadProbe", WaitingProbe)
    args = Namespace(
        report=tmp_path / "cancel-report.json",
        events=tmp_path / "cancel-events.jsonl",
        data_directory=tmp_path / "data",
        key_file=tmp_path / "key",
        run_id="synthetic-cancel-final",
        preview=False,
        no_prompt=True,
        allow_prior_unknown=False,
        max_orders=1,
        batch_size=1,
    )
    task = asyncio.create_task(module.execute(args))
    async with asyncio.timeout(5):
        await final_wait_started.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert supervisor.order_handler is original
    events = [json.loads(line) for line in args.events.read_text().splitlines()]
    assert any(row.get("reason_category") == "rate_limit_hint" for row in events)


@pytest.mark.asyncio
async def test_terminal_cache_cannot_substitute_for_pending_or_incomplete_history(harness) -> None:
    probe, sdk, *_ = harness

    async def stale_history(**kwargs):
        return SimpleNamespace(
            orders=tuple(
                row.model_copy(
                    update={
                        "status": "PENDING",
                        "accepted_entry_at": None,
                        "accepted_duration": None,
                    }
                )
                for row in sdk.rows.values()
            ),
            complete=True,
            pages=1,
        )

    sdk.orders._search = stale_history
    await probe.run()
    assert len(sdk.calls) <= 10
    assert probe.report["counts"]["confirmed"] == 0
    assert not probe.report["passed"]


@pytest.mark.asyncio
async def test_sdk_cleanup_diagnostic_failure_cannot_pass(harness) -> None:
    probe, sdk, *_ = harness
    place = sdk.orders.place

    async def cleanup_failure(*args, **kwargs):
        accepted = await place(*args, **kwargs)
        sdk.orders.diagnostics = ExecutionDiagnostics(cleanup_failures=1)
        return accepted

    sdk.orders.place = cleanup_failure
    await probe.run()
    assert probe.report["passed"] is False
    assert len(sdk.calls) <= 10
    assert any(error["category"] == "execution_cleanup_failed" for error in probe.report["errors"])


@pytest.mark.asyncio
async def test_known_accepted_order_is_observed_even_if_journal_read_fails(
    harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    from ebinex_sdk.exceptions import StorageError

    probe, sdk, *_ = harness
    wait = AsyncMock(wraps=sdk.orders.wait_result)
    sdk.orders.wait_result = wait
    monkeypatch.setattr(probe, "journal", AsyncMock(side_effect=StorageError("synthetic-secret")))
    await probe.run()
    assert sdk.rows
    assert wait.await_count == len(sdk.rows)
    assert len(sdk.calls) <= 10
    assert probe.report["passed"] is False
