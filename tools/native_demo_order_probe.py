"""Experimental one-order TEST wire diagnostic; never enables public order contracts."""

import argparse
import asyncio
import getpass
import hashlib
import json
import logging
import math
import os
import stat
import warnings
from collections.abc import AsyncGenerator, Callable
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, cast
from uuid import uuid4

from pydantic import SecretStr

from ebinex_sdk import (
    Balance,
    Candle,
    ClientConfig,
    Credentials,
    EbinexClient,
    OrderRequest,
    ProtectedStorageConfig,
)
from ebinex_sdk._realtime import ReceivedEvent
from ebinex_sdk.models.enums import AccountEnvironment, Direction
from ebinex_sdk.models.readiness import ConnectionState
from ebinex_sdk.protocols.sockjs import encode_messages
from ebinex_sdk.protocols.stomp import StompFrame, encode_frame
from ebinex_sdk.services._accounts import authentication_headers
from ebinex_sdk.services._history import HISTORY_STATUSES, TERMINAL_STATUSES
from ebinex_sdk.services._order_wire import OPTION_DURATION
from ebinex_sdk.services.market import MarketService
from ebinex_sdk.storage import JournalEntry, ProtectedStore, StorageBinding
from ebinex_sdk.transports.websocket import WebSocketTransport

SIGNAL = "diagnostic-single-order-v1"
SYMBOL = "BTCUSDX"
DESTINATIONS = ("/user/topic/execute", "/user/topic/TEST")


class ProbeBlocked(Exception):
    """A local diagnostic safeguard failed; never includes private context."""


@dataclass(frozen=True)
class ProbeScope:
    """One immutable TEST diagnostic, never an SDK execution authorization."""

    environment: str = "TEST"
    symbol: str = SYMBOL
    mode: str = "OPTION"
    timeframe: str = "M1"
    investment: Decimal = Decimal(1)
    max_orders: int = 1

    def __post_init__(self) -> None:
        if (
            self.environment != "TEST"
            or self.mode != "OPTION"
            or (self.symbol, self.timeframe)
            not in {(SYMBOL, "M1"), ("CRXUSDT", "M5"), ("CRXUSDT", "M15")}
            or not isinstance(self.investment, Decimal)
            or not self.investment.is_finite()
            or self.investment != 1
            or type(self.max_orders) is not int
            or self.max_orders != 1
        ):
            raise ProbeBlocked("diagnostic_scope_refused")


def build_diagnostic_payload(
    scope: ProbeScope,
    *,
    account_id: str,
    client_order_id: str,
    entry_at: datetime,
    price: Decimal,
    asset: str,
) -> dict[str, Any]:
    """Observed browser frame contract, with unverified proof omission explicit in CLI."""
    scope.__post_init__()
    seconds = OPTION_DURATION[scope.timeframe]
    if (
        entry_at.tzinfo is None
        or entry_at.utcoffset() is None
        or entry_at.astimezone(UTC).minute % (seconds // 60)
        or entry_at.second
        or entry_at.microsecond
        or not account_id.strip()
        or not client_order_id.strip()
        or not price.is_finite()
        or price <= 0
        or not math.isfinite(float(price))
        or Decimal(str(float(price))) != price
        or asset != "USDT"
    ):
        raise ProbeBlocked("diagnostic_payload_refused")
    end = entry_at.astimezone(UTC) + timedelta(seconds=seconds)
    return {
        "binaryOrderType": "OPTION",
        "accountId": account_id,
        "candleTimeFrame": scope.timeframe,
        "symbol": scope.symbol,
        "direction": "BULL",
        "invest": "1",
        "asset": asset,
        "candleEndTime": int(end.timestamp() * 1000),
        "price": float(price),
        "clientOrderId": client_order_id,
    }


def validate_eligibility(market: MarketService, scope: ProbeScope, now: float) -> None:
    current = next((item for item in market._cache or () if item.symbol == scope.symbol), None)
    mode = current.modes.get("OPTION") if current is not None else None
    if (
        market._cache_scope != market._scope()[0]
        or now >= market._expires_at
        or current is None
        or current.market_status != "OPEN"
        or mode is None
        or mode.status != "ACTIVE"
        or scope.timeframe not in mode.timeframes
    ):
        raise ProbeBlocked("asset_eligibility_changed")


def _latch_schedule(
    report: dict[str, object],
    entry: JournalEntry,
    start: datetime | None,
    duration: int | None,
) -> None:
    report["target_mismatch"] = bool(report.get("target_mismatch")) or bool(
        (start is not None and start != entry.intended_entry_at)
        or (duration is not None and duration != OPTION_DURATION[entry.request.timeframe])
    )


async def _durable_unknown(
    store: ProtectedStore,
    binding: StorageBinding,
    entry: JournalEntry,
) -> None:
    task = asyncio.create_task(
        store.write_journal(binding, entry.model_copy(update={"state": "UNKNOWN"}))
    )
    cancelled = False
    while not task.done():
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError:
            cancelled = True
    task.result()
    if cancelled:
        raise asyncio.CancelledError


async def dispatch_once(
    store: ProtectedStore,
    binding: StorageBinding,
    entry: JournalEntry,
    payload: dict[str, Any],
    transport: WebSocketTransport,
    preflight: Callable[[], None],
    report: dict[str, object] | None = None,
) -> None:
    # Refuse every prior state, including INTENDED/TERMINAL: this is one immutable attempt.
    if await store.list_journal(binding):
        raise ProbeBlocked("attempt_already_recorded")
    preflight()
    await store.write_journal(binding, entry)
    dispatching = entry.model_copy(update={"state": "DISPATCHING"})
    await store.write_journal(binding, dispatching)
    try:
        if await store.read_journal(binding, entry.signal_id) != dispatching:
            raise ProbeBlocked("dispatching_readback_unconfirmed")
        preflight()  # Durable writes consume time; validate again immediately before publication.
        wire = encode_messages(
            (
                encode_frame(
                    StompFrame(
                        "SEND",
                        {"destination": "/user/topic/execute", "content-type": "application/json"},
                        json.dumps(payload, allow_nan=False, separators=(",", ":")),
                    )
                ),
            )
        )
        # This also bounds time waiting for the SDK transport's own send lock.
        async with asyncio.timeout(1):
            if report is not None:
                report["transport_send_invoked"] = True
            await transport.send(wire)
    finally:
        # Successful transport send is not acceptance. Every outcome starts UNKNOWN.
        await _durable_unknown(store, binding, entry)


def correlate(body: str, entry: JournalEntry, binding: StorageBinding) -> dict[str, Any] | None:
    try:
        document = json.loads(body, parse_float=Decimal)
        if not isinstance(document, dict):
            return None
        if isinstance(document.get("data"), dict):
            data = document["data"]
            if data.get("event") != "single_user_order":
                return None
            document = data.get("payload")
        if not isinstance(document, dict):
            return None
        required = {
            "clientOrderId": entry.client_order_id,
            "accountId": binding.account_id,
            "symbol": entry.request.symbol,
            "direction": "BULL",
            "binaryOrderType": "OPTION",
            "candleTimeFrame": entry.request.timeframe,
        }
        if any(document.get(key) != value for key, value in required.items()):
            return None
        if document.get("environment", "TEST") != "TEST":
            return None
        if document.get("status") not in HISTORY_STATUSES:
            return None
        if not isinstance(document.get("id"), str) or not document["id"].strip():
            return None
        if isinstance(document.get("invest"), bool) or Decimal(str(document.get("invest"))) != 1:
            return None
        return document
    except (ValueError, InvalidOperation, RecursionError):
        return None


def _timestamp(value: Any) -> datetime | None:
    try:
        if type(value) is int:
            return datetime.fromtimestamp(value / 1000, UTC)
        if isinstance(value, str):
            result = datetime.fromisoformat(value)
            if result.tzinfo is not None and result.utcoffset() is not None:
                return result.astimezone(UTC)
    except (ValueError, OverflowError, OSError):
        pass
    return None


def _asset(document: Any) -> str:
    # The frontend keyBy(response, 'key') builds its dictionary after GET /parameters.
    # Only the DEFAULT_COIN row is relevant; other configuration values stay private.
    if not isinstance(document, list) or any(not isinstance(row, dict) for row in document):
        raise ProbeBlocked("default_coin_unconfirmed")
    matches = [row for row in document if row.get("key") == "DEFAULT_COIN"]
    if len(matches) != 1:
        raise ProbeBlocked("default_coin_unconfirmed")
    value = matches[0].get("value")
    if not isinstance(value, str) or value.upper() not in {"USD", "USDT"}:
        raise ProbeBlocked("default_coin_unconfirmed")
    return value.upper()


def validate_balance(balance: Balance, account_id: str) -> None:
    # Balance.currency is the SDK display label; DEFAULT_COIN is the order wire asset.
    if balance.account_id != account_id or not balance.amount.is_finite() or balance.amount < 1:
        raise ProbeBlocked("balance_unconfirmed_or_insufficient")


def validate_report_path(report: Path, data: Path, key: Path) -> None:
    # Reject traversal through aliases before any prompt, and recheck before writing.
    for candidate in (report, *report.parents):
        try:
            info = candidate.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise ProbeBlocked("report_alias_not_allowed")
    resolved_report, resolved_data, resolved_key = report.resolve(), data.resolve(), key.resolve()
    if resolved_report == resolved_key or resolved_report.is_relative_to(resolved_data):
        raise ProbeBlocked("report_collides_with_private_storage")
    if report.exists() and (
        report.stat().st_nlink != 1 or os.path.samefile(report, key)
        if key.exists()
        else report.stat().st_nlink != 1
    ):
        raise ProbeBlocked("report_alias_not_allowed")


async def _watch(
    events: AsyncGenerator[ReceivedEvent, None],
    queue: asyncio.Queue[ReceivedEvent],
) -> None:
    try:
        async for event in events:
            queue.put_nowait(event)
    finally:
        await events.aclose()


async def _drain(client: EbinexClient) -> None:
    while True:
        await client._context.realtime.receive_event()


async def _observe_attempt(
    client: EbinexClient,
    store: ProtectedStore,
    binding: StorageBinding,
    entry: JournalEntry,
    queue: asyncio.Queue[ReceivedEvent],
    report: dict[str, object],
) -> None:
    clock = client._context.clock
    duration = OPTION_DURATION[entry.request.timeframe]
    finish = clock.monotonic() + duration * 2 + 20
    current = entry
    terminal_status: str | None = None
    next_history = clock.monotonic()
    while clock.monotonic() < finish:
        match: dict[str, Any] | None = None
        try:
            async with asyncio.timeout(5):
                event = await queue.get()
            if event.generation == entry.generation:
                match = correlate(event.body, entry, binding)
        except TimeoutError:
            pass
        if match is not None:
            observed_start = _timestamp(match.get("candleStartTime"))
            observed_end = _timestamp(match.get("candleEndTime"))
            observed_duration = None
            if observed_start is not None and observed_end is not None:
                observed_duration = int((observed_end - observed_start).total_seconds())
            _latch_schedule(report, entry, observed_start, observed_duration)
            if observed_end is not None and observed_end != entry.intended_entry_at + timedelta(
                seconds=duration
            ):
                report["target_mismatch"] = True
            # If the server reports a real order with a different schedule, preserve it.
            if current.broker_order_id is not None and match["id"] != current.broker_order_id:
                raise ProbeBlocked("conflicting_broker_identity")
            if terminal_status is not None:
                if match["status"] in TERMINAL_STATUSES and match["status"] != terminal_status:
                    raise ProbeBlocked("conflicting_terminal_status")
                match = None
        if match is not None:
            accepted = _timestamp(match.get("candleStartTime"))
            ended = _timestamp(match.get("candleEndTime"))
            expected_end = entry.intended_entry_at + timedelta(seconds=duration)
            timing_confirmed = accepted == entry.intended_entry_at and ended == expected_end
            terminal = match["status"] in TERMINAL_STATUSES
            report.update(
                acceptance_observed=True,
                exact_client_id_match=True,
                status=match["status"],
                timing_confirmed=timing_confirmed,
                target_mismatch=bool(report.get("target_mismatch"))
                or bool(
                    (accepted and accepted != entry.intended_entry_at)
                    or (ended and ended != expected_end)
                ),
            )
            current = current.model_copy(
                update={
                    "state": "TERMINAL" if terminal else "ACCEPTED",
                    "broker_order_id": match["id"],
                    "accepted_entry_at": accepted,
                    "accepted_duration": duration if timing_confirmed else None,
                }
            )
            await store.write_journal(binding, current)
            if terminal:
                report["terminal_observed"] = True
                terminal_status = match["status"]
        # A positive exact-ID history match can confirm; absence never does.
        if clock.monotonic() < next_history and match is None:
            continue
        next_history = clock.monotonic() + 5
        result = await client.orders.reconcile(
            client_order_id=entry.client_order_id,
            symbols=(entry.request.symbol,),
            timeframes=(entry.request.timeframe,),
            page_size=100,
            max_pages=3,
            timeout=5,
        )
        order = result.order
        if order is not None and order.client_order_id == entry.client_order_id:
            if order.account_id != binding.account_id or (
                current.broker_order_id is not None and order.id != current.broker_order_id
            ):
                raise ProbeBlocked("conflicting_history_identity")
            if order.request != entry.request:
                raise ProbeBlocked("conflicting_history_intent")
            _latch_schedule(report, entry, order.accepted_entry_at, order.accepted_duration)
            if terminal_status is not None:
                if order.status not in TERMINAL_STATUSES:
                    report["history_terminal_pending"] = True
                    continue
                if order.status != terminal_status:
                    raise ProbeBlocked("conflicting_terminal_history")
            report.update(
                acceptance_observed=True,
                exact_client_id_match=True,
                history_match=True,
                status=order.status,
                timing_confirmed=order.accepted_entry_at == entry.intended_entry_at
                and order.accepted_duration == duration,
            )
            terminal = order.status in TERMINAL_STATUSES
            current = current.model_copy(
                update={
                    "state": "TERMINAL" if terminal else "ACCEPTED",
                    "broker_order_id": order.id,
                    "accepted_entry_at": order.accepted_entry_at,
                    "accepted_duration": order.accepted_duration,
                }
            )
            await store.write_journal(binding, current)
            if terminal:
                report["terminal_observed"] = True
                report["native_test_confirmed"] = bool(report.get("timing_confirmed")) and not bool(
                    report.get("target_mismatch")
                )
                return
    report["observation_exhausted"] = True


async def run(
    credentials: Credentials,
    settings: ProtectedStorageConfig,
    report: dict[str, object],
    scope: ProbeScope = ProbeScope(),
) -> None:
    scope.__post_init__()
    store = ProtectedStore(settings)
    client = EbinexClient(credentials, ClientConfig())
    tasks: list[asyncio.Task[None]] = []
    quote: AsyncGenerator[Any, None] | None = None
    report["phase"] = "open_protected_storage"
    await store.open()
    try:
        report["phase"] = "inspect_persisted_attempt_scope"
        previous = await store.read_stored_session(allow_expired=True)
        if previous is not None and await store.list_journal(previous.binding):
            raise ProbeBlocked("attempt_already_recorded")
        # Missing binding with a known journal is a damaged scope, never a fresh attempt.
        if previous is None and store._metadata is not None and store._metadata.journal_files:
            raise ProbeBlocked("persisted_scope_missing")
        report["phase"] = "native_query_startup"
        await client.connect()
        context = client._context
        account, session, principal = context.account, context.session, context.principal_id
        if account is None or session is None or principal is None:
            raise ProbeBlocked("identity_unconfirmed")
        if account.environment != AccountEnvironment.TEST:
            raise ProbeBlocked("test_account_required")
        binding = StorageBinding(identity=principal, account_id=account.id)
        if previous is not None and previous.binding != binding:
            raise ProbeBlocked("persisted_scope_mismatch")
        if await store.list_journal(binding):
            raise ProbeBlocked("attempt_already_recorded")
        report["phase"] = "persist_account_scope"
        await store.write_session(binding, session)  # Persist immutable scope before any attempt.
        generation = client.readiness.generation
        supervisor = context.realtime
        transport = context.websocket
        if transport is None:
            raise ProbeBlocked("transport_missing")
        report["phase"] = "asset_eligibility"
        asset = await client.market.get_asset(scope.symbol)
        mode = asset.modes.get("OPTION")
        if (
            asset.market_status != "OPEN"
            or mode is None
            or mode.status != "ACTIVE"
            or scope.timeframe not in mode.timeframes
        ):
            raise ProbeBlocked("asset_ineligible")
        report["phase"] = "balance_confirmation"
        balance = await client.accounts.balance()
        validate_balance(balance, account.id)
        report["phase"] = "parameters_contract"
        parameters = await context.http.request(
            "GET",
            "/parameters",
            headers={
                **authentication_headers(context),
                "accountId": account.id,
            },
        )
        currency = _asset(parameters)
        report["wire_asset_usdt"] = currency == "USDT"
        report["balance_confirmed_same_account"] = True
        report["balance_label_is_wire_asset"] = balance.currency == currency
        report["phase"] = "register_order_listeners"
        queue: asyncio.Queue[ReceivedEvent] = asyncio.Queue(256)
        for destination in DESTINATIONS:
            events = supervisor.listen(destination)
            tasks.append(asyncio.create_task(_watch(events, queue)))  # type: ignore[arg-type]
        tasks.append(asyncio.create_task(_drain(client)))
        async with asyncio.timeout(1):
            while not all(  # noqa: ASYNC110 - bounded observer; listener has no ready event.
                supervisor._listeners.get(destination) for destination in DESTINATIONS
            ):
                await asyncio.sleep(0)
        report["phase"] = "fresh_public_market_quote"
        quote = cast(AsyncGenerator[Candle, None], client.market.stream_candles(scope.symbol, "M1"))
        async with asyncio.timeout(10):
            candle = await anext(quote)
        quote_received = context.clock.monotonic()
        report["phase"] = "fresh_broker_clock"
        await supervisor._clock_probe()
        deadline = supervisor.broker_clock.deadline(timeframe=scope.timeframe)
        price = float(candle.close)
        if not math.isfinite(price) or price <= 0:
            raise ProbeBlocked("invalid_current_price")

        def preflight() -> None:
            validate_eligibility(client.market, scope, context.clock.monotonic())
            snapshot = client.readiness
            if not all(
                (
                    snapshot.state == ConnectionState.READY,
                    snapshot.authenticated,
                    snapshot.test_account_confirmed,
                    snapshot.stomp_connected,
                    snapshot.heartbeat_ready,
                    snapshot.clock_ready,
                    snapshot.subscriptions_ready,
                    snapshot.handshake_ready,
                    not supervisor.event_gap,
                    context.generation == generation,
                    context.account == account,
                    context.session is session,
                    context.websocket is transport,
                    supervisor._transport is transport,
                    all(not task.done() for task in tasks),
                )
            ):
                raise ProbeBlocked("readiness_or_scope_changed")
            now = supervisor.broker_clock.now()
            if candle.timestamp != now.replace(second=0, microsecond=0):
                raise ProbeBlocked("price_not_current_minute")
            if context.clock.monotonic() - quote_received > 2:
                raise ProbeBlocked("price_expired")
            if deadline.remaining(context.clock) <= 1:
                raise ProbeBlocked("dispatch_deadline_expired")

        preflight()
        client_id = str(uuid4())
        end = deadline.entry_at + timedelta(seconds=OPTION_DURATION[scope.timeframe])
        payload = build_diagnostic_payload(
            scope,
            account_id=account.id,
            client_order_id=client_id,
            entry_at=deadline.entry_at,
            price=candle.close,
            asset=currency,
        )
        request = OrderRequest(
            symbol=scope.symbol,
            direction=Direction.CALL,
            investment=scope.investment,
            timeframe=scope.timeframe,
        )
        entry = JournalEntry(
            signal_id=SIGNAL + ":" + scope.timeframe,
            client_order_id=client_id,
            state="INTENDED",
            generation=generation,
            request=request,
            intended_entry_at=deadline.entry_at,
            intent_hash=hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest(),
        )
        report.update(
            test_account_confirmed=True,
            target_entry_at=deadline.entry_at.isoformat(),
            target_end_at=end.isoformat(),
            proof_omitted=True,
            public_orders_place_used=False,
        )
        report["phase"] = "durable_single_dispatch"
        await dispatch_once(store, binding, entry, payload, transport, preflight, report)
        report["transport_send_returned"] = True
        try:
            await quote.aclose()
        except Exception as error:
            report["quote_cleanup_failure"] = {"category": type(error).__name__}
        quote = None
        report["phase"] = "exact_order_observation"
        await _observe_attempt(client, store, binding, entry, queue, report)
        report["phase"] = "observation_finished"
    finally:
        for task in tasks:
            task.cancel()
        try:
            if tasks:
                await asyncio.gather(*tasks, return_exceptions=True)
            if quote is not None:
                with suppress(Exception):
                    await quote.aclose()
        finally:
            try:
                await client.disconnect()
            finally:
                await store.close()  # Persistent journal and key are intentionally preserved.


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live-demo-order", action="store_true")
    parser.add_argument("--allow-unverified-order-contract", action="store_true")
    parser.add_argument("--environment", required=True)
    parser.add_argument("--symbol", required=True)
    parser.add_argument("--timeframe", default="M1")
    parser.add_argument("--mode", default="OPTION")
    parser.add_argument("--investment", required=True)
    parser.add_argument("--max-orders", required=True)
    parser.add_argument("--data-directory", required=True, type=Path)
    parser.add_argument("--key-file", required=True, type=Path)
    parser.add_argument("--report", required=True, type=Path)
    parser.add_argument("--preview", action="store_true")
    args = parser.parse_args()
    if not all(
        (
            args.live_demo_order,
            args.allow_unverified_order_contract,
            args.environment == "TEST",
            args.investment == "1",
            args.max_orders == "1",
        )
    ):
        parser.error("requires explicit diagnostic opt-ins and TEST/1/max-orders=1")
    try:
        scope = ProbeScope(symbol=args.symbol, timeframe=args.timeframe, mode=args.mode)
    except ProbeBlocked:
        parser.error("requires BTCUSDX OPTION M1 or CRXUSDT OPTION M5/M15")
    try:
        validate_report_path(args.report, args.data_directory, args.key_file)
    except Exception:
        parser.error("report must be a regular file outside private data and distinct from the key")
    report: dict[str, object] = {
        "kind": "experimental-single-demo-order-contract",
        "at": datetime.now(UTC).isoformat(),
        "environment": "TEST",
        "symbol": scope.symbol,
        "mode": scope.mode,
        "timeframe": scope.timeframe,
        "investment": 1,
        "max_orders": 1,
        "proof_omitted": True,
        "public_orders_place_used": False,
        "acceptance_observed": False,
        "terminal_observed": False,
        "native_test_confirmed": False,
        "preview_only": args.preview,
        "production_gate_8_2_changed": False,
        "automatic_retry": False,
        "transport_send_invoked": False,
    }
    logging.disable(logging.CRITICAL)
    if not args.preview:
        try:
            settings = ProtectedStorageConfig(
                data_directory=args.data_directory, key_file=args.key_file
            )
            with warnings.catch_warnings():
                warnings.simplefilter("error", getpass.GetPassWarning)
                credentials = Credentials(
                    email=getpass.getpass("Email (hidden): "),
                    password=SecretStr(getpass.getpass("Password (hidden): ")),
                )
            asyncio.run(run(credentials, settings, report, scope))
        except KeyboardInterrupt:
            report["interrupted"] = True
        except Exception as error:
            report["failure"] = {"category": type(error).__name__}
            if isinstance(error, ProbeBlocked):
                report["blocked_reason"] = str(error)
    try:
        validate_report_path(args.report, args.data_directory, args.key_file)
        args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    except Exception:
        print("Diagnostic report could not be written safely; preserve the protected journal.")
        raise SystemExit(1) from None
    print("Sanitized experimental diagnostic report written; persistent journal preserved.")
    if not args.preview and (
        not report.get("native_test_confirmed")
        or report.get("failure")
        or report.get("interrupted")
    ):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
