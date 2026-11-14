"""The manual native probe must not authenticate without explicit opt-in."""

import os
import subprocess
import sys
from contextlib import AbstractContextManager
from pathlib import Path
from typing import Any

import pytest

from tools import native_query_probe


def test_manual_probe_without_opt_in_never_reads_credentials_or_writes_report(
    tmp_path: Path,
) -> None:
    report = tmp_path / "report.json"
    env = {**os.environ, "EBINEX_PASSWORD": "synthetic-cli-private"}
    result = subprocess.run(
        [sys.executable, "tools/native_query_probe.py", "--report", str(report)],
        capture_output=True,
        text=True,
        env=env,
        timeout=10,
        check=False,
    )
    assert result.returncode == 2
    assert "requires --live-read-only" in result.stderr
    assert "synthetic-cli-private" not in result.stdout + result.stderr
    assert not report.exists()


@pytest.mark.parametrize("duration", ["0", "-1", "nan", "inf", "86401"])
def test_invalid_observation_duration_never_reads_credentials(
    tmp_path: Path, duration: str
) -> None:
    report = tmp_path / "invalid.json"
    result = subprocess.run(
        [
            sys.executable,
            "tools/native_query_probe.py",
            "--live-read-only",
            "--report",
            str(report),
            "--observe-seconds",
            duration,
        ],
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    assert result.returncode == 2
    assert "duration" in result.stderr.lower()
    assert "Email" not in result.stderr
    assert not report.exists()


def test_failed_temporary_directory_cleanup_never_claims_success(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import json

    report_path = tmp_path / "cleanup.json"

    class FailingCleanup(AbstractContextManager[str]):
        def __enter__(self) -> str:
            return str(tmp_path)

        def __exit__(self, *args: Any) -> None:
            raise OSError("synthetic-private-cleanup")

    async def sampled_probe(*args: Any, **kwargs: Any) -> dict[str, object]:
        report = kwargs["report"]
        assert isinstance(report, dict)
        report.update(kind="synthetic-probe", temporary_storage_removed_after_run=False)
        return report

    monkeypatch.setattr(sys, "argv", ["probe", "--live-read-only", "--report", str(report_path)])
    monkeypatch.setattr(native_query_probe.getpass, "getpass", lambda _: "synthetic-credential")
    monkeypatch.setattr(
        native_query_probe.tempfile, "TemporaryDirectory", lambda **_: FailingCleanup()
    )
    monkeypatch.setattr(native_query_probe, "probe", sampled_probe)
    with pytest.raises(SystemExit, match="1"):
        native_query_probe.main()
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["temporary_storage_removed_after_run"] is False
    assert "synthetic-credential" not in report_path.read_text(encoding="utf-8")
