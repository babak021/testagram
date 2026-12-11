"""Turns reply items into timed Outbound rows that look human."""
import random
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

TEH = ZoneInfo("Asia/Tehran")


def is_open(t, b):
    lt = t.astimezone(TEH).time()
    if b.work_start <= b.work_end:
        return b.work_start <= lt <= b.work_end
    return lt >= b.work_start or lt <= b.work_end  # overnight shift


def next_open(t, b, rnd=random):
    if is_open(t, b):
        return t
    lt = t.astimezone(TEH)
    for d in range(2):
        start = datetime.combine((lt + timedelta(days=d)).date(), b.work_start, TEH)
        if start > lt:
            return start + timedelta(seconds=rnd.uniform(0, 600))
    return t


def typing_time(text, b, rnd=random):
    return len(text or "") / rnd.uniform(b.cps_min, b.cps_max)


def plan(items, contact, b, now, deadline, instant=False, comment=False, rnd=random):
    """items: [{action,text,comment_id,extra}] -> unsaved Outbound list (bubbles in order)."""
    from .models import Outbound
    out, t = [], now
    for i, it in enumerate(items):
        tt = typing_time(it.get("text"), b, rnd)
        if instant:
            t = t + timedelta(seconds=rnd.uniform(2, 5))
        elif i == 0:
            lo, hi = (b.comment_delay_min_s, b.comment_delay_max_s) if comment else (b.delay_min_s, b.delay_max_s)
            t = t + timedelta(seconds=rnd.uniform(lo, hi))
        else:
            t = t + timedelta(seconds=tt + rnd.uniform(1, 4))
        out.append(Outbound(contact=contact, seq=i, deadline=deadline, due_at=t,
                            typing_at=t - timedelta(seconds=min(max(tt, 2), 20)), **it))
    if out and not instant and not is_open(out[0].due_at, b):
        shift = next_open(out[0].due_at, b, rnd) - out[0].due_at
        for o in out:
            o.due_at += shift
            o.typing_at += shift
    for o in out:
        if o.deadline and o.due_at > o.deadline:
            if b.save_before_expiry:
                o.due_at = o.deadline - timedelta(seconds=rnd.uniform(300, 900))
                o.typing_at = o.due_at - timedelta(seconds=10)
            else:
                o.status = "expired"
    return out
