"""Clean up on a termination signal, as a shell adapter's EXIT trap did."""

from __future__ import annotations

import contextlib
import os
import signal
from collections.abc import Iterator
from types import FrameType

SIGNALS = (signal.SIGTERM, signal.SIGHUP, signal.SIGINT)


class Terminated(Exception):
    """A termination signal arrived while this run owns files to clean up."""

    def __init__(self, signum: int) -> None:
        super().__init__(signum)
        self.signum = signum


@contextlib.contextmanager
def terminate_by_exception() -> Iterator[None]:
    """Turn termination signals into ``Terminated`` so cleanup still runs."""

    def _raise(signum: int, _frame: FrameType | None) -> None:
        raise Terminated(signum)

    previous = {signum: signal.signal(signum, _raise) for signum in SIGNALS}
    try:
        yield
    finally:
        for signum, handler in previous.items():
            signal.signal(signum, handler)


def die_of(signum: int) -> None:
    """Die of the signal itself, as bash does after running its EXIT trap."""
    signal.signal(signum, signal.SIG_DFL)
    os.kill(os.getpid(), signum)
