"""The fusha gate: no formal Arabic anywhere.

This is not a dialect score. A score averages a bad line away against good ones, so a
single فصحى sentence inside a good Egyptian script can still pass. This module works
line by line and rejects on markers, so one formal line fails the script even when every
other line is fine.

Two tiers:
  Diacritics (tanwin: أصلاً، أولاً، كثيراً) are stripped before anything is spoken and are
  not scored: a spelling habit, not vocabulary. The words themselves are scored.

  HARD  words and constructions that do not occur in Egyptian colloquial speech at all:
        هذا، هذه، الذي، التي، لم، لن، سوف، ليس، أريد، جدا، الآن، هل، نعم، تم/يتم،
        قد كان، من أجل، على الرغم، بالإضافة إلى، tanwin case endings (كثيراً، شكراً)،
        and the hamza forms أنّ/إنّ/لكن.
        One hard hit fails the line.
  SOFT  formal-leaning words that do occasionally get spoken: يمكن، بعض، تماماً، خلال،
        حتى، إلا، يجب، مباشرة. Two in one line fail it; three across a whole script fail it.

Where it runs: daily.check() on the written episode, daily.voice_gate() on the rendered
transcript, jokeclip.joke_gate() on the joke and its transcript, joke_daily.gen_joke()
before a joke is even rendered, and promo.main() on the promo lines and transcript.

Transcripts get one allowance: a word the recogniser spells formally but that is not in
the script we approved (إيه -> "ماذا") is ignored, because the fault is the recogniser's,
not the writer's. Anything formal that is NOT traceable to the script still fails.
"""

import re

DIAC = "\u0610-\u061A\u064B-\u065F\u0670\u06D6-\u06ED"
TATWEEL = "\u0640"
TANWIN = set("\u064B\u064C\u064D")          # ً ٌ ٍ  formal case endings
SHADDA = "\u0651"
WORD = re.compile("[\u0621-\u064A" + DIAC + TATWEEL + "]+")

def norm(w):
    w = re.sub("[" + DIAC + TATWEEL + "]", "", w or "")
    for a, b in (("أ", "ا"), ("إ", "ا"), ("آ", "ا"), ("ٱ", "ا"), ("ى", "ي"), ("ة", "ه")):
        w = w.replace(a, b)
    return w


def _set(blob):
    items = blob.split() if isinstance(blob, str) else blob
    return set(norm(w) for w in items if w)


# words that never appear in Egyptian speech (stored normalised: hamza and ى folded)
HARD = _set("""
هذا هذه هذان هاتان هؤلاء ذلك تلك أولئك ذاك
الذي التي الذين اللاتي اللواتي اللذان اللتان
ماذا لماذا كيف متى أين أيان هل نعم كلا بلى
ليس ليست لسنا لستن سوف الآن حاليا
أيضا كذلك جدا طبعا تقريبا فورا بالتأكيد ربما
عندما بينما حيث أثناء منذ بشان تجاه إزاء وفقا
أريد نريد يريد تريد أرجو ينبغي
بالإضافة علاوة بناء لذلك هكذا كلما لكي كي بحيث
نحن جميع بحاجة إمكانية ضرورة أهمية مسألة امس حين اذ ثمه الا اليس كافة معظم أيها أيتها لذا
أصبح صار ذهب
تم يتم
مطلقا إطلاقا تماما بالفعل
اللهم
""".split())

# same words as written before normalisation, where the hamza itself is the tell
HARD_RAW = {"أنّ", "إنّ", "كأنّ", "لكنّ"}
# written in Egyptian all the time as "that"/"but", so they only count as soft markers
NOTE_RAW = {"أن", "إن", "لكن", "لكنه", "لكنها", "لكنهم", "أنتم", "أنتن", "انتم", "انتن"}

SOFT = _set("""
يجب مباشرة إضافة هنالك يوجد
""".split())

# constructions, matched on normalised text (hamza folded)
HARD_PATTERNS = [
    (r"\bلم\s+([\u0621-\u064A]+)", "لم + فعل (نفي فصحى)"),
    (r"\bلن\s+([\u0621-\u064A]+)", "لن + فعل"),
    (r"\bسوف\b", "سوف"),
    (r"\b(?:تم|يتم)\s+([\u0621-\u064A]+)", "تم/يتم (مبني للمجهول)"),
    (r"\bقد\s+(?:كان|قال|اصبح|صار|تم|ذهب)", "قد + ماضٍ"),
    (r"\bكان\s+قد\b", "كان قد"),
    (r"\b(?:قام|يقوم)\s+ب", "قام بـ / يقوم بـ"),
    (r"\bفي\s+حين\b", "في حين"),
    (r"\bمن\s+اجل\b", "من أجل"),
    (r"\bعلي\s+الرغم\b", "على الرغم"),
    (r"\bبالنسبه\s+ل", "بالنسبة لـ"),
    (r"\bبناء\s+علي\b", "بناءً على"),
    (r"\bكما\s+ان\b", "كما أن"),
    (r"\bغير\s+ان\b", "غير أن"),
    (r"\bومع\s+ذلك\b", "ومع ذلك"),
    (r"\bعلي\s+سبيل\b", "على سبيل"),
    (r"\bلا\s+سيما\b", "لا سيما"),
    (r"\bمن\s+الممكن\b", "من الممكن"),
    (r"\bعلي\s+الاطلاق\b", "على الإطلاق"),
    (r"\bفي\s+الوقت\s+الحالي\b", "في الوقت الحالي"),
    (r"\bحتي\s+الان\b", "حتى الآن"),
    (r"\bمن\s+حيث\b", "من حيث"),
    (r"\bالي\s+حد\b", "إلى حد"),
    (r"\bفي\s+حاله\b", "في حالة"),
    (r"\bلا\s+يزال\b", "لا يزال"),
    (r"\bبعد\s+ان\s+كان\b", "بعد أن كان"),
]

SOFT_PATTERNS = [
    (r"\bبشكل\s+(?:عام|كبير|ملحوظ|واضح)", "بشكل + صفة"),
    (r"\bمن\s+خلال\b", "من خلال"),
    (r"\bعاده\s+ما\b", "عادةً ما"),
]

ALLOW = ["ان شاء الله", "إن شاء الله"]


def norm_text(t):
    return norm(t or "")


def words(text):
    return WORD.findall(text or "")


def _flat(t):
    t = norm_text(t or "")
    for a in ALLOW:
        t = t.replace(norm_text(a), " ")
    return re.sub(r"[^\u0621-\u064A\s]", " ", t)


def analyze(text):
    """Every fusha marker in this text, with the word or construction that triggered it."""
    hard, soft, notes = [], [], []
    flat = _flat(text)
    # tanwin and stray tashkeel: formal case endings are written, never spoken
    for w in words(text):
        raw = w.rstrip(TATWEEL)
        if raw and raw[-1] in TANWIN:
            notes.append(("tanwin", w, "تنوين (تشكيل، بيتشال قبل التسجيل)"))
    for w in words(text):
        n = norm(w)
        if not n:
            continue
        if w in HARD_RAW:
            hard.append(("word", w, "أداة فصحى"))
        elif w in NOTE_RAW:
            notes.append(("word", w, "أداة بتتكتب عامية كتير"))
        elif n in HARD:
            hard.append(("word", w, "كلمة فصحى"))
        elif n in SOFT:
            soft.append(("word", w, "كلمة فصحى خفيفة"))
    for rx, label in HARD_PATTERNS:
        m = re.search(rx, flat)
        if m:
            hard.append(("construction", m.group(0).strip(), label))
    for rx, label in SOFT_PATTERNS:
        m = re.search(rx, flat)
        if m:
            soft.append(("construction", m.group(0).strip(), label))
    # tashkeel that is not tanwin: written-out vowelling is a fusha habit
    if not hard and re.search("[" + DIAC + "]", text or "") and SHADDA not in (text or ""):
        notes.append(("tashkeel", "", "تشكيل كامل"))
    return {"hard": hard, "soft": soft, "notes": notes, "words": len(words(text))}


def lines_of(text):
    """Spoken lines: split on newlines and sentence punctuation, keep them readable."""
    parts = re.split(r"[\n\.\!\?؟،؛:]+", text or "")
    return [p.strip() for p in parts if len(words(p)) >= 2]


def check_line(line, max_soft=2):
    a = analyze(line)
    if a["hard"]:
        return False, a
    if len(a["soft"]) >= max_soft:
        return False, a
    return True, a


def check(text, max_soft_line=2, max_soft_script=3, label="النص"):
    """(ok, reason). Line by line first: one formal line fails the whole text."""
    bad = []
    soft_total = 0
    for ln in lines_of(text):
        ok, a = check_line(ln, max_soft_line)
        soft_total += len(a["soft"])
        if not ok:
            marks = "، ".join("%s (%s)" % (w or "-", why) for _, w, why in (a["hard"] or a["soft"]))
            bad.append("%s: %s" % (ln[:70], marks))
    if bad:
        return False, "%s فيه فصحى — %s" % (label, " | ".join(bad[:3]))
    if soft_total >= max_soft_script:
        a = analyze(text)
        marks = "، ".join(w or why for _, w, why in a["soft"][:5])
        return False, "%s فيه %d كلمات فصحى خفيفة (%s)" % (label, soft_total, marks)
    return True, ""


def check_transcript(transcript, script=""):
    """The rendered audio, checked against the script we approved. A formal word the
    recogniser substituted for a colloquial one we wrote is the recogniser's doing and is
    ignored; formal language that is nowhere in the script fails."""
    known = set(norm(w) for w in words(script))
    a = analyze(transcript)
    constr = [h for h in a["hard"] if h[0] == "construction" and norm(h[1].split()[0]) not in known]
    words_h = [h for h in a["hard"] if h[0] == "word" and norm(h[1]) not in known]
    soft = [s for s in a["soft"] if norm(s[1]) not in known]
    def show(hits):
        return "، ".join("%s (%s)" % (w or "-", why) for _, w, why in hits[:5])
    if constr:
        return False, "الصوت المسموع فيه تركيب فصحى: " + show(constr)
    if len(words_h) >= 3:
        return False, "الصوت المسموع فيه %d كلمات فصحى: %s" % (len(words_h), show(words_h))
    if len(soft) >= 3:
        return False, "الصوت المسموع فيه %d كلمات فصحى خفيفة: %s" % (len(soft), show(soft))
    return True, ""


if __name__ == "__main__":
    import sys
    src = open(sys.argv[1], encoding="utf-8").read() if len(sys.argv) > 1 else sys.stdin.read()
    ok, why = check(src)
    print("OK" if ok else "REJECT", why)
    for ln in lines_of(src):
        o, a = check_line(ln)
        print(("  ok  " if o else "  BAD ") + ln[:60],
              "|", "، ".join("%s:%s" % (w, why2) for _, w, why2 in a["hard"] + a["soft"]))
