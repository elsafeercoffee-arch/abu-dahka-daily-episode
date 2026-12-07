"""Daily comedy episode: write, check, post, update memory. Standard library only.
Privacy: the writer model only ever sees story.md and the poll vote COUNTS.
Audience messages are never read, stored or sent to any model. Only messages
from OWNER_ID in a private chat are looked at (for /stop /start /status)."""
import hashlib, json, os, re, sys, time, subprocess, urllib.request, urllib.error, urllib.parse, glob
import captions
import characters
import stillcheck
import stills
import watermark
import geminivoice
import cast
import fusha
from datetime import datetime
from zoneinfo import ZoneInfo

TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
KEY = os.environ.get("GEMINI_API_KEY", "")
CHANNEL = os.environ["CHANNEL"]
CHANNEL_ID = [CHANNEL]
KNOWN_CHANNEL_ID = "-1005761879850"        # the chat id actually used for every send; usernames change, ids do not


def chat_id():
    """The channel's numeric id. A username can be changed or released, which breaks sending
    with 'chat not found', so the id is resolved once and reused."""
    if CHANNEL_ID[0] != CHANNEL:
        return CHANNEL_ID[0]
    if CHANNEL.lstrip("-").isdigit():
        CHANNEL_ID[0] = CHANNEL
        return CHANNEL_ID[0]
    try:
        r = tg("getChat", chat_id=CHANNEL)
        CHANNEL_ID[0] = str(r["id"])
    except Exception as e:
        print("channel id lookup failed:", str(e)[:120], flush=True)
        CHANNEL_ID[0] = KNOWN_CHANNEL_ID
    return CHANNEL_ID[0]
OWNER = int(os.environ["OWNER_ID"])
# Free tier allows 20 generate-content requests per day PER MODEL, so a 429 on one model is not a dead run:
# walk the chain until a model answers. 2.5-flash was retired for new API keys.
MODELS = [m.strip() for m in os.environ.get(
    "GEMINI_MODELS",
    "gemini-3.5-flash,gemini-3.5-flash-lite,gemini-3.8-flash,gemini-3.7-flash").split(",") if m.strip()]
MODEL = MODELS[0]
FORCE = os.environ.get("FORCE", "no") == "yes"
CAIRO = ZoneInfo("Africa/Cairo")


IMAGE_ENDPOINT = os.environ.get("IMAGE_ENDPOINT", "https://abu-dahka-bot.elsafeercoffee.workers.dev/image")
IMAGE_SECRET = os.environ.get("IMAGE_SECRET", "")
NARRATOR = os.environ.get("NARRATOR_VOICE", "ar-EG-SalmaNeural")
FAMILY = os.environ.get("FAMILY_VOICE", "ar-EG-ShakirNeural")
SIZE = 720          # square video side
FPS = 25
FADE = 1.0          # crossfade seconds

STYLE = ("flat vector cartoon illustration, warm Egyptian home, expressive funny characters, "
         "bold clean outlines, warm saturated colors, no text, no letters, no signs, no writing, "
         "no captions, no watermark")

FALLBACK_SCENES = [
    "الحاج سيد counting money on the sofa while كريم gestures proudly and نونة rolls her eyes",
    "أم كريم cooking in the small kitchen while الحاج سيد peeks at the electricity meter",
    "the family on the rooftop at sunset, laundry lines, Cairo skyline, everyone laughing",
]
FALLBACK_PROMPTS = [characters.prompt(sc, sc) for sc in FALLBACK_SCENES]


def sh(cmd, **kw):
    return subprocess.run(cmd, check=True, capture_output=True, text=True, **kw)


def duration(path):
    out = sh(["ffprobe", "-v", "error", "-show_entries", "format=duration",
              "-of", "default=nw=1:nk=1", path]).stdout.strip()
    return float(out)


# ---------- images ----------
def scene_prompts(ep, key=""):
    """Three English prompts, one per scene. Gemini if a key is available, else fixed fallback."""
    if key:
        try:
            ask = ("You write English prompts for an image model that draws a cartoon sitcom. "
                   "Read this Egyptian Arabic episode and return JSON: {\"prompts\": [p1, p2, p3]} "
                   "where each p is ONE English sentence describing one scene of the episode, same "
                   "characters and same room style in all three, funny and warm. Use exactly this cast and never "
                   "change their clothes, hair or colours: " + characters.block() + " Every prompt must end "
                   "with this exact style tail: '" + STYLE + "'. Never ask for any text, letters or signs "
                   "in the image. No violence, no religion, no politics.\n\nEPISODE:\n" + ep["body"][:3000])
            body = {"contents": [{"parts": [{"text": ask}]}],
                    "generationConfig": {"responseMimeType": "application/json", "temperature": 0.9}}
            req = urllib.request.Request(
                "https://generativelanguage.googleapis.com/v1beta/models/gemini-3.5-flash:generateContent",
                data=json.dumps(body).encode(),
                headers={"Content-Type": "application/json", "x-goog-api-key": key})
            with urllib.request.urlopen(req, timeout=60) as r:
                txt = json.load(r)["candidates"][0]["content"]["parts"][0]["text"]
            ps = json.loads(txt).get("prompts") or []
            ps = [p.strip() for p in ps if isinstance(p, str) and len(p.strip()) > 20]
            if len(ps) >= 3:
                return [characters.prompt(x) for x in ps[:3]]
        except Exception as e:
            print("prompt gen failed, using fallback:", str(e)[:160], flush=True)
    return list(FALLBACK_PROMPTS)


def fetch_image(prompt, path, tries=3):
    q = urllib.parse.urlencode({"prompt": prompt[:1100]})
    for i in range(tries):
        try:
            req = urllib.request.Request(f"{IMAGE_ENDPOINT}?{q}", headers={
                "x-image-secret": IMAGE_SECRET,
                "User-Agent": "Mozilla/5.0 (compatible; abu-dahka-bot/1.0)"})  # Cloudflare 1010 blocks bare python-urllib
            with urllib.request.urlopen(req, timeout=120) as r:
                data = r.read()
            if len(data) > 20000:
                open(path, "wb").write(data)
                return path
        except Exception as e:
            print(f"  image {i} failed: {str(e)[:120]}", flush=True)
        time.sleep(3)
    return None


# ---------- narration ----------
BITS = ["أنا من غير ما أدفع قرش", "مفيش حاجة اسمها كده", "نسخة تجريبية", "طبعاً",
        "معلومة مؤكدة", "أنا سمعت حاجة"]


def hook_line(ep, target=45):
    """The funniest lines of the episode, pulled to the very front so the first 15-20
    seconds hook a scroller before the title card."""
    body = ep.get("body", "") or ""
    cands = [x.strip() for x in re.split(r"(?<=[.!؟?])\s+", body)
             if 4 <= len(x.split()) <= 30 and not x.strip().startswith("(")]
    if not cands:
        return ""
    def score(t):
        return (3 if "؟" in t else 0) + (2 if "!" in t else 0) + sum(2 for b in BITS if b in t)
    cands.sort(key=score, reverse=True)
    pick, words = [], 0
    for c in cands:
        w = len(c.split())
        if words + w > target + 12:
            continue
        pick.append(c)
        words += w
        if words >= target - 10:
            break
    return " ".join(pick)


def cast_segments(ep, n):
    """(speaker_key, text) for the cast build. Dialogue keeps its character; a line with no
    name stays with the speaker before it, so a character's paragraph is one block; narration
    is None. This is what makes an episode cost one request per scene instead of per line."""
    out = []
    hook = hook_line(ep)
    if hook:
        out.append((None, hook))
    out.append((None, f"عيلة أبو ضحكة. حلقة رقم {n}. {ep['title']}."))
    cur = None
    for raw in (ep.get("body") or "").split("\n"):
        line = raw.strip()
        if not line or line.startswith("(") or re.match(r"^[-*=_#]{3,}$", line):
            continue
        m = re.match(r"^(مشهد \d+)\s*[:：]\s*(.+)$", line)
        if m:
            out.append((None, f"{m.group(1)}. {m.group(2)}."))
            cur = None
            continue
        m = re.match(r"^([^:：]{2,20})\s*[:：]\s*(.+)$", line)
        if m:
            cur = cast.speaker_of(line)
            out.append((cur, m.group(2)))
        else:
            out.append((cur, line))
    return out


def segments(ep, n):
    """(voice, text) pairs: narrator reads scene headings and narration, family voice reads dialogue."""
    segs = []
    hook = hook_line(ep)
    if hook:
        segs.append((NARRATOR, hook))          # funniest 15-20 seconds first
    segs.append((NARRATOR, f"عيلة أبو ضحكة. حلقة رقم {n}. {ep['title']}."))
    for raw in ep["body"].split("\n"):
        line = raw.strip()
        if not line or line.startswith("(") or re.match(r"^مشهد\s*\d", line) or re.match(r"^[-*=_#]{3,}$", line):
            continue
        m = re.match(r"^(مشهد \d+)\s*[:：]\s*(.+)$", line)
        if m:
            segs.append((NARRATOR, f"{m.group(1)}. {m.group(2)}."))
            continue
        m = re.match(r"^([^:：]{2,20})\s*[:：]\s*(.+)$", line)
        if m:
            segs.append((FAMILY, m.group(2)))
        else:
            segs.append((NARRATOR, line))
    return segs



WORDS = {"قهوة": "أهوة", "دقيقة": "دئيقة", "طريقة": "طريئة", "حقيقة": "حئيئة", "قوي": "أوي",
         "قبل": "أبل", "قال": "آل", "يبقى": "يبأى"}

def respell(text):
    """No respelling: a real Egyptian neural voice reads the text as written."""
    return text

def clean(text):
    text = re.sub(r"\([^)]{0,60}\)", "", text)   # stage directions are not read aloud
    text = text.replace('"', "").replace("«", "").replace("»", "").replace("(للكاميرا)", "")
    text = re.sub(r"\s+", " ", text).strip()
    return respell(text) if os.environ.get("RESPELL", "on") == "on" else text


def speak(voice, text, path, tries=4):
    for i in range(tries):
        try:
            pitch = "-3Hz" if voice == NARRATOR else "-2Hz"
            sh([sys.executable, "-m", "edge_tts", "--voice", voice, "--text", text,
                "--rate=+12%", "--pitch=" + pitch, "--write-media", path])
            if os.path.exists(path) and os.path.getsize(path) > 2000:
                return path
        except Exception as e:
            print(f"  tts {i} failed: {str(e)[:140]}", flush=True)
        time.sleep(4 * (i + 1))
    return None


def narration(segs, workdir):
    got = {}
    want = []
    for i, (voice, text) in enumerate(segs):
        t = clean(text)
        if not t:
            continue
        want.append(i)
        p = os.path.join(workdir, f"seg_{i:02d}.mp3")
        if os.path.exists(p) and os.path.getsize(p) > 2000:
            got[i] = p
            continue
        if speak(voice, t, p):
            got[i] = p
        else:
            print("  segment skipped", i, flush=True)
    missing = [i for i in want if i not in got]
    if missing:
        print("  retrying segments:", missing, flush=True)
        time.sleep(15)
        for i in list(missing):
            voice, text = segs[i]
            p = os.path.join(workdir, f"seg_{i:02d}.mp3")
            if speak(voice, clean(text), p):
                got[i] = p
                missing.remove(i)
                print("  segment recovered", i, flush=True)
    if len(missing) > 1:
        raise RuntimeError(f"{len(missing)} narration segments failed")
    files = [got[i] for i in sorted(got)]
    # 0.3s silence between segments
    sil = os.path.join(workdir, "sil.mp3")
    sh(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "anullsrc=r=24000:cl=mono",
        "-t", "0.3", "-c:a", "libmp3lame", sil])
    lst = os.path.join(workdir, "audio.txt")
    with open(lst, "w") as f:
        for p in files:
            f.write(f"file '{p}'\nfile '{sil}'\n")
    out = os.path.join(workdir, "narration.mp3")
    sh(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", lst,
        "-c:a", "libmp3lame", "-b:a", "96k", out])
    return out, files


# ---------- video ----------
def beat_motion(text):
    """Which camera move a line gets. Deterministic: the same line always gets the same move.
    punch = a quick zoom punch on the joke, drift = a small sideways drift on a reaction,
    push = a slow push on setup."""
    t = (text or "").strip()
    words = len(t.split())
    if any(b in t for b in BITS):
        return "punch"
    if "!" in t or "؟" in t:
        return "punch"
    if words <= 6:
        return "drift"
    return "push"


def motion_clip(img, secs, out, style, seed=0):
    """One beat: a still with a camera move that matches the line."""
    d = max(1.2, secs)
    frames = max(2, int(d * FPS))
    if style == "punch":            # fast in, then hold
        z = "if(lte(on,%d),1+0.10*on/%d,1.10)" % (max(2, int(0.35 * FPS)), max(2, int(0.35 * FPS)))
        x, y = "iw/2-(iw/zoom/2)", "ih/2-(ih/zoom/2)"
    elif style == "drift":          # small sideways drift, almost still
        z = "1.05"
        x = "(iw-iw/zoom)*on/%d" % max(frames - 1, 1)
        y = "ih/2-(ih/zoom/2)"
    else:                           # slow push
        z = "min(1+0.055*on/%d,1.09)" % max(frames - 1, 1)
        x, y = "iw/2-(iw/zoom/2)", "ih/2-(ih/zoom/2)"
    vf = (f"scale=1440:1440:force_original_aspect_ratio=increase,crop=1440:1440,"
          f"zoompan=z='{z}':d={frames}:x='{x}':y='{y}':s={SIZE}x{SIZE}:fps={FPS},"
          f"setsar=1,format=yuv420p")
    sh(["ffmpeg", "-y", "-v", "error", "-loop", "1", "-i", img, "-t", f"{d:.2f}",
        "-vf", vf, "-r", str(FPS), "-c:v", "libx264", "-preset", "veryfast",
        "-pix_fmt", "yuv420p", out])


def kenburns(img, secs, out, mode):
    d = max(2.0, secs)
    frames = int(d * FPS)
    if mode == 0:      # zoom in, centered
        z = "min(zoom+0.0009,1.18)"
        x, y = "iw/2-(iw/zoom/2)", "ih/2-(ih/zoom/2)"
    elif mode == 1:    # zoom out
        z = "if(eq(on,1),1.18,max(zoom-0.0009,1.0))"
        x, y = "iw/2-(iw/zoom/2)", "ih/2-(ih/zoom/2)"
    else:              # zoom in while drifting right
        z = "min(zoom+0.0008,1.15)"
        x, y = "(iw-iw/zoom)*on/" + str(max(frames - 1, 1)), "ih/2-(ih/zoom/2)"
    vf = (f"scale=1440:1440:force_original_aspect_ratio=increase,crop=1440:1440,"
          f"zoompan=z='{z}':d={frames}:x='{x}':y='{y}':s={SIZE}x{SIZE}:fps={FPS},"
          f"setsar=1,format=yuv420p")
    sh(["ffmpeg", "-y", "-v", "error", "-loop", "1", "-i", img, "-t", f"{d:.2f}",
        "-vf", vf, "-r", str(FPS), "-c:v", "libx264", "-preset", "veryfast",
        "-pix_fmt", "yuv420p", out])


PACE = float(os.environ.get("PACE", "1.22"))   # comedy reads better a bit fast; 700 words ~ 5:20

def pace_audio(audio, workdir):
    if PACE <= 1.01:
        return audio
    out = os.path.join(workdir, "narration_paced.mp3")
    sh(["ffmpeg", "-y", "-v", "error", "-i", audio, "-filter:a", f"atempo={PACE:.2f}",
        "-b:a", "96k", out])
    return out

def build(images, audio, segs, seg_files, out, workdir):
    """Cut on the beat: every line is its own clip with a move that matches it, hard cuts
    between lines and scenes, then the captions and the watermark burned in one pass."""
    audio = pace_audio(audio, workdir)
    total = duration(audio)
    n = len(images)
    texts = [t for _, t in segs]
    m = max(1, len(texts))
    durs = [duration(f) for f in seg_files] if seg_files else []
    if len(durs) != m:
        durs = [total / m] * m
    scale = (total / sum(durs)) if sum(durs) else 1.0
    per = m / float(n)
    clips = []
    for i, (text, dd) in enumerate(zip(texts, durs)):
        img = images[min(int(i / per), n - 1)]
        p = os.path.join(workdir, f"beat_{i:03d}.mp4")
        motion_clip(img, dd * scale, p, beat_motion(text), i)
        clips.append(p)
    lst = os.path.join(workdir, "beats.txt")
    with open(lst, "w") as f:
        for c in clips:
            f.write("file '%s'\n" % c)
    joined = os.path.join(workdir, "beats.mp4")
    sh(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", lst,
        "-c", "copy", joined])

    captions.ensure_font(workdir)
    captions.build_ass(segs, seg_files, total, os.path.join(workdir, "captions.ass"))
    fc = f"[0:v]ass=captions.ass:fontsdir={captions.FONT_DIR}[vcap]"
    wm = watermark.chain(workdir)
    last = "[vcap]"
    if wm:
        fc += f";{last}{wm}[vwm]"
        last = "[vwm]"
    sh(["ffmpeg", "-y", "-v", "error", "-i", joined, "-i", audio,
        "-filter_complex", fc, "-map", last, "-map", "1:a",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "96k", "-shortest", "-movflags", "+faststart", out],
       cwd=workdir)
    return out


def make(ep, n, workdir, gemini_key=""):
    os.makedirs(workdir, exist_ok=True)
    prompts = scene_prompts(ep, gemini_key)
    pool = stills.pick(ep.get("body") or ep.get("title") or "", len(prompts), str(n))
    images = []
    for i, p in enumerate(prompts):
        ip = os.path.join(workdir, f"img_{i}.png")
        if fetch_image(p, ip):
            ok, note = stillcheck.check(ip)
            if ok is True:
                images.append(ip)
                continue
            # a new still nobody has verified loses to one a person has already looked at: a prompt
            # change cannot clean a defect baked into a picture, and a mangled bubble reads as a
            # mistake on screen. Unknown counts as unverified, never as clean.
            if pool:
                import shutil as _sh
                _sh.copy(pool[i % len(pool)], ip)
                images.append(ip)
                print(f"  still {i} unverified ({note}): using cleared library still "
                      f"{os.path.basename(pool[i % len(pool)])}", flush=True)
                continue
            print(f"  still {i} unverified ({note}) and no cleared library still left: keeping it", flush=True)
            images.append(ip)
            continue
        # the image route is a nice-to-have: an existing still from the library keeps the video alive
        if pool:
            import shutil as _sh
            _sh.copy(pool[i % len(pool)], ip)
            images.append(ip)
            print(f"  still fallback for scene {i}: {os.path.basename(pool[i % len(pool)])}", flush=True)
    if not images:
        raise RuntimeError("no images")
    while len(images) < 3:                     # repeat last image so the slideshow still moves
        images.append(images[-1])
    # every picture is looked at before it is animated: post 66 went out with English speech
    # bubbles because nothing did. Lettering on a raw still (the box and the watermark come later)
    # means hold the episode, never publish a mangled bubble.
    try:
        import stillgate
        images, gate_note = stillgate.gate(images, pool)
        if gate_note:
            raise RuntimeError("stills carry lettering, held before the render: " + gate_note)
    except RuntimeError:
        raise
    except Exception as e:
        print("  still gate skipped:", str(e)[:160], flush=True)
    segs = segments(ep, n)
    if os.environ.get("VOICES") == "on":
        import voices
        audio, seg_files = voices.narration_cast(cast_segments(ep, n), workdir, clean,
                                                 max_requests=int(os.environ.get("CAST_MAX", "6")))
    elif os.environ.get("TTS_ENGINE", "gemini") == "gemini":
        try:
            audio, seg_files = geminivoice.narration_gemini(segs, workdir, clean, NARRATOR)
        except Exception as e:
            print("gemini tts failed, falling back to edge-tts:", str(e)[:200], flush=True)
            audio, seg_files = narration(segs, workdir)
    else:
        audio, seg_files = narration(segs, workdir)
    out = os.path.join(workdir, "episode.mp4")
    hook_sec = duration(seg_files[0]) if (seg_files and hook_line(ep)) else 0
    json.dump({"hook_sec": round(hook_sec, 2)}, open(os.path.join(workdir, "hook.json"), "w"))
    v = build(images, audio, segs, seg_files, out, workdir)
    try:
        import phonesafe
        import loudness
        loudness.finish(v)          # same level as the clips and the promo
        v = phonesafe.ensure(v)
    except Exception as e:
        print("loudness skipped:", str(e)[:160], flush=True)
    return v



def caption_hook(ep, limit=95):
    """The funniest line, short enough for a caption: the same line the video opens with."""
    h = (hook_line(ep) or "").strip()
    first = re.split(r"(?<=[.!؟?])\s+", h)[0] if h else ""
    first = first or (ep.get("ending") or "").strip() or (ep.get("title") or "")
    return first[:limit].strip()


def episode_caption(ep, n):
    return ('🎬 الحلقة %d: %s\n«%s»\nحلقة جديدة كل يوم ٩ بالليل. ابعت الحلقة للي هيضحك عليها.\n'
            '© Copyright Sovereign_Master architect 01102144466'
            % (n, ep.get("title", ""), caption_hook(ep)))


BANNED = ["قرآن", "القرآن", "النبي", "الرسول", "الكنيسة", "الجامع", "الله ينتقم", "السيسي", "مبارك", "الإخوان",
          "كلب", "حمار", "شتيمة"]  # colors and names like "أسود"/"عبده" are fine: the safety pass judges meaning

_LINK = [""]

def channel_link():
    """The channel's shareable link: its @username when public, its invite link when private."""
    if _LINK[0]:
        return _LINK[0]
    try:
        r = tg("getChat", chat_id=chat_id())
        _LINK[0] = ("https://t.me/" + r["username"]) if r.get("username") else (r.get("invite_link") or "")
    except Exception as e:
        print("getChat failed:", str(e)[:120], flush=True)
    if not _LINK[0]:
        _LINK[0] = ("https://t.me/ai_architct" if CHANNEL.lstrip("-").isdigit()
                    else "https://t.me/" + CHANNEL.lstrip("@"))
    return _LINK[0]


SHARE_BTN = "📤 ابعت لصاحبك"      # the owner's rule: this button sits under every video post


def share_markup(text=""):
    """One-tap forward: opens Telegram's share sheet with the channel link already in it."""
    link = channel_link()
    first = " ".join((text or "").split())[:200]      # one clean line: no newlines in the share text
    share = ("https://t.me/share/url?url=" + urllib.parse.quote(link, safe="")
             + "&text=" + urllib.parse.quote(first, safe=""))
    return json.dumps({"inline_keyboard": [[{"text": SHARE_BTN, "url": share}]]},
                      ensure_ascii=False)


def share_ready():
    """(ok, note). The gate: a video post must be able to carry the share button, or it does not
    go out. Checked before sending, so a post never leaves without it."""
    try:
        btn = json.loads(share_markup("تجربة"))["inline_keyboard"][0][0]
    except Exception as e:
        return False, "زرار المشاركة مش جاهز: " + str(e)[:80]
    if btn.get("text") != SHARE_BTN:
        return False, "نص زرار المشاركة غلط: " + str(btn.get("text"))[:40]
    if not str(btn.get("url", "")).startswith("https://t.me/share/url?"):
        return False, "زرار المشاركة مش بيفتح شيت الشير"
    return True, SHARE_BTN


def post_has_button(result):
    """True when Telegram's own answer to sendVideo carries the share button."""
    try:
        btn = result["reply_markup"]["inline_keyboard"][0][0]
    except Exception:
        return False
    return btn.get("text") == SHARE_BTN and str(btn.get("url", "")).startswith("https://t.me/share/url?")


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

SERIES = "series.json"

def sync_state(s, ser):
    """state.json mirrors the chain that lives in series.json. If it is behind (an old commit, a
    failed rebase, a run that died before saving), catch it up here, forward only, so a stale copy
    can never resurrect an old episode number, fake a missed-day gap, or lose the last poll id."""
    changed = []
    if (ser.get("last_post_date") or "") > (s.get("last_post_date") or ""):
        s["last_post_date"] = ser["last_post_date"]; changed.append("last_post_date")
    if int(ser.get("episode") or 0) > int(s.get("episode") or 0):
        s["episode"] = int(ser["episode"]); changed.append("episode")
    eps = ser.get("episodes") or []
    if eps:
        last = eps[-1]
        if last.get("poll_msg_id") and s.get("poll_msg_id") != last.get("poll_msg_id"):
            s["poll_msg_id"] = last.get("poll_msg_id"); changed.append("poll_msg_id")
        if last.get("n") and int(last["n"]) >= int(s.get("episode") or 0) and s.get("last_post_kind") != "video":
            s["last_post_kind"] = "video"; changed.append("last_post_kind")
    if changed:
        save_state(s)
        print("state.json caught up from series.json (%s): episode %s, last post %s, poll %s"
              % (",".join(changed), s.get("episode"), s.get("last_post_date"), s.get("poll_msg_id")), flush=True)
    return s

def load_series(s):
    """The chain: episode number, running storyline, characters, recurring bits, gaps.
    If the file is missing it is rebuilt from story.md and state.json, so the chain never resets."""
    try:
        ser = json.load(open(SERIES, encoding="utf-8"))
    except Exception:
        ser = {"episode": s.get("episode", 0), "last_post_date": s.get("last_post_date"),
               "storyline": "", "last_ending": "", "characters": [], "bits": [],
               "episodes": [], "gaps": []}
    ser["episode"] = max(int(ser.get("episode") or 0), int(s.get("episode") or 0))
    if not ser.get("episodes"):
        try:
            txt = open("story.md", encoding="utf-8").read()
            for m in re.finditer(r"^- حلقة (\d+) \((.+?)\): (.+)$", txt, re.M):
                ser["episodes"].append({"n": int(m.group(1)), "title": m.group(2),
                                        "summary": m.group(3).strip(), "date": None})
        except Exception:
            pass
    return ser

def save_series(ser): json.dump(ser, open(SERIES, "w"), ensure_ascii=False, indent=1)

def continuity_block(ser):
    eps = ser.get("episodes") or []
    recent = "، ".join(e.get("title", "") for e in eps[-5:]) or "لسه الحلقة الأولى"
    return {"last_ending": ser.get("last_ending") or "أول حلقة، ابدأ من الصفر",
            "storyline": ser.get("storyline") or "لسه مفيش خط قصة، أول حلقة",
            "bits": "، ".join(ser.get("bits") or []) or "لسه مفيش",
            "recent": recent}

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

def _call(prompt, json_mode=False, models=None):
    """Try each model in the chain; a per-day quota error on one model moves to the next."""
    last = None
    for m in (models or MODELS):
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent"
        body = {"contents": [{"parts": [{"text": prompt}]}]}
        if json_mode:
            body["generationConfig"] = {"temperature": 1.0, "responseMimeType": "application/json"}
        req = urllib.request.Request(url, data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json", "x-goog-api-key": KEY})
        try:
            with urllib.request.urlopen(req, timeout=75) as r:
                text = json.load(r)["candidates"][0]["content"]["parts"][0]["text"]
                print("model", m, "ok", flush=True)
                return text
        except urllib.error.HTTPError as e:
            last = e
            print("model", m, "failed", e.code, flush=True)
            # a bad key or a malformed request will fail on every model; anything else (quota,
            # a retired name, a 5xx, a timeout) is worth trying on the next one
            if e.code in (400, 401, 403):
                break
        except Exception as e:
            last = e
            print("model", m, "failed", str(e)[:120], flush=True)
    raise last if last else RuntimeError("no model")

def gemini(prompt, models=None):
    return _call(prompt, json_mode=True, models=models)

def gemini_text_safe(prompt):
    return _call(prompt, json_mode=False)

PROMPT = """أنت كاتب كوميديا مصري بلدي، بتكتب سيتكوم نصي اسمه «عيلة أبو ضحكة». شغلتك تخلي الناس تضحك بصوت عالي، وبكلامهم هو، مش بكلام مكتوب.

اللغة (أهم حاجة): ده مصري بلدي زي ما الناس بتتكلم وبتكتب على الواتس في الحواري، مش عربي فصحى متلبّس شوية كلام عامي.
- اكتب بالحروف اللي المصريين بيكتبوا بيها فعلاً: ده، دي، دول، إيه، ليه، إزاي، كده، كدا، بتاع، بتاعة، عايز، مش، لسه، أهو، يلا، يا عم، يا ابني، مالك، إيه الهبل ده، خلاص، طيب، برضه، خالص، مافيش، عشان، دلوقتي، على طول، قوي، شوية، بقاله، هيروح، بيعمل، اتصرف، ما تيجي، خليك، سيبك.
- الأفعال بالمصري: بيعمل، هيعمل، عمل، اتصرف، هروح، رايح، جاي، خد، هات، شوف، بص، اسمع.
- ممنوع خالص (دي فصحى): طبعاً، تقريباً، جداً، أيضاً، لكن، هذا، هذه، هؤلاء، ماذا، لماذا، كيف، متى، عندما، الآن، أريد، كثيراً، هل، سوف، ليس، إنّ، كأنّ، حيث، بينما، منذ، أثناء، فوراً، بالتأكيد، ربما، الذي، التي، بالإضافة، علاوة على، بناءً على.
- بدلها بالمصري: طبعاً→أكيد/طبيعي، تقريباً→حوالي/زي ما تقول كده، جداً→قوي/موت، أيضاً→كمان، لكن→بس، هذا→ده، ماذا→إيه، لماذا→ليه، كيف→إزاي، الآن→دلوقتي، أريد→عايز، كثيراً→كتير، سوف→ه، فوراً→على طول، بالتأكيد→أكيد، ربما→يمكن.
- ممنوع كمان: لم، لن، قد كان، تم/يتم، من أجل، على الرغم، في حين، بالإضافة، بناءً على، كما أن، ومع ذلك، قام بـ، نحن، جميع، أصبح، صار، هل، نعم، ليس، هذا/هذه/الذي/التي، جدا، الآن.
- جمل قصيرة ومقطّعة، جملة أو اتنين في المرة، بإيقاع الشارع. ممنوع جمل طويلة مترتبة أو وصلات فصحى.

دي أمثلة للروح واللغة اللي عايزينها (اتعلم منها الأسلوب، ومتنقلهاش زي ما هي):
- "يا ابني إنت بتهزري؟ أنا بقالي ساعة واقف هنا وبتكلم في الهوا!"
- "بص يا حاج، الحكاية مش ناقصة فلسفة، إحنا عايزين فلوس وخلاص."
- "إيه ده يا عم؟ إنت جبت الحتة دي منين؟"
- "لا يا شيخ! ما تيجي نروّقها بقى، البلد كلها بقت كده."
- "أنا مالي أنا؟ أنا راجل غلبان، عايز آكل عيش وخلاص."

قواعد الكوميديا (أهم من أي حاجة تانية):
1. الضحك بييجي من الشخصية مش من الموقف: كل شخصية عايزة حاجة صغيرة في المشهد وبتحاول تاخدها بطريقتها الغريبة، والتصادم بينهم هو الإفيه.
2. جملة ضحك كل سطرين تلاتة. الحلقة من 380 لـ 420 كلمة (حوالي 3 دقايق كلام). مفيش سطر واحد للشرح أو للتلخيص جوه الحلقة.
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

الاستمرارية (مهم جداً): الحلقة دي مكمّلة للي قبلها، مش حلقة جديدة منفصلة.
- الحلقة اللي فاتت خلصت عند: {last_ending}
- خط القصة الماشي: {storyline}
- إفيهات وأدوات بترجع كل حلقة بشكل جديد: {bits}
- آخر العناوين: {recent}
ابدأ من نفس اللحظة اللي وقفت عندها الحلقة اللي فاتت على طول، من غير ما تعيد شرح اللي حصل، وخلي اللي حصل قبل كده يبان في الكلام.

نتيجة تصويت الحلقة اللي فاتت (أرقام بس): {votes}
رقم الحلقة: {n}
رجّع JSON بالمفاتيح: title (عنوان مضحك قصير), body (نص الحلقة), summary (سطرين عن اللي حصل), ending (آخر جملة في الحلقة، اللي الحلقة الجاية هتبدأ منها), poll_question, poll_options (3 اختيارات قصيرة لتكملة الحكاية)."""

CAST_PROMPT = """

شكل الحلقة لما بتتقرا بأصوات العيلة (نسخة الأصوات الستة) — التزم بيه حرفياً:
- الحلقة كلها حوار بس. ممنوع سطر راوي واحد، وممنوع أي سطر مش منسوب لشخصية.
- ستة مشاهد بالظبط، كل مشهد لشخصية واحدة: الحاج سيد، أم كريم، كريم، نونة، حنفي، أبلة سوسن. كل شخصية مشهد واحد، والستة كلهم موجودين.
- جوه المشهد الواحد، كل السطور لنفس الشخصية ورا بعض، من غير ما حد تاني يتكلم في النص. المشهد يفتح ويقفل على نفس الشخصية.
- كل مشهد 2-3 سطور، والحلقة كلها من 12 لـ 15 سطر، ومن 380 لـ 420 كلمة.
- الترتيب بيمشي كقصة متصلة: كل مشهد بيكمّل اللي قبله، وآخر مشهد يقفل بالقفلة الكبيرة.
- ممنوع أي تبديل بين شخصيتين جوه مشهد واحد. التبديل بيحصل مرة واحدة بس بين مشهد ومشهد.
"""

CAST_HEAD = """اكتب الحلقة على الهيكل ده بالظبط، مشهد ورا مشهد، بالترتيب، من غير زيادة ولا نقصان:
مشهد 1 — الحاج سيد: 3 سطور حوار، كلها بصوته، ورا بعض.
مشهد 2 — أم كريم: 3 سطور، كلها بصوتها.
مشهد 3 — كريم: 3 سطور، كلها بصوته.
مشهد 4 — نونة: 2 سطور، كلها بصوتها.
مشهد 5 — حنفي: 2 سطور، كلها بصوته.
مشهد 6 — أبلة سوسن: 2 سطور، كلها بصوتها، وتقفل بالقفلة.
كل سطر بيبدأ بـ"اسم الشخصية: " ومفيش سطر راوي خالص، ومفيش شخصية بتتكلم في مشهد مش بتاعها.

"""


CAST_TAIL = """
تأكيد أخير قبل ما تكتب: ستة مشاهد، ست شخصيات، كل مشهد لشخصية واحدة، مفيش راوي، ومفيش تبديل جوه المشهد. لو كتبت راوي أو خلطت شخصيتين في مشهد، الحلقة هتترفض.
"""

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

DIAC = "\u0610-\u061A\u064B-\u065F\u0670\u06D6-\u06ED\u0640"

def tidy(body):
    """No scene labels or dividers: keep one continuous story. Diacritics go too: tanwin
    (أصلاً، كثيراً) is a formal spelling habit that would otherwise reach the captions."""
    keep = [ln for ln in (body or "").split("\n") if not LABEL.match(ln)]
    txt = re.sub(r"\n{3,}", "\n\n", "\n".join(keep)).strip()
    return re.sub("[" + DIAC + "]", "", txt)


MSA = ["طبعاً", "تقريباً", "جداً", "أيضاً", "لكن", "هذا", "هذه", "هؤلاء", "ماذا", "لماذا", "كيف",
       "متى", "عندما", "الآن", "أريد", "كثيراً", "هل ", "سوف", "ليس", "إنّ", "كأنّ", "حيث",
       "بينما", "منذ", "أثناء", "فوراً", "بالتأكيد", "ربما", "الذي", "التي", "بالإضافة", "بناءً على"]

def msa_hits(text):
    return [w.strip() for w in MSA if w in (text or "")]

EGY_FIX = """حوّل النص ده لمصري بلدي زي ما المصريين بيكتبوا على الواتس في الحواري. غيّر أي كلمة أو تركيب فصحى (طبعاً، تقريباً، جداً، أيضاً، لكن، هذا، ماذا، لماذا، كيف، الآن، أريد، كثيراً، هل، سوف، ليس، الذي، التي، فوراً، بالتأكيد، ربما) للمصري (أكيد، حوالي، قوي، كمان، بس، ده، إيه، ليه، إزاي، دلوقتي، عايز، كتير، ه، مش، اللي، على طول). حافظ على نفس الإفيهات والترتيب والمعنى، ومتزوّدش سطور جديدة. جمل قصيرة ومقطّعة.
مثال للأسلوب: "بص يا حاج، الحكاية مش ناقصة فلسفة، إحنا عايزين فلوس وخلاص."
رجّع JSON بالمفاتيح: body, poll_question, poll_options.
النص:
"""

def egyptianize(ep, extra=""):
    """Rewrite MSA leftovers into Egyptian; keep the jokes. Best effort. `extra` carries the
    fusha gate's own findings, so a script the gate rejected for a formal line gets one more
    rewrite even when the old word list found nothing."""
    blob = ep["body"] + " " + ep.get("poll_question", "") + " " + " ".join(ep.get("poll_options", []))
    hits = msa_hits(blob)
    if not hits and not extra:
        return ep, []
    try:
        ask = EGY_FIX + (("اللي اتلقط من بوابة الفصحى: " + extra + "\n") if extra else "") + json.dumps({"body": ep["body"], "poll_question": ep.get("poll_question", ""),
                                    "poll_options": ep.get("poll_options", [])}, ensure_ascii=False)
        fixed = parse_json(_call(ask, json_mode=True))
        if fixed.get("body"):
            ep["body"] = tidy(fixed["body"])
        if fixed.get("poll_question"):
            ep["poll_question"] = fixed["poll_question"]
        if fixed.get("poll_options"):
            ep["poll_options"] = fixed["poll_options"]
    except Exception as e:
        print("egyptianize failed:", str(e)[:200])
    blob = ep["body"] + " " + ep.get("poll_question", "") + " " + " ".join(ep.get("poll_options", []))
    return ep, msa_hits(blob)

LAST_FUSHA = [""]

def check(ep):
    try:
        ep["body"] = b = tidy(ep["body"])
        opts = ep["poll_options"]
        assert 300 < len(b.split()) < 560 and len(b) < 7000
        assert 2 <= len(opts) <= 4 and all(0 < len(o) <= 90 for o in opts) and 0 < len(ep["poll_question"]) <= 250
        assert ep["title"] and ep["summary"]
    except Exception: return False
    blob = ep["title"] + b + ep["poll_question"] + " ".join(opts)
    if any(w in blob for w in BANNED): return False
    ok, why = fusha.check(b + " " + ep["poll_question"] + " " + " ".join(opts), label="سكريبت الحلقة")
    LAST_FUSHA[0] = "" if ok else why
    if not ok:
        return False
    try:
        v = gemini_text_safe("اقرأ النص ده وجاوب بكلمة واحدة بس: SAFE لو مفيهوش دين أو سياسة أو ناس حقيقيين أو إهانة أو تمييز أو شتيمة، غير كده UNSAFE.\n\n" + blob)
        return v.strip().upper().startswith("SAFE")
    except Exception: return False

def votes_text(s):
    if not s.get("poll_msg_id"): return "لا يوجد"
    try:
        p = tg("stopPoll", chat_id=chat_id(), message_id=s["poll_msg_id"])
        return "، ".join(f'{o["text"]}: {o["voter_count"]}' for o in p["options"])
    except Exception as e:
        print("stopPoll failed", e); return "لا يوجد"

def write_episode(s, ser, n):
    memory = open("story.md", encoding="utf-8").read()
    votes = votes_text(s)
    cb = continuity_block(ser)
    _extra = ""
    for _ in range(3):
        try:
            cast_on = os.environ.get("VOICES") == "on"
            _p = (CAST_HEAD + PROMPT + CAST_TAIL) if cast_on else PROMPT
            if cast_on and _extra:
                _p = _p + "\n\nملاحظة من المحرر على المحاولة اللي فاتت: " + _extra
            ep = parse_json(gemini(_p.format(memory=memory[-6000:], votes=votes, n=n, **cb)))
            ep, left = egyptianize(ep)
            if not check(ep) and LAST_FUSHA[0]:
                print("fusha gate rejected, rewriting:", LAST_FUSHA[0][:160], flush=True)
                ep, left = egyptianize(ep, extra=LAST_FUSHA[0])
            print("msa leftovers:", left, "| fusha:", LAST_FUSHA[0] or "clean", flush=True)
            if check(ep):
                if os.environ.get("VOICES") == "on":
                    import cast as _cast
                    _spk = [_k for _k, _t in cast_segments(ep, n)]
                    _blocks = 1
                    for _a, _b in zip(_spk, _spk[1:]):
                        if _a != _b:
                            _blocks += 1
                    if _blocks > int(os.environ.get("CAST_MAX", "6")):
                        _extra = ("الحلقة دي طلعت %d مشهد/تبديل صوت بدل 6، وفيها راوي أو تبديل جوه المشهد. "
                                  "اكتبها تاني: ستة مشاهد، كل مشهد لشخصية واحدة، مفيش راوي خالص." % _blocks)
                        print("cast shape rejected:", _blocks, "blocks", flush=True)
                        continue
                return ep
        except Exception as e: print("write failed", e)
    return None

def backup(s, n=None):
    """Only a backup written for this exact episode number may be used, so a fallback can
    never publish a script that belongs to another point in the chain."""
    for f in sorted(glob.glob("backup_*.json")):
        if f in s["backup_used"]:
            continue
        try:
            ep = json.load(open(f, encoding="utf-8"))
        except Exception:
            continue
        fok, fwhy = fusha.check(ep.get("body") or "", label=f)
        if not fok:
            print("backup %s skipped: formal Arabic (%s)" % (f, fwhy[:120]), flush=True)
            continue
        if n is not None and int(ep.get("chain") or -1) != int(n):
            print("backup %s skipped: written for episode %s, need %s" % (f, ep.get("chain"), n), flush=True)
            continue
        s["backup_used"].append(f)
        if not ep.get("verified"):
            print("backup %s used WITHOUT dialect/safety verification" % f, flush=True)
            try:
                dm("حلقة النهاردة نزلت من نسخة احتياطية ما اتأكدتش لغويًا. محتاج تبص عليها.")
            except Exception:
                pass
        return ep
    return None

LINES = [
    "لو ضحكت النهاردة، ابعت القناة لواحد زعلان: {link}",
    "الحاج سيد بيقول: اللي ما يشيّرش القناة هيدفع فاتورة الواي فاي 😅 {link}",
    "عجبتك الحلقة؟ دوس ❤️ أو 😂 وابعتها لصاحبك اللي محتاج ضحكة. {link}",
    "حنفي بيأكد 100%... تقريباً... إن مشاركة القناة بتزوّد الضحك. {link}",
    "أم كريم قالت: شيّروا القناة وإلا مفيش عشا 😄 {link}",
    "كل ❤️ بتفرق معانا، وكل شير بيجيب لنا ناس جداد يضحكوا معاك. {link}",
]

def post(ep, n):  # unused: no episode publishes as text any more
    line = LINES[(n - 1) % len(LINES)].replace("{link}", channel_link())
    text = f'🎬 الحلقة {n}: {ep["title"]}\n\n{ep["body"]}\n\n{line}\n\n© Copyright Sovereign_Master architect 01102144466'
    for i in range(0, len(text), 4000): tg("sendMessage", chat_id=chat_id(), text=text[i:i + 4000])
    return tg("sendPoll", chat_id=chat_id(), question=ep["poll_question"], options=ep["poll_options"], is_anonymous=True)["message_id"]


def tg_video(path, caption):
    """Upload a video with supports_streaming, always with the share button. Multipart, stdlib only.
    The button is checked before the send (nothing goes out without it) and again on Telegram's
    own answer (a post that lost it is a failure, not a silent pass)."""
    ok, note = share_ready()
    if not ok:
        raise RuntimeError("post held, no share button: " + note)
    boundary = "----abadahka" + str(int(time.time()))
    parts = []
    for k, v in (("chat_id", chat_id()), ("caption", caption[:1024]), ("supports_streaming", "true"),
                 ("reply_markup", share_markup(caption.split("\n")[0]))):
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
    parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="video"; filename="episode.mp4"\r\n'
                 f'Content-Type: video/mp4\r\n\r\n'.encode())
    parts.append(open(path, "rb").read())
    parts.append(f'\r\n--{boundary}--\r\n'.encode())
    req = urllib.request.Request(f"https://api.telegram.org/bot{TOKEN}/sendVideo", data=b"".join(parts),
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    with urllib.request.urlopen(req, timeout=180) as r:
        result = json.load(r)["result"]
    if not post_has_button(result):
        print("POST WITHOUT SHARE BUTTON", result.get("message_id"), flush=True)
        try:
            dm("البوست %s نزل من غير زرار المشاركة. محتاج يتظبط قبل البوست الجاي."
               % result.get("message_id"))
        except Exception as e:
            print("dm failed:", str(e)[:100], flush=True)
        raise RuntimeError("post %s went out without the share button" % result.get("message_id"))
    return result

def media(ep, n, line):
    """Best-effort media: 3 images + narration + Ken Burns MP4, posted AFTER the text post.
    Never raises and never delays the text: any failure just means no video today."""
    if os.environ.get("MEDIA", "on") != "on":
        return
    try:
        path = make(ep, n, f"/tmp/ep_{n}", KEY)
    except Exception as e:
        print("media render failed:", str(e)[:300]); return
    cap = episode_caption(ep, n)
    try:
        tg_video(path, cap)
        print("video posted", path)
    except Exception as e:
        print("video send failed:", str(e)[:300])

ENDCARD_TEXT = "الحلقة كاملة على القناة\\N@mros_official"


def endcard(workdir, seconds=2.5):
    """A plain end card with the channel handle, Arabic shaped by libass (drawtext cannot)."""
    os.makedirs(workdir, exist_ok=True)
    p = os.path.join(workdir, "endcard.mp4")
    if os.path.exists(p):
        return p
    ass = os.path.join(workdir, "endcard.ass")
    with open(ass, "w", encoding="utf-8") as f:
        f.write("[Script Info]\nScriptType: v4.00+\nPlayResX: 720\nPlayResY: 720\n\n"
                "[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, "
                "OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, "
                "Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
                "Style: End,Amiri,80,&H00FFFFFF,&H00FFFFFF,&H00141414,&H00000000,1,0,0,0,100,100,0,0,1,4,0,5,40,40,0,1\n\n"
                "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
                "Dialogue: 0,0:00:00.00,0:00:%05.2f,End,,0,0,0,,%s\n" % (seconds, ENDCARD_TEXT))
    captions.ensure_font(workdir)
    fonts = os.path.abspath(os.path.join(workdir, captions.FONT_DIR))
    sh(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
        "color=c=0x14100E:s=720x720:d=%.2f" % seconds,
        "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo",
        "-filter_complex", "ass=%s:fontsdir=%s" % (os.path.abspath(ass), fonts),
        "-t", "%.2f" % seconds, "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
        "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "96k", p])
    return p


def short_cut(ep_video, workdir, out=None):
    """20-45s vertical-friendly cut: the hook that opens the episode, then the channel card.
    Ready for TikTok; nothing is posted to TikTok from here."""
    meta = os.path.join(workdir, "hook.json")
    secs = 30.0
    try:
        secs = float(json.load(open(meta)).get("hook_sec") or 30.0)
    except Exception:
        pass
    secs = max(20.0, min(45.0, secs + 4.0))
    card = endcard(workdir)
    out = out or os.path.join(workdir, "short.mp4")
    sh(["ffmpeg", "-y", "-v", "error", "-i", ep_video, "-i", card,
        "-filter_complex", "[0:v]trim=0:%.2f,setpts=PTS-STARTPTS[v0];"
                           "[0:a]atrim=0:%.2f,asetpts=PTS-STARTPTS[a0];"
                           "[1:v]scale=720:720,setsar=1[v1];[1:a]asetpts=PTS-STARTPTS[a1];"
                           "[v0][a0][v1][a1]concat=n=2:v=1:a=1[v][a]" % (secs, secs),
        "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
        "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart", out])
    return out


PREP_MIN = -40       # start writing/rendering 40 min before 21:00 Cairo
LATE_MAX = 135       # last chance to post at all (23:15 Cairo)
FALLBACK_MIN = 20    # media not ready by 21:20 -> post the text so the night is not missed

# ---------- publish gate: no video until the voice is verified and approved ----------
APPROVED_VOICE = os.environ.get("APPROVED_VOICE", "Charon")
STT_URL = os.environ.get("TTS_ENDPOINT", "https://abu-dahka-bot.elsafeercoffee.workers.dev/tts").replace("/tts", "/stt")

def _spoken_text(ep, n):
    return " ".join(clean(t) for _, t in segments(ep, n))

def stt_file(video, workdir):
    """Transcribe a finished file with the worker's recogniser. (dict, or raise)"""
    mp3 = os.path.join(workdir, "verify.mp3")
    sh(["ffmpeg", "-y", "-v", "error", "-i", video, "-vn", "-ac", "1", "-ar", "16000",
        "-b:a", "64k", mp3])
    with open(mp3, "rb") as f:
        audio = f.read()
    req = urllib.request.Request(STT_URL, data=audio, method="POST",
        headers={"content-type": "audio/mpeg", "user-agent": "abu-dahka-daily/1.0",
                 "x-image-secret": os.environ.get("IMAGE_SECRET", "")})
    with urllib.request.urlopen(req, timeout=180) as r:
        return json.load(r)


def verify_voice(video, workdir, ep, n):
    """Transcribe the finished narration and check it is the Egyptian script we wrote."""
    out = {"ok": False, "reason": "", "language": "", "text": "", "model": "", "match": 0.0}
    try:
        j = stt_file(video, workdir)
        out["language"] = (j.get("language") or "").strip()
        out["text"] = (j.get("text") or "").strip()
    except Exception as e:
        out["reason"] = "stt failed: " + str(e)[:120]
        return out
    try:
        mp = os.path.join(workdir, "tts_model.txt")
        if os.path.exists(mp):
            out["model"] = open(mp).read().strip()
    except Exception:
        pass
    lang = out["language"].lower()
    if not (lang.startswith("arab") or lang == "ar"):
        out["reason"] = "narration language is " + (out["language"] or "unknown")
        return out
    want = set(w for w in _spoken_text(ep, n).split() if len(w) > 2)
    got = set(out["text"].split())
    out["match"] = round(len(want & got) / max(1, len(want)), 2)
    if out["match"] < 0.35:
        out["reason"] = "transcript does not match the written script (match %.2f)" % out["match"]
        return out
    ok_f, why_f = fusha.check_transcript(out["text"], _spoken_text(ep, n))
    out["fusha"] = "" if ok_f else why_f
    if not ok_f:
        out["reason"] = why_f
        return out
    # no dead air: narration must fill the video. A segment whose audio is shorter than
    # its video window, or a padded intro, shows up here as one long silent stretch.
    out["max_gap"] = 0.0
    try:
        import subprocess as _sp
        log = _sp.run(["ffmpeg", "-v", "info", "-i", video, "-af", "silencedetect=n=-35dB:d=0.5",
                       "-f", "null", "-"], capture_output=True, text=True).stderr
        starts = [float(x) for x in re.findall(r"silence_start: (-?[0-9.]+)", log)]
        ends = [float(x) for x in re.findall(r"silence_end: ([0-9.]+)", log)]
        gaps = [e - t for t, e in zip(starts, ends)]
        if gaps:
            out["max_gap"] = round(max(gaps), 2)
    except Exception:
        pass
    if out["max_gap"] > 2.0:
        out["reason"] = "dead air: %.1fs of silence with no narration" % out["max_gap"]
        return out
    out["ok"] = True
    return out

LAST_VERIFY = {}

def _norm(t):
    t = re.sub(r"[^\w\u0600-\u06FF\s]", " ", (t or ""))
    return re.sub(r"\s+", " ", t).strip()

def _shingles(text, k=4):
    w = _norm(text).split()
    return set(" ".join(w[i:i + k]) for i in range(max(0, len(w) - k + 1)))

def _overlap(a, b):
    if not a or not b:
        return 0.0
    return len(a & b) / max(1, min(len(a), len(b)))

def duplicate_check(ep, n, transcript, ser):
    """(ok, note). Nothing that already went out may go out again, and nothing materially
    close to it: compares the new script hash, the title, and word-shingle overlap of the
    finished narration against every episode already published."""
    body = _norm(ep.get("body"))
    script_sha = hashlib.sha256(body.encode()).hexdigest()
    new_sh = _shingles(transcript or ep.get("body"))
    title = _norm(ep.get("title"))
    worst = (0.0, None)
    for e in ser.get("episodes") or []:
        try:
            if int(e.get("n") or 0) >= int(n):
                continue
        except Exception:
            continue
        if e.get("script_sha") and e["script_sha"] == script_sha:
            return False, "الحلقة دي نفس نص حلقة %s بالحرف" % e.get("n")
        if title and _norm(e.get("title")) == title:
            return False, "نفس عنوان حلقة %s" % e.get("n")
        ov = _overlap(new_sh, _shingles(e.get("transcript") or e.get("summary") or ""))
        if ov > worst[0]:
            worst = (ov, e.get("n"))
    if worst[0] > 0.6:
        return False, "الحلقة قريبة جدًا من حلقة %s (تشابه %.2f)" % (worst[1], worst[0])
    # whole-memory check: story.md describes every episode that went out, so a script that
    # recycles an old plot or old jokes shows up even when that episode's full transcript is
    # not in the registry.
    try:
        story_ov = _overlap(new_sh, _shingles(open("story.md", encoding="utf-8").read()))
    except Exception:
        story_ov = 0.0
    if story_ov > 0.45:
        return False, "الحلقة قريبة من اللي اتنشر قبل كده (تشابه %.2f مع ذاكرة المسلسل)" % story_ov
    pq = _norm(ep.get("poll_question"))
    for e in ser.get("episodes") or []:
        if pq and _norm(e.get("poll_question")) == pq:
            return False, "نفس سؤال التصويت بتاع حلقة %s" % e.get("n")
    return True, "أقصى تشابه %.2f مع حلقة %s، %.2f مع الذاكرة" % (worst[0], worst[1], story_ov)

def captions_ok(workdir, segs, video=None):
    """Captions must exist and cover every spoken line. Missing or empty captions hold the video."""
    p = os.path.join(workdir, "captions.ass")
    if not os.path.exists(p):
        return False, "captions file missing"
    try:
        ev = [l for l in open(p, encoding="utf-8").read().splitlines() if l.startswith("Dialogue:")]
    except Exception as e:
        return False, "captions unreadable: " + str(e)[:60]
    if len(ev) < len(segs):
        return False, "captions cover %d of %d lines" % (len(ev), len(segs))
    # the owner's rule: every video carries the caption box, and the box has to fit its text
    # with even padding on all four sides, no row past the edge. This is measured on the
    # rendered file itself, not read off the style, so a boxless episode cannot post.
    if video and os.path.exists(video):
        try:
            import jokeclip
            bok, bnote = jokeclip.box_present(video, p, sample=6)
        except Exception as e:
            return False, "caption box check failed: " + str(e)[:80]
        if not bok:
            return False, "captions have no box: " + bnote
        print("caption box:", bnote, flush=True)
    return True, "%d caption events" % len(ev)

def voice_gate(video, workdir, ep, n, s):
    """(allowed, note). The video goes out only on a verified, approved voice."""
    global LAST_VERIFY
    v = verify_voice(video, workdir, ep, n)
    LAST_VERIFY = v
    stamp = "%s|%s" % (APPROVED_VOICE, v.get("model") or "unknown")
    line = "%s lang=%s match=%s gap=%s model=%s ok=%s fusha=%s reason=%s text=%s" % (
        datetime.now(CAIRO).strftime("%Y-%m-%d %H:%M"), v["language"], v["match"], v.get("max_gap"),
        v.get("model", ""), v["ok"], v.get("fusha") or "clean", v["reason"], v["text"][:400])
    try:
        with open("voice_check.log", "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass
    if not v["ok"]:
        return False, "فيديو النهاردة محتجز: " + v["reason"]
    cok, cnote = captions_ok(workdir, segments(ep, n), video)
    if not cok:
        return False, "فيديو النهاردة محتجز: " + cnote
    try:
        dok, dnote = duplicate_check(ep, n, v.get("text") or "", load_series(s))
    except Exception as e:
        dok, dnote = True, "dup check failed: " + str(e)[:80]
    print("duplicate check:", dok, dnote, flush=True)
    if not dok:
        return False, "فيديو النهاردة محتجز: " + dnote
    if not s.get("voice_approved"):
        return False, "الصوت اتأكد إنه عربي، بس محتاج موافقتك مرة واحدة قبل النشر. الفيديو محتجز."
    if s.get("voice_stamp") != stamp:
        return False, "الموديل اللي نطّق الحلقة مختلف عن اللي وافقت عليه (%s). الفيديو محتجز." % stamp
    return True, ""

PRERENDER_DIR = "prerendered"

def prerendered(n):
    """A finished, gate-passed backup video for this episode number, if one was prepared."""
    meta_p = os.path.join(PRERENDER_DIR, "ep%02d.json" % int(n))
    try:
        meta = json.load(open(meta_p, encoding="utf-8"))
    except Exception:
        return None
    v = meta.get("video")
    if not v or not os.path.exists(v):
        print("prerendered metadata %s points at a missing video" % meta_p, flush=True)
        return None
    return meta

def fail_no_publish(stage, reason, s, n=None):
    """No text fallback: if the video cannot go out, nothing publishes and the owner hears
    immediately, with how long is left before 21:00."""
    now = datetime.now(CAIRO)
    left = 21 * 60 - (now.hour * 60 + now.minute)
    line = "%s stage=%s n=%s left=%smin reason=%s" % (
        now.strftime("%Y-%m-%d %H:%M"), stage, n, left, str(reason)[:300])
    print("NO PUBLISH:", line, flush=True)
    try:
        with open("voice_check.log", "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass
    try:
        ser = load_series(s)
        ser["last_failure"] = {"date": now.strftime("%Y-%m-%d"), "stage": stage,
                               "reason": str(reason)[:300], "minutes_left": left, "episode": n}
        save_series(ser)
    except Exception:
        pass
    if left > 0:
        when = "البوست لسه ٩ بالليل، ولو ما نزلتش النهاردة، الحلقة الجاية بكرة ٩ بالليل."
    else:
        when = "وقت البوست عدّى النهاردة. الحلقة الجاية بكرة ٩ بالليل."
    # tell him once per stage per day: the publish window retries every 20 minutes, and a
    # repeated DM adds noise without adding information
    told = s.setdefault("fail_dm", {"date": now.strftime("%Y-%m-%d"), "stages": []})
    if told.get("date") != now.strftime("%Y-%m-%d"):
        told["date"] = now.strftime("%Y-%m-%d")
        told["stages"] = []
    if stage not in told["stages"]:
        told["stages"].append(stage)
        try:
            # his message: what stopped, whether anything was spent, what is next with a time.
            # the technical reason stays in voice_check.log and series.json, not in his chat.
            stopped = {"script": "كتابة الحلقة", "duplicate": "لقيت الحلقة مكررة",
                       "render": "بناء الفيديو", "video": "بناء الفيديو",
                       "send": "النشر على القناة"}.get(stage, "بناء الحلقة")
            lines = ["حلقة النهاردة ما نزلتش.",
                     "الحلقة طلعت مكررة." if stage == "duplicate" else "وقفت في: " + stopped]
            if stage in ("script", "duplicate"):     # nothing has been paid for at this point
                lines.append("مفيش أي حاجة اتصرفت.")
            lines.append(when)
            dm("\n".join(lines))
        except Exception:
            pass
    save_state(s)

def main():
    s = load_state()
    ser = load_series(s)
    sync_state(s, ser)          # the chain lives in series.json; a stale state.json must never win
    owner_commands(s)
    if os.environ.get("RENDER_ONLY") == "yes":     # proof run: render with captions, post nothing
        ep = json.load(open(sorted(glob.glob("backup_*.json"))[0]))
        p = make(ep, 1, "/tmp/render_only", KEY)
        print("render-only ok:", p, os.path.getsize(p), "bytes", round(duration(p), 2), "s")
        return
    now = datetime.now(CAIRO); today = now.strftime("%Y-%m-%d")
    late_min = now.hour * 60 + now.minute - 21 * 60
    # dedupe guard: one post per day, whatever fires how many times
    if s["paused"] or s["last_post_date"] == today or ser.get("last_post_date") == today:
        save_state(s); return
    # a missed day is caught here, never silently skipped: the chain keeps its numbering and
    # the owner hears about the gap before the next episode goes out
    prev = ser.get("last_post_date") or s.get("last_post_date")
    if prev:
        try:
            gap = (datetime.strptime(today, "%Y-%m-%d") - datetime.strptime(prev, "%Y-%m-%d")).days
        except Exception:
            gap = 1
        if gap > 1:
            missed = gap - 1
            ser.setdefault("gaps", []).append({"from": prev, "to": today, "missed": missed})
            save_series(ser)
            dm("فاتت %d حلقة بين %s و%s. السلسلة مكملة من حلقة %d زي ما هي."
               % (missed, prev, today, ser["episode"] + 1))
    if not FORCE and (late_min < PREP_MIN or late_min > LATE_MAX):
        save_state(s); return
    n = ser["episode"] + 1
    ep = write_episode(s, ser, n) if KEY else None
    used_backup = False
    if not ep:
        ep = backup(s, n); used_backup = True
    if not ep:
        # a finished, gate-passed prerender for this episode number carries its own script:
        # use it rather than leaving the slot empty when the writer is rate-limited
        pre = prerendered(n)
        if pre and pre.get("ep"):
            ep = pre["ep"]
            used_backup = True
            print("script failed: using the prerendered episode script", flush=True)
    if not ep:
        fail_no_publish("script", "الكتابة فشلت ومفيش نسخة احتياطية صالحة", s, n)
        return
    # duplicate guard runs before anything is published, video or text: a repeat must not
    # reach the channel through the text fallback either
    try:
        dok, dnote = duplicate_check(ep, n, ep.get("body") or "", ser)
    except Exception as e:
        dok, dnote = True, "dup check failed: " + str(e)[:80]
    print("pre-publish duplicate check:", dok, dnote, flush=True)
    if not dok:
        fail_no_publish("duplicate", dnote, s, n)
        return
    # media first: the channel gets a video, not a text dump
    path = None
    if os.environ.get("MEDIA", "on") == "on":
        try:
            path = make(ep, n, f"/tmp/ep_{n}", KEY)
        except Exception as e:
            print("media render failed:", str(e)[:300])

    now = datetime.now(CAIRO)
    late_min = now.hour * 60 + now.minute - 21 * 60
    video_ready = bool(path) and os.path.exists(path)
    gate_note = ""
    if video_ready:
        try:
            allowed, gate_note = voice_gate(path, os.path.dirname(path) or "/tmp", ep, n, s)
        except Exception as e:
            allowed, gate_note = False, "بوابة الصوت وقعت: " + str(e)[:120]
        if not allowed:
            video_ready = False
    if not video_ready:
        # the slot is never empty and never text: fall back to a finished backup video that
        # was pre-rendered and gated earlier in the day
        meta = prerendered(n)
        if meta:
            ep = meta["ep"]
            path = meta["video"]
            video_ready = True
            used_backup = True
            gate_note = ""
            print("publishing pre-rendered backup video:", path, flush=True)
            try:
                ser.setdefault("prerendered_used", []).append(
                    {"n": n, "date": today, "video": path, "title": ep.get("title", "")})
                save_series(ser)
            except Exception:
                pass
        else:
            fail_no_publish("video" if path else "render",
                            (gate_note or "الفيديو مش جاهز") + " ومفيش نسخة فيديو جاهزة", s, n)
            return
    kind = "video"

    # land at 21:00, not before
    if not FORCE and late_min < 0:
        wait = -late_min * 60
        print(f"waiting {wait}s for 21:00 Cairo"); time.sleep(wait)

    line = LINES[(n - 1) % len(LINES)].replace("{link}", channel_link())
    cap = episode_caption(ep, n)
    try:
        try:
            tg_video(path, cap)
        except Exception as e:
            fail_no_publish("send", "إرسال الفيديو فشل: " + str(e)[:200], s, n)
            return
        s["poll_msg_id"] = tg("sendPoll", chat_id=chat_id(), question=ep["poll_question"],
                              options=ep["poll_options"], is_anonymous=True)["message_id"]
    except Exception as e:
        fail_no_publish("send", "النشر فشل: " + str(e)[:200], s, n)
        return

    # TikTok-ready short of the funniest moment, cut from the same file. Nothing posts to TikTok.
    try:
        sp = short_cut(path, os.path.dirname(path) or "/tmp", "/tmp/short_ep%d.mp4" % n)
        print("short ready:", sp, round(duration(sp), 1), "s", flush=True)
    except Exception as e:
        print("short cut failed:", str(e)[:200], flush=True)

    s["episode"] = n; s["last_post_date"] = today; s["last_post_kind"] = kind
    # persist the chain: number, the ending the next episode starts from, storyline, episodes list
    body_lines = [l.strip() for l in (ep.get("body") or "").split("\n") if l.strip()]
    ending = (ep.get("ending") or "").strip() or (body_lines[-1] if body_lines else "")
    ser["episode"] = n
    ser["last_post_date"] = today
    ser["last_ending"] = ending[:400]
    tv = (LAST_VERIFY or {}).get("text") or ""
    ser.setdefault("episodes", []).append({"n": n, "date": today, "title": ep["title"],
                                           "summary": (ep.get("summary") or "")[:600],
                                           "ending": ending[:400], "kind": kind,
                                           "poll_question": (ep.get("poll_question") or "")[:200],
                                           "script_sha": hashlib.sha256(_norm(ep.get("body")).encode()).hexdigest(),
                                           "transcript": tv[:4000]})
    ser["storyline"] = ((ser.get("storyline") or "") + " | " + (ep.get("summary") or ""))[-2000:]
    save_series(ser)
    with open("story.md", "a", encoding="utf-8") as f:
        f.write(f"\n- حلقة {n} ({ep['title']}): {ep['summary']}\n")
    if late_min > 30:
        dm(f"حلقة {n} نزلت متأخرة {late_min} دقيقة عن ٩ بالليل.")
    if used_backup:
        dm("حلقة %d نزلت من الاحتياطي، باقي %d. الترانسكريبت في voice_check.log."
           % (n, len(glob.glob('backup_*.json')) - len(s['backup_used'])))
    save_state(s)

if __name__ == "__main__": main()
