"""Knowledge tables for the Smart Edit node. Plain data, no model.

Every table here exists to give Ideogram 4.6 what its edit captions were trained to contain
(see image_to_image_v1.txt in ideogram-oss/ideogram4.6): concrete colour + material + size for
new things, both ends of a style change, viewer-relative positions, and the image number on every
person carried over. Add entries freely: keys are matched as whole words, longest key first.
"""

# ---------------------------------------------------------------- people / characters
# word -> (canonical noun, pronoun group, is_adult_person)
PEOPLE = {
    "woman": ("woman", "f", True), "women": ("women", "p", True), "lady": ("woman", "f", True),
    "girl": ("woman", "f", True),  # in your prompts "girl" means an adult woman; age guard below
    "girlfriend": ("woman", "f", True), "wife": ("woman", "f", True), "mum": ("woman", "f", True),
    "mom": ("woman", "f", True), "mother": ("woman", "f", True), "bride": ("bride", "f", True),
    "man": ("man", "m", True), "men": ("men", "p", True), "guy": ("man", "m", True),
    "boyfriend": ("man", "m", True), "husband": ("man", "m", True), "dad": ("man", "m", True),
    "father": ("man", "m", True), "groom": ("groom", "m", True), "gentleman": ("man", "m", True),
    "person": ("person", "n", True), "people": ("people", "p", True), "couple": ("couple", "p", True),
    "model": ("model", "n", True),
}
# characters that are never the main subject and are removed/added as characters, not objects
OTHER_CHARACTERS = {
    "baby": "baby", "babies": "babies", "infant": "baby", "newborn": "baby", "toddler": "toddler",
    "child": "child", "children": "children", "kid": "child", "kids": "children", "boy": "boy",
    "dog": "dog", "puppy": "puppy", "cat": "cat", "kitten": "kitten", "horse": "horse",
    "bird": "bird", "parrot": "parrot", "rabbit": "rabbit",
}
PRONOUNS = {"she": "f", "her": "f", "hers": "f", "herself": "f",
            "he": "m", "him": "m", "his": "m", "himself": "m",
            "they": "p", "them": "p", "their": "p"}
POSSESSIVE = {"f": "her", "m": "his", "p": "their", "n": "their"}
SUBJECT_PRONOUN = {"f": "she", "m": "he", "p": "they", "n": "they"}

# ---------------------------------------------------------------- held objects
# key -> (concrete default look, grip, hands)  hands: 1 = one hand, 2 = both hands
# Defaults follow the system prompt rule: "choose something ordinary rather than striking".
HELD = {
    "coffee mug": ("a white ceramic coffee mug filled with dark coffee",
                   "fingers curled through the handle, the mug upright at chest height", 1),
    "mug": ("a white ceramic mug filled with dark coffee",
            "fingers curled through the handle, the mug upright at chest height", 1),
    "cup of coffee": ("a white ceramic cup of dark coffee with a small handle",
                      "fingers curled through the handle, the cup upright at chest height", 1),
    "coffee cup": ("a white paper takeaway coffee cup with a black plastic lid",
                   "fingers wrapped around the cup, held upright at chest height", 1),
    "coffee": ("a white ceramic mug filled with dark coffee",
               "fingers curled through the handle, the mug upright at chest height", 1),
    "cup of tea": ("a white porcelain teacup of amber tea", "fingers pinching the small handle, the cup upright at chest height", 1),
    "tea": ("a white porcelain teacup of amber tea", "fingers pinching the small handle, the cup upright at chest height", 1),
    "cup": ("a white ceramic cup", "fingers curled through the handle, the cup upright at chest height", 1),
    "wine glass": ("a clear stemmed wine glass half filled with red wine", "fingers pinching the thin stem, the glass upright at chest height", 1),
    "glass of wine": ("a clear stemmed wine glass half filled with red wine", "fingers pinching the thin stem, the glass upright at chest height", 1),
    "wine": ("a clear stemmed wine glass half filled with red wine", "fingers pinching the thin stem, the glass upright at chest height", 1),
    "champagne": ("a tall clear champagne flute of pale golden sparkling wine", "fingers pinching the stem, the flute upright at chest height", 1),
    "spritzer": ("a tall clear glass of orange spritzer with ice cubes and an orange slice on the rim",
                 "fingers wrapped around the glass, upright at chest height", 1),
    "cocktail": ("a clear coupe glass of a pale pink cocktail with a lime wedge", "fingers pinching the stem, the glass upright at chest height", 1),
    "orange juice": ("a tall clear glass of orange juice with ice cubes", "fingers wrapped around the glass, upright at chest height", 1),
    "juice": ("a tall clear glass of orange juice with ice cubes", "fingers wrapped around the glass, upright at chest height", 1),
    "glass of water": ("a tall clear glass of water", "fingers wrapped around the glass, upright at chest height", 1),
    "glass": ("a tall clear drinking glass", "fingers wrapped around the glass, upright at chest height", 1),
    "beer": ("a clear pint glass of golden beer with a white head", "fingers wrapped around the pint glass at chest height", 1),
    "bottle": ("a clear glass bottle of water", "fingers wrapped around the neck of the bottle", 1),
    "can": ("a red aluminium drink can", "fingers wrapped around the can", 1),
    "phone": ("a black smartphone in a matte case", "held in her palm, screen facing her, thumb on the screen", 1),
    "smartphone": ("a black smartphone in a matte case", "held in her palm, screen facing her, thumb on the screen", 1),
    "book": ("a hardback book with a dark green cloth cover", "held open in both hands at chest height", 2),
    "magazine": ("a glossy magazine", "held open in both hands at chest height", 2),
    "newspaper": ("a folded broadsheet newspaper", "held open in both hands at chest height", 2),
    "bouquet": ("a bouquet of pink and white roses wrapped in brown paper", "held in front of her at waist height", 2),
    "flowers": ("a bouquet of pink and white roses wrapped in brown paper", "held in front of her at waist height", 2),
    "flower": ("a single red rose", "held by the stem between her fingers", 1),
    "umbrella": ("a black folding umbrella", "fingers wrapped around the handle, the canopy above her head", 1),
    "handbag": ("a tan leather handbag", "handle hooked over her forearm", 1),
    "bag": ("a tan leather handbag", "handle hooked over her forearm", 1),
    "shopping bag": ("a white paper shopping bag with rope handles", "rope handles held in her hand at her side", 1),
    "sign": ("a white cardboard sign", "held up in both hands in front of her chest, facing the camera", 2),
    "placard": ("a white cardboard placard", "held up in both hands in front of her chest, facing the camera", 2),
    "cigarette": ("a lit white cigarette", "held between her index and middle fingers near her lips", 1),
    "vape": ("a slim black vape pen", "held between her fingers near her lips", 1),
    "croissant": ("a golden-brown flaky croissant", "held lightly between her fingers and thumb", 1),
    "sandwich": ("a sandwich on white bread", "held in one hand", 1),
    "pizza": ("a slice of pepperoni pizza", "held by the crust in one hand", 1),
    "ice cream": ("a waffle cone with two scoops of vanilla ice cream", "fingers wrapped around the cone", 1),
    "apple": ("a shiny red apple", "held in her palm", 1),
    "banana": ("a ripe yellow banana", "held in one hand", 1),
    "camera": ("a black mirrorless camera", "held in both hands at eye level", 2),
    "laptop": ("a silver laptop", "held open on her forearm", 2),
    "tablet": ("a black tablet", "held in both hands at chest height", 2),
    "microphone": ("a black handheld microphone", "fingers wrapped around the handle near her mouth", 1),
    "guitar": ("a natural wood acoustic guitar", "held across her body, one hand on the neck and one over the sound hole", 2),
    "sword": ("a steel longsword", "fingers wrapped around the hilt", 1),
    "hammer": ("a heavy steel hammer", "fingers wrapped around the handle", 1),
    "gun": ("a black toy blaster", "held in one hand pointing at the floor", 1),
    "keys": ("a ring of silver keys", "dangling from her fingers", 1),
    "pen": ("a black ballpoint pen", "held between her fingers", 1),
    "towel": ("a folded white cotton towel", "held in one hand", 1),
    "teddy": ("a soft brown teddy bear", "held against her chest", 2),
    "teddy bear": ("a soft brown teddy bear", "held against her chest", 2),
    "puppy": ("a small golden puppy", "cradled against her chest in both arms", 2),
    "kitten": ("a small grey tabby kitten", "cradled against her chest in both arms", 2),
    "cat": ("a grey tabby cat", "cradled in both arms against her chest", 2),
    "dog": ("a small golden-brown dog", "cradled in both arms against her chest", 2),
}
GENERIC_GRIP = ("held naturally in her hand, correctly sized for the hand", 1)

# ---------------------------------------------------------------- clothing (for routing + reveal logic)
CLOTHING = (
    "top t-shirt tshirt shirt blouse jumper sweater hoodie jacket coat blazer cardigan vest tank top crop top "
    "dress gown skirt jeans trousers pants shorts leggings joggers tracksuit suit uniform outfit clothes clothing "
    "shoes sneakers trainers boots heels sandals socks hat cap beanie helmet mask glasses sunglasses scarf gloves "
    "belt tie bowtie apron robe pyjamas pajamas overalls costume swimsuit wetsuit bodysuit catsuit jumpsuit onesie zentai leotard romper sleeves sleeve collar hood"
).split()
MULTIWORD_CLOTHING = ["tank top", "crop top", "long sleeve top", "high vis jacket", "hi vis jacket",
                      "baseball cap", "denim jacket", "leather jacket", "summer dress", "track suit"]
HEADWEAR = {"hat", "cap", "beanie", "helmet", "crown", "tiara", "headband", "baseball cap", "mask", "glasses", "sunglasses"}

# ---------------------------------------------------------------- body parts (limb guard + move logic)
LIMBS = r"\b(arm|arms|hand|hands|finger|fingers|leg|legs|foot|feet|elbow|elbows|wrist|wrists|knee|knees|thumb|palm)\b"

# ---------------------------------------------------------------- places (background_variation)
PLACE_PREP = {"beach": "on", "street": "on", "rooftop": "on", "mountain": "on", "mountains": "in", "field": "in",
              "park": "in", "pool": "by", "lake": "by", "river": "by", "cafe": "in", "café": "in", "gym": "in",
              "desert": "in", "snow": "in", "space": "in", "underwater": "", "paris": "in", "london": "in",
              "new york": "in", "tokyo": "in", "countryside": "in", "car": "in", "train": "on", "plane": "on"}
PLACES = {
    "beach": "a wide beach of pale sand with low blue-green surf across the top third and a clear blue sky",
    "forest": "a dense green forest of tall pine trees with dappled sunlight on a mossy floor",
    "woods": "a dense green forest of tall pine trees with dappled sunlight on a mossy floor",
    "park": "a sunny city park with green lawns, mature oak trees and a paved footpath",
    "city": "a busy city street with glass office buildings, parked cars and wide pavements",
    "street": "a city street with brick buildings, shop fronts and parked cars",
    "cafe": "a cosy cafe interior with wooden tables, warm pendant lights and a coffee counter",
    "café": "a cosy cafe interior with wooden tables, warm pendant lights and a coffee counter",
    "restaurant": "a softly lit restaurant with white tablecloths and dark wood panelling",
    "bar": "a dimly lit cocktail bar with a polished wooden counter and backlit bottles",
    "kitchen": "a bright modern kitchen with white cabinets, a marble countertop and a window",
    "bedroom": "a calm bedroom with a made double bed, white linen and a wooden bedside table",
    "living room": "a living room with a grey fabric sofa, a wooden coffee table and a large window",
    "office": "a modern office with a white desk, a black office chair and large windows",
    "gym": "a gym with black rubber flooring, dumbbell racks and wall mirrors",
    "pool": "a sunny outdoor swimming pool with turquoise water and white loungers",
    "mountains": "a mountain landscape with snow-capped peaks, pine slopes and a clear blue sky",
    "mountain": "a mountain landscape with snow-capped peaks, pine slopes and a clear blue sky",
    "desert": "a desert of rolling orange sand dunes under a clear pale blue sky",
    "snow": "a snowy landscape of white fields and frosted pine trees under a pale grey sky",
    "field": "an open green meadow of long grass and wildflowers under a blue sky",
    "garden": "a green garden with a lawn, flower beds and a wooden fence",
    "studio": "a plain light grey photo studio backdrop with soft even light",
    "night club": "a dark night club with coloured stage lights and haze",
    "nightclub": "a dark night club with coloured stage lights and haze",
    "rooftop": "a city rooftop terrace with a glass balustrade and a skyline behind",
    "paris": "a Parisian street with cream stone buildings, wrought-iron balconies and a cafe terrace",
    "london": "a London street with red brick terraced houses and black iron railings",
    "new york": "a New York street with tall brownstone buildings and yellow taxis",
    "tokyo": "a Tokyo street with neon shop signs and narrow alleys",
    "lake": "a calm blue lake with a wooden jetty and green hills behind",
    "river": "a riverside path with green trees and calm water",
    "countryside": "rolling green countryside with hedgerows and a farmhouse in the distance",
    "space": "outer space with a field of stars and a blue planet",
    "underwater": "an underwater scene with blue water, shafts of light and coral",
    "church": "a stone church interior with wooden pews and stained-glass windows",
    "library": "a library with tall wooden bookshelves and warm reading lamps",
    "car": "the inside of a car, seen from the passenger side",
    "train": "the inside of a train carriage with blue fabric seats and windows",
    "plane": "the inside of a plane cabin with grey seats and small windows",
    "hotel room": "a hotel room with a made white bed and a large window",
}

# ---------------------------------------------------------------- weather / time / season (scene change + light)
SCENE_MOODS = {  # key -> (content change, style change, short summary)
    "rain": ("Add falling rain to the scene of image 1, with wet glistening ground and small puddles", "from the existing light of image 1 to soft grey overcast rain light", "in the rain"),
    "raining": ("Add falling rain to the scene of image 1, with wet glistening ground and small puddles", "from the existing light of image 1 to soft grey overcast rain light", "in the rain"),
    "rainy": ("Add falling rain to the scene of image 1, with wet glistening ground and small puddles", "from the existing light of image 1 to soft grey overcast rain light", "in the rain"),
    "snow": ("Add falling snowflakes to the scene of image 1 and a thin layer of white snow on the ground and surfaces", "from the existing light of image 1 to cold, soft white winter light", "in falling snow"),
    "snowing": ("Add falling snowflakes to the scene of image 1 and a thin layer of white snow on the ground and surfaces", "from the existing light of image 1 to cold, soft white winter light", "in falling snow"),
    "winter": ("Change the season of image 1 to winter, with a thin layer of white snow on the ground and bare trees", "from the existing light of image 1 to cold, soft white winter light", "in winter"),
    "autumn": ("Change the season of image 1 to autumn, with orange and red leaves on the trees and the ground", "from the existing light of image 1 to warm low autumn sunlight", "in autumn"),
    "fall": ("Change the season of image 1 to autumn, with orange and red leaves on the trees and the ground", "from the existing light of image 1 to warm low autumn sunlight", "in autumn"),
    "summer": ("Change the season of image 1 to summer, with full green foliage", "from the existing light of image 1 to bright warm summer sunlight", "in summer"),
    "spring": ("Change the season of image 1 to spring, with fresh green leaves and blossom on the trees", "from the existing light of image 1 to fresh soft spring daylight", "in spring"),
    "night": ("Change the time of image 1 to night, with a dark sky and lit street lamps and windows", "from the existing light of image 1 to dark night lighting from warm artificial lamps", "at night"),
    "night time": ("Change the time of image 1 to night, with a dark sky and lit street lamps and windows", "from the existing light of image 1 to dark night lighting from warm artificial lamps", "at night"),
    "nighttime": ("Change the time of image 1 to night, with a dark sky and lit street lamps and windows", "from the existing light of image 1 to dark night lighting from warm artificial lamps", "at night"),
    "sunset": ("Change the time of image 1 to sunset, with a low orange sun near the horizon", "from the existing light of image 1 to warm orange sunset light with long shadows", "at sunset"),
    "sunrise": ("Change the time of image 1 to sunrise, with a low pale-gold sun near the horizon", "from the existing light of image 1 to soft pale-gold sunrise light", "at sunrise"),
    "fog": ("Add a soft fog to image 1 that fades the distant background", "from the existing light of image 1 to soft diffused foggy light", "in fog"),
    "foggy": ("Add a soft fog to image 1 that fades the distant background", "from the existing light of image 1 to soft diffused foggy light", "in fog"),
    "storm": ("Add a storm to image 1, with dark heavy clouds and wind-blown rain", "from the existing light of image 1 to dark dramatic storm light", "in a storm"),
    "stormy": ("Add a storm to image 1, with dark heavy clouds and wind-blown rain", "from the existing light of image 1 to dark dramatic storm light", "in a storm"),
}

# ---------------------------------------------------------------- lighting / grading / art style (style lists)
LIGHTING = {
    "golden hour": "warm low golden-hour sunlight with long soft shadows",
    "sunset light": "warm orange sunset light with long shadows",
    "studio light": "soft even studio lighting from a large softbox",
    "studio lighting": "soft even studio lighting from a large softbox",
    "soft light": "soft diffused light with gentle shadows",
    "hard light": "hard direct light with crisp dark shadows",
    "neon": "pink and blue neon light",
    "candlelight": "warm flickering candlelight",
    "moonlight": "cool blue moonlight",
    "rim light": "a bright rim light outlining her from behind",
    "backlight": "strong backlight from behind the subject",
    "backlit": "strong backlight from behind the subject",
    "cinematic": "cinematic lighting with deep contrast and a teal and orange grade",
    "moody": "moody low-key lighting with deep shadows",
    "bright": "bright, clean, evenly exposed daylight",
    "warm": "a warmer colour temperature",
    "warmer": "a warmer colour temperature",
    "cool": "a cooler colour temperature",
    "cooler": "a cooler colour temperature",
    "darker": "a darker, lower exposure",
    "brighter": "a brighter, higher exposure",
    "overcast": "soft grey overcast daylight",
    "sunny": "bright direct sunshine",
    "flash": "direct on-camera flash with a dark background falloff",
}
ART_STYLES = {
    "oil painting": "a classical oil painting with visible brushstrokes on canvas",
    "watercolor": "a soft watercolour painting on textured paper", "watercolour": "a soft watercolour painting on textured paper",
    "painting": "a painted artwork with visible brushstrokes",
    "anime": "a clean Japanese anime illustration with cel shading",
    "manga": "a black and white manga illustration with screen tones",
    "cartoon": "a bold cartoon illustration with thick outlines and flat colours",
    "pixar": "a Pixar-style 3D animated render", "3d render": "a polished 3D render",
    "sketch": "a graphite pencil sketch on white paper", "pencil drawing": "a graphite pencil sketch on white paper",
    "comic": "a comic book illustration with ink outlines and halftone shading",
    "black and white": "a black and white photograph", "b&w": "a black and white photograph",
    "monochrome": "a black and white photograph", "sepia": "a warm sepia-toned vintage photograph",
    "vintage": "a faded vintage film photograph", "film": "an analogue 35mm film photograph with fine grain",
    "polaroid": "a polaroid instant photo with soft faded colours",
    "pixel art": "16-bit pixel art", "claymation": "a claymation scene of sculpted plasticine",
    "lego": "a scene built from LEGO bricks", "statue": "a polished bronze statue",
    "ghibli": "a hand-painted Studio Ghibli animation still",
    "realistic": "a realistic photograph", "photorealistic": "a realistic photograph", "photo": "a realistic photograph",
}

# ---------------------------------------------------------------- poses (character_modify)
POSES = {
    "sitting on the floor with her legs crossed": "sits on the floor with her legs crossed in front of her, back upright and relaxed, hands resting on her knees",
    "cross legged": "sits on the floor cross-legged, back upright and relaxed, hands resting on her knees",
    "sitting": "sits down, her weight resting on the seat, back relaxed against the backrest, feet flat on the floor",
    "sits": "sits down, her weight resting on the seat, back relaxed against the backrest, feet flat on the floor",
    "sat": "sits down, her weight resting on the seat, back relaxed against the backrest, feet flat on the floor",
    "standing": "stands upright with her weight on one leg and her shoulders relaxed",
    "lying": "lies back with her torso flat, arms relaxed at her sides, only her head lifted slightly",
    "lies": "lies back with her torso flat, arms relaxed at her sides, only her head lifted slightly",
    "kneeling": "kneels with both knees on the ground, back upright",
    "squat": "squats low with her heels on the ground and her knees apart, arms resting on her knees",
    "squatting": "squats low with her heels on the ground and her knees apart, arms resting on her knees",
    "leaning": "leans back with her shoulder against the wall, one ankle crossed over the other",
    "hands on her hips": "places both hands on her hips with her elbows out to the sides",
    "hands on his hips": "places both hands on his hips with his elbows out to the sides",
    "hands on hips": "places both hands on the hips with the elbows out to the sides",
    "arms crossed": "folds her arms across her chest",
    "crossed arms": "folds her arms across her chest",
    "waving": "raises one hand beside her head and waves, palm facing the camera",
    "waves": "raises one hand beside her head and waves, palm facing the camera",
    "hands in pockets": "puts both hands in her front pockets",
    "hand on her hip": "rests one hand on her hip",
    "peace sign": "raises one hand beside her face making a peace sign",
    "thumbs up": "raises one hand giving a thumbs up",
    "selfie": "holds a phone up at arm's length in one hand, taking a selfie",
    "walking": "walks forward mid-stride, one foot in front of the other, arms swinging naturally",
    "running": "runs forward mid-stride, arms pumping",
    "jumping": "jumps in the air with both feet off the ground",
    "dancing": "dances with her arms raised and her hips turned",
}
GAZE = {
    "look at the camera": "looks directly at the camera with her eyes meeting the lens",
    "looking at the camera": "looks directly at the camera with her eyes meeting the lens",
    "look at camera": "looks directly at the camera with her eyes meeting the lens",
    "looking at camera": "looks directly at the camera with her eyes meeting the lens",
    "staring at the camera": "looks directly at the camera with her eyes meeting the lens",
    "look away": "looks away from the camera toward the side",
    "looking away": "looks away from the camera toward the side",
    "looking up": "tilts her head up and looks upward",
    "looking down": "tilts her head down and looks downward",
    "eyes closed": "closes her eyes",
}
EXPRESSIONS = {
    "smile": "smiles warmly with her lips parted", "smiling": "smiles warmly with her lips parted",
    "laugh": "laughs openly", "laughing": "laughs openly", "serious": "has a calm, serious expression",
    "sad": "has a sad expression", "angry": "has an angry frown", "surprised": "looks surprised with raised eyebrows",
    "wink": "winks with one eye", "winking": "winks with one eye", "pout": "pouts her lips",
    "tongue out": "sticks her tongue out playfully",
}

# ---------------------------------------------------------------- colours
COLOURS = (
    "black white grey gray silver red maroon burgundy crimson pink hot-pink magenta purple violet lilac lavender "
    "blue navy cobalt teal turquoise cyan aqua green olive emerald lime mint khaki yellow mustard gold golden "
    "orange peach coral brown tan beige cream ivory camel chocolate nude bronze copper rose"
).split()
MATERIALS = (
    "leather denim silk satin cotton wool linen lace velvet suede fur knit knitted ribbed tweed corduroy nylon "
    "latex vinyl mesh sequin sequined chiffon polyester jersey fleece canvas metal steel wooden wood glass "
    "ceramic plastic paper rubber marble gold silver chrome"
).split()

# ---------------------------------------------------------------- noise to strip from your prompts
NOISE = [
    r"\bedit\s+image\s*1\b[.:,]?", r"\bin\s+image\s*1\b", r"\bfrom\s+image\s*1\b(?!\s+with)", r"\bof\s+image\s*1\b",
    r"\bplease\b", r"\bcan you\b", r"\bi want\b", r"\bi'd like\b", r"\bi would like\b",
    r"\bthe\s+image\b(?=\s*[.,]|$)", r"\bthis\s+image\b(?=\s*[.,]|$)",
]
SYNONYMS = [  # (pattern, replacement), applied in order
    (r"\bcamera\s+viewer\b", "camera"), (r"\bcamera\s+view\b", "camera"), (r"\bthe\s+viewer\b", "the camera"),
    (r"\bwhilst\b", "while"), (r"\bsat\b(?=\s+(?:on|in|at|down|relaxed))", "sitting"),
    (r"\bholder\b", "holding"), (r"\bsay's\b", "says"), (r"\bit's\b", "it is"), (r"\boufit\b", "outfit"),
    (r"\bspider\s*-?\s*man\b", "Spider-Man"), (r"\biron\s*man\b", "Iron Man"), (r"\bwonder\s*woman\b", "Wonder Woman"),
    (r"\bhi\s*-?\s*vis\b", "high-visibility"), (r"\bhigh\s+vis\b", "high-visibility"),
    (r"\bt\s*shirt\b", "t-shirt"), (r"\bcolor\b", "colour"), (r"\brecolor\b", "recolour"),
    (r"\bimage\s+(\d)\b", r"image \1"), (r"\bimage(\d)\b", r"image \1"), (r"\bpic\b", "image"), (r"\bphoto\b(?=\s*\d)", "image"),
    (r"\bbabies\b(?=\s+(?:stomach|torso|head|body|arm|leg))", "baby's"),
]

# ---------------------------------------------------------------- guard: no age-lowering edits
AGE_DOWN = r"\b(look(?:s|ing)?\s+(?:young|younger|like a (?:child|kid|teen\w*))|younger|teen\w*|child-?like|underage|schoolgirl|loli|minor)\b"

# one garment from the neck to the ankles: replaces the outfit, and uses the figure hold (shape.py)
FULL_COVER = r"\bfull[ -]body\b|\b(?:body ?suit|cat ?suit|jump ?suit|onesie|wet ?suit|zentai)s?\b"
