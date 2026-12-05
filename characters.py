"""The character bible: fixed written descriptions of the cast, fed into every image prompt
so the family looks the same in every episode and every joke clip. Edit characters.json only."""
import json, os, re

HERE = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(HERE, "characters.json"), encoding="utf-8") as f:
    BIBLE = json.load(f)

STYLE = BIBLE["style"]
SETTING = BIBLE["setting"]
CAST = BIBLE["characters"]
ORDER = ["hag_sayed", "om_kareem", "kareem", "nonna", "hanafy", "abla_sawsan"]

# words that mean a character is on screen
ALIASES = {
    "hag_sayed": ["الحاج سيد", "الحاج", "سيد", "أبو كريم", "ابوه", "والده", "أبوها"],
    "om_kareem": ["أم كريم", "ام كريم", "تحية", "أمه", "امه", "ماما", "أمي", "امي"],
    "kareem": ["كريم"],
    "nonna": ["نونة", "نونه", "البنت", "أخته", "اخته"],
    "hanafy": ["حنفي", "الموبايل", "التطبيق", "المساعد"],
    "abla_sawsan": ["أبلة سوسن", "ابلة سوسن", "سوسن", "الجارة", "الجار"],
}


def detect(text):
    """Which characters a line of script mentions, in bible order."""
    t = text or ""
    found = [k for k in ORDER if any(a in t for a in ALIASES[k])]
    return found


def block(keys=None, short=False):
    keys = [k for k in (keys or ORDER) if k in CAST]
    if not keys:
        keys = ORDER
    field = "short" if short else "prompt"
    return "The cast, always drawn exactly like this: " + "; ".join(CAST[k][field] for k in keys) + "."


BUDGET = 1150   # the image route slices the prompt, so the cast must never be cut off


NO_TEXT = ("No lettering anywhere in the picture: no speech bubbles, no words, no letters, no numbers, "
           "no captions, no signs, no shop signs, no labels, no writing on walls, phones, screens, "
           "paper or clothes. The only text in the frame is the caption and the watermark we add "
           "ourselves. Empty speech bubbles are also forbidden: if a character speaks, show the face, "
           "not a bubble.")


def prompt(scene, text=""):
    """Full image prompt: fixed style, fixed setting, fixed cast, then as much scene as fits."""
    keys = detect(text or scene)
    scene = (scene or "").strip()
    head = "" if STYLE.split(",")[0].lower() in scene.lower() else STYLE + ". "
    base = "%s%s. %s" % (head, SETTING, block(keys))
    if len(base) > BUDGET - 60:
        base = "%s%s. %s" % (head, SETTING, block(keys, short=True))
    while len(base) > BUDGET - 60 and len(keys) > 1:
        keys = keys[:-1]
        base = "%s%s. %s" % (head, SETTING, block(keys, short=True))
    room = max(0, BUDGET - len(base) - 2 - len(NO_TEXT))
    return (base + " " + scene[:room] + " " + NO_TEXT).strip()
