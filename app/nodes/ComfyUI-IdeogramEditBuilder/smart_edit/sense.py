"""Common sense + clash check for Smart Edit. No LLM: tables and rules.

1. IMPLIED ACTIONS  - what an action physically needs, so short prompts come out complete:
   "she is drinking"      -> a drink in one hand, raised to her lips
   "she's on the phone"   -> a smartphone held to her ear
   "taking a selfie"      -> phone held up at arm's length, looking at the screen
   ... (see ACTIONS)
2. MORE OBJECTS + NATURAL HEIGHTS - where each held thing naturally sits (umbrella above the head, mic at the mouth...)
3. AUDIT - looks at the finished caption and repairs anything that clashes or that nobody asked for:
   wrong entry types (an object treated as a person), unprompted entries, keep lines that contradict a change,
   one hand given two objects, removed things mentioned again, images referenced but switched off, broken wording.
"""
import re

# ------------------------------------------------------------------ 1. extra held objects: (look, grip, hands)
MORE_HELD = {
    "water bottle": ("a clear plastic water bottle", "fingers wrapped around the bottle", 1),
    "bottle of water": ("a clear plastic bottle of water", "fingers wrapped around the bottle", 1),
    "soda": ("a red soda can", "fingers wrapped around the can", 1),
    "latte": ("a tall glass of latte with a layer of milk foam", "fingers wrapped around the glass", 1),
    "smoothie": ("a tall clear cup of pink smoothie with a straw", "fingers wrapped around the cup", 1),
    "milkshake": ("a tall glass of vanilla milkshake with a straw", "fingers wrapped around the glass", 1),
    "takeaway coffee": ("a white paper takeaway coffee cup with a black lid", "fingers wrapped around the cup", 1),
    "coffee to go": ("a white paper takeaway coffee cup with a black lid", "fingers wrapped around the cup", 1),
    "wine bottle": ("a dark green glass bottle of red wine", "fingers wrapped around the neck of the bottle", 1),
    "beer bottle": ("a brown glass beer bottle", "fingers wrapped around the bottle", 1),
    "shot": ("a small shot glass of clear liquor", "held between her fingers and thumb", 1),
    "burger": ("a burger in a sesame bun", "held in both hands", 2),
    "hot dog": ("a hot dog in a soft bun", "held in one hand", 1),
    "donut": ("a pink glazed donut with sprinkles", "held lightly between her fingers and thumb", 1),
    "doughnut": ("a pink glazed doughnut with sprinkles", "held lightly between her fingers and thumb", 1),
    "cupcake": ("a cupcake with white frosting", "held in her palm", 1),
    "slice of cake": ("a slice of chocolate cake on a small white plate", "plate held in her palm", 1),
    "cake": ("a slice of chocolate cake on a small white plate", "plate held in her palm", 1),
    "fries": ("a red carton of french fries", "fingers around the carton", 1),
    "popsicle": ("an orange popsicle on a wooden stick", "stick held between her fingers", 1),
    "lollipop": ("a round red lollipop", "stick held between her fingers", 1),
    "chopsticks": ("a pair of wooden chopsticks", "held between her fingers", 1),
    "fork": ("a silver fork", "held between her fingers", 1),
    "spoon": ("a silver spoon", "held between her fingers", 1),
    "bowl": ("a white ceramic bowl", "held in both hands", 2),
    "plate": ("a white ceramic plate", "held in both hands", 2),
    "tray": ("a round silver serving tray", "held flat on one palm at shoulder height", 1),
    "toothbrush": ("a white toothbrush", "held between her fingers", 1),
    "hairbrush": ("a black paddle hairbrush", "fingers wrapped around the handle", 1),
    "comb": ("a black comb", "held between her fingers", 1),
    "lipstick": ("a red lipstick in a gold tube", "held between her fingers and thumb", 1),
    "mirror": ("a small round hand mirror", "fingers wrapped around the handle, the mirror facing her", 1),
    "makeup brush": ("a soft makeup brush", "held between her fingers", 1),
    "remote": ("a black TV remote", "held in her palm", 1),
    "controller": ("a black game controller", "held in both hands, thumbs on the buttons", 2),
    "pencil": ("a yellow pencil", "held between her fingers as if writing", 1),
    "notebook": ("a black notebook", "held open in one hand", 1),
    "sketchbook": ("a sketchbook", "held open on her forearm", 1),
    "paintbrush": ("a thin paintbrush", "held between her fingers", 1),
    "violin": ("a dark wood violin", "tucked under her chin, bow in the other hand", 2),
    "ukulele": ("a small wooden ukulele", "held across her body, one hand on the neck", 2),
    "tennis racket": ("a tennis racket", "fingers wrapped around the grip", 1),
    "basketball": ("an orange basketball", "held against her hip", 1),
    "football": ("a classic football with black and white panels", "held against her hip", 1),
    "skateboard": ("a skateboard", "held by one end at her side", 1),
    "surfboard": ("a white surfboard", "held under one arm", 1),
    "yoga mat": ("a rolled purple yoga mat", "held under one arm", 1),
    "leash": ("a red dog leash", "loop held in her hand", 1),
    "balloon": ("a red balloon on a string", "string held in her hand", 1),
    "candle": ("a lit white candle", "held in her palm", 1),
    "lantern": ("a small metal lantern", "handle held in her hand", 1),
    "flashlight": ("a black flashlight", "fingers wrapped around it, beam pointing forward", 1),
    "torch": ("a black flashlight", "fingers wrapped around it, beam pointing forward", 1),
    "map": ("an unfolded paper map", "held open in both hands", 2),
    "ticket": ("a paper ticket", "held between her fingers", 1),
    "passport": ("a dark red passport", "held in her hand", 1),
    "gift": ("a small gift box wrapped in red paper with a ribbon", "held in both hands", 2),
    "present": ("a small gift box wrapped in red paper with a ribbon", "held in both hands", 2),
    "shopping bags": ("two paper shopping bags", "handles held in one hand at her side", 1),
    "rose": ("a single red rose", "stem held between her fingers", 1),
    "fan": ("a folding paper hand fan", "held open in one hand", 1),
    "binoculars": ("a pair of black binoculars", "held to her eyes with both hands", 2),
    "headphones": ("a pair of over-ear headphones", "held in one hand", 1),
    "glass of champagne": ("a champagne flute of sparkling champagne", "fingers around the stem", 1),
    "cocktail glass": ("a cocktail glass with a garnish", "fingers around the stem", 1),
    "coconut": ("a fresh coconut with a straw", "held in her palm", 1),
    "drink": ("a tall clear glass of iced drink", "fingers wrapped around the glass", 1),
}

# objects whose natural position is not chest height (regex on the object or clause -> where the hand goes)
NATURAL_HEIGHT = [
    (r"\bumbrella\b", "just above {p} shoulder, the canopy over {p} head"),
    (r"\b(?:microphone|mic)\b", "{p} mouth"),
    (r"\bbinoculars\b", "{p} eyes"),
    (r"\bcamera\b(?=.*\b(?:taking|takes|photo|picture|shoot))|\btaking (?:a )?(?:photo|picture)\b", "{p} eye level, looking through the camera"),
    (r"\b(?:on|to|at|against) (?:her|his|their) ear\b|\bon the phone\b|\bphone call\b|\bcalling\b", "{p} ear"),
    (r"\bselfie\b|\barm'?s length\b", "arm's length in front of {p} face"),
    (r"\b(?:lipstick|toothbrush)\b", "{p} lips"),
    (r"\b(?:hairbrush|comb)\b", "{p} hair"),
    (r"\b(?:violin)\b", "{p} chin"),
    (r"\b(?:cheers|toast|toasting|raises? (?:her|his|their) glass)\b", "shoulder height"),
    (r"\b(?:surfboard|yoga mat|skateboard|leash|shopping bags|balloon)\b", "{p} side"),
]

# ------------------------------------------------------------------ 2. implied actions (rewritten into clauses the engine already reads)
# Each: (regex on the clause, replacement). {0} = whole match. Order matters: most specific first.
ACTIONS = [
    # drinking / sipping with no drink named
    (r"\b(?:is\s+)?(?:drinking|sipping|having a drink|having a sip)\b(?!\s+(?:a|an|the|some|her|his|their|from|on|of|it|this|that|[a-z]+\s+(?:juice|water|wine|coffee|tea|beer)))(?=\s*(?:[,.]|$|\band\b))",
     "is drinking a cold drink"),
    (r"\b(?:drinking|sipping)\s+from\s+(?:a|an|the|her|his)\s+", "drinking a "),
    (r"\b(?:is\s+)?(?:having|enjoying)\s+(a|an|some)\s+((?:glass|cup|mug|bottle|can|pint|flute) of \w+|coffee|tea|beer|wine|cocktail|latte|smoothie|drink|milkshake|juice)\b", r"is drinking \1 \2"),
    (r"\b(?:is\s+)?(?:having|enjoying)\s+(a|an|some)\s+(sandwich|burger|pizza|slice of pizza|donut|doughnut|ice cream|croissant|cupcake|hot dog|apple|banana)\b", r"is eating \1 \2"),
    # 'holding X and eating it' -> eating X
    (r"\b(?:is\s+)?(?:holding|holds)\s+((?:a|an|the|some|her|his)\s+[\w ]+?)\s+and\s+(eating|drinking|sipping|smoking|reading|playing|using)\s+(?:it|them|from it)\b", r"is \2 \1"),
    # looks, not holds
    (r"\b(?:give|gave)\s+(her|him|them)\s+(?:a\s+)?(blonde|blond|black|brown|red|ginger|pink|blue|green|purple|silver|grey|gray|white|platinum|auburn)\s+hair\b", r"make \1 hair \2"),
    (r"\b(?:give|gave)\s+(her|him|them)\s+(?:a\s+)?(?:big\s+|warm\s+|little\s+)?smile\b", r"make \1 smile"),
    (r"\b(?:give|gave)\s+(her|him|them)\s+(red|black|pink|white|nude|french|gold|silver|blue)\s+nails\b", r"make \1 nails \2"),
    # eating with no food named
    (r"\b(?:is\s+)?(?:eating|snacking|having a bite|taking a bite)\b(?!\s+(?:a|an|the|some|her|his|their|from|of|it|this|that|[a-z]+))(?=\s*(?:[,.]|$|\band\b))",
     "is eating a sandwich"),
    (r"\b(?:taking a bite (?:of|out of)|biting into)\s+(?:a|an|the|her|his)?\s*", "eating a "),
    # smoking / vaping with nothing named
    (r"\b(?:is\s+)?smoking\b(?!\s+(?:a|an|the|some|her|his|their))(?=\s*(?:[,.]|$|\band\b))", "is smoking a cigarette"),
    (r"\b(?:is\s+)?vaping\b(?!\s+(?:a|an|the))(?=\s*(?:[,.]|$|\band\b))", "is smoking a vape"),
    # phone use
    (r"\b(?:is\s+)?(?:on the phone|talking on (?:the|her|his|a) phone|making a (?:phone )?call|calling someone|answering (?:the|her|his) phone)\b",
     "is holding a smartphone to her ear, on the phone"),
    (r"\b(?:is\s+)?(?:texting|scrolling (?:on |through )?(?:her|his|the|a) phone|looking at (?:her|his|the|a) phone|on (?:her|his) phone|checking (?:her|his) phone)\b",
     "is holding a smartphone, looking down at the screen"),
    (r"\b(?:is\s+)?(?:taking|takes)\s+a\s+selfie\b", "is holding a smartphone at arm's length for a selfie, looking at the screen"),
    (r"\b(?:is\s+)?(?:taking|takes)\s+(?:a\s+)?(?:photo|picture|photograph)s?\b(?!\s+of\s+(?:her|him|them)self)", "is holding a camera, taking a photo"),
    # reading / writing / working
    (r"\b(?:is\s+)?reading\b(?!\s+(?:a|an|the|some|her|his|their|it|this|that|[a-z]+))(?=\s*(?:[,.]|$|\band\b))", "is reading a book"),
    (r"\b(?:is\s+)?writing\b(?!\s+(?:on|in)\s)(?=\s*(?:[,.]|$|\band\b))|\b(?:is\s+)?writing (?:in|on) (?:a|her|his) (?:notebook|diary|journal|notepad)\b",
     "is holding a pen, writing in a notebook"),
    (r"\b(?:is\s+)?(?:typing|working) on (?:a|her|his|the) laptop\b|\b(?:is\s+)?using (?:a|her|his|the) laptop\b", "is holding a laptop, typing on it"),
    (r"\b(?:is\s+)?(?:playing|plays)\s+(?:the\s+|a\s+|her\s+|his\s+)?(guitar|violin|ukulele)\b", r"is holding a \1, playing it"),
    (r"\b(?:is\s+)?(?:playing|plays)\s+(?:video\s*games|a game|games)\b", "is holding a controller, playing a video game"),
    (r"\b(?:is\s+)?singing\b(?!\s+(?:to|along))(?=\s*(?:[,.]|$|\band\b|into))", "is holding a microphone, singing"),
    # grooming
    (r"\b(?:is\s+)?(?:putting on|applying)\s+(?:her\s+|some\s+)?lipstick\b", "is holding a lipstick to her lips, applying it"),
    (r"\b(?:is\s+)?(?:brushing|combing)\s+(?:her|his|their)\s+hair\b", "is holding a hairbrush to her hair, brushing it"),
    (r"\b(?:is\s+)?brushing\s+(?:her|his|their)\s+teeth\b", "is holding a toothbrush to her lips, brushing her teeth"),
    (r"\b(?:is\s+)?(?:checking|looking at)\s+(?:her|his)self in (?:a|the) (?:hand )?mirror\b", "is holding a mirror, looking at her reflection"),
    # pets / outdoors
    (r"\b(?:is\s+)?walking\s+(?:a|the|her|his)\s+dog\b", "is holding a leash. add a small golden-brown dog on the leash standing beside her"),
    (r"\b(?:is\s+)?(?:under|sheltering under)\s+(?:an|a|the|her|his)\s+umbrella\b", "is holding an umbrella"),
    # social
    (r"\b(?:is\s+)?(?:toasting|making a toast|saying cheers|cheers)\b(?:\s+with\s+(?:a\s+glass\s+of\s+)?(champagne|wine|beer|prosecco))?", "is holding a glass of champagne, raised for a toast"),
    (r"\b(?:is\s+)?(?:listening to music|wearing headphones|has headphones on)\b", "wears a pair of over-ear headphones on her head"),
    (r"\b(?:is\s+)?(?:sleeping|asleep|napping)\b", "has her eyes closed, lying down asleep"),
]
ACTIONS = [(re.compile(a, re.I), b) for a, b in ACTIONS]


def expand_actions(text, g="f"):
    """Rewrite implied actions into explicit clauses. Returns (text, notes)."""
    pos = {"f": "her", "m": "his"}.get(g, "their")
    notes = []
    for rx, rep in ACTIONS:
        def _r(m, rep=rep):
            new = m.expand(rep) if "\\" in rep else rep
            new = re.sub(r"\bher\b", pos, new)
            notes.append(f"'{m.group(0).strip()}' implies: {new}")
            return new
        text = rx.sub(_r, text)
    return text, notes


def natural_height(obj, clause, g="f"):
    p = {"f": "her", "m": "his"}.get(g, "their")
    o = {"f": "her", "m": "him"}.get(g, "them")
    for rx, h in NATURAL_HEIGHT:
        if re.search(rx, obj + " " + clause, re.I):
            return h.format(p=p, o=o)
    return None


# ------------------------------------------------------------------ 3. audit
STOP = set("""a an the and or of in on at to from with for by her his their its she he they it is are was be been
this that these those into onto over under up down out off as so very just also some any image same exact keep
unchanged stays stay make made put place add now new old like look looks looking please only""".split())
DERIVED = re.compile(r"^(?:Reveal|Raise|Lift|Move|Keep|Lower|Relax|Bring|Show the (?:bare|uncovered)|Fill|Replace the area|From the)", re.I)
PERSON_TYPES = ("character_reference:character_modify", "character_reference:character_move", "character_add", "character_remove")
OBJECT_TYPES = ("object_reference:object_modify", "object_reference:object_move", "object_add", "object_remove")


def _words(s):
    return {w[:4] for w in re.findall(r"[a-z]{3,}", s.lower()) if w not in STOP}


def tidy(d):
    """Grammar cleanup: repeated comma phrases, doubled words, 'in the both hands'."""
    d = re.sub(r"\bin the both hands\b", "in both hands", d)
    d = re.sub(r"\bis at (just above|above)\b", r"is \1", d)
    d = re.sub(r"\b(\w+)\s+\1\b", r"\1", d)
    segs = re.split(r",\s*", d)
    kept = []
    for seg in segs:
        low = seg.strip().lower().rstrip(".")
        if len(low.split()) > 2 and any(low == x or (len(low) > 12 and low in x) for x in kept):
            continue
        kept.append(low)
        kept[-1] = low
        kept_raw.append(seg) if False else None
    out, seen = [], []
    for seg in segs:
        low = seg.strip().lower().rstrip(".")
        if len(low.split()) > 2 and any(low == x or (len(low) > 12 and low in x) for x in seen):
            continue
        seen.append(low)
        out.append(seg)
    ended = d.rstrip().endswith(".")
    d = ", ".join(x.strip() for x in out)
    if ended and not d.endswith("."):
        d += "."
    return d if d.endswith((".", "!", "?")) or not segs[-1].strip().endswith(".") else d


def audit(cap, ctx, raw, subj, people_rx, other_rx, enabled_refs=None):
    """Repair clashes in the finished caption, in place. Returns list of notes."""
    ic = cap["instruction_caption"]
    ch, keeps, sc, sk = ic["content_change_instructions"], ic["content_that_stay_the_same"], ic["style_change_instructions"], ic["style_that_stay_the_same"]
    notes = []
    prompt_words = _words(raw) | _words(" ".join(ctx.summary))

    # a) an object dressed up as a person (or the reverse)
    for e in ch:
        d = e["desc"]
        m = re.search(r"(?:Place|Add|Bring|Put)\s+the\s+(.+?)\s+from image\s*(\d+)", d)
        if e["type"] in ("character_reference:character_move", "character_add") and m and not (people_rx.search(m.group(1)) or other_rx.search(m.group(1))):
            thing, n = m.group(1), m.group(2)
            e["type"] = "object_reference:object_move" if e["type"].endswith("move") else "object_add"
            e["desc"] = re.sub(r",?\s*with (?:her|his|their) face and identity from image\s*\d+", "", d)
            e["desc"] = e["desc"].rstrip(".") + f", with the exact shape, colours and materials of the {thing} in image {n}."
            notes.append(f"'{thing}' is an object, not a person: fixed the instruction type and removed 'face and identity'")
        elif "face and identity" in d and m and not (people_rx.search(m.group(1)) or other_rx.search(m.group(1))):
            e["desc"] = re.sub(r",?\s*with (?:her|his|their) face and identity from image\s*\d+", "", d)
            notes.append("removed 'face and identity' from a non-person")

    # b) unprompted entries (nothing in them comes from your words) and junk fallbacks
    keep_ch = []
    for e in ch:
        w = _words(e["desc"]) - _words(subj.ref())
        low = e["desc"].lower()
        if any(len(x) >= 4 and x[:5] in low for x in re.findall(r"[a-z]{4,}", raw.lower()) if x not in STOP) or \
                (e["type"] == "object_add" and re.search(r"\bin (?:the (?:left|right) hand|both hands) of\b", e["desc"])):
            w = w | {"__ok__"}
            prompt_words = prompt_words | {"__ok__"}
        if e["type"] == "general_edits" and len(w) < 3:
            notes.append(f"dropped a fragment that was not an instruction: '{e['desc']}'")
            continue
        if not (w & prompt_words) and not DERIVED.match(e["desc"]):
            notes.append(f"dropped an instruction you did not ask for: '{e['desc'][:80]}'")
            continue
        if re.search(r"^Show (?:the )?\w+ from image \d+ (?:around|on|in|at) (?:her|his|their)\b", e["desc"]):
            notes.append(f"dropped a broken leftover: '{e['desc']}'")
            continue
        keep_ch.append(e)
    ch[:] = keep_ch

    # c) one hand given two objects -> second object to the free hand
    by_hand = {}
    for e in ch:
        m = re.search(r"\bin the (left|right) hand of\b", e["desc"])
        if e["type"] == "object_add" and m:
            by_hand.setdefault(m.group(1), []).append(e)
    for side, lst in by_hand.items():
        other = "left" if side == "right" else "right"
        if len(lst) > 1 and other not in by_hand:
            e = lst[1]
            obj = re.search(r"Add (?:a|an|the)?\s*(.+?) in the", e["desc"])
            e["desc"] = e["desc"].replace(f"in the {side} hand", f"in the {other} hand")
            notes.append(f"two objects in the {side} hand: moved the second ({obj.group(1) if obj else 'object'}) to the {other} hand")
            break

    # c2) a hand that moves can't also be kept where it was
    moved = set(getattr(ctx, "moved_hands", []))
    if moved:
        before = len(keeps)
        keeps[:] = [e for e in keeps if not (re.match(r"^The (left|right) hand of", e["desc"]) and re.match(r"^The (left|right)", e["desc"]).group(1) in moved)]
        if len(keeps) < before:
            notes.append("dropped a 'keep this hand' line for a hand that moves")
        if {"left", "right"} <= moved:
            for e in ch:
                new = re.sub(r"\s*(?:She|He|They) (?:has|have) exactly two hands: the raised \w+ hand holding [^.]*? and the \w+ hand, which stays [^.]*\.",
                             " Each hand holds one object; exactly two hands.", e["desc"])
                if new != e["desc"]:
                    e["desc"] = new
                    notes.append("both hands are busy: removed 'the other hand stays where it is'")

    # d) keep lines that contradict a change
    changed = " ".join(e["desc"] for e in ch).lower()
    style_changed = " ".join(e["desc"] for e in sc).lower()
    fixes = [
        (r"\b(outfit|dress|top|shirt|jacket|coat|skirt|trousers|jeans|clothes|clothing|bikini|swimsuit)\b.*\b(change|dress|put|wear)|\b(?:change|dress)\b.*\boutfit\b",
         [r",?\s*(?:her|his|their) outfit(?:, with the [^,]+?(?: and [^,]+?)?)?(?=[,.]| and )"], "outfit"),
        (r"\bhair\b", [r",?\s*(?:her|his|their)? ?hairstyle"], "hair"),
        (r"\b(?:smil|laugh|frown|expression|wink|pout|surprised|angry|sad)\w*", [r",?\s*(?:and )?(?:her|his|their) expression"], "expression"),
    ]
    for when, pats, what in fixes:
        if re.search(when, changed):
            for e in keeps:
                if e["type"] == "character_reference:character_same" and e["desc"].startswith(subj.ref().capitalize()[:12]) or e["desc"].lower().startswith(subj.ref()):
                    new = e["desc"]
                    for p in pats:
                        new = re.sub(p, "", new, flags=re.I)
                    if new != e["desc"]:
                        e["desc"] = new.replace(" ,", ",").replace(",.", ".")
                        notes.append(f"keep line no longer locks the {what} (you are changing it)")
    if re.search(r"\b(?:raise|lift|move|bring)\b.*\b(?:arm|hand)", changed):
        for e in keeps:
            if re.search(r"\b(?:her|his|their) pose\b", e["desc"]) and "apart from" not in e["desc"]:
                e["desc"] = re.sub(r"\b((?:her|his|their) pose)\b", r"\1 apart from the arm that moves", e["desc"], count=1)
                notes.append("keep line now lets the moving arm move")
    if any(e["type"] == "background_variation" for e in ch):
        before = len(keeps)
        keeps[:] = [e for e in keeps if not (e["type"] == "background_reference" and "image 1" in e["desc"])]
        if len(keeps) < before:
            notes.append("removed 'keep the background' (you are changing it)")
    if re.search(r"\blight|lighting|sunset|golden hour|night|neon|candle", style_changed):
        for e in sk:
            if re.search(r"\blight\b", e["desc"]) and e["type"] == "style_reference":
                e["desc"] = re.sub(r"(?:The )?[\w ,-]*?light, ", "The ", e["desc"], count=1)
                notes.append("style keep no longer locks the light (you are changing it)")

    # e) removed things must not appear in keeps / other instructions
    for gone in ctx.removed:
        g = re.escape(gone.lower())
        before = len(keeps)
        keeps[:] = [e for e in keeps if not re.search(r"\b" + g + r"\b", e["desc"].lower())]
        if len(keeps) < before:
            notes.append(f"'{gone}' is being removed: dropped it from the keep list")

    # f) references to images that are switched off
    if enabled_refs:
        mentioned = {int(n) for n in re.findall(r"\bimage\s*(\d+)", raw, re.I)}
        off = sorted(n for n in mentioned if n > enabled_refs)
        if off:
            notes.append("WARNING: your prompt uses image " + ", ".join(map(str, off)) +
                         f" but only {enabled_refs} image(s) go into the edit. Turn on 'Use image {off[0]}' or the model can't see it.")

    # g) broken high-level wording
    hl = ic["high_level_instruction"]
    if re.search(r"\b(?:a|an)\s+(?:up|next|the|on|in|with|a|an|her|his)\b|\b(\w+) \1\b", hl, re.I):
        good = [s for s in ctx.summary if not re.search(r"\b(?:a|an)\s+(?:up|next|the|on|in|with)\b", s, re.I)]
        ic["high_level_instruction"] = f"The same {subj.noun} from image {subj.image}" + (", " + ", ".join(good) if good else "") + "."
        notes.append("rewrote a broken summary line")

    # h) tidy wording + de-duplicate
    for lst in (ch, keeps, sc, sk):
        for e in lst:
            e["desc"] = tidy(e["desc"])
    ic["high_level_instruction"] = re.sub(r",\s*with (?:her|him|them)\s*\.", ".", tidy(ic["high_level_instruction"]))
    for lst in (ch, keeps, sc, sk):
        seen, out = set(), []
        for e in lst:
            k = (e["type"], e["desc"].lower())
            if k not in seen:
                seen.add(k)
                out.append(e)
        lst[:] = out
    return notes


DEFAULT_SPOT = [  # (item regex, side, body spot) for worn things with no place named
    (r"\b(?:sunglasses|glasses|spectacles|goggles)\b", None, "face"),
    (r"\b(?:hat|cap|beanie|crown|tiara|beret|headband|headphones|helmet)\b", None, "head"),
    (r"\b(?:earrings?|studs|hoops)\b", None, "ears"),
    (r"\b(?:necklace|chain|pendant|choker|scarf)\b", None, "neck"),
    (r"\b(?:watch|bracelet|bangle)\b", "left", "wrist"),
    (r"\bring\b", "left", "ring finger"),
    (r"\bbelt\b", None, "waist"),
    (r"\b(?:bag|handbag|purse|backpack)\b", None, "shoulder"),
    (r"\b(?:shoes|sneakers|trainers|boots|heels|sandals)\b", None, "feet"),
]


def default_spot(noun):
    for rx, side, spot in DEFAULT_SPOT:
        if re.search(rx, noun, re.I):
            return side, spot
    return None


def split_two_holds(text, held_keys):
    """'holding a coffee and a phone' -> two holds (one per hand)."""
    keys = sorted(held_keys, key=len, reverse=True)
    rx = re.compile(r"\b(holding|holds|carrying)\s+((?:a|an|the|some)\s+[\w ]+?)\s+and\s+((?:a|an|the|some)\s+[\w ]+?)(?=[,.]|$)", re.I)

    def has(x):
        return any(re.search(r"\b" + re.escape(k) + r"\b", x, re.I) for k in keys)

    def r(m):
        if has(m.group(2)) and has(m.group(3)):
            return f"{m.group(1)} {m.group(2)}. she is {m.group(1)} {m.group(3)}"
        return m.group(0)
    return rx.sub(r, text)
