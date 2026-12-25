"""UDP restart evidence and read-only menu observations. Only GrindLoop owns the pad."""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, replace
import math
import threading
import time

from core.finish_menu import button_row, replay_watermark
from core.start_guard import Frame


class LaunchProof:
    """Arm after an intentional launch action, never on arbitrary replay data."""
    def __init__(self, laps, car_id, field_size):
        self.laps, self.car_id, self.field_size = laps, car_id, field_size
        self.action = ""
        self.packet = None
        self.loading = self.changed = False
        self.clear()

    def clear(self):
        self.first = self.last = None
        self.samples = 0
        self.first_xy = None

    def arm(self, action, packet):
        self.action = action
        self.packet = packet.package_id if packet is not None else None
        self.loading = False
        self.changed = packet is None or not packet.car_on_track or packet.current_lap not in (0,1)
        self.clear()

    def matches(self, p):
        return (p.total_laps == self.laps and p.current_lap in (0,1)
                and not (self.car_id and p.car_id and self.car_id!=p.car_id)
                and not (self.field_size>0 and p.field_size>0 and self.field_size!=p.field_size))

    def feed(self, p, age, now):
        if not self.action or p is None or not 0 <= age <= .22 or p.is_paused:
            self.clear()
            return False
        if p.package_id == self.packet:
            if self.last is not None and now-self.last > .16:
                self.clear()
            return False
        self.packet = p.package_id
        if p.is_loading or not p.car_on_track:
            self.changed = True
            self.loading |= p.is_loading
            self.clear()
            return False
        if (not self.matches(p) or not p.in_gear or not math.isfinite(p.speed_kmh) or p.speed_kmh < 5):
            self.clear()
            return False
        # A Retry may go to the pre-race menu. Require a real transition before
        # treating it as a direct launch. Otherwise leave Start available.
        if not self.changed or (self.action == "retry" and not self.loading):
            return False
        if self.last is None or now-self.last > .16:
            self.clear()
            self.first, self.first_xy = now, (p.x,p.z)
        self.last = now
        self.samples += 1
        distance = math.hypot(p.x-self.first_xy[0],p.z-self.first_xy[1])
        return (self.samples >= 3 and now-self.first >= .095
                and .20 <= distance <= (now-self.first)*135+3)


@dataclass(frozen=True)
class Capture:
    seq: int
    at: float
    view: object
    row: str


@dataclass(frozen=True)
class Scan:
    at: float
    seq: int
    frame: Frame
    full: bool


class RestartMonitor:
    """A latest-frame slot for geometry, a separate worker for balance and OCR.

    Images are never queued behind OCR. A key press invalidates earlier visual
    decisions, but earlier receipt samples can still be used by the same race.
    """
    def __init__(self, reader):
        self.reader = reader
        self.lock = threading.Condition()
        self.closed = threading.Event()
        self.latest = None
        self.scans = deque(maxlen=12)
        self.full = False
        self._trust_until = self._after = 0.
        self._used = 0
        self._last_scan = None
        self._blocked = None
        self._row_expected = False
        self._last_recognized = 0.
        self._capture = threading.Thread(target=self._capture_loop, name="RestartCapture", daemon=True)
        self._ocr = threading.Thread(target=self._scan_loop, name="RestartScan", daemon=True)
        self._capture.start()
        self._ocr.start()

    def _capture_loop(self):
        seq = 0
        try:
            while not self.closed.is_set():
                seq += 1
                at = time.monotonic()
                try:
                    view = self.reader.capture()
                    if isinstance(view,Frame):
                        row = "error"
                    else:
                        row = button_row(view)
                        if row == "plain" and replay_watermark(view):
                            row = "watermark"
                except Exception as exc:
                    view = Frame("capture_error",detail=type(exc).__name__)
                    row = "error"
                with self.lock:
                    self.latest = Capture(seq,at if row!="error" else time.monotonic(),view,row)
                    self.lock.notify()
                self.closed.wait(.45 if row=="error" else .065)
        finally:
            self.reader.idle()

    def _scan_loop(self):
        prev = 0
        last_full = -1e6
        try:
            while not self.closed.is_set():
                with self.lock:
                    self.lock.wait_for(lambda: self.closed.is_set() or
                                       (self.latest and self.latest.seq!=prev))
                    if self.closed.is_set():
                        return
                    snap = self.latest
                    prev = snap.seq
                if snap.row == "error":
                    continue
                full = self.full and snap.at-last_full >= 1.2
                if full:
                    last_full = snap.at
                try:
                    frame = self.reader.inspect(snap.view, True, compact=not full)
                except Exception as exc:
                    frame = Frame("capture_error",detail=type(exc).__name__)
                with self.lock:
                    self.scans.append(Scan(snap.at, snap.seq, frame, full))
        finally:
            self.reader.engine.close()

    def hidden_player(self, now):
        with self.lock:
            snap=self.latest
            return (snap is not None and snap.at>=self._after and now-snap.at<.26
                    and snap.row in ("plain","watermark") and self._blocked is None
                    and now-self._last_recognized<.6)

    def clear_to_advance(self, now):
        with self.lock:
            snap = self.latest
            return (snap is not None and self._after <= snap.at and now-snap.at < .26
                    and snap.row=="plain" and self._blocked is None
                    and all(s.frame.state in ("result","reward") and s.frame.action=="cross"
                            for s in self.scans if s.at>=self._after))

    def invalidate(self, at, keep_row=False, expect_row=False):
        self._after = at
        self._row_expected = expect_row
        self._last_recognized = 0.
        self._last_scan = None
        # A directional move is safe to follow only within the same toolbar.
        self._trust_until = at+1.35 if keep_row else 0.

    def poll(self, now, pending):
        with self.lock:
            snap = self.latest
            scans = tuple(self.scans)
            self.scans.clear()
        for scan in scans:
            f = scan.frame
            if pending is not None and f.state!="capture_error":
                pending.observe(f.cash)
            if scan.at < self._after:
                continue
            if f.state in ("blocked","other"):
                self._blocked = f
            self._last_scan = scan
            self._last_recognized=scan.at
            if f.detail=="results_bar":
                self._trust_until = scan.at+2.
            elif f.state in ("blocked","other","confirm","hud","replay","start"):
                self._trust_until = 0.
        if self._blocked is not None:
            return self._blocked
        if snap is None or snap.at < self._after or now-snap.at>.48:
            return None
        scan = self._last_scan
        if snap.row=="error":
            if self._used==snap.seq:
                return None
            self._used=snap.seq
            return snap.view
        if scan and scan.frame.state=="capture_error":
            self._last_scan=None
            return scan.frame
        # Default Replay focus is a red exit plus the left white outline.
        # Only move right from this position. Never infer Cross from a timer.
        default_row=(self._row_expected and snap.row=="right")
        if ((default_row or (snap.row in ("right","left","cross") and now<=self._trust_until))
                and not (scan and scan.frame.state in ("confirm","hud","start","replay"))):
            if self._used==snap.seq:
                return None
            self._used=snap.seq
            return Frame("retry",snap.row,detail="results_bar")
        if not scan or now-scan.at > (1.65 if scan.full else .85):
            return None
        self._last_scan = None
        f=scan.frame
        if f.state in ("blocked","other","confirm","hud"):
            return f
        # Never reinterpret a fading toolbar or playback controls as Continue.
        if snap.row in ("right","left","cross","unclear"):
            return Frame("unknown",detail="toolbar_unclear")
        if snap.row=="player":
            if f.detail in ("replay_exit","replay_bar"):
                return f
            if f.state in ("result","reward","retry","start"):
                return Frame("unknown",detail="player_unclear")
            return Frame("unknown")
        if f.detail in ("results_bar","replay_exit","replay_bar"):
            return None
        if snap.row=="watermark" and f.state in ("wake","unknown","animation","replay"):
            return Frame("replay","circle",detail="watermark")
        if f.state=="replay" and f.action=="cross":
            return replace(f,action="circle")
        return f

    def close(self):
        self.closed.set()
        with self.lock:
            self.lock.notify_all()
