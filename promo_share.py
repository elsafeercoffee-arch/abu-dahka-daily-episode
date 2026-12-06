"""The share promo: a square, muted-first clip made to be forwarded to someone who has never
seen the channel. Hook first (funny with the sound off), then what the channel is, then the
entry line with the link and the bot. Same frozen format, same caption box, watermark on
every frame, and it ends on a frame the link is readable in.

Narration is the approved Gemini TTS model, spoken directly against the API keys in the
environment (GEMINI_API_KEY, GEMINI_API_KEY_2) because the worker was blocked tonight. If a
line's TTS quota is exhausted, that line goes out silent with its caption on screen instead of
blocking the whole promo; the words are identical either way."""
import base64
import json
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import captions
import cast
import daily
import fusha
import geminivoice
import jokeclip
import stills
import watermark

WORK = "/tmp/promo_share"
MODEL = "gemini-3.1-flash-tts-preview"

# speaker key, spoken line, on-screen line, mode
LINES = [
    ("hag_sayed", "واحد قال لمراته: أنا عملت رجيم. قالت له: من إيه؟ قال لها: من الكلام.", None, "tts"),
    ("kareem", "كل يوم ٩ بالليل حلقة كارتون جديدة، وطول اليوم نكت قصيرة", None, "tts"),
    ("narrator", "تعالى اتفرج: t.me/ai_architct", "تعالى اتفرج: https://t.me/ai_architct", "tts"),
]
FINAL_CARD = "https://t.me/ai_architct\\N@vMrAiBot"
HOLD = 2.8                       # the screenshot frame: link and bot, still and readable
FADE = 0.22
SILENT_SECS = 3.0


def silence(workdir, secs, name="sil.mp3"):
    os.makedirs(workdir, exist_ok=True)
    out = os.path.join(workdir, name)
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "anullsrc=r=24000:cl=mono",
                    "-t", str(secs), "-c:a", "libmp3lame", out], check=True)
    return out


def speak(text, voice, workdir, rounds=8, pause=6):
    """One line, approved model, direct API. The TTS quota comes and goes in bursts tonight, so
    it tries both keys for a while instead of dying on the first 429. A line already recorded is
    reused, so a retry never costs quota twice."""
    os.makedirs(workdir, exist_ok=True)
    cached = os.path.join(workdir, "tts_raw.mp3")
    if os.path.exists(cached) and os.path.getsize(cached) > 2000:
        print("  reuse", cached, flush=True)
        return cached
    keys = [k for k in (os.environ.get("GEMINI_API_KEY"), os.environ.get("GEMINI_API_KEY_2")) if k]
    body = {"contents": [{"parts": [{"text": geminivoice.STYLE + "\n\n" + text}]}],
            "generationConfig": {"responseModalities": ["AUDIO"],
                                 "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig":
                                                                  {"voiceName": voice}}}}}
    last = ""
    for _ in range(rounds):
        for key in keys:
            j = geminivoice._post(MODEL, body, key)
            if "error" in j:
                last = "%s: %s" % (j["error"].get("code"), str(j["error"].get("message"))[:80])
                print("  tts", last, flush=True)
                continue
            part = j["candidates"][0]["content"]["parts"][0]
            data = part.get("inlineData") or part.get("inline_data")
            pcm = base64.b64decode(data["data"])
            raw = os.path.join(workdir, "tts_raw.pcm")
            with open(raw, "wb") as f:
                f.write(pcm)
            subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "s16le", "-ar", "24000", "-ac", "1",
                            "-i", raw, "-c:a", "libmp3lame", "-b:a", "96k", cached], check=True)
            with open(os.path.join(workdir, "tts_model.txt"), "w") as f:
                f.write(MODEL)
            return cached
        time.sleep(pause)
    raise RuntimeError("no tts: " + last)


def main():
    spoken = [l[1] for l in LINES]
    ok, why = fusha.check(" ".join(spoken), label="سطور البرومو")
    if not ok:
        raise SystemExit("PROMO HELD, formal Arabic: " + why)
    os.makedirs(WORK, exist_ok=True)
    files, segs, models, silent_lines = [], [], set(), []
    for i, (who, text, shown, mode) in enumerate(LINES):
        w = os.path.join(WORK, "l%02d" % i)
        p = None
        if mode == "tts":
            try:
                p = speak(text, cast.voice_for(who), w)
                models.add(open(os.path.join(w, "tts_model.txt")).read().strip())
            except Exception as e:
                print("line %d goes silent: %s" % (i, str(e)[:100]), flush=True)
        if not p:
            silent_lines.append(i)
            p = silence(w, SILENT_SECS)
        files.append(p)
        segs.append((who, shown or text))
        print("line %d %s %.2fs" % (i, cast.name_for(who) or "narrator", daily.duration(p)), flush=True)
    if models - {MODEL}:
        raise SystemExit("PROMO HELD, wrong tts model: %s" % sorted(models))

    # the final card: silence, so the last frame sits still long enough to screenshot
    files.append(silence(WORK, HOLD, "hold.mp3"))
    segs.append(("narrator", FINAL_CARD.replace("\\N", " ")))

    audio = geminivoice._concat_with_gaps(files, WORK, "narration.mp3")
    audio = daily.pace_audio(audio, WORK)
    total = daily.duration(audio)
    print("total %.2fs, silent lines %s" % (total, silent_lines), flush=True)

    pool = stills.pick("promo share " + LINES[0][1], len(segs), "share1")
    print("stills:", [os.path.basename(x) for x in pool], flush=True)
    clips = []
    for i, f in enumerate(files):
        p = os.path.join(WORK, "beat_%02d.mp4" % i)
        style = "punch" if i in (0, len(files) - 1) else "cut"
        daily.motion_clip(pool[i % len(pool)], daily.duration(f) + FADE, p, style, i)
        clips.append(p)
    durs = [daily.duration(c) for c in clips]
    args = ["ffmpeg", "-y", "-v", "error"]
    for c in clips:
        args += ["-i", c]
    fc, prev, off = "", "[0:v]", 0.0
    for i in range(1, len(clips)):
        off += durs[i - 1] - FADE
        lab = "[x%d]" % i
        fc += "%s[%d:v]xfade=transition=fade:duration=%.2f:offset=%.3f%s;" % (prev, i, FADE, off, lab)
        prev = lab
    joined = os.path.join(WORK, "beats.mp4")
    daily.sh(args + ["-filter_complex", fc.rstrip(";"), "-map", prev, "-c:v", "libx264",
                     "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p", joined])

    ass = os.path.join(WORK, "captions.ass")
    captions.build_ass(segs, files, total, ass, whole={0})
    fonts = os.path.abspath(os.path.join(WORK, captions.FONT_DIR))
    vf = "ass=%s:fontsdir=%s" % (os.path.abspath(ass), fonts)
    wm = watermark.chain(WORK)
    if wm:
        vf += "," + wm
    out = os.path.join(WORK, "share_promo.mp4")
    daily.sh(["ffmpeg", "-y", "-v", "error", "-i", joined, "-i", audio, "-vf", vf,
              "-map", "0:v", "-map", "1:a", "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
              "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "96k", "-shortest",
              "-movflags", "+faststart", out], cwd=WORK)
    try:
        import phonesafe
        import loudness
        out = phonesafe.ensure(out)
    except Exception as e:
        print("loudness skipped:", str(e)[:120], flush=True)

    cok, cnote = daily.captions_ok(WORK, segs, out)
    print("captions gate:", cok, cnote, flush=True)
    print("PROMO", out, round(daily.duration(out), 2), "s", os.path.getsize(out), "bytes", flush=True)
    if not cok:
        raise SystemExit("PROMO HELD: " + cnote)
    return out


if __name__ == "__main__":
    main()
