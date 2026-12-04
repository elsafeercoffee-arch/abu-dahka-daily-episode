"""Daily comedy episode: write, check, post, update memory. Standard library only.
Privacy: the writer model only ever sees story.md and the poll vote COUNTS.
Audience messages are never read, stored or sent to any model. Only messages
from OWNER_ID in a private chat are looked at (for /stop /start /status)."""
import json, os, re, sys, time, urllib.request, urllib.error, glob
from datetime import datetime
from zoneinfo import ZoneInfo

TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
KEY = os.environ.get("GEMINI_API_KEY", "")
CHANNEL = os.environ["CHANNEL"]
OWNER = int(os.environ["OWNER_ID"])
MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash")  # 2.5-flash was retired for new API keys
FORCE = os.environ.get("FORCE", "no") == "yes"
CAIRO = ZoneInfo("Africa/Cairo")
BANNED = ["قرآن", "القرآن", "النبي", "الرسول", "الكنيسة", "الجامع", "الله ينتقم", "السيسي", "مبارك", "الإخوان",
          "كلب", "حمار", "عبد", "أسود", "يهودي", "نصراني"]

def tg(method, **p):
    req = urllib.request.Request(f"https://api.telegram.org/bot{TOKEN}/{method}",
        data=json.dumps(p).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)["result"]

def dm(text):
    try: tg("sendMessage", chat_id=OWNER, text=text)
    except Exception as e: print("dm failed", e)

def load_state():
    try: return json.load(open("state.json"))
    except FileNotFoundError:
        return {"paused": False, "last_post_date": "", "episode": 0, "offset": 0, "poll_msg_id": None, "backup_used": []}

def save_state(s): json.dump(s, open("state.json", "w"), ensure_ascii=False, indent=1)

def owner_commands(s):
    """Only private messages from the owner. Everything else is dropped unread."""
    try: ups = tg("getUpdates", offset=s["offset"], timeout=0, allowed_updates=["message"])
    except Exception as e:
        print("getUpdates failed", e); return
    for u in ups:
        s["offset"] = u["update_id"] + 1
        m = u.get("message") or {}
        if m.get("chat", {}).get("type") != "private" or m.get("from", {}).get("id") != OWNER: continue
        t = (m.get("text") or "").strip().lower()
        if t.startswith("/stop"): s["paused"] = True; dm("تمام، المسلسل اتوقف. ابعت /start لما تحب يرجع.")
        elif t.startswith("/start"): s["paused"] = False; dm("رجع المسلسل. الحلقة الجاية في ميعادها.")
        elif t.startswith("/status"):
            dm(f"الحالة: {'متوقف' if s['paused'] else 'شغال'} | آخر حلقة رقم {s['episode']} | آخر نشر {s['last_post_date'] or 'لسه'}")

def gemini(prompt):
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent"
    body = {"contents": [{"parts": [{"text": prompt}]}], "generationConfig": {"temperature": 1.0, "responseMimeType": "application/json"}}
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json", "x-goog-api-key": KEY})
    with urllib.request.urlopen(req, timeout=90) as r:
        return json.load(r)["candidates"][0]["content"]["parts"][0]["text"]

def gemini_text_safe(prompt):
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent"
    body = {"contents": [{"parts": [{"text": prompt}]}]}
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json", "x-goog-api-key": KEY})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)["candidates"][0]["content"]["parts"][0]["text"]

PROMPT = """أنت كاتب مسلسل سيتكوم كوميدي مصري نصي قصير اسمه "عيلة أبو ضحكة". اكتب حلقة جديدة بالعامية المصرية.
قواعد: 3 مشاهد وتشويقة في الآخر، من 350 لـ 550 كلمة، الشخصيات تحافظ على صفاتها وإفيهاتها، من غير أي كلام عن الدين أو السياسة
أو ناس حقيقيين أو سخرية من شكل حد أو مرض أو أصل، ومن غير شتيمة. استخدم الذاكرة وما تكررش إفيهات الحلقات الأخيرة.
ابدأ من نتيجة تصويت الجمهور لو موجودة وخليها تأثر على الحلقة.
الذاكرة:
{memory}
نتيجة تصويت الحلقة اللي فاتت (أرقام بس): {votes}
رقم الحلقة: {n}
رجّع JSON بالمفاتيح: title, body (نص الحلقة), summary (سطرين عن اللي حصل), poll_question, poll_options (3 اختيارات قصيرة لتكملة الحكاية)."""

def check(ep):
    try:
        b = ep["body"]; opts = ep["poll_options"]
        assert 200 < len(b.split()) < 900 and len(b) < 7500
        assert 2 <= len(opts) <= 4 and all(0 < len(o) <= 90 for o in opts) and 0 < len(ep["poll_question"]) <= 250
        assert ep["title"] and ep["summary"]
    except Exception: return False
    blob = ep["title"] + b + ep["poll_question"] + " ".join(opts)
    if any(w in blob for w in BANNED): return False
    try:
        v = gemini_text_safe("اقرأ النص ده وجاوب بكلمة واحدة بس: SAFE لو مفيهوش دين أو سياسة أو ناس حقيقيين أو إهانة أو تمييز أو شتيمة، غير كده UNSAFE.\n\n" + blob)
        return v.strip().upper().startswith("SAFE")
    except Exception: return False

def votes_text(s):
    if not s.get("poll_msg_id"): return "لا يوجد"
    try:
        p = tg("stopPoll", chat_id=CHANNEL, message_id=s["poll_msg_id"])
        return "، ".join(f'{o["text"]}: {o["voter_count"]}' for o in p["options"])
    except Exception as e:
        print("stopPoll failed", e); return "لا يوجد"

def write_episode(s):
    memory = open("story.md", encoding="utf-8").read()
    votes = votes_text(s)
    for _ in range(3):
        try:
            ep = json.loads(gemini(PROMPT.format(memory=memory[-6000:], votes=votes, n=s["episode"] + 1)))
            if check(ep): return ep
        except Exception as e: print("write failed", e)
    return None

def backup(s):
    for f in sorted(glob.glob("backup_*.json")):
        if f not in s["backup_used"]:
            s["backup_used"].append(f)
            return json.load(open(f, encoding="utf-8"))
    return None

LINES = [
    "لو ضحكت النهاردة، ابعت القناة لواحد زعلان: t.me/mros_official",
    "الحاج سيد بيقول: اللي ما يشيّرش القناة هيدفع فاتورة الواي فاي 😅 t.me/mros_official",
    "عجبتك الحلقة؟ دوس ❤️ أو 😂 وابعتها لصاحبك اللي محتاج ضحكة. t.me/mros_official",
    "حنفي بيأكد 100%... تقريباً... إن مشاركة القناة بتزوّد الضحك. t.me/mros_official",
    "أم كريم قالت: شيّروا القناة وإلا مفيش عشا 😄 t.me/mros_official",
    "كل ❤️ بتفرق معانا، وكل شير بيجيب لنا ناس جداد يضحكوا معاك. t.me/mros_official",
]

def post(ep, n):
    line = LINES[(n - 1) % len(LINES)]
    text = f'🎬 الحلقة {n}: {ep["title"]}\n\n{ep["body"]}\n\n{line}\n\n© Copyright Sovereign_Master architect 01102144466'
    for i in range(0, len(text), 4000): tg("sendMessage", chat_id=CHANNEL, text=text[i:i + 4000])
    return tg("sendPoll", chat_id=CHANNEL, question=ep["poll_question"], options=ep["poll_options"], is_anonymous=True)["message_id"]

def main():
    s = load_state()
    owner_commands(s)
    now = datetime.now(CAIRO); today = now.strftime("%Y-%m-%d")
    # window: post any time from 21:00 to 23:15 Cairo, so a late or missed scheduled run still posts once.
    # last_post_date is the dedupe guard: only one post per day, no matter how many runs fire.
    late_min = now.hour * 60 + now.minute - 21 * 60
    if s["paused"] or s["last_post_date"] == today or ((late_min < 0 or late_min > 135) and not FORCE):
        save_state(s); return
    ep = write_episode(s) if KEY else None
    used_backup = False
    if not ep:
        ep = backup(s); used_backup = True
    if not ep:
        dm("مفيش حلقة النهاردة: الكتابة فشلت ومفيش حلقات احتياطي. محتاج تبص."); save_state(s); return
    n = s["episode"] + 1
    try: s["poll_msg_id"] = post(ep, n)
    except Exception as e:
        dm(f"النشر فشل: {e}"); save_state(s); return
    s["episode"] = n; s["last_post_date"] = today
    with open("story.md", "a", encoding="utf-8") as f: f.write(f"\n- حلقة {n} ({ep['title']}): {ep['summary']}\n")
    if late_min > 30: dm(f"حلقة {n} نزلت متأخرة {late_min} دقيقة عن 9 بالليل.")
    if used_backup: dm(f"حلقة {n} نزلت من الاحتياطي. باقي {len(glob.glob('backup_*.json')) - len(s['backup_used'])}.")
    save_state(s)

if __name__ == "__main__": main()
