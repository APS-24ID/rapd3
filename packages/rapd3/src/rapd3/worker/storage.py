"""Whether a worker can read the storage it was given, asked again as it runs.

A worker started at boot may be up before its images are mounted, and macOS may refuse
a service a network drive (ADR 0026). It then says so instead of failing jobs.
"""

import errno
import os
import sys
import threading


def _look(mount: str) -> str | None:
    try:
        with os.scandir(mount) as entries:
            # A folder that nothing is mounted on is there, and empty.
            return None if next(entries, None) is not None else f"{mount} is empty: not mounted?"
    except OSError as error:
        why = f"{mount}: {error.strerror or error}"
        if sys.platform == "darwin" and error.errno == errno.EPERM:
            why += (
                "; macOS refuses it, so allow Full Disk Access to "
                f"{os.path.realpath(sys.executable)} in System Settings, Privacy & Security"
            )
        return why


class Storage:
    """The mounts a worker reads by name, and why it cannot read those it cannot."""

    def __init__(self, mounts: dict[str, str], *, wait_s: float = 10.0):
        self.mounts, self.wait_s = mounts, wait_s
        self.unread: dict[str, str] = {}
        self._looking: dict[str, threading.Thread] = {}

    def look(self) -> bool:
        """Look at each mount now; whether what can be read changed. One that does not
        answer, as a network drive whose server is gone, is not waited for longer than
        `wait_s`, nor asked again until it has answered."""
        unread = {}
        for name, mount in self.mounts.items():
            thread, answer = self._looking.get(name), []
            if thread is None or not thread.is_alive():
                thread = threading.Thread(
                    target=lambda m=mount, a=answer: a.append(_look(m)), daemon=True
                )
                self._looking[name] = thread
                thread.start()
                thread.join(self.wait_s)
            why = answer[0] if answer else f"{mount} does not answer"
            if why:
                unread[name] = why
        changed = set(unread) != set(self.unread)
        self.unread = unread
        return changed

    @property
    def read(self) -> dict[str, str]:
        return {name: mount for name, mount in self.mounts.items() if name not in self.unread}
