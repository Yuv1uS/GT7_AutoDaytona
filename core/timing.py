"""Predict a phase boundary from a previous lap's measured yaw and position."""
from collections import deque
from math import hypot, isfinite


class PhaseTiming:
    def __init__(self):
        self.lap = None
        self.valid = False
        self.origin = self.previous = None
        self.raw = False
        self.distance = 0.
        self.changes = []
        self.reference = []
        self.lock = 0.
        self.expected = None
        self.message = ""
        self.progress = deque(maxlen=4)
        self.last_hit = None

    def invalidate(self):
        self.valid = False
        self.lock = 0.
        self.expected = None

    def _finish(self, position):
        if not self.valid or not self.origin or hypot(position[0]-self.origin[0], position[1]-self.origin[1]) > 35:
            return
        # Ignore brief yaw spikes that flipped back within a short distance.
        marks = []
        for i, event in enumerate(self.changes):
            s = event[0]
            before = self.changes[i-1][0] if i else 0.
            after = self.changes[i+1][0] if i+1<len(self.changes) else self.distance
            if min(s-before, after-s) >= 18:
                marks.append(event)
        if marks:
            self.reference = marks
            self.message = f"[Timing] 第 {self.lap} 圈参考已更新，{len(marks)} 个稳定切换点"

    def observe(self, p, yaw, enter, leave, dt):
        self.message = ""
        if p.current_lap < 1:
            return
        pos = (p.x, p.z)
        if not all(isfinite(v) for v in (*pos, p.speed_kmh)) or p.is_loading or p.is_paused:
            self.invalidate()
            return
        if self.lap != p.current_lap:
            if self.lap is not None and self.lap+1 == p.current_lap:
                self._finish(pos)
            self.lap = p.current_lap
            self.origin = self.previous = pos
            self.distance = self.lock = 0.
            self.progress.clear()
            self.changes = []
            self.last_hit = self.expected = None
            self.valid = True
            self.raw = yaw >= enter
        dx, dz = pos[0]-self.previous[0], pos[1]-self.previous[1]
        step = hypot(dx, dz)
        self.previous = pos
        if step > max(14., p.speed_kmh/3.6*dt*2.2+4.) or p.speed_kmh < 30:
            self.invalidate()
        self.distance += step
        self.progress.append(pos)
        target = yaw > leave if self.raw else yaw >= enter
        if target != self.raw:
            self.raw = target
            ax, az = pos[0]-self.progress[0][0], pos[1]-self.progress[0][1]
            norm = hypot(ax,az)
            if norm >= .5:
                self.changes.append((self.distance, target, *pos, ax/norm, az/norm))
        self.lock = max(0., self.lock-dt)
        if self.expected == self.raw or self.lock <= 0:
            self.expected = None

    def predict(self, p, corner, delay_ms, dt):
        if delay_ms >= 0 or not self.valid or not self.reference or p.current_lap != self.lap:
            return False
        if self.raw != corner or self.expected is not None or len(self.progress)<2:
            return False
        dx, dz = p.x-self.progress[0][0], p.z-self.progress[0][1]
        norm = hypot(dx, dz)
        if norm < .5:
            return False
        speed = p.speed_kmh/3.6
        horizon = speed * (-delay_ms/1000 + dt*.5)
        for s, target, x, z, ux, uz in self.reference:
            if target == corner or s == self.last_hit or (ux*dx+uz*dz)/norm < .88:
                continue
            ahead = (x-p.x)*ux + (z-p.z)*uz
            lateral = abs((x-p.x)*uz - (z-p.z)*ux)
            if 0 < ahead <= horizon and lateral < 12 and abs(self.distance+ahead-s)<55:
                self.last_hit = s
                self.expected = target
                self.lock = ahead/speed + .20
                self.message = f"[Timing] {'弯道' if target else '直道'}提前接管，预计提前 {ahead/speed*1000:.0f} ms"
                return True
        return False
