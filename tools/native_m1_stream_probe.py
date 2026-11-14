"""Manual read-only graph contract probe; public market fields only, zero orders."""

import argparse
import asyncio
import getpass
import json
import time
import warnings
from collections.abc import AsyncGenerator
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import cast
from uuid import uuid4

from pydantic import SecretStr

from ebinex_sdk import Candle, Credentials, EbinexClient
from ebinex_sdk._realtime import RealtimeSupervisor, ReceivedEvent
from ebinex_sdk.exceptions import EbinexError
from ebinex_sdk.protocols.stomp import StompFrame


def project_graph_body(body: str) -> dict[str, object]:
    try:
        document = json.loads(body, parse_float=Decimal)
    except (ValueError, RecursionError):
        return {"shape": "invalid_json"}
    if not isinstance(document, dict) or not isinstance(document.get("data"), dict):
        return {"shape": "unsupported_envelope"}
    data = document["data"]
    if data.get("event") != "trade":
        return {"shape": "other_event"}
    payload = data.get("payload")
    if not isinstance(payload, dict):
        return {"event": "trade", "shape": "unsupported_payload"}
    projected: dict[str, object] = {}
    for key in ("t", "o", "h", "l", "c", "v"):
        value = payload.get(key)
        if isinstance(value, bool) or not isinstance(value, int | str | Decimal):
            return {"event": "trade", "shape": "unsupported_market_values"}
        try:
            numeric = Decimal(value)
        except (InvalidOperation, ValueError):
            return {"event": "trade", "shape": "unsupported_market_values"}
        if not numeric.is_finite() or numeric < 0:
            return {"event": "trade", "shape": "unsupported_market_values"}
        projected[key] = str(numeric)
    return {"event": "trade", "ohlcv": projected}


async def _drain(supervisor: RealtimeSupervisor) -> None:
    while True:
        await supervisor.receive_event()


async def _unsubscribe(supervisor: RealtimeSupervisor, destination: str) -> bool:
    identities = [i for i, dest in supervisor._subscriptions.items() if dest == destination]
    confirmed = True
    for identity in identities:
        receipt = "probe-" + uuid4().hex
        waiter = asyncio.get_running_loop().create_future()
        supervisor._receipts[receipt] = waiter
        try:
            await supervisor._send_frame(
                StompFrame("UNSUBSCRIBE", {"id": identity, "receipt": receipt})
            )
            async with asyncio.timeout(5):
                await waiter
        except (EbinexError, TimeoutError):
            confirmed = False
        finally:
            supervisor._receipts.pop(receipt, None)
            supervisor._subscriptions.pop(identity, None)
    return confirmed


async def _sample_public_stream(
    client: EbinexClient,
    symbol: str,
    *,
    observation_seconds: float = 8,
) -> dict[str, object]:
    events = cast(AsyncGenerator[Candle, None], client.market.stream_candles(symbol, "M1"))
    total = 0
    samples: list[dict[str, object]] = []
    failure: dict[str, object] | None = None
    cleanup_failure: dict[str, object] | None = None
    window = asyncio.timeout(observation_seconds)
    started = time.monotonic()
    window_completed = False
    try:
        async with window:
            async for candle in events:
                total += 1
                if len(samples) < 3:
                    samples.append(
                        {
                            "timestamp": candle.timestamp.isoformat(),
                            "open": str(candle.open),
                            "high": str(candle.high),
                            "low": str(candle.low),
                            "close": str(candle.close),
                            "volume": str(candle.volume),
                        }
                    )
        failure = {"category": "StreamEnded"}
    except TimeoutError as error:
        if window.expired():
            window_completed = True
        else:
            failure = {"category": type(error).__name__}
    except Exception as error:
        failure = {"category": type(error).__name__}
    finally:
        try:
            await events.aclose()
        except Exception as error:
            cleanup_failure = {"category": type(error).__name__}
    owner = asyncio.current_task()
    if owner is not None and owner.cancelling():
        raise asyncio.CancelledError
    supervisor = client._context.realtime
    listeners_released = not supervisor._market_listeners
    subscriptions_released = not supervisor._market_subscriptions
    receipts_cleared = not supervisor._receipts
    if failure is None and total == 0:
        failure = {"category": "NoCandlesObserved"}
    if failure is None and not all((listeners_released, subscriptions_released, receipts_cleared)):
        failure = {"category": "CleanupIncomplete"}
    if failure is None and supervisor.event_gap:
        failure = {"category": "EventGap"}
    result: dict[str, object] = {
        "ok": window_completed and failure is None and cleanup_failure is None,
        "used_public_api": True,
        "window_completed": window_completed,
        "observed_seconds_including_cleanup": time.monotonic() - started,
        "observed_candles": total,
        "samples": samples,
        "projected_market_fields_only": True,
        "listeners_released": listeners_released,
        "subscriptions_released": subscriptions_released,
        "pending_receipts_cleared": receipts_cleared,
        "global_event_gap": supervisor.event_gap,
    }
    if failure is not None:
        result["failure"] = failure
    if cleanup_failure is not None:
        result["cleanup_failure"] = cleanup_failure
    return result


async def probe(credentials: Credentials, *, public_api: bool = False) -> dict[str, object]:
    stages: dict[str, object] = {}
    report: dict[str, object] = {
        "kind": "native-read-only-m1-graph-contract",
        "at": datetime.now(UTC).isoformat(),
        "environment": "TEST",
        "order_count": 0,
        "stages": stages,
        "documentary_only": True,
        "public_api_validated": False,
    }
    client = EbinexClient(credentials)
    drain: asyncio.Task[None] | None = None
    try:
        await client.connect()
        report["test_account_confirmed"] = client.readiness.test_account_confirmed
        report["orders_ready"] = client.readiness.orders_ready
        supervisor = client._context.realtime
        drain = asyncio.create_task(_drain(supervisor))
        for symbol in ("BTCUSDX", "ETHUSDX"):
            if public_api:
                stages[symbol] = await _sample_public_stream(client, symbol)
                continue
            destination = f"/topic/graph:{symbol}:M1"
            await supervisor._subscribe(destination, client.readiness.generation)
            samples: list[dict[str, object]] = []
            total = 0
            events = cast(AsyncGenerator[ReceivedEvent, None], supervisor.listen(destination))
            try:
                async with asyncio.timeout(8):
                    async for event in events:
                        total += 1
                        if len(samples) < 3:
                            samples.append(project_graph_body(event.body))
            except TimeoutError:
                pass
            finally:
                await events.aclose()
                unsubscribe_receipt = await _unsubscribe(supervisor, destination)
            stages[symbol] = {
                "destination": destination,
                "subscribe_receipt": True,
                "observed_messages": total,
                "sample_limit": 3,
                "samples": samples,
                "unsubscribe_receipt": unsubscribe_receipt,
                "event_gap": supervisor.event_gap,
            }
    except Exception as error:
        report["failure"] = {"category": type(error).__name__}
    finally:
        try:
            if drain is not None:
                drain.cancel()
                try:
                    await drain
                except asyncio.CancelledError:
                    owner = asyncio.current_task()
                    if owner is not None and owner.cancelling():
                        raise
                except Exception as error:
                    report["failure"] = {"category": type(error).__name__}
        finally:
            try:
                await client.disconnect()
            except Exception as error:
                report["cleanup_failure"] = {"category": type(error).__name__}
    if public_api:
        report["public_api_validated"] = bool(
            report.get("test_account_confirmed")
            and not report.get("failure")
            and not report.get("cleanup_failure")
            and len(stages) == 2
            and all(isinstance(stage, dict) and stage.get("ok") for stage in stages.values())
        )
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live-read-only", action="store_true")
    parser.add_argument("--public-api", action="store_true")
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    if not args.live_read_only:
        parser.error("graph probe requires --live-read-only; no credentials read")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            credentials = Credentials(
                email=getpass.getpass("Email (hidden): "),
                password=SecretStr(getpass.getpass("Password (hidden): ")),
            )
        report = asyncio.run(probe(credentials, public_api=args.public_api))
    except KeyboardInterrupt:
        report = {"interrupted": True, "public_api_validated": False, "order_count": 0}
    except Exception as error:
        report = {
            "failure": {"category": type(error).__name__},
            "public_api_validated": False,
            "order_count": 0,
        }
    args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print("Sanitized graph report written. Orders sent: 0.")
    if (
        report.get("failure")
        or report.get("cleanup_failure")
        or report.get("interrupted")
        or (args.public_api and not report.get("public_api_validated"))
    ):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
