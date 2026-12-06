"""Prove the still-lettering gate from the runner, without spending TTS or touching the channel.

The gate is the only thing standing between a picture with drawn lettering and the channel, and
it talks to a worker over the network, so a secret that works in one place and not another is a
silent hole (it failed that way once: the render said "vision could not check: 403"). This runs
the real check on two known pictures and fails loudly when either verdict is wrong.
"""
import os
import sys

import stillcheck
import stills

BAD = os.path.join("tests", "fixtures", "lettering_frame.png")   # English speech bubbles
GOOD = [p for p in stills.library()[:2]]


def main():
    if not os.environ.get("VISION_URL"):
        print("no VISION_URL set")
        return 2
    ok, note = stillcheck.check(BAD)
    print("lettering frame ->", ok, note)
    if ok is not False:
        print("FAIL: a frame with speech bubbles was not caught")
        return 1
    for p in GOOD:
        ok2, note2 = stillcheck.check(p)
        print("%s ->" % os.path.basename(p), ok2, note2)
        if ok2 is not True:
            print("FAIL: a clean library still was not cleared")
            return 1
    print("vision gate ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
