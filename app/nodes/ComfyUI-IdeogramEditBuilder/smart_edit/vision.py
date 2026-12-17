"""Optional "eyes" for the Smart Edit node, with no language model and no token generation.

- DWPose (two small ONNX networks already on disk from comfyui_controlnet_aux) gives every person's
  body keypoints: how many people, where they stand (viewer-relative), and where each hand is
  (on the hip, hanging at the side, raised, in front of the chest...).
- Pixel sampling inside the torso / legs keypoints names the main clothing colours.
- Whole-image statistics name the existing light (warm/cool, bright/dim), so style changes can
  name BOTH ends ("from cool dim light to warm golden-hour light"), as the Ideogram docs require.

Everything degrades gracefully: if DWPose cannot load, the node still works from text alone.
"""
import os
import sys
import math

import numpy as np

_HERE = os.path.dirname(os.path.abspath(__file__))
_CN_AUX = os.path.normpath(os.path.join(_HERE, "..", "..", "comfyui_controlnet_aux"))
_DET = os.path.join(_CN_AUX, "ckpts", "yzd-v", "DWPose", "yolox_l.onnx")
_POSE = os.path.join(_CN_AUX, "ckpts", "yzd-v", "DWPose", "dw-ll_ucoco_384.onnx")
_MODEL = None
_LAST_ERR = ""

# OpenPose body order after DWPose's remap (subject's own left/right)
NOSE, NECK, RSH, REL, RWR, LSH, LEL, LWR, RHIP, RKNEE, RANK, LHIP, LKNEE, LANK = range(14)

# named colours for clothing (sRGB). Ordinary names only.
_NAMED = {
    "black": (20, 20, 22), "charcoal grey": (60, 62, 66), "grey": (128, 128, 128), "light grey": (190, 190, 192),
    "white": (240, 240, 238), "cream": (238, 228, 205), "beige": (205, 185, 155), "tan": (180, 145, 105),
    "camel": (193, 154, 107), "brown": (110, 72, 45), "dark brown": (65, 42, 28), "navy": (28, 36, 70),
    "dark blue": (30, 55, 110), "blue": (45, 95, 180), "light blue": (150, 185, 220), "denim blue": (75, 100, 140),
    "teal": (30, 120, 125), "dark green": (30, 70, 40), "green": (60, 130, 60), "olive": (110, 110, 55),
    "khaki": (170, 160, 115), "sage green": (150, 165, 135), "yellow": (230, 200, 50), "mustard": (200, 160, 40),
    "orange": (225, 120, 40), "rust": (160, 75, 40), "red": (190, 35, 40), "burgundy": (110, 25, 40),
    "pink": (235, 160, 180), "hot pink": (220, 60, 140), "dusty pink": (200, 150, 150), "purple": (110, 60, 140),
    "lilac": (190, 165, 210),
}


def _lab(rgb):
    c = np.asarray(rgb, dtype=np.float64) / 255.0
    c = np.where(c > 0.04045, ((c + 0.055) / 1.055) ** 2.4, c / 12.92)
    m = np.array([[0.4124, 0.3576, 0.1805], [0.2126, 0.7152, 0.0722], [0.0193, 0.1192, 0.9505]])
    xyz = c @ m.T / np.array([0.95047, 1.0, 1.08883])
    f = np.where(xyz > 0.008856, np.cbrt(xyz), 7.787 * xyz + 16 / 116)
    return np.stack([116 * f[..., 1] - 16, 500 * (f[..., 0] - f[..., 1]), 200 * (f[..., 1] - f[..., 2])], -1)


_NAMED_LAB = {k: _lab(v) for k, v in _NAMED.items()}


def is_skin(rgb):
    """Skin tones (all of them) sit in a narrow hue band of Lab space: don't call skin a 'tan top'."""
    L_, a, b = _lab(rgb)
    hue = math.degrees(math.atan2(b, a))
    chroma = math.hypot(a, b)
    return 20 <= L_ <= 85 and 25 <= hue <= 75 and 8 <= chroma <= 45


def colour_name(rgb):
    lab = _lab(rgb)
    return min(_NAMED_LAB, key=lambda k: float(np.sum((_NAMED_LAB[k] - lab) ** 2)))


def _load():
    global _MODEL, _LAST_ERR
    if _MODEL is not None:
        return _MODEL
    try:
        if not (os.path.isfile(_DET) and os.path.isfile(_POSE)):
            raise FileNotFoundError("DWPose models not found in comfyui_controlnet_aux/ckpts/yzd-v/DWPose")
        src = os.path.join(_CN_AUX, "src")
        if src not in sys.path:
            sys.path.append(src)
        from custom_controlnet_aux.dwpose.wholebody import Wholebody  # noqa
        _MODEL = Wholebody(_DET, _POSE, torchscript_device="cpu")
    except Exception as e:  # pragma: no cover
        _LAST_ERR = f"{type(e).__name__}: {e}"
        _MODEL = False
    return _MODEL


def _pos_word(cx, cy):
    col = "left" if cx < 0.36 else ("right" if cx > 0.64 else "center")
    row = "top" if cy < 0.33 else ("bottom" if cy > 0.67 else "center")
    if row == "center":
        return "center" if col == "center" else f"center-{col}"
    return f"{row}-{col}" if col != "center" else f"{row}-center"


def _ok(k, i, t=0.3):
    return k[i, 2] >= t


def _hand_state(k, wr, el, sh, hip, other_sh, scale):
    """Describe where one hand is, in plain words. Returns (code, words)."""
    if not _ok(k, wr):
        return "unseen", "out of frame"
    w = k[wr, :2]
    if _ok(k, NOSE) and np.linalg.norm(w - k[NOSE, :2]) < 0.75 * scale:
        return "face", "raised to {p} face"
    if _ok(k, sh) and w[1] < k[sh, 1] - 0.15 * scale:
        return "raised", "raised above {p} shoulder"
    if _ok(k, hip):
        d_hip = np.linalg.norm(w - k[hip, :2])
        if d_hip < 0.5 * scale and _ok(k, el) and _ok(k, sh) and abs(k[el, 0] - k[sh, 0]) > 0.35 * scale:
            return "hip", "resting on {p} hip with the elbow bent out"
        if w[1] > k[hip, 1] - 0.1 * scale and abs(w[0] - k[hip, 0]) < 0.9 * scale:
            return "down", "hanging relaxed at {p} side"
    if _ok(k, RSH) and _ok(k, LSH):
        mid = (k[RSH, :2] + k[LSH, :2]) / 2
        if abs(w[0] - mid[0]) < 0.8 * scale:
            if _ok(k, RHIP) and _ok(k, LHIP):
                top, bot = mid[1], (k[RHIP, 1] + k[LHIP, 1]) / 2
                f = (w[1] - top) / max(bot - top, 1)
                if f < 0.38:
                    return "front", "in front of {p} chest"
                if f < 0.8:
                    return "front", "in front of {p} stomach, just under {p} chest"
                return "front", "in front of {p} hips"
            return "front", "in front of {p} body"
    return "bent", "bent at the elbow at waist height"


def _sample(img, pts, shrink=0.18):
    """Median colour inside the box spanned by keypoints (shrunk toward its centre)."""
    pts = np.asarray(pts, dtype=np.float64)
    h, w = img.shape[:2]
    x0, y0 = pts.min(0)
    x1, y1 = pts.max(0)
    dx, dy = (x1 - x0) * shrink, (y1 - y0) * shrink
    x0, x1 = int(max(0, x0 + dx)), int(min(w, x1 - dx))
    y0, y1 = int(max(0, y0 + dy)), int(min(h, y1 - dy))
    if x1 - x0 < 4 or y1 - y0 < 4:
        return None
    patch = img[y0:y1, x0:x1].reshape(-1, 3)
    return np.median(patch, axis=0)


def light_words(img):
    """Name the existing light of the whole image, e.g. 'warm, bright natural light'."""
    f = img.astype(np.float64) / 255.0
    lum = float((0.2126 * f[..., 0] + 0.7152 * f[..., 1] + 0.0722 * f[..., 2]).mean())
    warm = float((f[..., 0] - f[..., 2]).mean())
    contrast = float((0.2126 * f[..., 0] + 0.7152 * f[..., 1] + 0.0722 * f[..., 2]).std())
    t = "warm" if warm > 0.06 else ("cool" if warm < -0.02 else "neutral")
    b = "bright" if lum > 0.55 else ("dim" if lum < 0.3 else "medium-bright")
    c = "high-contrast" if contrast > 0.27 else ("soft" if contrast < 0.17 else "")
    return ", ".join(x for x in (t, b, c) if x) + " light"


def _lowest_leg(k, h):
    """Lowest part of the legs really inside the photo. Joints guessed right at the bottom edge don't count."""
    for name, ids in (("feet", (RANK, LANK)), ("knees", (RKNEE, LKNEE)), ("thighs", (RHIP, LHIP))):
        if any(_ok(k, i) and k[i, 1] < 0.93 * h for i in ids):
            return name
    return "waist"


def _seated(k, scale):
    """Knees almost level with the hips."""
    drops = [k[kn, 1] - k[hp, 1] for hp, kn in ((RHIP, RKNEE), (LHIP, LKNEE)) if _ok(k, hp) and _ok(k, kn)]
    return bool(drops) and max(drops) < 0.6 * scale


def analyse(image_tensor):
    """image_tensor: ComfyUI IMAGE [B,H,W,3] float 0..1. Returns a dict (never raises)."""
    out = {"ok": False, "people": [], "light": None, "note": ""}
    try:
        img = (image_tensor[0].detach().cpu().numpy() * 255).clip(0, 255).astype(np.uint8)
    except Exception as e:
        out["note"] = f"no image ({e})"
        return out
    h, w = img.shape[:2]
    out["light"] = light_words(img)
    out["size"] = (w, h)
    model = _load()
    if not model:
        out["note"] = "pose model unavailable: " + _LAST_ERR
        return out
    try:
        kps = model(img)
    except Exception as e:  # pragma: no cover
        out["note"] = f"pose failed: {e}"
        return out
    if kps is None or len(kps) == 0:
        out["ok"] = True
        out["note"] = "no people detected"
        return out
    people = []
    for k in kps:
        k = np.asarray(k, dtype=np.float64)
        body = k[:18]
        vis = body[body[:, 2] > 0.3]
        if len(vis) < 5:
            continue
        x0, y0 = vis[:, :2].min(0)
        x1, y1 = vis[:, :2].max(0)
        scale = np.linalg.norm(body[RSH, :2] - body[LSH, :2]) if _ok(body, RSH) and _ok(body, LSH) else max(x1 - x0, 1) / 2
        scale = max(scale, 8.0)
        facing = "camera"
        if _ok(body, RSH) and _ok(body, LSH):
            dx = body[LSH, 0] - body[RSH, 0]
            if abs(dx) < 0.35 * (y1 - y0) * 0.25:
                facing = "side"
            elif dx < 0:
                facing = "away"
        p = {
            "bbox": (x0 / w, y0 / h, x1 / w, y1 / h),
            "area": (x1 - x0) * (y1 - y0) / (w * h),
            "cx": (x0 + x1) / 2 / w,
            "position": _pos_word((x0 + x1) / 2 / w, (y0 + y1) / 2 / h),
            "facing": facing,
            "hands": {
                "right": _hand_state(body, RWR, REL, RSH, RHIP, LSH, scale),
                "left": _hand_state(body, LWR, LEL, LSH, LHIP, RSH, scale),
            },
            "legs": _lowest_leg(body, h),
            "seated": _seated(body, scale),
            "full_body": bool(_ok(body, RANK) or _ok(body, LANK)),
            "kp": k,          # all 134 keypoints (x, y, score), for the hand eraser
            "scale": float(scale),
        }
        if all(_ok(body, i) for i in (RSH, LSH, RHIP, LHIP)):
            c = _sample(img, body[[RSH, LSH, RHIP, LHIP], :2])
            if c is not None and not is_skin(c):
                p["top_colour"] = colour_name(c)
        if all(_ok(body, i) for i in (RHIP, LHIP, RKNEE, LKNEE)):
            c = _sample(img, body[[RHIP, LHIP, RKNEE, LKNEE], :2], shrink=0.25)
            if c is not None and not is_skin(c):
                p["bottom_colour"] = colour_name(c)
        people.append(p)
    if people:  # drop tiny background figures (passers-by), but keep small people INSIDE a main person (a held baby)
        big = max(p["area"] for p in people)
        main = [p for p in people if p["area"] >= max(0.012, big * 0.12)]

        def inside(a, b):
            ax0, ay0, ax1, ay1 = a["bbox"]
            bx0, by0, bx1, by1 = b["bbox"]
            cx, cy = (ax0 + ax1) / 2, (ay0 + ay1) / 2
            return bx0 <= cx <= bx1 and by0 <= cy <= by1
        for p in people:
            if p not in main and p["area"] >= 0.002 and any(inside(p, q) for q in main):
                p["held_by_other"] = True
                main.append(p)
        people = main
    people.sort(key=lambda p: p["cx"])
    out["people"] = people
    out["ok"] = True
    return out


# ------------------------------------------------------------------ hand eraser (no AI: OpenCV inpainting)
# OpenPose-ordered DWPose output: 92..112 = subject's LEFT hand, 113..133 = subject's RIGHT hand.
HAND_IDX = {"left": list(range(92, 113)), "right": list(range(113, 134))}
ARM_IDX = {"left": (LEL, LWR), "right": (REL, RWR)}


def hand_mask(person, sides, h, w, grow=1.0):
    """Mask over the hand(s) that are about to move: finger points + wrist + the lower half of the forearm."""
    import cv2
    k = person["kp"]
    m = np.zeros((h, w), np.uint8)
    r = int(max(10, person["scale"] * 0.22 * grow))
    for side in sides:
        pts = [k[i, :2] for i in HAND_IDX[side] if k[i, 2] > 0.25]
        el, wr = ARM_IDX[side]
        if k[wr, 2] > 0.3:
            pts.append(k[wr, :2])
            if k[el, 2] > 0.3:  # lower half of the forearm moves too
                for t in (0.15, 0.3, 0.45):
                    pts.append(k[wr, :2] + (k[el, :2] - k[wr, :2]) * t)
        if len(pts) < 2:
            continue
        pts = np.array(pts, np.float32)
        hull = cv2.convexHull(pts.astype(np.int32))
        cv2.fillConvexPoly(m, hull, 255)
        for p in pts:
            cv2.circle(m, (int(p[0]), int(p[1])), r, 255, -1)
    if m.any():
        m = cv2.dilate(m, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (r, r)))
    return m


def erase(img_u8, mask_u8):
    """Fill the masked area from its surroundings (Telea inpainting), done at reduced size for speed."""
    import cv2
    h, w = mask_u8.shape
    sc = min(1.0, 1024 / max(h, w))
    small = cv2.resize(img_u8, (int(w * sc), int(h * sc)), interpolation=cv2.INTER_AREA)
    msk = cv2.resize(mask_u8, (small.shape[1], small.shape[0]), interpolation=cv2.INTER_NEAREST)
    filled = cv2.inpaint(small, msk, max(5, int(18 * sc * 2)), cv2.INPAINT_TELEA)
    filled = cv2.GaussianBlur(filled, (0, 0), 3)
    big = cv2.resize(filled, (w, h), interpolation=cv2.INTER_CUBIC)
    soft = cv2.GaussianBlur(mask_u8.astype(np.float32) / 255.0, (0, 0), 6)[..., None]
    return (big * soft + img_u8 * (1 - soft)).clip(0, 255).astype(np.uint8)


def body_mask(person, h, w, grow=1.0):
    """Mask over a whole detected person / baby (body + face + hands keypoints), for removals."""
    import cv2
    k = person["kp"]
    pts = np.array([k[i, :2] for i in range(len(k)) if k[i, 2] > 0.25], np.float32)
    m = np.zeros((h, w), np.uint8)
    if len(pts) < 3:
        return m
    hull = cv2.convexHull(pts.astype(np.int32))
    cv2.fillConvexPoly(m, hull, 255)
    r = int(max(12, person["scale"] * 0.45 * grow))
    return cv2.dilate(m, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (r, r)))


# ------------------------------------------------------------------ edit area (what may change; everything else is locked)
REYE, LEYE, REAR, LEAR = 14, 15, 16, 17


def edit_area(person, targets, h, w):
    """Mask of the only area allowed to change, from pose keypoints.
    targets: list of (side or None, kind). kind: mouth, ear, face_front, head, eyes, chest, hip, neck, face, here."""
    import cv2
    k, sc = person["kp"], person["scale"]
    m = np.zeros((h, w), np.uint8)
    ok = lambda i: k[i, 2] > 0.3
    P = lambda i: k[i, :2].astype(np.float32)
    nose = P(NOSE) if ok(NOSE) else None
    neck = P(NECK) if ok(NECK) else None
    face_c = nose if nose is not None else (neck - np.array([0, 0.6 * sc]) if neck is not None else None)

    def circle(c, r):
        if c is not None:
            cv2.circle(m, (int(c[0]), int(c[1])), int(max(r, 6)), 255, -1)

    def target_pt(side, kind):
        if kind in ("mouth", "lips"):
            return None if face_c is None else face_c + np.array([0, 0.17 * sc])
        if kind == "ear":
            e = REAR if side == "right" else LEAR
            return P(e) if ok(e) else face_c
        if kind in ("face_front", "eyes", "face"):
            return face_c
        if kind == "head":
            return None if face_c is None else face_c - np.array([0, 0.45 * sc])
        if kind == "chest":
            if ok(RSH) and ok(LSH):
                return (P(RSH) + P(LSH)) / 2 + np.array([0, 0.45 * sc])
            return neck
        if kind == "hip":
            hp = RHIP if side == "right" else LHIP
            return P(hp) if ok(hp) else None
        if kind == "neck":
            return neck
        return None  # 'here'

    for side, kind in dict.fromkeys(targets):
        if kind == "body":
            pts = np.array([k[i, :2] for i in range(len(k)) if k[i, 2] > 0.25], np.float32)
            if len(pts) >= 3:
                low = pts[pts[:, 1] > pts[:, 1].max() - 0.8 * sc]
                if pts[:, 1].max() > 0.8 * h:  # legs run out of the frame: carry the outline to the bottom edge
                    pts = np.vstack([pts, [[low[:, 0].min() - 0.4 * sc, h - 1], [low[:, 0].max() + 0.4 * sc, h - 1]]])
                b = np.zeros((h, w), np.uint8)
                cv2.fillConvexPoly(b, cv2.convexHull(pts.astype(np.int32)), 255)
                r = int(max(12, 0.9 * sc))
                m |= cv2.dilate(b, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (r, r)))
            continue
        if side in ("right", "left"):
            sh, el, wr = (RSH, REL, RWR) if side == "right" else (LSH, LEL, LWR)
            pts = [P(i) for i in (sh, el, wr) if ok(i)]
            pts += [k[i, :2] for i in HAND_IDX[side] if k[i, 2] > 0.25]
            T = target_pt(side, kind)
            if kind == "here":
                circle(P(wr) if ok(wr) else None, 0.5 * sc)
                continue
            if T is not None:
                pts.append(T)
                if ok(sh):  # where the bent elbow will be: outside, between shoulder and target
                    out = np.sign(P(sh)[0] - (neck[0] if neck is not None else P(sh)[0])) or 1.0
                    pts.append((P(sh) + T) / 2 + np.array([out * 0.55 * sc, 0.25 * sc]))
                circle(T, 0.55 * sc)                                    # new hand + object
                circle(T + np.array([0, 0.75 * sc]), 0.45 * sc)          # glass / object hanging below the hand
            if len(pts) >= 3:
                hull = cv2.convexHull(np.array(pts, np.float32).astype(np.int32))
                cv2.fillConvexPoly(m, hull, 255)
            for p in pts:
                circle(p, 0.3 * sc)
        else:
            T = target_pt(None, kind)
            circle(T, (0.6 if kind in ("face", "face_front", "eyes") else 0.55) * sc)
    if m.any():
        r = int(max(6, 0.12 * sc))
        m = cv2.dilate(m, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (r, r)))
    return m


def lock_outside(edited_u8, original_u8, area_u8, feather=24):
    """Paste the original back everywhere outside the area; colour-match the edited area to its surroundings."""
    import cv2
    h, w = area_u8.shape
    if original_u8.shape[:2] != (h, w):
        original_u8 = cv2.resize(original_u8, (w, h), interpolation=cv2.INTER_AREA)
    if edited_u8.shape[:2] != (h, w):
        edited_u8 = cv2.resize(edited_u8, (w, h), interpolation=cv2.INTER_CUBIC)
    ring = cv2.dilate(area_u8, np.ones((feather * 2 + 1, feather * 2 + 1), np.uint8)) & ~area_u8
    ed = edited_u8.astype(np.float32)
    if ring.any():
        delta = original_u8[ring > 0].astype(np.float32).mean(0) - ed[ring > 0].mean(0)
        ed = ed + np.clip(delta, -25, 25)
    soft = cv2.GaussianBlur(area_u8.astype(np.float32) / 255.0, (0, 0), max(1, feather / 2.5))[..., None]
    soft = np.clip(soft * 1.15, 0, 1)
    return (ed * soft + original_u8.astype(np.float32) * (1 - soft)).clip(0, 255).astype(np.uint8)
