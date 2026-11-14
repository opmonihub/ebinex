"""Synthetic responses verify the read-only probe without broker access."""

import asyncio
import getpass
import json
import subprocess
import sys
from copy import deepcopy
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
from test_market_inventory import asset
from test_native_queries import accounts_response, login_response

from ebinex_sdk import ClientConfig, Credentials, TransportError
from ebinex_sdk.transports.http import HttpxTransport
from tools import native_operation_surface_probe as probe


def inventory() -> list[dict[str, Any]]:
    opened = asset("BTCUSDX")
    opened["configModes"]["OPTION"]["candleTimeFrames"] = ["M1", "M5", "M15"]
    opened["configModes"]["RETRACTION_DURATION"] = {
        "status": "INACTIVE",
        "candleTimeFrames": ["M1"],
    }
    opened["configModes"]["RETRACTION_ENDTIME"] = {"status": "INACTIVE", "candleTimeFrames": []}
    opened["private"] = {"token": "synthetic-private-inventory"}
    closed = deepcopy(opened)
    closed.update(symbol="CLOSEDUSDT", marketStatus="CLOSED")
    return [opened, closed, asset("INACTIVEUSDT", active=False)]


class SurfaceHttp(httpx.AsyncBaseTransport):
    def __init__(self, *, malformed: bool = False, fail: bool = False) -> None:
        self.paths: list[tuple[str, str]] = []
        self.closed = False
        self.malformed = malformed
        self.fail = fail

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        self.paths.append((request.method, path))
        if path == "/auth/login":
            return httpx.Response(200, json=login_response())
        assert request.method == "GET"
        assert request.headers["Authorization"] == "Bearer synthetic-access-token"
        if path == "/users/listAccounts":
            return httpx.Response(200, json=accounts_response())
        if path == "/parameters":
            assert request.headers["accountId"] == "synthetic-test-account"
            return httpx.Response(200, json=[{"key": "synthetic-secret-key", "value": "private"}])
        if path == "/report/operationFilters":
            assert request.headers["accountId"] == "synthetic-test-account"
            return httpx.Response(200, json={"synthetic-secret-field": ["synthetic-private-value"]})
        assert path == "/orders/availableSymbols"
        assert request.headers["accountId"] == "synthetic-test-account"
        if self.fail:
            raise asyncio.CancelledError
        data = inventory()
        if self.malformed:
            data[0]["configModes"]["OPTION"]["status"] = "synthetic-private-status"
        return httpx.Response(200, json=data)

    async def aclose(self) -> None:
        self.closed = True


async def test_surface_counts_separate_configured_active_and_closed_assets() -> None:
    backend = SurfaceHttp()
    report = await probe.probe(
        Credentials(email="demo@example.invalid", password="synthetic-password"),
        http=HttpxTransport(ClientConfig(), transport=backend),
    )
    assert report["evidence_kind"] == "synthetic"
    assert datetime.fromisoformat(report["at"]).utcoffset() is not None
    assert report["environment"] == "TEST"
    assert report["orders_sent"] == 0
    assert report["orders_ready"] is False
    assert report["accounts"] == {"count": 2, "environments": {"REAL": 1, "TEST": 1}}
    assert report["inventory"]["asset_count"] == 3
    assert report["inventory"]["market_statuses"] == {"OPEN": 2, "CLOSED": 1}
    option = report["inventory"]["modes"]["OPTION"]
    assert option["statuses"] == {"ACTIVE": 2, "INACTIVE": 1}
    assert option["open_active_asset_count"] == 1
    assert option["timeframes"] == {
        "M1": {"configured_asset_count": 3, "open_active_asset_count": 1},
        "M5": {"configured_asset_count": 3, "open_active_asset_count": 1},
        "M15": {"configured_asset_count": 2, "open_active_asset_count": 1},
    }
    retraction = report["inventory"]["modes"]["RETRACTION_DURATION"]
    assert retraction["statuses"] == {"INACTIVE": 2}
    assert retraction["timeframes"]["M1"]["open_active_asset_count"] == 0
    assert backend.paths == [
        ("POST", "/auth/login"),
        ("GET", "/users/listAccounts"),
        ("GET", "/users/listAccounts"),
        ("GET", "/orders/availableSymbols"),
    ]
    assert report["sources"] == [
        {"method": "GET", "path": "/users/listAccounts", "scope": "account-environments"},
        {"method": "GET", "path": "/orders/availableSymbols", "scope": "TEST-inventory"},
    ]
    encoded = json.dumps(report)
    for private in (
        "synthetic-",
        "discard",
        "demo@example.invalid",
        "defaultCoinBalance",
        "BTCUSDX",
        "accountId",
        "payout",
        "balance",
        "token",
    ):
        assert private not in encoded
    assert backend.closed


async def test_optional_platform_shapes_retain_types_without_interpreting_unknown_fields() -> None:
    backend = SurfaceHttp()
    report = await probe.probe(
        Credentials(email="demo@example.invalid", password="synthetic-password"),
        http=HttpxTransport(ClientConfig(), transport=backend),
        include_platform_shapes=True,
    )
    observations = report["platform_shapes"]
    assert observations[0]["path"] == "/parameters"
    assert observations[1]["path"] == "/report/operationFilters"
    assert all(item["evidence_kind"] == "synthetic" for item in observations)
    assert all(item["resolution"] == "unresolved" for item in observations)
    assert observations[0]["shape"] == {
        "type": "array",
        "count": 1,
        "truncated": False,
        "item_shapes": [
            {
                "type": "object",
                "field_count": 2,
                "truncated": False,
                "field_value_shapes": [{"type": "string"}],
            }
        ],
    }
    assert observations[1]["shape"] == {
        "type": "object",
        "field_count": 1,
        "truncated": False,
        "field_value_shapes": [
            {
                "type": "array",
                "count": 1,
                "truncated": False,
                "item_shapes": [{"type": "string"}],
            }
        ],
    }
    assert backend.paths[-2:] == [("GET", "/parameters"), ("GET", "/report/operationFilters")]
    assert "synthetic-secret" not in json.dumps(report)
    assert "synthetic-private" not in json.dumps(report)
    assert backend.closed


def test_shape_projection_is_bounded_and_keeps_only_types_and_counts() -> None:
    assert probe.sanitize_shape(["private"] * 150) == {
        "type": "array",
        "count": 150,
        "truncated": True,
        "item_shapes": [{"type": "string"}],
    }
    nested: Any = "synthetic-private-deep-value"
    for _ in range(50):
        nested = {"synthetic-private-key": nested}
    encoded = json.dumps(probe.sanitize_shape(nested))
    assert '"truncated": true' in encoded
    assert "private" not in encoded


@pytest.mark.parametrize("cancel", [False, True])
async def test_failure_or_cancellation_closes_transport_without_partial_success(
    cancel: bool,
) -> None:
    backend = SurfaceHttp(malformed=not cancel, fail=cancel)
    with pytest.raises(asyncio.CancelledError if cancel else TransportError):
        await probe.probe(
            Credentials(email="demo@example.invalid", password="synthetic-password"),
            http=HttpxTransport(ClientConfig(), transport=backend),
        )
    assert backend.closed


def test_cli_without_opt_in_does_not_prompt_or_write_report(tmp_path: Path) -> None:
    output = tmp_path / "surface.json"
    result = subprocess.run(
        [sys.executable, "tools/native_operation_surface_probe.py", "--report", str(output)],
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    assert result.returncode == 2
    assert "requires --live-read-only" in result.stderr
    assert "Email" not in result.stderr
    assert not output.exists()


@pytest.mark.parametrize("unsafe_prompt", [False, True])
def test_cli_failure_never_exposes_credentials_or_writes_partial_evidence(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    unsafe_prompt: bool,
) -> None:
    output = tmp_path / "failed.json"
    invoked = False

    def prompt(_: str) -> str:
        if unsafe_prompt:
            raise getpass.GetPassWarning("synthetic-private-warning")
        return "synthetic-private-credential"

    async def failing_probe(*args: Any, **kwargs: Any) -> dict:
        nonlocal invoked
        invoked = True
        raise TransportError("synthetic-private-error")

    monkeypatch.setattr(sys, "argv", ["probe", "--live-read-only", "--report", str(output)])
    monkeypatch.setattr(probe.getpass, "getpass", prompt)
    monkeypatch.setattr(probe, "probe", failing_probe)
    with pytest.raises(SystemExit, match="1"):
        probe.main()
    assert invoked is not unsafe_prompt
    captured = capsys.readouterr()
    assert "synthetic-private" not in captured.out + captured.err
    assert not output.exists()
