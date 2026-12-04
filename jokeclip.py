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
import daily_v12 as d
import geminivoice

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


def speak_jokes(jokes, workdir):
    """One TTS request for all jokes, then cut them apart by the pauses between them."""
    lines = [("الراوي", j) for j in jokes]
    text = "\n\n".join(j for j in jokes)
    payload = {"text": text, "voice": geminivoice.VOICE_NARRATOR,
               "style": ("Read exactly the text below, word for word, in warm colloquial Cairene "
                         "Egyptian Arabic. Do not add, invent, improvise, repeat or continue anything. "
                         "Read each line once, in order, with a long pause between jokes.")}
    body = json.dumps(payload, ensure_ascii=False).encode()
    req = urllib.request.Request(WORKER + "/tts", data=body,
                                 headers={"content-type": "application/json",
                                          "user-agent": "abu-dahka-daily/1.0",
                                          "x-image-secret": IMAGE_SECRET})
    with urllib.request.urlopen(req, timeout=300) as r:
        served = r.headers.get("x-tts-model") or ""
        j = json.load(r)
    raw = geminivoice._decode_audio(j, workdir)
    with open(os.path.join(workdir, "tts_model.txt"), "w") as f:
        f.write(served)
    return raw, lines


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
    body = r"\N".join(lines[:5])
    head = captions.HEADER.replace("Style: Cap,{font},46", "Style: Cap,{font},54")
    head = head.format(font=font) if "{font}" in head else head
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(head)
        f.write("\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n")
        f.write(f"Dialogue: 0,{t(0.15)},{t(max(0.4, total - 0.1))},Cap,,0,0,0,,{body}\n")
    return out_path

def render_clip(joke, audio, out, workdir):
    os.makedirs(workdir, exist_ok=True)
    img = os.path.join(workdir, "img.png")
    if not os.path.exists(img):
        prompt = ("Flat cartoon illustration, warm Egyptian family sitcom style, clean bold outlines, "
                  "expressive characters, bright living-room setting, funny situation, no text. "
                  "Scene: " + joke[:120])
        if not fetch_image(prompt, img):
            raise RuntimeError("no image")
    total = dur(audio)
    clip = os.path.join(workdir, "clip.mp4")
    d.kenburns(img, total, clip, 0)
    captions.ensure_font(workdir)
    segs = [("الراوي", joke)]
    ass = os.path.abspath(os.path.join(workdir, "joke.ass"))
    joke_ass(joke, total, ass)
    fonts = os.path.abspath(captions.FONT_DIR)
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", clip, "-i", audio,
                    "-filter_complex", f"[0:v]ass={ass}:fontsdir={fonts}[v]",
                    "-map", "[v]", "-map", "1:a", "-t", f"{total:.2f}",
                    "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-b:a", "128k", out], check=True)
    return out


def main():
    jokes_file, outdir = sys.argv[1], sys.argv[2]
    work = sys.argv[3] if len(sys.argv) > 3 else "/tmp/jokes"
    os.makedirs(work, exist_ok=True)
    os.makedirs(outdir, exist_ok=True)
    jokes = [j.strip() for j in open(jokes_file, encoding="utf-8").read().split("\n\n") if j.strip()]
    if not jokes:
        raise SystemExit("no jokes")
    raw, _ = speak_jokes(jokes, work)
    files = cut_jokes(raw, jokes, work)
    made = []
    for i, (j, a) in enumerate(zip(jokes, files)):
        out = os.path.join(outdir, f"joke_{i:02d}.mp4")
        render_clip(j, a, out, os.path.join(work, f"c{i}"))
        made.append((out, round(dur(out), 2), j[:60]))
        print("OUT", out, round(dur(out), 2), flush=True)
    json.dump(made, open(os.path.join(work, "made.json"), "w"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
