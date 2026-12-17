"""New shot of the same person: 'full body', 'zoom out', 'waist up', 'close-up'.

The photo then only says who the person is and what the room looks like. Pose, size in the frame, camera distance and
object positions must be free: keeping any of them makes Ideogram squeeze a small body under the old close-up face.
"""
import re

_GARMENT = r"suit|bodysuit|catsuit|jumpsuit|wetsuit|onesie|zentai|armou?r|costume|outfit|tattoos?|paint"
_FULL_BODY = r"full[- ]?body(?!\s+(?:(?!wearing\b|with\b|in\b|and\b|she\b|he\b)[\w-]+\s+){0,5}(?:" + _GARMENT + r")\b)"
SHOTS = [
    ("full", r"\b(?:" + _FULL_BODY + r"|full[- ]?length|(?:from )?head to (?:toe|feet)|(?:whole|entire) body(?: (?:shown|visible|in (?:the )?(?:frame|shot|view)))?)(?: (?:shot|view|photo|picture|image|portrait))?\b"),
    ("waist", r"\b(?:(?:from the )?waist[- ]up|half[- ]body|medium shot)(?: (?:shot|view|photo|picture|portrait))?\b"),
    ("close", r"\b(?:close[- ]?up|head ?shot|zoom(?:ed)? in)(?: (?:shot|view|photo|portrait))?(?: (?:of|on) (?:her|his|their) face)?\b"),
    ("wide", r"\b(?:zoom(?:ed)? out|wide[- ]?(?:angle )?shot|wider (?:shot|view)|(?:from )?(?:further|farther) (?:away|back))\b"),
]
_LEFTOVERS = [r"(?:^|(?<=\.))\s*(?:reveal|show|see|display|give me|make it|i want to see)\s+(?:me\s+)?(?:her|his|their|him|them|the (?:woman|man|girl|guy|lady|person)(?:'s)?)?\s*(?=$|[.,]|(?:she|he|they|wearing|standing|with)\b)", r"\b(?:in|from|of) (?:the |this )?same (?:image|photo|picture)\b", r"\b(?:make (?:it|this)|show|give me|create|take) (?:a|an|the|her|him|them|in)?\s*$"]
_STOOD = re.compile(r"\b((?:she|he|they|the \w+)\s+(?:is|are)\s+)(?:now\s+)?(?:stood|standing)(?: up)?\b(?!\s+(?:with|on|in front|against|beside|next)\b)", re.I)
TEXT = {
    "full": ("a full-length photo taken from several steps further back: {p} whole body is in the frame from the top of {p} head down to both feet on the floor, with a little space above {p} head and below {p} feet. "
             "{P} head has its full natural adult size for {p} body, as in an ordinary snapshot: about one seventh of {p} height, with shoulders about two heads wide"),
    "waist": "a photo taken from a step further back, showing {o} from just above {p} head down to {p} waist, with {p} head in natural proportion to {p} body",
    "close": "a tight close-up portrait with the camera right in front of {p} face. {P} head alone fills the frame: the top of {p} hair touches the top edge, {p} chin is near the bottom edge, "
             "and only {p} neck and collar are visible below it. {P} chest, arms, hands and body are outside the photo, and the background is only a soft blur around {p} head",
    "wide": "a wider photo taken from much further back, {p} whole body in the frame, {p} head about one seventh of {p} height as in an ordinary snapshot, with a lot of the surroundings visible around {o}",
}
SHORT = {"full": "in a full-length photo", "waist": "in a photo from the waist up", "close": "in a close-up photo", "wide": "in a wide photo"}


def take(text):
    """(text without the framing words, shot or None, stands)."""
    for shot, rx in SHOTS:
        if re.search(rx, text, re.I):
            for _, other in SHOTS if shot == "full" else [(shot, rx)]:
                text = re.sub(other, " ", text, flags=re.I)  # "zoom out, full body" is one request
            break
    else:
        return text, None, False
    stands = bool(_STOOD.search(text))
    text = _STOOD.sub(lambda m: m.group(1), text)
    for rx in _LEFTOVERS:
        text = re.sub(rx, " ", text, flags=re.I)
    text = re.sub(r"^\s*(?:a |an |the )?\s*of (her|him|the (?:woman|man|girl|guy|lady|person))\b\s*,?\s*(?=\w+ing\b|in\b|on\b|at\b|with\b)",
                  lambda m: {"her": "She", "him": "He"}.get(m.group(1).lower(), m.group(1).capitalize()) + " is ", text, flags=re.I)
    text = re.sub(r"\s+", " ", text)
    text = re.sub(r"\s+([.,])", r"\1", text)
    return re.sub(r"(^|[.,])\s*(?=[.,])", "", text).strip(" ,."), shot, stands


_FEET = re.compile(r"\b(?:shoes?|boots?|trainers?|sneakers?|heels?|sandals?|slippers?|socks?|stockings?|barefoot|bare feet|feet|beach|sand|pool|sea|bath\w*|bed|sofa)\b", re.I)


def describe(shot, subj, stands, posed, text=""):
    o = {"her": "her", "his": "him"}.get(subj.pos, "them")
    d = f"Make a new photo of {subj.ref()}: " + TEXT[shot].format(p=subj.pos, P=subj.pos.capitalize(), o=o) + "."
    if posed:
        d = d.replace(f": about one seventh of {subj.pos} height, with shoulders about two heads wide", "").replace(" down to both feet on the floor", " to the tips of " + subj.pos + " feet")
    if not posed and shot != "close":
        d += f" {subj.pron.capitalize()} {'stands' if stands or shot in ('full', 'wide') else 'is'} upright in a natural, relaxed pose with {subj.pos} arms at {subj.pos} sides."
    if shot in ("full", "wide") and re.search(r"\blaces\b", text, re.I):
        d += f" {subj.pos.capitalize()} feet are in lace-up shoes."
    elif shot in ("full", "wide") and not _FEET.search(text):
        d += f" {subj.pos.capitalize()} feet are in simple shoes that suit the outfit."
    return d + " The old camera distance and pose of image 1 are not used."
