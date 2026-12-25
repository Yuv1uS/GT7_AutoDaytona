"""Lossless 60Hz GT7 UDP telemetry recorder to JSONL."""

from __future__ import annotations

import datetime
import json
import threading
import time
from pathlib import Path
from typing import Any, IO

from core.paths import get_app_dir
from core.telemetry import TelemetrySample


class TelemetryRecorder:
    """Thread-safe 60Hz UDP telemetry recorder."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._fp: IO[str] | None = None
        self._path: Path | None = None
        self._count = 0
        self._started_at = 0.0
        self._last_pkg: int | None = None
        self._min_lap: int | None = None
        self._max_lap: int | None = None

    @property
    def is_recording(self) -> bool:
        with self._lock:
            return self._fp is not None

    @property
    def frame_count(self) -> int:
        with self._lock:
            return self._count

    @property
    def file_path(self) -> Path | None:
        with self._lock:
            return self._path

    def start(self, base_dir: Path | None = None) -> Path:
        with self._lock:
            if self._fp is not None:
                assert self._path is not None
                return self._path
            rec_dir = (base_dir or get_app_dir()) / "recordings"
            rec_dir.mkdir(parents=True, exist_ok=True)
            stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
            path = rec_dir / f"udp_{stamp}.jsonl"
            self._fp = path.open("w", encoding="utf-8")
            self._path = path
            self._count = 0
            self._started_at = time.monotonic()
            self._last_pkg = None
            self._min_lap = None
            self._max_lap = None
            return path

    def record(self, sample: TelemetrySample) -> None:
        with self._lock:
            if self._fp is None:
                return
            if self._last_pkg is not None and sample.package_id == self._last_pkg:
                return
            self._last_pkg = sample.package_id
            now = time.monotonic()
            row = {
                "t": round(max(0.0, now - self._started_at), 3),
                "pkg": sample.package_id,
                "lap": sample.current_lap,
                "laps": sample.total_laps,
                "spd": round(sample.speed_kmh, 2),
                "rpm": round(sample.rpm, 1),
                "gear": sample.gear,
                "acc": round(sample.accelerator, 3),
                "brk": round(sample.brake, 3),
                "on": sample.car_on_track,
                "load": sample.is_loading,
                "pause": sample.is_paused,
                "x": round(sample.x, 2),
                "z": round(sample.z, 2),
                "yaw": round(sample.yaw_rate, 4),
                "last_ms": sample.last_ms,
            }
            self._fp.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")
            self._count += 1
            if self._min_lap is None or sample.current_lap < self._min_lap:
                self._min_lap = sample.current_lap
            if self._max_lap is None or sample.current_lap > self._max_lap:
                self._max_lap = sample.current_lap
            if self._count % 30 == 0:
                self._fp.flush()

    def stop(self) -> dict[str, Any]:
        with self._lock:
            fp = self._fp
            path = self._path
            count = self._count
            dur = max(0.0, time.monotonic() - self._started_at) if self._started_at else 0.0
            min_lap = self._min_lap
            max_lap = self._max_lap
            self._fp = None
            self._path = None
            self._last_pkg = None
        if fp is not None:
            try:
                fp.flush()
            finally:
                fp.close()
        return {
            "path": str(path) if path is not None else "",
            "count": count,
            "duration_sec": round(dur, 1),
            "min_lap": min_lap,
            "max_lap": max_lap,
        }
