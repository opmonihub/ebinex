"""Sanitization for the manual market-only native probe; synthetic data."""

import asyncio
import importlib
import json
import subprocess
import sys
from collections.abc import AsyncGenerator
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest
from pydantic import SecretStr

from ebinex_sdk import Candle, Credentials, EbinexClient
from tools import native_m1_stream_probe as stream_probe


@pytest.mark.parametrize("public", [False, True])
def test_stream_probe_requires_opt_in_before_credentials(tmp_path: Path, public: bool) -> None:
    report = tmp_path / "report.json"
    result = subprocess.run(
        [
            sys.executable,
            "tools/native_m1_stream_probe.py",
            "--report",
            str(report),
            *(["--public-api"] if public else []),
        ],
        capture_output=True,
        text=True,
        check=False,
        timeout=10,
    )
    assert result.returncode == 2
    assert "requires --live-read-only" in result.stderr
    assert not report.exists()


def test_market_projection_omits_all_private_extensions() -> None:
    project = importlib.import_module("tools.native_m1_stream_probe").project_graph_body
    result = project(
        json.dumps(
            {
                "private": "synthetic-secret",
                "data": {
                    "event": "trade",
                    "email": "synthetic-private@example.invalid",
                    "payload": {
                        "t": 1794618660000,
                        "o": "3130.6",
                        "h": "3130.81",
                        "l": "3130.19",
                        "c": "3130.81",
                        "v": "186.2",
                        "token": "synthetic-secret",
                    },
                },
            }
        )
    )
    assert result["event"] == "trade"
    assert result["ohlcv"]["o"] == "3130.6"
    assert "synthetic" not in json.dumps(result)


def test_malformed_projection_never_echoes_values() -> None:
    project = importlib.import_module("tools.native_m1_stream_probe").project_graph_body
    for body in ('{"secret":"synthetic-secret"}', "synthetic-secret", '{"data":[]}'):
        assert "synthetic" not in json.dumps(project(body))


def synthetic_candle() -> Candle:
    return Candle(
        symbol="BTCUSDX",
        timeframe="M1",
        timestamp=datetime(2026, 11, 14, tzinfo=UTC),
        open=Decimal("10"),
        high=Decimal("11"),
        low=Decimal("9"),
        close=Decimal("10"),
        volume=Decimal("0"),
    )


def public_client(events: AsyncGenerator[Candle, None]) -> EbinexClient:
    supervisor = SimpleNamespace(
        _market_listeners={},
        _market_subscriptions={},
        _receipts={},
        event_gap=False,
    )
    return cast(
        EbinexClient,
        SimpleNamespace(
            market=SimpleNamespace(stream_candles=lambda symbol, timeframe: events),
            _context=SimpleNamespace(realtime=supervisor),
        ),
    )


async def test_api_timeout_is_reported_as_failure_with_partial_market_samples() -> None:
    async def events() -> AsyncGenerator[Candle, None]:
        yield synthetic_candle()
        raise TimeoutError("synthetic-private-source-timeout")

    result = await stream_probe._sample_public_stream(public_client(events()), "BTCUSDX")
    assert result["ok"] is False
    assert result["failure"] == {"category": "TimeoutError"}
    assert result["observed_candles"] == 1
    assert len(result["samples"]) == 1
    assert "synthetic-private" not in json.dumps(result)


async def test_unexpected_stream_end_cannot_claim_complete_observation() -> None:
    async def events() -> AsyncGenerator[Candle, None]:
        yield synthetic_candle()

    result = await stream_probe._sample_public_stream(public_client(events()), "BTCUSDX")
    assert result["ok"] is False
    assert result["failure"] == {"category": "StreamEnded"}


async def test_unexpected_drainer_error_never_skips_client_disconnect(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    disconnected = False

    class Client:
        readiness = SimpleNamespace(test_account_confirmed=True, orders_ready=False)
        _context = SimpleNamespace(realtime=SimpleNamespace())

        def __init__(self, *args: Any) -> None:
            pass

        async def connect(self) -> None:
            pass

        async def disconnect(self) -> None:
            nonlocal disconnected
            disconnected = True

    async def failed_drain(*args: object) -> None:
        raise RuntimeError("synthetic-private-drain")

    async def sample(*args: object) -> dict[str, object]:
        await asyncio.sleep(0)
        return {"ok": True}

    monkeypatch.setattr(stream_probe, "EbinexClient", Client)
    monkeypatch.setattr(stream_probe, "_drain", failed_drain)
    monkeypatch.setattr(stream_probe, "_sample_public_stream", sample)
    result = await stream_probe.probe(
        Credentials(email="synthetic@example.invalid", password=SecretStr("synthetic-password")),
        public_api=True,
    )
    assert disconnected
    assert result["failure"] == {"category": "RuntimeError"}
    assert "synthetic-private" not in json.dumps(result)


async def test_public_sampler_cancellation_releases_real_sdk_subscription() -> None:
    from test_market_stream import setup, subscribed

    market, supervisor, transport = await setup()
    client = cast(EbinexClient, SimpleNamespace(market=market, _context=market._context))
    task = asyncio.create_task(stream_probe._sample_public_stream(client, "BTCUSDX"))
    try:
        await subscribed(transport)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert not supervisor._market_listeners
        assert not supervisor._market_subscriptions
        assert not supervisor._receipts
        assert any(frame.command == "UNSUBSCRIBE" for frame in transport.frames)
    finally:
        await supervisor.stop()


async def test_complete_public_sampler_uses_real_sdk_and_reports_cleanup() -> None:
    from test_market_stream import setup, subscribed, trade

    market, supervisor, transport = await setup()
    client = cast(EbinexClient, SimpleNamespace(market=market, _context=market._context))
    task = asyncio.create_task(
        stream_probe._sample_public_stream(
            client,
            "BTCUSDX",
            observation_seconds=0.1,
        )
    )
    try:
        await subscribed(transport)
        transport.message("/topic/graph:BTCUSDX:M1", trade())
        result = await task
        assert result["ok"] is True
        assert result["observed_candles"] == 1
        assert result["window_completed"] is True
        assert result["listeners_released"] is True
        assert result["subscriptions_released"] is True
        assert result["pending_receipts_cleared"] is True
        assert "failure" not in result
    finally:
        await supervisor.stop()


async def test_empty_public_window_cannot_validate_stream() -> None:
    async def events() -> AsyncGenerator[Candle, None]:
        await asyncio.Future[None]()
        yield synthetic_candle()

    result = await stream_probe._sample_public_stream(
        public_client(events()),
        "BTCUSDX",
        observation_seconds=0.001,
    )
    assert result["ok"] is False
    assert result["failure"] == {"category": "NoCandlesObserved"}


async def test_caller_cancellation_during_drainer_cleanup_is_not_success(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cleaning = asyncio.Event()
    disconnected = asyncio.Event()

    class Client:
        readiness = SimpleNamespace(test_account_confirmed=True, orders_ready=False)
        _context = SimpleNamespace(realtime=SimpleNamespace())

        def __init__(self, *args: Any) -> None:
            pass

        async def connect(self) -> None:
            pass

        async def disconnect(self) -> None:
            disconnected.set()

    async def delayed_cleanup(*args: object) -> None:
        try:
            await asyncio.Future[None]()
        finally:
            cleaning.set()
            await asyncio.Future[None]()

    async def sample(*args: object) -> dict[str, object]:
        await asyncio.sleep(0)
        return {"ok": True}

    monkeypatch.setattr(stream_probe, "EbinexClient", Client)
    monkeypatch.setattr(stream_probe, "_drain", delayed_cleanup)
    monkeypatch.setattr(stream_probe, "_sample_public_stream", sample)
    task = asyncio.create_task(
        stream_probe.probe(
            Credentials(email="synthetic@example.invalid", password=SecretStr("synthetic")),
            public_api=True,
        )
    )
    await asyncio.wait_for(cleaning.wait(), 1)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert disconnected.is_set()


def test_public_cli_failure_exits_nonzero_and_preserves_sanitized_report(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    report = tmp_path / "failed.json"

    async def failed_probe(*args: object, **kwargs: object) -> dict[str, object]:
        return {
            "public_api_validated": False,
            "order_count": 0,
            "stages": {"BTCUSDX": {"ok": False, "failure": {"category": "TimeoutError"}}},
        }

    prompts = iter(("synthetic@example.invalid", "synthetic-secret-password"))
    monkeypatch.setattr(stream_probe.getpass, "getpass", lambda _: next(prompts))
    monkeypatch.setattr(stream_probe, "probe", failed_probe)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "native_m1_stream_probe.py",
            "--live-read-only",
            "--public-api",
            "--report",
            str(report),
        ],
    )
    with pytest.raises(SystemExit) as stopped:
        stream_probe.main()
    assert stopped.value.code == 1
    result = json.loads(report.read_text(encoding="utf-8"))
    assert result["public_api_validated"] is False
    assert result["order_count"] == 0
    assert "synthetic-secret" not in report.read_text(encoding="utf-8")


async def test_cancellation_is_preserved_if_iterator_cleanup_replaces_its_error() -> None:
    entered = asyncio.Event()

    async def events() -> AsyncGenerator[Candle, None]:
        try:
            entered.set()
            await asyncio.Future[None]()
            yield synthetic_candle()
        finally:
            raise RuntimeError("synthetic-private-cleanup")

    task = asyncio.create_task(
        stream_probe._sample_public_stream(public_client(events()), "BTCUSDX")
    )
    await entered.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
