"""Asynchronous read-only payout observer for GT7 AutoGrind V7.6.5.

Strictly isolated from restart control:
- Captures frames on a background thread solely to extract wallet/prize Cash values.
- Never influences menu navigation, state transitions, key timing, or abort decisions.
- Safe to disable, fail, or stall without affecting the UDP restart loop.
"""

from __future__ import annotations

from collections import deque
import threading
import time
from typing import Any

from core.ledger import Cash
from core.start_guard import Frame


class PayoutObserver:
    """Background OCR worker dedicated exclusively to asynchronous payout/wallet observation."""

    def __init__(self, reader: Any, interval_sec: float = 0.55) -> None:
        self.reader = reader
        self.interval_sec = max(0.35, float(interval_sec))
        self._lock = threading.Lock()
        self._closed = threading.Event()
        self._cash_queue: deque[Cash] = deque(maxlen=32)
        self._thread = threading.Thread(
            target=self._run, name="PayoutObserver", daemon=True
        )
        self._thread.start()

    def _run(self) -> None:
        try:
            while not self._closed.is_set():
                at = time.monotonic()
                try:
                    view = self.reader.capture()
                    if not isinstance(view, Frame):
                        frame = self.reader.inspect(view, True, compact=False)
                        if frame.state != "capture_error":
                            with self._lock:
                                self._cash_queue.append(frame.cash)
                except Exception:
                    pass
                elapsed = time.monotonic() - at
                wait = max(0.20, self.interval_sec - elapsed)
                self._closed.wait(wait)
        finally:
            try:
                self.reader.idle()
            except Exception:
                pass
            try:
                self.reader.engine.close()
            except Exception:
                pass

    def drain_cash(self, receipt: Any) -> bool:
        """Feed all queued Cash observations into receipt. Returns True if any sample arrived."""
        with self._lock:
            items = tuple(self._cash_queue)
            self._cash_queue.clear()
        if not items or receipt is None:
            return False
        for cash in items:
            receipt.observe(cash)
        return True

    @property
    def backend(self) -> str:
        return str(getattr(self.reader, "backend", ""))

    def close(self) -> None:
        self._closed.set()
        if self._thread.is_alive():
            self._thread.join(timeout=1.5)


# Backward-compatible alias for any external import
VisionObserver = PayoutObserver
