"""Is this still usable? One question only: does it carry drawn lettering anywhere outside the
caption box and the watermark? Speech bubbles, signs, plaques, screens with characters, garbled
script - all of it fails, because a mangled bubble reads as a mistake on screen.

The automated check runs on the worker's /vision route (Gemini). While that route is missing or
errors, the answer is "unknown", never "clean": an unverified new still then loses to a library
still that a person has already looked at."""
import base64
import json
import os
import urllib.request

WORKER = os.environ.get("VISION_URL", "")          # e.g. https://abu-dahka-bot.<acct>.workers.dev/vision
SECRET = os.environ.get("IMAGE_SECRET", "")
PROMPT = ("Look at this cartoon still. Answer with JSON only: "
          '{"lettering": true|false, "where": "short note"}. '
          "lettering is true if the picture contains ANY drawn text, letters, digits or garbled "
          "writing anywhere: speech bubbles, signs, shop signs, posters, plaques, screens, books or "
          "papers with writing, clothing prints, number plates. Cartoon faces, hands and plain "
          "decoration are not lettering. Text is never expected in this artwork, so anything that "
          "looks like writing counts.")


def check(path, timeout=45):
    """(ok, note). ok is True (clean), False (lettering found), or None (could not check)."""
    if not WORKER:
        return None, "no vision route configured"
    try:
        with open(path, "rb") as f:
            b64 = base64.b64encode(f.read()).decode()
        body = json.dumps({"image": b64, "prompt": PROMPT, "secret": SECRET}).encode()
        req = urllib.request.Request(WORKER, data=body, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = json.load(r)
        txt = raw.get("text") or raw.get("result") or ""
        m = json.loads(txt[txt.find("{"): txt.rfind("}") + 1])
        if m.get("lettering") is True:
            return False, "lettering: " + str(m.get("where") or "")[:80]
        return True, "clean"
    except Exception as e:
        return None, "check failed: " + str(e)[:80]
