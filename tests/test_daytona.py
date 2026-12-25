"""Offline contracts. Never opens a real DS4, Veyra or PS5 session."""
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import sqlite3
import threading
import unittest
from unittest.mock import Mock, patch

from PySide6.QtGui import QImage
from core.config import load_config, active_profile
from core.driver import DaytonaDriver
from core.ledger import Cash, Receipt, read_cash
from core.loop import GrindLoop, LoopState
from core.start_guard import Frame, VeyraReader, classify
from core.screen_capture import WindowInfo
from ui.dashboard import parse_limit
from test_baseline import FakeClock,FakePad,FakeTelemetry,MockBox,make_sample


class Session(unittest.TestCase):
    def setUp(self):
        self.new_session()

    def new_session(self):
        path=TemporaryDirectory()
        self.addCleanup(path.cleanup)
        self.db=Path(path.name)/"sessions.db"
        self.cfg=load_config(Path(path.name)/"none.json")
        self.cfg["macro"]["post_finish_wait_sec"]=0.
        self.stop=threading.Event()
        self.pad=FakePad()
        self.pad.reconnect=Mock(return_value=True)
        self.clock=FakeClock()
        self.tel=FakeTelemetry()
        self.tel.sample=make_sample(pkg=0,lap=0,total_laps=0,car_on_track=False)
        self.reader=Mock()
        self.reader.read.return_value=Frame("unknown")
        self.log=[]
        self.loop=GrindLoop(self.cfg,self.tel,self.pad,self.stop,clock_fn=self.clock,log_fn=self.log.append,
                            reader=self.reader,db_path=self.db)
        self.addCleanup(self.loop.close)

    def tick(self, seconds=1):
        self.clock.sleep(seconds)
        return self.loop.step()

    def menu(self,frame,steps=2):
        self.reader.read.return_value=frame
        for _ in range(steps):
            if not self.tick():
                return False
        return True

    def taps(self):
        return [e[1] for e in self.pad.events if e[0]=="tap"]

    def drive(self,pkg=1):
        self.reader.read.return_value=Frame("hud")
        self.tel.sample=make_sample(pkg=pkg,lap=0)
        self.assertTrue(self.tick())
        self.tel.sample=make_sample(pkg=pkg+1,lap=0)
        self.assertTrue(self.tick())
        self.assertEqual(self.loop.state,LoopState.LAUNCH)
        self.tel.sample=make_sample(pkg=pkg+2,lap=1)
        self.assertTrue(self.tick())

    def finish(self):
        self.tel.sample=make_sample(pkg=70,lap=30)
        self.tick(1500)
        self.tel.sample=make_sample(pkg=71,lap=31)
        self.tick()
        self.assertEqual(self.loop.state,LoopState.RESTARTING)

    def pay(self,amount):
        self.menu(Frame("reward","cross",Cash(amount,None,True,True)),3)

    @unittest.skip("Replaced by V7.6 UDP-primary RestartFSM tests in test_76_restart.py")
    def test_results_bar_moves_only_after_wallet_read(self):
        self.menu(Frame("start","cross",Cash(wallet=4124305)))
        self.drive()
        self.finish()
        self.menu(Frame("unknown"),2)
        self.assertEqual(self.taps(),["cross"])
        self.menu(Frame("retry","right",Cash(wallet=4763305),detail="results_bar"))
        self.assertEqual(self.taps(),["cross","right"])
        self.assertEqual(self.loop.earned,639000)
        self.menu(Frame("retry","cross",Cash(wallet=4763305),detail="results_bar"))
        self.assertEqual(self.taps(),["cross","right","cross"])
        self.drive(110)
        self.assertEqual(self.loop.completed_races,1)

    @unittest.skip("Replaced by V7.6 UDP-primary RestartFSM tests in test_76_restart.py")
    def test_two_races_and_income_limit(self):
        self.cfg["stop"]["max_credits"]=1000000
        self.menu(Frame("wake","r1"))
        self.menu(Frame("start","left"),3)
        self.menu(Frame("start","cross"))
        self.assertEqual(self.taps(),["r1","left","cross"])
        self.drive()
        self.finish()
        self.pay(639000)
        self.tel.sample=make_sample(pkg=72,lap=1) # Replay must never arm the controller.
        self.menu(Frame("replay","circle"),3)
        self.assertEqual(self.loop.state,LoopState.RESTARTING)
        self.tel.sample=make_sample(pkg=73,lap=0,car_on_track=False)
        self.menu(Frame("retry","left"))
        self.menu(Frame("retry","cross"))
        self.assertEqual(self.loop.earned,639000)
        self.assertEqual(self.taps()[-4:],["cross","circle","left","cross"])
        self.menu(Frame("confirm","cross"),3)
        self.assertEqual(self.loop.completed_races,1)
        self.drive(91)
        self.finish()
        self.pay(426000)
        n=len(self.taps())
        self.assertFalse(self.menu(Frame("retry","cross"),3))
        self.assertEqual(len(self.taps()),n)
        self.assertEqual(self.loop.stop_reason,"income_target")
        self.assertEqual(self.loop.earned,1065000)
        self.assertEqual(self.loop.completed_races,2)
        self.assertGreater(self.loop.hourly,0)
        with closing(sqlite3.connect(self.db)) as db:
            rows=db.execute("SELECT number,earned FROM races ORDER BY number").fetchall()
        self.assertEqual(rows,[(1,639000),(2,426000)])

    @unittest.skip("Replaced by V7.6 UDP-primary RestartFSM tests in test_76_restart.py")
    def test_wallet_delta_with_missing_receipt(self):
        self.menu(Frame("start","cross",Cash(wallet=3000000)))
        self.drive()
        self.finish()
        self.loop.stop_after_event.set()
        self.assertFalse(self.menu(Frame("retry","cross",Cash(wallet=3639000))))
        self.assertEqual(self.loop.earned,639000)
        self.assertEqual(self.taps(),["cross"])

    @unittest.skip("Replaced by V7.6 UDP-primary RestartFSM tests in test_76_restart.py")
    def test_stop_missing_receipt_instead_of_assuming(self):
        self.cfg["stop"]["max_credits"]=100
        self.drive()
        self.finish()
        self.assertFalse(self.menu(Frame("retry","cross")))
        self.assertEqual(self.loop.stop_reason,"income_unknown")
        self.assertFalse(self.taps())
        self.assertEqual(self.loop.unknown_count,1)

    @unittest.skip("Replaced by V7.6 UDP-primary RestartFSM tests in test_76_restart.py")
    def test_deferred_stop_race(self):
        self.cfg["stop"]["max_races"]=1
        self.drive()
        self.finish()
        self.pay(426000)
        self.assertFalse(self.menu(Frame("retry","cross"),3))
        self.assertEqual(self.loop.stop_reason,"max_races_reached")
        self.assertEqual(self.loop.earned,426000)

    @unittest.skip("Replaced by V7.6 UDP-primary RestartFSM tests in test_76_restart.py")
    def test_deferred_stop_time(self):
        self.cfg["stop"]["max_minutes"]=1
        self.drive()
        self.finish()
        self.pay(426000)
        self.assertFalse(self.menu(Frame("retry","cross"),3))
        self.assertEqual(self.loop.stop_reason,"time_target")

    def test_low_pp(self):
        self.assertFalse(self.menu(Frame("start","cross",pp=298.58)))
        self.assertFalse(self.taps())

    def test_unrecognized(self):
        self.assertFalse(self.menu(Frame("unknown"),50))
        self.assertFalse(self.taps())

    def test_no_capture(self):
        self.assertFalse(self.menu(Frame("capture_error"),5))
        self.assertFalse(self.taps())

    def test_pause_and_stop_during_scan(self):
        self.loop.pause_event.set()
        self.menu(Frame("start","cross"),3)
        self.assertFalse(self.reader.read.called)
        self.loop.pause_event.clear()
        self.menu(Frame("start","cross"),1)
        self.reader.read.side_effect=lambda _: (self.stop.set(),Frame("start","cross"))[1]
        self.tick()
        self.assertFalse(self.tick())
        self.assertFalse(self.taps())

    def test_loss_of_telemetry(self):
        self.drive()
        self.tel.age=1
        self.tick()
        self.assertEqual(self.pad.events[-1],("release",))
        self.assertFalse(self.tick(6))
        self.assertEqual(self.loop.stop_reason,"telemetry_timeout")

    def test_pad_recovery_success(self):
        self.drive()
        self.tel.sample=make_sample(accelerator=0)
        for _ in range(7):
            self.tick()
        self.assertEqual(len(self.pad.retriggers),1)
        self.pad.reconnect.assert_called_once()
        self.tel.sample=make_sample(accelerator=1)
        self.assertTrue(self.tick())
        self.assertFalse(self.loop.no_input)

    def test_pad_recovery_failure(self):
        self.drive()
        self.tel.sample=make_sample(accelerator=0)
        for _ in range(11):
            if not self.tick():
                break
        self.assertEqual(self.loop.stop_reason,"pad_unresponsive")
        self.assertEqual(self.pad.events[-1],("release",))
        self.pad.reconnect.assert_called_once()

    @unittest.skip("Replaced by V7.6 UDP-primary RestartFSM tests in test_76_restart.py")
    def test_no_blind_retry(self):
        self.drive()
        self.finish()
        self.assertFalse(self.menu(Frame("retry"),26))
        self.assertNotIn("cross",self.taps())

    @unittest.skip("Replaced by V7.6 UDP-primary RestartFSM tests in test_76_restart.py")
    def test_incomplete_mid_join_not_counted_in_hourly(self):
        self.reader.read.return_value=Frame("hud")
        self.tel.sample=make_sample(pkg=5,lap=18)
        self.tick()
        self.finish()
        self.pay(639000)
        self.menu(Frame("retry","cross"),3)
        self.assertEqual(self.loop.earned,639000)
        self.assertEqual(self.loop.hourly,0)

    def test_beat_adaptation(self):
        active_profile(self.cfg)["nitrous_mode"]="关闭"
        d=DaytonaDriver(active_profile(self.cfg))
        outputs=[d.step(make_sample(speed_kmh=10),.05) for _ in range(10)]
        self.assertTrue(all(t==1 and 0<=s<=.01 and not nos for t,s,nos,_ in outputs))
        d.lap_finished(2,50000)
        d.lap_finished(3,50000)
        self.assertEqual(d._corner_delta,-.5)
        d.lap_finished(4,51000)
        d.lap_finished(5,51000)
        self.assertEqual(d._corner_delta,0)


    def test_no_telemetry_no_start(self):
        self.tel.sample=None
        self.assertFalse(self.menu(Frame("start","cross"),14))
        self.assertEqual(self.loop.stop_reason,"no_telemetry")
        self.assertFalse(self.taps())

    def test_preview_takes_no_control(self):
        for lap in (0,1,18):
            self.tel.sample=make_sample(pkg=lap+1,lap=lap,speed_kmh=245)
            self.menu(Frame("replay"),2)
            self.menu(Frame("unknown"),2)
            self.assertEqual(self.loop.state,LoopState.PRE_START)
        self.tel.sample=make_sample(lap=0,total_laps=0,speed_kmh=245)
        self.menu(Frame("hud"),3)
        self.assertFalse(self.pad.drives)
        self.assertFalse(self.taps())

    def test_start_must_survive_stale_lap_zero(self):
        self.tel.sample=make_sample(pkg=12,lap=0)
        self.menu(Frame("animation"))
        self.menu(Frame("start","cross"),3)
        self.assertEqual(self.taps(),["r1","cross"])
        self.menu(Frame("hud"),3)
        self.assertFalse(self.pad.drives)
        self.tel.sample=make_sample(pkg=13,lap=0)
        self.menu(Frame("hud"),3)
        self.assertFalse(self.pad.drives)
        self.tel.sample=make_sample(pkg=14,lap=0,speed_kmh=0)
        self.tick()
        self.assertEqual(self.loop.state,LoopState.LAUNCH)
        self.assertEqual(self.pad.drives[-1],(1.,0.,False))
        self.tel.sample=make_sample(pkg=15,lap=1,speed_kmh=120)
        self.tick(.05)
        self.assertEqual(self.loop.state,LoopState.RACING)
        self.assertTrue(self.pad.drives[-1][2])

    def test_menu_survives_click_retries_then_limits(self):
        self.tel.sample=make_sample(lap=0)
        self.assertFalse(self.menu(Frame("start","cross"),30))
        self.assertEqual(self.taps(),["cross"]*4)
        self.pad.reconnect.assert_called_once()
        self.assertFalse(self.pad.drives)
        self.assertEqual(self.loop.stop_reason,"restart_timeout")

    def test_no_arm_paused_loading_or_stale(self):
        for paused,loading,age in [(True,False,0),(False,True,0),(False,False,1.5)]:
            self.tel.sample=make_sample(lap=1,is_paused=paused,is_loading=loading)
            self.tel.age=age
            self.menu(Frame("hud"),3)
        self.assertFalse(self.pad.drives)

    def test_retrigger_and_reconnect_at_zero(self):
        self.reader.read.return_value=Frame("hud")
        for i in range(8):
            self.tel.sample=make_sample(pkg=i,lap=0,accelerator=0)
            self.assertTrue(self.tick())
        self.assertEqual(len(self.pad.retriggers),1)
        self.pad.reconnect.assert_called_once()
        self.assertTrue(self.loop.no_input)
        self.tel.sample=make_sample(pkg=10,lap=1,accelerator=1)
        self.assertTrue(self.tick())
        self.assertFalse(self.loop.no_input)

    def test_disappearing_hud_returns_to_menu(self):
        self.reader.read.return_value=Frame("hud")
        for i in range(2):
            self.tel.sample=make_sample(pkg=i,lap=0)
            self.assertTrue(self.tick())
        self.assertEqual(self.loop.state,LoopState.LAUNCH)
        self.menu(Frame("start","cross"),4)
        self.assertEqual(self.loop.state,LoopState.PRE_START)
        self.assertEqual(self.loop.snapshot_stats()["r2_out"],0)
        self.assertEqual(self.taps(),["cross"])

    def arm_grid(self, speed=0, gas=0):
        self.menu(Frame("start","cross"))
        self.reader.read.return_value=Frame("hud")
        for pkg in (10,11):
            self.tel.sample=make_sample(pkg=pkg,lap=0,speed_kmh=speed,accelerator=gas)
            self.assertTrue(self.tick(.65))
        self.assertEqual(self.loop.state,LoopState.LAUNCH)

    def test_rolling_start_ignores_flicker_until_line(self):
        self.arm_grid(110,.7)
        calls=self.reader.read.call_count
        for i in range(1,69):
            self.tel.sample=make_sample(pkg=11+i,lap=0,speed_kmh=110+i,accelerator=.8)
            self.reader.read.return_value=Frame("unknown" if i%2 else "wake")
            self.assertTrue(self.tick(.2))
            self.assertEqual(self.loop.state,LoopState.LAUNCH)
            self.assertEqual(self.pad.drives[-1][0],1.)
            self.assertTrue(self.pad.drives[-1][2])
        self.assertEqual(self.reader.read.call_count,calls)
        self.assertEqual(self.taps(),["cross"])
        carried=self.loop.driver
        self.tel.sample=make_sample(pkg=80,lap=1,speed_kmh=195)
        self.assertTrue(self.tick(.05))
        self.assertIs(carried,self.loop.driver)
        self.assertEqual(self.loop.state,LoopState.RACING)

    def test_launch_survives_countdown_and_shift(self):
        self.arm_grid()
        self.reader.read.return_value=Frame("unknown")
        for i in range(1,13):
            self.tel.sample=replace(self.tel.sample,package_id=11+i,in_gear=False)
            self.assertTrue(self.tick(.25))
            self.assertEqual(self.loop.state,LoopState.LAUNCH)
        self.assertFalse(self.pad.retriggers)
        self.assertEqual(self.taps(),["cross"])
        for i in range(5):
            self.tel.sample=make_sample(pkg=25+i,lap=0,speed_kmh=110)
            self.tick(.1)
        last=self.pad.drives[-1]
        self.tel.sample=replace(self.tel.sample,package_id=30,in_gear=False,accelerator=0.)
        self.tick(.05)
        self.assertGreaterEqual(self.pad.drives[-1][1],last[1])
        self.assertTrue(self.pad.drives[-1][2])

    def test_launch_invalid_udp_releases(self):
        for mode in ("loading","pause","stale","offtrack","different"):
            with self.subTest(mode=mode):
                self.new_session()
                self.arm_grid(85,1.)
                self.tel.sample=make_sample(pkg=12,lap=0)
                self.tick(.1)
                self.tel.age=.9 if mode=="stale" else .01
                self.tel.sample=make_sample(pkg=13,lap=0,is_loading=mode=="loading",
                    is_paused=mode=="pause",car_on_track=mode!="offtrack",
                    total_laps=31 if mode=="different" else 30)
                self.tick(.1)
                self.assertEqual(self.pad.events[-1],("release",))
                self.assertNotEqual(self.loop.state,LoopState.LAUNCH)

    def test_no_wake_while_waiting_for_roll(self):
        self.menu(Frame("start","cross"))
        self.tel.sample=make_sample(pkg=5,lap=0,speed_kmh=120)
        self.menu(Frame("wake"),7)
        self.assertEqual(self.taps(),["cross"])
        self.assertFalse(self.pad.drives)

    def test_flicker_keeps_two_real_hud_packets(self):
        self.menu(Frame("start","cross"))
        for i,state in enumerate(("hud","unknown","hud")):
            self.tel.sample=make_sample(pkg=25+i,lap=0,speed_kmh=81)
            self.menu(Frame(state),1)
            if i<2:
                self.assertFalse(self.pad.drives)
        self.assertEqual(self.loop.state,LoopState.LAUNCH)

    @unittest.skip("Replaced by V7.6 UDP-primary RestartFSM tests in test_76_restart.py")
    def test_rolling_restart_entry_and_exit(self):
        self.drive()
        self.finish()
        self.pay(426000)
        self.menu(Frame("retry","cross"),3)
        self.assertEqual(self.taps(),["cross","cross"])
        self.reader.read.return_value=Frame("hud")
        for i in range(90,100):
            self.tel.sample=make_sample(pkg=i,lap=0,speed_kmh=112)
            self.tick(.68)
        self.assertEqual(self.loop.state,LoopState.LAUNCH)
        self.assertTrue(self.loop._launch_locked)
        self.tel.sample=make_sample(pkg=101,lap=1,speed_kmh=193)
        self.tick(.1)
        self.assertTrue(self.pad.drives[-1][2])
        self.assertEqual(self.loop.state,LoopState.RACING)
        self.stop.set()
        self.assertFalse(self.tick())
        self.assertEqual(self.pad.events[-1],("release",))

    def test_launch_deadline(self):
        self.arm_grid(98,1.)
        self.tel.sample=make_sample(pkg=12,lap=0)
        self.tick(.1)
        self.assertFalse(self.tick(46))
        self.assertEqual(self.loop.stop_reason,"start_timeout")
        self.assertEqual(self.pad.events[-1],("release",))

    def test_release_profile_straight_r3(self):
        profile=active_profile(load_config(Path(__file__).resolve().parents[1]/"config.json"))
        d=DaytonaDriver(profile)
        self.assertFalse(d.step(make_sample(lap=0,speed_kmh=0),.1)[2])
        # User release profile uses straight-only nitrous with 335 km/h cutoff.
        for _ in range(10):
            self.assertTrue(d.step(make_sample(lap=1,speed_kmh=250,yaw_rate=0.0),.2)[2])
        self.assertFalse(d.step(make_sample(lap=1,speed_kmh=340,yaw_rate=0.0),.2)[2])
        d.update_profile({"nitrous_mode":"关闭"})
        self.assertFalse(d.step(make_sample(speed_kmh=180),.1)[2])

    def test_trace_keeps_output_and_response_separate(self):
        import csv
        from core.drive_trace import DriveTrace
        trace=DriveTrace(self.db.parent)
        trace.output=("RACING","直道","hud","",1.,.04,1)
        for i in range(5):
            trace.record(make_sample(pkg=i,accelerator=0.25))
        trace.close()
        with next(self.db.parent.glob("Drive_*.csv")).open(encoding="utf-8-sig") as f:
            rows=list(csv.DictReader(f))
        self.assertEqual(len(rows),5)
        self.assertEqual([rows[0][k] for k in ("r2","gas_gt7","steer","r3")],["1.0","0.25","0.04","1"])

    def test_hud_and_animation(self):
        hud=[MockBox("20/20",.01,.09,.06),MockBox("1/30",.12,.09,.06)]
        self.assertEqual(classify(hud).state,"hud")
        self.assertEqual(classify(hud+[MockBox("REPLAY",.7,.6)]).state,"replay")
        self.assertEqual(classify(hud+[MockBox("开始",.2,.84,is_selected=True)]).state,"start")
        self.assertEqual(classify([MockBox("PP380.51",.65,.04),MockBox("564PS/767公斤",.5,.05)]).state,"animation")

    def test_standing_start_and_digital_activation(self):
        self.loop.sleep_fn=self.clock.sleep
        self.reader.read.return_value=Frame("hud")
        for i in range(3):
            self.tel.sample=make_sample(pkg=i,lap=0,speed_kmh=0,accelerator=0)
            self.tick(.7)
        self.assertEqual(self.taps(),["right","left"])
        self.assertEqual(self.pad.drives[-1],(1.,0.,False))
        self.tel.sample=make_sample(pkg=5,lap=0,speed_kmh=95)
        self.tick(.1)
        self.assertTrue(self.pad.drives[-1][2])
        self.assertGreater(self.pad.drives[-1][1],0)

    def test_beat_nitrous(self):
        d=DaytonaDriver(active_profile(self.cfg))
        def boost(kmh,yaw=0):
            return d.step(make_sample(speed_kmh=kmh,yaw_rate=yaw),.1)[2]
        self.assertFalse(boost(79))
        self.assertTrue(boost(81))
        self.assertFalse(boost(320))
        self.assertFalse(boost(316))
        self.assertTrue(boost(314))
        for _ in range(38):
            self.assertTrue(boost(230))
        for _ in range(9):
            last=boost(200,.1)
        self.assertFalse(last)
        d.update_profile({"nitrous_mode":"关闭"})
        for _ in range(20):
            self.assertFalse(boost(200))

class Interpretation(unittest.TestCase):
    def test_clock_and_cr(self):
        self.assertEqual(parse_limit("07:25 / 1,500,000 CR"),("07:25",1500000))
        self.assertEqual(parse_limit("1500000cr"),("",1500000))
        self.assertEqual(parse_limit(""),("",0))
        for text in ("24:60","100.0 CR","50","0001-"):
            with self.assertRaises(ValueError):
                parse_limit(text)

    def test_focus_and_block(self):
        target=MockBox("重试",.7,.85,is_selected=True)
        self.assertEqual(classify([target],True).action,"cross")
        for title in ("是否退出","购买","保存更改","是否删除"):
            self.assertEqual(classify([MockBox(title,.4,.3),target],True).state,"blocked")
        self.assertEqual(classify([MockBox("按任意键",.3,.7)]).action,"r1")
        self.assertEqual(classify([MockBox("回放",.2,.6)],True).action,"circle")
        self.assertFalse(classify([MockBox("回放",.2,.6)]).action)

    def test_receipt_and_false_positives(self):
        self.assertIsNone(read_cash([MockBox("最高奖励 Cr.426,000",.3,.4)]).paid)
        self.assertIsNone(read_cash([MockBox("获得的奖金Cr.63S,000",.3,.4)]).paid)
        self.assertIsNone(read_cash([MockBox("奖金总计",.3,.4),MockBox("426,000",.48,.4),
                                    MockBox("639,000",.62,.4)]).paid)
        self.assertEqual(read_cash([MockBox("获得的奖金",.3,.4),MockBox("Cr.639，000",.5,.4),
                                     MockBox("干净比赛奖励",.3,.7)]).paid,639000)
        r=Receipt(1000000)
        r.observe(Cash(426000,1639000))
        self.assertEqual(r.resolve(),(None,"unknown"))
        r.observe(Cash(426000,1639000))
        self.assertEqual(r.resolve(),(None,"conflict"))

    def test_capture_uses_handle_and_two_return_values(self):
        test=VeyraReader({})
        self.addCleanup(test.close)
        info=WindowInfo(345,"Veyra","veyra.exe",0,0,1280,720)
        img=QImage(1280,720,QImage.Format.Format_RGB32)
        img.fill(0)
        with patch("core.screen_capture.find_target_window",return_value=info), \
             patch("core.screen_capture.capture_window_qimage",side_effect=[(img,"PrintWindow"),(None,"minimized")]) as capture, \
             patch.object(test.engine,"recognize_qimage",return_value=[MockBox("开始",.2,.8,is_selected=True)]):
            self.assertEqual(test.read().action,"cross")
            capture.assert_called_once_with(345)
            self.assertEqual(test.read().detail,"minimized")

