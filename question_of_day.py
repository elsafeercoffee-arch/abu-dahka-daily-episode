"""«سؤال اليوم» as a TEXT post — the owner's explicit exception to the video-only rule.

Owner, Dec 6: the 08:30 question goes out as text, not video. So this file never touches TTS,
stills or ffmpeg: it picks the next unused question, posts the caption with the share button,
and verifies on the live channel that the post is there, is text, carries the caption and the
button. The rule for every other slot (jokes, the episode, the promo) stays video only.

Run from the question.yml workflow, which the clock worker fires at 08:30 Cairo. It is
idempotent per Cairo day: a second run the same day does nothing. No repeats: every question
that has gone out is recorded in questions_state.json, and the picker only takes unused ones.
The verification is on the published post, not on the send response."""
import html
import json
import os
import re
import subprocess
import sys
import urllib.parse
import urllib.request
from datetime import datetime
from zoneinfo import ZoneInfo

# nothing from the video stack is imported here: this slot is text, and it must not need ffmpeg,
# fonts, stills or TTS to exist
CAIRO = ZoneInfo("Africa/Cairo")

HERE = os.path.dirname(os.path.abspath(__file__))
POOL = os.path.join(HERE, "questions_pool.json")
STATE = os.path.join(HERE, "questions_state.json")
CHANNEL = os.environ.get("CHANNEL", "-1005761879850")
USERNAME = "ai_architct"
SHARE_BTN = "📤 ابعت لصاحبك"


def load(path, default):
    try:
        return json.load(open(path, encoding="utf-8"))
    except Exception:
        return default


def save(path, obj):
    json.dump(obj, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


def pick(state):
    pool = load(POOL, {}).get("questions") or []
    used = set(state.get("used") or [])
    for item in pool:
        if item["q"] not in used:
            return item
    return pool[0] if pool else None


def caption_for(q):
    return ("❓ سؤال اليوم\n\n" + q + "\n\nجاوب هنا 👇 @vMrAiBot\n"
            "🏆 مسابقة شهرية: صاحب أكثر إجابات صح في الشهر هو بطل القناة وله جايزة، "
            "ونعلن اسمه وأفضل 3 في آخر الشهر.")


def share_markup(text):
    link = "https://t.me/" + USERNAME
    share = ("https://t.me/share/url?url=" + urllib.parse.quote(link, safe="")
             + "&text=" + urllib.parse.quote(" ".join(text.split())[:200], safe=""))
    return json.dumps({"inline_keyboard": [[{"text": SHARE_BTN, "url": share}]]}, ensure_ascii=False)


def verify(post_id, caption):
    """Read the live channel page: the post is there, it is text (not a video), the caption is
    right, the button is on it. Returns (ok, note)."""
    url = "https://t.me/s/" + USERNAME
    req = urllib.request.Request(url, headers={"user-agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=60) as r:
        page = r.read().decode("utf-8", "replace")
    segs = re.split(r'data-post="%s/(\d+)"' % USERNAME, page)
    body = None
    for i in range(1, len(segs), 2):
        if segs[i] == str(post_id):
            body = segs[i + 1]
    if body is None:
        return False, "post %s is not on the channel page" % post_id
    txt = html.unescape(re.sub(r"<[^>]+>", "", re.sub(r"<br\s*/?>", "\n", body)))
    norm = lambda s: re.sub(r"\s+", " ", s).strip()
    if norm(caption) not in norm(txt):
        return False, "caption on the page does not match"
    if "tgme_widget_message_video" in body:
        return False, "the post came out as a video, not text"
    if "ابعت لصاحبك" not in html.unescape(body):
        return False, "no share button on the post"
    return True, "text post, caption and share button all present"


def main():
    dry = os.environ.get("DRY") == "yes" or "--dry" in sys.argv
    today = datetime.now(CAIRO).strftime("%Y-%m-%d")
    state = load(STATE, {"used": [], "last_post_date": "", "last_post_id": None})
    if state.get("last_post_date") == today and not dry and os.environ.get("FORCE") != "yes":
        print("already posted today:", state.get("last_post_id"))
        return 0
    item = pick(state)
    if not item:
        raise SystemExit("no question available")
    q = item["q"]
    cap = caption_for(q)
    markup = share_markup(cap)
    print("question:", q, flush=True)
    print("text %d chars, button: %s" % (len(cap), SHARE_BTN), flush=True)
    if dry:
        print("--- caption ---\n" + cap, flush=True)
        print("--- markup ---\n" + markup, flush=True)
        print("DRY: built the text, posted nothing")
        return 0
    open("/tmp/q_caption.txt", "w", encoding="utf-8").write(cap)
    open("/tmp/q_markup.json", "w", encoding="utf-8").write(markup)
    token = os.environ["TELEGRAM_BOT_TOKEN"]
    out = subprocess.run(["curl", "-s", "-X", "POST",
                          "https://api.telegram.org/bot%s/sendMessage" % token,
                          "-F", "chat_id=%s" % CHANNEL,
                          "-F", "text=</tmp/q_caption.txt",
                          "-F", "reply_markup=</tmp/q_markup.json",
                          "-F", "disable_web_page_preview=true"],
                         capture_output=True, text=True)
    try:
        j = json.loads(out.stdout)
    except Exception:
        raise SystemExit("send failed: " + (out.stdout or out.stderr)[:300])
    if not j.get("ok"):
        raise SystemExit("send failed: " + str(j.get("description"))[:200])
    mid = j["result"]["message_id"]
    print("posted message_id", mid, flush=True)
    ok, note = verify(mid, cap)
    print("verify:", ok, note, flush=True)
    state["used"] = (state.get("used") or []) + [q]
    state["last_post_date"] = today
    state["last_post_id"] = mid
    state["last_post_kind"] = "text"
    save(STATE, state)
    if not ok:
        raise SystemExit("POSTED BUT VERIFY FAILED: " + note)
    return 0


if __name__ == "__main__":
    sys.exit(main())
