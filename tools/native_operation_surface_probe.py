"""Opt-in TEST surface probe; aggregate counts only, no orders or stored session."""

import argparse
import asyncio
import getpass
import json
import warnings
from collections import Counter
from datetime import UTC, datetime
from decimal import Decimal
from itertools import islice
from pathlib import Path

from pydantic import JsonValue, SecretStr

from ebinex_sdk import ClientConfig, Credentials, EbinexClient
from ebinex_sdk.exceptions import AuthenticationError, TransportError
from ebinex_sdk.models import AccountEnvironment
from ebinex_sdk.services._accounts import authentication_headers
from ebinex_sdk.transports.http import HttpTransport


def sanitize_shape(document: object, *, depth: int = 0) -> dict[str, JsonValue]:
    """Describe bounded JSON structure without retaining field names or values."""
    if isinstance(document, dict | list):
        mapping = isinstance(document, dict)
        result: dict[str, JsonValue] = {
            "type": "object" if mapping else "array",
            "field_count" if mapping else "count": len(document),
            "truncated": depth >= 4 or len(document) > 100,
        }
        if depth >= 4:
            return result
        values = islice(document.values() if isinstance(document, dict) else document, 100)
        shapes: list[JsonValue] = []
        for value in values:
            shape = sanitize_shape(value, depth=depth + 1)
            if shape not in shapes:
                shapes.append(shape)
        result["field_value_shapes" if mapping else "item_shapes"] = shapes
        return result
    if document is None:
        kind = "null"
    elif isinstance(document, bool):
        kind = "boolean"
    elif isinstance(document, str):
        kind = "string"
    elif isinstance(document, int):
        kind = "integer"
    elif isinstance(document, float | Decimal):
        kind = "number"
    else:
        kind = "unknown"
    return {"type": kind}


async def _platform_shapes(client: EbinexClient, evidence_kind: str) -> list[JsonValue]:
    context = client._context
    observations: list[JsonValue] = []
    async with context.account_lock:
        account = context.account
        if account is None or account.environment != AccountEnvironment.TEST:
            raise AuthenticationError("A confirmed TEST account is required for surface reads.")
        generation, session = context.generation, context.session
        for path in ("/parameters", "/report/operationFilters"):
            headers = {**authentication_headers(context), "accountId": account.id}
            document = await context.http.request("GET", path, headers=headers)
            if (
                context.generation != generation
                or context.session is not session
                or context.account != account
            ):
                raise TransportError("Surface response belongs to an obsolete TEST context.")
            observations.append(
                {
                    "method": "GET",
                    "path": path,
                    "scope": "TEST",
                    "evidence_kind": evidence_kind,
                    "resolution": "unresolved",
                    "shape": sanitize_shape(document),
                    "limitations": "Field names, values and meanings were not retained.",
                }
            )
    return observations


async def probe(
    credentials: Credentials,
    *,
    http: HttpTransport | None = None,
    include_platform_shapes: bool = False,
) -> dict[str, JsonValue]:
    """Project verified TEST reads in memory before returning anything persistable.

    Injected transports always produce synthetic evidence. The default client
    performs native HTTP reads; it never connects WebSocket or enables orders.
    Authentication and account parsers enforce confirmed TEST before inventory.
    """
    client = EbinexClient(config=ClientConfig(), http=http)
    try:
        await client.auth.login(credentials)
        accounts = await client.accounts.list()
        assets = await client.market.list_assets(mode=None)
        # Bound this manual snapshot to the requested reads, without timed refresh.
        await client.market._stop_refresh()
        modes: dict[str, JsonValue] = {}
        for name in sorted({name for asset in assets for name in asset.modes}):
            configurations = [(asset, asset.modes[name]) for asset in assets if name in asset.modes]
            timeframes: dict[str, JsonValue] = {}
            for frame in sorted({f for _, mode in configurations for f in mode.timeframes}):
                timeframes[frame] = {
                    "configured_asset_count": sum(
                        frame in mode.timeframes for _, mode in configurations
                    ),
                    "open_active_asset_count": sum(
                        frame in mode.timeframes
                        and mode.status == "ACTIVE"
                        and asset.market_status == "OPEN"
                        for asset, mode in configurations
                    ),
                }
            modes[name] = {
                "asset_count": len(configurations),
                "statuses": dict(Counter(mode.status for _, mode in configurations)),
                "open_active_asset_count": sum(
                    asset.market_status == "OPEN" and mode.status == "ACTIVE"
                    for asset, mode in configurations
                ),
                "timeframes": timeframes,
            }
        report: dict[str, JsonValue] = {
            "kind": "operation-surface-counts",
            "evidence_kind": "native-response" if http is None else "synthetic",
            "at": datetime.now(UTC).isoformat(),
            "environment": "TEST",
            "orders_sent": 0,
            "orders_ready": client.readiness.orders_ready,
            "accounts": {
                "count": len(accounts),
                "environments": dict(Counter(account.environment.value for account in accounts)),
            },
            "inventory": {
                "asset_count": len(assets),
                "market_statuses": dict(Counter(asset.market_status for asset in assets)),
                "modes": modes,
            },
            "sources": [
                {
                    "method": "GET",
                    "path": "/users/listAccounts",
                    "scope": "account-environments",
                },
                {
                    "method": "GET",
                    "path": "/orders/availableSymbols",
                    "scope": "TEST-inventory",
                },
            ],
            "limitations": [
                "Counts cover SDK trading accounts; auxiliary SPOT accounts are excluded.",
                "Configured timeframes and active assets do not establish execution support.",
                "This snapshot does not observe candle events, orders or historical settlement.",
            ],
        }
        if include_platform_shapes:
            report["platform_shapes"] = await _platform_shapes(
                client, "native-response" if http is None else "synthetic"
            )
        return report
    finally:
        await client.disconnect()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live-read-only", action="store_true")
    parser.add_argument("--include-platform-shapes", action="store_true")
    parser.add_argument("--report", type=Path, required=True)
    options = parser.parse_args()
    if not options.live_read_only:
        parser.error("native probe requires --live-read-only; no credentials were read")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            credentials = Credentials(
                email=getpass.getpass("Email (hidden): "),
                password=SecretStr(getpass.getpass("Password (hidden): ")),
            )
        report = asyncio.run(
            probe(credentials, include_platform_shapes=options.include_platform_shapes)
        )
        # Never persist partial response bodies or error details on failure.
        options.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    except KeyboardInterrupt:
        print("Surface probe interrupted. Orders sent: 0.")
        raise SystemExit(1) from None
    except Exception:
        print("Surface probe failed; no report written. Orders sent: 0.")
        raise SystemExit(1) from None
    print("Sanitized TEST surface report written. Orders sent: 0.")


if __name__ == "__main__":
    main()
