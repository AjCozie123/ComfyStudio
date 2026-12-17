"""Ideogram 4.6 in Automatic: the user's Smart Edit (ComfyUI-IdeogramEditBuilder) turns a short request into the caption
the model was trained on, at once and without a language model.

The pack reads most requests well, but a few everyday ones wrongly ("change the sofa to blue" = take the sofa away), and
it takes for granted that a woman is in the picture. So the request is read here first, with the pack's own reader:
  - everyday ways of asking for a colour or new lettering are put the way the pack understands
  - a reading that doesn't match the words is not used: the words go out as they always did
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

import plain as PLAIN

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


# ---------------------------------------------------------------- does the reading match the words?
_GONE = re.compile(r"\b(?:remove|delete|erase|get rid|take|takes|without|no|lose|cut|replace|swap|exchange|instead|gone)\b", re.I)
_HOLDS = re.compile(r"\b(?:hold\w*|carr\w+|hands?|drink\w*|sip\w*|eat\w*|grab\w*|pick\w*|grip\w*|arms?)\b", re.I)
_ODD = re.compile(r"\b(?:a|an) (?:more|some|the|two|three|four|another|any|many|new colour)\b|\b(?:a|an) (?:left|right)[.,]|\bthe (?:it|this|that)\b|QTEXT\d|\bNone\b"
                  r"|Recolour [^.]*?\band\b[^.]*? (?:from|of) ", re.I)
_ON_A_PERSON = re.compile(r"\b(?:hair|beard|moustache|mustache|eyes?|lips|nails|face|skin|freckles|make-?up|lipstick|tattoos?|smil\w+|expression)\b", re.I)
_SMALL = set("""change make turn into with from that this them they their then than also just only have look looks like more most some
image photo picture pictures photograph please want would could should keep everything else same exactly unchanged rest leave
replace swap remove delete erase take away background colour color recolour recolor there where while being very really
wearing wears holding holds standing sitting around little give""".split())


def _missing(text, cap):
    """Words of the request that are nowhere in the caption (quoted words count too)."""
    low = cap.lower()
    return [w for w in re.findall(r"[a-z]{4,}", text.lower()) if w not in _SMALL and w[:max(4, len(w) - 2)] not in low]


def read(text, n_images, e, painted=False):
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
        if not plan.get("snap", True):         # a new background, weather or look: old pixels would show through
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
