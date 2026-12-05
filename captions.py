"""Burned-in Arabic captions, timed to the narration that is actually spoken.

Every caption line comes from the same per-line narration text the render speaks
(no separate transcript to drift out of sync), and its timing comes from that
line's real audio length measured with ffprobe, so the text tracks the voice.
"""
import os
import re
import subprocess

MAX_CHARS = 42      # one caption reads comfortably at this length on a phone
LINE_BREAK = 24     # longer than this, split into two balanced lines
CAP_BOTTOM = 636     # bottom baseline of the lowest caption line
CAP_LINE_H = 74      # real line height, comfortably more than the 46px face
CAP_CENTER = 360
GAP = 0.3           # the silence narration() puts between spoken lines
TAIL = 0.18         # a caption stays a touch past its last word, into the pause

FONT_DIR = "fonts"
FONT_NAME = "Noto Naskh Arabic"
FONT_URLS = [
    "https://raw.githubusercontent.com/google/fonts/main/ofl/notonaskharabic/NotoNaskhArabic%5Bwght%5D.ttf",
    "https://raw.githubusercontent.com/google/fonts/main/ofl/amiri/Amiri-Regular.ttf",
]


def dur(path):
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
        check=True, capture_output=True, text=True).stdout.strip()
    return float(out)


def display(text):
    """The spoken line as written, not as respelled for the voice engine."""
    t = re.sub(r"\([^)]{0,60}\)", "", text)
    t = t.replace('"', "").replace("«", "").replace("»", "")
    t = t.replace("{", "").replace("}", "").replace("\\", "")
    return re.sub(r"\s+", " ", t).strip()


def _sentences(text):
    return [s for s in re.split(r"(?<=[.؟!…،:])\s+", text) if s.strip()]


def _balance(sent, maxc):
    """Split a long sentence into equal word groups, so no caption ends on a stray word."""
    words = sent.split(" ")
    k = max(1, -(-len(sent) // maxc))          # ceil
    if k == 1:
        return [sent]
    total = len(sent)
    cuts, seen = [], 0
    for w in words[:-1]:
        seen += len(w) + 1
        cuts.append(seen)
    parts, prev = [], 0
    for j in range(1, k):
        target = total * j / k
        idx = min(range(len(cuts)), key=lambda i: abs(cuts[i] - target)) if cuts else 0
        cut = idx + 1
        if cut <= prev:
            continue
        parts.append(" ".join(words[prev:cut]))
        prev = cut
    parts.append(" ".join(words[prev:]))
    return [p for p in parts if p.strip()]


def chunks(text, maxc=MAX_CHARS):
    """Short readable pieces: whole sentences when they fit, balanced groups when they don't."""
    text = display(text)
    if not text:
        return []
    out = []
    for sent in _sentences(text):
        if len(sent) <= maxc:
            if out and len(out[-1]) + 1 + len(sent) <= maxc:
                out[-1] = out[-1] + " " + sent
            else:
                out.append(sent)
            continue
        out.extend(_balance(sent, maxc))
    return [c for c in out if c.strip()]


def wrap2(chunk, limit=LINE_BREAK):
    """Two balanced lines at most, split where the gap between them is smallest."""
    if len(chunk) <= limit:
        return chunk
    words = chunk.split(" ")
    best = None
    for i in range(1, len(words)):
        a, b = " ".join(words[:i]), " ".join(words[i:])
        # keep the two lines close in length, and never leave one word alone on a line
        score = max(len(a), len(b)) + (12 if min(len(a), len(b)) < 8 else 0)
        if best is None or score < best[0]:
            best = (score, a, b)
    if not best:
        return chunk
    return best[1] + r"\N" + best[2]


def speech_end(path):
    """Where the voice actually stops in this clip (the engine leaves a tail of silence)."""
    full = dur(path)
    out = subprocess.run(
        ["ffmpeg", "-hide_banner", "-i", path, "-af", "silencedetect=n=-40dB:d=0.12", "-f", "null", "-"],
        capture_output=True, text=True).stderr
    starts = [float(m) for m in re.findall(r"silence_start: (-?[0-9.]+)", out)]
    ends = re.findall(r"silence_end: ([0-9.]+)", out)
    if not starts:
        return full
    tail = starts[-1]
    if tail <= 0.25 or tail >= full - 0.05:
        return full
    if len(ends) < len(starts):            # that last silence runs to the end of the file
        return min(full, tail + 0.12)
    return full


def timeline(seg_files, paced_total):
    """(start, end) per spoken line in the final, paced audio timeline."""
    raw = [dur(p) for p in seg_files]
    speak = [min(d, speech_end(p)) for d, p in zip(raw, seg_files)]
    starts, t = [], 0.0
    for d in raw:
        starts.append(t)
        t += d + GAP
    k = (paced_total / t) if t else 1.0     # atempo trims everything by the same factor
    return [(s * k, (s + d) * k) for s, d in zip(starts, speak)]


def _t(sec):
    sec = max(0.0, sec)
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = sec % 60
    return f"{h}:{m:02d}:{s:05.2f}"


HEADER = """[Script Info]
ScriptType: v4.00+
PlayResX: 720
PlayResY: 720
WrapStyle: 2
ScaledBorderAndShadow: yes
YCbCr Matrix: TV.601

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Cap,{font},46,&H00FFFFFF,&H00FFFFFF,&H00141414,&H8C000000,0,0,0,0,100,100,0,0,1,6,2,2,34,34,88,1
Style: Box,{font},46,&H60000000,&H60000000,&H60000000,&H60000000,0,0,0,0,100,100,0,0,1,0,0,7,34,34,88,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""

# light motion on every line: quick fade in, small pop to full size, soft fade out
MOTION = r"{\fad(150,110)\fscx93\fscy93\t(0,220,\fscx100\fscy100)}"


def build_ass(segs, seg_files, paced_total, out_path, font=FONT_NAME, whole=()):
    """Write the .ass next to the video. segs is [(voice, text)] as spoken.
    whole: segment indexes that stay on screen in one piece from their first frame (a hook that
    has to be readable with the sound off, before the voice has finished saying it)."""
    times = timeline(seg_files, paced_total)
    events = []
    for i, (start, end) in enumerate(times):
        if i >= len(segs):
            break
        if i in whole:
            events.append((start, end + TAIL, wrap2(segs[i][1])))
            continue
        parts = chunks(segs[i][1])
        if not parts:
            continue
        weights = [max(1, len(p.replace(" ", ""))) for p in parts]
        total_w = sum(weights)
        cur = start
        for j, p in enumerate(parts):
            share = (end - start) * weights[j] / total_w
            a = cur
            b = cur + share
            if j == len(parts) - 1:
                nxt = times[i + 1][0] if i + 1 < len(times) else b + TAIL
                b = min(b + TAIL, max(a + 0.4, nxt - 0.05))
            events.append((a, b, wrap2(p)))
            cur = b
    # the owner's rule: every video carries the caption box, and the box fits its text with
    # even padding on all four sides. Each block's plate is measured from a render of its rows.
    all_rows = []
    all_base = []
    for a, b, text in events:
        rs = text.split(r"\N")
        for k, row in enumerate(rs):
            all_rows.append(row)
            all_base.append(CAP_BOTTOM - (len(rs) - 1 - k) * CAP_LINE_H)
    plates = {}
    try:
        inks = row_inks(all_rows, os.path.dirname(os.path.abspath(out_path)) or ".", all_base, font)
        k = 0
        for i, (a, b, text) in enumerate(events):
            n = len(text.split(r"\N"))
            mine = [x for x in inks[k:k + n] if x]
            k += n
            if mine:
                plates[i] = _fit((min(x[0] for x in mine), min(x[1] for x in mine),
                                  max(x[2] for x in mine), max(x[3] for x in mine)))
    except Exception as e:
        print("caption plate measure skipped:", str(e)[:160], flush=True)
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(HEADER.format(font=font))
        for ei, (a, b, text) in enumerate(events):
            if ei in plates:
                f.write("Dialogue: 0,%s,%s,Box,,0,0,0,,%s\n"
                        % (_t(a), _t(b), _plate_path(plates[ei])))
            # A two-line caption used to be one event: libass sized the opaque box from the
            # text block and cut the bottom of the second line. Each line now gets its own
            # single-line box, stacked with a real gap, so nothing can be clipped.
            rows = text.split(r"\N")
            n = len(rows)
            for k, row in enumerate(rows):
                y = CAP_BOTTOM - (n - 1 - k) * CAP_LINE_H
                f.write("Dialogue: 0,%s,%s,Cap,,0,0,0,,{\\an2\\pos(%d,%d)}%s%s\n"
                        % (_t(a), _t(b), CAP_CENTER, y, MOTION, row))
    return out_path, len(events)



PLATE_PAD_X = 26        # even padding around the text, on every side
PLATE_PAD_Y = 18


def _plate_path(rect):
    """A translucent rounded plate on an explicit rectangle, in ASS vector coordinates."""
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


def _gray_pgm(path, out_pgm):
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", path, "-pix_fmt", "gray", out_pgm],
                   check=True)
    data = open(out_pgm, "rb").read()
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
    return int(fields[1]), int(fields[2]), data[i + 1:]


def row_inks(rows, workdir, baselines=None, font=FONT_NAME):
    """x/y ink of each row, measured from one libass render: rows are stacked on a tall black
    canvas, so the whole page's geometry costs a single ffmpeg call."""
    if not rows:
        return []
    n = len(rows)
    band = CAP_LINE_H
    head = (HEADER.format(font=font)
            .replace("PlayResY: 720", "PlayResY: %d" % (band * n))
            .replace("Style: Cap,", "Style: Ink,"))
    head = "\n".join(l for l in head.splitlines() if not l.startswith("Style: Box")) + "\n"
    pa = os.path.join(workdir, "ink.ass")
    png = os.path.join(workdir, "ink.png")
    pgm = os.path.join(workdir, "ink.pgm")
    with open(pa, "w", encoding="utf-8") as f:
        f.write(head)
        for i, row in enumerate(rows):
            f.write("Dialogue: 0,0:00:00.00,0:00:01.00,Ink,,0,0,0,,{\\an2\\pos(%d,%d)}%s\n"
                    % (CAP_CENTER, band * i + 56, row))
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
                    "-i", "color=c=black:s=720x%d:d=1" % (band * n),
                    "-vf", "ass=%s:fontsdir=%s" % (pa, os.path.abspath(os.path.join(workdir, FONT_DIR))),
                    "-frames:v", "1", png], check=True)
    w, h, px = _gray_pgm(png, pgm)
    out = []
    for i in range(n):
        y0, y1 = band * i, band * (i + 1)
        xs, ys = [], []
        for y in range(y0, min(y1, h)):
            base = y * w
            for x in range(w):
                if px[base + x] >= 80:
                    xs.append(x)
                    ys.append(y)
        if not xs:
            out.append(None)
            continue
        dy = 0
        if baselines and i < len(baselines):
            dy = int(baselines[i]) - (band * i + 56)     # canvas space back to the video's 720 space
        out.append((min(xs), min(ys) + dy, max(xs), max(ys) + dy))
    return out


def _fit(ink):
    x0, y0, x1, y1 = ink
    return (max(4, x0 - PLATE_PAD_X), max(4, y0 - PLATE_PAD_Y),
            min(716, x1 + PLATE_PAD_X), min(716, y1 + PLATE_PAD_Y))


def ensure_font(workdir):
    """Return a fonts dir holding an Arabic-capable face.

    Order: the render's own fonts dir, then a pre-downloaded FONTS_SRC (the workflow
    fills it), then a direct download as a last resort.
    """
    d = os.path.join(workdir, FONT_DIR)
    os.makedirs(d, exist_ok=True)
    have = [f for f in os.listdir(d) if f.lower().endswith((".ttf", ".otf"))]
    if have:
        return d
    import shutil
    src = os.environ.get("FONTS_SRC", "fonts")
    if os.path.isdir(src):
        for f in os.listdir(src):
            if f.lower().endswith((".ttf", ".otf")):
                shutil.copy(os.path.join(src, f), os.path.join(d, f))
                print(f"  font {f}", flush=True)
        if [f for f in os.listdir(d) if f.lower().endswith((".ttf", ".otf"))]:
            return d
    import urllib.request
    for u in FONT_URLS:
        try:
            p = os.path.join(d, u.rsplit("/", 1)[-1].replace("%5B", "[").replace("%5D", "]"))
            urllib.request.urlretrieve(u, p)
            if os.path.getsize(p) > 50000:
                print(f"  font {os.path.basename(p)} (downloaded)", flush=True)
        except Exception as e:
            print(f"  font fetch failed {u}: {str(e)[:100]}", flush=True)
    if not [f for f in os.listdir(d) if f.lower().endswith((".ttf", ".otf"))]:
        raise RuntimeError("no Arabic font available for captions")
    return d
