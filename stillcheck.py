"""Is this still usable? One question only: does it carry drawn lettering anywhere outside the
caption box and the watermark? Speech bubbles, signs, plaques, screens with characters, garbled
script - all of it fails, because a mangled bubble reads as a mistake on screen.

The automated check runs on the worker's /vision route (Gemini). While that route is missing or
errors, the answer is "unknown", never "clean": an unverified new still then loses to a library
still that a person has already looked at."""
import base64
import hashlib
import json
import os
import urllib.request

WORKER = os.environ.get("VISION_URL", "")          # e.g. https://abu-dahka-bot.<acct>.workers.dev/vision
# the route accepts the bot token or its own IMAGE_SECRET; the repo's IMAGE_SECRET belongs to the
# image endpoint and is a different value, so it is not in this chain
SECRET = (os.environ.get("VISION_SECRET") or os.environ.get("TELEGRAM_BOT_TOKEN") or "")
PROMPT = ("You are checking one cartoon still before it is used in an animation. Answer with "
          'JSON only: {"lettering": true|false, "where": "short note"}.\n\n'
          "lettering is TRUE only when the picture contains writing a viewer would notice and try to "
          "read: speech bubbles, signs, shop signs, posters, plaques, screens or phones showing "
          "characters, books or papers with writing, clothing prints, number plates, banners.\n\n"
          "lettering is FALSE for everything else: cartoon faces, hands, bodies, plain decoration, "
          "texture on objects (engraved marks on banknotes or coins, fabric patterns, wood grain), "
          "tiny incidental squiggles that are not meant to be read.\n\n"
          "Judge only what is drawn in the picture. Do not describe it. JSON only.")

_SEEN = {}          # sha256 -> (ok, note), so one episode never pays twice for the same picture


def check(path, timeout=60):
    """(ok, note). ok is True (clean), False (lettering found), or None (could not check)."""
    if not WORKER:
        return None, "no vision route configured"
    try:
        with open(path, "rb") as f:
            raw_bytes = f.read()
        digest = hashlib.sha256(raw_bytes).hexdigest()
        if digest in _SEEN:
            return _SEEN[digest]
        b64 = base64.b64encode(raw_bytes).decode()
        body = json.dumps({"image": b64, "prompt": PROMPT, "secret": SECRET}).encode()
        req = urllib.request.Request(WORKER, data=body,
                                     headers={"Content-Type": "application/json",
                                              "User-Agent": "abu-dahka-stillcheck/1.0"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = json.load(r)
        txt = raw.get("text") or raw.get("result") or ""
        m = json.loads(txt[txt.find("{"): txt.rfind("}") + 1])
        if m.get("lettering") is True:
            out = (False, "lettering: " + str(m.get("where") or "")[:80])
        else:
            out = (True, "clean")
        _SEEN[digest] = out
        return out
    except Exception as e:
        return None, "check failed: " + str(e)[:80]
