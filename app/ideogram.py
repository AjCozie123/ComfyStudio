"""Ideogram 4.6 as one engine: new pictures, edits, several pictures and painted areas, from one set of controls.

  Enhance      Off = your words, Fast = the app's quick writer, Quality = Ideogram's own Magic Prompt (it reads your
               picture and writes the caption the model was trained on; a few minutes on 8 GB)
  Snapback     on for changes inside one picture, off for a new pose, light, look or scene, where it would put
               parts of the old picture back
  Size         Original = the finished edit is your picture's own size and the untouched parts are your own pixels

Taken from the maker's two templates and the user's own Ideogram 4.6 workflows. Manual has the Snapback switch and its
values; only the writer follows Enhance there."""
import math
import re

import consistency as CB
import plain as PLAIN

# with several pictures Snapback only helps when the first one stays the scene
_INTO_PICTURE1 = {"accessory_add", "object_insert", "clothing_transfer"}
_WHOLE = {"relight", "restyle", "restore"}
_WHOLE_WORDS = re.compile(r"\b(?:black (?:and|&) white|b&w|greyscale|grayscale|sepia|night ?time|daytime|at (?:night|dusk|dawn|sunset|sunrise)|"
                          r"brighter|darker|lighting|sharper|clearer|upscale)\b", re.I)


_PICTURE = re.compile(r"\b(?:picture|photo|pic|img)\s*#?(\d{1,2})\b(?=(?:[^\"]*\"[^\"]*\")*[^\"]*$)", re.I)


def names(text):
    """Ideogram calls the pictures "image 1", "image 2". Words in quotes are text for the picture: left alone."""
    return _PICTURE.sub(r"image \1", text or "")


def fits(card):
    return str((card or {}).get("id") or "").startswith("ideogram46_")


def edit_type(card, data):
    """Automatic's own choice for Ideogram: "" = worked out from your words, "precise" = a change inside Picture 1,
    "multi" = several pictures in one new picture. Manual has the two as workflows of their own."""
    kind = str(data.get("edit_type") or "")
    return kind if fits(card) and card.get("task") == "edit" and data.get("tune_mode") != "manual" and kind in ("precise", "multi") else ""


def own_writer(card, data):
    """Enhance on Quality: Magic Prompt writes the caption, so the app's own enhancer has nothing to do."""
    return bool(fits(card) and data.get("pe") and data.get("pe_mode") == "quality")


def snapback(text, intent, n_images):
    if n_images > 1:
        return intent in _INTO_PICTURE1
    r = PLAIN.read(text or "", 1, "edit")
    if r["pose"] or r["facing"] or r["actions"] or r["hands"] or r["frame"] or r["fresh"] or r["body"] or CB._MOVE.search(text or ""):
        return False
    return intent not in _WHOLE and not CB._FIX.search(text or "") and not _WHOLE_WORDS.search(text or "")


def smart_wanted(card, data, writer, pe_on, camera):
    """Automatic, nothing else writing the words: Smart Edit may read them. Manual keeps the plain workflow."""
    return bool(fits(card) and "edit" == card.get("task") and data.get("tune_mode") != "manual" and data.get("auto_assist")
                and not writer and not pe_on and not camera and not data.get("ref_mode"))


def wire(g, data, intent, n_images, photo, writer, words="", painted=False, manual=False, camera=None):
    """Set the switches in a filled Ideogram workflow. photo: (w, h) of Picture 1, or None. words: what Magic Prompt reads."""
    if "use_magic" in g:
        g["use_magic"]["inputs"]["switch"] = bool(writer)
    if writer:
        if words:
            g["prompt"]["inputs"]["value"] = words
    if n_images > 1:
        g["prompt"]["inputs"]["value"] = names(g["prompt"]["inputs"]["value"])
    if writer:
        g["magic_text"] = {"class_type": "PreviewAny", "_meta": {"title": "What Magic Prompt wrote"}, "inputs": {"source": ["magic", 0]}}
    if "fit1" not in g:
        return
    fit, lat = g["fit1"]["inputs"], g["lat"]["inputs"]
    same = (fit["width"], fit["height"]) == (lat["width"], lat["height"])      # another shape was picked: nothing to put back
    if "use_snap" not in g:
        pass                       # Multi-reference has no Snapback: the new picture is meant to differ
    elif painted or not same:
        g["use_snap"]["inputs"]["switch"] = False          # (a painted area is pasted back into your picture by the app)
    elif not manual:
        g["use_snap"]["inputs"]["switch"] = not camera and data.get("edit_type") != "multi" and snapback(data.get("prompt"), intent, n_images)
    if painted or not same or not photo or not data.get("size_auto"):
        return
    if abs(math.log((photo[0] / float(photo[1])) / (lat["width"] / float(lat["height"])))) > 0.06:
        return
    g["full"] = {"class_type": "ImageScale", "_meta": {"title": "Back to your picture's own size"},
                 "inputs": {"image": ["dec", 0], "upscale_method": "lanczos", "width": int(photo[0]), "height": int(photo[1]), "crop": "disabled"}}
    if "use_snap" not in g:
        g["save"]["inputs"]["images"] = ["full", 0]
        return
    g["snap"]["inputs"].update(image=["full", 0], reference=["img1", 0])
    g["use_snap"]["inputs"]["on_false"] = ["full", 0]
