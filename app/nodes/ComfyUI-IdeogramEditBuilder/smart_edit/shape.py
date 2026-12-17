"""Shape hold: keep her figure when a full-cover outfit (bodysuit, catsuit, jumpsuit...) is put on.

Ideogram decides the body outline in its first steps and draws catsuits on slim bodies, whatever the caption says.
So the suit is painted over her real outline first, and sampling starts from that picture (see IdeogramSmartSampler).
The reference image stays the real photo: with the painted picture as reference the result looks like flat paint.
"""
import os
import re

import cv2
import folder_paths
import numpy as np
import torch
import torch.nn.functional as F
from transformers import SegformerForSemanticSegmentation, SegformerImageProcessor

from . import lexicon, vision

PARSE_DIR = os.path.join(folder_paths.models_dir, "human_parsing")
HAT, HAIR, GLASSES, BAG = 1, 2, 3, 16

FULL_COVER = re.compile(lexicon.FULL_COVER, re.I)
BARE = re.compile(r"\b(?:sleeveless|strapless|backless|short[- ]sleeved?|legless|cut[- ]?outs?|sheer|see[- ]through|transparent|"
                  r"fishnet|mesh|lace|armou?r)\b", re.I)
SHINY = re.compile(r"\b(?:latex|rubber|leather|vinyl|pvc|patent|shiny|glossy|wet ?look|satin|metallic)\b", re.I)
COLOURS = dict(vision._NAMED, **{
    "gray": (128, 128, 128), "dark grey": (60, 62, 66), "dark gray": (60, 62, 66), "dark red": (110, 20, 30), "navy blue": (28, 36, 70),
    "gold": (190, 150, 60), "silver": (180, 182, 188), "maroon": (100, 25, 35), "violet": (120, 70, 170), "turquoise": (50, 170, 170),
    "ivory": (238, 232, 215), "nude": (205, 165, 135)})
COLOUR_RE = re.compile(r"\b(" + "|".join(sorted(map(re.escape, COLOURS), key=len, reverse=True)) + r")\b", re.I)


def wanted(item):
    """{'colour', 'rgb', 'shiny'} when this garment should use the shape hold, else a reason string or None."""
    if not FULL_COVER.search(item):
        return None
    if not os.path.isdir(PARSE_DIR):
        return "the clothes-finding model (models/human_parsing) isn't installed"
    if BARE.search(item):
        return "this suit leaves skin showing"
    shiny = bool(SHINY.search(item))
    colour = COLOUR_RE.search(item)
    if colour:
        name = colour.group(1).lower()
    elif shiny:
        name = "black"
    else:
        return "no colour in the prompt, so the suit can't be painted first (add one, e.g. 'black')"
    return {"colour": name, "rgb": COLOURS[name], "shiny": shiny}


def _labels(img_u8):
    seg = SegformerForSemanticSegmentation.from_pretrained(PARSE_DIR).eval()
    proc = SegformerImageProcessor.from_pretrained(PARSE_DIR)
    logits = seg(**proc(images=img_u8, return_tensors="pt")).logits.detach()
    return F.interpolate(logits, size=img_u8.shape[:2], mode="bilinear", align_corners=False).argmax(1)[0].numpy()


def suit_mask(img_u8, person):
    """Her body from under the chin down, without hair and hands. None when the neck or shoulders aren't visible."""
    k, sc = person["kp"], person["scale"]
    if min(k[i, 2] for i in (vision.NOSE, vision.NECK, vision.RSH, vision.LSH)) < 0.3:
        return None
    h, w = img_u8.shape[:2]
    labels = _labels(img_u8)
    m = ((labels > 0) & ~np.isin(labels, [HAT, HAIR, GLASSES, BAG])).astype(np.uint8) * 255
    m &= vision.edit_area(person, [(None, "body")], h, w)  # only this person
    r = max(3, int(0.25 * sc))
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (r, r)))
    outlines, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    m = np.zeros_like(m)
    cv2.drawContours(m, outlines, -1, 255, -1)
    nose_y, neck_x, neck_y = k[vision.NOSE, 1], k[vision.NECK, 0], k[vision.NECK, 1]
    m[:max(0, int(nose_y + 0.62 * (neck_y - nose_y)))] = 0
    above_shoulders = np.arange(h) < min(k[vision.RSH, 1], k[vision.LSH, 1]) - 0.12 * sc
    beside_neck = np.abs(np.arange(w) - neck_x) > 0.42 * sc
    m[above_shoulders[:, None] & beside_neck[None, :]] = 0
    hands = np.zeros((h, w), np.uint8)
    for side in ("right", "left"):
        for i in vision.HAND_IDX[side]:
            if k[i, 2] > 0.25:
                cv2.circle(hands, (int(k[i, 0]), int(k[i, 1])), max(2, int(0.06 * sc)), 255, -1)
    hands = cv2.morphologyEx(hands, cv2.MORPH_CLOSE, np.ones((7, 7), np.uint8))
    m[hands > 0] = 0
    return m if (m > 0).mean() > 0.02 else None


def paint(img_u8, person, want):
    """The photo with the suit painted over her real outline, shaded by the light already on her body."""
    m = suit_mask(img_u8, person)
    if m is None:
        return None
    # red channel: skin and most clothes are about equally bright there, so the old outfit's edges don't show through
    light = cv2.GaussianBlur(img_u8[..., 0].astype(np.float32), (0, 0), max(1.0, 5 * img_u8.shape[0] / 1168))
    lo, hi = np.percentile(light[m > 0], [5, 99])
    s = np.clip((light - lo) / max(hi - lo, 1), 0, 1)[..., None]
    rgb = np.array(want["rgb"], np.float32)
    if rgb.max() < 40:
        suit = (12 + 42 * s) * np.array([1.0, 1.0, 1.08], np.float32)
    else:
        suit = rgb * (0.45 + 0.6 * s)
    if want["shiny"]:
        suit = suit + 80 * s ** 5
    soft = cv2.GaussianBlur(m.astype(np.float32) / 255, (0, 0), 1.5)[..., None]
    return np.clip(suit * soft + img_u8 * (1 - soft), 0, 255).astype(np.uint8)
