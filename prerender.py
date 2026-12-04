"""Render backup scripts into finished, gate-checked videos, ready to publish at 21:00."""
import json, os, sys
import daily

def main():
    idx = [int(x) for x in sys.argv[1:]] or [1, 2]
    os.makedirs(daily.PRERENDER_DIR, exist_ok=True)
    st = daily.load_state()
    st.setdefault("voice_approved", True)
    st.setdefault("voice_stamp", "Charon|gemini-3.1-flash-tts-preview")
    ser = daily.load_series(st)
    n = ser["episode"] + 1
    done = []
    for i in idx:
        f = "backup_%02d.json" % i
        if not os.path.exists(f):
            print(f, "missing"); continue
        ep = json.load(open(f, encoding="utf-8"))
        wd = "/tmp/prerender_%02d" % i
        print("rendering", f, ep.get("title"), flush=True)
        path = daily.make(ep, n, wd, daily.KEY)
        allowed, note = daily.voice_gate(path, wd, ep, n, st)
        print(f, "gate:", allowed, note, flush=True)
        if not allowed:
            continue
        out = os.path.join(daily.PRERENDER_DIR, "ep%02d_backup%02d.mp4" % (n, i))
        os.replace(path, out)
        meta = {"n": n, "backup": f, "video": out, "ep": ep, "gate": note,
                "model": open(os.path.join(wd, "tts_model.txt")).read().strip()
                if os.path.exists(os.path.join(wd, "tts_model.txt")) else "",
                "built": daily.datetime.now(daily.CAIRO).strftime("%Y-%m-%d %H:%M")}
        json.dump(meta, open(os.path.join(daily.PRERENDER_DIR, "ep%02d_b%02d.json" % (n, i)), "w", encoding="utf-8"),
                  ensure_ascii=False, indent=1)
        # the publish path looks for one metadata file per episode number: keep the first good one
        canon = os.path.join(daily.PRERENDER_DIR, "ep%02d.json" % n)
        if not os.path.exists(canon):
            json.dump(meta, open(canon, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        done.append((f, out, meta["model"]))
    for d in done:
        print("READY:", d)

if __name__ == "__main__":
    main()
