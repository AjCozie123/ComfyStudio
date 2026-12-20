"""Basic words -> a professional prompt, in each model's own way. Automatic only; no language model, instant.

  level(text)              basic | plain | full | pro: how much the person has already described
  finish(text, family)     a new picture: the shot, light and finish a basic prompt leaves out, as that model likes it
  wishes(text)             "make it pop", "more real", "cosy" ... -> what that looks like
  placed(text, ...)        an edit that adds something: size, contact and light, so it belongs in the photo
  quote_text(text)         sign that says open -> sign that says "open" (models only write what is in quotes)
  music(text) / no_music   background music ONLY when it is asked for, described by its instruments
  video_*                  MiniMax H3 and LTX: opening shot, camera, speaker, sound

Sources: MiniMax H3 base prompt guide, Qwen-Image's own prompt rewriter, BFL's FLUX.2 guide, Krea 2's prompting guide,
Lightricks' LTX-2 guide, MOSS-Image. Rules kept throughout: the person's words come first and unchanged, no objects or
people are invented, anything already described is left alone, and a professional prompt gets nothing added.
"""
from __future__ import annotations

import re

_I = re.I


def _rx(s):
    return re.compile(s, _I)


# ------------------------------------------------------------------ what this layer leaves alone
_YOUTH = _rx(r"\b(?:lolis?|lolita\w*|lolicon|shotas?|shotacon|under ?-?age\w*|minors?|pre-?teens?|teen\w*|school ?-?(?:girl|boy|kid)s?|child(?:ren|like)?|kids?|kiddos?|toddlers?|infants?|bab(?:y|ies)|"
             r"(?:little|young|small) (?:girl|boy|daughter|son|sister|brother)s?|(?:[1-9]|1[0-7]) ?-?(?:years?|yrs?|yo)\b(?: ?-?old)?)\b")
_SEXUAL = _rx(r"\b(?:sex\w*|sexy|nude\w*|naked|topless|bottomless|nsfw|porn\w*|erotic\w*|seduct\w*|sensual\w*|provocative\w*|lingerie|panties|thong|g-?string|underwear|bra|undress\w*|strip(?:ping|per|tease)?|"
              r"cleavage|boobs?|breasts?|tits?|titties|nipples?|arse|ass|butt\w*|bum|crotch|genital\w*|vagina|pussy|penis|cock|dick|cum\w*|orgasm\w*|horny|fetish|bdsm|see-?through|up-?skirt|exposed|exposing|revealing|spread legs|legs spread|bikini)\b")
_ALWAYS_OFF = _rx(r"\b(?:lolis?|lolicon|shotas?|shotacon)\b")


_EXPLICIT = _rx(r"\b(?:dildos?|vibrators?|sex toys?|butt ?plug|blow ?job|hand ?job|cum(?:shot|ming)?|orgasm\w*|masturbat\w*|penetrat\w*|penis|cock|dick|vagina|pussy|anal|intercourse|having sex)\b")


def hands_off(text):
    """Nothing is blocked for its subject: every prompt is enriched. The word lists stay as vocabulary
    (_YOUTH is read by the publish checker and by moss_caption's skin wording); only real bugs, personal
    files or the app's setup may stop anything."""
    return False


# ------------------------------------------------------------------ what is already there
_ART = _rx(r"\b(?:illustration|anime|manga|cartoon|comic|paint(?:ing|ed)|oil on canvas|watercolou?r|sketch|drawing|drawn|3d render|render|pixel ?art|vector|clay(?:mation)?|stop[- ]motion|line ?art|ink|charcoal|pastel drawing|ukiyo-e|draw|doodle|paint me|low ?poly|"
           r"disney|pixar|ghibli|simpsons|lego|papercraft|origami|stained glass|mosaic|graffiti|cgi|engraving|art style|concept art|art nouveau|art deco|lego|brick[- ]built|brickbuilt|plasticine|aardman|stop[- ]motion|cgi|3d animated)\b")
_PHOTO = _rx(r"\b(?:photo\w*|photoreal\w*|realis\w*|cinematic|film still|movie still|selfie|polaroid|dslr|35 ?mm|50 ?mm|85 ?mm|kodak|fuji\w*|portra|documentary|editorial|snapshot|raw photo|live[- ]action|black and white|retro|vintage|\d0s style|early 2000s|vhs|camcorder|home video|instant film|instax|webcam|cctv|security cam(?:era)?|night vision|iphone|cell ?phone|phone photo|snapshot|snapchat)\b")
_GRAPHIC = _rx(r"\b(?:(?:birthday|christmas|valentine'?s?|anniversary|thank you|get well|mother'?s day|father'?s day) card|(?:t-?|tee )?shirt design|tattoo design|colou?ring page|logos?|icon|poster|flyer|leaflet|sticker|banner|infographic|diagram|chart|pattern|menu|business card|book cover|album cover|typography|label design|app screen|website|ui design|emblem|badge|greeting card|invitation|thumbnail)\b")
_SHOT = _rx(r"\b(?:close[- ]?up|macro|wide(?:[- ]angle)? (?:shot|view)|medium shot|full[- ](?:body|length)|head ?shot|portrait|waist[- ]up|from (?:above|below|behind|the side|head to toe)|bird'?s[- ]eye|aerial|drone|low angle|high angle|over the shoulder|"
            r"cowboy shot|establishing|overhead|top[- ]down|flat ?lay|point of view|first[- ]person|pov|panoram\w*|zoomed|whole body|selfie|mirror|dutch angle|worm'?s[- ]eye|"
            r"side view|over[- ]the[- ]shoulder|handheld (?:shot|camera)|steady (?:shot|camera)|action[- ]cam\w*|shallow depth of field|blurr\w* background)\b")
_LIGHT = _rx(r"\b(?:\d{1,2}(?::\d\d)? ?[ap]m|sun(?:set|rise|light|lit|ny)|golden hour|blue hour|dawn|dusk|night(?:time)?|midnight|evening|morning|afternoon|noon|mid-?day|day ?(?:time|light)|candle\w*|neon|cloudy|overcast|rain\w*|snow\w*|fog\w*|mist\w*|storm\w*|light(?:ing|s)?|lit|"
             r"backlit|shadows?|spotlight|moon\w*|lamp|dark|bright|flash|studio|glow\w*|string lights|fire(?:light|place)?)\b")
_CAMERA = _rx(r"\b(?:lens|bokeh|depth of field|f/?\d|iso ?\d|focal|sharp focus|shot on|canon|nikon|leica|hasselblad|camera (?:angle|moves|pans|push|pull|follow|orbit|track)\w*|\d+ ?mm)\b")
_COLOUR = _rx(r"\b(?:colou?r (?:palette|grad\w*)|tones?|palette|muted|vibrant|saturated|pastel|monochrome|warm|cool)\b")


def level(text):
    """basic: a few words | plain: an everyday sentence or two | full: well described | pro: written like a brief."""
    t = text or ""
    n = len(t.split())
    k = sum(bool(x.search(t)) for x in (_SHOT, _LIGHT, _CAMERA, _COLOUR)) + bool(_ART.search(t) or _PHOTO.search(t))
    if n >= 80 or (n >= 25 and k >= 4) or (n >= 12 and k >= 5):
        return "pro"
    if n >= 40 or (n >= 18 and k >= 3):
        return "full"
    return "basic" if n <= 12 else "plain"


# ------------------------------------------------------------------ new pictures
_PERSON = _rx(r"\b(?:kids?|lads?|somebody|everyone|clowns?|elf|elves|santa|father christmas|mermaids?|fairy|fairies|superhero(?:es)?|spider-?man|batman|superman|wonder woman|iron man|vampires?|zombies?|cowboys?|cowgirls?|ninjas?|samurai|vikings?|gladiators?|ballerina|"
              r"wedding|selfie|brunette|redhead|receptionist|secretary|electrician|bricklayer|postman|(?:hen|stag|birthday|house|office|dinner) (?:party|do)|footballers?|players?|runners?|cyclists?|surfers?|skaters?|drivers?|farmers?|builders?|plumbers?|mechanics?|barbers?|hairdressers?|bakers?|butchers?|barista|bartender|bouncer|judge|lawyer|scientists?|artists?|painters?|musicians?|students?|"
              r"news ?reader|presenter|reporter|actors?|actress(?:es)?|policem[ae]n|policewom[ae]n|firem[ae]n|fisherm[ae]n|businessm[ae]n|businesswom[ae]n|snowboarder|skier|tourists?|crowd|team|wom[ae]n|m[ae]n|girls?|boys?|lady|ladies|guys?|person|people|someone|couple|family|friends?|bride|groom|model|chef|nurse|doctor|teacher|soldier|knight|king|queen|princess|prince|warrior|wizard|witch|pirate|astronaut|firefighter|"
              r"police officer|waitress|waiter|dancer|singer|athlete|boxer|footballer|grandmother|grandfather|grandparents|mum|dad|mother|father|wife|husband|brother|sister|child(?:ren)?|toddler|baby)\b")
_PRONOUN = _rx(r"\b(?:she|he|they|her|him)\b")
_ANIMAL = _rx(r"\b(?:mouse|mice|rats?|donkeys?|zebras?|camels?|kangaroos?|otters?|seals?|badgers?|meerkats?|sloths?|guinea pigs?|ferrets?|dogs?|pupp(?:y|ies)|cats?|kittens?|horses?|pon(?:y|ies)|fox(?:es)?|bears?|lions?|tigers?|wol(?:f|ves)|rabbits?|cows?|sheep|lambs?|goats?|pigs?|monkeys?|gorillas?|elephants?|giraffes?|deer|squirrels?|hedgehogs?|leopards?|cheetahs?|pandas?|koalas?|hamsters?|"
              r"chihuahua|labrador|poodle|bulldog|husky|corgi|pug|dalmatian)\b")
_OTHER_ANIMAL = _rx(r"\b(?:robots?|aliens?|monsters?|unicorns?|chickens?|hens?(?! (?:party|do|night))|geese|crabs?|jellyfish|birds?(?!'?s[- ]eye)|owls?|eagles?|parrots?|ducks?|swans?|penguins?|fish|sharks?|whales?|dolphins?|octopus|turtles?|snakes?|lizards?|frogs?|butterfl(?:y|ies)|bees?|spiders?|dragons?|dinosaurs?)\b")
_FOOD = _rx(r"\b(?:pizza|burgers?|sandwich(?:es)?|cakes?|cupcakes?|pasta|spaghetti|noodles|ramen|sushi|steak|salad|soup|curry|breakfast|lunch|dinner|dessert|ice cream|chocolate|cookies?|bread|croissants?|pancakes?|waffles?|fruit|strawberr(?:y|ies)|"
            r"coffee|latte|cup of tea|cocktails?|smoothies?|milkshakes?|beer|wine|fish and chips|doughnuts?|donuts?|cheese|chips|fries|meal|plate of|bowl of)\b")
_PLACE = _rx(r"\b(?:castle|city|town|village|street|beach|forest|woods|jungle|desert|mountains?|valley|lake|river|waterfall|sea|ocean|island|field|meadow|garden|park|bridge|house|cottage|cabin|mansion|church|temple|ruins|kitchen|bedroom|bathroom|"
             r"living room|lounge|office|library|caf[eé]|restaurant|pub|bar|shop|market|station|airport|stadium|skyline|landscape|seascape|countryside|harbour|alley|planet|space station|galaxy|room|interior|building|skyscraper)\b")
_OUT = _rx(r"\b(?:beach|street|road|city|town|village|forest|woods|jungle|desert|mountains?|hill|field|meadow|garden|farm|lake|river|sea|ocean|island|park|outside|outdoors|sky|bridge|castle|boat|harbour|pool|playground|stadium|countryside|waterfall|"
           r"rooftop|balcony|bus stop|car park|racetrack|skatepark|ski\w*|snowboard\w*|surf\w*)\b")
_IN = _rx(r"\b(?:inside|indoors|kitchen|bedroom|bathroom|lounge|living room|office|library|gym|classroom|hallway|sofa|couch|bed|desk|shop|supermarket|hospital|museum|church|lift|elevator|garage|studio)\b")
_VENUE = _rx(r"\b(?:bar|pub|club|nightclub|restaurant|caf[eé]|coffee shop|concert|festival|party|casino|theatre|cinema|arcade)\b")
_MOVING = _rx(r"\b(?:walk|run|jog|danc|jump|rid|skat|climb|swim|surf|ski|kick|box|fight|play|march|cycl|hik|sprint|stand|pos|strut|leap|fl(?:y|ies))(?:s|es|ing|ning|ping|ming|nning|e|ed)?\b")


def kind(text):
    """What the picture is of. The first thing named wins between a person, an animal, food and a place."""
    t = re.sub(r"[\"\u201c][^\"\u201d]*[\"\u201d]", " ", text or "")          # a mug with "dad" on it is not a dad
    t = re.sub(r"\b(?:no|without(?: any)?) (?:people|one|person|humans?)\b|\bbird'?s[- ]eye\b", " ", t, flags=_I)
    if _GRAPHIC.search(t):
        return "graphic"
    best = None
    for k, rx in (("person", _PERSON), ("animal", _ANIMAL), ("creature", _OTHER_ANIMAL), ("food", _FOOD), ("place", _PLACE)):
        m = rx.search(t)
        if m and k == "person":
            return k
        if m and (best is None or m.start() < best[0]):
            best = (m.start(), k)
    if _PRONOUN.search(t) and not (best and best[1] in ("animal", "creature")):        # "a dog runs, he jumps in a lake" is about the dog
        return "person"
    return best[1] if best else "thing"


# ------------------------------------------------------------------ MOSS: a short prompt -> the caption it was trained on
# MOSS learned from full descriptions of finished pictures, so a few words leave it guessing. The parts below are what its
# makers' prompt guide and the people making realistic photos with it describe: the shot, the light, what the place looks
# like and the look of a real photo. "Background in focus" because KroMOSS is known for blurry pictures.
_AT = r"\b(?:in|at|on|inside|through|down|along|near|by|outside|around|across|into|from)\s+(?:[\w'-]+\s+){0,4}?"
_PLACES = [(_rx(_AT + r"(?:" + a + r")\b(?!\s+(?:counter assistant|knife|knives|towel|roll|scissors|dress|shirt|jacket|lights?|bag|ball|shoes|clothes|wear|gown|robe|suit|uniform|centre|center|park|parks|wash|boot|crash|show|stool|fight)\b)"), name, what) for a, name, what in (
    (r"kitchen", "kitchen", "worktops, cupboards and a few everyday kitchen things in view"),
    (r"bedroom", "bedroom", "natural creases in the bedding, a bedside table and a few personal things in view"),
    (r"bathroom", "bathroom", "tiled walls, a basin, taps and folded towels in view"),
    (r"living room|lounge|sofa|couch", "living room", "cushions, a rug, shelves and a few personal things in view"),
    (r"office", "office", "desks, screens, papers and cables in view"),
    (r"library", "library", "tall shelves filled with books of different sizes"),
    (r"caf[e\u00e9]|coffee shop", "caf\u00e9", "small tables, cups and a counter in view"),
    (r"restaurant|diner", "restaurant", "laid tables, glasses and cutlery in view"),
    (r"pub|bar", "bar", "a worn wooden bar, glasses and rows of bottles on the shelves behind"),
    (r"gym", "gym", "weight racks, benches and rubber flooring in view"),
    (r"supermarket|shop|store", "shop", "full shelves and price labels in view"),
    (r"market", "market", "stalls, crates and awnings in view"),
    (r"street|city|town", "street", "shopfronts, worn paving and parked cars in view"),
    (r"beach", "beach", "footprints in the sand, small breaking waves and a clear horizon"),
    (r"pool(?! table)", "pool", "rippling water with light moving on it and wet tiles around the edge"),
    (r"forest|woods", "wood", "rough tree trunks, ferns and fallen leaves on the ground"),
    (r"(?<!car )park", "park", "grass, trees and a path in view"),
    (r"garden", "garden", "plants, grass and leaves of different shapes in view"),
    (r"field|meadow", "field", "uneven grass, wild plants and a distant line of trees"),
    (r"mountains?", "mountain landscape", "rough rock, loose stones and ridges fading into the distance"),
    (r"car", "car interior", "stitched seats, seat belts and windows in view"),
    (r"(?:train|railway|tube|underground) station|platform", "station", "a platform edge, signs and tracks in view"),
)]
_OWN_PLACE = _rx(r"\b(?:empty|abandoned|derelict|ruined|medieval|ancient|futuristic|sci-?fi|alien|fantasy|magical|haunted|minimal\w*|plain|flooded|burning|underwater|snow\w*|toy|miniature|(?:white|black|grey|plain|blurr?\w*|\w+) (?:background|backdrop)|studio)\b")
_STYLED_PHOTO = _rx(r"\b(?:cinematic|film|movie|retro|vintage|polaroid|black and white|monochrome|editorial|fashion|magazine|advert\w*|professional|\d0'?s|early 2000s|kodak|fuji\w*|portra|documentary|long exposure)\b")
_SOFT_BACK = _rx(r"\b(?:bokeh|blur\w*|depth of field|macro|close[- ]?up|portrait|head ?shot|85 ?mm|f/?[12]\b)")
_PHONE = _rx(r"\b(?:i?phone (?:photo|picture|pic|shot|snap\w*|camera)|selfie|snapshot|snapchat|candid|taken (?:on|with) (?:an? |my |her |his )?(?:i?phone|smartphone))\b")
_ADULT = _rx(r"\b(?:nude\w*|naked|topless|bottomless|nsfw|porn\w*|erotic\w*|sex\w*|undress\w*|strip(?:ping|per|tease))\b")
_THING_FIRST = _rx(r"^(?:[\w'-]+\s+){0,4}?(?P<last>(?!(?:sun(?:set|rise)|sky|stars?|storm|view|morning|evening|night|rain|snow|fog|mist|lightning|moon|scene)\b)[\w'-]+)\s+(?:on|in|at|by|under|beside|next to|near|inside)\s")
_REAL = {"animal": "separate hairs in the fur and natural reflections in the eyes", "creature": "fine, believable surface detail", "food": "fresh, uneven texture with natural shine",
         "place": "natural wear on every surface and clear detail from the foreground to the distance", "thing": "believable material texture with small marks and natural reflections"}


def moss_caption(text, camera=False, looks=False):
    """The rest of the caption for a short MOSS prompt of a photo. looks: the person asked for a look ("make it cosy"), so
    the light and colours are already said."""
    t, k = text or "", kind(text)
    if k == "place" and _THING_FIRST.search(t) and not _PLACE.search(_THING_FIRST.search(t).group("last")):
        k = "thing"                  # "a red apple on a kitchen table" is about the apple, "a cabin in the snow" about the cabin
    shot, light = "" if camera else _shot(t, k), "" if looks else _light(t)
    shot = "" if "well-framed" in shot else shot
    phone, styled = bool(_PHONE.search(t)), bool(_STYLED_PHOTO.search(t))
    lead = ("It is %s" if phone else "The picture is %s") % ("a real smartphone photo" if phone else "a photograph" if styled or looks else "a real, unposed photograph" if k == "person" else "a real photograph")
    out = [lead + (", taken as " + shot if shot else "") + (" in " + light if light else "") + "."]
    here = None if k == "place" or _OWN_PLACE.search(t) else next(((name, what) for rx, name, what in _PLACES if rx.search(t)), None)
    if here:
        out.append("The setting is a real, lived-in %s, with %s." % here if here[0] in ("kitchen", "bedroom", "bathroom", "living room", "office", "caf\u00e9", "bar") else "The setting is a real %s, with %s." % here)
    if k == "person":
        young = bool(_YOUTH.search(t))
        real = "natural skin and hair" if young else "natural skin texture with visible pores" + ("" if re.search(r"\bbald\b", t, _I) else " and a few flyaway hairs")
        real += ", real fabric weave and creases"
    else:
        real = _REAL[k]
    focus = "" if _SOFT_BACK.search(t) or styled or k == "place" else ", with the background in focus"
    out.append(("It shows %s%s." % (real, focus)) if styled or looks else "It looks like a true, unedited photo: %s%s, and true-to-life colours." % (real, focus))
    return " ".join(out)


def _light(t):
    if _LIGHT.search(t):
        return ""
    if _rx(r"\b(?:outside|outdoors|parked)\b").search(t):
        return "natural daylight"
    if _VENUE.search(t):
        return "the warm, mixed light of the place itself"
    if _IN.search(t):
        return "soft warm indoor light"
    if _OUT.search(t):
        return "natural daylight"
    return "soft natural light from one side"


_SHOTS = {"person": "a medium shot at eye level", "animal": "an eye-level shot", "creature": "a clear, well-framed shot", "food": "a close shot from slightly above",
          "place": "a wide shot with depth from the foreground to the distance", "thing": "a clear, well-framed shot"}
_DETAIL = {"person": "natural skin and fabric texture", "animal": "fine detail in the fur and eyes", "creature": "fine, believable surface detail", "food": "fresh, appetising texture",
           "place": "clear detail from front to back", "thing": "clear, believable material texture"}


def _shot(t, k):
    if _SHOT.search(t):
        return ""
    return "a full-length shot at eye level" if k == "person" and _MOVING.search(t) else _SHOTS[k]


def finish(text, family="generic", camera=False, looks=False):
    """What a basic prompt for a NEW picture leaves out. '' when it is all there, or the person has described it fully.
    camera: the person chose a camera in the Camera panel, so nothing about the shot is added."""
    t = text or ""
    lv = level(t)
    if lv in ("pro", "full") or not t.strip():
        return ""
    k = kind(t)
    if k == "graphic":
        return "" if family == "krea2" else "Clean, balanced layout with crisp edges, clear shapes and a limited colour palette" + (
            ", and every letter easy to read." if '"' in t or "“" in t else ".")
    if _ART.search(t):           # a drawn style: the photo words would fight it
        return "" if family == "krea2" or lv != "basic" else "Finished, polished artwork in one consistent style, with a clear main subject and a strong, simple composition."
    if family == "moss" and not (_ADULT.search(t) or _EXPLICIT.search(t)):
        return moss_caption(t, camera, looks)
    shot, light = "" if camera else _shot(t, k), _light(t)
    styled = bool(_PHOTO.search(t))
    if lv == "plain" and styled and not shot and not light:
        return ""
    base = "" if styled else "realistic photograph"
    if family == "krea2":        # Krea's guide: keep it short, every extra word narrows the result
        bits = [x for x in (base, "" if k in ("thing", "creature") else shot.split(" with ")[0].replace(" at eye level", ""), light) if x]
        return (", ".join(re.sub(r"^an? ", "", b) for b in bits[:3]).capitalize() + ".") if bits else ""
    lead = ("A " + base) if base else ("Taken as " + shot if shot else "")
    if base and shot:
        lead += ", taken as " + shot
    if light:
        lead += (" in " if lead else "In ") + light
    if not lead:
        return ""
    if family == "qwen_image" and k == "place":
        return "%s. The picture has clear detail from the foreground through to the distance, believable scale and true-to-life colours." % lead
    if family == "qwen_image":   # one flowing paragraph that describes the finished picture
        return "%s. The subject is sharp and clearly the centre of attention, with %s, and the surroundings are simple, believable and slightly softer behind it." % (lead, _DETAIL[k])
    if family == "moss":         # trained on full captions
        return ("%s. The subject is the clear centre of the composition, with %s. Gentle shadows give depth, the colours are true to life, the foreground is crisp and the background "
                "is slightly softer, and everything in the picture fits the same place and moment." % (lead, _DETAIL[k]))
    return "%s, with gentle shadows, true-to-life colours and %s." % (lead, _DETAIL[k])


# ------------------------------------------------------------------ everyday wishes
_MAKE = r"(?:make|give|have|get|want|turn|needs?|looks?|look|feel|more|bit|very|really|super|all|nice and|with|so|be|is|:|,)\s+(?:\w+\s+){0,4}?"
_LOOK_OF = r"(?: \w+)?[- ](?:photos?|photography|pictures?|pics?|images?|shots?|snaps?|snapshots?|selfies?|videos?|footage|clips?|recordings?|style|look|effect|aesthetic|filter|quality|vibe|portrait|drawing|scene)\b"
_SHOT_ON = r"\b(?:shot|taken|filmed|recorded|captured) (?:on|with|by) (?:an? |my |her |his |the )?(?:old )?"
_INTO = r"\b(?:like|into|as) (?:an? )?"
WISHES = [(_rx(a), b, lab) for a, b, lab in (
    (r"\b(?:make|let|have|help)\s+(?:\w+\s+){1,4}?(?:pop|stand out|stand ?out more)\b|\bmore (?:pop|punch|punchy)\b|\bpunchier\b|\bspice (?:it|this) up\b|\bjazz (?:it|this) up\b|\b(?:more|really) eye[- ]?catching\b",
     "Richer colours and stronger contrast, with brighter light on the main subject so it stands out clearly from a calmer background.", "richer colour and contrast"),
    (r"\b(?:more|look|looks|looking|really|super|ultra|hyper) ?-?(?:real|realistic|natural|life ?like|human|believable)\b|\bless (?:ai|fake|plastic|fakey|artificial|cgi)\b|\b(?:not|isn't|doesn't|don't)\s+(?:\w+\s+){0,3}?(?:ai|fake|plastic|artificial)\b|\blike a real (?:photo|picture|person)\b",
     "True-to-life photographic look: visible pores and fine hairs on skin, real fabric weave, slightly uneven natural light and lifelike colours.", "true-to-life detail"),
    (r"\b(?:better|higher|high|best|good|top|great) (?:quality|res|resolution|definition)\b|\b(?:more|super|extra|ultra) (?:hd|detailed|sharp|crisp|clear)\b|\b(?:hd|uhd|4k|8k)\b|\b(?:sharpen|sharper|crisper|clearer|clean(?:er)? (?:it )?up the (?:image|picture|photo))\b",
     "Sharp focus, clean edges, fine natural texture and smooth, noise-free tones.", "sharper, cleaner detail"),
    (_MAKE + r"(?:aesthetic|pretty|prettier|nicer|beautiful|instagram\w*|insta[- ]?worthy|pinterest\w*)\b(?! (?:dress|woman|girl|lady|flowers?|house|garden|face|eyes|hair|smile|necklace|shoes))|\baesthetic\b|\binsta(?:gram)?[- ]?worthy\b",
     "Soft, flattering light, a harmonious colour palette and a tidy, balanced composition.", "soft light and balanced colours"),
    (_MAKE + r"(?:cosy|cozy|homely|warm and (?:cosy|fuzzy))\b|\bcos(?:y|ier) (?:feel|atmosphere|look|mood)\b", "Warm, low golden light, soft shadows and soft, inviting textures.", "warm, cosy light"),
    (_MAKE + r"(?:moody|moodier|dramatic|more drama|atmospheric|darker mood)\b|\bmoody\b", "Low, directional light from one side, deep soft shadows and muted, rich colours.", "moody light"),
    (_MAKE + r"(?:cinematic|like a (?:film|movie)|filmic|film look|movie ?like|hollywood)\b|\blike (?:it'?s )?(?:from |in )?a (?:film|movie)\b", "Film-like look: directional light, gentle contrast, controlled colour and shallow depth of field.", "film look"),
    (_MAKE + r"(?:professional|pro|high[- ]end|magazine\w*|expensive|luxur(?:y|ious)|premium|posh)\b(?! (?:car|watch|bag|dress|suit|hotel|house|photographer|footballer|boxer|dancer))|\blike (?:a|an) (?:magazine|advert|ad|photo ?shoot)\b",
     "Polished studio-quality light, clean composition, precise focus and refined, controlled colours.", "studio-quality finish"),
    (_MAKE + r"(?:dreamy|magical|ethereal|fairy ?tale)\b|\bdreamy\b", "Soft glowing light, a gentle haze and light, delicate colours.", "soft, dreamy light"),
    (r"\bsomething (?:creepy|scary|spooky|eerie)\b", "Dim, cold light with long shadows, thin fog and drained, greenish-blue colours.", "cold, eerie light"),
    (r"\b(?:19)?[5-9]0'?s (?:photo\w*|picture|look|style|film|camera|movie|polaroid|vibe|atmosphere)\b", "The look of a photo from that decade: its film colours, soft grain and simple direct light.", "that decade's photo look"),
    (_MAKE + r"(?:creepy|scary|spooky|eerie|haunted|horror)\b(?! (?:movie|film|mask|clown|house|doll))", "Dim, cold light with long shadows, thin fog and drained, greenish-blue colours.", "cold, eerie light"),
    (_MAKE + r"(?:old|vintage|retro|old[- ]fashioned|from the past)\b(?! (?:man|woman|lady|guy|people|person|couple|car|house|dress|building|bike|door|school|town))|\blike an old (?:photo|photograph|picture)\b|\bin an old photograph\b", "Faded, slightly warm colours, soft focus and fine film grain, like a print from decades ago.", "old-print look"),
    (_MAKE + r"(?:fun|funny|happier|cheerful|joyful|happy vibe|playful)\b(?! (?:face|hat|glasses))|\bhappy,? relaxed atmosphere\b", "Bright, clear light and lively, cheerful colours.", "bright, cheerful colours"),
    (_MAKE + r"(?:summery|summer ?like)\b", "Bright, warm sunlight, crisp shadows and fresh, vivid colours.", "summer light"), (_MAKE + r"(?:wintery|wintry)\b", "Cool, pale winter light and crisp, cold air.", "winter light"),
    (_MAKE + r"(?:romantic)\b", "Warm, soft, low light with a gentle glow and a softly blurred background.", "warm, romantic light"),
    (_MAKE + r"(?:futuristic|sci-?fi|cyberpunk)\b", "Cool blue and magenta light, sleek reflective surfaces and crisp, high-tech detail.", "futuristic light"),
    (_MAKE + r"(?:minimal\w*|simple|clean|plain)\b(?! (?:white|black|blue|red|green|grey|dress|shirt|background|wall|shave))|\bminimalist\b", "Uncluttered composition with plenty of empty space and a few calm colours.", "clean and simple"),
    # looks: only when the words ask for the look itself ("iphone photo", "like claymation"), never for the thing
    # ("remove the iphone", "a clay court", "a comic book")
    (r"\b(?:amateur|homemade|candid|snapchat|unposed)\b" + _LOOK_OF, "Real amateur snap: slightly crooked framing, uneven handheld light, soft everyday focus and honest unstaged detail.", "amateur snap"),
    (r"\b(?:iphone|cell ?phone|smartphone|phone|phone camera)\b" + _LOOK_OF + r"|" + _SHOT_ON + r"(?:iphone|cell ?phone|smartphone|phone)\b", "Shot on a phone: mild wide-angle stretch, everything near the lens crisp, deeper parts softening, and a slightly raw, honest colour balance.", "phone-camera look"),
    (r"\bvhs\b(?! (?:tapes?|player|recorder|box|cassette))|\bhome video\b|\bsuper 8\b" + _LOOK_OF + r"|\bcamcorder\b" + _LOOK_OF + r"|" + _SHOT_ON + r"camcorder\b", "VHS home-video look: soft analogue resolution, slight colour bleed, tracking lines, visible tape grain and a low-fidelity finish.", "vhs look"),
    (r"\b(?:polaroid|instant film|instax)\b" + _LOOK_OF + r"|" + _SHOT_ON + r"(?:polaroid|instant film|instax)\b", "Instant-film look: milky low contrast, soft focus, a gentle colour shift and the white instant-photo border.", "instant-photo look"),
    (r"\b(?:webcam|cctv|security cam(?:era)?|traffic cam(?:era)?|night vision)\b" + _LOOK_OF, "Webcam/CCTV look: fixed wide angle, flat sensor light, visible noise and slightly crushed blacks.", "webcam look"),
    (r"\bhyperrealistic\b|\bhyper realistic\b|\bultra realistic\b|\bphotorealistic\b|\bphotoreal\b",
     "Hyperreal detail: every pore, fine vellus hair, skin micro-texture and fabric weave razor-clear, with true-to-life tones.", "hyperreal detail"),
    (r"\b(?:anime|manga|cel shaded|ghibli)\b" + _LOOK_OF + r"|" + _INTO + r"(?:anime|manga|ghibli)\b(?! \w)", "Anime look: clean cel-shaded colour, crisp linework, simplified shapes and styled hair, keeping the pose and framing.", "anime look"),
    (r"\b(?:cartoon|comic(?: book)?)\b" + _LOOK_OF + r"|" + _INTO + r"(?:cartoon|comic)\b(?! \w)", "Cartoon look: bold simplified shapes, flat vivid colour and clean ink outlines.", "cartoon look"),
    (r"\bclaymation\b|\b(?:plasticine|stop[- ]motion|aardman)\b" + _LOOK_OF + r"|" + _INTO + r"(?:clay|plasticine)\b(?! \w)", "Claymation look: soft plasticine surfaces, tiny thumb marks, gentle stop-motion softness and small set imperfections.", "claymation look"),
    (r"\blego\b" + _LOOK_OF + r"|\bbrick[- ]?built\b|" + _INTO + r"lego\b(?! \w)", "Lego-built look: everything made of brick pieces with studs, crisp plastic edges and toy-scale lighting.", "lego look"),
    (r"\b3d render(?:ed|ing)?\b|\b3d animated\b|\bcgi\b|\brendered in 3d\b", "3D-render look: smooth modelled surfaces, clean global illumination and softly bevelled edges.", "3d render look"),
    (r"\bpixel art\b|\b(?:8|16)[- ]?bit\b" + _LOOK_OF, "Pixel-art look: visible square pixels, a limited palette, hard edges and dithering.", "pixel look"),
)]


def wishes(text, most=2):
    """[(what it looks like, short label)] for everyday wishes; nothing for a prompt that already spells it out."""
    t = re.sub(r"[\"“][^\"”]*[\"”]", " ", text or "")
    if len(t.split()) > 40 or level(t) in ("pro", "full"):
        return []
    out = []
    for rx, say, lab in WISHES:
        if rx.search(t):
            out.append((say, lab))
    return out[:most]


_SEASON = _rx(r"\b(?:make|turn|change|set|look)\b[^.]{0,30}?\b(?:winter|autumn|spring|summer|snow\w*|rain\w*|fog\w*|mist\w*|storm\w*|windy|christmas|halloween)\b(?! (?:coat|jacket|dress|hat|boots|jumper|sweater|lights|tree|card|clothes|outfit))|\badd (?:some |heavy |light |falling )?(?:snow|rain|fog|mist)\b(?!\w)|\bsame (?:picture|photo|image|shot|scene)\b[^.]{0,20}?\b(?:sunset|sunrise|night|dusk|dawn|winter|summer|autumn|spring|rain|snow)|\b(?:turn|switch) (?:the |all the )?lights? off\b|\b(?:lights?) (?:turned )?off\b")


def whole_scene(text):
    """Weather, season, lights off: it changes everywhere in the picture, while people and things stay who they are."""
    if len((text or "").split()) > 25 or not _SEASON.search(text or ""):
        return ""
    return "The change shows through the whole scene: sky, ground, surfaces, light and shadows all match it. Every person and object in <Picture 1> stays the same and in the same place."


# ------------------------------------------------------------------ edits that add something
_ADD = _rx(r"(?:^|[.,;]\s*|\b(?:and|then|also|just|please|to)\s+)(?:add|put|place|insert|include|stick|pop|throw in|bring in)\s+(?:in\s+)?(?P<x>(?:an?|some|two|three|four|five|a few|a couple of|a bunch of|more|lots of|another|\d)\s+(?:[\w'-]+\s+){0,5}?[\w'-]+?)"
           r"(?=\s+(?:on|in|into|onto|at|to|next|beside|behind|under|over|above|near|by|with|for|around|between|where|that|and|coming|sitting|standing|holding)\b|[.,;!?]|\s*$)")
_WORN = _rx(r"\b(?:hats?|caps?|beanies?|crowns?|tiaras?|helmets?|headphones|glasses|sunglasses|goggles|earrings?|necklaces?|chains?|scar(?:f|ves)|ties?|watch(?:es)?|bracelets?|rings?|belts?|gloves?|shoes|boots|trainers|sneakers|heels|sandals|socks|masks?|bags?|handbags?|backpacks?|"
            r"jackets?|coats?|veil|bow|hairband|headband|piercings?|jewellery|dress|shirt|top|jeans|skirt|wings)\b")
_NOT_PLACED = _rx(r"\b(?:beard|moustache|stubble|goatee|eyebrows|eyelashes|text|words?|writing|caption|title|logo|watermark|filter|effect|light(?:s|ing)?|glow|colou?rs?|smile|tattoos?|freckles|make-?up|lipstick|rain|snow|fog|mist|smoke|blur|grain|shadows?|contrast|detail|space|border|frame|background|sky|clouds?|stars|"
                  r"sunset|sunrise|reflections?|muscles?|weight|volume|length|pools?|windows?|doors?|walls?|buildings?|houses?|fence|path|road|river|lake|mountains?|curls?|highlights?|fringe|hair|time|stuff|things?)\b")


def placed(text, short=False):
    """'add a dog' -> what makes it belong in the photo. '' when nothing is added or the person said how."""
    t = re.sub(r"[\"“][^\"”]*[\"”]", " ", text or "")
    if len(t.split()) > 30:
        return ""
    m = _ADD.search(t)
    given = _rx(r"\bgive (?:her|him|them|the (?:wo)?man|the (?:girl|boy|guy|person)) (?P<x>(?:an?|some) (?:[\w'-]+\s+){0,4}?[\w'-]+)").search(t)
    x = (m or given).group("x") if (m or given) else ""
    if not x or _NOT_PLACED.search(x):
        return ""
    if _WORN.search(x):
        return "" if short else "It is worn properly: it sits naturally on the body at the right size, follows its shape, and has the same light and soft shadows as the photo."
    if not m:
        return ""
    if short:
        return "It has a natural size for the scene, and the same light and shadows as the photo."
    return "What is added has a believable size for its distance, rests properly on the surface or ground where it is, casts a soft shadow there, and has the same light direction, colours and sharpness as the photo."


# ------------------------------------------------------------------ text in the picture
_SIGN = (r"(?:sign(?:post|board)?s?|posters?|banners?|billboards?|placards?|notice|t-?shirts?|shirts?|tops?|hoodies?|jumpers?|sweaters?|caps?|hats?|mugs?|cups?|labels?|logos?|stickers?|cards?|notes?|letters?|books?|covers?|menus?|neon(?: lights?)?|screens?|phones?|"
         r"plates?|number ?plates?|cakes?|balloons?|flags?|walls?|boards?|blackboards?|chalkboards?|whiteboards?|paper|headlines?|captions?|titles?|tattoos?|text|words?|writing|lettering|graffiti|badges?|name ?tags?|necklaces?)")
_TEXT_END = (r"(?=\s+(?:on (?:it|the|a|an|her|his|top|both)|in (?:the|a|an|red|big|bold|large|small|neon|white|black|blue|green|gold|pink|yellow|glowing|capital|her|his)|above|below|over (?:the|a)|under|next|behind|hanging|while|with (?:a|an|the|her|his)|and (?:a|an|the|she|he|they|then|make|put|add)|"
             r"outside|beside|at the|standing|sitting|across|swing(?:s|ing)?|hang(?:s|ing)|glow(?:s|ing)?|flicker(?:s|ing)?|lights up|falls|moves|is (?:on|in|hanging|glowing|behind))\b|[.!?,;\n]|\s*$)")
_WRITTEN = re.compile(r"\b(" + _SIGN + r"\b(?:\s+(?!(?:wom[ae]n|m[ae]n|she|he|they|girl|boy|guy|lady|person)\b)[\w'-]+){0,5}?\s+(?:that\s+|which\s+)?(?:says?|saying|reads?|reading|spell(?:s|ing)(?: out)?|with (?:the )?(?:words?|text|name|writing|message|letters)(?: saying)?|written)|"
                      r"(?:add|put|write|with)\s+(?:the\s+)?(?:words?|text|caption|title|name|message))\s*[:,]?\s+(?!the\b|an?\b|on\b|in\b|to\b|her\b|his\b|that\b|something|anything|nothing|about|and\b|\x00|\")([^\"“”.!?,;\n\x00]{1,60}?)" + _TEXT_END, _I)
_NAMED = re.compile(r"\b((?:logo|sign|poster|banner|book cover|album cover|label|flyer|menu|business card|badge|emblem)\b[^.!?\n\"]{0,50}?\b(?:called|named|titled|for))\s+((?:[A-Z][\w'&]*)(?:\s+(?:[A-Z][\w'&]*|&|and|of|the))*)(?=[,.!?\n]|\s|$)")


_CLOTHED = re.compile(r"\b(?:wom[ae]n|m[ae]n|she|he|girl|boy|guy|lady|person|someone|teacher|chef|dancer|singer)\b[^.!?]{0,40}?\b(?:in|wearing|with)\s+(?:an?|the|her|his)?\s*(?:[\w-]+\s+){0,3}?"
                      r"(?:t-?shirts?|shirts?|tops?|hoodies?|jumpers?|sweaters?|caps?|hats?|necklaces?|badges?|tattoos?|phones?|books?|mugs?|cups?)\s+(?:[\w]+\s+){0,2}?(?:says?|reads?)\s*$", _I)


def _person_says(before):
    """'a woman in a red top says': the woman speaks, not the top."""
    return bool(_CLOTHED.search(before)) and not re.search(r"\b(?:that|which)\s+(?:says?|reads?)\s*$", before, _I) or bool(re.search(r"\band\s+(?:then\s+)?(?:says?|shouts?|whispers?|asks?)\s*$", before, _I))


_SWAP_WORDS = re.compile(r"\b(change|swap|replace) (the (?:words?|text|writing|name|title))\s+([\w'&-]+(?: [\w'&-]+){0,4}?) (to|for|with|into) ([\w'&-]+(?: [\w'&-]+){0,5}?)(?=\s+(?:on|in|above|below) (?:the|her|his|a)\b|[.,!?]|\s*$)", _I)


def quote_text(text):
    """Words that should be WRITTEN in the picture go in double quotes, exactly as typed."""
    t = text or ""
    if '"' in t or "“" in t or "\x00" in t:
        return t
    t = _WRITTEN.sub(lambda m: '%s "%s"' % (m.group(1), m.group(2).strip()) if len(m.group(2).split()) <= 8 and not _person_says(t[:m.end(1)]) else m.group(0), t)
    t = _SWAP_WORDS.sub(lambda m: m.group(0) if re.match(r"(?:on|in|above|colou?r|size|font|so)\b", m.group(3), _I) or re.match(r"(?:be|red|blue|green|white|black|gold|pink|yellow|bold|something|a|an|the)\b", m.group(5), _I) else '%s %s "%s" %s "%s"' % m.groups(), t) if '"' not in t else t
    if '"' not in t:
        t = _NAMED.sub(lambda m: '%s "%s"' % (m.group(1), m.group(2).strip()), t)
    return t


_SIGN_BEFORE = re.compile(r"\b(?:" + _SIGN + r"|called|named|titled|reads?|reading|written|spelling)\b[^.!?\"“”\n]{0,45}$", _I)
_VOICE_BEFORE = re.compile(r"\b(?:(?:she|he|they|it|wom[ae]n|m[ae]n|girl|boy|guy|lady|person|singer|teacher|voice|S\d\)?)\s+(?:(?!that\b|which\b)[\w]+\s+){0,3}?(?:says?|shouts?|whispers?|asks?|yells?|screams?|replies|sings?|adds?)|and (?:says?|shouts?|whispers?|asks?|yells?|screams?|replies|sings?)|"
                           r"saying|shouting|whispering|asking|yelling|screaming|singing)\b[^.!?\"“”\n]{0,30}$", _I)


def is_written(before):
    """A quote after this text is written on something (a sign, a shirt), not spoken."""
    b = (before or "")[-90:]
    s, v = _SIGN_BEFORE.search(b), _VOICE_BEFORE.search(b)
    if not s or _person_says(b.rstrip(" :,")):
        return False
    if re.search(r"\b" + _SIGN + r"\b(?:\s+(?!(?:wom[ae]n|m[ae]n|she|he|they|girl|boy|guy|lady|person)\b)[\w'-]+){0,5}?\s+(?:that\s+|which\s+)?(?:says?|saying|reads?|reading|with|written)\b[^.!?\"“”\n]{0,20}$", b, _I):
        return True
    return not v


# ------------------------------------------------------------------ music: only when it is asked for
_OFF = _rx(r"\b(?:no|without(?: any)?|mute(?: the)?|remove(?: the)?|not? want(?: any)?|don'?t (?:want|add|put|play|use)(?: any)?|zero|minus)\s+(?:\w+\s+){0,2}?(?:music|soundtrack|song|score|beat)\b")
_M = r"(?:music|soundtrack|(?:film|movie|musical|orchestral|epic|background) score|background (?:song|beat|tune|track)|backing track|theme tune)"
_MUSIC = _rx(r"(?P<d>(?:[\w&'-]+\s+){0,5}?)(?P<m>" + _M + r")\b(?!\s+(?:festival|video|box|stand|store|shop|sheet|room|teacher|class|lesson|player|notes?|studio|producer|hall|stage|school|fan|lover|event|award|industry|note|equipment|poster|tattoo))")
_SONG = _rx(r"\b(?:add|put|play|include|over|set to|have|want|with|needs?)\s+(?P<d>(?:an?|some|the)\s+(?:[\w&'-]+\s+){0,4}?)(?P<m>song|beat|tune|melody|track)\b(?=\s+(?:playing|in the background|behind|over|underneath|to it|on it|throughout)|[.,!?]|\s*$)")
# music somebody in the scene hears, plays or talks about stays in the scene and is not a soundtrack
_SCENE = _rx(r"\b(?:listen\w*|danc\w*|sing\w*|hum\w*|writ\w*|read\w*|compos\w*|play(?:s|ing)? (?:the |a |an |her |his |their )?(?:guitar|piano|violin|drums?|saxophone|trumpet|flute|cello|keyboard|harp)|talk\w*|lov(?:e|es|ing)|enjoy\w*|headphones|earphones|earbuds|dj(?:s|ing)?|band|orchestra|busker\w*|radio|speakers?|stereo|jukebox|"
             r"record player|vinyl|boombox|choir|musicians?|karaoke|mp3|ipod|nodding|head ?bang\w*|vib\w*|moving|sway\w*|bop\w*|groov\w*|teach\w*|learn\w*|sheet)\b[^.!?\n]{0,40}$")
_CLEAR_ASK = _rx(r"\b(?:add|include|put|background|soundtrack|score|set to|theme tune|backing track)\b")
_STYLES = [(_rx(a), b) for a, b in (
    (r"\blo-?fi\b", "soft electric piano chords, a dusty drum loop and warm bass at a slow tempo"), (r"\bjazz\w*\b", "upright bass, brushed drums and piano with a light saxophone line at a relaxed tempo"), (r"\bpiano\b", "solo piano with clear, unhurried notes"),
    (r"\b(?:epic|orchestral|heroic|trailer|cinematic|film|movie)\b", "full orchestra with low strings, brass and large drums that build steadily"), (r"\b(?:hip[- ]?hop|rap|trap|drill|grime)\b", "deep bass, crisp hi-hats and a steady drum beat at a medium tempo"), (r"\b(?:heavy )?metal\b", "distorted guitars, double bass drums and a fast tempo"),
    (r"\brock\b", "electric guitars, bass and a driving drum kit at a medium-fast tempo"), (r"\b(?:drum (?:and|&|n) bass|dnb|jungle)\b", "fast breakbeat drums and a deep rolling bass line"), (r"\b(?:edm|house|techno|dance|club|electronic|rave|electro)\b", "a steady four-beat kick drum, synth bass and bright synth chords at a fast tempo"),
    (r"\b(?:synthwave|80'?s|eighties|retro)\b", "analogue synths, gated drums and a pulsing bass line"), (r"\b(?:acoustic|folk|country)\b", "acoustic guitar, light hand percussion and soft bass at a medium tempo"), (r"\b(?:classical|string|strings|violin|cello)\b", "a small string section with sustained, flowing lines"),
    (r"\b(?:reggae|dub|dancehall)\b", "off-beat guitar, round bass and a laid-back drum groove"), (r"\b(?:christmas|xmas|festive)\b", "sleigh bells, light strings and a glockenspiel melody"), (r"\b(?:sad|emotional|melancholy|melancholic)\b", "slow solo piano with long, soft notes and quiet strings"),
    (r"\b(?:upbeat|happy|cheerful|fun|pop|summer|catchy)\b", "bright guitar, claps, light drums and bouncing bass at a quick tempo"), (r"\b(?:tense|scary|creepy|horror|suspense\w*|spooky|dark|eerie)\b", "low sustained strings, sparse deep drums and thin high tones at a slow tempo"),
    (r"\b(?:romantic|love)\b", "soft piano and warm strings at a slow tempo"), (r"\b(?:calm|relaxing|chill\w*|peaceful|soft|gentle|ambient|soothing|quiet|slow|mellow|spa)\b", "soft sustained pads and sparse piano notes at a slow tempo"), (r"\b(?:funk\w*|disco|soul|motown)\b", "syncopated bass, rhythm guitar and a tight drum groove"),
    (r"\b(?:r ?(?:&|and|n) ?b|rnb)\b", "smooth electric piano, deep bass and a slow drum groove"), (r"\b(?:afro\w*|latin|salsa|samba|reggaeton|bossa nova|flamenco)\b", "layered hand percussion, rhythm guitar and a warm bass line"), (r"\b(?:action|intense|fast|energetic|hype|workout)\b", "driving drums, pulsing bass and sharp rhythmic accents at a fast tempo"),
)]


def _find_music(t):
    for m in _MUSIC.finditer(t):
        before = t[:m.start("m")]
        here = before[max(before.rfind("."), before.rfind("!"), before.rfind("?"), before.rfind("\n")) + 1:]
        after = t[m.end():m.end() + 40]
        if re.match(r"\s+(?:on|from|through|in) (?:her|his|their|the|a|an) (?:phone|radio|speakers?|car|headphones|stereo|laptop|club|bar)\b", after, _I) and not re.search(r"\bbackground\b", here + m.group("m"), _I):
            continue
        # "she dances, add upbeat music": an ask in its own words counts even when somebody is dancing
        tail = re.split(r"[,;]|\b(?:and|but|then)\b(?= (?:add|put|include|with|some|play|there|have))", here)[-1]
        behind = re.match(r"\s*(?:is |are )?(?:playing |plays? )?(?:\w+ly )?in the background\b", after, _I) and not re.search(r"\b(?:listen\w*|headphones|earphones|band|radio|dj)\b", tail, _I)
        if behind:
            return m
        if _SCENE.search(here) and not _CLEAR_ASK.search(tail + " " + m.group("m")):
            if not (re.search(r"\bwith\s+(?:[\w&'-]+\s+){0,4}$", tail, _I) and not _SCENE.search(re.split(r"\bwith\b", tail, flags=_I)[-1] + "x") and not re.search(r"\b(?:listen|headphones|earphones|band|dj|radio|speaker)", tail, _I)):
                continue
        return m
    m = _SONG.search(t)
    if m and not _SCENE.search(t[max(0, t.rfind(".", 0, m.start()) + 1):m.start()]):
        return m
    return None


def asked_music(text):
    """True only when background music is asked for in so many words."""
    t = re.sub(r"[\"“][^\"”]*[\"”]|<d>.*?</d>", " ", text or "", flags=re.S)
    if _OFF.search(t):
        return False
    return bool(_find_music(t))


def music(text):
    """The background music asked for, named and described by its instruments and speed; '' when it wasn't asked for."""
    t = re.sub(r"[\"“][^\"”]*[\"”]|<d>.*?</d>", " ", text or "", flags=re.S)
    if _OFF.search(t):
        return ""
    m = _find_music(t)
    if not m:
        return ""
    words = re.split(r"\b(?:with|to|and|plus|playing|add|put|include|play|some|by|on|under|over|have|want|needs?|an?|the|in|of|there|is|are|her|his|set|give|it|background|also|while)\b", (m.group("d") or "").strip(), flags=_I)[-1].strip(" ,-'")
    words = re.sub(r"^(?:my|like|just|bit|nice|good|really|that|this|please|too|then|me)\s+", "", words, flags=_I)
    what = re.sub(r"^(?:background|musical)\s+", "", m.group("m"), flags=_I).lower()
    near = (m.group("d") or "") + " " + what + " " + t[m.end():m.end() + 60].split(".")[0]
    how = next((b for rx, b in _STYLES if rx.search(words)), None) or next((b for rx, b in _STYLES if rx.search(near)), None)
    name = (words + " " + what).strip() if words else ("Light instrumental music" if not how else "Background music")
    return "%s: %s." % (name[:1].upper() + name[1:], how or ("a soft guitar, gentle percussion and light bass at a medium tempo" if not words else "an instrumental piece with melody, bass and light drums at a medium tempo"))


_LEADS = _rx(r"(?:[,;]?\s*\b(?:and|with|plus|also|add|put|play|include|set to|to|have|there is|there's|some|an?|the|in|on|over|i want|it has|give it|needs?)\b)*\s*$")


def without_music(text):
    """The shot without the words that ask for background music: those belong in the music field, not in the scene."""
    t = text or ""
    if _OFF.search(t) and "\x00" not in t:          # "no music": naming it in the scene can bring it in; the music field says N/A
        out = re.sub(r"\s*[,;.]?\s*\b(?:(?:and|but|with|please)\s+)*(?:there (?:is|should be) |i )?" + _OFF.pattern + r"(?: (?:at all|please|in it|on it|playing|in the background))*", "", t, flags=_I).strip(" ,;")
        return out if len(re.findall(r"\w+", out)) >= 2 else t
    if not asked_music(t) or "\x00" in t:
        return t
    m = _find_music(t)
    if not m or re.search(r"[\"<>]", m.group(0)):
        return t
    d = m.group("d") or ""
    lead = re.split(r"\b(?:with|and|plus|add|put|play|include|to|have|in|on|over|want|it|is|while|there)\b", d, flags=_I)[-1]
    a = m.start("m") - len(lead)
    a = len(re.sub(r"\s*\b(?:while|as)\s*$", "", _LEADS.sub("", t[:a]), flags=_I))
    tail = re.match(r"\s*(?:(?:is |are )?(?:playing|plays?|swells?|starts?|begins?|builds?|fades? in|kicks? in)\b)?\s*(?:softly|quietly|loudly|gently)?\s*(?:(?:in|on) the background|behind it|over it|underneath|throughout|over the top|on(?=\s*(?:[,.!?]|$)))?\s*(?:only(?=\s*(?:[,.!?]|$)))?", t[m.end():], _I)
    rest = t[m.end() + tail.end():]
    out = (t[:a].rstrip(" ,;") + (" " if re.match(r"\w", rest) else "") + rest).strip(" ,;")
    out = re.sub(r"\s+([,.!?])", r"\1", re.sub(r"([.!?])\s*[.!?]+", r"\1", out)).strip()
    return out if len(re.findall(r"\w+", out)) >= 2 else t


_MUSIC_WORD = _rx(r"\b(?:background |soft |gentle |upbeat |cinematic |ambient )*(?:music(?:al)?|soundtrack|orchestral|score swells|underscore)\b")


def no_music(text, said):
    """After the Prompt Enhancer: music it added by itself comes out again unless the person asked for some."""
    t = text or ""
    if asked_music(said):
        return t
    t = re.sub(r"(?im)^(\s*non_diegetic_music\s*:)[ \t]*.*(?:\n(?!\s*\w+\s*:|\s*$).*)*", r"\1 N/A", t)
    if _MUSIC_WORD.search(said or ""):           # music is part of the scene (a band, headphones): leave the wording
        return t
    out = []
    for s in re.split(r"(?<=[.!?])(\s+)", t):
        if _MUSIC_WORD.search(re.sub(r"non_diegetic_music", "", s)) and not re.search(r"<d>|\"", s):
            # only the part about music goes; "Waves roll in while soft music plays." keeps its waves
            parts = [p for p in re.split(r"(\s*(?:,|;|\bwhile\b|\bas\b|\band\b)\s*)", s)]
            keep = "".join(p for i, p in enumerate(parts) if i % 2 == 0 and p.strip() and not _MUSIC_WORD.search(p) and len(p.split()) > 1 for p in [p.strip() + ", "]).strip(" ,")
            s = (keep.rstrip(".!?") + ".") if keep else ""
            s = s[:1].upper() + s[1:]
        out.append(s)
    return re.sub(r"[ \t]{2,}", " ", "".join(out)).strip() or (said or "").strip()


# ------------------------------------------------------------------ video
_MOVE = [(_rx(a), b) for a, b in (
    (r"(?<!camera )(?<!cameras )\b(?:(?:and|then)\s+)?(?:it\s+)?(?:slowly\s+)?zoom(?:s|ing)?(?: slowly)? in\b", "the camera pushes in slowly"), (r"(?<!camera )\b(?:(?:and|then)\s+)?(?:it\s+)?(?:slowly\s+)?zoom(?:s|ing)?(?: slowly)? out\b", "the camera pulls out slowly"),
    (r"(?<!camera )\b(?:(?:and|then)\s+)?(?:slowly\s+)?pan(?:s|ning)? (?=left|right|across|to the|around)", "the camera pans slowly "), (r"\b(?:spin|circle|go|move|rotate)(?:s|ing)? (?:the camera )?(?:around|round) (?=her|him|them|the (?:wo)?man|it\b)(?<!she )", "the camera arcs slowly around "),
    (r"\bcamera (?:goes|going|moves|moving|follows|following) (?:with |behind |after )?(?=her|him|them|the (?:wo)?man)", "the camera tracks smoothly with "), (r"\bshaky cam(?:era)?\b", "handheld camera with a slight shake"), (r"^\s*(?:an? )?slow ?-?mo(?:tion)?(?: (?:shot|video|clip))? of\b", "a slow-motion shot of"), (r"(?<!in )\bslow ?-?mo\b", "in slow motion"), (r"(?<=in )slow ?-?mo\b", "slow motion"), (r"^\s*(?:an? )?time ?-?lapse(?: (?:shot|video|clip))? of\b", "a time-lapse shot of"), (r"\bsped up\b|(?<!a )\btime ?-?lapse\b(?! (?:shot|video|of))", "as a time-lapse"), (r"^\s*(?:spin|circle|go|rotate|orbit) (?:the camera )?(?:around|round) (?=the |a |an |it\b)", "the camera arcs slowly around "),
)]


def camera_words(text):
    """'zoom in on her face' -> 'the camera pushes in slowly on her face': a move the model knows, not an instruction."""
    t = text or ""
    for rx, to in _MOVE:
        def f(m):
            lead = re.match(r"(?:and|then)\s+", m.group(0), _I)
            s = (lead.group(0) if lead else "") + to
            return s[:1].upper() + s[1:] if m.start() == 0 or t[:m.start()].rstrip()[-1:] in ".!?" else s
        t = rx.sub(f, t)
    return t


def video_open(text, from_picture=False, single=True):
    """The opening a professional shot starts with: style, then the first framing. Not for a video that starts from
    a picture (the picture already sets both)."""
    t = text or ""
    if from_picture or level(t) == "pro":
        return ""
    art = bool(_ART.search(t))
    style = "" if art or _PHOTO.search(t) else "Live-action, realistic"
    k = kind(t)
    shot = "" if not single or art or k == "graphic" or level(t) == "full" else _shot(t, k).replace("a clear, well-framed shot", "a medium shot")
    out = ", ".join(x for x in (style, shot) if x)
    return (out[:1].upper() + out[1:] + ".") if out else ""


_VERB = r"(?:says?|shouts?|whispers?|asks?|yells?|screams?|replies|sings?)"


def speakers(text):
    """MiniMax's form for a spoken line: 'she (S1) says: <d>...'. Two people talking get S1 and S2."""
    t = text or ""
    if re.search(r"\(S\d\)", t) or _rx(r"\b(?:other|another|second) (?:wo)?man\b").search(t):
        return t
    who = {}

    def f(m):
        near = re.findall(r"\b(she|her|woman|girl|lady|he|his|man|guy|boy|they|person)\b", t[:m.start("v")], _I)
        g = "f" if near and near[-1].lower() in ("she", "her", "woman", "girl", "lady") else ("m" if near and near[-1].lower() in ("he", "his", "man", "guy", "boy") else "n")
        n = who.setdefault(g, len(who) + 1)
        lead = "she " if g == "f" else "he " if g == "m" else ""
        own = lead if re.search(r"(?:\band|\bthen|,)\s*$", t[:m.start("v")], _I) else ""       # "turns and says" -> "turns and she (S1) says"
        return "%s(S%d) %s: <d>" % (own, n, m.group("v"))
    return re.sub(r"(?P<v>\b" + _VERB + r")\s*[:,]?\s*<d>", f, t)


def silent(text):
    """"no sound", "silent video": nothing is heard."""
    return bool(_rx(r"\b(?:no|without(?: any)?) (?:sounds?|audio|noise)\b|\bsilent (?:video|film|clip|movie)\b|\bmute(?:d)?(?: it| the video| video)?\s*$").search(text or ""))


def ltx_prompt(text, heard, said, opening=""):
    """LTX reads one present-tense paragraph: opening shot, what happens, camera, then the sound. What plays is stated,
    so it doesn't make up music of its own."""
    t = without_music(text or "").strip()
    out = (opening + " " if opening else "") + t[:1].upper() + t[1:]
    out += "" if out.endswith((".", "!", "?", '."', '!"', '?"')) else "."
    if opening and not re.search(r"\b(?:camera|handheld|tracking|pans?|tilts?|dolly|time-lapse)\b", t, _I):
        out += " The camera holds steady with a slow, natural drift."
    m = music(said)
    if silent(said) and not m:
        return out + " Near silence, with only faint room tone."
    voices = bool(re.search(r'["\u201c]', t))
    what = list(heard) + (["clear voices"] if voices else [])
    what = (", ".join(what[:-1]) + " and " + what[-1]) if len(what) > 1 else (what[0] if what else "the natural sound of the place")
    if m:
        name, how = m.split(":", 1)
        return "%s The audio is %s, with %s in the background:%s" % (out, what, re.sub(r"^background ", "", name[:1].lower() + name[1:]), how)
    return "%s The only audio is %s, recorded on location." % (out, what)


# ------------------------------------------------------------------ the 'Understood' line
def labels(text, video=False):
    """Short words for what was added because the prompt left it out."""
    out = [lab for _s, lab in wishes(text)]
    return out
