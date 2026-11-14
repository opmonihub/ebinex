"""Explicit protected persistence; no session is server-validated by this module."""

from ebinex_sdk.storage._permissions import protect_private_path
from ebinex_sdk.storage._records import JournalEntry, StorageBinding, StoredSession
from ebinex_sdk.storage._store import ProtectedStore

__all__ = [
    "JournalEntry",
    "ProtectedStore",
    "StorageBinding",
    "StoredSession",
    "protect_private_path",
]
