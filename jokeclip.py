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



def joke_ass(joke, total, out_path, font=captions.FONT_NAME):
    """The whole joke on screen, big and centered, for the length of the clip."""
    def t(sec):
        h = int(sec // 3600); m = int((sec % 3600) // 60); sec = sec % 60
        return f"{h}:{m:02d}:{sec:05.2f}"
    words = joke.split()
    lines, cur = [], []
    for w in words:
        cur.append(w)
        if sum(len(x) + 1 for x in cur) >= 26:
            lines.append(" ".join(cur)); cur = []
    if cur:
        lines.append(" ".join(cur))
    rows = lines[:5]
    head = captions.HEADER.replace("Style: Cap,{font},46", "Style: Cap,{font},54")
    head = head.format(font=font) if "{font}" in head else head
    line_h = 80          # real line height for the 54px face: lines never touch or clip
    bottom = 636
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(head)
        f.write("\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n")
        for k, row in enumerate(rows):          # one event per line, each placed on its own baseline
            y = bottom - (len(rows) - 1 - k) * line_h
            f.write("Dialogue: 0,%s,%s,Cap,,0,0,0,,{\\an2\\pos(360,%d)}%s\n"
                    % (t(0.15), t(max(0.4, total - 0.1)), y, row))
    return out_path

def render_clip(joke, audio, out, workdir):
    os.makedirs(workdir, exist_ok=True)
    img = os.path.join(workdir, "img.png")
    if not os.path.exists(img):
        prompt = characters.prompt(joke[:160], joke)
        if not fetch_image(prompt, img):
            if not stills.copy_to(joke, img):
                raise RuntimeError("no image")
            print("  still fallback used for the joke image", flush=True)
    total = dur(audio)
    clip = os.path.join(workdir, "clip.mp4")
    d.kenburns(img, total, clip, 0)
    captions.ensure_font(workdir)
    segs = [("الراوي", joke)]
    ass = os.path.abspath(os.path.join(workdir, "joke.ass"))
    joke_ass(joke, total, ass)
    fonts = os.path.abspath(captions.FONT_DIR)
    wmfrag = watermark.chain(workdir)
    wm = ("," + wmfrag) if wmfrag else ""
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", clip, "-i", audio,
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
    gaps = [e - t for t, e in zip(st, en)]
    return round(max(gaps), 2) if gaps else 0.0


def joke_gate(clip, joke, ass_path, model, registry_path=JOKE_REGISTRY):
    """(ok, reason, info). Same bar as an episode: approved voice and model, Arabic,
    matches the joke, no dead air, captions present, never a repeat of a published joke."""
    reasons = []
    fok, fwhy = fusha.check(joke, label="النكتة")
    if not fok:
        reasons.append(fwhy)
    if model != APPROVED_MODEL:
        reasons.append("الموديل %s مش المعتمد" % (model or "؟"))
    if not os.path.exists(ass_path) or "Dialogue:" not in open(ass_path, encoding="utf-8").read():
        reasons.append("الكابشن مش موجود")
    dur_s = round(dur(clip), 2)
    if dur_s < 10.0 or dur_s > 25.0:
        reasons.append("الطول %.0f ثانية، المطلوب 10-25" % dur_s)
    gap = _max_gap(clip)
    if gap > 2.0:
        reasons.append("سكوت %.1f ثانية" % gap)
    try:
        t = _stt(clip)
    except Exception as e:
        return False, "الترانسكريبت فشل: " + str(e)[:80], {}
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
