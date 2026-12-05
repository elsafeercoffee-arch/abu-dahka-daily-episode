"""A library of cartoon stills already on disk, committed to the repo, so a video can always
be built. A freshly generated image is a nice-to-have; when the image route is blocked the
render falls back to these instead of failing."""
import hashlib
import json
import os
import shutil

HERE = os.path.dirname(os.path.abspath(__file__))
DIR = os.path.join(HERE, "stills")


def library():
    try:
        m = json.load(open(os.path.join(DIR, "manifest.json"), encoding="utf-8"))
        files = [os.path.join(DIR, s["file"]) for s in m.get("stills", [])]
    except Exception:
        files = []
    files = [f for f in files if os.path.exists(f)]
    if not files and os.path.isdir(DIR):
        files = sorted(os.path.join(DIR, f) for f in os.listdir(DIR) if f.lower().endswith((".png", ".jpg")))
    return files


def pick(text, n, seed=""):
    """n distinct stills, chosen deterministically from the text so a given script always
    gets the same look and different episodes get different ones."""
    files = library()
    if not files:
        return []
    h = int(hashlib.sha256((text or "" + seed).encode()).hexdigest(), 16)
    start = h % len(files)
    out = []
    for i in range(min(n, len(files))):
        out.append(files[(start + i * 5) % len(files)])
    while len(out) < n:                       # fewer stills than slots: repeat the last
        out.append(out[-1] if out else files[0])
    return out


def copy_to(text, dest, seed=""):
    got = pick(text, 1, seed)
    if not got:
        return None
    os.makedirs(os.path.dirname(os.path.abspath(dest)) or ".", exist_ok=True)
    shutil.copy(got[0], dest)
    return dest
