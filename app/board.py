"""The Manual board: any workflow laid out as steps in the order ComfyUI runs them, with a short note on every part.

Reads the workflow itself plus ComfyUI's own node definitions, so an uploaded workflow gets its board with no setup.
A node whose settings belong to different steps (an all-in-one node has the prompt, the size AND the steps) is shown as
one card per step, so every board reads the same way whatever the workflow was built from.
"""
from __future__ import annotations

import re

STAGES = [
    ("input", "Prompt & pictures", "What you want, in words and in pictures."),
    ("models", "Models", "The files that do the work."),
    ("addons", "LoRAs & model tweaks", "Small changes to the model before it starts: styles, speed-ups, patches."),
    ("size", "Size & length", "The empty canvas the model fills in."),
    ("sample", "Sampling", "Where the picture or video is made, step by step, from noise."),
    ("finish", "Finish & save", "Turns the result into something you can watch or open, then saves it."),
]

# first match wins
_STAGE_RX = [
    ("addons", re.compile(r"lora|modelpatch|modelsampling|cfgnorm|\bcache|21cache|cfgzero|skiplayer|easycache|teacache|torchcompile|"
                          r"aiospeed|referencelatentmethod|freememory", re.I)),
    ("size", re.compile(r"empty.*latent|emptylatent|imagescale|resize|scaleimage|scaletototal|resolution|latentupscale|"
                        r"aioplanner|aiolongvideo|aioseamless|getimagesize|mathexpression|cropresize", re.I)),
    ("sample", re.compile(r"latentupsampl|cropguides|concatav|separateav|previewoverride|ksampler|samplercustom|scheduler|sigmas|guider|randomnoise|^h3aio$|minimaxh3aio$", re.I)),
    ("finish", re.compile(r"vaedecode|save|createvideo|preview|combinevideo|upscalemodel|imageupscale|compositemasked|"
                          r"colormatch|latentcut", re.I)),
    ("models", re.compile(r"unetloader|cliploader|vaeloader|checkpointloader|modelloader|upscalemodelloader|aiomodels|clipvisionloader|"
                          r"gguf|loadmodel|audiovae", re.I)),
    ("input", re.compile(r"loadimage|loadvideo|loadaudio|textencode|medialoader|conditioning|reference|grounded|mask|primitive|"
                         r"string|preprocess|guide|imgtovideo|picker|moge|text|image|anypaint", re.I)),
]

# which control of the app drives each mapped value, the step it belongs to, and what it does
_SLOT = {
    "prompt": ("input", "prompt", "Prompt", "What the model should make. It's the same box as the one below."),
    "negative": ("input", "negative", "Negative prompt", "Things to avoid. Only works when CFG is above 1."),
    "images": ("input", "pictures", "Pictures", "Picture 1 is the one being edited or animated. The rest are references."),
    "media": ("input", "pictures", "Pictures", "Picture 1 is the one being edited or animated. The rest are references."),
    "videos": ("input", "pictures", "Video", "The clip this workflow works from."),
    "audios": ("input", "pictures", "Audio", "The sound this workflow works from."),
    "width": ("size", "size", "Size", "Shape and size of the result. Bigger is sharper but slower and needs more memory."),
    "height": ("size", "size", "Size", ""),
    "res_label": ("size", "size", "Size", "Shape and resolution. Bigger is sharper but slower and needs more memory."),
    "aspect_label": ("size", "size", "Size", ""),
    "megapixels": ("size", "size", "Size", "Shape and size of the result, in megapixels."),
    "size_combo": ("size", "size", "Size", "Shape and size of the result."),
    "aspect_combo": ("size", "size", "Size", "Shape of the result."),
    "length": ("size", "length", "Length", "How long the video is. Longer takes more memory and time."),
    "seconds": ("size", "length", "Length", "How long the video is. Longer takes more memory and time."),
    "seconds_frac": ("size", "length", "Length", ""),
    "clip_label": ("size", "length", "Length", "A long video is made of short clips joined with no cut."),
    "fps": ("size", "", "Frame rate", ""),
    "seed": ("sample", "seed", "Seed", "The starting noise. Same seed and settings = same result; random = a new version each time."),
    "steps": ("sample", "steps", "Steps", "How many passes it makes. More adds detail up to a point; Turbo models want about 8."),
    "cfg": ("sample", "cfg", "CFG", "How strictly it follows the prompt. Turbo models need 1; others usually 2.5 to 5."),
    "sampler": ("sample", "sampler_name", "Sampler", "The method used at each step. euler is the safe choice."),
    "scheduler": ("sample", "scheduler", "Scheduler", "How the work is shared between the steps. simple is the safe choice."),
}
_MODEL_NOTE = [
    (re.compile(r"text encoder|clip", re.I), "Reads your prompt and turns it into something the model understands. It must match the model."),
    (re.compile(r"audio vae", re.I), "Turns the finished sound data into real audio."),
    (re.compile(r"vae", re.I), "Turns the model's data into real pixels. It must match the model."),
    (re.compile(r"speed lora", re.I), "Lets the model finish in far fewer steps."),
    (re.compile(r"lora", re.I), "A small add-on that teaches the model a style, person or skill."),
    (re.compile(r"upscal", re.I), "Enlarges the result and adds detail."),
    (re.compile(r"reference model", re.I), "Used by Reference to video: it looks at your pictures the whole way through."),
    (re.compile(r".", re.I), "The main model. It decides the look, so this is the biggest choice here."),
]

# what each part does (matched on the node's type)
_NODE_NOTE = [
    (r"aiomodels", "Every model file MiniMax H3 needs, in one place."),
    (r"aioloras", "Up to four LoRAs. The LoRA button below fills these in."),
    (r"aiospeed", "Trades speed against detail for MiniMax H3."),
    (r"aioplanner", "Splits a long story into clips. Used for long videos only."),
    (r"aioseamless", "How one clip blends into the next in a long video."),
    (r"aiolongvideo", "One prompt per extra clip. The Scenes button fills these in."),
    (r"aiolivepreview", "Shows a small picture while it works. Off saves memory."),
    (r"minimaxh3aio$", "The MiniMax H3 engine: it makes the clip from everything before it."),
    (r"medialoader", "Holds the pictures, video and sound you attached."),
    (r"lora", "Adds a LoRA to the model. Strength 0 is off, 1 is full."),
    (r"modelsampling", "Shifts the effort between overall shapes and fine detail. Best left alone unless a model asks for it."),
    (r"cfgnorm", "Keeps colours and contrast from burning out when CFG is above 1."),
    (r"cache", "Reuses work between steps to go faster. Turn it down if detail suffers."),
    (r"modelpatch", "Lets the model look at your picture while it draws. ref boost sets how closely it sticks to it."),
    (r"groundedencode|anypaintencode", "Reads the prompt together with your picture, so it knows what “her” or “the red car” is."),
    (r"anypaintprepare", "Gets the painted area ready to be redrawn."),
    (r"empty.*latent", "A blank canvas of the size you picked."),
    (r"totalpixels|imagescale|resize", "Resizes your picture to a size the model works well at."),
    (r"loadimage|loadvideo|loadaudio", "Brings in the file you attached."),
    (r"textencode", "Turns your words into instructions for the model."),
    (r"referencelatent|referencetovideo", "Shows the model your pictures as references."),
    (r"conditioningzero", "An empty negative prompt, for models that don't use one."),
    (r"conditioning", "Combines the prompt with the other inputs before sampling."),
    (r"addguide", "Pins a picture to a moment in the video, such as the first or last frame."),
    (r"imgtovideo", "Starts the video from your picture. Strength sets how closely the first frame matches."),
    (r"preprocess", "Softens the picture like a video frame, so it starts moving more naturally."),
    (r"ksamplerselect", "Picks the method used at each step."),
    (r"ksampler|samplercustom", "Makes the picture: starts from noise and cleans it up step by step."),
    (r"scheduler|sigmas", "How much noise is removed at each step. Numbers go from 1 (all noise) down to 0 (finished)."),
    (r"guider", "Applies the prompt strength (CFG) at every step."),
    (r"randomnoise", "The random starting point. The seed decides it."),
    (r"vaeencode", "Turns your picture into data the model can work on."),
    (r"cropguides", "Trims the helper frames off again."),
    (r"latentupsampl", "Doubles the size between the first pass and the detail pass."),
    (r"concatav", "Puts picture and sound together so they're made in step."),
    (r"separateav", "Splits picture and sound again."),
    (r"previewoverride", "Shows a small picture while it works."),
    (r"getimagesize", "Reads the size of your picture so the canvas matches."),
    (r"optionalreference", "The person to put in."),
    (r"vaedecode", "Turns the model's data into real pixels. “Tiled” does it in pieces to save memory."),
    (r"createvideo", "Joins the frames (and sound) into a video."),
    (r"savevideo|saveimage|save", "Saves the result. Comfy Studio sorts it into your library."),
    (r"previewimage|preview", "Shows the result without saving it."),
    (r"upscal", "Enlarges the picture and adds detail."),
    (r"moge", "Works out depth and surfaces in your picture, so the new person is lit and placed correctly."),
    (r"picker", "Picks out which person in the picture is which."),
    (r"mask", "Marks which part of the picture may change."),
    (r"^primitivestringmultiline", "What you want, in your own words."),
    (r"math|primitive|getimagesize", "Works out a value the next parts need."),
]
_NODE_NOTE = [(re.compile(a, re.I), b) for a, b in _NODE_NOTE]

# plain notes for settings ComfyUI gives no tip for (matched on the input's name)
_INPUT_NOTE = [
    (r"^denoise$", "1 = start from scratch. Lower keeps more of the original picture."),
    (r"^strength(_\w+)?$", "0 = off, 1 = full effect."),
    (r"^(max_|base_)?shift$", "Higher = more effort on shapes, lower = more on fine detail."),
    (r"^batch_size$", "How many to make at once. Each one needs more memory."),
    (r"^weight_dtype$", "How precisely the model is loaded. Leave on default."),
    (r"^type$", "Which model family the text encoder is for. Must match the model."),
    (r"^device$", "Where it runs. default = graphics card."),
    (r"upscale_method|^interpolation$", "How pixels are filled in when resizing. lanczos is sharp and safe."),
    (r"^crop$", "Whether the edges may be cut off to fit the shape."),
    (r"^megapixels$", "The size your picture is scaled to before the model sees it."),
    (r"ref_boost", "How closely it sticks to your picture. Higher = closer, lower = freer to change."),
    (r"grounding", "How large your picture is when the model reads it. Larger catches small things."),
    (r"tile_size|^overlap$|temporal", "Size of the pieces it's done in. Smaller uses less memory."),
    (r"^fps$|frame_rate", "Frames per second. 24 or 25 looks like film."),
    (r"^sigmas$", "The noise level at each step, first to last."),
    (r"^(expand|grow)", "Makes the changed area bigger by this many pixels."),
    (r"feather|blur", "Softens the edge of the area so it blends in."),
    (r"img_compression", "Softens the start picture. Higher = moves more freely."),
    (r"^(width|height)$", "Size in pixels."),
]
_INPUT_NOTE = [(re.compile(a, re.I), b) for a, b in _INPUT_NOTE]


# plain names for parts and settings whose own name only makes sense to ComfyUI experts. The node's type stays in the
# tooltip, and a title somebody typed into their own workflow is left alone (see _title).
_NODE_NAME = [
    (r"^minimaxh3aio$", "MiniMax H3 engine"), (r"aiomodels", "MiniMax H3 models"), (r"aioloras", "LoRAs"),
    (r"aiospeed", "Speed & quality"), (r"aioplanner", "Story planner"), (r"aioseamless", "Joins between clips"),
    (r"aiolongvideo", "Extra clips"), (r"aiolivepreview|previewoverride", "Live preview"), (r"medialoader", "Your pictures & clips"),
    (r"ksamplerselect", "Sampling method"), (r"ksampler|samplercustom", "Sampler"), (r"randomnoise", "Starting noise"),
    (r"scheduler$|sigmas", "Step schedule"), (r"cfgguider", "Prompt strength (CFG)"), (r"guider", "Prompt guide"),
    (r"cfgnorm", "Colour protection"), (r"21cache|teacache|easycache", "Speed cache"), (r"modelsampling", "Shape / detail balance"),
    (r"^conditioningzeroout", "Empty negative prompt"), (r"groundedencode", "Prompt + your picture"), (r"textencode", "Prompt"),
    (r"editmodelpatch", "Follow your picture"),
    (r"anypaintencode", "Prompt + painted area"), (r"anypaintmodelpatch", "Painting add-on"), (r"anypaintprepare", "Painted area"),
    (r"referencelatentmethod", "How references are read"), (r"referencelatent", "Reference picture"),
    (r"referencetovideo", "References to video"), (r"addguide", "Pinned picture"), (r"imgtovideo", "Start picture"),
    (r"emptylatentaudio", "Blank sound"), (r"empty.*video", "Blank video"), (r"empty.*latent", "Blank canvas"),
    (r"latentupsampler", "Size doubler"), (r"concatav", "Join picture & sound"), (r"separateav", "Split picture & sound"),
    (r"cropguides", "Trim helper frames"), (r"ltxvconditioning", "Prompt + frame rate"), (r"ltxvpreprocess", "Soften start picture"),
    (r"totalpixels|imagescale|resizeimage", "Resize picture"), (r"getimagesize", "Picture size"), (r"growmask", "Grow the area"),
    (r"compositemasked", "Blend into the original"), (r"imagetomask|masktoimage", "Painted area"),
    (r"loadimage", "Load picture"), (r"vaedecodeaudio|audiovaedecode", "Make the sound"), (r"vaedecode", "Make the picture"),
    (r"vaeencode", "Read the picture"), (r"createvideo", "Build the video"), (r"savevideo", "Save video"), (r"saveimage", "Save picture"),
    (r"^primitivestringmultiline", "Prompt"), (r"mathexpression|^primitive", "Calculation"), (r"moge", "Depth & surfaces"),
]
_NODE_NAME = [(re.compile(a, re.I), n) for a, n in _NODE_NAME]
_INPUT_NAME = {
    "weight_dtype": "Precision", "dtype": "Precision", "type": "Model family", "device": "Runs on", "batch_size": "How many",
    "denoise": "Change amount", "strength": "Strength", "strength_model": "Strength", "upscale_method": "Resize method",
    "scale_method": "Resize method", "keep_text_encoder_loaded": "Keep text encoder in memory", "speed_lora": "Speed LoRA",
    "speed_lora_strength": "Speed LoRA strength", "spectrum": "Skip-ahead speed-up", "refine_strength": "Detail pass",
    "reference_detail": "Reference detail", "auto_prompt_format": "Format the prompt for MiniMax", "prompt_format": "Prompt format",
    "carry_over": "Frames carried over", "audio_fade": "Sound fade", "picture_blend": "Picture blend", "inpaint_target": "What to replace",
    "frame_idx": "At frame", "sigmas": "Noise levels", "img_compression": "Start picture softening", "fps": "Frames per second",
    "frame_rate": "Frames per second", "resolution_steps": "Round size to", "grounding_px": "Picture size when reading",
    "ref_boost": "Stick to the picture", "kv_cache": "Reuse reference work", "max_shift": "Shift (large pictures)",
    "base_shift": "Shift (small pictures)", "expand": "Grow by (pixels)", "tile_size": "Piece size", "overlap": "Piece overlap",
    "temporal_size": "Frames per piece", "temporal_overlap": "Frame overlap", "ref_image_size": "Reference size",
    "resize_source": "Resize to match", "boundary_redraw_px": "Edge redraw (pixels)",
}


def input_label(name):
    """"strength_2" -> "Strength 2", "weight_dtype" -> "Precision"; None = use the workflow's own word."""
    if name in _INPUT_NAME:
        return _INPUT_NAME[name]
    m = re.match(r"(.+)_(\d+|a)$", name or "")
    if m and m.group(1) in _INPUT_NAME:
        return _INPUT_NAME[m.group(1)] + " " + ("2" if m.group(2) == "a" else m.group(2))
    return None


def unused_input(cls, mode, name):
    """Values a MiniMax H3 all-in-one node has but this kind of job never reads (its pipeline.py): shown under "Not used"."""
    if not cls.startswith("MiniMaxH3AIO") or not mode:
        return False
    return ((name == "inpaint_target" and mode != "Inpainting")
            or (name == "refine_strength" and not mode.startswith("Fast"))
            or (name == "reference_detail" and not re.search(r"Reference|Edit|Extend|Inpaint", mode))
            or (name == "duration_seconds" and mode == "Image Editing"))


def stage_of(cls):
    flat = re.sub(r"[^A-Za-z0-9]", "", cls or "")
    if re.search(r"loader|aiomodels", flat, re.I) and not re.search(r"lora|image|video(?!vae)|audio(?!vae)|media", flat, re.I):
        return "models"
    for stage, rx in _STAGE_RX:
        if rx.search(flat):
            return stage
    return "input"


def node_note(cls, oi):
    flat = re.sub(r"[^A-Za-z0-9]", "", cls or "")
    for rx, txt in _NODE_NOTE if stage_of(cls) != "models" or "aiomodels" in flat.lower() else []:
        if rx.search(flat):
            return txt
    if stage_of(cls) == "models":
        return ""                      # each model file below has its own note
    d = str(((oi or {}).get(cls) or {}).get("description") or "").strip()
    return re.split(r"(?<=[.!?])\s", d)[0][:180] if d else ""


def input_note(name, tip):
    for rx, txt in _INPUT_NOTE:
        if rx.search(name or ""):
            return txt
    return tip or ""


def _links(n):
    return [(k, str(v[0])) for k, v in (n.get("inputs") or {}).items()
            if isinstance(v, list) and len(v) == 2 and isinstance(v[1], int) and not isinstance(v[0], (list, dict))]


def run_order(graph):
    """Node ids in the order ComfyUI runs them: everything a part needs comes before it."""
    out, state = [], {}

    def visit(nid):
        stack = [(nid, iter([s for _, s in _links(graph[nid])]))]
        state[nid] = 1
        while stack:
            cur, it = stack[-1]
            nxt = next((s for s in it if s in graph and s not in state), None)
            if nxt is None:
                stack.pop()
                out.append(cur)
            else:
                state[nxt] = 1
                stack.append((nxt, iter([s for _, s in _links(graph[nxt])])))
    for nid in graph:
        if nid not in state:
            visit(nid)
    return out


def used_nodes(graph, oi):
    """Nodes whose result ends up in what is saved."""
    ends = [i for i, n in graph.items() if (oi.get(n.get("class_type")) or {}).get("output_node")
            or re.search(r"save|preview", str(n.get("class_type")), re.I)]
    ends = [i for i in ends if _links(graph[i])]
    seen, todo = set(), list(ends)
    while todo:
        i = todo.pop()
        if i in seen or i not in graph:
            continue
        seen.add(i)
        todo += [s for _, s in _links(graph[i])]
    return seen or set(graph)


def _title(n, oi):
    t = ((n.get("_meta") or {}).get("title") or "").strip()
    cls = str(n.get("class_type") or "")
    shown = (oi.get(cls) or {}).get("display_name") or cls
    t = re.sub(r"^\d+\s*[·.:–-]\s+", "", t)          # "01 · Source image": the board has its own numbers

    def flat(x):
        return re.sub(r"[^a-z0-9]", "", x.lower())
    if t and flat(t) not in (flat(cls), flat(shown)) and not re.match(
            r"clip text encode|h3 aio |minimax h3 aio|fantastic h3|float \(|vae$", t, re.I):
        return t
    if re.search(r"negative", t, re.I):
        return "Negative prompt"
    if t.lower() == "vae":
        return "VAE"
    m = re.match(r"float \((.+)\)$", t, re.I)
    if m:
        return m.group(1)
    bare = re.sub(r"[^A-Za-z0-9]", "", cls)
    return next((name for rx, name in _NODE_NAME if rx.search(bare)), shown)


def build(card, graph, oi, knobs):
    """-> {"stages": [{"id", "title", "note", "parts": [...]}], "idle": [...]}.
    part: {"node", "title", "note", "gets": ["model from Load LoRA"], "controls": [...]}
    control: {"kind": "app", "control": "steps", "label", "note"} - one of the app's own controls
             {"kind": "model", "key": "0", "label", "note"}       - a model file
             {"kind": "knob", "knob": index into knobs, "note"}   - any other value in the workflow"""
    graph = {str(k): v for k, v in (graph or {}).items()}
    slots = card.get("slots") or {}
    mode = next((str(n["inputs"].get("mode") or "") for n in graph.values() if n.get("class_type") == "MiniMaxH3AIO"), "")
    by_node, placed, off = {}, set(), {}
    for name, lst in slots.items():
        rows = lst if isinstance(lst, list) else [lst]
        for i, sl in enumerate(rows):
            if not isinstance(sl, dict) or sl.get("node") is None:
                continue
            nid = str(sl["node"])
            if name == "models":
                lab = sl.get("label") or sl.get("kind") or "Model"
                note = next(t for rx, t in _MODEL_NOTE if rx.search(lab))
                is_lora = "lora" in (lab + " " + str(sl.get("input") or "")).lower()
                by_node.setdefault(nid, []).append(
                    ("addons" if is_lora else "models", {"kind": "model", "key": str(i), "label": lab, "note": note}))
            elif name in _SLOT:
                stage, ctl, lab, note = _SLOT[name]
                if not ctl or ctl in placed:
                    continue                      # several nodes follow the same control: shown once, where it's first used
                placed.add(ctl)
                by_node.setdefault(nid, []).append((stage, {"kind": "app", "control": ctl, "label": lab, "note": note}))
    for i, k in enumerate(knobs or []):
        if k.get("input") == "media_state":
            continue                                  # the app fills this in from the pictures you add
        nid = str(k["node"])
        cls = k.get("class_type") or ""
        ctl = {"kind": "knob", "knob": i, "note": input_note(k.get("input"), k.get("tip"))}
        if input_label(k.get("input")):
            ctl["label"] = input_label(k.get("input"))
        if unused_input(cls, mode, k.get("input")):
            off.setdefault(nid, []).append(ctl)
            continue
        by_node.setdefault(nid, []).append((stage_of(cls), ctl))
    used = used_nodes(graph, oi or {})
    if card.get("task") != "long":                    # wired in, but this video type never reads them
        used = {i for i in used if not re.search(r"aioplanner|aiolongvideo|aioseamless", str(graph[i].get("class_type")), re.I)}
    order = ["prompt", "negative", "pictures", "size", "length", "steps", "cfg", "sampler_name", "scheduler", "seed"]
    stages = {s: [] for s, _t, _n in STAGES}
    idle = []
    titles = {nid: _title(n, oi or {}) for nid, n in graph.items()}
    at = {name: [str(x.get("node")) for x in (v if isinstance(v, list) else [v]) if isinstance(x, dict)] for name, v in slots.items()}
    for nid in at.get("negative", []):
        if titles.get(nid) == "Prompt" and nid not in at.get("prompt", []):
            titles[nid] = "Negative prompt"
    pics = [nid for nid in dict.fromkeys(at.get("images", [])) if titles.get(nid) == "Load picture"]
    if len(pics) > 1:                                 # the same numbers as the pictures you add
        for i, nid in enumerate(pics):
            titles[nid] = "Load picture %d" % (i + 1)
    for nid in run_order(graph):
        n = graph[nid]
        cls = str(n.get("class_type") or "")
        home = stage_of(cls)
        groups = {}
        for stage, ctl in by_node.get(nid, []):
            groups.setdefault(stage, []).append(ctl)
        gets = []
        for inp, src in _links(n):
            if src in titles:
                line = "%s from %s" % (inp.replace("_", " "), titles[src])
                if line not in gets:
                    gets.append(line)
        groups.setdefault(home, [])
        for stage, _t, _n in STAGES:
            if stage not in groups:
                continue
            ctls = sorted(groups[stage], key=lambda c: order.index(c["control"]) if c.get("control") in order else
                          (-1 if c["kind"] == "model" else 99))
            part = {"node": nid, "title": titles[nid], "note": node_note(cls, oi), "gets": gets if stage == home else [],
                    "controls": ctls, "class_type": cls}
            if stage != home:
                app = [c["label"] for c in ctls if c["kind"] != "knob"]
                part["title"] = " & ".join(dict.fromkeys(app)) if 0 < len(set(app)) <= 2 else titles[nid]
                part["note"] = ""
            elif len([c for c in ctls if c["kind"] == "model"]) == 1 and stage == "models":
                part["title"] = next(c["label"] for c in ctls if c["kind"] == "model")
            prev = (stages[stage] or [None])[-1]
            if nid in used and prev and not ctls and not prev["controls"] and prev["title"] == part["title"]:
                prev["times"] = prev.get("times", 1) + 1          # "VAE Encode ×2" instead of two identical cards
                continue
            (stages[stage] if nid in used else idle).append(part)
    for nid, ctls in off.items():
        if nid in titles:
            idle.append({"node": nid, "title": titles[nid], "note": "", "gets": [], "controls": ctls,
                         "class_type": str(graph[nid].get("class_type") or "")})
    out = []
    for sid, title, note in STAGES:
        if stages[sid]:
            out.append({"id": sid, "title": title, "note": note, "parts": stages[sid]})
    return {"stages": out, "idle": [p for p in idle if p["controls"]]}


def builtin():
    """The built-in MiniMax H3 picture engine isn't a saved workflow, so its board is written out here."""
    def app(control, label=None, note=None):
        s = next((v for v in _SLOT.values() if v[1] == control), None)
        return {"kind": "app", "control": control, "label": label or (s[2] if s else control), "note": note if note is not None else (s[3] if s else "")}

    def part(title, note, controls, gets=()):
        return {"node": "", "title": title, "note": note, "gets": list(gets), "controls": controls, "class_type": ""}
    t = {s: (title, note) for s, title, note in STAGES}
    rows = [
        ("models", [part("Main model", "", [app("unet_name", "Image model", _MODEL_NOTE[-1][1])]),
                    part("Text encoder", "", [app("clip_name", "Text encoder", _MODEL_NOTE[0][1])]),
                    part("VAE", "", [app("vae_name", "VAE", _MODEL_NOTE[2][1])])]),
        ("addons", [part("LoRAs", "Add-ons that teach the model a style, person or skill.", [app("loras", "LoRAs", "")],
                         ["model from Main model"])]),
        ("input", [part("Prompt", "", [app("prompt")], ["clip from Text encoder"]),
                   part("Pictures", "", [app("pictures")]),
                   part("Prompt Enhancer", "Rewrites your prompt with more detail first, if you want it to.", [app("enhance", "Enhance", "")])]),
        ("size", [part("Canvas", "", [app("size")])]),
        ("sample", [part("Sampler", "Makes the picture: starts from noise and cleans it up step by step.",
                         [app("steps"), app("cfg"), app("sampler_name"), app("scheduler"), app("seed")],
                         ["model from LoRAs", "positive from Prompt", "latent from Canvas"])]),
        ("finish", [part("Decode & save", "Turns the result into real pixels and saves it to your library.", [],
                         ["samples from Sampler", "vae from VAE"])]),
    ]
    return {"stages": [{"id": s, "title": t[s][0], "note": t[s][1], "parts": p}
                       for s, p in sorted(rows, key=lambda r: list(t).index(r[0]))], "idle": []}
