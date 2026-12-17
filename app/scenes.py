"""Read a video prompt as scenes, however it was typed or dictated.

One reader for the whole app: the Scenes panel asks it through /api/scenes and the server uses it when it makes the
video, so what the panel shows is what gets made.

Understood (kind):
  numbered   "Scene 1: ...", "shot two - ...", "[Part 3]", "in the second scene ...", "Scene 1 (4s): ..."
             (scene, shot, clip, part, segment, stage, act; digits or words; punctuation optional, so dictation works)
  time       "0-3s: ...  3-6s: ...", "0:00 - 0:05 ..."
  list       lines starting "1." / "2)" / "3:"
  sequence   "First ... then ... finally ..."
  paragraphs two or more blocks separated by an empty line
  sentences  (Auto video) every sentence is a scene: a full stop or a new line ends it. Sentences that only describe
             (who, the look, light, sound, "10 second video") join the part that stays the same; a camera sentence
             joins the scene before it
Text before the first scene is the part that stays the same in every scene (who, where, the look).
"""
from __future__ import annotations

import re

_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
          "first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6, "seventh": 7, "eighth": 8,
          "ninth": 9, "tenth": 10}
_NUM = r"\d{1,2}|one|two|three|four|five|six|seven|eight|nine|ten"
_ORD = r"first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth"
_KIND = r"scene|shot|clip|part|segment|stage|act"
_SECS = r"(\d+(?:\.\d+)?)\s*(?:s|secs?|seconds?)\b"

_NUMBERED = re.compile(
    r"(?<![\w<])(?:(?:and\s+)?(?:then\s+)?(?:in|for)\s+the\s+|the\s+)?[\[(*#]*\s*"
    r"(?:(?:" + _KIND + r")\s*(?:number\s+|no\.?\s*|#\s*)?(" + _NUM + r")(?![\w:]?\d)|(" + _ORD + r")\s+(?:" + _KIND + r"))\b"
    r"\s*[\])*]*"
    r"(?:\s*[(\[,\-–—:]?\s*(?:for\s+|lasts\s+)?" + _SECS + r"\s*[)\]]?)?"
    r"\s*(?:[:.,)\]*\-–—]+\s*)?", re.I)
_TIME = re.compile(
    r"(?:(?<=^)|(?<=[\s.!?;,(\[]))[\[(]?\s*(?:(\d{1,2}):)?(\d{1,3}(?:\.\d+)?)\s*(?:s|secs?|seconds?)?\s*(?:-|–|—|to)\s*"
    r"(?:(\d{1,2}):)?(\d{1,3}(?:\.\d+)?)(\s*(?:s|secs?|seconds?)\b)?\s*[\])]?\s*([:\-–—,])?\s*", re.I)
_LIST = re.compile(r"(?m)^[ \t]*(\d{1,2})[ \t]*[.):][ \t]+")
_SEQ_FIRST = re.compile(r"(?:(?<=^)|(?<=[.!?;,\n]\s)|(?<=\n))(?:at first|first of all|firstly|first|to start(?: with)?|at the start|"
                        r"it starts with|starts? with|in the beginning|at the beginning)\b[,:]?\s+", re.I)
_SEQ_NEXT = re.compile(r"(?:(?<=^)|(?<=[\s.!?;,]))(?:and\s+)?(?:after that|and then|then|next|afterwards|secondly|thirdly|"
                       r"finally|lastly|at the end|in the end|to finish)\b[,:]?\s+", re.I)


def _tidy(body):
    b = (body or "").strip().strip(",;").strip()
    b = re.sub(r"(?i)[\s,]*\b(?:and then|then|and)\s*$", "", b).strip().strip(",;-–—").strip()
    if b and b[-1] not in ".!?\"'”":
        b += "."
    return b[:1].upper() + b[1:]


def _cut(text, marks, secs):
    out = []
    for i, m in enumerate(marks):
        end = marks[i + 1].start() if i + 1 < len(marks) else len(text)
        out.append({"seconds": secs[i], "text": _tidy(text[m.end():end])})
    return _tidy_head(text[:marks[0].start()]), out


def _tidy_head(head):
    h = (head or "").strip()
    h = re.sub(r"(?i)^\s*(?:always|in every scene|every scene|same in every scene)\s*:\s*", "", h)
    return re.sub(r"(?i)[\s,]*\b(?:in the|in|the)\s*$", "", h).strip().strip(",;:-–—").strip()


def _numbered(text):
    """Markers in order 1, 2, 3 ...; a later mention that breaks the order ("like in scene 1") is ordinary text."""
    marks, secs = [], []
    for m in _NUMBERED.finditer(text):
        raw = (m.group(1) or m.group(2) or "").lower()
        n = int(raw) if raw.isdigit() else _WORDS.get(raw, 0)
        if n == len(marks) + 1:
            marks.append(m)
            secs.append(float(m.group(3)) if m.group(3) and float(m.group(3)) > 0 else None)
    return (marks, secs) if len(marks) >= 2 else ([], [])


def _timed(text):
    marks, secs, last = [], [], -1.0
    for m in _TIME.finditer(text):
        if not (m.group(5) or m.group(6) or m.group(1) or m.group(3)):
            continue                                   # "2 to 3 people" is not a time
        a = float(m.group(2)) + 60 * float(m.group(1) or 0)
        b = float(m.group(4)) + 60 * float(m.group(3) or 0)
        if b <= a or a < last - 0.01 or (not marks and a > 0.5):
            continue
        marks.append(m)
        secs.append(round(b - a, 1))
        last = b
    return (marks, secs) if len(marks) >= 2 else ([], [])


def _listed(text):
    marks = []
    for m in _LIST.finditer(text):
        if int(m.group(1)) == len(marks) + 1:
            marks.append(m)
    return marks if len(marks) >= 2 else []


def _sequence(text):
    first = _SEQ_FIRST.search(text)
    if not first:
        return []
    marks = [first] + [m for m in _SEQ_NEXT.finditer(text, first.end())]
    return marks if len(marks) >= 2 else []


_ABBR = re.compile(r"(?:\b(?:mr|mrs|ms|dr|prof|sr|jr|st|vs|etc|approx|no|e\.g|i\.e|a\.m|p\.m)|\b[A-Za-z])\.$", re.I)
_OPEN, _CLOSE = "\u201c", "\u201d"

# a sentence that sets things up rather than happening
_SETUP = re.compile(
    r"^(?:there(?:'s| is| are)\b|make (?:it|this|the video)\b|keep\b|use\b|avoid\b|always\b|no\b|don'?t\b|do not\b|"
    r"(?:the )?(?:style|mood|lighting|light|look|setting|location|background|music|sound|audio|atmosphere|format|quality|colou?rs?)\b|"
    r"(?:shot|filmed|recorded) (?:on|in|with|like|at)\b|(?:cinematic|photo-?realistic|realistic|handheld|vertical|horizontal|landscape|"
    r"portrait|slow motion|black and white|natural|soft|warm|cold|moody|dramatic)\b(?!.*\b(?:he|she|they|it|man|woman|person)\b)|"
    r"it(?:'s| is)\b(?!\s+\w+ing\b)|(?:\d{3,4}p|[\d.]+[\s-]*(?:s|secs?|seconds?|minutes?))\b)", re.I)
_WEARS = re.compile(r"^(?:the |a |an |his |her |their )?(?:[\w'-]+ ){0,3}(?:(?:is|are) (?:wearing|dressed|aged|about \d|in (?:his|her|their) \d)|"
                    r"wears?\b|(?:has|have) (?:[\w,-]+ ){0,4}(?:hair|eyes|skin|beard|tattoos?|glasses|freckles)\b)", re.I)
_STATIC = re.compile(r"^(?:the |his |her |their )(?:[\w'-]+ ){1,3}(?:is|are) (?!\w+ing\b)(?:[\w-]+)(?:(?:,| and) [\w-]+)*[.!?]?$", re.I)
_CAMERA = re.compile(r"^(?:the )?(?:camera|shot)\b|^(?:close[- ]?up|wide shot|medium shot|zoom|pan|tilt|dolly|tracking shot)\b", re.I)
_VERBISH = re.compile(r"\b(?:\w+(?:[^s]s|ed|ing)|run|walk|dance|sit|stand|talk|kiss|fight|look|play|eat|drink|jump|swim|drive|fly|go|"
                      r"come|turn|laugh|smile|hug|wave|chase|sat|ran|went|stood|took|got|fell|began|threw|came|left|drank|ate|"
                      r"swam|flew|drove|held|put|said|says|is|are|was|were)\b", re.I)


_NOT_VERB = re.compile(r"\b(?:red|bed|shed|wooded|crowded|tired|aged|hundred|evening|morning|building|ceiling|clothing|wedding|"
                       r"lighting|king|ring|string|spring|wing|jeans|boots|shoes|heels|trousers|shorts|glasses|sunglasses|gloves|"
                       r"trees|mountains|clouds|stars|lights|flowers|woods|stairs|curtains|windows|hills|waves|his|hers|theirs|"
                       r"[\w]+-\w+ed)\b", re.I)
_ONLY_SETTING = re.compile(r"(?:(?:an?|make (?:it|this|the video)|in)\s+)?(?:\d{3,4}\s?p|[\d.]+[\s-]*(?:s|secs?|seconds?|minutes?)(?:[\s-]+long)?"
                           r"(?:\s+(?:video|clip|film))?|(?:vertical|horizontal|portrait|landscape|widescreen|square)(?:\s+(?:format|video))?)[.!]?", re.I)


def sentences(text):
    """Sentences as a person means them: a full stop, ! or ? (or a new line) ends one; not inside quotes, not in
    "Mr.", "3.5" or a trailing-off "..." that carries on."""
    out, cur, quoted = [], "", False
    t = str(text or "")
    for i, ch in enumerate(t):
        if ch == "\n":
            out.append(cur)
            cur, quoted = "", False
            continue
        cur += ch
        was = quoted
        if ch == '"':
            quoted = not quoted
        elif ch == _OPEN:
            quoted = True
        elif ch == _CLOSE:
            quoted = False
        nxt = t[i + 1:i + 2]
        if quoted or (nxt and not nxt.isspace()):
            continue
        rest = t[i + 1:].lstrip()[:1]
        if was and not quoted:                            # ... says "Hello."  She waves
            if cur.rstrip('"' + _CLOSE)[-1:] in tuple(".!?") and rest.isupper():
                out.append(cur)
                cur = ""
        elif ch in ".!?\u2026" and not (ch == "." and _ABBR.search(cur) and rest) \
                and not ((cur.endswith("..") or ch == "\u2026") and rest.islower()):
            out.append(cur)
            cur = ""
    out.append(cur)
    return [x.strip() for x in out if re.search(r"\w", x)]


def _by_sentence(text):
    """-> (what stays the same, scenes) or None when fewer than two things happen."""
    head, scenes = [], []
    for s in sentences(text):
        bare = re.match(r"(?i)^(?:a|an|the)\s", s) and not _VERBISH.search(_NOT_VERB.sub(" ", s))      # "A woman in a red coat."
        if _ONLY_SETTING.fullmatch(s):
            continue                                # length, size and shape are settings (see wishes), not pictures
        if _CAMERA.search(s) and scenes:
            scenes[-1] = _tidy(scenes[-1]) + " " + _tidy(s)
        elif bare or _CAMERA.search(s) or _SETUP.search(s) or _WEARS.search(s) or _STATIC.search(s):
            head.append(_tidy(s))
        else:
            scenes.append(s)
    if len(scenes) < 2:
        return None
    return " ".join(head), [{"seconds": None, "text": _tidy(x)} for x in scenes]


def parse(text, loose=True, by_sentence=False):
    """-> {"kind", "head", "scenes": [{"seconds", "text"}]}; kind "" and no scenes when it is one continuous clip.
    loose=False: only the ways that clearly mean separate scenes (numbered or a numbered list)."""
    text = str(text or "").replace("\r\n", "\n")
    marks, secs = _numbered(text)
    kind = "numbered"
    if not marks:
        marks, secs = _timed(text)
        kind = "time"
    if not marks:
        marks = _listed(text)
        secs, kind = [None] * len(marks), "list"
    blocks = [b.strip() for b in re.split(r"\n\s*\n+", text) if b.strip()]
    if not marks and by_sentence and len(blocks) < 2:
        got = _by_sentence(text)
        if got:
            return {"kind": "sentences", "head": got[0], "scenes": got[1]}
    if not marks and loose:
        marks = _sequence(text)
        secs, kind = [None] * len(marks), "sequence"
    if marks:
        head, scenes = _cut(text, marks, secs)
        if sum(1 for s in scenes if s["text"]) >= 2 or kind == "numbered":
            return {"kind": kind, "head": head, "scenes": scenes}
    if loose:
        if len(blocks) >= 2:
            return {"kind": "paragraphs", "head": "", "scenes": [{"seconds": None, "text": _tidy(b)} for b in blocks]}
    return {"kind": "", "head": text.strip(), "scenes": []}


_LEN = [
    re.compile(r"\b(\d{1,3}(?:\.\d+)?)[\s-]*(?:s|secs?|seconds?)[\s-]+(?:long\b|(?:[\w-]+\s+){0,3}?(?:video|clip|film|movie|animation|reel)\b)", re.I),
    re.compile(r"\b(?:video|clip|film|movie|reel|length|duration|long|total)\b[^.\n]{0,24}?\b(\d{1,3}(?:\.\d+)?)\s*(?:s|secs?|seconds?)\b", re.I),
    re.compile(r"(?:^|[.,;\n]\s*)(\d{1,3}(?:\.\d+)?)\s*(?:s|secs?|seconds?)\s*(?:$|[.,;\n])", re.I),
]
_MIN = re.compile(r"\b(\d|one|two|a|half a)[\s-]*minutes?[\s-]*(?:long\b|(?:[\w-]+\s+){0,3}?(?:video|clip|film)\b)", re.I)
_RES = re.compile(r"\b(480|576|720|832|1080)\s?p\b", re.I)


def wishes(text):
    """Length and resolution asked for in plain words: "a 10 second video", "make it 720p" -> {"seconds", "res"}."""
    t = str(text or "")
    out = {}
    first = next((m for m in (_NUMBERED.search(t),) if m), None)
    for rx in _LEN:
        m = rx.search(t)
        # "Scene 1 (4 seconds)" is that scene's own length, not the whole video's
        if m and not (first and any(x.start() <= m.start(1) < x.end() for x in _NUMBERED.finditer(t))):
            v = float(m.group(1))
            if 1 <= v <= 120:
                out["seconds"] = int(v) if v == int(v) else v
                break
    if "seconds" not in out:
        m = _MIN.search(t)
        if m:
            w = m.group(1).lower()
            out["seconds"] = int(60 * (0.5 if w == "half a" else 1 if w == "a" else _WORDS.get(w) or float(w)))
    m = _RES.search(t)
    if m:
        out["res"] = m.group(1) + "p"
    return out
