"""Run in a disposable Linux process, with optional --seccomp and libseccomp.so.2."""

import ctypes
import errno
import socket
import sys
from pathlib import Path

from template.security import apply_restrictions


def check() -> None:
    abi = int(ctypes.CDLL(None).syscall(444, None, 0, 1))
    optional = "--seccomp" in sys.argv
    path = Path("pyproject.toml")
    with path.open("rb") as inherited:
        apply_restrictions(seccomp=optional)
        assert inherited.read(1)
    try:
        path.read_bytes()
    except PermissionError as error:
        assert abi >= 1 and error.errno == errno.EACCES
    else:
        assert abi < 1

    for kind, minimum in ((socket.SOCK_STREAM, 4), (socket.SOCK_DGRAM, 10)):
        try:
            with socket.socket(type=kind) as sock:
                assert not optional
                sock.bind(("127.0.0.1", 0))
        except PermissionError as error:
            if optional:
                assert error.errno == errno.EPERM
            else:
                assert abi >= minimum and error.errno == errno.EACCES
        else:
            assert abi < minimum


if __name__ == "__main__":
    check()
