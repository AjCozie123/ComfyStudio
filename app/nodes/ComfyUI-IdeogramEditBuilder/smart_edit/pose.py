"""Whole-body poses: every clause about one pose is collected, then written as a single physical description.

Saying only "bent over" lets Ideogram keep the head where it was and bend the body under it, or turn the person sideways.
So the text says what moves and what stays: feet and hips, torso, where the head ends up, each hand, which way the body
faces, and which parts were already outside the photo (from the pose model).
{s} she  {p} her  {o} her
"""
import re

_B = r"(?:is |are |be )?"
BASES = [  # first match wins
    ("toes", r"\btouch(?:es|ing)? (?:her|his|their) toes\b"),
    ("fours", r"\bon (?:all fours|(?:her|his|their) hands and knees)\b|\bcrawl(?:s|ing)?\b"),
    ("kneel_one", r"\b(?:kneel(?:s|ing)?|down|is|are|get(?:s|ting)?)\s+(?:down\s+)?on (?:one|(?:her|his|their) (?:left|right)) knee\b|\b(?:takes?|taking) a knee\b"),
    ("kneel", r"\bkneel(?:s|ing)?\b|\bon (?:her|his|their) knees\b(?<!hands on her knees)(?<!hands on his knees)(?<!hands on their knees)"
              r"(?<!hand on her knees)(?<!arms on her knees)(?<!resting on her knees)"),
    ("crouch", r"\b(?:crouch|squat)(?:es|s|ing|ting|ed)?\b"),
    ("bend", r"\b(?:bent|bend(?:s|ing)?|lean(?:s|ing)?|hunch(?:ed|es|ing)?|fold(?:ed|s|ing)?)\s+(?:right\s+|all the way\s+|slightly\s+|a (?:bit|little)\s+)?(?:over|forwards?|down)\b|\bbent at the (?:waist|hips?)\b"),
    ("sit_cross", r"\bcross[- ]?legged\b|\bsit(?:s|ting)?\b.*\b(?:legs|ankles) crossed\b"),
    ("sit_floor", r"\bsit(?:s|ting)?(?: down)? on the (?:floor|ground|grass|sand|carpet|rug)\b"),
    ("lie_side", r"\b(?:lying|lies|lay|laying)(?: down)? on (?:her|his|their) (?:left |right )?side\b"),
    ("lie_front", r"\b(?:lying|lies|lay|laying)(?: down)? on (?:her|his|their) (?:stomach|front|belly|tummy)\b"),
    ("lie_back", r"\b(?:lying|lies|laying)\b(?: down)?(?: on (?:her|his|their) back)?"),
    ("sit", r"\b(?:sit(?:s|ting)?|sat|seated)\b"),
    ("lean", r"\blean(?:s|ing)?(?: back)? (?:against|on|back on)\b"),
    ("tiptoe", r"\b(?:on (?:her|his|their) )?(?:tip ?toes?|tip-toes?)\b"),
    ("one_leg", r"\bstand(?:s|ing)? on one (?:leg|foot)\b"),
    ("lunge", r"\blung(?:e|es|ing)\b"),
]
HANDS = [
    ("laces", r"\b(?:tying|ties|doing up) (?:up )?(?:(?:her|his|their|the) )?(?:shoe)?laces\b"),
    ("knees", r"\b(?:hands?|arms?|palms?)\s+(?:(?:is|are|resting|placed|both)\s+)*(?:on|against|at)\s+(?:(?:both|top of|her|his|their|the)\s+)*knees?\b"),
    ("thighs", r"\b(?:hands?|palms?)\s+(?:(?:is|are|resting|placed)\s+)*on\s+(?:(?:her|his|their|the)\s+)*(?:thighs?|lap)\b"),
    ("hips", r"\bhands\s+(?:(?:is|are|resting|placed)\s+)*on\s+(?:(?:her|his|their|the)\s+)*(?:hips|waist)\b"),
    ("crossed", r"\b(?:arms|arm)\s+(?:are\s+)?(?:crossed|folded)\b|\b(?:crossed|folded) arms\b|\b(?:cross|fold)(?:es|s|ing)? (?:her|his|their) arms\b"),
    ("raised", r"\b(?:arms|hands)\s+(?:are\s+)?(?:raised|up|in the air|(?:up )?(?:above|over) (?:her|his|their) head)\b|\brais(?:es|ing|ed) (?:both )?(?:her |his |their )?(?:arms|hands)\b"),
    ("head", r"\bhands\s+(?:are\s+)?behind (?:her|his|their) (?:head|neck)\b"),
    ("back", r"\b(?:hands|arms)\s+(?:are\s+)?behind (?:her|his|their) back\b"),
    ("sides", r"\b(?:arms|hands)\s+(?:are\s+)?(?:down |relaxed |straight )*(?:at|by) (?:her|his|their) sides?\b"),
    ("floor", r"\bhands\s+(?:are\s+)?(?:flat )?on the (?:floor|ground)\b"),
    ("pockets", r"\bhands\s+(?:are\s+)?in (?:(?:her|his|their|the)\s+)*pockets\b"),
]
FACING = [
    ("shoulder", r"\b(?:look(?:s|ing)?|glanc(?:es|ing)) (?:slightly )?(?:back )?(?:at the camera )?over (?:her|his|their) shoulder\b|\blook(?:s|ing)? back at the camera\b"),
    ("away", r"\b(?:facing|faces|turned) away\b|\bback (?:is )?(?:to|towards?|facing) the camera\b|\bfrom behind\b"),
    ("side", r"\b(?:side profile|in profile|from the side|facing (?:the |to the )?(?:side|left|right)|side ?ways)\b"),
    ("camera", r"\b(?:facing|faces|towards?|front[- ]facing)\s*(?:the )?(?:camera|front|forwards?)?\b.*\bcamera\b|\bfac(?:ing|es) (?:the )?(?:camera|front|forwards?|me|us)\b|\btowards? the camera\b"),
]
OTHER_WORK = re.compile(r"\b(?:wear(?:s|ing)?|dressed|hold(?:s|ing)?|carr(?:y|ies|ying)|remove|delete|replace|swap|add|image \d|background|drink(?:s|ing)?|"
                        r"eat(?:s|ing)?|read(?:s|ing)?|smok(?:es|ing))\b", re.I)
PLACE = re.compile(r"\b(?:on|in|against|beside|next to|by|at|over)\s+(?:a|an|the)\s+(?!camera|front|side|left|right|air|waist|hips?|floor|ground)[a-z -]+?(?=\s+(?:with|and|while|facing|looking)\b|[,.]|$)", re.I)


def _first(table, text):
    for key, rx in table:
        if re.search(rx, text, re.I):
            return key
    return None


def parse(clause):
    """The pose parts named in one clause, or None when the clause is about something else."""
    if OTHER_WORK.search(clause):
        return None
    found = {"hands": _first(HANDS, clause), "facing": _first(FACING, clause)}
    text = clause
    for _, rx in HANDS:
        text = re.sub(rx, " ", text, flags=re.I)  # "hands on her knees" is not kneeling
    found["base"] = _first(BASES, text)
    if found["base"]:
        pl = PLACE.search(text)
        found["place"] = pl.group(0).strip() if pl else None
        found["slight"] = bool(re.search(r"\b(?:slightly|a bit|a little)\b", text, re.I))
        if found["base"] == "sit_cross" and found["place"]:
            found["base"] = "sit_legs"  # on a chair or bench, not cross-legged on the floor
    if found["hands"] == "laces" and not found["base"]:
        found["base"] = "crouch"
    if found["facing"] == "side":
        d = re.search(r"\bfacing (?:the |to the )?(left|right)\b", clause, re.I)
        found["dir"] = d.group(1).lower() if d else None
    found = {k: v for k, v in found.items() if v}
    return found or None


_SUBJ = re.compile(r"^((?:she|he|they|the \w+)\s+(?:is|are))\s+(?:now\s+)?(.+)$", re.I)


def split(clause):
    """'she is wearing a red dress and kneeling' -> the outfit and the pose as two clauses. Others come back whole."""
    m = _SUBJ.match(clause)
    if not m or not OTHER_WORK.search(clause):
        return [clause]
    worn = re.match(r"^(an?\s+.*?\b(?:woman|man|girl|guy|lady|person))\s+(wearing\s+.+)$", m.group(2), re.I)
    if worn:  # "a tall woman wearing blue jeans"
        return [f"{m.group(1)} {worn.group(1)}"] + split(f"{m.group(1)} {worn.group(2)}")
    worn = re.match(r"^((?:stood|standing|sitting|kneeling|walking|lying|leaning)\b.*?)\s+(wearing\s+.+)$", m.group(2), re.I)
    if worn:  # "standing on a beach wearing a red dress"
        return [f"{m.group(1)} {worn.group(1)}"] + split(f"{m.group(1)} {worn.group(2)}")
    bits = [b.strip(" ,") for b in re.split(r"\s*,\s*(?:and\s+|while\s+)?|\s+(?:and|while)\s+", m.group(2)) if b.strip(" ,")]
    poses = [b for b in bits if starts_pose(parse(b))]
    rest = m.group(2)
    if not poses or len(poses) == len(bits):
        return [clause]
    for b in poses:
        rest = re.sub(r"(?:\s*,\s*|\s+)?(?:\b(?:and|while)\s+)?" + re.escape(b), " ", rest, count=1)
    rest = re.sub(r"^\s*(?:,|and\b|while\b)+\s*", "", rest).strip(" ,")
    return [f"{m.group(1)} {b}" for b in poses] + [f"{m.group(1)} {rest}"]


def starts_pose(found):
    """Bases and two-handed placements the old one-line pose table can't describe."""
    return bool(found) and ("base" in found or found.get("hands") in ("laces", "pockets", "knees", "thighs", "raised", "head", "back", "sides", "floor")
                           or found.get("facing") in ("shoulder", "away", "side"))


SHORT = {"toes": "bending down to touch {p} toes", "fours": "on {p} hands and knees", "kneel_one": "kneeling on one knee", "kneel": "kneeling",
         "crouch": "crouching down", "bend": "bending forward", "sit_cross": "sitting cross-legged on the floor", "sit_floor": "sitting on the floor",
         "lie_side": "lying on {p} side", "lie_front": "lying on {p} front", "lie_back": "lying on {p} back", "sit": "sitting", "sit_legs": "sitting with {p} legs crossed", "lean": "leaning", "tiptoe": "standing on tiptoe",
         "one_leg": "standing on one leg", "lunge": "in a lunge"}
SHORT_HANDS = {"laces": "tying {p} shoelaces", "knees": "hands on {p} knees", "thighs": "hands on {p} thighs", "hips": "hands on {p} hips", "crossed": "arms folded",
               "raised": "both arms raised", "head": "hands behind {p} head", "back": "hands behind {p} back", "sides": "arms at {p} sides",
               "floor": "hands on the floor", "pockets": "hands in {p} pockets"}

BODY = {  # facing the camera / no direction given
    "toes": "{s} bends all the way down from the hips with {p} legs almost straight; {p} back slopes down, {p} head hangs low near {p} knees",
    "fours": "{s} is on {p} hands and knees on the floor, knees under the hips, hands flat under the shoulders, back level",
    "kneel_one": "{s} kneels on one knee: one knee rests on the floor, the other knee is bent in front at a right angle with that foot flat on the floor, {p} back upright",
    "kneel": "{s} kneels with both knees on the floor, {p} shins folded back underneath, {p} back upright",
    "crouch": "{s} crouches low: knees fully bent, hips down close to the heels, weight on the feet, {p} back leaning slightly forward",
    "sit_cross": "{s} sits on the floor with {p} legs crossed in front, knees out to the sides, {p} back upright",
    "sit_floor": "{s} sits on the floor with {p} hips on the ground, {p} legs relaxed in front, {p} back upright",
    "lie_side": "{s} lies on {p} side along the surface, one shoulder and hip underneath, {p} legs resting together, slightly bent, {p} head propped comfortably",
    "lie_front": "{s} lies face down on {p} front along the surface, chest slightly raised on {p} forearms, {p} legs stretched out behind",
    "lie_back": "{s} lies on {p} back along the surface, {p} whole back and head resting on it, legs stretched out",
    "sit_legs": "{s} sits on the seat with one leg crossed over the other, {p} hips resting on it, {p} back upright and relaxed",
    "sit": "{s} sits on the seat: {p} hips rest on it, knees bent in front at about a right angle, feet down, {p} back upright and relaxed",
    "lean": "{s} leans {p} weight against the wall, shoulder and hip touching it, feet slightly away from it",
    "tiptoe": "{s} stands on the balls of {p} feet with both heels lifted, legs straight, {p} body tall",
    "one_leg": "{s} stands balanced on one straight leg with the other knee bent and that foot off the floor",
    "lunge": "{s} steps into a lunge: front knee bent at a right angle over the foot, back leg stretched out behind, {p} torso upright",
}
BEND = {
    "camera": "{s} bends forward at the hips toward the camera. {P} feet, legs and hips stay on the same spot, still square to the camera, knees slightly bent; only {p} upper body "
              "tips forward, so {p} back slopes away behind {p} shoulders and {p} shoulders come lower and closer to the camera",
    "side": "{s} stands side-on and bends forward at the hips, {p} back almost level, {p} legs staying upright on the same spot",
    "away": "{s} stands with {p} back to the camera and bends forward at the hips away from the camera, {p} legs staying on the same spot",
}
HAND_TEXT = {
    "laces": "both hands rest on top of {p} front shoe, the fingers tying the laces that are threaded through that shoe into a bow, and {p} eyes look down at the shoe",
    "knees": "both arms reach down, the right hand on the right knee and the left hand on the left knee, elbows slightly bent and carrying {p} weight",
    "thighs": "both hands rest on top of {p} thighs",
    "hips": "both hands rest on {p} hips with the elbows out to the sides",
    "crossed": "{p} arms are folded across {p} chest",
    "raised": "both arms are stretched straight up above {p} head",
    "head": "both hands are clasped behind {p} head with the elbows out to the sides",
    "back": "both arms go behind {p} back and the hands are out of sight",
    "sides": "both arms hang straight down at {p} sides",
    "floor": "both hands are flat on the floor",
    "pockets": "both hands are in {p} front pockets",
}
NATURAL_HANDS = {"toes": "both arms reach straight down, fingertips on {p} toes", "bend": "both arms hang down naturally", "kneel": "both hands rest on {p} thighs",
                 "kneel_one": "both hands rest on the raised knee", "crouch": "both forearms rest on {p} knees", "sit_cross": "both hands rest on {p} knees",
                 "sit_floor": "both hands rest beside {p} hips", "sit": "both hands rest on {p} thighs", "sit_legs": "both hands rest on {p} knee", "lie_back": "both arms rest at {p} sides", "lie_side": "one arm is bent under {p} head and the other rests along {p} body",
                 "tiptoe": "both arms hang down at {p} sides", "one_leg": "both arms are held slightly out for balance", "lunge": "both hands rest on the front thigh"}
FACE_TEXT = {"camera": "{p} body and face point straight at the camera", "side": "{p} whole body is turned side-on to the camera",
             "away": "{p} back is to the camera", "shoulder": "{p} back is to the camera and {p} head turns to look back over {p} shoulder, far enough round that {p} face is visible and both eyes look into the camera"}
HIGH = {"bend", "toes", "tiptoe", "one_leg", "lunge"}  # the feet stay where they are
LOWER = {"crouch", "kneel", "kneel_one", "sit", "sit_legs", "sit_cross", "sit_floor", "fours"}  # the whole body comes down


def describe(found, subj, holding=False, new_shot=False):
    """(description, short label) for the collected pose."""
    base, hands, facing = found.get("base"), found.get("hands"), found.get("facing")
    seen = (subj.person or {}).get("legs")
    f = lambda t: t.format(s=subj.pron, p=subj.pos, P=subj.pos.capitalize())
    cap = lambda t: t[:1].upper() + t[1:]
    parts = []
    if base == "bend":
        t = BEND[{"shoulder": "away", None: "camera"}.get(facing, facing)]
        if hands == "laces":
            t = "{s} has one foot a step in front of the other and bends right down over the front foot, both knees bent, {p} back rounded and {p} chest close to {p} front thigh, low enough for {p} hands to reach the shoe"
        if found.get("slight"):
            t = t.replace("bends forward", "bends slightly forward")
    elif base:
        t = BODY[base]
        if found.get("place"):
            t = t.replace("on the floor", found["place"], 1).replace("along the surface", found["place"], 1).replace("on the seat", found["place"], 1).replace("against the wall", found["place"], 1)
        else:
            t = t.replace("along the surface", "on the floor")
    elif facing:
        t = "{s} stays on the same spot"
    else:
        t = "only {p} arms move; {p} head, torso and legs stay exactly where they are in image 1"
    parts.append(f(t))
    cropped = base in HIGH and seen in ("thighs", "waist") if base else False
    if new_shot:
        pass  # nothing to compare with: the old framing isn't used
    elif base == "bend" and facing in (None, "camera"):
        parts.append(f("{p} head moves with {p} upper body: it is now clearly lower in the frame than in image 1, about where {p} chest was, and slightly larger because it is nearer, "
                       "with {p} face lifted to look at the camera; the background shows where {p} head used to be"))
    elif base in LOWER:
        parts.append(f("{p} head and shoulders come down with {p} body, clearly lower in the frame than in image 1, and the background shows where they used to be"))
    if facing and not (base == "bend" and facing == "camera"):
        parts.append(f(FACE_TEXT[facing]) + (f", facing the viewer's {found['dir']}" if found.get("dir") else ""))
    ht = HAND_TEXT.get(hands) or (None if holding else NATURAL_HANDS.get(base))
    if ht:
        parts.append(f(ht))
    if (hands or ht) and not new_shot:
        parts.append(f("{p} hands have left the place where they were in image 1"))
    if cropped:
        low = "knees and feet" if seen == "thighs" else "legs"
        parts.append(f("the camera has not moved back: {p} thighs are as large as in image 1 and the bottom edge of the photo still cuts them at the same height, with {p} " + low + " out of view below it"))
    short = f(SHORT.get(base, "") + (" " + found["place"] if found.get("place") and base in ("sit", "sit_legs", "lean", "lie_side", "lie_back", "lie_front") else "")) + ((", " if hands == "laces" else " with " if base else "with ") + f(SHORT_HANDS[hands]) if hands else "")
    short += {"camera": ", facing the camera", "side": ", seen from the side", "away": ", seen from behind", "shoulder": ", looking back over " + subj.pos + " shoulder"}.get(facing, "")
    short = short.lstrip(", ")
    return f"Change the pose of {subj.ref()}: " + ". ".join(cap(p) if i else p for i, p in enumerate(parts)) + ".", short
