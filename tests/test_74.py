"""Synthetic circuit, post-race toolbar and positive replay-exit tests."""
from dataclasses import replace
from math import cos, sin, pi
from unittest import TestCase
from PySide6.QtGui import QImage, QColor, QPainter, QPen
from core.driver import DaytonaDriver
from core.finish_menu import toolbar
from core.start_guard import classify, Frame
from core.ledger import read_cash
from test_baseline import MockBox, make_sample


class TimingTests(TestCase):
    def simulate(self, entry, leave, offset=0):
        driver = DaytonaDriver(dict(corner_entry_ms=entry,corner_exit_ms=leave,
            straight_steer_pct=15,corner_steer_pct=1.5,nitrous_mode="直道",launch_sec=0))
        changes=[]
        for lap in (1,2,3):
            transitions=[]
            for i in range(400):
                phi = pi*i/200
                p = replace(make_sample(pkg=lap*400+i,lap=lap,speed_kmh=144,
                              yaw_rate=.095 if 100<=i<250 else .0),
                            x=127.32*cos(phi)+(offset if lap>1 else 0),z=127.32*sin(phi))
                before = driver.in_corner
                _, steer, boost, _ = driver.step(p,.05)
                if before != driver.in_corner:
                    transitions.append(i)
                    self.assertEqual(boost,not driver.in_corner)
                    self.assertAlmostEqual(steer,.015 if driver.in_corner else .15)
            changes.append(transitions)
        return changes

    def test_negative_timing_both_phases_no_drift(self):
        reference = self.simulate(0,0)[0]
        laps = self.simulate(-200,-300)
        self.assertEqual(laps[0],reference)
        self.assertEqual(laps[1],[reference[0]-4,reference[1]-6])
        self.assertEqual(laps[2],laps[1])

    def test_missing_reference_falls_back(self):
        ref = self.simulate(0,0)[0]
        self.assertEqual(self.simulate(-250,-500,offset=400)[1], ref)

    def test_only_exit_advanced(self):
        base,early,_ = self.simulate(0,-300)
        self.assertEqual(early,[base[0],base[1]-6])


class FinishTests(TestCase):
    labels = [MockBox("竞赛结果", .11,.14),MockBox("回放",.35,.90),
              MockBox("重试",.50,.90)]

    def image(self, focus):
        img = QImage(1188,668,QImage.Format.Format_RGB32)
        img.fill(QColor("#333333"))
        painter=QPainter(img)
        painter.setPen(QPen(QColor("white"),2))
        painter.fillRect(742,596,74,39,QColor("#D62020"))
        if focus is not None:
            left,width=[(370,175),(557,173),(742,74)][focus]
            painter.drawRoundedRect(left,596,width,38,15,15)
        painter.end()
        return img

    def test_results_uses_actual_border(self):
        for n,action in enumerate(("right","cross","left")):
            out=toolbar(self.image(n),self.labels,Frame("result","cross"))
            self.assertEqual((out.state,out.action),("retry",action))

    def test_fading_menu_never_chooses_replay(self):
        self.assertFalse(toolbar(self.image(None),self.labels,Frame("result","cross")).action)
        self.assertFalse(toolbar(self.image(1),self.labels[:1],Frame("result","cross")).action)
        self.assertFalse(classify(self.labels[:2],True).action)
        self.assertFalse(toolbar(self.image(1),self.labels,Frame("blocked")).action)

    def test_replay_exit_only_on_player(self):
        img=self.image(None)
        p=QPainter(img)
        p.fillRect(720,576,450,90,QColor("#121212"))
        p.fillRect(1089,600,62,36,QColor("#B41414"))
        p.setPen(QPen(QColor("white"),2))
        p.drawRoundedRect(1089,600,62,36,14,14)
        p.end()
        self.assertEqual(toolbar(img,[MockBox("回放栏选项",.05,.92)],Frame("unknown")).action,"cross")
        self.assertFalse(toolbar(img,[],Frame("unknown")).action)

    def test_wallet_location(self):
        boxes=[MockBox("4,763,305",.279,.04),MockBox("PP380.51",.67,.02)]
        self.assertEqual(read_cash(boxes).wallet,4763305)
        self.assertIsNone(read_cash(boxes[:1]).wallet)
