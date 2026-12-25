"""Run with Windows Qt and Chinese OCR. No real games or controllers."""
from pathlib import Path
from tempfile import TemporaryDirectory
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from PySide6.QtGui import QImage,QPainter,QColor,QFont
from PySide6.QtWidgets import QApplication,QLabel
from ui.dashboard import Dashboard
from ui.brand import STYLE
from core.config import load_config
from PySide6.QtCore import Qt
from unittest.mock import patch
from core.start_guard import VeyraReader
from core.config import DEFAULT_CONFIG
from types import SimpleNamespace
app=QApplication([])
app.setFont(QFont("Microsoft YaHei UI",10))
app.setStyleSheet(STYLE)
reader=VeyraReader({"vision":dict(DEFAULT_CONFIG["vision"],background_capture=False)})
try:
 for k in range(3):
  img=QImage(1280,720,QImage.Format.Format_RGB32)
  img.fill(QColor("#1a2532"))
  draw=QPainter(img);draw.setFont(QFont("Microsoft YaHei",19))
  draw.setPen(QColor("white"))
  draw.drawText(330,37,'货币')
  draw.drawText(444,37,'3,485,305')
  if k==1:
   draw.drawText(325,330,'获得的奖金')
   draw.drawText(620,330,'Cr. 639,000')
   draw.drawText(370,630,'继续')
  else:
   draw.fillRect(148,595,202,55,QColor("white"))
   draw.drawText(436,630,'车辆设置' if not k else '退出')
   draw.setPen(QColor("black"))
   draw.drawText(207,630,'开始' if not k else '重试')
  draw.end()
  with patch('core.screen_capture.find_target_window',return_value=SimpleNamespace(hwnd=123)),patch('core.screen_capture.capture_window_qimage',return_value=(img,'example')) as cap:
   frame=reader.read(k!=0)
   assert (frame.state,frame.action)==(("start","reward","retry")[k],"cross"),frame
   assert frame.cash.wallet==3485305
   if k==1: assert frame.cash.paid==639000
   print("PASS",frame.state)
   cap.assert_called_once_with(123)
finally:
 reader.close()
with TemporaryDirectory() as f,patch.object(Dashboard,"_register_hotkey"),patch('ui.dashboard.get_app_dir',return_value=Path(f)):
    cfg = Path(f) / "config.json"
    w=Dashboard(cfg)
    assert not w.findChild(QLabel,'Yuvius').pixmap().isNull()
    w.max_races_spin.setValue(3)
    w.max_minutes_spin.setValue(45)
    w.stop_clock_edit.setText("07:30 / 1,500,000 CR")
    w._on_save_clicked()
    w.close()
    s=load_config(cfg)["stop"]
    assert (s["max_races"],s["max_minutes"],s["max_credits"],s["stop_clock"])==(3,45,1500000,"07:30")
    w=Dashboard(cfg)
    assert w.stop_clock_edit.text()=="07:30 / 1500000 CR"
    assert not hasattr(w, "car")
    w.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    w.show()
    w._switch_tab(1)
    app.processEvents()
    if "--preview" in sys.argv:
        w._load_profile_into_ui(load_config(Path(__file__).resolve().parents[1]/"config.json")["profiles"]["Beat"])
        w.grab().save(str(Path(__file__).resolve().parents[1]/"DrivingPreview.png"))
    w._switch_tab(2)
    app.processEvents()
    if "--preview" in sys.argv:
        w.grab().save(str(Path(__file__).resolve().parents[1]/"StopPreview.png"))
    w.close()
    print("PASS GUI and persistent limits")
