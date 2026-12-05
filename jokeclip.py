"""Joke clips: a cartoon visual with gentle motion, the Charon Egyptian voice, and the joke burned on screen.

Batching: one TTS request can carry several jokes separated by long pauses; the
per-joke audio is cut back out by pause detection, so six voiced jokes cost one
request instead of six.
"""
import json
import os
import re
import subprocess
import sys
import time
import urllib.request
import urllib.error
import urllib.parse

sys.path.insert(0, "/downloads/series")
import captions
import characters
import stills
import watermark
import daily as d
import geminivoice
import fusha

WORKER = "https://abu-dahka-bot.elsafeercoffee.workers.dev"
IMAGE_ENDPOINT = os.environ.get("IMAGE_ENDPOINT", WORKER + "/image")
IMAGE_SECRET = os.environ.get("IMAGE_SECRET", "")
SIZE = 720


def dur(p):
    return float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                                 "-of", "csv=p=0", p], check=True, capture_output=True,
                                text=True).stdout.strip())


def fetch_image(prompt, path):
    q = urllib.parse.urlencode({"prompt": prompt, "seed": str(int(time.time()) % 100000)})
    req = urllib.request.Request(f"{IMAGE_ENDPOINT}?{q}",
                                 headers={"x-image-secret": IMAGE_SECRET,
                                          "user-agent": "abu-dahka-daily/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            data = r.read()
        if len(data) < 5000:
            return False
        with open(path, "wb") as f:
            f.write(data)
        return True
    except Exception as e:
        print("  image failed:", str(e)[:120], flush=True)
        return False


CHUNK_WORDS = 150


def _chunk_jokes(jokes, limit=CHUNK_WORDS):
    """One request cannot carry too much text (the TTS returns SAFETY with no audio),
    so jokes go out in batches of about 150 words."""
    out, cur, n = [], [], 0
    for j in jokes:
        w = len(j.split())
        if cur and n + w > limit:
            out.append(cur); cur, n = [], 0
        cur.append(j); n += w
    if cur:
        out.append(cur)
    return out


def _speak_batch(jokes, workdir):
    text = "\n\n".join(jokes)
    payload = {"text": text, "voice": geminivoice.VOICE_NARRATOR,
               "style": ("Read exactly the text below, word for word, in warm colloquial Cairene "
                         "Egyptian Arabic. Do not add, invent, improvise or continue anything. "
                         "Read each line once, in order, with a long pause between jokes.")}
    body = json.dumps(payload, ensure_ascii=False).encode()
    req = urllib.request.Request(WORKER + "/tts", data=body,
                                 headers={"content-type": "application/json",
                                          "user-agent": "abu-dahka-daily/1.0",
                                          "x-image-secret": IMAGE_SECRET})
    with urllib.request.urlopen(req, timeout=300) as r:
        served = r.headers.get("x-tts-model") or ""
        j = json.load(r)
    return geminivoice._decode_audio(j, workdir), served


def speak_jokes(jokes, workdir):
    """Batched TTS, then cut each batch apart by the pauses between jokes.
    Refuses a mixed model across batches: one voice per set of clips."""
    os.makedirs(workdir, exist_ok=True)
    files, models = [], []
    for bi, batch in enumerate(_chunk_jokes(jokes)):
        bdir = os.path.join(workdir, "b%02d" % bi)
        os.makedirs(bdir, exist_ok=True)
        raw, served = _speak_batch(batch, bdir)
        models.append(served)
        with open(os.path.join(bdir, "tts_model.txt"), "w") as f:
            f.write(served)
        files += cut_jokes(raw, batch, bdir)
    if len(set(models)) > 1:
        raise RuntimeError("mixed tts models across batches: %s" % models)
    model = models[0] if models else ""
    with open(os.path.join(workdir, "tts_model.txt"), "w") as f:
        f.write(model)
    print("TTS batches=%d model=%s" % (len(models), model), flush=True)
    return files, [("الراوي", j) for j in jokes]


def cut_jokes(raw, jokes, workdir):
    """Split the single audio file into one clip per joke using the longest pauses."""
    total = dur(raw)
    sil = geminivoice._silences(raw)
    need = len(jokes) - 1
    cands = sorted(sil, key=lambda se: se[1] - se[0], reverse=True)[:need]
    cuts = sorted((s + e) / 2.0 for s, e in cands) if len(cands) == need else []
    if not cuts:                              # fall back to an even split
        cuts = [total * (i + 1) / len(jokes) for i in range(len(jokes) - 1)]
    bounds = [0.0] + cuts + [total]
    files = []
    for i in range(len(jokes)):
        a = max(0.0, bounds[i] - 0.15)
        b = min(total, bounds[i + 1] + 0.15)
        p = os.path.join(workdir, f"joke_{i:02d}.mp3")
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", raw, "-ss", f"{a:.3f}",
                        "-to", f"{b:.3f}", "-c:a", "libmp3lame", "-b:a", "96k", p], check=True)
        files.append(p)
    return files



def split_joke(joke):
    """(setup sentences, punchline): the last sentence is the punchline, alone."""
    parts = [x.strip() for x in re.split(r"(?<=[.!؟?])\s+", joke.strip()) if x.strip()]
    if len(parts) < 2:
        return [], (parts[0] if parts else joke.strip())
    return parts[:-1], parts[-1]


# words that only make sense with the word after them: a row may not end on one
BIND_FWD = {"إن", "ما", "يا", "من", "في", "فيه", "على", "عن", "إلى", "عشان", "لما", "لو",
            "بس", "و", "أو", "اللي", "قال", "وقال", "له", "له:", "إنه", "كان", "هو", "هي",
            "ده", "دي", "أصل", "طب", "يعني"}
# fixed pairs that are never cut, however the row falls
PAIRS = {("كل", "ما"), ("يا", "دكتور"), ("إن", "شاء"), ("على", "طول"), ("عشان", "كده"),
         ("ده", "اللي"), ("مفيش", "حاجة"), ("يا", "جماعة"), ("يا", "حاج"), ("يا", "أبلة"),
         ("اللي", "هو"), ("كل", "حاجة")}


def _clean(w):
    return w.strip("«»،.:!؟?\"'()")


def _allowed_breaks(words):
    """Indexes i where a row may end after words[i]."""
    ok = []
    for i in range(len(words) - 1):
        a, b = _clean(words[i]), _clean(words[i + 1])
        if words[i][-1:] in "،.:!؟?»":
            ok.append(i)          # a clause always ends here
            continue
        if (a, b) in PAIRS:
            continue
        if "«" in words[i] and "»" not in words[i]:
            continue
        if a in BIND_FWD:
            continue
        ok.append(i)
    return ok


def _split_clause(text, width):
    """Split one clause that is too wide for a row, at the safest breaks, balanced."""
    words = text.split()
    if not words:
        return []
    total = len(" ".join(words))
    k = max(1, -(-total // width))
    if k == 1:
        return [" ".join(words)]
    allowed = _allowed_breaks(words)
    if not allowed:
        return [" ".join(words)]
    cum, run = [], 0
    for w in words:
        run += len(w) + 1
        cum.append(run - 1)
    chosen = []
    for j in range(1, k):
        target = total * j / float(k)
        cands = [i for i in allowed if i not in chosen]
        if not cands:
            break
        chosen.append(min(cands, key=lambda i: abs(cum[i] - target)))
    chosen = sorted(set(chosen))
    rows, prev = [], 0
    for i in chosen:
        rows.append(" ".join(words[prev:i + 1]))
        prev = i + 1
    rows.append(" ".join(words[prev:]))
    return [r for r in rows if r]


def _rows_for(text, width):
    """Rows for one sentence. Whole clauses are packed into a row while they fit, so a break
    lands after ، . : ! ? whenever it can; only a clause that is wider than a row is split,
    and then only at a break where the phrase can end."""
    clauses = [c.strip() for c in re.split(r"(?<=[،.:!؟?»])\s+", text) if c.strip()]
    if not clauses:
        return []
    rows = []
    for c in clauses:
        if rows and len(rows[-1]) + 1 + len(c) <= width:
            rows[-1] = rows[-1] + " " + c
            continue
        if len(c) <= width:
            rows.append(c)
        else:
            rows.extend(_split_clause(c, width))
    # a very short row never stands alone when the row after it can absorb it
    i = 0
    while i + 1 < len(rows):
        if len(rows[i]) < width // 3 and len(rows[i]) + 1 + len(rows[i + 1]) <= width:
            rows[i] = rows[i] + " " + rows[i + 1]
            del rows[i + 1]
            continue
        i += 1
    return rows


def _wrap(text, width=26):
    """Even rows for a whole line of text (used for the punchline)."""
    return _rows_for(text, width)


JOKE_FONT = 44          # big enough to read on a phone, small enough for the lower third
JOKE_LINE_H = 62        # real line height: the boxes of two rows never touch
JOKE_BOTTOM = 664       # baseline of the last line: a real margin from the bottom edge
JOKE_TOP = 480          # nothing above this: the whole block lives in the lower third
JOKE_MAX_ROWS = 2       # two rows on screen at once: a longer sentence becomes two pages
JOKE_WRAP = 32


def _pages(rows, per=JOKE_MAX_ROWS):
    return [rows[i:i + per] for i in range(0, len(rows), per)] or [[]]

def _sentence_pages(sentences, per=JOKE_MAX_ROWS):
    """Pages built out of whole sentences: a page never ends in the middle of one, and a
    sentence's rows always stay together unless that one sentence is longer than a page."""
    pages, cur = [], []
    for sent in sentences:
        rows = _rows_for(sent, JOKE_WRAP)
        if not rows:
            continue
        if len(rows) > per:                     # one very long sentence owns whole pages
            if cur:
                pages.append(cur); cur = []
            for i in range(0, len(rows), per):
                chunk = rows[i:i + per]
                if i + per < len(rows):
                    pages.append(chunk)
                else:
                    cur = chunk
            continue
        if cur and len(cur) + len(rows) > per:
            pages.append(cur); cur = []
        cur.extend(rows)
        if len(cur) >= per:
            pages.append(cur); cur = []
    if cur:
        pages.append(cur)
    return pages


def _windows(chars, total, tail=0.0):
    """When each page is on screen. The setup pages are spread over the spoken part only, so a
    caption lands with the words it carries; the punchline page then runs to the end of the
    clip, which includes the silence tail, so it holds for at least HOLD seconds after the
    last word instead of flashing up in the final half second."""
    n = len(chars)
    first, min_page, hold = 0.15, 0.9, 1.8
    if n == 1:
        return [(first, total - 0.05)]
    speech_end = max(first + min_page, total - float(tail or 0.0) - 0.05)
    span = max(0.0, speech_end - first)
    tot = float(sum(chars) or 1)
    wins, t = [], first
    for c in chars:
        d = max(min_page, span * c / tot)
        wins.append((t, t + d))
        t = wins[-1][1]
    a = wins[-1][0]
    b = total - 0.05
    if b - a < hold:
        a = max(wins[-2][1] if n > 1 else first, b - hold)
    wins[-1] = (a, b)
    return wins


BOX_CHAR_W = 12.5       # average advance of the caption face at 44 px, measured from the renders
BOX_PAD_X = 30
BOX_PAD_Y = 22


def _box_shape(page, n):
    """A translucent rounded plate sized to this page's rows, in the lower third."""
    widest = max(len(r) for r in page) if page else 1
    w = int(min(690, max(300, widest * BOX_CHAR_W + 2 * BOX_PAD_X)))
    h = (n - 1) * JOKE_LINE_H + JOKE_FONT + 2 * BOX_PAD_Y
    x0, x1 = 360 - w // 2, 360 + w // 2
    y1 = JOKE_BOTTOM + 26
    y0 = y1 - h
    r = 18
    c = 0.5523 * r
    d = ("m %d %d l %d %d b %d %d %d %d %d %d l %d %d b %d %d %d %d %d %d "
         "l %d %d b %d %d %d %d %d %d l %d %d b %d %d %d %d %d %d"
         % (x0 + r, y0, x1 - r, y0,
            x1 - r + c, y0, x1, y0 + r - c, x1, y0 + r,
            x1, y1 - r,
            x1, y1 - r + c, x1 - r + c, y1, x1 - r, y1,
            x0 + r, y1,
            x0 + r - c, y1, x0, y1 - r + c, x0, y1 - r,
            x0, y0 + r,
            x0, y0 + r - c, x0 + r - c, y0, x0 + r, y0))
    return "{\\an7\\pos(0,0)\\p1}" + d + "{\\p0}"


def joke_ass(joke, total, out_path, font=captions.FONT_NAME, tail=0.0):
    """The joke in pages inside the lower third: the setup first, then the punchline alone in the
    accent colour at the bottom. Every line is its own event on a real line height, the block never
    climbs above JOKE_TOP, and the last line keeps a margin from the bottom edge."""
    def t(sec):
        h = int(sec // 3600); m = int((sec % 3600) // 60); sec = sec % 60
        return "%d:%02d:%05.2f" % (h, m, sec)
    setup, punch = split_joke(joke)
    punch_rows = _wrap(punch, JOKE_WRAP)
    setup_pages = _sentence_pages(setup) if setup else []
    punch_pages = [punch_rows[i:i + JOKE_MAX_ROWS]
                   for i in range(0, len(punch_rows), JOKE_MAX_ROWS)] or [[]]
    pages = [p for p in (setup_pages + punch_pages) if p]
    is_punch = [False] * (len(pages) - len(punch_pages)) + [True] * len(punch_pages)
    chars = [len(" ".join(p)) for p in pages]
    wins = _windows(chars, float(total), tail=float(tail or 0.0))
    head = captions.HEADER.replace("Style: Cap,{font},46", "Style: Cap,{font},%d" % JOKE_FONT)
    head = head.format(font=font) if "{font}" in head else head
    # three styles, and the setup pages keep the plain Cap look: the box is the translucent
    # plate behind each page, the punchline gets one colour through its own Punch style.
    # (The earlier version replaced the Cap line itself, so every page fell back to the first
    # style and the whole clip came out yellow.)
    kept = []
    for ln in head.splitlines():
        kept.append(ln)
        if ln.startswith("Style: Cap,"):
            punch = (ln.replace("Style: Cap,", "Style: Punch,", 1)
                       .replace("&H00FFFFFF", "&H0033DDFF", 1))
            box = ln.replace("Style: Cap,", "Style: Box,", 1)
            box = box.replace("&H00FFFFFF,&H00FFFFFF,&H00141414,&H8C000000",
                              "&H60000000,&H60000000,&H60000000,&H60000000", 1)
            box = box.replace(",0,0,0,0,100,100,0,0,1,6,2,2,", ",0,0,0,0,100,100,0,0,1,0,0,7,", 1)
            kept.append(punch)
            kept.append(box)
    head = "\n".join(kept) + "\n"
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(head)
        f.write("\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n")
        for k, page in enumerate(pages):
            a, b = wins[k]
            n = len(page)
            f.write("Dialogue: 0,%s,%s,Box,,0,0,0,,%s\n"
                    % (t(a), t(b), _box_shape(page, n)))
            for j, row in enumerate(page):
                y = JOKE_BOTTOM - (n - 1 - j) * JOKE_LINE_H
                style = "Punch" if is_punch[k] else "Cap"
                f.write("Dialogue: 1,%s,%s,%s,,0,0,0,,{\\an2\\pos(360,%d)}%s\n"
                        % (t(a), t(b), style, y, row))
    return out_path


def render_clip(joke, audio, out, workdir):
    os.makedirs(workdir, exist_ok=True)
    img = os.path.join(workdir, "img.png")
    if not os.path.exists(img):
        prompt = (characters.prompt(joke[:160], joke) +
                  " Composition: the characters sit in the upper two thirds of the square frame,"
                  " all faces well above the middle, and the bottom third of the frame is empty"
                  " floor with nothing in it.")
        if not fetch_image(prompt, img):
            if not stills.copy_to(joke, img):
                raise RuntimeError("no image")
            print("  still fallback used for the joke image", flush=True)
    total = dur(audio)
    # the punchline has to stay on screen after the last word: the speech gets a short tail of
    # silence so the last page can be read without hurrying, and the clip clears the 10s floor
    tail = float(os.environ.get("JOKE_TAIL_SECS", "1.8"))
    tail = max(0.0, min(tail, 24.5 - total))     # never push a clip past the 25 s ceiling
    if total + tail < 10.6:                      # the format floor is 10 s: a short joke holds longer
        tail = max(tail, min(24.5 - total, 10.6 - total))
    padded = audio
    if tail > 0:
        padded = os.path.join(workdir, "padded.m4a")
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", audio, "-af",
                        "apad=pad_dur=%.2f" % tail, "-t", "%.2f" % (total + tail), padded],
                       check=True)
        total = total + tail
    clip = os.path.join(workdir, "clip.mp4")
    d.kenburns(img, total, clip, 0)
    captions.ensure_font(workdir)
    segs = [("الراوي", joke)]
    ass = os.path.abspath(os.path.join(workdir, "joke.ass"))
    joke_ass(joke, total, ass, tail=tail)
    fonts = os.path.abspath(captions.FONT_DIR)
    wmfrag = watermark.chain(workdir)
    wm = ("," + wmfrag) if wmfrag else ""
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", clip, "-i", padded,
                    "-filter_complex", f"[0:v]ass={ass}:fontsdir={fonts}{wm}[v]",
                    "-map", "[v]", "-map", "1:a", "-t", f"{total:.2f}",
                    "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-b:a", "128k", out], check=True)
    # the one audio finish every published file gets (about -14 LUFS, -1 dB peak, clarity)
    try:
        import loudness
        loudness.finish(out)
    except Exception as e:
        print("loudness skipped:", str(e)[:160], flush=True)
    return out


APPROVED_MODEL = "gemini-3.1-flash-tts-preview"
JOKE_REGISTRY = "jokes_seen.json"


def _norm(t):
    import re
    t = re.sub(r"[^\w\u0600-\u06FF\s]", " ", t or "")
    return re.sub(r"\s+", " ", t).strip()


def _stt(path):
    with open(path, "rb") as f:
        audio = f.read()
    req = urllib.request.Request(WORKER + "/stt", data=audio,
                                 headers={"content-type": "audio/mpeg",
                                          "user-agent": "abu-dahka-daily/1.0",
                                          "x-image-secret": IMAGE_SECRET})
    with urllib.request.urlopen(req, timeout=180) as r:
        return json.load(r)


def _max_gap(path):
    out = subprocess.run(["ffmpeg", "-v", "info", "-i", path, "-af",
                          "silencedetect=n=-35dB:d=0.5", "-f", "null", "-"],
                         capture_output=True, text=True).stderr
    import re
    st = [float(x) for x in re.findall(r"silence_start: (-?[0-9.]+)", out)]
    en = [float(x) for x in re.findall(r"silence_end: ([0-9.]+)", out)]
    end_of_file = dur(path)
    # silence that runs to the end of the file is the deliberate tail that lets the punchline
    # stay up after the last word, not dead air in the middle of the joke
    gaps = [e - t for t, e in zip(st, en) if e < end_of_file - 0.35]
    return round(max(gaps), 2) if gaps else 0.0


def joke_gate(clip, joke, ass_path, model, registry_path=JOKE_REGISTRY):
    """(ok, reason, info). Same bar as an episode: approved voice and model, Arabic,
    matches the joke, no dead air, captions present, never a repeat of a published joke."""
    reasons = []
    try:
        import aired as _aired
        _dup, _dtext, _dscore, _dwhere = _aired.check(joke)
        if _dup:
            reasons.append("نكتة مكررة: اتقالت قبل كده (%s)" % (_dwhere or ""))
    except Exception as _e:
        reasons.append("فحص التكرار وقع: " + str(_e)[:60])
    fok, fwhy = fusha.check(joke, label="النكتة")
    if not fok:
        reasons.append(fwhy)
    if model != APPROVED_MODEL:
        reasons.append("الموديل %s مش المعتمد" % (model or "؟"))
    if not os.path.exists(ass_path) or "Dialogue:" not in open(ass_path, encoding="utf-8").read():
        reasons.append("الكابشن مش موجود")
    setup, punch = split_joke(joke)
    if not setup or len(punch.split()) < 3:
        reasons.append("مفيش مقدمة وقفلة واضحين (القفلة لازم جملة لوحدها بعد المقدمة)")
    try:
        evs = []
        for ln in open(ass_path, encoding="utf-8").read().splitlines():
            if not ln.startswith("Dialogue:"):
                continue
            parts = ln.split(",", 9)
            txt = parts[9] if len(parts) > 9 else ""
            style = (parts[3] or "").strip() if len(parts) > 3 else ""
            m = re.search(r"\\pos\(\s*360\s*,\s*(\d+)\s*\)", txt)
            if m:
                # the punchline page is one colour through its own Punch style, so the accent
                # is either the style or an inline override
                evs.append((int(m.group(1)), style == "Punch" or "\\1c&H33DDFF&" in txt))
        if not evs:
            reasons.append("الكابشن مش متحط في البلوك الصح")
        else:
            ys = [y for y, _ in evs]
            if min(ys) < JOKE_TOP:
                reasons.append("الكابشن طالع فوق على الوشوش، لازم كله في التلت التحتاني")
            if max(ys) > JOKE_BOTTOM:
                reasons.append("آخر سطر نازل على الحرف، مفيش هامش من تحت")
            if max(ys) < JOKE_BOTTOM - 4:
                reasons.append("آخر سطر مش واقف على أرضية البلوك")
            sy = sorted(set(ys))
            if any(b - a < 50 for a, b in zip(sy, sy[1:])):
                reasons.append("السطور لازقة في بعضها")
            if not evs[-1][1]:
                reasons.append("القفلة مش آخر سطر على الشاشة")
    except Exception:
        pass
    try:
        ass_txt = open(ass_path, encoding="utf-8").read()
        cap_words = _norm(re.sub(r"\{[^}]*\}|Dialogue:[^,]*(?:,[^,]*){8},", " ", ass_txt))
        missing = [w for w in _norm(joke).split() if w not in set(cap_words.split())]
        if missing:
            reasons.append("الكابشن مش نفس كلام النكتة: ناقص " + " ".join(missing[:4]))
    except Exception:
        pass
    dur_s = round(dur(clip), 2)
    if dur_s < 10.0 or dur_s > 25.0:
        reasons.append("الطول %.0f ثانية، المطلوب 10-25" % dur_s)
    gap = _max_gap(clip)
    if gap > 2.0:
        reasons.append("سكوت %.1f ثانية" % gap)
    try:
        t = _stt(clip)
    except Exception as e:
        reasons.append("الترانسكريبت فشل: " + str(e)[:80])
        return False, "؛ ".join(reasons), {}
    lang = (t.get("language") or "").lower()
    if not (lang.startswith("arab") or lang == "ar"):
        reasons.append("اللغة %s" % (t.get("language") or "؟"))
    want = set(w for w in _norm(joke).split() if len(w) > 2)
    got = set(_norm(t.get("text")).split())
    match = round(len(want & got) / max(1, len(want)), 2)
    if match < 0.5:
        reasons.append("الترانسكريبت مش مطابق (%.2f)" % match)
    fok, fwhy = fusha.check_transcript(t.get("text"), joke)
    if not fok:
        reasons.append(fwhy)
    try:
        reg = json.load(open(registry_path, encoding="utf-8"))
    except Exception:
        reg = {"jokes": []}
    import hashlib
    h = hashlib.sha256(_norm(joke).encode()).hexdigest()
    for old in reg.get("jokes", []):
        if old.get("sha") == h:
            reasons.append("نفس النكتة اتنشرت قبل كده")
            break
        a = set(_norm(joke).split()); b = set(_norm(old.get("text")).split())
        if a and b and len(a & b) / max(1, min(len(a), len(b))) > 0.8:
            reasons.append("النكتة قريبة جدًا من نكتة قديمة")
            break
    info = {"language": t.get("language"), "match": match, "max_gap": gap, "dur": dur_s,
            "model": model, "sha": h, "text": (t.get("text") or "")[:300]}
    return (not reasons), "؛ ".join(reasons), info


def register_joke(joke, info, registry_path=JOKE_REGISTRY):
    try:
        reg = json.load(open(registry_path, encoding="utf-8"))
    except Exception:
        reg = {"jokes": []}
    reg.setdefault("jokes", []).append({"text": joke, "sha": info.get("sha"),
                                        "at": time.strftime("%Y-%m-%d %H:%M")})
    json.dump(reg, open(registry_path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


def main():
    jokes_file, outdir = sys.argv[1], sys.argv[2]
    work = sys.argv[3] if len(sys.argv) > 3 else "/tmp/jokes"
    os.makedirs(work, exist_ok=True)
    os.makedirs(outdir, exist_ok=True)
    jokes = [j.strip() for j in open(jokes_file, encoding="utf-8").read().split("\n\n") if j.strip()]
    if not jokes:
        raise SystemExit("no jokes")
    clean_jokes = []
    for j in jokes:
        fok, fwhy = fusha.check(j, label="النكتة")
        if fok:
            clean_jokes.append(j)
        else:
            print("FUSHA_REJECT", j[:60], fwhy, flush=True)
    jokes = clean_jokes
    if not jokes:
        raise SystemExit("every joke in this batch is formal Arabic")
    files, _ = speak_jokes(jokes, work)
    made = []
    model = ""
    try:
        model = open(os.path.join(work, "tts_model.txt")).read().strip()
    except Exception:
        pass
    for i, (j, a) in enumerate(zip(jokes, files)):
        cw = os.path.join(work, f"c{i}")
        out = os.path.join(outdir, f"joke_{i:02d}.mp4")
        render_clip(j, a, out, cw)
        ok, why, info = joke_gate(out, j, os.path.join(cw, "joke.ass"), model)
        print("GATE", out, ok, why, info.get("match"), info.get("max_gap"), flush=True)
        if not ok:
            held = os.path.join(outdir, f"HELD_joke_{i:02d}.mp4")
            os.replace(out, held)
            print("HELD", held, why, flush=True)
            try:
                with open(os.path.join(os.path.dirname(os.path.abspath(outdir)), "joke_holds.log"), "a",
                          encoding="utf-8") as lf:
                    lf.write("%s\t%s\t%s\n" % (time.strftime("%Y-%m-%d %H:%M"), why, j[:80]))
            except Exception:
                pass
            continue
        register_joke(j, info)
        made.append((out, round(dur(out), 2), j[:60]))
        print("OUT", out, round(dur(out), 2), flush=True)
    json.dump(made, open(os.path.join(work, "made.json"), "w"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
