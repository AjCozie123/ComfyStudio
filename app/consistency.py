"""Consistency boost (Automatic only): the published helper LoRA that fits the model and the kind of edit.

  MiniMax H3 Image   Reference Fidelity E10 (pose, scene, background, outfit, sheets, several pictures) / Outpaint
  Qwen Image 2.1     Consistency (recolour, light, style, background, add or remove a thing) / Restore
  MOSS Image SFT     Destripe
  MiniMax H3 video   long videos: lightx2v 8-step turbo, and Anti-Burn on every clip that continues another one

Strengths and settings are the makers' own (their Hugging Face pages). Off, Manual, another model file, your own LoRA or
a missing file = the job is sent exactly as it was without this. Left out on purpose: face / head / body swaps, and
edits that take clothing off or are explicit."""
import math, re

import clothing_guard as CG
import lora_index as LI
import plain as PLAIN

H3_FIDELITY, H3_OUTPAINT = "H3_Image_Fidelity_E10", "minimax-h3-image-outpaint"
QWEN_CONSISTENCY, QWEN_RESTORE = "qwen-image-2.1-consistency", "qwen-image-2.1-restore"
MOSS_DESTRIPE = "moss_sft_destripe_top64_bf16"
ANTI_BURN, ANTI_BURN_STRENGTH = "h3_antiburn_universal_v1", 0.5
OLD_TURBO = "minimax_h3_turbo_v4_step600_ema_pruned_comfyui"          # what the long-video workflows come with
LONG_TURBO = "minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16"          # text / picture model
LONG_TURBO_REF = "minimax_h3_ref2v_turbo_8step_v1.0_768p_comfyui_bf16"    # references model (Extend Video)

NAMES = {H3_FIDELITY: "Reference Fidelity", H3_OUTPAINT: "Outpaint", QWEN_CONSISTENCY: "Consistency",
         QWEN_RESTORE: "Restore", MOSS_DESTRIPE: "Destripe", ANTI_BURN: "Anti-Burn", LONG_TURBO: "lightx2v 8-step"}

SWAPS = {"head_swap", "face_swap", "body_swap", "subject_swap"}
H3_SHEETS = {"character_sheet", "outfit_sheet", "expression_sheet", "pose_sheet"}
H3_INTENTS = H3_SHEETS | {"compose_references", "subject_into_environment", "clothing_transfer", "accessory_add", "object_insert",
                          "background_replace", "background_change", "group_photo", "generic_multi"}
QWEN_INTENTS = {"recolor", "relight", "restyle", "background_change", "remove_object", "edit_single"}

RESTORE_PROMPT = ("Restore the photo: remove blur, noise and compression artifacts and recover sharp, natural detail, "
                  "keeping the same composition, people and colors.")
RESTORE_PRINT = ("Restore the old photo: remove scratches, dust, fading and grain and recover sharp, natural detail and "
                 "color, keeping the same composition and people.")
OUTPAINT_PROMPT = ("Outpaint <Picture 1>: replace the solid gray areas with a seamless continuation of the scene, keeping "
                   "the existing picture unchanged.")
GRAY = "#808080"
OUTPAINT_MP, OUTPAINT_SHORT = 4.0, 2048      # bigger canvases drift again
RESTORE_MP = 2.0

# turns and looks plain.read doesn't list as a pose
_MOVE = re.compile(r"\b(?:(?:turn|rotate|spin|move|tilt)(?:s|ed|ing)? (?:her|him|them|(?:the|his|her) (?:head|body|face|woman|man|person|girl|guy))"
                   r"(?: \w+)? (?:to|around|round|left|right|away|back|side\w*|over|towards?|slightly|up|down)\b|"
                   r"(?:fac|look)(?:e|es|s|ing)? (?:to |at |towards? |straight )?(?:the )?(?:left|right|away|back\w*|forwards?|camera|viewer|up|down)\b|"
                   r"(?:rais|lift|lower|cross|fold|stretch|bend)(?:e|es|s|ing)? (?:(?:her|his|their|both|one|the|left|right) )+(?:arms?|hands?|legs?|knees?|heads?)|"
                   r"side profile|in profile|from behind|(?:new|different|another) (?:pose|angle))", re.I)
_SPEED = re.compile(r"turbo|lightning|lightx2v|(?<!\d)\d{1,2}[-_ ]?steps?(?![a-z0-9])|dmd", re.I)
_OFF = re.compile(r"\b(?:naked|nude|nudity|topless|bottomless|shirtless|undress\w*|unclothed|strip(?:s|ped|ping)?(?= (?:her|him|them|off|down)\b|[.!]?$)|see[- ]through|"
                  r"no (?:clothes|clothing|top|bra|shirt|dress|panties|underwear|bottoms))\b", re.I)
_TAKE_OFF = re.compile(r"\b(?:%s)\b|\b(?:%s)\b[^.;]{0,40}\b(?:%s)\b|\bwithout\b" % tuple(
    "|".join(LI.ADULT_UNDRESS[k]) for k in ("verbs", "pverbs", "particles")), re.I)
_BLURRY = re.compile(r"\b(?:blur\w*|out of focus|unfocused|shaky|motion|video|frame|screenshot)\b", re.I)
_PRINT = re.compile(r"\b(?:old|vintage|antique|faded|scratch\w*|torn|damaged|print|dust\w*)\b", re.I)
_FIX = re.compile(r"\b(?:less blurr?y|not blurr?y|un-?blur|de-?blur|sharper|clearer|(?:fix|repair|clean up|enhance)\w* (?:(?:this|the|my|an?|old|vintage|"
                  r"blurry|faded|damaged|scratched|torn|grainy) )+(?:photo\w*|picture|image|pic|print|scan))\b", re.I)
_CROP = re.compile(r"\b(?:crop\w*|zoom\w*|closer|further|farther)\b", re.I)
_COLOURISE = re.compile(r"\b(?:colou?ri[sz]\w*|(?:add|put|give|in|into|full) (?:it )?(?:some )?colou?rs?)\b", re.I)


def base(name):
    return re.sub(r"\.(?:safetensors|gguf|sft)$", "", re.split(r"[\\/]", str(name or ""))[-1], flags=re.I)


def find(have, stem):
    return next((n for n in have or [] if base(n).lower() == stem.lower()), "")


def left_out(text):
    """An edit that takes clothing off, or an explicit one."""
    t = text or ""
    if _OFF.search(t) or LI.adult_level([t]) == "explicit":
        return True
    return bool(_TAKE_OFF.search(t) and (CG.named_item(t) or re.search(r"\b(?:%s)\b" % "|".join(LI.ADULT_UNDRESS["garments"]), t, re.I)))


def own_pick(user_loras):
    """You added a LoRA of your own (speed LoRAs don't count): yours decides how the edit behaves."""
    return any(not _SPEED.search(base((l or {}).get("name"))) for l in user_loras or [] if (l or {}).get("name"))


def fits(card):
    """Engines the switch is shown for (the built-in H3 Image engine is known to the page itself)."""
    return card.get("id") in ("qwen21_edit", "moss_t2i", "h3_long_t2v", "h3_long_i2v")


def _moves(r):
    return bool(r["pose"] or r["facing"] or r["actions"] or r["hands"] or r["frame"] or r["fresh"] or r["expr"] or r["body"]
                or _MOVE.search(r["clean"]))


def h3_edit(text, intent, model):
    """The LoRA file (stem) for a MiniMax H3 Image edit, or ''."""
    if intent in SWAPS or left_out(text) or not base(model).lower().startswith("minimax_h3_image"):
        return ""
    if intent in H3_INTENTS:
        return H3_FIDELITY
    if intent == "edit_single":
        r = PLAIN.read(text, 1, "edit")
        if not r["removed"] and (r["pose"] or r["facing"] or r["actions"] or r["hands"] or r["place"] or r["bg"] or r["fresh"]
                                 or _MOVE.search(text or "")
                                 or (r["wear"] and r["wear_kind"] != "add")):
            return H3_FIDELITY
    return ""


def qwen_edit(text, intent, model, n_images):
    """(LoRA stem, strength, prompt to send or None) for a Qwen Image 2.1 edit of one picture, or None."""
    if n_images != 1 or not re.search(r"qwen[-_]image[-_]2\.1", base(model), re.I) or intent in SWAPS or left_out(text):
        return None
    if intent == "edit_single" and _FIX.search(text or ""):
        intent = "restore"               # "make it less blurry", "fix this old photo"
    if intent == "restore":
        if _COLOURISE.search(text or ""):
            return None                  # the helper is trained to keep the colours as they are
        return QWEN_RESTORE, 0.5 if _BLURRY.search(text or "") else 1.0, RESTORE_PRINT if _PRINT.search(text or "") else RESTORE_PROMPT
    if intent not in QWEN_INTENTS or CG.removes_person(text):      # a person removed with it on can leave a faint ghost
        return None
    r = PLAIN.read(text, 1, "edit")
    if _moves(r) or _CROP.search(text or "") or (r["place"] and not r["bg"] and intent == "edit_single") or (r["wear"] and r["wear_kind"] != "add"):
        return None                      # it resists movement; its maker says so
    return QWEN_CONSISTENCY, 1.0, None


def moss(model, width, height):
    """(LoRA stem, strength) for the MOSS SFT model, or None. 1.0 at 768 px, 1.5 at 1024 px."""
    name = base(model).lower()
    if not name.startswith("moss_image_sft") or "turbo" in name:
        return None
    return MOSS_DESTRIPE, 1.0 if float(width or 1024) * float(height or 1024) < 0.8e6 else 1.5


def attach(graph, source, name, strength):
    """One LoRA after the model loader and after any LoRAs already there. source: WF._model_source(graph)."""
    last = source
    for i in range(6):
        if "cs_lora_%d" % i in graph:
            last = "cs_lora_%d" % i
    users = [n["inputs"] for k, n in graph.items() if (n.get("inputs") or {}).get("model") == [last, 0]]
    if not source or not users:
        return False
    graph["cs_boost"] = {"class_type": "LoraLoaderModelOnly", "_meta": {"title": "Consistency boost"},
                         "inputs": {"model": [last, 0], "lora_name": name, "strength_model": strength}}
    for ins in users:
        ins["model"] = ["cs_boost", 0]
    return True


def qwen_size(graph, width, height):
    """Qwen zooms the picture when it draws at another size than the one it was shown: show Picture 1 at the size that is
    asked for and draw on exactly that. True when done."""
    enc = [k for k, n in graph.items() if n.get("class_type") == "TextEncodeQwenImage21"]
    ks = [n for n in graph.values() if n.get("class_type") == "KSampler"]
    if len(enc) != 1 or len(ks) != 1 or not width or not height:
        return False
    graph[enc[0]]["inputs"]["resolution"] = int(round(math.sqrt(float(width) * float(height)) / 32)) * 32
    old = ks[0]["inputs"]["latent_image"][0]
    ks[0]["inputs"]["latent_image"] = [enc[0], 2]
    if not any(v == [old, 0] for n in graph.values() for v in (n.get("inputs") or {}).values()):
        graph.pop(old, None)
    return True


# ------------------------------------------------------------------ outpaint (MiniMax H3 Image)
def outpaint_layout(pad, width, height, target=None):
    """pad: {'left': px, ...} in Picture 1's pixels. target (w, h): a shape you picked; the sides are grown to reach it.
    -> (pad, finished size, size the model draws at)."""
    pad = {k: int(pad.get(k) or 0) for k in ("left", "right", "top", "bottom")}
    if target and abs((target[0] / float(target[1])) / (width / float(height)) - 1) > 0.03:
        ar = target[0] / float(target[1])
        wide = ar > width / float(height)
        need = int(round(height * ar - width if wide else width / ar - height))
        a, b = ("left", "right") if wide else ("top", "bottom")
        one = [s for s in (a, b) if pad[s]]
        pad = dict(left=0, right=0, top=0, bottom=0)
        if len(one) == 1:
            pad[one[0]] = need
        else:
            pad[a], pad[b] = need // 2, need - need // 2
    w, h = width + pad["left"] + pad["right"], height + pad["top"] + pad["bottom"]
    k = min(math.sqrt(OUTPAINT_MP * 1e6 / (w * h)), OUTPAINT_SHORT / float(min(w, h)))
    draw = tuple(max(256, int(round(v * k / 32)) * 32) for v in (w, h))
    if target:
        g = math.sqrt(target[0] * target[1] / float(w * h))
        return pad, (int(round(w * g)), int(round(h * g))), draw
    return pad, (w, h), draw


def outpaint_graph(graph, pad, finished, draw, canvas, lora):
    """Rewires a filled one-picture H3 edit: gray canvas -> drawn at about 4 MP -> your own picture put back on top."""
    grown = finished[0] * finished[1] != canvas[0] * canvas[1]
    graph["cs_op_pad"] = {"class_type": "AUSBOSS_NODES_ImageCropRotatePad", "_meta": {"title": "Gray canvas"}, "inputs": {
        "image": graph["load_1"]["inputs"]["image"], "rotation_degrees": 0.0, "crop_aspect_ratio": "free", "crop_x": 0, "crop_y": 0,
        "crop_width": 0, "crop_height": 0, "pad_left": pad["left"], "pad_top": pad["top"], "pad_right": pad["right"],
        "pad_bottom": pad["bottom"], "feather": 24, "canvas_multiple": 1, "fill_color": GRAY, "resize_to_megapixels": grown,
        "megapixels": round(min(16.0, finished[0] * finished[1] / 1048576.0), 3), "resize_method": "lanczos"}}
    graph["cs_op_fit"] = {"class_type": "ImageScale", "_meta": {"title": "Canvas at 4 MP"}, "inputs": {
        "image": ["cs_op_pad", 0], "upscale_method": "lanczos", "width": draw[0], "height": draw[1], "crop": "disabled"}}
    graph["cond"]["inputs"].update({"images.image_1": ["cs_op_fit", 0], "width": draw[0], "height": draw[1]})
    graph["cs_op_back"] = {"class_type": "AUSBOSS_NODES_StitchInpaint", "_meta": {"title": "Your picture back on top"}, "inputs": {
        "stitcher": ["cs_op_pad", 2], "inpainted": ["decode", 0], "fix_edge_halo": False, "color_match": 0.0, "seam": "blend in"}}
    graph["save"]["inputs"]["images"] = ["cs_op_back", 0]
    for k in ("load_1", "rs_px_1", "rs_mult_1", "out_scale"):
        graph.pop(k, None)
    return attach(graph, "unet", lora, 1.0)


# ------------------------------------------------------------------ long MiniMax H3 videos
def long_video(graph, have, accepts):
    """Puts the steadier turbo and the Anti-Burn LoRA into a MiniMax H3 AIO long-video graph. accepts: the inputs the
    installed Speed node has. -> '' when done, or a plain reason (nothing is changed then)."""
    node = lambda cls: next((n["inputs"] for n in graph.values() if n.get("class_type") == cls), None)
    models, speed, loras = node("MiniMaxH3AIOModels"), node("MiniMaxH3AIOSpeed"), node("MiniMaxH3AIOLoras") or {}
    burn, turbo = find(have, ANTI_BURN), find(have, LONG_TURBO)
    if not models or not speed or not speed.get("speed_lora"):
        return "this workflow has no turbo to steady"
    if base(models.get("speed_lora_name")).lower() != OLD_TURBO:
        return "you picked your own turbo"
    if "later_clips_lora" not in (accepts or ()):
        return "restart ComfyUI once to load the part it needs"
    if not burn or not turbo:
        return "%s isn't in your LoRA folder" % NAMES[ANTI_BURN if not burn else LONG_TURBO]
    models["speed_lora_name"] = turbo
    speed.update(later_clips_lora=burn, later_clips_lora_strength=ANTI_BURN_STRENGTH)
    return ""


def extend_turbo(graph, have):
    """Extend Video runs on the references model: it gets that model's own version of the steadier turbo."""
    if not any((n.get("inputs") or {}).get("later_clips_lora") for n in graph.values()):
        return graph                     # made without Consistency boost
    for n in graph.values():
        ins = n.get("inputs") or {}
        if n.get("class_type") == "MiniMaxH3AIOModels" and base(ins.get("speed_lora_name")) == LONG_TURBO:
            ins["speed_lora_name"] = find(have, LONG_TURBO_REF) or ins["speed_lora_name"]
    return graph
