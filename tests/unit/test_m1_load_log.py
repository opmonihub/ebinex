"""Durable, sanitized output for the manual load probe; entirely offline."""

import asyncio
import json
from pathlib import Path

import pytest

from ebinex_sdk.exceptions import StorageError
from tools._m1_load_log import LoadOutput, OutputError, safe_failure


def output(tmp_path: Path) -> LoadOutput:
    return LoadOutput(
        tmp_path / "report.json", tmp_path / "events.jsonl", tmp_path / "data", tmp_path / "key"
    )


def test_storage_details_are_allowlisted_without_messages_or_private_paths() -> None:
    error = StorageError("synthetic-private-password")
    error.reason = "io"
    error.native_code = 13
    error.native_code_domain = "errno"
    result = safe_failure(error, tmp_path := Path(__file__).resolve().parents[2])
    assert result["storage_reason"] == "io"
    assert result["storage_native_code"] == 13
    assert "synthetic" not in json.dumps(result)
    error.reason = "synthetic-private-reason"
    error.native_code_domain = "synthetic-private-domain"
    error.native_code = -1
    result = safe_failure(error, tmp_path)
    assert result["storage_reason"] == "unclassified"
    assert "storage_native_code" not in result
    assert "synthetic" not in json.dumps(result)


@pytest.mark.asyncio
async def test_serialized_events_and_atomic_checkpoint_survive_reopening(tmp_path: Path) -> None:
    writer = output(tmp_path)
    report = {"run": "synthetic-run", "confirmed": 0}
    await writer.open()
    await asyncio.gather(*(writer.emit({"position": n}, report) for n in range(50)))
    await writer.close()
    events = [json.loads(line) for line in (tmp_path / "events.jsonl").read_text().splitlines()]
    assert sorted(event["position"] for event in events) == list(range(50))
    assert json.loads((tmp_path / "report.json").read_text()) == report
    with pytest.raises(OutputError):
        await output(tmp_path).open()


@pytest.mark.asyncio
@pytest.mark.parametrize("destination", ["key", "data/report.json", "events.jsonl"])
async def test_output_collisions_never_overwrite_private_files(
    tmp_path: Path, destination: str
) -> None:
    key = tmp_path / "key"
    key.write_bytes(b"synthetic-private-key")
    writer = LoadOutput(tmp_path / destination, tmp_path / "events.jsonl", tmp_path / "data", key)
    with pytest.raises(OutputError):
        await writer.open()
    assert key.read_bytes() == b"synthetic-private-key"


@pytest.mark.asyncio
async def test_disk_failure_latches_and_preserves_last_valid_checkpoint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    writer = output(tmp_path)
    await writer.open()
    await writer.emit({"phase": "before"}, {"confirmed": 0})

    def fail(*args: object) -> None:
        raise OSError("synthetic-secret-path")

    monkeypatch.setattr(writer, "_checkpoint", fail)
    with pytest.raises(OutputError) as caught:
        await writer.emit({"phase": "failure"}, {"confirmed": 1})
    assert writer.failed
    assert "synthetic-secret" not in str(caught.value)
    assert json.loads((tmp_path / "report.json").read_text()) == {"confirmed": 0}
    assert len((tmp_path / "events.jsonl").read_text().splitlines()) == 2
    await writer.close()


def test_exception_diagnostics_never_include_messages_locals_or_absolute_paths() -> None:
    secret = "synthetic-token-and-password"
    try:
        raise RuntimeError(secret)
    except RuntimeError as error:
        diagnostic = safe_failure(error, Path(__file__).resolve().parents[2])
    encoded = json.dumps(diagnostic)
    assert diagnostic["category"] == "unexpected_error"
    assert diagnostic["frames"]
    assert secret not in encoded
    assert str(Path(__file__).anchor) not in encoded
    assert "test_exception_diagnostics" in encoded
