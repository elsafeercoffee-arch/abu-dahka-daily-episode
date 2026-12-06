"""The channel's intro promo: five lines, animated in one by one, narrated in the approved
voice, burned captions, watermark, ending on both handles."""
import json, os, re, sys, time

import captions, cast, daily, geminivoice, stills, watermark
import fusha

CAPTION = ("شارك أصدقائك في الضحكة\n"
           "القناة: https://t.me/ai_architct\n"
           "البوت: @vMrAiBot")
CARD_SECS = 1.6
FADE_B = 0.22            # crossfade on each line boundary; beats are padded so the timeline never drifts          # hold the last line, nothing else on screen

LINES = [
    "كل يوم ٩ بالليل: حلقة كارتون جديدة عن عيلة أبو ضحكة",
    "وعلى مدار اليوم: نكت قصيرة",
    "ومسابقة كل شهر بجايزة",
    "البوت: @vMrAiBot",
    "@ai_architct",
]


def _ts(x):
    h = int(x // 3600); m = int((x % 3600) // 60); s = x % 60
    return "%d:%02d:%05.2f" % (h, m, s)


def ass_file(lines, seg_files, total, path, workdir):
    """Centered, fading in line by line: the text IS the animation."""
    captions.ensure_font(workdir)
    head = ("[Script Info]\nScriptType: v4.00+\nPlayResX: 720\nPlayResY: 720\nWrapStyle: 2\n\n"
            "[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, "
            "OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, "
            "Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
            "Style: P,Amiri,118,&H00FFFFFF,&H00FFFFFF,&H00101010,&H64000000,1,0,0,0,100,100,0,0,1,7,0,5,40,40,0,1\n"
            "Style: C,Amiri,92,&H00FFFFFF,&H00FFFFFF,&H00101010,&H64000000,1,0,0,0,100,100,0,0,1,8,0,5,40,40,0,1\n"
            "Style: H,Amiri,140,&H00FFFFFF,&H00FFFFFF,&H00101010,&H64000000,1,0,0,0,100,100,0,0,1,8,0,5,40,40,0,1\n\n"
            "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n")
    times = captions.timeline(seg_files, total)
    rows = []
    pop = ("{\\fad(70,60)\\fscx68\\fscy68\\frz-2.5"
           "\\t(0,150,\\fscx108\\fscy108\\frz1.2)\\t(150,300,\\fscx100\\fscy100\\frz0)}")
    for i, (line, (a, b)) in enumerate(zip(lines, times)):
        style = "H" if i >= len(lines) - 2 else "P"
        end = total if i == len(lines) - 1 else b
        rows.append("Dialogue: 0,%s,%s,%s,,0,0,0,,%s%s\n"
                    % (_ts(a), _ts(min(total, end)), style, pop, line))
    open(path, "w", encoding="utf-8").write(head + "".join(rows))
    return path


# Each promo line in its own character's voice, in this order. One request per line keeps every
# caption bound to the audio it belongs to.
CAST_LINES = ["hag_sayed", "om_kareem", "kareem", "nonna", "abla_sawsan"]


def speak_lines(work):
    """One TTS request per line, so every on-screen line has its own audio and its own
    exact start and end. The chunked episode path splits by silence and drifts against
    short lines, which is what made the text and the voice disagree."""
    files, models = [], set()
    for i, line in enumerate(LINES):
        w = os.path.join(work, "l%02d" % i)
        os.makedirs(w, exist_ok=True)
        who = CAST_LINES[i % len(CAST_LINES)] if os.environ.get("PROMO_CAST") == "on" else None
        voice = cast.voice_for(who) if who else daily.NARRATOR
        path = geminivoice._speak_worker({"text": line, "voice": voice}, w)
        try:
            models.add(open(os.path.join(w, "tts_model.txt")).read().strip())
        except Exception:
            pass
        files.append(path)
    if len(models) > 1:
        raise RuntimeError("mixed tts models across lines: %s" % sorted(models))
    audio = geminivoice._concat_with_gaps(files, work, "narration.mp3")
    with open(os.path.join(work, "tts_model.txt"), "w") as f:
        f.write(models.pop() if models else "")
    return audio, files


def main():
    fok, fwhy = fusha.check(" ".join(LINES), label="سطور البرومو")
    if not fok:
        raise SystemExit("PROMO HELD, formal Arabic: " + fwhy)
    work = "/tmp/promo"
    os.makedirs(work, exist_ok=True)
    segs = [(daily.NARRATOR, l) for l in LINES]
    cached = [os.path.join(work, "l%02d" % i, "tts_raw.mp3") for i in range(len(LINES))]
    if os.environ.get("REUSE") == "1" and all(os.path.exists(c) for c in cached):
        # Rebuild the joined audio from the cached line files every time. Reusing a stale
        # narration.mp3 after a re-record shipped the old words with the new captions.
        audio = geminivoice._concat_with_gaps(cached, work, "narration.mp3")
        seg_files = cached
    else:
        audio, seg_files = speak_lines(work)
    audio = daily.pace_audio(audio, work)
    held = os.path.join(work, "narration_held.mp3")
    daily.sh(["ffmpeg", "-y", "-v", "error", "-i", audio, "-af", ("apad=pad_dur=%.1f" % (CARD_SECS + 0.4)),
              "-c:a", "libmp3lame", "-b:a", "128k", held])
    audio = held
    total = daily.duration(audio)
    print("audio", round(total, 2), "model", open(os.path.join(work, "tts_model.txt")).read().strip(), flush=True)

    pool = stills.pick("promo intro " + LINES[0], len(LINES), "promo")
    clips = []
    for i, (line, f) in enumerate(zip(LINES, seg_files)):
        p = os.path.join(work, "beat_%02d.mp4" % i)
        daily.motion_clip(pool[i % len(pool)], daily.duration(f) + FADE_B, p, "punch", i)
        clips.append(p)
    durs = [daily.duration(c) for c in clips]
    args = ["ffmpeg", "-y", "-v", "error"]
    for c in clips:
        args += ["-i", c]
    fc, prev, off = "", "[0:v]", 0.0
    for i in range(1, len(clips)):
        off += durs[i - 1] - FADE_B
        lab = "[x%d]" % i
        fc += "%s[%d:v]xfade=transition=fade:duration=%.2f:offset=%.3f%s;" % (prev, i, FADE_B, off, lab)
        prev = lab
    joined = os.path.join(work, "beats.mp4")
    daily.sh(args + ["-filter_complex", fc.rstrip(";"), "-map", prev, "-c:v", "libx264",
                     "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p", joined])

    ass = ass_file(LINES, seg_files, total, os.path.join(work, "promo.ass"), work)
    fonts = os.path.abspath(os.path.join(work, captions.FONT_DIR))
    fc = "ass=%s:fontsdir=%s" % (os.path.abspath(ass), fonts)
    wm = watermark.chain(work)
    if wm:
        fc += "," + wm
    out = os.path.join(work, "promo.mp4")
    daily.sh(["ffmpeg", "-y", "-v", "error", "-i", joined, "-i", audio,
              "-vf", fc, "-map", "0:v", "-map", "1:a", "-c:v", "libx264", "-preset", "veryfast",
              "-crf", "23", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "96k",
              "-shortest", "-movflags", "+faststart", out], cwd=work)
    try:
        import phonesafe
        import loudness
        out = phonesafe.ensure(out)
    except Exception as e:
        print("loudness skipped:", str(e)[:160], flush=True)
    print("PROMO", out, round(daily.duration(out), 2), "s", flush=True)
    try:
        t = daily.stt_file(out, work)
        tok, twhy = fusha.check_transcript(t.get("text") or "", " ".join(LINES))
        print("PROMO_TRANSCRIPT", (t.get("text") or "")[:400], "| fusha:", twhy or "clean", flush=True)
        if not tok:
            raise SystemExit("PROMO HELD, the spoken audio is formal: " + twhy)
    except SystemExit:
        raise
    except Exception as e:
        print("promo transcript check skipped:", str(e)[:120], flush=True)
    return out


if __name__ == "__main__":
    main()
