"""Pre-built, pre-verified joke clips, one per slot when the fresh joke fails.

The owner's rule: a slot never ends empty. So every clip here was rendered and passed the
same gate a live clip passes before it was stored, and posting one costs no TTS request and
no render time: the slot takes the file and posts it at the scheduled minute.

    python3 joke_backup.py build 3     # render and verify up to 3 clips (spends one request each)
    python3 joke_backup.py list        # what is ready
"""
import glob, hashlib, json, os, shutil, sys, time

import jokeclip as jc

BACKUP_DIR = "joke_backup"


def _entries():
    out = []
    for meta in sorted(glob.glob(os.path.join(BACKUP_DIR, "*.json"))):
        try:
            m = json.load(open(meta, encoding="utf-8"))
        except Exception:
            continue
        clip = meta[:-5] + ".mp4"
        if os.path.exists(clip):
            out.append({"clip": clip, "meta": meta, "joke": m.get("joke", ""),
                        "model": m.get("model", ""), "at": m.get("at", ""),
                        "match": m.get("match"), "max_gap": m.get("max_gap")})
    return out


def count():
    return len(_entries())


def take(consume=True):
    """The next ready clip, marked used by removing it from the pool. (entry or None)"""
    for e in _entries():
        if not e["joke"]:
            continue
        if not consume:
            return e
        try:
            os.remove(e["clip"])
        except Exception:
            pass
        try:
            os.remove(e["meta"])
        except Exception:
            pass
        return e
    return None


SLOT_CLEAR_MIN = 20       # minutes a slot post needs before a refill may start


def _minutes_since_last_slot():
    """How long ago the newest slot posted, in minutes, or None when nothing is recorded.

    A refill that starts right after a slot hands the writer the joke that just aired, and it
    echoes the opening instead of moving away from it. Twenty minutes is the quiet window."""
    import datetime as _dt
    try:
        st = json.load(open("jokes_state.json", encoding="utf-8"))
        days = st.get("days") or {}
        if not days:
            return None
        day = sorted(days)[-1]
        at = (days[day][-1].get("at") or "").strip()
        hh, mm = [int(x) for x in at.split(":")[:2]]
        when = _dt.datetime.strptime(day, "%Y-%m-%d").replace(hour=hh, minute=mm)
        return (_dt.datetime.utcnow() - when).total_seconds() / 60.0
    except Exception:
        return None


def build(n=1, work="/tmp/jokebackup"):
    """Render up to n backup clips. One TTS request per clip, and only a clip that passes the
    gate is kept. Never called during a slot: this runs when the allowance is free."""
    import joke_daily as jd
    gap = _minutes_since_last_slot()
    if gap is not None and gap < SLOT_CLEAR_MIN:
        print("REFILL HELD: a slot posted %.0f min ago, the writer would echo it "
              "(wait %d min)" % (gap, SLOT_CLEAR_MIN), flush=True)
        return []
    os.makedirs(BACKUP_DIR, exist_ok=True)
    made = []
    for i in range(n):
        # text first: up to six written candidates, every text gate on each, and only a candidate
        # that passed gets a TTS request. Never render-then-reject.
        joke, seed = jd.gen_candidates(6)
        if not joke:
            print("no candidate passed the text gates (%s), stopping" % seed, flush=True)
            break
        print("rendering seed", seed, flush=True)
        w = os.path.join(work, "c%d" % i)
        os.makedirs(os.path.join(w, "c0"), exist_ok=True)
        files, _ = jc.speak_jokes([joke], w)
        model = open(os.path.join(w, "tts_model.txt")).read().strip()
        clip = os.path.join(w, "joke.mp4")
        jc.render_clip(joke, files[0], clip, os.path.join(w, "c0"))
        ok, why, info = jc.joke_gate(clip, joke, os.path.join(w, "c0", "joke.ass"), model)
        print("GATE", ok, why, flush=True)
        try:
            import aired
            dup, _t, _s, _w = aired.check(joke)
            if dup:
                print("NOT STORED: aired before (%s)" % (_w or ""), flush=True)
                continue
        except Exception as e:
            print("NOT STORED: repeat check failed: %s" % str(e)[:80], flush=True)
            continue
        if not ok:
            continue
        key = hashlib.sha256(jc._norm(joke).encode()).hexdigest()[:12]
        dst = os.path.join(BACKUP_DIR, key + ".mp4")
        shutil.copy(clip, dst)
        json.dump({"joke": joke, "model": model, "at": time.strftime("%Y-%m-%d %H:%M"),
                   "match": info.get("match"), "max_gap": info.get("max_gap")},
                  open(os.path.join(BACKUP_DIR, key + ".json"), "w", encoding="utf-8"),
                  ensure_ascii=False, indent=1)
        jc.register_joke(joke, info)          # a reserved joke is not generated twice
        made.append(dst)
        print("STORED", dst, flush=True)
    return made


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "list"
    if cmd == "build":
        print(build(int(sys.argv[2]) if len(sys.argv) > 2 else 1))
    else:
        for e in _entries():
            print(e["clip"], "|", e["at"], "|", e["joke"][:70])
        print("count", count())
