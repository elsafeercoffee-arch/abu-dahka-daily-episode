"""A library of cartoon stills already on disk, committed to the repo, so a video can always
be built. A freshly generated image is a nice-to-have; when the image route is blocked the
render falls back to these instead of failing."""
import hashlib
import json
import math
import os
import shutil

HERE = os.path.dirname(os.path.abspath(__file__))
DIR = os.path.join(HERE, "stills")


def _manifest():
    try:
        return json.load(open(os.path.join(DIR, "manifest.json"), encoding="utf-8"))
    except Exception:
        return {}


def unusable():
    """Stills an eye audit rejected: they carry drawn lettering (speech bubbles, plaques, screens
    with characters, garbled script) baked into the file, which no prompt can clean."""
    m = _manifest()
    bad = set(m.get("unusable") or [])
    bad |= {r.get("file") for r in (m.get("audit") or {}).get("rejected") or [] if r.get("file")}
    return bad


def library():
    """Every usable still: the manifest list minus anything the eye audit rejected."""
    bad = unusable()
    try:
        m = _manifest()
        files = [os.path.join(DIR, s["file"]) for s in m.get("stills", [])]
    except Exception:
        files = []
    files = [f for f in files if os.path.exists(f) and os.path.basename(f) not in bad]
    if not files and os.path.isdir(DIR):
        files = sorted(os.path.join(DIR, f) for f in os.listdir(DIR)
                       if f.lower().endswith((".png", ".jpg")) and f not in bad and f != "manifest.json")
    return files


def record_vision_reject(path, note, limit=3):
    """A still the vision gate keeps rejecting leaves the library.

    The gate can substitute, but substituting every night for the same picture hides the drift: the
    log says which still was rejected, what the model read on it and what replaced it, and after
    `limit` rejections the still joins the unusable list so the picker stops offering it."""
    import time as _t
    # only library stills are counted: a freshly generated picture lives at a temp path like
    # img.png and would pile every rejection onto one meaningless name
    try:
        if os.path.dirname(os.path.abspath(path)) != os.path.abspath(DIR):
            print("  (generated image, not counted against the library)", flush=True)
            return {"count": 0, "skipped": True}
    except Exception:
        pass
    m = _manifest()
    name = os.path.basename(path)
    rej = m.setdefault("vision_rejections", {})
    e = rej.get(name) or {"count": 0}
    e["count"] = int(e.get("count", 0)) + 1
    e["last_note"] = str(note)[:140]
    e["last_at"] = _t.strftime("%Y-%m-%d %H:%M")
    rej[name] = e
    if e["count"] >= limit:
        bad = set(m.get("unusable") or [])
        bad.add(name)
        m["unusable"] = sorted(bad)
    try:
        json.dump(m, open(os.path.join(DIR, "manifest.json"), "w", encoding="utf-8"),
                  ensure_ascii=False, indent=1)
    except Exception as exc:
        print("  could not write the still manifest:", str(exc)[:100], flush=True)
    return e


def pick(text, n, seed=""):
    """n distinct stills, chosen deterministically from the text so a given script always
    gets the same look and different episodes get different ones."""
    files = library()
    if not files:
        return []
    h = int(hashlib.sha256((text or "" + seed).encode()).hexdigest(), 16)
    start = h % len(files)
    step = next((k for k in (5, 7, 3, 11, 13, 2, 1) if math.gcd(k, len(files)) == 1), 1)
    out = []
    for i in range(min(n, len(files))):
        out.append(files[(start + i * step) % len(files)])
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
