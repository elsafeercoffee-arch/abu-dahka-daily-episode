"""Three joke clips a day (09:30, 14:00, 19:30 Cairo): one joke, spoken in the approved
voice, burned captions, loud audio, and the same gate an episode passes. A joke that fails
the gate is never posted: the slot is skipped and the owner is told why."""
import json, os, subprocess, sys, time

import daily as d
import notify_fail as nf
import fusha
import jokeclip as jc

STATE = "jokes_state.json"
REGISTRY = jc.JOKE_REGISTRY
POOL = "jokes_pool.txt"
SLOTS = [(10, 0), (12, 30), (15, 30), (18, 30), (20, 30)]   # 10:00 draws on the fresh allowance
WINDOW = 60          # minutes after a slot that still counts as that slot (GitHub can start late)
LEAD = 10            # minutes before a slot that still counts (a run may fire a little early)
BLOCK_FROM = 20 * 60 + 45   # never post a joke 20:45-21:30 (the episode slot)
LINE = "© Copyright Sovereign_Master architect 01102144466"

PROMPT = """اكتب نكتة مصرية بلدي واحدة قصيرة. دي أمثلة المالك اللي هو عايز نفس مستواها بالظبط:

- النموذج الأساسي (ده اللي المالك اختاره أحسن واحدة، خليك على شكله): واحد قال لمراته: أنا عملت رجيم. قالت له: من إيه؟ قال لها: من الكلام.
  شكلها: جملة عادية من واحد، وبعدها سؤال طبيعي، وبعدها رد غريب أو معكوس. لازم النكتة تكون بنفس الشكل ده.
- واحد بخيل دخل محل عصير قال للبياع: عندك عصير من غير فاكهة؟
- مدرس سأل طالب: ليه القمر بيدور حول الأرض؟ قاله علشان معندوش شقة.
- واحد راح يشتري موبايل ضد الكسر، وقع منه اتكسر، قالهم أنا كنت أقصد ضد الكسر النفسي.
- واحد راح الجيم شهر كامل، طلع الميزان بايظ.
- واحد كسول وقع منه الريموت غير القناة برجله.
- واحد سمع عن الذكاء الاصطناعي قال: هو الذكاء الطبيعي راح فين؟
- نمط ساخر من الأخبار: «بكرة يحطوا ضريبة على الطعمية السخنة» والرد «كده مش فاضل غير الهوا اللي بنتنفسه».
- تعليق شعبي على خبر: «مبقاش عندنا حل غير نطلق المشبك مان».

القواعد اللي لازم تحققها:
1. مقدمة جملة واحدة، وبعدها القفلة. إجمالي أقل من 25 كلمة.
2. كلام يومي بسيط جدًا. ممنوع مفردات فخمة أو جمل طويلة.
3. اللفة لازم تكون عكس أو رد غريب منطقيًا، مش تلاعب لفظي محتاج شرح.
4. ممكن تكون من خبر أو حاجة الناس بتتكلم عنها، بشرط إنها تتفهم من غير أي خلفية.
5. القفلة هي آخر سطر، وهي أضحك حاجة في النكتة.
بالعامية المصرية (لهجة القاهرة)، من غير إيحاءات ولا سياسة ولا دين ولا شتيمة ولا كلام عن أشخاص حقيقيين.
اكتب النكتة بس، من غير مقدمة ولا شرح.
رجّع JSON بالشكل: {"joke": "النكتة"}"""

CLEAR_PROMPT = """اقرا النكتة دي زي واحد عنده 15 سنة بيسمعها أول مرة، من غير صوت. قيّم بصراحة:
- هل بتتفهم من أول قراية؟ فيها كلمة مكسورة أو مش مصرية أو معناها مش واضح؟
- هل فيها إشارة لحاجة لازم تعرفها قبل كده؟
- هل بسيطة وخفيفة، ولا فيها لفة أو تلاعب لفظي محتاج تفكير؟
- هل القفلة في آخر جملة وبتضحك بقوة من أول مرة؟
النكتة: %s
رجّع JSON بس: {"clear": true أو false, "simple": رقم من 1 لـ 10, "funny": رقم من 1 لـ 10, "why": "سبب قصير بالعربي"}"""


def joke_is_clear(joke):
    """The owner's bar (Dec 5): a 15-year-old understands it first time, and it is funny on the
    first hearing. The reader scores it; the thresholds are the writing bar, not the technical
    gate. Fails closed: no answer from the reader means not cleared."""
    setup, punch = jc.split_joke(joke)
    if not setup or len(punch.split()) < 3:
        return False, "مفيش مقدمة وقفلة واضحين"
    if len(punch.split()) > 10:
        return False, "القفلة طويلة (%d كلمة)" % len(punch.split())
    for _ in range(2):
        try:
            v = json.loads(d.gemini(CLEAR_PROMPT % joke))
            if isinstance(v, dict) and "clear" in v:
                if not v["clear"]:
                    return False, str(v.get("why", ""))[:120]
                try:
                    simple = int(v.get("simple") or 0)
                    funny = int(v.get("funny") or 0)
                except Exception:
                    simple, funny = 0, 0
                if simple and simple < 6:
                    return False, "مش بسيطة كفاية (%d/10): %s" % (simple, str(v.get("why", ""))[:80])
                if funny and funny < 6:
                    return False, "مش مضحكة كفاية (%d/10): %s" % (funny, str(v.get("why", ""))[:80])
                return True, "simple=%s funny=%s" % (simple, funny)
        except Exception as e:
            print("clarity reader failed:", str(e)[:100], flush=True)
    return False, "قارئ الوضوح ما ردّش"


def cairo_now():
    return time.gmtime(time.time() + 2 * 3600)


def slot_key():
    t = cairo_now()
    mins = t.tm_hour * 60 + t.tm_min
    for h, m in SLOTS:
        start = h * 60 + m
        if start - LEAD <= mins <= start + WINDOW:
            return "%04d-%02d-%02d-%02d%02d" % (t.tm_year, t.tm_mon, t.tm_mday, h, m)
    return ""


def nearest_slot(mins):
    """(label, minutes away) of the closest slot, for a loud skip message."""
    best = min(SLOTS, key=lambda hm: abs((hm[0] * 60 + hm[1]) - mins))
    return "%02d:%02d" % best, (best[0] * 60 + best[1]) - mins


def load_json(p, default):
    try:
        return json.load(open(p, encoding="utf-8"))
    except Exception:
        return default


def _older_jokes(n=6):
    """The last few jokes that aired, minus the newest two.

    The writer echoes whatever it is shown, and the refill runs minutes after a slot, so the
    joke that just went out must never be in the list it is told to avoid: it copies the opening
    instead of moving away from it. Only jokes older than the newest two are offered."""
    import aired as _a
    rows = [t for t, _w in _a.history() if t]
    newest = []
    try:
        st = _a._read(_a.STATE, {})
        days = st.get("days") or {}
        for day in sorted(days)[-1:]:
            newest += [e.get("joke") for e in days[day] if e.get("joke")]
        newest += [r.get("joke") for r in _a._read(_a.AIRED, {}).get("jokes", []) if r.get("joke")]
    except Exception:
        pass
    recent = [j for j in newest][-2:]
    older = [t for t in rows if t not in recent]
    return older[-n:]


def gen_joke():
    # the writer kept opening with a doctor; tell it what has already aired so it moves on
    banned = ""
    try:
        seen = _older_jokes(6)
        if seen:
            banned = ("\n\nممنوع تكرار الموقف أو البداية دي، دي نكت اتقالت خلاص على القناة: "
                      + " | ".join(x[:60] for x in seen))
    except Exception:
        banned = ""
    for _ in range(3):
        try:
            raw = d.gemini(PROMPT + banned)
            j = (json.loads(raw) or {}).get("joke", "").strip()
        except Exception as e:
            print("writer failed:", str(e)[:120], flush=True)
            continue
        if not j or not (14 <= len(j.split()) <= 32):     # lighter and shorter: the owner's bar
            continue
        fok, fwhy = fusha.check(j, label="النكتة")
        if not fok:
            print("writer returned fusha, retry:", fwhy, flush=True)
            continue
        cok, cwhy = joke_is_clear(j)
        if not cok:
            print("writer joke not clear, retry:", cwhy, flush=True)
            continue
        return j
    return ""


def from_pool():
    used = {x.get("sha") for x in load_json(REGISTRY, {"jokes": []}).get("jokes", [])}
    import hashlib
    for j in [x.strip() for x in open(POOL, encoding="utf-8").read().split("\n\n") if x.strip()]:
        if hashlib.sha256(jc._norm(j).encode()).hexdigest() not in used:
            cok, cwhy = joke_is_clear(j)
            if cok:
                return j
            print("pool joke not clear, skipped:", cwhy, flush=True)
    return ""


def _punch_of(joke):
    import re as _re
    parts = [x.strip() for x in _re.split(r"(?<=[.!؟?])\s+", joke) if x.strip()]
    return (parts[-1] if parts else joke)[:120]


def post_backup(st, day, slot, dry=False):
    """The owner's rule: a slot never ends empty. A clip that already passed the gate is posted
    as it is, at the slot's own minute, with no TTS request and no render. (posted?)"""
    import joke_backup as jb
    # never consume the clip before the post lands: take() deletes the file, and deleting it
    # before sending is how the 15:30 fallback crashed on 2026-12-05
    b = jb.take(consume=False)
    if not b:
        return False
    cap = "«%s» — نكتة جديدة كل يوم على @ai_architct\n%s" % (_punch_of(b["joke"]), LINE)
    if dry:
        print("DRY: would post the backup clip", b["clip"], "|", cap[:80], flush=True)
        return True
    sent = d.tg_video(b["clip"], cap)
    mid = (sent or {}).get("message_id")
    if mid:     # posted: only now is the clip spent
        for _p in (b["clip"], b.get("meta")):
            try:
                if _p:
                    os.remove(_p)
            except Exception:
                pass
    st["last_slot"] = slot or day
    entry = {"at": time.strftime("%H:%M"), "joke": b["joke"], "model": b["model"],
             "backup": True, "match": b.get("match"), "max_gap": b.get("max_gap")}
    if mid:
        entry["message_id"] = mid
        entry["link"] = "https://t.me/ai_architct/%s" % mid
    st.setdefault("days", {}).setdefault(day, []).append(entry)
    json.dump(st, open(STATE, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    try:
        import aired
        aired.mark_aired(b["joke"], "pool clip %s %s" % (slot or day, time.strftime("%H:%M")), mid)
    except Exception as e:
        print("aired mark failed:", str(e)[:80], flush=True)
    print("POSTED BACKUP", slot or day, entry.get("link", ""), flush=True)
    return True


def main():
    dry = str(os.environ.get("DRY", "")).strip().lower() in ("1", "yes", "true")
    force = str(os.environ.get("FORCE", "")).strip().lower() in ("1", "yes", "true")
    slot = slot_key()
    if not force and not slot:
        t0 = cairo_now()
        mins_now = t0.tm_hour * 60 + t0.tm_min
        label, delta = nearest_slot(mins_now)
        why = ("SKIPPED FOR TIMING: this run started at %02d:%02d Cairo, which is outside every "
               "joke slot window (%s is the nearest, %+d min away; each slot accepts %d min before "
               "and %d min after). Nothing was posted." % (t0.tm_hour, t0.tm_min, label, delta, LEAD, WINDOW))
        print(why, flush=True)
        if os.environ.get("GITHUB_EVENT_NAME", "") == "schedule" and not dry:
            try:
                d.dm("نكتة الساعة ما نزلتش لأن التشغيل جه بره وقته. مفيش أي حاجة اتصرفت.\n"
                     "الجاية %s." % nf.next_slot(nf.cairo_now()))
            except Exception:
                pass
        return
    st = load_json(STATE, {})
    day = time.strftime("%Y-%m-%d", cairo_now())
    if not force and st.get("last_slot") == slot:
        print("SKIPPED: slot %s already posted today, nothing to do" % slot, flush=True)
        return
    t = cairo_now()
    mins_now = t.tm_hour * 60 + t.tm_min
    if not force and BLOCK_FROM <= mins_now <= 21 * 60 + 30:
        print("inside the episode window, skip", flush=True)
        return

    # the owner's rule: every video post carries the share button. If it cannot be built, the
    # slot holds instead of posting a clip with no button under it.
    sok, snote = d.share_ready()
    if not sok:
        print("share button not ready, slot held:", snote, flush=True)
        if not dry:
            try:
                d.dm("نكتة %s ما نزلتش: زرار المشاركة مش جاهز (%s)."
                     % (nf.hhmm(t.tm_hour, t.tm_min), str(snote)[:80]))
            except Exception as e:
                print("dm failed:", str(e)[:100], flush=True)
        return

    joke = gen_joke() or from_pool()
    if not joke:
        print("no joke available", flush=True)
        if post_backup(st, day, slot, dry):
            return
        if not dry:      # a missing clip is never silent: one short line, and when the next is
            try:
                d.dm("نكتة %s ما نزلتش. مفيش نكتة عدّت الفحص.\nالجاية %s."
                     % (nf.hhmm(t.tm_hour, t.tm_min), nf.next_slot(nf.cairo_now())))
            except Exception as e:
                print("dm failed:", str(e)[:100], flush=True)
        return
    work = "/tmp/jokeday"
    out = os.path.join(work, "out")
    os.makedirs(os.path.join(work, "c0"), exist_ok=True)
    os.makedirs(out, exist_ok=True)
    print("JOKE", joke, flush=True)

    clip = os.path.join(out, "joke.mp4")
    for attempt in (1, 2):
        files, _ = jc.speak_jokes([joke], work)
        model = open(os.path.join(work, "tts_model.txt")).read().strip()
        jc.render_clip(joke, files[0], clip, os.path.join(work, "c0"))
        ok, why, info = jc.joke_gate(clip, joke, os.path.join(work, "c0", "joke.ass"), model,
                                     registry_path=REGISTRY)
        print("GATE", attempt, ok, why, info.get("match"), info.get("max_gap"),
              info.get("model"), flush=True)
        if ok or "الموديل" not in why or attempt == 2 or dry:
            break
        # the allowance may still be settling right at the reset: wait and try once more
        time.sleep(90)
    if not ok:
        with open("joke_holds.log", "a", encoding="utf-8") as f:
            f.write("%s\t%s\t%s\n" % (time.strftime("%Y-%m-%d %H:%M"), why, joke[:80]))
        if post_backup(st, day, slot, dry):     # the slot still goes out, from the verified pool
            return
        if not dry:
            try:
                d.dm("نكتة %s ما نزلتش. ما عدّتش الفحص: %s\nالجاية %s."
                     % (nf.hhmm(t.tm_hour, t.tm_min), str(why)[:90], nf.next_slot(nf.cairo_now())))
            except Exception as e:
                print("dm failed:", str(e)[:100], flush=True)
        return

    import re as _re
    _parts = [x.strip() for x in _re.split(r"(?<=[.!؟?])\s+", joke) if x.strip()]
    _punch = (_parts[-1] if _parts else joke)[:120]
    cap = "«%s» — نكتة جديدة كل يوم على @ai_architct\n%s" % (_punch, LINE)
    if dry:
        print("DRY: would post", clip, "|", cap[:80], flush=True)
        return
    sent = d.tg_video(clip, cap)
    mid = (sent or {}).get("message_id")
    jc.register_joke(joke, info, registry_path=REGISTRY)
    st["last_slot"] = slot or day
    entry = {"at": time.strftime("%H:%M"), "joke": joke,
             "model": model, "match": info.get("match"),
             "max_gap": info.get("max_gap")}
    if mid:
        entry["message_id"] = mid
        entry["link"] = "https://t.me/ai_architct/%s" % mid
    st.setdefault("days", {}).setdefault(day, []).append(entry)
    json.dump(st, open(STATE, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("POSTED", slot or day, entry.get("link", ""), flush=True)


if __name__ == "__main__":
    main()
