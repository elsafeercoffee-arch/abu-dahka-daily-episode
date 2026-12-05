"""Everything that ever went to the channel, and one place to ask "has this joke aired?".

The channel is the source of truth, but a deleted post is gone from it, and the text jokes
that used to go out were never in any file here. So history is assembled from every record
this repo keeps, and every post - video, backup, deleted, or text - writes a row into
aired_jokes.json the moment it is sent.

A joke counts as a repeat when it is close to anything in that history, not only when it is
word for word: the writer swaps one word and the owner still sees the same joke.
"""
import json, os, re, difflib

HERE = os.path.dirname(os.path.abspath(__file__))
AIRED = os.path.join(HERE, "aired_jokes.json")
SEEN = os.path.join(HERE, "jokes_seen.json")
STATE = os.path.join(HERE, "jokes_state.json")
JACCARD = 0.62          # token overlap that already reads as the same joke
RATIO = 0.72            # character-level closeness for the same reason


def norm(t):
    t = (t or "").lower()
    t = re.sub(r"[^\w\u0600-\u06FF ]+", " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t


def _read(path, default):
    try:
        return json.load(open(path, encoding="utf-8"))
    except Exception:
        return default


def history():
    """[(text, where)] from every record we keep: aired rows, the reserved/published registry,
    and every slot the state file remembers (that includes posts later deleted)."""
    out = []
    for row in _read(AIRED, {}).get("jokes", []):
        if row.get("joke"):
            out.append((row["joke"], row.get("where") or "aired"))
    st = _read(STATE, {})
    for day, items in (st.get("days") or {}).items():
        for e in items or []:
            if e.get("joke"):
                out.append((e["joke"], "%s %s" % (day, e.get("at") or "")))
    return out


def _setup(t):
    """The first sentence is the setup: two jokes that open the same way read as the same joke
    even when the punchline is different."""
    t = (t or "").strip()
    for sep in (".", "!", "؟", "?", "\n"):
        i = t.find(sep)
        if 0 < i < len(t) - 1:
            return t[:i]
    return t


def check(joke):
    """(is_repeat, closest_text, score, where). Empty history means not a repeat."""
    n = norm(joke)
    if not n:
        return False, "", 0.0, ""
    words = set(n.split())
    best = (0.0, "", "")
    for text, where in history():
        m = norm(text)
        if not m:
            continue
        mw = set(m.split())
        jac = len(words & mw) / max(1, len(words | mw))
        ratio = difflib.SequenceMatcher(None, n, m).ratio()
        score = max(jac / JACCARD, ratio / RATIO)
        if score > best[0]:
            best = (score, text, where)
    score, text, where = best
    if score >= 1.0:
        return True, text, round(score, 2), where
    st = norm(_setup(joke))
    for text2, where2 in history():
        s2 = norm(_setup(text2))
        if len(st.split()) >= 4 and s2:
            r = difflib.SequenceMatcher(None, st, s2).ratio()
            if r >= 0.60:
                return True, text2, round(score, 2), where2 + " (same setup)"
    return False, text, round(score, 2), where


def mark_aired(joke, where, message_id=None):
    d = _read(AIRED, {"jokes": []})
    d.setdefault("jokes", []).append({"joke": joke, "where": where, "message_id": message_id})
    json.dump(d, open(AIRED, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1 and sys.argv[1] == "check":
        print(check(" ".join(sys.argv[2:])))
    else:
        for text, where in history():
            print(where, "|", text[:90])
