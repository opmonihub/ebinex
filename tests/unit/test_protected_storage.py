"""Offline protected storage tests; all keys and identifiers are synthetic."""

import asyncio
import importlib
import os
import subprocess
import sys
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from pydantic import SecretStr

from ebinex_sdk.config import ProtectedStorageConfig
from ebinex_sdk.exceptions import StorageBusyError, StorageError
from ebinex_sdk.models.session import Session


def storage() -> Any:
    return importlib.import_module("ebinex_sdk.storage")


def prepare(tmp_path: Path) -> ProtectedStorageConfig:
    key = tmp_path / "external.key"
    key.write_bytes(bytes(range(32)))
    storage().protect_private_path(key, directory=False)
    return ProtectedStorageConfig(data_directory=tmp_path / "data", key_file=key)


def binding() -> Any:
    return storage().StorageBinding(identity="synthetic-principal", account_id="synthetic-test")


def session(*, expired: bool = False) -> Session:
    expiry = datetime.now(UTC) + timedelta(minutes=-1 if expired else 10)
    return Session(access_token=SecretStr("synthetic-token"), expires_at=expiry)


def assert_no_exception_chain(error: BaseException) -> None:
    assert error.__context__ is None
    assert error.__cause__ is None
    assert "synthetic-private" not in repr(error)


def test_storage_diagnostic_keeps_only_native_code_and_fixed_reason() -> None:
    store_module = importlib.import_module("ebinex_sdk.storage._store")

    def fail() -> None:
        raise OSError(13, "synthetic-private-message", "synthetic-private-path")

    with pytest.raises(StorageError) as caught:
        store_module.ProtectedStore._safe(fail)
    assert_no_exception_chain(caught.value)
    assert caught.value.reason == "io"
    assert caught.value.native_code == 13
    assert caught.value.native_code_domain == "errno"


def test_storage_diagnostic_classifies_permission_failure_without_free_text() -> None:
    store_module = importlib.import_module("ebinex_sdk.storage._store")

    def fail() -> None:
        raise StorageError("Cannot verify private storage permissions")

    with pytest.raises(StorageError) as caught:
        store_module.ProtectedStore._safe(fail)
    assert caught.value.reason == "permission"
    assert caught.value.native_code is None


@pytest.mark.skipif(os.name != "nt", reason="Windows replacement error codes")
def test_windows_replacement_preserves_native_code_without_private_paths(monkeypatch: Any) -> None:
    from types import SimpleNamespace

    store_module = importlib.import_module("ebinex_sdk.storage._store")

    def replacement(*args: Any) -> int:
        return 0

    monkeypatch.setattr(
        store_module.ctypes, "WinDLL", lambda *a, **k: SimpleNamespace(MoveFileExW=replacement)
    )
    monkeypatch.setattr(store_module.ctypes, "get_last_error", lambda: 32)
    with pytest.raises(StorageError) as caught:
        store_module.ProtectedStore._safe(
            lambda: store_module._replace_durable(
                Path("synthetic-private-source"), Path("synthetic-private-target")
            )
        )
    assert_no_exception_chain(caught.value)
    assert caught.value.native_code == 32
    assert caught.value.native_code_domain == "win32"


@pytest.mark.asyncio
async def test_missing_key_error_does_not_retain_private_filesystem_context(tmp_path: Path) -> None:
    store = storage().ProtectedStore(
        ProtectedStorageConfig(
            data_directory=tmp_path / "data",
            key_file=tmp_path / "synthetic-private-key",
        )
    )
    with pytest.raises(StorageError) as caught:
        await store.open()
    assert_no_exception_chain(caught.value)


def test_permission_verification_does_not_retain_private_filesystem_context(tmp_path: Path) -> None:
    permissions = importlib.import_module("ebinex_sdk.storage._permissions")
    with pytest.raises(StorageError) as caught:
        permissions.assert_private_path(tmp_path / "synthetic-private-path", directory=False)
    assert_no_exception_chain(caught.value)


def test_permission_creation_does_not_retain_native_error_context(
    tmp_path: Path,
    monkeypatch: Any,
) -> None:
    permissions = importlib.import_module("ebinex_sdk.storage._permissions")
    target = tmp_path / "new-file"
    target.write_bytes(b"synthetic ciphertext")

    def fail_native(*args: Any, **kwargs: Any) -> Any:
        raise OSError("synthetic-private-native-error")

    if os.name == "nt":
        monkeypatch.setattr(permissions, "_windows_apis", fail_native)
    else:
        monkeypatch.setattr(Path, "chmod", fail_native)
    with pytest.raises(StorageError) as caught:
        permissions.protect_private_path(target, directory=False)
    assert_no_exception_chain(caught.value)


@pytest.mark.asyncio
async def test_decrypted_schema_error_does_not_retain_private_validation_context(
    tmp_path: Path,
) -> None:
    config = prepare(tmp_path)
    store = storage().ProtectedStore(config)
    await store.open()
    try:
        store._write(
            config.data_directory / "auth" / "session.ebs",
            b'{"version":1,"synthetic-private-field":"synthetic-private-token"}',
        )
        with pytest.raises(StorageError) as caught:
            await store.read_stored_session()
        assert_no_exception_chain(caught.value)
    finally:
        await store.close()


@pytest.mark.asyncio
async def test_owner_lock_error_does_not_retain_native_lock_context(tmp_path: Path) -> None:
    config = prepare(tmp_path)
    first = storage().ProtectedStore(config)
    second = storage().ProtectedStore(config)
    await first.open()
    try:
        with pytest.raises(StorageBusyError) as caught:
            await second.open()
        assert_no_exception_chain(caught.value)
    finally:
        await first.close()
        await second.close()


@pytest.mark.asyncio
async def test_constructor_has_no_io_and_round_trip_is_encrypted(tmp_path: Path) -> None:
    config = prepare(tmp_path)
    store = storage().ProtectedStore(config)
    assert not config.data_directory.exists()
    await store.open()
    await store.write_session(binding(), session())
    restored = await store.read_stored_session()
    assert restored is not None
    assert restored.binding == binding()
    assert restored.session.access_token.get_secret_value() == "synthetic-token"
    assert "synthetic" not in repr(restored)
    for path in config.data_directory.rglob("*"):
        if path.is_file() and path.name != ".owner.lock":
            data = path.read_bytes()
            assert b"synthetic-token" not in data
            assert b"synthetic-principal" not in data
            assert bytes(range(32)) not in data
    await store.close()
    second = storage().ProtectedStore(config)
    await second.open()
    assert (await second.read_session(binding())) is not None
    await second.close()


@pytest.mark.asyncio
async def test_missing_wrong_key_and_corrupt_version_fail_closed(tmp_path: Path) -> None:
    config = prepare(tmp_path)
    store = storage().ProtectedStore(config)
    await store.open()
    await store.write_session(binding(), session())
    await store.close()
    config.key_file.write_bytes(b"x" * 32)
    other = storage().ProtectedStore(config)
    with pytest.raises(StorageError) as wrong_key:
        await other.open()
    assert_no_exception_chain(wrong_key.value)
    await other.close()
    config.key_file.write_bytes(bytes(range(32)))
    data_file = config.data_directory / "auth" / "session.ebs"
    original = data_file.read_bytes()
    for damaged in [original[:-1] + bytes([original[-1] ^ 1]), b"EBS9" + original[4:]]:
        data_file.write_bytes(damaged)
        await store.open()
        with pytest.raises(StorageError) as caught:
            await store.read_stored_session()
        assert "synthetic" not in str(caught.value)
        assert_no_exception_chain(caught.value)
        await store.close()
    config.key_file.unlink()
    with pytest.raises(StorageError):
        await store.open()


@pytest.mark.asyncio
async def test_expiry_identity_mismatch_and_invalidation(tmp_path: Path) -> None:
    store = storage().ProtectedStore(prepare(tmp_path))
    await store.open()
    assert await store.read_stored_session() is None
    await store.write_session(binding(), session(expired=True))
    with pytest.raises(StorageError):
        await store.read_stored_session()
    await store.invalidate_session(binding())
    assert await store.read_stored_session() is None
    await store.write_session(binding(), session())
    different = storage().StorageBinding(identity="other", account_id="other")
    with pytest.raises(StorageError):
        await store.read_session(different)
    await store.invalidate_session(binding())
    assert await store.read_stored_session() is None
    await store.close()


@pytest.mark.asyncio
async def test_missing_key_is_read_only_when_opening(tmp_path: Path) -> None:
    config = ProtectedStorageConfig(data_directory=tmp_path / "data", key_file=tmp_path / "absent")
    store = storage().ProtectedStore(config)
    assert not config.data_directory.exists()
    with pytest.raises(StorageError):
        await store.open()
    assert not config.data_directory.exists()


@pytest.mark.asyncio
async def test_cancelled_open_releases_acquired_process_lock(
    tmp_path: Path, monkeypatch: Any
) -> None:
    config = prepare(tmp_path)
    store = storage().ProtectedStore(config)
    opened, release = threading.Event(), threading.Event()
    original_open = store._open

    def delayed_open() -> None:
        original_open()
        opened.set()
        assert release.wait(timeout=5)

    monkeypatch.setattr(store, "_open", delayed_open)
    task = asyncio.create_task(store.open())
    assert await asyncio.wait_for(asyncio.to_thread(opened.wait), timeout=5)
    task.cancel()
    release.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    another = storage().ProtectedStore(config)
    await another.open()
    await another.close()


@pytest.mark.asyncio
async def test_repeated_cancellation_waits_for_open_before_cleanup(
    tmp_path: Path, monkeypatch: Any
) -> None:
    config = prepare(tmp_path)
    store = storage().ProtectedStore(config)
    entered, release, finished = threading.Event(), threading.Event(), threading.Event()
    original_open = store._open

    def delayed_open() -> None:
        entered.set()
        assert release.wait(timeout=5)
        try:
            original_open()
        finally:
            finished.set()

    monkeypatch.setattr(store, "_open", delayed_open)
    task = asyncio.create_task(store.open())
    try:
        assert await asyncio.wait_for(asyncio.to_thread(entered.wait), timeout=5)
        task.cancel()
        await asyncio.sleep(0)
        task.cancel()
        # Shield the actual task so this bounded observation cannot cancel it a
        # third time. The worker is still blocked and ownership must stay pending.
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(asyncio.shield(task), timeout=0.05)
    finally:
        release.set()
        assert await asyncio.wait_for(asyncio.to_thread(finished.wait), timeout=5)
        try:
            await task
        except asyncio.CancelledError:
            pass
        await store.close()
    another = storage().ProtectedStore(config)
    await another.open()
    await another.close()


@pytest.mark.asyncio
async def test_expired_session_can_be_read_only_for_explicit_invalidation(tmp_path: Path) -> None:
    store = storage().ProtectedStore(prepare(tmp_path))
    await store.open()
    try:
        await store.write_session(binding(), session(expired=True))
        with pytest.raises(StorageError):
            await store.read_stored_session()
        stored = await store.read_stored_session(allow_expired=True)
        assert stored is not None
        assert stored.binding == binding()
        assert stored.session.expires_at <= datetime.now(UTC)
        await store.invalidate_session(stored.binding)
        assert await store.read_stored_session() is None
    finally:
        await store.close()


@pytest.mark.asyncio
async def test_repeated_cancellation_keeps_mutating_worker_serialized(
    tmp_path: Path, monkeypatch: Any
) -> None:
    config = prepare(tmp_path)
    store = storage().ProtectedStore(config)
    await store.open()
    entered, release = threading.Event(), threading.Event()
    original_write = store._write

    def delayed_write(target: Path, plaintext: bytes) -> None:
        entered.set()
        assert release.wait(timeout=5)
        original_write(target, plaintext)

    monkeypatch.setattr(store, "_write", delayed_write)
    writer = asyncio.create_task(store.write_session(binding(), session()))
    closer = None
    try:
        assert await asyncio.wait_for(asyncio.to_thread(entered.wait), timeout=5)
        writer.cancel()
        await asyncio.sleep(0)
        writer.cancel()
        closer = asyncio.create_task(store.close())
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(asyncio.shield(closer), timeout=0.05)
    finally:
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await writer
        if closer is not None:
            await closer
        await store.close()
    another = storage().ProtectedStore(config)
    await another.open()
    assert await another.read_session(binding()) is not None
    await another.close()


@pytest.mark.asyncio
async def test_actual_cross_process_exclusive_lock(tmp_path: Path) -> None:
    config = prepare(tmp_path)
    store = storage().ProtectedStore(config)
    await store.open()
    second = storage().ProtectedStore(config)
    with pytest.raises(StorageBusyError):
        await second.open()
    script = """
import asyncio, sys
from pathlib import Path
from ebinex_sdk.config import ProtectedStorageConfig
from ebinex_sdk.exceptions import StorageBusyError
from ebinex_sdk.storage import ProtectedStore
async def main():
    config = ProtectedStorageConfig(
        data_directory=Path(sys.argv[1]), key_file=Path(sys.argv[2]))
    store = ProtectedStore(config)
    try:
        await store.open()
    except StorageBusyError:
        return
    await store.close()
    raise SystemExit(2)
asyncio.run(main())
"""
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-c",
        script,
        str(config.data_directory),
        str(config.key_file),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    assert await process.wait() == 0
    await store.close()
    await second.open()
    await second.close()


@pytest.mark.asyncio
async def test_failed_replace_preserves_previous_ciphertext(
    tmp_path: Path, monkeypatch: Any
) -> None:
    config = prepare(tmp_path)
    store = storage().ProtectedStore(config)
    await store.open()
    await store.write_session(binding(), session())
    target = config.data_directory / "auth" / "session.ebs"
    original = target.read_bytes()
    module = importlib.import_module("ebinex_sdk.storage._store")

    def fail_replace(source: Path, destination: Path) -> None:
        raise OSError("synthetic private path must not escape")

    monkeypatch.setattr(module, "_replace_durable", fail_replace)
    with pytest.raises(StorageError) as caught:
        await store.write_session(binding(), session())
    assert "private path" not in str(caught.value)
    assert target.read_bytes() == original
    assert not list(target.parent.glob("*.tmp"))
    await store.close()


@pytest.mark.asyncio
async def test_insecure_permissions_fail_and_linux_modes_are_private(tmp_path: Path) -> None:
    config = prepare(tmp_path)
    if os.name == "nt":
        process = await asyncio.create_subprocess_exec(
            "icacls",
            str(config.key_file),
            "/grant",
            "*S-1-1-0:(R)",
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        assert await process.wait() == 0
    else:
        config.key_file.chmod(0o644)
    with pytest.raises(StorageError):
        await storage().ProtectedStore(config).open()
    storage().protect_private_path(config.key_file, directory=False)
    store = storage().ProtectedStore(config)
    await store.open()
    await store.write_session(binding(), session())
    if os.name != "nt":
        for path in (config.data_directory, *config.data_directory.rglob("*")):
            assert path.stat().st_mode & 0o777 == (0o700 if path.is_dir() else 0o600)
    await store.close()


@pytest.mark.asyncio
async def test_resolved_key_inside_data_is_rejected(tmp_path: Path) -> None:
    config = prepare(tmp_path)
    config.data_directory.mkdir()
    storage().protect_private_path(config.data_directory, directory=True)
    inner_key = config.data_directory / "key"
    config.key_file.replace(inner_key)
    try:
        config.key_file.symlink_to(inner_key)
    except OSError:
        pytest.skip("Creating symlinks is not permitted in this environment")
    with pytest.raises(StorageError):
        await storage().ProtectedStore(config).open()


@pytest.mark.asyncio
async def test_session_invalidation_preserves_journal(tmp_path: Path) -> None:
    from decimal import Decimal

    from ebinex_sdk.models.enums import Direction
    from ebinex_sdk.models.order import OrderRequest

    store = storage().ProtectedStore(prepare(tmp_path))
    entry = storage().JournalEntry(
        signal_id="synthetic-signal",
        client_order_id="synthetic-client-order",
        intent_hash="a" * 64,
        state="UNKNOWN",
        generation=1,
        request=OrderRequest(
            symbol="SYNTHETIC", direction=Direction.CALL, investment=Decimal("10"), timeframe="M1"
        ),
        intended_entry_at=datetime(2030, 1, 1, tzinfo=UTC),
    )
    await store.open()
    await store.write_session(binding(), session())
    await store.write_journal(binding(), entry)
    await store.invalidate_session(binding())
    assert await store.read_journal(binding(), entry.signal_id) == entry
    assert await store.list_journal(binding()) == (entry,)
    with pytest.raises(StorageError):
        await store.purge_journal(binding())
    await store.purge_journal(binding(), acknowledge_unresolved=True)
    assert await store.list_journal(binding()) == ()
    await store.close()


@pytest.mark.asyncio
async def test_unregistered_journal_is_not_silently_ignored(tmp_path: Path) -> None:
    config = prepare(tmp_path)
    store = storage().ProtectedStore(config)
    await store.open()
    await store.close()
    orphan = config.data_directory / "journal" / ("f" * 64 + ".ebs")
    orphan.write_bytes(b"synthetic invalid orphan")
    storage().protect_private_path(orphan, directory=False)
    with pytest.raises(StorageError):
        await store.open()


@pytest.mark.asyncio
async def test_process_crash_before_replace_preserves_previous_session(tmp_path: Path) -> None:
    config = prepare(tmp_path)
    store = storage().ProtectedStore(config)
    await store.open()
    await store.write_session(binding(), session())
    original = (config.data_directory / "auth" / "session.ebs").read_bytes()
    await store.close()
    script = """
import asyncio, os, sys
from pathlib import Path
from pydantic import SecretStr
from ebinex_sdk.config import ProtectedStorageConfig
from ebinex_sdk.models.session import Session
from ebinex_sdk.storage import ProtectedStore, StorageBinding
import ebinex_sdk.storage._store as implementation
async def main():
    config = ProtectedStorageConfig(
        data_directory=Path(sys.argv[1]), key_file=Path(sys.argv[2]))
    store = ProtectedStore(config)
    await store.open()
    implementation._replace_durable = lambda source, target: os._exit(9)
    await store.write_session(StorageBinding(identity='other', account_id='other'),
                              Session(access_token=SecretStr('other-synthetic-token')))
asyncio.run(main())
"""
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-c",
        script,
        str(config.data_directory),
        str(config.key_file),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    assert await process.wait() == 9
    assert (config.data_directory / "auth" / "session.ebs").read_bytes() == original
    await store.open()
    restored = await store.read_session(binding())
    assert restored is not None
    assert restored.access_token.get_secret_value() == "synthetic-token"
    await store.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("damage", ["missing", "tampered"])
async def test_known_journal_damage_blocks_open(tmp_path: Path, damage: str) -> None:
    from decimal import Decimal

    from ebinex_sdk.models.enums import Direction
    from ebinex_sdk.models.order import OrderRequest

    config = prepare(tmp_path)
    store = storage().ProtectedStore(config)
    entry = storage().JournalEntry(
        signal_id="synthetic-signal",
        client_order_id="synthetic-client-order",
        intent_hash="a" * 64,
        state="UNKNOWN",
        generation=1,
        request=OrderRequest(
            symbol="SYNTHETIC", direction=Direction.CALL, investment=Decimal("10"), timeframe="M1"
        ),
        intended_entry_at=datetime(2030, 1, 1, tzinfo=UTC),
    )
    await store.open()
    await store.write_journal(binding(), entry)
    await store.close()
    (target,) = (config.data_directory / "journal").glob("*.ebs")
    original = target.read_bytes()
    if damage == "missing":
        target.unlink()
    else:
        target.write_bytes(original[:-1] + bytes([original[-1] ^ 1]))
    with pytest.raises(StorageError):
        await store.open()
    target.write_bytes(original)
    storage().protect_private_path(target, directory=False)
    await store.open()
    assert await store.read_journal(binding(), "synthetic-signal") == entry
    await store.close()
