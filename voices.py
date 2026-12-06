"""A casting sample: one line per character, each in its proposed voice, labelled on screen.
Nothing is published and no episode changes until the owner approves."""
import os
import time

import captions, cast, daily, geminivoice, stills, watermark

SAMPLE = [
    ("hag_sayed", "أنا من غير ما أدفع قرش عارف الحل."),
    ("om_kareem", "مفيش حاجة اسمها كده في بيتي."),
    ("kareem", "ده مش فشل، ده نسخة تجريبية."),
    ("nonna", "طبعاً. وأنا اللي هصلّح الدنيا لوحدي؟"),
    ("hanafy", "معلومة مؤكدة مية في المية... تقريباً."),
    ("abla_sawsan", "أنا سمعت حاجة. وأنا مش هسكت."),
]
WORK = "/tmp/voices"
FADE = 0.2


def _ts(x):
    h = int(x // 3600); m = int((x % 3600) // 60); s = x % 60
    return "%d:%02d:%05.2f" % (h, m, s)


def speak(work):
    files, models = [], set()
    gap = float(os.environ.get("TTS_GAP_SECS", "0"))     # the free tier limits requests per minute, not just per day
    for i, (key, line) in enumerate(SAMPLE):
        if i and gap:
            print("  waiting %.0fs for the per-minute window" % gap, flush=True)
            time.sleep(gap)
        d = os.path.join(work, "v%02d" % i)
        os.makedirs(d, exist_ok=True)
        cached = os.path.join(d, "tts_raw.mp3")
        if os.environ.get("TTS_REUSE") == "1" and os.path.exists(cached):
            path = cached
            print("  reuse", key, flush=True)
        else:
            path = geminivoice._speak_worker({"text": line, "voice": cast.voice_for(key)}, d)
        try:
            models.add(open(os.path.join(d, "tts_model.txt")).read().strip())
        except Exception:
            pass
        files.append(path)
    if len(models) > 1:
        raise RuntimeError("mixed tts models: %s" % sorted(models))
    with open(os.path.join(work, "tts_model.txt"), "w") as f:
        f.write(models.pop() if models else "")
    audio = geminivoice._concat_with_gaps(files, work, "narration.mp3")
    return audio, files


def ass(lines, seg_files, total, path, work):
    captions.ensure_font(work)
    head = ("[Script Info]\nScriptType: v4.00+\nPlayResX: 720\nPlayResY: 720\nWrapStyle: 2\n\n"
            "[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, "
            "OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, "
            "Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
            "Style: L,Amiri,74,&H0055E0FF,&H00FFFFFF,&H00101010,&H00000000,1,0,0,0,100,100,0,0,1,7,0,5,40,40,0,1\n"
            "Style: P,Amiri,96,&H00FFFFFF,&H00FFFFFF,&H00101010,&H00000000,1,0,0,0,100,100,0,0,1,8,0,5,40,40,0,1\n\n"
            "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n")
    times = captions.timeline(seg_files, total)
    rows = []
    pop = ("{\\fad(70,50)\\fscx68\\fscy68\\frz-2.5"
           "\\t(0,150,\\fscx108\\fscy108\\frz1.2)\\t(150,300,\\fscx100\\fscy100\\frz0)}")
    for i, ((key, line), (a, b)) in enumerate(zip(lines, times)):
        end = total if i == len(lines) - 1 else b
        rows.append("Dialogue: 0,%s,%s,L,,0,0,0,,{\\an5\\pos(360,210)\\fad(60,0)}%s\n"
                    % (_ts(a), _ts(end), cast.name_for(key)))
        rows.append("Dialogue: 0,%s,%s,P,,0,0,0,,{\\an5\\pos(360,430)}%s%s\n"
                    % (_ts(a), _ts(end), pop, line))
    open(path, "w", encoding="utf-8").write(head + "".join(rows))
    return path
def narration_cast(segs, workdir, clean=None, max_requests=None):
    """Per-character narration for a full episode, grouped per scene.

    Consecutive lines by the same character go into ONE request (the free tier charges per
    request, not per word), and that request's audio is then cut per line so every caption
    still binds to its own voice. A full episode is normally 8-10 requests, not one per line.

    Fails closed: if any scene cannot be spoken, it raises, so a half-cast episode can never
    be built and published.
    """
    lines = []                      # (speaker key, text)
    for voice, text in segs:
        t = clean(text) if clean else text
        if not t:
            continue
        key = voice if (voice is None or voice in cast.CAST) else cast.speaker_of(text)
        lines.append((key, t))
    if not lines:
        raise RuntimeError("nothing to speak")

    # group consecutive lines by the same speaker
    groups = []                     # [(key, [text, ...])]
    for key, t in lines:
        if groups and groups[-1][0] == key:
            groups[-1][1].append(t)
        else:
            groups.append((key, [t]))

    if max_requests and len(groups) > max_requests:
        raise RuntimeError("cast needs %d requests for %d lines, budget is %d: trim the scene changes "
                           "or run it single-voice" % (len(groups), len(lines), max_requests))
    files, models = [], set()
    gap = float(os.environ.get("CAST_GAP_SECS", "25"))   # the free tier allows one TTS request per project per minute
    for gi, (key, texts) in enumerate(groups):
        if gi and gap:
            print("  waiting %.0fs for the per-minute window" % gap, flush=True)
            time.sleep(gap)
        d = os.path.join(workdir, "g%02d" % gi)
        os.makedirs(d, exist_ok=True)
        payload = {"text": "\n".join(texts), "voice": cast.voice_for(key)}
        raw = geminivoice._speak_worker(payload, d)
        try:
            models.add(open(os.path.join(d, "tts_model.txt")).read().strip())
        except Exception:
            pass
        if len(texts) == 1:
            files.append(raw)
        else:
            sub = geminivoice.split_episode(raw, [(key, t) for t in texts], d)
            files.extend(sub[1] if isinstance(sub, tuple) else sub)
        print("  cast scene %d/%d %s %d line(s)" % (gi + 1, len(groups), key, len(texts)), flush=True)
    if len(models) > 1:
        raise RuntimeError("mixed tts models across scenes: %s" % sorted(models))
    with open(os.path.join(workdir, "tts_model.txt"), "w") as f:
        f.write(models.pop() if models else "")
    audio = geminivoice._concat_with_gaps(files, workdir, "narration.mp3")
    print("CAST_REQUESTS", len(groups), flush=True)
    return audio, files


def main():
    os.makedirs(WORK, exist_ok=True)
    audio, seg_files = speak(WORK)
    audio = daily.pace_audio(audio, WORK)
    total = daily.duration(audio)
    print("audio", round(total, 2), "model", open(os.path.join(WORK, "tts_model.txt")).read().strip(), flush=True)

    pool = stills.pick("casting " + " ".join(l for _, l in SAMPLE), len(SAMPLE), "cast")
    clips, durs = [], []
    for i, (key, line) in enumerate(SAMPLE):
        p = os.path.join(WORK, "beat_%02d.mp4" % i)
        d = daily.duration(seg_files[i]) + FADE
        daily.motion_clip(pool[i % len(pool)], d, p, "punch", i)
        clips.append(p); durs.append(d)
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

    a = ass(SAMPLE, seg_files, total, os.path.join(WORK, "cast.ass"), WORK)
    fonts = os.path.abspath(os.path.join(WORK, captions.FONT_DIR))
    fc2 = "ass=%s:fontsdir=%s" % (os.path.abspath(a), fonts)
    wm = watermark.chain(WORK)
    if wm:
        fc2 += "," + wm
    out = os.path.join(WORK, "cast_sample.mp4")
    daily.sh(["ffmpeg", "-y", "-v", "error", "-i", joined, "-i", audio, "-vf", fc2,
              "-map", "0:v", "-map", "1:a", "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
              "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "96k", "-shortest",
              "-movflags", "+faststart", out], cwd=WORK)
    try:
        import phonesafe
        import loudness
        out = phonesafe.ensure(out)
    except Exception as e:
        print("loudness skipped:", str(e)[:160], flush=True)
    print("CAST", out, round(daily.duration(out), 2), "s", flush=True)
    return out


if __name__ == "__main__":
    main()
