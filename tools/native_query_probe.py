"""Manual TEST query probe. No orders; never run from the standard test suite."""

import argparse
import asyncio
import getpass
import json
import math
import secrets
import tempfile
import time
import warnings
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

from pydantic import SecretStr

from ebinex_sdk import (
    AuthPersistenceConfig,
    ClientConfig,
    Credentials,
    EbinexClient,
    ProtectedStorageConfig,
)
from ebinex_sdk.exceptions import EbinexError
from ebinex_sdk.services.market import CandleGapError
from ebinex_sdk.storage import protect_private_path

try:  # Also supports direct execution with tools/ as Python's import root.
    from tools._native_observation import observe
except ModuleNotFoundError:
    from _native_observation import observe  # type: ignore[no-redef,import-not-found]


async def probe(
    credentials: Credentials,
    private: Path,
    *,
    observe_seconds: float = 6,
    sample_seconds: float = 5,
    report: dict[str, object] | None = None,
    checkpoint: Callable[[], None] | None = None,
) -> dict[str, object]:
    protect_private_path(private, directory=True)
    key = private / "temporary.storage-key"
    key.write_bytes(secrets.token_bytes(32))
    protect_private_path(key, directory=False)
    config = ClientConfig(
        auth_persistence=AuthPersistenceConfig(
            enabled=True,
            storage=ProtectedStorageConfig(data_directory=private / "data", key_file=key),
        )
    )
    stages: dict[str, object] = {}
    report = report if report is not None else {}
    report.update(
        {
            "kind": "native-sdk-query-lifecycle",
            "at": datetime.now(UTC).isoformat(),
            "environment": "TEST",
            "order_count": 0,
            "stages": stages,
            "continuous_60_minutes": False,
            "natural_renewal_observed": False,
            "natural_renewal_note": (
                "No supported token renewal was directly observed by this probe."
            ),
            "temporary_storage_removed_after_run": False,
        }
    )
    client = EbinexClient(credentials, config)
    account_id: str | None = None
    try:
        started = time.monotonic()
        await client.connect()
        stages["connect"] = {
            "ok": client.is_connected,
            "elapsed_ms": round((time.monotonic() - started) * 1000),
            "test_account_confirmed": client.readiness.test_account_confirmed,
            "clock_ready": client.readiness.clock_ready,
            "orders_ready": client.readiness.orders_ready,
        }
        account = client._context.account
        account_id = account.id if account is not None else None
        assets = await client.market.list_assets()
        symbols = tuple(asset.symbol for asset in assets)
        orders = await client.orders.history(symbols=symbols, limit=10, page_size=10, max_pages=2)
        stages["history"] = {
            "ok": True,
            "count": len(orders),
            "sample_statuses": sorted({order.status for order in orders}),
            "raw_empty": all(not order.raw for order in orders),
            "bounded_sample_only": True,
        }
        end = datetime.now(UTC).replace(second=0, microsecond=0) - timedelta(minutes=1)
        candle_stages: dict[str, object] = {}
        for symbol in ("BTCUSDX", "ETHUSDX"):
            try:
                candles = await client.market.get_candles(
                    symbol, "M1", start=end - timedelta(minutes=5), end=end, limit=2
                )
                candle_stages[symbol] = {"count": len(candles), "gap_detected": False}
            except CandleGapError as error:
                candle_stages[symbol] = {
                    "count": len(error.candles),
                    "gap_detected": True,
                    "gap_count": len(error.gaps),
                }
        stages["candles"] = candle_stages
        generation = client.readiness.generation
        transport = client._context.websocket
        assert transport is not None
        # This SDK never placed an order. This is a query-channel close, not a
        # claim that a bounded history sample proves no other account orders.
        started = time.monotonic()
        await transport.close()
        async with asyncio.timeout(30):
            while not (  # noqa: ASYNC110 - bounded manual observer; no public readiness event.
                client.readiness.generation > generation
                and client.is_connected
                and client.readiness.handshake_ready
            ):
                await asyncio.sleep(0.05)
        stages["reconnect"] = {
            "ok": True,
            "elapsed_ms": round((time.monotonic() - started) * 1000),
            "generation_advanced": True,
            "orders_ready": client.readiness.orders_ready,
        }
        observation: dict[str, object] = {}
        stages["observation"] = observation
        await observe(
            client, observe_seconds, sample_seconds, report=observation, checkpoint=checkpoint
        )
        report["continuous_60_minutes"] = observation["continuous_60_minutes"]
    except asyncio.CancelledError:
        report["interrupted"] = True
        raise
    except (EbinexError, TimeoutError) as error:
        stages["failure"] = {"category": type(error).__name__}
    finally:
        try:
            await client.disconnect()
        finally:
            if checkpoint is not None:
                checkpoint()
    restarted = EbinexClient(config=config)
    try:
        started = time.monotonic()
        await restarted.connect()
        account = restarted._context.account
        stages["protected_restart"] = {
            "ok": restarted.is_connected,
            "elapsed_ms": round((time.monotonic() - started) * 1000),
            "same_test_account": account is not None and account.id == account_id,
            "credentials_supplied": False,
            "orders_ready": restarted.readiness.orders_ready,
        }
    except (EbinexError, TimeoutError) as error:
        stages["protected_restart"] = {"ok": False, "category": type(error).__name__}
    finally:
        await restarted.disconnect()
    if checkpoint is not None:
        checkpoint()
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live-read-only", action="store_true")
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--observe-seconds", type=float, default=6)
    parser.add_argument("--sample-seconds", type=float, default=5)
    options = parser.parse_args()
    if not options.live_read_only:
        parser.error("native probe requires --live-read-only; no credentials were read")
    if not math.isfinite(options.observe_seconds) or not 0 < options.observe_seconds <= 86400:
        parser.error("observation duration must be finite and in (0, 86400] seconds")
    if not math.isfinite(options.sample_seconds) or not 0 < options.sample_seconds <= 60:
        parser.error("sample interval must be finite and in (0, 60] seconds")
    report: dict[str, object] = {}

    def checkpoint() -> None:
        options.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    try:
        # Refuse getpass's echoed fallback when no hidden input channel exists.
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            credentials = Credentials(
                email=getpass.getpass("Email (hidden): "),
                password=SecretStr(getpass.getpass("Password (hidden): ")),
            )
        try:
            with tempfile.TemporaryDirectory(prefix="ebinex-native-query-") as directory:
                asyncio.run(
                    probe(
                        credentials,
                        Path(directory),
                        observe_seconds=options.observe_seconds,
                        sample_seconds=options.sample_seconds,
                        report=report,
                        checkpoint=checkpoint,
                    )
                )
            if report:
                report["temporary_storage_removed_after_run"] = True
        finally:
            if report:
                checkpoint()
    except KeyboardInterrupt:
        print("Native query observation interrupted; partial sanitized report preserved.")
        return
    except Exception as error:
        print(f"Native query probe stopped: {type(error).__name__}. Orders sent: 0.")
        raise SystemExit(1) from None
    print("Sanitized TEST query report written. Orders sent: 0.")


if __name__ == "__main__":
    main()
