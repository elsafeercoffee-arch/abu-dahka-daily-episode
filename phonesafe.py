"""Every file we publish has to open on a phone, not just in ffmpeg.

Owner's report, Dec 6: the «سؤال اليوم» video would not open on his phone. The delivered file
was h264 High yuvj420p full range with AAC mono at 96 kHz. The 96 kHz came from our own audio
finish (ffmpeg's loudnorm filter works at 192 kHz and the AAC encoder kept the highest rate it
allows), and the full-range flag came from the JPEG stills. Some phones refuse exactly that
pair, so no file leaves the pipeline without this check.

`problems()` lists what is off-spec; `ensure()` re-encodes only when something is, to a
conservative encode: h264 High level 4.0, yuv420p limited range bt709, AAC 44.1 kHz stereo,
faststart, same duration and content.
"""
import json
import os
import subprocess

MAX_RATE = 48000
SAFE_VF = "scale=in_range=pc:out_range=tv,setsar=1,format=yuv420p"


def probe(path):
    p = subprocess.run(["ffprobe", "-v", "error", "-show_entries",
                        "stream=codec_type,codec_name,profile,level,pix_fmt,color_range,"
                        "sample_rate,channels",
                        "-show_entries", "format=duration,size", "-of", "json", path],
                       capture_output=True, text=True)
    try:
        return json.loads(p.stdout or "{}")
    except Exception:
        return {}


def moov_first(path):
    """True when the index (moov) sits before the media data, so a player can start at once."""
    try:
        with open(path, "rb") as f:
            head = f.read(1024 * 1024)
    except Exception:
        return False
    a, b = head.find(b"moov"), head.find(b"mdat")
    if a < 0:
        return False
    return b < 0 or a < b


def problems(path):
    out = []
    j = probe(path)
    if not j.get("streams"):
        return ["unreadable file"]
    for s in j["streams"]:
        kind = s.get("codec_type")
        if kind == "video":
            if s.get("codec_name") != "h264":
                out.append("video codec %s" % s.get("codec_name"))
            if s.get("pix_fmt") != "yuv420p":
                out.append("pix_fmt %s" % s.get("pix_fmt"))
            if str(s.get("color_range") or "").lower() in ("pc", "jpeg", "full"):
                out.append("full-range colour")
            try:
                if int(s.get("level") or 0) > 40:
                    out.append("level %s" % s.get("level"))
            except Exception:
                pass
        elif kind == "audio":
            try:
                if int(s.get("sample_rate") or 0) > MAX_RATE:
                    out.append("sample rate %s" % s.get("sample_rate"))
            except Exception:
                pass
            try:
                if int(s.get("channels") or 0) > 2:
                    out.append("channels %s" % s.get("channels"))
            except Exception:
                pass
    if not moov_first(path):
        out.append("moov at the end (no faststart)")
    return out


def ensure(path, crf="20", quiet=False):
    """Return a path that is safe to publish. Unchanged when the file already is."""
    bad = problems(path)
    if not bad:
        if not quiet:
            print("phonesafe: clean", os.path.basename(path), flush=True)
        return path
    if not quiet:
        print("phonesafe: fixing", os.path.basename(path), bad, flush=True)
    before = probe(path).get("format", {}).get("duration")
    tmp = path + ".safe.mp4"
    cmd = ["ffmpeg", "-y", "-v", "error", "-i", path, "-vf", SAFE_VF,
           "-c:v", "libx264", "-preset", "medium", "-profile:v", "high", "-level", "4.0",
           "-crf", crf, "-pix_fmt", "yuv420p", "-color_range", "tv",
           "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
           "-c:a", "aac", "-b:a", "128k", "-ar", "44100", "-ac", "2",
           "-movflags", "+faststart", tmp]
    subprocess.run(cmd, check=True)
    if not os.path.exists(tmp) or os.path.getsize(tmp) < 1000:
        raise RuntimeError("phonesafe produced nothing for " + path)
    try:
        after = probe(tmp).get("format", {}).get("duration")
        if before and after and abs(float(before) - float(after)) > 0.35:
            raise RuntimeError("duration changed %.2f -> %.2f" % (float(before), float(after)))
    except ValueError:
        pass
    os.replace(tmp, path)
    left = problems(path)
    if not quiet:
        print("phonesafe: now", left or "clean", flush=True)
    if left:
        raise SystemExit("STILL NOT PHONE-SAFE: %s %s" % (os.path.basename(path), left))
    return path


if __name__ == "__main__":
    import sys
    for p in sys.argv[1:]:
        print(p, problems(p))
        print(ensure(p))
