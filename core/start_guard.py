"""Capture and classify the visible Veyra game surface."""

from __future__ import annotations

import re
from dataclasses import replace, dataclass
from typing import Any
from core.ledger import Cash, clean, read_cash
from core.finish_menu import toolbar, replay_watermark

START_LABELS = ("开始", "開始", "开始竞赛", "开始比赛", "开赛", "START", "STARTRACE")


def _crop_video(img: Any) -> Any:
    w, h = img.width(), img.height()
    if abs(w*9 - h*16) <= 24:
        return img

    def blank(x: int, y: int) -> bool:
        return max(img.pixelColor(x, y).getRgb()[:3]) < 10

    def dark(y: int) -> bool:
        return sum(blank(int(w * k / 20), y) for k in range(1, 12)) >= 10

    top = next((y for y in range(0, h // 3, 2) if not dark(y)), 0)
    bottom = next((y for y in range(h - 1, h * 2 // 3, -2) if not dark(y)), h - 1)
    if top >= 12 and abs(top - (h - 1 - bottom)) < 10:
        height = bottom - top + 1
        width = round(height * 16 / 9)
        if 0.53 * w < width < w * 0.95:
            return img.copy(0, top, width, height)
        if abs(width - w) < 12:
            return img.copy(0, top, w, height)
    return img


def _bright_button(img: Any, box: Any) -> bool:
    w, h = img.width(), img.height()
    if w <= 0 or h <= 0:
        return False

    def luma(x: float, y: float) -> float:
        px = max(0, min(w - 1, int(x * w)))
        py = max(0, min(h - 1, int(y * h)))
        r, g, b, _ = img.pixelColor(px, py).getRgb()
        return (r * 3 + g * 6 + b) / 10.0

    if not 0.005 < box.nh < 0.10 or box.nw > 0.32:
        return False
    flanks = [
        luma(x, box.ny + box.nh * y)
        for x in (box.nx - 0.006, box.nx + box.nw + 0.006)
        for y in (0.15, 0.35, 0.5, 0.65, 0.85)
    ]
    inside = [
        luma(box.nx + box.nw * i / 22.0, box.ny + box.nh * j / 10.0)
        for i in range(1, 22)
        for j in range(1, 10)
    ]
    return sum(v > 164 for v in flanks) >= 8 and sum(v < 90 for v in inside) > 9 and sum(v > 164 for v in inside) > 70



RETRY = ("重试","重試","重来","再试","再来一次","重赛","再次挑战","重新开始","再试一次",
         "重新比赛","重新尝试","再挑战","RETRY","RESTART","TRYAGAIN")
NEXT = ("继续","继续比赛结果","下一步","下一项","领取","领奖","CONTINUE","NEXT","COLLECT")
LEAVE = ("退出","离开","离開","退出比赛","离开比赛","结束","EXIT","LEAVE","QUIT")
BLOCKED = ("购买","付款","支付","充值","商店","购物车","删除","覆盖","放弃","未完成","保存更改",
           "是否退出","退出比赛?","确认退出","确定要离开","离开比赛?","保存回放?",
           "PURCHASE","PAYMENT","STORE","DELETE","OVERWRITE","AREYOUSUREYOUWANTTOQUIT")
RESULT = ("比赛结果","比赛成绩","比赛结算","最终排名","最终名次","完赛时间","竞赛结果","赛事结果","每日锻炼",
          "每日训练达成","每日马拉松","行驶距离奖励","完赛奖励","获得奖励","获胜奖励","比赛奖金",
          "RACERESULT","FINALSTANDINGS","DAILYWORKOUT","RACEREWARD")


@dataclass(frozen=True)
class Frame:
    state: str
    action: str = ""
    cash: Cash = Cash()
    pp: float | None = None
    detail: str = ""


def _button(boxes, names, y=.62):
    targets = [b for b in boxes if b.text in names and b.ny >= y]
    if len(targets)!=1:
        return None
    b = targets[0]
    peers = [n for n in boxes if abs(n.ny-b.ny)<.052 and n.is_selected and n.nw<.38]
    if len(peers)!=1:
        return ""
    if peers[0] is b:
        return "cross"
    return "left" if peers[0].nx>b.nx else "right"


def _hud(boxes):
    # Auto-License HUD cues with normalized left-top lap and position labels.
    visible = [(b.text, b.nx+b.nw/2, b.ny+b.nh/2) for b in boxes]
    if any(any(k in t for k in ("公里/小时","KM/H","MPH","赛事最佳","RACEBEST","手动档"))
           and (y>.55 or x<.25 or x>.75) for t,x,y in visible):
        return True
    counters = [(x,y) for t,x,y in visible if x<.30 and y<.30
                and re.fullmatch(r"\d{0,2}/\d{1,2}", t)]
    if any(.03<b-a<.18 and abs(y-z)<.035 for a,y in counters for b,z in counters):
        return True
    return bool(counters) and any(t in ("圈数","圈數","LAP","LAPS","排名","POSITION","MT","AT")
                                  for t,x,y in visible)


def _header(boxes):
    top = [b for b in boxes if b.ny<.085]
    # Small Chinese OCR often misreads the currency and collector labels.
    return (any(.63<b.nx<.75 and b.text.startswith("PP") for b in top) and
            (any(.25<b.nx<.42 and re.search(r"\d[,，.]\d{3}",b.text) for b in top) or
             any(.46<b.nx<.62 and ("公斤" in b.text or "PS/" in b.text) for b in top)))


def classify(boxes: list[Any], post: bool = False) -> Frame:
    boxes = [replace(b,text=clean(b.text)) for b in boxes]
    text = "".join(b.text for b in boxes)
    words = {b.text for b in boxes}
    if any(x in text for x in BLOCKED):
        return Frame("blocked")
    cash = read_cash(boxes)
    match = re.search(r"PP([0-9]{2,4}[.][0-9]{2})", "".join(b.text for b in boxes if b.ny<.14))
    pp = float(match[1]) if match else None
    if any(k in text for k in ("按任意键","按下任意","按任意按","按任意钮","PRESSANYBUTTON","PRESSANYKEY")):
        return Frame("wake","r1")
    # Reject ambiguous modal dialogs even when the race menu is visible behind them.
    yes = ("是","确定","确认","YES","OK")
    no = ("否","取消","NO","CANCEL")
    if any(s in words for s in (*yes,*no)) or "是否" in text or "确定要" in text:
        prompt = any(k in text for k in ("是否重试","确定要重试","重新开始比赛吗","再次开始比赛吗","要重新开始吗","是否要重试","要重新比赛吗","是否重新开始","要再来一次吗",
                                          "是否重新比赛","是否再次挑战","RETRY?","RESTARTRACE?"))
        if post and prompt and words.intersection(no):
            return Frame("confirm",_button(boxes,yes,.28) or "",cash,pp)
        return Frame("blocked")
    if any(k in words for k in ("世界地图","购买车辆","套用配置表","变更车辆","选择赛道","退出游戏","车库","品牌中心")):
        return Frame("other")
    for kind, names in (("retry",RETRY),("start",START_LABELS)):
        move = _button(boxes,names)
        if move is not None:
            if kind=="start" and words.intersection(RETRY):
                return Frame("unknown")
            return Frame(kind,move,cash,pp)
    replay = any(s in words for s in ("回放","重播","重放","观看回放","REPLAY","跳过回放")) or any(
        k in text for k in ("结束回放","退出回放"))
    if post and replay and any(k in text for k in RESULT) and not words.intersection(NEXT):
        return Frame("unknown",cash=cash,pp=pp,detail="results_without_retry")
    if replay and not words.intersection(LEAVE):
        return Frame("replay", ("cross" if words.intersection(NEXT) else "circle") if post else "",cash,pp)
    has_continue = any(b.text in NEXT and b.ny>.55 for b in boxes)
    result = any(k in text for k in RESULT)
    if post and (result or cash.reward_page or has_continue):
        move = _button(boxes,NEXT,.55)
        if has_continue and not words.intersection(LEAVE) and not move:
            move = "cross"
        if not has_continue and (cash.reward_page or result) and not words.intersection(LEAVE):
            # Do not press Cross on a fading-in replay / retry toolbar.
            if cash.reward_page or not _header(boxes):
                move = "cross"
        panel = "continue" if has_continue else ("prize" if cash.reward_page else "classification")
        return Frame("reward" if cash.reward_page else "result",move or "",cash,pp,panel)
    if result or cash.reward_page or has_continue or words.intersection(LEAVE):
        return Frame("unknown",cash=cash,pp=pp)
    if _header(boxes):
        return Frame("animation" if not any(.13<b.ny<.88 and len(b.text)>1 for b in boxes)
                     else "unknown",cash=cash,pp=pp)
    if _hud(boxes):
        return Frame("hud",cash=cash,pp=pp)
    top = "".join(b.text for b in boxes if b.ny<.13)
    if sum(w in top for w in ("货币","收藏家等级","菜单书","每日训练","CREDITS","COLLECTORLEVEL"))>=2 and not any(
            b.ny>.18 and len(b.text)>1 for b in boxes):
        return Frame("wake","r1",cash,pp)
    return Frame("unknown",cash=cash,pp=pp)


def _border(img, b):
    # Check the white focus outline away from the letters on dark GT7 buttons.
    if b.ny<.47 or not .006 < b.nh < .079 or b.nw>.24:
        return False
    w,h = img.width(), img.height()
    cx,cy = int((b.nx+b.nw/2)*w),int((b.ny+b.nh/2)*h)
    def band(sign):
        for j in range(12,36):
            y = cy + round(sign*j*h/720)
            if not 0 <= y < h:
                continue
            run=0
            for i in range(-45,46,3):
                x=cx+round(i*w/1280)
                if 0 <= x < w and min(img.pixelColor(x,y).getRgb()[:3])>183:
                    run+=1
                    if run>=20:
                        return True
                else:
                    run=0
        return False
    return band(-1) and band(1)


class VeyraReader:
    def __init__(self,cfg):
        from core.ocr_engine import WindowsOcrEngine
        self.settings = cfg.get("vision",{})
        self.engine = WindowsOcrEngine()
        self.thumb = None
        self.backend = ""
        self.stream = None
        if self.settings.get("background_capture"):
            from core.vision_capture import WindowStream
            self.stream = WindowStream()

    def idle(self):
        if self.stream:
            self.stream.close()

    def close(self):
        self.idle()
        self.engine.close()

    def _compact(self, view, threshold):
        # One small image for independent title, balance, dialog and action checks.
        from PySide6.QtGui import QImage, QPainter
        from PySide6.QtCore import Qt
        w, h = view.width(), view.height()
        bands = [(0, int(.24*h)), (int(.41*h), int(.61*h)), (int(.785*h), h)]
        height = sum(b-a+8 for a,b in bands)
        image = QImage(w, height, QImage.Format.Format_RGB32)
        image.fill(0)
        offsets = []
        painter = QPainter(image)
        y = 0
        try:
            for a,b in bands:
                painter.drawImage(0,y,view,0,a,w,b-a)
                offsets.append((y,y+b-a,a))
                y += b-a+8
        finally:
            painter.end()
        if w > 1360:
            image = image.scaledToWidth(1360, Qt.TransformationMode.SmoothTransformation)
        raw = self.engine.recognize_qimage(image, highlight_luma=threshold, target_width=1360)
        boxes = []
        for item in raw:
            mid = (item.ny+item.nh/2)*height
            for y,end,top in offsets:
                if y <= mid < end:
                    box = replace(item, text=clean(item.text),
                                  ny=(top+item.ny*height-y)/h,nh=item.nh*height/h)
                    if box.ny > .46 and box.nw < .36:
                        box = replace(box,is_selected=box.is_selected or
                                      _bright_button(view,box) or _border(view,box))
                    boxes.append(box)
                    break
        result = classify(boxes,True)
        if result.state in ("blocked","other","confirm","hud"):
            return result
        located = toolbar(view,boxes,result)
        if located.detail in ("results_bar","replay_exit","replay_bar","focus_unclear",
                              "retry_unclear","toolbar_unclear"):
            return located
        if result.state in ("unknown","animation","wake") and replay_watermark(view):
            if not any(len(b.text)>2 for b in boxes if b.ny<.76):
                return Frame("replay","circle",result.cash,result.pp,"watermark")
        return result

    def read(self, post=False) -> Frame:
        view = self.capture()
        return view if isinstance(view, Frame) else self.inspect(view, post)

    def capture(self):
        from core.screen_capture import capture_window_qimage, find_target_window
        opt = self.settings
        win = find_target_window(keywords=tuple(opt.get("window_keywords",("veyra",))),
                                 process_names=tuple(opt.get("process_names",("veyra_qml_ui.exe","veyra.exe"))))
        if win is None:
            return Frame("capture_error",detail="找不到可见的 Veyra 窗口")
        # WindowInfo contains the native handle. On failure the second field is the error.
        if self.stream:
            img = self.stream.read(win.hwnd)
            method = "WGC"
            if img is None:
                img, method = capture_window_qimage(win.hwnd, desktop=False)
        else:
            img, method = capture_window_qimage(win.hwnd)
        self.backend = method if method in ("WGC", "PrintWindow") else ""
        if img is None or img.isNull():
            return Frame("capture_error",detail=method or "Veyra 截图失败")
        return _crop_video(img)

    def inspect(self, view, post, compact=False) -> Frame:
        opt = self.settings
        h = view.height()
        threshold = float(opt.get("highlight_luma_threshold",148))
        def detect(surf, width, top):
            raw = self.engine.recognize_qimage(surf,highlight_luma=threshold,target_width=width)
            boxes=[]
            for item in raw:
                b=replace(item,text=clean(item.text),ny=(top+item.ny*surf.height())/h,nh=item.nh*surf.height()/h)
                if b.ny>.46 and b.nw<.36:
                    b=replace(b,is_selected=b.is_selected or _bright_button(view,b) or _border(view,b))
                boxes.append(b)
            return boxes
        # The recognition service has an upper image size. Avoid decoding UHD as-is.
        if view.width()>1920:
            from PySide6.QtCore import Qt
            view=view.scaledToWidth(1920,Qt.TransformationMode.SmoothTransformation)
            h=view.height()
        if compact:
            return self._compact(view, threshold)
        boxes = detect(view,1600,0)
        result = classify(boxes,post)
        if post and result.state not in ("blocked", "confirm", "other", "hud"):
            if result.state in ("result", "unknown", "wake", "retry", "replay", "animation"):
                y = int(h*.78)
                strip = detect(view.copy(0,y,view.width(),h-y),2240,y)
                merged = [b for b in boxes if b.ny<.78] + strip
                alternate = classify(merged, True)
                if alternate.state in ("blocked","other","confirm","retry"):
                    result = alternate
                located = toolbar(view, boxes+strip, result)
                if located.detail in ("results_bar","replay_exit","replay_bar","focus_unclear",
                                      "retry_unclear","toolbar_unclear"):
                    return located
                if result.state in ("unknown","wake","animation") and not any(
                        len(b.text)>2 for b in boxes if b.ny<.76) and replay_watermark(view):
                    return Frame("replay","circle",result.cash,result.pp,"watermark")
        if result.state in ("reward","result") and post:
            # Chinese OCR may merge a thousands separator and a digit. Reject disagreements.
            extra=read_cash(detect(view,2160,0))
            primary=result.cash
            def agreed(left,right):
                if left is not None and right is not None and left!=right:
                    return None
                return left if left is not None else right
            cash=Cash(agreed(primary.paid,extra.paid),agreed(primary.wallet,extra.wallet),
                      primary.clean_bonus or extra.clean_bonus,primary.reward_page or extra.reward_page)
            result=replace(result,cash=cash,state="reward" if cash.reward_page else result.state)
        if result.state in ("animation","unknown") or result.state in ("start","retry") and not result.action:
            y = int(h*.67)
            strip = detect(view.copy(0,y,view.width(),h-y),2048,y)
            candidate = classify([b for b in boxes if b.ny<.67]+strip,post)
            if candidate.state not in ("unknown","wake","animation") or result.state=="unknown":
                result = candidate
        if result.state=="unknown" and not any(len(b.text)>1 for b in boxes):
            # Animated attract screen, never use Cross here.
            thumb = [view.pixelColor(view.width()*x//12,h*y//8).lightness()
                     for x in range(1,12) for y in range(1,8)]
            if self.thumb and sum(abs(a-b)>14 for a,b in zip(thumb,self.thumb))>20:
                result = Frame("wake","r1")
            self.thumb = thumb
        else:
            self.thumb = None
        return result

