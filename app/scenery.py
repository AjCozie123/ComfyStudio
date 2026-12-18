"""What a short request leaves out when somebody goes somewhere new: what the place looks like, its light, the things that
belong to what they are doing, and how the body does it.

Written the way Ideogram 4.6's own prompting guide asks (docs/prompting.md and image_to_image_v1.txt in
ideogram-oss/ideogram4.6): everything new gets a colour and a material, one thing per entry, active voice, nothing about
what is NOT there, and ordinary choices rather than striking ones. ideogram_smart.py builds the caption from this;
plain.py uses only look() for the other edit engines.

Adding a place, a thing or an activity: one line in the table. Your own words always win over the table's."""
import re

_I = re.I

# ---------------------------------------------------------------- places: words, "in" or "out" of doors, what is seen there, who is there
_P = [
    (r"caf[eé]|coffee (?:shop|house)|tea room", "in", "wooden tables and chairs, warm pendant lights and a coffee counter along the wall", "customers sitting at the other tables"),
    (r"restaurant|diner|canteen|cafeteria", "in", "tables laid with white plates and glasses, dark wood panelling and soft wall lights", "diners sitting at the other tables"),
    (r"bakery", "in", "wooden shelves of golden bread and pastries and a glass counter", "customers at the counter"),
    (r"bar|pub", "in", "a polished wooden counter, shelves of lit bottles and dark stools", "people standing at the counter"),
    (r"night ?club|club", "in", "coloured stage lights, light haze and a dark dance floor", "people dancing"),
    (r"casino", "in", "green felt card tables, rows of lit slot machines and a patterned red carpet", "players around the tables"),
    (r"kitchen", "in", "cream cabinets, a wooden worktop, a steel cooker and a window", ""),
    (r"bathroom", "in", "white tiled walls, a white sink and a mirror", ""),
    (r"bedroom|hotel room", "in", "a double bed with white linen, a wooden bedside table and a lamp", ""),
    (r"living room|lounge", "in", "a grey fabric sofa, a wooden coffee table and a large window", ""),
    (r"dining room", "in", "a long wooden table, high-backed chairs and a hanging lamp", ""),
    (r"hallway|corridor", "in", "cream walls, a row of doors and a polished floor", ""),
    (r"lobby|hotel(?: lobby)?", "in", "a marble floor, beige armchairs and a wooden reception desk", "guests with suitcases"),
    (r"office", "in", "white desks, black office chairs, computer screens and large windows", "colleagues working at their desks"),
    (r"classroom|school", "in", "rows of wooden desks, a green chalkboard and tall windows", "pupils at the desks"),
    (r"library", "in", "tall wooden bookshelves full of books and brass reading lamps", "people reading at long tables"),
    (r"bookshop|bookstore", "in", "wooden shelves packed with colourful books and a small table of new titles", "customers browsing"),
    (r"hospital", "in", "pale blue walls, a white bed with metal rails and a drip stand", "nurses in blue uniforms"),
    (r"gym", "in", "black rubber flooring, racks of dumbbells and wall mirrors", "people training on the machines"),
    (r"boxing ring", "in", "a white canvas floor, red and blue ropes and bright overhead lights", "a crowd around the ring"),
    (r"spa|sauna", "in", "pale wooden benches, folded white towels and soft steam", ""),
    (r"recording studio", "in", "dark foam wall panels, a wide mixing desk and a large microphone on a stand", ""),
    (r"studio", "in", "a plain light grey backdrop and even studio light", ""),
    (r"concert hall|opera house", "in", "a wide wooden stage, tall curved panels and rows of red seats", "a full audience in the seats"),
    (r"concert|festival", "in", "a lit stage, beams of coloured light and haze", "a large crowd with raised hands"),
    (r"stage", "in", "a dark wooden floor, black curtains and bright spotlights from above", "rows of audience in the dark"),
    (r"theatre|theater|cinema", "in", "rows of red velvet seats and a wide curtain", "people in the seats"),
    (r"party", "in", "colourful balloons, paper garlands and a table with drinks", "guests talking and laughing"),
    (r"wedding", "out", "rows of white chairs, an arch of pale pink roses and a green lawn", "guests in smart clothes"),
    (r"church|cathedral|chapel", "in", "stone walls, wooden pews and tall stained-glass windows", "people in the pews"),
    (r"temple", "out", "carved stone pillars, wide steps and golden roofs", "visitors on the steps"),
    (r"castle|palace|throne room|ballroom", "in", "tall stone walls, red and gold banners, iron chandeliers and arched windows", "courtiers along the walls"),
    (r"museum|(?:art )?gallery", "in", "white walls, framed paintings and a pale wooden floor", "visitors looking at the walls"),
    (r"supermarket", "in", "long shelves of colourful packets, white strip lights and a shiny floor", "shoppers in the aisle"),
    (r"shopping (?:mall|centre|center)|mall", "in", "bright glass shop fronts, a polished pale floor and escalators", "shoppers with bags"),
    (r"shop|store|boutique", "in", "wooden shelves, hanging rails and a small counter", "customers browsing"),
    (r"salon|barber'?s?(?: shop)?|hairdresser'?s?", "in", "black leather chairs, large lit mirrors and shelves of bottles", "customers in the chairs"),
    (r"laundrette|laundromat", "in", "a row of steel washing machines with round glass doors and a tiled floor", ""),
    (r"market", "out", "wooden fruit stalls under striped canvas awnings and crates of vegetables", "shoppers between the stalls"),
    (r"airport", "in", "tall windows with planes outside, rows of grey seats and a shiny floor", "travellers with suitcases"),
    (r"(?:train|railway|subway|tube|metro|underground) (?:station|platform)|subway|station", "in", "a long platform, steel pillars, a yellow safety line and a train at the edge", "passengers on the platform"),
    (r"(?:petrol|gas) station", "out", "a row of fuel pumps under a bright flat canopy", ""),
    (r"bus (?:stop|station)", "out", "a glass shelter, a metal bench, a timetable and a road behind", "people waiting"),
    (r"train(?: carriage)?", "in", "blue fabric seats, steel handrails and wide windows with fields outside", "passengers in the seats"),
    (r"bus", "in", "rows of patterned seats, yellow handrails and wide windows", "passengers in the seats"),
    (r"plane|aeroplane|airplane|private jet", "in", "cream leather seats, oval windows and a soft blue cabin light", "passengers in the seats"),
    (r"spaceship|spacecraft|space station|rocket", "in", "white curved walls, panels of lit buttons and a round window onto the stars", "crew in white suits"),
    (r"cockpit", "in", "panels of dials and switches and a wide windscreen with clouds outside", ""),
    (r"submarine", "in", "steel walls, pipes, round portholes and green instrument lights", ""),
    (r"taxi|limo(?:usine)?|car", "in", "leather seats, a dashboard and side windows with the street outside", ""),
    (r"garage|workshop", "in", "a concrete floor, a red tool chest and walls hung with tools", ""),
    (r"factory|warehouse", "in", "tall steel shelving, a concrete floor and strip lights", "workers in orange vests"),
    (r"lab(?:oratory)?", "in", "white benches, glass flasks and steel equipment", "scientists in white coats"),
    (r"prison(?: cell)?|jail", "in", "grey concrete walls, steel bars and a narrow bed", ""),
    (r"cabin|treehouse", "in", "log walls, a woollen rug and a small window with trees outside", ""),
    (r"barn|stables?", "in", "weathered wooden beams, bales of golden straw and dusty light", ""),
    (r"greenhouse", "in", "glass walls, rows of green plants and wooden benches", ""),
    (r"cave", "in", "rough brown rock walls and daylight at the entrance", ""),
    (r"tunnel", "in", "curved brick walls and a line of lamps", ""),
    (r"aquarium", "in", "a huge blue tank of fish behind glass and a dark floor", "visitors by the glass"),
    (r"arcade", "in", "rows of glowing game machines and neon signs", "players at the machines"),
    (r"swimming pool|pool", "out", "clear turquoise water, pale stone tiles and white loungers", "swimmers and people on the loungers"),
    (r"ice rink", "in", "smooth white ice, low boards around it and bright lights", "other skaters"),
    (r"beach|seaside|shore", "out", "pale sand, low blue-green waves and a clear sky", "people on towels and in the water"),
    (r"sea|ocean", "out", "deep blue water, small white waves and an open horizon", ""),
    (r"island", "out", "white sand, tall palm trees and turquoise water", ""),
    (r"pier|jetty|harbou?r|marina", "out", "weathered wooden planks, moored boats and calm water", "people walking along it"),
    (r"boat|yacht|ship|ferry", "out", "a wooden deck, white railings and blue water all around", "passengers on the deck"),
    (r"lake", "out", "calm blue water, a wooden jetty and green hills behind", ""),
    (r"river|canal", "out", "slow green water, grassy banks and willow trees", ""),
    (r"waterfall", "out", "white water falling over dark wet rocks and green ferns", ""),
    (r"forest|woods?", "out", "tall pine trees, green ferns and a mossy floor", ""),
    (r"jungle|rainforest", "out", "broad green leaves, hanging vines and shafts of light", ""),
    (r"countryside|farm|vineyard|orchard", "out", "rolling green fields, hedgerows and a stone farmhouse in the distance", ""),
    (r"field|meadow", "out", "long green grass, small wildflowers and an open sky", ""),
    (r"garden|courtyard|back ?yard", "out", "a green lawn, flower beds and a wooden fence", ""),
    (r"park", "out", "green lawns, large oak trees and a paved path", "people walking and sitting on the grass"),
    (r"playground", "out", "a red slide, swings and soft rubber ground", "children playing"),
    (r"zoo", "out", "wide paths, green trees and animal enclosures behind low fences", "visitors at the fences"),
    (r"theme park|fairground", "out", "a lit Ferris wheel, striped stalls and strings of coloured lights", "families walking around"),
    (r"campsite|tent", "out", "green canvas tents, a small campfire and pine trees", ""),
    (r"hot[- ]air balloon", "out", "a wicker basket, the striped balloon overhead and small fields far below", ""),
    (r"desert", "out", "rolling orange sand dunes and a pale blue sky", ""),
    (r"canyon|cliffs?", "out", "steep layered rock, a long drop and a wide view to the horizon", ""),
    (r"volcano", "out", "black rock, glowing orange lava and drifting smoke", ""),
    (r"glacier|iceberg|north pole|south pole|arctic|antarctica", "out", "blue-white ice, wind-blown snow and a pale sky", ""),
    (r"mountain road|mountains?|hill(?:s|side|top)?|valley", "out", "rocky peaks, green slopes and a wide sky", ""),
    (r"snow|ski (?:slope|resort)", "out", "deep white snow, frosted pine trees and a pale sky", ""),
    (r"bridge", "out", "steel cables, a wide walkway and water below", "people crossing it"),
    (r"rooftop|terrace|balcony|patio", "out", "pale paving, potted plants, a railing and a view over the rooftops", "people with drinks"),
    (r"alley(?:way)?", "out", "brick walls, metal fire escapes and wet cobbles", ""),
    (r"car park|parking (?:lot|garage)", "out", "grey tarmac, white painted bays and parked cars", ""),
    (r"street|road|city|town|village|times square", "out", "shop fronts, parked cars and wide pavements", "people walking past"),
    (r"stadium|football (?:pitch|match|game)|racetrack", "out", "bright green turf, white lines and tall stands with floodlights", "a crowd in the stands"),
    (r"golf course", "out", "short green grass, sandy bunkers and a small flag", ""),
    (r"(?:tennis |basketball )?court", "out", "a smooth painted surface, white lines and a tall wire fence", "people watching"),
    (r"runway|catwalk", "in", "a long glossy white floor, dark sides and bright spotlights", "rows of seated guests"),
    (r"courtroom", "in", "dark wooden panels, a raised judge's bench and rows of benches", "people on the benches"),
    (r"underwater", "in", "clear blue water, shafts of light and coral", ""),
    (r"battlefield", "out", "churned muddy ground, torn flags and drifting smoke", "soldiers in the distance"),
    (r"moon", "out", "grey dusty ground, small craters and a black starry sky with the Earth in it", ""),
    (r"mars", "out", "rusty red sand, scattered rocks and a dusty pink sky", ""),
    (r"space", "out", "a deep black sky full of stars and a blue planet below", ""),
    (r"paris", "out", "cream stone buildings, wrought-iron balconies and a cafe terrace", "people walking past"),
    (r"london", "out", "red brick terraces, black iron railings and a red double-decker bus", "people walking past"),
    (r"new york|manhattan", "out", "tall buildings, yellow taxis and steam from the road", "people walking past"),
    (r"tokyo|japan", "out", "bright vertical shop signs, narrow streets and hanging lanterns", "people walking past"),
    (r"venice", "out", "green canals, black gondolas and faded pink buildings", "people on the bridges"),
    (r"rome|italy", "out", "warm ochre buildings, cobbled ground and a stone fountain", "people walking past"),
    (r"greece|santorini", "out", "white houses, blue domes and the sea below", ""),
    (r"spain|barcelona", "out", "sandy stone buildings, balconies with flowers and palm trees", "people walking past"),
    (r"dubai", "out", "tall glass towers, palm trees and wide clean roads", ""),
    (r"las vegas", "out", "huge glowing hotel signs, fountains and palm trees", "people walking past"),
    (r"miami|los angeles|california|hawaii", "out", "tall palm trees, pastel buildings and bright sun", "people walking past"),
    (r"egypt", "out", "huge sandstone pyramids, pale sand and a hazy sky", ""),
]
PLACES = [(re.compile(r"\b(?:%s)\b" % rx, _I), io, seen, who) for rx, io, seen, who in _P]
WORDS = "|".join(p[0] for p in _P)                         # every place this file knows, for ideogram_smart's reader
COUNTRIES = r"italy|japan|greece|santorini|spain|dubai|egypt|hawaii|california|manhattan|antarctica|the arctic|the north pole|the south pole"

_SNOWY = "rocky peaks, deep white snow, frosted pine trees and a wide sky"
_COLD = re.compile(r"\b(?:skiing|snowboard\w*|snow(?:y|ing)?|winter)\b", _I)
_BUSY = re.compile(r"\b(?:busy|crowded|packed|bustling|full of people|lots of people|lively)\b", _I)
_KEEP_THE = re.compile(r"\b(?:moon|sea|ocean|desert|mountains|countryside|woods|jungle|snow|north pole|south pole|arctic)$", _I)

# ---------------------------------------------------------------- light
_TIMES = [  # words, indoors, outdoors
    (r"night(?: ?time)?(?!\s?(?:gown|dress|wear|club|stand|shirt))|midnight(?! blue)", "warm lamplight with dark windows", "cool dark night light with pools of warm street light"),
    (r"evening(?: ?time)?|dusk|twilight|blue hour", "warm evening lamplight with dusk-blue windows", "soft low evening light with warm lamps just lit"),
    (r"sunset|golden hour", "low orange sunset light through the windows", "low orange sunset light with long soft shadows"),
    (r"sunrise|dawn|(?:early )?morning(?! (?:suit|coat|dress))", "soft fresh morning light through the windows", "soft pale morning light with long shadows"),
    (r"candle ?lit|candle ?light", "warm flickering candlelight", "warm flickering candlelight"),
    (r"neon(?:[- ]lit| lights?| glow)", "pink and blue neon light", "pink and blue neon light"),
    (r"moonlight|moonlit", "pale blue moonlight through the windows", "pale blue moonlight"),
    (r"storm(?:y)?|thunder\w*|rain(?:y|ing)?(?! (?:boots|jacket|hat|coat))", "soft grey light with rain running down the windows", "soft grey overcast light"),
    (r"snow(?:y|ing)|fog(?:gy)?|mist(?:y)?|overcast|cloudy", "soft grey daylight through the windows", "soft white overcast light"),
    (r"sunny|noon|midday|summer(?:time)?(?! (?:dress|clothes|outfit|top|hat))|afternoon|day ?time", "bright daylight through the windows", "bright warm sunlight with crisp shadows"),
]
_TIMES = [(re.compile(r"\b(?:%s)\b" % rx, _I), i, o) for rx, i, o in _TIMES]
_OWN_LIGHT = [(r"night ?club|club|concert|festival|arcade", "coloured stage light in a dark room"), (r"stage|theatre|theater|runway|catwalk|boxing ring", "bright spotlight from above in a dark room"),
              (r"restaurant|bar|pub|casino|church|cathedral|castle|palace", "low warm lamplight"), (r"moon|space", "hard white sunlight with black shadows"),
              (r"underwater|aquarium", "cool blue light from above"), (r"caf[eé]|coffee|bakery|bookshop|cabin|library", "soft warm indoor light")]
_WEATHER = [(r"rain(?:y|ing)?|storm(?:y)?", ["falling rain", "wet shining ground", "small puddles"]), (r"snowing|falling snow|in the snow", ["falling snowflakes", "settled snow"]), (r"fog(?:gy)?|mist(?:y)?", ["thin drifting mist"])]


def find(place):
    return next((p for p in PLACES if p[0].search(place or "")), None)


def outdoors(place):
    hit = find(place)
    return bool(hit and hit[1] == "out")


def look(place, text="", extra=""):
    """"a busy cafe" -> "a busy cafe with wooden tables and chairs, ... and customers sitting at the other tables"."""
    p = re.sub(r"\s+", " ", place or "").strip()
    if re.match(r"the\s", p, _I) and not _KEEP_THE.search(p):
        w = re.sub(r"^the\s+", "", p, flags=_I)
        p = ("an " if re.match(r"[aeiou]", w, _I) else "a ") + w
    if re.fullmatch(COUNTRIES + r"|tokyo|paris|london|new york|venice|rome|las vegas|los angeles|miami|barcelona|amsterdam|berlin|hong kong|manchester", p, _I):
        p = "a street in " + " ".join(w.capitalize() for w in p.split())
    hit = find(place)
    seen = _SNOWY if hit and _COLD.search(p + " " + (text or "")) and re.search(r"mountain|hill|slope|valley", p, _I) else hit[2] if hit else ""
    things = [x for x in re.split(r", | and (?!.* and )(?=[^,]+$)", seen) if x]
    things = [x for x in things if not re.search(r"\bwith\b.*\b%s\b" % re.escape(x.split()[-1]), p, _I)]
    if hit and hit[3] and (_BUSY.search(p) or _busy_said(text, hit)):
        things.append(hit[3])
    if hit and hit[1] == "out":
        things += [w for rx, ws in _WEATHER for w in ws if re.search(r"\b(?:%s)\b" % rx, text or "", _I)]
    out = p + (" with " if " with " not in p else ", ") + _list(things) if things else p
    return out + (", " + extra if extra else "")


def _busy_said(text, hit):
    return any(_BUSY.search(m.group(1)) for m in re.finditer(r"\b(?:the|this)\s+(?:place|room|%s)\s+(?:is|looks)\s+([^.,;]+)" % hit[0].pattern.strip(r"\b"), text or "", _I)) or \
        bool(re.search(r"\b(?:lots of|many|other) people (?:around|in the background|behind)\b|\bpeople (?:around|in the background|behind) (?:her|him|them)\b", text or "", _I))


def light(place, text=""):
    for rx, t in _OWN_LIGHT[:2]:                       # a night club or a stage is lit the same at any hour
        if re.search(r"\b(?:%s)\b" % rx, place or "", _I):
            return t
    for rx, i, o in _TIMES:
        if rx.search(text or "") or rx.search(place or ""):
            return o if outdoors(place) else i
    own = next((t for rx, t in _OWN_LIGHT if re.search(r"\b(?:%s)\b" % rx, place or "", _I)), "")
    return own or ("natural daylight" if outdoors(place) else "soft even indoor light")


def _list(x):
    return x[0] if len(x) == 1 else ", ".join(x[:-1]) + " and " + x[-1]


# ---------------------------------------------------------------- doing something: what goes with it, and where it happens if you didn't say
# words, the place it can only be ("" = not ours to say), how the body does it, the thing it needs (noun it is known by, how it looks and where it is)
_DO = [
    (r"surf(?:s|ing)(?! (?:the (?:web|net|internet)|shop|magazine))", "the open sea with a curling blue-green wave and white spray", "{S} stand{s} side-on on the surfboard with bent knees and both arms out for balance", ("surfboard", "a white surfboard on the water, under {p} feet")),
    (r"snowboarding", "a snowy mountain slope with deep white snow and frosted pine trees", "{S} crouch{es} side-on on the snowboard with both arms out for balance", ("snowboard", "a black snowboard under {p} feet, on the snow")),
    (r"skiing(?! (?:goggles|jacket|suit|gear|holiday))", "a snowy mountain slope with deep white snow and frosted pine trees", "{p} knees are bent, {p} body leans forward and each hand grips a ski pole", ("skis", "a pair of red skis under {p} feet and a thin black ski pole in each hand")),
    (r"ice[- ]?skat(?:es|ing)", "an ice rink with smooth white ice and low boards around it", "{S} glide{s} on one foot with the other leg lifted behind and both arms out", ("skates", "a pair of white ice skates on {p} feet")),
    (r"skateboarding|(?:on|riding) (?:an? )(?:[\w-]+ ){0,2}skateboard", "", "{S} stand{s} side-on on the skateboard with bent knees and both arms out", ("skateboard", "a black skateboard with white wheels under {p} feet")),
    (r"scuba[- ]?div(?:es|ing)", "an underwater reef with clear blue water, shafts of light and coral", "{p} body floats level in the water with the legs stretched out behind", ("tank", "a steel air tank on {p} back")),
    (r"snorkel(?:s|ling|ing)?", "clear shallow turquoise sea with coral below", "{p} body floats level at the surface", ("snorkel", "a clear diving mask and a blue snorkel on {p} face")),
    (r"sky[- ]?div(?:es|ing)", "a wide blue sky high above white clouds and distant fields", "{p} body falls belly down with the arms and legs spread and the hair blown up", ("parachute", "a black parachute pack strapped to {p} back")),
    (r"rock[- ]?climbing", "a steep sunlit rock face with a wide valley below", "{p} hands grip the rock above {p} head and both feet push against small ledges", ("rope", "a blue climbing rope tied to a harness at {p} waist")),
    (r"swim(?:s|ming)(?! (?:costume|trunks|suit|pool|goggles|cap))", "", "{p} body is in the water up to the shoulders with the arms reaching forward", None),
    (r"play(?:s|ing)? tennis", "a tennis court with a blue painted surface, white lines and a net", "{S} swing{s} the racket with both feet planted apart", ("racket", "a black tennis racket in {p} hand and a yellow ball in front of it")),
    (r"play(?:s|ing)? (?:football|soccer)", "a green football pitch with white lines and a goal behind", "{p} one leg swings forward to kick the ball and {p} arms balance the body", ("ball", "a white and black football on the grass at {p} foot")),
    (r"play(?:s|ing)? basketball", "an indoor basketball court with a polished wooden floor and a hoop", "{S} jump{s} with both hands raising the ball above {p} head", ("ball", "an orange basketball in {p} hands")),
    (r"play(?:s|ing)? golf", "a golf course with short green grass, sandy bunkers and a small flag", "{S} stand{s} side-on with both hands on the club, at the end of a swing", ("club", "a steel golf club in {p} hands")),
    (r"boxing(?! (?:day|gloves|match|ring|shorts|gym))", "a boxing ring with a white canvas floor and red ropes", "{p} fists are up in front of {p} chin and {p} knees are slightly bent", ("gloves", "a pair of red leather boxing gloves on {p} hands")),
    (r"lift(?:s|ing) (?:heavy )?weights|weight ?lifting|working out(?! (?:the|how|what|why|a)\b)", "a gym with black rubber flooring, racks of dumbbells and wall mirrors", "{p} elbows are bent and {p} arms lift the dumbbells to shoulder height", ("weights", "a black dumbbell in each hand")),
    (r"(?:do(?:es|ing)|practi[sc]ing) (?:some |her |his )?yoga", "", "{S} hold{s} a steady yoga pose with a straight back", ("mat", "a purple yoga mat under {o}")),
    (r"rid(?:es|ing) (?:an?|the|her|his) (?:[\w-]+ ){0,2}horse|horse[- ]?riding|on (?:an? |the )?(?:[\w-]+ ){0,2}horse(?:back)?", "", "{S} sit{s} astride the horse with one leg on each side and both hands on the reins", ("horse", "a chestnut brown horse with a leather saddle, under {o}")),
    (r"(?:rid(?:es|ing)|on) (?:an?|the|her|his) (?:[\w-]+ ){0,2}(?:motor(?:bike|cycle)|scooter|moped)", "", "{S} sit{s} astride it with both hands on the handlebars and both feet on the footrests", ("motorbike", "a black motorbike with a chrome engine, under {o}")),
    (r"(?:rid(?:es|ing)|on) (?:an?|the|her|his) (?:[\w-]+ ){0,2}(?:bike|bicycle)|cycling(?! (?:shorts|jersey|helmet|gear|top))", "", "{S} sit{s} on the saddle with both hands on the handlebars and both feet on the pedals", ("bike", "a dark green bicycle, under {o}")),
    (r"(?:cooking|frying)(?! (?:pots?|pan|book|show|oil|apron))", "", "{S} stand{s} at the cooker, one hand on the handle of the pan and the other stirring with a wooden spoon", ("pan", "a black frying pan of food on the cooker in front of {o}")),
    (r"fishing(?! (?:boat|rod|net|hat|village|trip))", "", "both hands hold the fishing rod out in front of {o}", ("rod", "a long black fishing rod with a thin line running into the water")),
    (r"(?:fix(?:es|ing)?|repair(?:s|ing)?) (?:an?|the|her|his) (?:[\w-]+ ){0,2}car", "", "{S} lean{s} over the engine with a steel spanner in one hand", ("car", "a red car with its bonnet open, in front of {o}")),
    (r"driv(?:es|ing) (?:an?|the|her|his) (?:[\w-]+ ){0,2}car", "an open road with green fields on both sides", "{S} sit{s} in the driver's seat with both hands on the steering wheel", ("car", "a dark blue car around {o}, seen through its open side window")),
    (r"play(?:s|ing)? (?:the |a )?(?:[\w-]+ )?piano", "", "{S} sit{s} at the piano with both hands on the keys", ("piano", "a black grand piano in front of {o}")),
    (r"play(?:s|ing)? (?:the |a )?drums?", "", "{S} sit{s} behind the drums with a wooden stick in each hand", ("drums", "a red drum kit with brass cymbals in front of {o}")),
    (r"play(?:s|ing)? (?:the |a |an )?(?:acoustic |electric )?guitar", "", "one hand presses the strings on the neck and the other strums over the body of the guitar", ("guitar", "a light brown acoustic guitar held against {p} body")),
    (r"(?:giv(?:es|ing)|making) (?:a |an )?(?:speech|talk|presentation)|sing(?:s|ing)", "", "one hand holds the microphone near {p} mouth and the other is open in front of {o}", ("microphone", "a black microphone in {p} hand")),
    (r"blow(?:s|ing)? out (?:the |her |his |some )?(?:birthday )?candles", "", "{S} lean{s} forward over the cake with pursed lips", ("cake", "a white iced birthday cake with small lit candles on a table in front of {o}")),
    (r"hav(?:e|ing) a picnic|picnick(?:s|ing)", "", "{S} sit{s} on the blanket with {p} legs folded to one side", ("blanket", "a red and white checked blanket on the grass, with a wicker basket and food on it")),
    (r"walk(?:s|ing)? (?:the|a|her|his|their) (?:[\w-]+ ){0,2}dog", "", "{S} walk{s} with the lead in one hand", ("dog", "a short-haired brown and white dog on a red lead, walking beside {o}")),
    (r"(?:push(?:es|ing)?) (?:an?|the) (?:shopping )?(?:trolley|cart)", "", "both hands hold the handle of the trolley", ("trolley", "a steel shopping trolley with groceries in it, in front of {o}")),
    (r"paint(?:s|ing)? (?:a picture|a portrait|on (?:a|the) canvas|at (?:an|the) easel)", "", "one hand holds a thin brush to the canvas", ("easel", "a wooden easel with a half-painted canvas in front of {o}")),
]
DOES = [(re.compile(r"\b(?:%s)\b" % rx, _I), where, pose, gear) for rx, where, pose, gear in _DO]
_NOT_DOING = re.compile(r"\b(?:not|never|stop(?:s|ped)?|without|about|talk\w* about|watch\w*|magazine|book|lesson|after|before)\b[^.,]{0,20}$", _I)


def doing(text):
    """The table line for what they are doing, or None."""
    for rx, where, pose, gear in DOES:
        m = rx.search(text or "")
        if m and not _NOT_DOING.search(text[:m.start()]):
            return m, where, pose, gear
    return None


# ---------------------------------------------------------------- things: what they look like when you only name them
_LOOKS = {
    "coffee": "a white ceramic cup filled with dark coffee", "tea": "a white porcelain cup filled with amber tea", "water": "a clear glass of water", "beer": "a clear pint glass of golden beer",
    "wine": "a clear stemmed glass half filled with red wine", "champagne": "a tall thin glass of pale golden champagne", "juice": "a tall clear glass of orange juice",
    "cocktail": "a clear stemmed glass of pale pink cocktail", "milkshake": "a tall glass of pink milkshake with a straw", "hot chocolate": "a white mug of hot chocolate with cream on top",
    "cup": "a white ceramic cup", "mug": "a white ceramic mug", "glass": "a clear glass", "bottle": "a clear glass bottle",
    "croissant": "a golden-brown flaky croissant", "cake": "a slice of chocolate cake", "pizza": "a slice of pizza with melted cheese and tomato", "burger": "a burger in a golden bun", "sandwich": "a sandwich in brown bread",
    "ice cream": "a waffle cone with white ice cream", "apple": "a shiny red apple", "pasta": "a white bowl of pasta in red sauce", "plate": "a white ceramic plate", "bowl": "a white ceramic bowl",
    "book": "an open book with a dark green cover", "newspaper": "an open newspaper with black print", "magazine": "an open glossy magazine", "phone": "a black smartphone", "laptop": "an open silver laptop",
    "umbrella": "an open black umbrella", "flowers": "a bunch of pink and white roses", "bouquet": "a bouquet of pink and white roses", "microphone": "a black microphone", "menu": "a printed cream menu",
    "table": "a wooden table", "desk": "a light wooden desk", "counter": "a polished wooden counter", "bench": "a wooden bench", "chair": "a wooden chair", "stool": "a wooden stool", "armchair": "a brown leather armchair",
    "sofa": "a grey fabric sofa", "couch": "a grey fabric sofa", "bed": "a bed with white linen", "blanket": "a red and white checked blanket", "towel": "a blue and white striped towel", "rug": "a soft cream rug",
    "throne": "a tall golden throne with a red velvet seat", "swing": "a wooden swing on two ropes", "hammock": "a striped cotton hammock", "lounger": "a white sun lounger", "deckchair": "a striped canvas deckchair",
    "rock": "a smooth grey rock", "log": "a fallen mossy log", "candle": "a lit white candle", "vase": "a small glass vase of flowers", "suitcase": "a navy blue suitcase", "sword": "a long steel sword",
}
_DRINKS = r"coffee|tea|water|beer|wine|champagne|juice|cocktail|milkshake|hot chocolate"
_CUPS = r"cup|mug|glass|bottle|pint|flute|can"
_FOODS = r"croissant|cake|pizza|burger|sandwich|ice cream|apple|pasta"
_HANDY = r"book|newspaper|magazine|phone|laptop|umbrella|flowers|bouquet|microphone|menu|suitcase|sword|candle"
_SEATS = r"bench|chair|stool|armchair|sofa|couch|bed|blanket|towel|rug|throne|swing|hammock|lounger|deckchair|rock|log"
_TABLES = r"table|desk|counter"
_DISHES = r"plate|bowl|vase|menu|candle|laptop|book"
_ADJ = r"(?:(?!(?:in|on|at|by|and|with|of|the|an?|is|are|from|while|whilst)\b)[\w'-]+\s+){0,4}?"
_DET = r"(?:(?:an?|one|the|her|his|their|some)\s+)"


def _np(nouns, det="?"):
    return r"(?P<np>%s%s(?P<adj>%s)(?P<noun>%s))\b(?!\s+from\s+image\b|['’]s\b)" % (_DET, det, _ADJ, nouns)


_FIND = [  # kind, the words that put it there
    ("drink", re.compile(r"\b(?:(?:drink|sipp?|hold|carry|enjoy|hav)(?:s|es|ing)?|with|from)\s+(?:up\s+)?(?:from\s+)?(?P<np>%s?(?P<adj>%s)(?:(?P<cup>%s)\s+of\s+(?P<sort>(?:\w+\s+)?)(?P<noun>%s)|(?P<noun2>%s)(?:\s+(?P<cup2>%s))?|(?P<noun3>%s)))\b(?!\s+(?:shop|house|table|bar|counter|from image))" % (_DET, _ADJ, _CUPS, _DRINKS, _DRINKS, _CUPS, _CUPS), _I)),
    ("food", re.compile(r"\b(?:(?:eat|hold|bit|enjoy|carry|hav)(?:s|es|ing|ting)?|with|and)\s+(?:into\s+)?" + _np(_FOODS), _I)),
    ("hand", re.compile(r"\b(?:(?:read|hold|carry|us|check|work|look)(?:s|es|ing)?|with|under|and)\s+(?:(?:on|at|up)\s+)?" + _np(_HANDY), _I)),
    ("seat", re.compile(r"\b(?:on|in|into)\s+" + _np(_SEATS, ""), _I)),
    ("table", re.compile(r"\b(?:on|at|against|over|behind|across|by|near|to)\s+(?:the (?:edge|top|side) of\s+)?" + _np(_TABLES, ""), _I)),
    ("dish", re.compile(r"\b(?:above|over|beside|next to|near|has|from|off)\s+(?:just\s+|only\s+)?" + _np(_DISHES, ""), _I)),
    ("dish", re.compile(_np(_DISHES, "") + r"(?=\s+(?:(?:is|are)\s+)?(?:rest(?:ed|ing)|plac(?:ed|ing)|sitting|lying|set)?\s*on\s+(?:the|her|his|a)\s+(?:\w+\s+)?(?:%s)\b)" % _TABLES, _I)),
]
_REAL_ADJ = re.compile(r"\b(?:small|big|large|little|tiny|huge|nice|old|new|own|single|empty|clear|clean|favourite|favorite|hot|iced|fresh)\b", _I)


def things(text):
    """[{"kind","noun","look","np"}]: each thing the words name, once, with a look of its own. Your own colour or material is kept."""
    out = []
    for kind, rx in _FIND:
        for m in rx.finditer(text or ""):
            g = m.groupdict()
            noun = (g.get("noun") or g.get("noun2") or g.get("noun3") or "").lower()
            cup, adj = (g.get("cup") or g.get("cup2") or "").lower(), re.sub(r"\brounded\b", "round", (g.get("adj") or "").strip().lower())
            same = next((o for o in out if o["noun"] == noun or (kind == "drink" and o["kind"] == "drink")), None)
            if same and (same["adj"] or not adj or same["kind"] != kind):
                continue
            if same:                                   # "on the table ... a round wooden table": the one you described
                out.remove(same)
            base = _LOOKS.get(noun, "a " + noun)
            own = _REAL_ADJ.sub("", adj).strip()
            if kind == "drink" and not own:
                look_ = re.sub(r"^a (?:white ceramic cup|white porcelain cup)", "a white ceramic " + cup, base) if cup in ("mug", "cup") and noun in ("coffee", "tea") else base
                look_ = look_ if not cup or cup in ("cup", "mug", "glass") else "a %s of %s" % (cup, noun)
                sort = (g.get("sort") or "").strip()
                if sort:
                    look_ = "a %s of %s %s" % (cup, sort, noun)
                if adj and adj not in look_:
                    look_ = re.sub(r"^an?\s", "a %s " % adj, look_)
            elif own:                                  # you said what it looks like
                own_words = adj + " " + (("%s of %s" % (cup, noun)) if cup and cup != noun else noun)
                look_ = ("an " if re.match(r"[aeiou]", own_words) else "a ") + own_words
                if noun in ("table", "desk", "bench", "chair", "stool") and not re.search(r"\b(?:wood\w*|metal|steel|glass|marble|plastic|oak|pine|stone|leather)\b", adj):
                    look_ = look_[:-len(noun)] + "wooden " + noun
            else:
                look_ = re.sub(r"^(an?)\s", lambda x: "a %s " % adj, base) if adj else base
            out.append({"kind": kind, "noun": noun, "cup": cup, "adj": adj, "look": re.sub(r"\s+", " ", look_), "np": g["np"]})
    return out


def name(t):
    """What the entry about the person calls it: "the cup", "the croissant"."""
    if t["kind"] == "drink":
        return "the " + (t["cup"] or ("cup" if t["noun"] in ("coffee", "tea", "hot chocolate") else t["noun"] if t["noun"] in _CUPS.split("|") else "glass"))
    return "the " + t["noun"]
