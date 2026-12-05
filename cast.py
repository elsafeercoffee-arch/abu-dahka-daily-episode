"""Who speaks, and in which voice. One approved model family, one voice per character.
The narrator keeps Charon. Nothing here changes an episode until the owner approves the cast."""
import re

NARRATOR_VOICE = "Charon"          # already approved by the owner

CAST = {
    "hag_sayed":  {"ar": "الحاج سيد",  "voice": "Charon"},
    "om_kareem":  {"ar": "أم كريم",    "voice": "Kore"},
    "kareem":     {"ar": "كريم",       "voice": "Puck"},
    "nonna":      {"ar": "نونة",       "voice": "Aoede"},
    "hanafy":     {"ar": "حنفي",       "voice": "Orus"},
    "abla_sawsan": {"ar": "أبلة سوسن", "voice": "Leda"},
}

ALIASES = {
    "hag_sayed": ["الحاج سيد", "الحاج", "عم سيد", "أبو كريم"],
    "om_kareem": ["أم كريم", "ام كريم", "تحية", "ماما"],
    "kareem": ["كريم"],
    "nonna": ["نونة", "نونه"],
    "hanafy": ["حنفي"],
    "abla_sawsan": ["أبلة سوسن", "ابلة سوسن", "سوسن"],
}


def speaker_of(line):
    """The character key a script line belongs to, or None for narration."""
    t = (line or "").strip()
    head = re.split(r"[:：]", t, 1)[0]
    for key, names in ALIASES.items():
        if any(n in head for n in names):
            return key
    return None


def voice_for(key):
    if not key:
        return NARRATOR_VOICE
    return (CAST.get(key) or {}).get("voice", NARRATOR_VOICE)


def name_for(key):
    return (CAST.get(key) or {}).get("ar", "")
