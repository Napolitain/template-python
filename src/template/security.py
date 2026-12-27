"""Optional Linux startup policy. Importing this module leaves the process unchanged."""

import ctypes as c
import errno
import os
import platform
import sys
from contextlib import suppress

# Linux x86-64 and AArch64 syscall numbers. The structure is the stable ABI prefix.
_CREATE_RULESET = 444
_RESTRICT_SELF = 446
_PR_SET_NO_NEW_PRIVS = 38
_RIGHTS = c.c_uint64 * 2
_ALLOW = 0x7FFF0000
_DENY = 0x50000 | errno.EPERM
_BLOCKED = (
    b"ptrace",
    b"bpf",
    b"perf_event_open",
    b"process_vm_readv",
    b"process_vm_writev",
    b"pidfd_getfd",
    b"socket",
    b"socketpair",
    b"connect",
    b"io_uring_setup",
    b"execve",
    b"execveat",
)


def _rights(abi: int) -> tuple[int, int]:
    # The first 13 filesystem rights, then REFER, TRUNCATE, IOCTL_DEV and RESOLVE_UNIX.
    bits = 13 + sum(abi >= version for version in (2, 3, 5, 9))
    # TCP bind and connect, then UDP bind and connect/send.
    network = 15 if abi >= 10 else 3 if abi >= 4 else 0
    return (1 << bits) - 1, network


def _landlock(libc: c.CDLL) -> tuple[int, int]:
    call = libc.syscall
    call.restype = c.c_long
    call.argtypes = (c.c_long,)
    abi = int(call(_CREATE_RULESET, None, 0, 1))
    if abi < 1:
        error = -c.get_errno() if abi else -errno.EOPNOTSUPP
        return error, error
    rules = _RIGHTS(*_rights(abi))
    size = 16 if abi >= 4 else 8
    fd = call(_CREATE_RULESET, rules, size, 0)
    if fd < 0:
        return abi, -c.get_errno()
    try:
        # Add path or port exceptions here before restricting the calling thread.
        libc.prctl.argtypes = (c.c_int, c.c_ulong, c.c_ulong, c.c_ulong, c.c_ulong)
        if libc.prctl(_PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) < 0 or call(_RESTRICT_SELF, fd, 0) < 0:
            return abi, -c.get_errno()
        return abi, 1
    finally:
        os.close(fd)


def _seccomp(lib: c.CDLL) -> int:
    ptr = c.c_void_p
    lib.seccomp_init.argtypes = (c.c_uint,)
    lib.seccomp_init.restype = ptr
    lib.seccomp_release.argtypes = (ptr,)
    lib.seccomp_release.restype = None
    lib.seccomp_syscall_resolve_name.argtypes = (c.c_char_p,)
    lib.seccomp_rule_add_array.argtypes = (ptr, c.c_uint, c.c_int, c.c_uint, ptr)
    lib.seccomp_load.argtypes = (ptr,)
    context = lib.seccomp_init(_ALLOW)
    if not context:
        return -errno.ENOMEM
    try:
        for name in _BLOCKED:
            number = lib.seccomp_syscall_resolve_name(name)
            if number == -1:
                return -errno.EINVAL
            if result := int(lib.seccomp_rule_add_array(context, _DENY, number, 0, None)):
                return result
        return int(lib.seccomp_load(context)) or 1
    finally:
        lib.seccomp_release(context)


def apply_restrictions(*, seccomp: bool = False) -> None:
    """Restrict the current thread and future children after imports, before workers.

    The example needs no new file access. Adapt it before use in a larger program.
    Once applied, permissions cannot be restored by the application.
    """
    if (
        sys.platform != "linux"
        or platform.machine() not in ("x86_64", "aarch64")
        or c.sizeof(c.c_void_p) != 8
    ):
        return

    # Load optional code before Landlock blocks new file opens.
    lib = None
    if seccomp:
        with suppress(OSError):
            lib = c.CDLL("libseccomp.so.2")
    try:
        abi, landlock = _landlock(c.CDLL(None, use_errno=True))
    except OSError, AttributeError:
        abi = landlock = -errno.ENOSYS
    status = -errno.ENOSYS if seccomp else 0
    if lib is not None:
        try:
            status = _seccomp(lib)
        except AttributeError:
            status = -errno.ENOSYS
    if os.getenv("TEMPLATE_SECURITY_DIAGNOSTICS") == "1":
        print(f"security: landlock_abi={abi} landlock={landlock} seccomp={status}", file=sys.stderr)
