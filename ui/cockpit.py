"""Right-stage AMG F1 live telemetry cockpit (Auto-License V9.15 architecture)."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF, QRadialGradient
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QVBoxLayout,
    QWidget,
)

from core.telemetry import TelemetrySample


class FsmStrip(QFrame):
    """Top UDP FSM progress rail with 3px Petronas bar and full square right edge."""

    STEPS = ("RACING", "RACE_RESULT", "REPLAY", "POST_RACE", "PRE_RACE", "WAIT_LAUNCH")

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedHeight(42)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 7, 12, 7)
        lay.setSpacing(8)

        tag = QLabel("UDP FSM")
        tag.setStyleSheet("color:#00F5D0;font:bold 9.5pt 'Chakra Petch';")
        lay.addWidget(tag, 0, Qt.AlignmentFlag.AlignVCenter)

        self._step_labels: dict[str, QLabel] = {}
        for idx, name in enumerate(self.STEPS):
            if idx > 0:
                sep = QLabel("/")
                sep.setStyleSheet("color:#444444;font:9pt 'Chakra Petch';")
                lay.addWidget(sep, 0, Qt.AlignmentFlag.AlignVCenter)
            lbl = QLabel(name)
            lbl.setStyleSheet("color:#888888;font:600 8.5pt 'Chakra Petch';")
            self._step_labels[name] = lbl
            lay.addWidget(lbl, 0, Qt.AlignmentFlag.AlignVCenter)

        lay.addStretch()

        self.phase_pill = QLabel("IDLE")
        self.phase_pill.setFixedHeight(24)
        self.phase_pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.phase_pill.setStyleSheet(
            "background:#0B2321;color:#00F5D0;border:1px solid #164642;border-radius:12px;"
            "padding:0 12px;font:bold 8.5pt 'Chakra Petch';"
        )
        lay.addWidget(self.phase_pill, 0, Qt.AlignmentFlag.AlignVCenter)

    def paintEvent(self, event: Any) -> None:
        w, h = self.width(), self.height()
        p = QPainter(self)
        p.fillRect(0, 0, w, h, QColor("#221F1C"))
        p.fillRect(0, 0, 3, h, QColor("#00F5D0"))
        p.end()

    def set_stage(self, active_step: str, phase_text: str) -> None:
        self.phase_pill.setText(phase_text or "IDLE")
        idx_active = self.STEPS.index(active_step) if active_step in self.STEPS else -1
        for i, name in enumerate(self.STEPS):
            lbl = self._step_labels[name]
            if i == idx_active:
                lbl.setStyleSheet("color:#00F5D0;font:bold 8.5pt 'Chakra Petch';")
            elif idx_active >= 0 and i < idx_active:
                lbl.setStyleSheet("color:#FFFFFF;font:600 8.5pt 'Chakra Petch';")
            else:
                lbl.setStyleSheet("color:#777777;font:600 8.5pt 'Chakra Petch';")


class TrackStage(QFrame):
    """Deep teal radial Daytona XZ live map with bottom-right chamfer."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumHeight(210)
        self.pts: list[tuple[float, float]] = []
        self._lap_txt = "LAP 0 / 0"
        self._field_txt = "Field: --"

        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 10, 14, 10)
        lay.setSpacing(0)

        head = QHBoxLayout()
        self.title_lbl = QLabel("DAYTONA TRI-OVAL   /   LAP 0 / 0")
        self.title_lbl.setStyleSheet("color:#00F5D0;font:bold 9pt 'Chakra Petch';letter-spacing:1.2px;")
        head.addWidget(self.title_lbl)
        head.addStretch()

        self.flag_track = self._make_flag("ON TRACK")
        self.flag_loading = self._make_flag("LOADING")
        self.flag_paused = self._make_flag("PAUSED")
        for f in (self.flag_track, self.flag_loading, self.flag_paused):
            head.addWidget(f)
        lay.addLayout(head)
        lay.addStretch()

    def _make_flag(self, text: str) -> QLabel:
        lbl = QLabel(text)
        lbl.setObjectName("FlagChip")
        lbl.setProperty("active", "false")
        lbl.setProperty("warn", "false")
        return lbl

    def set_flags(self, on_track: bool, loading: bool, paused: bool) -> None:
        for lbl, act, warn in (
            (self.flag_track, on_track, False),
            (self.flag_loading, loading, True),
            (self.flag_paused, paused, True),
        ):
            lbl.setProperty("active", "true" if act and not warn else "false")
            lbl.setProperty("warn", "true" if act and warn else "false")
            lbl.style().unpolish(lbl)
            lbl.style().polish(lbl)

    def clear(self) -> None:
        if self.pts:
            self.pts = []
            self.update()

    def update_info(self, lap: int, total: int, field_size: int) -> None:
        self._lap_txt = f"LAP {max(0, lap)} / {max(0, total)}"
        self._field_txt = f"Field: {field_size}" if field_size > 0 else "Field: --"
        self.title_lbl.setText(f"DAYTONA TRI-OVAL   /   {self._lap_txt}")

    def paintEvent(self, event: Any) -> None:
        w, h = self.width(), self.height()
        c = 18
        poly = QPolygonF([
            QPointF(0, 0),
            QPointF(w, 0),
            QPointF(w, h - c),
            QPointF(w - c, h),
            QPointF(0, h),
        ])
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        grad = QRadialGradient(w * 0.5, h * 0.5, max(w, h) * 0.65)
        grad.setColorAt(0.0, QColor("#0E2A28"))
        grad.setColorAt(0.7, QColor("#070909"))
        grad.setColorAt(1.0, QColor("#050606"))
        p.setBrush(grad)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawPolygon(poly)

        if len(self.pts) > 2:
            xs, zs = zip(*self.pts)
            x0, z0 = min(xs), min(zs)
            dx, dz = max(xs) - x0, max(zs) - z0
            scale = min((w - 56) / max(1.0, dx), (h - 86) / max(1.0, dz))

            def to_pt(a: float, b: float) -> QPointF:
                return QPointF(
                    w * 0.5 + (a - x0 - dx * 0.5) * scale,
                    h * 0.53 + (b - z0 - dz * 0.5) * scale,
                )

            poly_track = QPolygonF([to_pt(*v) for v in self.pts])
            p.setPen(QPen(QColor(0, 245, 208, 48), 8.0))
            p.drawPolyline(poly_track)
            p.setPen(QPen(QColor("#00F5D0"), 2.0))
            p.drawPolyline(poly_track)
            cur = to_pt(*self.pts[-1])
            p.setBrush(QColor("#29FF54"))
            p.setPen(QPen(QColor("#FFFFFF"), 1.5))
            p.drawEllipse(cur, 5.5, 5.5)
        else:
            p.setPen(QColor("#556666"))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "WAITING FOR PS5 TELEMETRY (XZ)")
        p.end()


class TelemetryCockpit(QWidget):
    """Complete right-hand live stage: FSM Strip + Track Map + 4-Col Metrics + 3 Live Meters."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)

        self.fsm_strip = FsmStrip()
        lay.addWidget(self.fsm_strip)

        self.track = TrackStage()
        lay.addWidget(self.track, 1)

        # 4-Column Fixed-Width Metrics (zero cascading borders, zero layout jitter)
        metrics_grid = QGridLayout()
        metrics_grid.setContentsMargins(0, 4, 0, 4)
        metrics_grid.setHorizontalSpacing(14)
        metrics_grid.setVerticalSpacing(0)

        self.speed_val, self.speed_unit = self._make_metric(metrics_grid, 0, "SPEED", "0", "km/h")
        self.gear_val, self.rpm_unit = self._make_metric(metrics_grid, 1, "GEAR / RPM", "N", "0 RPM", accent=True)
        self.lap_time_val, self.lap_time_unit = self._make_metric(metrics_grid, 2, "LAST LAP", "—", "sec")
        self.steer_val, self.nos_unit = self._make_metric(metrics_grid, 3, "STEER / NOS", "—", "R3 OFF", accent=True)
        for col in range(4):
            metrics_grid.setColumnStretch(col, 1)
        lay.addLayout(metrics_grid)

        # Hairline divider
        div = QFrame()
        div.setObjectName("Hairline")
        div.setFixedHeight(1)
        lay.addWidget(div)

        # 3-Column Live 5px Meters
        meters_row = QHBoxLayout()
        meters_row.setSpacing(14)
        self.gas_lbl, self.gas_bar = self._make_meter(meters_row, "THROTTLE R2 / GT7", "0% / —", live=True)
        self.lap_pct_lbl, self.lap_bar = self._make_meter(meters_row, "LAP PROGRESS", "0%", live=False)
        self.rpm_pct_lbl, self.rpm_bar = self._make_meter(meters_row, "RPM BAND", "0%", live=False)
        self.rpm_bar.setRange(0, 10000)
        lay.addLayout(meters_row)

    def _make_metric(
        self,
        grid: QGridLayout,
        col: int,
        label: str,
        initial: str,
        unit: str,
        *,
        accent: bool = False,
    ) -> tuple[QLabel, QLabel]:
        box = QWidget()
        box.setStyleSheet("background: transparent;")
        v = QVBoxLayout(box)
        v.setContentsMargins(2, 2, 2, 2)
        v.setSpacing(2)
        lbl = QLabel(label)
        lbl.setObjectName("MetricLabel")
        v.addWidget(lbl)

        val_row = QHBoxLayout()
        val_row.setContentsMargins(0, 0, 0, 0)
        val_row.setSpacing(6)
        val = QLabel(initial)
        val.setObjectName("MetricValAccent" if accent else "MetricVal")
        u = QLabel(unit)
        u.setObjectName("MetricUnit")
        u.setAlignment(Qt.AlignmentFlag.AlignBottom)
        u.setContentsMargins(0, 0, 0, 2)
        val_row.addWidget(val)
        val_row.addWidget(u)
        val_row.addStretch()
        v.addLayout(val_row)
        grid.addWidget(box, 0, col)
        return val, u

    def _make_meter(
        self,
        parent_lay: QHBoxLayout,
        title: str,
        initial: str,
        *,
        live: bool = False,
    ) -> tuple[QLabel, QProgressBar]:
        col = QVBoxLayout()
        col.setSpacing(4)
        top = QHBoxLayout()
        t = QLabel(title)
        t.setObjectName("MetricLabel")
        val = QLabel(initial)
        val.setStyleSheet("color:#FFFFFF;font:bold 8.5pt 'Chakra Petch';")
        top.addWidget(t)
        top.addStretch()
        top.addWidget(val)
        col.addLayout(top)

        bar = QProgressBar()
        if live:
            bar.setObjectName("LiveBar")
        bar.setRange(0, 100)
        bar.setValue(0)
        bar.setTextVisible(False)
        bar.setFixedHeight(5)
        col.addWidget(bar)
        parent_lay.addLayout(col, 1)
        return val, bar

    def clear_telemetry(self) -> None:
        self.speed_val.setText("0")
        self.gear_val.setText("N")
        self.rpm_unit.setText("0 RPM")
        self.rpm_bar.setValue(0)
        self.rpm_pct_lbl.setText("0%")
        self.lap_bar.setValue(0)
        self.lap_pct_lbl.setText("0%")
        self.track.set_flags(False, False, False)
        self.track.update_info(0, 0, 0)

    def update_sample(self, sample: TelemetrySample | None) -> None:
        if sample is None:
            self.clear_telemetry()
            return
        self.speed_val.setText(f"{int(round(sample.speed_kmh))}")
        if sample.gear == 0:
            gear_txt = "R"
        elif not sample.in_gear:
            gear_txt = "N"
        else:
            gear_txt = str(sample.gear)
        self.gear_val.setText(gear_txt)

        rpm_int = max(0, int(round(sample.rpm)))
        self.rpm_unit.setText(f"{rpm_int:,} RPM")
        self.rpm_bar.setValue(min(10000, rpm_int))
        self.rpm_pct_lbl.setText(f"{min(100, int(round(rpm_int / 100.0)))}%")

        cur_lap = max(0, sample.current_lap)
        tot_lap = max(0, sample.total_laps)
        pct = min(100, int(round((cur_lap / tot_lap) * 100))) if tot_lap > 0 else 0
        self.lap_pct_lbl.setText(f"{pct}%")
        self.lap_bar.setValue(pct)

        self.track.set_flags(sample.car_on_track, sample.is_loading, sample.is_paused)
        self.track.update_info(cur_lap, tot_lap, sample.field_size)
        if sample.car_on_track:
            pt = (sample.x, sample.z)
            if not self.track.pts or sum((a - b) ** 2 for a, b in zip(self.track.pts[-1], pt)) > 64:
                self.track.pts = self.track.pts[-650:] + [pt]
                self.track.update()
