"""Ideogram 4.6 Edit Builder: turns a few plain-English fields into the instruction_caption JSON
that Ideogram 4.6 was trained on. No AI model, no waiting: it is pure text assembly.

Fields take one instruction per line.
  Change : "her black top -> a red silk blouse"   (or just "make her top red")
  Move   : "her right hand: on her waist -> raised toward the camera holding the glass"
  Add    : "a tall glass of orange spritzer with ice cubes, a straw and an orange slice"
  Remove : "the cup on the table"
  Background : "a sunny beach at golden hour"
  Style  : "warm golden-hour light"
  Keep   : "face, hair, bikini, room" (commas or lines)
"""
import json
import re

LIMB_WORDS = re.compile(r"\b(arm|arms|hand|hands|finger|fingers|leg|legs|foot|feet|elbow|wrist|knee)\b", re.I)
ARROW = re.compile(r"\s*(?:->|→|=>)\s*")


def _lines(text):
    out = []
    for raw in (text or "").replace("\r", "").split("\n"):
        line = raw.strip().strip("-•*").strip()
        if line:
            out.append(line.rstrip("."))
    return out


def _items(text):
    out = []
    for line in _lines(text):
        out.extend(p.strip() for p in line.split(",") if p.strip())
    return out


def _cap(s):
    return s[:1].upper() + s[1:] if s else s


POSS = re.compile(r"^(her|his|their|its|the)\s+", re.I)


def _noun(part):
    """'her right hand' -> 'right hand'."""
    return POSS.sub("", part.strip())


def _same(subj):
    """'the woman' -> 'The same woman'."""
    return "The same " + POSS.sub("", subj) if subj.lower().startswith("the ") else "The same " + subj


class IdeogramEditBuilder:
    CATEGORY = "Ideogram 4.6"
    FUNCTION = "build"
    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("caption",)
    DESCRIPTION = ("Instant replacement for Magic Prompt: fill in the fields (one instruction per line) and it writes the "
                   "structured instruction caption Ideogram 4.6 edits were trained on. Move lines automatically say the "
                   "body part leaves its old spot and that the person keeps exactly two arms and two hands.")

    @classmethod
    def INPUT_TYPES(cls):
        ml = lambda tip: ("STRING", {"multiline": True, "default": "", "tooltip": tip})
        return {
            "required": {
                "subject": ("STRING", {"default": "the woman", "tooltip": "Who is being edited, e.g. 'the woman', 'the man on the left'."}),
                "change": ml("Things that change, one per line. 'old -> new' works best: her black top -> a red silk blouse"),
                "move": ml("Body parts that move, one per line: 'part: where it is now -> where it goes'. "
                           "Example: her right hand: on her waist -> raised toward the camera holding the glass"),
                "add": ml("New things to add, one per line, with where they go."),
                "remove": ml("Things to remove, one per line. The space is filled with the background."),
                "background": ml("New background (leave empty to keep it)."),
                "style": ml("Lighting / colour / art-style changes (leave empty to keep the photo's look)."),
                "keep": ml("Extra things that must not change, separated by commas or lines (face, hair and identity are always kept)."),
            }
        }

    def build(self, subject, change, move, add, remove, background, style, keep):
        subj = (subject or "the person").strip()
        Subj = _cap(subj)
        changes, keeps, style_changes, style_keeps, summary = [], [], [], [], []
        limbs = False

        for line in _lines(move):
            part, sep, rest = line.partition(":")
            if not sep:
                part, rest = "", line
            if ARROW.search(rest):
                src, dst = ARROW.split(rest, maxsplit=1)
            else:
                src, dst = "", rest
            part = part.strip()
            src, dst = src.strip(), dst.strip()
            limbs = limbs or bool(LIMB_WORDS.search(line))
            if part and src:
                desc = (f"Move {part} ({subj} from image 1): it is no longer {src}; it is now {dst}. "
                        f"The place where it used to be ({src}) is now uncovered and shows what is naturally there. "
                        f"Do not add a new {_noun(part)}; the existing one moves.")
                summary.append(f"{part} now {dst}")
            elif part:
                desc = (f"Move {part} ({subj} from image 1) so that it is {dst}. It leaves its previous position, "
                        f"which is now uncovered. Do not add a new {_noun(part)}; the existing one moves.")
                summary.append(f"{part} now {dst}")
            else:
                desc = (f"Change the pose of {subj} from image 1: {dst}. Any body part that moves leaves its previous "
                        f"position; nothing is duplicated.")
                summary.append(dst)
            changes.append({"type": "character_reference:character_modify", "desc": desc})

        for line in _lines(change):
            if ARROW.search(line):
                old, new = ARROW.split(line, maxsplit=1)
                desc = f"Change {old.strip()} ({subj} from image 1) to {new.strip()}. Only this changes."
                summary.append(f"{old.strip()} changed to {new.strip()}")
            else:
                desc = f"{_cap(line)} ({subj} from image 1). Only this changes."
                summary.append(line)
            limbs = limbs or bool(LIMB_WORDS.search(line))
            changes.append({"type": "character_reference:character_modify", "desc": desc})

        for line in _lines(add):
            limbs = limbs or bool(LIMB_WORDS.search(line))
            changes.append({"type": "object_add", "desc": f"Add to image 1: {line}. It is naturally lit to match the "
                                                          f"scene, correctly sized, and resting on or held by something real."})
            summary.append(f"with {line}")

        for line in _lines(remove):
            changes.append({"type": "object_remove", "desc": f"Remove {line} from image 1 completely and fill the space "
                                                             f"with what would naturally be behind it, matching the "
                                                             f"surrounding texture and lighting."})
            summary.append(f"without {line}")

        bg = " ".join(_lines(background))
        if bg:
            changes.append({"type": "background_variation", "desc": f"Replace the background behind {subj} from image 1 "
                                                                    f"with {bg}, lit consistently with {subj}."})
            summary.append(f"in front of {bg}")

        st = " ".join(_lines(style))
        if st:
            style_changes.append({"type": "style_transfer", "desc": f"From the look of image 1 to {st}."})

        # what stays
        keeps.append({"type": "character_reference:character_same",
                      "desc": f"{Subj} from image 1: same face, identity, expression, hairstyle, skin tone and body "
                              f"shape, apart from the changes above."})
        if limbs:
            keeps.append({"type": "character_reference:character_same",
                          "desc": f"{Subj} has exactly two arms, two hands and two legs, all naturally attached at the "
                                  f"shoulders and hips, with five fingers per hand; no extra, duplicated or floating limbs."})
        if not _lines(move):
            keeps.append({"type": "character_reference:character_same",
                          "desc": f"The pose of {subj} from image 1."})
        extra = _items(keep)
        if extra:
            keeps.append({"type": "object_reference:object_same",
                          "desc": "Unchanged from image 1: " + ", ".join(extra) + "."})
        if not bg:
            keeps.append({"type": "background_reference", "desc": "The background and setting from image 1, unchanged."})
        if not st:
            style_keeps.append({"type": "style_reference",
                                "desc": "The lighting, colours, camera angle, framing and photographic look of image 1."})

        if not changes and not style_changes:
            high = "Image 1 unchanged."
        else:
            high = f"{_same(subj)} from image 1" + (", " + "; ".join(summary) if summary else "") + "."
        caption = {"instruction_caption": {
            "high_level_instruction": high,
            "content_change_instructions": changes,
            "content_that_stay_the_same": keeps,
            "style_change_instructions": style_changes,
            "style_that_stay_the_same": style_keeps,
        }}
        return (json.dumps(caption, ensure_ascii=False, separators=(",", ":")),)


NODE_CLASS_MAPPINGS = {"IdeogramEditBuilder": IdeogramEditBuilder}
NODE_DISPLAY_NAME_MAPPINGS = {"IdeogramEditBuilder": "Ideogram 4.6 Edit Builder (instant, no Magic Prompt)"}

# ---- Smart Edit nodes (free text -> instruction caption, pose-aware, no LLM). Kept separate so a failure
# ---- there can never break the Edit Builder above.
try:
    from .smart_edit.nodes import NODE_CLASS_MAPPINGS as _SM, NODE_DISPLAY_NAME_MAPPINGS as _SD
    NODE_CLASS_MAPPINGS.update(_SM)
    NODE_DISPLAY_NAME_MAPPINGS.update(_SD)
except Exception as _e:  # pragma: no cover
    print(f"[IdeogramEditBuilder] Smart Edit nodes not loaded: {_e}")
