"""Bounded diagnostic projection and durable output for the manual M1 load probe."""

from __future__ import annotations

import asyncio
import json
import os
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any, TextIO

from ebinex_sdk.exceptions import (
    AuthenticationError,
    OrderDeadlineError,
    OrderError,
    OrderScheduleMismatchError,
    OrderScheduleUnverifiedError,
    OrderSubmissionUnknownError,
    StorageError,
    TransportError,
)
from ebinex_sdk.models.reconciliation import ReconciliationInconclusiveError
from ebinex_sdk.storage._store import _replace_durable

try:
    from tools.native_demo_order_probe import validate_report_path
except ModuleNotFoundError:
    from native_demo_order_probe import (  # type: ignore[no-redef,import-not-found]
        validate_report_path,
    )


class OutputError(Exception):
    """Sanitized failure; no filesystem exception or private path is retained."""


def safe_failure(error: BaseException, root: Path) -> dict[str, Any]:
    """Project only fixed categories and code locations, never exception text or locals."""
    categories = (
        (OutputError, "output_unavailable"),
        (StorageError, "storage_unavailable"),
        (AuthenticationError, "authentication_required"),
        (OrderScheduleMismatchError, "schedule_mismatch"),
        (OrderScheduleUnverifiedError, "schedule_unverified"),
        (ReconciliationInconclusiveError, "reconciliation_inconclusive"),
        (OrderSubmissionUnknownError, "submission_unknown"),
        (OrderDeadlineError, "deadline_expired"),
        (OrderError, "order_error"),
        (TransportError, "transport_error"),
        (TimeoutError, "timeout"),
        (asyncio.CancelledError, "cancelled"),
    )
    category = next(
        (name for kind, name in categories if isinstance(error, kind)), "unexpected_error"
    )
    frames: list[dict[str, object]] = []
    trace = error.__traceback__
    while trace is not None:
        code = trace.tb_frame.f_code
        try:
            relative = Path(code.co_filename).resolve().relative_to(root.resolve())
        except (OSError, ValueError):
            pass
        else:
            if relative.parts and relative.parts[0] in {"src", "tools", "tests"}:
                frames.append(
                    {"file": relative.as_posix(), "function": code.co_name, "line": trace.tb_lineno}
                )
        trace = trace.tb_next
    result: dict[str, Any] = {"category": category, "frames": frames[-8:]}
    if isinstance(error, StorageError):
        result["storage_reason"] = (
            error.reason
            if error.reason
            in {"io", "permission", "ownership", "size_limit", "integrity", "schema"}
            else "unclassified"
        )
        if (
            type(error.native_code) is int
            and 0 <= error.native_code <= 65535
            and error.native_code_domain in {"win32", "errno"}
        ):
            result.update(
                storage_native_code=error.native_code,
                storage_native_code_domain=error.native_code_domain,
            )
    return result


class LoadOutput:
    """One asynchronous owner, exclusive output creation, fsync and atomic checkpoints."""

    def __init__(self, report: Path, events: Path, data: Path, key: Path) -> None:
        self.report_path, self.events_path = report.absolute(), events.absolute()
        self._data, self._key = data.absolute(), key.absolute()
        self._events: TextIO | None = None
        self._lock = asyncio.Lock()
        self.failed = False

    def _validate(self) -> None:
        validate_report_path(self.report_path, self._data, self._key)
        validate_report_path(self.events_path, self._data, self._key)
        if self.report_path.resolve() == self.events_path.resolve():
            raise ValueError("Output collision")
        if self._events is not None and not os.path.samestat(
            os.fstat(self._events.fileno()), self.events_path.stat()
        ):
            raise ValueError("Output replaced")

    async def _io(self, operation: Callable[[], None]) -> None:
        async with self._lock:
            if self.failed:
                raise OutputError("Load output is unavailable")
            worker = asyncio.get_running_loop().run_in_executor(None, operation)
            cancelled = False
            failure = False
            while True:
                try:
                    await asyncio.shield(worker)
                    break
                except asyncio.CancelledError:
                    cancelled = True
                except Exception:
                    self.failed = failure = True
                    break
            if cancelled:
                raise asyncio.CancelledError
        if failure:
            raise OutputError("Load output operation failed")

    async def open(self) -> None:
        def create() -> None:
            self._validate()
            if self.report_path.exists() or self.events_path.exists():
                raise ValueError("Existing output cannot be overwritten")
            self.report_path.parent.mkdir(parents=True, exist_ok=True)
            self.events_path.parent.mkdir(parents=True, exist_ok=True)
            self._validate()
            # Reserve both paths exclusively before touching authentication or storage.
            with self.report_path.open("x", encoding="utf-8") as report:
                report.write("{}\n")
                report.flush()
                os.fsync(report.fileno())
            self._events = self.events_path.open("x", encoding="utf-8")

        await self._io(create)

    def _checkpoint(self, encoded: str) -> None:
        temporary: str | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=self.report_path.parent,
                prefix=".m1-load-",
                suffix=".tmp",
                delete=False,
            ) as handle:
                temporary = handle.name
                handle.write(encoded + "\n")
                handle.flush()
                os.fsync(handle.fileno())
            _replace_durable(Path(temporary), self.report_path)
        finally:
            if temporary is not None:
                Path(temporary).unlink(missing_ok=True)

    async def emit(self, event: dict[str, Any], report: dict[str, Any]) -> None:
        event_json = json.dumps(event, allow_nan=False, separators=(",", ":"))
        report_json = json.dumps(report, allow_nan=False, indent=2)

        def write() -> None:
            self._validate()
            if self._events is None:
                raise ValueError("Output is not open")
            self._events.write(event_json + "\n")
            self._events.flush()
            os.fsync(self._events.fileno())
            self._checkpoint(report_json)

        await self._io(write)

    async def close(self) -> None:
        # Cleanup must still run after an output failure.
        async with self._lock:
            handle, self._events = self._events, None
            if handle is not None:
                try:
                    handle.close()
                except OSError:
                    self.failed = True
