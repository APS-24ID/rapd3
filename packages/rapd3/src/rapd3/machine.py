"""The machine a program runs on, as it says it: its name, address and system."""

import platform
import socket

# Reserved for documentation: nothing is there, and asking the way sends nothing.
NOWHERE = "192.0.2.1"
LOOPBACK = ("127.", "0.")


def system() -> str:
    """The operating system by its own name, and the processor's kind."""
    name = f"{platform.system()} {platform.release()}"
    if platform.system() == "Darwin":
        name = f"macOS {platform.mac_ver()[0]}"
    else:
        try:
            said = platform.freedesktop_os_release()
            name = f"{said['NAME']} {said.get('VERSION_ID', '')}".strip()
        except (OSError, KeyError):
            pass
    return f"{name}, {platform.machine()}"


def address(toward: str | None = None) -> str | None:
    """This machine's address as `toward` sees it, for one with several; without it, on
    the network its other traffic takes. None if it has only its own."""
    for host in (toward, NOWHERE):
        if not host:
            continue
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.connect((host, 9))  # chooses the way; a datagram socket sends nothing yet
                found = s.getsockname()[0]
        except OSError:
            continue
        if not found.startswith(LOOPBACK):
            return found
    return None


def here(toward: str | None = None) -> dict[str, str | None]:
    return {
        "host": socket.gethostname().split(".")[0],
        "address": address(toward),
        "system": system(),
    }


def first_host(bus) -> str | None:
    """Where a message layer is, to say `toward`; None for a local one."""
    hosts = getattr(getattr(bus, "address", None), "hosts", None)
    return hosts[0][0] if hosts else None
