"""«سؤال اليوم» as a video instead of a text post, so it keeps the owner's video-only rule.

Same question lines as the text version, spoken in the approved voice, burned into the caption
box on a cleared still, watermark on every frame, and it holds on the question so a viewer can
read it with the sound off."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import captions
import cast
import daily
import jokeclip
import promo_share as ps
import stills
import watermark

WORK = "/tmp/question_video"


def build(question, work=WORK, hold=1.8, seed="q"):
    os.makedirs(work, exist_ok=True)
    segs_text = [("narrator", "سؤال اليوم"), ("narrator", question)]
    files = []
    for i, (who, text) in enumerate(segs_text):
        w = os.path.join(work, "l%02d" % i)
        try:
            files.append(ps.speak(text, cast.voice_for(who), w, rounds=6, pause=10))
        except Exception as e:
            # a quota blip must not cost the channel its question: the video still goes out with
            # the question readable on screen, silent for that line
            print("line %d goes silent: %s" % (i, str(e)[:100]), flush=True)
            files.append(ps.silence(w, 3.0))
        print("line %d %.2fs" % (i, daily.duration(files[-1])), flush=True)
    files.append(ps.silence(work, hold, "hold.mp3"))
    segs = segs_text + [("narrator", question)]

    import geminivoice
    audio = geminivoice._concat_with_gaps(files, work, "narration.mp3")
    audio = daily.pace_audio(audio, work)
    total = daily.duration(audio)
    print("total %.2fs" % total, flush=True)

    pool = stills.pick(question + seed, len(segs), seed)
    print("stills:", [os.path.basename(x) for x in pool], flush=True)
    clips = []
    for i, f in enumerate(files):
        p = os.path.join(work, "beat_%02d.mp4" % i)
        daily.motion_clip(pool[i % len(pool)], daily.duration(f) + ps.FADE, p,
                          "punch" if i == 0 else "cut", i)
        clips.append(p)
    durs = [daily.duration(c) for c in clips]
    args = ["ffmpeg", "-y", "-v", "error"]
    for c in clips:
        args += ["-i", c]
    fc, prev, off = "", "[0:v]", 0.0
    for i in range(1, len(clips)):
        off += durs[i - 1] - ps.FADE
        lab = "[x%d]" % i
        fc += "%s[%d:v]xfade=transition=fade:duration=%.2f:offset=%.3f%s;" % (prev, i, ps.FADE, off, lab)
        prev = lab
    joined = os.path.join(work, "beats.mp4")
    daily.sh(args + ["-filter_complex", fc.rstrip(";"), "-map", prev, "-c:v", "libx264",
                     "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p", joined])

    ass = os.path.join(work, "captions.ass")
    captions.build_ass(segs, files, total, ass, whole={1, 2})
    fonts = os.path.abspath(os.path.join(work, captions.FONT_DIR))
    vf = "ass=%s:fontsdir=%s" % (os.path.abspath(ass), fonts)
    wm = watermark.chain(work)
    if wm:
        vf += "," + wm
    out = os.path.join(work, "question_today.mp4")
    daily.sh(["ffmpeg", "-y", "-v", "error", "-i", joined, "-i", audio, "-vf", vf,
              "-map", "0:v", "-map", "1:a", "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
              "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "96k", "-shortest",
              "-movflags", "+faststart", out], cwd=work)
    try:
        import phonesafe
        import loudness
        out = phonesafe.ensure(out)
    except Exception as e:
        print("loudness skipped:", str(e)[:120], flush=True)
    cok, cnote = daily.captions_ok(work, segs, out)
    print("captions gate:", cok, cnote, flush=True)
    print("OUT", out, round(daily.duration(out), 2), "s", os.path.getsize(out), flush=True)
    if not cok:
        raise SystemExit("HELD: " + cnote)
    return out


if __name__ == "__main__":
    print(build(sys.argv[1] if len(sys.argv) > 1 else "إيه اللي بيشرب مية ويعطش تاني؟"))
