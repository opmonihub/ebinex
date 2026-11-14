"""Private filesystem permissions, using native ACLs on Windows."""

import ctypes
import os
import stat
import sys
from ctypes import wintypes
from pathlib import Path
from typing import Any

from ebinex_sdk.exceptions import StorageError


def _windows_apis() -> tuple[Any, Any]:
    if sys.platform != "win32":
        raise StorageError("Windows permissions are unavailable on this platform")
    advapi = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    pointer = ctypes.c_void_p
    advapi.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(pointer)]
    advapi.OpenProcessToken.restype = wintypes.BOOL
    advapi.GetTokenInformation.argtypes = [
        pointer,
        ctypes.c_int,
        pointer,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
    ]
    advapi.GetTokenInformation.restype = wintypes.BOOL
    advapi.ConvertSidToStringSidW.argtypes = [pointer, ctypes.POINTER(wintypes.LPWSTR)]
    advapi.ConvertSidToStringSidW.restype = wintypes.BOOL
    advapi.GetNamedSecurityInfoW.argtypes = [
        wintypes.LPWSTR,
        ctypes.c_int,
        wintypes.DWORD,
        ctypes.POINTER(pointer),
        ctypes.POINTER(pointer),
        ctypes.POINTER(pointer),
        ctypes.POINTER(pointer),
        ctypes.POINTER(pointer),
    ]
    advapi.GetNamedSecurityInfoW.restype = wintypes.DWORD
    advapi.GetAce.argtypes = [pointer, wintypes.DWORD, ctypes.POINTER(pointer)]
    advapi.GetAce.restype = wintypes.BOOL
    advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        ctypes.POINTER(pointer),
        ctypes.POINTER(wintypes.DWORD),
    ]
    advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW.restype = wintypes.BOOL
    advapi.GetSecurityDescriptorDacl.argtypes = [
        pointer,
        ctypes.POINTER(wintypes.BOOL),
        ctypes.POINTER(pointer),
        ctypes.POINTER(wintypes.BOOL),
    ]
    advapi.GetSecurityDescriptorDacl.restype = wintypes.BOOL
    advapi.GetSecurityDescriptorOwner.argtypes = [
        pointer,
        ctypes.POINTER(pointer),
        ctypes.POINTER(wintypes.BOOL),
    ]
    advapi.GetSecurityDescriptorOwner.restype = wintypes.BOOL
    advapi.SetNamedSecurityInfoW.argtypes = [
        wintypes.LPWSTR,
        ctypes.c_int,
        wintypes.DWORD,
        pointer,
        pointer,
        pointer,
        pointer,
    ]
    advapi.SetNamedSecurityInfoW.restype = wintypes.DWORD
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.CloseHandle.restype = wintypes.BOOL
    kernel.LocalFree.argtypes = [pointer]
    kernel.LocalFree.restype = pointer
    return advapi, kernel


def _sid_text(advapi: Any, kernel: Any, sid: ctypes.c_void_p) -> str:
    text = wintypes.LPWSTR()
    if not advapi.ConvertSidToStringSidW(sid, ctypes.byref(text)):
        raise StorageError("Cannot verify private storage permissions")
    try:
        result = text.value
        if result is None:
            raise StorageError("Cannot verify private storage permissions")
        return result
    finally:
        kernel.LocalFree(ctypes.cast(text, ctypes.c_void_p))


def _current_sid(advapi: Any, kernel: Any) -> str:
    token = ctypes.c_void_p()
    if not advapi.OpenProcessToken(kernel.GetCurrentProcess(), 0x0008, ctypes.byref(token)):
        raise StorageError("Cannot verify private storage permissions")
    try:
        size = wintypes.DWORD()
        advapi.GetTokenInformation(token, 1, None, 0, ctypes.byref(size))
        buffer = ctypes.create_string_buffer(size.value)
        if not advapi.GetTokenInformation(token, 1, buffer, size.value, ctypes.byref(size)):
            raise StorageError("Cannot verify private storage permissions")
        sid = ctypes.cast(buffer, ctypes.POINTER(ctypes.c_void_p)).contents
        return _sid_text(advapi, kernel, sid)
    finally:
        kernel.CloseHandle(token)


class _Acl(ctypes.Structure):
    _fields_ = [
        ("revision", ctypes.c_ubyte),
        ("reserved", ctypes.c_ubyte),
        ("size", ctypes.c_ushort),
        ("count", ctypes.c_ushort),
        ("reserved2", ctypes.c_ushort),
    ]


class _Ace(ctypes.Structure):
    _fields_ = [
        ("kind", ctypes.c_ubyte),
        ("flags", ctypes.c_ubyte),
        ("size", ctypes.c_ushort),
        ("mask", ctypes.c_uint32),
    ]


def _check_windows(path: Path) -> None:
    advapi, kernel = _windows_apis()
    current = _current_sid(advapi, kernel)
    owner, dacl, descriptor = ctypes.c_void_p(), ctypes.c_void_p(), ctypes.c_void_p()
    result = advapi.GetNamedSecurityInfoW(
        str(path),
        1,
        0x00000001 | 0x00000004,
        ctypes.byref(owner),
        None,
        ctypes.byref(dacl),
        None,
        ctypes.byref(descriptor),
    )
    if result != 0:
        raise StorageError("Cannot verify private storage permissions")
    try:
        if not dacl.value or _sid_text(advapi, kernel, owner) != current:
            raise StorageError("Storage permissions are not private")
        acl = ctypes.cast(dacl, ctypes.POINTER(_Acl)).contents
        seen_current = False
        for index in range(acl.count):
            ace_pointer = ctypes.c_void_p()
            if not advapi.GetAce(dacl, index, ctypes.byref(ace_pointer)):
                raise StorageError("Cannot verify private storage permissions")
            ace = ctypes.cast(ace_pointer, ctypes.POINTER(_Ace)).contents
            if ace.flags & 0x08:  # INHERIT_ONLY_ACE cannot grant access to this object.
                continue
            if ace.kind == 1:  # A denial cannot broaden access.
                continue
            if ace.kind != 0 or ace.size < 12 or ace_pointer.value is None:
                raise StorageError("Unsupported storage permission rule")
            sid = _sid_text(advapi, kernel, ctypes.c_void_p(ace_pointer.value + 8))
            if sid not in (current, "S-1-5-18"):
                raise StorageError("Storage permissions are not private")
            seen_current |= sid == current and bool(ace.mask)
        if not seen_current:
            raise StorageError("Storage permissions are not private")
    finally:
        kernel.LocalFree(descriptor)


def protect_private_path(path: Path, *, directory: bool) -> None:
    """Set a newly created owned path private; never called to repair existing data."""
    error: StorageError | None = None
    try:
        if path.is_symlink():
            raise StorageError("Storage links are not supported")
        if sys.platform != "win32":
            path.chmod(0o700 if directory else 0o600)
        else:
            advapi, kernel = _windows_apis()
            sid = _current_sid(advapi, kernel)
            inheritance = "OICI" if directory else ""
            sddl = f"O:{sid}D:P(A;{inheritance};FA;;;{sid})(A;{inheritance};FA;;;SY)"
            descriptor = ctypes.c_void_p()
            if not advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW(
                sddl, 1, ctypes.byref(descriptor), None
            ):
                raise StorageError("Cannot create private storage permissions")
            try:
                dacl, owner = ctypes.c_void_p(), ctypes.c_void_p()
                present, defaulted = wintypes.BOOL(), wintypes.BOOL()
                if not advapi.GetSecurityDescriptorDacl(
                    descriptor, ctypes.byref(present), ctypes.byref(dacl), ctypes.byref(defaulted)
                ):
                    raise StorageError("Cannot create private storage permissions")
                if not advapi.GetSecurityDescriptorOwner(
                    descriptor, ctypes.byref(owner), ctypes.byref(defaulted)
                ):
                    raise StorageError("Cannot create private storage permissions")
                if (
                    advapi.SetNamedSecurityInfoW(str(path), 1, 0x80000005, owner, None, dacl, None)
                    != 0
                ):
                    raise StorageError("Cannot create private storage permissions")
            finally:
                kernel.LocalFree(descriptor)
        assert_private_path(path, directory=directory)
    except (OSError, ValueError):
        error = StorageError("Cannot create private storage permissions")
    if error is not None:
        raise error


def assert_private_path(path: Path, *, directory: bool) -> None:
    error: StorageError | None = None
    try:
        info = path.lstat()
        if stat.S_ISLNK(info.st_mode) or (getattr(info, "st_file_attributes", 0) & 0x400):
            raise StorageError("Storage links are not supported")
        if (directory and not stat.S_ISDIR(info.st_mode)) or (
            not directory and not stat.S_ISREG(info.st_mode)
        ):
            raise StorageError("Invalid storage object type")
        if sys.platform == "win32":
            _check_windows(path)
        elif (info.st_mode & 0o777) != (
            0o700 if directory else 0o600
        ) or info.st_uid != os.getuid():
            raise StorageError("Storage permissions are not private")
    except OSError:
        error = StorageError("Cannot verify private storage permissions")
    if error is not None:
        raise error
