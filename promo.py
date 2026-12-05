"""The channel's intro promo: five lines, animated in one by one, narrated in the approved
voice, burned captions, watermark, ending on both handles."""
import json, os, re, sys, time

import captions, daily, geminivoice, stills, watermark

CAPTION = ("شارك أصدقائك في الضحكة\n"
           "القناة: https://t.me/ai_architct\n"
           "البوت: @vMrAiBot")
CARD_SECS = 1.6          # hold the last line, nothing else on screen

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
        rows.append("Dialogue: 0,%s,%s,%s,,0,0,0,,%s%s\n"
                    % (_ts(a), _ts(min(total, b + 0.25)), style, pop, line))
    open(path, "w", encoding="utf-8").write(head + "".join(rows))
    return path


def main():
    work = "/tmp/promo"
    os.makedirs(work, exist_ok=True)
    segs = [(daily.NARRATOR, l) for l in LINES]
    cached = [os.path.join(work, "seg_%02d.mp3" % i) for i in range(len(LINES))]
    if os.environ.get("REUSE") == "1" and all(os.path.exists(c) for c in cached) and os.path.exists(os.path.join(work, "narration.mp3")):
        audio, seg_files = os.path.join(work, "narration.mp3"), cached
    else:
        audio, seg_files = geminivoice.narration_gemini(segs, work, daily.clean, daily.NARRATOR)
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
        daily.motion_clip(pool[i % len(pool)], daily.duration(f), p, "punch", i)
        clips.append(p)
    lst = os.path.join(work, "beats.txt")
    with open(lst, "w") as f:
        for c in clips:
            f.write("file '%s'\n" % c)
    joined = os.path.join(work, "beats.mp4")
    daily.sh(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", joined])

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
    print("PROMO", out, round(daily.duration(out), 2), "s", flush=True)
    return out


if __name__ == "__main__":
    main()
