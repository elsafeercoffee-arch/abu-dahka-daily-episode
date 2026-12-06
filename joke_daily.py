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


# Each attempt gets its own shape and situation so the writer cannot land on the same setup
# twice in a row. Text is cheap; a TTS request is not, so nothing is rendered until a candidate
# has passed every text gate.
SEEDS = [
    ("بياع وشاري", "محل موبايلات"),
    ("دكتور ومريض", "عيادة"),
    ("مرات وجوزها", "الفطار"),
    ("مدرس وطالب", "الفصل"),
    ("جار وجار", "مكنسة الصبح"),
    ("واحد وصاحبه", "الميكروباص"),
    ("أب وابنه", "المصروف"),
    ("واحد والكاشير", "السوبر ماركت"),
    ("واحد ومراته", "فاتورة الكهربا"),
    ("واحد في القهوة", "النت"),
    ("واحد والبواب", "العمارة"),
    ("بنت وأمها", "الموبايل"),
]

REFILL_MODELS = ["gemini-3.1-pro-preview", "gemini-3.5-flash", "gemini-3.5-flash-lite"]


def _recent_jokes(n=4):
    """The newest jokes that aired, newest first, to be named as forbidden.

    Removing them from the list was not enough: the writer reproduced the 10:03 joke anyway. So
    it is told plainly which jokes it must not come near."""
    import aired as _a
    out = []
    try:
        st = _a._read(_a.STATE, {})
        days = st.get("days") or {}
        for day in sorted(days)[-1:]:
            out += [e.get("joke") for e in days[day] if e.get("joke")]
        out += [r.get("joke") for r in _a._read(_a.AIRED, {}).get("jokes", []) if r.get("joke")]
    except Exception:
        pass
    seen, uniq = set(), []
    for j in reversed(out):
        if j not in seen:
            seen.add(j)
            uniq.append(j)
    return uniq[:n]


def _seed_line(shape, place):
    return ("\n\nالمطلوب نكتة شكلها: %s في موقف %s. متفكرش في نفس الشكل ولا نفس الموقف اللي في "
            "الأمثلة، وابعد عن أي حاجة قريبة منهم." % (shape, place))


def _forbidden_block(jokes):
    if not jokes:
        return ""
    return ("\n\nممنوع تماماً تكتب أي نكتة قريبة من دول، ولا نفس البداية ولا نفس الفكرة ولا نفس "
            "القفلة (دي نكت اتقالت على القناة قريب جداً):\n" + "\n".join("- " + j[:110] for j in jokes))


WORDS_PER_SEC = 1.15      # measured from the stored clips: 1.5-1.7 words/s of speech, 1.08 worst
LEAD_SEC = 1.2            # the opening beat before the first word


def estimate_seconds(joke):
    """How long the clip will probably run, from the word count alone. Pessimistic on purpose:
    a candidate that cannot fit the 10-25 s window must not cost a TTS request."""
    return len(joke.split()) / WORDS_PER_SEC + LEAD_SEC


def gen_candidates(n=6, models=None):
    """Up to n written candidates, each with a different seed, all text gates run on each one
    before anything is spoken. Returns (joke, seed_label) for the first that passes."""
    forbidden = _forbidden_block(_recent_jokes(4))
    models = models or REFILL_MODELS
    for i in range(n):
        shape, place = SEEDS[i % len(SEEDS)]
        seed_label = "%s/%s" % (shape, place)
        prompt = PROMPT + _seed_line(shape, place) + forbidden
        try:
            raw = d.gemini(prompt, models=models)
            joke = (json.loads(raw) or {}).get("joke", "").strip()
        except Exception as e:
            print("attempt %d seed=%s writer failed: %s" % (i + 1, seed_label, str(e)[:100]), flush=True)
            continue
        if not joke:
            print("attempt %d seed=%s FAIL empty" % (i + 1, seed_label), flush=True)
            continue
        words = len(joke.split())
        if not (14 <= words <= 32):
            print("attempt %d seed=%s FAIL length %d words" % (i + 1, seed_label, words), flush=True)
            continue
        est = estimate_seconds(joke)
        if est > 25.0:
            # a TTS request is the expensive part: a script that cannot fit 10-25 s is refused
            # before it is spoken, not after
            print("attempt %d seed=%s FAIL estimated %.1fs for %d words (10-25 s window)"
                  % (i + 1, seed_label, est, words), flush=True)
            continue
        fok, fwhy = fusha.check(joke, label="النكتة")
        if not fok:
            print("attempt %d seed=%s FAIL fusha: %s" % (i + 1, seed_label, fwhy), flush=True)
            continue
        try:
            import aired as _a
            dup, _t, _sc, _w = _a.check(joke)
        except Exception as e:
            dup, _w = True, "repeat check failed: %s" % str(e)[:60]
        if dup:
            print("attempt %d seed=%s FAIL duplicate (%s)" % (i + 1, seed_label, _w or ""), flush=True)
            continue
        cok, cwhy = joke_is_clear(joke)
        if not cok:
            print("attempt %d seed=%s FAIL quality: %s" % (i + 1, seed_label, cwhy), flush=True)
            continue
        print("attempt %d seed=%s PASS: %s" % (i + 1, seed_label, joke), flush=True)
        return joke, seed_label
    return None, "no candidate passed the text gates"


def gen_joke():
    """The slot's writer. Same candidate pipeline and the same gates as the refill, on the
    everyday model chain rather than the stronger refill one."""
    joke, _seed = gen_candidates(6, models=d.MODELS)
    return joke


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
