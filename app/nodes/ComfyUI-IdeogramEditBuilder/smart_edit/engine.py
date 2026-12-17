"""Smart Edit engine: short plain-English edit request -> Ideogram 4.6 instruction_caption JSON.

No language model, no tokens. The request goes through layers:

  L0 guard      age-lowering wording passes through untouched
  L1 normalise  quotes protected, your shorthand fixed ("camera viewer", "whilst", "in Image1", typos)
  L2 split      one clause per instruction ("remove the baby, she is holding a mug" -> 2 clauses)
  L3 entities   who is the subject, who else is mentioned, which reference image each comes from
  L4 intents    remove / replace / recolour / wear / hold / add / move / pose / gaze / background /
                weather / lighting / art style / text / keep / general
  L5 relations  the reasoning layer: removed thing + new held thing = same hand(s); a held thing
                moves a hand from where it is now (pose model) to a grip that fits the object;
                removing something big reveals the clothes behind it; removing a jacket reveals
                what is underneath; a recolour is a content AND a style change with both ends named
  L6 keeps      everything not changed is listed as kept, and nothing removed is ever kept
  L7 compose    the caption, written to the official rules (image numbers on every person,
                active voice, no "or", viewer-relative positions, colour + material for new things)
  L8 lint       the official CaptionVerifier checks + rule checks, reported in `reasoning`
"""
import json
import re

from . import pose, reframe, untangle, lexicon as L

QUOTE_RE = re.compile(r"[\"“”]([^\"“”]{1,200})[\"“”]")
SPLIT_SENT = re.compile(r"(?<!\b[A-Z])[.!?;\n]+")
STARTERS = (r"remove|delete|erase|get rid of|take (?:out|away|off)|add|put|place|give|make|change|replace|swap|turn|"
            r"recolou?r|keep|maintain|preserve|don't|do not|leave|she|he|they|take her|take him|move|relight|now|"
            r"instead|her|his|the (?:woman|man|girl|guy|lady|person|couple)|it is|it's|have|let")
SPLIT_CLAUSE = re.compile(r"\s*(?:,\s*(?:and\s+)?(?:then\s+)?|\s+and\s+(?:then\s+)?|\s+then\s+)(?=(?:" + STARTERS + r")\b)", re.I)
SIDE_RE = re.compile(r"\b(?:on|to|at)\s+the\s+(far\s+)?(left|right)(?:\s+side)?\b", re.I)
HAND_SIDE_RE = re.compile(r"\b(?:her|his|their|the)?\s*(right|left)\s+hand\b", re.I)
BOTH_HANDS_RE = re.compile(r"\b(?:both|two)\s+hands\b|\bin\s+(?:her|his|their)\s+arms\b", re.I)
IMG_RE = re.compile(r"\bimage\s*(\d+)\b", re.I)
ART = r"(?:the|a|an|her|his|their|its|this|that|my|your|some)"


# ------------------------------------------------------------------ small helpers
def _wb(words):
    words = sorted(words, key=len, reverse=True)
    return re.compile(r"\b(" + "|".join(re.escape(w) for w in words) + r")\b", re.I)


PEOPLE_RE = _wb(L.PEOPLE)
OTHER_RE = _wb(L.OTHER_CHARACTERS)
from . import sense
for _k, _v in sense.MORE_HELD.items():
    L.HELD.setdefault(_k, _v)
HELD_RE = _wb(L.HELD)
CLOTH_RE = _wb(L.CLOTHING + L.MULTIWORD_CLOTHING)
PLACE_RE = _wb(L.PLACES)
MOOD_RE = _wb(L.SCENE_MOODS)
LIGHT_RE = _wb(L.LIGHTING)
ART_RE = _wb(L.ART_STYLES)
POSE_RE = _wb(L.POSES)
GAZE_RE = _wb(L.GAZE)
EXPR_RE = _wb(L.EXPRESSIONS)
for _c in ("blonde", "blond", "platinum blonde", "strawberry blonde", "auburn", "ginger", "brunette", "jet black", "copper"):
    if _c not in L.COLOURS:
        L.COLOURS.append(_c)
COLOUR_RE = _wb(L.COLOURS)
MATERIAL_RE = _wb(L.MATERIALS)
LIMB_RE = re.compile(L.LIMBS, re.I)
AGE_RE = re.compile(L.AGE_DOWN, re.I)
OUTER = {"jacket", "coat", "blazer", "cardigan", "hoodie", "jumper", "sweater", "hat", "cap", "beanie", "helmet",
         "mask", "glasses", "sunglasses", "scarf", "gloves", "shoes", "sneakers", "trainers", "boots", "heels",
         "sandals", "socks", "belt", "tie", "bowtie", "apron", "robe", "vest", "hood", "sleeves", "sleeve"}
UNDER_DEFAULT = {"jacket": "her plain white t-shirt", "coat": "her plain white t-shirt", "blazer": "her plain white shirt",
                 "cardigan": "her plain white t-shirt", "hoodie": "a plain white t-shirt", "jumper": "a plain white t-shirt",
                 "sweater": "a plain white t-shirt", "shoes": "her bare feet", "sneakers": "her bare feet",
                 "trainers": "her bare feet", "boots": "her bare feet", "heels": "her bare feet", "sandals": "her bare feet",
                 "socks": "her bare feet", "hat": "her hair", "cap": "her hair", "beanie": "her hair", "helmet": "her hair and face",
                 "mask": "her face", "glasses": "her eyes", "sunglasses": "her eyes", "hood": "her hair"}
BIG_HELD = set(L.OTHER_CHARACTERS) | {"book", "magazine", "newspaper", "bouquet", "flowers", "sign", "placard", "guitar",
                                      "laptop", "tablet", "teddy", "teddy bear", "box", "bag", "handbag", "pillow", "cushion"}


def _cap(s):
    return s[:1].upper() + s[1:] if s else s


def _best(regex, text):
    """Longest lexicon hit in the text (so 'golden hour' beats 'warm', 'hands on his hips' beats 'standing')."""
    ms = list(regex.finditer(text))
    return max(ms, key=lambda m: len(m.group(1))) if ms else None


def _all(regex, text):
    """All non-overlapping hits, longest first, returned in reading order."""
    ms = sorted(regex.finditer(text), key=lambda m: -len(m.group(1)))
    taken, out = [], []
    for m in ms:
        if any(m.start() < e and s < m.end() for s, e in taken):
            continue
        taken.append((m.start(), m.end()))
        out.append(m)
    return sorted(out, key=lambda m: m.start())


PROPER_BEFORE = re.compile(r"(?:Iron|Spider-|Spider|Super|Bat|Ant|Aqua|Pac-|Pac|Snow|Gingerbread|Sand|Straw|Tin|Bogey|Space|Cave|Mad|Old|Wonder|Cat)\s?$")


def _is_real_person_word(text, m):
    """'man' in 'Iron Man' / 'Spider-Man', 'woman' in 'Wonder Woman' is a character name, not a person in the photo."""
    before = text[max(0, m.start() - 12):m.start()]
    after = text[m.end():m.end() + 14]
    if PROPER_BEFORE.search(before) or (m.group(1)[:1].isupper() and before.rstrip()[-1:].isupper() if before.strip() else False):
        return False
    if re.match(r"\s*(?:suit|helmet|costume|mask|outfit|cosplay|figure|toy)\b", after, re.I) and before.strip():
        return False
    return True


def _strip_art(s):
    return re.sub(r"^" + ART + r"\s+", "", s.strip(), flags=re.I)


MASS = {"streetwear", "sportswear", "swimwear", "clothing", "clothes", "makeup", "make-up", "lipstick", "hair", "coffee",
        "tea", "water", "wine", "beer", "juice", "armour", "armor", "jewellery", "jewelry", "lingerie", "knitwear", "denim",
        "leather", "silk", "lace", "camouflage", "uniform", "gear", "attire", "workwear", "loungewear", "nightwear", "formalwear"}
PLURAL_WEAR = {"jeans", "trousers", "pants", "shorts", "leggings", "joggers", "boots", "shoes", "sneakers", "trainers",
               "heels", "sandals", "socks", "gloves", "glasses", "sunglasses", "earrings", "overalls", "pyjamas", "pajamas"}


def _a(noun_phrase):
    """'mug of coffee' -> 'a mug of coffee'; keeps existing articles / possessives."""
    s = noun_phrase.strip()
    if re.match(r"^(?:" + ART + r"|one|two|three|many|several|lots|\d+)\b", s, re.I):
        return s
    words = s.split()
    head = re.split(r"\s+(?:of|with|filled|in|on|that)\s+", s.lower())[0].split()[-1] if words else ""
    last = head
    if last in MASS or (last.endswith("s") and last in PLURAL_WEAR) or s[:1].isupper():
        return s
    return ("an " if s[:1].lower() in "aeiou" else "a ") + s


def _clean_tail(s):
    s = re.sub(r"\s+", " ", s).strip(" ,.-:")
    s = re.sub(r"\b(?:only|please|as well|too|also)$", "", s, flags=re.I).strip(" ,.")
    return s


def _no_or(s):
    """The official rules forbid 'or' in any desc; replace it outside quotes."""
    parts = re.split(r"(\"[^\"]*\")", s)
    return "".join(p if p.startswith('"') else re.sub(r"\bor\b", "and", p) for p in parts)


# ------------------------------------------------------------------ data
class Ctx:
    def __init__(self, vision, n_refs):
        self.v = vision or {}
        self.n_refs = n_refs
        self.log = []
        self.changes, self.keeps, self.style_changes, self.style_keeps, self.summary = [], [], [], [], []
        self.removed, self.changed_attrs = [], set()  # changed_attrs: outfit, pose, arms, hair, body, face, bg, style, expression
        self.hand_used = {}  # "right"/"left" -> what it now holds
        self.texts = []
        self.added = None  # a person brought in from another reference image
        self.moved_hands = []  # hands that leave their place (the node erases them from the reference)
        self.removed_people = []  # people / animals to erase from the reference
        self.edit_targets = []    # (side, kind) areas that change; used to lock everything else
        self.area_ids = set()     # change entries whose area is known
        self.shot = None          # 'full', 'waist', 'close', 'wide': a new photo instead of an edit in place (reframe.py)
        self.stands = False
        self.outfit_change = None # (change entry, item, summary) so a second garment joins the first
        self.pose = {}            # whole-body pose collected from all clauses (pose.py)
        self.manner = None        # 'seductively' -> a matching look
        self.outfit_text = None   # the same garment in the user's words (shape hold reads colour and material)
        self.new_outfit = None    # garment put on in this prompt (a removed garment is covered by it)

    def note(self, layer, msg):
        self.log.append(f"[{layer}] {msg}")


class Subject:
    def __init__(self, noun="woman", g="f", qual="", image=1, person=None):
        self.noun, self.g, self.qual, self.image, self.person = noun, g, qual, image, person

    @property
    def pos(self):
        return L.POSSESSIVE.get(self.g, "their")

    @property
    def pron(self):
        return L.SUBJECT_PRONOUN.get(self.g, "they")

    def ref(self):
        """First-mention form with the image attached in the same phrase (official rule)."""
        q = f" {self.qual}" if self.qual else ""
        return f"the {self.noun}{q} from image {self.image}"

    def Ref(self):
        return _cap(self.ref())


# ------------------------------------------------------------------ L1 normalise
def normalise(text):
    quotes = []

    def keepq(m):
        quotes.append(m.group(1))
        return f"QTEXT{len(quotes) - 1}"

    t = QUOTE_RE.sub(keepq, text or "")
    t = t.replace("’", "'").replace("‘", "'").replace("\r", "")
    for pat, rep in L.SYNONYMS:
        t = re.sub(pat, rep, t, flags=re.I)
    for pat in L.NOISE:
        t = re.sub(pat, " ", t, flags=re.I)
    t = re.sub(r"[ \t]+", " ", t)
    t = re.sub(r"\s+([,.;!?])", r"\1", t).strip()
    return t, quotes


def split_clauses(t):
    out = []
    # no full stop between two ideas: "... full length she is wearing jeans"
    t = re.sub(r"(?<=[a-z0-9])\s+(?=(?:she|he|they)\s+(?:is|are)\s+(?:a|an|now|wearing|holding|standing|sitting|kneeling)\b)(?<!\band )(?<!\bwhile )(?<!\bthat )(?<!\bso )", ". ", t, flags=re.I)
    for sent in SPLIT_SENT.split(t):
        sent = sent.strip(" ,")
        if not sent:
            continue
        for c in SPLIT_CLAUSE.split(sent):
            c = c.strip(" ,")
            if c and not re.fullmatch(r"(?:and|then|also|ok|okay)", c, re.I):
                out.append(c)
    return out


# ------------------------------------------------------------------ L3 entities
def find_subject(text, hint, ctx):
    if hint and hint.strip().lower() not in ("", "auto"):
        h = _strip_art(hint.strip())
        g = "f"
        m = PEOPLE_RE.search(h)
        if m:
            g = L.PEOPLE[m.group(1).lower()][1]
        elif re.search(r"\b(he|him|his)\b", h, re.I):
            g = "m"
        noun = re.sub(r"\s+from\s+image\s*\d+", "", h, flags=re.I)
        s = Subject(noun=noun, g=g)
        ctx.note("L3", f"subject given: {s.ref()}")
        return s
    removed_words = set()
    for m in re.finditer(r"\b(?:remove|delete|erase|get rid of|take (?:out|away))\s+(?:only\s+)?" + ART + r"?\s*(\w+)", text, re.I):
        removed_words.add(m.group(1).lower())
    cands = []
    for m in PEOPLE_RE.finditer(text):
        w = m.group(1).lower()
        if w in removed_words or not _is_real_person_word(text, m):
            continue
        noun, g, _ = L.PEOPLE[w]
        if g == "p":
            continue
        after = text[m.end():m.end() + 40]
        before = text[max(0, m.start() - 25):m.start()]
        q = ""
        sm = re.match(r"\s+(?:on|to|at)\s+the\s+(far\s+)?(left|right)\b", after, re.I)
        if sm:
            q = "on the " + ((sm.group(1) or "") + sm.group(2)).lower()
        elif re.match(r"\s+in\s+the\s+(?:middle|centre|center)\b", after, re.I):
            q = "in the center"
        im = re.match(r"\s+(?:on the \w+\s+)?(?:from|in)\s+image\s*(\d+)", after, re.I)
        img = int(im.group(1)) if im else 1
        brought_in = img > 1 and bool(re.search(r"\b(?:place|put|add|bring|insert)\s+(?:the\s+)?$", before, re.I))
        cands.append((brought_in, img != 1, Subject(noun, g, q, img)))
    if cands and all(c[0] for c in cands):
        ctx.note("L3", "the only person named is being brought in from another image: the subject is the image-1 person")
        cands = []
    if cands:
        cands.sort(key=lambda c: (c[0], c[1]))
        s = cands[0][2]
        ctx.note("L3", f"subject found in text: {s.ref()}" + (f" ({len(cands)} people named)" if len(cands) > 1 else ""))
        return s
    pm = re.search(r"\b(she|her|he|him|his|they|them)\b", text, re.I)
    g = L.PRONOUNS[pm.group(1).lower()] if pm else "f"
    noun = {"f": "woman", "m": "man"}.get(g, "person")
    s = Subject(noun, g)
    ctx.note("L3", f"no person named; pronoun '{pm.group(1) if pm else '-'}' -> {s.ref()}")
    return s


def attach_person(subj, ctx):
    """Use the pose model to pick which detected person is the subject and name its position."""
    people = ctx.v.get("people") or []
    if not people:
        return
    if subj.qual.endswith("left"):
        p = people[0]
    elif subj.qual.endswith("right"):
        p = people[-1]
    else:
        p = max(people, key=lambda x: x["area"])
    subj.person = p
    ctx.note("L3", f"pose model: {len(people)} people; subject is at {p['position']}, facing {p['facing']}; "
                   f"right hand {p['hands']['right'][0]}, left hand {p['hands']['left'][0]}"
             + (f"; top looks {p['top_colour']}" if p.get("top_colour") else ""))


# ------------------------------------------------------------------ L4/L5 handlers
def _hand_words(subj, side):
    p = subj.person
    if not p:
        return None
    return p["hands"][side][1].format(p=subj.pos)


def _choose_hand(subj, ctx, clause, need, busy=False):
    """Which hand takes a new object.
    User words > (swap: the hand that was holding something / new hold: the free hand, from the pose model) > right."""
    if need == 2 or BOTH_HANDS_RE.search(clause):
        return "both"
    m = HAND_SIDE_RE.search(clause)
    if m:
        return m.group(1).lower()
    free = [s for s in ("right", "left") if s not in ctx.hand_used]
    p = subj.person
    if p and free:
        if busy:  # the removed object was in the hand that is up in front of the body
            rank = {"front": 0, "face": 1, "raised": 2, "bent": 3, "hip": 4, "down": 5, "unseen": 6}
        else:     # a new object goes into a hand that is not doing anything
            rank = {"down": 0, "hip": 1, "bent": 2, "unseen": 3, "raised": 4, "front": 5, "face": 6}
        free.sort(key=lambda s: (rank.get(p["hands"][s][0], 3), 0 if s == "right" else 1))
        ctx.note("L5", f"{'busy' if busy else 'free'} hand chosen by pose: {free[0]} (currently {p['hands'][free[0]][0]})")
    return free[0] if free else "right"


def _object_look(phrase):
    """Concrete look for a held/added object: the user's words win, the lexicon fills colour/material."""
    core = _strip_art(phrase)
    ref = IMG_RE.search(core)
    if ref and int(ref.group(1)) > 1:
        hm = _best(HELD_RE, core)
        g = L.HELD[hm.group(1).lower()] if hm else (GENERIC_GRIP_TEXT, GENERIC_GRIP_TEXT, 1)
        return f"the {core}, with the exact shape, colour and material it has in image {ref.group(1)}", g[1], g[2]
    m = _best(HELD_RE, core)
    if not m:
        return _a(core), GENERIC_GRIP_TEXT, 1
    key = m.group(1).lower()
    look, grip, hands = L.HELD[key]
    # your own colour / material words win; otherwise the lexicon supplies an ordinary concrete look
    # ("orange spritzer": 'orange' is already in the lexicon look, so it is flavour, not a colour override)
    user_words = {w.group(1).lower() for w in list(COLOUR_RE.finditer(core)) + list(MATERIAL_RE.finditer(core))}
    if any(w not in look.lower() for w in user_words):
        look = _a(core)
    else:
        extra = core[m.end():].strip(" ,")
        extra = re.sub(r"^(?:drink|cocktail|glass)\b\s*", "", extra, flags=re.I).strip(" ,")
        if extra and extra.lower() not in look.lower() and re.match(r"(?:with|and|in|filled)\b", extra, re.I):
            new_bits = [b for b in re.split(r"\s*(?:,|\band\b|\bwith\b)\s*", extra) if b.strip() and
                        not any(w in look.lower() for w in re.findall(r"[a-z]{3,}", b.lower()) if w not in ("some", "lots"))]
            if new_bits:
                look = look + ", with " + " and ".join(_a(_strip_art(b)) if not b.strip().endswith("s") else b.strip() for b in new_bits)
    return look, grip, hands


GENERIC_GRIP_TEXT = L.GENERIC_GRIP[0]


def _attach_text(desc, clause, ctx, quotes):
    """Quoted words in the clause become exact text on the object (with colour / caps if said)."""
    qs = [quotes[int(i)] for i in re.findall(r"QTEXT(\d+)", clause)]
    if not qs:
        return desc
    col = COLOUR_RE.search(re.sub(r"QTEXT\d+", "", clause.split("QTEXT")[0] + " " + clause))
    caps = re.search(r"\b(capital|capitals|uppercase|upper case|block letters|bold)\b", clause, re.I)
    style = " ".join(x for x in (("bold" if caps and caps.group(1).lower() == "bold" else ""),
                                 (col.group(1).lower() if col else "black"),
                                 ("capital" if caps and caps.group(1).lower() != "bold" else "")) if x)
    for q in qs:
        ctx.texts.append(q)
    words = " and ".join(f"\"{q}\"" for q in qs)
    return desc.rstrip(".") + f", with {words} printed on it in {style} letters, spelled exactly."


def _cut_object(s):
    """Object phrase after a verb: stop at hand/location/text clauses."""
    s = re.split(r"\s+(?:in\s+(?:her|his|their|one|both|the|that|this|each|either)\b.*?\bhands?\b|in\s+(?:her|his|their)\s+arms\b|"
                 r"with\s+(?:her|his|their)\b|that\s+(?:has|says|reads|said)|which|saying|that\s+say|with\s+(?:the\s+)?(?:text|words|writing)|"
                 r"on\s+the\s+(?:left|right)|instead|QTEXT)", s, maxsplit=1, flags=re.I)[0]
    s = re.sub(r"\s+(?:filled\s+)?(?:with|of)\s+(?:text|writing).*$", "", s, flags=re.I)
    return _clean_tail(s)


MANNER = {"seductively": "a sultry, confident look", "sensually": "a sultry, confident look", "flirtatiously": "a flirty smile",
          "flirtily": "a flirty smile", "playfully": "a playful smile", "happily": "a happy smile", "casually": "a relaxed expression",
          "elegantly": "an elegant, poised expression", "slowly": None, "gently": None, "confidently": "a confident expression",
          "sexily": "a sultry, confident look", "cheekily": "a cheeky smile", "lazily": "a relaxed expression", "nervously": "a nervous expression",
          "sadly": "a sad expression", "angrily": "an angry expression", "shyly": "a shy smile", "proudly": "a proud expression"}


def h_hold(clause, m, subj, ctx, quotes, swap_from=None):
    raw_obj = m.group("obj")
    mm = re.search(r"\b(" + "|".join(MANNER) + r")\b", raw_obj + " " + clause, re.I)
    if mm:
        ctx.manner = MANNER[mm.group(1).lower()]
        raw_obj = re.sub(r"\s*\b" + mm.group(1) + r"\b", "", raw_obj, flags=re.I)
    raw_obj = re.sub(r"\s+\w+ly\b\s*$", "", raw_obj)
    tucked = re.search(r"\s+(?:tucked\s+)?under (?:her|his|their|one) (?:(?:left|right) )?arm\b", raw_obj, re.I)
    if tucked:
        raw_obj = raw_obj.replace(tucked.group(0), "")
    obj = _cut_object(raw_obj)
    if not obj:
        return False
    look, grip, hands = _object_look(obj)
    if tucked:
        grip, hands = "held under her arm between her upper arm and her ribs, partly hidden by her arm", 1
    side = _choose_hand(subj, ctx, clause + " " + (swap_from or {}).get("clause", ""), hands, busy=bool(swap_from))
    grip = grip.replace("her ", subj.pos + " ")
    action = m.group("verb").lower()
    if action.startswith(("smok", "vap")):
        grip = "held between " + subj.pos + " index and middle fingers, raised near " + subj.pos + " lips, a thin wisp of smoke rising"
    elif action.startswith("drink"):
        grip += ", raised to " + subj.pos + " lips as " + subj.pron + " sips"
    elif action.startswith("eat"):
        grip += ", raised toward " + subj.pos + " mouth"
    elif action.startswith("read"):
        grip = "held open in both hands at chest height, " + subj.pos + " eyes on the page"
        side = "both"
    if re.search(r"\blick", ctx.raw, re.I) and re.search(r"\b(?:ice[- ]?cream|lollipop|lolly|popsicle|sorbet|gelato)\b", obj, re.I):
        grip = re.sub(r", raised toward .*$", "", grip) + f", held right at {subj.pos} mouth, the tip of {subj.pos} tongue out and licking the top of it"
    height = "chest height"
    if action.startswith(("smok", "vap", "drink", "sipp")) or re.search(r"\b(?:to|near|at|against)\s+(?:her|his|their)\s+(?:mouth|lips)\b|\bsipp\w*|\bdrink(?:ing|s)?\b|\bstraw\b", clause, re.I):
        height = f"{subj.pos} lips"
        ctx.changed_attrs.add("expression")
        if re.search(r"\bstraw\b", clause, re.I) and not action.startswith(("smok", "vap")):
            grip = (f"fingers wrapped around the glass, the glass raised to {subj.pos} mouth with the straw between "
                    f"{subj.pos} lips as {subj.pron} sips")
        elif not action.startswith(("smok", "vap")) and "raised to" not in grip:
            grip = re.sub(r"(?:upright )?at chest height", f"raised to {subj.pos} lips as {subj.pron} sips", grip)
        elif "raised to" in grip:
            grip = re.sub(r",?\s*(?:upright\s+)?at chest height", "", grip)
    elif action.startswith("eat") or re.search(r"\b(?:bite|biting|eating)\b", clause, re.I):
        height = f"{subj.pos} mouth"
    elif re.search(r"\b(?:up|above (?:her|his|their) head|in the air|raised)\b", clause[:clause.lower().find(obj.lower()[:6]) if obj else 0] if obj else "", re.I):
        height = "shoulder height"
    nh = f"{subj.pos} side" if tucked else sense.natural_height(_strip_art(obj), clause, subj.g)
    if nh and height in ("chest height", "shoulder height"):
        height = nh
        grip = re.sub(r",?\s*(?:upright\s+)?at chest height", "", grip)
        ctx.note("L5", f"natural position for this object: {height}")
    hand_txt = "both hands" if side == "both" else f"{side} hand"
    pos_txt = f" in the {subj.person['position']} of the frame" if subj.person else ""
    size = f", sized in proportion to {subj.pos} hand" if hands == 1 else ""
    add_desc = _attach_text(f"Add {look} in the {hand_txt} of {subj.ref()}{pos_txt}, {grip}{size}.", clause, ctx, quotes)
    # where does the hand come from?
    if side == "both":
        start = None
        if subj.person:
            r, l = _hand_words(subj, "right"), _hand_words(subj, "left")
            start = r if r == l else f"{r} and {l}"
        mv = (f"Move both hands of {subj.ref()} from {start} up in front of {subj.pos} body" if start else
              f"Bring both hands of {subj.ref()} together in front of {subj.pos} body") + f" so that {subj.pron} holds the {_strip_art(obj)}; {subj.pos} arms bend naturally at the elbows."
        if start:
            ctx.moved_hands += ["right", "left"]
    else:
        start = _hand_words(subj, side)
        other = "left" if side == "right" else "right"
        vside = ""
        if subj.person and subj.person.get("facing") == "camera":
            vside = f" (on the viewer's {'left' if side == 'right' else 'right'})"
        thing = _strip_art(obj)
        if start and start != "out of frame":
            mv = (f"Lift the {side} hand{vside} of {subj.ref()} away from where it rests, {start}, and raise the whole {side} arm "
                  f"so that the {side} hand is at {height} holding the {thing}; the {side} elbow bends and the forearm angles up "
                  f"from the elbow to the hand. The {side} hand leaves its old position completely: the spot where it rested now "
                  f"shows the body and clothing of {subj.ref()} underneath. The sleeve moves with the arm and covers as much of it as in image 1.")
        else:
            mv = (f"Raise the {side} arm{vside} of {subj.ref()} so that the {side} hand is at {height} holding the {thing}; "
                  f"the {side} elbow bends and the forearm angles up from the elbow to the hand.")
        ow = _hand_words(subj, other) if subj.person else None
        if ow and ow != "out of frame":
            mv += (f" {_cap(subj.pron)} has exactly two hands: the raised {side} hand holding the {thing} and the {other} hand, "
                   f"which stays {ow}.")
        ctx.moved_hands.append(side)
        if subj.person and other not in ctx.hand_used:
            ow = _hand_words(subj, other)
            if ow and ow != "out of frame":
                ctx.keeps.append({"type": "character_reference:character_same",
                                  "desc": f"The {other} hand of {subj.ref()}, {ow}."})
    if swap_from:
        mv = swap_from["arm_desc"](side, obj, height)
    elif tucked and side != "both":
        mv = (f"Move the {side} arm of {subj.ref()}: the {_strip_art(obj)} is clamped high under {subj.pos} {side} armpit, pressed between {subj.pos} upper arm and {subj.pos} ribs, "
              f"and {subj.pos} {side} forearm passes underneath it with the hand holding its front. The other arm stays as it is.")
    if ctx.manner:
        mv = mv.rstrip(".") + f". {_cap(subj.pron)} looks at the camera with {ctx.manner}."
        ctx.changed_attrs.add("expression")
        ctx.edit_targets.append((None, "face"))
    hk = ("mouth" if re.search(r"lips|mouth", height) else "ear" if "ear" in height else "face_front" if "arm's length" in height
          else "head" if re.search(r"head|hair|shoulder\b", height) else "eyes" if "eye" in height else "hip" if "side" in height
          else "neck" if "chin" in height else "chest")
    if swap_from:
        hk = "here"
    for sd in (["right", "left"] if side == "both" else [side]):
        ctx.edit_targets.append((sd, hk))
    e1 = {"type": "character_reference:character_modify", "desc": mv}
    e2 = {"type": "object_add", "desc": add_desc}
    ctx.changes.append(e1)
    ctx.changes.append(e2)
    if not swap_from:
        ctx.area_ids.update({id(e1), id(e2)})
    ctx.hand_used[side] = obj
    ctx.changed_attrs.add("arms")
    if swap_from:  # "without the baby" + "holding a mug instead of the baby" -> one phrase
        ctx.summary[:] = [s for s in ctx.summary if s != f"without {swap_from['what']}"]
    ctx.summary.append(f"holding {_a(_strip_art(obj))}" + (f" instead of {swap_from['what']}" if swap_from else ""))
    ctx.note("L5", f"hold '{obj}' -> {hand_txt}; grip: {grip}" + (f"; from: {start}" if start else ""))
    return True


def h_remove(clause, target, subj, ctx, quotes, others):
    target = _clean_tail(re.sub(r"^only\s+", "", target, flags=re.I))
    loc = ""
    lm = re.search(r"\s+(from|in|on|out of|off)\s+(.*)$", target, re.I)
    if lm and not re.match(r"(?:the\s+)?(?:left|right)\b", lm.group(2), re.I):
        loc, target = (lm.group(2) if lm.group(1).lower() in ("from", "in") else lm.group(1) + " " + lm.group(2)), target[:lm.start()]
    elif lm:
        loc, target = "on the " + re.sub(r"^the\s+", "", lm.group(2)), target[:lm.start()]
    target = _clean_tail(target)
    if not target:
        return False
    core = _strip_art(target)
    is_char = bool(OTHER_RE.search(core) or PEOPLE_RE.search(core))
    is_text = bool(re.search(r"\b(text|words|writing|logo|watermark|caption|signature|lettering)\b", core, re.I))
    is_cloth = bool(CLOTH_RE.search(core)) and bool(re.match(r"(?:her|his|their|the)\b", target, re.I)) and not HELD_RE.search(core)
    if ctx.n_refs > 1:
        rtype = "character_reference:character_modify" if (is_char or is_cloth) else "general_edits"
    else:
        rtype = "character_remove" if is_char else ("text_remove" if is_text else "object_remove")
    surface = re.match(r"(?:(?:on|from|off|out of)\s+)?(?:the|her|his|their)\s+(?:[\w-]+\s+){0,2}(?:table|desk|floor|ground|shelf|counter|bed|sofa|chair|bench|wall|grass|bar|worktop|windowsill|background|scene|room)\b", loc, re.I)
    held = bool(re.search(r"\b(hand|hands|arm|arms|holding|holds|carrying|lap)\b", loc + " " + clause, re.I)) or bool(HELD_RE.search(core) and not is_cloth and not surface)
    word = re.sub(r"^(?:her|his|their)\s+", "", target, flags=re.I)
    the_t = target if re.match(r"(?:the|her|his|their)\b", target, re.I) else "the " + core
    garment = is_cloth or bool(re.search(r"\b(bikini\w*|swimsuit|swimwear|bra|panties|underwear|lingerie|thong|knickers)\b", core, re.I))
    cover = ctx.new_outfit
    if not cover:
        for c in others:
            wm = re.search(r"\b(?:wearing|wears|dressed in|put on)\s+(.+)$", c, re.I)
            if wm and not re.search(r"\b(?:over|on top of)\s+(?:her|his|their)\b", c, re.I):
                cover = _strip_art(_clean_tail(_cut_object(wm.group(1))))
                break
    if garment and cover:
        word = re.sub(r"^the\s+", "", word, flags=re.I)
        ctx.changes.append({"type": "character_reference:character_modify",
                            "desc": f"Remove the {word} from {subj.ref()}: no part of the {word} shows anywhere, and the {cover} covers "
                                    f"{subj.pos} body where the {word} was, smooth and continuous."})
        ctx.changed_attrs.add("outfit")
        if subj.person:
            ctx.edit_targets.append((None, "body"))
            ctx.area_ids.add(id(ctx.changes[-1]))
        ctx.summary.append(f"without the {word}")
        ctx.note("L4", f"remove garment '{word}' -> covered by the {cover}")
        return True
    if is_cloth:
        cw = CLOTH_RE.search(core).group(1).lower()
        under = None
        for c in others:
            um = re.search(r"\b(?:wearing|wears|has|got)\s+(.+?)\s+(?:underneath|under it|under that|beneath|on)\b", c, re.I)
            if um:
                under = _clean_tail(um.group(1))
                others.remove(c)
                break
        if not under:
            under = UNDER_DEFAULT.get(cw, "the clothing underneath").replace("her ", subj.pos + " ")
        word = re.sub(r"^the\s+", "", word, flags=re.I)
        desc = (f"Remove the {word} from {subj.ref()}, revealing {under}." if ctx.n_refs == 1 else
                f"Show {subj.ref()} without {subj.pos} {word}, wearing {under}.")
        ctx.changes.append({"type": "character_reference:character_modify", "desc": desc})
        ctx.changed_attrs.add("outfit")
        ctx.summary.append(f"without {subj.pos} {word}")
        ctx.removed.append(core)
        ctx.note("L5", f"remove clothing '{word}' -> reveals '{under}'")
        return True
    where = f" {loc}" if loc and not re.fullmatch(r"(?:the\s+)?(?:image|picture|photo|scene)\s*\d*", loc, re.I) else ""
    if surface and where and not re.match(r"(?:on|off|out|from)\b", loc, re.I):
        where = (" in " if re.search(r"\b(?:background|scene|room)\b", loc, re.I) else " on ") + loc
    posm = re.search(r"\b(top|bottom|upper|lower|middle|center|centre)?[\s-]*(left|right|center|centre|middle)\b", loc, re.I)
    pos_part = ""
    if posm and (posm.group(1) or posm.group(2)):
        v = (posm.group(1) or "").lower().replace("upper", "top").replace("lower", "bottom").replace("centre", "center").replace("middle", "center")
        h_ = posm.group(2).lower().replace("centre", "center").replace("middle", "center")
        pos_part = f", in the {v + '-' if v and v != h_ else ''}{h_} of the frame"
    if held:
        if re.search(r"\barms?\b", loc, re.I):
            where = f" in {subj.pos} arms" + pos_part
        elif re.search(r"\bhands?\b", loc, re.I):
            side_m = re.search(r"\b(left|right)\s+hand", loc, re.I)
            where = f" in {subj.pos} {side_m.group(1).lower() + ' ' if side_m else ''}hand" + pos_part
        else:
            where = pos_part
    if ctx.n_refs > 1:
        desc = f"Show {subj.ref()} without {the_t}{where}; the area {the_t} covered shows what lies behind it."
    elif held:
        desc = f"Remove {the_t} that {subj.ref()} holds{where}, completely, together with every part of it."
    else:
        desc = f"Remove {the_t}{where} from image 1 completely and fill the area with the surroundings behind it."
    if surface and not is_char and not held and ctx.n_refs == 1:
        # one instruction per thing, with everything that belongs to it
        for t in re.split(r"\s+and\s+|\s*,\s*", core):
            t = _strip_art(t)
            if re.fullmatch(r"(?:coffee|tea|latte|cappuccino|hot chocolate)", t, re.I):  # the drink alone would leave an empty cup behind
                t = f"whole {t} cup, its saucer and its spoon"
            ctx.changes.append({"type": rtype, "desc": f"Remove the {t}{where} from image 1 completely: no part is left, and the spot shows only the bare surface."})
    else:
        ctx.changes.append({"type": rtype, "desc": desc})
    ctx.removed.append(core)
    if is_char:
        ctx.removed_people.append({"core": core, "held": held, "side": (re.search(r"\b(left|right)\b", loc + " " + target, re.I) or [None, None])[1]})
    ctx.summary.append(f"without {the_t}")
    ctx.note("L4", f"remove '{core}' as {rtype}" + (" (held by subject)" if held else "") + (f"; location '{loc}'" if loc else ""))
    if held and (core.split()[-1].lower() in BIG_HELD or is_char):
        top = (subj.person or {}).get("top_colour")
        cloth = f"{subj.pos} {top} top" if top else f"{subj.pos} top"
        ctx.changes.append({"type": "character_reference:character_modify",
                            "desc": f"Reveal the chest, stomach and arms of {subj.ref()} where {the_t} covered them, "
                                    f"continuing {cloth} with the same fabric, folds and colour."})
        ctx.note("L5", f"'{core}' was big and held: reveal the body/clothes behind it ({cloth})")
    return {"what": the_t, "held": held, "core": core, "clause": clause}


def h_wear(clause, item, subj, ctx, how="wear"):
    item = _clean_tail(_cut_object(item))
    on_head = bool(re.search(r"\s+on\s+(?:the|her|his|their)\s+head$", item, re.I))
    item = re.sub(r"\s+on\s+(?:the|her|his|their)\s+head$", "", item, flags=re.I)
    if not item:
        return False
    if how == "add" and re.search(L.FULL_COVER, item, re.I):
        how = "wear"  # it takes the place of the outfit, it isn't worn over it
    cm = COLOUR_RE.search(item)
    is_head = on_head or bool(re.search(r"\b(" + "|".join(L.HEADWEAR) + r")\b", item, re.I)) and not re.search(r"\b(suit|costume|outfit)\b", item, re.I)
    if is_head:
        face = re.search(r"\b(helmet|mask)\b", item, re.I)
        desc = (f"Put {_a(item)} on the head of {subj.ref()}" +
                (f", covering {subj.pos} head and face." if face else f", sitting naturally on {subj.pos} hair."))
    elif re.search(r"\b(suit|costume|outfit|uniform|armou?r)\b", item, re.I) or re.search(r"\b[A-Z][a-z]+(?:-[A-Z][a-z]+)?\b", item):
        covers = " and head" if re.search(r"\b(mask|helmet)\b", item, re.I) else ""
        full = re.search(r"\bfull[ -]body\b|\b(?:body ?suit|cat ?suit|jump ?suit|onesie|wet ?suit|zentai)\b", item, re.I) or covers
        desc = f"Dress {subj.ref()} in {_a(item)}" + (f", covering {subj.pos} body from the neck down to {subj.pos} wrists and ankles{covers}" if full else "") + "."
    elif how == "add":
        desc = f"Put {_a(item)} on {subj.ref()}, worn over {subj.pos} current clothes."
        im_ = IMG_RE.search(item)
        if im_ and int(im_.group(1)) > 1:
            desc = desc.rstrip(".") + f", with its exact design, colour and material from image {im_.group(1)}."
            ctx.keeps.append({"type": "object_reference:object_same", "desc": f"The {_strip_art(item)}, with its exact design, colour and material."})
    else:
        desc = f"Change the outfit of {subj.ref()} to {_a(item)}."
    if not is_head and how != "add":
        thing = re.split(r"\s+(?:over|on top of|under(?:neath)?)\s+(?:her|his|their)\b", _strip_art(item), flags=re.I)[0]
        tight = re.search(r"\b(latex|leather|vinyl|pvc|spandex|lycra|skin-?tight|tight|bodycon|body ?suit|cat ?suit|zentai|leotard)\b", item, re.I)
        desc += (f" The clothes fit {subj.pos} own natural build." if ctx.shot else f" The {thing} {'is a thin, skin-tight layer that ' if tight else ''}follows {subj.pos} exact silhouette from image 1: "
                 f"{subj.pos} shoulders, arms, bust, waist, hips, thighs, calves and leg length keep exactly the same width, shape and size. "
                 f"The clothing never slims, never enlarges and never reshapes any part of {subj.pos} body.")
        if subj.person:
            ctx.edit_targets.append((None, "body"))
    if not is_head and how != "add":
        if ctx.outfit_change:  # "wearing shorts. She is wearing a sweater": one outfit, not two that replace each other
            entry, first, label = ctx.outfit_change
            ctx.changes.remove(entry)
            ctx.area_ids.discard(id(entry))
            ctx.summary.remove(label)
            ctx.outfit_change = None
            return h_wear(clause, f"{first} and {_a(item)}", subj, ctx, how)
        ctx.new_outfit = _strip_art(item)
        ctx.outfit_text = item
    ctx.changes.append({"type": "character_reference:character_modify", "desc": desc})
    if not is_head and how != "add" and subj.person:
        ctx.area_ids.add(id(ctx.changes[-1]))
    ctx.changed_attrs.add("headwear" if is_head else "outfit")
    if is_head and re.search(r"\b(helmet|mask)\b", item, re.I):
        ctx.changed_attrs.add("face")
    ctx.summary.append(f"wearing {_a(item)}")
    if not is_head and how != "add":
        ctx.outfit_change = (ctx.changes[-1], item, ctx.summary[-1])
    ctx.note("L4", f"wear '{item}'" + (" (headwear)" if is_head else ""))
    return True


def h_recolour(target, colour, subj, ctx):
    target = _clean_tail(target)
    core = _strip_art(target)
    if re.match(r"^(?:her|his|their)\b", target, re.I) or CLOTH_RE.search(core) or re.search(r"\b(hair|eyes|nails|lips)\b", core, re.I):
        part = re.sub(r'^(?:her|his|their|the)\s+', '', target, flags=re.I)
        owner = f"{subj.pos} {part}"
        tgt = f"the {part} of {subj.ref()}"
    else:
        tgt = f"the {core} from image 1"
    old = None
    if subj.person and re.search(r"\b(top|shirt|t-shirt|blouse|jumper|sweater|hoodie|jacket|coat|dress)\b", core, re.I):
        old = subj.person.get("top_colour")
    if subj.person and re.search(r"\b(jeans|trousers|pants|shorts|skirt|leggings|joggers)\b", core, re.I):
        old = subj.person.get("bottom_colour")
    colour = _clean_tail(colour) if colour else "a new colour"
    is_char = " of the " in tgt and "from image" in tgt
    ctx.changes.append({"type": "character_reference:character_modify" if is_char else "object_reference:object_modify",
                        "desc": f"Recolour {tgt} to {colour}, keeping the same shape, material and folds."})
    ctx.style_changes.append({"type": "color_palette",
                              "desc": f"From the {old + ' ' if old else 'current '}colour of {tgt if is_char else 'the ' + core + ' from image 1'} to {colour}."})
    ctx.changed_attrs.add("colour:" + core)
    ctx.summary.append(f"{core} recoloured {colour}")
    ctx.note("L4", f"recolour '{core}' {old or '?'} -> {colour} (content + style entry, both ends named)")
    return True


def h_background(place, subj, ctx):
    place = _clean_tail(place)
    if not place or re.fullmatch(r"(?:the\s+)?(?:same|image\s*\d+|original|it is|as it is)", place, re.I):
        ctx.note("L4", f"background phrase '{place}' means keep it")
        return True
    pm = PLACE_RE.search(place)
    look = L.PLACES[pm.group(1).lower()] if pm and len(_strip_art(place).split()) <= 2 else _a(_strip_art(place))
    ctx.changes.append({"type": "background_variation",
                        "desc": f"Replace the background behind {subj.ref()} with {look}."})
    ctx.changed_attrs.add("bg")
    pk = pm.group(1).lower() if pm else ""
    prep = L.PLACE_PREP.get(pk, "in")
    ctx.summary.append(f"{prep + ' ' if prep else ''}{_a(_strip_art(place)) if not pk or pk[:1].islower() else _strip_art(place)}".strip())
    if ctx.v.get("light"):
        ctx.style_changes.append({"type": "color_palette", "desc": f"From the {ctx.v['light']} of image 1 to light that matches {_a(_strip_art(place))}."})
    ctx.note("L4", f"background -> {look}")
    return True


def h_style(kind, key, extra, subj, ctx):
    src = ctx.v.get("light") or "existing light"
    if kind == "art":
        ctx.style_changes.append({"type": "style_transfer", "desc": f"From the realistic photograph of image 1 to {L.ART_STYLES[key]}."})
        ctx.changed_attrs.add("style")
        ctx.summary.append(f"as {L.ART_STYLES[key]}")
    else:
        dirm = re.search(r"\bfrom\s+(?:the\s+)?(left|right|behind|above|front|side|below|window)\b", extra or "", re.I)
        d = f" coming from the {dirm.group(1).lower()}" if dirm else ""
        if dirm and dirm.group(1).lower() == "behind":
            d = " coming from behind"
        tgt = L.LIGHTING.get(key, key) if key else _clean_tail(extra)
        ctx.style_changes.append({"type": "color_palette", "desc": f"From the {src} of image 1 to {tgt}{d}."})
        ctx.changed_attrs.add("light")
        ctx.summary.append(f"relit with {tgt}{d}")
    ctx.note("L4", f"style ({kind}): {key or extra}")
    return True


def h_pose(desc_tail, subj, ctx, what="pose", short=None):
    t = (" " + desc_tail).replace(" her ", f" {subj.pos} ").replace(" his ", f" {subj.pos} ").strip()
    ctx.changes.append({"type": "character_reference:character_modify", "desc": f"Change {what} of {subj.ref()}: {subj.pron} {t}."})
    if what in ("the expression", "the gaze"):
        ctx.edit_targets.append((None, "face"))
        ctx.area_ids.add(id(ctx.changes[-1]))
    ctx.changed_attrs.add("pose" if what == "the pose" else what.split()[-1])
    ctx.summary.append(short or t)
    if LIMB_RE.search(t) or what == "the pose":
        ctx.changed_attrs.add("arms")
    if what == "the pose" and re.search(r"\b(?:hand|hands|arm|arms|wave|waves|waving|thumbs?|peace|point|salute|selfie|phone|hip|hips|crossed|pockets?)\b", t, re.I) and subj.person:
        both = bool(re.search(r"\b(?:both|hands on|arms crossed|crossed arms|folds? (?:her|his|their) arms|pockets)\b", t, re.I))
        sides = ["right", "left"] if both else [_choose_hand(subj, ctx, t, 1)]
        sides = [x for x in sides if x in ("right", "left")]
        extra = []
        for sd in sides:
            hw = _hand_words(subj, sd)
            if hw and hw != "out of frame":
                extra.append(f"The {sd} hand leaves its old position, {hw}, completely, and the spot where it rested shows {subj.pos} clothing and body behind it")
            ctx.moved_hands.append(sd)
        if extra:
            other = [x for x in ("right", "left") if x not in sides]
            tail = ""
            if other:
                ow = _hand_words(subj, other[0])
                if ow and ow != "out of frame":
                    tail = f" The {other[0]} hand stays {ow}."
            ctx.changes[-1]["desc"] = ctx.changes[-1]["desc"].rstrip(".") + ". " + "; ".join(extra) + f"; {subj.pron} has exactly two hands." + tail
        pk = ("head" if re.search(r"wave|waves|waving|peace|salute|beside (?:her|his|their) head|above", t, re.I) else
              "hip" if re.search(r"hip|hips|pocket", t, re.I) else "face_front" if re.search(r"selfie|phone", t, re.I) else "chest")
        if len(sides) == 1:  # both arms: elbows swing wider than any outline, and the lock would cut them off
            ctx.edit_targets.append((sides[0], pk))
            ctx.area_ids.add(id(ctx.changes[-1]))
    ctx.note("L4", f"{what}: {t}")
    return True


def h_turn(clause, subj, ctx):
    side = re.search(r"\b(left|right)\b", clause, re.I)
    if re.search(r"\b(back|behind|away)\b", clause, re.I):
        t = f"turns around so that {subj.pos} back faces the camera"
        short = "seen from behind"
        if re.search(r"\blook\w*\s+back\b|over (?:her|his|their) shoulder", clause, re.I):
            t += f", looking back at the camera over {subj.pos} shoulder"
    elif re.search(r"\b(side|profile)\b", clause, re.I):
        t = f"turns {subj.pos} body and face into side profile" + (f", facing the viewer's {side.group(1).lower()}" if side else "")
        return h_pose(t, subj, ctx, "the pose", "in side profile" + (f" facing the viewer's {side.group(1).lower()}" if side else ""))
    elif re.search(r"\b(front|forward|camera|towards? (?:the )?camera)\b", clause, re.I):
        t = f"turns {subj.pos} body and face toward the camera, facing it directly"
        short = "facing the camera"
    else:
        return False
    return h_pose(t, subj, ctx, "the pose", short)


BODY_SPOT = r"(?:(left|right)\s+)?(wrist|wrists|arm|upper arm|forearm|finger|ring finger|hand|neck|ears?|earlobes?|ankle|ankles|waist|hips|head|hair|face|nose|eyes|chest|shoulders?|belt|thigh)"
DETAILS = {"watch": "case shape, dial colour, hands, logo and strap", "bracelet": "links, colour and material",
           "necklace": "chain, pendant, colour and material", "chain": "links, colour and material", "ring": "band, stone and colour",
           "earrings": "shape, colour and material", "earring": "shape, colour and material", "glasses": "frame shape, lens tint and colour",
           "sunglasses": "frame shape, lens tint and colour", "bag": "shape, colour, material and straps", "belt": "buckle, colour and material",
           "hat": "shape, colour and material", "cap": "shape, colour, logo and material", "scarf": "pattern, colour and material"}


def h_accessory(clause, item, side, spot, subj, ctx):
    """Something worn on a body part: 'put the watch from image 2 on her left wrist'. Never a new person, never a re-pose."""
    item = _clean_tail(item)
    core = _strip_art(item)
    im_ = IMG_RE.search(core)
    n = int(im_.group(1)) if im_ else 1
    name = re.sub(r"\s*(?:from|in|of)\s+image\s*\d+", "", core, flags=re.I)
    name = re.sub(r"^(?:exact|same|identical)\s+", "", name, flags=re.I).strip()
    key = next((k for k in DETAILS if re.search(r"\b" + k + r"\b", name, re.I)), None)
    spot = spot.lower()
    where = f"{side.lower() + ' ' if side else ''}{spot}"
    pv = ""
    if side and subj.person and subj.person.get("facing") == "camera" and ctx.mode != "box":
        pv = f" (on the viewer's {'right' if side.lower() == 'left' else 'left'})"
    if n > 1:
        thing = f"the {name} from image {n}"
        look = f", with the exact {DETAILS.get(key, 'shape, colours, materials and details')} of the {name} in image {n}"
    else:
        thing = _a(name)
        look = ""
    desc = f"Put {thing} on the {where}{pv} of {subj.ref()}{look}, sized to fit {subj.pos} {spot}"
    if spot.startswith(("wrist", "hand", "finger", "arm", "forearm", "ring")) and subj.person and side:
        hw = _hand_words(subj, side.lower())
        if hw and hw != "out of frame":
            desc += f". {_cap(subj.pos)} {side.lower()} hand stays exactly where it is, {hw}"
    desc += f"; {subj.pos} arms, hands, pose and body stay exactly as they are."
    ctx.changes.append({"type": "character_reference:character_modify", "desc": desc})
    ak = {"wrist": "here", "wrists": "here", "finger": "here", "ring finger": "here", "hand": "here", "neck": "neck", "face": "face",
          "eyes": "face", "nose": "face", "ears": "head", "ear": "head", "head": "head", "hair": "head"}.get(spot)
    if ak:
        ctx.edit_targets.append(((side or "left").lower() if ak == "here" else None, ak))
        ctx.area_ids.add(id(ctx.changes[-1]))
    if n > 1:
        ctx.keeps.append({"type": "object_reference:object_same", "desc": f"The {name} from image {n}, with its exact {DETAILS.get(key, 'design, colours and materials')}."})
    ctx.changed_attrs.add("accessory")
    ctx.summary.append(f"wearing {thing}")
    ctx.note("L4", f"accessory '{name}'{' from image ' + str(n) if n > 1 else ''} on the {where} (worn item, not a new person)")
    return True


def h_add(clause, item, subj, ctx, quotes):
    item = _clean_tail(item)
    if not item:
        return False
    loc = ""
    lm = re.search(r"\s+((?:on|in|at|to|next to|beside|behind|in front of|above|below|under|onto|into)\s+.*)$", item, re.I)
    if lm:
        loc, item = lm.group(1), item[:lm.start()]
    core = _strip_art(item)
    imgm = IMG_RE.search(core + " " + loc)
    if imgm and int(imgm.group(1)) > 1:
        who = re.sub(r"\s*(?:from|in)\s+image\s*\d+", "", core, flags=re.I)
        loc2 = re.sub(r"\binto\s+image\s*1\b\s*", "", loc, flags=re.I).strip()
        pm_ = PEOPLE_RE.search(who)
        gp = L.POSSESSIVE.get(L.PEOPLE[pm_.group(1).lower()][1] if pm_ else "n", "their")
        loc2 = re.sub(r"\b(?:sat|sitting)\b", "sitting", loc2)
        desc = f"Place the {who} from image {imgm.group(1)} into the scene of image 1{(' ' + loc2) if loc2 else ''}, with {gp} face and identity from image {imgm.group(1)}."
        ctx.changes.append({"type": "character_reference:character_move", "desc": desc})
        pm_ = PEOPLE_RE.search(who)
        ctx.added = {"g": L.PEOPLE[pm_.group(1).lower()][1] if pm_ else "n", "ref": f"the {who} from image {imgm.group(1)}",
                     "entry": ctx.changes[-1]}
        ctx.summary.append(f"with the {who} from image {imgm.group(1)}")
        ctx.note("L4", f"bring '{who}' from image {imgm.group(1)}")
        return True
    is_char = bool(OTHER_RE.search(core) or PEOPLE_RE.search(core))
    look = _a(item)
    hm = HELD_RE.search(core)
    if hm and not COLOUR_RE.search(core) and len(core.split()) <= len(hm.group(1).split()) + 1:
        look = L.HELD[hm.group(1).lower()][0]
    if not loc:
        loc = "in a natural, uncluttered spot of the scene"
    loc = re.sub(r"\b(the\s+)?(left|right)\s+side\b", r"the \2 side", loc)
    desc = _attach_text(f"Add {look} {loc}.", clause, ctx, quotes)
    if is_char:
        pose = re.search(r"\b(sitting|standing|leaning|lying|relaxed|smiling)\b.*$", clause, re.I)
        if pose:
            desc = desc.rstrip(".") + f", {pose.group(0)}."
    ctx.changes.append({"type": "character_add" if is_char else "object_add", "desc": desc})
    ctx.summary.append(f"with {look}")
    ctx.note("L4", f"add {'character' if is_char else 'object'} '{core}' at '{loc}'")
    return True


def h_transform(target_char, subj, ctx):
    tc = _clean_tail(target_char)
    tc_core = _strip_art(tc)
    words = tc_core.split()
    if words and len(words) <= 4 and not any(w.lower() in L.PEOPLE or w.lower() in L.OTHER_CHARACTERS or COLOUR_RE.fullmatch(w) for w in words) \
            and not re.search(r"\b(robot|zombie|vampire|elf|statue|cyborg|alien|mermaid|fairy|witch|knight|pirate|ninja|astronaut|clown|ghost|superhero|princess|queen|king)\b", tc_core, re.I):
        tc_core = " ".join(w if w.lower() in ("from", "of", "the", "in", "on", "and") else w[:1].upper() + w[1:] for w in words)
    ctx.changes.append({"type": "character_reference:character_modify",
                        "desc": f"Transform {subj.ref()} into {tc_core if tc_core[:1].isupper() else _a(tc_core)}, "
                                f"with the matching face, body, outfit and features, in the same pose and position as {subj.ref()}."})
    ctx.changed_attrs.update({"outfit", "face", "body", "identity", "expression"})
    ctx.summary.append(f"transformed into {tc_core if tc_core[:1].isupper() else _a(tc_core)}")
    ctx.note("L4", f"character transform -> {tc_core}")
    return True


def h_replace_person(new, subj, ctx):
    imgm = IMG_RE.search(new)
    who = _strip_art(re.sub(r"\s*from\s+image\s*\d+", "", new, flags=re.I))
    if imgm:
        d = f"Replace {subj.ref()} with the {who} from image {imgm.group(1)}, in the same pose, position and framing as {subj.ref()}."
        t = "character_reference:character_modify"
    else:
        return h_transform(new, subj, ctx)
    ctx.changes.append({"type": t, "desc": d})
    ctx.changed_attrs.update({"identity", "face", "outfit", "body"})
    ctx.summary.append(f"replaced by the {who} from image {imgm.group(1)}")
    ctx.note("L4", f"replace subject with {who} from image {imgm.group(1)}")
    return True


def h_body(clause, subj, ctx):
    m = re.search(r"\bmake\s+(?:her|him|them|the \w+)\s+(taller|shorter|thinner|slimmer|curvier|more muscular|muscular|fatter|heavier|bigger|smaller|tanned|paler|bald|blonde|brunette|redhead|ginger)\b(.*)", clause, re.I)
    if not m:
        return False
    adj = m.group(1).lower()
    hair = adj in ("blonde", "brunette", "redhead", "ginger", "bald")
    d = (f"Change the hair of {subj.ref()} to {adj}, keeping the same hairstyle and length." if hair and adj != "bald" else
         f"Make {subj.ref()} {adj}{m.group(2).rstrip('.') if m.group(2).strip().startswith('without') else ''}, keeping the same face, pose and outfit.")
    ctx.changes.append({"type": "character_reference:character_modify", "desc": d})
    ctx.changed_attrs.add("hair" if hair else "body")
    ctx.summary.append(adj)
    ctx.note("L4", f"body/appearance -> {adj}")
    return True


# ------------------------------------------------------------------ L4 dispatcher
VERB_HOLD = r"(?P<verb>holding|holds|hold|carrying|carries|carry|gripping|grips|clutching|clutches|smoking|smokes|vaping|drinking|drinks|sipping|eating|eats|reading|reads)(?:\s+(?:up|out|on to|onto|on))?"


def interpret(clauses, subj, ctx, quotes, keep_items):
    pending_hold = []
    pending_remove = []
    clauses = [re.sub(r"^(?:put|place|rest|keep)\s+(?:both\s+)?(her|his|their)\s+(?:both\s+)?(hands?|arms?)\b",
                      lambda m: {"her": "she is", "his": "he is"}.get(m.group(1).lower(), "they are") + f" with {m.group(1)} {m.group(2)}", c, flags=re.I) for c in clauses]
    rest = [x for c in clauses for x in pose.split(c)]
    i = 0
    while i < len(rest):
        c = rest[i]
        i += 1
        lc = c.lower()
        if re.fullmatch(r"(?:the\s+)?(?:exact\s+|same\s+)?(?:woman|man|girl|guy|lady|person|people|couple)|(?:she|he|they)(?:\s+(?:is|are|was))?|it|this|that|photo|photograph|picture", c.strip(" ,."), re.I):
            ctx.note("L2", f"skipped fragment '{c}'")
            continue
        # ---- keep
        km = re.match(r"^(?:keep|maintain|preserve|don't change|do not change|dont change|leave|without changing|do not edit|don't edit|dont edit|do not touch|don't touch)\s+(?:the\s+rest\s+of\s+)?(.*)$", c, re.I)
        if km:
            items = re.sub(r"\b(the same|unchanged|as (?:it is|they are|is)|exactly|intact|untouched)\b", "", km.group(1), flags=re.I)
            for it in re.split(r",|\band\b", items):
                it = _clean_tail(it)
                if it and not re.fullmatch(r"(?:everything(?: else)?|all(?: else)?|it|this|the rest|rest)", it, re.I):
                    keep_items.append(it)
            ctx.note("L4", f"keep: {km.group(1)}")
            continue
        if re.fullmatch(r"(?:only|just)\b.*|nothing else", c, re.I) and not re.search(r"\b(remove|change|add)\b", c, re.I):
            continue
        # ---- "turn her to the side" turns the person; it doesn't swap her for a side
        if re.match(r"^(?:turn|rotate|spin)\s+(?:her|him|them|the (?:woman|man|girl|guy|lady|person))\b.*\b(?:side|sideways|around|away|camera|profile|back|front|left|right)\b", c, re.I) and h_turn(c, subj, ctx):
            continue
        # ---- background / move to place
        bm = (re.match(r"^(?:take|move|put|place|transport|send|bring)\s+(?:her|him|them|the \w+(?:\s+on the \w+)?)\s+(?:to|on|at|in|into|onto)\s+(.+)$", c, re.I)
              or re.match(r"^(?:change|replace|swap|make)\s+the\s+(?:background|setting|scene|backdrop|location|place)\s+(?:to|with|for|into|a|an)\s+(.+)$", c, re.I)
              or re.match(r"^(?:the\s+)?(?:background|setting|backdrop|location)\s*(?:is|:|=)?\s*(?:now\s+)?(.+)$", c, re.I)
              or re.match(r"^(?:she|he|they|the \w+)\s+(?:is|are)\s+(?:now\s+)?(?:standing\s+|sitting\s+)?(?:on|at|in)\s+(?:a|an|the)\s+(" + "|".join(re.escape(p) for p in L.PLACES) + r")\b(.*)$", c, re.I))
        if bm and not HELD_RE.fullmatch(_strip_art(bm.group(1)).split(" ")[0] or "x"):
            place = bm.group(1) + (bm.group(2) if bm.lastindex and bm.lastindex >= 2 else "")
            if PLACE_RE.search(place) or re.search(r"background|setting|scene", c, re.I) or not CLOTH_RE.search(place):
                if not re.match(r"^(?:put|place)\s+(?:her|him|them)\s+in\s+(?:a|an)\s+.*\b(" + "|".join(L.CLOTHING) + r")\b", c, re.I):
                    h_background(place, subj, ctx)
                    continue
        # ---- weather / time / season
        mm = _best(MOOD_RE, c)
        if mm and re.search(r"\b(make it|turn it|it is|it's|change it|at|during|in the|to)\b|^" + re.escape(mm.group(1)), c, re.I) and not CLOTH_RE.search(c):
            key = mm.group(1).lower()
            scene, light, short = L.SCENE_MOODS[key]
            ctx.changes.append({"type": "general_edits", "desc": scene + "."})
            if "weather" in ctx.changed_attrs and re.search(r"night", " ".join(ctx.summary) + " " + key, re.I):
                if "night" in key:  # rain at night is lit by the night
                    ctx.style_changes.clear()
                else:
                    ctx.summary.append(short)
                    continue
            ctx.style_changes.append({"type": "color_palette", "desc": _cap(light.replace("existing light", ctx.v.get("light") or "existing light")) + "."})
            ctx.changed_attrs.update({"light", "weather"})
            ctx.summary.append(short)
            ctx.note("L4", f"weather/time '{key}'")
            continue
        # ---- art style
        am = _best(ART_RE, c)
        if am and re.search(r"\b(make it|turn it|turn (?:this|the image)|into|as|style|render|convert|in the style)\b|^" + re.escape(am.group(1)), c, re.I) \
                and not re.search(r"\b(turn|change)\s+(?:her|him|them)\s+into\b", c, re.I):
            h_style("art", am.group(1).lower(), c, subj, ctx)
            continue
        # ---- lighting
        lm = _best(LIGHT_RE, c)
        if re.match(r"^(?:relight|re-light)\b", c, re.I) or (lm and re.search(r"\b(light|lighting|lit|relight|grade|exposure|temperature|sun)\b", c, re.I)) \
                or re.search(r"\bdirection of the (?:sun)?light\b", c, re.I):
            key = lm.group(1).lower() if lm else None
            extra = re.sub(r"^(?:relight|re-light)\s*(?:this|the)?\s*(?:image|photo|picture)?\s*(?:with)?", "", c, flags=re.I)
            if not key and not extra.strip():
                extra = "soft, flattering natural light"
            h_style("light", key, extra if not key else c, subj, ctx)
            continue
        # ---- turn into a character / replace subject
        tm = re.match(r"^(?:turn|change|transform|make)\s+(?:her|him|them|the \w+(?:\s+on the \w+)?)\s+into\s+(.+)$", c, re.I)
        if tm and not ART_RE.fullmatch(_strip_art(tm.group(1))):
            h_transform(tm.group(1), subj, ctx)
            continue
        rp = re.match(r"^(?:replace|swap)\s+(?:her|him|them|the (?:woman|man|girl|guy|lady|person)(?:\s+(?:in|from|on)\s+[\w ]+?)?)\s+(?:with|for)\s+(.+)$", c, re.I)
        if rp:
            h_replace_person(rp.group(1), subj, ctx)
            continue
        # ---- recolour
        rc = (re.match(r"^recolou?r\s+(.+?)(?:\s+(?:to|into|in)\s+(.+))?$", c, re.I)
              or re.match(r"^(?:change|make)\s+the\s+colou?r\s+of\s+(.+?)\s+(?:to|into)\s+(.+)$", c, re.I)
              or re.match(r"^(?:make|dye|paint|turn)\s+(.+?)\s+(" + "|".join(L.COLOURS) + r"(?:\s+\w+)?)$", c, re.I))
        if rc and not re.fullmatch(r"(?:it|this|everything)", rc.group(1).strip(), re.I):
            h_recolour(rc.group(1), rc.group(2) if rc.lastindex and rc.lastindex >= 2 else None, subj, ctx)
            continue
        # ---- replace X with Y / change X to Y (objects & clothing)
        xm = (re.match(r"^(?:replace|swap|exchange)\s+(.+?)\s+(?:with|for)\s+(.+)$", c, re.I)
              or re.match(r"^(?:change|turn|switch|convert)\s+(.+?)\s+(?:to|into|for)\s+(.+)$", c, re.I)
              or re.match(r"^(.+?)\s*(?:->|→|=>)\s*(.+)$", c)
              or re.match(r"^instead of\s+(.+?),\s*(.+)$", c, re.I))
        if xm:
            old, new = xm.group(1), xm.group(2)
            if re.search(L.FULL_COVER, new, re.I) and re.match(r"(?:her|his|their|the)\b", old, re.I):
                h_wear(c, new, subj, ctx)
                if not re.search(r"\b(outfit|clothes|clothing)\b", old, re.I):
                    h_remove(c, old, subj, ctx, quotes, rest)
                continue
            if re.search(r"\b(outfit|clothes|clothing)\b", old, re.I) or (CLOTH_RE.search(old) and re.match(r"(?:her|his|their)\b", old, re.I)):
                if CLOTH_RE.search(new) or re.search(r"\b(suit|costume|uniform|outfit)\b", new, re.I) or re.search(r"[A-Z]", new):
                    ow = re.sub(r"^(?:her|his|their|the)\s+", "", old, flags=re.I)
                    if not re.search(r"\b(outfit|clothes|clothing)\b", ow, re.I):
                        new_item = _clean_tail(_cut_object(new))
                        ctx.changes.append({"type": "character_reference:character_modify",
                                            "desc": f"Change the {ow} of {subj.ref()} to {_a(new_item)}, fitted to {subj.pos} body in the same pose."})
                        ctx.changed_attrs.add("outfit")
                        ctx.summary.append(f"{ow} changed to {_a(new_item)}")
                        nc = COLOUR_RE.search(new_item)
                        if nc:
                            old_c = COLOUR_RE.search(ow)
                            pc = old_c.group(1) if old_c else ((subj.person or {}).get("top_colour") if re.search(r"top|shirt|hoodie|jumper|sweater|jacket|coat|blouse|dress", ow) else (subj.person or {}).get("bottom_colour"))
                            ctx.style_changes.append({"type": "color_palette", "desc": f"From the {pc + ' ' if pc else ''}{ow} of {subj.ref()} to the {nc.group(1).lower()} of the new {_strip_art(new_item)}."})
                        ctx.note("L4", f"garment swap: {ow} -> {new_item}")
                    else:
                        h_wear(c, new, subj, ctx)
                    continue
            if re.search(r"\b(background|setting|scene|backdrop)\b", old, re.I):
                h_background(new, subj, ctx)
                continue
            if re.fullmatch(r"(?:it|this|the (?:image|photo|picture))", old.strip(), re.I) and ART_RE.search(new):
                h_style("art", ART_RE.search(new).group(1).lower(), c, subj, ctx)
                continue
            # object swap: remove old + add new in the same place (held -> same hand)
            r = h_remove(c, old, subj, ctx, quotes, rest)
            if isinstance(r, dict) and r.get("held"):
                pending_remove.append(r)
                pending_hold.append(("holding " + new, None))
            elif isinstance(r, dict):
                look, _, _ = _object_look(_cut_object(new))
                ctx.changes.append({"type": "object_add", "desc": _attach_text(f"Add {look} in the place where {r['what']} was in image 1.", c, ctx, quotes)})
                ctx.summary.append(f"with {look}")
            continue
        # ---- remove
        rm = (re.match(r"^(?:remove|delete|erase|get rid of|take (?:out|away|off)|cut out|lose)\s+(.+)$", c, re.I)
              or re.match(r"^(?:no|without)\s+(.+)$", c, re.I)
              or re.match(r"^(.+?)\s+(?:is|are)\s+(?:removed|gone|deleted)$", c, re.I))
        if rm:
            tgt = rm.group(1)
            # "remove the jacket and the bike" -> two removals
            for part in re.split(r"\s*,\s*|\s+and\s+(?=(?:the|her|his|their|a|an)\b)", tgt):
                r = h_remove(c, part, subj, ctx, quotes, rest)
                if isinstance(r, dict):
                    pending_remove.append(r)
            continue
        # ---- reveal clause left over ("he is wearing a white top underneath")
        if re.search(r"\bunderneath\b|\bbeneath\b", c, re.I):
            um = re.search(r"\b(?:wearing|wears|has|got)\s+(.+?)\s+(?:underneath|beneath)", c, re.I)
            if um:
                ctx.changes.append({"type": "character_reference:character_modify", "desc": f"Show {_a(_clean_tail(um.group(1)))} on {subj.ref()} underneath."})
                continue
        # ---- whole-body pose: collect every clause about it, write it once at the end
        part = pose.parse(c)
        if part and (pose.starts_pose(part) or ctx.pose or any(pose.starts_pose(pose.parse(x)) for x in rest[i:])):
            for k_, v_ in part.items():
                ctx.pose.setdefault(k_, v_)
            if part.get("facing") == "shoulder" and ctx.pose["facing"] == "away":
                ctx.pose["facing"] = "shoulder"
            ex = _best(EXPR_RE, c)
            if ex:
                h_pose(L.EXPRESSIONS[ex.group(1).lower()].replace("her", subj.pos), subj, ctx, "the expression", ex.group(1).lower())
            continue
        # ---- hold
        both = re.match(r"^((?:she|he|they|the \w+)\s+(?:is|are)\s+)(?:now\s+)?wearing\s+(.+?)\s*(?:,|\band\b|\bwhile\b)\s*(?:and\s+)?(?:(?:she|he|they)\s+(?:is|are)\s+)?("
                        + VERB_HOLD + r"\s+.+)$", c, re.I)
        if both:  # "wearing X and holding Y": the outfit first, then the hand
            h_wear(c, both.group(2), subj, ctx)
            c = both.group(1) + both.group(3)
        hm = re.search(r"\b" + VERB_HOLD + r"\s+(?:onto\s+|on to\s+)?(?P<obj>.+)$", c, re.I)
        if hm and not re.search(r"\b(?:hand|hands)\b\s*$", hm.group("obj"), re.I):
            pending_hold.append((c, hm))
            continue
        gm = re.match(r"^(?:give|hand)\s+(?:her|him|them|the \w+)\s+(.+)$", c, re.I)
        if gm:
            item = gm.group(1)
            if CLOTH_RE.search(item) or re.search(r"\b(" + "|".join(L.HEADWEAR) + r")\b", item, re.I):
                h_wear(c, item, subj, ctx, how="add")
            else:
                pending_hold.append(("holding " + item, None))
            continue
        hm2 = re.match(r"^(?:she|he|they|the \w+)\s+(?:has|have|got)\s+(?:a|an|the|some)\s+(.+?)\s+in\s+(?:her|his|their)\s+(?:right\s+|left\s+)?hands?\b", c, re.I)
        if hm2:
            pending_hold.append(("holding " + hm2.group(1) + " " + c[hm2.end(1):], None))
            continue
        # ---- accessory on a body part: 'put/add/place X on her left wrist', 'she wears X on her neck'
        acc = re.search(r"(?:^|\b)(?:put|place|add|fit|slip|wrap|clip|wearing|wears|wear|has on|with)\s+(.+?)\s+(?:on|around|onto|in|to)\s+(?:her|his|their|the \w+(?:'s)?)\s+" + BODY_SPOT + r"\b", c, re.I)
        if acc and re.search(r"\b(?:hands?|arms?|elbows?|palms?|fingers?)$", acc.group(1), re.I):
            acc = None  # "with her hands on her hips" is a pose, not something worn
        if acc and (HELD_RE.search(acc.group(1)) and not re.search(ACCESSORY, acc.group(1), re.I) or
                    re.search(r"\b(?:hold|holding|holds|carry|carrying)\b", c[:acc.start()], re.I)):
            acc = None
        if acc and not PEOPLE_RE.search(re.sub(r"\bimage\s*\d+", "", acc.group(1))) and not OTHER_RE.search(acc.group(1)):
            h_accessory(c, acc.group(1), acc.group(2), acc.group(3), subj, ctx)
            continue
        # ---- wearing / put her in X / put X on her
        wm = (re.match(r"^(?:she|he|they|the \w+(?:\s+on the \w+)?)\s+(?:is|are)\s+(?:now\s+)?(?:wearing|dressed in|dressed as)\s+(.+)$", c, re.I)
              or re.match(r"^(?:make|have)\s+(?:her|him|them|the \w+)\s+wear(?:ing)?\s+(.+)$", c, re.I)
              or (re.search(L.FULL_COVER, c, re.I) and re.match(r"^(?:she|he|they|the \w+)(?:'s|\s+is|\s+are)\s+(?:now\s+)?in\s+(.+)$", c, re.I))
              or re.match(r"^(?:put|dress)\s+(?:her|him|them|the \w+)\s+in(?:to)?\s+(.+)$", c, re.I)
              or re.match(r"^(?:she|he|they)\s+(?:wears|has on)\s+(.+)$", c, re.I))
        if wm:
            pr = re.match(r"^(she|he|they)\b", c, re.I)
            if ctx.added and pr and L.PRONOUNS[pr.group(1).lower()] == ctx.added["g"] != subj.g:
                item = _clean_tail(_cut_object(wm.group(1)))
                e = ctx.added["entry"]
                e["desc"] = e["desc"].rstrip(".") + f", dressed in {_a(item)}."
                ctx.note("L5", f"'{c}' is about {ctx.added['ref']} (pronoun match), not the subject")
                continue
            h_wear(c, wm.group(1), subj, ctx)
            continue
        pm = not re.search(r"\bhands? on\b", c, re.I) and re.match(r"^(?:put|place)\s+(.+?)\s+on\s+(?:her|him|them|the \w+)(?:'s)?\s*(head|face|feet)?$", c, re.I)
        if pm and re.search(r"\bon\s+the\s+(?:left|right|far|side|floor|table|sofa|bed|ground|wall)\b", c, re.I):
            pm = None
        if pm:
            h_wear(c, pm.group(1) + (" on the head" if pm.group(2) and pm.group(2).lower() == "head" else ""), subj, ctx, how="add")
            continue
        # ---- turn / profile / facing
        if re.match(r"^(?:turn|rotate|spin)\b", c, re.I) or re.search(r"\b(side profile|back facing|facing the camera|facing camera|front facing)\b", c, re.I):
            if h_turn(c, subj, ctx):
                continue
        # ---- gaze & expression
        gz = _best(GAZE_RE, c)
        ex = _best(EXPR_RE, c)
        if gz or (ex and c.lower().startswith(ex.group(1).lower())) or (ex and re.search(r"\b(make|she|he|they|is|are|smil|laugh)\b", c, re.I) and len(c.split()) < 9):
            if gz:
                h_pose(L.GAZE[gz.group(1).lower()].replace("her", subj.pos), subj, ctx, "the gaze", gz.group(1).lower().replace("look ", "looking "))
            if ex:
                h_pose(L.EXPRESSIONS[ex.group(1).lower()].replace("her", subj.pos), subj, ctx, "the expression",
                       {"smile": "smiling", "laugh": "laughing", "wink": "winking", "pout": "pouting"}.get(ex.group(1).lower(), ex.group(1).lower()))
            continue
        # ---- body / hair
        if h_body(c, subj, ctx):
            continue
        # ---- add / place / put (objects, people)
        ad = (re.match(r"^(?:add|insert|include|put|place|draw|paint)\s+(.+)$", c, re.I)
              or re.match(r"^there\s+(?:is|are)\s+(?:now\s+)?(.+)$", c, re.I))
        if ad:
            h_add(c, ad.group(1), subj, ctx, quotes)
            continue
        # ---- pose phrases
        pos_hits = _all(POSE_RE, c)
        stays = ""
        if len(pos_hits) > 1 and pos_hits[0].group(1).lower() == "standing" and subj.person and not subj.person.get("seated"):
            pos_hits = pos_hits[1:]  # already standing: only the arms move
            stays = f"; {subj.pos} head, torso and legs stay exactly where they are in image 1"
        if pos_hits:
            tails, shorts = [], []
            for po in pos_hits:
                key = po.group(1).lower()
                tail = L.POSES[key]
                nxt = re.split(r"\b(?:with|and|while)\b", c[po.end():], maxsplit=1)[0].strip(" ,.")
                if nxt and key in ("sitting", "sits", "sat", "lying", "lies", "kneeling", "standing", "leaning") and re.match(r"(on|in|at|against|by|beside|next to)\b", nxt, re.I):
                    tail = tail.split(",")[0] + " " + nxt + "," + ",".join(tail.split(",")[1:])
                    shorts.append(key + " " + nxt)
                else:
                    shorts.append(key)
                if len(pos_hits) > 1 and key in ("standing", "sitting", "sits", "sat"):
                    tail = tail.split(",")[0]
                tails.append(tail)
            h_pose(", and ".join(t.rstrip(",") for t in tails).replace(" her ", f" {subj.pos} ") + stays, subj, ctx, "the pose", " with ".join(shorts))
            continue
        # ---- text with quotes
        if re.search(r"QTEXT\d+", c) and re.search(r"\b(text|write|writes|written|says|saying|caption|title|sign|word|words|letters)\b", c, re.I):
            qs = [quotes[int(x)] for x in re.findall(r"QTEXT(\d+)", c)]
            pos = SIDE_RE.search(c)
            ctx.changes.append({"type": "text_add", "desc": "Add the text " + " and ".join(f"\"{q}\"" for q in qs)
                                + f" in clean bold letters{(' on the ' + pos.group(2).lower() + ' side') if pos else ' at the top-center'} of image 1, spelled exactly."})
            ctx.texts += qs
            ctx.summary.append("with the text " + ", ".join(f"\"{q}\"" for q in qs))
            continue
        # ---- general fallback: keep the user's words, phrase as an active instruction
        g = re.sub(r"QTEXT(\d+)", lambda m: f"\"{quotes[int(m.group(1))]}\"", c)
        g2 = re.sub(r"^(?:she|he|they|the (?:woman|man|girl|guy|lady|person))\s+(is|are|has|have)\s+", "", g, flags=re.I)
        if g2 != g:
            desc = f"Show {subj.ref()} {('with ' if re.match(r'(has|have)', g[len(g) - len(g2) - 4:].strip(), re.I) else '') + g2}."
            t = "character_reference:character_modify"
            if LIMB_RE.search(g2):
                ctx.changed_attrs.add("arms")
            ctx.changed_attrs.add("pose" if re.search(r"\b(sit|stand|lie|lying|kneel|squat|lean|bend|bent|pose|crouch|crawl)\w*", g2, re.I) else "misc")
        else:
            desc = _cap(g.rstrip(".")) + " in image 1."
            t = "general_edits"
        ctx.changes.append({"type": t, "desc": desc})
        ctx.summary.append(g2.rstrip("."))
        ctx.note("L4", f"general ({t}): {c}")

    if ctx.shot:
        ctx.changes.insert(0, {"type": "character_reference:character_modify", "desc": reframe.describe(ctx.shot, subj, ctx.stands, bool(ctx.pose), " ".join(clauses))})
        ctx.changed_attrs.update(("pose", "arms", "framing"))
        ctx.summary.insert(0, reframe.SHORT[ctx.shot])
        ctx.note("L4", f"new shot: {ctx.shot}; pose, size, camera distance and object positions are free, only the person and the look of the place are kept")
    if ctx.pose:
        desc, short = pose.describe(ctx.pose, subj, holding=bool(pending_hold), new_shot=bool(ctx.shot))
        ctx.changes.insert(1 if ctx.shot else 0, {"type": "character_reference:character_modify", "desc": desc})
        ctx.changed_attrs.update(("pose", "arms") if "base" in ctx.pose or "facing" in ctx.pose else ("arms",))
        ctx.summary.insert(0, short)
        if ctx.pose.get("facing") == "shoulder" and "gaze" not in ctx.changed_attrs:
            ctx.changes.insert(2 if ctx.shot else 1, {"type": "character_reference:character_modify", "desc": f"Change the gaze of {subj.ref()}: {subj.pos} chin is over {subj.pos} shoulder, {subj.pos} face is turned three-quarters toward the viewer, and {subj.pron} looks directly at the camera with both eyes meeting the lens."})
            ctx.changed_attrs.add("gaze")
        seat = re.match(r"^(?:on|against|in)\s+(an?\s+(?:[\w-]+\s+){0,3}?(bench|chair|armchair|sofa|couch|stool|swing|bed|throne|deckchair|sun lounger))\b", ctx.pose.get("place") or "", re.I)
        if seat and not ctx.shot:  # a seat that isn't in the photo has to be added as a thing of its own
            shape = {"bench": ", long enough for three people, with its full length visible on both sides of " + {"her": "her", "his": "him"}.get(subj.pos, "them")}.get(seat.group(2).lower(), "")
            ctx.changes.insert(1, {"type": "object_add", "desc": f"Add {seat.group(1)}{shape}, standing on the floor under {subj.ref()}."})
        ctx.note("L4", f"whole-body pose: {ctx.pose}; lowest part of the legs in the photo: {(subj.person or {}).get('legs', 'unknown')}")

    # ---- L5: pair removals with new held objects (the 'baby -> coffee' case)
    held_removed = [r for r in pending_remove if r.get("held")]
    for idx, (c, hm) in enumerate(pending_hold):
        if hm is None:
            hm = re.search(r"\b" + VERB_HOLD + r"\s+(?P<obj>.+)$", c, re.I)
        swap = None
        if idx < len(held_removed):
            r = held_removed[idx]
            big = r["core"].split()[-1].lower() in BIG_HELD

            def arm_desc(side, obj, height, r=r, big=big):
                hand = "both hands" if side == "both" else f"{side} hand"
                other = "left" if side == "right" else "right"
                if big:
                    s = (f"Move the arms of {subj.ref()} out of the position that cradled {r['what']}: "
                         f"{subj.pos} {hand} {'now hold' if side == 'both' else 'now holds'} the {_strip_art(obj)} at {height}")
                    if side != "both":
                        s += f", and {subj.pos} {other} arm relaxes down at {subj.pos} side"
                else:
                    s = (f"Keep the {hand} of {subj.ref()} where it held {r['what']}, now closed around the {_strip_art(obj)} "
                         f"at {height}, with the same arm position")
                return s + "."
            swap = {"what": r["what"], "arm_desc": arm_desc, "clause": r.get("clause", "")}
            ctx.note("L5", f"swap reasoning: '{r['core']}' leaves the hand(s); the new object goes into the same hand(s)")
        if hm:
            h_hold(c, hm, subj, ctx, quotes, swap_from=swap)


# ------------------------------------------------------------------ L6 keeps
LOWER = r"shorts|trousers|pants|jeans|skirt|leggings|joggers|chinos|tights"
UPPER = (r"top|shirt|t-shirt|tee|blouse|jumper|sweater|sweatshirt|hoodie|jacket|coat|cardigan|vest|dress|gown|suit|bodysuit|jumpsuit|catsuit|onesie|"
         r"uniform|outfit|costume|bra|bikini|swimsuit|robe|polo|turtleneck|roll-?neck|blazer|waistcoat|pyjamas|pajamas|tracksuit|overalls|dungarees")


def background_keep(subj, ctx):
    """'Same objects in the same places' is obeyed as strongly as the changes: anything removed or brought in is the named exception."""
    people = "" if ctx.removed_people else " and everything in the distance"
    d = f"The background and setting of image 1, with the same other objects{people} unchanged in the same places" if ctx.removed or ctx.pose.get("place") else \
        "The background and setting of image 1, with the same objects in the same places"
    gone = [r for r in ctx.removed if not CLOTH_RE.search(r)]
    if gone:
        d += ". The spot where the removed things were is empty"
    if ctx.pose.get("place") and not ctx.removed_people:
        d += ". Anyone standing in the distance in image 1 is still there, on the same spot and at the same size"
    return d + "."


def build_keeps(subj, ctx, keep_items):
    a = ctx.changed_attrs
    parts = []
    if "identity" not in a and "face" not in a:
        parts.append(f"{subj.pos} face, identity, hairstyle and skin tone" if "hair" not in a else f"{subj.pos} face, identity and skin tone")
    if "body" not in a:
        if ctx.shot != "close":
            parts.append(f"{subj.pos} body shape, proportions and size exactly as in image 1" if not (ctx.shot or "base" in ctx.pose or "facing" in ctx.pose) else
                     f"{subj.pos} same natural build" + ("" if ctx.shot else ", seen in the new pose"))
    if "outfit" in a and ctx.new_outfit and not re.search(r"\b(?:" + UPPER + r")\b", ctx.new_outfit, re.I) and re.search(r"\b(?:" + LOWER + r")\b", ctx.new_outfit, re.I):
        parts.append(f"{subj.pos} top, with its full original length, sleeves, colour and print")
    if "outfit" not in a and not any(x.startswith("colour:") for x in a):
        p = subj.person or {}
        if p.get("top_colour") and p.get("bottom_colour") and "pose" not in a:  # a long coat reads as "top + trousers"
            parts.append(f"{subj.pos} outfit, with the {p['top_colour']} top and {p['bottom_colour']} lower clothing")
        else:
            parts.append(f"{subj.pos} outfit")
        if ctx.shot == "close":
            parts[-1] = f"the collar of {subj.pos} clothes"
        elif "pose" in a:
            parts[-1] = f"exactly the outfit {subj.pron} wears in image 1 with every garment at its full original length, cut and colour"
    if "pose" not in a and "arms" not in a:
        parts.append(f"{subj.pos} pose")
    elif "arms" in a and "pose" not in a:
        parts.append(f"{subj.pos} stance, head angle and body position apart from the arms described above")
    if "expression" not in a and "gaze" not in a and "identity" not in a:
        parts.append(f"{subj.pos} expression")
    where = f", in the {subj.person['position']} of the frame" if subj.person and "pose" not in a else ""
    if parts == [f"{subj.pos} pose"]:
        ctx.keeps.insert(0, {"type": "character_reference:character_same",
                             "desc": f"The pose, position and size in the frame of {subj.ref()}."})
    elif parts:
        ctx.keeps.insert(0, {"type": "character_reference:character_same",
                             "desc": f"{subj.Ref()}{where}, with " + ", ".join(parts[:-1]) + (" and " if len(parts) > 1 else "") + parts[-1] + "."})
    if "arms" in a or "pose" in a:
        ctx.keeps.append({"type": "character_reference:character_same",
                          "desc": f"{subj.Ref()} has exactly two arms and two hands with five fingers each, both arms attached at the shoulders."})
    # other people seen by the pose model and not removed
    people = ctx.v.get("people") or []
    removed_people = any(OTHER_RE.search(r) or PEOPLE_RE.search(r) for r in ctx.removed)
    if len(people) > 1 and subj.person:
        gone = {id(p) for p in pick_removed(people, subj.person, ctx.removed_people)}
        for p in people:
            if p is subj.person or p.get("held_by_other") or id(p) in gone or not p.get("position"):
                continue
            ctx.keeps.append({"type": "character_reference:character_same",
                              "desc": f"The other person from image 1, in the {p['position']} of the frame, with the same appearance, outfit and pose."})
    covered = {"face": "face", "hair": "hair", "hairstyle": "hair", "outfit": "outfit", "clothes": "outfit", "clothing": "outfit",
               "pose": "pose", "body": "body", "figure": "body", "shape": "body", "expression": "expression", "identity": "identity"}
    for it in keep_items:
        it_c = _strip_art(it)
        words = [w for w in re.findall(r"[a-z]+", it_c.lower()) if w not in ("her", "his", "their", "and", "the", "of", "size", "entire")]
        if words and all(w in covered and covered[w] not in a for w in words):
            ctx.note("L6", f"keep '{it}' already covered by the subject keep line")
            continue
        if any(r.lower() in it_c.lower() or it_c.lower() in r.lower() for r in ctx.removed):
            ctx.note("L6", f"dropped keep '{it}' because it is being removed")
            continue
        if re.search(r"\b(body|figure|shape|face|hair|pose|identity|features|fidelity|outfit|clothes|clothing)\b", it, re.I) or CLOTH_RE.search(it):
            ctx.keeps.append({"type": "character_reference:character_same", "desc": f"{_cap(it_c)} of {subj.ref()}, exactly as in image 1."})
        elif re.search(r"\b(background|setting|room|scene)\b", it, re.I):
            continue  # covered below
        else:
            ctx.keeps.append({"type": "object_reference:object_same", "desc": f"The {it_c} from image 1, exactly as it is."})
    if "bg" not in a:
        ctx.keeps.append({"type": "background_reference", "desc": background_keep(subj, ctx) if not ctx.shot else
                          "The same place as image 1, with its walls, colours, furniture and style, seen from the new camera distance: the objects change size and position to match, and parts of the place that were outside image 1 come into view. Each object of image 1 appears only once."
                          if ctx.shot != "close" else "The colours of the place in image 1, softly blurred behind the close-up."})
    if "style" in a:
        ctx.keeps.append({"type": "layout_reference", "desc": "The composition, camera angle and framing of image 1."})
    if "light" not in a and "style" not in a:
        light = ctx.v.get("light") or "lighting"
        ctx.style_keeps.append({"type": "style_reference",
                                "desc": f"The {light}, colours{'' if ctx.shot else ', camera angle, framing'} and photographic look of image 1."})
    elif "style" not in a:
        ctx.style_keeps.append({"type": "style_reference", "desc": "The lens and photographic look of image 1." if ctx.shot else "The camera angle, framing, lens and photographic look of image 1."})


def pick_removed(people, subject_person, removed):
    """Which detected people are the ones being removed: held babies first, then by left/right words,
    then the smallest other person. Used for the keep list and for the reference eraser."""
    out = []
    others = [p for p in people if p is not subject_person]
    for r in removed:
        cand = [p for p in others if p not in out]
        if not cand:
            break
        if r.get("held") or re.search(r"\b(baby|infant|newborn|toddler|puppy|kitten)\b", r["core"], re.I):
            held = [p for p in cand if p.get("held_by_other")]
            pick = min(held or cand, key=lambda p: p["area"])
        elif r.get("side") in ("left", "right"):
            pick = min(cand, key=lambda p: p["cx"]) if r["side"] == "left" else max(cand, key=lambda p: p["cx"])
        else:
            pick = min(cand, key=lambda p: p["area"])
        out.append(pick)
    return out


# ------------------------------------------------------------------ L7/L8
def high_level(subj, ctx):
    if not ctx.changes and not ctx.style_changes:
        return f"Image 1 unchanged."
    bits = [b for b in ctx.summary if b][:5]
    return _no_or(f"The same {subj.noun}{(' ' + subj.qual) if subj.qual else ''} from image {subj.image}" + (", " + ", ".join(bits) if bits else "") + ".")


def lint(caption, ctx):
    issues = []
    ic = caption["instruction_caption"]
    order = ["high_level_instruction", "content_change_instructions", "content_that_stay_the_same",
             "style_change_instructions", "style_that_stay_the_same"]
    if list(ic) != order:
        issues.append("key order")
    allowed_change = {"object_reference:object_modify", "object_reference:object_move", "object_add", "object_remove",
                      "character_reference:character_modify", "character_reference:character_move", "character_add",
                      "character_remove", "text_reference:text_modify", "text_reference:text_move", "text_add", "text_remove",
                      "style_reference", "perspective_shift", "spot_change", "background_variation", "color_palette",
                      "layout_reference", "background_removal", "ui_change", "inpainting", "upscale", "resolution_changes",
                      "aspect_ratio_changes", "general_edits"}
    allowed_same = {"object_reference:object_same", "character_reference:character_same", "text_reference:text_same",
                    "background_reference", "layout_reference", "style_reference"}
    for key, allowed in (("content_change_instructions", allowed_change), ("content_that_stay_the_same", allowed_same),
                         ("style_change_instructions", {"style_reference", "style_transfer", "color_palette"}),
                         ("style_that_stay_the_same", {"style_reference", "color_palette"})):
        for e in ic[key]:
            if list(e) != ["type", "desc"]:
                issues.append(f"{key}: entry keys")
            if e["type"] not in allowed:
                issues.append(f"{key}: type '{e['type']}' not allowed")
            if ctx.n_refs > 1 and e["type"].endswith("_remove"):
                issues.append(f"{key}: _remove type with several references")
            if re.search(r"\b(inferred|estimated|approximate|uncertain|likely|appears to|bbox)\b", e["desc"], re.I):
                issues.append(f"{key}: hedge word")
    for e in ic["content_that_stay_the_same"]:
        for r in ctx.removed:
            if re.search(r"\b" + re.escape(r.split()[-1]) + r"\b", e["desc"], re.I):
                issues.append(f"keep list mentions removed '{r}'")
    return issues


ACCESSORY = (r"watch|necklace|ring|bracelet|earrings?|pendant|bag|handbag|purse|backpack|shoes|sneakers|trainers|boots|heels|"
             r"hat|cap|beanie|glasses|sunglasses|scarf|tie|belt|gloves|jewellery|jewelry|crown|tiara|headphones|mask|helmet")
PLACE_WORDS = (r"room|gallery|street|studio|kitchen|beach|background|scene|location|office|bar|building|cafe|café|park|garden|"
               r"bedroom|bathroom|hall|hallway|lobby|shop|store|restaurant|forest|city|landscape|interior|setting|stage|"
               r"pool|gym|church|library|rooftop|terrace|balcony|street|road|car|train|field|desert|mountains?")
STYLE_WORDS = r"style|look|lighting|light|colou?rs?|palette|grade|mood|atmosphere|art style|aesthetic|texture"
REF_NP = r"(?:the\s+|a\s+|an\s+|her\s+|his\s+|their\s+)?(?:exact\s+|same\s+)?(?P<noun>(?:[\w'-]+\s+){0,4}?[\w'-]+)\s+(?:from|in|of)\s+image\s*(?P<n>\d+)"


def refs_prepass(text, subj, ctx):
    """Multi-reference requests: 'the woman from image 1 wearing the watch from image 2 on her left wrist,
    standing in the gallery from image 3'. Each 'X from image N' becomes its own instruction that names
    the image it comes from (official rule), and its own keep entry so that reference is copied exactly."""
    out = text
    used = []

    def consume(m):
        used.append((m.start(), m.end()))

    # style from image N
    for m in re.finditer(r"\b(?:in\s+)?(?:the\s+)?(" + STYLE_WORDS + r")\s+(?:of|from)\s+image\s*(\d+)", text, re.I):
        n = m.group(2)
        what = m.group(1).lower()
        ctx.style_changes.append({"type": "style_reference" if what in ("style", "art style", "aesthetic", "look") else "color_palette",
                                  "desc": f"From the {ctx.v.get('light') or 'look'} of image 1 to the {what} of image {n}, applied to the scene of image 1."})
        ctx.changed_attrs.add("style" if what in ("style", "art style", "aesthetic") else "light")
        ctx.summary.append(f"in the {what} of image {n}")
        ctx.note("L4", f"multi-ref: {what} from image {n}")
        consume(m)
    for m in re.finditer(r"\b(?P<verb>wearing|wears|wear|in|with|put on|dressed in|holding|holds|hold|carrying|carries|inside|at|on|into|onto|standing in|sitting in|sitting on)\s+" + REF_NP
                         + r"(?P<where>\s+on\s+(?:her|his|their)\s+(?:left\s+|right\s+)?[\w]+)?", text, re.I):
        if any(a <= m.start() < b for a, b in used):
            continue
        noun, n = m.group("noun").strip(), int(m.group("n"))
        if PEOPLE_RE.search(noun) or OTHER_RE.search(noun):
            continue
        if (m.group("verb").lower() not in ("holding", "holds", "hold", "carrying", "carries")
                and re.match(r"\s+(?:on|around|onto|to)\s+(?:her|his|their)\s+" + BODY_SPOT, text[m.end("n"):], re.I)):
            continue
        if m.group("verb").lower() in ("holding", "holds", "hold", "carrying", "carries"):
            ctx.keeps.append({"type": "object_reference:object_same", "desc": f"The {noun} from image {n}, with its exact design, colour and material."})
            continue
        verb = m.group("verb").lower()
        where = (m.group("where") or "").strip()
        nl = noun.lower()
        if re.search(r"\b(" + STYLE_WORDS + r")\b$", nl):
            continue
        if verb in ("holding", "holds", "hold", "carrying", "carries") or (HELD_RE.search(nl) and not re.search(ACCESSORY, nl)):
            side = re.search(r"\b(left|right)\b", where + " " + text[m.end():m.end() + 30], re.I)
            hand = f"{side.group(1).lower()} hand" if side else "right hand"
            ctx.changes.append({"type": "object_reference:object_move",
                                "desc": f"Place the {noun} from image {n} in the {hand} of {subj.ref()}, held naturally at chest height, "
                                        f"with the exact shape, colour and material it has in image {n}."})
            ctx.changed_attrs.add("arms")
            ctx.summary.append(f"holding the {noun} from image {n}")
            ctx.keeps.append({"type": "object_reference:object_same", "desc": f"The {noun} from image {n}, with its exact design, colour and material."})
            ctx.note("L4", f"multi-ref: hold {noun} from image {n}")
        elif re.search(r"\b(" + PLACE_WORDS + r")\b", nl) or PLACE_RE.search(nl) or verb in ("inside", "standing in", "sitting in", "sitting on", "at", "into", "onto"):
            ctx.changes.append({"type": "background_variation",
                                "desc": f"Place {subj.ref()} in the {noun} from image {n}, replacing the original background with the {noun} "
                                        f"from image {n} seen from a matching camera height, and stand {subj.pos} feet on its floor."})
            ctx.changed_attrs.add("bg")
            ctx.summary.append(f"in the {noun} from image {n}")
            ctx.keeps.append({"type": "background_reference", "desc": f"The {noun} from image {n}, with its architecture, surfaces, colours and light."})
            ctx.note("L4", f"multi-ref: place in {noun} from image {n}")
        elif not where and sense.default_spot(nl):
            sd_, sp_ = sense.default_spot(nl)
            h_accessory(text, f"{noun} from image {n}", sd_, sp_, subj, ctx)
        elif re.search(r"\b(" + ACCESSORY + r")\b", nl) or CLOTH_RE.search(nl) or verb in ("wearing", "wears", "wear", "dressed in", "put on"):
            body = where.replace("on ", "on the ", 1).replace(" her ", " ").replace(" his ", " ").replace(" their ", " ") if where else ""
            body = re.sub(r"on the\s+(?:her|his|their)\s+", "on the ", body)
            spot = (f" {body} of {subj.ref()}" if body else f" on {subj.ref()}")
            ctx.changes.append({"type": "character_reference:character_modify",
                                "desc": f"Put the {noun} from image {n}{spot}, with its exact design, colour, material and details from image {n}, "
                                        f"sized and fitted to {subj.pos} body."})
            ctx.changed_attrs.add("outfit" if CLOTH_RE.search(nl) else "accessory")
            if CLOTH_RE.search(nl):
                ctx.changed_attrs.add("outfit")
            ctx.summary.append(f"wearing the {noun} from image {n}" + (f" {body}" if body else ""))
            ctx.keeps.append({"type": "object_reference:object_same", "desc": f"The {noun} from image {n}, with its exact design, colour and material."})
            ctx.note("L4", f"multi-ref: wear {noun} from image {n} {body}")
        else:
            continue
        consume(m)
    # remove consumed spans, keep the rest for the normal layers
    for a, b in sorted(used, reverse=True):
        out = out[:a] + " " + out[b:]
    out = re.sub(r"\b(?:a\s+)?(?:photo|photograph|picture|image)\s+of\s+", "", out, flags=re.I)
    out = re.sub(r"\b(?:the\s+)?(?:exact\s+|same\s+)?(?:woman|man|person|girl|guy|lady)\s+from\s+image\s*1\b", " the woman ", out, flags=re.I) if False else re.sub(r"\b(?:the\s+)?(?:exact\s+|same\s+)(?=(?:woman|man|person|girl|guy|lady)\s+from\s+image\s*1\b)", "the ", out, flags=re.I)
    out = re.sub(r"\b(?:standing|sitting|posing)\s*(?=[,.]|$)", " ", out, flags=re.I)
    out = re.sub(r"\s+", " ", out).strip(" ,.")
    return out


def snapback_advice(ctx):
    """Official snapback reverts pixels that changed by less than ~15/255: fine for local swaps, risky when
    limbs move (the old arm can be restored -> duplicated limbs) and pointless for whole-image changes."""
    a = ctx.changed_attrs
    risky = a & {"arms", "pose", "bg", "style", "light", "weather", "identity", "body", "framing"}
    if risky:
        return False, "OFF (" + ", ".join(sorted(risky)) + " change: snapback could restore old pixels, e.g. a ghost arm)"
    return True, "ON (local change: unchanged pixels are restored exactly)"


def build(prompt, subject="auto", keep_extra="", n_refs=1, vision=None, mode="precise"):
    """Returns (caption_or_passthrough, reasoning, is_json, snapback_ok)."""
    raw = (prompt or "").strip()
    import copy
    ctx = Ctx(copy.deepcopy(vision) if vision else None, max(1, int(n_refs or 1)))
    ctx.mode, ctx.raw = mode, raw
    build.last_moved_hands, build.last_removed_people, build.last_subject_index, build.last_targets = [], [], -1, []
    build.last_outfit = None
    if not raw:
        return "", "[L0] empty prompt", False, True
    if raw.lstrip().startswith("{"):
        return raw, "[L0] prompt is already JSON: passed through unchanged", False, True
    if AGE_RE.search(raw):
        return raw, ("[L0] age-lowering wording found: the node does not expand it. "
                     "Your text is passed through unchanged, exactly as it would be without the node."), False, True
    text, quotes = normalise(raw)
    ctx.note("L1", f"normalised: {text}")
    if mode != "box":
        text = untangle.words(text)
        if not re.search(r"\bimage\s*[2-9]", text, re.I):
            text = untangle.split(text)
        ctx.note("L1", f"one idea per sentence: {text}")
        whole = text
        text, ctx.shot, ctx.stands = reframe.take(text)
        if not text and ctx.shot:
            text = "photo"  # nothing but the framing was asked for
    _given_refs = ctx.n_refs
    for n in IMG_RE.findall(text):
        ctx.n_refs = max(ctx.n_refs, int(n))
    if mode == "box" and ctx.v.get("people"):
        for p in ctx.v["people"]:
            p["position"] = None  # a box crop changes the framing: frame positions would be wrong
    enabled_refs = _given_refs
    who_text = whole if mode != "box" and ctx.shot and not re.search(r"\b(?:she|he|they|her|his|him|their|woman|man|girl|guy|lady|person)\b", text, re.I) else text
    subj = find_subject(who_text, subject, ctx)  # "show his full body": the only clue went with the framing words
    attach_person(subj, ctx)
    subject_person = subj.person
    if ctx.shot:
        subj.person = None  # where her hands and head are now doesn't matter in a new photo
    text, implied = sense.expand_actions(text, subj.g)
    t2 = sense.split_two_holds(text, L.HELD.keys())
    if t2 != text:
        implied.append("two things held: one in each hand")
        text = t2
    for n_ in implied:
        ctx.note("L1", "common sense: " + n_)
    if mode == "box" and subj.person:
        subj.person = dict(subj.person)
    if ctx.n_refs > 1 or mode == "multi":
        text = refs_prepass(text, subj, ctx)
        ctx.note("L4", f"multi-ref text left for the other layers: '{text}'")
    clauses = split_clauses(text)
    ctx.note("L2", f"{len(clauses)} clause(s): " + " | ".join(clauses))
    keep_items = []
    interpret(clauses, subj, ctx, quotes, keep_items)
    if mode != "box":  # nothing asked for may vanish without a trace
        written = " ".join(e["desc"] for e in ctx.changes + ctx.style_changes) + " " + " ".join(ctx.summary)
        for c in clauses:
            if untangle.lost(c, written) and not re.match(r"^(?:keep|maintain|preserve|leave|do ?n.?o?t|without|only|just|nothing)\b", c, re.I):
                ctx.note("L4", f"NOT UNDERSTOOD, try other words: '{c}'")
    for it in re.split(r"[,\n]", keep_extra or ""):
        if it.strip():
            keep_items.append(it.strip())
    build_keeps(subj, ctx, keep_items)
    for lst in (ctx.changes, ctx.keeps, ctx.style_changes, ctx.style_keeps):
        for e in lst:
            d = e["desc"]
            if mode == "box":
                d = re.sub(r",?\s*in the (?:None|[\w-]+) of the frame", "", d) if "None" in d or mode == "box" else d
            e["desc"] = _no_or(re.sub(r"\s+", " ", d).replace(" ,", ",").replace("..", "."))
    # de-duplicate keeps
    seen, keeps = set(), []
    for e in ctx.keeps:
        if e["desc"] not in seen:
            seen.add(e["desc"])
            keeps.append(e)
    caption = {"instruction_caption": {
        "high_level_instruction": high_level(subj, ctx),
        "content_change_instructions": ctx.changes,
        "content_that_stay_the_same": keeps,
        "style_change_instructions": ctx.style_changes,
        "style_that_stay_the_same": ctx.style_keeps,
    }}
    for n_ in sense.audit(caption, ctx, raw, subj, PEOPLE_RE, OTHER_RE, enabled_refs):
        ctx.note("L7 clash check", n_)
    issues = lint(caption, ctx)
    ctx.note("L8", "verifier: OK" if not issues else "verifier issues: " + "; ".join(issues))
    snap, why = snapback_advice(ctx)
    ctx.note("L8", "snapback advice: " + why)
    build.last_moved_hands = list(dict.fromkeys(ctx.moved_hands))
    lockable = bool(ctx.changes) and not ctx.shot and not ctx.style_changes and all(id(e) in ctx.area_ids for e in ctx.changes)
    build.last_targets = list(ctx.edit_targets) if lockable else []
    build.last_outfit = ctx.outfit_text
    ctx.note("L8", "lock untouched areas: " + ("YES, only " + ", ".join(f"{s_ + ' ' if s_ else ''}{k_}" for s_, k_ in ctx.edit_targets) + " may change" if lockable
                                               else "no (this edit changes areas the pose model can't outline, so the whole image stays editable)"))
    build.last_removed_people = list(ctx.removed_people)
    build.last_subject_index = (ctx.v.get("people") or []).index(subject_person) if any(subject_person is p for p in ctx.v.get("people") or []) else -1
    return json.dumps(caption, ensure_ascii=False, separators=(",", ":")), "\n".join(ctx.log), True, snap
