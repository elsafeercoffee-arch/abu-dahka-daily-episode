"""Episode narration from Gemini TTS: one request for the whole episode.

Why one request: the free tier caps gemini-3.1-flash-tts-preview at a handful of
requests per model per key per day, so a 14-line episode cannot be 14 calls.
The model speaks the whole episode as a two-speaker dialogue (narrator + family),
and the per-line audio the captions need is cut back out of that single file by
finding the pauses between lines.
"""
import base64
import json
import os
import re
import subprocess
import time
import urllib.error
import urllib.request

MODELS = [m.strip() for m in os.environ.get(
    "GEMINI_TTS_MODELS",
    "gemini-3.1-flash-tts-preview,gemini-3.8-flash-lite-tts,gemini-2.5-flash-preview-tts"
).split(",") if m.strip()]
VOICE_NARRATOR = os.environ.get("GEMINI_TTS_VOICE", "Charon")
VOICE_FAMILY = os.environ.get("GEMINI_TTS_VOICE2", "Iapetus")
LAST_SERVED_MODEL = ""
# one request cannot carry a full episode: a 352-word narration came back with
# finishReason SAFETY and no audio at all, so the script is spoken in chunks and the
# per-line clips of every chunk are stitched in order. Captions read those same files.
CHUNK_WORDS = int(os.environ.get("TTS_CHUNK_WORDS", "150"))
GAP = 0.3                     # the silence between lines, same as the edge-tts path
STYLE = ("Read exactly the text below, word for word, as a warm Cairene family sitcom. "
         "Every speaker keeps their own voice. Speak colloquial Egyptian Arabic naturally, "
         "clearly and unhurried, articulating every word, a little slower than a natural "
         "pace so nothing blurs, "
         "with light comic timing and no exaggeration. Do not add, invent, improvise, repeat "
         "or continue anything. Read each line once, in order, and leave a short pause "
         "between lines.")


def _keys():
    out = []
    for name in ("GEMINI_API_KEY", "GEMINI_API_KEY_2"):
        v = os.environ.get(name, "").strip()
        if v:
            out.append(v)
    return out


def _dur(path):
    return float(subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
        check=True, capture_output=True, text=True).stdout.strip())


def _post(model, body, key):
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}"
    req = urllib.request.Request(url, data=json.dumps(body, ensure_ascii=False).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=180) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        return json.loads(e.read().decode() or "{}")


WORKER_URL = os.environ.get("TTS_ENDPOINT", "https://abu-dahka-bot.elsafeercoffee.workers.dev/tts")
WORKER_SECRET = os.environ.get("IMAGE_SECRET", "")


def _decode_audio(j, workdir):
    part = j["candidates"][0]["content"]["parts"][0]
    data = part.get("inlineData") or part.get("inline_data")
    pcm = base64.b64decode(data["data"])
    raw = os.path.join(workdir, "tts_raw.pcm")
    with open(raw, "wb") as f:
        f.write(pcm)
    out = os.path.join(workdir, "tts_raw.mp3")
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "s16le", "-ar", "24000", "-ac", "1",
                    "-i", raw, "-c:a", "libmp3lame", "-b:a", "96k", out], check=True)
    return out


def _speak_worker(payload, workdir):
    """The Worker holds the Gemini keys; the runner only needs IMAGE_SECRET."""
    body = dict(payload)
    body["style"] = STYLE
    req = urllib.request.Request(WORKER_URL, data=json.dumps(body, ensure_ascii=False).encode(),
                                 headers={"content-type": "application/json",
                                          "user-agent": "abu-dahka-daily/1.0",
                                          "x-image-secret": WORKER_SECRET})
    last = ""
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=300) as r:
                served = r.headers.get("x-tts-model") or ""
                j = json.load(r)
            global LAST_SERVED_MODEL
            LAST_SERVED_MODEL = served
            with open(os.path.join(workdir, "tts_model.txt"), "w") as f:
                f.write(served)
            return _decode_audio(j, workdir)
        except urllib.error.HTTPError as e:
            last = f"worker {e.code} " + e.read().decode()[:120]
        except Exception as e:
            last = str(e)[:160]
        print("  worker tts retry:", last, flush=True)
        time.sleep(5 * (attempt + 1))
    raise RuntimeError("worker tts failed: " + last)


def speak_episode(lines, workdir):
    """lines: [(speaker, text)] -> path of the raw mp3 for the whole episode."""
    out = os.path.join(workdir, "tts_raw.mp3")
    body_text = "\n".join(f"{spk}: {txt}" for spk, txt in lines)
    speakers = []
    for spk, _ in lines:
        if spk not in speakers:
            speakers.append(spk)
    speakers = speakers[:2] or ["الراوي"]
    if len(speakers) == 1:                     # one voice: plain single-speaker request
        body_text = "\n".join(txt for _, txt in lines)
        speech = {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": VOICE_NARRATOR}}}
    else:
        voice_of = {speakers[0]: VOICE_NARRATOR, speakers[1]: VOICE_FAMILY}
        svc = [{"speaker": s, "voiceConfig": {"prebuiltVoiceConfig": {"voiceName": v}}}
               for s, v in voice_of.items()]
        speech = {"multiSpeakerVoiceConfig": {"speakerVoiceConfigs": svc}}
    if WORKER_SECRET:
        payload = {"text": body_text}
        if os.environ.get("GEMINI_TTS_MODELS"):
            payload["models"] = MODELS
        if len(speakers) > 1:
            payload["speakers"] = [{"speaker": sp, "voice": v} for sp, v in voice_of.items()]
        else:
            payload["voice"] = VOICE_NARRATOR
        return _speak_worker(payload, workdir)
    body = {"contents": [{"parts": [{"text": STYLE + "\n\n" + body_text}]}],
            "generationConfig": {"responseModalities": ["AUDIO"], "speechConfig": speech}}
    last = ""
    for model in MODELS:
      for key in _keys():
        for attempt in range(3):
            j = _post(model, body, key)
            if "error" in j:
                last = str(j["error"].get("message"))[:160]
                code = j["error"].get("code")
                print(f"  gemini tts {model} {code}: {last}", flush=True)
                if code == 429:
                    break                      # this model/key pair is done for the day
                time.sleep(4 * (attempt + 1))
                continue
            try:
                part = j["candidates"][0]["content"]["parts"][0]
            except (KeyError, IndexError):
                print("  gemini tts: empty answer", json.dumps(j)[:200], flush=True)
                time.sleep(3)
                continue
            data = part.get("inlineData") or part.get("inline_data")
            pcm = base64.b64decode(data["data"])
            raw = os.path.join(workdir, "tts_raw.pcm")
            with open(raw, "wb") as f:
                f.write(pcm)
            subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "s16le", "-ar", "24000", "-ac", "1",
                            "-i", raw, "-c:a", "libmp3lame", "-b:a", "96k", out], check=True)
            return out
    raise RuntimeError("gemini tts failed: " + (last or "no key"))


def _silences(path):
    """(start, end) of every pause in the file."""
    r = subprocess.run(["ffmpeg", "-hide_banner", "-i", path, "-af",
                        "silencedetect=n=-30dB:d=0.14", "-f", "null", "-"],
                       capture_output=True, text=True)
    text = r.stderr
    starts = [float(x) for x in re.findall(r"silence_start: (-?[0-9.]+)", text)]
    ends = [float(x) for x in re.findall(r"silence_end: ([0-9.]+)", text)]
    out = []
    for i, s in enumerate(starts):
        e = ends[i] if i < len(ends) else None
        if e is not None and e > s:
            out.append((max(0.0, s), e))
    return out


def _boundaries(path, weights, total):
    """Pick len(weights)-1 cut points that best match the expected line lengths."""
    n = len(weights)
    if n <= 1:
        return []
    sil = [((s + e) / 2.0) for s, e in _silences(path) if 0.35 < (s + e) / 2.0 < total - 0.35]
    want = [w / sum(weights) * total for w in weights]
    if len(sil) < n - 1:
        # not enough pauses found: fall back to the expected timeline
        cuts, acc = [], 0.0
        for w in want[:-1]:
            acc += w
            cuts.append(min(acc, total - 0.2))
        return cuts
    # dynamic programming over the candidate pauses
    INF = float("inf")
    best = [[INF] * len(sil) for _ in range(n - 1)]
    back = [[-1] * len(sil) for _ in range(n - 1)]
    exp_end = []
    acc = 0.0
    for w in want:
        acc += w
        exp_end.append(acc)
    for j, c in enumerate(sil):
        best[0][j] = abs(c - exp_end[0])
    for i in range(1, n - 1):
        for j, c in enumerate(sil):
            for k in range(j):
                if best[i - 1][k] == INF:
                    continue
                cost = best[i - 1][k] + abs(c - exp_end[i])
                if cost < best[i][j]:
                    best[i][j] = cost
                    back[i][j] = k
    j = min(range(len(sil)), key=lambda x: best[n - 2][x])
    if best[n - 2][j] == INF:
        raise RuntimeError("could not place caption boundaries")
    cuts = [0.0] * (n - 1)
    for i in range(n - 2, -1, -1):
        cuts[i] = sil[j]
        j = back[i][j] if i else j
    return sorted(cuts)


def split_episode(raw, lines, workdir):
    """Cut the single audio file into one clip per line, then rebuild the narration."""
    total = _dur(raw)
    weights = [max(4, len(txt)) for _, txt in lines]
    cuts = [0.0] + _boundaries(raw, weights, total) + [total]
    files = []
    for i in range(len(lines)):
        a = max(0.0, cuts[i] - 0.05)
        b = min(total, cuts[i + 1] + 0.05)
        p = os.path.join(workdir, f"seg_{i:02d}.mp3")
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", raw, "-ss", f"{a:.3f}",
                        "-to", f"{b:.3f}", "-c:a", "libmp3lame", "-b:a", "96k", p], check=True)
        files.append(p)
    sil = os.path.join(workdir, "sil.mp3")
    if not os.path.exists(sil):
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "anullsrc=r=24000:cl=mono",
                        "-t", str(GAP), "-c:a", "libmp3lame", sil], check=True)
    lst = os.path.join(workdir, "audio.txt")
    with open(lst, "w") as f:
        for p in files:
            f.write(f"file '{p}'\nfile '{sil}'\n")
    out = os.path.join(workdir, "narration.mp3")
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", lst,
                    "-c:a", "libmp3lame", "-b:a", "96k", out], check=True)
    return out, files


def narration_gemini(segs, workdir, clean, narrator_voice):
    """Same contract as the edge-tts narration(): (audio path, per-line files)."""
    lines = []
    for voice, text in segs:
        t = clean(text)
        if not t:
            continue
        lines.append(("الراوي" if voice == narrator_voice else "العيلة", t))
    if not lines:
        raise RuntimeError("nothing to speak")
    chunks = _chunk_lines(lines)
    if len(chunks) <= 1:
        raw = speak_episode(lines, workdir)
        return split_episode(raw, lines, workdir)
    files, models = [], set()
    for k, ch in enumerate(chunks):
        sub = os.path.join(workdir, f"chunk_{k:02d}")
        os.makedirs(sub, exist_ok=True)
        raw = speak_episode(ch, sub)
        models.add(LAST_SERVED_MODEL or "unknown")
        _, fl = split_episode(raw, ch, sub)
        files.extend(fl)
        print(f"  tts chunk {k + 1}/{len(chunks)}: {len(ch)} lines, model {LAST_SERVED_MODEL}", flush=True)
    if len(models) > 1:
        raise RuntimeError("tts model changed between chunks: %s" % sorted(models))
    with open(os.path.join(workdir, "tts_model.txt"), "w") as f:
        f.write(LAST_SERVED_MODEL or "unknown")
    out = _concat_with_gaps(files, workdir)
    return out, files


def _chunk_lines(lines, limit=None):
    """Split [(speaker, text)] into groups of at most `limit` words, never mid-line."""
    limit = limit or CHUNK_WORDS
    chunks, cur, n = [], [], 0
    for spk, txt in lines:
        w = len(txt.split())
        if cur and n + w > limit:
            chunks.append(cur)
            cur, n = [], 0
        cur.append((spk, txt))
        n += w
    if cur:
        chunks.append(cur)
    return chunks


def _concat_with_gaps(files, workdir, name="narration.mp3"):
    """Join per-line clips in order with the same short gap between lines."""
    sil = os.path.join(workdir, "sil.mp3")
    if not os.path.exists(sil):
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
                        "-i", "anullsrc=r=24000:cl=mono", "-t", str(GAP),
                        "-c:a", "libmp3lame", sil], check=True)
    lst = os.path.join(workdir, "audio.txt")
    with open(lst, "w") as f:
        for p in files:
            f.write(f"file '{p}'\nfile '{sil}'\n")
    out = os.path.join(workdir, name)
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", lst,
                    "-c:a", "libmp3lame", "-b:a", "96k", out], check=True)
    return out
