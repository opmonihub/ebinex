"""Manual bounded TEST homologation through the public SDK order API; never run by pytest."""

import argparse
import asyncio
import getpass
import json
import logging
import time
import warnings
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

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
from ebinex_sdk.exceptions import OrderScheduleMismatchError, OrderScheduleUnverifiedError
from ebinex_sdk.models.enums import Direction
from ebinex_sdk.services._history import TERMINAL_STATUSES

try:
    from tools.native_demo_order_probe import validate_report_path
except ModuleNotFoundError:
    from native_demo_order_probe import (  # type: ignore[no-redef,import-not-found]
        validate_report_path,
    )


async def _settle(
    client: EbinexClient,
    request: OrderRequest,
    timing: OrderTiming,
    stage: dict[str, object],
) -> None:
    started = time.monotonic()
    accepted: Order | None = None
    try:
        try:
            accepted = await client.orders.place(request, timing=timing)
            stage.update(accepted=True, place_elapsed_ms=round((time.monotonic() - started) * 1000))
        except (OrderScheduleMismatchError, OrderScheduleUnverifiedError) as error:
            # Preserve and follow the actual accepted order; never publish another.
            accepted = error.order
            stage.update(accepted=True, schedule_failure=type(error).__name__)
        stage["public_api_used"] = True
        stage["accepted_status"] = accepted.status
        terminal = await client.orders.wait_result(
            accepted.id,
            symbols=(request.symbol,),
            timeout=150,
            max_polls=100,
            poll_interval=2,
        )
        stage.update(
            terminal_observed=terminal.status in TERMINAL_STATUSES,
            status=terminal.status,
            same_broker_identity=terminal.id == accepted.id,
            same_client_identity=bool(
                terminal.client_order_id and terminal.client_order_id == accepted.client_order_id
            ),
            same_test_account=bool(
                terminal.account_id and terminal.account_id == accepted.account_id
            ),
        )
        exact = await client.orders.reconcile(
            broker_order_id=accepted.id,
            client_order_id=accepted.client_order_id,
            symbols=(request.symbol,),
            timeout=10,
        )
        historical = exact.order
        stage["history_exact_match"] = bool(
            historical is not None
            and historical.id == accepted.id
            and historical.client_order_id == accepted.client_order_id
            and historical.account_id == accepted.account_id
            and historical.request == request
            and historical.status == terminal.status
        )
        stage["timing_confirmed"] = bool(
            historical is not None
            and historical.accepted_entry_at == timing.entry_at
            and historical.accepted_duration == 60
        )
        stage["confirmed"] = all(
            stage.get(key) is True
            for key in (
                "accepted",
                "terminal_observed",
                "same_broker_identity",
                "same_client_identity",
                "same_test_account",
                "history_exact_match",
                "timing_confirmed",
            )
        ) and not stage.get("schedule_failure")
    except Exception as error:
        stage["failure_category"] = type(error).__name__
        stage["confirmed"] = False
    finally:
        stage["total_elapsed_ms"] = round((time.monotonic() - started) * 1000)


async def _clean_reconnect(client: EbinexClient) -> dict[str, object]:
    """Verify the explicit inventory/timeframe scope before a controlled socket close."""
    assets = await client.market.list_assets(mode=None)
    symbols = tuple(asset.symbol for asset in assets)
    timeframes = tuple(
        sorted(
            {
                timeframe
                for asset in assets
                for mode in asset.modes.values()
                for timeframe in mode.timeframes
            }
        )
    )
    search = await client.orders._search(
        symbols=symbols,
        timeframes=timeframes,
        statuses=("PENDING", "OPEN"),
        limit=10000,
        page_size=100,
        max_pages=10,
        timeout=15,
    )
    result: dict[str, object] = {
        "inventory_symbol_count": len(symbols),
        "timeframes": timeframes,
        "history_complete_for_explicit_scope": search.complete,
        "open_order_count": len(search.orders),
        "reconnect_attempted": False,
        "ok": False,
    }
    if not search.complete or search.orders:
        return result
    context = client._context
    generation = context.generation
    account = context.account
    transport = context.websocket
    if transport is None:
        return result
    result["reconnect_attempted"] = True
    started = time.monotonic()
    await transport.close()
    async with asyncio.timeout(30):
        while not (  # noqa: ASYNC110 - bounded manual observer; no public readiness event.
            client.readiness.generation > generation and client.readiness.orders_ready
        ):
            await asyncio.sleep(0.05)
    result.update(
        ok=context.account == account,
        same_test_account=context.account == account,
        elapsed_ms=round((time.monotonic() - started) * 1000),
    )
    return result


async def run(
    credentials: Credentials,
    settings: ProtectedStorageConfig,
    symbols: tuple[str, ...],
    report: dict[str, object],
) -> None:
    config = ClientConfig(
        enable_test_orders=True,
        auth_persistence=AuthPersistenceConfig(enabled=True, storage=settings),
        order_journal=OrderJournalConfig(storage=settings),
    )
    client = EbinexClient(credentials, config)
    started = time.monotonic()
    try:
        report["phase"] = "connect"
        await client.connect()
        report["connect_elapsed_ms"] = round((time.monotonic() - started) * 1000)
        report["test_account_confirmed"] = client.readiness.test_account_confirmed
        context = client._context
        store = context.journal_storage
        account, principal = context.account, context.principal_id
        if store is None or account is None or principal is None:
            raise RuntimeError("Required protected scope is unavailable")
        from ebinex_sdk.storage import StorageBinding

        binding = StorageBinding(identity=principal, account_id=account.id)
        previous = await store.list_journal(binding)
        report["previous_not_sent_attempts"] = sum(entry.state == "NOT_SENT" for entry in previous)
        # A classified UNKNOWN/TERMINAL attempt remains immutable, while the
        # protocol permits independent signal identities to proceed. Never
        # replay INTENDED or DISPATCHING entries from a previous run.
        if any(entry.state in {"INTENDED", "DISPATCHING"} for entry in previous):
            report["previous_attempts_blocked_new_homologation"] = True
            return
        report["phase"] = "readiness"
        async with asyncio.timeout(30):
            while not client.readiness.orders_ready:  # noqa: ASYNC110
                await asyncio.sleep(0.05)
        eligible = await client.market.list_assets(mode="OPTION", timeframe="M1")
        if any(symbol not in {asset.symbol for asset in eligible} for symbol in symbols):
            report["asset_ineligible"] = True
            return
        # Pick once, with sufficient preparation margin; do not retarget after place starts.
        report["phase"] = "target_preparation"
        async with asyncio.timeout(70):
            while True:
                if client.readiness.orders_ready:
                    now = context.realtime.broker_clock.now()
                    # Keep outside clock-uncertainty overlap at the minute boundary.
                    if 2 <= now.second < 25:
                        target = now.replace(second=0, microsecond=0) + timedelta(minutes=1)
                        break
                await asyncio.sleep(0.1)
        report.update(
            target_entry_at=target.isoformat(),
            target_end_at=(target + timedelta(minutes=1)).isoformat(),
        )
        stages: list[dict[str, object]] = [
            {"symbol": symbol, "confirmed": False} for symbol in symbols
        ]
        report.update(phase="public_orders", public_api_used=True, orders=stages)
        await asyncio.gather(
            *(
                _settle(
                    client,
                    OrderRequest(
                        symbol=symbol,
                        direction=Direction.CALL,
                        investment=Decimal(1),
                        timeframe="M1",
                    ),
                    OrderTiming(signal_id="public-homologation-" + uuid4().hex, entry_at=target),
                    stage,
                )
                for symbol, stage in zip(symbols, stages, strict=True)
            )
        )
        report["orders_confirmed"] = sum(stage.get("confirmed") is True for stage in stages)
        report["orders_complete"] = report["orders_confirmed"] == len(symbols)
        if report["orders_complete"]:
            reconnect = await _clean_reconnect(client)
            report["clean_reconnect"] = reconnect
            report["complete"] = reconnect["ok"] is True
        report["phase"] = "finished"
    finally:
        report["diagnostics"] = asdict(client.orders.diagnostics)
        await client.disconnect()
        report["client_disconnected"] = True


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live-demo-orders", action="store_true")
    parser.add_argument("--environment", required=True)
    parser.add_argument("--symbols", nargs="+", required=True)
    parser.add_argument("--investment", required=True)
    parser.add_argument("--max-orders", type=int, required=True)
    parser.add_argument("--data-directory", type=Path, required=True)
    parser.add_argument("--key-file", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--preview", action="store_true")
    args = parser.parse_args()
    if not (
        args.live_demo_orders
        and args.environment == "TEST"
        and args.investment == "1"
        and 1 <= args.max_orders <= 2
        and len(args.symbols) == args.max_orders
        and len(set(args.symbols)) == len(args.symbols)
        and all(symbol in {"BTCUSDX", "ETHUSDX"} for symbol in args.symbols)
    ):
        parser.error(
            "requires explicit TEST, investment 1, one or two distinct BTCUSDX/ETHUSDX orders"
        )
    try:
        validate_report_path(args.report, args.data_directory, args.key_file)
    except Exception:
        parser.error("report must be outside private data and distinct from the key")
    report: dict[str, object] = {
        "kind": "native-public-sdk-order-homologation",
        "at": datetime.now(UTC).isoformat(),
        "environment": "TEST",
        "investment_per_order": "1",
        "max_orders": args.max_orders,
        "preview_only": args.preview,
        "public_api_used": False,
        "orders_confirmed": 0,
        "automatic_retry": False,
        "complete": False,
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
            asyncio.run(run(credentials, settings, tuple(args.symbols), report))
        except KeyboardInterrupt:
            report["interrupted"] = True
        except Exception as error:
            report["failure_category"] = type(error).__name__
    validate_report_path(args.report, args.data_directory, args.key_file)
    args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print("Sanitized public SDK TEST report written; protected journal preserved.")
    if not args.preview and (
        not report.get("complete") or report.get("failure_category") or report.get("interrupted")
    ):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
