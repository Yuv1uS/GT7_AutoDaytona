"""Bounded per-packet diagnostics, never block the UDP receiver on disk."""
from datetime import datetime
import csv
import queue
import threading
import time


class DriveTrace:
    HEADER = ("sec","packet","lap","laps","kmh","on_track","paused","loading","in_gear",
              "gas_gt7","brake_gt7","yaw","state","phase","vision","menu","r2","steer","r3","last_ms","x","z","gear","rpm",
              "field_size","car_id","gas_level","gas_capacity","time_of_day_ms",
              "restart_state","restart_elapsed","last_menu_action","transition_reason","recovery_count")
    ROTATE = 120000

    def __init__(self, folder):
        self.folder = folder
        self.start = time.monotonic()
        self.frames = queue.Queue(maxsize=2048)
        self.stop = threading.Event()
        self.dropped = 0
        self.failed = False
        self.output = ("IDLE","待命","none","",0.,0.,0)
        self.restart_diag = ("",0.0,"","",0)
        self.worker = threading.Thread(target=self._write, daemon=True)
        self.worker.start()

    def record(self, sample):
        if self.stop.is_set() or self.failed:
            return
        try:
            self.frames.put_nowait((sample, self.output, self.restart_diag))
        except queue.Full:
            self.dropped += 1

    def _open(self):
        self.folder.mkdir(parents=True, exist_ok=True)
        target = self.folder / datetime.now().strftime("Drive_%Y%m%d_%H%M%S_%f.csv")
        # Keep only our own rotating files in this release's dedicated folder.
        for old in sorted(self.folder.glob("Drive_????????_??????_??????.csv"))[:-5]:
            try:
                old.unlink()
            except OSError:
                pass
        return target.open("x", encoding="utf-8-sig", newline="")

    def _write(self):
        f = None
        count = 0
        try:
            while not self.stop.is_set() or not self.frames.empty():
                try:
                    p, output, rdiag = self.frames.get(timeout=.25)
                except queue.Empty:
                    if f:
                        f.flush()
                    continue
                if count % self.ROTATE == 0:
                    if f:
                        f.close()
                    f = self._open()
                    writer = csv.writer(f)
                    writer.writerow(self.HEADER)
                writer.writerow((round(p.timestamp-self.start,3),p.package_id,p.current_lap,p.total_laps,
                    round(p.speed_kmh,2),int(p.car_on_track),int(p.is_paused),int(p.is_loading),
                    int(p.in_gear),round(p.accelerator,3),round(p.brake,3),round(p.yaw_rate,4),*output,
                    p.last_ms, round(p.x,3), round(p.z,3), p.gear, round(p.rpm),
                    p.field_size, p.car_id, round(p.gas_level,3), round(p.gas_capacity,3), p.time_of_day_ms,
                    *rdiag))
                count += 1
                if count % 30 == 0:
                    f.flush()
        except OSError:
            self.failed = True
        finally:
            if f:
                f.close()

    def close(self):
        self.stop.set()
        self.worker.join(1.0)

