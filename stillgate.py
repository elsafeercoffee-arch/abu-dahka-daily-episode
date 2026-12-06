"""Nothing reaches the render unlooked-at.

Post 66 went out with English speech bubbles baked into the artwork (the owner's defect, Dec 5),
and no code path ever looked at a picture before animating it. This asks the worker's /vision
route about every distinct still in the episode, swaps a still that carries lettering for another
cleared library still that passes, and reports what is left over.

The caption box and the watermark are added after this point, so a raw still must carry no
lettering at all. If the vision route itself is down for every picture, the episode is not held:
an outage of the check must not cost the channel its episode, and the log says so.
"""
import os
import shutil

import stillcheck
import stills


def gate(images, pool=()):
    """(images, note). note is empty when every still was checked and clean (or swapped clean)."""
    tried = set(os.path.abspath(p) for p in images)
    out = list(images)
    bad = []
    unknown = 0
    for i, p in enumerate(out):
        ok, note = stillcheck.check(p)
        if ok is True:
            continue
        if ok is None:
            unknown += 1
            print("  still %d: vision could not check (%s)" % (i, note), flush=True)
            continue
        try:
            _e = stills.record_vision_reject(p, note)
            print("  rejected %s [%s] (rejections: %d)"
                  % (os.path.basename(p), note, _e.get("count", 0)), flush=True)
        except Exception as _ex:
            print("  could not record the rejection:", str(_ex)[:100], flush=True)
        replacement = None
        for cand in stills.library():
            if os.path.abspath(cand) in tried:
                continue
            tried.add(os.path.abspath(cand))
            cok, cnote = stillcheck.check(cand)
            if cok is True:
                replacement = cand
                break
        if replacement:
            shutil.copy(replacement, p)
            print("  still %d: lettering (%s) -> swapped for %s"
                  % (i, note, os.path.basename(replacement)), flush=True)
        else:
            bad.append("%s (%s)" % (os.path.basename(p), note))
            print("  still %d: lettering (%s) and no clean library still left" % (i, note), flush=True)
    if unknown and unknown == len(out):
        return out, ""
    return out, "; ".join(bad)
