"""Versioned authenticated storage with one native process owner."""

import asyncio
import ctypes
import hmac
import json
import os
import re
import sys
import uuid
from collections.abc import Callable
from contextvars import copy_context
from datetime import UTC, datetime
from pathlib import Path
from typing import TypeVar, cast

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from pydantic import ValidationError

from ebinex_sdk.config import ProtectedStorageConfig
from ebinex_sdk.exceptions import StorageBusyError, StorageError
from ebinex_sdk.models.session import Session
from ebinex_sdk.storage._permissions import assert_private_path, protect_private_path
from ebinex_sdk.storage._records import (
    JournalEntry,
    StorageBinding,
    StoredSession,
    _Envelope,
    _JournalEnvelope,
    _SessionPayload,
    _StoreMetadata,
)

_T = TypeVar("_T")
_MAX_FILE_BYTES = 4 * 1024 * 1024
_MAGIC = b"EBS1"
_JOURNAL_NAME = re.compile(r"[a-f0-9]{64}\.ebs\Z")


def _sync_directory(directory: Path) -> None:
    if sys.platform != "win32":
        descriptor = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)


def _replace_durable(source: Path, destination: Path) -> None:
    if sys.platform == "win32":
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.MoveFileExW.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_uint32]
        kernel.MoveFileExW.restype = ctypes.c_int
        if not kernel.MoveFileExW(str(source), str(destination), 0x1 | 0x8):
            raise ctypes.WinError(ctypes.get_last_error())
    else:
        os.replace(source, destination)
        _sync_directory(destination.parent)


class ProtectedStore:
    """No constructor I/O. Async methods serialize and offload durable operations."""

    def __init__(self, config: ProtectedStorageConfig) -> None:
        self._config = config
        self._mutex = asyncio.Lock()
        self._directory: Path | None = None
        self._key: bytes | None = None
        self._owner_fd: int | None = None
        self._metadata: _StoreMetadata | None = None

    def __repr__(self) -> str:
        return f"ProtectedStore(open={self._owner_fd is not None})"

    async def _run(self, operation: Callable[[], _T], *, opening: bool = False) -> _T:
        async with self._mutex:
            loop = asyncio.get_running_loop()
            # An executor Future, rather than a wrapper Task, also survives a
            # cancellation sweep of asyncio Tasks while its native I/O completes.
            worker = loop.run_in_executor(None, copy_context().run, self._safe, operation)
            cancellations = 0
            result: _T | None = None
            while True:
                try:
                    result = await asyncio.shield(worker)
                    break
                except asyncio.CancelledError:
                    cancellations += 1
                except Exception:
                    if not cancellations:
                        raise
                    break  # Cancellation wins after the native operation finishes.
            if cancellations:
                if opening:
                    cleanup = loop.run_in_executor(
                        None, copy_context().run, self._safe, self._close
                    )
                    while True:
                        try:
                            await asyncio.shield(cleanup)
                            break
                        except asyncio.CancelledError:
                            cancellations += 1
                        except Exception:
                            break
                raise asyncio.CancelledError
            return cast(_T, result)

    @staticmethod
    def _safe(operation: Callable[[], _T]) -> _T:
        error: StorageError
        try:
            return operation()
        except StorageBusyError:
            error = StorageBusyError("Protected storage already has an owner", reason="ownership")
        except StorageError as caught:
            # Clone typed failures too: inner cleanup or native lock failures
            # must not smuggle a private exception through an existing context.
            reason = {
                "Cannot verify private storage permissions": "permission",
                "Cannot create private storage permissions": "permission",
                "Storage permissions are not private": "permission",
                "Unsupported storage permission rule": "permission",
                "Storage links are not supported": "permission",
                "Protected storage size limit exceeded": "size_limit",
                "Invalid protected storage envelope": "integrity",
                "Unsupported protected storage version": "schema",
                "Invalid protected journal schema": "schema",
            }.get(str(caught), caught.reason)
            error = StorageError(
                str(caught),
                reason=reason,
                native_code=caught.native_code,
                native_code_domain=caught.native_code_domain,
            )
        except OSError as caught:
            winerror = getattr(caught, "winerror", None)
            code = winerror if type(winerror) is int else caught.errno
            domain = "win32" if type(winerror) is int else "errno"
            error = StorageError(
                "Protected storage operation failed",
                reason="io",
                native_code=code if type(code) is int and 0 <= code <= 65535 else None,
                native_code_domain=domain,
            )
        except InvalidTag:
            error = StorageError("Protected storage operation failed", reason="integrity")
        except (ValueError, ValidationError, OverflowError):
            error = StorageError("Protected storage operation failed", reason="schema")
        raise error

    async def open(self) -> None:
        await self._run(self._open, opening=True)

    async def close(self) -> None:
        await self._run(self._close)

    async def write_session(self, binding: StorageBinding, session: Session) -> None:
        def write() -> None:
            envelope = _Envelope(
                namespace="auth",
                record_id="session",
                binding=binding,
                expires_at=session.expires_at,
                payload=_SessionPayload(access_token=session.access_token),
            )
            data = envelope.model_dump(mode="json")
            data["payload"] = {"access_token": session.access_token.get_secret_value()}
            self._write(self._path("auth") / "session.ebs", self._json(data))

        await self._run(write)

    async def read_stored_session(self, *, allow_expired: bool = False) -> StoredSession | None:
        return await self._run(lambda: self._read_session(check_expiry=not allow_expired))

    async def read_session(self, binding: StorageBinding) -> Session | None:
        def read() -> Session | None:
            stored = self._read_session()
            if stored is not None and stored.binding != binding:
                raise StorageError("Protected storage binding mismatch")
            return stored.session if stored is not None else None

        return await self._run(read)

    async def invalidate_session(self, binding: StorageBinding) -> None:
        def invalidate() -> None:
            target = self._path("auth") / "session.ebs"
            if not target.exists():
                return
            # Expired authentication can still be explicitly invalidated.
            stored = self._read_session(check_expiry=False)
            if stored is None or stored.binding != binding:
                raise StorageError("Protected storage binding mismatch")
            target.unlink()
            _sync_directory(target.parent)

        await self._run(invalidate)

    async def write_journal(self, binding: StorageBinding, entry: JournalEntry) -> None:
        def write() -> None:
            existing = self._read_journal(binding)
            entries = tuple(item for item in existing.entries if item.signal_id != entry.signal_id)
            updated = _JournalEnvelope(binding=binding, entries=(*entries, entry))
            target = self._journal_path(binding)
            metadata = self._require_metadata()
            if target.name not in metadata.journal_files:
                metadata = _StoreMetadata(journal_files=(*metadata.journal_files, target.name))
                self._write_metadata(metadata)  # Register before creating: crashes fail closed.
            self._write(target, updated.model_dump_json().encode())

        await self._run(write)

    async def read_journal(self, binding: StorageBinding, signal_id: str) -> JournalEntry | None:
        def read() -> JournalEntry | None:
            return next(
                (
                    entry
                    for entry in self._read_journal(binding).entries
                    if entry.signal_id == signal_id
                ),
                None,
            )

        return await self._run(read)

    async def list_journal(self, binding: StorageBinding) -> tuple[JournalEntry, ...]:
        return await self._run(lambda: self._read_journal(binding).entries)

    async def purge_journal(
        self, binding: StorageBinding, *, acknowledge_unresolved: bool = False
    ) -> None:
        def purge() -> None:
            entries = self._read_journal(binding).entries
            if (
                any(
                    entry.state in {"INTENDED", "DISPATCHING", "UNKNOWN", "ACCEPTED"}
                    for entry in entries
                )
                and not acknowledge_unresolved
            ):
                raise StorageError("Purging unresolved attempts requires explicit acknowledgement")
            target = self._journal_path(binding)
            if target.name in self._require_metadata().journal_files:
                self._write(target, _JournalEnvelope(binding=binding).model_dump_json().encode())

        await self._run(purge)

    def _open(self) -> None:
        if self._owner_fd is not None:
            return
        try:
            directory = self._config.data_directory.absolute()
            if directory.is_symlink():
                raise StorageError("Storage links are not supported")
            directory = directory.resolve()
            key_file = self._config.key_file.resolve(strict=True)
            if key_file.is_relative_to(directory):
                raise StorageError("Storage key must be external")
            assert_private_path(key_file, directory=False)
            if key_file.stat().st_nlink != 1 or key_file.stat().st_size != 32:
                raise StorageError("Invalid external storage key")
            key = key_file.read_bytes()
            if len(key) != 32:
                raise StorageError("Invalid external storage key")
            if not directory.exists():
                directory.mkdir(mode=0o700)
                protect_private_path(directory, directory=True)
                _sync_directory(directory.parent)
            assert_private_path(directory, directory=True)
            self._directory, self._key = directory, key
            owner = directory / ".owner.lock"
            descriptor = self._open_private(owner)
            try:
                busy = False
                if sys.platform == "win32":
                    import msvcrt

                    if os.fstat(descriptor).st_size == 0:
                        os.write(descriptor, b"\x00")
                        os.fsync(descriptor)
                    os.lseek(descriptor, 0, os.SEEK_SET)
                    try:
                        msvcrt.locking(descriptor, msvcrt.LK_NBLCK, 1)
                    except OSError:
                        busy = True
                else:
                    import fcntl

                    try:
                        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    except BlockingIOError:
                        busy = True
                if busy:
                    raise StorageBusyError("Protected storage already has an owner")
            except BaseException:
                os.close(descriptor)
                raise
            self._owner_fd = descriptor
            for namespace in ("auth", "journal"):
                target = directory / namespace
                if not target.exists():
                    target.mkdir(mode=0o700)
                    protect_private_path(target, directory=True)
                    _sync_directory(directory)
                assert_private_path(target, directory=True)
            metadata_path = directory / ".store.ebs"
            if metadata_path.exists():
                self._metadata = _StoreMetadata.model_validate_json(self._read(metadata_path))
                if len(set(self._metadata.journal_files)) != len(self._metadata.journal_files):
                    raise StorageError("Invalid protected journal index")
                for name in self._metadata.journal_files:
                    if _JOURNAL_NAME.fullmatch(name) is None:
                        raise StorageError("Invalid protected journal index")
                    journal = _JournalEnvelope.model_validate_json(
                        self._read(directory / "journal" / name)
                    )
                    if self._journal_path(journal.binding).name != name:
                        raise StorageError("Protected storage binding mismatch")
                    self._validate_entries(journal)
            else:
                if any(
                    path.name != ".owner.lock" and path.is_file() for path in directory.rglob("*")
                ):
                    raise StorageError("Protected store metadata is missing")
                self._write_metadata(_StoreMetadata())
            self._check_layout()
        except BaseException:
            self._close()
            raise

    def _close(self) -> None:
        descriptor, self._owner_fd = self._owner_fd, None
        self._key, self._directory, self._metadata = None, None, None
        if descriptor is not None:
            try:
                if sys.platform == "win32":
                    import msvcrt

                    os.lseek(descriptor, 0, os.SEEK_SET)
                    msvcrt.locking(descriptor, msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(descriptor, fcntl.LOCK_UN)
            finally:
                os.close(descriptor)

    def _path(self, namespace: str | None = None) -> Path:
        if self._owner_fd is None or self._directory is None or self._key is None:
            raise StorageError("Protected storage is closed")
        assert_private_path(self._directory, directory=True)
        if namespace is not None:
            target = self._directory / namespace
            assert_private_path(target, directory=True)
            return target
        return self._directory

    def _require_metadata(self) -> _StoreMetadata:
        self._path()
        if self._metadata is None:
            raise StorageError("Protected store metadata is unavailable")
        return self._metadata

    def _check_layout(self) -> None:
        expected = set(self._require_metadata().journal_files)
        for namespace in ("auth", "journal"):
            for path in self._path(namespace).iterdir():
                assert_private_path(path, directory=False)
                if path.name.startswith(".") and path.name.endswith(".tmp"):
                    continue  # Encrypted uncommitted remnants of a crashed atomic write.
                allowed = {"session.ebs"} if namespace == "auth" else expected
                if path.name not in allowed:
                    raise StorageError("Unregistered protected storage file")

    def _journal_path(self, binding: StorageBinding) -> Path:
        if self._key is None:
            raise StorageError("Protected storage is closed")
        digest = hmac.digest(self._key, binding.model_dump_json().encode(), "sha256").hex()
        return self._path("journal") / f"{digest}.ebs"

    def _write_metadata(self, metadata: _StoreMetadata) -> None:
        self._write(self._path() / ".store.ebs", metadata.model_dump_json().encode())
        self._metadata = metadata

    def _read_session(self, *, check_expiry: bool = True) -> StoredSession | None:
        target = self._path("auth") / "session.ebs"
        if not target.exists():
            return None
        envelope = _Envelope.model_validate_json(self._read(target))
        if (
            envelope.namespace != "auth"
            or envelope.record_id != "session"
            or not isinstance(envelope.payload, _SessionPayload)
        ):
            raise StorageError("Invalid protected session schema")
        if (
            check_expiry
            and envelope.expires_at is not None
            and envelope.expires_at <= datetime.now(UTC)
        ):
            raise StorageError("Protected session has expired")
        return StoredSession(
            binding=envelope.binding,
            session=Session(
                access_token=envelope.payload.access_token, expires_at=envelope.expires_at
            ),
        )

    @staticmethod
    def _validate_entries(journal: _JournalEnvelope) -> None:
        ids = [entry.signal_id for entry in journal.entries]
        if len(ids) != len(set(ids)):
            raise StorageError("Invalid protected journal schema")

    def _read_journal(self, binding: StorageBinding) -> _JournalEnvelope:
        target = self._journal_path(binding)
        if target.name not in self._require_metadata().journal_files:
            if target.exists():
                raise StorageError("Unregistered protected journal")
            return _JournalEnvelope(binding=binding)
        journal = _JournalEnvelope.model_validate_json(self._read(target))
        if journal.binding != binding:
            raise StorageError("Protected storage binding mismatch")
        self._validate_entries(journal)
        return journal

    def _open_private(self, target: Path) -> int:
        nofollow = getattr(os, "O_NOFOLLOW", 0)
        try:
            descriptor = os.open(target, os.O_RDWR | os.O_CREAT | os.O_EXCL | nofollow, 0o600)
        except FileExistsError:
            descriptor = None
        if descriptor is None:
            # Leave the FileExistsError handler before permission checks/open;
            # their typed failures must not retain the private existing filename.
            assert_private_path(target, directory=False)
            return os.open(target, os.O_RDWR | nofollow)
        try:
            protect_private_path(target, directory=False)
            return descriptor
        except BaseException:
            os.close(descriptor)
            raise

    @staticmethod
    def _json(data: object) -> bytes:
        return json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()

    def _aad(self, target: Path) -> bytes:
        root = self._path()
        return b"ebinex-storage-v1:" + target.relative_to(root).as_posix().encode("ascii")

    def _read(self, target: Path) -> bytes:
        if self._key is None:
            raise StorageError("Protected storage is closed")
        assert_private_path(target, directory=False)
        with target.open("rb") as stream:
            data = stream.read(_MAX_FILE_BYTES + 1)
        if len(data) > _MAX_FILE_BYTES or len(data) < 32:
            raise StorageError("Invalid protected storage envelope")
        if data[:4] != _MAGIC:
            raise StorageError("Unsupported protected storage version")
        return AESGCM(self._key).decrypt(data[4:16], data[16:], self._aad(target))

    def _write(self, target: Path, plaintext: bytes) -> None:
        if self._key is None:
            raise StorageError("Protected storage is closed")
        if target.exists():
            assert_private_path(target, directory=False)
        if len(plaintext) + 32 > _MAX_FILE_BYTES:
            raise StorageError("Protected storage size limit exceeded")
        nonce = os.urandom(12)
        ciphertext = _MAGIC + nonce + AESGCM(self._key).encrypt(nonce, plaintext, self._aad(target))
        temporary = target.parent / f".{uuid.uuid4().hex}.tmp"
        descriptor = self._open_private(temporary)
        try:
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(ciphertext)
                stream.flush()
                os.fsync(stream.fileno())
            _replace_durable(temporary, target)
            assert_private_path(target, directory=False)
        finally:
            temporary.unlink(missing_ok=True)
