"""Workflow registry for Comfy Studio.

Any ComfyUI workflow (UI save or "Export (API)") can be uploaded. This module:
  * converts a UI-format workflow to API format using ComfyUI's /object_info,
  * scans it and recognises the standard parts (prompt, negative, pictures, seed,
    steps, CFG, sampler, size, video length, model loaders, outputs),
  * guesses the task (text to image, edit, text to video, image to video) and
    the model family from the model file names,
  * lists node types this ComfyUI does not have,
  * fills the recognised parts at generate time.

Cards (the mapping) and graphs are plain JSON files:
  workflows/                built-in, shipped with the app (tracked in git)
  data/user_workflows/      uploaded by the user (never touched by updates)
"""
from __future__ import annotations

import copy, json, os, random, re, time, uuid
import craft as CRAFT
import plain as PLAIN

HERE = os.path.dirname(os.path.abspath(__file__))
BUILTIN_DIR = os.path.join(HERE, "workflows")
USER_DIR = os.path.join(HERE, "data", "user_workflows")

TASKS = {
    "t2i": "Text to image",
    "edit": "Image edit",
    "t2v": "Text to video",
    "i2v": "Image to video",
    "r2v": "Reference to video",
    "v2v": "Video to video",
    "other": "Other",
}
TASK_MEDIA = {"t2i": "image", "edit": "image", "t2v": "video", "i2v": "video", "r2v": "video", "v2v": "video", "other": "image"}

UI_ONLY = {"Note", "MarkdownNote", "Reroute", "PrimitiveNode", "PrimitiveStringMultiline_UI", "Label (rgthree)",
           "Fast Groups Bypasser (rgthree)", "Fast Groups Muter (rgthree)", "Bookmark (rgthree)"}

IMAGE_OUT = {"SaveImage", "PreviewImage", "Image Save", "SaveImageWebsocket", "ImageSave", "Save Image (WAS)"}
VIDEO_OUT = {"VHS_VideoCombine", "SaveVideo", "SaveWEBM", "SaveAnimatedWEBP", "SaveAnimatedPNG", "SaveVideoFile"}
IMAGE_IN = {"LoadImage", "LoadImageMask", "LoadImageOutput", "Load Image (WAS)", "LoadImageFromPath",
            "VHS_LoadImagePath", "Image Load"}
# video / audio loaders and the input that names the file
VIDEO_IN = {"LoadVideo": ("file", "video"), "VHS_LoadVideo": ("video",), "VHS_LoadVideoPath": ("video",),
            "VHS_LoadVideoFFmpeg": ("video",), "VHS_LoadVideoFFmpegPath": ("video",), "LoadVideoPath": ("video", "path")}
AUDIO_IN = {"LoadAudio": ("audio",), "VHS_LoadAudio": ("audio_file",), "VHS_LoadAudioUpload": ("audio",)}
_QUANT_TOKENS = re.compile(r"(?i)(^|[_\-. ])(bf16|fp16|fp32|fp8|fp4|nvfp4|int8|int4|w4a8|w8a8|e4m3fn|e5m2|scaled|convrot|"
                           r"mixed|pruned|gguf|q\d(_k)?(_[msl])?|q\d_\d|awq|gptq|ema|step\d+|v\d+(\.\d+)?_?)(?=$|[_\-. ])")


def pretty_model_name(fname):
    """'Krea2\\z_image_turbo_bf16.safetensors' -> 'Z Image Turbo'. Used to name a model family the app doesn't know."""
    base = re.split(r"[\\/]", str(fname or ""))[-1]
    base = re.sub(r"\.(safetensors|gguf|ckpt|pt|pth|sft|bin)$", "", base, flags=re.I)
    prev = None
    while prev != base:
        prev = base
        base = _QUANT_TOKENS.sub(" ", base)
    words = [w for w in re.split(r"[_\-\s]+", base) if w]
    filler = {"transformer", "diffusion", "model", "models", "unet", "dit", "checkpoint", "weights"}
    while len(words) > 1 and words[-1].lower() in filler:
        words.pop()
    # keep the maker's own capitals (FireRed, LTX) and only lift a lowercase first letter (ideogram4 -> Ideogram4)
    out = " ".join(w[0].upper() + w[1:] for w in words).strip()
    return out[:40] or "Custom"


STRING_SOURCES = ("PrimitiveStringMultiline", "PrimitiveString", "String Literal", "easy string", "Text Multiline",
                  "StringConstant", "StringConstantMultiline", "CR Text", "Text box")

FAMILIES = (
    ("ltx", "LTX Video"), ("wan", "Wan"), ("hunyuan", "Hunyuan"), ("minimax", "MiniMax H3"),
    ("h3_image", "MiniMax H3"), ("krea", "Krea"), ("klein", "Klein"), ("flux", "Flux"), ("qwen_image", "Qwen Image"),
    ("sdxl", "SDXL"), ("pony", "SDXL"), ("illustrious", "SDXL"), ("sd3", "SD3"), ("moss", "Moss"),
    ("cosmos", "Cosmos"), ("mochi", "Mochi"), ("hidream", "HiDream"), ("chroma", "Chroma"), ("lumina", "Lumina"),
)


# ------------------------------------------------------------------ storage
def _ensure_dirs():
    os.makedirs(USER_DIR, exist_ok=True)
    os.makedirs(BUILTIN_DIR, exist_ok=True)


def _read_json(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def _write_json(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1, ensure_ascii=False)
    os.replace(tmp, path)


def list_cards():
    _ensure_dirs()
    cards = []
    for src, folder in (("builtin", BUILTIN_DIR), ("user", USER_DIR)):
        for name in sorted(os.listdir(folder)):
            if not name.endswith(".card.json"):
                continue
            try:
                card = _read_json(os.path.join(folder, name))
            except (OSError, ValueError):
                continue
            if card.get("test_only"):
                # an upload's Test run entry: hidden; left over after 2 hours (screen closed) -> removed
                if time.time() - float(card.get("saved") or 0) > 7200:
                    for ext in (".card.json", ".graph.json"):
                        try:
                            os.remove(os.path.join(folder, name[:-len(".card.json")] + ext))
                        except OSError:
                            pass
                continue
            card["source"] = src
            cards.append(card)
    cards.sort(key=lambda c: (c.get("family") or "", c.get("task") or "", c.get("name") or ""))
    return cards


def _paths(card_id):
    safe = re.sub(r"[^A-Za-z0-9_-]", "", card_id or "")
    if not safe:
        raise ValueError("Bad workflow id.")
    for folder in (USER_DIR, BUILTIN_DIR):
        card = os.path.join(folder, safe + ".card.json")
        if os.path.isfile(card):
            return card, os.path.join(folder, safe + ".graph.json"), folder
    return None, None, None


def get(card_id):
    card_p, graph_p, folder = _paths(card_id)
    if not card_p:
        raise ValueError("That workflow was not found. It may have been deleted.")
    card = _read_json(card_p)
    card["source"] = "builtin" if folder == BUILTIN_DIR else "user"
    return card, _read_json(graph_p)


def save(card, graph):
    _ensure_dirs()
    card = dict(card)
    card["id"] = re.sub(r"[^A-Za-z0-9_-]", "", card.get("id") or "") or ("wf_" + uuid.uuid4().hex[:10])
    card["saved"] = time.time()
    card.pop("source", None)
    _write_json(os.path.join(USER_DIR, card["id"] + ".graph.json"), graph)
    _write_json(os.path.join(USER_DIR, card["id"] + ".card.json"), card)
    return card


def delete(card_id):
    card_p, graph_p, folder = _paths(card_id)
    if not card_p:
        raise ValueError("That workflow was not found.")
    if folder != USER_DIR:
        raise ValueError("Built-in workflows can't be deleted.")
    for p in (card_p, graph_p):
        try:
            os.remove(p)
        except OSError:
            pass


# ------------------------------------------------------------------ format conversion
def is_api_format(data):
    if not isinstance(data, dict) or not data:
        return False
    if "nodes" in data and "links" in data:
        return False
    return all(isinstance(v, dict) and "class_type" in v for v in data.values() if isinstance(v, dict)) and \
        any(isinstance(v, dict) and "class_type" in v for v in data.values())


def _input_specs(oi, cls):
    info = (oi or {}).get(cls) or {}
    inp = info.get("input") or {}
    order = info.get("input_order") or {}
    out = []
    for group in ("required", "optional"):
        specs = inp.get(group) or {}
        names = order.get(group) or list(specs.keys())
        for name in names:
            if name in specs:
                out.append((name, specs[name]))
    return out


def _is_widget(spec):
    if not isinstance(spec, (list, tuple)) or not spec:
        return False
    t = spec[0]
    if isinstance(t, list):
        return True  # combo list
    if t in ("INT", "FLOAT", "STRING", "BOOLEAN", "COMBO", "COMFY_DYNAMICCOMBO_V3"):
        opts = spec[1] if len(spec) > 1 and isinstance(spec[1], dict) else {}
        return not opts.get("forceInput")  # forceInput values are sockets, not widgets
    return False


def _extra_widget_count(name, spec, seed_by_name=True):
    opts = spec[1] if isinstance(spec, (list, tuple)) and len(spec) > 1 and isinstance(spec[1], dict) else {}
    n = 0
    if opts.get("control_after_generate") or (seed_by_name and spec and spec[0] == "INT" and name in ("seed", "noise_seed")):
        n += 1
    if opts.get("image_upload") or opts.get("video_upload") or opts.get("audio_upload"):
        n += 1
    return n


def _sub_specs(spec):
    """Ordered (name, spec) pairs of a dynamic-combo option's inputs."""
    out = []
    for group in ("required", "optional"):
        for k, v in ((spec or {}).get(group) or {}).items():
            out.append((k, v))
    return out


def _consume(specs, vals, seed_by_name):
    """Walk widget specs over the saved values. Returns (inputs, consumed)."""
    inputs, k = {}, 0
    for name, spec in specs:
        if isinstance(spec, (list, tuple)) and spec and spec[0] == "COMFY_DYNAMICCOMBO_V3":
            key = vals[k] if k < len(vals) else None
            if key is not None:
                inputs[name] = key
            k += 1
            opts = (spec[1] or {}).get("options") if len(spec) > 1 and isinstance(spec[1], dict) else []
            chosen = next((o for o in opts or [] if o.get("key") == key), None)
            for sub, sspec in _sub_specs((chosen or {}).get("inputs")):
                if not _is_widget(sspec):
                    continue
                if k < len(vals):
                    inputs[name + "." + sub] = vals[k]
                k += 1 + _extra_widget_count(sub, sspec, seed_by_name=False)
            continue
        if not _is_widget(spec):
            continue
        if k < len(vals):
            inputs[name] = vals[k]
        k += 1 + _extra_widget_count(name, spec, seed_by_name=seed_by_name)
    return inputs, k


def ui_to_api(ui, oi):
    """Convert a ComfyUI UI-format workflow into API format. Returns (graph, warnings)."""
    warnings = []
    if ui.get("definitions", {}).get("subgraphs"):
        warnings.append("This workflow uses subgraphs. Export it with Workflow > Export (API) in ComfyUI for best results.")
    nodes = {str(n["id"]): n for n in ui.get("nodes") or []}
    links = {}
    for l in ui.get("links") or []:
        if isinstance(l, list) and len(l) >= 5:
            links[l[0]] = (str(l[1]), l[2], str(l[3]), l[4])
        elif isinstance(l, dict):
            links[l.get("id")] = (str(l.get("origin_id")), l.get("origin_slot"), str(l.get("target_id")), l.get("target_slot"))

    def resolve(link_id, depth=0):
        """Follow reroutes and bypassed nodes back to a real output."""
        if link_id is None or link_id not in links or depth > 40:
            return None
        src, slot, _t, _s = links[link_id]
        n = nodes.get(src)
        if not n:
            return None
        if n.get("type") == "Reroute":
            ins = n.get("inputs") or []
            return resolve(ins[0].get("link") if ins else None, depth + 1)
        if n.get("mode") == 4:  # bypassed: pass through the first input of the same type
            out_type = ((n.get("outputs") or [{}])[slot] or {}).get("type") if (n.get("outputs") or []) else None
            for i in n.get("inputs") or []:
                if i.get("link") is not None and (out_type is None or i.get("type") == out_type):
                    return resolve(i.get("link"), depth + 1)
            return None
        if n.get("type") == "PrimitiveNode":
            return ("value", (n.get("widgets_values") or [None])[0])
        return [src, slot]

    graph = {}
    for nid, n in nodes.items():
        cls = n.get("type")
        if cls in UI_ONLY or n.get("mode") in (2, 4):
            continue
        if cls not in (oi or {}):
            # Unknown node: keep it so the missing-node check can report it.
            graph[nid] = {"class_type": cls, "inputs": {}, "_meta": {"title": n.get("title") or cls}}
            continue
        specs = _input_specs(oi, cls)
        wv = n.get("widgets_values")
        inputs = {}
        linked = {}
        for i in n.get("inputs") or []:
            if i.get("link") is not None:
                linked[i.get("name")] = i.get("link")
            w = i.get("widget") or {}
            if w.get("name") and i.get("link") is not None:
                linked[w["name"]] = i.get("link")
        if isinstance(wv, dict):
            for name, spec in specs:
                if _is_widget(spec) and name in wv:
                    inputs[name] = wv[name]
        else:
            vals = list(wv or [])
            # Try both seed conventions; keep the one that uses every saved value exactly.
            a, ka = _consume(specs, vals, seed_by_name=True)
            b, kb = _consume(specs, vals, seed_by_name=False)
            inputs.update(b if (kb == len(vals) and ka != len(vals)) else a)
        for name, link_id in linked.items():
            r = resolve(link_id)
            if r is None:
                continue
            if isinstance(r, tuple) and r[0] == "value":
                if r[1] is not None:
                    inputs[name] = r[1]
            else:
                inputs[name] = r
        graph[nid] = {"class_type": cls, "inputs": inputs, "_meta": {"title": n.get("title") or cls}}
    return graph, warnings


_conv = {"tried": False, "fn": None}


def _ui_converter():
    """comfy-cli's UI -> API converter (opens subgraphs). Loaded from wherever comfy-cli is installed on this PC;
    None if it isn't, and the app's own converter is used instead."""
    if _conv["tried"]:
        return _conv["fn"]
    _conv["tried"] = True
    import glob, importlib.util
    paths = []
    spec = importlib.util.find_spec("comfy_cli")
    if spec and spec.submodule_search_locations:
        paths += [os.path.join(list(spec.submodule_search_locations)[0], "workflow_to_api.py")]
    paths += glob.glob(os.path.expandvars(r"%LOCALAPPDATA%\Programs\Python\Python3*\Lib\site-packages\comfy_cli\workflow_to_api.py"))
    for path in paths:
        try:
            if os.path.isfile(path):
                sp = importlib.util.spec_from_file_location("cs_workflow_to_api", path)
                mod = importlib.util.module_from_spec(sp)
                sp.loader.exec_module(mod)
                _conv["fn"] = mod.convert_ui_to_api
                break
        except Exception:
            continue
    return _conv["fn"]


_PRIMS = ("PrimitiveInt", "PrimitiveFloat", "PrimitiveBoolean", "PrimitiveString", "PrimitiveStringMultiline")
_DROP = ("PreviewAny", "ImageCompare")


def _is_link(v):
    return isinstance(v, list) and len(v) == 2 and isinstance(v[1], int)


SIMPLIFY_MOVES = {}   # removed node id -> [(node, input), ...] that received its value (last simplify() call)


def _repoint(g, nid, idx, new):
    if idx == 0:
        SIMPLIFY_MOVES.setdefault(str(nid), [])
        for k2, n2 in g.items():
            for a2, v2 in (n2.get("inputs") or {}).items():
                if _is_link(v2) and str(v2[0]) == str(nid) and v2[1] == 0:
                    SIMPLIFY_MOVES[str(nid)].append((k2, a2))
    for n in g.values():
        for a, v in list((n.get("inputs") or {}).items()):
            if _is_link(v) and str(v[0]) == str(nid) and v[1] == idx:
                if new is None:
                    del n["inputs"][a]
                else:
                    n["inputs"][a] = copy.deepcopy(new)


def _upstream_has(g, link, words, seen=None):
    seen = seen if seen is not None else set()
    if not _is_link(link) or str(link[0]) in seen or str(link[0]) not in g:
        return False
    seen.add(str(link[0]))
    n = g[str(link[0])]
    if any(w in n.get("class_type", "") for w in words):
        return True
    return any(_upstream_has(g, v, words, seen) for v in (n.get("inputs") or {}).values())


def simplify(g, oi):
    """Tidy an uploaded graph so the app can map it like a hand-made one:
    preview-only nodes go, switches are fixed to one side (the side WITHOUT a built-in prompt enhancer, since the
    app has its own Enhance), constant primitives are written into the nodes that use them (except where a math
    node needs a connection), and anything that no longer feeds a saved output is dropped."""
    SIMPLIFY_MOVES.clear()
    for k in [k for k, n in g.items() if n.get("class_type") == "PreviewAny"]:
        _repoint(g, k, 0, (g[k].get("inputs") or {}).get("source"))
        del g[k]
    # rgthree "Any Switch": passes on its first connected input; prefer one that isn't a built-in prompt enhancer
    for k in [k for k, n in g.items() if n.get("class_type") == "Any Switch (rgthree)"]:
        ins = g[k].get("inputs") or {}
        links = [ins[a] for a in sorted(ins) if _is_link(ins[a])]
        plain = [l for l in links if not _upstream_has(g, l, ("TextGenerate",))]
        _repoint(g, k, 0, (plain or links or [None])[0])
        del g[k]
    for k in [k for k, n in g.items() if n.get("class_type") in _DROP]:
        g.pop(k, None)
    for _ in range(20):
        sw = [k for k, n in g.items() if n.get("class_type") == "ComfySwitchNode"]
        if not sw:
            break
        for k in sw:
            ins = g[k].get("inputs") or {}
            v = ins.get("switch")
            if _is_link(v):
                src = g.get(str(v[0])) or {}
                v = (src.get("inputs") or {}).get("value", True)
            val = bool(v) and str(v).lower() != "false"
            on_t, on_f = ins.get("on_true"), ins.get("on_false")
            if val and on_f is not None and _upstream_has(g, on_t, ("TextGenerate",)):
                val = False   # skip a built-in prompt enhancer
            _repoint(g, k, 0, on_t if val else on_f)
            del g[k]
    # a Resolution Selector becomes plain width / height on the nodes it fed, so the Size pill can drive them
    for k in [k for k, n in g.items() if n.get("class_type") == "ResolutionSelector"]:
        ins = g[k].get("inputs") or {}
        if any(_is_link(v) for v in ins.values()):
            continue
        try:
            a_, b_ = [float(x) for x in str(ins.get("aspect_ratio") or "1:1").split(" ")[0].split(":")]
            mp = float(ins.get("megapixels") or 1.0) * 1e6
            mult = int(ins.get("multiple") or 8) or 8
            w = int(round((mp * a_ / b_) ** 0.5 / mult) * mult)
            h = int(round((mp * b_ / a_) ** 0.5 / mult) * mult)
        except (ValueError, ZeroDivisionError):
            continue
        _repoint(g, k, 0, w)
        _repoint(g, k, 1, h)
        del g[k]
    math_fed = {str(v[0]) for n in g.values() if "MathExpression" in n.get("class_type", "")
                for v in (n.get("inputs") or {}).values() if _is_link(v)}
    for k in [k for k, n in g.items() if n.get("class_type") in _PRIMS and k not in math_fed]:
        _repoint(g, k, 0, (g[k].get("inputs") or {}).get("value"))
        # remember the folded box's title on the inputs it now fills: authors name the prompt box there
        t = ((g[k].get("_meta") or {}).get("title") or "").strip()
        if t and not t.startswith("Primitive"):
            for tk, ta in SIMPLIFY_MOVES.get(str(k), []):
                if tk in g:
                    g[tk].setdefault("_meta", {}).setdefault("from_titles", {})[ta] = t
        del g[k]
    saves = [k for k, n in g.items() if str(n.get("class_type", "")).startswith(("Save", "VHS_VideoCombine"))]
    if saves:
        for k in [k for k, n in g.items() if n.get("class_type") in ("PreviewImage", "PreviewAudio")]:
            del g[k]
    outs = [k for k, n in g.items() if (oi or {}).get(n.get("class_type"), {}).get("output_node")]
    if outs:
        keep, todo = set(), list(outs)
        while todo:
            k = str(todo.pop())
            if k in keep or k not in g:
                continue
            keep.add(k)
            todo += [v[0] for v in (g[k].get("inputs") or {}).values() if _is_link(v)]
        for k in [k for k, n in g.items() if k not in keep]:
            del g[k]
    repair_dangling(g, oi)
    ensure_saved(g)
    return g


def ensure_saved(g):
    """A workflow that only PREVIEWS its picture (Preview Image) makes nothing the app can keep: ComfyUI throws a
    preview away. With no Save node at all, the preview becomes a Save Image. Returns the nodes changed."""
    if any(str(n.get("class_type", "")).startswith(("Save", "VHS_VideoCombine")) for n in g.values()):
        return []
    changed = []
    for k, n in g.items():
        if n.get("class_type") == "PreviewImage" and _is_link((n.get("inputs") or {}).get("images")):
            n["class_type"] = "SaveImage"
            n["inputs"] = {"images": n["inputs"]["images"], "filename_prefix": "ComfyStudio/wf/preview"}
            n.setdefault("_meta", {})["title"] = "Save Image"
            changed.append(k)
    return changed


# Sampler settings to use when a link to them is lost; turbo / distilled edit models need few steps and cfg 1, and
# ComfyUI's own defaults (20 steps, cfg 8) would burn their pictures
_DANGLING_SAFE = {"steps": 20, "cfg": 4.0, "sampler_name": "euler", "scheduler": "simple", "denoise": 1.0}


def repair_dangling(g, oi, hints=None, notes=None):
    """Inputs that point at a node which isn't in the graph (a converter dropped it: muted, bypassed, or a node type
    that was missing when the workflow was read) would stop the whole workflow. Give each one a value instead:
    hints (e.g. the same model family's built-in settings), else a safe sampler value, else ComfyUI's own default.
    Returns [(node, input, value)] and adds a plain note for each."""
    fixed = []
    for nid, n in g.items():
        ins = n.get("inputs") or {}
        for a, v in list(ins.items()):
            if not (_is_link(v) and str(v[0]) not in g):
                continue
            spec = None
            schema = ((oi or {}).get(n.get("class_type")) or {}).get("input") or {}
            for part in ("required", "optional"):
                spec = spec or (schema.get(part) or {}).get(a)
            default = None
            if isinstance(spec, (list, tuple)) and spec:
                opts = spec[1] if len(spec) > 1 and isinstance(spec[1], dict) else {}
                if "default" in opts:
                    default = opts["default"]
                elif isinstance(spec[0], list) and spec[0]:
                    default = spec[0][0]
            val = (hints or {}).get(a, _DANGLING_SAFE.get(a, default))
            if val is None:
                del ins[a]
                fixed.append((nid, a, None))
                continue
            ins[a] = val
            fixed.append((nid, a, val))
    if fixed and notes is not None:
        notes.append("This workflow had lost a connection for %s, so Comfy Studio filled in %s. Change them with the "
                     "workflow's knobs if the result looks off." % (
                         ", ".join(sorted({a for _n, a, _v in fixed})),
                         ", ".join("%s %s" % (a, v) for _n, a, v in fixed if v is not None)))
    return fixed


def app_mode_inputs(data):
    """ComfyUI App Mode (frontend 1.41.13+): the inputs the workflow's author exposed, as [(node_id, widget)]."""
    try:
        if isinstance(data, (bytes, str)):
            data = json.loads(data)
        lin = ((data or {}).get("extra") or {}).get("linearData") or {}
        return [(str(i[0]), str(i[1])) for i in (lin.get("inputs") or []) if isinstance(i, (list, tuple)) and len(i) >= 2]
    except Exception:
        return []


_APP_KIND = {"seed": "seed", "noise_seed": "seed", "steps": "steps", "cfg": "cfg", "denoise": "denoise",
             "sampler_name": "sampler", "scheduler": "scheduler", "width": "width", "height": "height",
             "length": "length", "frames": "length", "num_frames": "length", "batch_size": None}


def apply_app_mode(card, graph, picks, oi):
    """Use the author's App Mode choices for the mapping (they decide; the auto-detection fills the rest)."""
    if not picks:
        return 0
    slots = card.setdefault("slots", {})
    used, texts, images = 0, [], []
    for nid, w in picks:
        targets = []
        if nid in graph and w in (graph[nid].get("inputs") or {}):
            targets = [(nid, w)]
        elif nid in SIMPLIFY_MOVES:                       # a folded text box / number: follow it to where it went
            targets = SIMPLIFY_MOVES[nid]
        else:                                            # a widget promoted from inside a grouped node
            targets = [(k, w) for k, n in graph.items() if k.startswith(nid + ":") and w in (n.get("inputs") or {})]
        targets = [(k, i) for k, i in targets if k in graph]   # only nodes that are still in the tidied graph
        for node, inp in targets[:1]:
            n = graph.get(node) or {}
            ct = n.get("class_type", "")
            title = ((n.get("_meta") or {}).get("title") or "").lower()
            if ct == "LoadImage" and inp == "image":
                images.append({"node": node, "input": "image", "label": "Picture %d" % (len(images) + 1)})
            elif inp in _APP_KIND and _APP_KIND[inp]:
                slots[_APP_KIND[inp]] = [{"node": node, "input": inp, "label": inp.replace("_", " ").title()}]
            elif isinstance(n.get("inputs", {}).get(inp), str) and inp in ("text", "prompt", "value", "string", "text_g", "text_l"):
                texts.append(({"node": node, "input": inp, "label": "Prompt"}, "neg" in title))
            else:
                continue
            used += 1
    pos = [t for t, neg in texts if not neg]
    neg = [t for t, neg in texts if neg]
    if pos:
        slots["prompt"] = pos[:1]
    if neg:
        slots["negative"] = neg[:1]
    if images:
        slots["images"] = images
        card["picture_min"] = card.get("picture_min") or 1
        card["picture_max"] = max(card.get("picture_max") or 0, len(images))
    if used:
        card["app_mode"] = True
        card["notes"] = [x for x in (card.get("notes") or []) if "No prompt box" not in x or not pos]
    return used


def _link_parts(l):
    """(id, origin_id, origin_slot, target_id, target_slot) from a list-style or dict-style link."""
    if isinstance(l, list) and len(l) >= 5:
        return l[0], l[1], l[2], l[3], l[4]
    if isinstance(l, dict):
        return l.get("id"), l.get("origin_id"), l.get("origin_slot"), l.get("target_id"), l.get("target_slot")
    return None


def _set_link_origin(l, origin_id, origin_slot):
    if isinstance(l, list):
        l[1], l[2] = origin_id, origin_slot
    elif isinstance(l, dict):
        l["origin_id"], l["origin_slot"] = origin_id, origin_slot


def _prepare_ui_level(nodes, links, oi):
    """One graph level (the top or one subgraph), edited in place:
    * KJNodes SetNode passes its value straight through: anything wired OUT of a SetNode (not via a GetNode) is
      re-wired to whatever feeds the SetNode. Converters drop SetNodes as screen-only, which cut those wires
      (a video save fed from Set_video_1 lost its pictures and the whole workflow was thrown away).
    * screen-only nodes that ComfyUI never runs (rgthree Label / Fast Groups buttons / Bookmark, Notes, and any
      node type this ComfyUI doesn't know that nothing reads from) are removed, so they aren't reported missing."""
    by_id = {str(n.get("id")): n for n in nodes}
    lmap = {}
    for l in links:
        p = _link_parts(l)
        if p:
            lmap[p[0]] = l

    def source_of(link_id, depth=0):
        l = lmap.get(link_id)
        if l is None or depth > 40:
            return None
        _id, o, os_, _t, _ts = _link_parts(l)
        n = by_id.get(str(o))
        if n is not None and n.get("type") == "SetNode":
            ins = n.get("inputs") or []
            return source_of(ins[0].get("link"), depth + 1) if ins and ins[0].get("link") is not None else None
        return (o, os_)

    for l in links:
        p = _link_parts(l)
        if not p:
            continue
        n = by_id.get(str(p[1]))
        if n is not None and n.get("type") == "SetNode":
            src = source_of(p[0])
            if src:
                _set_link_origin(l, src[0], src[1])
    # who reads from whom (after the re-wiring)
    read_from = set()
    for l in links:
        p = _link_parts(l)
        if p and str(p[3]) in by_id:
            read_from.add(str(p[1]))
    drop = set()
    for nid, n in by_id.items():
        t = n.get("type") or ""
        if t in UI_ONLY and t not in ("Reroute", "PrimitiveNode"):   # those carry a wire / value: converters follow them
            drop.add(nid)
        elif oi is not None and t not in oi and not _is_subgraph_type(t) and t not in ("SetNode", "GetNode") \
                and nid not in read_from and not (n.get("outputs") and any((o or {}).get("links") for o in n["outputs"])):
            # unknown to ComfyUI and nothing reads from it: a screen-only helper (comparer, label ...), not a
            # missing node that matters
            drop.add(nid)
    if drop:
        nodes[:] = [n for n in nodes if str(n.get("id")) not in drop]
        links[:] = [l for l in links if (_link_parts(l) or (0, 0, 0, 0, 0))[1] is not None
                    and str(_link_parts(l)[1]) not in drop and str(_link_parts(l)[3]) not in drop]
    return len(drop)


def _is_subgraph_type(t):
    return bool(re.fullmatch(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", str(t or "")))


def prepare_ui(data, oi):
    """Clean a UI-format workflow before it is converted (see _prepare_ui_level). Returns the cleaned copy."""
    data = copy.deepcopy(data)
    _prepare_ui_level(data.setdefault("nodes", []), data.setdefault("links", []), oi)
    for sg in ((data.get("definitions") or {}).get("subgraphs") or []):
        _prepare_ui_level(sg.setdefault("nodes", []), sg.setdefault("links", []), oi)
    return data


_OUT_HINT = re.compile(r"^(Save|VHS_VideoCombine|PreviewImage)|StreamLive.*VHS|VideoCombine", re.I)


def _node_xy(n):
    p = n.get("pos")
    if isinstance(p, dict):
        p = [p.get("0"), p.get("1")]
    try:
        return float(p[0]), float(p[1])
    except (TypeError, ValueError, IndexError):
        return None


def _in_group(n, g):
    xy, b = _node_xy(n), g.get("bounding") or []
    if not xy or len(b) < 4:
        return False
    return b[0] <= xy[0] <= b[0] + b[2] and b[1] <= xy[1] <= b[1] + b[3]


def sections(data):
    """A 'toolbox' workflow keeps several workflows in one file, each in its own group, with all but one (or all)
    switched off (rgthree group buttons). Returns [{"id", "title", "on"}] for the groups that make a result, when
    that's what this file is; [] for a normal workflow."""
    if not isinstance(data, dict) or "nodes" not in data:
        return []
    nodes = data.get("nodes") or []
    groups = data.get("groups") or []
    if len(groups) < 2 or not nodes:
        return []
    off = sum(1 for n in nodes if n.get("mode") in (2, 4))
    out = []
    for i, g in enumerate(groups):
        inside = [n for n in nodes if _in_group(n, g)]
        if len(inside) < 3 or not any(_OUT_HINT.search(str(n.get("type") or "")) for n in inside):
            continue
        on = sum(1 for n in inside if n.get("mode", 0) == 0)
        out.append({"id": i, "title": (g.get("title") or "Part %d" % (i + 1)).strip(), "nodes": len(inside),
                    "on": on >= max(3, len(inside) // 2)})
    # only a toolbox when at least two separate parts make results and a good share of the file is switched off
    if len(out) < 2 or off < max(10, len(nodes) // 4):
        return []
    return out


def enable_section(data, section_id, prune=False):
    """Switch on one part of a toolbox workflow (every node in that group) and switch off the other parts' nodes,
    so only that part runs. Shared nodes outside every part keep the author's setting."""
    data = copy.deepcopy(data)
    groups = data.get("groups") or []
    try:
        g = groups[int(section_id)]
    except (TypeError, ValueError, IndexError):
        raise ValueError("That part of the workflow wasn't found. Upload the file again.")
    parts = [x for x in sections(data) if x["id"] != int(section_id)]
    others = [groups[x["id"]] for x in parts]
    gb = g.get("bounding") or [0, 0, 0, 0]

    def within(o):        # a smaller group drawn inside this part: an optional add-on (speed-up, Sage ...)
        b = o.get("bounding") or []
        return (o is not g and len(b) >= 4 and b[0] >= gb[0] and b[1] >= gb[1]
                and b[0] + b[2] <= gb[0] + gb[2] and b[1] + b[3] <= gb[1] + gb[3] and b[2] * b[3] < gb[2] * gb[3])
    addons = [o for o in groups if within(o)]
    defs = {sg.get("id"): sg for sg in ((data.get("definitions") or {}).get("subgraphs") or [])}

    def switch_on_inside(sub_id, seen):
        sg = defs.get(sub_id)
        if not sg or sub_id in seen:
            return
        seen.add(sub_id)
        for inner in sg.get("nodes") or []:
            if inner.get("mode") in (2, 4):
                inner["mode"] = 0          # the group buttons also switch off everything inside a grouped node
            if inner.get("type") in defs:
                switch_on_inside(inner.get("type"), seen)

    for n in data.get("nodes") or []:
        if _in_group(n, g):
            if any(_in_group(n, a) for a in addons):
                continue                   # optional add-on: keep it as the author left it
            if n.get("mode") in (2, 4):
                n["mode"] = 0
            if n.get("type") in defs:
                switch_on_inside(n.get("type"), set())
        elif any(_in_group(n, o) for o in others):
            n["mode"] = 4
    if prune:
        # the other parts are switched off anyway: leave them out so ComfyUI's page reads the file ~10x faster.
        # SetNodes stay (a part may read a shared value through a GetNode).
        gone = {str(n.get("id")) for n in data.get("nodes") or []
                if not _in_group(n, g) and any(_in_group(n, o) for o in others) and n.get("type") != "SetNode"}
        data["nodes"] = [n for n in data.get("nodes") or [] if str(n.get("id")) not in gone]
        data["links"] = [l for l in data.get("links") or []
                         if (_link_parts(l) and str(_link_parts(l)[1]) not in gone and str(_link_parts(l)[3]) not in gone)]
        data["groups"] = [x for x in groups if x is g or within(x)]
        used = set()

        def mark(t):
            if t in defs and t not in used:
                used.add(t)
                for inner in defs[t].get("nodes") or []:
                    mark(inner.get("type"))
        for n in data["nodes"]:
            mark(n.get("type"))
        if (data.get("definitions") or {}).get("subgraphs"):
            data["definitions"]["subgraphs"] = [sg for sg in data["definitions"]["subgraphs"] if sg.get("id") in used]
    return data


USE_COMFY_PAGE = True
LAST_PAGE_ERROR = {"text": ""}


def missing_in_ui(data, oi):
    """Node types a UI-format workflow needs that this ComfyUI doesn't have. Screen-only helpers (labels, group
    buttons, comparers: unknown types nothing reads from) and switched-off nodes don't count."""
    if not oi:
        return []
    found = set()

    def level(nodes, links):
        reads = set()
        for l in links or []:
            p = _link_parts(l)
            if p:
                reads.add(str(p[1]))
        for n in nodes or []:
            t = n.get("type") or ""
            if not t or t in oi or t in UI_ONLY or _is_subgraph_type(t) or t in ("SetNode", "GetNode"):
                continue
            if n.get("mode") in (2, 4):
                continue
            if str(n.get("id")) not in reads and not any((o or {}).get("links") for o in (n.get("outputs") or [])):
                continue
            found.add(t)
    level(data.get("nodes"), data.get("links"))
    for sg in ((data.get("definitions") or {}).get("subgraphs") or []):
        level(sg.get("nodes"), sg.get("links"))
    return sorted(found)


def plain_part_name(title):
    """'TEXT TO VIDEO' -> 'Text to video' (words with digits keep their capitals: 'H3', 'SDXL 1.0')."""
    words = re.sub(r"[_\-]+", " ", str(title or "")).split()
    out = []
    for i, w in enumerate(words):
        if re.search(r"\d", w):
            out.append(w.upper())
        else:
            out.append(w.capitalize() if i == 0 else w.lower())
    return " ".join(out) or "Workflow"


_PLAIN_TASK = {"t2i": "Makes a picture from your words", "edit": "Changes a picture you give it",
               "t2v": "Makes a video from your words", "i2v": "Turns a picture into a video",
               "r2v": "Makes a video from your pictures", "v2v": "Changes a video you give it",
               "long": "Makes a long video from your words", "other": "Makes something from your settings"}


def plain_what(card):
    """One short sentence a beginner understands: what it makes and what they can change in the app."""
    s = card.get("slots") or {}
    can = []
    if s.get("prompt"):
        can.append("your prompt")
    n_pics = len(s.get("images") or [])
    if n_pics:
        can.append("%d picture%s" % (n_pics, "" if n_pics == 1 else "s"))
    elif s.get("media"):
        can.append("pictures (up to %d)" % int((s.get("media") or {}).get("max") or 9))
    if s.get("width") or s.get("megapixels") or s.get("size_combo") or s.get("aspect_combo") or s.get("res_label"):
        can.append("size")
    if s.get("length") or s.get("seconds"):
        can.append("length")
    if s.get("seed"):
        can.append("seed")
    if s.get("steps"):
        can.append("steps")
    if s.get("loras"):
        can.append("LoRAs")
    first = _PLAIN_TASK.get(card.get("task") or "other", _PLAIN_TASK["other"])
    text = first + (". You control: " + ", ".join(can) + "." if can else ".")
    if card.get("native_mask"):
        text += " You paint the area to change: tap Inpaint on Picture 1 before you send."
    pmin = int(card.get("picture_min") or 0)
    if pmin >= 2:
        text += " It needs %d pictures." % pmin
    return text


def load_any(data, oi, section=None):
    """Accept UI or API JSON (dict or text). Returns (api_graph, warnings).
    section: for a toolbox workflow, the part to use (see sections())."""
    if isinstance(data, (bytes, str)):
        data = json.loads(data)
    if isinstance(data, dict) and "nodes" in data and not is_api_format(data):
        if section is not None and section != "":
            data = enable_section(data, section, prune=True)
        # 1st choice: ComfyUI's own page converts it, exactly like its Export (API) button (every custom node's
        # own code is loaded there, so Set/Get, group buttons, subgraphs and odd widgets come out right)
        if USE_COMFY_PAGE and oi:
            try:
                import comfy_convert
                g = comfy_convert.convert(data)
                outs = [v for v in g.values() if (oi.get(v.get("class_type")) or {}).get("output_node")
                        or _OUT_HINT.search(str(v.get("class_type") or ""))]
                if outs and not any(_is_link(x) for v in outs for x in (v.get("inputs") or {}).values()):
                    g = None      # nothing reaches a save node: a hand-made file without wire details -> other converter
                if g:
                    for k, v in g.items():
                        v.setdefault("_meta", {}).setdefault("title", v.get("class_type"))
                    note = (["Grouped nodes (subgraphs) were opened automatically."]
                            if (data.get("definitions") or {}).get("subgraphs") else [])
                    g = simplify(g, oi)
                    for t in missing_in_ui(data, oi):   # after tidying, so the missing-node check still sees them
                        if not any(v.get("class_type") == t for v in g.values()):
                            g["missing_%s" % re.sub(r"\W+", "_", t)] = {"class_type": t, "inputs": {}, "_meta": {"title": t}}
                    return g, note
            except Exception as e:
                LAST_PAGE_ERROR["text"] = "%s: %s" % (type(e).__name__, str(e)[:200])
        data = prepare_ui(data, oi)
    if isinstance(data, dict) and "prompt" in data and is_api_format(data.get("prompt")):
        data = data["prompt"]  # a saved /prompt body
    if is_api_format(data):
        g = {str(k): v for k, v in data.items() if isinstance(v, dict) and "class_type" in v}
        return simplify(g, oi), []
    if isinstance(data, dict) and "nodes" in data:
        conv = _ui_converter() if oi else None
        if conv:
            try:
                g = {str(k): v for k, v in conv(copy.deepcopy(data), oi).items() if isinstance(v, dict) and "class_type" in v}
                if g:
                    note = (["Grouped nodes (subgraphs) were opened automatically."]
                            if (data.get("definitions") or {}).get("subgraphs") else [])
                    return simplify(g, oi), note
            except Exception as e:
                log_warn = "The full converter couldn't read this file (%s); used the basic one." % str(e)[:120]
                g, w = ui_to_api(data, oi)
                return simplify(g, oi), [log_warn] + w
        g, w = ui_to_api(data, oi)
        return simplify(g, oi), w
    raise ValueError("This doesn't look like a ComfyUI workflow file.")


# ------------------------------------------------------------------ model family profiles
_profiles = {"t": 0, "list": []}


def profiles():
    path = os.path.join(HERE, "model_families.json")
    try:
        mt = os.path.getmtime(path)
        if mt != _profiles["t"]:
            _profiles.update(t=mt, list=_read_json(path).get("families") or [])
    except (OSError, ValueError):
        pass
    return _profiles["list"]


def match_profile(model_names, media=None):
    """First family whose match strings appear in the workflow's model file names."""
    text = " ".join(str(n or "").lower() for n in model_names)
    for p in profiles():
        if media and p.get("media") and p["media"] != media:
            continue
        if any(m in text for m in p.get("match") or []):
            return p
    return None


def frames_for(seconds, fps, rule=""):
    f = max(1, int(round(float(seconds) * float(fps))))
    if rule == "8n+1":
        return max(9, int(round((f - 1) / 8.0)) * 8 + 1)
    if rule == "4n+1":
        return max(5, int(round((f - 1) / 4.0)) * 4 + 1)
    return f


LORA_LOADERS = ("UNETLoader", "UnetLoaderGGUF", "CheckpointLoaderSimple", "LTXInt8CheckpointLoader", "UNETLoaderMultiGPU",
                "CheckpointLoader", "ImageOnlyCheckpointLoader")


def _short(name):
    return re.sub(r"\.(safetensors|ckpt|pt|bin)$", "", str(name).replace("\\", "/").split("/")[-1], flags=re.I)


def _model_source(graph):
    """The node that loads the diffusion model: a known loader, else any node feeding a 'model' input that has no
    'model' input of its own (a wrapper's loader the app doesn't know by name)."""
    loader = next((k for k, v in graph.items() if v.get("class_type") in LORA_LOADERS), None)
    if loader:
        return loader
    fed = {}
    for k, v in graph.items():
        val = (v.get("inputs") or {}).get("model")
        if isinstance(val, list) and len(val) == 2 and val[1] == 0:
            fed[str(val[0])] = fed.get(str(val[0]), 0) + 1
    for k in sorted(fed, key=lambda x: -fed[x]):
        n = graph.get(k) or {}
        if "model" not in (n.get("inputs") or {}) and "loader" in str(n.get("class_type") or "").lower():
            return k
    return None


def inject_loras(graph, loras, card=None, notes=None):
    """Add the user's LoRAs. MiniMax H3 AIO: its spare LoRA slots. rgthree Power Lora Loader: its next free rows.
    Anything else: a LoraLoaderModelOnly chain right after the model loader, with every model consumer re-pointed to
    the end of the chain. LoRAs that can't be added are named in notes (never dropped without a word)."""
    notes = notes if notes is not None else []
    loras = [l for l in (loras or []) if l and l.get("name") and l.get("name") != "None"]
    if len(loras) > 6:
        notes.append("Only 6 LoRAs fit, so these weren't loaded: %s." % ", ".join(_short(l["name"]) for l in loras[6:]))
        loras = loras[:6]
    if not loras:
        return []
    aio_l = _find(graph, "MiniMaxH3AIOLoras")
    if aio_l:
        ins = graph[aio_l]["inputs"]
        free = [i for i in (2, 3, 4) if not ins.get("lora_%d" % i) or ins.get("lora_%d" % i) == "None"]
        used = []
        for l, i in zip(loras, free):
            ins["lora_%d" % i] = l["name"]
            ins["strength_%d" % i] = float(l.get("strength", 1.0))
            used.append(l["name"])
        if len(used) < len(loras):
            notes.append("The MiniMax all-in-one node had no free LoRA slot for: %s."
                         % ", ".join(_short(l["name"]) for l in loras[len(used):]))
        return used
    power = next((k for k, v in graph.items() if v.get("class_type") == "Power Lora Loader (rgthree)"), None)
    if power:
        ins = graph[power].setdefault("inputs", {})
        taken = {(v or {}).get("lora") for k, v in ins.items() if k.lower().startswith("lora_") and isinstance(v, dict)
                 and (v or {}).get("on")}
        n = max([int(m.group(1)) for m in (re.match(r"lora_(\d+)$", k, re.I) for k in ins) if m] + [0])
        used = []
        for l in loras:
            if l["name"] in taken:   # already on in the workflow: just its strength
                for k, v in ins.items():
                    if isinstance(v, dict) and v.get("lora") == l["name"]:
                        v["strength"] = float(l.get("strength", 1.0))
                used.append(l["name"])
                continue
            n += 1
            ins["lora_%d" % n] = {"on": True, "lora": l["name"], "strength": float(l.get("strength", 1.0))}
            used.append(l["name"])
        return used
    loader = _model_source(graph)
    if not loader:
        notes.append("This workflow has no model loader Comfy Studio can add LoRAs to, so these weren't loaded: %s."
                     % ", ".join(_short(l["name"]) for l in loras))
        return []
    src = [loader, 0]
    for i, l in enumerate(loras):
        nid = "cs_lora_%d" % i
        graph[nid] = {"class_type": "LoraLoaderModelOnly",
                      "inputs": {"model": src, "lora_name": l["name"], "strength_model": float(l.get("strength", 1.0))}}
        src = [nid, 0]
    for k, v in graph.items():
        if k.startswith("cs_lora_"):
            continue
        for name, val in (v.get("inputs") or {}).items():
            if isinstance(val, list) and len(val) == 2 and str(val[0]) == str(loader) and val[1] == 0 and name == "model":
                v["inputs"][name] = list(src)
    return [l["name"] for l in loras]


# ------------------------------------------------------------------ MiniMax H3 AIO (all-in-one node)
# mode -> (task, min pictures, max pictures, media, fast)
AIO_MODES = {
    "Text to Video": ("t2v", 0, 0, "video", False),
    "Fast Text to Video": ("t2v", 0, 0, "video", True),
    "Image to Video / First-Last Frame": ("i2v", 1, 2, "video", False),
    "Fast Image to Video": ("i2v", 1, 2, "video", True),
    "References to Video": ("r2v", 1, 9, "video", False),
    "Fast References to Video": ("r2v", 1, 9, "video", True),
    "Long Text to Video": ("long", 0, 0, "video", False),
    "Long Image to Video": ("long", 1, 1, "video", False),
    "Image Editing": ("edit", 1, 9, "image", False),
    "Extend Video": ("other", 0, 0, "video", False),
    "Inpainting": ("other", 1, 1, "image", False),
}
AIO_RES = {"480p": "480p (0.4 MP)", "576p": "576p (0.6 MP)", "720p": "720p (0.9 MP)", "832p": "832p (1.2 MP)", "1080p": "1080p (2.0 MP)"}
AIO_ASPECT = {"16:9": "16:9 landscape", "9:16": "9:16 portrait", "1:1": "1:1 square", "4:3": "4:3", "3:4": "3:4", "match": "Match input"}


def _find(graph, cls):
    return next((k for k, v in graph.items() if v.get("class_type") == cls), None)


def aio_card(graph):
    """Exact mapping for a MiniMax H3 AIO workflow (built-in or uploaded): which inputs the app controls,
    how many pictures the chosen mode takes, its lengths / sizes and output kind."""
    aio = _find(graph, "MiniMaxH3AIO")
    if not aio:
        return None
    ins = graph[aio].get("inputs") or {}
    mode = ins.get("mode") or "Text to Video"
    task, pmin, pmax, media, fast = AIO_MODES.get(mode, ("other", 0, 0, "video", False))
    long = mode.startswith("Long")
    slot = lambda node, inp, label, **x: dict({"node": node, "input": inp, "label": label}, **x)
    slots = {
        "seed": [slot(aio, "seed", "Seed")],
        "negative": [slot(aio, "negative_prompt", "Negative prompt")],
        "negative_flag": [slot(aio, "use_negative", "Use negative")],
        "res_label": slot(aio, "resolution", "Resolution", map=AIO_RES),
        "aspect_label": slot(aio, "aspect_ratio", "Aspect", map=AIO_ASPECT),
        "models": [],
    }
    defaults = {"seed": 0}
    if "cfg" in ins:
        slots["cfg"] = [slot(aio, "cfg", "CFG")]
        defaults["cfg"] = float(ins["cfg"])
    speed = _find(graph, "MiniMaxH3AIOSpeed")
    if speed and "steps" in (graph[speed].get("inputs") or {}):
        slots["steps"] = [slot(speed, "steps", "Steps")]
        defaults["steps"] = int(graph[speed]["inputs"]["steps"])
    planner = _find(graph, "MiniMaxH3AIOPlanner")
    if long and planner:
        slots["prompt"] = [slot(planner, "story", "Story")]
        slots["seconds"] = [slot(planner, "total_seconds", "Total length")]
        slots["clip_label"] = slot(planner, "seconds_per_clip", "Seconds per clip",
                                   map={"5": "5 s - fastest, most control", "7": "7 s", "10": "10 s", "15": "15 s - longest H3 clip"})
    else:
        slots["prompt"] = [slot(aio, "prompt", "Prompt")]
        if media == "video":
            slots["seconds"] = [slot(aio, "duration_seconds", "Length")]
    media_node = _find(graph, "MiniMaxH3MediaLoader")
    if pmax and media_node:
        slots["media"] = slot(media_node, "media_state", "Pictures", max=pmax)
    models = _find(graph, "MiniMaxH3AIOModels")
    if models:
        for inp, label, kind in (("model_text_image", "Video model (text / image)", "model"), ("model_references", "Reference model", "model"),
                                 ("text_encoder", "Text encoder", "text encoder"), ("video_vae", "Video VAE", "vae"),
                                 ("audio_vae", "Audio VAE", "vae"), ("image_vae", "Image VAE", "vae"),
                                 ("speed_lora_name", "Speed LoRA", "lora")):
            if inp in (graph[models].get("inputs") or {}):
                slots["models"].append(slot(models, inp, label, kind=kind, class_type="MiniMaxH3AIOModels",
                                            value=graph[models]["inputs"][inp], title="MiniMax H3 models"))
    loras = _find(graph, "MiniMaxH3AIOLoras")
    if loras:
        for i in range(1, 5):
            inp = "lora_%d" % i
            if inp in (graph[loras].get("inputs") or {}):
                slots["models"].append(slot(loras, inp, "LoRA %d" % i, kind="lora", class_type="MiniMaxH3AIOLoras",
                                            value=graph[loras]["inputs"][inp], title="LoRAs"))
    out_cls = "SaveVideo" if media == "video" else "SaveImage"
    out = _find(graph, out_cls)
    if long:
        lengths, res, limits = [10, 15, 20, 30], ["480p", "576p"], {"480p": 30, "576p": 20}
    elif media == "image":
        lengths, res, limits = [], ["720p", "1080p"], {}
    elif fast:
        lengths, res, limits = [3, 5, 8, 10], ["720p", "832p"], {"720p": 8, "832p": 5}
    else:
        lengths, res, limits = [3, 5, 8, 10], ["480p", "720p"], {"480p": 10, "576p": 8, "720p": 5}
    return {
        "family": "MiniMax H3", "task": task, "media": media, "aio_mode": mode,
        "all_resolutions": list(AIO_RES.keys()),
        "picture_min": pmin, "picture_max": pmax,
        "lengths": lengths, "default_length": (15 if long else 5) if lengths else None,
        "resolutions": res, "default_resolution": res[0],
        "aspects": ["16:9", "9:16", "1:1", "4:3", "3:4"] + (["match"] if pmin else []),
        "limits": limits,
        "needs": {"vram_gb": 8, "ram_gb": 30, "profile": "h3",
                  "note": "Needs ComfyUI started in MiniMax H3 mode (run_comfyui_minimax_h3.bat) and about 30 GB of system RAM."},
        "prompt_style": "h3",
        "prompt_trigger": "r34l1sm" if "realism" in str((graph.get(loras) or {}).get("inputs", {}).get("lora_1", "")).lower() else "",
        "slots": slots,
        "outputs": [{"node": out, "kind": media, "class_type": out_cls}] if out else [],
        "defaults": defaults,
        "sampling_note": ("MiniMax H3 video: %s steps with the turbo speed LoRA and CFG %s. No sampler or scheduler to choose; "
                          "the AIO node handles them." % (defaults.get("steps", 8), defaults.get("cfg", 1.5))),
    }


# ------------------------------------------------------------------ requirements
CORE_PREFIXES = ("comfy_extras", "nodes")
MODEL_FOLDERS = {"model": "diffusion_models", "text encoder": "text_encoders", "vae": "vae", "lora": "loras"}


def requirements(graph, card, oi):
    """What a workflow needs: node packs (by class type, filled in by the server) and model files."""
    nodes = sorted({n.get("class_type") for n in graph.values() if n.get("class_type")})
    custom = []
    for cls in nodes:
        mod = str(((oi or {}).get(cls) or {}).get("python_module") or "")
        if mod and not mod.startswith(CORE_PREFIXES):
            custom.append({"class_type": cls, "module": mod.split(".")[-1] if mod.startswith("custom_nodes") else mod})
    # Only LoRAs travel with a workflow. Diffusion models, text encoders and VAEs are the user's own choice
    # (picked in Settings), so they are never listed as something to install.
    loras = []
    seen = set()
    for m in ((card.get("slots") or {}).get("models") or []):
        v = m.get("value")
        if (m.get("kind") or "") != "lora" or not v or v == "None" or v in seen:
            continue
        seen.add(v)
        loras.append({"file": v, "kind": "lora", "folder": "loras"})
    return {"custom_nodes": custom, "loras": loras}


# ------------------------------------------------------------------ scanning
def _title(node):
    return ((node.get("_meta") or {}).get("title") or node.get("class_type") or "").strip()


def _consumers(graph):
    """node_id -> list of (consumer_id, input_name)."""
    out = {}
    for nid, n in graph.items():
        for name, v in (n.get("inputs") or {}).items():
            if isinstance(v, list) and len(v) == 2 and str(v[0]) in graph:
                out.setdefault(str(v[0]), []).append((nid, name))
    return out


def _polarity(graph, cons, start):
    """Walk downstream from a text encoder: does its text reach a positive or a negative input?
    A ConditioningZeroOut output is an emptied copy (the common FLUX / Klein / LTX way to make a blank negative from
    the positive), so it says nothing about this text and is not followed. Reaching a positive input wins."""
    seen, stack, found = set(), [start], set()
    while stack:
        cur = stack.pop()
        if cur in seen:
            continue
        seen.add(cur)
        for nid, name in cons.get(cur, []):
            if "zeroout" in str((graph.get(nid) or {}).get("class_type") or "").lower():
                continue
            ln = name.lower()
            if ln in ("negative", "neg", "negative_conditioning", "conditioning_negative"):
                found.add("negative")
                continue
            if ln in ("positive", "pos", "positive_conditioning", "conditioning_positive"):
                found.add("positive")
                continue
            stack.append(nid)
    return "positive" if "positive" in found else ("negative" if "negative" in found else "")


_NOT_GEN_SIZE = re.compile(r"(Save|Preview|Mask|Solid|Crop|Pad|Upscale|Compare|Grid|Composite|Text|Font|Image(?:Scale|Resize))", re.I)


def _gen_size_node(cls, oi):
    """A node whose own width / height set the size of what is generated: it outputs a latent, conditioning, model or
    video (MiniMax H3 / Wan image-to-video, ModelSamplingFlux, ...), and isn't a utility (mask, save, crop, upscale)."""
    if not oi or cls not in oi or _NOT_GEN_SIZE.search(cls):
        return False
    outs = [str(o) for o in (oi[cls].get("output") or [])]
    return any(o in ("LATENT", "CONDITIONING", "MODEL", "VIDEO") for o in outs)


def _slot(nid, name, node, label=None):
    return {"node": nid, "input": name, "title": _title(node), "class_type": node.get("class_type"), "label": label or name}


def scan(graph, oi=None):
    """Recognise the standard parts of an API-format graph. Returns a draft card."""
    known = aio_card(graph)
    if known:
        # A MiniMax H3 AIO workflow: use the exact mapping, not guesses.
        missing = sorted({n.get("class_type") for n in graph.values() if oi is not None and n.get("class_type") not in oi})
        known.update(name="", missing_nodes=missing, subgraphs=0, unknown=[], picture_count=known["picture_max"],
                     notes=["Recognised as MiniMax H3 AIO (%s). Pictures: %s." % (
                         known["aio_mode"], ("%d-%d" % (known["picture_min"], known["picture_max"])) if known["picture_max"] else "none")])
        return known
    cons = _consumers(graph)
    slots = {"images": [], "videos": [], "audios": [], "models": [], "seed": [], "steps": [], "cfg": [], "sampler": [],
             "scheduler": [], "width": [], "height": [], "length": [], "fps": [], "denoise": []}
    prompts = []
    outputs = []
    unknown = []
    uuid_re = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
    subgraph_nodes = [nid for nid, n in graph.items() if uuid_re.match(str(n.get("class_type") or ""))]
    missing = sorted({n.get("class_type") for n in graph.values()
                      if oi is not None and n.get("class_type") not in oi and not uuid_re.match(str(n.get("class_type") or ""))})

    for nid, n in graph.items():
        cls = n.get("class_type") or ""
        ins = n.get("inputs") or {}
        title_l = _title(n).lower()
        if cls in IMAGE_OUT or cls in VIDEO_OUT or ((oi or {}).get(cls) or {}).get("output_node"):
            if cls in VIDEO_OUT or "video" in cls.lower():
                outputs.append({"node": nid, "kind": "video", "class_type": cls})
            elif cls in IMAGE_OUT or "image" in cls.lower() or "save" in cls.lower():
                outputs.append({"node": nid, "kind": "image", "class_type": cls})
        if cls in IMAGE_IN and isinstance(ins.get("image"), str):
            slots["images"].append(_slot(nid, "image", n, "Picture"))
        # video and audio files the workflow loads (a video to edit, a driving video, a voice clip ...)
        vkeys = VIDEO_IN.get(cls) or (("file", "video") if "loadvideo" in cls.lower().replace("_", "") else ())
        for key in vkeys:
            if isinstance(ins.get(key), str):
                slots["videos"].append(_slot(nid, key, n, "Video"))
                break
        akeys = AUDIO_IN.get(cls) or (("audio", "file") if "loadaudio" in cls.lower().replace("_", "") else ())
        for key in akeys:
            if isinstance(ins.get(key), str):
                slots["audios"].append(_slot(nid, key, n, "Audio"))
                break
        for name, v in ins.items():
            if isinstance(v, list):
                continue  # linked, not a value
            ln = name.lower()
            if isinstance(v, str) and ln in ("text", "prompt", "positive", "text_g", "string", "value", "positive_prompt", "text_positive") \
                    and ("encode" in cls.lower() or "prompt" in cls.lower() or "text" in cls.lower() or cls in STRING_SOURCES or "string" in cls.lower()
                         or ("conditioning" in cls.lower() and ln == "prompt")):   # e.g. MiniMaxH3ImageConditioning
                prompts.append((nid, name))
            elif ln in ("negative_prompt", "text_negative", "negative") and isinstance(v, str):
                slots.setdefault("negative_direct", []).append(_slot(nid, name, n, "Negative"))
            elif ln in ("seed", "noise_seed") and isinstance(v, (int, float)):
                slots["seed"].append(_slot(nid, name, n, "Seed"))
            elif ln == "steps" and isinstance(v, (int, float)):
                slots["steps"].append(_slot(nid, name, n, "Steps"))
            elif ln == "cfg" and isinstance(v, (int, float)):
                slots["cfg"].append(_slot(nid, name, n, "CFG"))
            elif ln == "sampler_name" and isinstance(v, str):
                slots["sampler"].append(_slot(nid, name, n, "Sampler"))
            elif ln == "scheduler" and isinstance(v, str):
                slots["scheduler"].append(_slot(nid, name, n, "Scheduler"))
            elif ln == "denoise" and isinstance(v, (int, float)):
                slots["denoise"].append(_slot(nid, name, n, "Denoise"))
            elif ln == "width" and isinstance(v, (int, float)) and ("latent" in cls.lower() or "empty" in cls.lower() or "size" in cls.lower() or "resolution" in title_l or _gen_size_node(cls, oi)):
                slots["width"].append(_slot(nid, name, n, "Width"))
            elif ln == "height" and isinstance(v, (int, float)) and ("latent" in cls.lower() or "empty" in cls.lower() or "size" in cls.lower() or "resolution" in title_l or _gen_size_node(cls, oi)):
                slots["height"].append(_slot(nid, name, n, "Height"))
            elif ln in ("length", "num_frames", "frame_count", "frames", "video_frames") and isinstance(v, (int, float)):
                slots["length"].append(_slot(nid, name, n, "Frames"))
            elif ln in ("frame_rate", "fps") and isinstance(v, (int, float)):
                slots["fps"].append(_slot(nid, name, n, "FPS"))
            elif isinstance(v, str) and (ln.endswith("_name") or ln in ("ckpt_name", "model", "model_name")) and \
                    ("loader" in cls.lower() or "load" in cls.lower()) and ln not in ("sampler_name",):
                kind = "lora" if "lora" in ln or "lora" in cls.lower() else (
                    "vae" if "vae" in ln else ("text encoder" if "clip" in ln or "text_encoder" in ln else "model"))
                slots["models"].append(dict(_slot(nid, name, n, kind.capitalize()), kind=kind, value=v))

    # Positive vs negative prompt.
    pos, neg = [], []
    for nid, name in prompts:
        pol = _polarity(graph, cons, nid)
        t = _title(graph[nid]).lower()
        if pol == "negative" or "negative" in t or t.startswith("neg"):
            neg.append(_slot(nid, name, graph[nid], "Negative prompt"))
        else:
            pos.append(_slot(nid, name, graph[nid], "Prompt"))
    # Prefer a string source feeding an encoder over the encoder's own (unused) text.
    pos.sort(key=lambda s: (0 if s["class_type"] in STRING_SOURCES or "string" in (s["class_type"] or "").lower() else 1,
                            -len(str((graph[s["node"]].get("inputs") or {}).get(s["input"]) or ""))))
    slots["prompt"] = pos[:1]
    slots["prompt_extra"] = pos[1:]
    slots["negative"] = neg[:1] or (slots.get("negative_direct") or [])[:1]
    slots.pop("negative_direct", None)

    # Picture order: titles with a number first, then node id.
    def pic_key(s):
        m = re.search(r"(\d+)", s["title"] or "")
        return (int(m.group(1)) if m else 999, int(s["node"]) if str(s["node"]).isdigit() else 9999)
    slots["images"].sort(key=pic_key)

    video_out = any(o["kind"] == "video" for o in outputs)
    n_img = len(slots["images"])
    n_vid, n_aud = len(slots["videos"]), len(slots["audios"])
    if video_out and n_vid:
        task = "v2v"      # edits / restyles / drives from a video you give it
    elif video_out:
        task = "i2v" if n_img == 1 else ("r2v" if n_img > 1 else "t2v")
    else:
        task = "edit" if n_img else "t2i"
    if not slots["prompt"]:
        task = task if outputs else "other"

    # the family comes from the MAIN model first (a VAE or text encoder shared with another family must not decide it)
    main = [m.get("value") for m in slots["models"] if m.get("kind") == "model" and m.get("value")]
    allm = [m.get("value") for m in slots["models"]]
    family = "Custom"
    names = main or allm       # with a main model, only it decides (Ideogram uses the FLUX.2 VAE; it isn't FLUX)
    prof = match_profile(names, "video" if video_out else "image") or match_profile(names)
    if prof:
        family = prof["name"]
    else:
        text = " ".join(str(x or "").lower() for x in names)
        family = next((name for needle, name in FAMILIES if needle in text), "Custom")
        if family == "Custom" and main:
            family = pretty_model_name(main[0])     # a model the app doesn't know yet: name it after its file

    defaults = {}
    for key in ("seed", "steps", "cfg", "sampler", "scheduler", "width", "height", "length", "fps", "denoise"):
        if slots[key]:
            s = slots[key][0]
            defaults[key] = (graph[s["node"]].get("inputs") or {}).get(s["input"])
    if slots["negative"]:
        s = slots["negative"][0]
        defaults["negative"] = (graph[s["node"]].get("inputs") or {}).get(s["input"]) or ""

    recognised = {s["node"] for k, v in slots.items() if isinstance(v, list) for s in v}
    recognised |= {o["node"] for o in outputs}
    for nid, n in graph.items():
        cls = n.get("class_type") or ""
        if nid in recognised or cls in missing:
            continue
        free = [k for k, v in (n.get("inputs") or {}).items() if isinstance(v, str) and len(v) > 40]
        if free:
            unknown.append({"node": nid, "title": _title(n), "class_type": cls, "inputs": free})

    # Real save nodes first; previews and comparers last.
    rank = lambda o: (0 if o["class_type"] in VIDEO_OUT or o["class_type"] == "SaveImage" else
                      (1 if o["class_type"] in IMAGE_OUT and o["class_type"] != "PreviewImage" else 2))
    outputs.sort(key=rank)

    notes = []
    if subgraph_nodes:
        notes.append("This workflow contains %d grouped node(s) (subgraphs) that the app can't open. In ComfyUI, use "
                     "Workflow > Export (API) and upload that file instead." % len(subgraph_nodes))
    if not outputs:
        notes.append("No output node was found (Save Image or Video Combine). Results won't be collected.")
    if not slots["prompt"]:
        notes.append("No prompt box was found. Pick one under 'Not sure about these' or the prompt will be ignored.")
    if len(outputs) > 1:
        notes.append("Several outputs were found; the app shows the first saved result.")
    extra = {}
    if prof:
        extra = {"profile": prof["id"], "supports_loras": prof.get("supports_loras", True),
                 "sampling_note": prof.get("sampling_note") or ""}
        if video_out:
            fps = prof.get("fps") or defaults.get("fps") or 24
            defaults.setdefault("fps", fps)
            extra["frame_rule"] = prof.get("frame_rule") or ""
            top = int(prof.get("max_seconds") or 10)
            extra["lengths"] = [s for s in (3, 5, 8, 10, 15) if s <= top]
            extra["default_length"] = 5
    return dict(extra, **{
        "name": "",
        "family": family,
        "task": task,
        "media": TASK_MEDIA.get(task, "image"),
        "slots": slots,
        "outputs": outputs,
        "defaults": defaults,
        "missing_nodes": missing,
        "subgraphs": len(subgraph_nodes),
        "unknown": unknown[:12],
        "notes": notes,
        "picture_count": n_img,
        "picture_min": n_img,
        "picture_max": n_img,
        "video_min": n_vid, "video_max": n_vid,
        "audio_min": n_aud, "audio_max": n_aud,
    })


def summary(card):
    s = card.get("slots") or {}
    found = []
    for key, label in (("prompt", "prompt"), ("negative", "negative prompt"), ("images", "picture inputs"),
                       ("videos", "video inputs"), ("audios", "audio inputs"),
                       ("width", "size"), ("seed", "seed"), ("steps", "steps"), ("cfg", "CFG"),
                       ("sampler", "sampler"), ("length", "video length"), ("models", "model loaders")):
        v = s.get(key) or []
        if v:
            found.append("%d %s" % (len(v), label) if key in ("images", "videos", "audios", "models") else label)
    outs = ", ".join(sorted({o["kind"] for o in card.get("outputs") or []})) or "none"
    return {"found": found, "output": outs, "where": "%s · %s" % (
        "Video" if card.get("media") == "video" else "Image", TASKS.get(card.get("task"), "Other"))}


# ------------------------------------------------------------------ filling
def _set(graph, slot, value):
    n = graph.get(str(slot["node"]))
    if n is None:
        return
    n.setdefault("inputs", {})[slot["input"]] = value


def snap(v, mult=32, lo=64, hi=8192):
    try:
        v = int(round(float(v) / mult) * mult)
    except (TypeError, ValueError):
        return None
    return max(lo, min(hi, v))


def ltx_frames(seconds, fps):
    """LTX wants 8n+1 frames."""
    f = max(9, int(round(float(seconds) * float(fps))))
    return int(round((f - 1) / 8.0)) * 8 + 1


_QUOTE_RX = re.compile(r"[\"“]([^\"”]{2,200})[\"”]")
_CAMERA_RX = re.compile(r"\b(camera|shot|pan|tilt|dolly|zoom|tracking|handheld|close-?up|wide|aerial|orbit)\b", re.I)
_ANIMATED_RX = re.compile(r"\b(anime|cartoon|cel[- ]shad\w*|2d animation|pixel ?art|illustration|claymation|stop[- ]motion|3d render)\b", re.I)


def h3_frames(prompt, n_images, seconds):
    """MiniMax H3 multi-frame prompt (the official template's layout): what each picture is, then the summary."""
    lines = ["subject_definitions:", "<Picture 1> is the first frame of [Shot 1]."]
    secs = float(seconds or 5)
    for k in range(2, int(n_images or 1) + 1):
        t = secs * (k - 1) / (int(n_images) - 1)
        lines.append("<Picture %d> is the keyframe of [Shot %d] at %.1fs." % (k, k, t))
    return "\n".join(lines) + "\n\nsummary:\n" + (prompt or "").strip()


def h3_wrap(text, trigger="", long_seconds=0, said=None, plain=True, asked=None, opening=""):
    """Plain words -> MiniMax H3's field format (prompts that already use the fields pass through).
    The whole text is kept, however long (it used to be cut at 90 words, which silently dropped what was typed last).
    said: the user's own words (the sounds are read from them, not from the app's notes).
    asked: the user's own words for the WHOLE video (music is only written when they ask for it there).
    opening: the style and first framing a basic prompt left out.
    long_seconds: a long seamless video; the AIO's Seamless Planner splits its story into clips."""
    t = (text or "").strip()
    if not t or re.search(r"integrated_multimodal_description|detailed_description|overall_soundscape", t):
        return t
    own = said if said is not None else t
    if plain:
        t = CRAFT.without_music(t)
    src = t
    if plain:          # words on a sign or a shirt stay in quotes; everything else in quotes is spoken
        t = _QUOTE_RX.sub(lambda m: m.group(0) if CRAFT.is_written(src[:m.start()]) else "<d>[English] %s</d>" % m.group(1).strip(), t)
        t = CRAFT.speakers(t)
    else:
        t = _QUOTE_RX.sub(lambda m: "<d>[English] %s</d>" % m.group(1).strip(), t)
    if not _CAMERA_RX.search(t):
        t = t.rstrip() + (" " if t.endswith((".", "!", "?", ">")) else ". ") + "The camera is steady with a slow, natural drift."
    if plain and opening and not re.match(r"\s*(?:subject|always)\s*:", t, re.I):
        t = opening + " " + t[:1].upper() + t[1:]
    lead = (trigger + " ") if trigger and not _ANIMATED_RX.search(t) else ""
    heard = PLAIN.sounds(CRAFT.without_music(own)) if plain else []          # what the words imply: footsteps, waves, a cup ...
    room = (", ".join(heard) + ", natural room tone") if heard else "natural room tone"
    sound = ("Voices and " + room if "<d>" in t else "Natural ambient sound" + (", " if heard else " and ") + room.replace("natural room tone", "room tone" if not heard else "natural room tone")) + ", no voice-over."
    if plain and "<d>" not in t and CRAFT.silent(own):
        sound = "Near silence, with only faint room tone."
    score = PLAIN.music(asked if asked is not None else own) if plain else ""
    return ("integrated_multimodal_description: [Shot 1] %s%s\n\noverall_soundscape: %s\n\nnon_diegetic_music: %s"
            % (lead, t, sound, score or "N/A"))


def h3_frames_sound(text, said):
    """Multi-frame prompts: the two sound fields of MiniMax's format, so no music is made up."""
    if not text or "non_diegetic_music" in text:
        return text
    heard = PLAIN.sounds(CRAFT.without_music(said or ""))
    return "%s\n\noverall_soundscape:\n%s.\n\nnon_diegetic_music:\n%s" % (
        text, "Natural ambient sound" + (", " + ", ".join(heard) if heard else "") + ", natural room tone", PLAIN.music(said or "") or "N/A")


PLANNER_CLIPS = (5, 7, 10, 15)          # the Seamless Planner's own clip lengths
_BEAT_RX = re.compile(r"(?:(?<=^)|(?<=[\s.!?\"']))(\d+(?:\.\d+)?)\s*s?\s*(?:-|–|to)\s*(\d+(?:\.\d+)?)\s*s(?:ec(?:onds?)?)?\s*:\s*", re.I)


def _sentences(t):
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", (t or "").strip()) if s.strip()]


_NEW_PLACE = re.compile(r"\b(cut to|meanwhile|elsewhere|somewhere else|later|next (?:day|morning|evening|night)|that (?:night|evening)|"
                        r"(?:new|different|another) (?:place|location|room|setting|scene|angle|shot)|now (?:at|in|on|inside|outside)|"
                        r"arriv\w+|(?:at|in|on|inside|outside|into|onto|through) (?:a|an|the|her|his|their) (?:\w+ ){0,2}?(?:beach|kitchen|"
                        r"bedroom|bathroom|street|city|park|forest|woods|car|bus|train|office|cafe|caf\u00e9|restaurant|bar|club|gym|garden|"
                        r"pool|shop|store|school|house|home|room|hallway|roof|rooftop|balcony|field|desert|mountains?|lake|river|sea|"
                        r"ocean|studio|stage|hotel|airport|station|church|castle|space|snow|rain|door|doorway))\b", re.I)
_NEW_CLOTHES = re.compile(r"\b(wears?|wearing|dressed|puts? on|takes? off|changes? (?:into|clothes|outfit)|changed into|outfit|undress\w*|"
                          r"dress|jacket|coat|shirt|suit|uniform|costume|hat|shoes|boots)\b", re.I)


_ONGOING = re.compile(r"\b(?:danc|walk|run|jog|sing|play|driv|rid|swim|talk|chat|cook|read|typ|fish|cycl|skat|surf|ski|paint|draw|train|work|exercis|box|march|climb|hik|flow|crash|burn|row|sail|fly|float|knit|writ|eat|clean)(?:s|es|ing|ning|ping|ming|ting|ies)\b", re.I)
_ONCE = re.compile(r"\b(?:then|until|stops?|finally|sits? down|stands? up|turns?|leaves?|arrives?|falls?|picks?|opens?|closes?|says?|shouts?|whispers?|asks?|into|out of|away|off|past)\b", re.I)


def long_clip_prompts(graph, story, total, clip, trigger="", said=None, auto=True, opening=""):
    """A long MiniMax video made clip by clip with the AIO's own Long Video node instead of the Seamless Planner:
    any clip length (1-13 s, e.g. 3 s clips so 720p fits on 8 GB) and each clip gets exactly its own part of the
    story ("0-5s: ... 5-10s: ..." from the user's shots or the enhancer). Clip 1 is the AIO's own prompt and length;
    clips 2+ go to the Long Video node, which the AIO marks as seamless continuations itself (and carries 1.6 s of
    the clip before into each). Returns a short description, or "" when the workflow can't do it."""
    aio = _find(graph, "MiniMaxH3AIO")
    lv = _find(graph, "MiniMaxH3AIOLongVideo")
    if not aio or not lv:
        return ""
    seam = _find(graph, "MiniMaxH3AIOSeamless")
    total = max(1.0, float(total or 0))
    clip = max(1.0, min(13.0, float(clip or 5)))
    count = max(1, min(7, int(round(total / clip)) or 1))
    per = round(total / count, 1)                      # even clips that add up to the length asked for
    per = max(1.0, min(13.0, per))
    body = (story or "").strip()
    # "Subject: ..." (written by the enhancer from the picture): who the person is, repeated in EVERY generation,
    # because only clip 1 sees the picture; the rest only see the last frames of the clip before and drift
    subject = ""
    sm = re.match(r"\s*subject\s*:\s*(.+?)(?=\s*\d+(?:\.\d+)?\s*s?\s*(?:-|\u2013|to)\s*\d)", body, re.I | re.S)
    if sm:
        subject = sm.group(1).strip().rstrip(" .")
        body = body[sm.end():].strip()
    # "Always: ..." (text before Scene 1): who, where and the look, repeated in every clip
    always = ""
    am = re.search(r"\balways\s*:\s*(.+?)(?=\s*\d+(?:\.\d+)?\s*s?\s*(?:-|\u2013|to)\s*\d+(?:\.\d+)?\s*s)", body, re.I | re.S)
    if am:
        always = (body[:am.start()].strip() + " " + am.group(1).strip()).strip().rstrip(" .")
        body = body[am.end():].strip()
    marks = list(_BEAT_RX.finditer(body))
    groups = [[] for _ in range(count)]
    if marks:
        head = body[:marks[0].start()].strip()
        for i, m in enumerate(marks):
            end = marks[i + 1].start() if i + 1 < len(marks) else len(body)
            text = body[m.end():end].strip()
            if i == 0 and head:
                text = head.rstrip(" .") + ". " + text
            k = min(count - 1, int(float(m.group(1)) / per + 1e-6))
            if text:
                groups[k].append(text)
    else:
        sents = _sentences(body)
        for i, s in enumerate(sents):
            groups[min(count - 1, int(i * count / max(1, len(sents))))].append(s)
    # one thing that goes on ("she dances") for several clips: it goes on, instead of standing still after clip 1
    going = ""
    if auto:
        told = [g for g in groups if g]
        if len(told) == 1 and len(told[0]) == 1 and _ONGOING.search(told[0][0]) and not _ONCE.search(told[0][0]):
            going = "The same action carries on without stopping, with natural variation: " + told[0][0].rstrip(" .") + "."
    prompts, plain = [], []
    for k in range(count):
        text = " ".join(groups[k]).strip()
        if not text:
            text = going or "The same moment continues naturally, with small natural movement and the same camera."
        plain.append(text)
        if k > 0:
            # each extension starts from the LAST FRAME of the one before (the AIO carries those frames over): say
            # so, with that clip's end state, so nothing about the place, light or framing changes at the join
            prev = _sentences(" ".join(groups[k - 1]))
            end_state = prev[-1].rstrip(".") if prev else ""
            if not re.search(r"\b(?:is|are|stands?|sits?|lies?)\s+now\b|\bnow\s+(?:is|are|stands?|sits?|lies?)\b", end_state, re.I):
                end_state = ""        # an action, not a still end state: quoting it would make the clip do it again
            # a scene that names a new place or new clothes decides those itself: only what it leaves alone is held
            lead = ("It continues from the previous clip. " if _NEW_PLACE.search(text) else
                    "It continues straight on from the last frame of the previous clip%s, in exactly the same place "
                    "with the same background, light, framing and camera distance. " % (
                        (" (" + end_state[:1].lower() + end_state[1:] + ")") if end_state else ""))
            # tested 2026-11-16: without this the last clip went back to the shot before ("leans in to the flowers")
            who = "It is the same person as at the start, with the same face and hair. " if _NEW_CLOTHES.search(text) else \
                  ("It is exactly the same person as at the start, unchanged: %s. " % subject) if subject else \
                  "It is exactly the same person as at the start, with the same face, hair, clothes and shoes. "
            text = lead + who + text.rstrip(" .") + (". It keeps going until the clip ends." if going and going.rstrip(" .") in text else
                                                           ". Nothing from earlier in the video is repeated; the moment holds until the clip ends.")
        elif subject:
            text = "The person: %s. %s" % (subject, text)
        if always:
            text = "%s. %s" % (always, text)
        prompts.append(h3_wrap(text, trigger, 0, plain=auto, asked=said, opening=opening))
    ins = graph[aio]["inputs"]
    ins["prompt"] = prompts[0]
    ins["duration_seconds"] = per
    li = graph[lv]["inputs"]
    li["extra_clips"] = max(1, count - 1)
    li["seconds_per_clip"] = per
    for i in range(1, 7):
        li["clip_%d_prompt" % i] = prompts[i] if i < len(prompts) else ""
    if seam:
        li["seamless"] = [seam, 0]
    ins["long_video"] = [lv, 0]
    if count == 1:
        # one clip only: the Long Video node always adds at least one; keep it tiny and identical
        li["seconds_per_clip"] = 1.0
        li["clip_1_prompt"] = prompts[0]
    plan = "\n".join("Shot %d (%g-%gs): %s" % (k + 1, k * per, (k + 1) * per, t) for k, t in enumerate(plain))
    return {"desc": "%d clips of %g s" % (count, per), "plan": plan, "prompts": prompts, "per": per, "count": count,
            "texts": plain, "always": always, "subject": subject}


# ---------------------------------------------------------------- long video from a picture, by reference
# The way the user asked for it: Shot 1 is an Image to Video clip from the picture; every later shot is made with
# the AIO's "Extend Video" mode, which continues from the last frames of the video so far AND sees the original
# picture as a reference (Picture 1), so the person keeps their face, hair and clothes in every generation.
# (Long Image to Video only gives the picture to the first clip; the rest drifted, e.g. a different outfit.)
EXTEND_REF_LINE = ("The person is exactly the one in <Picture 1>: the same face, hair, body and the same clothes, "
                   "shoes and accessories as in <Picture 1>. ")


def ref_extend_split(graph, lcp, picture):
    """Turn a clip-by-clip long graph into pass 1 (Shot 1 only, Image to Video) and return what pass 2 needs."""
    aio = _find(graph, "MiniMaxH3AIO")
    if not aio or not lcp or int(lcp.get("count") or 0) < 2 or not picture:
        return None
    base = copy.deepcopy(graph)
    ins = graph[aio]["inputs"]
    ins["mode"] = "Image to Video / First-Last Frame"
    ins["prompt"] = lcp["prompts"][0]
    ins["duration_seconds"] = lcp["per"]
    ins.pop("long_video", None)
    return {"base": base, "prompts": list(lcp["prompts"][1:]), "per": lcp["per"], "picture": picture}


def _with_ref_line(prompt):
    if "with the same face and hair. " in prompt:          # this scene changes their clothes
        line = "The person is exactly the one in <Picture 1>: the same face, hair and body. "
        a = "integrated_multimodal_description: [Shot 1] "
        return prompt.replace(a, a + line, 1) if a in prompt else line + prompt
    anchor = "integrated_multimodal_description: [Shot 1] "
    i = prompt.find(anchor)
    if i >= 0:
        return prompt[:i + len(anchor)] + EXTEND_REF_LINE + prompt[i + len(anchor):]
    return EXTEND_REF_LINE + prompt


CAMERA_MOVE_RX = re.compile(r"\b(zoom\w*|close[- ]?ups?|push(es|ed|ing)?[- ]in|pull(s|ed|ing)?[- ]back|dolly|pans?|panning|"
                            r"tilts?|tracking|tracks|orbits?|crane|handheld|camera (moves|follows|circles|rises|drops|swings))\b", re.I)
CAMERA_LOCK_LINE = ("The camera is locked off on a tripod at exactly the same framing, distance and angle as the end of the "
                    "previous clip: no zoom, no push-in, no close-ups and no reframing; the whole person stays in shot. ")


def ref_extend_graph(spec, video_rel, save_prefix=None, lock_camera=True):
    """Pass 2: Extend Video on the Shot 1 clip, with the original picture as the reference, one shot per extension.
    lock_camera: every extension keeps the same framing (tested 2026-11-16: the references model kept lunging into
    close-ups of the dress / hair); off when the user's prompt asks for a camera move."""
    g = copy.deepcopy(spec["base"])
    aio = _find(g, "MiniMaxH3AIO")
    media = _find(g, "MiniMaxH3MediaLoader")
    lv = _find(g, "MiniMaxH3AIOLongVideo")
    planner = _find(g, "MiniMaxH3AIOPlanner")
    if not aio or not media:
        raise ValueError("this workflow has no MiniMax AIO / media loader for Extend Video")
    g[media]["inputs"]["media_state"] = json.dumps([
        {"kind": "video", "file": video_rel, "name": os.path.basename(video_rel), "enabled": True,
         "has_audio": True, "audio_mode": "paired"},
        {"kind": "picture", "file": spec["picture"], "name": os.path.basename(spec["picture"]), "enabled": True,
         "has_audio": False, "audio_mode": "off"}])
    prompts = [_with_ref_line(p) for p in spec["prompts"]]
    if lock_camera:
        anchor = "integrated_multimodal_description: [Shot 1] "
        prompts = [p if "It continues from the previous clip. " in p else (p.replace(anchor, anchor + CAMERA_LOCK_LINE, 1) if anchor in p else CAMERA_LOCK_LINE + p) for p in prompts]
    per = spec["per"]
    ins = g[aio]["inputs"]
    ins["mode"] = "Extend Video"
    ins["prompt"] = prompts[0]
    ins["duration_seconds"] = per
    if len(prompts) >= 2 and lv:
        li = g[lv]["inputs"]
        li["extra_clips"] = len(prompts) - 1
        li["seconds_per_clip"] = per
        for i in range(1, 7):
            li["clip_%d_prompt" % i] = prompts[i] if i < len(prompts) else ""
        ins["long_video"] = [lv, 0]
    elif planner:
        # one extension only: the Seamless Planner can say "no extra clips" (the Long Video node always adds one)
        pi = g[planner]["inputs"]
        pi["story"] = prompts[0]
        pi["total_seconds"] = float(per)
        pi["seconds_per_clip"] = "5 s - fastest, most control"
        ins["long_video"] = [planner, 0]
    if save_prefix:
        for n in g.values():
            if n.get("class_type") in ("SaveVideo", "SaveImage") and "filename_prefix" in (n.get("inputs") or {}):
                n["inputs"]["filename_prefix"] = save_prefix
    return g


def size_from_rule(rule, res, aspect):
    """(width, height) for a megapixel rule, e.g. LTX 480p = 0.37 MP, multiples of 64."""
    mp = (rule.get("mp") or {}).get(res) or (rule.get("mp") or {}).get("480p") or 0.4
    snap_to = int(rule.get("snap") or 32)
    try:
        a, b = [float(x) for x in str(aspect or "16:9").split(":")]
    except ValueError:
        a, b = 16.0, 9.0
    px = mp * 1024 * 1024
    w = max(snap_to, round((px * a / b) ** 0.5 / snap_to) * snap_to)
    h = max(snap_to, round((px * b / a) ** 0.5 / snap_to) * snap_to)
    return int(w), int(h)


def fix_moved_files(graph, oi):
    """A model file referenced as 'ltx\\x.safetensors' that now lives at 'x.safetensors' (or another
    sub-folder) is re-pointed by file name, the way ComfyUI users expect a downloaded workflow to just work.
    Returns a list of (node, input, old, new)."""
    fixed = []
    for nid, n in graph.items():
        specs = dict(_input_specs(oi, n.get("class_type")))
        for name, v in list((n.get("inputs") or {}).items()):
            if not isinstance(v, str) or "." not in v:
                continue
            spec = specs.get(name)
            choices = spec[0] if isinstance(spec, (list, tuple)) and spec and isinstance(spec[0], list) else (
                (spec[1] or {}).get("options") if isinstance(spec, (list, tuple)) and len(spec) > 1 and spec[0] == "COMBO" and isinstance(spec[1], dict) else None)
            if not choices or v in choices:
                continue
            base = re.split(r"[\\/]", v)[-1].lower()
            hits = [c for c in choices if isinstance(c, str) and re.split(r"[\\/]", c)[-1].lower() == base]
            if len(hits) == 1:
                n["inputs"][name] = hits[0]
                fixed.append((nid, name, v, hits[0]))
    return fixed


def strip_unknown_inputs(graph, oi):
    """Drop UI-only fields a saved workflow carries (button labels, preview toggles) that aren't node inputs."""
    for n in graph.values():
        specs = dict(_input_specs(oi, n.get("class_type")))
        if not specs:
            continue
        for name in list((n.get("inputs") or {}).keys()):
            root = name.split(".", 1)[0]
            if name not in specs and root not in specs:
                del n["inputs"][name]
    return graph


def media_items(names):
    return json.dumps([{"kind": "picture", "file": n, "name": os.path.basename(n), "enabled": True,
                        "has_audio": False, "audio_mode": "off"} for n in names])


def apply_bypass(g, plan):
    """Take unused optional pictures out of a graph (plan made by tools/image_builtins.bypass_plan)."""
    for nid in plan.get("delete") or []:
        g.pop(str(nid), None)
    for nid, inp, link in plan.get("rewire") or []:
        if str(nid) in g:
            g[str(nid)]["inputs"][inp] = list(link)
    for nid, inp in plan.get("unset") or []:
        if str(nid) in g:
            g[str(nid)]["inputs"].pop(inp, None)


def fill(card, graph, values, out_prefix):
    """Return a ready-to-queue copy of graph with the user's values applied."""
    g = copy.deepcopy(graph)
    s = card.get("slots") or {}
    if s.get("prompt") and values.get("prompt") is not None:
        _set(g, s["prompt"][0], values["prompt"])
    neg = values.get("negative")
    if s.get("negative") and neg is not None:
        _set(g, s["negative"][0], neg)
    for slot in s.get("negative_flag") or []:
        _set(g, slot, bool((neg or "").strip()))
    for key in ("videos", "audios"):          # the user's video / audio files, in slot order
        files = list(values.get(key) or [])
        for i, slot in enumerate(s.get(key) or []):
            if i < len(files):
                _set(g, slot, files[i])
    imgs = list(values.get("images") or [])
    for i, slot in enumerate(s.get("images") or []):
        if i < len(imgs):
            _set(g, slot, imgs[i])
    for i, slot in enumerate(s.get("images") or []):
        if i >= len(imgs) and slot.get("if_missing"):
            apply_bypass(g, slot["if_missing"])  # removes this picture and every later one
            break
    m = s.get("media")
    if m:
        _set(g, m, media_items(imgs[: int(m.get("max") or 9)]))
    seed = values.get("seed")
    if seed is None:
        seed = random.randint(1, 2 ** 50)
    for slot in s.get("seed") or []:
        _set(g, slot, int(seed) + int(slot.get("offset") or 0))
    if values.get("seconds") not in (None, ""):
        for slot in s.get("seconds") or []:
            _set(g, slot, float(values["seconds"]))
        # keyframes pinned along the clip: picture k of n sits at (k-1)/(n-1) of the length, the last at the end
        n = len(imgs)
        for slot in s.get("seconds_frac") or []:
            k = int(slot.get("picture") or 2)
            if n >= 2 and k <= n:
                _set(g, slot, round(float(values["seconds"]) * (k - 1) / (n - 1), 3))
    for key, vkey in (("res_label", "res"), ("aspect_label", "aspect"), ("clip_label", "clip")):
        sl = s.get(key)
        if sl and values.get(vkey) not in (None, ""):
            label = (sl.get("map") or {}).get(str(values[vkey]))
            if label:
                _set(g, sl, label)
    for key, cast in (("steps", int), ("cfg", float), ("denoise", float)):
        if values.get(key) not in (None, ""):
            for slot in s.get(key) or []:
                _set(g, slot, cast(values[key]))
    for key in ("sampler", "scheduler"):
        if values.get(key):
            for slot in s.get(key) or []:
                _set(g, slot, values[key])
    w, h = snap(values.get("width"), 8), snap(values.get("height"), 8)
    if w and h:
        for slot in s.get("width") or []:
            _set(g, slot, snap(w * float(slot.get("scale") or 1), 32))
        for slot in s.get("height") or []:
            _set(g, slot, snap(h * float(slot.get("scale") or 1), 32))
    fps = values.get("fps") or (card.get("defaults") or {}).get("fps") or 24
    if values.get("seconds") and s.get("length"):
        rule = card.get("frame_rule") or ("8n+1" if (card.get("family") == "LTX Video" or any(
            "ltx" in (sl.get("class_type") or "").lower() for sl in s["length"])) else "")
        frames = frames_for(values["seconds"], fps, rule)
        for slot in s["length"]:
            _set(g, slot, frames)
    for i, slot in enumerate(s.get("models") or []):
        v = (values.get("models") or {}).get(str(i))
        if v:
            _set(g, slot, v)
    for o in card.get("outputs") or []:
        n = g.get(str(o["node"]))
        if n is not None and "filename_prefix" in (n.get("inputs") or {}) and not isinstance(n["inputs"]["filename_prefix"], list):
            n["inputs"]["filename_prefix"] = out_prefix
        elif n is not None and o.get("class_type") in ("SaveImage", "VHS_VideoCombine", "SaveVideo", "SaveWEBM", "SaveAnimatedWEBP"):
            n.setdefault("inputs", {})["filename_prefix"] = out_prefix
    krea_edit_tune(g, values.get("edit_intent"))
    if values.get("loras") and card.get("supports_loras", True):
        inject_loras(g, values["loras"], card, values.setdefault("_lora_notes", []))
    elif values.get("loras"):
        values.setdefault("_lora_notes", []).append("This workflow is set not to take LoRAs, so none were loaded.")
    for n in g.values():
        n.pop("_meta", None)
    return g, int(seed)


# Auto (per edit type) settings for Krea 2 Edit, from the krea2-identity-edit model card (V2):
#   Identity Edit V2 = restage a person (pose, angle, scene, wardrobe, person into a scene):
#       one person ref_boost 2, person 'beside'; person into scene: person 2-3, scene 1, scene 'aligned'
#   General Edit V2 = everything else (remove, recolor, relight, background swap, add, outfit, text): ref_boost 4, aligned
#   grounding_px 768 for both (the card's setting; 384-768 is the trained range)
# The app picks the LoRA per edit type (Auto only); these are what the patch gets for each.
#   'aligned' pins the reference onto the output layout; with a strong ref_boost an edit that MOVES hands / arms keeps
#   the old limbs pinned while drawing new ones (= duplicated limbs). So a same-image action keeps 'aligned' (scene and
#   framing stay) but at 1.5 (the card's face-locked range 1-2; 1.0 = how the LoRAs were trained); a real pose / angle
#   change or a new place drops the pin ('beside', 2).
KREA_INTENT_KNOBS = {
    "action": {"lora": "identity", "ref_boost": 1.5, "position": "aligned (trained)", "grounding_px": 768},
    # one picture = the photo IS the scene: 'beside' would unpin the background too and redraw it. So a turn / pose
    # change stays 'aligned' (background and framing kept) at 1.0, the strength the LoRAs were trained at, which lets
    # the body move without the old pose staying pinned. 'beside' is only for person-into-scene (two pictures).
    "restage": {"lora": "identity", "ref_boost": 1.0, "position": "aligned (trained)", "grounding_px": 768},
    # somebody in a new place (one photo): the card's own setting for it, 'beside' at 2, so the old room isn't laid under
    # the new picture. The server picks this one from the words (krea_new_place); the page never sends it.
    "newplace": {"lora": "identity", "ref_boost": 2.0, "position": "beside (right of target)", "grounding_px": 768},
    # turning the person / changing which side we see. 2026-11-15 test (side profile, one photo): 1.0 only turned her
    # three-quarters; 0.5 gave the full profile with the same room and light ('beside' / 'bag of features' turned her
    # too but redrew the whole room)
    "turn": {"lora": "identity", "ref_boost": 0.5, "position": "aligned (trained)", "grounding_px": 768},
    "insert": {"lora": "identity", "ref_boost": 2.5, "ref_boost_a": 1.0, "position": "beside (right of target)", "grounding_px": 768},
    "background": {"lora": "general", "ref_boost": 4.0, "position": "aligned (trained)", "grounding_px": 768},
    "remove": {"lora": "general", "ref_boost": 4.0, "position": "aligned (trained)", "grounding_px": 768},
    "face": {"lora": "general", "ref_boost": 4.0, "position": "aligned (trained)", "grounding_px": 768},
    "general": {"lora": "general", "ref_boost": 4.0, "position": "aligned (trained)", "grounding_px": 768},
    # BFS swap LoRAs (two pictures: 1 = the picture to keep, 2 = whose head / body goes in). Values from the BFS
    # workflows: boosts 1 / 1, 'fit', one fixed trigger sentence. Body swap = head swap LoRA 1.0 + body swap 0.5.
    "headswap": {"lora": "headswap", "ref_boost": 1.0, "ref_boost_a": 1.0, "position": "aligned (trained)", "grounding_px": 512,
                 "trigger": "head_swap: replace the head with the reference head."},
    "bodyswap": {"lora": "headswap", "ref_boost": 1.0, "ref_boost_a": 1.0, "position": "aligned (trained)", "grounding_px": 0,
                 "trigger": "body_swap: replace the person with the reference person."},
}
SWAP_INTENTS = ("headswap", "bodyswap")
# outfit transfer: krea_outfittransfer = Identity Edit v1.1 merged with a clothes-transfer LoRA (its own metadata),
# so it keeps v1.1's geometry: 'crop (legacy)', ref_boost 1, aligned. Picture 1 = the person, Picture 2 = the outfit.
KREA_INTENT_KNOBS["outfit"] = {"lora": "outfittransfer", "ref_boost": 1.0, "ref_boost_a": 1.0, "position": "aligned (trained)",
                               "grounding_px": 768}


def krea_edit_tune(g, intent=None):
    """Krea 2 Edit: set the patch node the way the chosen edit LoRA was trained / tested.
      v1, v1.1  -> fit_mode 'crop (legacy)', ref_boost 1.0 (their geometry; no fidelity dial yet)
      v1.2, V2  -> fit_mode 'fit', ref_boost 4 (the tested fidelity setting)
      V2 with a second picture (person into a scene) -> person 'beside', scene 'aligned' (the pack's advice for V2;
      v1.2 was only trained 'aligned', so it keeps that)."""
    for n in g.values():
        if not str(n.get("class_type", "")).startswith("Krea2EditModelPatch"):
            continue
        ins = n["inputs"]
        src = ins.get("model")
        lora = ""
        while isinstance(src, list) and str(src[0]) in g:
            up = g[str(src[0])]
            if up.get("class_type") == "LoraLoaderModelOnly" and re.search(r"edit|head_swap|body_swap|outfittransfer", str(up["inputs"].get("lora_name", "")), re.I):
                lora = str(up["inputs"]["lora_name"]).lower()
                break
            src = (up.get("inputs") or {}).get("model")
        if not lora:
            continue
        if "_swap" in lora:
            _swap_tune(g, ins, intent)
            continue
        legacy = re.search(r"edit_v1(_1)?(\.|_r)", lora) is not None or "outfittransfer" in lora
        v2 = "edit_v2" in lora
        if "fit_mode" in ins:
            ins["fit_mode"] = "crop (legacy)" if legacy else "fit"
        if "ref_boost" in ins:
            ins["ref_boost"] = 1.0 if legacy else 4.0
        two = isinstance(ins.get("source_latent_b"), list) or isinstance(ins.get("source_image_b"), list)
        if "ref_position" in ins:
            ins["ref_position"] = "beside (right of target)" if (v2 and two) else "aligned (trained)"
        if "ref_position_a" in ins:
            ins["ref_position_a"] = "aligned (trained)"
        knobs = KREA_INTENT_KNOBS.get(intent) if intent else None
        if knobs and not legacy:   # v1/v1.1 keep their own geometry and boost
            if two:
                # person into a scene (the card): person 2.5 'beside' (V2), scene 1 'aligned'
                if "ref_boost" in ins:
                    ins["ref_boost"] = 2.5
                if "ref_boost_a" in ins:
                    ins["ref_boost_a"] = 1.0
                if "ref_position" in ins:
                    ins["ref_position"] = "beside (right of target)" if v2 else "aligned (trained)"
            else:
                # per edit type, whatever LoRA is loaded (so a General LoRA on a body move still loses the hard pin);
                # 'beside' only on V2 weights (v1.2 was trained 'aligned' only)
                if "ref_boost" in ins:
                    ins["ref_boost"] = knobs["ref_boost"]
                if "ref_position" in ins:
                    ins["ref_position"] = knobs["position"] if (v2 or knobs["position"].startswith("aligned")) else "aligned (trained)"
            for e in g.values():
                if str(e.get("class_type", "")).startswith("Krea2EditGroundedEncode") and "grounding_px" in e.get("inputs", {}):
                    e["inputs"]["grounding_px"] = knobs["grounding_px"]


def _swap_tune(g, ins, intent):
    """BFS head / body swap: the settings its own workflow uses. The trigger sentence replaces the prompt only when
    Auto picked the swap (Manual keeps whatever you wrote)."""
    knobs = KREA_INTENT_KNOBS["bodyswap" if intent == "bodyswap" else "headswap"]
    for k, v in (("fit_mode", "fit"), ("ref_boost", knobs["ref_boost"]), ("ref_boost_a", knobs["ref_boost_a"]),
                 ("ref_position", knobs["position"]), ("ref_position_a", knobs["position"])):
        if k in ins:
            ins[k] = v
    for e in g.values():
        if str(e.get("class_type", "")).startswith("Krea2EditGroundedEncode"):
            ei = e.get("inputs", {})
            if "grounding_px" in ei:
                ei["grounding_px"] = knobs["grounding_px"]
            if intent in SWAP_INTENTS and str(ei.get("prompt") or "").strip() and not isinstance(ei.get("prompt"), list):
                ei["prompt"] = knobs["trigger"]


# ------------------------------------------------------------------ Manual mode: every setting of any workflow
# Read straight from the graph + ComfyUI's own node definitions, so it works for any workflow anyone uploads:
# every input that holds a fixed value (not a link) and isn't already one of the app's own controls.
KNOB_SKIP_INPUTS = {"filename_prefix", "upload", "control_after_generate", "control_before_generate", "unique_id"}
KNOB_SKIP_CLASSES = {"Note", "MarkdownNote", "PrimitiveNode", "Reroute"}


def _knob_spec(oi, cls, name):
    schema = (oi.get(cls) or {}).get("input") or {}
    for grp in ("required", "optional"):
        spec = (schema.get(grp) or {}).get(name)
        if spec is not None:
            return spec
    return None


def _knob_type(spec):
    """(type, options, meta) from an object_info input spec, or None if it's not a plain value."""
    if not isinstance(spec, (list, tuple)) or not spec:
        return None
    t = spec[0]
    meta = spec[1] if len(spec) > 1 and isinstance(spec[1], dict) else {}
    if isinstance(t, list):
        return "combo", [str(v) for v in t], meta
    if t == "COMBO":
        return "combo", [str(v) for v in (meta.get("options") or [])], meta
    if t in ("INT", "FLOAT", "BOOLEAN", "STRING"):
        return t.lower(), None, meta
    return None


def workflow_knobs(card, graph, oi):
    """Every adjustable value in this workflow, for Manual mode. The app's own controls (prompt, seed, steps,
    size, models ...) are left out so nothing is set in two places."""
    covered = set()
    for name, lst in (card.get("slots") or {}).items():
        if name == "denoise":
            continue                    # the app has no control of its own for it: yours to set here
        # a size / aspect label is a single slot, not a list: without it the same value could be set in two places
        for sl in (lst if isinstance(lst, list) else [lst]):
            if isinstance(sl, dict) and sl.get("node") is not None and sl.get("input"):
                covered.add((str(sl["node"]), sl["input"]))
    out = []
    for nid, n in graph.items():
        cls = str(n.get("class_type") or "")
        if cls in KNOB_SKIP_CLASSES or cls not in oi:
            continue
        if cls.startswith("LoadImage") or cls.startswith("Save") or cls.startswith("Preview"):
            continue
        title = ((n.get("_meta") or {}).get("title") or "").strip()
        disp = (oi.get(cls) or {}).get("display_name") or cls
        group = title if title and title != cls else disp
        for name, val in (n.get("inputs") or {}).items():
            if isinstance(val, list) or name in KNOB_SKIP_INPUTS or (str(nid), name) in covered:
                continue
            kt = _knob_type(_knob_spec(oi, cls, name))
            if not kt:
                continue
            typ, options, meta = kt
            if typ == "combo" and not options:
                continue
            k = {"node": str(nid), "input": name, "group": group, "class_type": cls, "type": typ,
                 "label": name.replace("_", " "), "value": val}
            if options is not None:
                k["options"] = options[:400]
            for m in ("min", "max", "step"):
                if isinstance(meta.get(m), (int, float)) and not isinstance(meta.get(m), bool):
                    k[m] = meta[m]
            if typ == "string":
                k["multiline"] = bool(meta.get("multiline"))
            tip = meta.get("tooltip")
            if isinstance(tip, str) and tip.strip():
                k["tip"] = tip.strip()[:300]
            out.append(k)
    return out


def apply_overrides(graph, overrides, knobs):
    """Manual mode: put the user's values into the graph, but only into inputs listed in `knobs` and only values
    that fit the node's own limits (combo option, number range, true/false). Anything else is ignored.
    Returns the number of values applied."""
    if not isinstance(overrides, dict):
        return 0
    allowed = {(k["node"], k["input"]): k for k in knobs}
    done = 0
    for key, v in overrides.items():
        if not isinstance(key, str) or "." not in key:
            continue
        nid, name = key.rsplit(".", 1)
        k = allowed.get((nid, name))
        n = graph.get(nid)
        if not k or n is None or isinstance((n.get("inputs") or {}).get(name), list):
            continue
        t = k["type"]
        try:
            if t == "combo":
                if not isinstance(v, str) or v not in (k.get("options") or []):
                    continue
            elif t == "boolean":
                if not isinstance(v, bool):
                    continue
            elif t in ("int", "float"):
                if isinstance(v, bool):
                    continue
                v = float(v)
                if v != v or v in (float("inf"), float("-inf")):
                    continue
                if "min" in k:
                    v = max(float(k["min"]), v)
                if "max" in k:
                    v = min(float(k["max"]), v)
                v = int(round(v)) if t == "int" else v
            elif t == "string":
                if not isinstance(v, str) or len(v) > 20000:
                    continue
            else:
                continue
        except (TypeError, ValueError):
            continue
        n["inputs"][name] = v
        done += 1
    return done


# ------------------------------------------------------------------ native inpainting (any workflow)
def detect_native_mask(graph):
    """Where a workflow takes its inpaint mask, if it has one:
      * "alpha": a Load Image whose MASK output (the transparent area painted in ComfyUI's mask editor) is used
      * "mask_node": a Load Image (as Mask) node
    Returns {"node", "kind", ...} or None."""
    used = {}
    for n in graph.values():
        for v in (n.get("inputs") or {}).values():
            if isinstance(v, list) and len(v) == 2 and isinstance(v[1], int):
                used.setdefault(str(v[0]), set()).add(v[1])
    for k, n in graph.items():
        if n.get("class_type") in ("LoadImageMask",):
            return {"node": k, "kind": "mask_node"}
    for k, n in graph.items():
        if n.get("class_type") in ("LoadImage", "LoadImageOutput") and 1 in used.get(k, set()):
            return {"node": k, "kind": "alpha"}
    return None


_scan_base = scan


def scan(graph, oi=None):
    card = _scan_base(graph, oi)
    c = card[0] if isinstance(card, tuple) else card
    nm = detect_native_mask(graph)
    if nm and isinstance(c, dict):
        c["native_mask"] = nm
        # a Load Image (as Mask) is not a picture the user adds
        if nm["kind"] == "mask_node":
            c["slots"]["images"] = [s for s in (c.get("slots") or {}).get("images") or [] if str(s.get("node")) != nm["node"]]
            c["picture_count"] = len(c["slots"]["images"])
            c["picture_min"] = min(c.get("picture_min") or 0, c["picture_count"]) or (1 if c["picture_count"] else 0)
            c["picture_max"] = max(c.get("picture_max") or 0, c["picture_count"])
        if c.get("media") == "image":
            c["task"] = "edit"
            c["picture_min"] = max(1, c.get("picture_min") or 0)
            c["picture_max"] = max(1, c.get("picture_max") or 0)
        notes = c.setdefault("notes", [])
        notes.append("This workflow inpaints: paint the area to change with the Inpaint pill, and the app feeds it in as the mask.")
    return card



# ------------------------------------------------------------------ finding the prompt box in any workflow
# Workflows built from text nodes (concatenate, lists, primitives) have no single "CLIP Text Encode" to point at. Each
# free-text field is scored by how it is wired and what it holds: an EMPTY field whose text reaches the model's prompt
# is the box the author left for the user; long pre-filled text is the author's own template; separators, regex,
# maths and file names are never a prompt.
_TECH_INPUT = re.compile(r"^(delimiter|separator|sep|regex\w*|pattern|replace\w*|expression|filename\w*|prefix|"
                         r"format\w*|codec|media_state|json\w*|path|url|mode|method|device|dtype|weight_dtype|"
                         r"sampler\w*|scheduler|seed\w*|control\w*|template_name|preset\w*|lora\w*|ckpt\w*|unet\w*|"
                         r"vae\w*|clip\w*|model\w*|upscale\w*|crop|interpolation)$", re.I)
_TECH_CLASS = re.compile(r"(Math|Expression|Regex|Replace|Save|Load|Preview|Loader|Upscale|Resize|Scale|Crop)", re.I)
_PROMPTISH = re.compile(r"(user|notes?|prompt|positive|describ\w*|description|subject|caption|idea|request|"
                        r"your text|instruction|what to|details?)", re.I)
_NEGISH = re.compile(r"(negative|neg\b|avoid|undesired|bad)", re.I)
_PROMPT_SINKS = ("prompt", "text", "positive", "caption", "string", "instruction", "user_prompt", "text_g", "text_l")


def _reaches_prompt(graph, nid, depth=8):
    """Does text from this node flow (through text nodes) into a model's prompt input? Returns hops, or None."""
    consumers = {}
    for k, n in graph.items():
        for name, v in (n.get("inputs") or {}).items():
            if isinstance(v, list) and len(v) == 2:
                consumers.setdefault(str(v[0]), []).append((k, n.get("class_type") or "", name))
    seen, frontier = {str(nid)}, [str(nid)]
    for hop in range(1, depth + 1):
        nxt = []
        for f in frontier:
            for k, cls, name in consumers.get(f, []):
                if re.search(r"(Encode|Conditioning|TextGenerate|Prompt)", cls) and name.lower() in _PROMPT_SINKS:
                    return hop
                # a model / video node that takes the prompt itself (MiniMaxH3ImageToVideo.prompt, KreaAIO.prompt ...)
                if name.lower() in ("prompt", "positive", "positive_prompt", "user_prompt") \
                        and not re.search(r"(String|Text|Concat|Join|Replace|Switch|Primitive)", cls):
                    return hop
                if k not in seen:
                    seen.add(k)
                    nxt.append(k)
        frontier = nxt
        if not frontier:
            break
    return None


def rank_prompt_candidates(graph, oi=None):
    """Free-text fields, best prompt-box guess first: [{node, input, title, class_type, preview, score, kind, label}]."""
    out = []
    for nid, n in graph.items():
        cls = n.get("class_type") or ""
        specs = dict(_input_specs(oi or {}, cls)) if oi else {}
        title = _title(n)
        ins = n.get("inputs") or {}
        for name, v in ins.items():
            if not isinstance(v, str):
                continue
            spec = specs.get(name)
            if spec and isinstance(spec, (list, tuple)) and spec and spec[0] != "STRING":
                continue
            base = name.split(".")[-1]
            if _TECH_INPUT.match(base) or (_TECH_CLASS.search(cls) and not _PROMPTISH.search(title)):
                continue
            # the title of a text box that was folded into this input ("(input:prompt) Text Prompt")
            from_title = ((n.get("_meta") or {}).get("from_titles") or {}).get(name) or ""
            # only text-like fields can be a prompt box (an empty "blocks" field on a patch node is not)
            textlike = (base.lower() in _PROMPT_SINKS or base.lower() in ("value", "string_a", "string_b", "text_a", "text_b",
                                                                           "positive_prompt", "user_prompt", "input_prompt")
                        or bool(_PROMPTISH.search(base)) or bool(_PROMPTISH.search(from_title)))
            if not textlike:
                continue
            text = v.strip()
            hops = _reaches_prompt(graph, nid)
            sc, kind = 0.0, "text"
            # the author marked it ("(input:prompt)", App-builder style titles) -> that's the box
            if re.search(r"\binput\s*:\s*prompt\b|\(prompt\)|\buser prompt\b|\byour prompt\b", from_title + " " + title, re.I):
                sc += 6
            if from_title and _PROMPTISH.search(from_title):
                sc += 2
            # the node's own prompt field (an all-in-one node such as KreaAIO.prompt)
            if base.lower() in ("prompt", "positive", "positive_prompt", "user_prompt") and not _NEGISH.search(base) \
                    and specs.get(name) and isinstance(specs[name], (list, tuple)) and len(specs[name]) > 1 \
                    and isinstance(specs[name][1], dict) and specs[name][1].get("multiline"):
                sc += 3
            if hops is not None:
                sc += 3 - min(2, (hops - 1) * 0.5)
            if not text:
                sc += 3
                kind = "empty"
            elif len(text) > 200:
                sc -= 3
                kind = "template"
            if _PROMPTISH.search(title) or _PROMPTISH.search(base):
                sc += 2
            sib = " ".join(str(x) for k, x in ins.items() if k != name and isinstance(x, str))
            if re.search(r"\b(from the user|user'?s|your own)\b", sib + " " + title, re.I):
                sc += 3
            if cls == "CreateList" or re.search(r"\bversions?\b", title, re.I):
                sc -= 4
                kind = "template"
            neg = bool(_NEGISH.search(title) or _NEGISH.search(base))
            label = {
                "empty": "empty box" + (", goes into the image prompt" if hops is not None else ""),
                "template": "the author's built-in text",
                "text": "text" + (" that goes into the image prompt" if hops is not None else ""),
            }[kind]
            out.append({"node": nid, "input": name, "title": title, "class_type": cls, "preview": v[:80],
                        "score": round(sc, 2), "kind": kind, "negative": neg, "label": label})
    out.sort(key=lambda c: -c["score"])
    return out


def pick_prompt(graph, oi=None):
    """The prompt box to use when the scanner found no encoder prompt: the clear winner, or None when unsure."""
    pos = [c for c in rank_prompt_candidates(graph, oi) if not c["negative"]]
    if not pos or pos[0]["score"] < 4:
        return None
    if len(pos) > 1 and pos[0]["score"] - pos[1]["score"] < 1:
        return None
    return pos[0]


_scan_prompt_base = scan


def scan(graph, oi=None):
    card = _scan_prompt_base(graph, oi)
    c = card[0] if isinstance(card, tuple) else card
    if isinstance(c, dict) and not (c.get("slots") or {}).get("prompt"):
        best = pick_prompt(graph, oi)
        if best:
            c["slots"]["prompt"] = [{"node": best["node"], "input": best["input"], "label": "Prompt", "title": best["title"],
                                     "class_type": best["class_type"]}]
            c["notes"] = [n for n in (c.get("notes") or []) if not n.startswith("No prompt box was found")]
            c["notes"].append("Your prompt goes into \u201c%s\u201d (%s), picked from how the workflow is wired. "
                              "Change it under Prompt box if that's wrong." % (best["title"], best["label"]))
            c["unknown"] = [u for u in (c.get("unknown") or []) if str(u.get("node")) != str(best["node"])]
    return card



# ------------------------------------------------------------------ uploaded workflows: use the user's own model files
# A shared workflow names the author's files ("Krea2\krea2_turbo_int8.safetensors"). If that exact file isn't installed,
# use the same file in another folder, else the user's version of the same model (another quantisation / format).
_QUANT = re.compile(r"(?:[_\-. ](?:int8|int4|fp8|fp16|fp32|bf16|w4a8|w8a8|nvfp4|nf4|e4m3fn|e5m2|scaled|mixed|convrot|"
                    r"awq|gptq|gguf|q\d(?:_k)?(?:_[msl])?|q\d_\d|comfyui?|comfy|pruned|distill(?:ed)?|"
                    r"[a-z0-9]{6,8}(?=\.)))+", re.I)


def _core_name(name):
    base = re.split(r"[\\/]", str(name))[-1]
    base = re.sub(r"\.(safetensors|gguf|ckpt|pt|pth|bin)$", "", base, flags=re.I)
    return _QUANT.sub("", base).strip("_-. ").lower()


def match_model_file(wanted, options):
    """(file to use, how) for a model name the workflow asks for, from the installed options; (None, '') if none."""
    if not wanted or not options or wanted in options:
        return None, ""
    base = re.split(r"[\\/]", wanted)[-1].lower()
    same = [o for o in options if re.split(r"[\\/]", o)[-1].lower() == base]
    if same:
        return sorted(same, key=len)[0], "same file, other folder"
    core = _core_name(wanted)
    if len(core) >= 6:
        kin = [o for o in options if _core_name(o) == core]
        if kin:
            return sorted(kin, key=len)[0], "your version of the same model"
        import difflib
        best = max(options, key=lambda o: difflib.SequenceMatcher(None, core, _core_name(o)).ratio())
        if difflib.SequenceMatcher(None, core, _core_name(best)).ratio() >= 0.86:
            return best, "the closest model you have"
    return None, ""


_scan_models_base = scan


def scan(graph, oi=None):
    card = _scan_models_base(graph, oi)
    c = card[0] if isinstance(card, tuple) else card
    if not isinstance(c, dict) or not oi:
        return card
    notes = c.setdefault("notes", [])
    for slot in (c.get("slots") or {}).get("models") or []:
        n = graph.get(str(slot.get("node")))
        if n is None:
            continue
        want = (n.get("inputs") or {}).get(slot.get("input"))
        if not isinstance(want, str):
            continue
        spec = dict(_input_specs(oi, n.get("class_type"))).get(slot.get("input"))
        options = spec[0] if isinstance(spec, (list, tuple)) and spec and isinstance(spec[0], list) else []
        lab = slot.get("label") or slot.get("title") or "Model"
        slot_label = "VAE" if lab.lower() == "vae" else lab
        use, how = match_model_file(want, options)
        if use:
            n["inputs"][slot["input"]] = use
            slot["value"] = use
            notes.append("%s: this workflow asks for %s, which isn't installed, so it uses %s (%s)."
                         % (slot_label, re.split(r"[\\/]", want)[-1],
                            re.split(r"[\\/]", use)[-1], how))
        elif want not in options and options:
            notes.append("%s: %s isn't installed and nothing close was found. Pick a file under Models after saving, "
                         "or download it." % (slot_label, re.split(r"[\\/]", want)[-1]))
    return card



# ------------------------------------------------------------------ more ways workflows set the prompt and the size
_WXH = re.compile(r"(\d{3,5})\s*[x\u00d7*]\s*(\d{3,5})")
_RATIO = re.compile(r"(\d+(?:\.\d+)?)\s*:\s*(\d+(?:\.\d+)?)")
_SIZE_COMBO_NAMES = re.compile(r"^(resolution|size|dimensions?|preset|image_size|output_size|res|aspect_ratio|aspect|ratio)$", re.I)


def _combo_options(oi, cls, name):
    spec = dict(_input_specs(oi or {}, cls)).get(name)
    if not isinstance(spec, (list, tuple)) or not spec:
        return []
    if isinstance(spec[0], list):
        return [str(o) for o in spec[0]]
    if len(spec) > 1 and isinstance(spec[1], dict) and isinstance(spec[1].get("options"), list):
        return [str(o) for o in spec[1]["options"]]
    return []


_scan_more_base = scan


def scan(graph, oi=None):
    card = _scan_more_base(graph, oi)
    c = card[0] if isinstance(card, tuple) else card
    if not isinstance(c, dict):
        return card
    slots = c.setdefault("slots", {})
    notes = c.setdefault("notes", [])
    used = {(str(x.get("node")), x.get("input")) for k, v in slots.items() if isinstance(v, list) for x in v if isinstance(x, dict)}
    # the prompt box built into the node that makes the picture / video (e.g. MiniMax H3 reference-to-video)
    if not slots.get("prompt"):
        cons = {}
        for k2, n2 in graph.items():
            for nm2, v2 in (n2.get("inputs") or {}).items():
                if isinstance(v2, list) and len(v2) == 2:
                    cons.setdefault(str(v2[0]), []).append((k2, nm2))
        for nid, n in graph.items():
            cls = n.get("class_type") or ""
            # never the negative one (e.g. Krea 2 Edit has a positive and a negative encoder of the same kind)
            if _polarity(graph, cons, nid) == "negative" or "negative" in _title(n).lower():
                continue
            for name, v in (n.get("inputs") or {}).items():
                if isinstance(v, str) and name.lower() in ("prompt", "text", "positive", "positive_prompt") \
                        and _gen_size_node(cls, oi) and (nid, name) not in used:
                    slots["prompt"] = [_slot(nid, name, n, "Prompt")]
                    notes = [x for x in notes if not x.startswith("No prompt box was found")]
                    c["notes"] = notes
                    break
            if slots.get("prompt"):
                break
    have_size = bool(slots.get("width") or slots.get("res_label") or c.get("size_rule"))
    for nid, n in graph.items():
        cls = n.get("class_type") or ""
        for name, v in (n.get("inputs") or {}).items():
            if isinstance(v, list) or (nid, name) in used:
                continue
            ln = name.lower().split(".")[-1]
            # "work at N megapixels" (ImageScaleToTotalPixels and friends): follows the size picked in the app
            if ln == "megapixels" and isinstance(v, (int, float)):
                slots.setdefault("megapixels", []).append(_slot(nid, name, n, "Megapixels"))
            # a resolution / aspect dropdown: the app picks the option closest to the chosen size
            elif isinstance(v, str) and _SIZE_COMBO_NAMES.match(ln):
                opts = _combo_options(oi, cls, name)
                sizes = [o for o in opts if _WXH.search(o)]
                ratios = [o for o in opts if _RATIO.search(o) and not _WXH.search(o)]
                if len(sizes) >= 2:
                    slots.setdefault("size_combo", []).append(dict(_slot(nid, name, n, "Resolution"), options=sizes))
                elif len(ratios) >= 2:
                    slots.setdefault("aspect_combo", []).append(dict(_slot(nid, name, n, "Aspect ratio"), options=ratios))
    if not have_size and (slots.get("megapixels") or slots.get("size_combo") or slots.get("aspect_combo")):
        notes.append("Size: the size you pick in the app sets this workflow's %s." % ", ".join(
            w for w, k in (("megapixels", "megapixels"), ("resolution choice", "size_combo"), ("aspect ratio", "aspect_combo"))
            if slots.get(k)))
    return card


def _nearest_option(options, w, h, ratio_only=False):
    import math
    want_a, want_area, best, best_sc = math.log(w / float(h)), math.log(w * h), None, None
    for o in options:
        if ratio_only:
            m = _RATIO.search(o)
            if not m or float(m.group(2)) == 0:
                continue
            sc = abs(math.log(float(m.group(1)) / float(m.group(2))) - want_a)
        else:
            m = _WXH.search(o)
            if not m:
                continue
            ow, oh = float(m.group(1)), float(m.group(2))
            sc = abs(math.log(ow / oh) - want_a) * 3 + abs(math.log(ow * oh) - want_area)
        if best_sc is None or sc < best_sc:
            best, best_sc = o, sc
    return best


_fill_more_base = fill
_MP_NODE_MAX = {"ImageScaleToTotalPixels": 16.0, "AitrepreneurOutputSize": 256.0}


def fill(card, graph, values, out_prefix):
    g, used_seed = _fill_more_base(card, graph, values, out_prefix)
    s = card.get("slots") or {}
    w, h = values.get("width"), values.get("height")
    try:
        w, h = int(w), int(h)
    except (TypeError, ValueError):
        return g, used_seed            # "Original" / no size chosen: the workflow keeps its own values
    if w <= 0 or h <= 0:
        return g, used_seed
    for slot in s.get("megapixels") or []:
        # each node's own ceiling: ImageScaleToTotalPixels stops at 16 MP; the ULTRA Output Size node goes to 256 MP
        # (tested 2026-11-16: a fixed 16 cap made a 30 MP pick come out at 16 MP)
        cls = slot.get("class_type") or (g.get(str(slot.get("node"))) or {}).get("class_type") or ""
        top = _MP_NODE_MAX.get(cls, 100.0)
        _set(g, slot, round(max(0.1, min(top, w * h / 1e6)), 2))
    for key, ratio_only in (("size_combo", False), ("aspect_combo", True)):
        for slot in s.get(key) or []:
            pick = _nearest_option(slot.get("options") or [], w, h, ratio_only)
            if pick:
                _set(g, slot, pick)
    return g, used_seed


# ------------------------------------------------------------------ uploads: picture inputs the scanner missed
_scan_media_base = scan


def scan(graph, oi=None):
    """MiniMax H3's Media Loader (pictures as a list in one node) counts as the workflow's picture input, so the
    app's pictures go into it, like the built-in H3 engines."""
    card = _scan_media_base(graph, oi)
    c = card[0] if isinstance(card, tuple) else card
    if not isinstance(c, dict):
        return card
    s = c.setdefault("slots", {})
    if not s.get("images") and not s.get("media") and not c.get("aio_mode"):   # built-in H3 cards set their own
        loaders = [k for k, n in graph.items() if n.get("class_type") == "MiniMaxH3MediaLoader"]
        if loaders:
            s["media"] = {"node": loaders[0], "input": "media_state", "label": "Pictures", "max": 9,
                          "class_type": "MiniMaxH3MediaLoader", "title": _title(graph[loaders[0]])}
            c["picture_max"] = max(int(c.get("picture_max") or 0), 9)
            c.setdefault("picture_min", 0)
            if c.get("task") == "t2i":
                c["task"] = "edit"
    return card


def task_from_title(title, card):
    """A part called 'Image to video' / 'Inpainting' / 'Image editing' says what it is; trust that over guessing."""
    t = str(title or "").lower()
    media = card.get("media") or TASK_MEDIA.get(card.get("task"), "image")
    rules = ((r"\b(img|image|picture|photo)\w*\s*(2|to)\s*(vid|video)", "i2v"), (r"\bref\w*\s*(2|to)?\s*(vid|video)?", "r2v" if media == "video" else None),
             (r"\b(txt|text)\w*\s*(2|to)\s*(vid|video)", "t2v"), (r"\bextend", "v2v"), (r"\blong\b", "t2v"),
             (r"\b(edit|inpaint|outpaint|swap|retouch)", "edit"), (r"\b(txt|text)\w*\s*(2|to)\s*(img|image)", "t2i"))
    for pat, task in rules:
        if task and re.search(pat, t) and task in TASKS:
            return task
    return card.get("task")


# ------------------------------------------------------------------ uploads: settings saved by an older node version
_FILE_EXT = re.compile(r"\.(safetensors|ckpt|pt|pth|bin|gguf|sft|onnx|png|jpe?g|webp|mp4|wav|mp3)$", re.I)


def _spec_default(spec):
    """The value a node uses when nothing is set (its default, else the first option)."""
    if not isinstance(spec, (list, tuple)) or not spec:
        return None
    meta = spec[1] if len(spec) > 1 and isinstance(spec[1], dict) else {}
    if "default" in meta:
        return meta["default"]
    if isinstance(spec[0], list) and spec[0]:
        return spec[0][0]
    if spec[0] == "COMBO" and isinstance(meta.get("options"), list) and meta["options"]:
        return meta["options"][0]
    return {"INT": 0, "FLOAT": 0.0, "BOOLEAN": False, "STRING": ""}.get(spec[0])


def fit_values(graph, oi):
    """Settings that don't fit the installed node (saved by an older or newer version of it: values shifted into
    the wrong boxes, removed options) are set to the node's normal value, so the workflow runs instead of being
    refused at Generate. File names are left alone (the model / picture matching handles those).
    Returns {display name: [input, ...]} of what was changed."""
    changed = {}
    for nid, n in graph.items():
        cls = n.get("class_type")
        info = (oi or {}).get(cls)
        if not info:
            continue
        sch = info.get("input") or {}
        known = dict(sch.get("required") or {})
        known.update(sch.get("optional") or {})
        ins = n.setdefault("inputs", {})
        for key, spec in known.items():
            if not isinstance(spec, (list, tuple)) or not spec:
                continue
            typ = spec[0]
            if key not in ins:
                continue
            val = ins[key]
            if _is_link(val):
                continue
            opts = typ if isinstance(typ, list) else ((spec[1] or {}).get("options") if typ == "COMBO" and len(spec) > 1 and isinstance(spec[1], dict) else None)
            bad = False
            if opts is not None:
                if key in ("image", "video", "audio") or any(isinstance(o, str) and _FILE_EXT.search(o) for o in opts[:50]) \
                        or (isinstance(val, str) and _FILE_EXT.search(val)):
                    continue                               # a file: matched elsewhere
                bad = val not in opts
            elif typ == "BOOLEAN":
                bad = not isinstance(val, bool)
            elif typ in ("INT", "FLOAT"):
                bad = isinstance(val, bool) or not isinstance(val, int if typ == "INT" else (int, float))
                meta = spec[1] if len(spec) > 1 and isinstance(spec[1], dict) else {}
                if not bad:      # in range? (a shifted value often lands in a box with other limits)
                    lo, hi = meta.get("min"), meta.get("max")
                    bad = (isinstance(lo, (int, float)) and val < lo) or (isinstance(hi, (int, float)) and val > hi)
            elif typ == "STRING":
                bad = not isinstance(val, str)
            if bad:
                d = _spec_default(spec)
                if d is not None:
                    ins[key] = d
                    name = (info.get("display_name") or cls)
                    changed.setdefault(name, []).append(key)
    return changed


def fit_note(changed):
    if not changed:
        return ""
    parts = ["%s (%d setting%s)" % (k, len(v), "" if len(v) == 1 else "s") for k, v in changed.items()]
    return ("Some settings in this file didn't match the version of %s installed here (it was probably saved with "
            "an older version), so they were set to their normal values. You can change them under Workflow settings."
            % ", ".join(parts))


_load_any_fit_base = load_any


def load_any(data, oi, section=None):
    g, notes = _load_any_fit_base(data, oi, section=section)
    try:
        strip_unknown_inputs(g, oi)     # screen-only fields a node's own panel adds (KreaAIO's kaio_ui ...)
    except Exception:
        pass
    try:
        note = fit_note(fit_values(g, oi))
    except Exception:
        note = ""
    return g, (list(notes) + [note]) if note else notes


# ------------------------------------------------------------------ uploads: sockets the author left unplugged
def _required_types(oi, cls):
    req = (((oi or {}).get(cls) or {}).get("input") or {}).get("required") or {}
    out = {}
    for name, spec in req.items():
        if isinstance(spec, (list, tuple)) and spec and isinstance(spec[0], str) and spec[0].isupper() \
                and spec[0] not in ("INT", "FLOAT", "STRING", "BOOLEAN", "COMBO"):
            out[name] = spec[0]
    return out


def repair_unplugged(data, oi):
    """A required socket left empty inside a grouped node (subgraph), when the group has exactly one input of that
    type to give it (e.g. the sampler's 'model' with the group's unused 'model' input), gets that wire, like a
    person fixing it in ComfyUI would. Returns the number of wires added (data is edited in place)."""
    added = 0
    for sg in ((data.get("definitions") or {}).get("subgraphs") or []):
        sg_inputs = sg.get("inputs") or []
        links = sg.setdefault("links", [])
        next_id = max([(l.get("id") if isinstance(l, dict) else l[0]) or 0 for l in links] + [0]) + 100000
        for n in sg.get("nodes") or []:
            if n.get("mode") in (2, 4):
                continue
            need = _required_types(oi, n.get("type"))
            for slot, inp in enumerate(n.get("inputs") or []):
                typ = need.get(inp.get("name"))
                if not typ or inp.get("link") is not None:
                    continue
                cands = [(i, x) for i, x in enumerate(sg_inputs) if str(x.get("type")) == typ]
                unused = [c for c in cands if not c[1].get("linkIds")]
                pick = unused[0] if len(unused) == 1 else (cands[0] if len(cands) == 1 else None)
                if not pick:
                    continue
                idx, src = pick
                next_id += 1
                links.append({"id": next_id, "origin_id": -10, "origin_slot": idx, "target_id": n.get("id"),
                              "target_slot": slot, "type": typ})
                inp["link"] = next_id
                src.setdefault("linkIds", []).append(next_id)
                added += 1
    return added


_load_any_repair_base = load_any


def load_any(data, oi, section=None):
    if isinstance(data, (bytes, str)):
        data = json.loads(data)
    note = []
    if isinstance(data, dict) and "nodes" in data and not is_api_format(data) and oi:
        data = copy.deepcopy(data)
        try:
            n = repair_unplugged(data, oi)
        except Exception:
            n = 0
        if n:
            note = ["%d connection%s inside this workflow %s unplugged (the sampler had no model or prompt), so the "
                    "app plugged %s in." % (n, "" if n == 1 else "s", "was" if n == 1 else "were", "it" if n == 1 else "them")]
    g, notes = _load_any_repair_base(data, oi, section=section)
    return g, note + list(notes)


# rgthree Power Lora Loader keeps each LoRA as an extra field (lora_1, lora_2 ...) the node reads from **kwargs;
# they aren't in its input list, so they must not be thrown away as screen-only fields
_strip_base = strip_unknown_inputs


def strip_unknown_inputs(graph, oi):
    keep = {}
    for k, n in graph.items():
        if "Power Lora Loader" in str(n.get("class_type")):
            keep[k] = {a: v for a, v in (n.get("inputs") or {}).items() if re.fullmatch(r"lora_\d+", a)}
    _strip_base(graph, oi)
    for k, extra in keep.items():
        graph[k].setdefault("inputs", {}).update(extra)
    return graph


# ------------------------------------------------------------------ models the workflow wants but this PC doesn't have
def _combo_choices(oi, cls, name):
    spec = dict(_input_specs(oi, cls)).get(name)
    if isinstance(spec, (list, tuple)) and spec:
        if isinstance(spec[0], list):
            return spec[0]
        if spec[0] == "COMBO" and len(spec) > 1 and isinstance(spec[1], dict):
            return spec[1].get("options") or []
    return None


_MODEL_EXT = re.compile(r"\.(safetensors|ckpt|pt|pth|bin|gguf|sft|onnx)$", re.I)


def best_installed(wanted, choices, graph=None, edit=False):
    """(file, how) to use for a model that isn't on this PC, or (None, "") when nothing of its family is installed.
    The one lookup for both the model dropdowns and the run itself. edit: Krea 2 edits avoid Kroma, which returns the
    picture unchanged or adds a second person."""
    hit, how = match_model_file(wanted, choices)
    if hit:
        return hit, how
    fam = _family_words(wanted, graph)
    # FLUX 3 and FLUX 2 share the words "flux" and "klein", but one can't stand in for the other
    flux3 = lambda n: bool(re.search(r"flux[\s._-]?3", str(n).lower()))
    choices = [c for c in choices or [] if flux3(c) == flux3(wanted)] if fam & {"flux", "klein"} else choices
    same = [c for c in choices or [] if any(f in str(c).lower() for f in fam)]
    if "krea" in fam:      # Kroma is a Krea 2 model too (its folder says so only on this PC)
        same += [c for c in choices or [] if "kroma" in str(c).lower() and c not in same]
    if edit:
        same = [c for c in same if "kroma" not in str(c).lower()] or same
    if not fam or not same:
        return None, ""
    words = set(re.split(r"[^a-z0-9]+", _base(wanted).lower()))
    return max(same, key=lambda c: len(words & set(re.split(r"[^a-z0-9]+", _base(c).lower())))), "same family"


def use_installed_models(graph, oi):
    """Never stop a run because a model file isn't on this PC: use the closest model you have (same file elsewhere,
    your version of it, a near name), else the first one you have of that kind. A missing LoRA is switched off
    instead (a random LoRA would change the picture). Returns plain notes of what was swapped."""
    notes = []
    for nid, n in graph.items():
        cls = n.get("class_type")
        ins = n.get("inputs") or {}
        for name, v in list(ins.items()):
            # rgthree Power Lora Loader: {"on", "lora", "strength"} entries
            if isinstance(v, dict) and "lora" in v and re.fullmatch(r"lora_\d+", name):
                choices = _combo_choices(oi, "LoraLoader", "lora_name") or []
                if v.get("on") and v.get("lora") and v["lora"] not in choices:
                    hit, _how = match_model_file(v["lora"], choices)
                    if hit:
                        v["lora"] = hit
                    else:
                        v["on"] = False
                        notes.append("LoRA %s isn't on this PC, so it was left out." % _base(v["lora"]))
                continue
            if not isinstance(v, str) or not _MODEL_EXT.search(v):
                continue                  # only model files: never a picture / video / audio you attached
            if name in ("image", "video", "audio", "file", "path") or str(cls).startswith(("LoadImage", "LoadVideo", "LoadAudio", "VHS_Load")):
                continue
            choices = _combo_choices(oi, cls, name)
            if not choices or v in choices:
                continue
            hit, how = match_model_file(v, choices)
            if hit:
                ins[name] = hit
                if how not in ("same file, other folder",):
                    notes.append("%s isn't on this PC, so %s was used (%s)." % (_base(v), _base(hit), how))
                continue
            if "lora" in name.lower() or "lora" in str(cls).lower():
                # switch the LoRA off: keep a valid file name, strength 0
                if choices:
                    ins[name] = choices[0]
                    for k in list(ins):
                        if k.startswith("strength") and not _is_link(ins[k]):
                            ins[k] = 0.0
                notes.append("LoRA %s isn't on this PC, so it was left out." % _base(v))
                continue
            if choices:
                # last resort: another model of the SAME family (a Krea 2 workflow can't run a FLUX.2 or Qwen model:
                # it crashes or makes noise). The family comes from the missing name and the workflow's text encoder.
                fam = _family_words(v, graph)
                pick = choices[0]
                if fam:
                    pick = best_installed(v, choices, graph, edit=is_edit_graph(graph))[0]
                    if not pick:
                        notes.append("%s isn't on this PC, and you have no other %s model, so this can't run yet. "
                                     "Download it (or pick one under Engine › Models)." % (_base(v), "/".join(sorted(fam))))
                        continue            # leave it: the check before running then says exactly which file
                ins[name] = pick
                notes.append("%s isn't on this PC, so your %s was used instead. Pick a different one under Engine › "
                             "Models, or download the original." % (_base(v), _base(pick)))
    return notes


# words that name a model family in file names, and the text-encoder 'type' each family's workflows use
_FAMILY_KEYS = ("krea", "flux", "klein", "qwen", "wan", "ltx", "hunyuan", "minimax", "moss", "sdxl", "sd3", "chroma",
                "hidream", "lumina", "z_image", "zimage", "cosmos", "pony", "illustrious")
_CLIP_TYPE_FAMILY = {"krea2": "krea", "flux2": "flux", "flux": "flux", "qwen_image": "qwen", "wan": "wan", "ltxv": "ltx",
                     "hunyuan_video": "hunyuan", "hunyuan_image": "hunyuan", "lumina2": "lumina", "chroma": "chroma",
                     "hidream": "hidream", "sd3": "sd3", "cosmos": "cosmos"}


def _family_words(missing, graph):
    """Family words for a missing model: from its file name, else from the workflow's text-encoder type."""
    low = _base(missing).lower()
    fam = {k for k in _FAMILY_KEYS if k in low}
    if not fam:
        for n in (graph or {}).values():
            t = str((n.get("inputs") or {}).get("type") or "").lower() if "CLIPLoader" in str(n.get("class_type")) else ""
            if t in _CLIP_TYPE_FAMILY:
                fam.add(_CLIP_TYPE_FAMILY[t])
    return fam


def _base(name):
    return re.split(r"[\\/]", str(name))[-1]


# ------------------------------------------------------------------ "Do not change / remove / replace ..." -> NAG
_DO_NOT = re.compile(r"(?i)(?:^|[.;!\n]\s*|\s)(?:please\s+)?(?:do\s*not|don'?t|never|without)\s+"
                     r"((?:change|edit|remove|replace|touch|alter|modify|move|delete)(?:\s*(?:/|,|or|and)\s*"
                     r"(?:change|edit|remove|replace|touch|alter|modify|move|delete))*)\b\s*:?\s*")


def split_do_not(prompt):
    """'Replace his gray hoodie with a white top. Do not remove/change: his black jacket, his watch'
    -> ('Replace his gray hoodie with a white top.', ['his black jacket', 'his watch'], ['remove', 'change']).
    Nothing to protect -> (prompt, [], [])."""
    text = str(prompt or "")
    m = _DO_NOT.search(text)
    if not m:
        return text, [], []
    edit = text[:m.start()].strip().rstrip(",;: ")
    verbs = [v for v in re.split(r"\s*(?:/|,|or|and)\s*", m.group(1).lower()) if v]
    rest = text[m.end():]
    # the protected list ends at the next sentence that isn't part of it
    rest = re.split(r"(?<=[.!?])\s+(?=[A-Z])", rest.strip(), maxsplit=1)[0].rstrip(" .")
    items = [re.sub(r"^(?:and|or)\s+", "", x.strip(), flags=re.I) for x in re.split(r",|;|\band\b|\bor\b", rest)]
    items = [x for x in items if x and len(x) <= 80][:8]
    if not edit or not items:
        return text, [], []
    return edit, items, verbs


def keep_sentence(items):
    if not items:
        return ""
    joined = items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]
    return "Keep %s exactly as before: same shape, colour and position." % joined


def nag_negative_text(items, verbs):
    """NAG pushes the picture AWAY from these words, so they describe the unwanted RESULT (not the item itself:
    'his black jacket' alone would push the jacket out of the picture)."""
    parts = []
    for it in items:
        parts.append("%s removed" % it)
        parts.append("%s missing" % it)
        parts.append("%s changed" % it)
        if "replace" in verbs:
            parts.append("%s replaced with something else" % it)
    return ", ".join(parts)


_KREA_PATCH = ("Krea2EditModelPatchV2", "Krea2EditModelPatch")
_NAG_NODE = "Krea2EditNormalizedAttentionGuidance"
_NAG_KEEP = ("source_latent_b", "ref_boost", "ref_boost_a", "fit_mode", "ref_boost_mask", "vae",
             "source_image", "source_image_b", "target_latent")


def is_edit_graph(graph):
    """A graph that works from a picture you add (any edit, Inpaint, style): Kroma isn't used in its place."""
    return any(str(n.get("class_type")).startswith("LoadImage") for n in (graph or {}).values())


def is_krea_edit(graph):
    return any(n.get("class_type") in _KREA_PATCH for n in graph.values())


def apply_nag(graph, oi, items, verbs, phi=4.0, tau=2.5, alpha=0.25):
    """Krea 2 Edit + 'Do not ...': swap the edit's source-patch node for Krea2Edit NAG (ComfyUI-Krea2-NAG), with the
    unwanted results as its negative (encoded like the edit instruction, with the same pictures). Returns
    'on' / 'missing' (the add-on isn't installed) / '' (not a Krea 2 Edit graph)."""
    pk = next((k for k, n in graph.items() if n.get("class_type") in _KREA_PATCH), None)
    if not pk or not items:
        return ""
    if _NAG_NODE not in (oi or {}):
        return "missing"
    patch = graph[pk]
    ins = patch.get("inputs") or {}
    # the encoder that feeds the sampler's positive: copy it for the NAG negative (same pictures, same grounding)
    enc_id = None
    for n in graph.values():
        if "positive" in (n.get("inputs") or {}) and _is_link(n["inputs"]["positive"]):
            src = graph.get(str(n["inputs"]["positive"][0])) or {}
            if "Krea2EditGroundedEncode" in str(src.get("class_type")):
                enc_id = str(n["inputs"]["positive"][0])
                break
    if not enc_id:
        enc_id = next((k for k, n in graph.items() if "Krea2EditGroundedEncode" in str(n.get("class_type"))), None)
    if not enc_id:
        return ""
    neg = copy.deepcopy(graph[enc_id])
    neg["inputs"]["prompt"] = nag_negative_text(items, verbs)
    neg.setdefault("_meta", {})["title"] = "NAG negative (what must not happen)"
    graph["cs_nag_neg"] = neg
    new = {"model": ins.get("model"), "nag_negative": ["cs_nag_neg", 0], "source_latent": ins.get("source_latent"),
           "phi": float(phi), "tau": float(tau), "alpha": float(alpha), "sigma_start": 1000.0, "sigma_end": 0.0}
    for k in _NAG_KEEP:
        if k in ins:
            new[k] = ins[k]
    graph[pk] = {"class_type": _NAG_NODE, "inputs": new, "_meta": {"title": "Krea2Edit NAG (protects what you listed)"}}
    return "on"


# ---------------------------------------------------------------- Aitrepreneur Image Tools gallery loaders
# MiniMax H3 Image ULTRA (Aitrepreneur, 2026-11) takes its pictures through gallery loaders that store a list of
# {"filename", "subfolder", "type": "input"} in images_json, not through Load Image. Image Reference Loader = the
# edit / outpaint pictures (Picture 1, 2 ... up to 16); Inpaint Reference Loader = Pictures 2-16 (Picture 1 is the
# masked source, loaded by its own Load Image).
_AIT_LOADERS = {"AitrepreneurImageReferenceLoader": 0, "AitrepreneurInpaintReferenceLoader": 1}
_scan_ait = scan


def scan(graph, oi=None):
    card = _scan_ait(graph, oi)
    c = card[0] if isinstance(card, tuple) else card
    if not isinstance(c, dict):
        return card
    for nid, n in graph.items():
        skip = _AIT_LOADERS.get(n.get("class_type"))
        if skip is None or "images_json" not in (n.get("inputs") or {}):
            continue
        c.setdefault("slots", {}).setdefault("ait_refs", []).append(
            {"node": nid, "input": "images_json", "label": "Pictures", "skip": skip, "max": 16})
        if skip == 0:
            c["picture_min"] = max(1, int(c.get("picture_min") or 0))
        c["picture_max"] = max(int(c.get("picture_max") or 0), 16 if skip == 0 else 16)
        c["picture_count"] = max(int(c.get("picture_count") or 0), 1)
    # AusBoss Crop + Rotate + Pad loads its own picture by file name (the ULTRA outpaint section): that is Picture 1
    for nid, n in graph.items():
        if n.get("class_type") == "AUSBOSS_NODES_ImageCropRotatePad" and isinstance((n.get("inputs") or {}).get("image"), str):
            imgs = c.setdefault("slots", {}).setdefault("images", [])
            if not any(str(x.get("node")) == str(nid) for x in imgs):
                imgs.append({"node": nid, "input": "image", "label": "Picture %d" % (len(imgs) + 1)})
                c["picture_min"] = max(1, int(c.get("picture_min") or 0))
                c["picture_max"] = max(int(c.get("picture_max") or 0), len(imgs))
                c["picture_count"] = max(int(c.get("picture_count") or 0), len(imgs))
    return card


_fill_ait = fill


def fill(card, graph, values, out_prefix):
    g, used_seed = _fill_ait(card, graph, values, out_prefix)
    imgs = [str(x).replace("\\", "/") for x in (values.get("images") or []) if str(x).strip()]
    for sl in (card.get("slots") or {}).get("ait_refs") or []:
        skip, most = int(sl.get("skip") or 0), int(sl.get("max") or 16)
        items = [{"filename": n.rsplit("/", 1)[-1], "subfolder": n.rsplit("/", 1)[0] if "/" in n else "", "type": "input"}
                 for n in imgs[skip:skip + most]]
        node = g.get(str(sl["node"]))
        if node is not None:
            node["inputs"]["images_json"] = json.dumps(items)
    return g, used_seed
