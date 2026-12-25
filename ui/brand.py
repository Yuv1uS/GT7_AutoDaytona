"""Strict Mercedes-AMG PETRONAS F1 visual spec for GT7 AutoGrind V7.7.0."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PySide6.QtCore import QPointF, Qt, Signal
from PySide6.QtGui import QColor, QFontDatabase, QLinearGradient, QPainter, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

AMG_FONT = "Chakra Petch"


def load_amg_fonts() -> str:
    """Register bundled Chakra Petch (SIL OFL 1.1) fonts."""
    fonts_dir = Path(__file__).resolve().parents[1] / "assets" / "fonts"
    loaded_family = AMG_FONT
    if fonts_dir.is_dir():
        for ttf in sorted(fonts_dir.glob("*.ttf")):
            fid = QFontDatabase.addApplicationFont(str(ttf))
            if fid >= 0:
                fams = QFontDatabase.applicationFontFamilies(fid)
                if fams and loaded_family == AMG_FONT:
                    loaded_family = fams[0]
    return loaded_family


STYLE = """
QWidget {
    background: #000000;
    color: #FFFFFF;
    font: 10pt "Chakra Petch";
}
QLabel, QCheckBox, QSizeGrip {
    background: transparent;
}
QFrame#TopAccentBar {
    background: #00F5D0;
    border: none;
}
QFrame#BrandSep {
    background: #333333;
    border: none;
}
QLabel#BrandTitle {
    color: #FFFFFF;
    font: bold 15pt "Chakra Petch";
    letter-spacing: -0.5px;
}
QLabel#UdpLamp {
    color: #B8B8B8;
    background: transparent;
    font: 600 9pt "Chakra Petch";
    padding: 0 6px;
}
QLabel#UdpLamp[connected=true] {
    color: #29FF54;
}
QPushButton#WinBtn, QPushButton#WinClose {
    background: transparent;
    color: #B8B8B8;
    border: none;
    border-radius: 5px;
    font: 13pt "Segoe UI Symbol";
    padding: 0;
}
QPushButton#WinBtn:hover {
    background: #242424;
    color: #FFFFFF;
}
QPushButton#WinClose:hover {
    background: #AE3434;
    color: #FFFFFF;
}

/* Sidebar underline tabs */
QPushButton#SideTab {
    background: transparent;
    color: #B8B8B8;
    border: none;
    border-bottom: 3px solid transparent;
    border-radius: 0;
    padding: 0 2px 9px 2px;
    font: 600 11pt "Chakra Petch";
}
QPushButton#SideTab:hover {
    color: #00F5D0;
}
QPushButton#SideTab[active=true] {
    color: #00F5D0;
    border-bottom: 3px solid #00F5D0;
}
QFrame#TabDivider {
    background: #333333;
    border: none;
}
QFrame#Hairline {
    background: #262626;
    border: none;
}

/* Hairline labels & headings */
QLabel#SecTitle {
    color: #D4D4D4;
    font: bold 8.5pt "Chakra Petch";
    letter-spacing: 1.4px;
}
QLabel#SecHint {
    color: #848484;
    font: 8pt "Chakra Petch";
}
QLabel#FieldLabel {
    color: #B8B8B8;
    font: 8.5pt "Chakra Petch";
    letter-spacing: 0.8px;
}
QLabel#SliderVal {
    color: #00F5D0;
    font: bold 9.5pt "Chakra Petch";
}

/* Inputs */
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox {
    background: #040505;
    color: #FFFFFF;
    border: 1px solid #303030;
    border-radius: 5px;
    padding: 4px 8px;
    min-height: 24px;
    font: 9.5pt "Chakra Petch";
    selection-background-color: #007A76;
}
QLineEdit:hover, QSpinBox:hover, QDoubleSpinBox:hover, QComboBox:hover,
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {
    border: 1px solid #00F5D0;
}
QComboBox::drop-down {
    border: none;
    width: 20px;
}
QPlainTextEdit {
    background: #050606;
    color: #C8D1D9;
    border: 1px solid #242424;
    border-radius: 4px;
    padding: 6px;
    font: 8pt "Consolas";
}

/* Buttons */
QPushButton {
    background: #1C1C1C;
    color: #FFFFFF;
    border: 1px solid #2C2C2C;
    border-radius: 5px;
    padding: 7px 12px;
    font: 500 9.5pt "Chakra Petch";
}
QPushButton:hover {
    background: #2A2A2A;
    border-color: #00F5D0;
    color: #00F5D0;
}
QPushButton:pressed {
    background: #007A76;
    color: #FFFFFF;
}
QPushButton:disabled {
    color: #555555;
    background: #101010;
    border-color: #1E1E1E;
}
QPushButton#go {
    background: #00F5D0;
    color: #000000;
    font: bold 10.5pt "Chakra Petch";
    border: none;
    border-radius: 5px;
}
QPushButton#go:hover {
    background: #00A39E;
    color: #000000;
}
QPushButton#go[running=true] {
    background: #FF5C5C;
    color: #000000;
}
QPushButton#go[running=true]:hover {
    background: #D94848;
    color: #000000;
}
QPushButton#AccBtn {
    background: transparent;
    color: #EEEEEE;
    text-align: left;
    padding: 6px 0;
    font: bold 9.5pt "Chakra Petch";
    border: none;
}
QPushButton#AccBtn:hover {
    color: #00F5D0;
    background: transparent;
}
QPushButton#SumBtn {
    background: #1C1C1C;
    color: #FFFFFF;
    border: 1px solid #2C2C2C;
    border-radius: 5px;
    padding: 7px 12px;
    font: 500 9.5pt "Chakra Petch";
}
QPushButton#SumBtn:hover {
    background: #2A2A2A;
    border-color: #00F5D0;
    color: #00F5D0;
}
QPushButton#SumBtn[active=true] {
    background: #0B2321;
    color: #00F5D0;
    border: 1px solid #00F5D0;
}

/* Toggle chip checkbox */
QCheckBox#ToggleChip {
    background: #0B0B0B;
    border: 1px solid #303030;
    border-radius: 5px;
    padding: 6px 10px;
    color: #B8B8B8;
    font: 9pt "Chakra Petch";
    spacing: 8px;
}
QCheckBox#ToggleChip:hover {
    border-color: #555555;
    color: #FFFFFF;
}
QCheckBox#ToggleChip:checked {
    background: #0B2321;
    border-color: #00F5D0;
    color: #FFFFFF;
}
QCheckBox#ToggleChip::indicator {
    width: 8px;
    height: 8px;
    border-radius: 4px;
    background: #555555;
    border: none;
}
QCheckBox#ToggleChip::indicator:checked {
    background: #00F5D0;
}

/* Sliders & Progress Bars */
QSlider::groove:horizontal {
    height: 4px;
    background: #333333;
    border-radius: 2px;
}
QSlider::sub-page:horizontal {
    background: #00F5D0;
    border-radius: 2px;
}
QSlider::handle:horizontal {
    background: #00F5D0;
    width: 14px;
    height: 14px;
    margin: -5px 0;
    border-radius: 7px;
}
QProgressBar {
    background: #2A2A2A;
    border: none;
    border-radius: 2px;
    height: 5px;
}
QProgressBar::chunk {
    background: #00F5D0;
    border-radius: 2px;
}
QProgressBar#LiveBar::chunk {
    background: #29FF54;
    border-radius: 2px;
}

/* Balanced Metrics & Summary (aligned to Unity Sans scale) */
QLabel#MetricLabel {
    color: #999999;
    font: 7.5pt "Chakra Petch";
    letter-spacing: 1.4px;
}
QLabel#MetricVal {
    color: #FFFFFF;
    font: bold 16pt "Chakra Petch";
}
QLabel#MetricValAccent {
    color: #00F5D0;
    font: bold 16pt "Chakra Petch";
}
QLabel#MetricUnit {
    color: #999999;
    font: 8.5pt "Chakra Petch";
}
QLabel#FlagChip {
    background: rgba(51, 51, 51, 160);
    color: #888888;
    border-radius: 10px;
    padding: 3px 9px;
    font: bold 7.5pt "Chakra Petch";
    letter-spacing: 1px;
}
QLabel#FlagChip[active=true] {
    background: #29FF54;
    color: #000000;
}
QLabel#FlagChip[warn=true] {
    background: #FFD700;
    color: #000000;
}
QLabel#SumTag {
    color: #00F5D0;
    font: bold 9.5pt "Chakra Petch";
}
QLabel#SumLabel {
    color: #999999;
    font: 8.5pt "Chakra Petch";
    letter-spacing: 0.8px;
}
QLabel#SumVal {
    color: #FFFFFF;
    font: bold 9.5pt "Chakra Petch";
}
QLabel#SumValAccent {
    color: #00F5D0;
    font: bold 9.5pt "Chakra Petch";
}
QLabel#SumValLive {
    color: #29FF54;
    font: bold 9.5pt "Chakra Petch";
}
QScrollArea, QScrollArea > QWidget, QScrollArea > QWidget > QWidget {
    border: none;
    background: transparent;
}
QScrollBar:vertical {
    width: 0px;
    background: transparent;
}
/* V7.7 Compact Stepper, Bipolar Bar, Segmented Bar, Preset Chips & Log Filters */
QFrame#StepBox {
    background: #060606;
    border: 1px solid #2C2C2C;
    border-radius: 4px;
}
QFrame#StepBox:hover {
    border-color: #444444;
}
QPushButton#StepBtn {
    background: transparent;
    color: #B8B8B8;
    border: none;
    border-radius: 0px;
    padding: 0;
    font: bold 11pt "Chakra Petch";
}
QPushButton#StepBtn:hover {
    background: #1A1A1A;
    color: #00F5D0;
}
QLabel#StepVal {
    color: #FFFFFF;
    font: 600 9.5pt "Chakra Petch";
    background: transparent;
}
QLabel#BipolarVal {
    color: #00F5D0;
    font: bold 9.5pt "Chakra Petch";
    background: transparent;
}
QPushButton#SegBtn {
    background: #0A0A0A;
    color: #999999;
    border: 1px solid #2A2A2A;
    border-radius: 4px;
    padding: 4px 6px;
    font: 600 9pt "Chakra Petch";
}
QPushButton#SegBtn:hover {
    color: #FFFFFF;
    border-color: #444444;
}
QPushButton#SegBtn[active=true] {
    background: #0B2624;
    border: 1px solid #00F5D0;
    color: #00F5D0;
}
QPushButton#PresetChip {
    background: #0D0D0D;
    color: #B8B8B8;
    border: 1px solid #2C2C2C;
    border-radius: 10px;
    padding: 2px 8px;
    font: 8pt "Chakra Petch";
}
QPushButton#PresetChip:hover {
    border-color: #00F5D0;
    color: #00F5D0;
}
QPushButton#LogFilter {
    background: #0A0A0A;
    color: #888888;
    border: 1px solid #2A2A2A;
    border-radius: 4px;
    padding: 3px 6px;
    font: 600 8.5pt "Chakra Petch";
}
QPushButton#LogFilter:hover {
    color: #FFFFFF;
}
QPushButton#LogFilter[active=true] {
    background: #09201E;
    border: 1px solid #00F5D0;
    color: #00F5D0;
}
"""


class ChamferPanel(QFrame):
    """Pure black (#000000) panel with strict bottom-right 45-degree chamfer cut & 1px border."""

    def __init__(self, cut: int = 22, bg: str = "#000000", border: str = "#333333", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._cut = cut
        self._bg = QColor(bg)
        self._border = QColor(border)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)

    def paintEvent(self, event: Any) -> None:
        w, h = self.width(), self.height()
        c = min(self._cut, w // 3, h // 3)
        poly = QPolygonF([
            QPointF(0.5, 0.5),
            QPointF(w - 0.5, 0.5),
            QPointF(w - 0.5, h - c - 0.5),
            QPointF(w - c - 0.5, h - 0.5),
            QPointF(0.5, h - 0.5),
        ])
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setBrush(self._bg)
        p.setPen(QPen(self._border, 1.0))
        p.drawPolygon(poly)
        p.end()


class SummaryBand(QFrame):
    """Bottom full-width deep teal gradient summary bar with 3px Petronas left rail."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedHeight(48)

    def paintEvent(self, event: Any) -> None:
        w, h = self.width(), self.height()
        p = QPainter(self)
        grad = QLinearGradient(0, 0, w, h)
        grad.setColorAt(0.0, QColor("#0E2A28"))
        grad.setColorAt(0.5, QColor("#101817"))
        grad.setColorAt(1.0, QColor("#0E2A28"))
        p.fillRect(0, 0, w, h, grad)
        p.fillRect(0, 0, 3, h, QColor("#00F5D0"))
        p.fillRect(w - 3, 0, 3, h, QColor("#00F5D0"))
        p.end()


class Strip(QWidget):
    """Strict AMG F1 frameless header with balanced vertical spacing (no car profile selector)."""

    def __init__(self, w: Any) -> None:
        super().__init__()
        self.setFixedHeight(62)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        accent = QFrame()
        accent.setObjectName("TopAccentBar")
        accent.setFixedHeight(3)
        outer.addWidget(accent)

        bar = QWidget()
        r = QHBoxLayout(bar)
        r.setContentsMargins(22, 11, 22, 11)
        r.setSpacing(12)

        logo = QLabel()
        logo.setObjectName("Yuvius")
        logo.setFixedSize(34, 34)
        logo.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        art = Path(__file__).resolve().parents[1] / "assets" / "yuvius_petronas_icon_512.png"
        logo.setPixmap(
            QPixmap(str(art)).scaled(
                34,
                34,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        )
        r.addWidget(logo, 0, Qt.AlignmentFlag.AlignVCenter)

        sep = QFrame()
        sep.setObjectName("BrandSep")
        sep.setFixedSize(1, 20)
        r.addWidget(sep, 0, Qt.AlignmentFlag.AlignVCenter)

        title = QLabel(
            'GT7_<span style="color:#00F5D0;">AutoDaytona</span>'
            '<span style="color:#555555;font-size:10pt;font-weight:500;"> v7.7.5</span>'
        )
        title.setObjectName("BrandTitle")
        title.setTextFormat(Qt.TextFormat.RichText)
        title.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        r.addWidget(title, 0, Qt.AlignmentFlag.AlignVCenter)

        r.addStretch()

        w.udp_pill.setObjectName("UdpLamp")
        r.addWidget(w.udp_pill, 0, Qt.AlignmentFlag.AlignVCenter)

        for t, tip, fn, obj in [
            ("−", "Minimize", w.showMinimized, "WinBtn"),
            ("□", "Maximize", self.toggle, "WinBtn"),
            ("×", "Close", w.close, "WinClose"),
        ]:
            b = QPushButton(t)
            b.setToolTip(tip)
            b.setAccessibleName(tip)
            b.setObjectName(obj)
            b.setFixedSize(34, 34)
            b.clicked.connect(fn)
            r.addWidget(b, 0, Qt.AlignmentFlag.AlignVCenter)

        outer.addWidget(bar, 1)

    def toggle(self) -> None:
        w = self.window()
        w.showNormal() if w.isMaximized() else w.showMaximized()

    def mousePressEvent(self, e: Any) -> None:
        if e.button() == Qt.MouseButton.LeftButton and self.window().windowHandle():
            self.window().windowHandle().startSystemMove()

    def mouseDoubleClickEvent(self, e: Any) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            self.toggle()


class StepInput(QFrame):
    """Wheel-safe compact [- | value | +] stepper compatible with spinbox value()/setValue()."""

    valueChanged = Signal(object)

    def __init__(
        self,
        min_val: float,
        max_val: float,
        step: float = 1,
        *,
        decimals: int = 0,
        unit: str = "",
        special_zero: str = "",
        signed: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("StepBox")
        self.setFixedHeight(30)
        self._min = min_val
        self._max = max_val
        self._step = step
        self._dec = decimals
        self._unit = unit
        self._zero = special_zero
        self._signed = signed
        self._val: float | int = 0 if decimals == 0 else 0.0

        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        self._minus = QPushButton("−")
        self._minus.setObjectName("StepBtn")
        self._minus.setFixedSize(26, 28)
        self._minus.setAutoRepeat(True)
        self._minus.clicked.connect(lambda: self.setValue(self._val - self._step))

        self._lbl = QLabel()
        self._lbl.setObjectName("StepVal")
        self._lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self._plus = QPushButton("+")
        self._plus.setObjectName("StepBtn")
        self._plus.setFixedSize(26, 28)
        self._plus.setAutoRepeat(True)
        self._plus.clicked.connect(lambda: self.setValue(self._val + self._step))

        row.addWidget(self._minus)
        row.addWidget(self._lbl, 1)
        row.addWidget(self._plus)
        self._refresh()

    def value(self) -> float | int:
        return int(round(self._val)) if self._dec == 0 else float(self._val)

    def setValue(self, val: float | int) -> None:
        clamped = max(self._min, min(self._max, float(val)))
        new_val: float | int = int(round(clamped)) if self._dec == 0 else round(clamped, self._dec)
        if new_val == self._val:
            self._refresh()
            return
        self._val = new_val
        self._refresh()
        self.valueChanged.emit(self.value())

    def _refresh(self) -> None:
        if self._zero and self._val == 0:
            self._lbl.setText(self._zero)
            return
        num = f"{self._val:.{self._dec}f}" if self._dec else str(int(self._val))
        if self._signed and self._val > 0:
            num = f"+{num}"
        self._lbl.setText(f"{num} {self._unit}".strip() if self._unit else num)

    def wheelEvent(self, event: Any) -> None:
        event.ignore()


class _BipolarTrack(QWidget):
    """Center-zero F1 trim bar (Option A1): Petronas fill expands left/right from 0."""

    dragged = Signal(float)

    def __init__(self, min_val: float, max_val: float, step: float, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._min = min_val
        self._max = max_val
        self._step = step
        self._val = 0.0
        self.setFixedHeight(16)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_val(self, val: float) -> None:
        self._val = val
        self.update()

    def _apply_x(self, x: float) -> None:
        pad = 6.0
        span = max(1.0, self.width() - 2 * pad)
        ratio = max(0.0, min(1.0, (x - pad) / span))
        raw = self._min + ratio * (self._max - self._min)
        snapped = round(raw / self._step) * self._step
        self.dragged.emit(max(self._min, min(self._max, snapped)))

    def mousePressEvent(self, event: Any) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._apply_x(event.position().x())

    def mouseMoveEvent(self, event: Any) -> None:
        if event.buttons() & Qt.MouseButton.LeftButton:
            self._apply_x(event.position().x())

    def wheelEvent(self, event: Any) -> None:
        event.ignore()

    def paintEvent(self, event: Any) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        pad = 6.0
        cy = h / 2.0
        span = max(1.0, w - 2 * pad)
        mid = pad + span * (0.0 - self._min) / max(1e-6, self._max - self._min)
        pos = pad + span * (self._val - self._min) / max(1e-6, self._max - self._min)

        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#242424"))
        p.drawRoundedRect(int(pad), int(cy - 2), int(span), 4, 2, 2)

        fx = min(mid, pos)
        fw = abs(pos - mid)
        if fw > 0.5:
            p.setBrush(QColor("#00F5D0"))
            p.drawRoundedRect(int(fx), int(cy - 2), max(2, int(fw)), 4, 2, 2)

        p.setPen(QPen(QColor("#777777"), 1.0))
        p.drawLine(int(mid), int(cy - 6), int(mid), int(cy + 6))

        p.setBrush(QColor("#00F5D0"))
        p.setPen(QPen(QColor("#000000"), 1.5))
        p.drawEllipse(QPointF(pos, cy), 5.0, 5.0)
        p.end()


class BipolarTrimBar(QWidget):
    """Option A1 control: label + [- value +] stepper + center-zero F1 trim bar (wheel-safe)."""

    valueChanged = Signal(object)

    def __init__(
        self,
        title: str,
        min_val: float,
        max_val: float,
        step: float,
        *,
        decimals: int = 0,
        unit: str = "",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._min = min_val
        self._max = max_val
        self._step = step
        self._dec = decimals
        self._unit = unit
        self._val: float | int = 0 if decimals == 0 else 0.0

        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(3)

        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(4)
        lbl = QLabel(title)
        lbl.setObjectName("FieldLabel")
        top.addWidget(lbl)
        top.addStretch()

        ctrl = QFrame()
        ctrl.setObjectName("StepBox")
        ctrl.setFixedHeight(24)
        cr = QHBoxLayout(ctrl)
        cr.setContentsMargins(0, 0, 0, 0)
        cr.setSpacing(0)

        self._minus = QPushButton("−")
        self._minus.setObjectName("StepBtn")
        self._minus.setFixedSize(22, 22)
        self._minus.setAutoRepeat(True)
        self._minus.clicked.connect(lambda: self.setValue(self._val - self._step))

        self._val_lbl = QLabel()
        self._val_lbl.setObjectName("BipolarVal")
        self._val_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._val_lbl.setFixedWidth(72)

        self._plus = QPushButton("+")
        self._plus.setObjectName("StepBtn")
        self._plus.setFixedSize(22, 22)
        self._plus.setAutoRepeat(True)
        self._plus.clicked.connect(lambda: self.setValue(self._val + self._step))

        cr.addWidget(self._minus)
        cr.addWidget(self._val_lbl)
        cr.addWidget(self._plus)
        top.addWidget(ctrl)
        col.addLayout(top)

        self._track = _BipolarTrack(min_val, max_val, step)
        self._track.dragged.connect(self.setValue)
        col.addWidget(self._track)
        self._refresh()

    def value(self) -> float | int:
        return int(round(self._val)) if self._dec == 0 else float(self._val)

    def setValue(self, val: float | int) -> None:
        clamped = max(self._min, min(self._max, float(val)))
        new_val: float | int = int(round(clamped)) if self._dec == 0 else round(clamped, self._dec)
        if new_val == self._val:
            self._refresh()
            return
        self._val = new_val
        self._refresh()
        self.valueChanged.emit(self.value())

    def _refresh(self) -> None:
        num = f"{self._val:.{self._dec}f}" if self._dec else str(int(self._val))
        sign = "+" if self._val > 0 else ""
        self._val_lbl.setText(f"{sign}{num} {self._unit}".strip())
        self._track.set_val(float(self._val))

    def wheelEvent(self, event: Any) -> None:
        event.ignore()


class SegmentedBar(QWidget):
    """Compact horizontal segmented selector with QComboBox-compatible data/index API."""

    currentIndexChanged = Signal(int)

    def __init__(self, items: tuple[tuple[str, Any], ...], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._items = list(items)
        self._idx = 0
        self._btns: list[QPushButton] = []
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        for i, (label, _data) in enumerate(self._items):
            b = QPushButton(label)
            b.setObjectName("SegBtn")
            b.setProperty("active", i == 0)
            b.setFixedHeight(28)
            b.clicked.connect(lambda _=False, idx=i: self.setCurrentIndex(idx))
            self._btns.append(b)
            row.addWidget(b, 1)

    def currentIndex(self) -> int:
        return self._idx

    def currentText(self) -> str:
        return self._items[self._idx][0] if self._items else ""

    def currentData(self) -> Any:
        return self._items[self._idx][1] if self._items else None

    def itemData(self, idx: int) -> Any:
        return self._items[idx][1] if 0 <= idx < len(self._items) else None

    def findData(self, data: Any) -> int:
        for i, (_lbl, val) in enumerate(self._items):
            if val == data:
                return i
        return -1

    def setCurrentIndex(self, idx: int) -> None:
        if not (0 <= idx < len(self._items)):
            return
        changed = idx != self._idx
        self._idx = idx
        for i, b in enumerate(self._btns):
            b.setProperty("active", i == idx)
            b.style().unpolish(b)
            b.style().polish(b)
        if changed:
            self.currentIndexChanged.emit(idx)

    def wheelEvent(self, event: Any) -> None:
        event.ignore()
