"""Manual read-only TEST restoration across two Python processes; never sends orders."""

import argparse
import asyncio
import getpass
import json
import logging
import math
import os
import secrets
import sys
import tempfile
import warnings
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, SecretStr, ValidationError, model_validator

from ebinex_sdk import (
    AuthPersistenceConfig,
    ClientConfig,
    Credentials,
    EbinexClient,
    ProtectedStorageConfig,
)
from ebinex_sdk.exceptions import AuthenticationError, StorageError, TransportError
from ebinex_sdk.storage import protect_private_path

Category = Literal[
    "authentication",
    "storage",
    "transport",
    "timeout",
    "unexpected",
    "startup",
    "invalid_child_output",
    "child_exit",
]


class QueryResult(BaseModel):
    """Only these typed values may cross the child diagnostic boundary."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    ok: bool = False
    restored: bool = False
    test_account_confirmed: bool = False
    query_connected: bool = False
    inventory_queried: bool = False
    orders_ready: bool = False
    category: Category | None = None

    @model_validator(mode="after")
    def coherent_success(self) -> "QueryResult":
        if self.ok and not all(
            (
                self.test_account_confirmed,
                self.query_connected,
                self.inventory_queried,
            )
        ):
            raise ValueError("Successful query requires confirmed TEST and query readiness")
        if self.ok != (self.category is None):
            raise ValueError("Failure requires a diagnostic category")
        return self


def config_for(data: Path, key: Path) -> ClientConfig:
    return ClientConfig(
        auth_persistence=AuthPersistenceConfig(
            enabled=True,
            storage=ProtectedStorageConfig(data_directory=data, key_file=key),
        ),
    )


def failure(error: BaseException) -> QueryResult:
    category: Category = "unexpected"
    if isinstance(error, AuthenticationError):
        category = "authentication"
    elif isinstance(error, StorageError):
        category = "storage"
    elif isinstance(error, TransportError):
        category = "transport"
    elif isinstance(error, TimeoutError):
        category = "timeout"
    return QueryResult(category=category)


async def query(
    config: ClientConfig,
    *,
    credentials: Credentials | None = None,
    budget_seconds: float = 60,
) -> QueryResult:
    client = EbinexClient(credentials, config)
    try:
        async with asyncio.timeout(budget_seconds):
            restored = False
            if credentials is None:
                # This verifies the encrypted identity/account binding on the server.
                # connect() also validates restoration; no login fallback is supplied.
                restored = await client.auth.restore() is not None
                if not restored:
                    raise AuthenticationError("A protected session is required")
            await client.connect()
            if not client.is_connected or not client.readiness.test_account_confirmed:
                raise AuthenticationError("A connected TEST session is required")
            await client.market.list_assets()
            return QueryResult(
                ok=True,
                restored=restored,
                test_account_confirmed=client.readiness.test_account_confirmed,
                query_connected=client.is_connected,
                inventory_queried=True,
                orders_ready=client.readiness.orders_ready,
            )
    except Exception as error:
        return failure(error)
    finally:
        await client.disconnect()


async def _stop_child(process: asyncio.subprocess.Process) -> None:
    if process.returncode is not None:
        return
    try:
        process.kill()
    except ProcessLookupError:
        pass
    waiter = asyncio.create_task(process.wait())
    cancelled = False
    while not waiter.done():
        try:
            await asyncio.shield(waiter)
        except asyncio.CancelledError:
            cancelled = True
    waiter.result()
    if cancelled:
        raise asyncio.CancelledError


async def run_child(data: Path, key: Path, *, budget_seconds: float) -> dict[str, object]:
    try:
        process = await asyncio.create_subprocess_exec(
            sys.executable,
            str(await asyncio.to_thread(Path(__file__).resolve)),
            "--live-read-only",
            "--restore-child",
            "--data-directory",
            str(data),
            "--key-file",
            str(key),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            # No credentials or inherited application secrets enter the child environment.
            env={
                name: os.environ[name]
                for name in ("SystemRoot", "WINDIR", "TEMP", "TMP")
                if name in os.environ
            },
        )
    except OSError:
        return {**QueryResult(category="startup").model_dump(), "different_process": False}
    different_process = process.pid != os.getpid()
    try:
        try:
            async with asyncio.timeout(budget_seconds):
                stdout, _stderr = await process.communicate()
        except TimeoutError:
            await _stop_child(process)
            return {
                **QueryResult(category="timeout").model_dump(),
                "different_process": different_process,
                "child_stopped": True,
            }
        try:
            if len(stdout) > 16384:
                raise ValueError("Child output exceeds diagnostic limit")
            result = QueryResult.model_validate_json(stdout)
            if result.ok and not result.restored:
                raise ValueError("Child did not restore a session")
        except (ValidationError, ValueError):
            result = QueryResult(category="invalid_child_output")
        if process.returncode != 0 and result.ok:
            result = QueryResult(category="child_exit")
        return {
            **result.model_dump(),
            "different_process": different_process,
            "child_stopped": True,
        }
    finally:
        await _stop_child(process)


async def probe(
    credentials: Credentials,
    private: Path,
    *,
    budget_seconds: float,
    report: dict[str, object],
) -> None:
    protect_private_path(private, directory=True)
    key = private / "temporary.storage-key"
    key.write_bytes(secrets.token_bytes(32))
    protect_private_path(key, directory=False)
    data = private / "data"
    report.update(
        kind="native-sdk-query-process-restart",
        at=datetime.now(UTC).isoformat(),
        environment="TEST",
        order_count=0,
        natural_renewal_observed=False,
        temporary_storage_removed_after_run=False,
    )
    # query() disconnects and releases storage before the child can acquire it.
    parent = await query(
        config_for(data, key), credentials=credentials, budget_seconds=budget_seconds
    )
    report["parent"] = parent.model_dump()
    if not parent.ok:
        report["process_restart_confirmed"] = False
        return
    child = await run_child(data, key, budget_seconds=budget_seconds)
    report["child"] = child
    report["process_restart_confirmed"] = bool(
        child["ok"] and child["restored"] and child["different_process"]
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live-read-only", action="store_true")
    parser.add_argument("--report", type=Path)
    parser.add_argument("--timeout-seconds", type=float, default=60)
    parser.add_argument("--restore-child", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--data-directory", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--key-file", type=Path, help=argparse.SUPPRESS)
    options = parser.parse_args()
    if not options.live_read_only:
        parser.error("native restart probe requires --live-read-only; no credentials were read")
    if not math.isfinite(options.timeout_seconds) or not 0 < options.timeout_seconds <= 300:
        parser.error("timeout must be finite and in (0, 300] seconds")
    logging.disable(logging.CRITICAL)
    if options.restore_child:
        if options.data_directory is None or options.key_file is None or options.report is not None:
            parser.error("restore child requires data/key paths and no report option")
        try:
            result = asyncio.run(query(config_for(options.data_directory, options.key_file)))
        except BaseException as error:
            result = failure(error)
        print(result.model_dump_json())
        raise SystemExit(0 if result.ok else 1)
    if options.report is None or options.data_directory is not None or options.key_file is not None:
        parser.error("parent requires --report; storage paths are internal")
    report: dict[str, object] = {}
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            credentials = Credentials(
                email=getpass.getpass("Email (hidden): "),
                password=SecretStr(getpass.getpass("Password (hidden): ")),
            )
        with tempfile.TemporaryDirectory(prefix="ebinex-process-restart-") as directory:
            try:
                asyncio.run(
                    probe(
                        credentials,
                        Path(directory),
                        budget_seconds=options.timeout_seconds,
                        report=report,
                    )
                )
            finally:
                if report:
                    options.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        # This assertion follows successful TemporaryDirectory.__exit__ only.
        report["temporary_storage_removed_after_run"] = True
    except KeyboardInterrupt:
        report["interrupted"] = True
        report["process_restart_confirmed"] = False
    except Exception as error:
        report["failure"] = failure(error).category
        report["process_restart_confirmed"] = False
    if report:
        options.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print("Sanitized TEST process restart report written. Orders sent: 0.")
    if not report.get("process_restart_confirmed"):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
