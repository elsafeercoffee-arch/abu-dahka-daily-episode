"""Channel watermark, burned into the file itself (never added at post time).
Top-right corner, semi-transparent, small enough to stay clean on a phone and far away
from the burned captions, which sit at the bottom centre."""
import os
import captions

TEXT = "@mros_official"
FONTS = ["Amiri-Regular.ttf", "NotoNaskhArabic[wght].ttf"]


def font(workdir=""):
    for f in FONTS:
        p = os.path.join(os.path.abspath(workdir or "."), captions.FONT_DIR, f)
        if os.path.exists(p):
            return p
    for p in ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
              "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"):
        if os.path.exists(p):
            return p
    return ""


def chain(workdir=""):
    """An ffmpeg filter fragment to append after the captions filter, or "" if no font."""
    fp = font(workdir)
    if not fp:
        return ""
    fp = fp.replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'")
    return ("drawtext=fontfile='%s':text='%s':fontcolor=white@0.55:fontsize=h*0.034:"
            "box=1:boxcolor=black@0.28:boxborderw=10:x=w-tw-22:y=22" % (fp, TEXT))
