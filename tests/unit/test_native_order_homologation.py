"""Manual public API harness safeguards; these tests do not contact the broker."""

import subprocess
import sys
from pathlib import Path

import pytest


def arguments(tmp_path: Path) -> list[str]:
    return [
        "--live-demo-orders",
        "--environment",
        "TEST",
        "--symbols",
        "BTCUSDX",
        "ETHUSDX",
        "--investment",
        "1",
        "--max-orders",
        "2",
        "--data-directory",
        str(tmp_path / "data"),
        "--key-file",
        str(tmp_path / "key"),
        "--report",
        str(tmp_path / "report.json"),
    ]


@pytest.mark.parametrize(
    "option,value", [("--environment", "REAL"), ("--investment", "2"), ("--max-orders", "3")]
)
def test_scope_expansion_is_rejected_before_credentials(
    tmp_path: Path, option: str, value: str
) -> None:
    args = arguments(tmp_path)
    args[args.index(option) + 1] = value
    result = subprocess.run(
        [sys.executable, "tools/native_order_homologation.py", *args],
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    assert result.returncode == 2
    assert "Email" not in result.stderr
    assert not (tmp_path / "report.json").exists()


def test_missing_opt_in_never_reads_credentials_or_writes_report(tmp_path: Path) -> None:
    args = arguments(tmp_path)[1:]
    result = subprocess.run(
        [sys.executable, "tools/native_order_homologation.py", *args],
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    assert result.returncode == 2
    assert "Email" not in result.stderr
    assert not (tmp_path / "report.json").exists()


def test_preview_uses_public_api_contract_without_network_or_storage(tmp_path: Path) -> None:
    import json

    result = subprocess.run(
        [sys.executable, "tools/native_order_homologation.py", *arguments(tmp_path), "--preview"],
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    report = json.loads((tmp_path / "report.json").read_text(encoding="utf-8"))
    assert report["preview_only"] is True
    assert report["public_api_used"] is False
    assert report["orders_confirmed"] == 0
    assert not (tmp_path / "data").exists()


def test_report_cannot_overwrite_key(tmp_path: Path) -> None:
    key = tmp_path / "key"
    key.write_bytes(b"synthetic-private-key")
    args = arguments(tmp_path)
    args[args.index("--report") + 1] = str(key)
    result = subprocess.run(
        [sys.executable, "tools/native_order_homologation.py", *args, "--preview"],
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    assert result.returncode == 2
    assert key.read_bytes() == b"synthetic-private-key"


@pytest.mark.asyncio
@pytest.mark.parametrize("complete,open_count", [(False, 0), (True, 1)])
async def test_clean_reconnect_refuses_partial_history_or_open_orders(
    complete: bool,
    open_count: int,
) -> None:
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from tools.native_order_homologation import _clean_reconnect

    client = SimpleNamespace(
        market=SimpleNamespace(
            list_assets=AsyncMock(
                return_value=[
                    SimpleNamespace(
                        symbol="BTCUSDX",
                        modes={"OPTION": SimpleNamespace(timeframes=("M1",))},
                    )
                ]
            )
        ),
        orders=SimpleNamespace(
            _search=AsyncMock(
                return_value=SimpleNamespace(
                    complete=complete,
                    orders=(object(),) * open_count,
                )
            )
        ),
    )
    # There is deliberately no context/socket: these cases must return before touching it.
    report = await _clean_reconnect(client)
    assert report["ok"] is False
    assert report["reconnect_attempted"] is False
    client.market.list_assets.assert_awaited_once_with(mode=None)
    assert client.orders._search.call_args.kwargs["statuses"] == ("PENDING", "OPEN")


def test_classified_unknown_is_not_replayed_but_allows_independent_signals() -> None:
    """The harness may continue after classification without reusing an identity."""
    source = Path("tools/native_order_homologation.py").read_text(encoding="utf-8")
    assert 'entry.state in {"INTENDED", "DISPATCHING"}' in source
    assert "automatic_retry" in source
