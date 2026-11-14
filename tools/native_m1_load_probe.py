"""Manual TEST/OPTION/M1 observation: up to 50 attempts, bounded batches, no order retries."""

from __future__ import annotations

import argparse
import asyncio
import getpass
import hashlib
import logging
import math
import re
import sys
import time
import warnings
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from pydantic import SecretStr

from ebinex_sdk import (
    AuthPersistenceConfig,
    ClientConfig,
    Credentials,
    EbinexClient,
    Order,
    OrderJournalConfig,
    OrderRequest,
    OrderTiming,
    ProtectedStorageConfig,
)
from ebinex_sdk.exceptions import (
    AuthenticationError,
    InterventionRequiredError,
    OrderScheduleMismatchError,
    OrderScheduleUnverifiedError,
    StorageError,
)
from ebinex_sdk.models.enums import Direction
from ebinex_sdk.models.reconciliation import ReconciliationStatus
from ebinex_sdk.services._history import (
    HISTORY_STATUSES,
    TERMINAL_STATUSES,
    classify_reconciliation,
)
from ebinex_sdk.storage import JournalEntry, ProtectedStore, StorageBinding

try:
    from tools._m1_execution_events import ExecutionEventObserver
    from tools._m1_load_log import LoadOutput, OutputError, safe_failure
except ModuleNotFoundError:
    from _m1_execution_events import (  # type: ignore[no-redef,import-not-found]
        ExecutionEventObserver,
    )
    from _m1_load_log import (  # type: ignore[no-redef,import-not-found]
        LoadOutput,
        OutputError,
        safe_failure,
    )

TOTAL = 50
BATCH = 10
SYMBOLS = ("BTCUSDX", "ETHUSDX")
ROOT = Path(__file__).resolve().parents[1]


def signal_id(run: str, position: int) -> str:
    return "m1-load-" + hashlib.sha256(f"ebinex-m1-load-v1:{run}:{position}".encode()).hexdigest()


def new_report(
    run: str, *, preview: bool = False, total: int = TOTAL, batch_size: int = BATCH
) -> dict[str, Any]:
    return {
        "kind": "native-public-sdk-m1-load",
        "run": run,
        "at": datetime.now(UTC).isoformat(),
        "environment": "TEST",
        "mode": "OPTION",
        "timeframe": "M1",
        "investment_per_order": "1",
        "max_orders": total,
        "batch_size": batch_size,
        "preview_only": preview,
        "automatic_retry": False,
        "observation_only": False,
        "complete": False,
        "passed": False,
        "interrupted": False,
        "finished": False,
        "errors": [],
        "batches": [],
        "orders": [
            {
                "position": index,
                "batch": (index - 1) // batch_size + 1,
                "symbol": SYMBOLS[(index - 1) % 2],
                "direction": "CALL",
                "started": False,
                "accepted": False,
                "terminal_observed": False,
                "confirmed": False,
                "outcome": "not_started",
                "errors": [],
            }
            for index in range(1, total + 1)
        ],
        "counts": {
            "planned": total,
            "started": 0,
            "dispatches_observed": 0,
            "accepted": 0,
            "terminal": 0,
            "confirmed": 0,
            "not_sent": 0,
            "unknown": 0,
            "not_started": total,
        },
    }


def percentiles(values: list[float]) -> dict[str, float | int]:
    if not values:
        return {"samples": 0}
    ordered = sorted(values)
    return {
        "samples": len(ordered),
        "p50": ordered[math.ceil(len(ordered) * 0.5) - 1],
        "p95": ordered[math.ceil(len(ordered) * 0.95) - 1],
        "max": ordered[-1],
    }


class LoadProbe:
    def __init__(
        self,
        client: EbinexClient,
        output: LoadOutput,
        run: str,
        *,
        allow_prior_unknown: bool = False,
        total: int = TOTAL,
        batch_size: int = BATCH,
    ) -> None:
        if not (
            type(total) is int
            and 1 <= total <= TOTAL
            and type(batch_size) is int
            and 1 <= batch_size <= min(BATCH, total)
        ):
            raise ValueError("Explicit bounded TEST attempt counts are required")
        self.client, self.output, self.run_id = client, output, run
        self.total, self.batch_size = total, batch_size
        self.allow_prior_unknown = allow_prior_unknown
        self.report = new_report(run, total=total, batch_size=batch_size)
        self.rows: list[dict[str, Any]] = self.report["orders"]
        self.halted = False
        self.started_at = time.monotonic()
        self.initial_generation = client.readiness.generation
        self.binding: StorageBinding | None = None
        self.store: ProtectedStore | None = None
        self._monitor_stop = asyncio.Event()
        self._dispatch_baseline = client.orders.diagnostics.dispatches
        self._cleanup_baseline = client.orders.diagnostics.cleanup_failures
        self._observer: ExecutionEventObserver | None = None

    def refresh(self) -> None:
        if self.client.orders.diagnostics.cleanup_failures > self._cleanup_baseline and not any(
            error["category"] == "execution_cleanup_failed" for error in self.report["errors"]
        ):
            self.failure("cleanup", category="execution_cleanup_failed")
        counts = self.report["counts"]
        for name, field in (
            ("started", "started"),
            ("accepted", "accepted"),
            ("terminal", "terminal_observed"),
            ("confirmed", "confirmed"),
        ):
            counts[name] = sum(row[field] is True for row in self.rows)
        for outcome in ("not_sent", "unknown"):
            counts[outcome] = sum(row["outcome"] == outcome for row in self.rows)
        counts["not_started"] = self.total - counts["started"]
        counts["dispatches_observed"] = max(
            0, self.client.orders.diagnostics.dispatches - self._dispatch_baseline
        )
        self.report["diagnostics"] = asdict(self.client.orders.diagnostics)
        self.report["elapsed_seconds"] = round(time.monotonic() - self.started_at, 3)
        self.report["latencies_ms"] = {
            name: percentiles([row[name] for row in self.rows if name in row])
            for name in ("place_ms", "result_ms", "reconcile_ms", "total_ms")
        }
        self.report["percentile_method"] = "nearest_rank"
        errors = [*self.report["errors"], *(error for row in self.rows for error in row["errors"])]
        self.report["errors_by_stage"] = {
            stage: sum(error["phase"] == stage for error in errors)
            for stage in sorted({error["phase"] for error in errors})
        }
        self.report["complete"] = counts["started"] == self.total and self.report["finished"]
        self.report["passed"] = bool(
            self.report["complete"]
            and counts["confirmed"] == self.total
            and not errors
            and not self.report["interrupted"]
            and not self.output.failed
            and not self.report["observation_only"]
        )

    async def emit(self, phase: str, row: dict[str, Any] | None = None, **extra: Any) -> bool:
        self.refresh()
        event = {
            "at": datetime.now(UTC).isoformat(),
            "elapsed_seconds": round(time.monotonic() - self.started_at, 3),
            "run": self.run_id,
            "phase": phase,
            **extra,
        }
        if row is not None:
            event.update(
                {
                    key: row[key]
                    for key in ("position", "batch", "symbol", "direction", "outcome", "confirmed")
                }
            )
            event.update(
                {
                    key: row[key]
                    for key in ("place_ms", "result_ms", "reconcile_ms", "total_ms", "status")
                    if key in row
                }
            )
        try:
            await self.output.emit(event, self.report)
            return True
        except OutputError:
            if not self.output.failed:
                self.output.failed = True
            self.halted = True
            self.report["passed"] = False
            return False

    def failure(
        self,
        phase: str,
        *,
        row: dict[str, Any] | None = None,
        error: BaseException | None = None,
        category: str | None = None,
        critical: bool = True,
    ) -> None:
        details: dict[str, Any] = (
            safe_failure(error, ROOT) if error is not None else {"category": category}
        )
        details.update(phase=phase, critical=critical)
        (row["errors"] if row is not None else self.report["errors"]).append(details)
        self.halted |= critical

    def scope_valid(self) -> bool:
        context, ready = self.client._context, self.client.readiness
        return bool(
            ready.authenticated
            and ready.test_account_confirmed
            and context._auth_binding == self.binding
            and context.account is not None
            and self.binding is not None
            and context.account.id == self.binding.account_id
        )

    async def monitor(self) -> None:
        previous = self.initial_generation
        while not self._monitor_stop.is_set():
            await self.drain_execution_events()
            ready = self.client.readiness
            if not self.scope_valid() and not self.halted:
                self.failure("session", category="test_scope_lost")
            snapshot = {
                "state": ready.state.value,
                "connected": self.client.is_connected,
                "generation_offset": ready.generation - self.initial_generation,
                "authenticated": ready.authenticated,
                "test_account_confirmed": ready.test_account_confirmed,
                "heartbeat_ready": ready.heartbeat_ready,
                "clock_ready": ready.clock_ready,
                "subscriptions_ready": ready.subscriptions_ready,
                "handshake_ready": ready.handshake_ready,
                "reconciliation_ready": ready.reconciliation_ready,
                "journal_available": ready.journal_available,
                "orders_ready": ready.orders_ready,
                "reasons": ready.reasons,
            }
            await self.emit(
                "readiness", readiness=snapshot, generation_changed=ready.generation != previous
            )
            previous = ready.generation
            try:
                await asyncio.wait_for(self._monitor_stop.wait(), timeout=1)
            except TimeoutError:
                pass

    async def drain_execution_events(self) -> None:
        if self._observer is None:
            return
        summary = self.report.setdefault(
            "execution_events",
            {
                "total": 0,
                "by_kind": {},
                "by_reason": {},
                "uncorrelated": 0,
                "overflow": 0,
            },
        )
        if self._observer.overflow > summary["overflow"]:
            summary["overflow"] = self._observer.overflow
            self.failure("observer", category="execution_observer_overflow")
        for projection in self._observer.drain():
            summary["total"] += 1
            summary["uncorrelated"] += projection["position"] is None
            for field, name in (("kind", "by_kind"), ("reason_category", "by_reason")):
                value = projection[field]
                summary[name][value] = summary[name].get(value, 0) + 1
            await self.emit("execution_response", diagnostic_only=True, **projection)

    async def wait_ready(self) -> None:
        async with asyncio.timeout(30):
            while not self.client.readiness.orders_ready:  # noqa: ASYNC110
                if self.halted or not self.scope_valid():
                    raise AuthenticationError("TEST scope unavailable")
                await asyncio.sleep(0.05)

    async def prepare_target(self) -> datetime:
        async with asyncio.timeout(70):
            while True:
                if self.halted or not self.scope_valid():
                    raise AuthenticationError("TEST scope unavailable")
                if self.client.readiness.orders_ready:
                    now = self.client._context.realtime.broker_clock.now()
                    if 2 <= now.second < 25:
                        return now.replace(second=0, microsecond=0) + timedelta(minutes=1)
                await asyncio.sleep(0.1)

    async def journal(self, position: int) -> JournalEntry | None:
        if self.store is None or self.binding is None:
            raise StorageError("Journal scope unavailable")
        return await self.store.read_journal(self.binding, signal_id(self.run_id, position))

    async def classify_failure(self, row: dict[str, Any], error: BaseException) -> None:
        try:
            entry = await self.journal(row["position"])
        except StorageError as storage_error:
            self.failure("journal", row=row, error=storage_error)
            entry = None
        not_sent = entry is not None and entry.state == "NOT_SENT"
        row["outcome"] = "not_sent" if not_sent else "unknown"
        critical = not not_sent or isinstance(error, (StorageError, AuthenticationError))
        self.failure("place", row=row, error=error, critical=critical)
        if not not_sent and entry is not None:
            await self.observe_entry(row, entry)

    async def follow(
        self,
        row: dict[str, Any],
        accepted: Order,
        request: OrderRequest,
        target: datetime,
        client_identity: str,
    ) -> None:
        row["accepted"] = True
        row["outcome"] = "accepted"
        row["status"] = (
            accepted.status
            if accepted.status in {"PENDING", "OPEN", *TERMINAL_STATUSES}
            else "UNRECOGNIZED"
        )
        await self.emit("accepted", row)
        started = time.monotonic()
        try:
            async with asyncio.timeout(150):
                terminal = await self.client.orders.wait_result(
                    accepted.id,
                    symbols=(request.symbol,),
                    timeout=150,
                    max_polls=100,
                    poll_interval=2,
                )
            row["result_ms"] = round((time.monotonic() - started) * 1000, 3)
            row["terminal_observed"] = terminal.status in TERMINAL_STATUSES
            row["status"] = (
                terminal.status if terminal.status in TERMINAL_STATUSES else "NONTERMINAL"
            )
            await self.emit("terminal", row)
            started = time.monotonic()
            async with asyncio.timeout(10):
                exact = await self.client.orders.reconcile(
                    broker_order_id=accepted.id,
                    client_order_id=client_identity,
                    symbols=(request.symbol,),
                    timeout=10,
                )
                # reconcile() merges into the durable execution cache. A cache terminal
                # is not proof that this HTTP history response also contained terminal
                # status and schedule. Inspect the bounded parsed history before ingest.
                remaining = 10 - (time.monotonic() - started)
                if remaining <= 0:
                    raise TimeoutError
                search = await self.client.orders._search(
                    symbols=(request.symbol,),
                    timeframes=("M1",),
                    statuses=HISTORY_STATUSES,
                    limit=1000,
                    page_size=100,
                    max_pages=10,
                    timeout=remaining,
                )
                evidence = classify_reconciliation(
                    search.orders,
                    account_id=accepted.account_id,
                    broker_order_id=accepted.id,
                    client_order_id=client_identity,
                    complete=search.complete,
                    pages_examined=search.pages,
                )
            row["reconcile_ms"] = round((time.monotonic() - started) * 1000, 3)
            historical = evidence.order
            reconciled = exact.order
            identity = bool(
                exact.status == ReconciliationStatus.CONFIRMED
                and evidence.status == ReconciliationStatus.CONFIRMED
                and self.binding is not None
                and accepted.account_id == self.binding.account_id
                and accepted.client_order_id == client_identity
                and accepted.request == request
                and terminal.id == accepted.id
                and terminal.account_id == accepted.account_id
                and terminal.client_order_id == client_identity
                and terminal.request == request
                and reconciled is not None
                and reconciled.id == accepted.id
                and reconciled.client_order_id == client_identity
                and reconciled.account_id == accepted.account_id
                and reconciled.request == request
                and historical is not None
                and historical.id == accepted.id
                and historical.client_order_id == client_identity
                and historical.account_id == accepted.account_id
                and historical.request == request
                and historical.status == terminal.status
            )
            schedule = bool(
                accepted.accepted_entry_at == target
                and accepted.accepted_duration == 60
                and terminal.accepted_entry_at == target
                and terminal.accepted_duration == 60
                and historical is not None
                and historical.accepted_entry_at == target
                and historical.accepted_duration == 60
            )
            row.update(history_exact_match=identity, timing_confirmed=schedule)
            row["history_evidence_source"] = "bounded_history_before_cache_merge"
            row["confirmed"] = (
                identity and schedule and row["terminal_observed"] and not row["errors"]
            )
            row["outcome"] = "confirmed" if row["confirmed"] else "unconfirmed"
            if not row["confirmed"]:
                self.failure("verification", row=row, category="authoritative_match_failed")
        except asyncio.CancelledError:
            raise
        except Exception as error:
            row["outcome"] = "unconfirmed"
            self.failure("result" if "result_ms" not in row else "reconcile", row=row, error=error)

    async def observe_entry(self, row: dict[str, Any], entry: JournalEntry) -> None:
        expected = OrderRequest(
            symbol=row["symbol"], direction=Direction.CALL, investment=Decimal(1), timeframe="M1"
        )
        if entry.request != expected:
            row["outcome"] = "unknown"
            self.failure("journal", row=row, category="persisted_intent_mismatch")
            return
        if entry.state == "NOT_SENT":
            row["outcome"] = "not_sent"
            return
        started = time.monotonic()
        try:
            async with asyncio.timeout(10):
                result = await self.client.orders.reconcile(
                    client_order_id=entry.client_order_id,
                    broker_order_id=entry.broker_order_id,
                    symbols=(entry.request.symbol,),
                    timeout=10,
                )
            row["reconcile_ms"] = round((time.monotonic() - started) * 1000, 3)
            accepted = result.order
            if accepted is None:
                row["outcome"] = "unknown"
                self.failure("reconcile", row=row, category="attempt_unresolved")
                return
            await self.follow(
                row, accepted, entry.request, entry.intended_entry_at, entry.client_order_id
            )
        except asyncio.CancelledError:
            raise
        except Exception as error:
            row["outcome"] = "unknown"
            self.failure("reconcile", row=row, error=error)

    async def attempt(self, row: dict[str, Any], target: datetime) -> None:
        if self.halted:
            return
        started = time.monotonic()
        row["started"] = True
        row["outcome"] = "starting"
        row["target_entry_at"] = target.isoformat()
        if not await self.emit("attempt_started", row) or self.halted:
            row.update(started=False, outcome="not_started")
            return
        request = OrderRequest(
            symbol=row["symbol"], direction=Direction.CALL, investment=Decimal(1), timeframe="M1"
        )
        timing = OrderTiming(signal_id=signal_id(self.run_id, row["position"]), entry_at=target)
        accepted: Order | None = None
        try:
            placed = time.monotonic()
            try:
                accepted = await self.client.orders.place(request, timing=timing)
            except (OrderScheduleMismatchError, OrderScheduleUnverifiedError) as error:
                accepted = error.order
                self.failure("schedule", row=row, error=error)
            finally:
                row["place_ms"] = round((time.monotonic() - placed) * 1000, 3)
            entry = await self.journal(row["position"])
            if entry is None:
                raise StorageError("Accepted attempt has no durable journal")
            await self.follow(row, accepted, request, target, entry.client_order_id)
        except asyncio.CancelledError:
            self.halted = True
            row["outcome"] = "unknown"
            try:
                entry = await self.journal(row["position"])
                if entry is not None and entry.state == "NOT_SENT":
                    row["outcome"] = "not_sent"
            except StorageError:
                pass
            raise
        except Exception as error:
            if accepted is not None:
                # Journal failure cannot erase a known accepted order. Observe with
                # its authoritative IDs while retaining the critical failure.
                self.failure("journal", row=row, error=error)
                await self.follow(row, accepted, request, target, accepted.client_order_id or "")
            else:
                await self.classify_failure(row, error)
        finally:
            row["total_ms"] = round((time.monotonic() - started) * 1000, 3)
            await self.emit("attempt_finished", row, errors=row["errors"])

    async def run(self) -> None:
        monitor: asyncio.Task[None] | None = None
        try:
            self.store = self.client._context.journal_storage
            self.binding = self.client._context._auth_binding
            if self.store is None or self.binding is None or not self.scope_valid():
                raise StorageError("A confirmed TEST journal is required")
            entries = await self.store.list_journal(self.binding)
            by_signal = {entry.signal_id: entry for entry in entries}
            previous = {
                row["position"]: by_signal[signal_id(self.run_id, row["position"])]
                for row in self.rows
                if signal_id(self.run_id, row["position"]) in by_signal
            }
            all_run_signals = {
                signal_id(self.run_id, index): index for index in range(1, TOTAL + 1)
            }
            self.report["observation_only"] = any(
                entry.signal_id in all_run_signals for entry in entries
            )
            self.report["allow_prior_unknown"] = self.allow_prior_unknown
            self.report["isolated_previous_unknown"] = (
                sum(
                    entry.state == "UNKNOWN" and entry.signal_id not in all_run_signals
                    for entry in entries
                )
                if self.allow_prior_unknown
                else 0
            )
            await self.emit("run_started")
            if self.output.failed:
                return
            if hasattr(self.client._context, "realtime"):
                execution = self.client.orders._execution
                self._observer = ExecutionEventObserver(
                    self.client._context.realtime,
                    lambda identity: all_run_signals.get(execution._by_client.get(identity, "")),
                )
                self._observer.start()
            monitor = asyncio.create_task(self.monitor())
            if self.report["observation_only"]:
                for start in range(0, self.total, self.batch_size):
                    work = []
                    for row in self.rows[start : start + self.batch_size]:
                        if row["position"] in previous:
                            row["started"] = True
                            work.append(self.observe_entry(row, previous[row["position"]]))
                    await asyncio.gather(*work)
                return
            blocked_states = {"INTENDED", "DISPATCHING", "ACCEPTED"}
            if not self.allow_prior_unknown:
                blocked_states.add("UNKNOWN")
            if any(entry.state in blocked_states for entry in entries):
                self.failure("journal", category="previous_unresolved_attempts")
                return
            for start in range(0, self.total, self.batch_size):
                if self.halted:
                    break
                await self.wait_ready()
                eligible = await self.client.market.list_assets(mode="OPTION", timeframe="M1")
                if not set(SYMBOLS).issubset({asset.symbol for asset in eligible}):
                    self.failure("preflight", category="asset_ineligible")
                    break
                balance = await self.client.accounts.balance()
                batch_count = min(self.batch_size, self.total - start)
                if balance.account_id != self.binding.account_id or balance.amount < Decimal(
                    batch_count
                ):
                    self.failure("preflight", category="test_balance_insufficient")
                    break
                target = await self.prepare_target()
                if self.halted:
                    break
                before = asdict(self.client.orders.diagnostics)
                batch: dict[str, Any] = {
                    "batch": start // self.batch_size + 1,
                    "target_entry_at": target.isoformat(),
                }
                self.report["batches"].append(batch)
                await self.emit(
                    "batch_started", batch=batch["batch"], target_entry_at=target.isoformat()
                )
                await asyncio.gather(
                    *(
                        self.attempt(row, target)
                        for row in self.rows[start : start + self.batch_size]
                    )
                )
                after = asdict(self.client.orders.diagnostics)
                batch["diagnostics"] = after
                batch["counter_deltas"] = {
                    name: after[name] - before[name]
                    for name in (
                        "dispatches",
                        "acknowledgments",
                        "settlements",
                        "unknown",
                        "deadlines",
                        "recoveries",
                        "refused",
                        "reconciled",
                        "cleanup_failures",
                    )
                }
                await self.emit("batch_finished", batch=batch["batch"])
        except asyncio.CancelledError:
            self.halted = True
            self.report["interrupted"] = True
            raise
        except Exception as error:
            self.failure("run", error=error)
        finally:
            self._monitor_stop.set()
            try:
                if monitor is not None:
                    await monitor
            except asyncio.CancelledError:
                self.halted = True
                self.report["interrupted"] = True
                raise
            finally:
                await self.drain_execution_events()
                self.report["finished"] = True
                self.report["halted"] = self.halted
                await self.emit("run_finished")

    async def finish_observer(self) -> None:
        """Called after the SDK stops the reader; no late response window is discarded."""
        if self._observer is not None:
            self._observer.close()  # Restore synchronously, even if draining is cancelled.
            await self.drain_execution_events()


async def connect(config: ClientConfig, *, no_prompt: bool) -> EbinexClient:
    client = EbinexClient(config=config)
    try:
        await client.connect()
        return client
    except InterventionRequiredError:
        raise
    except AuthenticationError:
        if no_prompt or not sys.stdin.isatty():
            raise
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        credentials = Credentials(
            email=getpass.getpass("Email (hidden): "),
            password=SecretStr(getpass.getpass("Password (hidden): ")),
        )
    client = EbinexClient(credentials, config)
    await client.connect()
    return client


async def execute(args: argparse.Namespace) -> bool:
    output = LoadOutput(args.report, args.events, args.data_directory, args.key_file)
    total = getattr(args, "max_orders", TOTAL)
    batch_size = getattr(args, "batch_size", BATCH)
    report = new_report(args.run_id, preview=args.preview, total=total, batch_size=batch_size)
    client: EbinexClient | None = None
    probe: LoadProbe | None = None
    try:
        await output.open()
        await output.emit(
            {
                "at": datetime.now(UTC).isoformat(),
                "phase": "preview" if args.preview else "connecting",
                "run": args.run_id,
            },
            report,
        )
        if args.preview:
            report["preview_complete"] = True
        else:
            settings = ProtectedStorageConfig(
                data_directory=args.data_directory, key_file=args.key_file
            )
            config = ClientConfig(
                enable_test_orders=True,
                auth_persistence=AuthPersistenceConfig(enabled=True, storage=settings),
                order_journal=OrderJournalConfig(storage=settings),
            )
            client = await connect(config, no_prompt=args.no_prompt)
            probe = LoadProbe(
                client,
                output,
                args.run_id,
                allow_prior_unknown=args.allow_prior_unknown,
                total=total,
                batch_size=batch_size,
            )
            report = probe.report
            await probe.run()
    except asyncio.CancelledError:
        report["interrupted"] = True
        report["passed"] = False
        if not output.failed:
            await output.emit({"phase": "interrupted", "run": args.run_id}, report)
        raise
    except Exception as error:
        report["errors"].append({"phase": "startup", **safe_failure(error, ROOT)})
        report["passed"] = False
        if not output.failed:
            await output.emit(
                {"phase": "startup_failed", "run": args.run_id, "errors": report["errors"]}, report
            )
    finally:
        try:
            if client is not None:
                try:
                    try:
                        await client.disconnect()
                        report["client_disconnected"] = True
                    except Exception as error:
                        report["passed"] = False
                        report["errors"].append({"phase": "cleanup", **safe_failure(error, ROOT)})
                finally:
                    if probe is not None:
                        await probe.finish_observer()
                diagnostic = asdict(client.orders.diagnostics)
                report["diagnostics_after_disconnect"] = diagnostic
                if diagnostic["cleanup_failures"]:
                    report["passed"] = False
                    if not any(
                        error["category"] == "execution_cleanup_failed"
                        for error in report["errors"]
                    ):
                        report["errors"].append(
                            {"phase": "cleanup", "category": "execution_cleanup_failed"}
                        )
            if not output.failed:
                await output.emit({"phase": "cleanup_finished", "run": args.run_id}, report)
        except OutputError:
            report["passed"] = False
        finally:
            await output.close()
    return bool(
        (report.get("preview_complete") or report["passed"])
        and not report["errors"]
        and not output.failed
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live-demo-orders", action="store_true")
    parser.add_argument("--environment", required=True)
    parser.add_argument("--investment", required=True)
    parser.add_argument("--max-orders", required=True, type=int)
    parser.add_argument("--batch-size", required=True, type=int)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--data-directory", required=True, type=Path)
    parser.add_argument("--key-file", required=True, type=Path)
    parser.add_argument("--report", required=True, type=Path)
    parser.add_argument("--events", required=True, type=Path)
    parser.add_argument("--preview", action="store_true")
    parser.add_argument(
        "--allow-prior-unknown",
        action="store_true",
        help="Explicitly allow independent new signals while preserving old UNKNOWN attempts",
    )
    parser.add_argument(
        "--no-prompt", action="store_true", help="Require a restorable protected session"
    )
    args = parser.parse_args()
    if not (
        args.live_demo_orders
        and args.environment == "TEST"
        and args.investment == "1"
        and 1 <= args.max_orders <= TOTAL
        and 1 <= args.batch_size <= min(BATCH, args.max_orders)
        and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", args.run_id)
    ):
        parser.error(
            "requires TEST, investment 1, 1..50 attempts, batch size 1..10 and a safe run label"
        )
    # Third-party diagnostics are not the structured allowlisted event stream.
    logging.disable(logging.CRITICAL)
    try:
        success = asyncio.run(execute(args))
    except KeyboardInterrupt:
        success = False
    print("Sanitized M1 load output preserved; protected journal is never replayed.")
    if not success:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
