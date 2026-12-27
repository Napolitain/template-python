"""Simulate kernel results without confining the pytest or mutation test runner."""

import ctypes as c
import errno
import platform
import sys
from unittest.mock import Mock, call, patch

import pytest

from template.security import apply_restrictions


@pytest.fixture
def linux(monkeypatch: pytest.MonkeyPatch) -> Mock:
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(platform, "machine", lambda: "x86_64")
    monkeypatch.setenv("TEMPLATE_SECURITY_DIAGNOSTICS", "1")
    monkeypatch.setattr(c, "get_errno", lambda: errno.EPERM)
    libc = Mock()
    libc.syscall.side_effect = [8, 0, 0]
    libc.prctl.return_value = 0
    return libc


@pytest.mark.parametrize(
    ("abi", "files", "network"),
    [
        (1, 8191, 0),
        (2, 16383, 0),
        (3, 32767, 0),
        (4, 32767, 3),
        (5, 65535, 3),
        (8, 65535, 3),
        (9, 131071, 3),
        (10, 131071, 15),
        (99, 131071, 15),
    ],
)
def test_permissions(
    linux: Mock, abi: int, files: int, network: int, capsys: pytest.CaptureFixture[str]
) -> None:
    linux.syscall.side_effect = [abi, 0, 0]
    with patch("ctypes.CDLL", return_value=linux) as load, patch("os.close") as close:
        apply_restrictions()
    load.assert_called_once_with(None, use_errno=True)
    assert linux.syscall.restype is c.c_long
    assert linux.syscall.argtypes == (c.c_long,)
    query, create, restrict = linux.syscall.call_args_list
    assert query == call(444, None, 0, 1)
    number, rights, size, flags = create.args
    assert (number, tuple(rights), size, flags) == (444, (files, network), 16 if abi >= 4 else 8, 0)
    assert linux.prctl.argtypes == (c.c_int, c.c_ulong, c.c_ulong, c.c_ulong, c.c_ulong)
    linux.prctl.assert_called_once_with(38, 1, 0, 0, 0)
    assert restrict == call(446, 0, 0)
    close.assert_called_once_with(0)
    out, err = capsys.readouterr()
    assert not out
    assert err == f"security: landlock_abi={abi} landlock=1 seccomp=0\n"


@pytest.mark.parametrize(
    ("results", "prctl"), [([-1], 0), ([8, -1], 0), ([8, 57], -1), ([8, 57, -1], 0)]
)
def test_failure(
    linux: Mock, results: list[int], prctl: int, capsys: pytest.CaptureFixture[str]
) -> None:
    linux.syscall.side_effect = results
    linux.prctl.return_value = prctl
    with patch("ctypes.CDLL", side_effect=[OSError(), linux]), patch("os.close") as close:
        apply_restrictions(seccomp=True)
    if 57 in results:
        close.assert_called_once_with(57)
    else:
        close.assert_not_called()
    assert (
        capsys.readouterr().err
        == f"security: landlock_abi={results[0]} landlock=-1 seccomp={-errno.ENOSYS}\n"
    )


@pytest.mark.parametrize(
    ("system", "machine", "width"),
    [("darwin", "aarch64", 8), ("linux", "riscv64", 8), ("linux", "x86_64", 4)],
)
def test_unsupported(
    monkeypatch: pytest.MonkeyPatch, system: str, machine: str, width: int
) -> None:
    monkeypatch.setattr(sys, "platform", system)
    monkeypatch.setattr(platform, "machine", lambda: machine)
    with patch("ctypes.CDLL") as load, patch("ctypes.sizeof", return_value=width):
        apply_restrictions(seccomp=True)
    load.assert_not_called()


@pytest.mark.parametrize("value", ["", "0", "true"])
def test_quiet(
    linux: Mock, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], value: str
) -> None:
    monkeypatch.setenv("TEMPLATE_SECURITY_DIAGNOSTICS", value)
    linux.syscall.side_effect = AttributeError()
    with patch("ctypes.CDLL", return_value=linux):
        apply_restrictions()
    assert capsys.readouterr() == ("", "")


@pytest.mark.parametrize(
    ("context", "number", "rule", "loaded", "status"),
    [
        (None, 0, 0, 0, -errno.ENOMEM),
        (123, -1, 0, 0, -errno.EINVAL),
        (123, 0, -2, 0, -2),
        (123, 0, 0, -3, -3),
        (123, 0, 0, 0, 1),
    ],
)
def test_filter(
    monkeypatch: pytest.MonkeyPatch,
    linux: Mock,
    context: int | None,
    number: int,
    rule: int,
    loaded: int,
    status: int,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(platform, "machine", lambda: "aarch64")
    lib = Mock()
    lib.seccomp_init.return_value = context
    lib.seccomp_syscall_resolve_name.return_value = number
    lib.seccomp_rule_add_array.return_value = rule
    lib.seccomp_load.return_value = loaded
    linux.syscall.side_effect = [-1]
    with patch("ctypes.CDLL", side_effect=[lib, linux]) as load:
        apply_restrictions(seccomp=True)
    assert load.call_args_list == [call("libseccomp.so.2"), call(None, use_errno=True)]
    assert capsys.readouterr().err == f"security: landlock_abi=-1 landlock=-1 seccomp={status}\n"
    lib.seccomp_init.assert_called_once_with(0x7FFF0000)
    assert lib.seccomp_init.restype is c.c_void_p
    assert lib.seccomp_init.argtypes == (c.c_uint,)
    assert lib.seccomp_release.argtypes == lib.seccomp_load.argtypes == (c.c_void_p,)
    assert lib.seccomp_release.restype is None
    assert lib.seccomp_syscall_resolve_name.argtypes == (c.c_char_p,)
    assert lib.seccomp_rule_add_array.argtypes == (
        c.c_void_p,
        c.c_uint,
        c.c_int,
        c.c_uint,
        c.c_void_p,
    )
    if context is not None:
        lib.seccomp_release.assert_called_once_with(context)
    if status in (-3, 1):
        lib.seccomp_load.assert_called_once_with(context)
        lib.seccomp_syscall_resolve_name.assert_any_call(b"socket")
        lib.seccomp_rule_add_array.assert_called_with(context, 0x50001, number, 0, None)
    else:
        lib.seccomp_load.assert_not_called()


def test_missing_symbols(linux: Mock, capsys: pytest.CaptureFixture[str]) -> None:
    with patch("ctypes.CDLL", return_value=object()):
        apply_restrictions(seccomp=True)
    missing = -errno.ENOSYS
    assert (
        capsys.readouterr().err
        == f"security: landlock_abi={missing} landlock={missing} seccomp={missing}\n"
    )


def test_invalid_abi(linux: Mock, capsys: pytest.CaptureFixture[str]) -> None:
    linux.syscall.side_effect = [0]
    with patch("ctypes.CDLL", return_value=linux):
        apply_restrictions()
    assert linux.syscall.call_count == 1
    error = -errno.EOPNOTSUPP
    assert capsys.readouterr().err == f"security: landlock_abi={error} landlock={error} seccomp=0\n"
