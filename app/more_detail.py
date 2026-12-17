"""More detail (Krea 2, text to image): the picture is drawn a bit smaller first, enlarged 1.5x before it is decoded, and
then gone over once more lightly at full size. Off = the workflow is sent exactly as it always was.

The recipe is the one Krea 2 users publish: SesquiLSR "Wan 2.1" at 1.5x, then 8 steps at denoise 0.25 with the same
model, LoRAs, sampler and CFG as the first pass, decoded with krea2RealVae when it's installed."""

NODE = "SesquiLatentUpscale"
SCALE = 1.5
STEPS = 8
DENOISE = 0.25
FULL_MP = 4.0            # a small pick grows up to this; a bigger pick is kept as picked
GRID = 32                # 32 px x 1.5 = 48 px: both passes land on whole Krea 2 patches
REAL_VAE = "krea2realvae_v10.safetensors"
STOCK_VAE = "qwen_image_vae.safetensors"


def fits(card):
    return card.get("family") == "Krea 2" and card.get("task") == "t2i" and card.get("media") == "image"


def sizes(w, h):
    """The size you picked -> (first pass w, h, final w, h)."""
    w, h = float(w), float(h)
    picked = w * h / 1e6
    final = max(picked, min(FULL_MP, picked * SCALE * SCALE))
    k = (final / picked) ** 0.5 / SCALE
    fw, fh = [max(GRID * 8, int(round(v * k / GRID)) * GRID) for v in (w, h)]
    return fw, fh, int(fw * SCALE), int(fh * SCALE)


def _base(name):
    return str(name or "").replace("\\", "/").rsplit("/", 1)[-1].lower()


def parts(graph):
    """(decode, first pass, empty picture) node ids of the plain Krea 2 layout, or None."""
    dec = [k for k, n in graph.items() if n.get("class_type") == "VAEDecode"]
    if len(dec) != 1:
        return None
    first = (graph[dec[0]]["inputs"].get("samples") or [None])[0]
    if (graph.get(first) or {}).get("class_type") != "KSampler":
        return None
    empty = (graph[first]["inputs"].get("latent_image") or [None])[0]
    size = (graph.get(empty) or {}).get("inputs") or {}
    if not all(isinstance(size.get(k), (int, float)) for k in ("width", "height")):
        return None
    return dec[0], first, empty


def add(graph, node_info, vae_names):
    """Puts the second pass into a filled Krea 2 workflow. -> (width, height) of the finished picture.
    ValueError with a plain reason when it can't (nothing is changed then)."""
    if NODE not in (node_info or {}):
        raise ValueError("the SesquiLSR add-on isn't loaded in ComfyUI yet (restart ComfyUI once)")
    found = parts(graph)
    if not found:
        raise ValueError("this workflow isn't laid out the way it expects")
    dec, first, empty = found
    fw, fh, w, h = sizes(graph[empty]["inputs"]["width"], graph[empty]["inputs"]["height"])
    graph[empty]["inputs"].update(width=fw, height=fh)
    graph["cs_md_up"] = {"class_type": NODE, "_meta": {"title": "More detail: enlarge"},
                         "inputs": {"latent": [first, 0], "model_format": "Wan 2.1", "scale": SCALE, "half_precision": True}}
    graph["cs_md_pass"] = {"class_type": "KSampler", "_meta": {"title": "More detail: second pass"},
                           "inputs": dict(graph[first]["inputs"], latent_image=["cs_md_up", 0], steps=STEPS, denoise=DENOISE)}
    graph[dec]["inputs"]["samples"] = ["cs_md_pass", 0]
    # the sharper decoder, unless another one than the usual was chosen in Settings
    loader = graph.get((graph[dec]["inputs"].get("vae") or [None])[0]) or {}
    real = next((n for n in vae_names or [] if _base(n) == REAL_VAE), None)
    if real and loader.get("class_type") == "VAELoader" and _base(loader["inputs"].get("vae_name")) == STOCK_VAE:
        loader["inputs"]["vae_name"] = real
    return w, h


def work_factor(rec):
    """How much longer than one pass at the finished size (for the time estimate)."""
    return 1.0 + 1.0 / (SCALE * SCALE) if rec.get("more_detail") else 1.0
