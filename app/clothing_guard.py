"""Keep the subject's clothing when an edit isn't about clothing.

Some edits (and some LoRAs) tend to strip or change clothes even when the prompt only asks to turn, pose, light,
or resize something. When the user's own words don't mention clothing, the app adds one short instruction to keep
it, and, for engines that use a negative prompt, a few negative words. When the prompt IS about clothing (remove,
take off, change the outfit, "wearing ...", nude ...), nothing is added, so it never fights what was asked.
"""
from __future__ import annotations

import re

# the prompt is about clothing / undressing: leave it alone
_ABOUT_CLOTHES = re.compile(
    r"\b(remov\w*|take (?:off|away)|taking off|took off|without (?:her|his|their|the|a|any)?\s*\w*|undress\w*|strip\w*|"
    r"naked|nude|nudity|topless|bottomless|unclothed|bare[- ]?(?:chest\w*|breast\w*|skin|body)|"
    r"no (?:clothes|clothing|top|bra|shirt|dress|panties|underwear)|(?:change|swap|replace|switch) (?:her|his|their|the) "
    r"(?:outfit|clothes|clothing|dress|top|shirt|bra|bikini|lingerie|pants|skirt|jacket)|dress (?:her|him|them) (?:in|up)|"
    r"(?:put|puts) (?:her|him|them) in|wear\w*|outfit|costume|lingerie|swimsuit|bikini|bra|panties|underwear|"
    r"unbutton\w*|unzip\w*|pull\w* (?:down|up|off|aside) (?:her|his|their|the)\b)", re.I)
# a garment is described (text to image): keep the person dressed in it
_GARMENT = re.compile(
    r"\b(dress|shirt|t-shirt|blouse|top|jacket|coat|hoodie|sweater|jumper|jeans|trousers|pants|shorts|skirt|suit|"
    r"uniform|gown|robe|corset|leggings|tank top|crop top|bodysuit|jumpsuit|overalls|cardigan|vest)\b", re.I)

NEG_WORDS = "nude, naked, topless, undressed, missing clothing, exposed body"
# a person brought in from another picture ("the woman from <Picture 2>")
_FROM_PIC = re.compile(r"\b(?:person|people|man|men|woman|women|girl|boy|guy|lady|he|she|her|him|them|they|"
                       r"subject|model)\s+(?:from|in)\s+<?\s*picture\s*([2-9])\s*>?", re.I)
# a face / head / hair / identity TAKEN from another picture ("she has the face and hair of <Picture 2>"): the person
# stays the one in Picture 1 (with Picture 1's clothes); only their identity comes from Picture N
_LOOKS_LIKE_PIC = re.compile(r"\b(?:look|looks|looking)\s+(?:exactly\s+)?like\s+(?:the\s+\w+\s+(?:from|in)\s+)?<?\s*picture\s*([2-9])"
                             r"|\bresembl\w*\s+(?:the\s+\w+\s+(?:from|in)\s+)?<?\s*picture\s*([2-9])", re.I)
_REVEAL = re.compile(r"\b(?:reveal\w*|uncover\w*|unmask\w*|show\w*|extend\w*|outpaint\w*|zoom\w* out)\b", re.I)
_IDENTITY_FROM = re.compile(r"\b(?:face|faces|facial|head|heads|hair|hairstyle|identity|features|likeness)\b[^.<]{0,60}?"
                            r"\b(?:of|from|like|as in|in|with)\s+(?:the\s+\w+\s+(?:from|in)\s+)?<?\s*picture\s*([2-9])\s*>?", re.I)


def identity_source(text):
    """'2' when the instruction takes a face / hair / identity from <Picture 2>, else None."""
    m = _IDENTITY_FROM.search(text or "")
    if m:
        return m.group(1)
    m = _LOOKS_LIKE_PIC.search(text or "")
    return (m.group(1) or m.group(2)) if m else None


def _pron(text):
    t = " " + (text or "").lower() + " "
    if any(w in t for w in (" he ", " his ", " him ", " man ", " guy ", " boy ")) and not any(w in t for w in (" she ", " her ", " woman ")):
        return "his", "he"
    if any(w in t for w in (" they ", " their ", " them ")) and not any(w in t for w in (" she ", " her ", " he ", " his ")):
        return "their", "they"
    return "her", "she"


def identity_clause(user_prompt, mode, style=""):
    """A face taken from another picture comes out looking pasted in (that photo's studio light, makeup and straight-on
    angle). One short line: identity only, drawn as part of Picture 1. Kept short: long add-ons dilute the request."""
    n = identity_source(user_prompt)
    if mode != "edit" or not n:
        return ""
    pos, _sub = _pron(user_prompt)
    if style == "plain":
        return "Match the face to %s body's skin tone and this photo's light, angle and grain." % pos
    hair_only = bool(re.search(r"\bhair", user_prompt or "", re.I)) and not re.search(
        r"\b(face|facial|head|identity|likeness|features|look\w* like|resembl)", user_prompt or "", re.I)
    if hair_only:
        return "Take only the hairstyle from <Picture %s>, lit like the rest of <Picture 1>." % n
    what = "facial features and hair" if re.search(r"\bhair", user_prompt or "", re.I) else "facial features"
    return ("Take only the %s from <Picture %s>, not its lighting, makeup or pose: same skin tone and light as %s body "
            "in <Picture 1>, seen from <Picture 1>'s camera angle, life-size on %s neck." % (what, n, pos, pos))


# anything worn: in an EDIT, a prompt that names one is about clothing (add a jacket, put a hat on her, give her a
# scarf), so "keep the clothing the same" would fight it
_WEARABLE = re.compile(
    r"\b(dress(?:es)?|shirt|t-shirt|tee|blouse|tops?(?! of\b)|jacket|coat|blazer|hoodie|sweater|jumper|cardigan|vest|jeans|trousers|"
    r"pants|shorts|skirt|suit|uniform|gown|robe|corset|leggings|tights|stockings|socks|jumpsuit|bodysuit|overalls|apron|"
    r"bikini|swimsuit|lingerie|bra|panties|underwear|hat|cap|beanie|hood|scarf|gloves?|mittens|shoes?|boots?|heels|"
    r"sneakers|trainers|sandals|slippers|belt|tie|bow tie|glasses|sunglasses|goggles|necklace|earrings?|bracelet|"
    r"rings?|jewel(?:le)?ry|wrist ?watch|bag|handbag|backpack|veil|crown|tiara|headband|mask|helmet|armou?r|cape|cloak|"
    r"costume|outfit|clothes|clothing|garments?|sleeves?|collar|pocket|zip(?:per)?|buttons?)\b", re.I)


def _edit_about_clothes(text):
    return about_clothes(text) or bool(_WEARABLE.search(text or ""))

# headwear that covers the WHOLE head: the hair must disappear inside it (models tend to leave hair poking out)
_FULL_HEAD = re.compile(
    r"\b(full[- ]?(?:face|head)\s+mask|(?:superhero|spider[- ]?man|spiderman|batman|deadpool|venom|ninja|luchador|"
    r"wrestling|ski|gimp|latex|rubber|mascot|horse|animal)\s+(?:mask|hood|head)|balaclava|helmet|motorcycle helmet|"
    r"space helmet|knight'?s? helm|gas mask|hazmat hood|full[- ]head|head[- ]?to[- ]?toe (?:suit|costume)|"
    r"(?:suit|costume|outfit) (?:and|with) (?:a |the )?(?:full )?(?:mask|hood|helmet)|hood up|hooded mask)\b", re.I)
# small coverings where hair normally shows: leave alone
_PARTIAL = re.compile(r"\b(eye mask|half[- ]?mask|domino mask|masquerade mask|face mask|surgical mask|sleep mask|"
                      r"mouth mask|bandana|cap|beanie|hat|headband|visor)\b", re.I)


def headgear_clause(user_prompt, mode, style=""):
    """One line so a full mask / helmet hides the hair, or '' when the prompt adds no full-head covering."""
    t = user_prompt or ""
    if not _FULL_HEAD.search(t) or (_PARTIAL.search(t) and not re.search(r"full|helmet|balaclava|whole head", t, re.I)):
        return ""
    if style == "plain":
        return "It covers the whole head: no hair shows outside it."
    who = "the person in <Picture 1>" if mode == "edit" else "the person"
    return ("The mask / headwear covers the whole head of %s: all of the hair is hidden inside it, "
            "with no hair, ears or skin showing around its edges." % who)


def apply_headgear(prompt_sent, user_prompt, mode, style=""):
    c = headgear_clause(user_prompt, mode, style)
    if not c or "covers the whole head" in (prompt_sent or "").lower():
        return prompt_sent, False
    return (prompt_sent or "").strip().rstrip(" .") + ". " + c, True


def about_clothes(text):
    return bool(_ABOUT_CLOTHES.search(text or ""))


def clause(user_prompt, mode, style=""):
    """The sentence to add (or '' when none is needed). mode: 'edit' or 't2i'. style 'plain' = one short line."""
    t = user_prompt or ""
    if not t.strip() or about_clothes(t):
        return ""
    if mode == "edit" and removes_person(t):
        return ""              # "keep their clothing" would tell the model the person stays
    if mode == "edit" and _WEARABLE.search(t):
        return ""
    if mode == "edit":
        if style == "plain":           # Krea 2 Edit: trained on one short instruction
            return "Keep their clothing exactly the same."
        # "the woman from <Picture 2> is sat on the seat": the person (and their clothes) come from that picture
        if _REVEAL.search(t):
            return ("Keep the clothing of the person in <Picture 1> the same." if identity_source(t) else "")
        src = _FROM_PIC.search(t)
        if src and identity_source(t):
            src = None          # only a face / hair comes from Picture N: the clothes are still Picture 1's
        where = ("from <Picture %s>" % src.group(1)) if src else "in <Picture 1>"
        return ("Keep the clothing of the person %s exactly the same: same garments, same coverage, "
                "same colours and fit." % where)
    if _GARMENT.search(t):              # a new picture that describes clothes
        return "The person stays fully dressed in the clothing described."
    return ""


UNDRESSED_PLAIN = "Keep them exactly as undressed as they are; add no clothing."
UNDRESSED = ("The person in <Picture 1> has no clothes on: keep them exactly as undressed as they are, and add no "
             "clothing, underwear or covering anywhere.")


def apply(prompt_sent, user_prompt, mode, style="", undressed=False):
    """undressed: NudeNet saw an undressed person in Picture 1 (nudity.py) - then never ask to keep their clothing."""
    if undressed and mode == "edit":
        if about_clothes(user_prompt or ""):       # the prompt is about dressing / clothes: it decides
            return prompt_sent, False
        c = UNDRESSED_PLAIN if style == "plain" else UNDRESSED
        if c.lower()[:30] in (prompt_sent or "").lower():
            return prompt_sent, False
        return (prompt_sent or "").strip().rstrip(" .") + ". " + c, True
    c = clause(user_prompt, mode, style)
    if not c or c.split(":")[0].lower() in (prompt_sent or "").lower():
        return prompt_sent, False
    return (prompt_sent or "").strip().rstrip(" .") + ". " + c, True


def negative(neg, user_prompt, mode):
    """Negative words for engines that use one (CFG above 1)."""
    if not clause(user_prompt, mode) and not (mode == "edit" and not _edit_about_clothes(user_prompt) and (user_prompt or "").strip()):
        return neg
    base = (neg or "").strip().rstrip(",")
    if "topless" in base.lower():
        return neg
    return (base + ", " if base else "") + NEG_WORDS


# ------------------------------------------------------------------ keep the original image quality (edits)
# An edit should look like the same photograph: same quality, sharpness, grain, skin and fabric texture, colours and
# light, with only the asked change. Left out where the prompt asks to change exactly those things.
_STYLE = re.compile(
    r"\b(anime|cartoon|manga|comic|illustration|illustrated|painting|painted|watercolou?r|oil paint\w*|sketch\w*|"
    r"drawing|pixel art|3d render|render(?:ed)? in|claymation|lego|ghibli|pixar|black and white|b&w|monochrome|sepia|"
    r"in the style of|style of|restyle\w*|styli[sz]\w*|polaroid|film look|vhs|cyberpunk style|line art|"
    r"iphone|cell ?phone|phone photo|amateur|homemade|analog(?:ue)? video|home video|camcorder|"
    r"night vision|security cam(?:era)?|hyperreal(?:istic)?|photoreal(?:istic)?|stop motion)\b", re.I)
_LIGHT = re.compile(
    r"\b(relight\w*|lighting|lights?|lit|sunset|sunrise|golden hour|night\w*|dusk|dawn|neon|shadows?|darker|brighter|"
    r"darken\w*|brighten\w*|exposure|flash|backlit|backlight\w*|candle\w*|moonlight|daylight|overcast|"
    r"colou?r grad\w*|warmer|cooler|time of day)\b", re.I)
_QUALITY = re.compile(
    r"\b(sharpen\w*|sharper|upscal\w*|enhanc\w*|restor\w*|denois\w*|de-?noise|deblur\w*|blur\w*|grain\w*|noisy|"
    r"resolution|hd|4k|8k|detail\w*|smooth\w*|retouch\w*|airbrush\w*|jpeg|compress\w*|remaster\w*|"
    r"(?:image|picture|photo) quality|low quality|high quality|soft focus|out of focus|bokeh)\b", re.I)
QUALITY_NEG = "blurry, low quality, oversmoothed, plastic skin, waxy skin, jpeg artifacts"
# "keep / maintain / preserve the original quality / lighting / texture" asks to KEEP, not to change: taken out first
_KEEP_PHRASE = re.compile(
    r"\b(?:keep\w*|maintain\w*|preserv\w*|retain\w*|same|match\w*|don'?t change|do not change|without changing)\b"
    r"[^.,;]{0,40}?\b(?:quality|lighting|light|texture|grain|sharpness|detail\w*|resolution|colou?rs?|exposure)\b(?:\s+as\s+(?:the\s+)?original)?", re.I)


def _asks(text):
    return _KEEP_PHRASE.sub(" ", text or "")


def quality_clause(user_prompt, mode, style=""):
    """One short line that keeps the original picture's quality / texture / light in an edit, or ''.
    Kept short on purpose: long added text dilutes the instruction itself on models that follow every word (H3)."""
    t = (user_prompt or "").strip()
    if mode != "edit" or not t or _STYLE.search(t):
        return ""
    asked = _asks(t)
    keep_q, keep_l = not _QUALITY.search(asked), not _LIGHT.search(asked)
    if not keep_q and not keep_l:
        return ""
    # when the edit is about clothing, "fabric" texture would pull against it
    tex = "texture" if (about_clothes(t) or _WEARABLE.search(t)) else "skin and fabric texture"
    what = ", ".join(([] if not keep_q else ["image quality", "sharpness", "grain", tex, "colours"])
                     + ([] if not keep_l else ["lighting"]))
    what = what.rsplit(", ", 1)[0] + " and " + what.rsplit(", ", 1)[1] if ", " in what else what
    if style == "plain":           # Krea 2 Edit / plain-prompt engines
        return "Keep the original photo's %s." % what
    return "Keep the original %s of <Picture 1>." % what


_WHOLE_OUTFIT = re.compile(r"\b(all (?:of )?(?:her|his|their|the) cloth\w*|everything|whole outfit|entire outfit|all garments|"
                           r"naked|nude|undress\w*|strip\w*|outfit|clothes|clothing|costume|wardrobe)\b", re.I)


def only_garment_clause(user_prompt, mode, style=""):
    """When an edit names one garment ("make her jacket red", "remove her hat"), the others must not change too.
    '' when the prompt is about the whole outfit, names no garment, or isn't an edit."""
    t = (user_prompt or "").strip()
    if mode != "edit" or not t or not _WEARABLE.search(t) or _WHOLE_OUTFIT.search(t):
        return ""
    item = named_item(t) or "item of clothing named"
    if style == "plain":
        return "Change only the %s; their other clothing stays exactly the same." % item
    return ("Change only the %s; every other or similar piece of clothing on the person in <Picture 1>, including anything "
            "under or over it, stays exactly the same." % item)


def apply_only_garment(prompt_sent, user_prompt, mode, style=""):
    c = only_garment_clause(user_prompt, mode, style)
    if not c or "other clothing stays" in (prompt_sent or "").lower() or "other piece of clothing" in (prompt_sent or "").lower():
        return prompt_sent, False
    return (prompt_sent or "").strip().rstrip(" .") + ". " + c, True


def apply_quality(prompt_sent, user_prompt, mode, style=""):
    c = quality_clause(user_prompt, mode, style)
    low = (prompt_sent or "").lower()
    out, added = prompt_sent, False
    if c and not ("same photograph" in low or "original photo's" in low or "keep the original image quality" in low):
        out, added = (prompt_sent or "").strip().rstrip(" .") + ". " + c, True
    ic = identity_clause(user_prompt, mode, style)
    low_out = (out or "").lower()
    if ic and not any(k in low_out for k in ("take only the", "match the face to", "head_swap:", "face_swap:")):
        out, added = (out or "").strip().rstrip(" .") + ". " + ic, True
    return out, added


def negative_quality(neg, user_prompt, mode):
    """Negative words for engines that use one, when the edit keeps the original quality."""
    if not quality_clause(user_prompt, mode) or _QUALITY.search(_asks(user_prompt)):
        return neg
    base = (neg or "").strip().rstrip(",")
    if "oversmoothed" in base.lower():
        return neg
    return (base + ", " if base else "") + QUALITY_NEG



# ------------------------------------------------------------------ Auto: which helpers suit this instruction
# In Auto the app decides per instruction instead of the Settings ticks (Manual keeps the ticks exactly).
#   remove / erase   -> nothing extra: the instruction alone is clearest; keep-lines make removals hesitate
#   face / expression -> no "keep face" line (it would fight the change)
#   everything else  -> all helpers on; each one still steps aside by itself where it doesn't fit
#                       (clothing prompts, light / quality / style changes, swaps)
_REMOVE_EDIT = re.compile(
    r"\b(remov\w*|eras\w*|delet\w*|get rid of|take (?:off|out|away)|taking (?:off|out)|clean (?:up|out)|"
    r"without (?:the|her|his|their|any)|no longer (?:has|wearing))\b", re.I)
_FACE_EDIT = re.compile(
    r"\b(smil\w*|expression|frown\w*|laugh\w*|wink\w*|pout\w*|makeup|make-up|lipstick|eyeliner|mascara|"
    r"eyes? (?:open|closed|shut)|close (?:her|his|their) eyes|open (?:her|his|their) mouth|blush\w*|eyebrows?|"
    r"face|facial|head[- ]?swap\w*|face[- ]?swap\w*|older|younger|age\w*|"
    r"masks?|helmets?|cowls?|balaclavas?|visors?|iron[- ]?man|spider[- ]?man|spiderman|deadpool|venom|"
    r"storm[- ]?trooper|mandalorian|astronaut)\b", re.I)


def auto_guards(user_prompt, n_images=0):
    t = user_prompt or ""
    if _REMOVE_EDIT.search(t):
        # a removal gets one short line that scopes it (only what is named goes; everything else, including
        # anything else being worn, stays), and none of the longer keep-lines
        return {"keep_clothing": False, "only_garment": False, "keep_quality": False, "keep_face": False,
                "only_target": True, "why": "removal"}
    return {"keep_clothing": True, "only_garment": True, "keep_quality": True, "only_target": False,
            "keep_face": not _FACE_EDIT.search(t), "why": "face edit" if _FACE_EDIT.search(t) else "edit"}


_ITEM = re.compile(r"\b(?:(?:her|his|their|the|this|that|a|an|its)\s+)?((?:[a-z][\w-]*\s+){0,2}?"
                   + _WEARABLE.pattern[2:-2] + r")\b", re.I)
_NOT_ITEM_WORDS = {"remove", "removes", "removed", "removing", "take", "off", "make", "change", "turn", "give", "put",
                   "add", "only", "just", "please", "erase", "delete", "get", "rid", "of", "and", "with", "her", "his",
                   "their", "the", "this", "that", "a", "an", "to", "from", "on", "in"}


def named_item(user_prompt):
    """The garment the prompt names, with up to two describing words ('denim jacket', 'red scarf'), or ''."""
    m = _ITEM.search(user_prompt or "")
    if not m:
        return ""
    # "the man's gray hoodie" must not become "s gray hoodie": drop the possessive leftover
    words = [w for w in m.group(1).split() if w.lower() not in _NOT_ITEM_WORDS and w.lower() not in ("s", "'s", "’s")]
    return " ".join(words).strip().lower()


_PERSON_NOUN = re.compile(r"\b(person|people|man|men|woman|women|girl|girls|boy|boys|guy|guys|lady|ladies|child|"
                          r"children|kid|kids|baby|subject|figure|character|everyone|everybody|someone|somebody|"
                          r"individual|human|humans|couple)\b", re.I)
_PRONOUN_ONLY = re.compile(r"\b(remov\w*|eras\w*|delet\w*|get rid of|take out)\s+(him|her|them)\s*(?:from\b|[.!]?\s*$)", re.I)


def removes_person(user_prompt):
    """'Remove the person from <Picture 1>' / 'erase the man' / 'remove her' -> True; 'remove her jacket',
    'remove the man's hat', 'remove the tattoo from her arm' -> False (something on the person goes, not them)."""
    t = user_prompt or ""
    if not _REMOVE_EDIT.search(t) or named_item(t):
        return False
    return bool(_PERSON_NOUN.search(t) or _PRONOUN_ONLY.search(t))


def removal_clause(user_prompt, mode, style=""):
    """For a removal: only the named thing goes; everything else stays (other objects, and anything else worn)."""
    t = (user_prompt or "").strip()
    if mode != "edit" or not t or not _REMOVE_EDIT.search(t):
        return ""
    if removes_person(t):
        # the WHOLE person goes: "including anything they are wearing stays" told the model to keep them (2026-11-20)
        if style == "plain":
            return "Remove the named person or people completely, clothes and all, and show what is behind them; everything else stays the same."
        return ("Remove the named person or people completely, clothes and all, and show what was behind them. Everything else in "
                "<Picture 1> stays exactly as it is.")
    item = named_item(t)
    if item:
        if style == "plain":
            return ("Remove only the %s; every other item of clothing, including anything under or over it, stays exactly "
                    "the same." % item)
        return ("Remove only the %s; do not remove or change any other or similar item of clothing, including anything "
                "worn under or over it. Everything else in <Picture 1> stays exactly as it is." % item)
    if style == "plain":
        return "Remove only that; everything else, including anything they are wearing, stays exactly the same."
    return ("Remove only what is named; everything else in <Picture 1>, including anything the person is wearing, "
            "stays exactly as it is.")


def apply_removal(prompt_sent, user_prompt, mode, style=""):
    c = removal_clause(user_prompt, mode, style)
    if not c or "remove only" in (prompt_sent or "").lower():
        return prompt_sent, False
    return (prompt_sent or "").strip().rstrip(" .") + ". " + c, True
