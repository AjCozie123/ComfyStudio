"""MOSS Image in Automatic: the settings its makers run it with, which the plain ComfyUI template leaves out.

  settings(graph, node_info)   "skip layer 22" on the negative side. OpenMOSS (SFT, Base) and lodestones (KroMOSS) both
                               publish their models with it on. It stops halfway, as MOSS photo workflows do: on all
                               the way looks less real, off lets details fall apart.
  NEGATIVE                     their negative prompt (without its "nsfw" word), used only when yours is empty.

Neither does anything at CFG 1 (Turbo, the 8-step LoRA), so both are left out there. The caption is craft.finish()."""

NODE = "SkipLayerGuidanceDiTSimple"
NEGATIVE = "worst quality, bad anatomy, watermark, jpeg artifact"


def fits(card):
    return card.get("family") == "MOSS" and card.get("task") == "t2i" and card.get("media") == "image"


def negative(yours, asked, cfg):
    """Your own negative prompt, or the makers' when the box is empty."""
    if (yours or "").strip() or cfg <= 1.05 or "watermark" in (asked or "").lower():
        return yours
    return NEGATIVE


def settings(graph, node_info):
    """True when the step was added. A workflow that already has one, or isn't a plain KSampler layout, is left alone."""
    samplers = [n for n in graph.values() if n.get("class_type") == "KSampler"]
    if NODE not in (node_info or {}) or len(samplers) != 1 or any("SkipLayer" in str(n.get("class_type")) for n in graph.values()):
        return False
    s = samplers[0]["inputs"]
    if not isinstance(s.get("model"), list) or not isinstance(s.get("cfg"), (int, float)) or s["cfg"] <= 1.05:
        return False
    graph["cs_moss_slg"] = {"class_type": NODE, "_meta": {"title": "MOSS: skip layer 22"},
                            "inputs": {"model": s["model"], "double_layers": "", "single_layers": "22", "start_percent": 0.0, "end_percent": 0.5}}
    s["model"] = ["cs_moss_slg", 0]
    return True
