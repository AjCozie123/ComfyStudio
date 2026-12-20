"""Ideogram 4.6 in Automatic: the user's Smart Edit (ComfyUI-IdeogramEditBuilder) turns a short request into the caption
the model was trained on, at once and without a language model.

The pack reads most requests well, but a few everyday ones wrongly ("change the sofa to blue" = take the sofa away), and
it takes for granted that a woman is in the picture. So the request is read here first, with the pack's own reader:
  - everyday ways of asking for a colour or new lettering are put the way the pack understands
  - a reading that doesn't match the words is not used: the words go out as they always did
  - somebody put in another place = a caption of its own (new_scene): the pack would keep the old room
  - somebody in the request = the pack's node runs, so it can look at the photo; nobody = only its caption is used
The pack itself is never changed. Without it, nothing here runs."""
import importlib
import json
import logging
import os
import re
import sys
import threading
import types

import consistency as CB
import plain as PLAIN
import scenery as SCENERY

log = logging.getLogger("comfystudio.ideogram")
NODE, NODE_MULTI, LOCK, SAMPLER = "IdeogramSmartEditPrecise", "IdeogramSmartEditMulti", "IdeogramSmartLock", "IdeogramSmartSampler"
_ENGINE = {}
_LOCK = threading.Lock()       # the pack's reader keeps its last answer on the function itself


def engine(oi, comfy_root):
    """The pack's reader, or None when the pack isn't installed."""
    info = (oi or {}).get(NODE)
    if not info or not all(n in oi for n in (NODE_MULTI, LOCK, SAMPLER)):
        return None
    pack = str(info.get("python_module") or "").split(".")
    folder = os.path.join(comfy_root or "", "custom_nodes", pack[1] if len(pack) > 1 else "", "smart_edit")
    if not os.path.isfile(os.path.join(folder, "engine.py")):
        return None
    if folder not in _ENGINE:
        pkg = types.ModuleType("_cs_smart_edit")
        pkg.__path__ = [folder]
        sys.modules["_cs_smart_edit"] = pkg
        _ENGINE[folder] = importlib.import_module("_cs_smart_edit.engine")
    return _ENGINE[folder]


# ---------------------------------------------------------------- the request, put the way the pack understands
_NOT_A_THING = r"(?!(?:it|this|that|them|everything|(?:the|this|my)\s+(?:whole\s+)?(?:photo|picture|image|pic|scene))\s)"


def phrase(text, e):
    """"change the sofa to blue" -> "recolour the sofa to blue" (and "the wall colour to green" the same way)."""
    text = re.sub(r"\b(?:turn|change|make|convert)\s+(?:it|this|(?:the|this|my)\s+(?:photo|picture|image|pic))\s+(?:in)?to\s+black (?:and|&) white\b", "make it black and white", text, flags=re.I)
    text = re.sub(r"\s+(?:from|in|on)\s+(?:the|this|my)\s+(?:old\s+)?(?:photo|picture|image|pic)(?=\s*(?:[.,;!?]|$))", "", text, flags=re.I)
    text = re.sub(r"\bthe\s+colou?r\s+of\s+(?=[^,.;]+?\s+(?:to|into)\s)", "", text, flags=re.I)
    cols = "|".join(sorted(map(re.escape, e.L.COLOURS), key=len, reverse=True))
    col = r"((?:(?:light|dark|bright|deep|pale|pastel|neon|matte|metallic|navy|royal|baby|forest)[ -])*(?:%s)(?:[ -](?:%s))?)" % (cols, cols)
    rx = re.compile(r"\b(?:change|turn|switch|paint|dye|make)\s+" + _NOT_A_THING + r"((?:(?!\b(?:to|into|and|then)\b)[^,.;!?\"])+?)"
                    r"(?:\s+colou?rs?)?\s+(?:to|into)\s+(?:be\s+)?" + col + r"(?:\s+colou?r)?(?=\s*(?:[.,;!?]|$|and\s+(?!white\b)))", re.I)
    return rx.sub(lambda m: "recolour %s to %s" % (m.group(1).strip(), m.group(2)), text)


_SAYS = re.compile(r"^(?:please\s+)?(?:change|make|edit|update)\s+(.+?)\s+(?:to\s+|so\s+(?:it|that it)\s+)?(?:say|says|read|reads)\s+\"([^\"]{1,200})\"\s*\.?$", re.I)
_TEXT_TO = re.compile(r"^(?:please\s+)?(?:change|replace|swap|edit|update)\s+((?:the\s+)?(?:\w+\s+)?(?:text|words?|writing|lettering|title|caption|headline|name|number)\b[^\"]*?)"
                      r"\s+(?:to|with|for|into)\s+(?:say\s+|read\s+)?\"([^\"]{1,200})\"\s*\.?$", re.I)


def _lettering(text):
    """New words on something already in the picture: the caption's own kind of instruction for it, or None."""
    t = text.replace("\u201c", '"').replace("\u201d", '"').strip()
    m = _SAYS.match(t) or _TEXT_TO.match(t)
    if not m:
        return None
    what, words = m.group(1).strip(), m.group(2)
    if not re.search(r"\b(?:text|words?|writing|lettering|title|caption|headline|name|number)\b", what, re.I):
        what = "the text on " + what
    return _caption('Image 1, %s changed to "%s".' % (what, words),
                    [{"type": "text_reference:text_modify",
                      "desc": 'Change %s in image 1 to "%s", spelled exactly, in the same lettering style, size and place.' % (what, words)}])


def _caption(high, changes, keeps=None, style=None, style_keeps=None):
    return json.dumps({"instruction_caption": {
        "high_level_instruction": high, "content_change_instructions": changes,
        "content_that_stay_the_same": keeps if keeps is not None else [
            {"type": "background_reference", "desc": "The background and setting of image 1, with the same objects in the same places."}],
        "style_change_instructions": style or [],
        "style_that_stay_the_same": style_keeps if style_keeps is not None else [
            {"type": "style_reference", "desc": "The lighting, colours, camera angle, framing and photographic look of image 1."}],
    }}, ensure_ascii=False, separators=(",", ":"))


# ---------------------------------------------------------------- a new place
# "she is sitting in a busy cafe drinking a coffee" wants the cafe. The pack reads it as a new pose and keeps the old room,
# so a request that puts somebody somewhere new gets its own caption: the place is replaced, the rest is your own words.
_VENUES = (r"hotel (?:room|lobby|bar)|car park|parking (?:lot|garage)|(?:train|bus|subway|petrol|gas) (?:station|stop)|swimming pool|ice rink|football pitch|golf course|"
           r"shopping (?:mall|centre|center)|art gallery|coffee house|tea room|diner|bakery|gallery|spa|barn|warehouse|canteen|cafeteria|cave|waterfall|corridor|sauna|"
           r"tent|campsite|cabin|palace|temple|zoo|aquarium|arcade|casino|terrace|patio|cliff|vineyard|lighthouse|harbou?r|pier|canyon|countryside|skyscraper|courtyard|"
           r"ballroom|boxing ring|racetrack|runway|greenhouse|orchard|laundrette|laundromat|salon|lift|elevator|canal|fairground|theme park|theatre|theater")
_CITIES = SCENERY.COUNTRIES + r"|tokyo|paris|london|new york|venice|rome|dubai|las vegas|los angeles|miami|barcelona|amsterdam|berlin|hong kong|times square|manchester"
_PLACE = r"(?:%s|%s|%s)" % (SCENERY.WORDS, _VENUES, PLAIN._PLACES)
_NOT_PLACE = (r"(?!\s+(?:(?:from|in|of)\s+(?:image|picture|photo)\b|(?:(?:[\w-]+\s+){0,2})(?:seat|chair|bench|lamp|table|counter|stool|bag|window|towel|sign|poster|scene from|style|themed?|%s|%s)\b))"
              % (PLAIN._GARMENT, PLAIN._ADDED))
_WHEN = (r"(?:\s+(?:at|in|on|during|by)\s+(?:an?\s+|the\s+)?(?:\w+\s+)?(?:sunset|sunrise|dawn|dusk|golden hour|night(?: ?time)?(?! out)|midnight|evening(?: ?time)?|morning|afternoon|noon|"
         r"day ?time|winter|summer|autumn|spring|rain|snow|fog|moonlight|candle ?light))")
_AT = r"(?:(?:at|on) the (?:very )?(?:top|bottom|edge|foot|end) of|in the middle of|in front of|on top of|inside|outside|through|along|down|across|beside|near|by|in|at|on%s)"
_SPOT = lambda more="": re.compile(
    r"\b(?P<prep>" + _AT % more + r")\s+(?P<place>(?:(?P<a>an?|some)\s+(?:(?!(?:in|on|at|by|near|of|with|and|from)\b)[\w'-]+\s+){0,4}?" + _PLACE + r"|(?P<the>the)\s+(?:[\w'-]+\s+){0,2}?(?P<v>" + _PLACE + r")"
    r"|(?:space|the snow|church|school|(?:[\w-]+\s+)?(?:" + _CITIES + r")))\b" + _NOT_PLACE
    + r"(?:\s+in\s+(?:" + _CITIES + r")\b)?" + _WHEN + r"?)", re.I)
_SPOT_STATE, _SPOT_PUT = _SPOT(), _SPOT(r"|into|onto|to")
_THINGS = r"\b(?:dog|cat|puppy|kitten|horse|bird|robot|car|truck|motorbike|motorcycle|bike|bottle|product|toy|doll|statue)\b"
_OWN_ROOM = re.compile(r"^(?:kitchen|bedroom|bathroom|living room|lounge|dining room|hallway|corridor|office|studio|garden|stage|car|classroom|balcony|patio|terrace|shop|store|room|lift|elevator)$", re.I)
_WHO_IS = (r"(?:she|he|they|(?:the|an?|this|my)\s+(?:[\w-]+\s+){0,2}?(?:woman|man|girl|boy|lady|guy|person|couple|bride|groom|model|subject|dog|cat|puppy|kitten|horse|bird|robot|car|truck|"
           r"motorbike|motorcycle|bike|bottle|product|toy|doll|statue)(?:\s+from\s+image\s+\d)?)")
_STATE = re.compile(r"^(?:(?:and|now|then|so|but|please|also)\s+)*(?:(?P<who>%s)\s*(?:'s|’s|'re|is|are|should be|must be)\s+(?:now\s+)?(?P<rest>.+)|an?\s+(?:[\w-]+\s+){0,2}?(?P<a_who>woman|man|girl|boy|lady|guy|person|couple|bride|groom|dog|cat)\s+(?P<doing>\w+ing\b.+)|(?P<bare>(?:sitting|standing|lying|walking|running|"
                    r"dancing|posing|leaning|kneeling|relaxing|sunbathing|drinking|eating|reading|riding|driving|swimming|working|shopping)\b.+))$" % _WHO_IS, re.I | re.S)
_PUT = re.compile(r"^(?:(?:and|now|then|so|but|please|also|can you|could you)\s+)*(?:put|place|make|have|show|move|take|send|bring|set|picture|imagine|transport)\s+"
                  r"(?P<who>her|him|them|(?:the|this|my)\s+(?:[\w-]+\s+){0,2}?(?:woman|man|girl|boy|lady|guy|person|couple|bride|groom|model|subject|dog|cat|puppy|kitten|horse|bird|robot|car|truck|"
                  r"motorbike|motorcycle|bike|bottle|product|toy|doll|statue)(?:\s+from\s+image\s+\d)?)\s+(?:(?:to )?(?:look like (?:she|he|they)(?:'s| is| are)|be|is)\s+)?(?P<rest>.+)$", re.I | re.S)
_ONLY_POSTURE = re.compile(r"^(?:(?:now|just|sitting|standing|lying|walking|running|posing|relaxing|sunbathing|swimming|down|up|alone|out|sit|stand|lie|walk|run|pose|relax)\s*)*$", re.I)
# "lying on a towel on the beach", "eating ice cream at the seaside": still about where they are
_STILL_THERE = re.compile(r"^(?:(?:now|just)\s+)?(?:(?:sitting|standing|lying|relaxing|sunbathing|asleep|sleeping)(?:\s+(?:down|up))?\s+(?:on|in|by|under|next to)\s+an?\s+(?:[\w-]+\s+){0,2}?(?:%s|campfire|tree|umbrella|parasol)(?:\s+by\s+an?\s+[\w-]+)?"
                          r"|(?:eating|drinking|reading|feeding|flying|building|chasing|throwing|selling|buying|picking)\s+(?:(?!(?:in|on|at|by|with|from)\b)[\w'-]+\s*){1,5}(?:\s*with\s+[\w' -]+)?)$" % SCENERY._SEATS, re.I)
_NOT_THERE = re.compile(r"\b(?:look\w*|star(?:e|es|ing)|gaz\w+|point\w*|wav\w+)\s+(?:out\s+|back\s+|up\s+|down\s+)?$|\b(?:not|never|no longer|without)\b|n't\b|"
                        r"\b(?:photo|picture|poster|painting|drawing|print|printed|image(?! \d)|tattoo|logo|postcard|book about|dream\w*|think\w*|screen|tv)\b", re.I)
_SAME_PLACE = re.compile(r"\b(?:keep|same|leave|don'?t change|do not change)\b[^.;]*\b(?:background|room|place|setting|scene|location|surroundings)\b", re.I)
_KEEP = re.compile(r"^(?:and\s+|but\s+|please\s+)?(?:keep\w*|maintain\w*|preserv\w+|don'?t change|do not change|leave)\b", re.I)
_ING = {"sit": "sitting", "lie": "lying", "lay": "lying", "run": "running", "swim": "swimming", "shop": "shopping", "drive": "driving", "ride": "riding", "dance": "dancing",
        "pose": "posing", "smile": "smiling", "take": "taking", "have": "having", "use": "using", "bike": "biking", "hike": "hiking", "write": "writing", "jog": "jogging"}
_VERBS = set("stand walk lean kneel relax drink eat read hold work play cook look wait sleep rest jump climb talk wear carry fish surf ski paint".split()) | set(_ING)
_SEATED = re.compile(r"\b(?:caf[eé]|coffee (?:shop|house)|tea room|restaurant|bar|pub|diner|bakery|canteen|cafeteria|library|office|classroom)\b", re.I)


# one long sentence is often several: "put her in a cafe, the cafe is busy, she is drinking ..."
_CLAUSE = re.compile(r"\s+(?:and|but)\s+(?=(?:she|he|they)(?:\s+(?:is|are)\b|['’](?:s|re)\b))|\s*,\s+(?:(?:and|but|also|then)\s+)*(?=(?:(?:she|he|they|it|there)(?:\s+(?:is|are|has|have)\b|['’](?:s|re)\b)|(?:the|her|his|their)\s+(?:[\w-]+\s+){1,3}?(?:is|are|has|have)\b))", re.I)
_WANT = re.compile(r"(^|[.!?;\n]\s*)(?:please\s+)?(?:(?:i|we)(?:['’]d|\s+would)?\s+(?:want|like|need)|let|get)\s+(?=(?:her|him|them|the|this|my)\b)", re.I)
_DOES_IT = re.compile(r"\b(she|he|they)\s+(%s)(e?s)?\b" % "|".join(sorted(_VERBS - {"have", "use", "take", "wear", "hold", "look", "rest", "work"}, key=len, reverse=True)), re.I)


def _tidy(text):
    """The same request in the form the reader knows: "is sat" -> "is sitting", "she sits" -> "she is sitting", "I want her to sit" -> "have her sit"."""
    text = re.sub(r"\b(is|are|be|being|was)\s+sat\b|(?<=['’]s )sat\b", lambda m: (m.group(1) + " " if m.group(1) else "") + "sitting", text, flags=re.I)
    text = re.sub(r"\b(is|are|be|being)\s+stood\b", r"\1 standing", text, flags=re.I)
    text = re.sub(r"\b(sitting|standing)\s+(?=(?:leaning|drinking|eating|reading|holding|looking|talking|smiling)\b)", r"\1 and ", text, flags=re.I)
    text = _WANT.sub(r"\1have ", text)
    text = re.sub(r"\b(have (?:her|him|them|the [\w ]{1,20}?)) to (?!the\b|an?\b)", r"\1 ", text, flags=re.I)
    return _DOES_IT.sub(lambda m: "%s %s %s" % (m.group(1), "are" if m.group(1).lower() == "they" else "is", _ING.get(m.group(2).lower(), m.group(2) + "ing")), text)


def _parts(text):
    return [c.strip(" ,") for p in re.split(r"(?<=[.!?;])\s+|\n+", text.strip()) for c in _CLAUSE.split(p) if c.strip(" ,.")]


def _spot(text):
    """(sentence match, place match, the other sentences) when the words put the subject in another place, else None."""
    parts = _parts(text)
    for i, p in enumerate(parts):
        p = re.sub(r"^" + _WHEN + r"\s*,?\s+", "", " " + p.rstrip(" .!?;"), flags=re.I).strip()       # "at night she is in ..."
        m, put = _STATE.match(p), False
        if not m:
            m, put = _PUT.match(p), True
        if not m:
            continue
        rest = m.group("rest") or m.groupdict().get("bare") or m.groupdict().get("doing")
        for s in (_SPOT_PUT if put else _SPOT_STATE).finditer(rest):
            before = rest[:s.start()]
            if _NOT_THERE.search(before):
                continue
            # "the kitchen" can be the room in the photo, and "the beach" after other words can describe what's there
            if s.group("the") and (_OWN_ROOM.match(s.group("v")) or not (_ONLY_POSTURE.match(before.strip()) or _STILL_THERE.match(before.strip()) or (before.strip() and SCENERY.doing(_start(before) or ""))
                                                                                                         or (put and re.match(r"(?:on|in|at|by|under|next to)\s+an?\s", before, re.I)))
                                   or not re.match(r"\s*(?:$|,?\s*(?:and\s+|while\s+)?(?:\w+ing|with|at|during)\b)", rest[s.end():], re.I)):
                continue
            return m, rest, s, [q for j, q in enumerate(parts) if j != i]
    return None


def _activity(text):
    """"she is surfing": no place in the words, but it can only be done in one. (sentence match, rest, the place, the other sentences) or None."""
    parts = _parts(text)
    for i, p in enumerate(parts):
        p = p.rstrip(" .!?;")
        m = _STATE.match(p) or _PUT.match(p)
        if not m:
            continue
        rest = _start(m.group("rest") or m.groupdict().get("bare") or m.groupdict().get("doing")) or ""
        hit = SCENERY.doing(rest)
        if hit and hit[1] and re.match(r"(?:(?:now|out|happily|alone)\s+)*$", rest[:hit[0].start()], re.I) and not re.search(r"\b(?:in|at|on|through|inside|outside)\s+(?:the|her|his|this|my|an?)\s+(?!(?:water|sea|ocean|waves?|ice|snow|slopes?|board|surfboard|snowboard)\b)", rest[hit[0].end():], re.I):
            return m, rest, hit[1], [q for j, q in enumerate(parts) if j != i]
    return None


def _start(rest):
    """The words after "she is" / "put her", so that they read on from "is"; None when they can't."""
    first = rest.split()[0].lower()
    if first == "as":
        rest, first = rest[3:].strip(), ""
    doing = SCENERY.doing(rest)
    if doing and not doing[0].start():
        return rest
    if first in ("to", "into", "onto"):
        return ("in " if first == "into" else "on " if first == "onto" else "at ") + rest.split(None, 1)[1]
    if first in _VERBS:
        return _ING.get(first, first + "ing") + rest[len(first):]
    if first.endswith("ing") or re.match(r"(?:%s)\b" % (_AT % ""), rest, re.I) or first in ("now", "alone", "seated", "dressed", "outdoors", "outside", "asleep"):
        return rest
    return rest if re.match(r"an?\s+(?!(?:bit|little|lot|woman|man|girl|boy|lady|guy|person|few)\b)[\w-]+(?:\s+[\w-]+)?\s+(?:in|on|at|inside)\b", rest, re.I) else None


_TWO = re.compile(r"\bthe\s+(?:[\w-]+\s+){0,2}?(?:woman|man|girl|boy|lady|guy|person)\s+(?:from|in)\s+image\s+\d\s+and\s+the\s+(?:[\w-]+\s+){0,2}?(?:woman|man|girl|boy|lady|guy|person)\s+(?:from|in)\s+image\s+\d\b", re.I)


def _when(text, place):
    """The light the request gives the place ("at night"), unless the place already says it."""
    light = PLAIN._LIGHT.search(place) or re.search(_WHEN, " " + text, re.I)
    return bool(light), "" if not light or PLAIN._LIGHT.search(place) else light.group(0).lower().rstrip()


def new_place(text):
    """Every edit model: {"place", "prep", "thing", "image"} when the words put the subject somewhere new, else None.
    thing = "the dog" when it is not a person; image = the picture that subject comes from. The same reading new_scene writes Ideogram's caption from."""
    text = re.sub(r"<?\b(?:picture|photo|pic)\s+(\d)\b>?", r"image \1", re.sub(r"[ \t]+", " ", text or ""), flags=re.I).strip()
    if not text or len(text.split()) > 110 or "{" in text or _SAME_PLACE.search(text) or CB.left_out(text):
        return None
    text = _tidy(text)
    hit = _spot(_TWO.sub("they", text)) or _activity(_TWO.sub("they", text))
    if not hit:
        return None
    m, _rest, s, others = hit
    if isinstance(s, str):
        place, prep, light = s, "in", SCENERY.light("", text)
    else:
        place, prep = s.group("place").strip(), s.group("prep").lower()
        place, _left = _describe(place, others)
        place += _when(text, place)[1]
        light = SCENERY.light(place, text)
    who = (m.groupdict().get("who") or m.groupdict().get("a_who") or "").lower()
    thing = re.search(_THINGS, who)
    return {"place": place, "look": s if isinstance(s, str) else SCENERY.look(place, text), "light": light, "prep": {"into": "in", "onto": "on", "to": "at"}.get(prep, prep), "thing": "the " + thing.group(0) if thing else "",
            "image": int((re.search(r"image (\d)$", who) or [0, 1])[1])}


def _describe(place, others):
    """"The cafe is busy" says what the place is like: it joins the place ("a busy cafe"). (place, the sentences left over)."""
    word = re.search(_PLACE + r"$", re.sub(_WHEN + r"$", "", " " + place, flags=re.I).strip(), re.I)
    left = []
    for q in others:
        m = word and re.match(r"(?:the|this)\s+(?:place|%s)\s*(?P<v>'s|’s|is|looks|has)\s+(?P<x>[^.;]+?)[ .!?;]*$" % re.escape(word.group(0)), q, re.I)
        if not m:
            left.append(q)
        elif m.group("v").lower() == "has":
            place += " with " + m.group("x")
        elif re.match(r"(?:(?:very|really|quite|all)\s+)?[\w-]+(?:(?:\s+and|,)\s+[\w-]+)?$", m.group("x")):
            extra = re.sub(r"^(?:very|really|quite|all)\s+", "", m.group("x"), flags=re.I)
            art = re.match(r"(?:an?|the)\s+", place, re.I)
            place = ("an " if re.match(r"[aeiou]", extra, re.I) else "a ") + extra + " " + place[art.end():] if art else place + ", " + extra
        else:
            place += ", " + m.group("x")
    return place, left


_BARE_TABLE = re.compile(r"^(?:the|her|his|their)\s+(?P<t>table|desk|counter)(?: ?top)?\s+is\s+(?:completely\s+|totally\s+|otherwise\s+)?(?:clear|empty|bare|clean|clutter[- ]free)\b(?:\s+(?:and|but)\s+(?P<more>.+))?$", re.I)
_IT_IS = re.compile(r"^it(?:'s|’s| is)\s+(?:a\s+)?(?:\w+\s+){0,2}?(?:raining|snowing|foggy|misty|stormy|sunny|night(?: ?time)?|evening|morning|afternoon|sunset|sunrise|dusk|dawn|dark outside)(?:\s+(?:outside|day))?$", re.I)


def _added(text, scene, p, o, drinks, doing):
    """One entry for each new thing the request names or needs, with a look and a place of its own, the way Ideogram's guide asks."""
    found = SCENERY.things(text)
    tables = [t for t in found if t["kind"] == "table"]
    out, in_hand, gear = [], 0, ""
    if doing and doing[3]:
        noun, desc = doing[3]
        named = re.search(r"\b(an?|one|the|her|his|their)\s+((?:(?!(?:in|on|at|with|of|and)\b|\w+ing\b)[\w'-]+\s+){0,2}?)%s\b" % re.escape(noun), text, re.I)
        if not (noun in ("horse", "dog", "bike", "motorbike", "car") and named and named.group(1).lower() in ("the", "her", "his", "their")):      # "the horse" is the one in the photo
            own = named.group(2).strip() if named else ""
            gear = noun
            desc = re.sub(r"^.*?\b%s\b" % re.escape(noun), ("an " if own[:1].lower() in tuple("aeiou") else "a ") + own + " " + noun, desc, count=1) if own else desc
            out.append("Add %s." % desc.format(p=p, o=o))
    for t in found:
        own = re.match(r"(?:the|her|his|their)\b", t["np"], re.I)
        # "her phone" may be the one in the photo, and a hospital already has its bed
        if t["noun"] == gear or (t["kind"] == "hand" and own) or (t["noun"] == "bed" and re.search(r"\bbed\b", scene)):
            continue
        if t["kind"] in ("drink", "food", "hand"):
            if t["kind"] == "drink" and drinks:
                where = "held up at %s mouth in one hand" % p
            elif t["noun"] in ("umbrella",):
                where = "above %s head" % p
            elif t["noun"] in ("laptop", "menu", "candle", "suitcase"):
                where = "in front of " + o
            else:
                where = "in %s %s" % (p, "other hand" if in_hand else "hands" if t["noun"] in ("newspaper", "magazine", "book") else "hand")
            in_hand += 1
            over = re.search(r"\b%s\s+(above|over)\s+(?:just\s+)?(?:an?|the|her|his)\s+(?:[\w-]+\s+){0,3}?(plate|table|bowl)\b" % re.escape(t["noun"]), text, re.I)
            if over:
                where += ", above the " + over.group(2).lower()
        elif t["kind"] == "seat":
            where = "under " + o
        elif t["kind"] == "table":
            where = "in front of " + o
        else:
            where = "on the %s in front of %s" % (tables[0]["noun"], o) if tables else "in front of " + o
        look = t["look"]
        if t["kind"] == "dish":
            on = re.search(r"\b%s\s+((?:covered (?:in|with)|full of|with|of)\s+(?:(?!on\b|and\b|while\b)[\w'-]+\s*){1,4})" % re.escape(t["noun"]), text, re.I)
            look += " " + on.group(1).strip() if on else ""
        out.append("Add %s, %s." % (look, where))
    return out[:7], found


def new_scene(text, n_images, look=None):
    """The caption for the subject in a new place, or None when the words don't ask for one. look: kept for callers; scenery.py has the places."""
    text = re.sub(r"[ \t]+", " ", text or "").strip()
    if not text or len(text.split()) > 110 or "{" in text or _SAME_PLACE.search(text) or CB.left_out(text):
        return None
    text = _tidy(text)
    two = _TWO.search(text)                    # "the woman from image 1 and the man from image 2 are sitting in a cafe"
    text = _TWO.sub("they", text)
    hit = _spot(text) or _activity(text)
    if not hit:
        return None
    m, rest, s, others = hit
    r = PLAIN.read(text, 1, "edit")
    r["plural"] = r["plural"] or bool(two)
    who, named = r["who"], (m.groupdict().get("who") or ("the " + m.group("a_who") if m.groupdict().get("a_who") else "")).strip()
    noun = re.sub(r"^(?:an?|this|my)\s+", "the ", named, flags=re.I).lower() if re.match(r"(?:the|an?|this|my)\b", named, re.I) else ""
    thing = bool(re.search(_THINGS, noun))
    noun = noun or {"they": "the people" if r["plural"] else "the person", "them": "the people" if r["plural"] else "the person"}.get(named.lower(), "") or who.noun
    noun = two.group(0).lower() if two else noun
    ref = noun if re.search(r"from image \d$", noun) else noun + " from image 1"
    rest = _start(rest)
    if not rest:
        return None
    if isinstance(s, str):
        place = scene = s
        light = SCENERY.light("", text) if any(rx.search(text) for rx, _i, _o in SCENERY._TIMES) else "natural daylight"
    else:
        place, others = _describe(s.group("place").strip(), others)
        place += _when(text, place)[1]
        scene, light = SCENERY.look(place, text), SCENERY.light(place, text)
    S, p, o = ("It", "its", "it") if thing else (who.s[:1].upper() + who.s[1:], who.p, who.o)
    are = who.s == "they"
    verb = "are" if not thing and are and (two or noun == "the people") else "is"
    does = [ref[:1].upper() + ref[1:] + " " + verb + " " + rest.rstrip(".") + "."]
    others_said, added_first, bare_table = [], [], ""
    for q in others:
        q = q.rstrip(" .!?;")
        bare = _BARE_TABLE.match(q)
        if _KEEP.match(q) or _IT_IS.match(q):
            continue                               # kept anyway, or already in the light and weather of the place
        if bare:
            bare_table, q = bare.group("t").lower(), (bare.group("more") or "").strip()
            later = re.search(r"\b(?:she|he|they)\s+(?:is|are)\b.*$", q, re.I)      # "... and only has a plate and she is leaning on it"
            q = later.group(0) if later else ""
            if not q:
                continue
        there = re.match(r"there(?:\s+(?:is|are)|['’]s)\s+(.+)$", q, re.I)
        if there:
            added_first.append("Add %s." % there.group(1))
        elif _STATE.match(q):
            does.append(q[:1].upper() + q[1:] + ".")
        else:
            others_said.append(q[:1].upper() + q[1:] + ".")
    added = []
    if not thing and not r["plural"]:          # what a short request leaves out
        said = " ".join([rest] + others)
        doing = SCENERY.doing(said)
        acts, keys = [], set()
        for a in r["actions"]:
            if a[0] not in keys:                    # drinking said twice is still one cup
                acts.append(a)
                keys.add(a[0])
        added, found = _added(text, scene, p, o, "drink" in keys, doing)
        seat = next((t["noun"] for t in found if t["kind"] == "seat"), "")
        sits = re.search(r"\b(?:sit\w*|seated)\b", said, re.I)
        table = next((t["noun"] for t in found if t["kind"] == "table"), "")
        if doing:
            does.append(_sentence(doing[2].format(S=S, p=p, o=o, s="" if are else "s", es="" if are else "es")))
        elif sits and not seat and (_SEATED.search(place) or table):
            does.append("%s %s on a chair, hips on the seat, knees bent and feet on the floor%s." % (S, "sit" if are else "sits", ", with the %s in front of %s" % (table, o) if table else ""))
            added.append("Add a wooden chair with a straight back, under %s." % o)
        elif seat and not r["pose"] and re.fullmatch(r"bench|chair|stool|armchair|sofa|couch|throne|swing|lounger|deckchair", seat):
            does.append("%s %s on the %s, hips on the seat and knees bent." % (S, "sit" if are else "sits", seat))
        if sits and table and re.search(r"\blean\w*\s+(?:\w+\s+)?(?:on|over|against)\b", said, re.I):
            does.append("%s elbows rest on the %s and %s upper body leans toward it." % (p[:1].upper() + p[1:], table, p))
        for a in acts:
            if a[2] and not (doing and a[0] in ("piano", "instrument")):
                does.append(a[2].rstrip(".") + ".")
        food = next((t for t in found if t["kind"] == "food"), None)
        held = re.search(r"\bholding\s+((?:an?|the|her|his|some)\s+(?:(?!(?:and|while|in|at|on|with|above|over)\b)[\w'-]+\s*){1,5})", text, re.I)
        if "drink" in keys and not PLAIN.held_as_one(text):
            if food and re.search(r"\bhold\w*\b[^.]*\b%s\b" % re.escape(food["noun"]), text, re.I):
                over = re.search(r"\b%s\s+(?:above|over)\s+(?:an?|the|her|his)\s+(?:[\w-]+\s+){0,3}?(plate|table|bowl)\b" % re.escape(food["noun"]), text, re.I)
                does.append("%s other hand holds the %s%s." % (p[:1].upper() + p[1:], food["noun"], " above the " + over.group(1).lower() if over else ""))
            elif held and not re.search(r"\b(?:cup|mug|glass|coffee|tea|drink|bottle|can|beer|wine)\b", held.group(1), re.I):
                does.append("%s other hand holds %s." % (p[:1].upper() + p[1:], held.group(1).strip()))
        if bare_table:
            on = [SCENERY.name(t) for t in found if t["kind"] == "dish"]
            added = [a for a in added if not re.match(r"Add (?:[\w'-]+ )+?%s, in front" % bare_table, a)]
            own = next((t["look"] for t in found if t["noun"] == bare_table), "a wooden " + bare_table)
            added.insert(0, "Add %s, in front of %s, its smooth bare top holding only %s." % (own, o, " and ".join(on)) if on else "Add %s with a smooth bare top, in front of %s." % (own, o))
    change = [{"type": "background_variation",
               "desc": "Replace the entire background and setting of image 1 with %s, filling the whole frame from edge to edge around %s." % (scene, ref)},
              {"type": "object_reference:object_modify" if thing else "character_reference:character_modify", "desc": " ".join(does)}]
    change += [{"type": "object_add", "desc": q} for q in added + added_first]
    change += [{"type": "general_edits", "desc": q} for q in others_said]
    if thing:
        keeps = [{"type": "object_reference:object_same", "desc": "%s, with the same shape, colours and details." % (ref[:1].upper() + ref[1:])}]
    else:
        same = ["face and identity"] + ([] if r["hair"] else ["hairstyle"]) + ["skin tone"] + ([] if r["body"] else ["natural build"])
        if re.match(r"an?\s", rest, re.I):
            pass                                   # "she is a queen ...": her clothes follow from that
        elif not r["wear"] and not r["named"]:
            same.append("exact outfit")
        elif r["one_item"] or r["wear_kind"] == "add":
            same.append("other clothes")
        keeps = [{"type": "character_reference:character_same", "desc": "%s, with the same %s and %s." % (ref[:1].upper() + ref[1:], ", ".join(same[:-1]), same[-1])}]
        if two:
            keeps.append({"type": "character_reference:character_same", "desc": "Each person appears once, with their own face, hair, build and clothes from their own image."})
        if not r["plural"]:
            keeps.append({"type": "character_reference:character_same", "desc": "%s has exactly two arms and two hands with five fingers each." % (ref[:1].upper() + ref[1:])})
    high = "The same %s, now %s%s." % (ref[4:] if ref.startswith("the ") else ref, rest.rstrip("."), " in " + re.split(r" with |, ", s)[0] if isinstance(s, str) else "")
    return {"how": "text", "why": "a new place: " + place, "snap": False, "caption": _caption(
        high, change, keeps,
        [{"type": "color_palette", "desc": "From the light and colours of image 1 to %s, which falls on %s too." % (light, noun)}],
        [{"type": "style_reference", "desc": "The same photographic look and art style as image 1."}])}


def _sentence(t):
    return t[:1].upper() + t[1:].rstrip(".") + "."


def _only_place(text):
    """"put her in a cafe": nothing but the place is asked for (the pack does that one well)."""
    r = PLAIN.read(text, 1, "edit")
    return not (SCENERY.doing(text) or r["pose"] or r["facing"] or r["actions"] or r["hands"] or r["wear"] or re.search(r"\b(?:hold|carry|carri|with|wear|\w+ing)\w*\b", text, re.I))


# ---------------------------------------------------------------- does the reading match the words?
_GONE = re.compile(r"\b(?:remove|delete|erase|get rid|take|takes|without|no|lose|cut|replace|swap|exchange|instead|gone)\b", re.I)
_HOLDS = re.compile(r"\b(?:hold\w*|carr\w+|hands?|drink\w*|sip\w*|eat\w*|grab\w*|pick\w*|grip\w*|arms?)\b", re.I)
_ODD = re.compile(r"\b(?:a|an) (?:more|some|the|two|three|four|another|any|many|new colour)\b|\b(?:a|an) (?:left|right)[.,]|\bthe (?:it|this|that)\b|QTEXT\d|\bNone\b"
                  r"|\bwith an? (?:cover|front|top|side) of\b|Recolour [^.]*?\band\b[^.]*? (?:from|of) ", re.I)
_ON_A_PERSON = re.compile(r"\b(?:hair|beard|moustache|mustache|eyes?|lips|nails|face|skin|freckles|make-?up|lipstick|tattoos?|smil\w+|expression)\b", re.I)
_SMALL = set("""change make turn into with from that this them they their then than also just only have look looks like more most some
image photo picture pictures photograph please want would could should keep everything else same exactly unchanged rest leave
replace swap remove delete erase take away background colour color recolour recolor there where while being very really
wearing wears holding holds standing sitting around little give""".split())


def _missing(text, cap):
    """Words of the request that are nowhere in the caption (quoted words count too)."""
    low = cap.lower()
    return [w for w in re.findall(r"[a-z]{4,}", text.lower()) if w not in _SMALL and w[:max(4, len(w) - 2)] not in low]


def read(text, n_images, e, painted=False, stay=False):
    """How this request should go out: somewhere new, or the pack's reading (_read). e None = the pack isn't installed.
    stay: you picked Precise image edit, so it is always a change inside your photo."""
    scene = None if painted or stay else new_scene(text, n_images, e.L.PLACES if e else None)
    if scene and e and _only_place(text):
        plan = _read(text, n_images, e)
        if any(look in (plan.get("caption") or "") for look in e.L.PLACES.values()):      # a place the pack can describe
            return plan
    if scene:
        return scene
    return _read(text, n_images, e, painted) if e else {"how": None, "why": "Smart Edit isn't installed"}


def _read(text, n_images, e, painted=False):
    """{"how": "node" | "text", "prompt", "subject", "caption"} or {"how": None, "why"}: how this request should go out."""
    text = re.sub(r"\s+", " ", text or "").strip()
    if not text:
        return {"how": None, "why": "no words"}
    done = _lettering(text) if n_images == 1 else None
    if done:
        return {"how": "text", "caption": done, "why": "new lettering"}
    if PLAIN.held_as_one(text):
        return {"how": None, "why": "one thing held: the pack would fill both hands"}
    asked = phrase(text, e)
    mode = "multi" if n_images > 1 else "box" if painted else "precise"

    def build(subject):
        with _LOCK:
            cap, why, is_json, _snap = e.build(asked, subject=subject, keep_extra="", n_refs=n_images, vision={"light": "", "people": []}, mode=mode)
        build.snap = _snap
        return cap, why, is_json
    cap, why, is_json = build("auto")
    if not is_json:
        return {"how": None, "why": "not an edit it knows"}
    named = "no person named; pronoun '-'" not in why and "the subject is the image-1 person" not in why
    subject = "auto"
    if not named and (e.CLOTH_RE.search(asked) or _ON_A_PERSON.search(asked)):
        subject = "person"                 # somebody is wearing it, but the request doesn't say who
        cap, why, is_json = build(subject)
        named = True
    k = json.loads(cap)["instruction_caption"]
    changes = k["content_change_instructions"] + k["style_change_instructions"]
    said = " ".join([k["high_level_instruction"]] + [c["desc"] for c in changes])
    if not changes:
        return {"how": None, "why": "nothing to change found"}
    if "NOT UNDERSTOOD" in why or "verifier issues" in why or _ODD.search(said):
        return {"how": None, "why": "not understood"}
    types_ = {c["type"] for c in changes}
    if any(t.endswith("_remove") for t in types_) and not _GONE.search(asked):
        return {"how": None, "why": "read as a removal"}
    if re.search(r"\bwithout\b", said) and not _GONE.search(asked):
        return {"how": None, "why": "read as a removal"}
    if any(t.endswith("_remove") for t in types_) and e.CLOTH_RE.search(asked):
        return {"how": None, "why": "clothing taken off: your own words, as before"}
    if re.search(r"\b(?:hold(?:s|ing)?|hands?)\b", said) and "Change the pose of" not in said and not _HOLDS.search(asked) \
            and not (re.search(r"\b(?:give|hand)\b", asked, re.I) and e.HELD_RE.search(asked)):
        return {"how": None, "why": "read as something held"}
    if "background_variation" in types_ and re.search(r"\b(?:move|shift|slide)\b", asked, re.I):
        return {"how": None, "why": "a move read as a new place"}
    if _missing(asked, cap):
        return {"how": None, "why": "left out: " + ", ".join(_missing(asked, cap)[:4])}
    if named:
        if painted:
            return {"how": "text", "caption": cap, "snap": build.snap, "why": "a person, in the painted area"}
        return {"how": "node", "prompt": asked, "subject": subject, "caption": cap, "why": "a person"}
    if "general_edits" in types_ and not k["style_change_instructions"]:
        return {"how": None, "why": "nothing to add to your own words"}
    # nobody is mentioned: the caption without the lines about "the woman"
    who = re.compile(r"\bthe woman from image 1\b", re.I)
    for c in changes:
        c["desc"] = who.sub("the main subject of image 1", c["desc"]) if c["type"] == "background_variation" else c["desc"]
    if any(who.search(c["desc"]) for c in changes):
        return {"how": None, "why": "read as about a person"}
    keeps = [c for c in k["content_that_stay_the_same"] if c["type"] != "character_reference:character_same"]
    if "background_variation" in types_:
        keeps.insert(0, {"type": "object_reference:object_same",
                         "desc": "The main subject of image 1, exactly as it is, with the same shape, size, position and details."})
    if any(re.match(r"Recolour the (?:background|whole|entire)\b", c["desc"], re.I) for c in changes):
        keeps = [c for c in keeps if c["type"] != "background_reference"]
    high = re.sub(r"^The same woman from image 1\b", "Image 1", k["high_level_instruction"])
    return {"how": "text", "why": "nobody mentioned", "snap": build.snap, "caption": _caption(
        high, k["content_change_instructions"], keeps, k["style_change_instructions"], k["style_that_stay_the_same"])}


# ---------------------------------------------------------------- in the workflow
def wire(g, plan, n_images, snap_ok, same_shape):
    """Put the plan into a filled Ideogram edit workflow (after ideogram.wire)."""
    if plan["how"] == "text":
        g["prompt"]["inputs"]["value"] = plan["caption"]
        if not plan.get("snap", True) and "use_snap" in g:         # a new background, weather or look: old pixels would show through
            g["use_snap"]["inputs"]["switch"] = False
        return
    multi = n_images > 1
    inputs = {"prompt": ["prompt", 0], "image": ["img1", 0], "subject": plan["subject"], "keep": "", "use_pose_model": True,
              "prepare_reference": True, "snapback_mode": "auto", "enabled": True, "hold_figure": True}
    if multi:
        inputs["reference_count"] = n_images
    g["prompt"]["inputs"]["value"] = plan["prompt"]
    g["smart"] = {"class_type": NODE_MULTI if multi else NODE, "_meta": {"title": "Smart Edit"}, "inputs": inputs}
    g["use_magic"]["inputs"]["on_false"] = ["smart", 0]
    g["magic_text"] = {"class_type": "PreviewAny", "_meta": {"title": "What Smart Edit wrote"}, "inputs": {"source": ["smart", 0]}}
    # the photo the model sees (a hand that moves is wiped from it); your real photo is kept for putting things back
    g["fit1"]["inputs"]["image"] = ["smart", 1]
    original = ["img1", 0]
    if "full" not in g and same_shape:
        g["photo1"] = {"class_type": "ImageScale", "_meta": {"title": "Your picture"}, "inputs": dict(g["fit1"]["inputs"], image=["img1", 0])}
        original = ["photo1", 0]
        g["snap"]["inputs"]["reference"] = original
    if snap_ok and not multi:
        g["use_snap"]["inputs"]["switch"] = ["smart", 3]
    if same_shape:
        g["lock"] = {"class_type": LOCK, "_meta": {"title": "Smart Lock"},
                     "inputs": {"edited": g["save"]["inputs"]["images"], "original": original, "edit_area": ["smart", 5], "feather": 24, "enabled": True}}
        g["save"]["inputs"]["images"] = ["lock", 0]
    g["ks"]["class_type"] = SAMPLER
    g["ks"]["inputs"].update(vae=["vae", 0], start_image=["smart", 6], shape_hold=["smart", 7], width=g["lat"]["inputs"]["width"],
                             height=g["lat"]["inputs"]["height"], shape_pass=0.85, material_pass=0.65)
