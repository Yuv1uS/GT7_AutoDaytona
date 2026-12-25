"""Confirmed race payouts. A missing value always stays NULL."""
from __future__ import annotations

from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
import re
import sqlite3
import time
import unicodedata
from typing import Any


def clean(value: str) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC",value)).upper()


# Keep a total separate from the base prize, multiplier and account balance.
TOTAL = re.compile(
    r"^(?:总计奖金|奖金总计|奖金合计|总奖金|比赛奖金总计|奖励总计|奖励合计|"
    r"实得奖金|最终奖金|合计|总计|TOTALPRIZEMONEY|TOTALREWARD|TOTALCREDITS|TOTAL)$")
PAID = re.compile(
    r"^(?:获得的?(?:奖金|点数|奖励|报酬|货币|游戏币)|赢得的?奖金|獲得的?獎金|"
    r"比赛奖金|奖金|CREDITSEARNED|PRIZEMONEY|REWARDEARNED)$")
BALANCE = re.compile(r"^(?:货币|貨幣|持有金额|所持金|余额|CREDITS|BALANCE)$")
BONUS = re.compile(r"(?:干净|乾淨|清洁|清潔|洁净|零碰撞|无碰撞)(?:比赛|赛事|比賽|獎勵|奖励)|CLEANRACEBONUS")
MONEY = re.compile(r"(?:\+)?(?:CR[.]?)?\+?([0-9]{1,3}(?:,[0-9]{3}){1,2}|[0-9]{1,9})(?:CR[.]?)?$")


@dataclass(frozen=True)
class Cash:
    paid: int | None = None
    wallet: int | None = None
    clean_bonus: bool = False
    reward_page: bool = False


def read_cash(boxes: list[Any]) -> Cash:
    rows = [(b,clean(b.text)) for b in boxes]
    bonus = any(BONUS.search(t) for _,t in rows)
    reward_page = bonus or any(
        any(k in t for k in ("获得的奖金","获得奖金","实得奖金","奖金总计","奖励总计","赢得奖金","赢得的奖金","比赛奖金","总奖金","获得的奖励","CREDITSEARNED","TOTALPRIZEMONEY","PRIZEMONEY"))
        for b,t in rows if b.ny > .10)
    def money(label: re.Pattern, wallet: bool = False):
        found = set()
        present = False
        for b,t in rows:
            if (b.ny < .11) != wallet:
                continue
            # OCR can return the label and amount together or as separate boxes.
            pair = re.fullmatch(r"([^0-9:+]+?)(?:[:]?)([+]?(?:CR[.]?)?[+]?[0-9,]+(?:CR[.]?)?)?", t.rstrip(":"))
            if not pair or not label.fullmatch(pair[1]):
                continue
            present = True
            texts = [pair[2]] if pair[2] else [
                s for n,s in rows if n is not b and ((abs(n.ny-b.ny) < .024 and 0 < n.nx-b.nx < .47)
                    or (0 < n.ny-b.ny < (.07 if wallet else .115) and
                        abs((n.nx+n.nw/2)-(b.nx+b.nw/2)) < .13))
                and (n.ny < .12 if wallet else n.ny > .11)]
            for value in texts:
                hit = MONEY.fullmatch(value)
                if hit:
                    v = int(hit[1].replace(",",""))
                    if wallet or 0 < v <= 10_000_000:
                        found.add(v)
        return present, next(iter(found)) if len(found)==1 else None

    _,wallet = money(BALANCE,True)
    if wallet is None:
        # A separated top-bar amount survives Chinese OCR errors on the currency label.
        header = any(b.ny<.10 and .60<b.nx<.77 and t.startswith("PP") for b,t in rows)
        top = {int(t.replace(",","")) for b,t in rows if b.ny<.09 and .25<b.nx<.335
               and re.fullmatch(r"[0-9]{1,3}(?:,[0-9]{3}){1,2}",t)}
        if header and len(top)==1:
            wallet=top.pop()
    has_total,total = money(TOTAL)
    _,prize = money(PAID)
    # A standalone prize line alongside a bonus can be the base before the bonus.
    if not has_total and reward_page and not bonus:
        total = prize
    if not has_total and reward_page and bonus:
        # Only use a clearly identified final payout when a separate bonus is visible.
        _,total = money(re.compile(r"^(?:获得的?奖金|实得奖金|最终奖金|CREDITSEARNED)$"))
    if total and total > 10_000_000:
        total = None
    return Cash(total if reward_page or has_total and prize is not None else None,
                wallet,bonus,reward_page or has_total and prize is not None)


class StableValue:
    def __init__(self):
        self.value = self.last = None

    def push(self, n: int | None):
        if n is not None and n == self.last:
            self.value = n
        self.last = n


class Receipt:
    def __init__(self, before: int | None):
        self.before = before
        self.after = StableValue()
        self.paid = StableValue()
        self.bonus = False

    def observe(self, cash: Cash):
        self.bonus |= cash.clean_bonus
        self.paid.push(cash.paid)
        self.after.push(cash.wallet)

    def resolve(self):
        change = None
        if self.before is not None and self.after.value is not None:
            change = self.after.value - self.before
            if not 0 < change <= 10_000_000:
                change = None
        if change is not None and self.paid.value is not None and self.paid.value != change:
            return None, "conflict"
        if change is not None:
            return change, "wallet"
        if self.paid.value is not None:
            return self.paid.value, "receipt"
        return None, "unknown"


def save_race(path: Path, *, session: str, number: int, car: str, laps: int,
              seconds: float, earned: int | None, wallet: int | None,
              bonus: bool, source: str, partial: bool) -> bool:
    path.parent.mkdir(parents=True,exist_ok=True)
    with closing(sqlite3.connect(path, timeout=2)) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS races(
            session TEXT, number INTEGER, finished INTEGER, car TEXT, laps INTEGER,
            seconds REAL, earned INTEGER, wallet INTEGER, crb INTEGER, source TEXT,
            partial INTEGER, PRIMARY KEY(session, number))""")
        row = db.execute("INSERT OR IGNORE INTO races VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                         (session,number,int(time.time()),car,laps,round(seconds,3),
                          earned,wallet,1 if bonus else None,source,int(partial)))
        return row.rowcount == 1


def backfill_race(path: Path, *, session: str, number: int, earned: int,
                  wallet: int | None, bonus: bool, source: str) -> bool:
    """Safely backfill a late-arriving confirmed payout only when earned is still NULL."""
    with closing(sqlite3.connect(path, timeout=2)) as db, db:
        row = db.execute(
            """UPDATE races
               SET earned = ?,
                   wallet = COALESCE(?, wallet),
                   crb = CASE WHEN ? THEN 1 ELSE crb END,
                   source = ?
               WHERE session = ? AND number = ? AND earned IS NULL""",
            (earned, wallet, 1 if bonus else 0, source, session, number),
        )
        return row.rowcount == 1

