"""ComfyUI nodes: Ideogram 4.6 Smart Edit (Precise / Multi-Reference / Box + Snapback).

Short plain text in -> Ideogram 4.6 instruction_caption JSON out, instantly. No text encoder, no LLM,
no token generation. Optional "eyes": DWPose keypoints (~0.5 s on CPU) + pixel sampling.

Outputs
  caption    -> CLIPTextEncode (no LoRA). Plain text passes through untouched when the node won't expand it.
  reference  -> the image to feed Ideogram as image 1 (ReferenceMultiLatent). When a hand moves or a
                person / baby / animal is removed, that spot is erased from this copy (OpenCV inpainting),
                so Ideogram cannot copy the old hand / the removed person back in.
  mask       -> what was erased (preview it with a mask preview node).
  snapback   -> the recommended Snapback switch value: OFF when limbs move or the whole image changes.
  reasoning  -> what each layer decided, for a Preview Any node.
  start_image / shape_hold -> for the Smart Sampler: full-cover outfits start from her own outline (see shape.py).
"""
import numpy as np
import torch

import comfy.utils
from comfy_extras.nodes_custom_sampler import SamplerCustomAdvanced, SplitSigmasDenoise
from comfy_extras.nodes_ideogram4 import ideogram4_sigmas

from . import engine, shape, vision

MODES = {"precise": "Precise image edit (one photo)", "multi": "Multi-reference edit (image 1 + references)",
         "box": "Box edit + Snapback (cropped area)"}


def _to_u8(img):
    return (img[0].detach().cpu().numpy() * 255).clip(0, 255).astype(np.uint8)


def _to_t(u8):
    return torch.from_numpy(u8.astype(np.float32) / 255.0)[None]


class _SmartEditBase:
    MODE = "precise"
    CATEGORY = "Ideogram 4.6"
    FUNCTION = "run"
    RETURN_TYPES = ("STRING", "IMAGE", "MASK", "BOOLEAN", "STRING", "MASK", "IMAGE", "BOOLEAN")
    RETURN_NAMES = ("caption", "reference", "mask", "snapback", "reasoning", "edit_area", "start_image", "shape_hold")

    @classmethod
    def INPUT_TYPES(cls):
        req = {
            "prompt": ("STRING", {"multiline": True, "default": "",
                                  "tooltip": "Your short edit, in your own words. e.g. 'remove the baby, she is holding a mug of coffee'."}),
            "image": ("IMAGE", {"tooltip": "Image 1: the photo being edited (the same image that goes into the edit)."}),
        }
        opt = {
            "subject": ("STRING", {"default": "auto", "tooltip": "Who is edited. 'auto' reads it from your words ('the man on the left', 'she')."}),
            "keep": ("STRING", {"multiline": True, "default": "", "tooltip": "Optional extra things that must not change, separated by commas."}),
            "use_pose_model": ("BOOLEAN", {"default": True, "tooltip": "DWPose (no LLM, ~0.5 s) finds people and where each hand is."}),
            "prepare_reference": ("BOOLEAN", {"default": True, "tooltip": "Erase a hand that moves / a person that is removed from the reference so Ideogram can't duplicate it."}),
            "snapback_mode": (["auto", "on", "off"], {"default": "auto", "tooltip": "auto: OFF for moving limbs and whole-image changes, ON for local edits."}),
            "enabled": ("BOOLEAN", {"default": True, "tooltip": "Off = your text passes through unchanged (same as no node)."}),
        }
        if cls.MODE in ("box", "multi"):
            opt["box_mask"] = ("MASK", {"tooltip": "The box you drew. When the box is in use, erasing only happens inside it."})
            opt["use_box"] = ("BOOLEAN", {"default": False, "forceInput": True, "tooltip": "Link the 'Use the box' switch here."})
        if cls.MODE == "multi":
            opt["reference_count"] = ("INT", {"default": 2, "min": 1, "max": 5, "tooltip": "How many images go into the edit (image 1 + references). Ignored when the 'use image 2/3' switches are linked."})
            opt["use_image_2"] = ("BOOLEAN", {"default": False, "forceInput": True, "tooltip": "Link the 'Use image 2' switch here."})
            opt["use_image_3"] = ("BOOLEAN", {"default": False, "forceInput": True, "tooltip": "Link the 'Use image 3' switch here."})
        opt["hold_figure"] = ("BOOLEAN", {"default": True, "tooltip": "Full-cover outfits (bodysuit, catsuit, jumpsuit...) start from her real outline so her figure isn't slimmed. Takes about twice as long."})  # last: saved workflows store widget values by position
        return {"required": req, "optional": opt}

    def run(self, prompt, image, subject="auto", keep="", use_pose_model=True, prepare_reference=True,
            snapback_mode="auto", enabled=True, reference_count=1, box_mask=None, use_box=False, use_image_2=None, use_image_3=None, hold_figure=True):
        h, w = image.shape[1], image.shape[2]
        empty = torch.zeros((1, h, w), dtype=torch.float32)
        if not enabled:
            return (prompt, image, empty, snapback_mode != "off", "Smart Edit disabled: prompt passed through.", empty, image, False)
        v = vision.analyse(image) if use_pose_model else {"light": vision.light_words(_to_u8(image)), "people": []}
        n_refs = reference_count if self.MODE == "multi" else 1
        if self.MODE == "multi" and (use_image_2 is not None or use_image_3 is not None):
            n_refs = 1 + int(bool(use_image_2)) + int(bool(use_image_3))
        caption, why, is_json, snap = engine.build(prompt, subject=subject, keep_extra=keep, n_refs=n_refs, vision=v, mode=self.MODE)
        lines = [f"[mode] {MODES[self.MODE]}" + (f", {n_refs} image(s)" if self.MODE == "multi" else "")]
        if v.get("note"):
            lines.append(f"[vision] {v['note']}")
        lines.append(why)
        ref, mask_u8 = image, np.zeros((h, w), np.uint8)
        area_u8 = np.zeros((h, w), np.uint8)
        people = v.get("people") or []
        start, hold = image, False
        if is_json and prepare_reference and people:
            si = getattr(engine.build, "last_subject_index", -1)
            subj_p = people[si] if 0 <= si < len(people) else max(people, key=lambda p: p["area"])
            # a hand hanging at the side can't be duplicated onto the body, and Ideogram copies the blur left by erasing it
            hands = [s for s in getattr(engine.build, "last_moved_hands", []) if subj_p["hands"][s][0] != "down"]
            if hands:
                mask_u8 |= vision.hand_mask(subj_p, hands, h, w)
                lines.append(f"[reference] erased the {' and '.join(hands)} hand of the subject so it cannot be duplicated")
            tg = getattr(engine.build, "last_targets", [])
            if tg:
                area_u8 = vision.edit_area(subj_p, tg, h, w)
                lines.append(f"[lock] only {round(100 * (area_u8 > 0).mean())}% of the photo may change; Smart Lock pastes your original back everywhere else")
            gone = engine.pick_removed(people, subj_p, getattr(engine.build, "last_removed_people", []))
            for p in gone:
                mask_u8 |= vision.body_mask(p, h, w)
                lines.append(f"[reference] erased the removed person/animal at {p.get('position') or 'its spot'}")
            if mask_u8.any() and use_box and box_mask is not None:
                import cv2
                bm = (box_mask[0].detach().cpu().numpy() > 0.5).astype(np.uint8) * 255
                if bm.shape != mask_u8.shape:
                    bm = cv2.resize(bm, (w, h), interpolation=cv2.INTER_NEAREST)
                if bm.any():
                    mask_u8 &= bm
                    lines.append("[reference] box in use: erasing only inside the box")
            if mask_u8.any():
                ref = _to_t(vision.erase(_to_u8(image), mask_u8)).to(image.device)
        outfit = getattr(engine.build, "last_outfit", None)
        want = shape.wanted(outfit) if is_json and hold_figure and outfit else None
        if isinstance(want, dict) and (self.MODE == "box" or box_mask is not None):
            want = "only the main 02, 03 and 05 Smart workflows have it, not the Box ones"
        if isinstance(want, dict) and not all(t in ((None, "body"), (None, "face")) for t in engine.build.last_targets or [("", "")]):
            want = "this prompt also changes her pose, the background or something else, and the hold would pin those in place. Do the outfit on its own first"
        if isinstance(want, dict):
            painted = None
            if people:
                si = getattr(engine.build, "last_subject_index", -1)
                subj_p = people[si] if 0 <= si < len(people) else max(people, key=lambda p: p["area"])
                painted = shape.paint(_to_u8(ref), subj_p, want)
            if painted is None:
                lines.append("[figure] hold OFF: needs the pose model, with her face and both shoulders in view")
            else:
                start, hold = _to_t(painted).to(image.device), True
                lines.append(f"[figure] hold ON: the {want['colour']} suit starts from her own outline (two passes, about twice as long)")
        elif want:
            lines.append(f"[figure] hold OFF: {want}")
        if snapback_mode == "on":
            snap = True
        elif snapback_mode == "off":
            snap = False
        elif mask_u8.any():
            snap = False
        lines.append(f"[snapback] {'ON' if snap else 'OFF'} ({snapback_mode})")
        if not area_u8.any():
            lines.append("[lock] off for this edit (whole image may change)")
        return (caption, ref, torch.from_numpy(mask_u8.astype(np.float32) / 255.0)[None], bool(snap), "\n".join(lines),
                torch.from_numpy(area_u8.astype(np.float32) / 255.0)[None], start, hold)


class IdeogramSmartSampler:
    """SamplerCustomAdvanced, plus the two-pass figure hold when Smart Edit asks for it."""
    CATEGORY = "Ideogram 4.6"
    FUNCTION = "run"
    RETURN_TYPES = ("LATENT",)
    RETURN_NAMES = ("latent",)
    DESCRIPTION = ("The normal sampler, unless Smart Edit turns shape_hold on. Then it uses double the steps and two passes that start "
                   "from start_image: the first sets the outfit on her outline, the second adds the real material.")

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"noise": ("NOISE",), "guider": ("GUIDER",), "sampler": ("SAMPLER",), "sigmas": ("SIGMAS",),
                             "latent_image": ("LATENT",), "vae": ("VAE",), "start_image": ("IMAGE",),
                             "shape_hold": ("BOOLEAN", {"forceInput": True}),
                             "width": ("INT", {"forceInput": True}), "height": ("INT", {"forceInput": True}),
                             "shape_pass": ("FLOAT", {"default": 0.85, "min": 0.5, "max": 1.0, "step": 0.01,
                                                      "tooltip": "Lower = holds her figure harder but looks more like paint. Higher = more real, but slimmer."}),
                             "material_pass": ("FLOAT", {"default": 0.65, "min": 0.1, "max": 1.0, "step": 0.01,
                                                         "tooltip": "How much the second pass redraws the material."})}}

    def run(self, noise, guider, sampler, sigmas, latent_image, vae, start_image, shape_hold, width, height, shape_pass=0.85, material_pass=0.65):
        same_shape = abs((start_image.shape[2] / start_image.shape[1]) / (width / height) - 1) < 0.05
        if not shape_hold or not same_shape:
            return (SamplerCustomAdvanced.execute(noise, guider, sampler, sigmas, latent_image)[0],)
        px = comfy.utils.common_upscale(start_image.movedim(-1, 1), width, height, "lanczos", "disabled").movedim(1, -1)
        latent = {"samples": vae.encode(px[..., :3])}
        fine = ideogram4_sigmas(2 * (sigmas.shape[-1] - 1), width, height, 1.25, 2.25, 0.25)
        for strength in (shape_pass, material_pass):
            latent = SamplerCustomAdvanced.execute(noise, guider, sampler, SplitSigmasDenoise.execute(fine, strength)[1], latent)[0]
        return (latent,)


class IdeogramSmartLock:
    """Pastes the original photo back everywhere outside Smart Edit's edit_area. Empty area = passes the edit through."""
    CATEGORY = "Ideogram 4.6"
    FUNCTION = "run"
    RETURN_TYPES = ("IMAGE",)
    RETURN_NAMES = ("image",)
    DESCRIPTION = ("Keeps everything you did not ask to change pixel-identical: only the area Smart Edit outlined (the moving arm, "
                   "the new object, the face for expression changes) comes from the edit. Off automatically for whole-image edits.")

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"edited": ("IMAGE",), "original": ("IMAGE",), "edit_area": ("MASK",)},
                "optional": {"feather": ("INT", {"default": 24, "min": 0, "max": 128, "tooltip": "Soft edge width in pixels."}),
                             "enabled": ("BOOLEAN", {"default": True})}}

    def run(self, edited, original, edit_area, feather=24, enabled=True):
        if not enabled or edit_area is None or float(edit_area.max()) <= 0:
            return (edited,)
        e = _to_u8(edited)
        o = _to_u8(original)
        a = (edit_area[0].detach().cpu().numpy() > 0.5).astype(np.uint8) * 255
        if a.shape != e.shape[:2]:
            import cv2
            a = cv2.resize(a, (e.shape[1], e.shape[0]), interpolation=cv2.INTER_NEAREST)
        return (_to_t(vision.lock_outside(e, o, a, int(feather))).to(edited.device),)


class IdeogramSmartEditPrecise(_SmartEditBase):
    MODE = "precise"
    DESCRIPTION = ("Instant Magic Prompt replacement for the Precise Image Edit workflow: short text -> structured Ideogram 4.6 "
                   "edit caption, no text encoder and no tokens. Uses the pose model to see people and hands.")


class IdeogramSmartEditMulti(_SmartEditBase):
    MODE = "multi"
    DESCRIPTION = ("Instant caption for the Multi-Reference workflow: 'the woman from image 1 wearing the watch from image 2 in "
                   "the gallery from image 3'. Attributes every image, never uses _remove types (official rule for 2+ images).")


class IdeogramSmartEditBox(_SmartEditBase):
    MODE = "box"
    DESCRIPTION = ("Instant caption for the Magic Snapback / Box workflows. Drops frame-position words (the crop changes the "
                   "framing) and sets the Snapback switch: OFF for pose / arm changes, ON for local swaps and recolours.")


NODE_CLASS_MAPPINGS = {
    "IdeogramSmartEditPrecise": IdeogramSmartEditPrecise,
    "IdeogramSmartEditMulti": IdeogramSmartEditMulti,
    "IdeogramSmartEditBox": IdeogramSmartEditBox,
    "IdeogramSmartLock": IdeogramSmartLock,
    "IdeogramSmartSampler": IdeogramSmartSampler,
}
NODE_DISPLAY_NAME_MAPPINGS = {
    "IdeogramSmartEditPrecise": "Ideogram 4.6 Smart Edit: Precise (instant JSON, no Magic Prompt)",
    "IdeogramSmartEditMulti": "Ideogram 4.6 Smart Edit: Multi-Reference (instant JSON)",
    "IdeogramSmartEditBox": "Ideogram 4.6 Smart Edit: Box + Snapback (instant JSON)",
    "IdeogramSmartLock": "Ideogram 4.6 Smart Lock (keep untouched areas pixel-identical)",
    "IdeogramSmartSampler": "Ideogram 4.6 Smart Sampler (holds her figure in full-cover outfits)",
}
