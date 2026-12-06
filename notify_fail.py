"""Owner-facing failure notices, in plain Egyptian.

One short message: what failed, whether anything was spent, and what happens next with a
time. The log link is the last line, never the message. Nothing here promises a retry
that does not happen: every line is a fact about the schedule or about what already ran.

    python3 notify_fail.py episode run  <log url>
    python3 notify_fail.py joke    setup <log url>
    python3 notify_fail.py episode run  <log url> --dry
"""
import json, os, sys, urllib.request
from datetime import datetime, timedelta, timezone

JOKE_SLOTS = [(10, 0), (12, 30), (15, 30), (18, 30), (20, 30)]   # Cairo
AR = str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩")


def cairo_now():
    try:
        from zoneinfo import ZoneInfo
        return datetime.now(ZoneInfo("Africa/Cairo"))
    except Exception:
        return datetime.now(timezone(timedelta(hours=2)))


def ar(text):
    return str(text).translate(AR)


def hhmm(h, m):
    """A time the way he says it: ٣:٣٠ بعد الظهر, ٩ بالليل."""
    if h < 12:
        part = "الصبح"
    elif h == 12:
        part = "الضهر"
    elif h < 17:
        part = "بعد الظهر"
    else:
        part = "بالليل"
    hh = h % 12 or 12
    return (ar("%d:%02d" % (hh, m)) if m else ar("%d" % hh)) + " " + part


def send(text):
    # The owner asked for no involvement with the channel at all, including its bot (Dec 6), so a
    # failure alert is written to the run log instead of his phone. OWNER_DMS=on turns it back on.
    if os.environ.get("OWNER_DMS", "off") != "on":
        print("ALERT (logged, not sent to the owner):", text.replace("\n", " | "), flush=True)
        return False
    tok = os.environ.get("TELEGRAM_BOT_TOKEN") or ""
    chat = os.environ.get("OWNER_ID") or "6062657045"
    if not tok:
        print("no bot token, nothing sent", flush=True)
        return False
    body = json.dumps({"chat_id": chat, "text": text, "disable_web_page_preview": True}).encode()
    req = urllib.request.Request("https://api.telegram.org/bot%s/sendMessage" % tok, data=body,
                                 headers={"content-type": "application/json"})
    urllib.request.urlopen(req, timeout=30).read()
    return True


def episode_next(now):
    """What is actually next for the episode: the 9pm post today, or tomorrow's episode."""
    if now.hour * 60 + now.minute < 21 * 60:
        return "البوست لسه ٩ بالليل، ولو ما نزلتش النهاردة، الحلقة الجاية بكرة ٩ بالليل."
    return "وقت البوست عدّى النهاردة. الحلقة الجاية بكرة ٩ بالليل."


def nearest_slot(now):
    mins = now.hour * 60 + now.minute
    best = min(JOKE_SLOTS, key=lambda s: abs((s[0] * 60 + s[1]) - mins))
    return hhmm(*best)


def next_slot(now):
    mins = now.hour * 60 + now.minute
    for h, m in JOKE_SLOTS:
        if h * 60 + m > mins:
            return hhmm(h, m)
    return "بكرة " + hhmm(*JOKE_SLOTS[0])


def episode_message(stage, url):
    head = ("الحلقة ما نزلتش. وقفت وهي بتتبني." if stage == "run"
            else "الحلقة ما نزلتش. وقفت قبل ما تبدأ تصرف أي حاجة (مشكلة في تجهيز السيرفر).")
    lines = [head, episode_next(cairo_now())]
    if url:
        lines.append("اللوج: " + url)
    return "\n".join(lines)


def question_message(stage, url):
    """The question slot has its own words. It must never borrow the episode's: a failed test of
    the question told the owner the episode had not gone out, and the episode was fine."""
    head = ("سؤال اليوم ما نزلش." if stage == "run"
            else "سؤال اليوم ما نزلش. وقفت قبل ما تصرف أي حاجة.")
    lines = [head, "البوست لسه ينفع ينزل النهاردة لو المشكلة اتحلت، والسؤال الجاي بكرة ٨:٣٠ الصبح."]
    if url:
        lines.append("اللوج: " + url)
    return "\n".join(lines)


def joke_message(stage, url):
    now = cairo_now()
    head = ("نكتة %s ما نزلتش." % nearest_slot(now) if stage == "run"
            else "نكتة %s ما نزلتش. وقفت قبل ما تصرف أي حاجة." % nearest_slot(now))
    lines = [head, "الجاية " + next_slot(now) + "."]
    if url:
        lines.append("اللوج: " + url)
    return "\n".join(lines)


def main(argv):
    dry = "--dry" in argv
    argv = [a for a in argv if a != "--dry"]
    kind = argv[0] if argv else "episode"
    stage = argv[1] if len(argv) > 1 else "setup"
    url = argv[2] if len(argv) > 2 else ""
    if kind == "joke":
        text = joke_message(stage, url)
    elif kind == "question":
        text = question_message(stage, url)
    else:
        text = episode_message(stage, url)
    if dry:
        print(text)
        return 0
    try:
        send(text)
    except Exception as e:
        print("send failed:", str(e)[:160], flush=True)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
