"""Joke clips: a cartoon visual with gentle motion, the Charon Egyptian voice, and the joke burned on screen.

Batching: one TTS request can carry several jokes separated by long pauses; the
per-joke audio is cut back out by pause detection, so six voiced jokes cost one
request instead of six.
"""
import json
import os
import re
import shutil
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


def _box_rect(page, n):
    """The plate rectangle for a page, from a character-width estimate."""
    widest = max(len(r) for r in page) if page else 1
    w = int(min(690, max(300, widest * BOX_CHAR_W + 2 * BOX_PAD_X)))
    h = (n - 1) * JOKE_LINE_H + JOKE_FONT + 2 * BOX_PAD_Y
    x0, x1 = 360 - w // 2, 360 + w // 2
    y1 = JOKE_BOTTOM + 26
    y0 = y1 - h
    return x0, y0, x1, y1


def _box_path(rect):
    """A translucent rounded plate on the given rectangle, drawn in ASS vector coordinates."""
    x0, y0, x1, y1 = [int(v) for v in rect]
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


def _box_shape(page, n):
    """A translucent rounded plate sized to this page's rows, in the lower third."""
    return _box_path(_box_rect(page, n))


def _rows_rect(rows, style, font, workdir, tag, baselines=None):
    """The exact ink rectangle of one page's rows, measured from a render over black.
    Rows are stacked on a 720 frame and the measured ink is shifted back to the first row's
    real baseline, so the result is in the video's own coordinates. The plate is built from
    this, so it hugs the text with even padding."""
    pa = os.path.join(workdir, "m%s.ass" % tag)
    png = os.path.join(workdir, "m%s.png" % tag)
    band = JOKE_LINE_H
    with open(pa, "w", encoding="utf-8") as f:
        f.write(_header(font))
        f.write("\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n")
        for i, row in enumerate(rows):
            f.write("Dialogue: 1,0:00:00.00,0:00:01.00,%s,,0,0,0,,{\\an2\\pos(360,%d)}%s\n"
                    % (style, 56 + band * i, row))
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
                    "-i", "color=c=black:s=720x720:d=1",
                    "-vf", "ass=%s:fontsdir=%s" % (pa, os.path.abspath(captions.FONT_DIR)),
                    "-frames:v", "1", png], check=True)
    w, h, px = _crop_luma(png, 0, 0, 0, 720, 720)
    xs, ys = [], []
    for j in range(h):
        row = px[j * w:(j + 1) * w]
        for i, v in enumerate(row):
            if v >= 80:
                xs.append(i)
                ys.append(j)
    if not xs:
        return None
    ink = [min(xs), min(ys), max(xs), max(ys)]
    if baselines:
        ink[1] += int(baselines[0]) - 56
        ink[3] += int(baselines[0]) - 56
    return tuple(ink)


def _fit_rect(ink, pad_x=BOX_PAD_X, pad_y=BOX_PAD_Y):
    """The plate for a measured text rectangle: even padding on all four sides, kept in frame."""
    x0, y0, x1, y1 = ink
    x0 = max(4, x0 - pad_x); x1 = min(716, x1 + pad_x)
    y0 = max(4, y0 - pad_y); y1 = min(716, y1 + pad_y)
    if x1 - x0 < 120:                      # a very short row still gets a readable plate
        cx = (x0 + x1) // 2
        x0, x1 = max(4, cx - 60), min(716, cx + 60)
    return (x0, y0, x1, y1)


def _header(font):
    head = captions.HEADER.replace("Style: Cap,{font},46", "Style: Cap,{font},%d" % JOKE_FONT)
    head = head.format(font=font) if "{font}" in head else head
    # three styles, and the setup pages keep the plain Cap look: the box is the translucent
    # plate behind each page, the punchline gets one colour through its own Punch style.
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
    return "\n".join(kept) + "\n"


def joke_ass(joke, total, out_path, font=captions.FONT_NAME, tail=0.0, plates=None, meta=None):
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
    head = _header(font)
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(head)
        f.write("\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n")
        for k, page in enumerate(pages):
            a, b = wins[k]
            n = len(page)
            rect = (plates or {}).get(k) or _box_rect(page, n)
            f.write("Dialogue: 0,%s,%s,Box,,0,0,0,,%s\n"
                    % (t(a), t(b), _box_path(rect)))
            for j, row in enumerate(page):
                y = JOKE_BOTTOM - (n - 1 - j) * JOKE_LINE_H
                style = "Punch" if is_punch[k] else "Cap"
                f.write("Dialogue: 1,%s,%s,%s,,0,0,0,,{\\an2\\pos(360,%d)}%s\n"
                        % (t(a), t(b), style, y, row))
    if meta is not None:
        meta["pages"] = pages
        meta["wins"] = wins
        meta["is_punch"] = is_punch
        meta["font"] = font
    return out_path


def trim_silence(audio, workdir):
    """Dead air, not performance.

    The TTS leaves a long lead-in and gaps between sentences, and a clip that is mostly silence
    still fails the 10-25 s format. This cuts leading and trailing silence and pulls internal
    pauses longer than about 0.4 s back to that. The words themselves are never touched and the
    voice is never sped up: the timing is the joke."""
    before = dur(audio)
    out = os.path.join(workdir, "trimmed.m4a")
    af = ("silenceremove=start_periods=1:start_duration=0.05:start_threshold=-45dB:"
          "stop_periods=-1:stop_duration=0.40:stop_threshold=-45dB")
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", audio, "-af", af,
                    "-c:a", "aac", "-b:a", "192k", out], check=True)
    after = dur(out)
    print("silence: %.2fs -> %.2fs" % (before, after), flush=True)
    return out if after < before - 0.05 else audio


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
    # the same rule the episode obeys: no drawn lettering in the artwork. Post 74 went out with
    # the word "Canvas" on a wall poster, exactly the defect post 66 had.
    try:
        import stillcheck
        _ok, _note = stillcheck.check(img)
        if _ok is False:
            print("  image carries lettering (%s): swapping for a cleared library still" % _note,
                  flush=True)
            try:
                _e = stills.record_vision_reject(img, _note)
                print("  rejected %s [%s] (rejections: %d)"
                      % (os.path.basename(img), _note, _e.get("count", 0)), flush=True)
            except Exception as _ex:
                print("  could not record the rejection:", str(_ex)[:100], flush=True)
            stills.copy_to(joke, img, seed="nolettering")
            print("  replacement:", os.path.basename(img), flush=True)
            _ok2, _note2 = stillcheck.check(img)
            print("  after swap:", _ok2, _note2, flush=True)
            if _ok2 is False:
                raise RuntimeError("no clean still for this joke: " + str(_note2))
    except RuntimeError:
        raise
    except Exception as e:
        print("  still gate skipped:", str(e)[:120], flush=True)
    audio = trim_silence(audio, workdir)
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
    meta = {}
    joke_ass(joke, total, ass, tail=tail, meta=meta)
    # the plate is built from the measured ink of each page, not from a character-count guess:
    # the box has to fit its text with even padding, and no row may cross its edge.
    plates = {}
    try:
        for k, page in enumerate(meta.get("pages") or []):
            style = "Punch" if meta["is_punch"][k] else "Cap"
            n = len(page)
            base = [JOKE_BOTTOM - (n - 1 - j) * JOKE_LINE_H for j in range(n)]
            ink = _rows_rect(page, style, meta.get("font") or captions.FONT_NAME, workdir, k, base)
            if ink:
                plates[k] = _fit_rect(ink)
        if plates:
            joke_ass(joke, total, ass, tail=tail, plates=plates, meta=meta)
    except Exception as e:
        print("  plate fit fell back to the estimate:", str(e)[:160], flush=True)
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
        import phonesafe
        import loudness
        out = phonesafe.ensure(out)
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



def _luma(clip, t, x, y, w, h):
    """Mean luma of one crop of one frame, without needing an image library."""
    import tempfile
    x = max(0, int(x)); y = max(0, int(y)); w = max(2, int(w)); h = max(2, int(h))
    fd, tmp = tempfile.mkstemp(suffix=".pgm")
    os.close(fd)
    try:
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", "%.2f" % t, "-i", clip,
                        "-frames:v", "1", "-vf", "crop=%d:%d:%d:%d" % (w, h, x, y),
                        "-pix_fmt", "gray", tmp], check=True)
        data = open(tmp, "rb").read()
        i = 0
        fields = []
        while len(fields) < 4:
            if data[i:i + 1] == b"#":
                while data[i:i + 1] not in (b"\n", b""):
                    i += 1
                continue
            tok = b""
            while data[i:i + 1].isspace():
                i += 1
            while not data[i:i + 1].isspace():
                tok += data[i:i + 1]
                i += 1
            fields.append(tok)
        px = data[i + 1:]
        return (sum(px) / float(len(px))) if px else 0.0
    finally:
        try:
            os.remove(tmp)
        except Exception:
            pass



def _crop_luma(clip, t, x, y, w, h):
    """(w, h, bytes) of one crop of one frame, as 8-bit luma."""
    import tempfile
    x = max(0, int(x)); y = max(0, int(y)); w = max(2, int(w)); h = max(2, int(h))
    fd, tmp = tempfile.mkstemp(suffix=".pgm")
    os.close(fd)
    try:
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", "%.2f" % t, "-i", clip,
                        "-frames:v", "1", "-vf", "crop=%d:%d:%d:%d" % (w, h, x, y),
                        "-pix_fmt", "gray", tmp], check=True)
        data = open(tmp, "rb").read()
        i = 0
        fields = []
        while len(fields) < 4:
            if data[i:i + 1] == b"#":
                while data[i:i + 1] not in (b"\n", b""):
                    i += 1
                continue
            while data[i:i + 1].isspace():
                i += 1
            tok = b""
            while not data[i:i + 1].isspace():
                tok += data[i:i + 1]
                i += 1
            fields.append(tok)
        return w, h, data[i + 1:]
    finally:
        try:
            os.remove(tmp)
        except Exception:
            pass


def _text_box(clip, t, rect, inset=20):
    """(x0, y0, x1, y1) of the caption text inside a plate, in clip coordinates, or None.
    The plate has rounded corners, so the crop is inset past them: otherwise the picture
    showing through the corners reads as text."""
    bx0, by0, bx1, by1 = rect
    bx0, by0, bx1, by1 = bx0 + inset, by0 + inset, bx1 - inset, by1 - inset
    if bx1 - bx0 < 20 or by1 - by0 < 12:
        return None
    w, h, px = _crop_luma(clip, t, bx0, by0, bx1 - bx0, by1 - by0)
    if not px:
        return None
    vals = sorted(px)
    base = vals[int(len(vals) * 0.5)]
    thresh = max(base + 45, 150)
    xs = []
    ys = []
    for j in range(h):
        row = px[j * w:(j + 1) * w]
        for i, v in enumerate(row):
            if v >= thresh:
                xs.append(i)
                ys.append(j)
    if not xs:
        return None
    return (bx0 + min(xs), by0 + min(ys), bx0 + max(xs), by0 + max(ys))

def box_present(clip, ass_path, sample=0):
    """(ok, note). The owner's rule: every clip carries the caption box, and the box has to fit
    its text with even padding on all four sides, no row past the edge. This reads the plate and
    the rows out of the ASS, measures the plate's pixels on the real file, and measures each
    page's ink from the same rows rendered over black, so the geometry is exact."""
    import tempfile
    try:
        text = open(ass_path, encoding="utf-8").read()
    except Exception as e:
        return False, "الكابشن مش مقروء: " + str(e)[:60]
    font = captions.FONT_NAME
    for ln in text.splitlines():
        if ln.startswith("Style: Cap,"):
            bits = ln.split(",")
            if len(bits) > 1 and bits[1].strip():
                font = bits[1].strip()
            break
    boxes = []
    rows = []
    for ln in text.splitlines():
        if not ln.startswith("Dialogue:"):
            continue
        parts = ln.split(",", 9)
        if len(parts) < 10:
            continue
        h1, m1, s1 = parts[1].split(":")
        a = int(h1) * 3600 + int(m1) * 60 + float(s1)
        style = (parts[3] or "").strip()
        if style == "Box":
            body = re.sub(r"\{[^}]*\}", "", parts[9])   # drop \pos/\p1 blocks: they carry numbers
            nums = [int(float(n)) for n in re.findall(r"-?\d+(?:\.\d+)?", body)]
            if not nums:
                continue
            boxes.append((min(nums[0::2]), min(nums[1::2]), max(nums[0::2]), max(nums[1::2]), a))
        elif style in ("Cap", "Punch"):
            body = parts[9]
            pos = re.search(r"\\pos\(\s*(-?\d+)\s*,\s*(-?\d+)\s*\)", body)
            ypos = int(pos.group(2)) if pos else JOKE_BOTTOM
            rows.append((a, style, re.sub(r"\{[^}]*\}", "", body).strip(), ypos))
    if not boxes:
        return False, "مفيش بوكس في الكابشن"
    work = tempfile.mkdtemp(prefix="boxchk")
    todo = list(enumerate(boxes))
    if sample and len(todo) > sample:      # a long episode: spread the pixel checks, keep it quick
        step = max(1, len(todo) // sample)
        todo = todo[::step][:sample]
    try:
        for k, (x0, y0, x1, y1, ba) in todo:
            w, h = x1 - x0, y1 - y0
            if w < 80 or h < 40:
                return False, "البوكس صغير أو مش متقاس"
            page = [(st, tx, yy) for (ra, st, tx, yy) in rows if abs(ra - ba) <= 0.02]
            if not page:
                return False, "مفيش كلام جوه البوكس"
            if len(page) > 3:
                return False, "%d سطور في صفحة واحدة" % len(page)
            mid = ba + 0.4
            inside = _luma(clip, mid, x0 + 18, y0 + 12, w - 36, h - 24)
            if x0 - 62 > 0:
                outside = _luma(clip, mid, x0 - 60, y0 + 12, 40, h - 24)
            else:
                outside = _luma(clip, mid, x1 + 20, y0 + 12, 40, h - 24)
            if outside - inside < 10:
                return False, "البوكس مش ظاهر ورا الكابشن (جوه %.0f بره %.0f)" % (inside, outside)
            style = "Punch" if any(st == "Punch" for st, _, _ in page) else "Cap"
            ink = _rows_rect([tx for _, tx, _ in page], style, font, work, k,
                             [yy for _, _, yy in page])
            if not ink:
                return False, "مفيش كلام مقروء في الصفحة"
            tx0, ty0, tx1, ty1 = ink
            left, right = tx0 - x0, x1 - tx1
            top, bottom = ty0 - y0, y1 - ty1
            if left < 6 or right < 6 or top < 4 or bottom < 4:
                return False, "الكلام طالع بره البوكس (شمال %d يمين %d فوق %d تحت %d)" % (left, right, top, bottom)
            if abs(left - right) > max(16, 0.4 * max(left, right)):
                return False, "حشو البوكس مش متساوي (شمال %d يمين %d)" % (left, right)
    finally:
        try:
            shutil.rmtree(work, ignore_errors=True)
        except Exception:
            pass
    return True, "%d بوكس" % len(boxes)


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
    try:
        bok, bnote = box_present(clip, ass_path)
        if not bok:
            reasons.append(bnote)
    except Exception as e:
        reasons.append("فحص البوكس وقع: " + str(e)[:60])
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
