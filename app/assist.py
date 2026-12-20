"""Rules-based Auto understanding for MiniMax H3 Image Edit prompts.

No extra VRAM, fully deterministic. Official image-slot tags are <Picture N>.
<Subject N> is not treated as a picture-slot token (see module docstring in
tests and the parent report).
"""
from __future__ import annotations

import re

import camera as CAMERA
import appearance as APPEARANCE
import craft as CRAFT
import ideogram_smart as SCENE
import plain as PLAIN

ROLES = ("auto", "subject", "clothing", "accessory", "object", "style", "background")
EDIT_KINDS = ("edit", "ref")

# Words that hint a slot's role, used only when the user left the chip on Auto.
_ROLE_WORDS = {
    "subject": (
        "person", "people", "man", "woman", "men", "women", "girl", "boy",
        "guy", "lady", "gentleman", "child", "kid", "baby", "face", "identity",
        "character", "subject", "her", "him", "she", "he", "they", "someone",
        "model", "portrait", "body", "figure",
    ),
    "clothing": (
        "clothing", "clothes", "outfit", "dress", "shirt", "pants", "trousers",
        "jeans", "skirt", "jacket", "coat", "hoodie", "jumper", "sweater",
        "top", "blouse", "suit", "uniform", "costume", "wear", "wearing",
        "garment", "shorts", "tracksuit", "lingerie", "bra", "underwear",
    ),
    "accessory": (
        "accessory", "accessories", "jewelry", "jewellery", "necklace", "earrings",
        "ring", "bracelet", "watch", "hat", "cap", "glasses", "sunglasses",
        "bag", "handbag", "purse", "shoes", "boots", "heels", "scarf", "tie",
        "belt", "crown", "tiara", "wig",
    ),
    "object": (
        "object", "item", "prop", "product", "car", "vehicle", "furniture",
        "chair", "table", "phone", "bottle", "cup", "gun", "weapon", "tool",
        "book", "logo", "sign", "box", "toy", "guitar", "flower", "bouquet",
    ),
    "style": (
        "in the style of", "art style", "same style", "style reference", "palette",
        "aesthetic", "look", "colour grading", "color grading", "lighting style",
        "in the style", "filter",
    ),
    "background": (
        "background", "backdrop", "scenery", "setting", "environment", "scene",
        "location", "room", "landscape", "studio backdrop",
    ),
}

_PRESERVE_MARKERS = (
    "keep the rest", "leave the rest", "unchanged", "do not change",
    "don't change", "dont change", "preserve", "exact face", "exact identity",
    "facial features", "hair style", "skin tone", "body shape", "body proportion",
    "match the lighting", "match lighting", "match the perspective",
    "keep his", "keep her", "keep the subject", "keep their",
    "same clothes", "same clothing", "exact clothes", "identity",
)

_INTENT_ORDER = (
    "compose_references",
    "clothing_transfer",
    "accessory_add",
    "style_transfer",
    "background_replace",
    "subject_swap",
    "subject_into_environment",
    "object_insert",
    "generic_multi",
    "edit_single",
)

_SLOT_RE = re.compile(
    r"(?:<picture\s*(\d+)>|@?(?:picture|image|pic)\s*(\d+))",
    re.I,
)


def picture_tag(n: int) -> str:
    return "<Picture %d>" % int(n)


def normalize_roles(raw, n_images: int, ref_mode: bool = False) -> list:
    """Return a role per slot (1-based list of length n_images)."""
    n = max(0, int(n_images or 0))
    src = []
    if isinstance(raw, dict):
        src = [raw.get(i) or raw.get(str(i)) for i in range(1, n + 1)]
    elif isinstance(raw, (list, tuple)):
        src = list(raw)
    roles = []
    for i in range(n):
        val = ""
        if i < len(src) and src[i] is not None:
            val = str(src[i]).strip().lower()
        if val in ("base", "edit", "focal", "canvas", "target"):
            val = "base"
        if val not in ROLES and val != "base":
            val = "auto"
        roles.append(val)
    if n and not ref_mode:
        # Picture 1 is always the base/focal image in Edit Picture 1 mode.
        if roles[0] in ("auto", "base"):
            roles[0] = "base"
        # Extra slots should not be 'base'
        for i in range(1, n):
            if roles[i] == "base":
                roles[i] = "auto"
    else:
        for i in range(n):
            if roles[i] == "base":
                roles[i] = "auto"
    return roles


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "")).strip()


def _norm_lower(text: str) -> str:
    return _norm(text).lower()


def already_has_preservation(prompt: str) -> bool:
    t = _norm_lower(prompt)
    hits = sum(1 for m in _PRESERVE_MARKERS if m in t)
    return hits >= 2


def _slot_windows(prompt: str, slot: int) -> list:
    """Text windows that talk about a given picture number."""
    text = prompt or ""
    n = int(slot)
    pat = re.compile(
        r"(?:<picture\s*%d>|@?(?:picture|image|pic)\s*%d(?!\d))" % (n, n),      # no \b after ">": it never matched
        re.I,
    )
    windows = []
    for m in pat.finditer(text):
        a = max(0, m.start() - 72)
        b = min(len(text), m.end() + 72)
        windows.append(text[a:b])
    return windows


def _role_score(text: str) -> dict:
    t = _norm_lower(text)
    # whole-word-ish match
    scores = {role: 0 for role in _ROLE_WORDS}
    for role, words in _ROLE_WORDS.items():
        for w in words:
            if re.search(r"(?<![a-z])%s(?![a-z])" % re.escape(w), t):
                scores[role] += 1
    return scores



_ENV_NOUN = r"(?:environment|background|backdrop|scenery|setting|location|room|interior|landscape|scene)"
_PIC_CAP = r"(?:<picture\s*(\d+)>|@?(?:picture|image|pic)\s*(\d+))"
_ENV_LINK_PATTERNS = [
    # use / using / treat picture N as the background|room|...
    re.compile(r"(?:use|using|treat)\s+" + _PIC_CAP + r"\s+as\s+(?:the\s+)?(?:" + _ENV_NOUN + r"|place)", re.I),
    # <Picture N> as the background
    re.compile(_PIC_CAP + r"\s+as\s+(?:the\s+)?(?:" + _ENV_NOUN + r"|place)", re.I),
    # in the <Picture 3> room
    re.compile(r"(?:in|into|inside)\s+the\s+" + _PIC_CAP + r"\s+" + _ENV_NOUN, re.I),
    # in <Picture 3>'s room
    re.compile(r"(?:in|into|inside)\s+" + _PIC_CAP + r"(?:'s|\u2019s)\s+" + _ENV_NOUN, re.I),
    # the background / room / setting in|from|of picture 2
    re.compile(r"(?:the\s+)?(?:" + _ENV_NOUN + r"|place)\s+(?:in|from|of)\s+" + _PIC_CAP, re.I),
    # into the environment of / from picture 2
    re.compile(r"(?:in|into|inside)\s+(?:the\s+)?(?:" + _ENV_NOUN + r"|place)\s+(?:of|from|in)\s+" + _PIC_CAP, re.I),
    # use image 2 as the background (image_url style already in PIC_CAP)
]


def _slot_from_match(m):
    for g in m.groups():
        if g:
            try:
                n = int(g)
            except (TypeError, ValueError):
                continue
            if n >= 1:
                return n
    return None


def detect_environment_slots(prompt: str, n_images: int) -> list:
    """Picture numbers explicitly linked to environment/background words.

    A mere mention of 'room' or 'scene' in a text-described setting does not count.
    """
    text = prompt or ""
    n = int(n_images or 0)
    found = []
    for pat in _ENV_LINK_PATTERNS:
        for m in pat.finditer(text):
            slot = _slot_from_match(m)
            if slot and slot <= n and slot not in found:
                found.append(slot)
    return found


def infer_roles(prompt: str, roles: list, ref_mode: bool = False) -> list:
    """Resolve Auto chips from the prompt. Locked (non-auto) chips stay as set."""
    n = len(roles or [])
    out = list(roles)
    text = prompt or ""
    # Per-slot mention scores
    mention_best = {}
    for i in range(n):
        if out[i] != "auto":
            continue
        if not ref_mode and i == 0:
            out[i] = "base"
            continue
        wins = _slot_windows(text, i + 1)
        if not wins:
            continue
        # "picture 2 is the car": said outright, nothing to work out
        told = re.search(r"(?:<picture\s*%d>|@?(?:picture|image|pic)\s*%d(?!\d))\s*(?:is|=|:|shows)\s*(?:of\s+)?((?:the|an?|my|her|his|our)\s+[A-Za-z' -]{2,40}?)(?=[,.;!?\n]|\s+(?:and|who|that|with)\b|$)" % (i + 1, i + 1), text, re.I)
        if told:
            s = _role_score(told.group(1))
            k = max(s, key=lambda r: s[r])
            out[i] = k if s[k] > 0 else ("subject" if CRAFT.kind(told.group(1)) == "person" else "background" if CRAFT.kind(told.group(1)) == "place" else "object")
            continue
        # Words immediately before "from/in Picture N" are the strongest cue
        # ("the woman from picture 2" vs trailing "wearing the dress...").
        attach = []
        pat = re.compile(
            r"([A-Za-z][A-Za-z\s]{0,40}?)\s+(?:from|in|on|of)\s+(?:<picture\s*%d>|@?(?:picture|image|pic)\s*%d(?!\d))"
            % (i + 1, i + 1),
            re.I,
        )
        attach = pat.findall(text)
        # the words right before the picture say it best ("the woman wearing THE HAT from picture 2")
        near = " ".join(" ".join(a.split()[-3:]) for a in attach)
        scores = _role_score(near) if near else {}
        if not any(scores.values()):
            scores = _role_score(" ".join(attach) if attach else " ".join(wins))
        best = max(scores, key=lambda r: scores[r])
        if scores[best] > 0:
            out[i] = best
            mention_best[i] = best

    # Global fallback for remaining Auto extras
    global_scores = _role_score(text)
    used = {r for r in out if r not in ("auto", "base")}

    def take(role, start=0):
        for i in range(start, n):
            if out[i] == "auto":
                out[i] = role
                used.add(role)
                return i
        return None

    if ref_mode:
        start = 0
    else:
        if n:
            out[0] = "base" if out[0] in ("auto", "base") else out[0]
        start = 1

    # In Reference mode an image is an environment only if the user tagged it
    # Background or the prompt explicitly links that slot to environment words.
    if ref_mode:
        for s in detect_environment_slots(text, n):
            idx = s - 1
            if 0 <= idx < n and roles[idx] in ("auto", "background"):
                # Prompt-linked environment wins over Auto inference, but not over a locked role chip.
                out[idx] = "background"
        used = {r for r in out if r not in ("auto", "base")}

    # If the prompt clearly talks about a person/outfit/etc and no slot holds that role yet, assign the first Auto extra.
    # Do not globally assign 'background' in Reference mode — that would treat a text-described
    # scene word (room, setting, place) as if it named a reference image.
    role_order = ("subject", "clothing", "accessory", "style", "object")
    if not ref_mode:
        role_order = ("subject", "clothing", "accessory", "background", "style", "object")
    for role in role_order:
        if role not in used and global_scores.get(role, 0) > 0:
            take(role, start)

    # Remaining Auto extras stay 'auto' (generic reference) — resolved to 'object' only for wording later.
    return out


def _has_any(text: str, phrases) -> bool:
    t = _norm_lower(text)
    return any(p in t for p in phrases)



_SHEET_PHRASES = (
    "character sheet", "character-sheet", "charactersheet",
    "turnaround", "turn-around", "turn around",
    "reference sheet", "reference-sheet", "model sheet", "model-sheet",
    "expression sheet", "expression-sheet",
    "multiple views", "multi-view", "multiview", "multi view",
    "front side back", "front, side, back", "front/side/back",
    "front view, side view", "views of the same",
    "concept sheet", "design sheet", "ortho sheet",
)

_SHEET_TEMPLATE = (
    "This is a new composition, not an edit or reshoot of any one input photograph. "
    "All input pictures are identity references for the same character; do not treat <Picture 1> "
    "as a canvas to crop, rotate or paste. Create a professional character-design sheet / turnaround "
    "of that person on a clean, even, neutral background. "
    "Keep the same character consistent in every panel: exact face and identity, facial features, "
    "hair style and colour, skin tone, body shape, proportions and figure, and the same outfit "
    "(colours, patterns, fabric and logos) unless the user asked otherwise. "
    "Lay out clearly separated panels on a wide sheet, including at least a front view, a 3-quarter view, "
    "a side view and a back view, plus optional close-up face or expression studies. "
    "Panel labels are optional and should stay subtle if used. No cropped-off limbs, and do not collage "
    "the original photographs into the sheet. Use every loaded <Picture N> only as a reference for who the person is."
)



# ---------------------------------------------------------------------------
# Aspect-aware multi-panel layouts (character sheets, expressions, etc.)
# Do not force a canvas size; adapt the panel grid to the chosen W x H.
# ---------------------------------------------------------------------------

NAMED_ASPECTS = (
    ("21:9", 21 / 9),
    ("16:9", 16 / 9),
    ("3:2", 3 / 2),
    ("4:3", 4 / 3),
    ("1:1", 1.0),
    ("3:4", 3 / 4),
    ("2:3", 2 / 3),
    ("9:16", 9 / 16),
    ("9:21", 9 / 21),
)

MULTIPANEL_INTENTS = frozenset({
    "character_sheet", "expression_sheet", "outfit_sheet",
    "product_multiview", "before_after", "comic_panels",
    "pose_sheet", "sprite_sheet", "photo_collage",
})

_BODY_VIEWS_4 = ("front view", "3/4 view", "side view", "back view")
_BODY_VIEWS_3 = ("front view", "side view", "back view")

_FULL_BODY_RULE = (
    "each panel showing the full body from head to toe with space above the head "
    "and below the feet, same scale and eye line across panels, evenly spaced, "
    "plain neutral background"
)


def _named_aspect(ratio: float):
    best, best_err = None, 9.0
    for name, val in NAMED_ASPECTS:
        err = abs(float(ratio) - val) / val
        if err < best_err:
            best, best_err = name, err
    return best if best_err <= 0.08 else None


def normalize_aspect(aspect=None, width=None, height=None, resolution=None):
    """Return (ratio, label) such as (0.75, "3:4"). Defaults to square 1:1."""
    w = h = None
    label = ""
    try:
        if width and height:
            w, h = float(width), float(height)
    except (TypeError, ValueError):
        w = h = None
    if (not w or not h) and aspect:
        s = str(aspect).strip().lower().replace(" ", "")
        m = re.match(r"^(\d+(?:\.\d+)?):(\d+(?:\.\d+)?)$", s)
        if m:
            try:
                w, h = float(m.group(1)), float(m.group(2))
                label = "%s:%s" % (m.group(1), m.group(2))
            except ValueError:
                w = h = None
    if (not w or not h) and resolution:
        s = str(resolution).strip()
        m = re.search(r"(?i)(\d+)\s*x\s*(\d+)", s)
        if m:
            try:
                w, h = float(m.group(1)), float(m.group(2))
            except ValueError:
                w = h = None
        if (not w or not h):
            m = re.match(r"(?i)^custom:(\d+):(\d+):", s)
            if m:
                try:
                    w, h = float(m.group(1)), float(m.group(2))
                    label = "%s:%s" % (m.group(1), m.group(2))
                except ValueError:
                    w = h = None
    if not w or not h or w <= 0 or h <= 0:
        return 1.0, "1:1"
    ratio = float(w) / float(h)
    named = _named_aspect(ratio)
    return ratio, (named or label or ("%.3g:1" % ratio if ratio >= 1 else "1:%.3g" % (1 / ratio)))


def _view_count_from_prompt(prompt: str, default: int) -> int:
    t = _norm_lower(prompt or "")
    if not t:
        return default
    # Count named body views if the user listed them.
    names = []
    if _has_any(t, ("front view", "front, ", "front side", "front/side", "a front")) or re.search(r"\bfront\b", t):
        if _has_any(t, ("front view", "front side", "front/side", "front, side", "front, 3", "front 3")) or "front" in t:
            names.append("front")
    if _has_any(t, ("3/4", "3-quarter", "three-quarter", "three quarter", "3 quarter")):
        names.append("34")
    if re.search(r"\bside\b", t):
        names.append("side")
    if re.search(r"\bback\b", t):
        names.append("back")
    # Only trust this when the user is clearly listing views, not just saying "back to..."
    if "front" in names and ("side" in names or "back" in names) and len(names) >= 2:
        return max(len(set(names)), 2)
    m = re.search(r"\b(\d+)\s*(?:views?|panels?|shots?|frames?)\b", t)
    if m:
        n = int(m.group(1))
        if 2 <= n <= 12:
            return n
    return default


def panel_layout(intent: str, aspect=None, width=None, height=None,
                 resolution=None, prompt: str = "") -> dict:
    """Choose a panel grid that fits the canvas so subjects aren't cropped or squashed."""
    ratio, label = normalize_aspect(aspect=aspect, width=width, height=height, resolution=resolution)
    intent = (intent or "").strip()
    t = _norm_lower(prompt or "")
    want_faces = _has_any(t, ("expression", "close-up", "close up", "face inset", "headshot", "facial"))

    if intent == "before_after":
        if ratio >= 0.95:
            ident, short, rows, cols, prompt_s = (
                "side_by_side", "side by side", 1, 2,
                "arranged as two panels side by side (before on the left, after on the right), "
                "same scale and alignment, evenly spaced, plain neutral background",
            )
        else:
            ident, short, rows, cols, prompt_s = (
                "stack_2", "vertical stack", 2, 1,
                "arranged as two stacked panels (before on top, after below), "
                "same scale and alignment, evenly spaced, plain neutral background",
            )
        return _layout_dict(ident, short, label, ratio, rows, cols, ("before", "after"), prompt_s)

    if intent == "expression_sheet":
        n = _view_count_from_prompt(prompt, 9 if ratio < 1.15 and ratio > 0.85 else (6 if ratio >= 1.15 else 6))
        if ratio >= 1.45:
            cols, rows = (6, 1) if n <= 6 else (4, 2)
            if n > 6 and n <= 8:
                cols, rows = 4, 2
            short = "%dx%d grid" % (cols, rows) if rows > 1 else "single row of expressions"
        elif ratio >= 0.9:
            cols, rows = 3, 3
            short = "3x3 grid"
        elif ratio >= 0.5:
            cols, rows = 2, 3
            short = "2x3 grid"
        else:
            cols, rows = 2, 4
            short = "2x4 grid"
        prompt_s = (
            "arranged in a %s of evenly spaced expression close-ups, "
            "same scale and eye line across panels, plain neutral background"
            % short
        )
        ident = "grid_%dx%d" % (cols, rows) if rows > 1 else "single_row"
        return _layout_dict(ident, short, label, ratio, rows, cols, tuple("expression %d" % i for i in range(1, cols * rows + 1)), prompt_s)

    if intent == "comic_panels":
        n = _view_count_from_prompt(prompt, 6 if ratio >= 1.45 else 4)
        if ratio >= 1.45:
            cols, rows = (3, 2) if n >= 5 else (2, 2)
        elif ratio >= 0.9:
            cols, rows = (2, 2) if n <= 4 else (2, 3)
        elif ratio >= 0.5:
            cols, rows = (2, 3) if n >= 5 else (2, 2)
        else:
            cols, rows = 1, min(max(n, 3), 4)
        short = "vertical stack" if cols == 1 else ("%dx%d grid" % (cols, rows))
        prompt_s = (
            "arranged in a %s of comic / storyboard panels, clearly separated, "
            "evenly spaced, with consistent characters across panels"
            % short
        )
        ident = "stack_%d" % rows if cols == 1 else "grid_%dx%d" % (cols, rows)
        return _layout_dict(ident, short, label, ratio, rows, cols, tuple("panel %d" % i for i in range(1, cols * rows + 1)), prompt_s)

    if intent == "pose_sheet":
        n = _view_count_from_prompt(prompt, 6 if ratio >= 1.15 else 4)
        if ratio >= 1.45:
            cols, rows = (n, 1) if n <= 5 else (min(n, 8) // 2 + min(n, 8) % 2, 2)
        elif ratio >= 0.9:
            cols, rows = (2, 2) if n <= 4 else (3, 2)
        else:
            cols, rows = (2, 2) if n <= 4 else (2, 3)
        short = "single row of poses" if rows == 1 else "%dx%d grid" % (cols, rows)
        prompt_s = (
            "arranged in a %s of distinct full-body poses, %s" % (short, _FULL_BODY_RULE)
        )
        ident = "row_%d" % cols if rows == 1 else "grid_%dx%d" % (cols, rows)
        return _layout_dict(ident, short, label, ratio, rows, cols, tuple("pose %d" % i for i in range(1, cols * rows + 1)), prompt_s)

    if intent == "sprite_sheet":
        n = _view_count_from_prompt(prompt, 8 if ratio >= 1.45 else 6)
        n = max(2, min(n, 16))
        if ratio >= 1.45:
            cols, rows = (n, 1) if n <= 8 else ((n + 1) // 2, 2)
        elif ratio >= 0.9:
            cols = 4 if n > 6 else 3
            rows = (n + cols - 1) // cols
        else:
            cols = 2
            rows = (n + 1) // 2
        short = "single row of %d frames" % cols if rows == 1 else "%dx%d grid of frames" % (cols, rows)
        prompt_s = (
            "arranged as a game sprite sheet: a %s, each frame the same size with the character "
            "at the same scale and baseline, evenly spaced on a flat plain background, frames reading left to right "
            "as one smooth motion cycle" % short
        )
        ident = "row_%d" % cols if rows == 1 else "grid_%dx%d" % (cols, rows)
        return _layout_dict(ident, short, label, ratio, rows, cols, tuple("frame %d" % i for i in range(1, cols * rows + 1)), prompt_s)

    if intent == "photo_collage":
        short = "editorial collage"
        prompt_s = (
            "arranged as a tidy editorial photo collage that fills the whole canvas, with a clear focal "
            "picture and smaller supporting pictures, consistent colour grading and even spacing or a "
            "neat layered scrapbook look"
        )
        return _layout_dict("collage", short, label, ratio, 0, 0, ("collage",), prompt_s)

    # Full-body multi-view: character sheet, outfit/turnaround, product multi-view
    default_n = 4
    n = _view_count_from_prompt(prompt, default_n)
    if n == 3:
        views = _BODY_VIEWS_3
    elif n <= 2:
        views = _BODY_VIEWS_4[:2]
        n = 2
    else:
        views = _BODY_VIEWS_4
        n = 4
    if intent == "product_multiview":
        views = tuple(v.replace("view", "view of the product") for v in views)

    if ratio >= 1.45:
        ident, short, rows, cols = "row_plus_faces", "single row + face close-ups", 1, n
        prompt_s = (
            "arranged in a single row of full-body views left to right (%s), "
            "with optional face close-ups in a smaller row beneath, %s"
            % (", ".join(views), _FULL_BODY_RULE)
        )
    elif n <= 3 and ratio < 0.5:
        ident, short, rows, cols = "stack_%d" % n, "vertical stack of %d" % n, n, 1
        prompt_s = (
            "arranged in a vertical stack of %d views (%s), %s"
            % (n, ", ".join(views), _FULL_BODY_RULE)
        )
    elif n == 3 and ratio < 1.45:
        ident, short, rows, cols = "grid_2x2_face_inset", "3 full-body + face inset", 2, 2
        prompt_s = (
            "arranged as three full-body views (%s) plus a face close-up inset in a 2x2 grid, %s"
            % (", ".join(views), _FULL_BODY_RULE)
        )
    elif ratio >= 0.9 or n >= 4:
        # Square, 4:3, portrait, and tall-with-4-views: 2x2 keeps each panel portrait-capable
        if ratio >= 0.9 and ratio < 1.15 and want_faces and n >= 3:
            ident, short, rows, cols = "grid_2x2_face_inset", "3 full-body + face inset", 2, 2
            prompt_s = (
                "arranged as three full-body views plus a face close-up inset in a 2x2 grid, %s"
                % _FULL_BODY_RULE
            )
        else:
            ident, short, rows, cols = "grid_2x2", "2x2 grid", 2, 2
            prompt_s = "arranged in a 2x2 grid (%s), %s" % (", ".join(views), _FULL_BODY_RULE)
    else:
        ident, short, rows, cols = "stack_%d" % min(n, 3), "vertical stack", min(n, 3), 1
        prompt_s = (
            "arranged in a vertical stack of %d views (%s), %s"
            % (min(n, 3), ", ".join(views[:min(n, 3)]), _FULL_BODY_RULE)
        )
    return _layout_dict(ident, short, label, ratio, rows, cols, views, prompt_s)


def _layout_dict(ident, short, label, ratio, rows, cols, views, prompt_s):
    hint = "%s for %s" % (short, label)
    return {
        "id": ident,
        "short": short,
        "hint": hint,
        "aspect": label,
        "ratio": round(float(ratio), 4),
        "rows": int(rows),
        "cols": int(cols),
        "views": list(views),
        "prompt": prompt_s.rstrip(".") + ".",
    }


def is_before_after_request(prompt: str) -> bool:
    t = _norm_lower(prompt or "")
    return _has_any(t, (
        "before and after", "before/after", "before & after", "before-and-after",
        "before after comparison", "split before after", "a before and after",
    ))


def is_comic_panel_request(prompt: str) -> bool:
    t = _norm_lower(prompt or "")
    return _has_any(t, (
        "comic panel", "comic panels", "comic page", "comic strip",
        "manga panel", "manga page", "storyboard panel", "storyboard panels",
        "panel comic", "multi-panel comic", "multipanel comic",
    ))


def is_product_multiview_request(prompt: str) -> bool:
    t = _norm_lower(prompt or "")
    if _has_any(t, (
        "product sheet", "product turnaround", "product multi-view", "product multiview",
        "product views", "packshot views", "pack shot views", "360 of the product",
        "product from all sides", "multi-view of the product",
    )):
        return True
    if "product" in t and _has_any(t, ("multi-view", "multiview", "turnaround", "all sides", "front side back")):
        return True
    return False


def is_expression_sheet_request(prompt: str) -> bool:
    t = _norm_lower(prompt or "")
    if _has_any(t, ("expression sheet", "expressions sheet", "emotion sheet", "emotions sheet")):
        return True
    if "sheet" in t and _has_any(t, ("expressions", "emotions")) and not _has_any(t, ("character sheet", "turnaround", "model sheet")):
        return True
    return False


def is_outfit_sheet_request(prompt: str) -> bool:
    t = _norm_lower(prompt or "")
    return _has_any(t, ("outfit sheet", "outfit turnaround", "clothing sheet", "wardrobe sheet"))



def is_character_sheet_request(prompt: str) -> bool:
    t = _norm_lower(prompt or "")
    if not t:
        return False
    if _has_any(t, _SHEET_PHRASES):
        return True
    # "sheet" plus a view/character cue, to catch terse phrasing
    if "sheet" in t and _has_any(t, ("character", "turnaround", "reference", "model", "expression", "views", "view")):
        return True
    return False


def is_pose_sheet_request(prompt: str) -> bool:
    t = _norm_lower(prompt or "")
    return _has_any(t, (
        "pose sheet", "poses sheet", "pose reference sheet", "different poses", "multiple poses",
        "various poses", "pose variations", "a sheet of poses", "pose study", "pose studies",
    ))


def is_sprite_sheet_request(prompt: str) -> bool:
    t = _norm_lower(prompt or "")
    return _has_any(t, (
        "sprite sheet", "spritesheet", "sprite-sheet", "character sprite", "game sprite",
        "pixel sprite", "animation frames", "walk cycle", "run cycle", "idle animation frames",
    ))


def is_collage_request(prompt: str) -> bool:
    t = _norm_lower(prompt or "")
    return _has_any(t, (
        "collage", "mood board", "moodboard", "scrapbook", "photo grid of", "photo dump",
    ))


# Single-image tasks (the kinds of edits Grok Imagine offers as templates).
_BG_REMOVE = (
    "remove the background", "remove background", "transparent background", "no background",
    "white background", "plain background", "solid background", "cut out the", "cutout of",
    "cut-out of", "isolate the", "background removed", "studio white backdrop",
)
_BG_CHANGE = (
    "change the background", "replace the background", "new background", "swap the background",
    "different background", "background to ", "background into ", "background with ",
)
_OUTPAINT = (
    "zoom out", "outpaint", "uncrop", "extend the image", "extend the photo", "extend the picture",
    "extend the canvas", "extend the scene", "extend the frame", "expand the image", "expand the photo",
    "expand the canvas", "widen the shot", "wider shot", "show more of the scene", "smart resize",
    "fill the new frame", "make it wider", "make it taller",
)
_RELIGHT = (
    "relight", "re-light", "change the lighting", "new lighting", "make it night", "make it nighttime",
    "turn it into night", "make it golden hour", "golden hour lighting", "make it sunset", "sunset lighting",
    "make it daytime", "make it day time", "change the time of day", "time of day to", "blue hour",
    "studio lighting", "cinematic lighting", "moody lighting", "neon lighting",
)
_RESTORE = (
    "restore", "colorize", "colourise", "colorise", "colourize", "old photo", "repair the photo",
    "fix the photo", "remove scratches", "remove the scratches", "upscale", "enhance the quality",
    "improve the quality", "make it sharper", "sharpen", "denoise", "remove noise", "unblur", "deblur",
)
_HEADSHOT = (
    "headshot", "head shot", "profile picture", "profile photo", "profile pic", "pfp", "linkedin photo",
    "linkedin picture", "passport photo", "id photo", "corporate portrait", "business portrait",
)
_PRODUCT = (
    "product photo", "product shot", "product image", "e-commerce", "ecommerce", "packshot", "pack shot",
    "listing photo", "listing image", "amazon listing", "catalog photo", "catalogue photo", "hero product",
    "product on a white", "studio product",
)
_RECOLOR = (
    "change the color", "change the colour", "change its color", "change its colour", "recolor", "recolour",
    "in a different color", "in a different colour", "color to ", "colour to ", "make it a different color",
    "make it a different colour",
)
_RESTYLE = (
    "anime style", "as an anime", "into anime", "cartoon style", "as a cartoon", "into a cartoon",
    "watercolor", "watercolour", "oil painting", "pencil sketch", "charcoal sketch", "line art",
    "comic book style", "3d render", "3d animated", "claymation", "clay style", "pixel art", "low poly",
    "vector illustration", "flat illustration", "ukiyo-e", "pop art", "art nouveau", "cyberpunk style",
    "vintage photo", "film photo", "polaroid", "in the style of", "as a painting", "reimagine",
)
_STICKER = (
    "sticker", "emoji", "app icon", "an icon of", "icon of", "mascot", "chibi", "cartoon avatar",
    "bobblehead", "figurine", "action figure", "funko", "plush toy",
)
_GROUP = (
    "group photo", "group shot", "group picture", "together in one", "together in the same",
    "in the same photo", "in the same picture", "both of them", "all of them", "the two of them",
    "the three of them", "side by side", "all together", "together in a",
)
_REMOVE_VERBS = ("remove the ", "erase the ", "delete the ", "get rid of the ", "take out the ", "remove that ", "remove all the ")


def _remove_target(t: str) -> str:
    for v in _REMOVE_VERBS:
        i = t.find(v)
        if i >= 0:
            rest = t[i + len(v):]
            return re.split(r"[.,;!?]| and | from | in | on | behind ", rest, 1)[0].strip()
    return ""


def single_task_intent(prompt: str, n_images: int) -> str:
    """Grok-style single-picture tasks. Returns an intent name or ''."""
    t = _norm_lower(prompt or "")
    if not t:
        return ""
    if n_images >= 2 and _has_any(t, _GROUP):
        return "group_photo"
    if _has_any(t, _BG_REMOVE):
        return "background_remove"
    if n_images <= 1 and _has_any(t, _BG_CHANGE):
        return "background_change"
    if _has_any(t, _OUTPAINT):
        return "outpaint"
    if _has_any(t, _HEADSHOT):
        return "headshot"
    if _has_any(t, _PRODUCT):
        return "product_shot"
    if _has_any(t, _STICKER):
        return "stylize_asset"
    if _has_any(t, _RESTORE):
        return "restore"
    if _has_any(t, _RELIGHT):
        return "relight"
    if n_images <= 1 and _has_any(t, _RESTYLE):
        return "restyle"
    if _has_any(t, _RECOLOR):
        return "recolor"
    target = _remove_target(t)
    if target and "background" not in target:
        # Clothing targets are left to the plain edit wording.
        words = set(re.findall(r"[a-z]+", target))
        if not words & set(_ROLE_WORDS["clothing"]):
            return "remove_object"
    return ""


def character_sheet_appendix(n_images: int, layout=None, appearances=None) -> str:
    layout_sentence = (layout or {}).get("prompt") or (
        "arranged in clearly separated panels, each panel showing the full body from head to toe "
        "with space above the head and below the feet, same scale and eye line across panels, "
        "evenly spaced, plain neutral background"
    )
    outfit = APPEARANCE.character_outfit_sentence(appearances)
    keep = (
        "Keep the same character consistent in every panel: exact face and identity, facial features, "
        "hair style and colour, skin tone, body shape, proportions and figure"
    )
    keep = (keep + ", " + outfit) if outfit else (keep + ". ")
    body = (
        "This is a new composition, not an edit or reshoot of any one input photograph. "
        "All input pictures are identity references for the same character; do not treat <Picture 1> "
        "as a canvas to crop, rotate or paste. Create a professional character-design sheet / turnaround "
        "of that person on a clean, even, neutral background. "
        + keep +
        "Lay out the sheet " + layout_sentence + " "
        "Panel labels are optional and should stay subtle if used. No cropped-off limbs, and do not collage "
        "the original photographs into the sheet. Use every loaded <Picture N> only as a reference for who the person is."
    )
    if n_images <= 0:
        return body
    tags = ", ".join(picture_tag(i) for i in range(1, int(n_images) + 1))
    if n_images == 1:
        extra = " %s is the identity reference for this character." % picture_tag(1)
    else:
        extra = " %s are identity references for the same character." % tags
    return body + extra


# ------------------------------------------------------------------ swaps and transfers between two pictures
# Picture 1 = the picture that is kept (the base); the other picture gives the head / face / person / outfit.
_WHO = r"(?:the |her |his |their |this |that )?(?:person|woman|man|girl|guy|lady|boy|model|subject|character|people|one|her|him|them)"
_PIC = r"(?:<\s*picture\s*\d\s*>|@?(?:picture|image|photo|pic|img)\s*\d)"
_SWAP_HEAD = re.compile(
    r"\bhead[- ]?swap\w*|\bswap\w* (?:the |their |her |his )?heads?\b|\breplace\w* (?:the |her |his |their )?head\b|\b(?:switch|swap)\w* (?:the |her |his |their )?(?:(?:the )?" + _PIC + r"'?s? )?head (?:with|for)\b"
    r"|\b(?:put|use|give|place|paste|transfer|copy)\w* (?:the |her |his |their )?(?:" + _PIC + r"'?s? )?head (?:of|from|in|onto|on)\b"
    r"|\bhead (?:of|from) (?:the )?(?:" + _PIC + r"|person|woman|man|girl|guy)"
    r"|\b(?:use|put|give|take|paste|copy)\w* (?:the )?" + _PIC + r"'?s? head\b", re.I)
_SWAP_FACE = re.compile(
    r"\bface[- ]?swap\w*|\bswap\w* (?:the |their |her |his )?faces?\b|\b(?:replace|switch|swap)\w* (?:the |her |his |their )?face (?:with|for)\b"
    r"|\b(?:put|use|give|place|paste|transfer|copy)\w* (?:the |her |his |their )?(?:" + _PIC + r"'?s? )?face (?:of|from|in|onto|on)\b"
    r"|\b(?:with|using) (?:the )?face (?:of|from) (?:the )?(?:" + _PIC + r"|person|woman|man|girl|guy)"
    r"|\buse the identity\b|\bwith the identity (?:of|from)\b"
    r"|\b(?:use|put|give|take|paste|copy)\w* (?:the )?" + _PIC + r"'?s? face\b", re.I)
_SWAP_BODY = re.compile(
    r"\bbody[- ]?swap\w*|\bcharacter[- ]?swap\w*|\bperson[- ]?swap\w*|\bswap\w* (?:the |their )?(?:bodies|body|people|persons|characters?)\b"
    r"|\bswap\w* (?:her|him|them) (?:with|for|out)\b|\breplace\w* " + _WHO + r"(?: in " + _PIC + r")? with\b"
    r"|\b(?:she|he|they) (?:becomes?|turns? into) (?:the )?(?:person|woman|man|girl|guy|one) (?:from|in)\b", re.I)
_OUTFIT = re.compile(
    r"\b(?:outfit|clothes|clothing|dress|costume|wardrobe)[- ]?(?:swap|transfer|change)\w*"
    r"|\b(?:wear\w*|put on|dress\w*(?: (?:her|him|them))? in|change\w* (?:her|his|their|the) (?:outfit|clothes|clothing) to) (?:the |that |this )?(?:same )?"
    r"(?:outfit|clothes|clothing|dress|top|shirt|jacket|garments?|look|costume|uniform|bikini|suit)s? (?:from|in|of|shown in)\b"
    r"|\b(?:transfer|copy|move|take|bring|swap|put|give)\w* (?:the |her |his |their )?(?:outfit|clothes|clothing|dress|garments?|costume)s? (?:from|in|of)\b"
    r"|\bsame (?:outfit|clothes|clothing|dress) as\b|\b(?:" + _PIC + r")'?s? (?:outfit|clothes|clothing|dress)\b", re.I)
_TRANSFER = re.compile(
    r"\b(?:transfer|move|bring|take|copy|carry|drop|put|place|insert|add)\w* " + _WHO + r" (?:from|in|out of) " + _PIC
    + r"|\b(?:transfer|move|bring|copy|carry)\w* (?:him|her|them|it)? ?(?:into|to|onto|over to|in) (?:the )?(?:scene|photo|picture|room|background|" + _PIC + r")"
    + r"|\b(?:into|onto) (?:the scene (?:of|in|from) )?" + _PIC.replace("\\d", "1"), re.I)
# "the woman from <Picture 2> is sat on the seat ...": a person from another picture placed in the scene
_PLACED = re.compile(r"\b(?:person|people|man|men|woman|women|girl|boy|guy|lady|subject|model|character)\s+from\s+" + _PIC
                     + r"\s+(?:is|are|was|now|sits?|sitting|sat|stands?|standing|stood|lies|lying|lay|leans?|leaning|"
                     r"kneels?|kneeling|knelt|crouch\w*|poses?|posing|walks?|walking|goes|appears?)\b", re.I)
SWAP_LEAD_INTENTS = ("head_swap", "face_swap", "body_swap")


# "she has the face and hair of <Picture 2>", "give her the face from Picture 2", "make her look like the woman in
# <Picture 2>": an identity taken from another picture (no swap verb). Face + hair (or head / likeness) = head swap,
# face only = face swap; hair only is left to the hair wording.
_ID_FROM = re.compile(
    r"\b(face|faces|facial features|head|heads|hair|hairstyle|haircut|identity|likeness|features)\b"
    r"((?:\s*(?:,|and|&|\+)\s*(?:her |his |their |the )?(?:face|facial features|head|hair|hairstyle|identity|features))*)"
    r"[^.<]{0,40}?\b(?:of|from|like|as in|in|with)\s+(?:the\s+\w+\s+(?:from|in)\s+)?" + _PIC, re.I)
_LOOKS_LIKE = re.compile(r"\b(?:look|looks|looking)\s+(?:exactly\s+)?like\s+(?:the\s+\w+\s+(?:from|in)\s+)?" + _PIC
                         + r"|\bresembl\w*\s+(?:the\s+\w+\s+(?:from|in)\s+)?" + _PIC, re.I)
# the head / face is not in Picture 1 yet (cropped off, covered, turned away): it is drawn, not replaced
_REVEAL = re.compile(r"\b(?:reveal\w*|uncover\w*|unmask\w*|show\w*|extend\w*|outpaint\w*|zoom\w* out)\b[^.]{0,40}?"
                     r"\b(?:head|face|hair)\b", re.I)


def identity_kind(prompt: str) -> str:
    """'head' (face and hair / head / whole likeness), 'face', 'hair' or '' for an identity taken from Picture N>1."""
    t = prompt or ""
    if _LOOKS_LIKE.search(t):
        return "head"
    words = set()
    for m in _ID_FROM.finditer(t):
        pic = re.search(r"(\d)\s*>?\s*$", m.group(0))
        if pic and pic.group(1) == "1":
            continue                                     # "her face in <Picture 1>" is the base, not a source
        words |= {w.strip().lower() for w in re.findall(r"face|facial features|head|hair|hairstyle|haircut|identity|likeness|features",
                                                       (m.group(1) + " " + (m.group(2) or "")), re.I)}
    if not words:
        return ""
    face = bool(words & {"face", "facial features", "identity", "likeness", "features"})
    hair = bool(words & {"hair", "hairstyle", "haircut"})
    if "head" in words or (face and hair) or words & {"identity", "likeness"}:
        return "head"
    return "face" if face else ("hair" if hair else "")


def is_reveal(prompt: str) -> bool:
    return bool(_REVEAL.search(prompt or ""))


def swap_intent(prompt: str, n_images: int) -> str:
    """head_swap / face_swap / body_swap / clothing_transfer / subject_into_environment for two or more pictures,
    or '' when the prompt asks for none of them."""
    if int(n_images or 0) < 2:
        return ""
    t = prompt or ""
    if _SWAP_HEAD.search(t):
        return "head_swap"
    if _SWAP_FACE.search(t):
        return "face_swap"
    kind = identity_kind(t)                       # no swap verb, but an identity taken from Picture N
    if kind == "head":
        return "head_swap"
    if kind == "face":
        return "face_swap"
    if _OUTFIT.search(t):
        return "clothing_transfer"
    if _SWAP_BODY.search(t):
        return "body_swap"
    if _TRANSFER.search(t) or _PLACED.search(t):
        return "subject_into_environment"
    return ""


def swap_ref(prompt: str, n_images: int, default: int = 2) -> int:
    """The picture that gives the head / person / outfit: the first picture number above 1 named in the prompt."""
    for m in re.finditer(r"(?:<\s*picture\s*(\d)\s*>|@?(?:picture|image|photo|pic|img)\s*(\d))", prompt or "", re.I):
        k = int(m.group(1) or m.group(2))
        if 2 <= k <= max(2, int(n_images or 0)):
            return k
    return default


def classify_intent(prompt: str, roles: list, ref_mode: bool = False) -> str:
    n = len(roles or [])
    if is_before_after_request(prompt):
        return "before_after"
    if is_comic_panel_request(prompt):
        return "comic_panels"
    if is_product_multiview_request(prompt):
        return "product_multiview"
    if is_expression_sheet_request(prompt) and not _has_any(_norm_lower(prompt or ""), ("character sheet", "turnaround", "model sheet", "reference sheet")):
        return "expression_sheet"
    if is_outfit_sheet_request(prompt) and not is_character_sheet_request(prompt):
        return "outfit_sheet"
    if is_character_sheet_request(prompt):
        return "character_sheet"
    if is_sprite_sheet_request(prompt):
        return "sprite_sheet"
    if is_pose_sheet_request(prompt):
        return "pose_sheet"
    if is_collage_request(prompt) and n >= 2:
        return "photo_collage"
    if ref_mode:
        return "compose_references"
    sw = swap_intent(prompt, n)
    if sw:
        return sw
    if n and PLAIN.has_act(prompt):
        return "act_edit"
    task = single_task_intent(prompt, n)
    if task:
        return task
    if n <= 1:
        return "edit_single"
    t = _norm_lower(prompt)
    resolved = infer_roles(prompt, roles, ref_mode=False)
    role_set = set(resolved[1:])  # extras

    if _has_any(t, (
        "wear the", "wearing the", "put on the", "dress in", "dressed in",
        "change his clothes", "change her clothes", "change their clothes",
        "change the outfit", "change his outfit", "change her outfit",
        "in that outfit", "in this outfit", "the dress from", "the shirt from",
        "the clothes from", "the outfit from", "the jacket from",
    )) or ("clothing" in role_set and _has_any(t, ("wear", "wearing", "outfit", "clothes", "dress", "put on"))):
        return "clothing_transfer"
    if _has_any(t, (
        "wear the hat", "add the hat", "add the glasses", "put the necklace",
        "add her jewelry", "add the accessory", "wear the glasses",
    )) or ("accessory" in role_set and _has_any(t, ("add", "wear", "put on", "with the"))):
        return "accessory_add"
    if _has_any(t, (
        "in the style of", "same style as", "in this style", "match the style",
        "art style of", "like the style",
    )) or ("style" in role_set and _has_any(t, ("style", "aesthetic", "look like"))):
        return "style_transfer"
    if _has_any(t, (
        "change the background", "replace the background", "new background",
        "swap the background", "different background", "background from",
    )) or ("background" in role_set and _has_any(t, ("background", "backdrop", "replace the scene"))):
        return "background_replace"
    if _has_any(t, (
        "replace him with", "replace her with", "replace the person",
        "replace the man", "replace the woman", "swap him", "swap her",
        "use the face", "use the identity", "with the person from",
        "replace the subject",
    )):
        return "subject_swap"
    if _has_any(t, (
        "into this", "into the scene", "into the photo", "into the picture",
        "into the room", "in this scene", "in this photo", "in this room",
        "in this environment", "place him", "place her", "place them",
        "put him", "put her", "put them", "add him", "add her",
        "add the person", "add the man", "add the woman", "add the girl",
        "insert him", "insert her", "stand in", "sitting in this",
        "into <picture 1>",
    )) or (
        resolved[0] == "base" and "subject" in role_set and _has_any(t, (
            "put", "place", "add", "insert", "into", "in this", "in the",
        ))
    ):
        return "subject_into_environment"
    if _has_any(t, (
        "put the", "place the", "add the", "insert the", "into the scene",
    )) and ("object" in role_set or global_objectish(t)):
        return "object_insert"
    return "generic_multi"


def global_objectish(t: str) -> bool:
    return _has_any(t, _ROLE_WORDS["object"])


def _ref_list(resolved: list, ref_mode: bool) -> list:
    lines = []
    start = 0 if ref_mode else 1
    for i, role in enumerate(resolved[start:], start=start + 1):
        label = role if role not in ("auto", "base") else "reference"
        lines.append((i, label))
    return lines


def _subject_preserve(tag: str, attrs=None) -> str:
    return APPEARANCE.clause_for(tag, attrs)


def _integration(base: str) -> str:
    return (
        "Match the lighting, perspective, scale and shadows of %s so the subject sits naturally in the scene. "
        "Keep the rest of %s unchanged except for the requested edit."
    ) % (base, base)


def _role_line(n: int, role: str, appearances=None) -> str:
    tag = picture_tag(n)
    if role == "subject":
        return _subject_preserve(tag, APPEARANCE.slot_attrs(appearances, n))
    if role == "clothing":
        return "Use the exact garment in %s — same cut, colours, patterns, fabric and logos." % tag
    if role == "accessory":
        return "Use the exact accessory in %s, matching its design, colours and materials." % tag
    if role == "object":
        return "Use the exact object in %s, keeping its design, colours, materials and logos." % tag
    if role == "style":
        return "Use %s only as a style and look reference (palette, lighting, rendering), not as a second scene to copy wholesale." % tag
    if role == "background":
        return "Use the environment in %s as the background, keeping its layout, lighting and distinctive details." % tag
    return "Use %s as a reference and preserve the exact design and details of what is taken from it." % tag


def _multipanel_appendix(intent: str, n: int, layout=None, appearances=None) -> str:
    sentence = (layout or {}).get("prompt") or (
        "arranged in clearly separated panels, evenly spaced, plain neutral background"
    )
    if intent == "character_sheet" or intent == "outfit_sheet":
        return character_sheet_appendix(n, layout=layout, appearances=appearances)
    if intent == "expression_sheet":
        return (
            "This is a new composition, not an edit or reshoot of any one input photograph. "
            "All input pictures are identity references for the same person. "
            "Create an expression sheet of that person, %s "
            "Keep identity consistent in every panel. Do not collage the original photographs."
            % sentence
        )
    if intent == "product_multiview":
        return (
            "This is a new composition, not an edit of <Picture 1>. "
            "All input pictures are references for the same product. "
            "Create a clean multi-view product sheet, %s "
            "Keep the product identical in every panel (shape, colours, logos and details). "
            "Do not collage the original photographs."
            % sentence
        )
    if intent == "before_after":
        return (
            "This is a new composition, not a crop of one input. "
            "Create a clear before-and-after comparison, %s "
            "Both panels must show the same subject at the same scale."
            % sentence
        )
    if intent == "comic_panels":
        return (
            "This is a new composition. Create a multi-panel comic / storyboard page, %s "
            "Keep characters consistent across panels. Do not collage the original photographs as the panels."
            % sentence
        )
    if intent == "pose_sheet":
        return (
            "This is a new composition, not an edit or reshoot of any one input photograph. "
            "All input pictures are identity references for the same person. Create a pose reference sheet, %s "
            "Every pose is clearly different (standing, walking, sitting, turning, reaching and so on) and natural, "
            "with correct anatomy and weight. Keep the exact same face, hair, skin tone, body shape and proportions "
            "in every pose. Do not collage the original photographs."
            % sentence
        )
    if intent == "sprite_sheet":
        return (
            "This is a new composition. Create a 2D game sprite sheet of the character from the references, %s "
            "Keep the design, colours and proportions identical in every frame; only the pose changes between frames. "
            "Crisp clean edges, no motion blur, no text. Do not collage the original photographs."
            % sentence
        )
    if intent == "photo_collage":
        tags = ", ".join(picture_tag(i) for i in range(1, max(1, int(n)) + 1))
        return (
            "Create a photo collage, %s Use %s as the pictures in the collage, "
            "keeping each picture's content recognisable and not distorted; crop for composition only, "
            "never stretch. Keep people's faces and identities exactly as in their pictures."
            % (sentence, tags)
        )
    return sentence


def _appendix_for(intent: str, resolved: list, ref_mode: bool, skip_preserve: bool, layout=None, appearances=None,
                  prompt: str = "", family: str = "") -> str:
    parts = []
    n = len(resolved)
    base = picture_tag(1) if n else "<Picture 1>"
    extras = _ref_list(resolved, ref_mode=ref_mode)
    ref = picture_tag(swap_ref(prompt, n, next((i for i, r in extras if r == "subject"), extras[0][0] if extras else 2)))

    # Swaps: the wording the BFS swap LoRAs were trained on (Alissonerdx/BFS-Best-Face-Swap guides). It is also the
    # clearest instruction for edit models without those LoRAs, so every edit engine gets it.
    if intent in ("head_swap", "face_swap") and is_reveal(prompt):
        what = "head, face and hair" if intent == "head_swap" else "face"
        return ("%s: start with %s as the base image, keeping its body, clothing, pose, lighting, environment and "
                "background. Reveal the person's head in %s with the %s of the person in %s, strictly preserving "
                "their identity, eye color and nose structure%s. The head turns and tilts the way the shoulders in %s "
                "face, is seen from %s's camera angle, is life-size for the body, and has the skin tone, lighting, "
                "focus and grain of %s, with makeup and expression that suit this casual photo, not %s's studio "
                "makeup or posed smile." % (intent, base, base, what, ref,
                                            " and hair" if intent == "head_swap" else "", base, base, base, ref))
    if intent in ("head_swap", "face_swap") and family == "qwen21_edit":
        return ("head_swap: start with %s as the base image. %s supplies only the head identity and hair. "
                "Remove the head from %s completely and replace it with the head from %s, strictly preserving the hair, "
                "hairline, eye colour and nose structure of %s. The new head must clearly match %s's facial proportions "
                "- brow, cheekbones, nose, lips, jaw and chin - and must not keep %s's facial shape. The new head takes "
                "its skin from %s: the same tone, undertone, texture, pores, freckles, marks, grain, colour cast and "
                "level of detail. Do not copy %s's skin texture, lighting or clothing. The facial expression, eye "
                "direction and head rotation stay exactly as in %s, completely unchanged from %s. Keep the body, "
                "clothing, pose, framing, lighting and background of %s intact."
                % (base, ref, base, ref, ref, ref, base, base, ref, base, base, base))
    if intent == "head_swap":
        if family == "minimax_h3_image":
            return ("head_swap: start with %s as the base image. %s supplies only the head identity and hair. Remove the head from %s "
                    "completely and replace it with the head from %s, strictly preserving the hair, hairline, eye colour and nose "
                    "structure of %s. The new head takes its skin from %s: the same tone, undertone, texture, pores, freckles, marks, "
                    "grain, focus, colour cast and level of detail. Do not copy %s's skin texture, lighting, background or clothing. "
                    "Copy the eye direction, head rotation and micro-expressions from %s. Keep the body, clothing, pose, framing, "
                    "lighting and background of %s intact."
                    % (base, ref, base, ref, ref, base, ref, base, base))
        return ("head_swap: start with %s as the base image, keeping its lighting, environment, and background. "
                "Remove the head from %s completely and replace it with the head from %s, strictly preserving the hair, "
                "eye color, and nose structure of %s. Copy the eye direction, head rotation, and micro-expressions from %s. "
                "Match the skin tone and lighting of %s. Keep the body, clothing, pose, framing, and background of %s "
                "intact." % (base, base, ref, ref, base, base, base))
    if intent == "face_swap":
        if family == "minimax_h3_image":
            return ("face_swap: start with %s as the base image. %s supplies only the facial identity. Replace only the face of the "
                    "person in %s with the face from %s, preserving the identity, facial features, eye colour and nose structure of %s. "
                    "The new face takes its skin from %s: the same tone, undertone, texture, pores, freckles, marks, grain, focus, "
                    "colour cast and level of detail. Do not copy %s's skin texture, lighting, background or clothing. Keep the hair, "
                    "head shape, eye direction, head rotation, expression, body, clothing, pose, lighting and background of %s unchanged."
                    % (base, ref, base, ref, ref, base, ref, base))
        return ("face_swap: start with %s as the base image. Replace only the face of the person in %s with the face from %s, "
                "preserving the identity, facial features, eye color, and nose structure of %s and matching the skin tone. "
                "Keep the hair, head shape, eye direction, head rotation, expression, body, clothing, pose, lighting, and "
                "background of %s unchanged." % (base, base, ref, ref, base))
    if intent == "body_swap":
        return ("body_swap: start with %s as the base image, keeping its lighting, environment, and background. "
                "Replace the person in %s with the person from %s, strictly preserving the face, hair, clothing, body shape "
                "and proportions from %s. Copy the pose, eye direction, head rotation, and micro-expressions from %s, at the "
                "same position and scale in the frame." % (base, base, ref, ref, base))

    if intent in MULTIPANEL_INTENTS:
        return _multipanel_appendix(intent, n, layout=layout, appearances=appearances)

    if intent == "compose_references" or ref_mode:
        parts.append(
            "All input pictures are references only; there is no base image to edit."
        )
        env_slots = [i for i, role in extras if role == "background"]
        if not env_slots:
            # extras may start at 1; roles are 1-based in extras already
            env_slots = [i for i, role in enumerate(resolved, 1) if role == "background"]
        if env_slots:
            env = picture_tag(env_slots[0])
            parts.append(
                "Place all other referenced items and subjects into the environment from %s, "
                "matching its layout, lighting and perspective." % env
            )
            if len(env_slots) > 1:
                others = ", ".join(picture_tag(i) for i in env_slots[1:])
                parts.append("Also draw environment cues from %s." % others)
        else:
            parts.append(
                "Every picture is an item or subject reference; the environment and scene come from the text prompt, not from a reference image."
            )
        parts.append("Preserve each referenced item's exact design and details.")
        for i, role in extras:
            if env_slots and i == env_slots[0] and role == "background":
                continue  # already stated as the environment
            parts.append(_role_line(i, role, appearances))
        return " ".join(parts)

    if intent == "edit_single":
        if skip_preserve:
            return ""
        return "Keep the rest of %s unchanged except for the requested edit." % base

    if intent == "subject_into_environment":
        parts.append("Use %s as the scene to edit." % base)
        # the picture the prompt names, else an explicit/inferred subject slot, else Picture 2
        subj = swap_ref(prompt, n, next((i for i, r in extras if r == "subject"), extras[0][0] if extras else 2))
        parts.append("Bring the person from %s into %s." % (picture_tag(subj), base))
        if not skip_preserve:
            parts.append(_subject_preserve(picture_tag(subj), APPEARANCE.slot_attrs(appearances, subj)))
            parts.append(_integration(base))
        for i, role in extras:
            if i == subj:
                continue
            parts.append(_role_line(i, role, appearances))
        return " ".join(parts)

    if intent == "subject_swap":
        subj = next((i for i, r in extras if r == "subject"), extras[0][0] if extras else 2)
        parts.append("Replace the person in %s with the person in %s." % (base, picture_tag(subj)))
        if not skip_preserve:
            parts.append(_subject_preserve(picture_tag(subj), APPEARANCE.slot_attrs(appearances, subj)))
            parts.append(_integration(base))
        return " ".join(parts)

    if intent == "clothing_transfer":
        cloth = next((i for i, r in extras if r == "clothing"), None) or swap_ref(prompt, n, extras[0][0] if extras else 2)
        parts.append("Dress the person in %s in the exact outfit from %s." % (base, picture_tag(cloth)))
        parts.append(_role_line(cloth, "clothing"))
        parts.append("Take only the clothing from %s, not its person, pose or background." % picture_tag(cloth))
        if not skip_preserve:
            parts.append("Keep the person's identity, face, hair, skin, body shape and pose in %s exactly the same, with the "
                         "outfit fitted naturally to their body, and keep the rest of %s unchanged." % (base, base))
        for i, role in extras:
            if i == cloth:
                continue
            parts.append(_role_line(i, role, appearances))
        return " ".join(parts)

    if intent == "accessory_add":
        acc = next((i for i, r in extras if r == "accessory"), extras[0][0] if extras else 2)
        parts.append("Add the accessory from %s onto the subject in %s." % (picture_tag(acc), base))
        parts.append(_role_line(acc, "accessory"))
        if not skip_preserve:
            parts.append("Keep the rest of %s unchanged." % base)
        return " ".join(parts)

    if intent == "style_transfer":
        st = next((i for i, r in extras if r == "style"), extras[0][0] if extras else 2)
        parts.append(_role_line(st, "style"))
        if not skip_preserve:
            parts.append("Keep the subject's identity and the content of %s, changing only the look." % base)
        return " ".join(parts)

    if intent == "background_replace":
        bg = next((i for i, r in extras if r == "background"), extras[0][0] if extras else 2)
        parts.append("Replace the background of %s with the environment in %s." % (base, picture_tag(bg)))
        if not skip_preserve:
            parts.append(APPEARANCE.keep_subject_fragment(base, APPEARANCE.slot_attrs(appearances, 1)) + ", and match lighting and scale so they sit naturally in the new environment.")
        return " ".join(parts)

    if intent == "object_insert":
        obj = next((i for i, r in extras if r == "object"), extras[0][0] if extras else 2)
        parts.append("Place the object from %s into the scene in %s." % (picture_tag(obj), base))
        parts.append(_role_line(obj, "object"))
        if not skip_preserve:
            parts.append("Match lighting, perspective, scale and shadows of %s, and keep the rest of %s unchanged." % (base, base))
        return " ".join(parts)

    subj_keep = APPEARANCE.keep_subject_fragment(base, APPEARANCE.slot_attrs(appearances, 1))

    if intent == "group_photo":
        tags = [picture_tag(i) for i in range(1, n + 1)]
        parts.append(
            "Combine the people from %s into one natural photograph together, as if taken with one camera "
            "at the same moment: same lighting, colour temperature, perspective and believable relative scale."
            % (", ".join(tags[:-1]) + " and " + tags[-1] if len(tags) > 1 else tags[0])
        )
        if not skip_preserve:
            for i in range(1, n + 1):
                parts.append(_subject_preserve(picture_tag(i), APPEARANCE.slot_attrs(appearances, i)))
        parts.append("Each person appears exactly once; no duplicated or merged people.")
        return " ".join(parts)

    if intent == "background_remove":
        parts.append(
            "Isolate the main subject of %s on a clean, plain, evenly lit background (pure white unless the prompt "
            "names another colour), with crisp natural edges around hair and fine details and a soft contact shadow only."
            % base
        )
        if not skip_preserve:
            parts.append(subj_keep + "; do not change the subject's pose, crop or proportions.")
        return " ".join(parts)

    if intent == "background_change":
        parts.append("Replace only the background of %s with the setting described in the prompt." % base)
        if not skip_preserve:
            parts.append(subj_keep + ", and match lighting direction, colour and scale so they sit naturally in the new setting.")
        return " ".join(parts)

    if intent == "outpaint":
        parts.append(
            "Extend %s beyond its original edges to fill the new frame: keep every original pixel's content "
            "exactly where it is, at the same scale, and continue the scene seamlessly outward with matching "
            "perspective, lighting, texture and grain. Do not stretch, squash or re-crop the original content."
            % base
        )
        return " ".join(parts)

    if intent == "relight":
        parts.append(
            "Change only the lighting and time of day of %s as described: light direction, colour temperature, "
            "shadows, reflections and sky consistent with the new light." % base
        )
        if not skip_preserve:
            parts.append(subj_keep + "; keep the composition, layout and every object in place.")
        return " ".join(parts)

    if intent == "restore":
        parts.append(
            "Restore %s as a faithful high-quality photograph: remove scratches, dust, noise, blur and compression "
            "artifacts, recover natural detail and, if the prompt asks for colour, add realistic period-appropriate colour. "
            "Do not add, remove or redesign anything." % base
        )
        if not skip_preserve:
            parts.append("Keep faces and identities exactly as they are, without beautifying or changing age or features.")
        return " ".join(parts)

    if intent == "headshot":
        parts.append(
            "Create a professional head-and-shoulders portrait of the person in %s: soft flattering studio light, "
            "clean softly blurred or neutral backdrop, natural confident expression, sharp focus on the eyes."
            % base
        )
        if not skip_preserve:
            parts.append(_subject_preserve(base, APPEARANCE.slot_attrs(appearances, 1)))
        return " ".join(parts)

    if intent == "product_shot":
        obj = picture_tag(next((i for i, r in extras if r == "object"), 1))
        parts.append(
            "Photograph the product from %s as a clean commercial product shot: centred, crisp focus, soft studio "
            "lighting with gentle reflections and a natural contact shadow, on a clean background or the setting the prompt names."
            % obj
        )
        parts.append(
            "Keep the product identical: exact shape, proportions, colours, materials, labels, printed text and logos, "
            "with no invented branding."
        )
        return " ".join(parts)

    if intent == "stylize_asset":
        parts.append(
            "Turn the main subject of %s into the requested asset (sticker, emoji, icon, mascot or figurine style): "
            "simplified clean shapes, bold readable silhouette, isolated on a plain background, keeping the subject's "
            "recognisable features, colours and distinctive details." % base
        )
        return " ".join(parts)

    if intent == "restyle":
        parts.append(
            "Re-render %s in the requested style while keeping the same composition, layout, poses and "
            "recognisable identity of every subject; change the rendering, not the content." % base
        )
        return " ".join(parts)

    if intent == "recolor":
        parts.append(
            "Change only the colour of the item the prompt names in %s; keep its shape, material, texture, "
            "shading, logos and printed details, and keep everything else in %s unchanged." % (base, base)
        )
        return " ".join(parts)

    if intent == "remove_object":
        parts.append(
            "Remove only what the prompt names from %s and fill that area naturally with what would be behind it, "
            "matching texture, lighting and perspective, with no smudges or leftover outline." % base
        )
        if not skip_preserve:
            parts.append("Keep everything else in %s unchanged." % base)
        return " ".join(parts)

    # generic_multi / act_edit
    parts.append("Use %s as the image to edit." % base)
    for i, role in extras:
        parts.append(_role_line(i, role, appearances))
    if not skip_preserve:
        parts.append("Keep the rest of %s unchanged except for the requested edit." % base)
    return " ".join(parts)


# edits whose meaning is in the words themselves (the others have their own full instruction: swaps, sheets, restore ...)
PLAIN_EDITS = frozenset({"edit_single", "generic_multi", "remove_object", "background_change", "relight", "recolor", "outpaint",
                         "subject_into_environment", "accessory_add", "object_insert", "act_edit"})


_NEW_PLACE = frozenset({"subject_into_environment", "clothing_transfer", "accessory_add", "object_insert", "generic_multi", "act_edit"})


def _taken_from(user, i):
    """The words for what picture i gives: "the hat" in "the hat from <Picture 2>"."""
    m = re.search(r"((?:[\w'-]+\s+){1,3})(?:from|in|on|of)\s+<picture %d>" % i, user, re.I)
    return m.group(1).strip() if m else ""


def _people_from(user, n):
    return [i for i in range(2, n + 1) if CRAFT.kind(_taken_from(user, i)) == "person"]


def _new_place_notes(said, user, resolved, appearances):
    """Several pictures in a new place: nobody is pasted into the old photo, and each picture gives only what is taken from it."""
    base, people = picture_tag(1), _people_from(user, len(resolved))
    out = [PLAIN.edit_notes(said, base, keep=not people)]
    if people:
        out.append("The person from %s keeps their exact face, hair, body shape%s." % (base, "" if said["named"] or said["wear"] else " and clothes"))
    for i in range(2, len(resolved) + 1):
        role = "subject" if i in people else resolved[i - 1]
        if role == "subject" and i not in people:      # guessed from a person elsewhere in the sentence
            score = _role_score(_taken_from(user, i)) if _taken_from(user, i) else {}
            role = max(score, key=lambda r: score[r]) if any(score.values()) else "object"
        if role == "background":
            return ""
        out.append(_role_line(i, role, appearances))
    if people:
        out.append("Each person appears exactly once.")
    return _norm(" ".join(x for x in out if x))


def build_assist_prompt(user_prompt: str, image_roles=None, n_images: int = 0,
                        ref_mode: bool = False, enabled: bool = True,
                        camera=None, mode: str = "",
                        aspect=None, width=None, height=None, resolution=None,
                        appearances=None, style="", plain=True, family="", stay=False) -> dict:
    """Return a structured result. If disabled or nothing to add, prompt == user prompt.

    `camera` is an optional {category: option_id} map. Camera notes are appended
    after Auto understanding, for Edit, Reference, or T2I.
    `style` "krea_edit" = one plain instruction (that engine was trained on them): a single short note, no keep lists.
    plain=False (Manual): the words are sent as typed, with only the picture notes.
    stay=True (Ideogram's Precise image edit): always a change inside the photo, never read as a new place.
    """
    user = raw = (user_prompt or "").strip()
    n = int(n_images or 0)
    if isinstance(image_roles, list) and n == 0:
        n = len(image_roles)
    # what the words mean (plain.py): slips fixed, the actions / pose / framing / place / clothes they ask for
    said, extra = None, []
    if CRAFT.hands_off(user):
        plain = False
    if enabled and user and plain:
        said = PLAIN.read(user, n, ("ref" if ref_mode else "edit") if n else "t2i")
        user = said["clean"]
        spot = SCENE.new_place(user) if n and not ref_mode and not stay else None
        if spot and spot["image"] == 1:           # "she is sitting in a busy cafe": the old room goes, whatever the engine
            PLAIN.move_to(said, spot)
            said["plural"] = said["plural"] or bool(_people_from(user, n))
    roles_in = normalize_roles(image_roles, n, ref_mode=ref_mode)
    resolved = infer_roles(user, roles_in, ref_mode=ref_mode) if n else []
    if said and said.get("acts") and n > 1 and not re.search(r"<picture [2-9]>", user, re.I):
        resolved = ["base" if i == 0 else "subject" for i in range(len(resolved))]
    camera_mode = (mode or ("ref" if ref_mode else ("edit" if n else "t2i"))).strip().lower()
    if camera_mode in ("image-edit", "image_edit"):
        camera_mode = "edit"
    if camera_mode in ("reference", "ref_mode"):
        camera_mode = "ref"

    skipped = ""
    intent = "none"
    appendix = ""
    layout = None
    if not user:
        skipped = "empty"
        intent = "none"
    elif said and style == "krea_edit":
        intent = classify_intent(user, roles_in, ref_mode=ref_mode) if n else "none"
        appendix = PLAIN.short_note(said) if intent in PLAIN_EDITS else ""
        if intent in PLAIN_EDITS and not appendix:
            extra = CRAFT.wishes(user, 1)
            appendix = extra[0][0] if extra else (CRAFT.placed(user, short=True) if n <= 1 else "")
    elif said and n <= 0:
        # a new picture: what the words imply, what a vague wish looks like, then the shot / light / finish left out
        extra = CRAFT.wishes(user)
        looks = [s for s, _l in extra]
        appendix = " ".join(x for x in [PLAIN.new_notes(said)] + looks + ([] if looks and family != "moss" else [CRAFT.finish(user, family or "generic", camera=bool(camera), looks=bool(looks))]) if x)
        skipped = "" if appendix else "no_images"
    elif not enabled:
        skipped = "off"
        intent = "none" if n <= 0 else ("compose_references" if ref_mode else ("edit_single" if n <= 1 else "generic_multi"))
    elif n <= 0:
        skipped = "no_images"
        intent = "none"
    else:
        intent = classify_intent(user, roles_in, ref_mode=ref_mode)
        auto_ref = intent in MULTIPANEL_INTENTS
        layout = panel_layout(intent, aspect=aspect, width=width, height=height,
                              resolution=resolution, prompt=user) if auto_ref else None
        if auto_ref:
            ref_mode = True
            camera_mode = "ref" if camera_mode == "edit" else camera_mode
            resolved = infer_roles(user, roles_in, ref_mode=True) if n else resolved
        skip = already_has_preservation(user) and intent not in (("compose_references",) + tuple(MULTIPANEL_INTENTS)
                                                                 + SWAP_LEAD_INTENTS + ("clothing_transfer",))
        appendix = _norm(_appendix_for(intent, resolved, ref_mode=ref_mode, skip_preserve=skip, layout=layout,
                                       appearances=appearances, prompt=user, family=family))
        part = PLAIN.borrow(user) if said and n > 1 and not ref_mode and intent in ("generic_multi", "style_transfer", "object_insert",
                                                                              "accessory_add", "subject_swap", "relight", "subject_into_environment", "act_edit") else None
        if part:                         # only the hair / makeup / pose / light comes from the other picture, not the person
            intent, appendix = "part_transfer", part[2]
            resolved = [("%s reference" % part[0]) if i + 1 == part[1] else x for i, x in enumerate(resolved)]
            said["labels"].insert(0, "only the %s from picture %d" % ({"light": "light and colours"}.get(part[0], part[0]), part[1]))
        # the words change the pose, the framing, the place or several things at once: "keep the rest unchanged" would
        # argue with them, so the notes say what follows from the words and keep only what they don't touch
        if said and intent in PLAIN_EDITS and not ref_mode:
            multi = n > 1 and intent not in ("edit_single", "outpaint", "remove_object", "background_change", "relight", "recolor", "act_edit")
            own = intent in ("background_change", "relight", "recolor", "outpaint")       # their own line says more
            if own and not ((said["expr"] or said["hair"] or said["body"]) and intent in ("outpaint", "relight")) and not (said["actions"] or said["pose"] or said["facing"] or said["wear"] or (said["frame"] and not (intent == "outpaint" and said["frame"] == "wide")) or said["removed"]):
                notes = ""
            else:
                notes = PLAIN.edit_notes(said, picture_tag(1), keep=not multi and not skip)
            if notes and multi:
                appendix = _norm(" ".join([notes] + [appendix]))
            elif notes:
                extra = [_role_line(i, r, appearances) for i, r in _ref_list(resolved, False)] if n > 1 else []
                appendix = _norm(" ".join([notes] + extra))
            elif intent in ("relight", "outpaint") and (said["expr"] or said["hair"] or said["body"]):
                # "make it night and make her smile": "change ONLY the lighting" would forbid the smile
                appendix = ("The new light reaches everything in the picture. " if intent == "relight" else "") + \
                    "Make every change the words ask for and keep the rest of <Picture 1> the same."
        moved = _new_place_notes(said, user, resolved, appearances) if said and n > 1 and said.get("new_place") and intent in _NEW_PLACE else ""
        if moved:
            appendix = moved
        elif said and said["light"] and intent == "subject_into_environment" and re.search(r"\b(?:make|turn|change|set)\b[^.]*\b(?:night|day|sunset|sunrise|dusk|dawn|morning|evening|dark|raining|snowing|foggy)\b", user, re.I):
            # "put her next to him and make it night": matching the old light would argue with it
            appendix = appendix.replace("Match the lighting, perspective", "Match the perspective").replace(
                "Keep the rest of <Picture 1> unchanged except for the requested edit.", "The new light falls on everyone and everything. Keep the rest of <Picture 1> the same.")
        if said and intent in PLAIN_EDITS and not ref_mode:
            extra = CRAFT.wishes(user)
            if extra and intent == "edit_single":       # a wish is about the whole picture: "the rest unchanged" would argue with it
                appendix = re.sub(r"Keep the rest of (<Picture 1>) unchanged except for the requested edit\.",
                                  r"Everything else in \1, including every person and object, stays the same.", appendix)
            scene = CRAFT.whole_scene(user) if intent == "edit_single" and n <= 1 and not extra else ""
            if scene and "unchanged except for the requested edit" in appendix:
                appendix = scene
            own = [s for s, _l in extra] + ([CRAFT.placed(user)] if n <= 1 else [])
            appendix = _norm(" ".join(x for x in own + [appendix] if x))
        if appendix and appendix.lower() in user.lower():
            appendix = ""
            skip = True
        skipped = "already_present" if skip and not appendix else ""

    auto_ref = intent in MULTIPANEL_INTENTS
    if auto_ref and layout is None:
        layout = panel_layout(intent, aspect=aspect, width=width, height=height,
                              resolution=resolution, prompt=user)
    if appendix and intent in SWAP_LEAD_INTENTS:
        body = appendix + "\n\n" + user.rstrip()        # the swap instruction first, the user's own words after
    else:
        body = user if not appendix else (user.rstrip() + "\n\n" + appendix)
        if said and n <= 0 and appendix:          # a new picture reads best as one flowing paragraph
            u = user.rstrip()
            body = u[:1].upper() + u[1:] + ("" if u.endswith((".", "!", "?", '."')) else ".") + " " + appendix
    cam = CAMERA.apply_camera(body, camera, mode=camera_mode)
    final = cam["prompt"]
    return {
        "enabled": bool(enabled) and n > 0 and bool(user),
        "prompt": final,
        "prompt_user": raw,
        "read": ((said or {}).get("labels") or []) + [l for _s, l in extra],
        "appended": appendix,
        "intent": intent,
        "roles": resolved,
        "roles_in": roles_in,
        "ref_mode": bool(ref_mode) or auto_ref,
        "auto_ref": bool(auto_ref),
        "suggested_aspect": "",
        "suggested_mp": None,
        "suggested_resolution": "",
        "layout": layout,
        "layout_hint": (layout or {}).get("hint") or "",
        "skipped": skipped,
        "camera": cam["selections"],
        "camera_block": cam["appended"],
        "camera_chips": cam["chips"],
        "appearances": appearances or [],
    }


def pe_system_addon(assist_info: dict) -> str:
    """Extra PE system (and task-prefix) rules so enhancement keeps the same guarantees."""
    info = assist_info or {}
    if not info.get("enabled"):
        return ""
    roles = info.get("roles") or []
    intent = info.get("intent") or ""
    ref_mode = bool(info.get("ref_mode")) or intent in MULTIPANEL_INTENTS
    layout = info.get("layout") or {}
    lines = [
        "Auto-understanding constraints (honor these in expanded_caption; do not drop or weaken them):",
        "- Refer to input images with the official tags <Picture 1>, <Picture 2>, and so on. Those tags name image slots.",
        "- <Subject N> is not a picture-slot name. Only use <Subject N> if you first define it in natural language as an element grounded in a named <Picture N> (for example: 'The woman in <Picture 2> is <Subject 1>.').",
    ]
    if intent in MULTIPANEL_INTENTS:
        kind = intent.replace("_", " ")
        layout_bit = layout.get("prompt") or ""
        hint = layout.get("hint") or ""
        lines.append(
            "- The user asked for a %s. This is a new composition, not an edit of <Picture 1>, "
            "and must use the canvas aspect the user chose (do not change or ignore the width and height). "
            "Every input picture is a reference; do not rotate or collage the original photographs."
            % kind
        )
        if hint:
            lines.append("- Panel layout (adapt the subject so it is not cropped or squashed): %s." % hint)
        if layout_bit:
            lines.append("- Layout instruction to honor in the caption: %s" % layout_bit)
    if ref_mode:
        lines.append(
            "- Reference mode is on: every input picture is a reference only. There is no base image to edit. "
            "The user is describing a new scene to compose from the references. Do not treat <Picture 1> as a canvas that must be preserved wholesale."
        )
        env_slots = [i for i, role in enumerate(roles, 1) if role == "background"]
        if env_slots:
            lines.append(
                "- Environment reference: %s supplies the setting. Place all other referenced items and subjects into that environment, matching its layout, lighting and perspective."
                % ", ".join(picture_tag(i) for i in env_slots)
            )
        else:
            lines.append(
                "- No picture is an environment reference unless the user tagged it Background or the prompt explicitly links that picture to environment/background/scene/setting/location/place/room/backdrop words. Otherwise the environment comes from the text prompt."
            )
    else:
        lines.append(
            "- Edit mode: <Picture 1> is the base/focal image (the scene or target being edited). Pictures 2 and after are linked references."
        )
    if roles:
        bits = []
        for i, role in enumerate(roles, 1):
            label = "base/focal image" if (role == "base" and not ref_mode and i == 1) else (
                role if role not in ("auto", "base") else "reference"
            )
            bits.append("%s is the %s" % (picture_tag(i), label))
        lines.append("- Slot roles: " + "; ".join(bits) + ".")
    if intent:
        lines.append("- Classified intent: %s." % intent.replace("_", " ") + " Keep that intent.")
    lines.append(
        "- Never invent or describe attributes that are not visible in a referenced picture. "
        "If a subject is unclothed or only minimally clothed, do not mention clothing, fabric, patterns or logos; "
        "preserve body, skin, face and hair as shown instead. Mention accessories or tattoos only when they are visible."
    )
    appear = info.get("appearances")
    pe_slots = []
    for i, role in enumerate(roles, 1):
        attrs_i = APPEARANCE.slot_attrs(appear, i)
        if role == "subject" or (attrs_i and attrs_i.get("people_count", 0) >= 1 and role not in ("clothing", "accessory", "object", "style", "background")):
            pe_slots.append(i)
    if not pe_slots and appear:
        for i in range(1, 17):
            if APPEARANCE.slot_attrs(appear, i):
                pe_slots.append(i)
    for i in pe_slots:
        lines.append("- " + APPEARANCE.clause_for(picture_tag(i), APPEARANCE.slot_attrs(appear, i)))
    if not ref_mode:
        lines.append(
            "- Match lighting, perspective, scale and shadows of <Picture 1> when integrating references. "
            + ("Everything the user asks for changes (pose, framing, place and clothes included); keep the rest of <Picture 1>."
               if info.get("read") else
               "Keep the rest of <Picture 1> unchanged except for the requested edit and its necessary consequences.")
        )
    else:
        lines.append("- Preserve each referenced item's exact design and details in the new scene.")
    if info.get("appended"):
        lines.append("- The user's prompt already includes Auto-understanding notes; keep those guarantees in the expanded caption.")
    cam_note = CAMERA.pe_camera_addon(info.get("camera") or info.get("camera_selections"), mode=("ref" if ref_mode else "edit"))
    if cam_note:
        lines.append("- " + cam_note)
    return "\n".join(lines)


def pe_task_prefix(assist_info: dict) -> str:
    """Short prefix for the PE task prompt (especially Fast, which otherwise says Picture 1 is being edited)."""
    if not (assist_info or {}).get("enabled"):
        return ""
    if assist_info.get("ref_mode") or assist_info.get("intent") in MULTIPANEL_INTENTS:
        if assist_info.get("intent") in MULTIPANEL_INTENTS:
            layout = assist_info.get("layout") or {}
            hint = layout.get("hint") or ""
            sentence = layout.get("prompt") or ""
            kind = str(assist_info.get("intent") or "multi-panel").replace("_", " ")
            bits = [
                "%s override: all input pictures are references only; none is the base image to edit." % kind.capitalize(),
                "Compose a new multi-panel image on the user's chosen canvas (do not change the aspect ratio).",
            ]
            if hint:
                bits.append("Layout: %s." % hint)
            if sentence:
                bits.append(sentence)
            bits.append("Ignore any later line that says Picture 1 is the image being edited.")
            return " ".join(bits)
        return (
            "Reference mode override: all input pictures are references only; none is the base image to edit. "
            "The user describes a new scene. Compose the referenced people, clothes, objects and styles into that scene. "
            "Ignore any later line that says Picture 1 is the image being edited."
        )
    return (
        "Edit mode: <Picture 1> is the image being edited; later pictures are references. "
        "Honor the Auto-understanding constraints in the system prompt."
    )


def pe_task_addon(assist_info, **_kwargs):
    return pe_task_prefix(assist_info if isinstance(assist_info, dict) else {})


def swap_note(intent: str, prompt: str, n_images: int, family: str = "minimax_h3_image") -> str:
    """The swap wording for one head / face swap, for when Auto understanding is off."""
    resolved = ["base"] + ["subject"] * max(1, int(n_images or 2) - 1)
    return _appendix_for(intent, resolved, False, False, prompt=prompt, family=family)


def facts_only(assist_info):
    """What the Prompt Enhancer may know when it writes alone (Automatic): how many pictures there are, the jobs YOU gave
    them and whether they're references. None of the enricher's own reading, so the two can't pull in different directions."""
    info = assist_info or {}
    return dict(info, intent="", layout=None, appended="", appearances=[], roles=info.get("roles_in") or [], read=["as asked"])
