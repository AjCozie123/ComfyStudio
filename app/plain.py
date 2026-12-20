"""Plain words -> what they mean, for every engine. No language model: instant, no VRAM.

  read(text, n_images, mode)  what the words ask for: actions, pose, framing, place, clothes, removals ... and which
                              parts of the picture are therefore free to change
  edit_notes / new_notes      the few sentences a model needs to get it right (consequences, then what stays)
  video_text / sounds / music the same for moving pictures

The user's own words always go first and are never replaced by a guess. Notes only state what the words already imply
(a drink goes to the mouth, a new pose moves the head, a full-body shot needs a new framing), and the "stays the same"
line never names something the words are changing. A long, detailed prompt gets no notes at all.
"""
from __future__ import annotations

import re

import craft as CRAFT

LONG = 90          # words: from here on the user has described it themselves

# ------------------------------------------------------------------ tidy: typing and dictation slips
_FIX = [
    (r"\bteh\b|\bhte\b", "the"), (r"\bwearign\b|\bwaering\b", "wearing"), (r"\bholdign\b|\bhodling\b", "holding"),
    (r"\bback ?rou?nd\b|\bbackgroud\b|\bbackgorund\b", "background"), (r"\bphotograhp\b|\bphotgraph\b", "photograph"),
    (r"\bwomna\b|\bwoamn\b", "woman"), (r"\bgril\b", "girl"), (r"\bsittign\b|\bsiting\b", "sitting"), (r"\bstandign\b", "standing"),
    (r"\blokking\b|\blookign\b", "looking"), (r"\bcamra\b|\bcamara\b", "camera"), (r"\bpciture\b|\bpictrue\b", "picture"),
    (r"\bremvoe\b|\breomve\b", "remove"), (r"\bchagne\b|\bcahnge\b", "change"), (r"\brealisitc\b|\brealstic\b", "realistic"),
    (r"\bwhilst\b", "while"), (r"\bdont\b", "don't"), (r"\bdoesnt\b", "doesn't"), (r"\bshes\b(?= \w)", "she is"), (r"\bthats\b", "that is"), (r"\bits(?= (?:just|like|a|an|raining|snowing|night|day|dark|sunny|winter|summer|so|very|really|not|all|in|on|at)\b)", "it's"), (r"\b(?:can|could) you (?=(?:make|put|add|remove|change|give|take|turn)\b)", ""),
    (r"\b(she|he)['’]s(?= (?:\w+ing|sat|stood|on|in|at|now|wearing)\b)", r"\1 is"), (r"\bthey['’]re\b", "they are"),
    # British "is stood / is sat" reads as a finished action to the models
    (r"\b(is|are|be|was|were)\s+((?:now|also|both)\s+)?stood\b", r"\1 \2standing"), (r"\b(is|are|be|was|were)\s+((?:now|also|both)\s+)?sat\b", r"\1 \2sitting"),
    (r"\b(is|are|be)\s+((?:now|also|both)\s+)?(?:knelt|kneeled)\b", r"\1 \2kneeling"), (r"\b(is|are|be)\s+((?:now|also|both)\s+)?(?:laid|laying)\b", r"\1 \2lying"),
    (r"\b((?:same |a |the )(?:(?:young|old|same) )?(?:person|woman|man|girl|boy|guy|lady|couple)) (sat|stood)(?= (?:in|on|at|by|next|outside|inside|under|near|behind|beside|with)\b)", lambda m: m.group(1) + (" sitting" if m.group(2).lower() == "sat" else " standing")),
    (r"\bpeople (?:sat|stood)\b(?= (?:down|up|on|in|at|around|next|looking|facing))", lambda m: "people " + ("sitting" if "sat" in m.group(0).lower() else "standing")),
    (r"\b(?:camera|front) viewer\b", "camera"), (r"\bfacing to(?:wards)? (?:the )?camera\b", "facing the camera"),
    (r"\bfront[- ]facing(?: the)? camera\b", "facing the camera"), (r"\bback[- ]facing(?: the)? camera\b", "back facing"), (r"\blooking (?:directly |straight )?(?:into |at |towards? )(?:the )?camera viewer\b", "looking at the camera"),
    (r"\b(a)(?= (?!(?:and|are|at|as|in|is|it|if|of|on|or|one|once|out|up|us|under|over|ouija|eu\w+|ewe|uni(?:t|q|f|v|c|o)\w*|us(?:e|u|a|ed)\w*|ut(?:e|i)\w*|ufo)\b)[aeiou][a-z]+)", "an"),
    (r"^\s*(?:what|how about|imagine) if (she|he|the (?:wo)?man) (?:was|were|is)\b", r"\1 is"), (r"^\s*(?:what|how about|imagine) if they (?:was|were|are)\b", "they are"),
    (r"\ban(?= (?:red|blue|green|black|white|brown|pink|purple|yellow|grey|gray|gold|silver|man|woman|dog|cat|cup|glass|table|chair|book|big|small|tall)\b)", "a"),
    (r"\b(is|are|the|a|an|her|his|and|with|in|on|to)\s+\1\b", r"\1"),
    (r"[ \t]{2,}", " "), (r"\s+([,.;!?])(?=\s|$)", r"\1"),
]
_FIX = [(re.compile(a, re.I), b) for a, b in _FIX]
_QUOTED = re.compile(r"[\"“][^\"“”]{1,200}[\"”]|<d>.*?</d>", re.S)
_ORD = {"first": 1, "second": 2, "third": 3, "fourth": 4}
_PIC_WORDS = re.compile(r"(?<![<\w@])@?(?:(?:the )?(?P<o>first|second|third|fourth) (?:picture|image|photo|pic|img)|"
                        r"(?:picture|image|photo|pic|img|ref(?:erence)?)\s*(?:number |no\.? ?|#)?(?P<n>[1-9]|one|two|three|four))(?![\w>])", re.I)
_NUMW = {"one": 1, "two": 2, "three": 3, "four": 4}
_ASK = re.compile(r"^\s*(?:please\s+|can you\s+|could you\s+|i want (?:you to\s+)?|i(?:'d| would) like (?:you to\s+)?)*"
                  r"(?:(?:generate|create|make|draw|give|show)(?:\s+me)?\s+)?(?:an?|the)\s+(image|picture|photo|photograph|video|clip)\s+(?:of|showing|where|with)\s+", re.I)
_SUBJ = r"(?:she|he|they|the (?:wo)?man|the (?:girl|boy|guy|lady|person|couple))"
# "remove the baby she is holding a coffee": a new idea starts where a person gets a verb WITH its own object
_RUNON = re.compile(r"(?<=[a-z0-9>\"'])\s+(?=" + _SUBJ + r" (?:is|are|has|have|must|should|needs|wears?|holds?)\s+(?:now |also )?"
                    r"(?:both\s+)?(?:(?:wearing|holding|carrying|drinking|eating|reading|playing|using|hugging|kissing)\s+(?:an?|the|her|his|their|some|two|on)\b|"
                    r"(?:sitting|standing|kneeling|lying|walking|running|smiling|looking|facing|leaning|bending|bent|bald|hugging|kissing)\b|an?\s|the\s|(?:her|his|their)\s)|"
                    r"(?:her|his|their) (?:legs?|hands?|arms?|hair|eyes|feet|head) (?:is|are)\s)", re.I)
_JOIN = re.compile(r"\b(?:while|as|where|when|that|who|because|so|and|if|then|but|with|of|like|how|until|after|before|until|which|than|to|from|for|by|or)$", re.I)


def _mask(t):
    keep = []

    def f(m):
        keep.append(m.group(0))
        return "\x00%d\x00" % (len(keep) - 1)
    return _QUOTED.sub(f, t), keep


def _unmask(t, keep):
    return re.sub("\x00(\\d+)\x00", lambda m: keep[int(m.group(1))], t)


def tidy(text, n_images=0, split=True, new=False):
    """The user's words with slips fixed, picture names in one form and run-on ideas separated. Quoted text is untouched."""
    t, kept = _mask(CRAFT.quote_text((text or "").strip()))
    for rx, to in _FIX:
        t = rx.sub(to, t)
    if n_images:
        def pic(m):
            n = _ORD.get((m.group("o") or "").lower()) or _NUMW.get((m.group("n") or "").lower()) or int(m.group("n") or 0)
            return "<Picture %d>" % n if 1 <= n <= n_images else m.group(0)
        t = _PIC_WORDS.sub(pic, t)
    if new:
        t = _ASK.sub(lambda m: "" if m.group(1).lower() in ("image", "picture", "video", "clip") else "A photo of ", t) or t
        # a model without a working negative draws what "no people" names: say what IS there instead
        t = re.sub(r"[,.]?\s*(?:\b(?:and|but|with)\s+)?(?:\bthere (?:is|are|should be|must be)\s+)?\b(?:no|without(?: any)?)\s+(?:people|persons?|humans?|one|body)\b"
                   r"(?:\s+(?:is|are))?(?:\s+(?:visible|present|around|there))?(?:\s+in (?:it|(?:the )?(?:image|picture|photo|scene|shot|frame)))?(?=[,.]|\s*$|\s+(?:at|in|on|during|just|only)\b)",
                   lambda m: ". The place is empty and still" if not t[m.end():].strip() or t[m.end()] in ",." else ", empty and still,", t, flags=re.I)
        t = re.sub(r"^[\s,.]+", "", t)
    if split:
        out, at = [], 0
        for m in _RUNON.finditer(t):
            before = t[at:m.start()]
            if len(before.split()) < 2 or _JOIN.search(before) or before.rstrip()[-1:] in ",;:":
                continue
            out.append(before.rstrip())
            at = m.end()
        if out:
            out.append(t[at:])
            t = ". ".join(p if i == 0 else p[:1].upper() + p[1:] for i, p in enumerate(out))
    return _unmask(t, kept).strip()


# ------------------------------------------------------------------ who
_F = r"she|her|hers|herself|woman|girl|lady|female|mother|mum|mom|wife|girlfriend|sister|daughter|queen|bride|waitress|actress|ballerina"
_M = r"he|him|his|himself|man|guy|boy|gentleman|male|father|dad|husband|boyfriend|brother|son|king|groom|waiter"
_N = r"person|someone|model|subject|character|student|teacher|doctor|nurse|chef|police officer|soldier|astronaut|driver|singer|dancer|child|kid|toddler|teenager|portrait"
_PLURAL = re.compile(r"\b(?:they|them|their|couple|people|women|men|girls|boys|kids|children|friends|family|crowd|group|both of them|two of them|everyone|team|band)\b", re.I)
_ANY_PERSON = re.compile(r"\b(?:%s|%s|%s)\b" % (_F, _M, _N), re.I)
_ANIMAL = re.compile(r"\b(?:dolphins?|whales?|sharks?|seals?|otters?|deer|kangaroos?|goats?|lambs?|pigs?|chickens?|geese|swans?|penguins?|eagles?|parrots?|leopards?|cheetahs?|giraffes?|zebras?|camels?|donkeys?|pon(?:y|ies)|rats?|hamsters?|butterfl(?:y|ies)|bees?|dinosaurs?|snakes?|turtles?|koalas?|dogs?|pupp(?:y|ies)|cats?|kittens?|horses?|birds?|foxe?s?|bears?|lions?|tigers?|monkeys?|rabbits?|cows?|sheep|robots?|dragons?|elephants?|ducks?|fish|owls?|wol(?:f|ves)|squirrels?|frogs?|mouse|mice|panda)\b", re.I)
YOUNG = re.compile(r"\b(?:child|children|kid|kids|toddler|baby|boy|girl|teen\w*|infant|son|daughter)\b", re.I)


_BOTH = re.compile(r"\bboth\b(?! (?:of )?(?:her |his |their |the )?(?:hands?|arms?|legs?|feet|knees|sides?|eyes|thumbs|shoes))", re.I)


class Who:
    def __init__(self, text):
        f, m = re.search(r"\b(?:%s)\b" % _F, text, re.I), re.search(r"\b(?:%s)\b" % _M, text, re.I)
        g = "f" if f and (not m or f.start() < m.start()) else ("m" if m else "n")
        self.s, self.p, self.o = {"f": ("she", "her", "her"), "m": ("he", "his", "him"), "n": ("they", "their", "them")}[g]
        self.noun = {"f": "the woman", "m": "the man", "n": "the person"}[g]
        self.both = bool(_BOTH.search(text))
        if self.both:
            self.s, self.p, self.o, self.noun = "they", "their", "them", "each person"
            return
        w = re.search(r"\bthe (girl|boy|lady|guy|child|kid|bride|groom)\b", text, re.I)
        if w:
            self.noun = "the " + w.group(1).lower()

    def f(self, t):
        out = t.format(p=self.p, o=self.o, n=self.noun, s=self.s)
        return out[:1].upper() + out[1:]


# ------------------------------------------------------------------ clauses
_STARTERS = (r"remove|delete|erase|get rid of|take (?:out|away|off)|add|put|place|give|make|change|replace|swap|turn|recolou?r|keep|maintain|"
             r"preserve|don't|do not|leave|show|reveal|zoom|move|set|dress|have|let|she|he|they|her|his|their|the (?:wo)?man|the (?:girl|boy|guy|lady|person|background|couple)")
_CLAUSE = re.compile(r"(?<=[.!?;\n])\s+|[.!?;\n]+$|\s*,\s*(?:and\s+|then\s+)*(?=(?:" + _STARTERS + r")\b)|\s+(?:and|then|and then|but)\s+(?=(?:" + _STARTERS + r")\b)", re.I)
_NOT_AN_EDIT = re.compile(r"^\s*(?:and\s+|but\s+|please\s+)?(?:keep|keeping|maintain|maintaining|preserv\w+|retain\w*|leave|leaving|don't|do not|without changing|same)\b", re.I)
_REMOVE = re.compile(r"^\s*(?:and\s+|then\s+|please\s+|now\s+)*(?:remove|delete|erase|get rid of|take (?:out|away|off))\s+(?:only\s+)?(?P<t>[^.,;!?]+)", re.I)
_STATE = re.compile(r"^\s*(?:and\s+|then\s+|now\s+|while\s+|so\s+|but\s+)*(?:(?P<who>she|he|they|(?:the|a)\s+(?:\w+\s+){0,2}?(?:wo)?(?:man|men|girl|guy|boy|lady|person|subject|model|couple)(?:\s+(?:from|in)\s+<picture \d>|\s+(?:on|to|at) the (?:left|right)|\s+in the middle|\s+(?:in|with) (?:an?|the|her|his)(?: [\w-]+){1,3}?(?= (?:is|must|should|needs|has)\b))*)"
                    r"\s+(?:(?:is|are|now|must be|should be|needs to be|has to be|will be|must|should|needs to|has to|to be)\s+)+(?:now\s+|also\s+|just\s+)*|"
                    r"(?:make|have|let|get|pose|show|turn|put|place|move|sit|stand|lay|change)\s+(?P<o>her|him|them|the (?:wo)?man|the (?:girl|guy|boy|lady|person|subject))(?!'s|’s)(?:\s+(?:from|in)\s+<picture \d>|\s+(?:on|to|at) the (?:left|right))?\s+(?:to be\s+|be\s+|so (?:that )?(?:she|he|they) (?:is|are)\s+)?)", re.I)
_BARE = re.compile(r"^\s*(?:and\s+|then\s+|while\s+|now\s+)*(?:(?:she|he|they)\s+)?(?=(?:drink|sip|eat|hold|carr|read|sit|stand|kneel|crouch|squat|bend|bent|lean|lie|lying|walk|run|jump|danc|wav|point|smok|play|tak|kiss|hug|fac|look|wear|text|talk)\w*\b)", re.I)


def clauses(t):
    return [c.strip(" ,") for c in _CLAUSE.split(t) if c and c.strip(" ,.!?;")]


def _asked(clause, mode):
    """The part of a clause that says how the person must be, or '' when it only describes what is already there."""
    if mode != "edit":
        return clause
    m = _STATE.match(clause) or _BARE.match(clause)
    if m:
        verb = re.match(r"(sit|stand|lay|put|place|turn|pose)\b", clause.strip(), re.I)
        rest = clause[m.end():]
        return ({"sit": "sitting ", "stand": "standing ", "lay": "lying ", "turn": "turn "}.get(verb.group(1).lower(), "") if verb else "") + rest
    return ""


# ------------------------------------------------------------------ actions: what hands, arms and eyes must do
_END = r"(?=\s+(?:on stage|at home|in bed|outside|inside|outdoors|indoors|while|as|and|with her|with his|with their|in (?:a|an|the|her|his|their)|on (?:a|an|the|her|his)|at (?:a|an|the)|next to|beside|instead|looking|sitting|standing|wearing|smiling|facing|from <)\b|[,.;!?]|\s*$)"
_OBJ = r"(?P<x>(?:(?:an?|the|her|his|their|some|two|\d)\s+)?[\w' -]+?)" + _END
_PART = re.compile(r"^(?:her|his|their|the|on to|onto)?\s*(?:hands?|arms?|hair|dress|skirt|top|shirt|jacket|coat|head|face|waist|hips?|chest|breath|pose|still|it|up|on|back|each other|onto|knees?|legs?|stomach|belly|chin)\b", re.I)
_BIG = re.compile(r"\b(?:bab(?:y|ies)|toddler|child|dog|puppy|cat|kitten|box|crate|guitar|pumpkin|basket|suitcase|bouquet|teddy|ball|tray|surfboard|skateboard|sign|banner|trophy|pillow|cushion|laptop|large|big|huge|giant)\b", re.I)
_CUP = re.compile(r"\b(glass|cup|mug|bottle|can|flute|tumbler|jar|teacup|coconut|flask|goblet)\b", re.I)
_STRAW = re.compile(r"\bstraw\b(?! (?:hat|bag|basket))", re.I)


def _cup(text):
    m = _CUP.search(text)
    if m:
        return m.group(1).lower()
    return "cup" if re.search(r"\b(?:coffee|tea|latte|cappuccino|espresso|cocoa|hot chocolate)\b", text, re.I) else "glass"


# key, pattern, arms used, still note, moving note (goes straight after the words), label
ACTIONS = [
    ("drink", r"\b(?:drink(?:s|ing)?|sip(?:s|ping)?)\b(?!\s*(?:on the table|in (?:her|his) hand|menu))(?:\s+(?:on|from|out of))?(?:\s+" + _OBJ + ")?", 1,
     "One hand holds the {cup} up at {p} mouth, {lips}", "lifting the {cup} to {p} lips, taking a sip and lowering it again", "drinking"),
    ("eat", r"\b(?:eat(?:s|ing)?|bit(?:es?|ing)(?: into)?|chew(?:s|ing)?)\b(?!\s+(?:her|his|their) (?:lip|nail))(?:\s+" + _OBJ + ")?", 1,
     "One hand brings the food to {p} mouth, {p} lips just parted around a bite", "bringing it to {p} mouth, biting and chewing naturally", "eating"),
    ("mirror", r"\bmirror selfie\b|\bselfie in (?:a|the|her|his) (?:\w+ )?mirror\b", 1,
     "We see {o} in the mirror, with the phone in one raised hand, and {p} eyes on its screen", "holding the phone up to the mirror with small natural movements", "mirror selfie"),
    ("selfie", r"\bselfies?\b", 1, "The picture is the selfie itself: taken from {p} own phone at arm's length, slightly above eye level, that arm reaching toward the camera at the edge of the frame, and no phone in sight",
     "the view being {p} own phone camera at arm's length, moving slightly with {p} arm", "selfie"),
    ("call", r"\b(?:on the phone|on a (?:phone )?call|(?:talk|speak|chat)(?:s|ing)? (?:on|into) (?:the|a|her|his|their) (?:\w+ )?phone|phone call|answer(?:s|ing)? (?:the|her|his|a) phone)\b", 1,
     "One hand holds the phone flat against {p} ear", "the phone held to {p} ear, lips moving and small nods while listening", "on the phone"),
    ("text", r"\b(?:text(?:s|ing)|scroll(?:s|ing)?|(?:look|star)(?:s|ing)? (?:down )?at (?:her|his|their|a|the) phone|(?:us|check)(?:es|ing|e) (?:her|his|their|a|the) phone)\b", 1,
     "One hand holds the phone in front of {p} chest, screen toward {p} face, and {p} eyes look down at it", "thumb moving on the screen, eyes following it", "using a phone"),
    ("read", r"\bread(?:s|ing)\s+" + _OBJ, 2, "Both hands hold the {x} open in front of {o}{eyes}", "eyes moving along the lines, then turning a page", "reading"),
    ("instrument", r"\bplay(?:s|ing)\s+(?:an?|the|her|his)\s+(?:\w+\s+)?(?P<x>guitar|ukulele|bass|banjo)\b", 2,
     "One hand presses the strings on the neck of the {x} and the other strums over its body", "one hand changing chords on the neck while the other strums in rhythm", "playing {x}"),
    ("piano", r"\bplay(?:s|ing)\s+(?:an?|the|her|his)\s+(?:\w+\s+)?(?P<x>piano|keyboard)\b", 2, "Both hands rest on the keys with curved fingers", "fingers pressing the keys in time with the music", "playing {x}"),
    ("violin", r"\bplay(?:s|ing)\s+(?:an?|the|her|his)\s+(?:\w+\s+)?(?P<x>violin|fiddle)\b", 2, "The {x} rests between {p} chin and shoulder, one hand on its neck and the other drawing the bow across the strings", "the bow gliding back and forth over the strings", "playing {x}"),
    ("type", r"\btyp(?:es|ing)\b|\bworking on (?:a|her|his|the|their) (?:laptop|computer)\b", 2, "Both hands rest on the keyboard and {p} eyes are on the screen", "fingers tapping the keys, eyes on the screen", "typing"),
    ("write", r"\b(?:writ(?:es|ing)|drawing on|sketching)\b(?! style)", 1, "One hand holds the pen with its tip on the paper, and {p} eyes are on it", "the pen moving across the paper", "writing"),
    ("smoke", r"\bsmok(?:es|ing)\s+(?:an?|the|her|his)\s+(?P<x>cigarette|cigar|joint|pipe)\b|\bsmoking\b(?! (?:hot|gun))", 1, "It is held between two fingers at {p} lips, with a thin curl of smoke", "drawing on it and breathing out a slow cloud of smoke", "smoking"),
    ("makeup", r"\b(?:apply(?:ing)?|applies|putting on|doing)\s+(?:her |his |some )?(?P<x>lipstick|mascara|make-?up|eyeliner)\b", 1, "One hand holds the {x} right at the place it is applied to", "applying it with small careful strokes", "applying {x}"),
    ("teeth", r"\bbrush(?:es|ing)\s+(?:her|his|their) teeth\b", 1, "One hand holds the toothbrush in {p} mouth, with a little foam on the lips", "the brush moving back and forth", "brushing teeth"),
    ("kiss", r"\bkiss(?:es|ing)?\b(?!\s+(?:the|a) (?:camera|air))", 0, "Their faces meet with the lips touching, the heads tilted to opposite sides and both bodies leaning in", "leaning in slowly until their lips meet, eyes closing", "kissing"),
    ("hug", r"\b(?:hug(?:s|ging)?|cuddl(?:es|ing)|embrac(?:es|ing))\b", 2, "The arms wrap all the way around with the hands resting on the back, the bodies close together", "pulling close and holding on gently", "hugging"),
    ("wave", r"\bwav(?:es?|ing)\b(?! (?:hair|roll|crash|break|lap))(?:\s+(?:at|to|towards?)\s+(?:(?:the|her|his|their|a)\s+)?\w+|\s+(?:goodbye|hello|back))?", 1, "One arm is raised with the open palm toward the person being greeted", "one raised hand moving from side to side", "waving"),
    ("peace", r"\b(?P<x>peace sign|thumbs[- ]up|ok sign|victory sign)\b", 1, "One raised hand makes the {x} with clearly separate fingers, in plain view", "raising one hand into the {x}", "{x}"),
    ("point", r"\bpoint(?:s|ing)\b(?:\s+(?:at|to|towards?)\s+(?:(?:the|her|his|their|a)\s+)?\w+)?", 1, "One arm is stretched out with the index finger pointing and the other fingers folded", "stretching out one arm with the index finger pointing", "pointing"),
    ("umbrella", r"\b(?:hold(?:s|ing)?|carry(?:ing)?|carries|under|with)\s+(?:up\s+)?(?:an?|the|her|his)\s+(?:\w+\s+){0,2}umbrella\b", 1, "One hand grips the handle and the open umbrella is above {p} head", "the open umbrella swaying slightly above {p} head", "holding an umbrella"),
    ("hold", r"\b(?:hold(?:s|ing)?|carry(?:ing)?|carries)\s+(?:up\s+)?" + _OBJ, 1, "", "", "holding {x}"),
]
ACTIONS = [(k, re.compile(rx, re.I), n, s, v, lab) for k, rx, n, s, v, lab in ACTIONS]
_TWO = re.compile(r"\bhold(?:s|ing)?\s+((?:an?|the|her|his|some)\s+[\w ]+?)\s+and\s+((?:an?|the|her|his|some|another)\s+[\w ]+?)(?=[,.;!?]|\s+(?:while|in|on|at)\b|\s*$)", re.I)

_HAND = r"\s+in\s+(?:one|a single|(?:her|his|their|the)\s+(?:left|right|other|free)|(?:her|his|their|the)\s+other)(?:\s+hand)?\b"
_ONE_HAND = re.compile(r"\bin\s+(?:one|a single|(?:her|his|their|the)\s+(?:left|right))\s+hand\b", re.I)
_BOTH_HANDS = re.compile(r"\b(?:each|both|either) (?:of (?:her|his|their) )?hands?\b|\bboth (?:her|his|their) hands\b|\btwo hands\b", re.I)
_FRUIT = r"(?:orange|lemon|lime|citrus|grapefruit|cucumber|pineapple|strawberry|fruit|apple|peach|watermelon)"
_GARNISH = re.compile(r"^(?:an?|the|some)\s+(?:(?:\w+\s+)?" + _FRUIT + r"\s+(?:slice|wedge|twist|peel|garnish)s?|(?:slice|wedge|twist)\s+of\s+" + _FRUIT
                      + r"|(?:\w+\s+){0,2}(?:straw|lid|ice cubes?|ice|garnish|olive|cherry|mint|whipped cream)|sprig of \w+|(?:cocktail|paper|little) umbrella)$", re.I)
_DRINK = re.compile(r"\b(?:drink|cocktail|mocktail|mojito|martini|margarita|spritz(?:er)?|lemonade|juice|smoothie|milkshake|iced (?:tea|coffee)|latte|coffee|tea|soda|cola|coke|beer|wine|gin|rum|vodka|whisk(?:e)?y)\b", re.I)

_HELD_DRINK = re.compile(r"\b(?:hold(?:s|ing)?|carry(?:ing)?|carries)\b[^.;!?]*\b(?:an?|the|her|his|their|some|one|two)\s+(?:(?!(?:and|while|to|as|then|she|he|they)\b)\w+\s+){0,2}$", re.I)


def _belongs(a, b, after):
    """"a glass of spritzer and an orange slice on the glass" is one held thing: b sits on / in a, garnishes it, or lies somewhere else."""
    if re.match(r"\s+on\s+(?:the|a|her|his)\s+(?:\w+\s+)?(?:table|desk|counter|countertop|shelf|floor|ground|nightstand)\b|\s+(?:on|over|across|from)\s+(?:her|his|their|one)\s+(?:\w+\s+)?(?:shoulder|arm|back|wrist|head|neck|lap)\b", after, re.I):
        return True
    m = re.match(r"\s+(?:(?:resting|hanging|sitting|perched|placed)\s+)?(?:on|in|inside|over)\s+(?:(?:the|its)\s+)?(?:(?:rim|edge|side|top)\s+of\s+(?:the|it)\s*)?(\w+)", after, re.I)
    if m and " with " not in b.lower():
        w = m.group(1).lower()
        if w in ("it", "top", "rim", "edge", "side") or re.search(r"\b%s\b" % re.escape(w), re.sub(r"^\w+\s+", "", a), re.I) or (w in ("glass", "cup", "drink") and _DRINK.search(a)):
            return True
    return bool(_GARNISH.match(b) and (_CUP.search(a) or _DRINK.search(a)))


def held_as_one(text):
    """"holding A and B" where one hand does it all (B is part of A, lies elsewhere, or "in one hand"); ideogram_smart.py asks."""
    for m in _TWO.finditer(text or ""):
        a, b = (re.sub(_HAND + "$", "", g.strip(), flags=re.I) for g in m.groups())
        after = text[m.end():]
        if _belongs(a, b, after) or (_ONE_HAND.match(after.strip()) and not re.search(r"\bother\b", after)):
            return True
    return False


def find_actions(part, whole, mode):
    """[(key, arms, still note, moving note, label, span end)] for one clause; the 'hold' rule only when nothing better fits."""
    out, who = [], Who(whole)
    if _ANIMAL.search(part) and not _ANY_PERSON.search(part.split(_ANIMAL.search(part).group(0))[0]):
        return out                       # "a cat drinking milk" has no hands
    for key, rx, arms, still, moving, label in ACTIONS:
        m = rx.search(part)
        if not m:
            continue
        if any(m.start() < o[6] and m.end() > o[5] for o in out) or (key == "hold" and any(o[7] in ("drink", "eat", "umbrella", "read") for o in out)):
            continue
        if key == "drink" and _HELD_DRINK.search(part[:m.start()]) and re.match(r"drinks?\b", m.group(0), re.I):
            continue                     # "holding a drink" is the thing in the hand, not drinking it
        x = re.sub(r"^(?:an?|the|her|his|their|some)\s+", "", ((m.groupdict().get("x") or "").strip()), flags=re.I)
        full = (m.groupdict().get("x") or "").strip()
        if "{x}" in still + moving and re.match(r"(?:by|in|on|at|to|with|under|from|near|next|alone|quietly|outside|inside|while|and|together|slowly|quickly)\b", full, re.I):
            continue                     # "reading by candlelight": no object was named
        if key in ("kiss", "hug"):
            if len(re.findall(_ANY_PERSON, whole)) < 2 and not _PLURAL.search(whole):
                continue
        elif _PLURAL.search(part) and key not in ("selfie", "mirror"):
            continue                     # several people: who uses which hand isn't ours to say
        if key == "hold":
            if not x or _PART.match(full) or re.match(r"hands?\b", x, re.I):
                continue
            two = _TWO.search(part)
            a, b = (re.sub(_HAND + "$", "", g.strip(), flags=re.I) for g in two.groups()) if two else ("", "")
            after = part[two.end():] if two else ""
            if two and _belongs(a, b, after):
                two = None
            # "a glass", or anything "in one hand", is one thing: said as a number, or an edit fills the other hand with a second one
            single = re.match(r"(?:an?|one)\s", full, re.I) and not _BOTH_HANDS.search(part) and (_CUP.search(x) or _DRINK.search(x) or _ONE_HAND.search(part))
            if two and _ONE_HAND.match(after.strip()) and not re.search(r"\bother\b", after):
                still, label = "One hand holds both %s and %s" % (a, b), "holding %s and %s" % (a, b)
            elif two:
                still, moving, arms, label = "%s is in one hand and %s is in the other" % (a[:1].upper() + a[1:], b), "", 2, "holding %s and %s" % (a, b)
            elif _BIG.search(full):
                still, arms = "Both arms support %s naturally" % ("the " + x if not re.match(r"(?:her|his|their|the)\b", full, re.I) else full), 2
            else:
                still = "One hand holds a single %s, {p} fingers closed naturally around it" % re.sub(r"^one\s+|" + _HAND + "$", "", x, flags=re.I) if single else "{p} fingers close naturally around the %s" % x
                if _BOTH_HANDS.search(part) or re.match(r"two\b", full, re.I) or re.search(r"\b(?:in|with) (?:the|her|his|their) other\b", whole, re.I):
                    arms = 2
        eyes = "" if re.search(r"\b(?:look(?:s|ing)?|facing|smil\w+)\b.*\bcamera\b", whole, re.I) else ", and {p} eyes look down at the page"
        cup = _cup(m.group(0) + " " + part)
        lips = "{p} lips closed around the straw" if _STRAW.search(whole) else "{p} lips on the rim"
        fill = lambda t: who.f(t.replace("{lips}", lips).replace("{eyes}", eyes).replace("{cup}", cup).replace("{x}", x)) if t else ""
        mv = fill(moving)
        out.append((key, arms, fill(still), mv[:1].lower() + mv[1:], label.replace("{x}", full or x), m.start(), m.end(), key))
    return out[:2]


# ------------------------------------------------------------------ pose
_HAND_ON = re.compile(r"\b(?:hands?|arms?|palms?)\s+(?:(?:is|are|resting|placed|both)\s+)*(?:on|against|behind|in|at|by)\s+(?:(?:both|top of|her|his|their|the)\s+)*(?P<w>knees?|thighs?|lap|hips?|waist|head|neck|back|pockets?|sides?)\b", re.I)
_HAND_TEXT = {"knee": "each hand rests on the knee on its own side", "thigh": "both hands rest on {p} thighs", "lap": "both hands rest in {p} lap",
              "hip": "the hands rest on {p} hips with the elbows out", "waist": "the hands rest on {p} waist with the elbows out",
              "head": "both hands are clasped behind {p} head, elbows out", "neck": "both hands are clasped behind {p} neck, elbows out",
              "back": "both arms go behind {p} back, hands out of sight", "pocket": "the hands are inside {p} pockets", "side": "the arms hang relaxed at {p} sides"}
POSES = [
    ("cheeks", r"\bspreading (?:her|his|their) (?:ass|arse) cheeks\b|\b(?:ass|arse|butt) cheeks? (?:are |is )?spread\b", "{n} reaches back with both hands and spreads {p} ass cheeks, the fingers holding the cheeks apart, so what is between them is in view", "spreading her cheeks"),
    ("moon", r"\bmooning\b|\b(?:bare|bare-)ass\b(?= (?:to|at|facing))|\b(?:bottom|bum|ass) (?:is |are )?(?:bare|out|in view|to the camera)\b", "{n} faces away from the camera and bends forward at the hips, pulling {p} clothing aside, so the bare bottom is in clear view", "mooning"),
    ("allfours", r"\bon all fours\b|\bhands and knees\b|(?<=knees )hands\b", "{n} is on all fours with both knees and both palms down on the surface, back dipped and {p} head up, {n} still has exactly two arms and two legs, with five fingers on each hand", "on all fours"),
    ("side", r"\b(?:lying|lies|lays?|laying) on (?:her|his|their) side\b", "{n} lies on {p} side with the hips stacked, the top leg bent forward over the lower one and one arm under {p} head", "lying on her side"),
    ("toes", r"\btouch(?:es|ing)? (?:her|his|their) toes\b", "{n} bends right down from the hips with nearly straight legs, {p} head hanging low near the knees and the fingertips on the toes", "bending down to touch {p} toes"),
    ("kneel1", r"\b(?:kneel(?:s|ing)?|down|get(?:s|ting)?)\s+(?:down\s+)?on (?:one|(?:her|his|their) (?:left|right)) knee\b", "one knee is on the ground and the other is bent in front with that foot flat, {p} back upright", "kneeling on one knee"),
    ("kneel", r"\bkneel(?:s|ing)?\b", "both knees are on the ground with the shins folded back, {p} back upright", "kneeling"),
    ("crouch", r"\b(?:crouch|squat)(?:es|s|ing|ting|ed)?\b", "{p} knees are fully bent and {p} hips are low, with the weight on both feet", "crouching"),
    ("bend", r"\b(?:bent|bend(?:s|ing)?|lean(?:s|ing)?)\s+(?:right\s+|all the way\s+|slightly\s+|a (?:bit|little)\s+)?(?:over|forwards?|down)\b", "{p} feet and hips stay on the same spot and only the upper body tips forward from the hips, so {p} head and shoulders come clearly lower and nearer", "bending forward"),
    ("cross", r"\bcross[- ]?legged\b|\bsit(?:s|ting)?\b.*\b(?:legs|ankles)\s+(?:are\s+)?crossed\b|\blegs are crossed\b", "{p} hips rest on the seat or ground with the legs crossed in front and {p} back upright", "sitting with crossed legs"),
    ("lie", r"\b(?:lying|lies|lay(?:s|ing)?)\b(?: down)?", "{p} whole body rests along the surface, the weight sinking into it and the head supported", "lying down"),
    ("sit", r"\b(?:sit(?:s|ting)?|seated)\b", "{p} hips rest on the seat, knees bent and feet down, at the right size for it", "sitting"),
    ("lean", r"\blean(?:s|ing)?(?: back)? (?:against|on)\b", "{p} weight rests against it, with the feet a little away", "leaning"),
    ("jump", r"\b(?:jump|leap)(?:s|ing)?\b", "both feet are off the ground, with the knees bent and the hair and clothes lifted by the movement", "jumping"),
    ("run", r"\b(?:run(?:s|ning)|jog(?:s|ging)?|sprint(?:s|ing)?)\b", "{p} body leans forward in full stride, one foot on the ground and the opposite arm swinging forward", "running"),
    ("walk", r"\bwalk(?:s|ing)?\b", "{n} is caught mid-step, one foot forward and the arms swinging naturally", "walking"),
    ("dance", r"\bdanc(?:es|ing)\b", "{p} weight is on one leg, with the arms and hips in mid-movement", "dancing"),
    ("stand", r"\bstand(?:s|ing)?\b(?! (?:out|next to it|lamp))", "{n} stands upright with {p} weight on both feet", "standing"),
]
POSES = [(k, re.compile(rx, re.I), t, l) for k, rx, t, l in POSES]
_POSE_NEW = ("cheeks", "moon", "allfours", "side")   # the specific new poses: one broader pose can ride along with them
_HAND_POSE = [
    ("crossed", re.compile(r"\b(?:arms)\s+(?:are\s+)?(?:crossed|folded)\b|\b(?:crossed|folded) arms\b|\b(?:cross|fold)(?:es|ing)? (?:her|his|their) arms\b", re.I), "the arms are folded across {p} chest", "arms folded"),
    ("raised", re.compile(r"\b(?:arms|hands)\s+(?:are\s+)?(?:raised|up|in the air|above (?:her|his|their) head)\b|\brais(?:es|ing) (?:both )?(?:her |his |their )?(?:arms|hands)\b", re.I), "both arms are stretched up above {p} head", "arms raised"),
]
FACING = [
    ("shoulder", re.compile(r"\b(?:look(?:s|ing)?|glanc(?:es|ing)) (?:slightly )?(?:back )?(?:at the camera )?over (?:her|his|their) shoulder\b|\blook(?:s|ing)? back at (?:the camera|camera|us|me)\b", re.I),
     "{p} back is to the camera and the head turns far enough round over the shoulder for the face and both eyes to be seen", "looking back over the shoulder"),
    ("away", re.compile(r"\b(?:back[- ]facing|facing away|faces away|turned away|(?:her |his |their )?back (?:is )?(?:to|towards?|facing) the camera|from behind|facing backwards?)\b|^turn (?:completely |fully |all the way )?(?:around|round|backwards?)\b", re.I),
     "{p} back is to the camera, so we see the back of the head, hair and clothes and not the face", "seen from behind"),
    ("side", re.compile(r"\b(?:side[- ]profile|in profile|from the side|side ?ways|facing (?:to )?(?:the |her |his )?(?:side|left|right)|side view|side on)\b", re.I),
     "{p} whole body is side-on to the camera{dir}, with one side of the face visible", "seen from the side"),
    ("front", re.compile(r"\b(?:front[- ]facing|fac(?:ing|es) (?:directly |straight )?(?:the |towards? (?:the )?)?(?:camera|front|forwards?|us|me)|(?:towards?|to) (?:the )?camera)\b", re.I),
     "{p} face and body point straight at the camera, both eyes visible", "facing the camera"),
]

# ------------------------------------------------------------------ acts: sex positions get geometry
_ACT_P = re.compile(r"\b(?:she|he|they|them|her|him|his|the (?:wo)?man|the (?:girl|boy|guy|lady|person))\b", re.I)
ACT_LONG = 140     # acts / bare / surface keep their notes up to here, past the LONG cut
ACTS = [
    ("blowjob", r"\b(?:blowjobs?|fellatio|deep ?throat)\b|\b(?:gives?|giving|gave) (?:him|her) (?:a )?(?:blowjob|head)\b|\bsucks? (?:his|him) (?:cock|dick|penis)\b|\bsucking (?:his|her) (?:cock|dick|penis)\b",
     "{A} kneels in front of {Bo} at hip height, {ap} head at {bp} waist; {bp} penis is in {ap} mouth with {ap} hand around its base; {bp} hands rest on {ap} head; both have exactly two arms and two legs", "giving a blowjob", True, True, "seen from the side, both bodies in profile to the camera", "she"),
    ("handjob", r"\bhandjobs?\b|\b(?:strokes?|stroking|jerks?|jerking|wanks?|wanking) (?:his|him) (?:cock|dick|penis|off)\b",
     "{A} has one hand around {bp} penis, the fingers closed and moving along it, and {ap} other hand on {bp} thigh; both have exactly two arms and two hands", "giving a handjob", True, True, "seen from the side, both bodies in profile to the camera", "she"),
    ("titfuck", r"\btit ?(?:fuck|wank|job)\b|\bbetween (?:her|his) (?:breasts|tits|boobs)\b",
     "{B} lies back with {ao} over {bo}, {bp} penis between {ap} breasts, {ap} hands pressing them together around it and {ap} nipples against it; both have exactly two arms and two legs", "titfuck", True, True, "seen from the side, both bodies in profile to the camera", "she"),
    ("cunnilingus", r"\bcunnilingus\b|\boral sex on (?:her|him)\b|\b(?:eats?|ate|eating) (?:her|him) out\b|\b(?:goes?|going|went) down on (?:him|her)\b",
     "{B} lies on {bp} back with {bp} legs open, {A} between them with {ap} face at {bp} hips and {ap} tongue on {bp} pussy; {ap} hands hold {bp} thighs and {bp} hands rest on {ap} head; both have exactly two arms and two legs", "oral sex", True, True, "seen from the side, both bodies in profile to the camera", "she"),
    ("anal", r"\banal sex\b|\b(?:fucks?|takes?|taking|fucking) (?:her|him|it) in (?:the|her|his) (?:ass|bum|anus)\b",
     "{B} is on all fours with {bp} knees apart and {bp} back dipped, {a} behind {bo} with {ap} hips against {bp} hips, {ap} penis in {bp} anus and {ap} hands on {bp} waist; both have exactly two arms and two legs", "anal", True, False, "seen from behind, her back to the camera", "he"),
    ("doggy", r"\bdoggy[- ]?(?:style|position)\b|\bin the doggy position\b|\b(?:fucks?|takes?|fucking|taking) (?:her|him) from behind\b|\bon all fours\b",
     "{B} is on all fours with {bp} knees apart and {bp} palms flat on the bed, {a} behind {bo} with {ap} hands on {bp} waist; both have exactly two arms and two legs", "from behind", True, False, "seen from behind, her back to the camera", "he"),
    ("missionary", r"\bmissionary\b|\b(?:fucks?|takes?|fucking) (?:her|him) on (?:her|his) back\b|\bon (?:her|his) back\b[^.]{0,20}\blegs (?:up|raised|spread)\b",
     "{A} lies on {ap} back with {ap} knees open and raised around {Bo}, {b} above and between {ap} thighs with {bp} weight on {bp} forearms beside {ap} shoulders; both have exactly two arms and two legs", "on her back", True, False, "seen from the side", "she"),
    ("reverse", r"\breverse cowgirl\b",
     "{A} is on top with {ap} back to {Bo}, straddling {bp} hips, {ap} hands on {bp} thighs; both have exactly two arms and two legs", "reverse cowgirl", True, False, "seen from the side", "she"),
    ("cowgirl", r"(?<!a )(?<!as )\bcowgirl\b(?!\s+(?:boots?|hat|outfits?|costumes?))|\b(?:rides?|riding) (?:him|her)\b(?!\s+(?:a |the |her |his )?(?:bike|bicycle|horse|motorbike|moped|scooter|car))|\bon top of (?:him|her)\b",
     "{A} is on top of {Bo}, straddling {bp} hips with a knee either side and {ap} hands on {bp} chest; {bp} hands hold {ap} hips; both have exactly two arms and two legs", "riding", True, False, "seen from the side", "she"),
    ("spooning", r"\bspooning\b|\bspoons position\b",
     "Both lie on their sides, {b} in front with {bp} back against {ao} and {bp} knees drawn up, {ap} lower arm under {bp} head and {ap} upper hand on {bp} hip; both have exactly two arms and two legs", "spooning", True, False, "seen from the side", "she"),
    ("standing", r"\b(?:fucks?|takes?|fucking|taking) (?:her|him) against (?:the )?(?:wall|door)\b",
     "{bp} back is against it, {bp} legs around {ap} waist, {a} close against {bo} with {ap} hands under {bp} hips; both have exactly two arms and two legs", "standing up", True, False, "seen from the side", "he"),
    ("69", r"\b69\b|\bsixty nine\b",
     "They lie head to tail, {a} on {ap} back with {ap} head between {bp} thighs and {b} above on hands and knees with {bp} mouth on {ap} pussy; both have exactly two arms and two legs", "69", True, False, "seen from the side", "she"),
    ("toy", r"\b(?:dildo|vibrator|wand|butt ?plug)s?\b",
     "{A} holds it in one hand between {ap} thighs with its tip at {ap} pussy, the other hand on {ap} thigh; {a} still has exactly two arms and two hands", "using a toy", False, True, "seen from the side or slightly above", "she"),
    ("solo", r"\bmasturbat\w*|\b(?:plays?|playing) with (?:herself|himself)\b|\b(?:fingers?|fingering) (?:herself|himself)\b",
     "{A} has {ap} legs apart with one hand between {ap} thighs, the fingers working on {ap} pussy, the other hand on {ap} thigh; {ap} head tips back", "masturbating", False, True, "seen from the side or slightly above", "she"),
]
ACTS = [(k, re.compile(rx, re.I), t, lab, two, pok, ang, dflt) for k, rx, t, lab, two, pok, ang, dflt in ACTS]
_ACT_ANY = re.compile("|".join("(?:%s)" % rx.pattern for k, rx, *_rest in ACTS), re.I)


def has_act(text):
    return bool(_ACT_ANY.search(text or ""))


_ANGLES = [
    (re.compile(r"\bfrom behind\b|\brear view\b", re.I), "seen from behind"),
    (re.compile(r"\bfrom the side\b|\bside (?:view|profile|on)\b", re.I), "seen from the side, both bodies in profile to the camera"),
    (re.compile(r"\bfrom (?:above|overhead)\b|\btop[- ]down\b|\bpov\b[^.]{0,12}\b(?:above|down)\b", re.I), "seen from above, looking down on them"),
    (re.compile(r"\bfrom below\b|\blow[- ]angle\b", re.I), "seen from below, looking up at them"),
    (re.compile(r"\bover (?:the|his|her) shoulder\b", re.I), "an over-the-shoulder view from behind"),
    (re.compile(r"\bfrom the front\b|\bfront view\b", re.I), "seen from the front"),
]


def _act_who(c, m):
    """Actor = the first person word before the match (the clause's subject); else the first after it. The other
    person is whoever comes next after the match."""
    before = list(_ACT_P.finditer(c[:m.start()]))
    a = Who(before[0].group(0)) if before else None
    after = list(_ACT_P.finditer(c[m.end():]))
    if a is None and after:
        a, after = Who(after[0].group(0)), after[1:]
    b = Who(after[0].group(0)) if after else None
    return a, b


def _opp(a):
    return Who("he" if a.s in ("she", "her") else "she")


def find_acts(c, whole, mode="edit"):
    """[(key, sentence, label)] for the acts in one clause: the position, the contact, the hands, the spare limbs."""
    out = []
    people = len(_ACT_P.findall(c)) or len(_ANY_PERSON.findall(whole or ""))
    for key, rx, tpl, lab, two, pok, angle3, default in ACTS:
        if key == "cowgirl" and any(o[0] == "reverse" for o in out):     # reverse cowgirl says it all already
            continue
        m = rx.search(c)
        if not m:
            continue
        if people < 1 and not _ANY_PERSON.search(whole or ""):
            continue
        if key in ("doggy", "anal", "standing"):   # receiver-identified acts: the named person is B
            pron = re.search(r"\b(?:her|him|them)\b", m.group(0), re.I)
            ppl = list(_ACT_P.finditer(c))
            if pron:
                b = Who(pron.group(0))
                a = next((Who(x.group(0)) for x in reversed(ppl) if x.end() <= m.start()), None) or (Who(default) if default else None)
                if a is None:
                    a = _opp(b)
            else:
                near = next((Who(x.group(0)) for x in ppl if x.start() >= m.end()), None) or next((Who(x.group(0)) for x in reversed(ppl) if x.end() <= m.start()), None)
                if near is not None:
                    b = near; a = _opp(b)
                else:
                    a = Who(default) if default else Who("he"); b = _opp(a) if two else None
        else:
            a, b = _act_who(c, m)
            if a is None:                       # nobody named: the act's own default
                a = Who(default); b = _opp(a) if two else None
            elif two and b is None:
                b = _opp(a)
        s = tpl.replace("{A}", a.s[:1].upper() + a.s[1:]).replace("{ap}", a.p).replace("{ao}", a.o)
        s = s.replace("{a}", a.s)
        s = s.replace("{B}", (b.s[:1].upper() + b.s[1:]) if b else "").replace("{bp}", b.p if b else "").replace("{bo}", b.o if b else "")
        s = s.replace("{b}", (b.s if b else "")).replace("{Bo}", (b.o if b else ""))
        s = s[:1].upper() + s[1:]
        out.append((key, s.strip(), lab))
    return out[:2]


# ------------------------------------------------------------------ framing
_WORN_AFTER = r"(?!\s+(?:\w+\s+){0,4}?(?:suit|bodysuit|jumpsuit|swimsuit|catsuit|wetsuit|armou?r|costume|dress|gown|coat|skirt|robe|mirror|tattoos?|leggings|workout|massage|scan)\b)"
FRAMES = [
    ("full", re.compile(r"\bfull[- ]?(?:body|length)\b" + _WORN_AFTER + r"|\bhead[- ]to[- ](?:toe|foot)\b|\b(?:show|reveal|see|showing)\b[^.,]{0,25}\b(?:whole|entire|full|complete) (?:body|figure|outfit)\b|\b(?:show|reveal|see)\w* (?:her|his|their) (?:legs|feet|shoes|legs and feet)\b", re.I), "full body"),
    ("waist", re.compile(r"\b(?:waist[- ]up|from the waist up|half[- ]body|upper body shot|mid[- ]?shot|medium shot)\b", re.I), "waist up"),
    ("close", re.compile(r"\b(?:close[- ]?up|head and shoulders|tight shot)\b|\bcrop\w*\b[^.]{0,30}\bface\b|\bjust (?:his|her|their|the) (?:face|head)\b(?! (?:should|is|must|to)\b)", re.I), "close-up"),
    ("wide", re.compile(r"\bzoom(?:ed|ing)?(?: it| her| him| this)? out\b|\b(?:pull|move|step)(?: the camera)? back\b|\bfurther (?:back|away)\b|\bwide(?:r)?[- ](?:shot|angle|view)\b", re.I), "seen from further back"),
    ("near", re.compile(r"\bzoom(?:ed|ing)?(?: it| her| him| this)? in\b|\b(?:move|bring) the camera closer\b|\bcloser (?:shot|view)\b", re.I), "seen from closer"),
    ("top", re.compile(r"\b(?:top[- ]down|bird'?s?[- ]eye|overhead)\b|\b(?:shot|view|photo|picture|seen|camera) from above\b|\b(?:pov|point of view) (?:from |looking )?(?:above|down)\b|\bhigh[- ]angle\b|\bfrom above\b", re.I), "seen from above"),
    ("low", re.compile(r"\b(?:low[- ]angle|worm'?s?[- ]eye)\b|\b(?:shot|view|photo|picture|seen|camera) from below\b|\b(?:pov|point of view) (?:from |looking )?(?:below|underneath)\b|\blow[- ]angle\b|\bfrom below\b", re.I), "seen from below"),
]
_FRESH = re.compile(r"^\s*(?:the )?same (?:person|woman|man|girl|boy|guy|lady|couple|dog|cat)\b(?! (?:but|with|same))|\b(?:create|generate|make|take)(?: me)? (?:a |an )?(?:completely |brand |whole )?new (?:image|photo|picture|shot|scene)\b", re.I)

# ------------------------------------------------------------------ place and light
_PLACES = (r"park|beach|street|road|city|town|village|forest|woods?|jungle|desert|mountains?|hill|field|meadow|garden|farm|lake|river|sea|ocean|island|pool|"
           r"kitchen|bedroom|bathroom|living room|lounge|dining room|hallway|office|classroom|school|library|hospital|gym|studio|stage|club|nightclub|bar|pub|"
           r"restaurant|café|cafe|coffee shop|shop|store|supermarket|mall|market|hotel|lobby|airport|station|train|bus|plane|car|taxi|boat|yacht|ship|church|castle|museum|"
           r"theatre|theater|cinema|stadium|court|playground|rooftop|balcony|bridge|tunnel|alley|subway|space|moon|mars|snow|party|wedding|concert|festival")
_PLACE = re.compile(r"\b(?P<w>(?:in|at|on|inside|outside|by|near|under)\s+(?:an?|the|her|his|their|some)?\s*(?:[\w-]+\s+){0,3}?(?:" + _PLACES + r"))\b(?!\s+(?:of|from|in)\s+<?picture|\s+(?:seat|chair|bench|lamp|table|counter|stool|bag|shoes|hat))(?!\s+(?:\w+\s+){0,2}(?:outfits?|clothes|clothing|costume|uniform|dress|suit|top|skirt|jeans|trousers|leggings?|bikini|lingerie|pants|shirt|jacket|coat|boots|heels)\b)", re.I)
_SURFACE = [  # what the body rests on or leans against: (pattern, phrase, preposition)
    (r"bed|mattress", "the bed", "on"), (r"floor", "the floor", "on"), (r"ground", "the ground", "on"),
    (r"rug|carpet", "the rug", "on"), (r"grass|lawn", "the grass", "on"), (r"sand", "the sand", "on"),
    (r"sofa|couch|settee", "the sofa", "on"), (r"armchair", "the armchair", "on"), (r"chair", "the chair", "on"),
    (r"stool", "the stool", "on"), (r"bench", "the bench", "on"), (r"counter(?:top)?|kitchen island", "the counter", "on"),
    (r"desk", "the desk", "on"), (r"wall", "the wall", "against"), (r"door", "the door", "against"),
    (r"(?:driver'?s |car |passenger )?seat", "the seat", "in"), (r"windowsill", "the windowsill", "on"),
]
_SURFACE = [(re.compile(rx, re.I), w, p) for rx, w, p in _SURFACE]


def _surface(t):
    """('the bed', 'on') for the surface a clause puts the body on, else None."""
    for rx, w, p in _SURFACE:
        if rx.search(t or ""):
            return (w, p)
    return None


_LIGHT = re.compile(r"\b(?:sunset|sunrise|golden hour|blue hour|dawn|dusk|night(?:time)?|midnight|evening|(?:early |late )?(?:morning|afternoon|mid-?day|noon)|day ?time|candle ?light|neon|sunny|cloudy|overcast|rain(?:y|ing)?|snow(?:y|ing)?|fog(?:gy)?|storm(?:y)?|relight|lighting|brighter|darker|spotlight|backlit)\b"
                    r"(?!\s*(?:gown|dress|wear|stand|club|suit))", re.I)
_BG = re.compile(r"\b(?:background|backdrop|scenery|surroundings|environment|setting|location)\b", re.I)

# ------------------------------------------------------------------ clothes, looks
_GARMENT = (r"dress|shirt|t-?shirt|blouse|top|jacket|coat|hoodie|sweater|jumper|cardigan|jeans|trousers|pants|shorts|skirt|leggings|suit|tuxedo|uniform|gown|robe|overalls|"
            r"tracksuit|kimono|sari|costume|outfit|clothes|clothing|swimsuit|bikini|pyjamas|pajamas|vest|raincoat|jersey|apron|armou?r|panties|knickers|thong|underwear|boxers|briefs")
_ONEPIECE = r"bodysuit|jumpsuit|catsuit|wetsuit|onesie|spacesuit|overalls|racing suit|gown|full[- ]body \w*\s*suit"
_ADDED = r"hat|cap|beanie|crown|tiara|helmet|headphones|glasses|sunglasses|goggles|earrings?|necklace|chain|scarf|tie|watch|bracelet|ring|belt|gloves?|bag|handbag|backpack|shoes|boots|trainers|sneakers|heels|sandals|socks|mask"
_WEAR = re.compile(r"\b(?:wear(?:s|ing)?|dressed in|dress (?:her|him|them) in|in)\s+(?P<x>(?:an?|the|some|her|his|matching)?\s*(?:(?!wearing\b|dressed\b|in\b|and\b|full\b|with\b|holding\b)[\w-]+\s+){0,6}?(?:" + _ONEPIECE + "|" + _GARMENT + "|" + _ADDED
                   + r")(?:(?:\s+(?:and|with)|,)\s+(?:an?\s+|the\s+|some\s+)?(?:(?!holding\b|carrying\b|sitting\b|standing\b|looking\b|and\b|with\b)[\w-]+\s+){0,3}?(?:" + _GARMENT + "|" + _ADDED + r"))*)\b", re.I)
_CHANGE_CLOTHES = re.compile(r"\b(?:change|swap|replace|switch)\s+(?:only\s+)?(?:her|his|their|the)\s+(?:[\w-]+\s+){0,3}?(?:" + _GARMENT + r")(?:\s+set)?\s+(?:to|for|with|into)\s+(?P<x>[^.,;]+)", re.I)
# which half of the body a garment is worn on: "put her in black shorts" leaves her top alone, "put her in a top" leaves the bottoms
_LOWER = r"shorts|skirt|jeans|trousers|pants|leggings|bottoms|panties|knickers|thong|underwear|boxers|briefs"
_UPPER = r"t-?shirts?|shirt|blouse|jumper|sweater|vest|jersey|(?<!on )top(?!\s+(?:of|left|right|half|corner|button|hat|shelf)\b)"
_OVER = r"jacket|coat|raincoat|hoodie|cardigan"
_WHOLE = r"dress|suit|tuxedo|uniform|robe|tracksuit|kimono|sari|costume|outfit|clothes|clothing|swimsuit|bikini|pyjamas|pajamas|apron|armou?r|dungarees"   # every _GARMENT word is in one of these four
_WORN = re.compile(r"\b(?:(?P<lower>" + _LOWER + ")|(?P<upper>" + _UPPER + ")|(?P<over>" + _OVER + ")|(?P<full>" + _ONEPIECE + "|" + _WHOLE + r"))\b", re.I)
_KEPT = re.compile(r"\b(?:keep|leave|maintain|preserve|don'?t|do not|never|without)\b(?:(?!(?:\s*,|\s+and|\s+but)\s+(?:and\s+|then\s+)*(?:put|dress|make|change|give|turn|she|he|they)\b)[^.;])*", re.I)
_NOT_OWN = r"(?:in|into|on|a|an|the|some|and|with|to|wear|wearing|is|are)\b"
_OWN = re.compile(r"(?<!\bin )(?<!\binto )(?<!\bwear )(?<!\bwearing )\b(?:her|his|their)\s+(?:(?!" + _NOT_OWN + r")[\w-]+\s+){0,3}?(?:" + "|".join((_LOWER, _UPPER, _OVER, _ONEPIECE, _WHOLE)) + r")\b(?:\s+(?:top|bottoms|jacket|trousers)\b)?", re.I)


def garment_half(text):
    """(half, piece, others change): "lower", "upper" or "over" when everything the words put on belongs to that one half; else "".
    A dress, suit or outfit, or a top and a bottom together, is the whole look: "". What you say to keep doesn't count.
    "make her top red" is about a piece already worn: the half still counts, but that piece isn't promised to stay as it is."""
    t = re.sub(r"\bdress(?=\s+(?:her|him|them|the|this)\b)", " ", _KEPT.sub(" ", text), flags=re.I)
    own = [m.group(0) for m in _OWN.finditer(t)]
    t = _OWN.sub(" ", t)
    found = [m for m in _WORN.finditer(t) if not _WORN.match(t[m.end():].lstrip(" "))]      # "bikini top", "suit jacket": the last word is the piece
    kinds = {m.lastgroup for m in found}
    last = [list(_WORN.finditer(o))[-1].lastgroup for o in own if _WORN.search(o)]
    if len(kinds) != 1 or "full" in kinds or "full" in last:
        return "", "", False
    return kinds.pop(), found[0].group(0).lower(), bool(last)


_HAIR = re.compile(r"\b(?:hair\w*|bald|ponytail|braids?|plaits?|bun|fringe|bangs|blonde?|brunette|ginger|beard|moustache|mustache|shaved|clean[- ]shaven)\b", re.I)
_EXPR = re.compile(r"\b(?:smil\w*|laugh\w*|grin\w*|frown\w*|cry(?:ing)?|angry|sad|happy|surprised|shocked|scared|wink\w*|pout\w*|serious|expression|eyes? (?:closed|shut|open)|mouth (?:open|closed)|tongue|yawn\w*|scream\w*|shout\w*)\b", re.I)
_BODY = re.compile(r"\b(?:taller|shorter|slim(?:mer)?|thin(?:ner)?|skinny|muscular|muscles|abs|curv(?:y|ier)|thick(?:er)?|fat(?:ter)?|bigger|smaller|wider|chubby|plus[- ]size|pregnant|body (?:shape|type|figure)|older|younger|aged?|boobs?|tits?|titties|breasts?|ass|butt|bum|bottom|hips?|thighs?|waist(?![- ]up)|belly|stomach|pussy|anus|areola\w*|nipples?|penis|cock|dick)\b", re.I)
_BODY_SHAPE = re.compile(r"\b(?:taller|shorter|slim(?:mer)?|thin(?:ner)?|skinny|muscular|muscles|abs|curv(?:y|ier)|thick(?:er)?|fat(?:ter)?|bigger|smaller|wider|chubby|plus[- ]size|pregnant|body (?:shape|type|figure)|older|younger|aged?)\b", re.I)
_UNDER = re.compile(r"\b(?:bra|bras|panties|knickers|thong|thongs|underwear|boxers|briefs|g-string|lingerie|stockings|hold-ups|tights)\b", re.I)
_NUDE = re.compile(r"\b(?:nude|naked|in the nude)\b", re.I)
_TOPLESS = re.compile(r"\btopless\b", re.I)
_BOTTOMLESS = re.compile(r"\b(?:bottomless|no bottoms)\b", re.I)
_SIZE_PART = re.compile(r"\b(?P<p>breasts?|boobs?|tits?|chest|ass|butt|bum|bottom|hips?|thighs?|waist|belly|stomach|penis|cock|dick)\b(?:\s+\w+){0,3}?\s+(?P<d>bigger|larger|huge|huger|big|fuller|rounder|thicker|wider|smaller|tiny|flatter|slimmer|narrower|longer|sagg\w*)\b|\b(?P<d2>bigger|larger|huge|huger|big|fuller|rounder|thicker|wider|smaller|tiny|flatter|slimmer|narrower|longer|sagg\w*)\s+(?:\w+\s+){0,2}?(?P<p2>breasts?|boobs?|tits?|chest|ass|butt|bum|bottom|hips?|thighs?|waist|belly|stomach|penis|cock|dick)\b", re.I)
_SIZE_SAY = {
    "breast": "{p} breasts are fuller and heavier, filling the top, still in proportion to {p} frame",
    "boob": "{p} breasts are fuller and heavier, filling the top, still in proportion to {p} frame",
    "tit": "{p} breasts are fuller and heavier, filling the top, still in proportion to {p} frame",
    "chest": "{p} chest is fuller and stronger, in proportion to {p} frame",
    "ass": "{p} bottom and hips are rounder and fuller, pushing the outfit out",
    "butt": "{p} bottom and hips are rounder and fuller, pushing the outfit out",
    "bum": "{p} bottom and hips are rounder and fuller, pushing the outfit out",
    "bottom": "{p} bottom and hips are rounder and fuller, pushing the outfit out",
    "hip": "{p} bottom and hips are rounder and fuller, pushing the outfit out",
    "thigh": "{p} thighs are fuller and softer",
    "waist": "{p} waist is narrower, with a straighter line between ribs and hips",
    "belly": "{p} belly is flatter and toned",
    "stomach": "{p} stomach is flatter and toned",
    "penis": "{p} penis is longer and thicker",
    "cock": "{p} penis is longer and thicker",
    "dick": "{p} penis is longer and thicker",
}


def body_sent(text, who):
    """One sentence for a body-part size change, or ''."""
    m = _SIZE_PART.search(text or "")
    if not m:
        return ""
    p = (m.group("p") or m.group("p2") or "").lower()
    d = (m.group("d") or m.group("d2") or "").lower()
    small = d in ("smaller", "tiny", "flatter", "slimmer", "narrower")
    base = p.rstrip("s")
    if base == "waist":
        s = "{p} waist is narrower, with a straighter line between ribs and hips" if not small else "{p} waist is curvier, softly fuller"
    elif base in ("belly", "stomach"):
        s = "{p} belly is flatter and toned" if small else "{p} belly is softly rounded"
    else:
        s = _SIZE_SAY[base]
    if small and base not in ("waist", "belly", "stomach"):
        if base in ("breast", "boob", "tit", "chest"):
            s = "{p} breasts are smaller and lighter, in proportion to {p} frame"
        elif base in ("ass", "butt", "bum", "bottom", "hip"):
            s = "{p} bottom and hips are a little smaller and flatter"
        elif base == "thigh":
            s = "{p} thighs are slimmer and softer"
        elif base in ("penis", "cock", "dick"):
            s = "{p} penis is a little smaller"
    return who.f(s)
_LOOKPART = re.compile(r"\b(?:face|eyes?|eyebrows?|lips?|lipstick|make-?up|nose|skin|freckles|tattoos?|teeth|nails?)\b", re.I)


def read(text, n_images=0, mode="edit"):
    """mode: edit (Picture 1 is changed) | ref (pictures are references) | t2i | video."""
    clean = tidy(text, n_images, split=mode != "video", new=mode in ("t2i", "ref") and not n_images)
    r = {"clean": clean, "mode": mode, "removed": [], "actions": [], "pose": [], "facing": None, "dir": "", "hands": [], "frame": None, "fresh": False,
         "place": "", "light": False, "wear": "", "wear_kind": "", "reveals": "", "hair": False, "expr": False, "body": False, "bg": False, "lookpart": False, "one_item": False, "half": "", "piece": "", "half_open": False, "brought": False, "named": False, "named_add": False, "named_place": False,
         "words": len(clean.split()), "labels": [], "other": False,
         "acts": [], "act_angle": "", "act_pose_ok": True, "surface": None, "bare": False, "bare_kind": "", "body_note": "", "body_shape": False}
    masked, _ = _mask(clean)
    who = r["who"] = Who(masked)
    r["plural"] = bool(_PLURAL.search(re.sub(r"\b(?:their|them|they)\b", " ", masked, flags=re.I)) or
                       (re.search(r"\b(?:woman|girl|lady)\b", masked, re.I) and re.search(r"\b(?:man|guy|boy)\b", masked, re.I)))
    r["plural"] = r["plural"] or who.both
    if r["plural"] and re.search(r"\bboth\b|\bthey are\b|\bthem\b|\beach other\b", masked, re.I):
        who.s, who.p, who.o, who.noun = "they", "their", "them", "each person"
    r["people"] = bool(_ANY_PERSON.search(masked) or _PLURAL.search(masked))
    r["fresh"] = bool(mode == "edit" and _FRESH.search(masked))
    for c in clauses(masked):
        if _NOT_AN_EDIT.match(c):
            continue
        rem = _REMOVE.match(c) if mode == "edit" else None
        if rem:
            t = re.split(r"\s+(?:from|in|on|and|that|which|behind|at|with)\b|\s+(?:she|he|they)\s+(?:is|are)\b", rem.group("t").strip(), maxsplit=1)[0].strip()
            r["removed"].append(re.sub(r"^(?:the|her|his|their|a|an|that|this|all the|all)\s+", "", t, flags=re.I))
            continue
        for k, rx, _lab in FRAMES:
            if not r["frame"] and rx.search(c):
                r["frame"] = k
        if mode == "edit" and _BG.search(c) and re.search(r"\b(?:change|replace|swap|make|new|different|put|set)\b", c, re.I):
            r["bg"] = True
        r["hair"] |= bool(_HAIR.search(c))
        kind = ""
        if _NUDE.search(c) or (_TOPLESS.search(c) and _BOTTOMLESS.search(c)):
            kind = "nude"
        elif _BOTTOMLESS.search(c):
            kind = "bottomless"
        elif _TOPLESS.search(c):
            kind = "topless"
        if kind and (kind == "nude" or r["bare_kind"] in ("", kind) or (r["bare_kind"] == "topless" and kind == "bottomless")):
            r["bare"], r["bare_kind"] = True, kind
        r["expr"] |= bool(_EXPR.search(c))
        r["body"] |= bool(_BODY.search(c))
        r["body_shape"] |= bool(_BODY_SHAPE.search(c))
        r["lookpart"] |= bool(_LOOKPART.search(c)) and not any(rx.search(c) for k, rx, *_x in ACTIONS if k in ("drink", "eat", "kiss", "makeup", "smoke", "text"))
        r["light"] |= bool(_LIGHT.search(c))
        # anything your words mention is never in the "keep" list, even in a sentence this can't work out
        r["named"] |= bool(re.search(r"\b(?:" + _ONEPIECE + "|" + _GARMENT + r")\b|\b(?:an?|as|into) (?:an? )?(?:\w+ )?(?:astronaut|nurse|doctor|chef|knight|princess|prince|king|queen|pirate|soldier|firefighter|police officer|cowboy|cowgirl|witch|wizard|vampire|superhero|ninja|bride|groom|clown|robot|fairy|mermaid|angel|viking|samurai)\b", c, re.I))
        r["named_add"] |= bool(re.search(r"\b(?:" + _ADDED + r")\b", c, re.I))
        r["named_place"] |= bool(mode == "edit" and _PLACE.search(c))
        part = _asked(c, mode)
        acts = find_acts(c, masked, mode)
        r["acts"] += acts
        pose_ok = not acts or any(k in ("blowjob", "handjob", "titfuck", "cunnilingus", "solo", "toy") for k, *_x in acts)
        r["act_pose_ok"] = pose_ok
        if acts and not r["act_angle"]:
            for rx, phrase in _ANGLES:
                if rx.search(c):
                    r["act_angle"] = phrase
                    break
        w = _CHANGE_CLOTHES.search(c) or (_WEAR.search(part) if part else None) or (_WEAR.search(c) if re.search(r"\b(?:dress|put) (?:her|him|them) in\b|\bis wearing\b", c, re.I) else None)
        if w and not re.search(r"<picture [2-9]>", c, re.I) and not r["wear"]:
            x = w.group("x").strip()
            if re.search(r"\b(?:under|underneath|beneath)\b", c, re.I):
                r["reveals"] = x
            else:
                r["wear"] = x
                r["one_item"] = bool(_CHANGE_CLOTHES.search(c)) and not re.search(r"\b(?:outfit|clothes|clothing|costume)\b", c, re.I)
                one_rx = re.search(r"\b(?:" + _ONEPIECE + r")\b", x + " " + c[w.end():w.end() + 12], re.I)
                if _CHANGE_CLOTHES.search(c):
                    r["wear_kind"] = "one" if one_rx else "clothes"
                else:
                    r["wear_kind"] = "one" if one_rx else ("add" if not re.search(r"\b(?:" + _GARMENT + r")\b", x, re.I) else "clothes")
        if not part and not acts:
            if not (w or _HAIR.search(c) or _EXPR.search(c) or _LIGHT.search(c) or _BODY.search(c)):
                r["other"] = True
            continue
        p = _PLACE.search(part)
        if p and not r["place"] and not (mode == "edit" and re.search(r"<picture \d>", part[p.start():], re.I)):
            r["place"] = re.sub(r"\s+", " ", p.group("w")).strip()
        r["actions"] += find_actions(part, c, mode)
        if _ANIMAL.search(part) and not _ANY_PERSON.search(c):
            continue
        par = part or c
        s = _surface(par)
        if s and not r["surface"] and (r["pose"] or acts or r["actions"] or _ANY_PERSON.search(c)):
            r["surface"] = s
        hm = _HAND_ON.search(par)
        if hm:
            r["hands"].append(_HAND_TEXT[re.sub(r"s$", "", hm.group("w").lower()) if hm.group("w").lower() != "s" else "side"])
        for k, rx, t, lab in _HAND_POSE:
            if rx.search(par):
                r["hands"].append(t)
                r["labels"].append(lab)
        bare = _HAND_ON.sub(" ", par)
        for k, rx, t, lab in POSES:
            acts_conflicting = acts and not r["act_pose_ok"]
            if acts_conflicting or not rx.search(bare):
                continue
            if not r["pose"]:
                r["pose"].append((k, t, lab))
            elif len(r["pose"]) < 2 and (k in _POSE_NEW) != (r["pose"][0][0] in _POSE_NEW):
                r["pose"].append((k, t, lab))   # "kneeling and spreading her cheeks": the specific pose plus the broad one
        for k, rx, t, lab in FACING:
            if not r["facing"] and not acts and rx.search(par):
                d = re.search(r"\b(left|right)\b", par, re.I) if k == "side" else None
                r["facing"] = (k, t, lab)
                r["dir"] = ", facing the %s of the picture" % d.group(1).lower() if d else ""
    if mode == "edit" and r["wear_kind"] == "clothes" and not (r["one_item"] or r["removed"] or r["fresh"]):
        r["half"], r["piece"], r["half_open"] = garment_half(masked)
        r["half_open"] |= bool(r["frame"])       # a new framing shows parts the photo did not: worn still, but not "exactly as it is"
    if r["wear"] and mode == "edit":
        r["people"] = True
    drinks = [a for a in r["actions"] if a[0] == "drink"]
    if len(drinks) > 1 and not r["plural"]:        # drinking said twice is still one cup
        r["actions"] = [a for a in r["actions"] if a[0] != "drink" or a is drinks[0]]
    r["actions"] = r["actions"][:2]
    r["brought"] = bool(re.search(r"\b(?:from|in)\s+<picture [2-9]>\s+(?:is|are|must|should|needs|has|sit|stand|on|in|into|next)\b|\b(?:put|place|add|insert|bring)\b[^.]*<picture [2-9]>", masked, re.I))
    if mode == "edit" and any(a[7] in ("selfie", "mirror") for a in r["actions"]):
        r["fresh"] = True
    if r["removed"] and r["wear"] and re.search(r"\b(?:" + _GARMENT + r")\b", " ".join(r["removed"]), re.I):
        r["reveals"], r["wear"] = r["wear"], ""       # "remove his hoodie. He is wearing a white t-shirt": that is what appears
    if r["removed"] and r["reveals"] and r["reveals"].lower() in " ".join(r["removed"]).lower():
        r["reveals"] = ""
    if r["surface"] and r["acts"]:
        # the act sentence should name the stated surface, not the template's default one
        w = r["surface"][0]
        r["acts"] = [(k, re.sub(r"the (?:seat or )?(?:bed|floor|ground|seat|surface)", lambda _m: w, s), lab)
                     for k, s, lab in r["acts"]]
    r["body_note"] = body_sent(masked, who)
    _labels(r)
    return r


def move_to(r, spot):
    """The words put the subject somewhere new (spot: ideogram_smart.new_place): the place is replaced, not kept."""
    old, r["place"] = r["place"], "%s %s" % (spot["prep"], spot["place"])
    r["new_place"] = spot
    r["labels"] = [x for x in r["labels"] if x != old and x != "new light or weather"] + ["new place: " + spot["place"]]
    return r


def _labels(r):
    """Short words for the 'Understood' line under the prompt box."""
    L = []
    L += ["remove " + x for x in r["removed"] if x]
    L += [a[4] for a in r["actions"]]
    L += [x[2] for x in r["acts"]]
    if r["act_angle"]:
        L.append("new angle: " + r["act_angle"])
    if r["surface"]:
        L.append("%s %s" % (r["surface"][1], r["surface"][0]))
    L += [r["who"].f(p[2])[:1].lower() + r["who"].f(p[2])[1:] for p in r["pose"]]
    if r["facing"]:
        L.append(r["facing"][2])
    L += r["labels"]
    if r["frame"]:
        L.append(dict(full="full body in frame", waist="framed waist up", close="close-up", wide="seen from further back", near="seen from closer",
                      top="seen from above", low="seen from below")[r["frame"]])
    if r["fresh"]:
        L.append("a new photo")
    if r["wear"]:
        L.append("wearing " + re.sub(r"^(?:her|his)\s+", "", r["wear"]))
    if r["reveals"]:
        L.append(r["reveals"] + " underneath")
    if r["place"]:
        L.append(r["place"])
    elif r["bg"]:
        L.append("new background")
    if r["light"] and not r["place"]:
        L.append("new light or weather" if r["mode"] == "edit" else "light and weather")
    for k, w in (("hair", "hair"), ("expr", "expression"), ("body", "body shape")):
        if r[k] and r["mode"] == "edit":
            L.append(w)
    seen, out = set(), []
    for x in L:
        if x.lower() not in seen:
            seen.add(x.lower())
            out.append(x)
    r["labels"] = out


def _worn_gone(r):
    """A removal whose target is something worn (garment or underwear): the keep line must drop 'clothes'."""
    g = re.compile(r"\b(?:" + _GARMENT + r")\b", re.I)
    return any(g.search(x) or _UNDER.search(x) for x in r["removed"] if x)


def structural(r):
    """The words change more than one named thing: the body, the framing or the place."""
    return bool(r["pose"] or r["facing"] or r["hands"] or r["frame"] or r["fresh"] or r["place"] or r["actions"]
                or r["acts"] or r["bare"] or r["body_note"] or (bool(r["removed"]) and _worn_gone(r))
                or (r["removed"] and (r["wear"] or r["bg"] or r["expr"] or r["hair"] or r["other"])) or (r["wear"] and (r["bg"] or r["hair"])))


def _pose_line(r, edit):
    who, bits = r["who"], []
    if r["plural"]:
        return ""
    base = r["pose"][0] if r["pose"] else None
    new_view = r["frame"] or r["fresh"]
    if base and (edit or base[0] in ("toes", "bend", "jump", "kneel1")):
        t = base[1]
        if r["surface"]:
            w, p = r["surface"]
            t = t.replace("the seat or ground", w).replace("the ground", w).replace("the seat", w).replace("the surface", w)
        on = re.search(r"\b(?:sitting|sits?|seated|lying|lies|lay|kneeling|kneels?)\s+(?:(?:her|him|them)\s+)?(?:down\s+|cross[- ]?legged\s+)?(?:on|in)\s+((?:the|an?|her|his|their)\s+(?:[\w-]+\s+)?[\w-]+)(?=\s+(?:and|with|in|at|by|next|reading|looking|while|holding|facing|drinking|of|under|near)\b|[,.;!?]|\s*$)", r["clean"], re.I)
        if on and not _PART.match(on.group(1)) and not (r["place"].lower().startswith("in ") and r["place"].lower().endswith(on.group(1).lower())):
            low = re.search(r"\b(?:floor|ground|sand|grass|carpet|rug|beach|snow|mat|blanket|bed)\b", on.group(1), re.I)
            if base[0] == "sit":
                t = "{p} hips rest on " + on.group(1) + (", the legs relaxed in front" if low else ", knees bent and feet down") + ", at the right size for it"
            elif base[0] == "lie":
                t = t.replace("the surface", on.group(1))
            elif base[0] in ("kneel", "cross"):
                t = t.replace("the ground", on.group(1)).replace("the seat or ground", on.group(1)).replace("the seat or " + on.group(1), on.group(1))
        if base[0] == "bend" and r["facing"] and r["facing"][0] in ("side", "away", "shoulder"):
            t = "{p} feet and hips stay on the same spot and the upper body tips forward from the hips"
        if not (base[0] in ("stand", "walk") and r["facing"] and not new_view):
            bits.append(t)
    for x in r["pose"][1:2]:
        if edit or x[0] in ("toes", "bend", "jump", "kneel1"):
            xt = x[1]
            if r["surface"]:
                w, p = r["surface"]
                xt = xt.replace("the seat or ground", w).replace("the ground", w).replace("the seat", w).replace("the surface", w)
            bits.append(xt)
    if r["facing"] and (edit or r["facing"][0] == "shoulder"):
        bits.append(r["facing"][1].replace("{dir}", r["dir"]))
    bits += r["hands"][:1] if edit else []
    if not bits:
        return ""
    out = "; ".join(b.format(p=who.p, n=who.noun, o=who.o, s=who.s) for b in bits)
    return out[:1].upper() + out[1:] + "."


def _frame_line(r, edit, base):
    who = r["who"]
    if r["frame"] == "full":
        size = "" if YOUNG.search(r["clean"]) else ", the head about one seventh of the full height"
        body = "{p} whole body is inside the frame, from the top of the head to the shoes on the ground, in natural proportions" + size
        if r["plural"]:
            body = "everyone is inside the frame from the top of the head to the shoes, in natural proportions"
        if edit:
            return ("Take this as a new photo from further back, not the old crop of %s stretched: " % base) + body.format(p=who.p) + "."
        return who.f(body) + "." if r["people"] else ""
    if not edit:
        return ""
    if edit and r["frame"] in ("wide", "near", "top", "low"):
        return {"wide": "The camera is further back, so everything is a little smaller and more of the same place shows around the edges.",
                    "near": "The camera is closer, so the subject fills more of the frame in the same place.",
                    "top": "The camera looks down from above: the ground or floor is the backdrop, and everything is drawn from that angle.",
                    "low": "The camera looks up from below, and everything is drawn from that angle."}[r["frame"]]
    if r["frame"] == "waist":
        return "The new photo is framed from the waist up."
    if r["frame"] == "close":
        return "The new photo is a close-up: the face and shoulders fill the frame."
    return ("This is a new photo of the same person, with its own framing and camera position." if r["people"] else "") if r["fresh"] else ""


def consequences(r, base="<Picture 1>", edit=True):
    """The sentences the words imply, most important first."""
    who, out = r["who"], []
    if r["words"] > LONG and not ((r["acts"] or r["bare"] or r["surface"]) and r["words"] <= ACT_LONG):
        return out
    moved = False
    out.append(_frame_line(r, edit, base))
    out.append(_pose_line(r, edit))
    if r["surface"] and (r["pose"] or r["acts"]):
        # solo poses keep the explicit surface sentence; for acts the act sentence names it already
        if not (r["acts"] and any(r["surface"][0] in s for _k, s, _l in r["acts"])):
            out.append(who.f("{n} is %s %s." % (r["surface"][1], r["surface"][0])))
    for a in r["acts"]:
        out.append(a[1] + ("" if a[1].endswith(".") else "."))
    if r["acts"]:
        r["_act_first"] = out[-1]
    if (r["pose"] or r["bare"]) and not r["acts"] and not r["plural"] and r["who"].s != "they" and edit and not (r["bare_kind"] == "topless" and r["who"].s == "he"):
        out.append(who.f("{n} still has exactly two arms, two legs, and five fingers on each hand."))
    if r["acts"] and r["act_angle"]:
        out.append("The whole thing is " + r["act_angle"] + ".")
    if r["acts"] and not r["act_angle"]:
        dflt = next((a3 for k, rx, t, lab, two, pok, a3, dflt2 in ACTS if k == r["acts"][0][0]), "")
        if dflt:
            out.append("The whole thing is " + dflt + ".")
    if r["body_note"]:
        out.append(r["body_note"] + ("" if r["body_note"].endswith(".") else "."))
    female = bool(re.search(r"\b(?:she|her|woman|girl|lady|female|wife|girlfriend|sister|daughter)\b", r["clean"], re.I))
    if r["bare"] and edit and not r["removed"] and not r["wear"] and not r["reveals"]:
        if r["bare_kind"] == "nude":
            out.append(who.f("{n} is completely nude: bare skin from the neck down, with no clothes on."))
            if who.s == "he":
                out.append(who.f("{p} penis is in view."))
            elif female:
                out.append(who.f("{p} genitals are cleanly formed: the two pussy lips, the clitoris and the anus stay separate and readable, with nothing merged or doubled."))
        elif r["bare_kind"] == "topless":
            if who.s != "he":
                out.append(who.f("{p} breasts, nipples and areolas are bare and in view."))
        elif r["bare_kind"] == "bottomless":
            if who.s == "he":
                out.append(who.f("{n} is bare below the waist, {p} penis in view."))
            else:
                out.append(who.f("{p} pussy is bare and in view."))
                out.append(who.f("{p} genitals are cleanly formed: the two pussy lips, the clitoris and the anus stay separate and readable, with nothing merged or doubled."))
    elif r["bare"] and edit and not r["wear"] and not r["reveals"] and female:
        out.append(who.f("{p} genitals are cleanly formed: the two pussy lips, the clitoris and the anus stay separate and readable, with nothing merged or doubled."))
    for a in r["actions"]:
        if a[2]:
            out.append(a[2] + ".")
    if not edit or r["brought"] or r["fresh"] or r["plural"]:
        pass
    elif r["actions"] and not r["pose"] and not r["hands"] and not r["acts"]:
        arms = max(a[1] for a in r["actions"]) if len(r["actions"]) < 2 else 2
        if arms == 1:
            moved = True
            out.append(who.f("that arm leaves its old position, the other arm stays as it is, and {n} has exactly two arms and two hands."))
        elif arms == 2:
            moved = True
            out.append(who.f("both arms leave their old position, and {n} has exactly two arms and two hands."))
    elif (r["pose"] or r["facing"]) and not r["frame"]:
        out.append(who.f("the background shows where {p} head was before." if r["pose"] and r["pose"][0][0] in ("bend", "toes") else
                         "{p} whole body moves into this position together." if r["place"] and not r["bg"] else
                         "{p} whole body moves into this position together, and the background shows where it was before."))
    if edit:
        garm = re.compile(r"\b(?:" + _GARMENT + "|" + _ADDED + r")\b", re.I)
        gone = [x for x in r["removed"] if x and not (garm.search(x) and not _UNDER.search(x))]
        if [x for x in gone if re.search(r"\bhair\b", x, re.I)]:
            gone = [x for x in gone if not re.search(r"\bhair\b", x, re.I)]
            out.append(who.f("{p} head is smooth and bald, the skin matching {p} face."))
        if gone:
            it = gone[0] if len(gone) == 1 else ", ".join(gone[:-1]) + " and " + gone[-1]
            out.append("The %s is gone completely, with what was behind it in its place." % it if len(gone) == 1 and not re.search(r"(?:[^s]s|people|men|women|children)$", gone[0], re.I)
                       else "The %s are gone completely, with what was behind them in their place." % it)
        if r["reveals"] and r["removed"]:
            out.append("With the %s gone, %s is fully visible in its place." % (r["removed"][0], re.sub(r"^an?\s+", "the ", r["reveals"], flags=re.I)))
        if r["wear"] and not r["plural"]:
            if r["wear_kind"] == "one":
                suit = re.sub(r"^(?:an?|the|some|her|his)\s+", "", r["wear"], flags=re.I)
                out.append(who.f("the " + suit + " is one piece that replaces everything worn before, and it follows {p} own body shape, which stays the same size."))
            elif r["half"]:
                many = r["piece"].endswith("s")
                if r["half"] == "over":
                    out.append(who.f("the new %s goes on over what {n} is already wearing and follows {p} own body shape, which stays the same size." % r["piece"]))
                else:
                    other = "upper" if r["half"] == "lower" else "lower"
                    out.append(who.f("the new %s replace%s only what is worn on {p} %s half and follow%s {p} own body shape, which stays the same size." % (r["piece"], "" if many else "s", r["half"], "" if many else "s")))
                    out.append(who.f("everything worn on {p} %s half stays on%s." % (other, "" if r["half_open"] else ", exactly as it is")))
            elif r["wear_kind"] == "clothes":
                out.append(who.f("the new clothes replace the old ones there and follow {p} own body shape, which stays the same size."))
        if r.get("new_place"):
            o = r["new_place"]["thing"] or (who.o if r["people"] and not r["plural"] else "everyone")
            out.append("The whole background of %s is replaced by %s, filling the frame around %s, lit by %s that falls on %s too." % (base, r["new_place"]["look"], o, r["new_place"]["light"], o))
            out.append("Nothing of the old place is left.")
        elif r["place"] and not r["bg"]:
            where = re.sub(r"^(?:in|at|on)\s+", "", r["place"], flags=re.I)
            if where != r["place"] and not re.match(r"(?:an?|the|her|his|their|some)\b", where, re.I):
                where = "a " + where
            out.append("The setting is %s, with light and shadows on %s that belong there." % (where, who.o if r["people"] and not r["plural"] else "everything"))
    r["moved"] = moved
    return [x for x in out if x]


def keeps(r, base="<Picture 1>"):
    """What stays, without naming anything the words change."""
    new_view = r["frame"] or r["fresh"]
    changed = " ".join(r["removed"])
    person = ["everyone's face" if r["plural"] else "the face"]
    if r["expr"] or r["lookpart"] or re.search(r"\b(?:lipstick|make-?up|eyebrows?|freckles|glasses|mask|beard)\b", changed, re.I):
        person = ["who they are" if r["plural"] or r["who"].s == "they" else "who %s is" % r["who"].s]
    if not r["hair"] and not re.search(r"\bhair\b", changed, re.I):
        person.append("hair")
    if not r["body_shape"] and not r["body_note"]:
        person.append("body shape")
    if not r["wear"] and not r["reveals"] and not r["named"] and (not r["bare"] or r["bare_kind"] in ("topless", "bottomless")) and not (re.search(r"\b(?:" + _GARMENT + r")\b", changed, re.I) or _UNDER.search(changed)):
        person.append("other clothes" if r["bare_kind"] in ("topless", "bottomless") or r["named_add"] or re.search(r"\b(?:" + _ADDED + r")\b", changed, re.I) else "clothes")
    elif r["wear"] and (r["one_item"] or (r["half"] and not r["half_open"]) or r["wear_kind"] == "add"):
        person.append("other clothes")
    scene = []
    if not ((r["place"] or r["named_place"]) or r["bg"] or r["fresh"]):
        scene.append("the place" if new_view else "the background")
    if not (r["light"] or (r["place"] or r["named_place"]) or r["bg"] or r["fresh"]):
        scene.append("lighting")
    if not new_view and not r["bg"] and not (r["place"] or r["named_place"]):
        scene.append("framing")
    out = []
    if r["people"]:
        out.append("Keep %s exactly as in %s." % (_list(person), base))
    if scene:
        s = _list(scene)
        out.append("%s stay%s the same." % (s[:1].upper() + s[1:], "s" if len(scene) == 1 else ""))
    if r.get("new_place") and r["new_place"]["thing"]:
        out[:0] = ["Keep %s exactly as in %s, with the same shape, colours and details." % (r["new_place"]["thing"], base)]
    elif not new_view and not r["people"]:
        out.append("Nothing else changes.")
    return " ".join(out)


def _list(x):
    return x[0] if len(x) == 1 else ", ".join(x[:-1]) + " and " + x[-1]


# ------------------------------------------------------------------ one thing taken from another picture
_BORROW = [  # what the words take, how to say it, what it leaves alone
    ("hair", r"hair(?:style|cut|do)?|hair colou?r|braids?|fringe", "the hair: the same cut, length, colour and texture, growing naturally from {p} own hairline", "face"),
    ("makeup", r"make-?up|lipstick|eyeliner|eyeshadow", "the makeup: the same colours and placement, on {p} own face", "face"),
    ("pose", r"pose|position|stance|posture", "the body position: the same placement of head, torso, arms, hands and legs", "face, hair, body shape and clothes"),
    ("expression", r"expression|smile|facial expression", "the expression, on {p} own face", "face"),
    ("tattoo", r"tattoos?", "the tattoo: the same design, following the skin", "face"),
    ("light", r"lighting|light|colou?rs?|colou?r palette|colou?r grade|mood|tones?", "the light and colours", "content"),
]
_BORROW = [(k, re.compile(r"\b(?:" + rx + r")\b(?:\s+(?:is|to be|look|looks|the same))*\s+(?:from|like|as|in|of|to match|matching|match)\s+(?:that of\s+|the (?:one|same|(?:wo)?man|girl|guy|person|lady)(?:'s)?\s+(?:in|from|as)\s+)?<picture (?P<n>[2-9])>"
                              r"|<picture (?P<m>[2-9])>(?:'s|\u2019s)\s+(?:\w+\s+)?(?:" + rx + r")\b", re.I), t, own) for k, rx, t, own in _BORROW]


def borrow(text):
    """'make her hair like <Picture 2>' -> ('hair', 2, sentences): only that comes from the other picture, not the person."""
    t = text or ""
    if re.search(r"\b(?:face|head|identity)\b(?:\s*,?\s*(?:and|hair)\b)*[^.]{0,20}<picture [2-9]>", t, re.I):
        return None                      # "the face and hair of <Picture 2>" is an identity swap: its own rule
    for k, rx, say, own in _BORROW:
        m = rx.search(t)
        if m:
            n = int(m.group("n") or m.group("m"))
            who = Who(t)
            head, _, rest = say.format(p=who.p).partition(":")
            head, comma, tail = head.partition(",")
            out = "Take only %s from <Picture %d>%s. " % (head, n, (comma + tail) + (":" + rest if rest else ""))
            if k == "light":
                out += "Everything that is in <Picture 1> stays what and where it is; only its light and colours change."
            elif k == "pose":
                out += who.f("the person is still the one in <Picture 1>, with the same face, hair, body shape and clothes, and the background of <Picture 1> stays the same. Nothing of the person in <Picture %d> appears." % n)
            else:
                out += "The person is still the one in <Picture 1>: the same face, skin, body and clothes, and the rest of <Picture 1> stays the same. The face in <Picture %d> is not used." % n
            return k, n, out
    return None


def edit_notes(r, base="<Picture 1>", keep=True):
    """For an edit: consequences + what stays. '' when the words are one simple change (the caller's own line fits)."""
    if (r["words"] > LONG and not ((r["acts"] or r["bare"] or r["surface"]) and r["words"] <= ACT_LONG)) or not (structural(r) or r["wear"] or r["reveals"] or (bool(r["removed"]) and _worn_gone(r))):
        return ""
    c = consequences(r, base, True)
    if not c and not structural(r):
        return ""
    return " ".join(c + ([keeps(r, base)] if keep else [])).strip()


def short_note(r):
    """Krea 2 Edit follows one plain instruction best: the single most useful consequence, no keep list."""
    spot = r.get("new_place")
    if r["words"] > 45 and not (r["acts"] or r["bare"]):         # a long request says the rest itself
        return "The whole background of the photo is replaced by %s." % spot["place"] if spot else ""
    if spot:                                    # the place first: it is the biggest change, and the one that got skipped
        return ("The whole background of the photo is replaced by %s. " % spot["place"] + ("" if spot["thing"] else _short(r))).strip()
    return _short(r)


def _short(r):
    c = consequences(r, "the photo", True)
    if r["acts"]:
        return r.get("_act_first") or (c[0] if c else "")
    if r.get("new_place"):
        c = [x for x in c if not x.startswith(("The whole background", "Nothing of the old"))]
    if not c or r["fresh"]:
        return ""
    if r["half"] and not r["plural"]:           # which half changes and that the other stays on: one sentence, kept even when the pose changes too
        if r["half"] == "over":
            worn = r["who"].f("the new %s goes on over what {n} is already wearing." % r["piece"])
        else:
            worn = r["who"].f("the new %s replace%s only what is worn on {p} %s half, and everything worn on {p} %s half stays on." % (
                r["piece"], "" if r["piece"].endswith("s") else "s", r["half"], "upper" if r["half"] == "lower" else "lower"))
        arms = r["who"].f("{n} still has exactly two arms.") if r["actions"] and not r["pose"] and r["frame"] != "full" and r.get("moved") else ""
        return worn if c[0].startswith("The new " + r["piece"]) else c[0] + (" " + arms.strip() if arms else "") + " " + worn
    if r["frame"] == "full":
        return c[0]
    if r["actions"] and not r["pose"]:
        return " ".join(c[:1]) + ("" if not r.get("moved") else " " + r["who"].f("{n} still has exactly two arms."))
    return c[0]


def new_notes(r):
    """For a new picture: only what is easily got wrong. Everything else is the model's own job."""
    return " ".join(consequences(r, "", False)).strip()


# ------------------------------------------------------------------ video
def video_text(text, n_images=0):
    """Slips fixed, and each action says how it moves, right where it is written (so scenes and times stay put)."""
    t = tidy(text, n_images, split=False, new=not n_images)
    t = _say(t)
    masked, kept = _mask(t)
    masked = CRAFT.camera_words(masked)
    if len(masked.split()) > 2 * LONG:
        return _unmask(masked, kept)
    out = []
    for s in re.split(r"((?<=[.!?])\s+|\n+)", masked):
        if len(s.split()) > 28 or not s.strip():
            out.append(s)
            continue
        acts = [a for a in find_actions(s, masked, "video") if a[3]]
        if acts:
            a = acts[0]
            rest = s[a[6]:]
            if not re.match(r"\s*,?\s*(?:lifting|bringing|raising|moving)\b", rest):
                s = s[:a[6]].rstrip() + ", " + a[3] + ("," if re.match(r"\s+\w", rest) else "") + rest
        out.append(s)
    return _unmask("".join(out), kept)


_SAYS = re.compile(r"\b(says?|said|shouts?|whispers?|asks?|yells?|screams?|replies|(?<=voice )saying)\b[:,]?\s+(?!to\b|in(?:to)? (?:her|his|their|an?|the|each)\b|with an?\b|at (?:her|him|them|the)\b|and\b|softly\b|quietly\b|loudly\b|slowly\b|that\b(?! is| was|['\u2019]s| looks?| looked| sounds?)|something|nothing|anything|about|her\b|his\b|it\b(?!['\u2019]?s\b| is| was| looks)|an?\b(?! (?:lot|bit)\b)|the\b(?! [\w-]+(?: [\w-]+)? (?:is|are|was|has|will|looks)\b)|for\b(?! real)|\x00)"
                   r"([^.!?\n\x00]+?)(?=\s+(?:to (?:her|him|them|the|a)\b|and (?:then|she|he|they|waves|walks|smiles|laughs|turns|leaves)\b|while|as|then|before)|\s*,?\s*(?:\band\s+|\bthen\s+)*\b(?:she|he|they|(?:the|a|another|the other) \w+) (?:says?|asks?|shouts?|whispers?|replies|answers?|yells?|screams?)\b|\s*(?:,?\s*(?:with|wiv|wif|and|plus|n)\s+(?:[\w-]+\s+){0,4}?(?:music|soundtrack)\b|(?:with|wiv|wif|in) (?:an?|his|her|their|the)\b)|[.!?\n]|\s*$)", re.I)


def _say(t):
    """'she says hello everyone' -> 'she says "hello everyone"': engines with sound only speak what is in quotes."""
    if '"' not in t:          # "he shouts get out at the dog": the dog isn't part of what is shouted
        t = re.sub(r"\b(shouts?|yells?|screams?)\s+((?:(?!look|star|laugh|point|at\b)[\w']+\s+){1,6}?)at (?=(?:her|him|them|the|a|his)\b)", lambda x: '%s "%s" at ' % (x.group(1), x.group(2).strip()), t, flags=re.I)
    m, kept = _mask(t)
    # "he says to her lets go" -> he says to her "lets go"
    m = re.sub(r"\b(says?|shouts?|whispers?|asks?|yells?)\s+(to (?:her|him|them|the (?:wo)?man|the camera))\s+(?!that\b|about\b|and\b|while\b|as\b|then\b|with\b|in\b|from\b|across\b)([^.!?,\n\x00]+)", lambda x: '%s %s "%s"' % (x.group(1), x.group(2), x.group(3).strip()), m, flags=re.I)
    if '"' in m:
        m = _unmask(m, kept)
        m, kept = _mask(m)
    m = _SAYS.sub(lambda x: '%s "%s"' % (x.group(1), x.group(2).strip()) if len(x.group(2).split()) <= 25 else x.group(0), m)
    return _unmask(m, kept)


SOUNDS = [
    (r"\b(?:walk|step|run|jog|stroll|march)(?:s|ing|ning|ging)?\b", "footsteps"), (r"\b(?:drink|sip)\w*\b|\bpour\w*\b", "a quiet sip and the clink of a glass"),
    (r"\b(?:eat|bit|chew|crunch)\w*ing\b", "soft bites"), (r"\brain\w*\b", "rain falling"), (r"\b(?:thunder|storm)\w*\b", "distant thunder"), (r"\bwind(?:y)?\b", "wind"),
    (r"\b(?:beach|sea|ocean|surf|shore)\b|\bwaves (?:roll|crash|break|lap)", "waves rolling in"), (r"\b(?:forest|woods|park|garden|meadow|field)\b", "birdsong and leaves"), (r"\b(?:street|city|traffic|road)\b", "distant traffic"),
    (r"\b(?:café|cafe|restaurant|bar|pub|coffee shop)\b", "low chatter and cups"), (r"\b(?:crowd|stadium|concert|festival|audience)\b", "a crowd"), (r"\b(?:fire|fireplace|campfire)\b", "a crackling fire"),
    (r"\b(?:dog|puppy)\b", "a dog panting softly"), (r"\bbark\w*\b", "a dog barking"), (r"\bpurr\w*\b|\b(?:cat|kitten)\b(?= (?:is )?(?:sleep|lying|sits|sitting|curl|on))", "a soft purr"), (r"\bsing(?:s|ing)\b", "a voice singing"), (r"\b(?:argu|chat|talk|gossip)\w*\b", "voices in conversation"), (r"\b(?:kids|children) (?:are )?play\w*\b", "children playing"), (r"\bfireworks?\b", "fireworks bursting and crackling"), (r"\bchop\w*\b", "a knife on a chopping board"), (r"\bhorses?\b", "hooves"), (r"\bbirds?\b", "birdsong"),
    (r"\b(?:car|drives?|driving)\b", "an engine"), (r"\b(?:motorbike|motorcycle)\b", "a motorbike engine"), (r"\btrain\b", "a train on its tracks"), (r"\btyp(?:es|ing)\b|\blaptop\b", "keys tapping"),
    (r"\bdoors?\b", "a door"), (r"\blaugh\w*\b", "natural laughter"), (r"\bclap\w*\b|\bapplau\w*\b", "clapping"), (r"\b(?:river|stream|waterfall)\b", "running water"), (r"\b(?:pool|swim\w*|splash\w*)\b", "splashing water"),
    (r"\b(?:cook|fry|sizzl)\w*\b", "a sizzling pan"), (r"\b(?:guitar|piano|violin|drums?|saxophone)\b", "the instrument being played"), (r"\bsnow\w*\b", "muffled, snowy quiet"),
]
SOUNDS = [(re.compile(a, re.I), b) for a, b in SOUNDS]


def sounds(text):
    """The sounds the words imply, most three: ['footsteps', 'distant traffic']."""
    text = re.sub(r"\b(?:no|without(?: any)?|not|never)\s+\w+", " ", text or "", flags=re.I)          # "no talking, just rain"
    out = []
    for rx, s in SOUNDS:
        if s == "footsteps" and _ANIMAL.search(text or "") and not _ANY_PERSON.search(text or ""):
            continue
        if rx.search(text or "") and s not in out:
            out.append(s)
    return out[:3]


def music(text):
    """The background music the words ask for, or '' (it is never added unasked)."""
    return CRAFT.music(text)


def video_labels(text):
    r = read(text, 0, "video")
    L = [x for x in r["labels"]]
    m = music(text)
    L += ["music: " + m.split(":")[0][:1].lower() + m.split(":")[0][1:]] if m else []
    s = sounds(CRAFT.without_music(text))
    L += ["sound: " + ", ".join(s)] if s else []
    return L
