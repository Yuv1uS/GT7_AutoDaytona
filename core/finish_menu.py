"""Distinguish the race results toolbar from the full-screen replay controls."""
import re
from dataclasses import replace

from core.ledger import clean


def _rgb(img, x, y):
    return img.pixelColor(round(x*img.width()), round(y*img.height())).getRgb()[:3]


def _red_exit(img, cx):
    # Sample both red flanks of the running-person icon, away from its white pixels.
    return sum(r>112 and r>1.7*g and r>1.6*b
               for dx in (-.023,-.018,.018,.023)
               for dy in (-.009,0,.009)
               for r,g,b in [_rgb(img,cx+dx,.920+dy)]) >= 8


def _outline(img, cx, radius=.048):
    # Two long horizontal edges. Ignore the text, cursor and car paint.
    for center in (.893,.948):
        if not any(sum(min(_rgb(img, cx+radius*i/12,center+j/720))>168
                       for i in range(-12,13))>=18 for j in range(-4,5)):
            return False
    return True


def button_row(img):
    """Read only geometry. An uncertain row must never behave as Continue."""
    if img.width() < 480:
        return "unknown"
    if _red_exit(img, .656):
        if _red_exit(img, .942):
            return "unclear"
        focus = [_outline(img,x,width) for x,width in
                 ((.385,.047),(.542,.047),(.656,.013))]
        return ("right","cross","left")[focus.index(True)] if sum(focus)==1 else "unclear"
    if _red_exit(img, .942):
        return "player"
    return "plain"


def toolbar(img, boxes, frame):
    if frame.state in ("blocked","other","confirm","hud") or img.width()<480:
        return frame
    words = [(clean(b.text), b.nx+b.nw/2, b.ny+b.nh/2) for b in boxes]
    top = "".join(t for t,x,y in words if y<.30)
    bottom = "".join(t for t,x,y in words if y>.78)
    # The separate replay player has a timer and the exit icon at the far right.
    if _red_exit(img, .942) and not _red_exit(img, .656):
        player = any(w in bottom for w in ("回放栏","回放菜单","镜头目标","REPLAY","CAMERA"))
        timer = re.search(r"[0-9]{1,3}[':’][0-9]{2}/[0-9]{1,3}[':’][0-9]{2}", bottom)
        if (player or timer) and _outline(img, .942, .013):
            return replace(frame, state="replay", action="cross", detail="replay_exit")
        if player or timer:
            return replace(frame, state="replay", action="circle", detail="replay_bar")

    if not _red_exit(img, .656):
        return frame
    result = any(w in top for w in ("竞赛结果","比赛结果","比赛成绩","RACERESULT","最终排名"))
    retry = any(.465<x<.62 and .87<y<.965 and any(k in t for k in ("重试","重試","重赛","RETRY","RESTART"))
                for t,x,y in words)
    replay = any(.30<x<.47 and .87<y<.965 and any(k in t for k in ("回放","重播","REPLAY"))
                 for t,x,y in words)
    classified = result or (retry and replay) or (frame.cash.wallet is not None and (retry or replay))
    if not classified:
        # A visible exit icon forbids the generic "continue" fallback on this row.
        if frame.state in ("result","retry","replay"):
            return replace(frame,state="unknown",action="",detail="toolbar_unclear")
        return frame
    focus = [_outline(img, x, w) for x,w in ((.385,.047),(.542,.047),(.656,.013))]
    if sum(focus)!=1:
        return replace(frame,state="unknown",action="",detail="focus_unclear")
    if focus[1] and not (retry or result and replay):
        return replace(frame,state="unknown",action="",detail="retry_unclear")
    action = ("right","cross","left")[focus.index(True)]
    return replace(frame,state="retry",action=action,detail="results_bar")


def replay_watermark(img):
    # A neutral, bright GT watermark occupies the bottom right of a hidden replay.
    if img.width()<480:
        return False
    def white(x,y):
        c = _rgb(img,x,y)
        return min(c)>62 and max(c)-min(c)<28
    stripe = sum(white(x/1188, y/668) for x in range(1068,1151,2) for y in range(599,606,2))
    caption = sum(white(x/1188, y/668) for x in range(1032,1151,2) for y in range(635,641,2))
    gap = sum(white(x/1188, y/668) for x in range(1032,1151,2) for y in range(645,651,2))
    return stripe>78 and caption>25 and gap<35
