"""Multi-step funnel text <-> dict.  Syntax per step:
[عنوان دکمه]
متن پاسخ
- دکمه | https://link      (بدون لینک = رفتن به مرحلهٔ هم‌نام)
"""
import re
from .engine import norm


def parse(text):
    steps, cur = {}, None
    for raw in (text or "").replace("\r", "").split("\n"):
        line = raw.strip()
        if not line:
            continue
        m = re.fullmatch(r"\[(.{1,20})\]", line)
        if m:
            t = m.group(1).strip()
            if norm(t) in {norm(k) for k in steps}:
                raise ValueError(f"مرحلهٔ تکراری: {t}")
            cur = steps[t] = {"lines": [], "buttons": []}
        elif cur is None:
            raise ValueError("هر مرحله باید با [عنوان دکمه] شروع شود")
        elif line.startswith("- "):
            b, _, u = (x.strip() for x in line[2:].partition("|"))
            if u and not u.startswith(("http://", "https://")):
                raise ValueError("لینک دکمه باید با http شروع شود")
            cur["buttons"].append({"title": b[:20], **({"url": u} if u else {"payload": b[:20]})})
        else:
            cur["lines"].append(line)
    out = {}
    for t, s in steps.items():
        if not s["lines"]:
            raise ValueError(f"مرحلهٔ «{t}» متن ندارد")
        if len(s["buttons"]) > 3:
            raise ValueError("حداکثر ۳ دکمه در هر مرحله")
        out[t] = {"text": "\n".join(s["lines"]), "buttons": s["buttons"]}
    return out


def dump(flow):
    return "\n\n".join(f"[{t}]\n{s['text']}" + "".join(
        f"\n- {b['title']}" + (f" | {b['url']}" if b.get("url") else "") for b in s.get("buttons", []))
        for t, s in (flow or {}).items())


def step(rule, state, text):
    """Reply step for a button the contact just pressed (or its number, for WhatsApp)."""
    if not rule.flow or state.get("flow_rule") != rule.id:
        return None
    t = norm(text)
    btns = state.get("flow_btns") or []
    if t.isdigit() and 1 <= int(t) <= len(btns):
        t = norm(btns[int(t) - 1])
    return next((v for k, v in rule.flow.items() if norm(k) == t), None)
