"""Everyday typing -> one idea per clause, before anything is interpreted.

'She is stood up wearing a green coat and is holding a umbrella she has her hair tied back'
 -> 'She is standing up. She is wearing a green coat. She is holding a umbrella. She has her hair tied back'
Every later layer reads one idea at a time, so this is where run-on sentences are taken apart.
"""
import re

from . import lexicon as L

WORDS = [
    (r"\bimage\s*1 is (?:the )?base(?: image)?\b[.,]?|\b(?:the )?base image is image\s*1\b[.,]?", " "),
    (r"\b(?:realistically|visibly|literally|basically|just simply)\s+", ""),
    (r"\b(?:must|should|needs to|has to|have to|will)\s+(?:only\s+)?(?:be\s+)?wear(?:ing)?\b", "is wearing"),
    (r"\b(?:must|should|needs to|has to|have to)\s+have\b", "has"),
    (r"\b(?:must|should|needs to|has to|have to)\s+be\b", "is"),
    (r"\b(?:is|are)\s+(?:also\s+|now\s+)?stood\b", "is standing"), (r"\bstood(?= (?:up|with|on|in|at|next|beside|by|there|side|full)\b)", "standing"),
    (r"\b(?:is|are)\s+(?:also\s+|now\s+)?sat\b", "is sitting"), (r"\b(?:is|are)\s+(?:now\s+)?knelt\b", "is kneeling"), (r"\b(?:is|are)\s+(?:now\s+)?laid\b", "is lying"),
    (r"\bstanding up\b", "standing"), (r"\bsitting down\b", "sitting"), (r"\bkneeling down\b", "kneeling"), (r"\blying down\b", "lying"),
    (r"\b(change|replace|remove|swap)\s+only\b", r"\1"),
    (r"\bfacing\s+(?:towards?\s+|to\s+)?(?:the\s+)?(left|right)(?:[- ]hand)?(?:\s+side)?(?:\s+of\s+(?:the\s+)?(?:camera|viewer|frame|image|photo|picture))?\b", r"facing \1"),
    (r"\bside[- ]profile(?:\s+view)?\b", "side profile"),
    (r"\bthats\b", "that is"), (r"\b(she|he)s\b(?= \w+ing\b)", r"\1 is"), (r"\bsuper\s+|\breally\s+", ""),
    (r"\bso (?:that )?(?:i|we|you) can see\b[^.,]*?\b(her|his|their)\b[^.,]*?\b(?:body|legs|shoes|feet|outfit)\b[^.,]*", r". Show \1 full body"),
    (r"\bso (?:that )?(?:i|we|you) can see\b[^.,]*", " "),
    (r"\bturn\s+(the (?:woman|man|girl|guy|lady|person)|her|him)\s+(?:to (?:be )?)?back[- ]facing(?:\s+(?:the )?camera)?\b",
     lambda m: {"her": "she", "him": "he"}.get(m.group(1).lower(), m.group(1)) + " is facing away from the camera"),
    (r"\b(?:is|are)\s+(?:standing\s+)?back[- ]facing(?:\s+(?:the )?camera)?\b", "is facing away from the camera"),
    (r"\bshoe ?laces\b", "shoelaces"), (r"\bwellies\b", "wellington boots"), (r"\b(?:crossing|with crossed) (?:her|his|their) legs\b", "with legs crossed"),
]
_PERSON = r"(?:woman|man|girl|guy|lady|person|boy|model)"
SUBJ = re.compile(r"^(?P<s>(?:she|he|they|(?:the|this|that)\s+(?:[\w-]+\s+){0,2}?" + _PERSON + r"(?:\s+(?:on|to|at) the (?:far )?(?:left|right)|\s+in the (?:middle|centre|center)|\s+with (?:the )?[\w-]+ hair)?))\s+(?P<be>is|are|has|have|wears|holds)\s+(?P<p>.+)$", re.I)
# actions that start a new idea wherever they stand in the sentence
ACTS = ("wearing holding carrying looking smiling laughing sitting standing kneeling walking running pointing reading stroking petting hugging waving leaning "
        "crouching squatting lying tying celebrating dancing jumping playing talking crying staring typing cooking cutting writing singing sleeping cheering "
        "clapping saluting shouting stretching climbing riding driving pushing pulling throwing catching kicking picking opening closing touching feeding "
        "brushing taking giving drinking sipping eating licking biting tasting posing facing bending blowing cleaning washing painting gardening fishing").split()
_ACT = r"(?:" + "|".join(ACTS) + r")"
CUT = re.compile(r"\s*(?:,\s*(?:and\s+)?|\s(?:and|while|whilst|but|then)\s+(?:(?:also|then)\s+)?|\s)(?:(?:she|he|they)\s+)?(?:(?:is|are)\s+)?(?:(?:also|now|happily|seductively)\s+)*(?=" + _ACT + r"\b)", re.I)
_EAT = re.compile(r"^(?:licking|biting|tasting|eating|nibbling)\b", re.I)
_DRINK = re.compile(r"^(?:drinking|sipping)\b", re.I)
_IMPER = r"(?:put|make|remove|change|give|add|turn|replace|take|swap|place|move|keep)"
_CLOTH = r"(?:" + "|".join(sorted(map(re.escape, L.CLOTHING), key=len, reverse=True)) + r")"
_PLACE = "|".join(sorted((re.escape(p) for p in L.PLACES), key=len, reverse=True))
_HEAD = "|".join(L.HEADWEAR)


def words(text):
    for rx, rep in WORDS:
        text = re.sub(rx, rep, text, flags=re.I)
    text = re.sub(r"\b(the \w+|they) is (?=\w+ing\b)", lambda m: m.group(0) if m.group(1).lower() != "they" else "they are ", text, flags=re.I)
    return re.sub(r"\s+", " ", text).strip()


def _wear(subject, item):
    """Hats and glasses go on the head; everything else is one outfit."""
    item = re.sub(r"^wearing\s+", "", item, flags=re.I)
    bits = [b for b in re.split(r"\s*,\s*(?:and\s+)?|\s+and\s+(?=(?:a|an|her|his|some|[\w-]+)\b)", item) if b.strip()]
    heads = [b for b in bits if re.search(r"\b(?:" + _HEAD + r")s?\b", b, re.I) and not re.search(r"\b(?:suit|costume|outfit|print|graphic)\b", b, re.I)]
    if not heads or len(heads) == len(bits):
        return [f"{subject} is wearing {item}"]
    rest = [b for b in bits if b not in heads]
    return [f"{subject} is wearing " + " and ".join(rest)] + [f"{subject} is wearing {h}" for h in heads]


def _sentence(s):
    m = SUBJ.match(s)
    if not m:
        s = re.sub(r"\b(make it )([\w ]+?) and (?=(?:raining|snowing|foggy|misty|sunny|stormy|windy|cloudy|night|sunset|dark)\b)", r"\1\2. Make it ", s, flags=re.I)
        return [x.strip(" ,") for x in re.split(r"\.\s+|\s*,?\s+and\s+(?=" + _IMPER + r"\b)", s) if x.strip(" ,")]
    who, be, pred = m.group("s"), m.group("be").lower(), m.group("p").strip()
    if be in ("wears", "holds"):
        pred = {"wears": "wearing ", "holds": "holding "}[be] + pred
    elif be in ("has", "have"):
        if re.match(r"(?:(?:both|her|his|their)\s+)+(?:hands?|arms?|legs?)\b", pred, re.I):
            pred = "with " + pred
        else:
            return [s]
    out = []
    drift = re.search(r"\s+with\s+((?!her\b|his\b|their\b)[\w ]+?\s+(?:falling|flying|floating|swirling)\b.*)$", pred, re.I)
    if drift:
        pred = pred[:drift.start()]
    rain = re.search(r"\s+(?:and|while)\s+it(?:'s| is)\s+(.+)$", pred, re.I)
    if rain:
        pred = pred[:rain.start()]
    pieces = [p.strip(" ,") for p in CUT.split(pred) if p and p.strip(" ,")]
    for p in pieces:
        prev = out[-1] if out else ""
        if _DRINK.match(p) and re.search(r"\bholding\b", prev):
            out[-1] = prev + " and is " + p  # 'holding a spritzer and is drinking it' is one action
            continue
        if _EAT.match(p) and re.search(r"\bholding\b", prev):
            obj = re.sub(r"\s+in (?:her|his|their|one) (?:\w+ )?hands?\b", "", re.sub(r"^.*?\bholding\s+(?:up\s+)?", "", prev))
            out[-1] = f"{who} is eating {obj}"
            continue
        if re.match(r"wearing\b", p, re.I):
            out += _wear(who, p)
            continue
        at = re.match(r"^((?:at|in|on)\s+(?:a|an|the)\s+(?:" + _PLACE + r"))\s+in\s+((?:a|an|her|his)\s+.*\b" + _CLOTH + r"\b.*)$", p, re.I)
        if at:  # 'at the beach in a summer dress'
            out += [f"{who} is {at.group(1)}"] + _wear(who, at.group(2))
            continue
        go = re.match(r"^((?:walking|running|standing|dancing|jumping|posing)\b.*?)\s+((?:at|in|on|through|along)\s+(?:a|an|the)\s+(?:" + _PLACE + r"))$", p, re.I)
        if go:
            out += [f"{who} is {go.group(1)}", f"{who} is " + re.sub(r"^(?:through|along)", "in", go.group(2), flags=re.I)]
            continue
        out.append(f"{who} is {p}")
    if rain:
        out.append("make it " + rain.group(1))
    if drift:
        out.append("add " + re.sub(r"^(?:some |lots of |loads of )?(?=(?:confetti|petals|leaves|snow|feathers|bubbles|glitter|money|balloons)\b)", "many pieces of ", drift.group(1), flags=re.I).replace("pieces of balloons", "balloons").replace("pieces of bubbles", "bubbles"))
    return out


def split(text):
    text = re.sub(r"(?<=[\w\"])\s+(?<!\band )(?<!\bwhile )(?<!\bthat )(?<!\bso )(?<!\bas )(?<!\bif )(?<!\bwhere )(?<!\bwhen )(?<!\blike )(?=(?:she|he|they)\s+(?:is|are|has|have)\b)", ". ", text, flags=re.I)
    text = re.sub(r",?\s+(?:and|but)\s+(?=(?:she|he|they|the " + _PERSON + r")\s+(?:is|are|has|have)\b)", ". ", text, flags=re.I)
    out = []
    for s in re.split(r"(?<=[.!?])\s+|\n+", text):
        s = s.strip(" .,!?")
        if s:
            out += _sentence(s)
    return ". ".join(out)


_SKIP = set("""the and with her his their she he they him them its was are were has have had being been from that this these those into onto over under toward towards
while then also very just same image photo picture camera viewer hand hands arm arms one only must should make making put keep maintain change remove edit exact
up down out off for who which there here some any all""".split())


def lost(clause, caption_text):
    """True when not one meaningful word of this clause reached the caption."""
    ws = [w for w in re.findall(r"[a-z]{3,}", clause.lower()) if w not in _SKIP]
    low = caption_text.lower()
    return bool(ws) and not any(w[:max(4, len(w) - 3)] in low for w in ws)
