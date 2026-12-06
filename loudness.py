"""One audio finish for every file we publish: a consistent level, controlled peaks and a
little clarity. It remuxes (picture copied), so captions, watermark and timing never change.

Owner's spec, Dec 5: about -14 LUFS integrated, true peak -1 dB, gentle presence lift around
3-4 kHz, high-pass around 80 Hz, no heavy compression.
"""
import json
import os
import subprocess

TARGET_I = os.environ.get("LOUD_I", "-14")
TARGET_TP = os.environ.get("LOUD_TP", "-1")
TARGET_LRA = os.environ.get("LOUD_LRA", "11")
PRE = os.environ.get("LOUD_PRE", "highpass=f=80,equalizer=f=3500:width_type=q:w=1:g=2.5")
LIMIT = os.environ.get("LOUD_LIMIT", "0.85")    # -1.4 dBFS: the sample limiter overshoots a little, so this lands the true peak at about -1.2 dB


def _measure(path):
    p = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", path, "-af",
                        "loudnorm=I=%s:TP=%s:LRA=%s:print_format=json" % (TARGET_I, TARGET_TP, TARGET_LRA),
                        "-f", "null", "-"], capture_output=True, text=True)
    t = p.stderr
    j = t[t.rindex("{"):]
    j = j[:j.rindex("}") + 1]
    return json.loads(j)


def levels(path):
    """(integrated LUFS, true peak dB, LRA) as ffmpeg measures them, or (None, None, None)."""
    try:
        m = _measure(path)
        return (float(m["input_i"]), float(m["input_tp"]), float(m["input_lra"]))
    except Exception:
        return (None, None, None)


def finish(path, report=True):
    """Normalise in place. On any failure the original file is left untouched."""
    try:
        m = _measure(path)
        if float(m["input_i"]) < -60:
            print("loudness: silent input, skipped", path, flush=True)
            return path
        chain = ("%s,loudnorm=I=%s:TP=%s:LRA=%s:measured_I=%s:measured_TP=%s:measured_LRA=%s:"
                 "measured_thresh=%s:offset=%s:linear=true,alimiter=limit=%s:attack=5:release=50:level=false"
                 % (PRE, TARGET_I, TARGET_TP, TARGET_LRA, m["input_i"], m["input_tp"],
                    m["input_lra"], m["input_thresh"], m["target_offset"], LIMIT))
        tmp = path + ".loud.mp4"
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", path, "-c:v", "copy", "-af", chain,
                        "-c:a", "aac", "-b:a", "128k", "-ar", "44100", "-ac", "2",
                        "-movflags", "+faststart", tmp], check=True)
        if not os.path.exists(tmp) or os.path.getsize(tmp) < 1000:
            raise RuntimeError("empty output")
        os.replace(tmp, path)
        if report:
            a = _measure(path)
            print("LOUD %s before %.1f/%.1f/%.1f after %.1f/%.1f/%.1f"
                  % (os.path.basename(path), float(m["input_i"]), float(m["input_tp"]), float(m["input_lra"]),
                     float(a["input_i"]), float(a["input_tp"]), float(a["input_lra"])), flush=True)
        return path
    except Exception as e:
        print("loudness skipped:", str(e)[:160], flush=True)
        for junk in (path + ".loud.mp4",):
            try:
                os.remove(junk)
            except Exception:
                pass
        return path
