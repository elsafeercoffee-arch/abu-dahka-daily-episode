"""«سؤال اليوم» as a standing slot: build the video, post it, verify it on the live channel.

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

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import daily
import question_video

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
    """Read the live channel page: the post is there, it is a video, the caption is right, the
    button is on it. Returns (ok, note)."""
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
    if "tgme_widget_message_video" not in body:
        return False, "the post is not a video"
    if "ابعت لصاحبك" not in html.unescape(body):
        return False, "no share button on the post"
    return True, "video, caption and share button all present"


def main():
    dry = os.environ.get("DRY") == "yes" or "--dry" in sys.argv
    today = daily.datetime.now(daily.CAIRO).strftime("%Y-%m-%d")
    state = load(STATE, {"used": [], "last_post_date": "", "last_post_id": None})
    if state.get("last_post_date") == today and not dry and os.environ.get("FORCE") != "yes":
        print("already posted today:", state.get("last_post_id"))
        return 0
    item = pick(state)
    if not item:
        raise SystemExit("no question available")
    q = item["q"]
    print("question:", q, flush=True)
    video = question_video.build(q, work="/tmp/question_slot")
    print("video:", video, round(daily.duration(video), 2), "s", flush=True)
    if dry:
        print("DRY: built, not posted")
        return 0
    cap = caption_for(q)
    # the file itself goes up as multipart, so curl does the send
    markup = share_markup(cap)
    open("/tmp/q_caption.txt", "w", encoding="utf-8").write(cap)
    open("/tmp/q_markup.json", "w", encoding="utf-8").write(markup)
    token = os.environ["TELEGRAM_BOT_TOKEN"]
    out = subprocess.run(["curl", "-s", "-X", "POST",
                          "https://api.telegram.org/bot%s/sendVideo" % token,
                          "-F", "chat_id=%s" % CHANNEL,
                          "-F", "video=@%s" % video,
                          "-F", "caption=</tmp/q_caption.txt",
                          "-F", "reply_markup=</tmp/q_markup.json",
                          "-F", "supports_streaming=true",
                          "-F", "width=720", "-F", "height=720",
                          "-F", "duration=%d" % int(round(daily.duration(video)))],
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
    save(STATE, state)
    if not ok:
        raise SystemExit("POSTED BUT VERIFY FAILED: " + note)
    return 0


if __name__ == "__main__":
    sys.exit(main())
