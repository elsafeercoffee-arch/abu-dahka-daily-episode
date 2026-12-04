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
# Free tier allows 20 generate-content requests per day PER MODEL, so a 429 on one model is not a dead run:
# walk the chain until a model answers. 2.5-flash was retired for new API keys.
MODELS = [m.strip() for m in os.environ.get(
    "GEMINI_MODELS",
    "gemini-3.5-flash,gemini-3.5-flash-lite,gemini-3.8-flash,gemini-3.7-flash").split(",") if m.strip()]
MODEL = MODELS[0]
FORCE = os.environ.get("FORCE", "no") == "yes"
CAIRO = ZoneInfo("Africa/Cairo")
BANNED = ["قرآن", "القرآن", "النبي", "الرسول", "الكنيسة", "الجامع", "الله ينتقم", "السيسي", "مبارك", "الإخوان",
          "كلب", "حمار", "شتيمة"]  # colors and names like "أسود"/"عبده" are fine: the safety pass judges meaning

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

def _call(prompt, json_mode=False):
    """Try each model in the chain; a per-day quota error on one model moves to the next."""
    last = None
    for m in MODELS:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent"
        body = {"contents": [{"parts": [{"text": prompt}]}]}
        if json_mode:
            body["generationConfig"] = {"temperature": 1.0, "responseMimeType": "application/json"}
        req = urllib.request.Request(url, data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json", "x-goog-api-key": KEY})
        try:
            with urllib.request.urlopen(req, timeout=45) as r:
                return json.load(r)["candidates"][0]["content"]["parts"][0]["text"]
        except urllib.error.HTTPError as e:
            last = e
            print("model", m, "failed", e.code)
            if e.code not in (429, 500, 503): break
        except Exception as e:
            last = e
            print("model", m, "failed", str(e)[:120])
    raise last if last else RuntimeError("no model")

def gemini(prompt):
    return _call(prompt, json_mode=True)

def gemini_text_safe(prompt):
    return _call(prompt, json_mode=False)

PROMPT = """أنت كاتب كوميديا مصري بلدي، بتكتب سيتكوم نصي اسمه «عيلة أبو ضحكة». شغلتك تخلي الناس تضحك بصوت عالي، وبكلامهم هو، مش بكلام مكتوب.

اللغة (أهم حاجة): اكتب مصري بلدي زي ما الناس بتتكلم في الشارع والحواري والشوارع الشعبية. ممنوع فصحى خالص، وممنوع خليجي أو شامي.
- استخدم طبيعي: يا عم، بص، طيب، خلاص، كده، برضه، خالص، مافيش، عشان، دلوقتي، لسه، إيه ده، إزاي، ليه، فين، قوي، شوية، على الآخر، ولا بلاش، يا ساتر، إيه الهبل ده، بجد، بالعافية، استنى، ماشي، عايز، هات، سيبك من، ما علينا، عالفكرة، ولا يهمك، ده غير إن، يعني إيه، يا خسارة، حاسب، كفاية، أيوه، لأ، أهو، كده كده.
- ممنوع: ليس، لم يكن، سوف، هذا، هذه، الذي، التي، إنّ، كأنّ، لكن (قول بس)، جدًا (قول قوي)، أيضًا (قول كمان)، هل (قول هو/إيه)، كيف (قول إزاي)، لماذا (قول ليه)، عندما (قول لما)، الآن (قول دلوقتي)، أريد (قول عايز)، كثير (قول كتير)، هلق، شو، منيح، هيك.
- كلام قصير ومقطّع زي الشارع: جملة أو اتنين في المرة، ومفيش جمل مترتبة طويلة.

قواعد الكوميديا (أهم من أي حاجة تانية):
1. الضحك بييجي من الشخصية مش من الموقف: كل شخصية عايزة حاجة صغيرة في المشهد وبتحاول تاخدها بطريقتها الغريبة، والتصادم بينهم هو الإفيه.
2. جملة ضحك كل سطرين تلاتة. الحلقة من 380 لـ 520 كلمة. مفيش سطر واحد للشرح أو للتلخيص جوه الحلقة.
3. كل شخصية بصوت ثابت ومش بتتكلم زي حد تاني:
   - الحاج سيد: بيحسب كل حاجة بالقرش، وبيربط أي موضوع بالفلوس أو الفاتورة.
   - أم كريم: بتهدد بالأكل والتنضيف والكلام قدام الناس، وردها بييجي هادي ومفزع.
   - كريم: بيتكلم لغة بيزنس فاضية بثقة، وبيحوّل أي فشل لـ"خطة".
   - نونة: بتقول الحقيقة في سطر واحد وتقفل المشهد، وبتبص للكاميرا.
   - حنفي: بيجيب معلومة غلط بثقة تامة وبيأكدها برقم.
4. لازم تستخدم على الأقل 4 من الأدوات دي: التصعيد، القاعدة التلاتة (تلات محاولات والتالتة أوحش)، التضليل (الجمهور فاكر حاجة وبيطلع العكس)، الكول باك (إفيه من أول الحلقة يرجع في الآخر أقوى)، الجناس والتلاعب بالكلام بالمصري، المبالغة في تفصيلة صغيرة.
5. كل مشهد يقفل ببنتشلاين. الحلقة تقفل بسطر أخير (بوينت) يخلي الواحد يضحك لوحده.
6. ممنوع: شرح الإفيه، إفيهات قديمة مستهلكة، سخرية من الدين أو السياسة أو ناس حقيقيين أو الشكل أو المرض أو الأصل، شتيمة، أو أي كلام تعليمي.
7. تفاصيل ملموسة: أرقام، أسعار، أسماء أجهزة وحاجات في البيت، أكل مصري، فواتير، موبايلات.
8. الحوار هو الحلقة. مفيش عناوين مشاهد ولا فواصل، القصة بتمشي متصلة.

الشكل: قصة واحدة متصلة من أولها لآخرها، من غير أي عناوين مشاهد ولا كلمة "مشهد" ولا أرقام مشاهد ولا فواصل زي "***". المكان واحد أو اتنين على الأكثر، والحلقة تبدأ في نص الكلام على طول. الحوار بصيغة "اسم الشخصية: الكلام". ممنوع أي وصف في أقواس إلا لو لازم جداً، وبحد أقصى سطرين قصيرين في الحلقة كلها.

الذاكرة:
{memory}
نتيجة تصويت الحلقة اللي فاتت (أرقام بس): {votes}
رقم الحلقة: {n}
رجّع JSON بالمفاتيح: title (عنوان مضحك قصير), body (نص الحلقة), summary (سطرين عن اللي حصل), poll_question, poll_options (3 اختيارات قصيرة لتكملة الحكاية)."""

def parse_json(t):
    """Models sometimes wrap JSON in prose; take the outermost object."""
    t = (t or "").strip()
    try:
        return json.loads(t)
    except Exception:
        pass
    a, b = t.find("{"), t.rfind("}")
    if a >= 0 and b > a:
        return json.loads(t[a:b + 1])
    raise ValueError("no json in model output")

LABEL = re.compile(r"^\s*(مشهد\s*\d+.*|[-*=_#]{3,})\s*$")

def tidy(body):
    """No scene labels or dividers: keep one continuous story."""
    keep = [ln for ln in (body or "").split("\n") if not LABEL.match(ln)]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(keep)).strip()

def check(ep):
    try:
        ep["body"] = b = tidy(ep["body"])
        opts = ep["poll_options"]
        assert 250 < len(b.split()) < 800 and len(b) < 7500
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
            ep = parse_json(gemini(PROMPT.format(memory=memory[-6000:], votes=votes, n=s["episode"] + 1)))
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
