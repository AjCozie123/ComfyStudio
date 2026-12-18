"""Comfy Studio - a simple local web app for MiniMax-H3-Image via ComfyUI.

Binds ONLY to 127.0.0.1 and this PC's own Tailscale address (if it has one). Never 0.0.0.0.
Port 8198: 8197 is already taken as a lock socket by the AI Studio App keeper.
Tailnet (non-loopback) clients need the PIN in data\\PIN.txt; a session cookie lasts 30 days.
Talks to the ComfyUI saved in data/settings.json (127.0.0.1:8188 by default). Does not start or stop ComfyUI.
"""
from __future__ import annotations

import copy, gzip, hashlib, math, hmac, io, ipaddress, json, logging, os, re, secrets, shutil, socket, struct
import random, sys, threading, time, traceback, uuid, urllib.error, urllib.parse, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from socketserver import ThreadingMixIn

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import graphs
import aliases
import pe as PE
import pc_browse
import installer as INST
import custom_nodes as CN
import clothing_guard as CG
import lora_index as LI
import lora_lookup as LL
import understanding as UND
import library as LIB
import assist as ASSIST
import camera as CAMERA
import appearance as APPEARANCE
import nudity as NUDITY
import workflow_registry as WF
import char_swap as CSW
import prompt_dialect as PD
import plain as PLAIN
import craft as CRAFT
import words as WORDS
import nodes_manager as NM
import updater as UPD
import specs as SP
import scenes as SC
import board as BOARD
import edit_types as ET
import comfy_memory as CM
import more_detail as MD
import moss as MOSS
import consistency as CB
import ideogram as IDEO
import ideogram_smart as SMART
from validate_graphs import fetch_object_info, validate_graph, _combo_values

PORT = int(os.environ.get("H3STUDIO_PORT", "8198"))
DATA = os.path.join(HERE, "data")
# Where ComfyUI and its folders are on THIS PC: detected from ComfyUI itself, saved in data/settings.json
import app_paths  # noqa: E402
SETTINGS = app_paths.resolve(DATA)
COMFY = SETTINGS["comfy_url"].rstrip("/")
_cu = urllib.parse.urlsplit(COMFY)
COMFY_HOST, COMFY_PORT = (_cu.hostname or "127.0.0.1"), (_cu.port or 8188)
# every module talks to the SAME ComfyUI (ComfyUI Desktop uses port 8000, others may differ)
import validate_graphs as _VG  # noqa: E402
_VG.COMFY = COMFY
NM.COMFY = COMFY
os.environ["COMFY_URL"] = COMFY             # read by comfy_convert when it is first used
OUTPUT = SETTINGS["output_dir"]
APP_OUT = "ComfyStudio"
INPUT = SETTINGS["input_dir"]
INPUT_SUB = "ComfyStudio"
# this PC only, plus its own Tailscale address(es) for the optional phone access
def _remembered_tailnet():
    """Tailscale addresses seen before (kept in settings.json), so a start before Tailscale is up still retries them."""
    out = []
    for h in SETTINGS.get("tailnet_ips") or []:
        try:
            if isinstance(h, str) and ipaddress.ip_address(h) in app_paths.TAILNET:
                out.append(h)
        except ValueError:
            pass
    return out


def _edition():
    """'pc' for the public PC version (release.json): this PC only, no phone / PIN. Anything else: full."""
    try:
        return str(json.load(open(os.path.join(HERE, "release.json"), encoding="utf-8")).get("edition") or "full")
    except (OSError, ValueError):
        return "full"


PC_ONLY = _edition() == "pc"
HOSTS = ["127.0.0.1"] + ([] if PC_ONLY else [h for h in dict.fromkeys(app_paths.tailnet_ips() + _remembered_tailnet() + SETTINGS.get("extra_hosts", []))
                                             if h not in ("127.0.0.1", "0.0.0.0")])
STATIC = os.path.join(HERE, "static")
GALLERY = os.path.join(DATA, "gallery.jsonl")
THUMBS = os.path.join(DATA, "thumbs")
TAILNET = ipaddress.ip_network("100.64.0.0/10")
CLIENT_ID = "h3studio-" + uuid.uuid4().hex[:8]
STOP_FILE = os.path.join(DATA, "STOP")
MAX_UPLOAD = 80 * 1024 * 1024
MAX_MEDIA_UPLOAD = 600 * 1024 * 1024       # videos / audio clips for workflows that take them
MEDIA_EXT = {".mp4": "video/mp4", ".mov": "video/quicktime", ".webm": "video/webm", ".mkv": "video/x-matroska",
             ".m4v": "video/mp4", ".avi": "video/x-msvideo", ".mp3": "audio/mpeg", ".wav": "audio/wav",
             ".flac": "audio/flac", ".ogg": "audio/ogg", ".m4a": "audio/mp4", ".aac": "audio/aac"}

os.makedirs(DATA, exist_ok=True)
pc_browse.set_comfy_roots(INPUT, OUTPUT)
NM.COMFY = COMFY
os.makedirs(THUMBS, exist_ok=True)
os.makedirs(os.path.join(INPUT, INPUT_SUB), exist_ok=True)
os.makedirs(os.path.join(OUTPUT, APP_OUT), exist_ok=True)
os.makedirs(os.path.join(OUTPUT, APP_OUT, "_sources"), exist_ok=True)


# ---------- where results are saved: ComfyStudio/<engine>/<model>/<t2i | edit | video>/ ----------
_BAD_SEG = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')


def _seg(s, fallback):
    """One safe Windows folder name."""
    s = re.sub(r"\s+", " ", _BAD_SEG.sub(" ", str(s or ""))).strip(" .")
    return s[:60].strip(" .") or fallback


def model_label(name):
    """'Krea2\\krea2_turbo_int8_convrot.safetensors' -> 'krea2_turbo_int8_convrot'."""
    base = re.split(r"[\\/]", str(name or ""))[-1]
    return re.sub(r"\.(safetensors|gguf|ckpt|pt|pth|sft|bin)$", "", base, flags=re.I)


def engine_label(card):
    """'Krea 2 Edit · Image edit' -> 'Krea 2 Edit'."""
    return str((card or {}).get("name") or (card or {}).get("id") or "Workflow").split(" \u00b7 ")[0].replace("(built-in)", "").strip()


def kind_label(card=None, mode=None):
    if card is not None:
        if (card.get("media") or "") == "video":
            return "video"
        t = str(card.get("task") or "")
        return "edit" if t in ("edit", "inpaint") else ("video" if "v" in t and t != "t2i" else "t2i")
    return "edit" if mode == "edit" else "t2i"


_MODEL_EXT = (".safetensors", ".gguf", ".ckpt", ".sft", ".pt", ".pth", ".bin")


def graph_model(g):
    """The main diffusion model file a graph loads (UNET / checkpoint / GGUF / MiniMax H3 AIO loader)."""
    nodes = list((g or {}).values())
    for key in ("unet_name", "ckpt_name", "model_text_image"):
        for n in nodes:
            v = (n.get("inputs") or {}).get(key)
            if isinstance(v, str) and v:
                return v
    # any other loader: an input called model... holding a model file (not a LoRA / VAE / encoder / upscaler)
    for n in nodes:
        cls = str(n.get("class_type") or "")
        if not re.search(r"loader|model", cls, re.I) or re.search(r"lora|vae|clip|upscale|encoder", cls, re.I):
            continue
        for k, v in (n.get("inputs") or {}).items():
            if k.lower().startswith("model") and isinstance(v, str) and v.lower().endswith(_MODEL_EXT):
                return v
    return ""


def out_dir(engine, model, kind):
    return "/".join([APP_OUT, _seg(engine, "Other engine"), _seg(model_label(model), "Unknown model"), _seg(kind, "other")])
pc_browse.ensure_config(DATA)
try:
    APPEARANCE.configure(data_dir=DATA, max_workers=1)
except Exception:
    pass

# app.log used to grow forever (every request is logged; 31 MB after two weeks): keep 4 files of 5 MB at most
import logging.handlers as _lh
try:
    _log_handler = _lh.RotatingFileHandler(os.path.join(DATA, "app.log"), maxBytes=5 * 1024 * 1024, backupCount=3,
                                           encoding="utf-8", delay=True)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", handlers=[_log_handler])
except Exception:
    logging.basicConfig(filename=os.path.join(DATA, "app.log"), level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("h3studio")

# ---------------------------------------------------------------- the Console pill (what the app is doing, live)
import collections as _collections
CONSOLE = _collections.deque(maxlen=500)
_console_n = [0]
_console_lock = threading.Lock()


def console_add(text):
    with _console_lock:
        _console_n[0] += 1
        CONSOLE.append({"n": _console_n[0], "t": time.strftime("%H:%M:%S"), "m": str(text)[:500]})


class _ConsoleLog(logging.Handler):
    """The app's own log lines worth seeing: warnings, errors, and what it did. Page refreshes (GETs) are left out."""
    def emit(self, r):
        try:
            msg = r.getMessage()
        except Exception:
            return
        if r.levelno < logging.WARNING:
            if '"GET ' in msg or '"HEAD ' in msg or "/api/clientlog" in msg or "/api/console" in msg:
                return
            if '"POST ' in msg:
                m = re.search(r'"POST (/api/[\w/]+)', msg)
                if not m or m.group(1) in ("/api/jobs",):
                    return
                msg = "Request received: " + m.group(1).replace("/api/", "")
        if r.exc_info and r.exc_info[1] is not None:
            msg += " (%s: %s)" % (type(r.exc_info[1]).__name__, r.exc_info[1])
        lead = "ERROR: " if r.levelno >= logging.ERROR else "Warning: " if r.levelno >= logging.WARNING else ""
        console_add(lead + msg.split("\n")[0])


log.addHandler(_ConsoleLog())


def _safe_input_path(name):
    rel = str(name or "").replace("\\", "/").lstrip("/")
    if not rel or ".." in rel.split("/"):
        return None
    full = os.path.abspath(os.path.join(INPUT, rel.replace("/", os.sep)))
    root = os.path.abspath(INPUT)
    try:
        if os.path.commonpath([root, full]) != root:
            return None
    except ValueError:
        return None
    return full


def appearances_for(names, wait=1.0):
    names = list(names or [])
    if not names:
        return []
    try:
        paths = [_safe_input_path(n) for n in names]
        APPEARANCE.prefetch_many([p for p in paths if p])
        return APPEARANCE.get_many(paths, wait=wait)
    except Exception:
        return [None] * len(names)




# ------------------------------------------------------------------ auth
def _ph(pin, salt):
    return hashlib.pbkdf2_hmac("sha256", pin.encode(), bytes.fromhex(salt), 200_000).hex()


def _conf():
    p = os.path.join(DATA, "auth.json")
    if not os.path.exists(p):
        pin = "%06d" % secrets.randbelow(10 ** 6)
        salt = secrets.token_hex(16)
        rec = {"salt": salt, "hash": _ph(pin, salt), "secret": secrets.token_hex(32)}
        json.dump(rec, open(p, "w"))
        if PC_ONLY:
            return rec              # PC version: nothing is reachable from other devices, so no PIN file
        with open(os.path.join(DATA, "PIN.txt"), "w", encoding="utf-8") as f:
            f.write(pin + "\n\nPhone PIN for Comfy Studio (http://%s:%d).\nChange it from this PC: open http://127.0.0.1:%d and use Advanced, or edit this file after stopping the app and deleting data\\auth.json.\n" % (
                (HOSTS[1] if len(HOSTS) > 1 else "your-tailscale-ip"), PORT, PORT))
    return json.load(open(p))


AUTH = _conf()
_fails = {}


def make_session():
    exp = int(time.time()) + 30 * 86400
    body = "%d.%s" % (exp, secrets.token_hex(8))
    return body + "." + hmac.new(bytes.fromhex(AUTH["secret"]), body.encode(), "sha256").hexdigest()


def session_ok(tok):
    try:
        exp, nonce, sig = tok.split(".")
        good = hmac.new(bytes.fromhex(AUTH["secret"]), ("%s.%s" % (exp, nonce)).encode(), "sha256").hexdigest()
        return hmac.compare_digest(sig, good) and int(exp) > time.time()
    except Exception:
        return False


def set_pin(pin):
    global AUTH
    if not re.fullmatch(r"\d{4,10}", pin or ""):
        return "PIN must be 4-10 digits."
    AUTH = dict(AUTH, salt=secrets.token_hex(16), secret=secrets.token_hex(32))
    AUTH["hash"] = _ph(pin, AUTH["salt"])
    json.dump(AUTH, open(os.path.join(DATA, "auth.json"), "w"))
    with open(os.path.join(DATA, "PIN.txt"), "w", encoding="utf-8") as f:
        f.write(pin + "\n")
    return "PIN changed. Phones need to sign in again."


# ------------------------------------------------------------------ ComfyUI HTTP
def comfy(method, path, body=None, timeout=30, raw=False):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        COMFY + path, data=data, method=method,
        headers={"Content-Type": "application/json"} if data else {},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as f:
            b = f.read()
            return b if raw else (json.loads(b) if b else {})
    except urllib.error.HTTPError as e:
        raw_b = e.read() or b""
        try:
            parsed = json.loads(raw_b.decode("utf-8", "replace"))
        except Exception:
            parsed = {"error": raw_b.decode("utf-8", "replace") or str(e)}
        parsed["_http"] = e.code
        raise ComfyError(format_comfy_error(parsed), parsed)


class ComfyError(Exception):
    def __init__(self, message, payload=None):
        super().__init__(message)
        self.payload = payload or {}


def format_comfy_error(payload):
    """Turn ComfyUI's /prompt and execution errors into a short readable message."""
    if not isinstance(payload, dict):
        return str(payload)
    parts = []
    err = payload.get("error")
    if isinstance(err, dict):
        msg = err.get("message") or err.get("type") or ""
        details = err.get("details") or err.get("extra_info") or ""
        if isinstance(details, dict):
            details = details.get("message") or json.dumps(details)
        parts.append(" ".join(str(x) for x in (msg, details) if x).strip())
    elif isinstance(err, str) and err.strip():
        parts.append(err.strip())
    node_errors = payload.get("node_errors") or {}
    for nid, rec in node_errors.items():
        if isinstance(rec, dict):
            cls = rec.get("class_type") or nid
            for e in rec.get("errors") or []:
                if isinstance(e, dict):
                    parts.append("%s: %s" % (cls, e.get("message") or e.get("details") or e))
                else:
                    parts.append("%s: %s" % (cls, e))
            if rec.get("message"):
                parts.append("%s: %s" % (cls, rec["message"]))
        else:
            parts.append("%s: %s" % (nid, rec))
    text = " ".join(p for p in parts if p).strip()
    if not text:
        text = payload.get("exception_message") or payload.get("message") or ""
    low = text.lower()
    etype = str(err.get("type") or "") if isinstance(err, dict) else ""
    if etype == "missing_node_type" or ("node" in low and ("does not exist" in low or "may not be installed" in low)):
        return ("This engine needs an add-on (ComfyUI node pack) that isn't installed yet. Open Workflows and press "
                "Set up on this engine's card: Comfy Studio installs it and restarts ComfyUI for you. (" + text[:200] + ")")
    if any(s in low for s in ("out of memory", "cuda oom", "cuda out of memory", "allocation on device")):
        return "The GPU ran out of memory. Try the 4 MP size (the default), fewer reference images, or Prompt Enhancer off. " + text
    return text or "ComfyUI rejected the workflow."


def _comfy_port_open(timeout=2):
    try:
        socket.create_connection((COMFY_HOST, COMFY_PORT), timeout=timeout).close()
        return True
    except OSError:
        return False


def comfy_answers(timeout=4):
    """ComfyUI really answered an HTTP request (it is ready for jobs)."""
    try:
        comfy("GET", "/system_stats", timeout=timeout)
        return True
    except ComfyError:
        return True                    # it answered, with an HTTP error: it is running
    except Exception:
        return False


def comfy_up():
    """True when ComfyUI is running. While it loads a 20 GB model on this PC it can take longer than a few seconds
    to answer, and that used to be read as "ComfyUI is not running" (the job failed although it was fine). So a slow
    answer counts as running as long as its port still takes connections; only a refused connection is "down"."""
    if comfy_answers(timeout=4):
        return True
    return _comfy_port_open()


_ensure_lock = threading.Lock()
COMFY_START_WAIT = 360                 # seconds: a cold start with many custom nodes takes ~30-90 s here


def ensure_comfy(job=None, wait=COMFY_START_WAIT):
    """Make sure ComfyUI is running before a job goes to it. When it is down (on this PC) it is started the same way
    as the Start button, then we wait until it answers. -> None when ready, "cancelled", or a clear error message."""
    if comfy_up():
        return None
    time.sleep(1.5)                    # one failed check is not "down"
    if comfy_up():
        return None
    if not _comfy_local():
        return "ComfyUI isn't answering at %s. Start it on that computer, then try again." % COMFY
    prev = (job or {}).get("status")
    if job is not None:
        job["status"] = "waiting_comfy"
        job["message"] = "Starting ComfyUI\u2026 (about a minute)"
    t0 = time.time()
    with _ensure_lock:                 # several jobs at once: only one of them starts ComfyUI
        if not comfy_up() and not COMFY_STYLE.get("busy"):   # busy = the app is already restarting it
            try:
                log.info("Generate: ComfyUI is down, starting it (%s)", start_comfy())
            except Exception as e:
                log.info("Generate: couldn't start ComfyUI: %s", e)
                # e.g. the ComfyUI Desktop app, or a ComfyUI started from somewhere Comfy Studio can't see
                return ("ComfyUI isn't running, and Comfy Studio can't start this one by itself. Open ComfyUI (the "
                        "ComfyUI app, or its run .bat), wait until it's ready, then press send again.")
    while time.time() - t0 < wait:
        if job is not None and job.get("status") == "cancelled":
            return "cancelled"
        if comfy_answers(timeout=5):
            log.info("Generate: ComfyUI ready after %.0f s", time.time() - t0)
            if job is not None and job.get("status") != "cancelled":
                job["status"] = prev if prev and prev != "waiting_comfy" else "queued"
                job["message"] = "ComfyUI is ready."
            return None
        if job is not None:
            job["message"] = "Starting ComfyUI\u2026 %d s" % (time.time() - t0)
        time.sleep(2)
    log.info("Generate: ComfyUI didn't answer within %d s", wait)
    return ("ComfyUI didn't start within %d minutes. Open ComfyUI's window (or comfy_launch.log) to see why, "
            "then try again." % (wait // 60))


def comfy_queue():
    try:
        return comfy("GET", "/queue", timeout=5)
    except Exception:
        return {"queue_running": [], "queue_pending": []}


def comfy_busy_with_other(our_ids):
    q = comfy_queue()
    def pid_of(item):
        # items are [number, prompt_id, prompt, extra, outputs?]
        if isinstance(item, (list, tuple)) and len(item) >= 2:
            return str(item[1])
        if isinstance(item, dict):
            return str(item.get("prompt_id") or item.get("promptId") or "")
        return ""
    running = [pid_of(x) for x in (q.get("queue_running") or [])]
    pending = [pid_of(x) for x in (q.get("queue_pending") or [])]
    ours = set(our_ids)
    foreign = [p for p in running + pending if p and p not in ours]
    return bool(foreign), running, pending


# ------------------------------------------------------------------ object_info cache
_oi = {"t": 0, "data": None}


def _oi_refresh_bg():
    """Refresh the node list in the background (the full /object_info takes ~5 s with many custom nodes)."""
    if _oi.get("busy"):
        return
    _oi["busy"] = True
    def run():
        try:
            _oi["data"] = fetch_object_info()
            _oi["t"] = time.time()
        except Exception as e:
            log.info("object_info refresh: %s", e)
        finally:
            _oi["busy"] = False
    threading.Thread(target=run, daemon=True).start()


def object_info(force=False):
    # stale-while-revalidate: an old copy answers at once (no 5 s freeze on a LoRA tap) and a fresh one loads behind it
    if not force and _oi["data"] and time.time() - _oi["t"] > 300:
        _oi_refresh_bg()
        return _oi["data"]
    if force or not _oi["data"]:
        try:
            _oi["data"] = fetch_object_info()
            _oi["t"] = time.time()
        except Exception as e:
            log.info("object_info: %s", e)
            if not _oi["data"]:
                raise
    return _oi["data"]


def combo_list(oi, node, key):
    schema = (oi.get(node) or {}).get("input") or {}
    spec = (schema.get("required") or {}).get(key) or (schema.get("optional") or {}).get(key)
    return _combo_values(spec) or []


def empty_list(oi, node, key):
    """The node is installed but its file list is empty: there's no file of that kind on this PC."""
    schema = (oi.get(node) or {}).get("input") or {}
    spec = (schema.get("required") or {}).get(key) or (schema.get("optional") or {}).get(key)
    if not isinstance(spec, list) or not spec:
        return False
    return spec[0] == [] or (spec[0] == "COMBO" and len(spec) > 1 and isinstance(spec[1], dict) and spec[1].get("options") == [])


def model_choices(oi):
    unets = combo_list(oi, "UNETLoader", "unet_name")
    clips = combo_list(oi, "CLIPLoader", "clip_name")
    vaes = combo_list(oi, "VAELoader", "vae_name")
    def prefer(items, needle_parts, always):
        out, seen = [], set()
        for x in list(always) + list(items):
            if x in seen:
                continue
            if x in always or any(p.lower() in x.lower() for p in needle_parts):
                out.append(x)
                seen.add(x)
        # Always include the default even if the list was empty (offline cache).
        for a in always:
            if a not in seen:
                out.insert(0, a)
        return out or list(always)
    d = graphs.DEFAULTS
    return {
        "unet_name": prefer(unets, ("minimax", "h3_image"), [d["unet_name"]]),
        "clip_name": prefer(clips, ("minimax", "qwen3vl_32b"), [d["clip_name"]]),
        "pe_clip_name": prefer(clips, ("qwen3.5_9b", "qwen3.5"), [d["pe_clip_name"]]),
        "vae_name": prefer(vaes, ("minimax_h3_image_vae", "minimax"), [d["vae_name"]]),
        # "lcm_detail" (the MiniMax H3 detail recipe) is offered first when this ComfyUI has SamplerLCM
        "sampler_name": ([graphs.LCM_DETAIL] if "SamplerLCM" in (oi or {}) else []) + (combo_list(oi, "KSampler", "sampler_name") or [d["sampler_name"]]),
        "scheduler": combo_list(oi, "KSampler", "scheduler") or [d["scheduler"]],
        "weight_dtype": combo_list(oi, "UNETLoader", "weight_dtype") or [d["weight_dtype"]],
        "clip_type": combo_list(oi, "CLIPLoader", "type") or [d["clip_type"]],
    }


# ------------------------------------------------------------------ websocket (stdlib)
live = {"prompt_id": None, "value": 0, "max": 0, "node": None, "preview": None, "t": 0, "text": ""}
done_events = {}


def _ws_handshake(path):
    key = __import__("base64").b64encode(os.urandom(16)).decode()
    s = socket.create_connection((COMFY_HOST, COMFY_PORT), timeout=15)
    req = (
        "GET %s HTTP/1.1\r\n"
        "Host: %s:%s\r\n"
        "Upgrade: websocket\r\n"
        "Connection: Upgrade\r\n"
        "Sec-WebSocket-Key: %s\r\n"
        "Sec-WebSocket-Version: 13\r\n\r\n" % (path, COMFY_HOST, COMFY_PORT, key)
    )
    s.sendall(req.encode())
    buf = b""
    while b"\r\n\r\n" not in buf:
        chunk = s.recv(4096)
        if not chunk:
            raise ConnectionError("websocket handshake closed")
        buf += chunk
    head, rest = buf.split(b"\r\n\r\n", 1)
    if b"101" not in head.split(b"\r\n", 1)[0]:
        raise ConnectionError("websocket handshake failed: %s" % head.split(b"\r\n", 1)[0])
    s.settimeout(60)
    return s, rest


def _ws_send(s, opcode, payload=b""):
    mask = os.urandom(4)
    plen = len(payload)
    hdr = bytearray()
    hdr.append(0x80 | (opcode & 0x0F))
    if plen < 126:
        hdr.append(0x80 | plen)
    elif plen < 65536:
        hdr.append(0x80 | 126)
        hdr += struct.pack("!H", plen)
    else:
        hdr.append(0x80 | 127)
        hdr += struct.pack("!Q", plen)
    hdr += mask
    body = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
    s.sendall(bytes(hdr) + body)


def _recv_exact(s, leftover, n):
    buf = leftover
    while len(buf) < n:
        chunk = s.recv(max(n - len(buf), 4096))
        if not chunk:
            raise ConnectionError("websocket closed")
        buf += chunk
    return buf[:n], buf[n:]


def _ws_recv(s, leftover):
    hdr, leftover = _recv_exact(s, leftover, 2)
    opcode = hdr[0] & 0x0F
    plen = hdr[1] & 0x7F
    masked = bool(hdr[1] & 0x80)
    if plen == 126:
        ext, leftover = _recv_exact(s, leftover, 2)
        plen = struct.unpack("!H", ext)[0]
    elif plen == 127:
        ext, leftover = _recv_exact(s, leftover, 8)
        plen = struct.unpack("!Q", ext)[0]
    mask = b""
    if masked:
        mask, leftover = _recv_exact(s, leftover, 4)
    data, leftover = _recv_exact(s, leftover, plen)
    if masked:
        data = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
    return opcode, data, leftover


def _ws_thread():
    path = "/ws?clientId=" + CLIENT_ID
    while True:
        try:
            s, leftover = _ws_handshake(path)
            log.info("comfy websocket connected")
            # a (re)connect usually means ComfyUI (re)started, maybe with newly installed node packs: the cached
            # node list is from before, and kept workflows saying "missing nodes" for minutes after a restart
            _oi["t"] = 0
            _oi_refresh_bg()
            while True:
                try:
                    opcode, data, leftover = _ws_recv(s, leftover)
                except socket.timeout:
                    continue
                if opcode == 0x8:
                    break
                if opcode == 0x9:
                    _ws_send(s, 0xA, data)
                    continue
                if opcode == 0x2 and len(data) > 8:
                    typ = int.from_bytes(data[:4], "big")
                    if typ == 1:
                        live["preview"] = data[8:]
                        live["t"] = time.time()
                    continue
                if opcode != 0x1:
                    continue
                try:
                    msg = json.loads(data)
                except Exception:
                    continue
                t, d = msg.get("type"), msg.get("data") or {}
                if t == "progress":
                    live.update(prompt_id=d.get("prompt_id"), value=d.get("value", 0), max=d.get("max", 0), node=d.get("node"))
                elif t == "executing":
                    if d.get("node") is None and d.get("prompt_id"):
                        done_events.setdefault(d["prompt_id"], {"ok": True})
                    else:
                        live.update(prompt_id=d.get("prompt_id"), node=d.get("node"))
                elif t == "execution_start":
                    live.update(prompt_id=d.get("prompt_id"), value=0, max=0, preview=None, text="")
                elif t == "execution_success":
                    done_events[d.get("prompt_id")] = {"ok": True}
                elif t in ("execution_error", "execution_interrupted"):
                    msg_e = d.get("exception_message") or d.get("message") or t.replace("_", " ")
                    done_events[d.get("prompt_id")] = {"ok": False, "error": format_comfy_error(d) if d.get("node_errors") or d.get("error") else msg_e}
                elif t == "progress_state":
                    pass
        except Exception as e:
            log.info("ws reconnect: %s", e)
            time.sleep(3)


# ------------------------------------------------------------------ gallery / jobs
_glock = threading.Lock()
jobs = {}
order = []
job_q = []
q_cv = threading.Condition()


_gal_cache = {"key": None, "items": [], "by_id": {}}


def gallery_all():
    """Every library item, newest first. Parsed once per change of gallery.jsonl (each thumbnail used to re-read
    the whole file); callers get their own copies of the records."""
    try:
        st = os.stat(GALLERY)
        key = (st.st_mtime_ns, st.st_size)
    except OSError:
        key = None
    if key is None or key != _gal_cache["key"]:
        items = _gallery_parse()
        _gal_cache.update(key=key, items=items, by_id={it.get("id"): it for it in items})
    return [dict(it) for it in _gal_cache["items"]]


def _gallery_parse():
    items = []
    if os.path.exists(GALLERY):
        with open(GALLERY, encoding="utf-8") as f:
            latest = {}
            for line in f:
                try:
                    rec = json.loads(line)
                except Exception:
                    continue
                gid = rec.get("id")
                if not gid:
                    continue
                if rec.get("deleted"):
                    latest.pop(gid, None)
                    continue
                if "filename" in rec or "prompt" in rec:
                    fav = latest.get(gid, {}).get("fav")
                    latest[gid] = rec
                    if rec.get("fav") is None and fav:
                        latest[gid]["fav"] = fav
                elif "fav" in rec and gid in latest:
                    latest[gid]["fav"] = bool(rec["fav"])
            items = list(latest.values())
    items.sort(key=lambda x: x.get("t") or 0, reverse=True)
    seen, out = set(), []
    for it in items:                      # newest first: an older entry for the same file is a leftover copy
        key = ((it.get("subfolder") or "") + "/" + (it.get("filename") or "")).lower() if it.get("filename") else None
        if key and key in seen:
            continue
        if key:
            seen.add(key)
        out.append(it)
    return out


# ------------------------------------------------------------------ lineage
# input file name -> the library item it was copied from ("Use as Picture 1"), so edits of edits stay together.
_lin_lock = threading.Lock()
_lineage = None


def _lineage_path():
    return os.path.join(DATA, "lineage.json")


def lineage_get(name):
    global _lineage
    with _lin_lock:
        if _lineage is None:
            try:
                _lineage = json.load(open(_lineage_path(), encoding="utf-8"))
            except Exception:
                _lineage = {}
        return _lineage.get(str(name or "").replace("\\", "/"))


def lineage_put(name, gid):
    global _lineage
    lineage_get(name)
    with _lin_lock:
        _lineage[str(name).replace("\\", "/")] = gid
        if len(_lineage) > 20000:
            for k in list(_lineage)[:5000]:
                _lineage.pop(k, None)
        tmp = _lineage_path() + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(_lineage, f)
        os.replace(tmp, _lineage_path())


# class_type -> what the progress strip says the job is doing
PHASES = (("TextGenerate", "enhance"), ("MagicPrompt", "enhance"), ("Loader", "load"), ("LoadImage", "prepare"), ("ImageScale", "prepare"),
          ("VAEEncode", "prepare"), ("TextEncode", "read"), ("CLIPTextEncode", "read"), ("Sampler", "paint"),
          ("KSampler", "paint"), ("MiniMax", "paint"), ("Upscale", "upscale"), ("FlashVSR", "upscale"),
          ("SeedVR2", "upscale"), ("VAEDecode", "decode"), ("Decoder", "decode"), ("Save", "save"))


def job_phase(job):
    if live.get("prompt_id") != job.get("prompt_id") or not job.get("prompt_id"):
        return ""
    node = (job.get("graph") or {}).get(str(live.get("node") or ""), {})
    ct = node.get("class_type") or ""
    for key, phase in PHASES:
        if key.lower() in ct.lower():
            return phase
    return "work" if ct else ""


def gallery_add(rec):
    with _glock, open(GALLERY, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def recycle(path):
    """Send a file to the Windows Recycle Bin (so a delete can be undone). Falls back to a plain delete."""
    try:
        import ctypes
        from ctypes import wintypes

        class SHFILEOPSTRUCTW(ctypes.Structure):
            _fields_ = [("hwnd", wintypes.HWND), ("wFunc", wintypes.UINT), ("pFrom", wintypes.LPCWSTR),
                        ("pTo", wintypes.LPCWSTR), ("fFlags", ctypes.c_ushort), ("fAnyOperationsAborted", wintypes.BOOL),
                        ("hNameMappings", ctypes.c_void_p), ("lpszProgressTitle", wintypes.LPCWSTR)]
        op = SHFILEOPSTRUCTW()
        op.wFunc = 3                                   # FO_DELETE
        op.pFrom = os.path.abspath(path) + "\0"       # double-NUL terminated list
        op.fFlags = 0x40 | 0x10 | 0x4 | 0x400          # ALLOWUNDO | NOCONFIRMATION | SILENT | NOERRORUI
        if ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op)) == 0 and not os.path.exists(path):
            return True
    except Exception as e:
        log.info("recycle bin: %s", e)
    os.remove(path)
    return False


def delete_item(gid):
    """Remove one library item: its file (and the stored copies of its inputs) go to the Recycle Bin.
    -> (ok, message, http code)."""
    it = gallery_get(gid)
    if not it:
        return False, "not found", 404
    full = output_path(it.get("subfolder") or "", it.get("filename") or "")
    if not full or not LIB.is_app_output(full, OUTPUT, APP_OUT):
        return False, "That file is not inside the Comfy Studio output folder, so it was not deleted.", 403
    try:
        if os.path.isfile(full):
            recycle(full)
    except OSError as e:
        return False, "Could not delete the file: %s" % e, 500
    snaps = list(it.get("input_snapshots") or [])
    if it.get("source_filename") and not snaps:
        snaps = [{"subfolder": it.get("source_subfolder") or "", "filename": it.get("source_filename")}]
    for s in snaps:
        src = output_path(s.get("subfolder") or "", s.get("filename") or "")
        if src and LIB.is_app_output(src, OUTPUT, APP_OUT) and os.path.isfile(src):
            try:
                recycle(src)
            except OSError:
                pass
    gallery_add({"id": it["id"], "deleted": True, "t": time.time()})
    return True, "Moved to the Recycle Bin.", 200


def gallery_get(gid):
    gallery_all()                                   # refreshes the cache when the file changed
    it = _gal_cache["by_id"].get(gid)
    return dict(it) if it else None


def output_path(subfolder, filename):
    sub = (subfolder or "").replace("\\", "/").lstrip("/")
    if ".." in sub.split("/") or ".." in filename or "/" in filename or "\\" in filename:
        return None
    base = os.path.abspath(OUTPUT)
    full = os.path.abspath(os.path.join(OUTPUT, sub.replace("/", os.sep), filename))
    if full == base or full.startswith(base + os.sep):
        return full
    return None


def job_view(job):
    return {
        "id": job["id"],
        "mode": job.get("mode"),
        "status": job.get("status"),
        "prompt": job.get("prompt"),
        "seed": job.get("seed"),
        "steps": job.get("steps"),
        # an inpaint is made on a cut-out but ends up the whole picture's size: report that size from the start
        "width": ((job.get("inpaint") or {}).get("size") or [job.get("width")])[0] if (job.get("inpaint") or {}).get("box") else job.get("width"),
        "height": ((job.get("inpaint") or {}).get("size") or [0, job.get("height")])[1] if (job.get("inpaint") or {}).get("box") else job.get("height"),
        "match_input": job.get("match_input"),
        "keep_input": job.get("keep_input"),
        "pe": job.get("pe") or bool(job.get("own_writer")),
        "pe_mode": job.get("pe_mode"),
        "prompt_user": job.get("prompt_user"),
        "enhanced_prompt": job.get("enhanced_prompt") or "",
        "pe_route": PE.ROUTE_LABEL.get(job.get("pe_route") or "", ""),
        "pe_fallback": bool(job.get("pe_fallback")),
        "pe_cached": bool(job.get("pe_cached")),
        "pe_clip_name": job.get("pe_clip_used") or job.get("pe_clip_name"),
        "progress": job.get("progress") or 0,
        "progress_max": job.get("progress_max") or 0,
        "node": job.get("node"),
        "message": job.get("message") or "",
        "error": job.get("error") or "",
        "images": job.get("images") or [],
        "source_images": job.get("source_images") or [],
        "alias_warnings": job.get("alias_warnings") or [],
        "t": job.get("t"),
        "t_done": job.get("t_done"),
        "waiting_for_comfy": job.get("status") == "waiting_comfy",
        "resolution_in": job.get("resolution_in"),
        "sampler_name": job.get("sampler_name"),
        "scheduler": job.get("scheduler"),
        "cfg": job.get("cfg"),
        "models": job.get("models") or {},
        "input_snapshots": job.get("input_snapshots") or [],
        "has_before": bool((job.get("input_snapshots") or job.get("source_images"))),
        "auto_assist": bool(job.get("auto_assist")),
        "roles": job.get("roles") or {},
        "camera": job.get("camera") or {},
        "ref_mode": bool(job.get("ref_mode")),
        "edit_kind": job.get("edit_kind") or ("ref" if job.get("ref_mode") else job.get("mode")),
        "prompt_sent": job.get("prompt_sent") or job.get("prompt") or "",
        "assist_preview": job.get("assist_preview") or "",
        "media": ((job.get("images") or [{}])[0].get("kind")) or job.get("media") or "image",
        "workflow_id": job.get("workflow_id"),
        "workflow_name": job.get("workflow_name"),
        "task": job.get("task"),
        "t_run": job.get("t_run"),
        "estimate": job.get("estimate"),
    }


def _our_prompt_ids():
    return [j.get("prompt_id") for j in jobs.values() if j.get("prompt_id")]




THUMB_CACHE_VER = "exif2"


def _exif_orientation(im):
    try:
        exif = im.getexif()
        return int(exif.get(0x0112, 1) or 1) if exif else 1
    except Exception:
        return 1


def oriented_size(full):
    """Width, height of an image after applying EXIF orientation."""
    from PIL import Image, ImageOps
    with Image.open(full) as im:
        im2 = ImageOps.exif_transpose(im)
        if im2 is None:
            im2 = im
        return im2.size


def bake_orientation_file(full):
    """Rewrite a file so stored pixels are upright and EXIF orientation is 1.

    Only used for Studio copies under the Comfy input folder. Returns (w, h)
    after transpose. Leaves the file untouched if it is already upright or
    cannot be rewritten.
    """
    from PIL import Image, ImageOps
    import io as _io
    full = os.fspath(full)
    try:
        with Image.open(full) as im:
            orient = _exif_orientation(im)
            if orient in (0, 1):
                return im.size
            im2 = ImageOps.exif_transpose(im)
            if im2 is None:
                return im.size
            im2.load()
            w, h = im2.size
            if im2.mode not in ("RGB", "L", "RGBA"):
                im2 = im2.convert("RGB")
            tmp = full + ".exifbake"
            if (im.format or "").upper() == "PNG" and im2.mode in ("RGB", "RGBA"):
                im2.save(tmp, "PNG")
            else:
                if im2.mode != "RGB":
                    im2 = im2.convert("RGB")
                im2.save(tmp, "JPEG", quality=95)
    except Exception:
        return None
    try:
        os.replace(tmp, full)
    except OSError:
        try:
            os.remove(tmp)
        except OSError:
            pass
        return None
    return (w, h)


VIDEO_TYPES = {".mp4": "video/mp4", ".webm": "video/webm", ".mov": "video/quicktime", ".mkv": "video/x-matroska",
               ".gif": "image/gif", ".webp": "image/webp"}
VIDEO_EXT = {".mp4", ".webm", ".mov", ".mkv"}


def serve_oriented_bytes(full):
    """Return (bytes, content_type) with EXIF orientation baked for display."""
    ext = os.path.splitext(full)[1].lower()
    if ext in VIDEO_EXT:
        return open(full, "rb").read(), VIDEO_TYPES[ext]
    from PIL import Image, ImageOps
    try:
        with Image.open(full) as im:
            orient = _exif_orientation(im)
            if orient in (0, 1):
                data = open(full, "rb").read()
                ctype = "image/png" if ext == ".png" else (
                    "image/webp" if ext == ".webp" else (
                    "image/gif" if ext == ".gif" else "image/jpeg"))
                return data, ctype
            im2 = ImageOps.exif_transpose(im) or im
            im2.load()
            if im2.mode not in ("RGB", "L", "RGBA"):
                im2 = im2.convert("RGB")
            buf = io.BytesIO()
            if ext == ".png" and im2.mode in ("RGB", "RGBA"):
                im2.save(buf, "PNG")
                return buf.getvalue(), "image/png"
            if im2.mode != "RGB":
                im2 = im2.convert("RGB")
            im2.save(buf, "JPEG", quality=92)
            return buf.getvalue(), "image/jpeg"
    except Exception:
        data = open(full, "rb").read()
        ctype = "image/png" if ext == ".png" else "image/jpeg"
        return data, ctype


def picture_size(rel_name):
    """Return (width, height) of an image under the ComfyUI input root, or None."""
    rel = str(rel_name or "").replace("\\", "/").lstrip("/")
    if not rel or ".." in rel.split("/"):
        return None
    full = os.path.abspath(os.path.join(INPUT, rel.replace("/", os.sep)))
    root = os.path.abspath(INPUT)
    if not (full.startswith(root + os.sep) and os.path.isfile(full)):
        return None
    try:
        return oriented_size(full)
    except Exception:
        return None



def _clip_names():
    try:
        return combo_list(object_info(), "CLIPLoader", "clip_name")
    except Exception:
        return []


# Swap LoRAs per engine (Alissonerdx/BFS-Best-Face-Swap guides; Mayradai Qwen 2.1 ID pair). All take Picture 1 =
# the body / scene kept and Picture 2 = the head or person, which is the app's order. (BFS Face V1 for 2509 takes the
# face first, so it isn't used.) Each rule: (card id prefix, intents, [(file pattern, strength), ...]) — the entries
# of a rule load in list order, and a multi-entry rule only ever loads whole (Mayradai: Quality 1.0 first, then ID
# 0.7; ID never runs without Quality, per the Mayradai README).
SWAP_LORAS = [
    # (card id prefix, intents, [(file pattern, strength), ...])
    ("klein9b_", ("head_swap", "face_swap"),
     [(r"bfs_head_v1_flux-klein_9b.*step3500_rank128|bfs_head_v1_flux-klein_9b", 1.0)]),
    ("qwen_edit2509", ("head_swap", "face_swap"),
     [(r"bfs_head_v3_qwen_image_edit_2509|bfs_head_v4_qwen_image_edit_2509", 1.0)]),
    ("qwen21_edit", ("head_swap", "face_swap"),
     [(r"Q2\.1_Quality_lora", 1.0), (r"Q2\.1_id_lora", 0.7)]),
    ("qwen21_edit", ("head_swap", "face_swap"),
     [(r"bfs_head_v1\.1_qwen_2\.1(?!_alt)|bfs_head_v1_qwen_2\.1", 1.0)]),
    ("qwen21_edit", ("body_swap",), [(r"bfs_body_swap_v1\.0_qwen_2\.1", 1.0)]),
]
_MAYRADAI_QUALITY = r"q2\.1_quality_lora"      # markers, matched case-insensitively in any file name
_MAYRADAI_ID = r"q2\.1_id_lora"


def boost_wanted(data):
    """Consistency boost: the switch is on, Automatic, and no LoRA of your own decides how the edit behaves."""
    return (data.get("consistency") is True and str(data.get("tune_mode") or "auto") != "manual"
            and not CB.own_pick(data.get("loras")) and not CB.left_out(data.get("_typed") or data.get("prompt")))


def boost_intent(data, info, n_images):
    text = data.get("prompt") or ""
    return (ASSIST.swap_intent(text, n_images) or (info or {}).get("intent")
            or ASSIST.classify_intent(text, ["base"] + ["auto"] * (n_images - 1)))


def boost_file(stem, notes):
    """The installed LoRA file for a helper, or '' with a plain note."""
    hit = CB.find(combo_list(object_info(), "LoraLoaderModelOnly", "lora_name"), stem)
    if not hit:
        notes.append("Made without Consistency boost: %s.safetensors isn't in your LoRA folder." % stem)
    return hit


def fit_picture1(card, g, images):
    """Engines that compare the edit with Picture 1 (Ideogram 4.6) are given it at the size being drawn.
    When another shape was picked, Picture 1 keeps its own shape (same area) instead of being squashed into it."""
    size = picture_size(images[0]) if images else None
    if not size or not size[0] or not size[1]:
        return
    for nid in card.get("fit_picture1") or []:
        ins = (g.get(nid) or {}).get("inputs") or {}
        w, h = ins.get("width"), ins.get("height")
        if not all(isinstance(v, (int, float)) and v > 0 for v in (w, h)):
            continue
        own = size[0] / float(size[1])
        if abs(math.log((w / float(h)) / own)) > 0.06:
            px = math.sqrt(w * h)
            ins["width"], ins["height"] = (max(1, int(round(v / 32.0))) * 32 for v in (px * math.sqrt(own), px / math.sqrt(own)))


def boost_workflow(card, g, data, values, images, info, notes):
    """Consistency boost for a filled Qwen / MOSS / long MiniMax H3 workflow. -> the prompt now in it, or None."""
    n, model, plan = len(images or []), graph_model(g), None
    if card["id"].startswith("h3_long_"):
        oi = object_info()
        have = combo_list(oi, "LoraLoaderModelOnly", "lora_name")
        accepts = {k for part in ((oi.get("MiniMaxH3AIOSpeed") or {}).get("input") or {}).values() for k in part}
        if "later_clips_lora" not in accepts:            # ComfyUI may just have been restarted with the new part
            accepts = {k for part in ((object_info(force=True).get("MiniMaxH3AIOSpeed") or {}).get("input") or {}).values() for k in part}
        why = CB.long_video(g, have, accepts)
        if why.startswith(("restart", "lightx2v", "Anti-Burn")):
            notes.append("Made without Consistency boost: %s." % why)
        return None
    if card["id"] == "moss_t2i":
        plan = CB.moss(model, values.get("width"), values.get("height"))
    elif card["id"] == "qwen21_edit":
        plan = CB.qwen_edit(data.get("prompt") or "", boost_intent(data, info, n), model, n)
    name = boost_file(plan[0], notes) if plan else ""
    if not name or not CB.attach(g, WF._model_source(g), name, plan[1]):
        return None
    if card["id"] != "qwen21_edit":
        return None
    size = picture_size(images[0])
    w, h = float(values.get("width") or 0), float(values.get("height") or 0)
    if data.get("size_auto") and size and size[0] and w and h:
        if plan[0] == CB.QWEN_RESTORE and w * h < CB.RESTORE_MP * 1e6:       # restored at about 2 MP, as its maker does
            k = math.sqrt(CB.RESTORE_MP * 1e6 / (w * h))
            w, h = w * k, h * k
        if CB.qwen_size(g, w, h):
            px, ar = math.sqrt(w * h), math.sqrt(size[0] / float(size[1]))
            values["width"], values["height"] = int(round(px * ar / 32)) * 32, int(round(px / ar / 32)) * 32
    if not plan[2]:
        return None
    text = plan[2] + " " + (data.get("prompt") or "").strip()
    for s in (card.get("slots") or {}).get("prompt") or []:
        g[str(s["node"])]["inputs"][s["input"]] = text
    return text


def boost_outpaint(data, mode, images, resolution, models, notes):
    """MiniMax H3 Image outpaint with its own LoRA: what the grey canvas looks like, or None (an ordinary edit then)."""
    if (mode != "edit" or len(images) != 1 or data.get("inpaint_mask") or data.get("ref_mode") or data.get("camera")
            or not boost_wanted(data) or boost_intent(data, None, 1) != "outpaint"
            or not CB.base((models or {}).get("unet_name") or graphs.DEFAULTS["unet_name"]).lower().startswith("minimax_h3_image")):
        return None
    if not all(k in object_info() for k in ("AUSBOSS_NODES_ImageCropRotatePad", "AUSBOSS_NODES_StitchInpaint")):
        notes.append("Made without Consistency boost: the AusBoss add-on isn't installed.")
        return None
    lora = boost_file(CB.H3_OUTPAINT, notes)
    size = picture_size(images[0])
    if not lora or not size or not size[0]:
        return None
    text, target = data.get("prompt") or "", None
    spec = graphs.resolve_size(resolution, mode="edit", input_size=size)
    pad = outpaint_pad(text, size[0], size[1])
    if not (spec.get("original") or spec.get("keep_input")):
        target = (spec.get("output_width") or spec["width"], spec.get("output_height") or spec["height"])
    pad, done, draw = CB.outpaint_layout(pad, size[0], size[1], target)
    more = re.search(r"\bmore (?:of )?(?:the |her |his |their )?(?!space|room|background|canvas|on\b|to\b|at\b)([a-z][^.,;]{2,80})", text, re.I)
    scene = (outpaint_prompt(text).split(". In the new area: ", 1) + [""])[1].strip(" .") or (more.group(1).strip() if more else "")
    return {"lora": lora, "pad": pad, "done": done, "draw": draw, "size": size,
            "prompt": CB.OUTPAINT_PROMPT + (" Scene: %s." % scene if scene else "")}


def swap_loras(card, intent, user_loras):
    """The swap LoRA(s) this engine needs for a head / face / body swap, when they're installed and the user hasn't
    added one. Krea 2 Edit picks its BFS LoRA itself (krea_swap_pick), so it isn't listed here."""
    if not intent or card.get("task") != "edit":
        return []
    names = [str((l or {}).get("name") or "") for l in (user_loras or [])]
    if any("bfs_" in n.lower() for n in names):
        return []                                        # the user's own BFS LoRA is in charge
    rules = [r for r in SWAP_LORAS if str(card.get("id") or "").startswith(r[0]) and intent in r[1]]
    if not rules:
        return []
    try:
        have = combo_list(object_info(), "LoraLoaderModelOnly", "lora_name")
    except Exception:
        return []

    def pick(pat):
        for alt in pat.split("|"):                       # the first alternative is the preferred file
            hit = sorted((n for n in have if re.search(alt, n, re.I)), key=len)
            if hit:
                return hit[0]
        return ""

    # Qwen 2.1 head / face swap and the user already added Mayradai LoRAs: never stack BFS on top (Mayradai README
    # says ID must run with Quality), just complete a half pair and stay out of the way otherwise.
    if str(card.get("id") or "").startswith("qwen21_edit") and intent in ("head_swap", "face_swap"):
        has_quality = any(re.search(_MAYRADAI_QUALITY, n, re.I) for n in names)
        has_id = any(re.search(_MAYRADAI_ID, n, re.I) for n in names)
        if has_quality and has_id:
            return []                                    # the full pair is already there
        if has_id and not has_quality:
            miss = pick(r"Q2\.1_Quality_lora")           # ID alone still needs Quality at 1.0
            return [{"name": miss, "strength": 1.0}] if miss else []
        if has_quality and not has_id:
            miss = pick(r"Q2\.1_id_lora")
            return [{"name": miss, "strength": 0.7}] if miss else []
    for _prefix, _intents, entries in rules:
        picks = [{"name": name, "strength": strength} for name, strength
                 in ((pick(pat), strength) for pat, strength in entries) if name]
        if picks and len(picks) == len(entries):          # multi-LoRA rules only ever load whole
            return picks
    return []


def krea_swap_pick(data, sw):
    """Krea 2 Edit (Auto, two pictures): head / face swap -> BFS head swap; body swap -> BFS head swap + body swap 0.5;
    outfit -> the outfit-transfer LoRA. Sets data's edit_intent / Edit LoRA / steps; returns extra LoRAs to add.
    Nothing changes when the LoRA isn't installed (the person-into-scene edit is used, as before)."""
    want = {"head_swap": "headswap", "face_swap": "headswap", "body_swap": "bodyswap", "clothing_transfer": "outfit"}.get(sw)
    if not want:
        return []
    try:
        have = combo_list(object_info(), "LoraLoaderModelOnly", "lora_name")
    except Exception:
        return []
    def find(part):
        return next((n for n in have if part in n.lower()), "")
    lora = find("outfittransfer") if want == "outfit" else find("bfs_head_swap")
    if not lora:
        return []
    data["edit_intent"] = want
    models = data.setdefault("models", {})
    models["1"] = lora
    data["steps"] = 10 if want == "bodyswap" else 8
    if want == "bodyswap":
        body = find("bfs_body_swap")
        if body and not any(body == (l or {}).get("name") for l in (data.get("loras") or [])):
            return [{"name": body, "strength": 0.5}]
    return []


def _lora_info(name):
    """The index entry of one LoRA (lora_index.LAST, built by /api/loras/index; built here if the page hasn't yet)."""
    if not LI.LAST:
        try:
            oi = object_info()
            names = [n for n in (combo_list(oi, "LoraLoaderModelOnly", "lora_name") or []) if n and n != "None"]
            fp, _idx = install_index()
            LI.build(names, [d for d in (fp.get("loras") or []) if isinstance(d, str)], DATA)
        except Exception as e:
            log.info("lora index for triggers: %s", e)
    return LI.LAST.get(name) or LI.LAST.get(str(name).replace("/", "\\")) or LI.LAST.get(str(name).replace("\\", "/")) or {}


def _console_jobs():
    """Every change of every job, as a plain line in the Console: new, enhancing, each step, done / error / cancelled."""
    seen = {}
    while True:
        try:
            for jid, j in list(jobs.items()):
                st, msg = j.get("status"), str(j.get("message") or "")
                p, mx = int(j.get("progress") or 0), int(j.get("progress_max") or 0)
                name = (j.get("prompt_user") or j.get("prompt") or "").strip().replace("\n", " ")
                tag = "[%s] " % (name[:38] + ("…" if len(name) > 38 else "")) if name else "[job] "
                key = (st, msg.split(" · ")[0], p if st == "running" and mx else -1)
                if seen.get(jid) == key:
                    continue
                first = jid not in seen
                seen[jid] = key
                if first and st in ("queued", "waiting_comfy", "running"):
                    console_add("New job: %s%s" % (name[:90] or "(no prompt)", (" — " + str(j.get("workflow_name"))) if j.get("workflow_name") else ""))
                if st == "running" and mx and p:
                    console_add("%sGenerating · step %d / %d" % (tag, p, mx))
                elif st in ("queued", "waiting_comfy", "running") and msg:
                    console_add(tag + msg)
                elif st == "success":
                    took = (" in %.0f s" % (time.time() - float(j["t"]))) if j.get("t") else ""
                    files = [i.get("filename") for i in (j.get("images") or []) if isinstance(i, dict)]
                    console_add("%sDone%s%s" % (tag, took, (" → " + ", ".join(files[:3])) if files else ""))
                elif st == "error":
                    console_add("%sERROR: %s" % (tag, j.get("error") or msg or "failed"))
                elif st == "cancelled":
                    console_add(tag + "Cancelled")
            for jid in [k for k in seen if k not in jobs]:
                seen.pop(jid, None)
        except Exception:
            pass
        time.sleep(0.7)


_ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
_COMFY_ROUTINE = re.compile(r"\[assets-event\]|Asset scan|Seeder start|Fast scan complete|Scan\(\(|got prompt$|"
                            r"Prompt executed in [0-9.]+ seconds$", re.I)


def console_state(after_n=0, after_t="", quiet=True):
    """Lines for the Console pill: the app's (after line number after_n) and ComfyUI's own console (after time
    after_t), plus the jobs running now."""
    with _console_lock:
        app = [e for e in CONSOLE if e["n"] > after_n]
    lines, comfy_ok, last_t = [], True, after_t
    try:
        raw = comfy("GET", "/internal/logs/raw", timeout=4)
        for e in (raw.get("entries") or []):
            t = str(e.get("t") or "")
            if after_t and t <= after_t:
                continue
            last_t = max(last_t, t)
            # progress bars rewrite one line with \r: keep what it ended as
            text = _ANSI.sub("", str(e.get("m") or "")).split("\r")[-1].strip()
            # a progress bar's long row of blocks wraps badly on a phone: keep "62% 5/8 [00:17<00:10, 3.49s/it]"
            text = re.sub(r"\|[▀-▟\s#=-]*\|", " ", text)
            text = re.sub(r"\s{2,}", " ", text)
            if not text or (quiet and _COMFY_ROUTINE.search(text)):
                continue
            lines.append({"t": t[11:19], "m": text[:500]})
    except Exception:
        comfy_ok = False
    active = [{"id": j.get("id"), "status": j.get("status"), "message": j.get("message"), "progress": j.get("progress"),
               "progress_max": j.get("progress_max"), "prompt": (j.get("prompt_user") or "")[:80]}
              for j in list(jobs.values()) if j.get("status") in ("queued", "waiting_comfy", "running")]
    return {"app": app[-300:], "comfy": lines[-300:], "comfy_ok": comfy_ok, "comfy_t": last_t, "jobs": active}


def person_lock_on():
    """Lock everything but the person for a plain turn: only when switched on."""
    return app_paths.load(DATA).get("person_lock") is True


def _comfy_python():
    """ComfyUI's own Python (it has ultralytics): portable python_embeded, else a venv inside ComfyUI."""
    for p in (os.path.join(os.path.dirname(COMFY_ROOT), "python_embeded", "python.exe"),
              os.path.join(COMFY_ROOT, "venv", "Scripts", "python.exe"), os.path.join(COMFY_ROOT, ".venv", "Scripts", "python.exe"),
              os.path.join(COMFY_ROOT, "venv", "bin", "python"), os.path.join(COMFY_ROOT, ".venv", "bin", "python")):
        if os.path.isfile(p):
            return p
    return ""


def _person_seg_model():
    d = os.path.join(COMFY_ROOT, "models", "ultralytics", "segm")
    try:
        names = sorted(n for n in os.listdir(d) if n.lower().endswith(".pt") and "person" in n.lower())
    except OSError:
        return ""
    best = next((n for n in names if n.lower().startswith("person_yolov8m-seg")), names[0] if names else "")
    return os.path.join(d, best) if best else ""


def _face_model():
    d = os.path.join(COMFY_ROOT, "models", "ultralytics", "bbox")
    for name in ("face_yolov8m.pt", "face_yolov9c.pt", "yolov12l-face.pt"):
        if os.path.isfile(os.path.join(d, name)):
            return os.path.join(d, name)
    return ""


def face_tool(mode, src_full, out_full):
    """face_box.py in ComfyUI's Python on the CPU: 'head' -> head mask, 'crop' -> head-and-hair crop. -> result dict."""
    py, model = _comfy_python(), _face_model()
    if not py or not model:
        return {"ok": False, "why": "no face model"}
    import subprocess
    r = subprocess.run([py, "-I", os.path.join(HERE, "face_box.py"), mode, src_full, out_full, model], capture_output=True,
                       text=True, timeout=120, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    for line in (r.stdout or "").splitlines()[::-1]:
        try:
            return json.loads(line)
        except ValueError:
            continue
    return {"ok": False, "why": (r.stderr or "")[-200:]}


TWO_STEP_REVEAL = ("Reveal the head, face and hair of the person in <Picture 1>: continue them naturally above the frame "
                   "where they are cut off, the head turned the way the shoulders face, seen from this camera angle, "
                   "life-size for the body, with a natural relaxed expression, lit like the rest of the photo. Keep the "
                   "body, clothing, pose, room and lighting of <Picture 1> unchanged.")


def two_step_plan(data):
    """A reveal that takes the head / face from another picture ("reveal her face; she has the face and hair of
    <Picture 2>") is made in two steps, because one step copies Picture 2's whole look (studio light, makeup, posed
    smile, straight-on angle): 1) reveal the head from Picture 1 alone (its angle, expression and light fit the photo),
    2) a face-only pass on that head with Picture 2 cropped to head and hair. -> (step-1 data, plan) or (data, None)."""
    imgs = list(data.get("images") or [])
    prompt = data.get("prompt") or ""
    if (str(data.get("mode") or "").lower() != "edit" or len(imgs) < 2 or data.get("inpaint_mask") or data.get("ref_mode")
            or data.get("_face_pass") or not guard_on(data, "two_step_face", len(imgs))):
        return data, None
    intent = ASSIST.swap_intent(prompt, len(imgs))
    if intent not in ("head_swap", "face_swap") or not ASSIST.is_reveal(prompt) or not _face_model() or not _comfy_python():
        return data, None
    ref = ASSIST.swap_ref(prompt, len(imgs))
    plan = {"intent": intent, "picture": imgs[ref - 1] if ref - 1 < len(imgs) else imgs[1], "prompt": prompt,
            "keep": {k: data[k] for k in ("seed", "steps", "unet_name", "clip_name", "vae_name", "sampler_name",
                                          "scheduler", "cfg", "loras", "tune_mode", "keep_clothing", "keep_quality",
                                          "keep_face", "only_named", "understanding") if k in data}}
    step1 = dict(data, images=[imgs[0]], roles=["base"], image_roles=["base"], prompt=TWO_STEP_REVEAL, auto_assist=False)
    return step1, plan


def face_pregrade(ref_full, ref_face, base_full, base_face, out_full):
    """Re-tone the face reference (Picture 2's head crop) toward the revealed head in Picture 1: same skin colour,
    brightness and contrast as the body's own face in the photo's light. The model then draws the new face in the right
    complexion itself (natural light, edges and texture) instead of the app recolouring pixels afterwards (that made
    halos and erased lipstick). Colour statistics of the face centres, in YCbCr."""
    import numpy as np
    from PIL import Image, ImageOps

    def core(img, box):
        x0, y0, x1, y1 = [int(v) for v in box]
        sx, sy = int((x1 - x0) * 0.22), int((y1 - y0) * 0.25)
        a = np.asarray(img.convert("YCbCr"), dtype=np.float64)
        return a[max(0, y0 + sy):y1 - sy, max(0, x0 + sx):x1 - sx].reshape(-1, 3)
    with Image.open(ref_full) as im:
        ref = ImageOps.exif_transpose(im).convert("RGB")
    with Image.open(base_full) as im:
        base = ImageOps.exif_transpose(im).convert("RGB")
    R, B = core(ref, ref_face), core(base, base_face)
    if len(R) < 400 or len(B) < 400:
        return False
    A = np.asarray(ref.convert("YCbCr"), dtype=np.float64)
    for c in range(3):
        mr, sr = R[:, c].mean(), R[:, c].std() + 1e-6
        mb, sb = B[:, c].mean(), B[:, c].std() + 1e-6
        A[..., c] = (A[..., c] - mr) * float(np.clip(sb / sr, 0.75, 1.3)) + mb
    Image.fromarray(np.clip(A, 0, 255).astype("uint8"), "YCbCr").convert("RGB").save(out_full, quality=95)
    log.info("face pre-grade: Y %.0f->%.0f Cr %.0f->%.0f", R[:, 0].mean(), B[:, 0].mean(), R[:, 2].mean(), B[:, 2].mean())
    return True


def start_face_pass(job):
    """Step 2: find the revealed head, crop the face picture to head and hair, and queue a face-only inpaint."""
    import base64
    plan = job["then_face"]
    first = job["images"][0]
    out_full = output_path(first.get("subfolder") or "", first["filename"])
    with open(out_full, "rb") as f:
        up = save_upload(f.read(), "reveal_%s.png" % job["id"])
    base_rel = up.get("name") or up.get("path")
    folder = os.path.join(INPUT, INPUT_SUB, "_inpaint")
    os.makedirs(folder, exist_ok=True)
    mask_full = os.path.join(folder, "head_%s.png" % job["id"])
    res = face_tool("head", os.path.join(INPUT, base_rel.replace("/", os.sep)), mask_full)
    if not res.get("ok"):
        job["message"] = job["note"] = ((job.get("note") or "") + " Step 2 skipped: no face was found in the revealed "
                                        "picture, so this is the result.").strip()
        return None
    crop_name = "face_%s.jpg" % job["id"]
    crop_full = os.path.join(folder, crop_name)
    src2 = os.path.join(INPUT, plan["picture"].replace("/", os.sep))
    c = face_tool("crop", src2, crop_full)
    ref_rel = (INPUT_SUB + "/_inpaint/" + crop_name) if c.get("ok") else plan["picture"]
    if c.get("ok") and c.get("face") and res.get("face"):
        try:
            face_pregrade(crop_full, c["face"], os.path.join(INPUT, base_rel.replace("/", os.sep)), res["face"], crop_full)
        except Exception as e:
            log.info("face pre-grade skipped: %s", e)
    with open(mask_full, "rb") as f:
        mask_url = "data:image/png;base64," + base64.b64encode(f.read()).decode()
    what = "head, face and hair" if plan["intent"] == "head_swap" else "face"
    data2 = dict(plan.get("keep") or {}, mode="edit", images=[base_rel, ref_rel], roles=["base", "subject"],
                 image_roles=["base", "subject"], auto_assist=False, pe=False, inpaint_mask=mask_url, _face_pass=True,
                 _face_box=res.get("face"),
                 resolution="picture1:original",
                 prompt="Give the person in <Picture 1> the %s of the person in <Picture 2>." % what)
    job2 = submit_job(data2)
    note = "Step 1 of 2: the head was revealed from your photo. Step 2 (the %s from the other picture) is queued." % what
    job["message"] = job["note"] = ((job.get("note") or "") + " " + note).strip()
    job2["note"] = ("Step 2 of 2: the %s from the other picture, painted onto the revealed head so its angle, "
                    "expression and light come from your photo. %s" % (what, job2.get("note") or "")).strip()
    job2["message"] = job2["note"]
    return job2


def person_lock_mask(image_rel, user_prompt):
    """(data-URL mask, note) when the edit is a plain turn of the person and a person-segmentation model is installed;
    ("", "") otherwise. The mask = that person (grown for the turn), every other pixel locked."""
    if PE.route_edit(user_prompt) != "turn" or PE.wants_new_framing(user_prompt):
        return "", ""
    py, model = _comfy_python(), _person_seg_model()
    if not py or not model:
        return "", ""
    import base64, subprocess
    src = os.path.join(INPUT, image_rel.replace("/", os.sep))
    folder = os.path.join(INPUT, INPUT_SUB, "_inpaint")
    os.makedirs(folder, exist_ok=True)
    out = os.path.join(folder, "lock_%s.png" % uuid.uuid4().hex[:12])
    r = subprocess.run([py, "-I", os.path.join(HERE, "person_mask.py"), src, out, model], capture_output=True, text=True,
                       timeout=90, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    res = {}
    for line in (r.stdout or "").splitlines()[::-1]:
        try:
            res = json.loads(line)
            break
        except ValueError:
            continue
    if not res.get("ok") or not os.path.isfile(out):
        log.info("person lock: %s %s", res.get("why"), (r.stderr or "")[-200:])
        return "", ""
    with open(out, "rb") as f:
        url = "data:image/png;base64," + base64.b64encode(f.read()).decode()
    return url, "Only the person was edited: everything around them is kept exactly as it was (automatic outline)."


def pic_undressed(names):
    """NudeNet on Picture 1 (cached, ~0.05 s): True only when it clearly shows an undressed person."""
    try:
        for n in (names or [])[:1]:
            p = _safe_input_path(n)
            if p:
                return bool(NUDITY.undressed(p))
    except Exception:
        pass
    return False


def head_cover_final(text, user_prompt, edit=False, undressed=False, hold=False):
    """Last step for a prompt that puts on a mask / helmet / costume enclosing the head (pe.head_polish): the hair (and
    a covered face) leave every keep sentence, and one plain line says the hair is hidden inside. Runs after the guards
    and after Enhance, so nothing added later can ask to keep the hair again. edit: a picture is being edited (then a
    turn of the person also gets 'turns in place, same clothes seen from the new side', pe.turn_polish)."""
    try:
        if text and edit:
            if hold:      # only with Keep clothing ticked: a turn in place, same crop, same clothes
                text = PE.turn_polish(user_prompt, text, undressed)
            text = PE.move_polish(user_prompt, text)   # "move her further back": a realistic new distance
        if text and PE.full_costume(user_prompt):
            text = PE.costume_polish(user_prompt, text)   # a full suit replaces the shoes and every garment too
        if not text or not PE.head_cover(user_prompt):
            return text
        for old in ("It covers the whole head: no hair shows outside it.",):
            text = text.replace(old, "").strip()
        text = re.sub(r"The mask / headwear covers the whole head of [^:]+: all of the hair is hidden inside it, with no "
                      r"hair, ears or skin showing around its edges\.", "", text).strip()
        return PE.head_polish(user_prompt, re.sub(r"\s{2,}", " ", text))
    except Exception as e:
        log.info("head cover: %s", e)
        return text


def _has_words(text, phrase):
    """Whole words, any case: 'mcrmst' is in 'a mcrmst woman', 'art' isn't in 'party'."""
    ws = [w for w in re.split(r"[^0-9a-z]+", phrase.lower()) if w]
    return bool(ws) and re.search(r"(?<![0-9a-z])" + r"[^0-9a-z]+".join(map(re.escape, ws)) + r"(?![0-9a-z])",
                                  (text or "").lower()) is not None


def lora_trigger_prompt(prompt, loras):
    """Every LoRA sent (picked by you or by Auto-pick) gets its trigger word in front of the prompt sent to the model,
    unless the prompt already has one of its triggers (your prompt box isn't changed). Short triggers only: long ones
    are instructions for edit LoRAs. Tool / speed / slider LoRAs get none (they belong to the workflow)."""
    adds = []
    for l in loras or []:
        if not isinstance(l, dict) or not l.get("name") or l.get("add_trigger") is False:
            continue
        info = _lora_info(l["name"])
        if info and (info.get("add_trigger") is False or info.get("kind") in ("utility", "tool")):
            continue
        sl = info.get("slider") if info else None
        if sl:
            # a slider's words follow the direction you set: + uses its plus phrase, - its minus phrase
            try:
                s = float(l.get("strength", sl.get("default") or 1))
            except (TypeError, ValueError):
                s = 1.0
            t = sl.get("pos_trigger") if s >= 0 else sl.get("neg_trigger")
            if t and not _has_words(prompt, t) and t.lower() not in [a.lower() for a in adds]:
                adds.append(" ".join(t.split())[:220].rstrip(" ."))
            continue
        t = l.get("add_trigger") if isinstance(l.get("add_trigger"), str) and l.get("add_trigger") else info.get("insert")
        if not isinstance(t, str) or not t.strip():
            continue
        t = " ".join(t.split())[:40]
        if any(_has_words(prompt, x) for x in [t] + list(info.get("triggers") or [])):
            continue
        if t.lower() not in [a.lower() for a in adds]:
            adds.append(t)
    return (", ".join(adds[:6]) + ", " + (prompt or "")) if adds else prompt


def server_error_text(e):
    """What the person sees when something unexpected breaks: the actual problem, short, and where the details are."""
    what = ("%s: %s" % (type(e).__name__, e)).strip().rstrip(":")[:220]
    return "Something went wrong on the PC (%s). The full details are in app.log in the data folder." % what


def guard_on(data, name, n_images=0):
    """Whether an optional prompt helper applies to this job.

    keep_clothing / only_named / keep_quality / keep_face add sentences to the instruction, so they only run when the
    user ticked them (Settings > Extra instructions), in Auto and in Manual alike: the app never adds a restriction
    nobody asked for. native_size / two_step_face change how an edit is made, not what it says: Auto uses them, Manual
    makes exactly what was set. A ticked helper that would fight this very edit is still left out (edit_types)."""
    if name in ("native_size", "two_step_face"):
        return (data.get("tune_mode") or "") != "manual" and data.get(name) is not False
    key = "only_named" if name in ("only_garment", "only_target") else name
    if data.get(key) is not True:
        return False
    if n_images and name in ("keep_clothing", "only_garment", "only_target", "keep_quality", "keep_face"):
        try:
            why = ET.vetoes(data.get("prompt") or "", n_images).get(name)
        except Exception:
            why = None
        if why:
            log.info("helper %s left out: the edit is %s", name, why)
            return False
    return True


def _has_node(name):
    try:
        return name in object_info()
    except Exception:
        return False


def build_main_graph(mode, prompt, resolution, seed, steps, models, images, input_size, ref_mode=False):
    kind = "t2i" if mode == "t2i" else "edit"
    if mode == "t2i":
        graph, meta = graphs.build_t2i(
            prompt, resolution=resolution, seed=seed, steps=steps, pe=False,
            models=models, prefix=APP_OUT + "/" + kind, input_size=input_size,
        )
    else:
        graph, meta = graphs.build_edit(
            prompt, images, resolution=resolution, seed=seed, steps=steps, pe=False,
            models=models, prefix=APP_OUT + "/" + kind, input_size=input_size,
            ref_mode=bool(ref_mode),
        )
    # sorted save folder from the model the graph really loads (the request may not name one)
    sub = out_dir("MiniMax H3", graph_model(graph) or (models or {}).get("unet_name"), kind) + "/" + kind
    for n in graph.values():
        if isinstance((n.get("inputs") or {}).get("filename_prefix"), str):
            n["inputs"]["filename_prefix"] = sub
    return graph, meta


PE_PROMPTS = os.path.join(DATA, "pe_prompts.json")


def pe_prompts():
    try:
        d = json.load(open(PE_PROMPTS, encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def pe_override(engine, mode):
    """The user's own enhancer system prompt for this engine + mode ('t2i' = new picture/video, 'edit'), or ''."""
    v = (pe_prompts().get(str(engine or "builtin")) or {}).get("edit" if mode == "edit" else "t2i")
    return v if isinstance(v, str) else ""


def pe_tokens_in(v):
    """The dial value from a request: 'auto' (None) or a token count."""
    try:
        n = int(v)
    except (TypeError, ValueError):
        return None
    return n if 64 <= n <= 32768 else None


def make_pe_graph(prompt, mode, images, pe_mode, models, pe_system_extra="", pe_task_extra="", pe_system_override="",
                  pe_tokens=None, media="image", route=""):
    free = _has_node("AUSBOSS_NODES_FreeMemory")
    return graphs.build_pe_only(
        prompt, mode=mode, images=images, pe_mode=pe_mode, models=models, free_memory=free,
        pe_system_extra=pe_system_extra, pe_task_extra=pe_task_extra, pe_system_override=pe_system_override,
        pe_tokens=pe_tokens, media=media, route=route,
    )


def pe_route_for(job):
    """Which focused edit instructions the enhancer uses (only for picture edits on non-MiniMax engines), or 'long'
    for a long seamless video (one timed beat per clip)."""
    if job.get("pe_media") == "video" and job.get("video_long_secs"):
        return "long"
    if job.get("mode") != "edit" or job.get("pe_media") != graphs.GENERIC_MEDIA or job.get("pe_system_override"):
        return ""
    return PE.route_edit(job.get("prompt_user") or job.get("pe_input") or job.get("prompt") or "")



def _template_hash(name):
    """A short fingerprint of an enhancer instruction file's text: editing the instructions starts fresh rewrites
    (the cached ones were made with the old text)."""
    try:
        return hashlib.sha1(graphs._read_template(name).encode("utf-8")).hexdigest()[:12]
    except Exception:
        return ""

def _pe_cache_payload(job):
    images = list(job.get("pe_images") if job.get("pe_images") is not None else (job.get("source_images") or []))
    st = PE.settings(job.get("pe_mode") or "fast")
    images = images[: int(st.get("max_images") or 16)]
    return {
        "mode": job.get("mode"),
        "pe_mode": st["id"],
        "prompt": job.get("pe_input") or job.get("prompt_user") or job.get("prompt"),
        "pe_clip": job.get("pe_clip_used"),
        "images": [PE.image_fingerprint(INPUT, n) for n in images],
        "thinking": st["thinking"],
        "max_length": PE.resolve_tokens(st["id"], job.get("mode"), job.get("pe_tokens"),
                                        job.get("pe_input") or job.get("prompt_user") or job.get("prompt"), len(images),
                                        generic=job.get("pe_media") == graphs.GENERIC_MEDIA),
        "ref_mp": st["ref_megapixels"],
        "media": job.get("pe_media") or "image",
        "templates": [graphs.pe_system_file(job.get("mode"), st["id"], job.get("pe_media") or "image"),
                      graphs.pe_task_file(job.get("mode"), st["id"], job.get("pe_media") or "image", pe_route_for(job)),
                      "edit_v4" if job.get("mode") == "edit" else "",
                      _template_hash(graphs.pe_task_file(job.get("mode"), st["id"], job.get("pe_media") or "image",
                                                         pe_route_for(job)))],
        "ref_mode": bool(job.get("ref_mode")),
        "auto_assist": bool(job.get("auto_assist")),
        "roles": job.get("roles") or {},
        "camera": job.get("camera") or {},
        "pe_system_extra": job.get("pe_system_extra") or "",
        "pe_system_override": job.get("pe_system_override") or "",
        "pe_task_extra": job.get("pe_task_extra") or "",
    }


def _prompt_lost(pid, st):
    """Checked about every 10 s while we wait for a ComfyUI prompt. Returns an error message once ComfyUI clearly
    no longer has it: it closed for 90 s, or the prompt is in neither its queue nor its history twice in a row
    (ComfyUI restarted or ran out of memory). Without this a lost job showed "Generating" for 40 minutes."""
    now = time.time()
    if now - st.get("t", now - 11) < 10:
        return None
    st["t"] = now
    try:
        q = comfy("GET", "/queue", timeout=10)
    except Exception:
        st["down"] = st.get("down") or now
        if now - st["down"] > 90:
            return "ComfyUI closed while this was running (it may have run out of memory). Start it again, then retry."
        return None
    st["down"] = None
    ids = set()
    for x in (q.get("queue_running") or []) + (q.get("queue_pending") or []):
        if isinstance(x, (list, tuple)) and len(x) > 1:
            ids.add(str(x[1]))
    if pid in ids:
        st["miss"] = 0
        return None
    try:
        h = comfy("GET", "/history/" + pid, timeout=10)
    except Exception:
        return None                    # couldn't ask: not proof the job is gone (ComfyUI may just be busy)
    if h:
        st["miss"] = 0
        return None
    st["miss"] = st.get("miss", 0) + 1
    if st["miss"] >= 2:
        return "ComfyUI lost this job (it restarted or ran out of memory). Try again."
    return None


PE_LIMIT_FAST = int(os.environ.get("CS_PE_LIMIT_FAST") or 150)         # seconds Enhance may run in ComfyUI (Fast), then your own prompt is used
PE_LIMIT_QUALITY = int(os.environ.get("CS_PE_LIMIT_QUALITY") or 360)      # ... Quality (and Fast running on the big model)


def _wait_for_pe(job):
    """Wait until the PE-only prompt finishes. Does not touch the library."""
    pid = job["prompt_id"]
    t0 = time.time()
    lost = {}
    # Enhance only rewrites the prompt: it must never hold up the picture (or every job queued behind it). Once ComfyUI
    # is running it, Fast gets 2.5 minutes and Quality 6; after that it is taken back out of ComfyUI and the user's own
    # prompt is used. (A PC without the small Fast model runs Fast on the 9B Quality model, which can crawl on some cards.)
    limit = PE_LIMIT_QUALITY if job.get("pe_mode") == "quality" or not job.get("pe_small_model") else PE_LIMIT_FAST
    started = None
    q_check = 0.0
    while time.time() - t0 < 60 * 40:
        if job["status"] == "cancelled":
            _withdraw_prompt(pid)
            return None
        now = time.time()
        if started is None and (live.get("prompt_id") == pid or now - q_check > 3):
            if live.get("prompt_id") == pid:
                started = now
            else:
                q_check = now
                try:
                    run = comfy_queue().get("queue_running") or []
                    if any(isinstance(it, (list, tuple)) and len(it) > 1 and str(it[1]) == pid for it in run):
                        started = now
                except Exception:
                    pass
        if started is not None and now - started > limit:
            _withdraw_prompt(pid)
            job["pe_timeout"] = True
            took = ("%d seconds" % limit) if limit < 90 else ("%g minutes" % (round(limit / 30) / 2))
            job["pe_error"] = ("Enhance took longer than %s on this PC, so it was stopped and your own prompt was "
                               "used." % took)
            log.info("job %s: prompt enhancer stopped after %.0f s (limit %d s)", job.get("id"), now - started, limit)
            return None
        gone = _prompt_lost(pid, lost)
        if gone:
            job["pe_error"] = gone
            return None
        ev = done_events.get(pid)
        hist = None
        if ev:
            try:
                hist = comfy("GET", "/history/" + pid, timeout=30)
            except Exception:
                hist = {}
            entry = hist.get(pid) or (next(iter(hist.values())) if hist else {})
            if ev.get("ok"):
                return PE.history_preview_text(entry, "pe_preview")
            # PE failed in ComfyUI — caller falls back to the raw prompt
            job["pe_error"] = ev.get("error") or "Prompt Enhancer failed."
            return None
        if live.get("prompt_id") == pid:
            job["progress"] = live.get("value") or 0
            job["progress_max"] = live.get("max") or 0
            job["message"] = "Enhancing prompt (%s)..." % ("Quality" if job.get("pe_mode") == "quality" else "Fast")
        try:
            hist = comfy("GET", "/history/" + pid, timeout=10)
            if pid in hist or (hist and list(hist)[0] == pid):
                entry = hist.get(pid) or next(iter(hist.values()))
                st = (entry.get("status") or {})
                s = (st.get("status_str") or "").lower()
                if s == "success" or st.get("completed") is True:
                    done_events[pid] = {"ok": True}
                    continue
                if s in ("error", "interrupted"):
                    msgs = st.get("messages") or []
                    err = ""
                    for m in msgs:
                        if isinstance(m, list) and m and m[0] in ("execution_error", "execution_interrupted"):
                            d = m[1] if len(m) > 1 and isinstance(m[1], dict) else {}
                            err = d.get("exception_message") or m[0]
                    done_events[pid] = {"ok": False, "error": err or s}
                    continue
        except Exception:
            pass
        time.sleep(0.4)
    job["pe_error"] = "Prompt Enhancer timed out."
    return None


def run_prompt_enhancer(job):
    """Fill job['enhanced_prompt'] from cache or a PE-only ComfyUI run. Never fails the image job: falls back to the user prompt."""
    raw = (job.get("pe_input") or job.get("prompt_user") or job.get("prompt") or "").strip()
    job["pe_route"] = pe_route_for(job)
    job["enhanced_prompt"] = ""
    job["pe_fallback"] = False
    job["pe_cached"] = False
    key = PE.cache_key(_pe_cache_payload(job))
    cached = PE.cache_get(DATA, key)
    if cached:
        try:
            cached = PE.route_polish(job.get("pe_route") or "", cached)
        except Exception:
            pass
        if str(job.get("pe_media") or "image").startswith("image"):
            cached = head_cover_final(cached, job.get("prompt_user") or raw, edit=bool(job.get("source_images")),
                                      hold=bool(job.get("hold_clothes")),
                                      undressed=bool(job.get("hold_clothes")) and pic_undressed(job.get("source_images")))
        job["enhanced_prompt"] = cached
        job["pe_cached"] = True
        job["prompt"] = cached
        job["message"] = "Using cached enhanced prompt."
        return True
    models = dict(job.get("models") or {})
    models["pe_clip_name"] = job.get("pe_clip_used") or models.get("pe_clip_name")
    try:
        graph, meta = make_pe_graph(
            raw, job["mode"], job.get("pe_images") if job.get("pe_images") is not None else (job.get("source_images") or []),
            job.get("pe_mode") or "fast", models,
            pe_system_extra=job.get("pe_system_extra") or "", pe_task_extra=job.get("pe_task_extra") or "",
            pe_system_override=job.get("pe_system_override") or "", pe_tokens=job.get("pe_tokens"),
            media=job.get("pe_media") or "image", route=job.get("pe_route") or "",
        )
        oi = object_info()
        problems = validate_graph(graph, oi, input_root=INPUT)
        if problems and any("FreeMemory" in p or "AUSBOSS" in p for p in problems):
            graph, meta = graphs.build_pe_only(
                raw, mode=job["mode"], images=job.get("pe_images") if job.get("pe_images") is not None else (job.get("source_images") or []),
                pe_mode=job.get("pe_mode") or "fast",
                models=models, free_memory=False,
                pe_system_extra=job.get("pe_system_extra") or "", pe_task_extra=job.get("pe_task_extra") or "",
                pe_system_override=job.get("pe_system_override") or "", pe_tokens=job.get("pe_tokens"),
                media=job.get("pe_media") or "image", route=job.get("pe_route") or "",
            )
            problems = validate_graph(graph, oi, input_root=INPUT)
        if problems:
            raise ValueError("The Prompt Enhancer workflow did not match this ComfyUI install. " + " | ".join(problems[:8]))
    except Exception as e:
        log.info("PE graph: %s", e)
        job["pe_fallback"] = True
        job["pe_error"] = str(e)
        job["message"] = "Prompt Enhancer was skipped; using your original prompt."
        return False
    job["message"] = "Enhancing prompt (%s)..." % ("Quality" if job.get("pe_mode") == "quality" else "Fast")
    body = {"prompt": graph, "client_id": CLIENT_ID}
    try:
        resp = comfy("POST", "/prompt", body, timeout=60)
    except Exception as e:
        job["pe_fallback"] = True
        job["pe_error"] = str(e)
        job["message"] = "Prompt Enhancer could not start; using your original prompt."
        return False
    pid = resp.get("prompt_id") or resp.get("promptId")
    if not pid:
        job["pe_fallback"] = True
        job["pe_error"] = "ComfyUI did not accept the Prompt Enhancer job."
        return False
    job["prompt_id"] = pid
    text = _wait_for_pe(job)
    job["prompt_id"] = None
    if job["status"] == "cancelled":
        return False
    caption = PE.extract_expanded_caption(text or "")
    if not caption:
        job["pe_fallback"] = True
        job["pe_raw"] = text or ""
        if job.get("pe_timeout"):
            msg = job["pe_error"] + (" Tip: Fast is much quicker with the small enhancer model (Qwen3-VL 4B); without "
                                     "it, Fast uses the big 9B one." if not job.get("pe_small_model") else "")
        elif job.get("pe_error") and text is None:
            msg = "Enhance didn't finish (%s), so your own prompt was used." % str(job["pe_error"])[:160]
        else:
            job["pe_error"] = job.get("pe_error") or "Prompt Enhancer did not return usable JSON."
            msg = ("Prompt Enhancer did not return usable JSON, so your original prompt was used."
                   + (" It may have run out of room: raise the Tokens dial under Enhance." if job.get("pe_tokens") else ""))
        job["message"] = msg
        job["note"] = (str(job.get("note") or "") + " " + msg).strip()
        return False
    try:
        caption = PE.route_polish(job.get("pe_route") or "", caption)
    except Exception as e:
        log.info("route polish: %s", e)
    if job.get("mode") != "t2v" and str(job.get("pe_media") or "image").startswith("image"):
        caption = head_cover_final(caption, job.get("prompt_user") or raw, edit=bool(job.get("source_images")),
                                   hold=bool(job.get("hold_clothes")),
                                   undressed=bool(job.get("hold_clothes")) and pic_undressed(job.get("source_images")))
    job["enhanced_prompt"] = caption
    job["prompt"] = caption
    try:
        PE.cache_put(DATA, key, caption, {"mode": job.get("mode"), "pe_mode": job.get("pe_mode")})
    except Exception:
        pass
    return True


def apply_enhanced_prompt(job):
    """Put the (enhanced or original) prompt into the image graph, same seed and size."""
    prompt = (job.get("prompt") or job.get("prompt_user") or "").strip()
    prompt = lora_trigger_prompt(prompt, job.get("pe_loras"))   # the rewrite would otherwise drop LoRA trigger words
    g_now = job.get("graph") or {}
    node = g_now.get("user_prompt")
    if node and node.get("class_type") == "PrimitiveStringMultiline" and "value" in (node.get("inputs") or {}):
        # change only the prompt text: rebuilding would throw away what was added after the build (LoRAs ...)
        node["inputs"]["value"] = prompt
        job["prompt_sent"] = prompt
        return g_now
    graph, meta = build_main_graph(
        job["mode"], prompt, job.get("resolution_in") or "2048x2048",
        job.get("seed"), job.get("steps"), job.get("models") or {},
        job.get("source_images") or [], job.get("input_size"),
        ref_mode=bool(job.get("ref_mode")),
    )
    try:
        problems = validate_graph(graph, object_info(), input_root=INPUT)
    except Exception:
        problems = []
    if problems:
        raise ValueError("The workflow did not match this ComfyUI install. " + " | ".join(problems[:12]))
    job["graph"] = graph
    pe_flag = job.get("pe")
    pe_mode = job.get("pe_mode")
    pe_clip = job.get("pe_clip_used")
    pe_small = job.get("pe_small_model")
    enhanced = job.get("enhanced_prompt")
    prompt_user = job.get("prompt_user")
    job.update(meta)
    # Keep PE flags that meta would otherwise overwrite (build_main is pe=False).
    job["pe"] = pe_flag
    job["pe_mode"] = pe_mode
    job["pe_clip_used"] = pe_clip
    job["pe_small_model"] = pe_small
    job["enhanced_prompt"] = enhanced
    job["prompt_user"] = prompt_user
    return graph


_wf_drafts = {}


def _wf_model_options(card, graph=None):
    """Dropdown choices for each mapped loader / sampler, read from ComfyUI."""
    try:
        oi = object_info()
    except Exception:
        oi = {}
    opts = {"models": [], "sampler": [], "scheduler": []}
    for i, m in enumerate((card.get("slots") or {}).get("models") or []):
        choices = combo_list(oi, m.get("class_type"), m.get("input")) or []
        if m.get("only"):          # e.g. the Krea 2 Edit LoRA list: just the edit LoRAs, not every LoRA on the PC
            keep = [c for c in choices if any(s in c.lower() for s in m["only"])]
            choices = keep or choices
        want = m.get("value")
        nofiles = not choices and empty_list(oi, m.get("class_type"), m.get("input"))
        have = want in choices or (not choices and not nofiles)
        sug = None if have else WF.best_installed(want, choices, graph, edit=WF.is_edit_graph(graph))[0]
        # nothing suitable installed: keep the real name (never another family's model, which crashes or makes noise)
        opts["models"].append({"key": str(i), "label": m.get("label") or m.get("kind") or "Model",
                               "title": m.get("title"), "value": want if have or not sug else sug, "choices": choices,
                               "wanted": want, "installed": have, "missing": not have and not sug})
    for key, inp in (("sampler", "sampler_name"), ("scheduler", "scheduler")):
        sl = ((card.get("slots") or {}).get(key) or [])
        if sl:
            opts[key] = combo_list(oi, sl[0].get("class_type"), inp) or []
    return opts


def _wf_candidates(graph):
    """Free-text fields for the check screen's Prompt box / Negative prompt lists: best guess first, technical
    fields (separators, maths, file names) left out, each with a plain description."""
    try:
        oi = object_info()
    except Exception:
        oi = {}
    out = []
    for i, c in enumerate(WF.rank_prompt_candidates(graph, oi)[:60]):
        c = dict(c)
        c["suggested"] = (i == 0 and c["score"] >= 4 and not c["negative"])
        out.append(c)
    return out


def explain_problems(graph, problems):
    """Turn ComfyUI validation problems into plain fixes the app can show (and act on)."""
    try:
        oi = object_info()
    except Exception:
        oi = {}
    missing = sorted({n.get("class_type") for n in graph.values() if oi and n.get("class_type") not in oi})
    fixes = []
    packs = []
    if missing:
        try:
            res = NM.resolve(missing)
            packs = res.get("packs") or []
            for pk in packs:
                fixes.append({"text": "Install the node pack \u201c%s\u201d (needed for %s)." % (pk["title"], ", ".join(pk["nodes"])),
                              "pack": pk["id"] if pk.get("registry") and not pk.get("installed") else None,
                              "restart": bool(pk.get("installed"))})
            for cls in res.get("unknown") or []:
                fixes.append({"text": "%s isn't in the ComfyUI registry. Install the pack that provides it by hand." % cls})
        except Exception:
            fixes.append({"text": "These nodes are missing: %s." % ", ".join(missing)})
    for p in problems:
        low = p.lower()
        if "not an option comfyui currently lists" in low or "value not in list" in low:
            m = re.search(r"is '([^']+)'", p)
            fixes.append({"text": "The file %s isn't in your ComfyUI. Pick another one under Engine \u203a Models in this workflow." % (m.group(1) if m else ""),
                          "settings": True})
        elif "missing required input" in low:
            fixes.append({"text": p + " The workflow may need a newer version of that node pack."})
        elif any(cls in p for cls in missing):
            continue
        else:
            fixes.append({"text": p})
    msg = "This workflow can't run yet. " + (fixes[0]["text"] if fixes else "")
    return NeedsAction(msg, "fix", fixes=fixes[:8])


def apply_effective(card, hw):
    """Swap a video card's sizes and lengths for what this PC can do (see specs.py)."""
    eff = SP.effective(card, hw or {})
    if not eff:
        return card
    card = dict(card)
    card["resolutions"] = eff["resolutions"]
    card["limits"] = eff["limits"]
    card["limits_basis"] = eff["basis"]
    if eff.get("clip_seconds"):
        card["clip_seconds"] = eff["clip_seconds"]
    for k in ("clip_by_res", "single", "extend", "extend_tested", "locked"):
        if eff.get(k):
            card[k] = eff[k]
    if card.get("default_resolution") not in card["resolutions"]:
        card["default_resolution"] = card["resolutions"][0]
    return card


def upscale_submit(data):
    """Upscale a finished video from the library with a method this PC can use."""
    it = gallery_get(data.get("id") or "")
    if not it or (it.get("media") or "image") != "video":
        raise ValueError("Pick a finished video to upscale.")
    hw = hardware()
    oi = object_info(force=True)
    methods = {m["id"]: m for m in SP.upscalers(hw, oi, os.path.join(COMFY_ROOT, "models"))}
    m = methods.get(data.get("method") or "")
    target = data.get("target") or "1080p"
    if not m or target not in m["targets"]:
        raise ValueError("That upscale isn't available on this PC.")
    short = dict(SP.TARGETS)[target]
    src = output_path(it.get("subfolder") or "", it["filename"])
    if not src or not os.path.isfile(src):
        raise ValueError("The video file is missing.")
    name = "cs_up_%s%s" % (it["id"], os.path.splitext(src)[1])
    shutil.copy2(src, os.path.join(INPUT, name))
    w0, h0 = it.get("width") or 0, it.get("height") or 0
    if w0 and h0:
        k = short / float(min(w0, h0))
        tw, th = int(round(w0 * k / 8)) * 8, int(round(h0 * k / 8)) * 8
    else:
        tw, th = (1920, 1080) if short == 1080 else ((2560, 1440) if short == 1440 else (3840, 2160))
    g = {"in": {"class_type": "LoadVideo", "inputs": {"file": name}},
         "parts": {"class_type": "GetVideoComponents", "inputs": {"video": ["in", 0]}}}
    if m["id"] == "rtx":
        g["up"] = {"class_type": "RTXVideoSuperResolution", "inputs": {"images": ["parts", 0], "resize_type": "target dimensions",
                   "resize_type.width": tw, "resize_type.height": th, "quality": "ULTRA"}}
        frames = ["up", 0]
    elif m["id"] == "flashvsr_plus":
        f = m["files"]
        sw, sh = (w0 or 832), (h0 or 480)
        lw, lh = max(128, int(round(sw / 64.0)) * 64), max(128, int(round(sh / 64.0)) * 64)
        scale = max(2, min(4, int(-(-short // min(lw, lh)))))   # smallest whole factor that reaches the target
        g["fm"] = {"class_type": "FlashVSR_SM_Model", "inputs": {"dit": f["dit"], "lq_proj": f["lq_proj"],
                   "prompt_embed": f["prompt"], "version": "plus_turbo"}}
        g["fv"] = {"class_type": "FlashVSR_SM_Vae", "inputs": {"vae": "none", "tcd_encoder": f["tcd"]}}
        g["fs"] = {"class_type": "FlashVSR_SM_Sampler", "inputs": {"model": ["fm", 0], "image": ["parts", 0], "width": lw, "height": lh,
                   "seed": 42, "scale": scale, "kv_ratio": 3.5, "local_range": 11, "sparse_ratio": 2.0,
                   "offload": True, "chunk_q": 0, "long_mode": False}}
        g["fd"] = {"class_type": "FlashVSR_SM_Decoder", "inputs": {"latent": ["fs", 0], "vae": ["fv", 0], "tiled": True, "tile_size": 64,
                   "overlap": 16, "temporal_size": 64, "temporal_overlap": 8, "color_fix": True, "fix_method": "wavelet"}}
        g["up"] = {"class_type": "ImageScale", "inputs": {"image": ["fd", 0], "upscale_method": "lanczos", "width": tw, "height": th, "crop": "disabled"}}
        frames = ["up", 0]
    elif m["id"] == "esrgan":
        g["um"] = {"class_type": "UpscaleModelLoader", "inputs": {"model_name": m["model"]}}
        g["u4"] = {"class_type": "ImageUpscaleWithModel", "inputs": {"upscale_model": ["um", 0], "image": ["parts", 0]}}
        g["up"] = {"class_type": "ImageScale", "inputs": {"image": ["u4", 0], "upscale_method": "lanczos", "width": tw, "height": th, "crop": "disabled"}}
        frames = ["up", 0]
    else:
        def defaults(cls, over):
            spec = (oi.get(cls) or {}).get("input") or {}
            ins = {}
            for grp in ("required",):
                for k, v in (spec.get(grp) or {}).items():
                    if isinstance(v, (list, tuple)) and len(v) > 1 and isinstance(v[1], dict) and "default" in v[1]:
                        ins[k] = v[1]["default"]
                    elif isinstance(v, (list, tuple)) and v and isinstance(v[0], list) and v[0]:
                        ins[k] = v[0][0]
            ins.update(over)
            return {"class_type": cls, "inputs": ins}
        g["dit"] = defaults("SeedVR2LoadDiTModel", {"model": m["model"], "blocks_to_swap": 36 if hw.get("vram_gb", 0) < 12 else 0})
        g["vae"] = defaults("SeedVR2LoadVAEModel", {"model": "ema_vae_fp16.safetensors", "encode_tiled": True, "decode_tiled": True})
        g["up"] = defaults("SeedVR2VideoUpscaler", {"image": ["parts", 0], "dit": ["dit", 0], "vae": ["vae", 0], "seed": 42,
                                                    "resolution": short, "max_resolution": max(tw, th),
                                                    "batch_size": 5 if hw.get("vram_gb", 0) < 12 else 21})
        frames = ["up", 0]
    g["mk"] = {"class_type": "CreateVideo", "inputs": {"images": frames, "fps": ["parts", 2], "audio": ["parts", 1]}}
    g["save"] = {"class_type": "SaveVideo", "inputs": {"video": ["mk", 0], "filename_prefix": APP_OUT + "/Upscale/" + it["id"],
                                                       "format": "auto", "codec": "auto"}}
    job = {
        "id": uuid.uuid4().hex[:12], "mode": it.get("mode") or "t2i", "media": "video", "task": "upscale",
        "workflow_name": "Upscale to %s (%s)" % (target, m["label"]), "prompt": it.get("prompt") or "",
        "prompt_user": "Upscale to %s" % target, "prompt_sent": it.get("prompt_sent") or it.get("prompt") or "",
        "status": "queued", "graph": g, "t": time.time(), "images": [], "source_images": [], "alias_warnings": [],
        "message": "Waiting to start…", "progress": 0, "progress_max": 0, "error": "", "prompt_id": None,
        "seed": it.get("seed"), "width": tw, "height": th, "pe": False, "camera": {}, "models": {}, "resolution_in": target,
    }
    jobs[job["id"]] = job
    order.append(job["id"])
    with q_cv:
        job_q.append(job["id"])
        q_cv.notify()
    return job


COMFY_ROOT = SETTINGS["comfy_root"]
NODES_DIR = os.path.join(COMFY_ROOT, "custom_nodes")
COMFY_PY = CN.comfy_python(COMFY_ROOT)        # ComfyUI's own Python, for a node pack's requirements


def comfy_py():
    """ComfyUI's Python; when its folder has none (conda / system Python), the program serving ComfyUI right now."""
    global COMFY_PY
    if not COMFY_PY and time.time() - _comfy_py_tried[0] > 60:      # the process lookup is slow: once a minute
        _comfy_py_tried[0] = time.time()
        COMFY_PY = CN.comfy_python(COMFY_ROOT, COMFY_PORT if COMFY_HOST in ("127.0.0.1", "localhost") else None)
    return COMFY_PY


_comfy_py_tried = [0.0]


COMFY_PORTABLE = os.path.dirname(COMFY_ROOT)
LAUNCH_PS1 = os.path.join(COMFY_PORTABLE, "comfy_launch.ps1")
PROFILE_NAMES = {"h3": "MiniMax H3 mode", "video": "low-VRAM video mode", "everyday": "everyday mode"}
_model_index = {"t": 0, "map": {}}


class NeedsAction(ValueError):
    def __init__(self, message, code, **extra):
        super().__init__(message)
        self.code = code
        self.extra = extra


_hw_last = {}


def _hw_remembered():
    """The last hardware ComfyUI reported (kept in memory and in data/hardware.json across restarts)."""
    if not _hw_last:
        try:
            _hw_last.update(json.load(open(os.path.join(DATA, "hardware.json"), encoding="utf-8")))
        except Exception:
            pass
    return dict(_hw_last)


def hardware():
    """GPU / RAM / ComfyUI launch profile, read from ComfyUI itself. When ComfyUI is busy or briefly unreachable,
    the last known values are used, so the app never mistakes this PC for a 0 GB one (that capped pictures at 2 MP
    and could call workflows "too big")."""
    out = {"gpu": "", "vram_gb": 0.0, "ram_gb": 0.0, "profile": "", "can_switch": os.path.isfile(LAUNCH_PS1)}
    try:
        st = comfy("GET", "/system_stats", timeout=12) or {}
    except Exception:
        last = _hw_remembered()
        if last.get("vram_gb"):
            last.update(stale=True, can_switch=out["can_switch"])
            return last
        out["error"] = "ComfyUI isn't running."
        return out
    dev = (st.get("devices") or [{}])[0]
    out["gpu"] = re.sub(r"^cuda:\d+\s*", "", dev.get("name") or "").split(" : ")[0].replace("NVIDIA GeForce ", "").strip()
    out["vram_gb"] = round((dev.get("vram_total") or 0) / 1024 ** 3, 1)
    sysinfo = st.get("system") or {}
    out["ram_gb"] = round((sysinfo.get("ram_total") or 0) / 1024 ** 3, 1)
    argv = " ".join(sysinfo.get("argv") or [])
    out["profile"] = "h3" if "--preview-method none" in argv else ("video" if "--lowvram" in argv else "everyday")
    _remember_comfy_start(sysinfo.get("argv") or [], bool(sysinfo.get("embedded_python")))
    if out["vram_gb"] and {k: _hw_last.get(k) for k in out} != out:
        _hw_last.clear()
        _hw_last.update(out)
        try:
            with open(os.path.join(DATA, "hardware.json"), "w", encoding="utf-8") as f:
                json.dump(out, f)
        except Exception:
            pass
    return out


def _model_size_gb(name):
    """Size of a model file anywhere under ComfyUI/models (cached index by file name)."""
    if time.time() - _model_index["t"] > 600:
        idx = {}
        root = os.path.join(COMFY_ROOT, "models")
        for dirpath, _dirs, files in os.walk(root):
            for f in files:
                if f.endswith((".safetensors", ".gguf", ".ckpt", ".pt", ".pth", ".bin", ".sft")):
                    try:
                        idx[f.lower()] = os.path.getsize(os.path.join(dirpath, f))
                    except OSError:
                        pass
        _model_index.update(t=time.time(), map=idx)
    base = re.split(r"[\\/]", str(name or ""))[-1].lower()
    return round(_model_index["map"].get(base, 0) / 1024 ** 3, 2)


def fit_verdict(card, hw=None):
    """'ok' / 'heavy' / 'no' + a short reason, from the card's needs or its model file sizes."""
    hw = hw or hardware()
    vram, ram = hw.get("vram_gb") or 0, hw.get("ram_gb") or 0
    if not vram:
        return {"fit": "unknown", "reason": ""}
    needs = card.get("needs") or {}
    if needs.get("vram_gb"):
        if vram + 0.4 < needs["vram_gb"]:
            return {"fit": "no", "reason": "Needs %s GB of graphics memory; this PC has %s GB." % (needs["vram_gb"], vram)}
        if needs.get("ram_gb") and ram + 1 < needs["ram_gb"]:
            return {"fit": "heavy", "reason": "Wants about %s GB of system RAM; this PC has %s GB. Close other apps first." % (needs["ram_gb"], ram)}
        return {"fit": "ok", "reason": ""}
    biggest = 0.0
    for m in ((card.get("slots") or {}).get("models") or []):
        if (m.get("kind") or "model") == "model":
            biggest = max(biggest, _model_size_gb(m.get("value")))
    if biggest > vram + ram * 0.6:
        return {"fit": "no", "reason": "Its model is %.0f GB, more than this PC can hold." % biggest}
    if biggest > vram:
        return {"fit": "heavy", "reason": "Its model (%.0f GB) is bigger than the %s GB graphics card, so it will be slow." % (biggest, vram)}
    return {"fit": "ok", "reason": ""}


def missing_main_models(card, oi):
    """Main files (model, text encoder, VAE) this workflow needs that aren't here, with nothing of the same family to
    use instead. Empty when ComfyUI can't be asked."""
    out = []
    for m in ((card.get("slots") or {}).get("models") or []) if oi else []:
        want = m.get("value")
        choices = combo_list(oi, m.get("class_type"), m.get("input")) or []
        if not want:
            continue
        if not choices and empty_list(oi, m.get("class_type"), m.get("input")):
            out.append(re.split(r"[\\/]", str(want))[-1])
        elif choices and want not in choices and "lora" not in (m.get("input") or "").lower() \
                and not WF.best_installed(want, choices, None)[0]:
            out.append(re.split(r"[\\/]", str(want))[-1])
    return out


def switch_comfy_profile(profile):
    if profile not in PROFILE_NAMES:
        raise ValueError("Unknown ComfyUI mode.")
    if not os.path.isfile(LAUNCH_PS1):
        raise ValueError("This PC has no comfy_launch.ps1, so switch modes by restarting ComfyUI with the right .bat file.")
    q = comfy_queue() or {}
    if q.get("queue_running") or q.get("queue_pending"):
        raise ValueError("ComfyUI is busy. Wait for the current job to finish, then switch.")
    import subprocess
    subprocess.Popen(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", LAUNCH_PS1,
                      "-Profile", profile, "-Switch", "-Hidden"], cwd=COMFY_PORTABLE,
                     creationflags=0x08000000 | 0x00000200, env=_quiet_env())
    return "Switching ComfyUI to %s. This takes about a minute." % PROFILE_NAMES[profile]


_comfy_start = {"t": 0}


def _quiet_env():
    """Starts from the app: no browser tab and no console. (Double-clicking a run .bat yourself is unchanged.)"""
    env = dict(os.environ)
    extra = env.get("COMFY_EXTRA", "")
    if "--disable-auto-launch" not in extra:
        env["COMFY_EXTRA"] = (extra + " --disable-auto-launch").strip()
    env["PCL_HIDDEN"] = "1"
    return env


def start_comfy(profile="everyday"):
    """Start ComfyUI wherever it is installed (found from its output folder). Never starts a second copy."""
    import subprocess
    if comfy_up():
        return "ComfyUI is already running."
    if time.time() - _comfy_start["t"] < 120:
        return "ComfyUI is already starting. This takes about a minute."
    flags = 0x08000000 | 0x00000200   # no window, own process group. NOT DETACHED_PROCESS: PowerShell exits at once without a console
    if os.path.isfile(LAUNCH_PS1):
        cmd = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", LAUNCH_PS1, "-Profile",
               profile if profile in PROFILE_NAMES else "everyday", "-Hidden"]
    else:
        bat = next((os.path.join(COMFY_PORTABLE, b) for b in ("run_nvidia_gpu.bat", "run_comfyui.bat", "run_cpu.bat")
                    if os.path.isfile(os.path.join(COMFY_PORTABLE, b))), None)
        py = os.path.join(COMFY_PORTABLE, "python_embeded", "python.exe")
        saved = app_paths.load(DATA).get("comfy_argv")
        style = comfy_manual_style() if comfy_start_mode() == "manual" else (COMFY_STYLE.get("active") or "normal")
        if os.path.isfile(py) and os.path.isfile(os.path.join(COMFY_ROOT, "main.py")) and saved:
            cmd = CM.start_command(saved, style, py, COMFY_ROOT)      # the user's own start options
            _launch_comfy(cmd)
            log.info("starting ComfyUI (%s style): %s", style, " ".join(cmd[3:]))
            return "Starting ComfyUI. This takes about a minute."
        elif os.path.isfile(py) and os.path.isfile(os.path.join(COMFY_ROOT, "main.py")):
            cmd = [py, "-s", os.path.join(COMFY_ROOT, "main.py"), "--windows-standalone-build", "--disable-auto-launch"]
        elif bat:
            cmd = ["cmd", "/c", bat]
        else:
            raise ValueError("Couldn't find how to start ComfyUI on this PC (looked in %s)." % COMFY_PORTABLE)
    subprocess.Popen(cmd, cwd=COMFY_PORTABLE, creationflags=flags, env=_quiet_env())
    _comfy_start["t"] = time.time()
    log.info("starting ComfyUI: %s", " ".join(cmd[:6]))
    return "Starting ComfyUI. This takes about a minute."


COMFY_STYLE = {"active": None, "argv": None, "embedded": None, "busy": False, "note": ""}


def _remember_comfy_start(argv, embedded):
    """The options ComfyUI was started with. Only a start the USER did (their own .bat, launcher, ...) becomes the
    baseline every restart is built from; a start Comfy Studio did itself never replaces it, so Normal always gives
    back exactly the user's own setup."""
    if not argv:
        return
    COMFY_STYLE["argv"], COMFY_STYLE["embedded"] = list(argv), embedded
    try:
        st = app_paths.load(DATA)
        ours = st.get("comfy_ours_argv")
        if list(argv) != ours:
            COMFY_STYLE["active"] = CM.style_of(argv)     # the user's own start: read its style from its options
            if st.get("comfy_argv") != list(argv) or st.get("comfy_embedded") != embedded or ours:
                st["comfy_argv"], st["comfy_embedded"] = list(argv), embedded
                st.pop("comfy_ours_argv", None)          # the user started it themselves again
                app_paths.save(DATA, st)
        elif COMFY_STYLE["active"] is None:
            COMFY_STYLE["active"] = CM.style_of(argv)
    except Exception:
        pass


def _launch_comfy(cmd):
    """Start ComfyUI in its own minimised console window (like the user's .bat), and remember it was us."""
    import subprocess
    if "--disable-auto-launch" not in cmd:
        cmd = list(cmd) + ["--disable-auto-launch"]      # started from the app: no browser tab
    # in the background: no console window (its log is in ComfyUI/user/comfyui.log); the green light shows it's up
    subprocess.Popen(cmd, cwd=COMFY_PORTABLE, creationflags=0x08000000 | 0x00000200,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    _comfy_start["t"] = time.time()
    try:
        st = app_paths.load(DATA)
        st["comfy_ours_argv"] = cmd[2:]                  # how ComfyUI will report its own start: [main.py, options]
        app_paths.save(DATA, st)
    except Exception:
        pass


def comfy_start_mode():
    """'auto' (default: lighter start + retry when a job runs out of memory) or 'manual' (the user's own style)."""
    return "manual" if app_paths.load(DATA).get("comfy_start") == "manual" else "auto"


def comfy_manual_style():
    v = app_paths.load(DATA).get("comfy_style")
    return v if v in CM.STYLES else "normal"


def _comfy_local():
    import urllib.parse
    return (urllib.parse.urlsplit(COMFY).hostname or "") in ("127.0.0.1", "localhost", "::1")


def comfy_restart_how():
    """How Comfy Studio can restart ComfyUI in another style here: 'launcher', 'portable' or '' (it can't)."""
    if not _comfy_local():
        return ""
    if os.path.isfile(LAUNCH_PS1):
        return "launcher"
    st = app_paths.load(DATA)
    argv = COMFY_STYLE.get("argv") or st.get("comfy_argv")
    embedded = COMFY_STYLE.get("embedded") if COMFY_STYLE.get("embedded") is not None else st.get("comfy_embedded")
    py = os.path.join(COMFY_PORTABLE, "python_embeded", "python.exe")
    if argv and embedded and os.path.isfile(py) and os.path.isfile(os.path.join(COMFY_ROOT, "main.py")):
        return "portable"
    return ""


def restart_comfy_style(style, wait=True):
    """Restart ComfyUI in a start style, keeping the user's own options. -> True when it is answering again."""
    how = comfy_restart_how()
    if not how:
        raise ValueError("Comfy Studio can't restart this ComfyUI itself (it only can for the portable ComfyUI on "
                         "this PC). Start ComfyUI with --lowvram yourself to save memory.")
    import subprocess
    if how == "launcher":
        prof = CM.LAUNCHER_PROFILE[style]
        if comfy_up():
            switch_comfy_profile(prof)
        else:
            start_comfy(prof)
    else:
        st = app_paths.load(DATA)
        argv = COMFY_STYLE.get("argv") or st.get("comfy_argv")
        py = os.path.join(COMFY_PORTABLE, "python_embeded", "python.exe")
        cmd = CM.start_command(argv, style, py, COMFY_ROOT)
        if comfy_up():
            stop_comfy(force=True)
            for _ in range(30):
                if not comfy_up():
                    break
                time.sleep(1)
            time.sleep(2)
        _launch_comfy(cmd)
        log.info("restarted ComfyUI in %s style: %s", style, " ".join(cmd[3:]))
    COMFY_STYLE["active"] = style
    _oi.update(t=0)
    return _comfy_back(240) if wait else True


def restart_comfy_plain():
    """Restart ComfyUI in the way it runs now (to load new node packs). -> (ok, message).
    1. Comfy Studio can restart it (portable ComfyUI on this PC, or the launcher): stop, then start the same way.
    2. Else ComfyUI-Manager's reboot, checked: ComfyUI must really go away and come back.
    3. Else no pretending: ask the user to close and reopen ComfyUI."""
    if comfy_restart_how():
        try:
            prof = (hardware() or {}).get("profile") or "everyday"
            if comfy_up():
                stop_comfy(force=True)
            _comfy_start["t"] = 0
            start_comfy(prof if prof in PROFILE_NAMES else "everyday")
            _oi["t"] = 0
            return True, "Restarting ComfyUI so it loads the new node packs. This takes about a minute."
        except Exception as e:
            log.info("restart ComfyUI: %s", e)
    try:
        NM.reboot()
    except Exception:
        pass                                   # the connection drops while ComfyUI restarts
    for _ in range(20):                        # did it really go down?
        time.sleep(0.5)
        if not _comfy_port_open(timeout=1):
            _oi["t"] = 0
            return True, "Restarting ComfyUI so it loads the new node packs. This takes about a minute."
    return False, ("Comfy Studio can't restart this ComfyUI by itself. Close ComfyUI (its window, or the ComfyUI app) "
                   "and start it again; Comfy Studio notices when it's back.")


_IMPORT_FAIL = re.compile(r"(?:IMPORT FAILED|Cannot import)\W.*?custom_nodes[\\/]+([^\\/\s:]+)", re.I)


def comfy_import_failures():
    """{custom_nodes folder: ComfyUI's own error line} for node packs ComfyUI couldn't load (from its log)."""
    out = {}
    try:
        raw = comfy("GET", "/internal/logs/raw", timeout=4)
        entries = [_ANSI.sub("", str(e.get("m") or "")) for e in (raw.get("entries") or [])]
    except Exception:
        return out
    for i, m in enumerate(entries):
        g = _IMPORT_FAIL.search(m)
        if g:
            nxt = " ".join(x.strip() for x in entries[i + 1:i + 3] if x.strip())[:300]
            out[g.group(1)] = (m.strip() + (" " + nxt if nxt else ""))[:400]
    return out


def _maybe_memory_retry(job, text):
    """Auto: a job that ran out of graphics memory (or ComfyUI fell over during it) is run again after ComfyUI is
    restarted one style lighter. -> True when a retry was started (the job isn't failed)."""
    if job.get("test_run") or comfy_start_mode() != "auto" or not CM.is_memory_failure(text):
        return False
    if job.get("_mem_tries", 0) >= 2 or COMFY_STYLE.get("busy"):
        return False
    cur = COMFY_STYLE.get("active") or CM.style_of(COMFY_STYLE.get("argv") or [])
    nxt = CM.next_style(cur)
    if not nxt or not comfy_restart_how():
        return False
    job["_mem_tries"] = job.get("_mem_tries", 0) + 1
    job["status"] = "queued"
    job["message"] = ("Ran out of graphics memory. Restarting ComfyUI in %s mode, then trying again "
                      "(about a minute)\u2026" % CM.STYLE_NAMES[nxt].lower())
    COMFY_STYLE["busy"] = True

    def work():
        try:
            t0 = time.time()
            while time.time() - t0 < 1800:       # never restart under another job
                others = [j for j in jobs.values() if j is not job and j.get("status") == "running"]
                if not others:
                    break
                time.sleep(5)
            ok = restart_comfy_style(nxt, wait=True)
            if not ok:
                raise ValueError("ComfyUI didn't come back after the restart.")
            for k in ("prompt_id", "node"):
                job.pop(k, None)
            job.update(progress=0, progress_max=0, error="", status="queued",
                       message="Trying again with ComfyUI in %s mode\u2026" % CM.STYLE_NAMES[nxt].lower())
            job["note"] = ((job.get("note") or "") + " It ran out of graphics memory, so ComfyUI was restarted in %s "
                           "mode and it was made again." % CM.STYLE_NAMES[nxt].lower()).strip()
            with q_cv:
                job_q.append(job["id"])
                q_cv.notify()
        except Exception as e:
            job.update(status="error", error="It ran out of graphics memory, and restarting ComfyUI in a lighter "
                       "mode didn't work: %s" % e, t_done=time.time())
        finally:
            COMFY_STYLE["busy"] = False
    threading.Thread(target=work, daemon=True).start()
    log.info("job %s ran out of memory: retrying in %s style", job.get("id"), nxt)
    return True


# ---------------------------------------------------------------- a run that stopped moving
# 2026-12-18: an H3 edit froze in step 5 of 6 (steps took 9 s; nothing for 5+ minutes; the graphics card "100% busy" at
# 40 W). ComfyUI's own interrupt did nothing (it only checks between steps), and the frozen process took ~3 minutes to
# close after it was killed. Only a ComfyUI restart frees the card, so a stuck run is restarted and made once more.
STALL_MIN = 300          # seconds without a new step before a run counts as stuck ...
STALL_STEPS = 12         # ... or this many times its usual step, whichever is longer (a slow video step is fine)
_STALL = {"restarting": False}


def _stalled(job, st):
    """Seconds since the last step once the run has clearly stopped moving, else None. Only in the middle of the
    steps: loading a model or saving a video has no steps and can take minutes."""
    v, m, now = job.get("progress") or 0, job.get("progress_max") or 0, time.time()
    key = (job.get("node"), v, m)
    old = st.get("key")
    if key != old:
        if old and old[0] == key[0] and old[2] == m and v == old[1] + 1:
            st.setdefault("steps", []).append(now - st["t"])
        st.update(key=key, t=now)
        return None
    if not (1 <= v < m) or not st.get("steps"):
        return None
    steps = sorted(st["steps"])
    quiet = now - st["t"]
    return quiet if quiet > max(STALL_MIN, STALL_STEPS * steps[len(steps) // 2]) else None


def _hard_restart_comfy(wait=360):
    """Close a frozen ComfyUI, wait until it has really gone, start it again. -> '' when it answers again, or why not.
    Caller sets _STALL['restarting'] and COMFY_STYLE['busy'] (so a waiting job doesn't start a second copy)."""
    try:
        stop_comfy(force=True)
    except ValueError as e:              # a frozen process that is already closing says "access denied": keep waiting
        log.info("stuck run: stop ComfyUI: %s", e)
    t0 = time.time()
    while _comfy_port_open(timeout=1) and time.time() - t0 < wait:
        time.sleep(3)
    if _comfy_port_open(timeout=1):
        return ("ComfyUI froze and didn't close. Close the ComfyUI window yourself (or restart the PC), then "
                "press send again.")
    log.info("stuck run: ComfyUI closed after %.0f s, starting it again", time.time() - t0)
    _comfy_start["t"] = 0
    prof = (hardware() or {}).get("profile") or "everyday"
    try:
        start_comfy(prof if prof in PROFILE_NAMES else "everyday")
    except Exception as e:
        return "ComfyUI froze, and Comfy Studio couldn't start it again (%s). Start ComfyUI, then press send again." % e
    _oi["t"] = 0
    return "" if _comfy_back(300) else "ComfyUI froze and didn't come back after a restart. Start it, then press send again."


def _requeue(job, message):
    for k in ("prompt_id", "node"):
        job.pop(k, None)
    job.update(progress=0, progress_max=0, error="", status="queued", message=message)
    with q_cv:
        job_q.append(job["id"])
        q_cv.notify()


def _recover_stalled(job, quiet, again=True):
    """A run stuck for `quiet` seconds: restart ComfyUI and (once) make it again. Cancelled jobs only get the restart."""
    at = "step %d of %d" % (job.get("progress") or 0, job.get("progress_max") or 0)
    stuck = "It got stuck at %s for %d minutes" % (at, max(1, int(quiet // 60)))
    if not _comfy_local():
        job.update(status="error", t_done=time.time(),
                   error="%s. Restart ComfyUI on its computer, then press send again." % stuck)
        return
    retry = again and not job.get("test_run") and job.get("_stall_tries", 0) < 1
    if job.get("status") != "cancelled":
        job["status"] = "queued"
        job["message"] = stuck + ". Restarting ComfyUI%s (a few minutes)…" % (", then trying again" if retry else "")
    if _STALL["restarting"] or COMFY_STYLE.get("busy"):
        if retry:                            # a restart is already on its way: wait for it, then go again
            job["_stall_tries"] = job.get("_stall_tries", 0) + 1
            job["note"] = (job.get("note", "") + " " + stuck + ", so ComfyUI was restarted and it was made again.").strip()
            _requeue(job, job["message"])
        return
    _STALL["restarting"] = COMFY_STYLE["busy"] = True
    if retry:
        job["_stall_tries"] = job.get("_stall_tries", 0) + 1

    def work():
        try:
            err = _hard_restart_comfy()
        except Exception as e:
            log.exception("stuck run: restart")
            err = "ComfyUI froze, and restarting it failed (%s). Start ComfyUI, then press send again." % e
        finally:
            _STALL["restarting"] = COMFY_STYLE["busy"] = False
        if job.get("status") == "cancelled":
            job["message"] = "Cancelled. ComfyUI had frozen, so it was restarted." if not err else "Cancelled. " + err
            return
        if err:
            job.update(status="error", error=stuck + ". " + err, t_done=time.time())
        elif retry:
            job["note"] = (job.get("note", "") + " " + stuck + ", so ComfyUI was restarted and it was made again.").strip()
            _requeue(job, "ComfyUI restarted. Trying again…")
        else:
            job.update(status="error", t_done=time.time(),
                       error=stuck + (" again" if job.get("_stall_tries") else "") + ", so ComfyUI was restarted. Try "
                             "a smaller size, or switch ComfyUI to Low memory, then press send again.")
    threading.Thread(target=work, daemon=True).start()
    log.info("job %s stuck at %s for %.0f s: restarting ComfyUI%s", job.get("id"), at, quiet, " and retrying" if retry else "")


def _watch_cancel(job, pid):
    """Cancel only asks ComfyUI to stop between steps. If it is frozen inside one, nothing happens and every later
    job waits behind it, so: still running and not moving 45 s later -> restart ComfyUI (the job stays cancelled)."""
    def run():
        v0 = (live.get("prompt_id"), live.get("value"), live.get("node"))
        time.sleep(45)
        try:
            still = pid in _queue_prompt_ids(comfy("GET", "/queue", timeout=10).get("queue_running"))
        except Exception:
            return
        if still and (live.get("prompt_id"), live.get("value"), live.get("node")) == v0:
            log.info("cancelled job %s: ComfyUI didn't stop it within 45 s, restarting ComfyUI", job.get("id"))
            job["message"] = "Cancelled. ComfyUI is frozen, so it's being restarted (a few minutes)…"
            _recover_stalled(job, 45, again=False)
    threading.Thread(target=run, daemon=True).start()


# A frozen run no job here is following any more: cancelled and ComfyUI wouldn't close in time, or this app was restarted
# while it ran. Its steps are only reported to the app that sent it, so the graphics card itself is read instead.
# 2026-12-18: such a run held the card for 25 minutes; ComfyUI could only close when the NVIDIA driver reset the card.
LOST_EVERY = 15          # seconds between looks
LOST_CLOSE = 1800        # how long a frozen ComfyUI may take to close (seen: 3 and 25 minutes)


def _gpu_frozen():
    """True when the graphics card says "100% busy" but does nothing: hardly any power, no memory work, nothing moving
    over PCIe. (Model weights being swapped look the same except for PCIe: ~10000 MB/s.) None = can't tell."""
    import subprocess

    def ask(*args):
        return subprocess.run(["nvidia-smi"] + list(args), capture_output=True, text=True, timeout=15,
                              creationflags=0x08000000 if os.name == "nt" else 0).stdout
    try:
        rows = [r for r in ask("--query-gpu=utilization.gpu,utilization.memory,power.draw,power.limit",
                               "--format=csv,noheader,nounits").splitlines() if r.strip()]
        if len(rows) != 1:               # two cards: no telling which one ComfyUI uses
            return None
        busy, mem, watts, limit = (float(x) for x in rows[0].split(","))
        if busy < 95 or mem > 5 or watts > 0.4 * limit:
            return False
        pcie = [r.split() for r in ask("dmon", "-c", "1", "-s", "t").splitlines() if r.strip() and not r.startswith("#")]
        return float(pcie[0][1]) + float(pcie[0][2]) < 500
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        return None                      # no nvidia-smi, or a card that doesn't report one of these


def _lost_prompt(q):
    """The prompt ComfyUI is running that a Comfy Studio sent but no job here is following, else ''."""
    for it in (q or {}).get("queue_running") or []:
        extra = it[3] if isinstance(it, (list, tuple)) and len(it) > 3 and isinstance(it[3], dict) else {}
        if not str(extra.get("client_id") or "").startswith("h3studio-"):
            continue                     # someone else's run (a ComfyUI tab, the phone page): never touched
        pid = str(it[1])
        if not any(pid in (j.get("prompt_id"), j.get("_ext_pid")) and j.get("status") not in ("success", "error", "cancelled")
                   for j in list(jobs.values())):
            return pid
    return ""


def _lost_look(st):
    """One look. st: {"pid", "t"} = the lost run and since when the card has been frozen. -> True if it restarted ComfyUI."""
    if _STALL["restarting"] or COMFY_STYLE.get("busy") or not _comfy_local():
        st.clear()
        return False
    pid = _lost_prompt(comfy_queue())
    if not pid or not _gpu_frozen():
        st.clear()
        return False
    if st.get("pid") != pid:
        st.clear()
        st.update(pid=pid, t=time.time())
    quiet = time.time() - st["t"]
    if quiet < STALL_MIN:
        return False
    st.clear()
    if _STALL["restarting"] or COMFY_STYLE.get("busy"):
        return False
    _STALL["restarting"] = COMFY_STYLE["busy"] = True
    try:
        log.info("lost run %s: the graphics card has been frozen for %.0f s, restarting ComfyUI", pid, quiet)
        err = _hard_restart_comfy(wait=LOST_CLOSE)
        log.info("lost run %s: %s", pid, err or "ComfyUI restarted")
    finally:
        _STALL["restarting"] = COMFY_STYLE["busy"] = False
    return True


def _lost_watch():
    st = {}
    while True:
        time.sleep(LOST_EVERY)
        try:
            _lost_look(st)
        except Exception:
            log.exception("lost run check")
            st.clear()


def _clear_crash_flag():
    """Killing ComfyUI's python makes its run_comfyui.bat write comfy_crashed.flag, and the AI Studio keeper then
    "recovers" ComfyUI about 20 s later (a Stop that undid itself; once that restart died half-way). A deliberate
    stop is not a crash: remove the flag for the next few seconds (the keeper waits 8 s before acting on it)."""
    flag = os.path.join(COMFY_PORTABLE, "comfy_crashed.flag")

    def run():
        for delay in (0.5, 1.5, 2, 2):
            time.sleep(delay)
            try:
                os.remove(flag)
                log.info("removed comfy_crashed.flag after a deliberate stop")
            except OSError:
                pass
    threading.Thread(target=run, daemon=True).start()


def stop_comfy(force=False):
    """Stop the ComfyUI running on this PC (the process listening on its port, with its child processes).
    Refuses while it is generating unless force is set. Only works for a ComfyUI on this PC."""
    import subprocess, urllib.parse
    u = urllib.parse.urlsplit(COMFY)
    if (u.hostname or "") not in ("127.0.0.1", "localhost", "::1"):
        raise ValueError("ComfyUI runs on another computer, so it can't be stopped from here.")
    if not comfy_up():
        return "ComfyUI isn't running."
    if not force:
        try:
            q = comfy("GET", "/queue", timeout=5)
            if (q.get("queue_running") or []) or (q.get("queue_pending") or []):
                raise ValueError("ComfyUI is still generating. Stop anyway?")
        except ValueError:
            raise
        except Exception:
            pass
    port = u.port or 8188
    stop_ps1 = os.path.join(COMFY_PORTABLE, "stop_comfyui.ps1")
    if os.path.isfile(stop_ps1):
        # the launcher's own stop: closes ComfyUI, its console window and the .bat, and clears the lock and crash
        # flag, so nothing (the AI Studio keeper) starts it again
        try:
            r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", stop_ps1, "-Force"],
                               capture_output=True, text=True, timeout=60, creationflags=0x08000000)
            log.info("stop_comfyui.ps1: %s", ((r.stdout or "") + (r.stderr or "")).strip()[-300:])
        except Exception as e:
            log.info("stop_comfyui.ps1 failed: %s", e)
        for _ in range(16):
            if not _comfy_port_open(timeout=1):
                _clear_crash_flag()
                _comfy_start["t"] = 0
                log.info("stopped ComfyUI (stop_comfyui.ps1)")
                return "ComfyUI stopped."
            time.sleep(0.5)
    out = subprocess.run(["netstat", "-ano", "-p", "TCP"], capture_output=True, text=True,
                         creationflags=0x08000000).stdout
    pids = set()
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 5 and parts[3].upper() == "LISTENING" and parts[1].rsplit(":", 1)[-1] == str(port):
            pids.add(parts[4])
    pids.discard(str(os.getpid()))
    if not pids:
        raise ValueError("Couldn't find the ComfyUI process to stop.")
    denied = False
    for pid in pids:
        r = subprocess.run(["taskkill", "/PID", pid, "/T", "/F"], capture_output=True, text=True,
                           creationflags=0x08000000)
        denied = denied or "access is denied" in ((r.stdout or "") + (r.stderr or "")).lower()
    for _ in range(20):                # check it really went (taskkill can fail, e.g. an admin-started ComfyUI)
        if not _comfy_port_open(timeout=1):
            break
        time.sleep(0.5)
    else:
        log.info("stop ComfyUI failed (pid %s)%s", ",".join(sorted(pids)), " access denied" if denied else "")
        if denied:
            raise ValueError("Couldn't stop ComfyUI: it was started as administrator, so Comfy Studio isn't allowed to "
                             "close it. Close its window, or right-click stop_comfyui_admin.bat in the Comfy Studio "
                             "folder and choose Run as administrator.")
        raise ValueError("ComfyUI didn't stop. Close its window yourself, then try again.")
    _clear_crash_flag()
    _comfy_start["t"] = 0
    log.info("stopped ComfyUI (pid %s)", ",".join(sorted(pids)))
    return "ComfyUI stopped."


_wf_test_ids = {}      # upload draft -> its hidden test-run entry


def _card_from_draft(data):
    """The card + graph the upload screen describes (name, family, task, prompt box), not saved yet."""
    d = _wf_drafts.get(data.get("draft") or "")
    if not d:
        raise ValueError("This upload expired. Upload the file again.")
    card, graph = dict(d[0]), d[1]
    card["name"] = (data.get("name") or card.get("name") or "My workflow").strip()[:80]
    card["family"] = (data.get("family") or card.get("family") or "Custom").strip()[:40]
    task = data.get("task") or card.get("task")
    if task in WF.TASKS:
        card["task"] = task
        card["media"] = WF.TASK_MEDIA[task]
    slots = dict(card.get("slots") or {})
    for key in ("prompt", "negative"):
        pick = data.get(key + "_pick")
        if pick == "none":
            slots[key] = []
        elif pick and ":" in pick:
            nid, inp = pick.rsplit(":", 1)      # node ids inside subgraphs contain ":" ("69:49:165")
            n = graph.get(nid)
            if n is not None and inp in (n.get("inputs") or {}):
                slots[key] = [{"node": nid, "input": inp, "title": WF._title(n), "class_type": n.get("class_type"), "label": key}]
    card["slots"] = slots
    if not card.get("description"):
        # a short line for the card, from what the app understood
        found = [k for k in ("prompt", "images", "videos", "audios", "width", "seed", "steps", "length", "loras") if slots.get(k)]
        words = {"prompt": "prompt", "images": "pictures", "videos": "video input", "audios": "audio input",
                 "width": "size", "seed": "seed", "steps": "steps", "length": "length", "loras": "LoRAs"}
        kind = {"t2i": "Text to image", "edit": "Image edit", "t2v": "Text to video", "i2v": "Image to video",
                "r2v": "Reference to video", "v2v": "Video to video", "long": "Long video"}.get(card.get("task"), "Workflow")
        card["description"] = "%s, uploaded. The app controls: %s." % (kind, ", ".join(words[k] for k in found) or "the prompt")
    try:
        card["requires"] = WF.requirements(graph, card, object_info())
    except Exception as e:
        log.info("requirements skipped: %s", e)
    return card, graph


_TEST_PROMPTS = {
    "t2i": "a red apple on a wooden table by a window, soft daylight",
    "edit": "make the sky in the picture a warm sunset orange",
    "t2v": "a slow camera pan across a calm beach at sunset",
    "i2v": "the camera slowly pushes in, gentle natural movement",
    "r2v": "the subject turns slowly and smiles, gentle camera movement",
    "v2v": "keep the scene, make the colours warmer",
    "other": "a red apple on a wooden table by a window, soft daylight",
}


def _test_picture():
    """A plain test picture in the input folder (made once): sky, hills and a sun, so edit and video workflows have
    something to work on."""
    rel = INPUT_SUB + "/_test/test_picture.png"
    full = os.path.join(INPUT, rel.replace("/", os.sep))
    if not os.path.isfile(full):
        from PIL import Image, ImageDraw
        os.makedirs(os.path.dirname(full), exist_ok=True)
        w, h = 768, 1024
        im = Image.new("RGB", (w, h))
        dr = ImageDraw.Draw(im)
        for y in range(h):
            t = y / h
            dr.line([(0, y), (w, y)], fill=(int(120 + 90 * t), int(170 + 40 * t), int(235 - 60 * t)) if t < .62
                    else (int(70 + 40 * t), int(120 + 30 * t), int(60 + 10 * t)))
        dr.ellipse([w * .62, h * .12, w * .82, h * .27], fill=(255, 226, 150))
        dr.polygon([(0, h * .62), (w * .35, h * .48), (w * .7, h * .6), (w, h * .52), (w, h * .66), (0, h * .7)],
                   fill=(88, 128, 82))
        im.save(full)
    return rel


def _test_mask(rel):
    """A painted area in the middle of the test picture (for workflows that repaint an area you choose)."""
    import base64
    from PIL import Image, ImageDraw
    full = os.path.join(INPUT, rel.replace("/", os.sep))
    with Image.open(full) as im:
        w, h = im.size
    m = Image.new("L", (w, h), 0)
    ImageDraw.Draw(m).ellipse([w * .3, h * .3, w * .7, h * .6], fill=255)
    buf = io.BytesIO()
    m.convert("RGB").save(buf, "PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


def _test_request(card):
    """A small, quick Generate request for a test run of this card."""
    task = card.get("task") or "t2i"
    slots = card.get("slots") or {}
    pic = _test_picture()
    need = max(int(card.get("picture_min") or 0), 1 if task in ("edit", "i2v", "r2v") else 0)
    lengths = [x for x in (card.get("lengths") or []) if isinstance(x, (int, float))]
    req = {"mode": "workflow", "workflow_id": card["id"], "prompt": _TEST_PROMPTS.get(task, _TEST_PROMPTS["t2i"]),
           "images": [pic] * need, "random_seed": True, "pe": False, "auto_assist": False, "understanding": False,
           "res": (card.get("resolutions") or [card.get("default_resolution")])[0] if card.get("media") == "video" else card.get("default_resolution"),
           "aspect": "1:1" if card.get("media") != "video" else ((card.get("aspects") or ["16:9"])[0]),
           "seconds": (min(lengths) if lengths else (1 if card.get("media") == "video" else None))}
    if slots.get("width") or slots.get("megapixels") or slots.get("size_combo") or slots.get("aspect_combo"):
        req["width"], req["height"] = 640, 640          # small: a test only has to prove the workflow runs
    if card.get("native_mask") and need:
        req["inpaint_mask"] = _test_mask(pic)
    return req


def plain_test_problem(msg):
    """A test-run problem in plain words, with what to do about it."""
    low = (msg or "").lower()
    if "out of memory" in low or "oom" in low:
        return "Your graphics card ran out of memory with this workflow. It may be too big for this PC."
    if "no node type" in low or "missing" in low and "node" in low:
        return "This workflow needs an add-on that isn't installed. Install it on this screen, then test again. (" + msg[:200] + ")"
    if "not an option comfyui currently lists" in low or ".safetensors" in low:
        return "This workflow uses a model file that isn't on this PC. (" + msg[:220] + ")"
    if "comfyui" in low and ("not running" in low or "refused" in low or "connect" in low):
        return "ComfyUI isn't running. Start it, then test again."
    return msg[:400] or "The test didn't finish."



def pe_clip_available(name):
    """The Prompt Enhancer model to use: the chosen one if it's on this PC, else another Qwen text model you have
    (the enhancer needs one), else None (enhancing is skipped, your own prompt is used)."""
    try:
        have = _clip_names()
    except Exception:
        return name
    if not have or name in have:
        return name
    hit, _how = WF.match_model_file(name, have)
    if hit:
        return hit
    qwen = [n for n in have if re.search(r"qwen[\s_-]?3", n, re.I) and not re.search(r"(?i)minimax|t5|umt5|clip_l|gemma", n)]
    pref = sorted(qwen, key=lambda n: (0 if re.search(r"(?i)(9b|8b|7b)", n) else 1 if re.search(r"(?i)4b", n) else 2, len(n)))
    return pref[0] if pref else None



def lora_family_for(card):
    """Which LoRAs fit this engine (the key Auto-pick uses). Uploaded workflows: from the model files they load
    (krea2_turbo_... -> Krea 2), because their family label is a guess; built-ins: their label first."""
    label = LI.ENGINE_FAMILY.get(card.get("family") or "")
    files = [m.get("value") for m in ((card.get("slots") or {}).get("models") or [])
             if isinstance(m, dict) and isinstance(m.get("value"), str) and (m.get("kind") in (None, "model", "checkpoint", "unet"))]
    from_files = next((k for k in (LI.family_of(f) for f in files) if k), None)
    if card.get("source") == "user":
        return from_files or label or LI.family_of(card.get("family")) or LI.family_of(card.get("name"))
    return label or from_files or LI.family_of(card.get("family")) or LI.family_of(card.get("name"))



def page_build():
    """The version of the page's script the server is handing out now (app.js?v=...). An open window compares it
    with the one it loaded, and refreshes itself after an update."""
    try:
        m = re.search(r"app\.js\?v=([0-9A-Za-z]+)", open(os.path.join(STATIC, "index.html"), encoding="utf-8").read())
        return m.group(1) if m else ""
    except OSError:
        return ""


def sentence_scenes(data):
    """Auto video: every sentence is a scene, unless the person chose One scene for this prompt."""
    return str(data.get("tune_mode") or "auto") != "manual" and data.get("one_scene") is not True


def parse_shots(text, loose=False, by_sentence=False):
    """-> (text before the first scene, [(own seconds or None, what happens)], kind). Reading is done by scenes.py."""
    d = SC.parse(text or "", loose, by_sentence)
    if not d["scenes"]:
        return text, [], ""
    return d["head"], [(x["seconds"], x["text"]) for x in d["scenes"]], d["kind"]


def _fmt_s(x):
    x = round(x, 1)
    return str(int(x)) if x == int(x) else str(x)


MAX_GENERATIONS = 7     # the MiniMax H3 AIO makes at most 1 clip + 6 extensions per video


def plan_shots(shots, head, length, clip, top, safe=None):
    """One shot = one generation: Shot 1 is the first clip, Shot 2 the first extension (continuing from the last
    frame of Shot 1), Shot 3 the next ... Returns (prompt, seconds, seamless?, note, seconds per generation).

    - No length given: each shot is one clip long (the clip length that fits this PC at that size, or the user's
      own Clip length), e.g. 3 shots at 720p on 8 GB = 3 x 3 s.
    - A length given: the shots share it equally (the AIO gives every extension the same length).
    - Shots with their own length ("Shot 1 (3s):"): their average (same reason).
    - More than this PC makes at that size, or more than 13 s per generation: shortened evenly to fit.
    - Under 2 s per shot: too short to be separate generations, so they play in order inside one clip.
    - More than 7 shots: shots 8+ join the 7th generation (the AIO's limit)."""
    n = len(shots)
    if n > MAX_GENERATIONS:
        last = " ".join(body for _, body in shots[MAX_GENERATIONS - 1:])
        shots = shots[:MAX_GENERATIONS - 1] + [(None, last)]
        extra_note = "MiniMax makes at most %d clips per video, so scenes %d-%d were joined into the last one. " % (
            MAX_GENERATIONS, MAX_GENERATIONS, n)
        n = MAX_GENERATIONS
    else:
        extra_note = ""
    own = [d for d, _ in shots]
    if any(own):
        per = sum(d if d else float(clip) for d in own) / n
        why = "the lengths you gave the scenes (evened out: every extension is the same length)"
    elif length and float(length) > 0:
        per = float(length) / n
        why = "your length shared between the scenes"
    else:
        per = float(clip)
        why = "one clip per scene"
    note = extra_note
    if per > 13:
        per = 13.0
        note += "A clip is at most 13 s, so each scene is 13 s. "
    if top and per * n > top:
        per = float(top) / n
        note += "That would be more than this PC makes at this size (%s s), so each scene was shortened to fit. " % _fmt_s(top)
    per = round(per, 1)
    first = ((head.rstrip(" .") + ". ") if head else "")     # who / where / look: the same in every scene
    if per < 2:
        joins = ["At the start, "] + ["Then "] * max(0, n - 2) + (["Finally, "] if n > 1 else [])
        parts = []
        for (d, body), j in zip(shots, joins):
            if j.startswith(("Then", "Finally")):       # "Then she then sits" -> "Then she sits"
                body = re.sub(r"(?i)\bthen\s+", "", body, count=1)
            bb = body[:1].lower() + body[1:] if body[:1].isupper() and not body[1:2].isupper() else body
            parts.append(j + bb)
        total = float(length) if length and float(length) > 0 and not any(own) and not (top and float(length) > top) else round(per * n, 1)
        note += ("%s s is too short to give each of your %d scenes its own clip, so they play one after another "
                 "inside one clip. Give it %s s for one %s s clip per scene." % (
                     _fmt_s(total), n, _fmt_s(n * clip), _fmt_s(clip)))
        return first + " ".join(parts), total, False, note.strip(), 0
    out = []
    for i, (d, body) in enumerate(shots):
        out.append("%s-%ss: %s" % (_fmt_s(i * per), _fmt_s((i + 1) * per), body))
    total = round(per * n, 1)
    note += ("Your %d scenes = %d clips of %s s (%s), %s s in total. Scene 1 is the first clip; each next scene "
             "continues from the last frame of the one before, with no cut." % (n, n, _fmt_s(per), why, _fmt_s(total)))
    if safe and per > safe + 0.4:
        note += (" %s s per generation is more than the %s s that fits safely at this size on this PC, so it may run "
                 "out of memory." % (_fmt_s(per), _fmt_s(safe)))
    return ("Always: " + first if first else "") + " ".join(out), total, True, note, per


def long_clip_choice(card, data):
    """Seconds per clip for an extended MiniMax video: the user's own (Length > Clip length, 1-13 s) or Auto (what
    fits this PC at that size: 5 s, or 3 s where one clip fits only 5 s, e.g. 720p on 8 GB). -> (clip, auto)."""
    eff = SP.effective(card, hardware())
    res = data.get("res") or card.get("default_resolution")
    auto = float((eff.get("clip_by_res") or {}).get(res) or eff.get("clip_seconds") or 5)
    if data.get("_shot_clip"):                     # shots: one generation per shot, each this long
        return float(data["_shot_clip"]), auto
    try:
        user = float(data.get("clip_seconds") or 0)
    except (TypeError, ValueError):
        user = 0.0
    return (max(1.0, min(13.0, round(user, 1))) if user > 0 else auto), auto


def scenes_as_clips(card, res=None):
    """True when this engine can make every scene as its own clip and join them: MiniMax H3 text / image / long video.
    MiniMax H3 Fast can't (its modes make one clip), so its scenes play in order inside that clip."""
    if not card or card.get("media") != "video" or card.get("family") != "MiniMax H3":
        return False
    if card.get("task") == "long":
        return True
    if card.get("task") not in ("t2v", "i2v"):
        return False
    ext = SP.effective(card, hardware()).get("extend") or {}
    return (res if res in (card.get("resolutions") or []) else card.get("default_resolution")) in ext


def nearest_aspect(aspect, options, image=None):
    """The shape a workflow offers that is closest to the one asked for ("2:3" -> "3:4", not the first in its list).
    "match" without a match option: the picture's own shape."""
    if aspect in options:
        return aspect
    ratio = None
    try:
        a, b = [float(x) for x in str(aspect).split(":")]
        ratio = a / b
    except (ValueError, ZeroDivisionError):
        if image:
            try:
                w, h = oriented_size(os.path.join(INPUT, image.replace("/", os.sep)))
                ratio = w / float(h)
            except Exception:
                pass
    best = None
    for o in options:
        try:
            a, b = [float(x) for x in str(o).split(":")]
        except ValueError:
            continue
        d = abs(math.log((a / b) / ratio)) if ratio else 0
        if best is None or d < best[0]:
            best = (d, o)
    return best[1] if best else options[0]


def apply_shots(card, data):
    """MiniMax H3 video: the user's numbered shots are laid out in time (see plan_shots)."""
    if card.get("media") != "video":
        return data, ""
    if not scenes_as_clips(card, data.get("res")):
        # one clip per video here: numbered scenes are told as one story in order ("Scene 1:" labels mean nothing to these)
        head, shots, kind = parse_shots(data.get("prompt") or "")
        if len(shots) < 2 or kind == "time":
            return data, ""
        text = plan_shots(shots, head, 1.0, 1.0, None)[0]
        return dict(data, prompt=text), "This engine makes one clip, so your %d scenes play one after another inside it." % len(shots)
    eff = SP.effective(card, hardware())
    res = data.get("res") or card.get("default_resolution")
    clip, safe = long_clip_choice(card, data)
    top = (eff.get("limits") or {}).get(res)
    try:
        length = float(data.get("seconds") or 0)
    except (TypeError, ValueError):
        length = 0.0
    # "first ... then ... finally" and separate paragraphs only become scenes when the video is long enough to be made
    # in several clips anyway; in one short clip the model follows the order by itself
    one = (eff.get("single") or {}).get(res) or clip
    head, shots, kind = parse_shots(data.get("prompt") or "", loose=card.get("task") == "long" or length > one,
                                    by_sentence=sentence_scenes(data))
    if data.get("one_scene") is True and kind in ("sequence", "paragraphs"):
        return data, ""
    if len(shots) < 2 or kind == "time":       # time marks ("0-3s: ...") are already laid out: used exactly as written
        return data, ""
    text, secs, seamless, note, per = plan_shots(shots, head, length, clip, top, safe)
    data = dict(data, prompt=text, seconds=secs, _shots=min(len(shots), MAX_GENERATIONS) if seamless else 0,
                _shot_clip=per if seamless else None)
    return data, note


_OUTPAINT_RX = re.compile(
    r"\b(out-?paint\w*|un-?crop\w*|zoom(?:ed|ing)?\s+out|pull(?:s|ed|ing)?\s+back|"
    r"(?:extend|expand|widen|enlarge|grow)(?:s|ed|ing)?\s+(?:the\s+)?(?:image|picture|photo|canvas|background|scene|frame|shot|view)|"
    r"(?:wider|bigger|larger)\s+(?:shot|view|angle|frame|canvas|scene)|show(?:s|ing)?\s+more\s+of|"
    r"(?:more|extra)\s+(?:space|room|background|canvas)\s+(?:on|to|at|around))", re.I)


def outpaint_pad(prompt, width, height):
    """Sides and amounts for an outpaint from the user's words: 'left', 'top and bottom', 'all sides' ...;
    '300px', '50%', 'a little' / 'a lot'. Default: 512 px left and right (the ULTRA workflow's own default)."""
    t = (prompt or "").lower()
    sides = set()
    if re.search(r"\b(all (four )?sides|every side|everywhere|all around|around (it|her|him|them)|in every direction|zoom(ed|ing)? out|pull(s|ed|ing)? back)\b", t):
        sides = {"left", "right", "top", "bottom"}
    for s, rx in (("left", r"\bleft\b"), ("right", r"\bright\b"), ("top", r"\b(top|above|up(wards)?|sky|ceiling)\b"),
                  ("bottom", r"\b(bottom|below|down(wards)?|feet|floor|ground)\b")):
        if re.search(rx, t):
            sides.add(s)
    if re.search(r"\b(sides|horizontal(ly)?|wider|widen|landscape|panoram\w*)\b", t):
        sides |= {"left", "right"}
    if re.search(r"\b(vertical(ly)?|taller|portrait)\b", t):
        sides |= {"top", "bottom"}
    if not sides:
        sides = {"left", "right"}
    px = re.search(r"(\d{2,4})\s*(?:px|pixels?)\b", t)
    pc = re.search(r"(\d{1,3})\s*(?:%|percent)", t)
    out = {}
    for s in ("left", "right", "top", "bottom"):
        if s not in sides:
            out[s] = 0
            continue
        dim = (width if s in ("left", "right") else height) or 1024
        if px:
            v = int(px.group(1))
        elif pc:
            v = int(dim * int(pc.group(1)) / 100.0)
        elif re.search(r"\b(a (little|bit)|slightly|a touch)\b", t):
            v = 256
        elif re.search(r"\b(a lot|much|way|far|massively|double)\b", t):
            v = 1024
        else:
            v = 512
        out[s] = max(32, min(4096, int(round(v / 32.0)) * 32))
    return out


OUTPAINT_FILL = ("The outer margins of <Picture 1> are smeared, stretched edge pixels. Replace only those smeared margins with "
                 "the natural continuation of the scene, so the picture becomes a wider view of the same place. Keep the "
                 "sharp centre of <Picture 1> exactly as it is, at the same position and size. Continue the same perspective, "
                 "lighting, colors and textures across the edges. Do not add another copy of any person, do not zoom in and "
                 "do not reframe.")


def outpaint_prompt(user_prompt, base=None):
    """The outpaint model must get the workflow's own fill instruction, never 'zoom out ...' (tested 2026-11-16: it
    redrew the whole scene, giant, into the margins). Whatever else the user wrote becomes 'In the new area: ...'."""
    t = _OUTPAINT_RX.sub(" ", user_prompt or "")
    t = re.sub(r"\b(\d{2,4}\s*(px|pixels?)|\d{1,3}\s*(%|percent)|by|on|to|the|both|all( four)?|sides?|left|right|top|bottom|"
               r"above|below|horizontal(ly)?|vertical(ly)?|a (little|bit|lot)|slightly|much|more|of|around (her|him|them|it)|"
               r"picture|image|canvas|frame|photo)\b", " ", t, flags=re.I)
    t = re.sub(r"\d{1,3}\s*(%|percent)", " ", t, flags=re.I)
    t = re.sub(r"\s*,\s*(,\s*)+", ", ", re.sub(r"\s+", " ", t)).strip(" .,;:-")
    for _ in range(3):      # leftover joining words at the start: "and , add blue sky" -> "blue sky"
        t = re.sub(r"^(?:(?:with|and|add|adding|plus)\b|,)[\s,]*", "", t, flags=re.I).strip(" .,;:-")
    fill = base or OUTPAINT_FILL
    if len(t.split()) >= 2:
        fill = fill.rstrip(" .") + ". In the new area: " + t.rstrip(".") + "."
    return fill


def make_outpaint_canvas(src_rel, pad):
    """Widen Picture 1 by `pad` px per side with stretched edge pixels (real colours in the margins for the model to
    continue) and return (canvas file under ComfyUI's input folder, painted-area mask as a PNG data URL: white = the
    new margins, reaching 24 px into the old edge so the join is redrawn smoothly)."""
    import base64
    import numpy as np
    from PIL import Image, ImageFilter, ImageOps
    with Image.open(os.path.join(INPUT, src_rel.replace("/", os.sep))) as im:
        src = np.asarray(ImageOps.exif_transpose(im).convert("RGB"))
    l, r, t, b = (int(pad.get(k) or 0) for k in ("left", "right", "top", "bottom"))
    canvas = np.pad(src, ((t, b), (l, r), (0, 0)), mode="edge")
    h, w = canvas.shape[:2]
    m = np.zeros((h, w), np.uint8)
    m[:, :] = 255
    ov = 24
    y0, y1 = t + (ov if t else 0), t + src.shape[0] - (ov if b else 0)
    x0, x1 = l + (ov if l else 0), l + src.shape[1] - (ov if r else 0)
    m[y0:y1, x0:x1] = 0
    mask = Image.fromarray(m).filter(ImageFilter.GaussianBlur(8))
    folder = os.path.join(INPUT, "ComfyStudio", "_outpaint")
    os.makedirs(folder, exist_ok=True)
    name = "%s_canvas.png" % uuid.uuid4().hex[:12]
    Image.fromarray(canvas).save(os.path.join(folder, name))
    buf = io.BytesIO()
    mask.save(buf, "PNG")
    return "ComfyStudio/_outpaint/" + name, "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode(), (w, h)


OUTPAINT_INPAINT_PROMPT = ("The streaky stripes around the photo are not part of the scene: paint over every one of them so none "
                           "remain. Show a wider view of the same place, continuing its ground, plants, walls, buildings and sky "
                           "outwards in the same light and perspective{extra}. Keep the photo in the middle exactly as it is.")


def route_family(wid, card, graph, data):
    """A workflow family with separate edit / inpaint / outpaint engines (MiniMax H3 Image ULTRA ...) works as one:
    an edit with a painted area runs on the family's inpaint engine, one that asks to extend the picture on its
    outpaint engine (sides and amount read from the prompt), anything else on its edit engine. Model picks carry
    over by slot name."""
    fam = card.get("family") or ""
    if card.get("media") != "image" or card.get("task") != "edit" or not fam or fam in ("Custom", "MiniMax H3"):
        return wid, card, graph, data, ""
    sibs = [c for c in WF.list_cards() if (c.get("family") or "") == fam and c.get("task") == "edit"]
    by = lambda rx: next((c for c in sibs if re.search(rx, c.get("name") or "", re.I)), None)
    inp, outp = by(r"inpaint"), by(r"outpaint")
    edit = next((c for c in sibs if not re.search(r"inpaint|outpaint", c.get("name") or "", re.I)), None)
    prompt = data.get("prompt") or ""
    target, note = None, ""
    if data.get("inpaint_mask") and inp and edit and card.get("id") != inp.get("id") \
            and edit_intent(prompt) == "change":
        # changing what's already there (a new colour, material, style): the edit engine with the app's own cut-out,
        # lock and paste-back keeps the original's shapes and detail; a fill / inpaint model redraws the whole area
        # (tested 2026-11-20: Krea 2 Paint replaced a desk and ignored "make the fabric red")
        target, note = None, "Painted area: a change to what's there, so it's made with %s (keeps the picture's own " \
                             "shapes). Pick %s yourself to redraw the area instead." % (edit.get("name"), inp.get("name"))
        return wid, card, graph, data, note
    if data.get("inpaint_mask") and inp:
        target, note = inp, "Painted area: made with %s." % inp.get("name")
    elif outp and _OUTPAINT_RX.search(prompt) and not data.get("inpaint_mask"):
        target = outp
        w, h = None, None
        try:
            from PIL import Image as _Im
            with _Im.open(os.path.join(INPUT, (data.get("images") or [""])[0].replace("/", os.sep))) as im:
                w, h = im.size
        except Exception:
            pass
        pad = outpaint_pad(prompt, w, h)
        if inp and (data.get("images") or []):
            # tested 2026-11-16: the ULTRA Outpaint section's noise mask is ignored by MiniMax H3 (it drew a giant
            # copy of the person, or left the margins gray); its Inpaint section locks the rest of the picture, so an
            # outpaint is made there: the widened, edge-stretched picture with the new margins painted
            canvas, mask_url, size = make_outpaint_canvas(data["images"][0], pad)
            extra = re.sub(r"^In the new area:\s*", "", (outpaint_prompt(prompt).split(". In the new area: ", 1) + [""])[1]).strip(" .")
            target = inp
            data = dict(data, images=[canvas] + list((data.get("images") or [])[1:]), inpaint_mask=mask_url,
                        inpaint_explicit=True, inpaint_areas=[], pe=False, size_auto=True, width=size[0], height=size[1],
                        auto_assist=False, image_roles=[],
                        prompt=OUTPAINT_INPAINT_PROMPT.format(extra=(": " + extra) if extra else ""))
            note = "Extending the picture (%s) with %s." % (", ".join("%s %d px" % (k, v) for k, v in pad.items() if v),
                                                             inp.get("name"))
            tcard, tgraph = WF.get(target["id"])
            src = {str(i): (m.get("label") or "") for i, m in enumerate((card.get("slots") or {}).get("models") or [])}
            dst = {(m.get("label") or ""): str(i) for i, m in enumerate((tcard.get("slots") or {}).get("models") or [])}
            models = {dst[src[str(k)]]: v for k, v in (data.get("models") or {}).items() if src.get(str(k)) in dst}
            data = dict(data, workflow_id=target["id"], models=models, overrides=None)
            return target["id"], tcard, tgraph, data, note
        try:
            _tc, _tg = WF.get(outp["id"])
            _ps = ((_tc.get("slots") or {}).get("prompt") or [{}])[0]
            base = _tg[str(_ps["node"])]["inputs"][_ps["input"]] if _ps else None
        except Exception:
            base = None
        # the workflow's own fill instruction (+ what to put in the new area); Enhance would rewrite it, so it's off
        data = dict(data, _outpaint_pad=pad, prompt=outpaint_prompt(prompt, base if isinstance(base, str) else None), pe=False)
        note = "Extending the picture with %s: %s." % (outp.get("name"), ", ".join(
            "%s %d px" % (k, v) for k, v in pad.items() if v))
    elif edit and re.search(r"inpaint|outpaint", card.get("name") or "", re.I):
        target = edit            # the inpaint / outpaint engine picked by hand, but nothing to inpaint / extend
    if not target or target.get("id") == card.get("id"):
        return wid, card, graph, data, note if target else ""
    tcard, tgraph = WF.get(target["id"])
    src = {str(i): (m.get("label") or "") for i, m in enumerate((card.get("slots") or {}).get("models") or [])}
    dst = {(m.get("label") or ""): str(i) for i, m in enumerate((tcard.get("slots") or {}).get("models") or [])}
    models = {dst[src[str(k)]]: v for k, v in (data.get("models") or {}).items() if src.get(str(k)) in dst}
    data = dict(data, workflow_id=target["id"], models=models, overrides=None)
    return target["id"], tcard, tgraph, data, note


def route_extended(wid, card, graph, data):
    """Text / Image to video asked for more seconds than one clip can do at that size on this PC: make it as an
    extended video instead (the matching Long workflow: short clips at the same size, each continuing from the
    last), so 720p (1080p on big cards) keeps its quality. Model picks carry over by slot name."""
    if card.get("family") != "MiniMax H3" or card.get("media") != "video" or card.get("task") not in ("t2v", "i2v"):
        return wid, card, graph, data, ""
    eff = SP.effective(card, hardware())
    single, ext = eff.get("single") or {}, eff.get("extend") or {}
    res = data.get("res") or card.get("default_resolution")
    try:
        secs = float(data.get("seconds") or 0)
    except (TypeError, ValueError):
        return wid, card, graph, data, ""
    shots = int(data.get("_shots") or 0)
    # Length > Clip length set shorter than the video: the user asked for it in pieces, even when one clip would fit
    try:
        uclip = float(data.get("clip_seconds") or 0)
    except (TypeError, ValueError):
        uclip = 0.0
    split = uclip > 0 and secs > uclip + 0.05
    if not secs or (secs <= single.get(res, 0) and shots < 2 and not split) or res not in ext:
        return wid, card, graph, data, ""
    long_id = "h3_long_i2v" if card["task"] == "i2v" else "h3_long_t2v"
    try:
        lcard, lgraph = WF.get(long_id)
    except Exception:
        return wid, card, graph, data, ""
    # model picks: same slot label -> the long workflow's index
    src = {str(i): (m.get("label") or "") for i, m in enumerate((card.get("slots") or {}).get("models") or [])}
    dst = {(m.get("label") or ""): str(i) for i, m in enumerate((lcard.get("slots") or {}).get("models") or [])}
    models = {}
    for k, v in (data.get("models") or {}).items():
        if src.get(str(k)) in dst:
            models[dst[src[str(k)]]] = v
    data = dict(data, workflow_id=long_id, models=models, overrides=None)
    clip = uclip if uclip > 0 else (eff.get("clip_seconds") or 5)
    n = int(-(-secs // clip))
    if split and secs <= single.get(res, 0):
        note = ("Made in %d clips of about %s s (your Clip length) at %s, each continuing from the last."
                % (n, _fmt_s(clip), res))
    else:
        note = ("One %s clip on this PC is at most %s s, so this was made as an extended video: %d clips of about %s s "
                "at %s, each continuing from the last." % (res, single.get(res, 0) or "under 5", n, _fmt_s(clip), res))
    return long_id, lcard, lgraph, data, note


# MiniMax H3 video, Automatic only: Speed = normal (the workflow as it is) / quick / safe. The screen's copy of these
# words is in static/app.js (VIDEO_SPEED); keep both in step.
VIDEO_SPEEDS = ("normal", "quick", "safe")
SAFE_DRAW = "576p"                 # Safe never draws above this; bigger sizes are reached with the RTX upscaler
_SAFE_MP = {"720p": 0.9, "768p": 1.0, "832p": 1.2, "1080p": 2.0}


def video_speed(card, data):
    """The Speed asked for, or "normal": only for MiniMax H3 video in Automatic."""
    sp = str(data.get("video_speed") or "normal").lower()
    if sp not in VIDEO_SPEEDS or card.get("family") != "MiniMax H3" or card.get("media") != "video" \
            or (data.get("tune_mode") or "") == "manual":
        return "normal"
    return sp


def route_quick(wid, card, graph, data):
    """Speed Quick: Text / Image / References to video run as the matching H3 Fast workflow (drawn at half size,
    then H3's latent upscaler redraws it at full size). Model picks carry over by slot name."""
    if video_speed(card, data) != "quick":
        return wid, card, graph, data, ""
    cid = str(card.get("id") or "")
    if cid.startswith("h3_fast_"):
        return wid, card, graph, data, ""
    if cid not in ("h3_t2v", "h3_i2v", "h3_r2v"):
        return wid, card, graph, data, "Quick only changes single clips, so this was made as Normal."
    res = data.get("res") or card.get("default_resolution")
    try:
        qcard, qgraph = WF.get(cid.replace("h3_", "h3_fast_", 1))
    except Exception:
        return wid, card, graph, data, "Quick isn't installed here, so this was made as Normal."
    if res not in (qcard.get("resolutions") or []):
        return wid, card, graph, data, "Quick works from %s up; %s is already quick, so this was made as Normal." % (
            (qcard.get("resolutions") or ["720p"])[0], res)
    src = {str(i): (m.get("label") or "") for i, m in enumerate((card.get("slots") or {}).get("models") or [])}
    dst = {(m.get("label") or ""): str(i) for i, m in enumerate((qcard.get("slots") or {}).get("models") or [])}
    models = {dst[src[str(k)]]: v for k, v in (data.get("models") or {}).items() if src.get(str(k)) in dst}
    data = dict(data, workflow_id=qcard["id"], models=models, overrides=None)
    return qcard["id"], qcard, qgraph, data, "Quick: drawn at half size, then redrawn at %s by H3's upscaler." % res


def apply_safe(card, g, data, res, aspect, images, notes):
    """Speed Safe on a filled MiniMax H3 video graph: drawn at most at 576p, no Spectrum (it keeps every step in RAM),
    the finished clip decoded in tiles, and a single clip upscaled back to the asked size with RTX Video Super
    Resolution. Returns the size actually drawn."""
    if video_speed(card, data) != "safe":
        return res
    aio = next((k for k, v in g.items() if v.get("class_type") == "MiniMaxH3AIO"), None)
    speed = next((k for k, v in g.items() if v.get("class_type") == "MiniMaxH3AIOSpeed"), None)
    if not aio:
        return res
    ins = g[aio]["inputs"]
    if str(ins.get("mode") or "").startswith("Fast "):        # Safe draws once, at its own size
        ins["mode"] = {"Fast Image to Video": "Image to Video / First-Last Frame"}.get(ins["mode"], ins["mode"][5:])
    drawn = res
    if res in _SAFE_MP:
        drawn = SAFE_DRAW
        ins["resolution"] = WF.AIO_RES[SAFE_DRAW]
    if speed:
        g[speed]["inputs"]["spectrum"] = False
        oi = object_info()
        accepts = {k for part in ((oi.get("MiniMaxH3AIOSpeed") or {}).get("input") or {}).values() for k in part}
        if "tiled_decode" in accepts:
            g[speed]["inputs"]["tiled_decode"] = True
    said = "Safe: drawn at %s with Spectrum off" % drawn
    save = next((k for k, v in g.items() if v.get("class_type") == "SaveVideo"
                 and (v.get("inputs") or {}).get("video") == [aio, 0]), None)
    if drawn != res and save and card.get("task") != "long":
        if "RTXVideoSuperResolution" in object_info():
            if aspect == "match" and images and picture_size(images[0]):
                pw, ph = picture_size(images[0])
                ratio = pw / float(ph)
            else:
                ratio = {"16:9": 16 / 9.0, "9:16": 9 / 16.0, "1:1": 1.0, "4:3": 4 / 3.0, "3:4": 3 / 4.0}.get(aspect, 16 / 9.0)
            px = _SAFE_MP[res] * 1024 * 1024
            tw = max(64, int(round(math.sqrt(px * ratio) / 32)) * 32)
            th = max(64, int(round(math.sqrt(px / ratio) / 32)) * 32)
            g["safe_parts"] = {"class_type": "GetVideoComponents", "inputs": {"video": [aio, 0]}}
            g["safe_up"] = {"class_type": "RTXVideoSuperResolution", "inputs": {
                "images": ["safe_parts", 0], "resize_type": "target dimensions",
                "resize_type.width": tw, "resize_type.height": th, "quality": "ULTRA"}}
            g["safe_video"] = {"class_type": "CreateVideo", "inputs": {
                "images": ["safe_up", 0], "audio": ["safe_parts", 1], "fps": ["safe_parts", 2]}}
            g[save]["inputs"]["video"] = ["safe_video", 0]
            said += ", then upscaled to %s with RTX Video Super Resolution" % res
        else:
            said += " (RTX Video Super Resolution isn't installed, so it stays %s)" % drawn
    elif drawn != res:
        said += " (long videos aren't upscaled)"
    notes.append(said + ".")
    return drawn


def family_sampler_hints(card):
    """steps / cfg / sampler / scheduler / denoise of the built-in engine of the same model family (used when an
    uploaded workflow lost the connection to its own settings)."""
    fam = str((card or {}).get("family") or "").lower().strip()
    if not fam:
        return {}
    same = lambda f: bool(f) and (f.startswith(fam) or fam.startswith(f))       # "Krea" ~ "Krea 2"
    cands = [c for c in WF.list_cards() if not str(c.get("id", "")).startswith("wf_")
             and same(str(c.get("family") or "").lower().strip())]
    cands.sort(key=lambda c: c.get("task") != (card or {}).get("task"))      # same task first (edit for an edit)
    for c in cands:
        try:
            _c, g = WF.get(c["id"])
        except Exception:
            continue
        for n in g.values():
            if n.get("class_type") in ("KSampler", "KSamplerAdvanced"):
                return {k: v for k, v in (n.get("inputs") or {}).items()
                        if k in ("steps", "cfg", "sampler_name", "scheduler", "denoise") and not isinstance(v, list)}
    return {}


def auto_words(data):
    """Automatic reads everyday words, slang and typos and fills in what a basic prompt leaves out. Manual never does."""
    return str(data.get("tune_mode") or "auto") != "manual" and not CRAFT.hands_off(data.get("prompt") or "")


def enhance_writes(data, card=None):
    """Automatic with Enhance on: the Prompt Enhancer (a language model) writes the prompt, so the Prompt Enricher (words.py,
    plain.py, craft.py, assist.py) keeps out of what it reads and of what it wrote: the two would clash. The enriched prompt
    is still built, for when the enhancer can't run. Manual has no enricher. __enhanceWrites in app.js says the same."""
    return bool(data.get("pe") and data.get("auto_assist") is not False and data.get("tune_mode") != "manual"
                and not data.get("inpaint_mask") and (card or {}).get("enhance", True) is not False)


def enricher_took_over(job):
    """The enhancer couldn't write it: the notes say whose prompt was used instead."""
    for k in ("message", "note"):
        job[k] = re.sub(r"your (?:own|original) prompt was used|using your original prompt",
                        lambda m: "the Prompt Enricher was used" if "was" in m.group(0) else "using the Prompt Enricher", str(job.get(k) or ""))


def ref_mode_matters(card):
    """Does Edit Picture 1 / Reference change anything for this workflow? It only works through the notes assist.py writes,
    so not for the engines without them, the character swap (its pictures have fixed jobs) or Ideogram (Edit type)."""
    return bool(card.get("media") == "image" and card.get("task") == "edit" and card.get("assist", True) is not False
                and card.get("edit_kind") != "char_swap" and not IDEO.fits(card))


def krea_new_place(card, data, n_images):
    """Krea 2 Edit, one photo, somebody somewhere new: the Identity LoRA with the old room not laid under the picture."""
    if (card.get("edit_kind") != "krea_edit" or n_images != 1 or not auto_words(data) or data.get("inpaint_mask")
            or data.get("edit_intent") not in ("restage", "action", "face", "general", "newplace")):
        return
    spot = SMART.new_place(data.get("prompt") or "")
    if not spot or spot["thing"]:
        if data["edit_intent"] == "newplace":
            data["edit_intent"] = "restage"
        return
    data["edit_intent"] = "newplace"
    models = data["models"] = dict(data.get("models") or {})
    if "general_edit_v2" in str(models.get("1") or "").lower():        # a person is restaged by the Identity LoRA
        have = combo_list(object_info(), "LoraLoaderModelOnly", "lora_name")
        want = re.sub(r"general(?=_edit_v2)", "identity", models["1"], flags=re.I)
        models["1"] = want if want in have else models["1"]


def smart_edit_plan(data, intent, n_images, painted):
    """Ideogram 4.6 in Automatic: how Smart Edit reads this request, or None when the words go out as they are."""
    intent = intent or ASSIST.swap_intent(data.get("prompt") or "", n_images)
    if intent in ("head_swap", "face_swap", "body_swap", "restore"):
        return None
    typed = (data.get("prompt") or "").strip()
    text = typed if data.get("understanding") is False else UND.apply_words(typed, DATA, data.get("workflow_id") or "")
    # sentences you always add, or a LoRA's own words, have to be in what's sent: Smart Edit would drop them
    if UND.apply_extra(text, DATA, data.get("workflow_id") or "") != text or lora_trigger_prompt(text, data.get("loras")) != text:
        return None
    try:
        e = SMART.engine(object_info(), COMFY_ROOT)
        plan = SMART.read(IDEO.names(text) if n_images > 1 else text, n_images, e, painted, stay=data.get("edit_type") == "precise")
    except Exception:
        log.exception("smart edit")
        return None
    log.info("smart edit: %s (%s)", plan["how"] or "your own words", plan["why"])
    return plan if plan["how"] else None


def submit_workflow_job(data):
    wid = data.get("workflow_id") or ""
    card, graph = WF.get(wid)
    ext_note = shot_note = fam_note = ""
    try:
        wid, card, graph, data, fam_note = route_family(wid, card, graph, data)
    except Exception as e:
        log.info("family routing skipped: %s", e)
    try:
        data, shot_note = apply_shots(card, data)
    except Exception as e:
        log.info("shot marks skipped: %s", e)
    try:
        wid, card, graph, data, ext_note = route_extended(wid, card, graph, data)
    except Exception as e:
        log.info("extended-video routing skipped: %s", e)
    quick_note = ""
    try:
        wid, card, graph, data, quick_note = route_quick(wid, card, graph, data)
    except Exception as e:
        log.info("quick video routing skipped: %s", e)
    if shot_note:
        ext_note = shot_note
    if fam_note:
        ext_note = (fam_note + " " + ext_note).strip()
    if quick_note:
        ext_note = (ext_note + " " + quick_note).strip()
    slots = card.get("slots") or {}
    prompt = (data.get("prompt") or "").strip()
    if prompt and data.get("understanding") is not False:
        prompt = UND.apply_words(prompt, DATA, data.get("workflow_id") or "")   # the user's own words
        if auto_words(data):
            prompt = WORDS.plain_english(prompt)
    if slots.get("prompt") and not prompt:
        raise ValueError("Enter a prompt.")
    # Krea 2 Edit: "... Do not change/remove/replace: X, Y" -> the edit part + "Keep X and Y exactly as they are",
    # and (when the Krea2 NAG add-on is installed) NAG pushes the picture away from X / Y being changed or removed
    nag_items, nag_verbs = [], []
    if prompt and (card.get("edit_kind") == "krea_edit" or WF.is_krea_edit(graph)):
        edit_part, nag_items, nag_verbs = WF.split_do_not(prompt)
        if nag_items:
            prompt = (edit_part.rstrip(" .") + ". " + WF.keep_sentence(nag_items)).strip()
    images = [str(x).replace("\\", "/") for x in (data.get("images") or []) if str(x).strip()]
    need = int(card.get("picture_min", len(slots.get("images") or [])) or 0)
    most = int(card.get("picture_max", need) or 0) or len(slots.get("images") or [])
    if need and len(images) < need:
        raise ValueError("This workflow needs %d picture%s. Add %s with + first." % (
            need, "" if need == 1 else "s", "it" if need == 1 else "them"))
    images = images[:most]
    data = dict(data, edit_type=IDEO.edit_type(card, data), ref_mode=bool(data.get("ref_mode")) and (card.get("media") != "image" or ref_mode_matters(card)))
    if data["edit_type"] == "multi" and len(images) < 2:
        raise ValueError("Multi-reference edit needs 2 pictures. Add another with +, or set Edit type to Auto.")
    if data["edit_type"] == "precise" and len(images) > 1:
        images, ext_note = images[:1], (ext_note + " Precise image edit uses Picture 1 only.").strip()
    krea_new_place(card, data, len(images))
    # video / audio inputs (a video to edit, a driving video, a voice clip): uploaded into the app's input folder
    media_in = {}
    for key, word, cnt in (("videos", "video", "video_min"), ("audios", "audio clip", "audio_min")):
        files = [str(x).replace("\\", "/") for x in (data.get(key) or []) if str(x).strip()]
        n_need = int(card.get(cnt) or 0)
        if n_need and len(files) < n_need:
            raise ValueError("This workflow needs %d %s%s. Add %s with + first." % (
                n_need, word, "" if n_need == 1 else "s", "it" if n_need == 1 else "them"))
        for name in files:
            full = os.path.abspath(os.path.join(INPUT, name.replace("/", os.sep)))
            if not (full.startswith(os.path.abspath(INPUT) + os.sep) and os.path.isfile(full)):
                raise ValueError("%s %s was not found. Add it again." % (word.capitalize(), name))
        media_in[key] = files[:len(slots.get(key) or [])]
    hw = hardware()
    card = apply_effective(card, hw)
    needs = card.get("needs") or {}
    verdict = fit_verdict(card, hw)
    manual = (data.get("tune_mode") or "") == "manual"
    if verdict["fit"] == "no" and not manual:
        alt = card.get("alternative") or ""
        raise NeedsAction(verdict["reason"] + (" Try %s instead." % alt if alt else ""), "hardware", alternative=alt)
    # "ComfyUI modes" are this PC's own launcher (launch flags per mode). Without that launcher there is no mode to
    # switch to, and the engines run fine on a normally started ComfyUI, so the check only applies where it can be met.
    if (needs.get("profile") and hw.get("profile") and hw["profile"] != needs["profile"] and hw.get("can_switch")):
        raise NeedsAction("%s needs ComfyUI in %s, but it's running in %s." % (
            card.get("name") or "This workflow", PROFILE_NAMES.get(needs["profile"], needs["profile"]),
            PROFILE_NAMES.get(hw["profile"], hw["profile"])), "profile", profile=needs["profile"], can_switch=hw.get("can_switch"))
    for name in images:
        full = os.path.abspath(os.path.join(INPUT, name.replace("/", os.sep)))
        if not (full.startswith(os.path.abspath(INPUT) + os.sep) and os.path.isfile(full)):
            raise ValueError("Image %s was not found. Upload it again." % name)
        bake_orientation_file(full)
    inpaint = None
    orig_images = list(images)
    # a plain turn of the person ("turn her side profile left", "show him from behind"): outline that person and lock
    # every other pixel (the inpaint path below), so their size, place, the framing and everyone around them can't change
    lock_note = ""
    if (not data.get("inpaint_mask") and images and card.get("edit_kind") == "krea_edit" and card.get("media") == "image"
            and (data.get("person_lock") is True or person_lock_on())):
        try:
            mask_url, lock_note = person_lock_mask(images[0], data.get("prompt") or "")
            if mask_url:
                data["inpaint_mask"] = mask_url
        except Exception as e:
            log.info("person lock skipped: %s", e)
            lock_note = ""
    native = card.get("native_mask")
    native_set = None
    if data.get("inpaint_mask") and native and images:
        # the workflow inpaints by itself: give it the mask in the form it reads, keep the whole picture
        nid = uuid.uuid4().hex[:12]
        rel = native_mask_prepare(nid, images[0], data["inpaint_mask"], native["kind"])
        if native["kind"] == "alpha":
            images[0] = rel
        else:
            native_set = (native["node"], rel)
        inpaint = {"native": native["kind"]}
        prompt = area_refs(prompt, data.get("inpaint_areas"))
    elif native and card.get("media") == "image" and not data.get("inpaint_mask"):
        raise ValueError("This workflow repaints an area you choose. Tap Inpaint, paint where to change, then send.")
    if data.get("inpaint_mask") and card.get("media") == "image" and images and not inpaint:
        pre_id = uuid.uuid4().hex[:12]
        # Krea 2 Edit gets NO magenta outline: its sampler mask (only the painted area is redrawn), the clean picture as
        # its reference and the paste-back already keep the edit inside the area, and it reproduced the outline as
        # faint pink lines from its grounded encoder (2026-11-16, side-profile turn). Other engines still need it.
        crop_rel, inpaint = inpaint_prepare(pre_id, images[0], data["inpaint_mask"], areas=data.get("inpaint_areas"),
                                            numbers=False, explicit=bool(data.get("inpaint_explicit")),
                                            mark=card.get("edit_kind") != "krea_edit" and card.get("mark_area") is not False)
        images[0] = crop_rel
        intent = edit_intent(prompt)
        inpaint["intent"] = intent
        prompt = area_refs(prompt, inpaint.get("areas") or data.get("inpaint_areas"), inpaint_frame(inpaint), inpaint.get("marked"), False)
        if prompt and inpaint.get("marked") and card.get("edit_kind") == "krea_edit":
            # Krea 2 Edit was trained on one plain instruction sentence: keep it short (long rule lists dilute it)
            prompt = (prompt.strip().rstrip(" .") + ", only inside the magenta-outlined area. Keep everything else "
                      "exactly the same, and leave no magenta lines.")
        elif prompt and inpaint.get("marked"):
            prompt = inpaint_instruction(prompt, inpaint.get("areas") or [], False, intent).replace("<Picture 1>", "the picture")
        elif prompt:
            prompt = (prompt.rstrip(" .") + ". Keep the framing, lighting, colours and edges of the picture the same "
                      "so the change blends in seamlessly.")
    pe_keep_tail = []      # sentences that must survive the Prompt Enhancer's rewrite (added back after it)
    if lock_note and inpaint and inpaint.get("marked") and card.get("edit_kind") == "krea_edit":
        # the automatic person lock lets Enhance spell the turn out; its area sentence is put back after the rewrite
        pe_keep_tail.append("Only change the person inside the magenta-outlined area; keep everything else exactly the "
                            "same, and leave no magenta lines.")
    if prompt and card.get("edit_kind") == "krea_edit" and guard_on(data, "keep_face", len(images or [])) \
            and "facial identity" not in prompt.lower():
        # the Krea 2 Edit notes' own fix for faces drifting generic
        prompt = prompt.strip().rstrip(" .") + ". Preserve the exact facial identity."
        pe_keep_tail.append("Preserve the exact facial identity.")
    # keep the subject's clothing when the edit isn't about clothing (on unless the user switched it off)
    keep_cloth = guard_on(data, "keep_clothing", len(images or [])) and card.get("edit_kind") != "anypaint" and card.get("media") == "image" \
        and ASSIST.swap_intent(data.get("prompt") or "", len(images or [])) not in ("body_swap", "subject_into_environment", "clothing_transfer")
    if prompt and keep_cloth:
        style = "plain" if (card.get("edit_kind") == "krea_edit" or card.get("prompt_style") == "plain") else ""
        prompt, _cg = CG.apply(prompt, data.get("prompt") or "", "edit" if images else "t2i", style,
                               undressed=pic_undressed(data.get("images")))
    # an edit that names one garment changes only that one (the others stay as they are)
    if (prompt and images and card.get("media") == "image" and guard_on(data, "only_garment", len(images))
            and card.get("edit_kind") != "anypaint" and ASSIST.swap_intent(data.get("prompt") or "", len(images)) not in ("body_swap", "subject_into_environment", "clothing_transfer", "head_swap", "face_swap")):
        gstyle = "plain" if (card.get("edit_kind") == "krea_edit" or card.get("prompt_style") == "plain") else ""
        prompt, _og = CG.apply_only_garment(prompt, data.get("prompt") or "", "edit", gstyle)
    # a removal changes only what it names
    if prompt and images and card.get("media") == "image" and card.get("edit_kind") != "anypaint" \
            and guard_on(data, "only_target", len(images)):
        rstyle = "plain" if (card.get("edit_kind") == "krea_edit" or card.get("prompt_style") == "plain") else ""
        prompt, _rg = CG.apply_removal(prompt, data.get("prompt") or "", "edit", rstyle)
    # a full mask / helmet the prompt adds hides the hair (models tend to leave hair poking out around it)
    if prompt and card.get("media") == "image" and card.get("edit_kind") != "anypaint":
        hstyle = "plain" if (card.get("edit_kind") == "krea_edit" or card.get("prompt_style") == "plain") else ""
        prompt, _hg = CG.apply_headgear(prompt, data.get("prompt") or "", "edit" if images else "t2i", hstyle)
    keep_q = (guard_on(data, "keep_quality", len(images or [])) and bool(images) and card.get("media") == "image"
              and card.get("edit_kind") != "anypaint" and not data.get("ref_mode") and not data.get("inpaint_mask"))
    if prompt and keep_q:
        qstyle = "plain" if (card.get("edit_kind") == "krea_edit" or card.get("prompt_style") == "plain") else ""
        prompt, _qg = CG.apply_quality(prompt, data.get("prompt") or "", "edit", qstyle)
    if prompt and data.get("understanding") is not False:
        prompt = UND.apply_extra(prompt, DATA, card.get("id"))   # the user's "always add" sentences
    camera = CAMERA.normalize_camera(data.get("camera") or {})
    if camera and images and card.get("media") == "image" and not data.get("ref_mode"):
        # an edit re-shoots the photo: only the options this engine really follows (none for Krea 2 Edit / Paint)
        camera = CAMERA.filter_for_edit(camera, CAMERA.edit_family(card))
    pe_input = prompt      # an edit's enhancer reads your words WITH the keep-clothing / removal / quality guards
    alone = enhance_writes(data, card)
    if alone and data.get("_typed_words") and str(data.get("prompt") or "").strip() in prompt:
        pe_input = prompt.replace(str(data["prompt"]).strip(), data["_typed_words"], 1)      # ... as you typed them
    prompt_sent = prompt
    dialect = PD.for_card(card)
    is_image = card.get("media") == "image"
    assist_info = None
    # Auto understanding: the same <Picture N> notes the built-in engine gets (roles, outfits, sheets, ...).
    # every engine: new pictures get the text-to-image understanding (sheets, camera ...), edits the edit one, and a
    # video made from pictures uses them as references (keeps who is who)
    # A video that STARTS from the picture (Image to video, Long image to video) is not a reference job: the
    # "pictures are references only, no base image" notes would contradict it (and land in the story's last shot).
    plain = auto_words(data)      # Manual: your words as typed
    understand = bool(plain and prompt and data.get("auto_assist") and not data.get("inpaint_mask"))
    if understand and not is_image:
        # moving pictures: slips fixed, and each action says how it moves, in place (scenes and times don't shift)
        prompt = prompt_sent = PLAIN.video_text(prompt, len(images))
    video_starts_from_pic = (not is_image) and card.get("family") == "MiniMax H3" and card.get("task") in ("i2v", "long")
    if (prompt and data.get("auto_assist") and not data.get("inpaint_mask") and card.get("assist", True) is not False
            and not video_starts_from_pic and (is_image or images)):
        video_refs = (not is_image) and bool(images)
        a_mode = ("ref" if (data.get("ref_mode") or video_refs) else "edit") if images else "t2i"
        try:
            assist_info = ASSIST.build_assist_prompt(
                prompt, data.get("image_roles"), n_images=len(images), ref_mode=bool(data.get("ref_mode")) or video_refs,
                enabled=True, camera=camera if is_image else {}, mode=a_mode, plain=plain, stay=data.get("edit_type") == "precise",
                family=("qwen21_edit" if str(card.get("id") or "") == "qwen21_edit" else (dialect.get("id") or "")),
                width=data.get("width"), height=data.get("height"))
            prompt_sent = assist_info["prompt"]
        except Exception as e:
            log.info("workflow assist skipped: %s", e)
            assist_info = None
    if understand and images and card.get("edit_kind") == "krea_edit" and assist_info is None:
        try:      # Krea 2 Edit: your words tidied + at most one short note (it was trained on single instructions)
            assist_info = ASSIST.build_assist_prompt(prompt, data.get("image_roles"), n_images=len(images), enabled=True,
                                                     mode="edit", style="krea_edit")
            if assist_info["appended"]:
                assist_info["prompt"] = assist_info["prompt"].replace("\n\n", " " if assist_info["prompt"].split("\n\n")[0].rstrip().endswith((".", "!", "?")) else ". ", 1)
            prompt_sent = assist_info["prompt"]
        except Exception as e:
            log.info("plain words skipped: %s", e)
            assist_info = None
    if (prompt_sent and images and str(card.get("id") or "") == "qwen21_edit" and assist_info is None
            and ASSIST.swap_intent(data.get("prompt") or "", len(images)) in ("head_swap", "face_swap")):
        sw = ASSIST.swap_intent(data.get("prompt") or "", len(images))
        prompt_sent = prompt_sent.rstrip(" .") + ". " + ASSIST.swap_note(sw, data.get("prompt") or "", len(images), family="qwen21_edit")
    if camera and prompt and (assist_info is None or not is_image):
        # a video gets motion wording ("slow push-in"), never the still-picture "re-shoot Picture 1" note
        try:
            if int(data.get("_shots") or 0) >= 2 and not CAMERA.already_has_block(prompt_sent, CAMERA.camera_block(camera, mode="video")):
                blk = CAMERA.camera_block(camera, mode="video").strip().rstrip(".") + ". "
                prompt_sent = (prompt_sent.replace("Always: ", "Always: " + blk, 1) if "Always: " in prompt_sent
                               else "Always: " + blk + prompt_sent)
            else:
                prompt_sent = CAMERA.apply_camera(prompt_sent, camera, mode="video" if not is_image else ("edit" if images else "t2i"))["prompt"]
        except Exception:
            pass
    prompt_sent = PD.translate(prompt_sent, dialect)
    if card.get("media") == "image" and card.get("edit_kind") != "anypaint":
        hold = guard_on(data, "keep_clothing", len(images or []))
        prompt_sent = head_cover_final(prompt_sent, data.get("prompt") or "", edit=bool(images), hold=hold,
                                       undressed=hold and pic_undressed(data.get("images")))
    prompt_sent = lora_trigger_prompt(prompt_sent, data.get("loras"))
    # Enhance: new pictures, videos and picture EDITS (inpaint keeps your own words: its area wording is exact)
    own_writer = IDEO.own_writer(card, data)      # Ideogram 4.6, Quality: its own Magic Prompt, inside the workflow
    pe_on = bool(card.get("media") in ("image", "video") and prompt and data.get("pe") and card.get("enhance", True) is not False
                 and not own_writer
                 and not (card.get("media") == "image" and data.get("inpaint_mask"))
                 and (slots.get("prompt") or []))
    seed = data.get("seed")
    if data.get("random_seed") or seed in (None, "", "random"):
        seed = None
    # a long seamless video: the whole timed story is kept (one beat per clip), not cut to one clip's worth
    try:
        long_secs = float(data.get("seconds") or card.get("default_length") or 0) if card.get("task") == "long" else 0.0
    except (TypeError, ValueError):
        long_secs = 0.0
    # clip by clip (Long Video node) when the clip length isn't one the Seamless Planner has (e.g. 3 s for 720p on
    # 8 GB) or the user wrote shots (each shot = exactly its own clip); otherwise the planner splits the story
    long_clip = long_clip_choice(card, data)[0] if (card.get("task") == "long" and long_secs) else 0.0
    # ... and always for a long video from a picture: each generation then repeats who the person is (only the
    # first clip sees the picture; tested 2026-11-16, the outfit changed near the end without it)
    use_clips = bool(long_clip and round(long_secs / long_clip) >= 2
                     and (long_clip not in WF.PLANNER_CLIPS or int(data.get("_shots") or 0) >= 2 or bool(images)))
    long_raw = prompt_sent
    opening = CRAFT.video_open(data.get("prompt") or "", from_picture=bool(images), single=not long_secs and not any((data.get("camera") or {}).values())) if (understand and not is_image) else ""
    if card.get("prompt_style") == "h3":
        prompt_sent = WF.h3_wrap(prompt_sent, card.get("prompt_trigger") or "", long_secs, said=data.get("prompt") if understand else None, plain=plain, opening=opening)
    elif not is_image and understand and dialect.get("id") in ("ltx", "generic_video"):
        # one paragraph: opening shot, your words, then the sounds (no music unless you ask for it)
        asked = data.get("prompt") or ""
        prompt_sent = CRAFT.ltx_prompt(prompt_sent, PLAIN.sounds(CRAFT.without_music(asked)), asked, opening)
    res = data.get("res") or card.get("default_resolution")
    if card.get("resolutions") and res not in card["resolutions"]:
        res = card.get("default_resolution") or card["resolutions"][0]
    aspect = data.get("aspect") or "16:9"
    if card.get("aspects") and aspect not in card["aspects"]:
        aspect = nearest_aspect(aspect, card["aspects"], images[0] if images else None)
    seconds = data.get("seconds") or card.get("default_length")
    notes = [lock_note] if lock_note and data.get("inpaint_mask") else []
    if ext_note:
        notes.append(ext_note)
    if manual and verdict["fit"] == "no":
        notes.append("Manual: %s It may run out of memory." % verdict["reason"])
    cap = (card.get("limits") or {}).get(res)
    if seconds and cap and float(seconds) > cap and manual:
        notes.append("Manual: %s s at %s is more than the %s s that fits this PC, so it may run out of memory." % (seconds, res, cap))
    elif seconds and cap and float(seconds) > cap:
        notes.append("%s makes at most %s s at %s on this PC, so the clip is %s s." % (card.get("name"), cap, res, cap))
        seconds = cap
    if card.get("prompt_style") == "h3_frames":
        prompt_sent = WF.h3_frames(prompt_sent, len(images), seconds)
        if understand:
            prompt_sent = WF.h3_frames_sound(prompt_sent, data.get("prompt") or "")
    if card.get("prompt_suffix") and prompt_sent and card["prompt_suffix"] not in prompt_sent:
        prompt_sent = prompt_sent.rstrip(" .") + ". " + card["prompt_suffix"]
    width, height = data.get("width"), data.get("height")
    if inpaint and inpaint.get("box") and (slots.get("width") or []):
        cx0, cy0, cx1, cy1 = inpaint["box"]
        mp = max(1.0, min(2.0, inpaint["crop_mp"])) * 1e6
        k = (mp / float((cx1 - cx0) * (cy1 - cy0))) ** 0.5
        width, height = int((cx1 - cx0) * k), int((cy1 - cy0) * k)
    if inpaint and inpaint.get("box") and slots.get("aspect_label"):
        aspect = "match"
    if card.get("size_rule"):
        width, height = WF.size_from_rule(card["size_rule"], res, aspect if aspect != "match" else "16:9")
    if card.get("size_multiple") and width and height:
        m = int(card["size_multiple"])
        width, height = (max(1, int(round(float(v) / m))) * m for v in (width, height))
    neg_in = data.get("negative")
    try:
        cfg_now = float(data.get("cfg") or (card.get("defaults") or {}).get("cfg") or 1)
    except (TypeError, ValueError):
        cfg_now = 1.0
    if keep_cloth and (slots.get("negative") or []) and cfg_now > 1.05:
        neg_in = CG.negative(neg_in, data.get("prompt") or "", "edit" if images else "t2i")
    if keep_q and (slots.get("negative") or []) and cfg_now > 1.05:
        neg_in = CG.negative_quality(neg_in, data.get("prompt") or "", "edit")
    if not manual and MOSS.fits(card) and (slots.get("negative") or []):
        neg_in = MOSS.negative(neg_in, data.get("prompt"), cfg_now)
    krea_extra_loras = []
    if card.get("edit_kind") == "krea_edit" and data.get("edit_intent") and len(images or []) >= 2:
        krea_extra_loras = krea_swap_pick(data, ASSIST.swap_intent(data.get("prompt") or "", len(images)))
        if data.get("edit_intent") == "outfit":
            prompt_sent = (prompt_sent.strip().rstrip(" .") + ". Use only the outfit from the second picture; keep "
                           "their face, hair, body shape, pose and the background exactly the same.")
            pe_keep_tail.append("Use only the outfit from the second picture; keep their face, hair, body shape, "
                                "pose and the background exactly the same.")
    values = {
        "prompt": prompt_sent,
        "negative": neg_in,
        "images": images,
        "seed": seed,
        "steps": data.get("steps"),
        "cfg": data.get("cfg"),
        # "lcm_detail" is the built-in engine's recipe, not a sampler name a workflow node accepts
        "sampler": None if data.get("sampler_name") == graphs.LCM_DETAIL else data.get("sampler_name"),
        "scheduler": data.get("scheduler"),
        # engines that follow Picture 1 (Krea 2 Edit): "Original" keeps the workflow's own working size
        "width": None if (card.get("size_follows_input") and data.get("size_auto")) else width,
        "height": None if (card.get("size_follows_input") and data.get("size_auto")) else height,
        "seconds": seconds,
        "res": res,
        "aspect": aspect,
        "clip": (int(long_clip) if long_clip in WF.PLANNER_CLIPS else 5) if long_clip else
                ((card.get("clip_by_res") or {}).get(res) or card.get("clip_seconds")),
        "fps": data.get("fps"),
        "models": data.get("models") or {},
        "loras": [l for l in (data.get("loras") or []) if isinstance(l, dict)]
                 + swap_loras(card, ((assist_info or {}).get("intent") or (ASSIST.swap_intent(data.get("prompt") or "", len(images)) if str(card.get("id") or "") == "qwen21_edit" else "")), data.get("loras")) + krea_extra_loras,
        "videos": media_in.get("videos") or [],
        "audios": media_in.get("audios") or [],
        # Auto mode only: the edit type the app read from the instruction (Krea 2 Edit knobs)
        "edit_intent": data.get("edit_intent") if (card.get("edit_kind") == "krea_edit"
                                                   and isinstance(data.get("edit_intent"), str)
                                                   and data.get("edit_intent") in WF.KREA_INTENT_KNOBS) else None,
    }
    g, used_seed = WF.fill(card, graph, values, APP_OUT + "/wf/" + card["id"])
    notes += values.pop("_lora_notes", None) or []
    apply_safe(card, g, data, res, aspect, images, notes)
    if card.get("fit_picture1"):
        fit_picture1(card, g, images)
    if IDEO.fits(card):
        words = PD.translate(CAMERA.apply_camera(pe_input, camera, mode="edit" if images else "t2i")["prompt"] if camera else pe_input, dialect)
        words = lora_trigger_prompt(words, data.get("loras"))
        smart = None
        if IDEO.smart_wanted(card, data, own_writer, pe_on, camera) and images:
            smart = smart_edit_plan(data, (assist_info or {}).get("intent"), len(images), bool(inpaint))
        IDEO.wire(g, data, boost_intent(data, assist_info, len(images)) if images else "", len(images),
                  picture_size(images[0]) if images else None, own_writer, words, bool(inpaint), manual, camera)
        if smart and "use_snap" in g:      # the Multi-reference workflow has no Snapback step: it runs as it is
            fit, lat = g["fit1"]["inputs"], g["lat"]["inputs"]
            SMART.wire(g, smart, len(images), g["use_snap"]["inputs"]["switch"] is True,
                       not inpaint and (fit["width"], fit["height"]) == (lat["width"], lat["height"]))
        prompt_sent = g["prompt"]["inputs"]["value"]
    if data.get("_outpaint_pad"):
        for n in g.values():
            if n.get("class_type") == "AUSBOSS_NODES_ImageCropRotatePad":
                for side, v in data["_outpaint_pad"].items():
                    n["inputs"]["pad_" + side] = int(v)
    lcp = None
    if use_clips:
        try:
            lcp = WF.long_clip_prompts(g, long_raw, long_secs, long_clip, card.get("prompt_trigger") or "",
                                       said=data.get("prompt") or "", auto=plain, opening=opening)
            if lcp:
                log.info("long video clip by clip: %s", lcp["desc"])
                prompt_sent = lcp["plan"]          # what the job shows: Shot 1 (0-3s): ... Shot 2 (3-6s): ...
        except Exception as e:
            log.info("clip-by-clip long video skipped: %s", e)
            use_clips = False
    WF.ensure_saved(g)        # a workflow that only previews its picture: save it, so there's a result to keep
    # sorted save folder: ComfyStudio/<engine>/<model>/<t2i|edit|video>/<workflow id>_00001_.png
    wf_model = graph_model(g)
    wf_prefix = out_dir(engine_label(card), wf_model, kind_label(card)) + "/" + _seg(card["id"], "workflow")
    for n in g.values():
        fp = (n.get("inputs") or {}).get("filename_prefix")
        if isinstance(fp, str) and fp.replace("\\", "/").startswith(APP_OUT + "/wf/"):
            n["inputs"]["filename_prefix"] = wf_prefix
    if isinstance(data.get("overrides"), dict) and data["overrides"]:
        # Manual mode: the user's own value for any setting in the workflow, checked against the node's limits
        try:
            n_set = WF.apply_overrides(g, data["overrides"], WF.workflow_knobs(card, graph, object_info()))
            log.info("manual overrides applied: %d", n_set)
        except Exception as e:
            log.info("manual overrides skipped: %s", e)
    if inpaint and inpaint.get("box"):
        try:
            inpaint["noise_mask"] = inpaint_noise_mask(g, inpaint, pre_id)
        except Exception as e:
            log.exception("inpaint area")
            # running without it would redraw the whole picture, so stop with a reason instead
            raise ValueError("Couldn't prepare the inpaint area (%s: %s). Close and reopen Comfy Studio, then try "
                             "again; if it keeps happening, app.log in the data folder has the details."
                             % (type(e).__name__, str(e)[:120]))
    if native_set and native_set[0] in g:
        g[native_set[0]]["inputs"]["image"] = native_set[1]
        if "channel" in g[native_set[0]]["inputs"]:
            g[native_set[0]]["inputs"]["channel"] = "red"
    try:
        for want, use in apply_file_choices(g, card.get("id") or wid):
            notes.append("Using your %s instead of %s." % (use, re.split(r"[\\/]", want)[-1]))
    except Exception as e:
        log.info("file choices skipped: %s", e)
    try:
        WF.fix_moved_files(g, object_info())
    except Exception as e:
        log.info("fix_moved_files skipped: %s", e)
    try:
        # a model / LoRA the workflow wants but this PC doesn't have never stops the run: use what you have
        notes += WF.use_installed_models(g, object_info())
    except Exception as e:
        log.info("use_installed_models skipped: %s", e)
    if graph_model(g) and graph_model(g) != wf_model:       # another model was used: file it under that one
        wf_model = graph_model(g)
        new_prefix = out_dir(engine_label(card), wf_model, kind_label(card)) + "/" + _seg(card["id"], "workflow")
        for n in g.values():
            if (n.get("inputs") or {}).get("filename_prefix") == wf_prefix:
                n["inputs"]["filename_prefix"] = new_prefix
        wf_prefix = new_prefix
    try:
        if nag_items:
            nag = WF.apply_nag(g, object_info(), nag_items, nag_verbs)
            if nag == "on":
                notes.append("Protecting: %s (NAG on)." % ", ".join(nag_items))
            elif nag == "missing":
                notes.append("Kept %s with a “keep” instruction. For stronger protection, install the Krea2 NAG "
                             "add-on (https://github.com/iljung1106/ComfyUI-Krea2-NAG) on the Workflows page." % ", ".join(nag_items))
    except Exception as e:
        log.info("NAG skipped: %s", e)
    try:
        WF.repair_dangling(g, object_info(), hints=family_sampler_hints(card), notes=notes)
    except Exception as e:
        log.info("dangling-link repair skipped: %s", e)
    if not manual and MOSS.fits(card):
        MOSS.settings(g, object_info())
    boosted = False
    if CB.fits(card) and not inpaint and boost_wanted(data):      # off = the workflow is sent as it always was
        try:
            before = json.dumps(g, sort_keys=True)
            prompt_sent = boost_workflow(card, g, data, values, images, assist_info, notes) or prompt_sent
            boosted = json.dumps(g, sort_keys=True) != before
        except Exception as e:
            log.exception("consistency boost")
            notes.append("Consistency boost had a problem (%s)." % str(e)[:120])
    detail = False
    if data.get("more_detail") and not manual and MD.fits(card):      # off = the workflow is sent as it always was
        try:
            oi = object_info()
            if MD.NODE not in oi:
                oi = object_info(force=True)      # ComfyUI may just have been restarted with the add-on
            values["width"], values["height"] = MD.add(g, oi, combo_list(oi, "VAELoader", "vae_name"))
            detail = True
        except ValueError as e:
            notes.append("Made without More detail: %s." % e)
    try:
        problems = validate_graph(g, object_info(), input_root=INPUT)
    except Exception as e:
        log.info("workflow validate skipped: %s", e)
        problems = []
    if problems:
        raise explain_problems(g, problems)
    defaults = card.get("defaults") or {}
    job = {
        "id": _new_job_id(),
        "mode": "edit" if images else "t2i",
        "media": card.get("media") or "image",
        "task": card.get("task"),
        "workflow_id": card["id"],
        "workflow_name": card.get("name") or "Workflow",
        "model_name": model_label(wf_model),
        "prompt": prompt_sent,
        "clip_auto": plain, "clip_opening": opening,
        "prompt_user": (data.get("_typed") or data.get("prompt") or "").strip() or prompt,   # what was typed (Reuse / Edit this refill it)
        "prompt_sent": prompt_sent,
        "status": "queued",
        "graph": g, "hold_clothes": data.get("keep_clothing") is True,
        "more_detail": detail, "consistency": boosted, "own_writer": own_writer, "pe_mode": "quality" if own_writer else None,
        "t": time.time(),
        "images": [],
        "source_images": orig_images,
        "note": " ".join(notes),
        "inpaint": inpaint,
        "edit_kind": "inpaint" if inpaint else None,
        "auto_assist": bool(assist_info),
        "assist_intent": (assist_info or {}).get("intent"),
        "dialect": dialect.get("id"),
        "alias_warnings": [],
        "message": " ".join(notes) or "Waiting to start…",
        "progress": 0,
        "progress_max": 0,
        "error": "",
        "prompt_id": None,
        "seed": used_seed,
        "steps": values["steps"] or defaults.get("steps"),
        "width": WF.snap(values["width"]) if values["width"] else defaults.get("width"),
        "height": WF.snap(values["height"]) if values["height"] else defaults.get("height"),
        "sampler_name": values["sampler"] or defaults.get("sampler"),
        "scheduler": values["scheduler"] or defaults.get("scheduler"),
        "cfg": values["cfg"] if values["cfg"] not in (None, "") else defaults.get("cfg"),
        "pe": False,
        "camera": camera,
        "camera_mode": "video" if not is_image else None,
        "seconds": float(seconds) if seconds and not is_image else None,
        "res": res if card.get("resolutions") else None,
        "aspect": aspect if not is_image else None,
        "models": {},
        "resolution_in": "",
        "long_clips": {"clip": long_clip, "total": long_secs} if use_clips else None,
        # long video from a picture: Shot 1 from the picture, then Extend Video with the picture as reference
        "ref_extend_on": bool(use_clips and images and card.get("task") == "long" and card.get("family") == "MiniMax H3"),
        "ref_picture": images[0] if images else None,
        "_lcp": lcp,
        "_trigger": card.get("prompt_trigger") or "",
    }
    if pe_on:
        pe_mode = "quality" if data.get("pe_mode") == "quality" else "fast"
        pe_clip_used, pe_small = PE.pe_clip_choose(pe_mode, _clip_names(), graphs.DEFAULTS["pe_clip_name"], data.get("pe_clip_choice"))
        pe_clip_used = pe_clip_available(pe_clip_used)
        if not pe_clip_used:            # no enhancer model on this PC: run with your own prompt
            pe_on = False
            job["note"] = (job.get("note", "") + " No Prompt Enhancer model is installed, so your own prompt was used.").strip()
            job["message"] = job["note"]
            if alone:
                enricher_took_over(job)
    if pe_on:
        pe_task = card.get("pe_task") or ("edit" if images else "t2i")
        pe_media = card.get("media") or "image"
        image_edit = pe_media == "image" and pe_task == "edit"
        if image_edit and dialect.get("id") != "minimax_h3_image":
            # not MiniMax H3: a plain edit instruction (these models don't read <Subject N> captions), and no
            # new-picture style note (it asks for a full scene description, which makes an edit redraw everything)
            pe_media = graphs.GENERIC_MEDIA
            extra = "Target edit model: %s." % (card.get("name") or card.get("family") or "an image-editing model")
        else:
            extra = dialect.get("hint") or ""
        told = ASSIST.facts_only(assist_info) if assist_info and alone else assist_info
        if told:
            extra = (ASSIST.pe_task_prefix(told) + "\n" + extra).strip()
        if long_secs and pe_media == "video":
            lc = long_clip or 5.0
            clips = max(1, int(round(long_secs / lc))) if use_clips else max(1, int(-(-long_secs // lc)))
            per = round(long_secs / clips, 1) if use_clips else lc
            extra = (extra + "\nTotal length: %g seconds, made of %d clips of %g seconds each (0-%gs, %g-%gs, ...)."
                     % (long_secs, clips, per, per, per, 2 * per)).strip()
        job.update({
            "video_long_secs": long_secs if pe_media == "video" else 0,
            "pe": True, "pe_mode": pe_mode, "pe_tokens": pe_tokens_in(data.get("pe_tokens")), "pe_media": pe_media,
            # edits: the enhancer reads your words plus the guards; sentences in pe_keep_tail are added back after it
            "pe_input": pe_input if image_edit else "",
            "pe_keep_tail": list(pe_keep_tail) if image_edit else [],
            "pe_loras": [l for l in (data.get("loras") or []) if isinstance(l, dict)],
            "pe_clip_used": pe_clip_used, "pe_small_model": pe_small,
            "mode": pe_task, "pe_images": list(images) if pe_task == "edit" else [],
            "pe_system_extra": ASSIST.pe_system_addon(told) if told else "", "enhance_alone": alone,
            "pe_task_extra": extra,
            "pe_system_override": pe_override(card.get("id"), pe_task),
            "wf_prompt_slots": slots.get("prompt") or [],
            "prompt_style": card.get("prompt_style") or "",
            "prompt_trigger": card.get("prompt_trigger") or "",
            "prompt_suffix": card.get("prompt_suffix") or "",
            "frames_n": len(images), "seconds": seconds, "words_on": understand, "asked": data.get("prompt") or "", "opening": "" if alone else opening,
            "roles": (assist_info or {}).get("roles") or [],
            "ref_mode": bool(data.get("ref_mode")),
        })
    job["estimate"] = (estimate_time(job) or {}).get("seconds")
    jobs[job["id"]] = job
    order.append(job["id"])
    with q_cv:
        job_q.append(job["id"])
        q_cv.notify()
    return job


def _work_size(x):
    """How much work a run is, next to others of the same workflow: steps x pixels x seconds."""
    try:
        steps = float(x.get("steps") or 1)
    except (TypeError, ValueError):
        steps = 1.0
    px = None
    try:
        px = float(x.get("width") or 0) * float(x.get("height") or 0)
    except (TypeError, ValueError):
        pass
    if not px and x.get("res"):
        px = {"480p": 0.4, "576p": 0.6, "720p": 0.9, "768p": 1.0, "832p": 1.2, "1080p": 2.0}.get(str(x.get("res")), 1.0) * 1048576
    if not px:
        return None
    try:
        secs = float(x.get("seconds") or 1)
    except (TypeError, ValueError):
        secs = 1.0
    return max(1.0, steps * px / 1048576.0 * secs * MD.work_factor(x))


def estimate_time(x):
    """About how long this will take, from your own last runs of the same workflow (nothing is guessed: no runs yet, no
    estimate). x: workflow_id, mode, steps, width, height, res, seconds. -> {"seconds", "runs"} or None"""
    wid, mode = x.get("workflow_id"), x.get("mode")
    if wid == "builtin":
        wid = None
    rows = []
    for it in gallery_all():
        if not it.get("took") or (it.get("workflow_id") or None) != (wid or None) or (not wid and it.get("mode") != mode):
            continue
        rows.append((float(it["took"]), _work_size(it)))
        if len(rows) >= 8:
            break
    if not rows:
        return None
    size = _work_size(x)
    # loading the model is a fixed part, so half of a run is scaled only when its size really differs
    guess = sorted(t * (0.15 + 0.85 * size / w if size and w else 1.0) for t, w in rows)
    return {"seconds": int(round(guess[len(guess) // 2])), "runs": len(rows)}


def estimate_request(data):
    """The page's question, before a job exists: the same switch to the Long workflow that Generate would make."""
    x = dict(data)
    wid = str(x.get("workflow_id") or "")
    if wid and wid != "builtin":
        try:
            card, graph = WF.get(wid)
            x["workflow_id"] = route_extended(wid, card, graph, dict(x, _shots=x.get("scenes") or 0))[0]
        except Exception:
            return None
        if x.get("more_detail") and x.get("width") and x.get("height"):
            if MD.fits(card) and (x.get("tune_mode") or "") != "manual":
                x["width"], x["height"] = MD.sizes(x["width"], x["height"])[2:]
            else:
                x["more_detail"] = False
    return estimate_time(x)


# ------------------------------------------------------------------ redo one scene of a finished video
REDO_DIR = os.path.join(DATA, "scenes")


def _aio_frames(seconds):
    """Frames MiniMax H3 makes for a clip of this length (its own rule: 17 k + 5)."""
    n = max(5, int(round(float(seconds) * 24)))
    return n + (5 - n % 17) % 17


def scene_start_frame(i, per):
    """First frame of scene i (0 = the first) in a video made clip by clip: 39 frames of every later clip are the
    overlap with the one before."""
    return 0 if i <= 0 else _aio_frames(per) + (i - 1) * (_aio_frames(per + 39 / 24.0) - 39)


def redo_save(job):
    """Keep what is needed to remake a scene later. -> the scenes as shown in the app, or None for a one-clip video."""
    lcp = job.get("_lcp") or job.get("_redo_lcp")
    if not lcp or int(lcp.get("count") or 0) < 2 or job.get("test_run"):
        return None
    base = job.get("_redo_base") or (job.get("then_extend") or {}).get("base") or job.get("graph")
    os.makedirs(REDO_DIR, exist_ok=True)
    tmp = os.path.join(REDO_DIR, job["id"] + ".json")
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump({"graph": base, "texts": lcp["texts"], "always": lcp.get("always") or "", "subject": lcp.get("subject") or "",
                   "per": lcp["per"], "count": lcp["count"], "picture": job.get("ref_picture"), "trigger": job.get("prompt_trigger")
                   or job.get("_trigger") or "", "auto": bool(job.get("clip_auto", True)), "opening": job.get("clip_opening") or ""}, fh, ensure_ascii=False)
    return {"per": lcp["per"], "texts": lcp["texts"]}


def redo_scene(data):
    """Remake scene N of a finished video and everything after it (a later scene carries on from the one before, so it
    can't stay as it was). The scenes before N are kept: the video is cut there and continued with Extend Video."""
    import subprocess
    it = gallery_get(str(data.get("id") or ""))
    path = os.path.join(REDO_DIR, os.path.basename(str(data.get("id") or "")) + ".json")
    if not it or not os.path.isfile(path):
        raise ValueError("This video can't be redone scene by scene. Videos made before version 0.2.62 don't have the details it needs.")
    with open(path, encoding="utf-8") as fh:
        d = json.load(fh)
    try:
        n = int(data.get("scene"))
    except (TypeError, ValueError):
        raise ValueError("Pick a scene first.")
    if not 2 <= n <= int(d["count"]):
        raise ValueError("Pick scene 2 or later. To redo scene 1, make the whole video again: every scene carries on from it.")
    src = output_path(it.get("subfolder") or "", it["filename"])
    if not src or not os.path.isfile(src):
        raise ValueError("The video file isn't there any more.")
    texts = list(d["texts"])
    for k, t in (data.get("texts") or {}).items():
        if str(k).isdigit() and n <= int(k) <= len(texts) and str(t).strip():
            texts[int(k) - 1] = re.sub(r"\s+", " ", str(t)).strip()
    per, count = float(d["per"]), int(d["count"])
    story = ("Subject: %s. " % d["subject"] if d.get("subject") else "") + ("Always: %s. " % d["always"] if d.get("always") else "") \
        + " ".join("%g-%gs: %s" % (round(i * per, 1), round((i + 1) * per, 1), t) for i, t in enumerate(texts))
    g0 = copy.deepcopy(d["graph"])
    lcp = WF.long_clip_prompts(g0, story, round(per * count, 1), per, d.get("trigger") or "", said=" ".join([d.get("always") or ""] + texts),
                               auto=bool(d.get("auto", True)), opening=d.get("opening") or "")
    if not lcp or lcp["count"] != count:
        raise ValueError("Couldn't rebuild the scenes of this video.")
    jid = uuid.uuid4().hex[:12]
    folder = os.path.join(INPUT, "ComfyStudio", "_extend")
    os.makedirs(folder, exist_ok=True)
    ff = pc_browse.FFMPEG or "ffmpeg"
    flags = 0x08000000 if os.name == "nt" else 0
    cut = os.path.join(folder, jid + "_cut.mp4")
    frames = scene_start_frame(n - 1, per)
    subprocess.run([ff, "-hide_banner", "-loglevel", "error", "-y", "-i", src, "-frames:v", str(frames), "-t", "%.4f" % (frames / 24.0),
                    "-c:v", "libx264", "-crf", "6", "-preset", "veryfast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "256k", cut],
                   check=True, timeout=600, creationflags=flags)
    rel = "ComfyStudio/_extend/%s_keep.mov" % jid
    _exact_av_copy(cut, os.path.join(INPUT, rel.replace("/", os.sep)))
    try:
        os.remove(cut)
    except OSError:
        pass
    pic = d.get("picture")
    if not pic or not os.path.isfile(os.path.join(INPUT, pic.replace("/", os.sep))):
        pic = "ComfyStudio/_extend/%s_ref.png" % jid          # no start picture: the person as they look in scene 1
        subprocess.run([ff, "-hide_banner", "-loglevel", "error", "-y", "-ss", "%.3f" % (per / 2.0), "-i", src, "-frames:v", "1",
                        os.path.join(INPUT, pic.replace("/", os.sep))], check=True, timeout=120, creationflags=flags)
    seed = random.randint(1, 2 ** 50)
    for x in g0.values():
        if x.get("class_type") == "MiniMaxH3AIO":
            x["inputs"]["seed"] = seed
    prefix = next((x["inputs"].get("filename_prefix") for x in g0.values() if x.get("class_type") == "SaveVideo"), None)
    g = WF.ref_extend_graph({"base": g0, "prompts": list(lcp["prompts"][n - 1:]), "per": per, "picture": pic}, rel, prefix,
                            lock_camera=not WF.CAMERA_MOVE_RX.search(" ".join(texts)))
    CB.extend_turbo(g, combo_list(object_info(), "LoraLoaderModelOnly", "lora_name"))
    problems = validate_graph(g, object_info(), input_root=INPUT)
    if problems:
        raise explain_problems(g, problems)
    job = {
        "id": jid, "mode": "t2i", "media": "video", "task": it.get("task") or "long", "workflow_id": it.get("workflow_id"),
        "workflow_name": it.get("workflow_name"), "model_name": it.get("model_name"), "prompt": lcp["plan"],
        "prompt_user": "\n".join("Scene %d: %s" % (i + 1, t) for i, t in enumerate(texts)), "prompt_sent": lcp["plan"],
        "status": "queued", "graph": g, "t": time.time(), "images": [], "source_images": [], "alias_warnings": [],
        "note": "Scene %d%s redone. The scenes before it are kept." % (n, "" if n == count else " to %d" % count),
        "message": "Waiting to start…", "progress": 0, "progress_max": 0, "error": "", "prompt_id": None, "seed": seed,
        "steps": it.get("steps"), "cfg": it.get("cfg"), "width": it.get("width"), "height": it.get("height"), "pe": False,
        "camera": {}, "models": {}, "resolution_in": "", "seconds": it.get("seconds"), "res": it.get("res"), "aspect": it.get("aspect"),
        "_redo_lcp": lcp, "_redo_base": g0, "ref_picture": pic, "_trigger": d.get("trigger") or "", "no_timing": True,
    }
    jobs[jid] = job
    order.append(jid)
    with q_cv:
        job_q.append(jid)
        q_cv.notify()
    return job


def can_auto_switch(data, e):
    """Auto only, and only while nothing runs or waits (in the app or in ComfyUI): a restart never drops a job."""
    if e.code != "profile" or not e.extra.get("can_switch") or (data.get("tune_mode") or "") != "auto":
        return False
    if any(j.get("status") in ("queued", "waiting_comfy", "running", "enhancing") for j in list(jobs.values())):
        return False
    q = comfy_queue()
    return bool(q) and not q.get("queue_running") and not q.get("queue_pending")


def _switch_and_wait(ph, profile):
    """Restart ComfyUI in the mode a video needs and wait for it. Returns "" when ready, else why not."""
    try:
        switch_comfy_profile(profile)
    except ValueError as e:
        return str(e)
    t0 = time.time()
    while time.time() - t0 < 300:
        if ph.get("status") == "cancelled":
            return "cancelled"
        time.sleep(3)
        try:
            if time.time() - t0 > 12 and comfy_up() and hardware().get("profile") == profile:
                return ""
        except Exception:
            pass
    return "ComfyUI didn't come back in %s within 5 minutes. Check it on the PC, then try again." % PROFILE_NAMES.get(profile, profile)


def defer_until_comfy(data, profile=None):
    """Generate pressed while ComfyUI is stopped: a placeholder job ("Starting ComfyUI...") is shown at once; ComfyUI
    is started, and when it answers the real job is built under the same id and queued as usual."""
    ph = {"id": uuid.uuid4().hex[:12], "mode": data.get("mode") or "t2i", "status": "waiting_comfy",
          "message": ("Switching ComfyUI to %s\u2026 (about a minute)" % PROFILE_NAMES.get(profile, profile)) if profile
          else "Starting ComfyUI\u2026 (about a minute)", "prompt": data.get("prompt") or "",
          "prompt_user": data.get("prompt") or "", "t": time.time(), "media": "image"}
    jobs[ph["id"]] = ph
    order.append(ph["id"])

    def work():
        err = _switch_and_wait(ph, profile) if profile else ensure_comfy(ph)
        if ph.get("status") == "cancelled" or err == "cancelled":
            return
        if err:
            ph.update(status="error", error=err, t_done=time.time())
            return
        try:
            object_info(force=True)
        except Exception as e:
            log.info("object_info after start: %s", e)
        try:
            _defer_ids.id = ph["id"]
            real = submit_job(data)
            if real and real.get("id") != ph["id"]:
                # built under its own id (a path that doesn't use _new_job_id): show that job instead
                jobs.pop(ph["id"], None)
                try:
                    order.remove(ph["id"])
                except ValueError:
                    pass
                return
        except NeedsAction as e:
            ph.update(status="error", error=str(e), t_done=time.time())
        except ValueError as e:
            ph.update(status="error", error=str(e), t_done=time.time())
        except Exception:
            log.exception("deferred generate")
            ph.update(status="error", error="Something went wrong in the app: %s"
                      % traceback.format_exc().splitlines()[-1], t_done=time.time())
        finally:
            _defer_ids.id = None
        try:
            order.remove(ph["id"])        # the real job was appended under the same id
        except ValueError:
            pass
        if ph["id"] not in order:
            order.append(ph["id"])
    threading.Thread(target=work, daemon=True).start()
    return ph


_defer_ids = threading.local()


def _new_job_id():
    """A new job id, or the waiting placeholder's id when the job is being built after ComfyUI was started."""
    jid = getattr(_defer_ids, "id", None)
    if jid:
        _defer_ids.id = None
        return jid
    return uuid.uuid4().hex[:12]


def apply_wf_enhanced_prompt(job):
    """Workflow engines: put the enhanced prompt into the workflow's own prompt box(es)."""
    card = {"profile": job.get("dialect"), "prompt_style": job.get("prompt_style")}
    dialect = PD.for_card(card) if job.get("dialect") != "minimax_h3_image" else PD.for_card({"prompt_style": "h3"})
    text = (job.get("prompt") or job.get("prompt_user") or "").strip()
    camera = job.get("camera") or {}
    if camera and text:
        try:
            text = CAMERA.apply_camera(text, camera, mode=job.get("camera_mode") or job.get("mode") or "t2i")["prompt"]
        except Exception:
            pass
    for s in job.get("pe_keep_tail") or []:      # e.g. Krea's "Preserve the exact facial identity."
        if s.lower().rstrip(" .") not in text.lower():
            text = text.rstrip(" .") + ". " + s
    if job.get("words_on") and job.get("dialect") in ("minimax_h3_video", "ltx", "generic_video"):
        text = CRAFT.no_music(text, job.get("asked") or "")       # the rewrite may not add music you didn't ask for
    text = PD.translate(text, dialect)
    text = lora_trigger_prompt(text, job.get("pe_loras"))   # the rewrite would otherwise drop LoRA trigger words
    lc = job.get("long_clips")
    if lc and job.get("graph"):
        try:
            lcp = WF.long_clip_prompts(job["graph"], text, lc["total"], lc["clip"], job.get("prompt_trigger") or "",
                                       said=job.get("asked"), auto=bool(job.get("words_on")), opening=job.get("opening") or "")
            if lcp:
                job["_lcp"] = lcp
                for slot in job.get("wf_prompt_slots") or []:      # the (unused) planner story box: keep it in step
                    node = job["graph"].get(str(slot["node"]))
                    if node is not None:
                        node["inputs"][slot["input"]] = text
                job["prompt_sent"] = lcp["plan"]
                return
        except Exception as e:
            log.info("clip-by-clip long video (enhanced) skipped: %s", e)
    if job.get("prompt_style") == "h3":
        text = WF.h3_wrap(text, job.get("prompt_trigger") or "", job.get("video_long_secs") or 0, plain=bool(job.get("words_on")), asked=job.get("asked"))
    elif job.get("words_on") and dialect.get("id") in ("ltx", "generic_video"):
        heard = [] if job.get("enhance_alone") else PLAIN.sounds(CRAFT.without_music(job.get("asked") or ""))
        text = CRAFT.ltx_prompt(text, heard, job.get("asked") or "")
    elif job.get("prompt_style") == "h3_frames":
        text = WF.h3_frames(text, job.get("frames_n") or 1, job.get("seconds"))
        if job.get("words_on"):
            text = WF.h3_frames_sound(text, job.get("asked") or "")
    if job.get("prompt_suffix") and job["prompt_suffix"] not in text:
        text = text.rstrip(" .") + ". " + job["prompt_suffix"]
    for slot in job.get("wf_prompt_slots") or []:
        node = job["graph"].get(str(slot["node"]))
        if node is not None:
            node["inputs"][slot["input"]] = text
    job["prompt_sent"] = text


def native_mask_prepare(job_id, image_rel, mask_data, kind):
    """Painted areas -> what the workflow's own mask input expects.
    alpha: a copy of Picture 1 whose painted areas are transparent (Load Image reads that as its MASK output).
    mask_node: a black/white mask picture (white = change), read by Load Image (as Mask) on its red channel."""
    import base64
    from PIL import Image, ImageOps, ImageFilter
    raw = base64.b64decode(str(mask_data).split(",", 1)[-1])
    if len(raw) > 12 * 1024 * 1024:
        raise ValueError("That mask is too large.")
    src_full = os.path.abspath(os.path.join(INPUT, image_rel.replace("/", os.sep)))
    with Image.open(src_full) as im:
        src = ImageOps.exif_transpose(im).convert("RGB")
    m = Image.open(io.BytesIO(raw)).convert("L")
    if m.size != src.size:
        m = m.resize(src.size, Image.BILINEAR)
    m = m.point(lambda v: 255 if v > 40 else 0)
    if not m.getbbox():
        raise ValueError("Paint over the area you want to change first.")
    m = m.filter(ImageFilter.MaxFilter(5))          # a touch of growth so edges blend
    sub = os.path.join(INPUT, INPUT_SUB, "_inpaint")
    os.makedirs(sub, exist_ok=True)
    if kind == "alpha":
        rgba = src.convert("RGBA")
        rgba.putalpha(m.point(lambda v: 255 - v))
        name = "%s_masked.png" % job_id
        rgba.save(os.path.join(sub, name))
    else:
        name = "%s_mask.png" % job_id
        m.convert("RGB").save(os.path.join(sub, name))
    return "%s/_inpaint/%s" % (INPUT_SUB, name)


_NUMW = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10}
_ORDW = {"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6, "seventh": 7, "eighth": 8,
         "ninth": 9, "tenth": 10, "last": -1}
_AREA_NOUN = r"(?:painted\s+area|paint(?:ed)?\s+(?:spot|bit|part)|brush\s*stroke|brush|stroke|area|mask|masked\s+area|" \
             r"selection|spot|region|patch|box|zone|section|marked\s+area|mark)"


def _area_num(tok, count):
    t = tok.lower().strip(".")
    if t.isdigit():
        return int(t)
    if t in _NUMW:
        return _NUMW[t]
    m = re.match(r"(\d+)(?:st|nd|rd|th)$", t)
    if m:
        return int(m.group(1))
    if t in _ORDW:
        return count if _ORDW[t] == -1 else _ORDW[t]
    return None


def area_refs(prompt, areas, frame=(0.0, 0.0, 1.0, 1.0), marked=False, numbered=True):
    """'brush 1', 'the second area', 'selection #2', '2nd brush' ... -> where that painted area is in the picture the
    model sees (e.g. 'the lower-left painted area'). Edit models understand places, not the app's brush numbers.
    areas: [{"n", "x0", "y0", "x1", "y1"}] in 0..1 of the full picture; frame: the part the model sees, same units."""
    try:
        areas = [a for a in (areas or []) if all(k in a for k in ("x0", "y0", "x1", "y1"))][:20]
    except Exception:
        return prompt
    if not prompt or not areas:
        return prompt
    fx0, fy0, fx1, fy1 = frame
    fw, fh = max(1e-6, fx1 - fx0), max(1e-6, fy1 - fy0)
    info = []
    for i, a in enumerate(areas):
        cx = ((float(a["x0"]) + float(a["x1"])) / 2 - fx0) / fw
        cy = ((float(a["y0"]) + float(a["y1"])) / 2 - fy0) / fh
        col = "left" if cx < 0.36 else ("right" if cx > 0.64 else "")
        row = "top" if cy < 0.36 else ("bottom" if cy > 0.64 else "")
        info.append({"n": int(a.get("n") or i + 1), "cx": cx, "cy": cy, "row": row, "col": col})
    for d in info:
        d["name"] = "-".join(x for x in (d["row"], d["col"]) if x) or "centre"
    # same place name twice: tell them apart by order across the picture
    groups = {}
    for d in info:
        groups.setdefault(d["name"], []).append(d)
    for name, g in groups.items():
        if len(g) < 2:
            continue
        horiz = (max(x["cx"] for x in g) - min(x["cx"] for x in g)) >= (max(x["cy"] for x in g) - min(x["cy"] for x in g))
        g.sort(key=lambda x: x["cx"] if horiz else x["cy"])
        words = (["leftmost", "rightmost"] if horiz else ["upper", "lower"]) if len(g) == 2 else None
        for k, d in enumerate(g):
            if words:
                d["name"] = words[k] + " " + name
            else:
                d["name"] = "%s %s" % (["1st", "2nd", "3rd"][k] if k < 3 else "%dth" % (k + 1), name) + \
                            (" from the left" if horiz else " from the top")
    by_n = {d["n"]: d for d in info}
    for a, d in zip(areas, info):
        for extra in a.get("also") or []:
            by_n.setdefault(int(extra), d)
    count = max(by_n) if by_n else 0
    shown = len(info)
    num = r"(\d+|one|two|three|four|five|six|seven|eight|nine|ten|\d+(?:st|nd|rd|th))"
    ordw = r"(first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|last|\d+(?:st|nd|rd|th))"

    def place(n):
        d = by_n.get(n)
        if not d:
            return None
        if marked:
            if shown < 2:
                return "the outlined area"
            return ("outlined area %d (%s)" % (d["n"], d["name"])) if numbered else ("the %s outlined area" % d["name"])
        return "the %s painted area" % d["name"]

    def sub_a(m):
        r = place(_area_num(m.group(1), count))
        if not r:
            return m.group(0)
        before = m.string[:m.start()].rstrip(" ")
        sentence_start = not before or before[-1] in ".!?:\n"
        return r[0].upper() + r[1:] if sentence_start else r

    out = re.sub(r"(?i)\b(?:the\s+)?" + ordw + r"\s+" + _AREA_NOUN + r"\b", sub_a, prompt)
    out = re.sub(r"(?i)\b(?:the\s+)?" + _AREA_NOUN + r"\s*(?:number|no\.?|#)?\s*" + num + r"\b", sub_a, out)
    if out != prompt:
        log.info("area refs: %r -> %r", prompt[:160], out[:200])
    return out


_ADD_RE = re.compile(r"(?i)\b(add|adding|place|put|insert|install|build|create|draw|include|spawn|plant|replace\b.{0,60}\bwith|"
                     r"turn\b.{0,40}\binto\s+an?|swap\b.{0,40}\bfor)\b")
_REMOVE_RE = re.compile(r"(?i)\b(remove|erase|delete|get rid of|take out|take away|clear|clean up|without)\b")
_CHANGE_RE = re.compile(r"(?i)\b(make|change|reshape|resize|enlarge|shrink|widen|narrow|wider|bigger|larger|smaller|thicker|"
                        r"thinner|slimmer|fuller|longer|shorter|taller|lift|tone|tighten|curvier|colou?r|recolou?r|darker|"
                        r"lighter|fix|adjust|straighten|smooth|sharpen|more|less|increase|decrease)\b")


# "The woman from <Picture 2> is sat on the seat…": someone or something from another picture is put into the area
_FROM_PIC = re.compile(r"(?i)\bfrom\s+<?\s*picture\s*[2-9]\s*>?")
_PLACED_FROM_PIC = re.compile(r"(?i)^\W*(?:the\s+|a\s+|an\s+|this\s+|that\s+)?(?:[\w'-]+\s+){0,3}from\s+<?\s*picture\s*[2-9]\s*>?\s+"
                              r"(?:is|are|was|now|sits?|sitting|sat|stands?|standing|stood|lies|lying|lay|leans?|leaning|"
                              r"kneels?|kneeling|knelt|crouch\w*|poses?|posing|in|on|at|by|next|beside|goes|appears?)\b")


def edit_intent(text):
    """What the person wants done in the painted area: "add" something new, "change" what's there, "remove" it,
    or "mixed". Only steers the instruction the edit model gets."""
    t = str(text or "")
    found = [k for k, rx in (("add", _ADD_RE), ("remove", _REMOVE_RE), ("change", _CHANGE_RE)) if rx.search(t)]
    if _PLACED_FROM_PIC.search(t) and "remove" not in found:
        return "add"            # a person or thing brought in from another picture is something new in the area
    if not found:
        # just a thing named ("a red sports car") means put it there; so does "the woman from <Picture 2> …"
        return "add" if (re.match(r"(?i)\s*(a|an|some|two|three|several|\d+)\b", t) or _FROM_PIC.search(t)) else "change"
    return found[0] if len(found) == 1 else "mixed"


_ADD_RULE_OLD = ("Add only what is asked, nothing else. Put it within the outline at a realistic size for the scene, "
                 "sitting naturally on or in whatever is beneath it, in the same perspective, lighting, colour, sharpness "
                 "and grain as the rest of the photo, with natural contact shadows.")
_INTENT_RULES = {
    # tested 2026-11-20: a person placed from Picture 2 came out a little too big, so a knee or the toes ran into the
    # outline and were cut off there. Ask for all of it to fit inside, with room to spare.
    "add": "Add only what is asked, nothing else. Fit all of it inside the outline: size it so every part (for a "
           "person: head, hands, knees and feet, toes included) is complete and whole within the outline with a "
           "little space to spare, and no part touches or crosses the outline. Keep it at a believable size for the "
           "scene, sitting naturally on or in whatever is beneath it, in the same perspective, lighting, colour, "
           "sharpness and grain as the rest of the photo, with natural contact shadows.",
    "change": "Change only what is asked. Everything else about the subject stays the same: identity, pose, colours, "
              "materials, patterns and texture, continuing seamlessly into the parts outside the outline so it reads "
              "as one. The change follows the subject's natural shape, with the same lighting, sharpness and grain as "
              "the rest of the photo.",
    "remove": "Take out what is asked and fill its place with what would naturally be behind it, continuing the "
              "surrounding background and light.",
}


_WRAP_HEAD = re.compile(r"(?is)^\s*Edit only inside the areas?\b[^:]{0,80}?outlined in magenta in (?:<Picture 1>|the picture):\s*")
_WRAP_TAIL = re.compile(r"(?is)\s*Everything outside the outline stays exactly as it is\.\s*The final picture shows no magenta "
                        r"outline(?: and number tags)?\.")


def unwrap_instruction(text):
    """A prompt that already carries the painted-area instruction (reused from an earlier picture, then Regenerate)
    back to the person's own words, so the instruction isn't added twice."""
    t = str(text or "")
    if not _WRAP_HEAD.match(t):
        return t
    while _WRAP_HEAD.match(t):
        t = t[_WRAP_HEAD.match(t).end():]
    for r in list(_INTENT_RULES.values()) + [_ADD_RULE_OLD]:
        t = t.replace(" " + r, "").replace(r, "")
    t = _WRAP_TAIL.sub("", t)
    return re.sub(r"[ \t]{2,}", " ", t).strip()


def inpaint_instruction(text, areas, numbered=True, intent=None):
    nums = [int(a.get("n") or i + 1) for i, a in enumerate(areas)] if isinstance(areas, list) else list(range(1, int(areas or 0) + 1))
    if len(nums) < 2:
        tag = ""
    elif numbered:
        tag = "s (numbered %s)" % ", ".join(str(x) for x in nums)
    else:
        tag = "s"
    intent = intent or edit_intent(text)
    rules = " ".join(_INTENT_RULES[k] for k in (("add", "change", "remove") if intent == "mixed" else (intent,)))
    return ("Edit only inside the area%s outlined in magenta in <Picture 1>: %s. %s Everything outside the outline "
            "stays exactly as it is. The final picture shows no magenta outline%s."
            % (tag, text.strip().rstrip(" ."), rules, " and number tags" if tag.startswith("s (") else ""))


_SAMPLERS = ("KSampler", "KSamplerAdvanced", "SamplerCustom", "SamplerCustomAdvanced")


def inpaint_noise_mask(g, inpaint, pre_id):
    """Real inpainting inside any workflow: the sampler starts from your picture and may only change the painted
    area (ComfyUI's VAE Encode + Set Latent Noise Mask). The marked picture stays the model's reference, so it
    still knows what goes where. Returns True when the workflow was rewired."""
    from PIL import Image, ImageFilter, ImageOps
    vae = next((n["inputs"].get("vae") for n in g.values() if n.get("class_type") == "VAEDecode"
                and isinstance(n.get("inputs", {}).get("vae"), list)), None)
    samplers = [k for k, n in g.items() if n.get("class_type") in _SAMPLERS
                and isinstance((n.get("inputs") or {}).get("latent_image"), list)]
    # first pass only: a second sampler that refines the first one's result is left alone
    first = [k for k in samplers if str(g[k]["inputs"]["latent_image"][0]) not in samplers]
    if not vae or not first:
        return False
    src_node = g.get(str(g[first[0]]["inputs"]["latent_image"][0])) or {}
    si = src_node.get("inputs") or {}
    x0, y0, x1, y1 = inpaint["box"]
    if isinstance(si.get("width"), int) and isinstance(si.get("height"), int):
        tw, th = si["width"], si["height"]
    else:
        # Krea 2 Edit works on a ~1 MP copy (its trained size); other models get 1.5 MP of detail
        area = 1.0e6 if any(str(n.get("class_type", "")).startswith("Krea2EditModelPatch") for n in g.values()) else 1.5e6
        k = (area / float((x1 - x0) * (y1 - y0))) ** 0.5
        tw, th = int((x1 - x0) * k), int((y1 - y0) * k)
    tw, th = max(64, tw // 16 * 16), max(64, th // 16 * 16)
    with Image.open(os.path.join(INPUT, inpaint["source"].replace("/", os.sep))) as im:
        plain = ImageOps.exif_transpose(im).convert("RGB").crop((x0, y0, x1, y1)).resize((tw, th), Image.LANCZOS)
    with Image.open(os.path.join(INPUT, inpaint["mask"].replace("/", os.sep))) as im:
        m = im.convert("L").crop((x0, y0, x1, y1)).resize((tw, th), Image.BILINEAR)
    # room around the area so new things can be completed, soft so it blends
    m = m.filter(ImageFilter.MaxFilter(max(3, (min(tw, th) // 40) | 1)))
    if inpaint.get("intent") in ("add", "mixed"):
        # something new (a person from Picture 2) may come out a touch bigger than the painting: about 4% more room
        # all round lets a toe or knee finish instead of stopping dead at the edge. Only what the new thing really
        # changed is pasted back (inpaint_blend_mask), so the room itself isn't redrawn.
        k = 4
        small = m.resize((max(8, tw // k), max(8, th // k)), Image.BILINEAR)
        small = small.filter(ImageFilter.MaxFilter(max(3, (min(tw, th) // (24 * k)) * 2 + 1)))
        from PIL import ImageChops
        m = ImageChops.lighter(m, small.resize((tw, th), Image.BILINEAR).point(lambda v: 255 if v > 127 else 0))
    m = m.filter(ImageFilter.GaussianBlur(max(2, min(tw, th) / 120)))
    folder = os.path.join(INPUT, INPUT_SUB, "_inpaint")
    plain.save(os.path.join(folder, "%s_plain.png" % pre_id))
    m.convert("RGB").save(os.path.join(folder, "%s_nmask.png" % pre_id))
    g["ip_plain"] = {"class_type": "LoadImage", "inputs": {"image": "%s/_inpaint/%s_plain.png" % (INPUT_SUB, pre_id)},
                     "_meta": {"title": "Inpaint: your picture"}}
    g["ip_mask"] = {"class_type": "LoadImageMask", "inputs": {"image": "%s/_inpaint/%s_nmask.png" % (INPUT_SUB, pre_id),
                    "channel": "red"}, "_meta": {"title": "Inpaint: painted area"}}
    g["ip_enc"] = {"class_type": "VAEEncode", "inputs": {"pixels": ["ip_plain", 0], "vae": vae}, "_meta": {"title": "Inpaint: encode"}}
    g["ip_noise"] = {"class_type": "SetLatentNoiseMask", "inputs": {"samples": ["ip_enc", 0], "mask": ["ip_mask", 0]},
                     "_meta": {"title": "Inpaint: only change the painted area"}}
    for k in first:
        g[k]["inputs"]["latent_image"] = ["ip_noise", 0]
        if "denoise" in g[k]["inputs"]:
            g[k]["inputs"]["denoise"] = 1.0
    # Krea 2 Edit copies its reference picture pixel by pixel: give that channel the CLEAN cut-out (the magenta
    # outline would be copied into the result). The grounded text encoder keeps the marked picture, so it still
    # reads where the outlined area is.
    for n in g.values():
        if str(n.get("class_type", "")).startswith("Krea2EditModelPatch"):
            ins = n["inputs"]
            if "source_image" in ins:
                ins["source_image"] = ["ip_plain", 0]
            ins["source_latent"] = ["ip_enc", 0]
            if "target_latent" in ins:
                ins["target_latent"] = ["ip_noise", 0]
    log.info("inpaint: rewired %s to change only the painted area (%dx%d)", ",".join(first), tw, th)
    inpaint["work_size"] = [int(tw), int(th)]    # the size the model really works at (the result may be scaled up)
    return True


def inpaint_frame(inpaint):
    """The part of the picture the edit model sees (the cut-out), in 0..1."""
    try:
        x0, y0, x1, y1 = inpaint["box"]
        w, h = inpaint["size"]
        return (x0 / w, y0 / h, x1 / w, y1 / h)
    except Exception:
        return (0.0, 0.0, 1.0, 1.0)


def merge_areas(mask, areas):
    """Brush strokes that overlap or touch make one shape: give it one number. Returns areas with "also": the other
    brush numbers that now point at it (so "brush 2" still finds it)."""
    areas = [dict(a) for a in (areas or []) if all(k in a for k in ("x0", "y0", "x1", "y1"))]
    if len(areas) < 2:
        return areas
    try:
        import numpy as np
        from scipy import ndimage
        from PIL import Image
        k = 512.0 / max(mask.size)
        w, h = max(8, int(mask.width * k)), max(8, int(mask.height * k))
        lab, n = ndimage.label(np.asarray(mask.resize((w, h), Image.NEAREST)) > 100)
        if n < 1:
            return areas
        def comp(a):
            x0, y0 = int(float(a["x0"]) * w), int(float(a["y0"]) * h)
            x1, y1 = max(x0 + 1, int(float(a["x1"]) * w)), max(y0 + 1, int(float(a["y1"]) * h))
            v = lab[y0:y1, x0:x1].ravel()
            v = v[v > 0]
            return int(np.bincount(v).argmax()) if v.size else -1 - id(a) % 1000
        out, seen = [], {}
        for i, a in enumerate(areas):
            a.setdefault("n", i + 1)
            c = comp(a)
            if c in seen:
                m = seen[c]
                m["also"] = m.get("also", []) + [int(a["n"])]
                for kk, f in (("x0", min), ("y0", min), ("x1", max), ("y1", max)):
                    m[kk] = f(float(m[kk]), float(a[kk]))
            else:
                seen[c] = a
                out.append(a)
        # each shape keeps the number of its first brush (what the chips show); the others point at it
        return out
    except Exception:
        return areas


def inpaint_mark(crop, mask_crop, areas, box, size, numbers=True):
    """Outline the painted areas in magenta and, when there are several, give each a small numbered tag on its
    outline, so an instruction-edit model knows exactly where to change. The inside is NOT covered: the model has
    to see the person / thing that is there to reshape it (a tint gets kept and drawn under). Returns the picture."""
    from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont
    marked = crop.copy()
    w = max(3, (min(crop.size) // 200) | 1)
    ring = ImageChops.subtract(mask_crop.filter(ImageFilter.MaxFilter(w)), mask_crop.filter(ImageFilter.MinFilter(w)))
    marked.paste((255, 0, 255), mask=ring)
    areas = [x for x in (areas or []) if all(k in x for k in ("x0", "y0", "x1", "y1"))]
    if numbers and len(areas) > 1:
        d = ImageDraw.Draw(marked)
        cx0, cy0 = box[0], box[1]
        W, H = size
        for i, ar in enumerate(areas):
            ax0, ay0 = float(ar["x0"]) * W - cx0, float(ar["y0"]) * H - cy0
            ax1, ay1 = float(ar["x1"]) * W - cx0, float(ar["y1"]) * H - cy0
            fs = int(max(18, min(crop.size) * 0.045))
            try:
                font = ImageFont.truetype("arialbd.ttf", fs)
            except Exception:
                font = ImageFont.load_default()
            txt = str(int(ar.get("n") or i + 1))
            # a small magenta tag on the area's own edge: the painted point nearest its top-left (cleaned off later)
            tx, ty = max(0, ax0), max(0, ay0)
            try:
                bx0, by0 = int(max(0, ax0)), int(max(0, ay0))
                bx1, by1 = int(min(crop.width, ax1)), int(min(crop.height, ay1))
                sub = mask_crop.crop((bx0, by0, bx1, by1)).resize((max(1, (bx1 - bx0) // 8), max(1, (by1 - by0) // 8)))
                pts = [(x, y) for y in range(sub.height) for x in range(sub.width) if sub.getpixel((x, y)) > 100]
                if pts:
                    px, py = min(pts, key=lambda q: q[0] + q[1])
                    tx, ty = bx0 + px * 8, by0 + py * 8
            except Exception:
                pass
            r = fs * 0.75
            d.rounded_rectangle([tx, ty, tx + 2 * r, ty + 2 * r], radius=r * 0.4, fill=(255, 0, 255))
            d.text((tx + r, ty + r), txt, font=font, fill=(255, 255, 255), anchor="mm")
    return marked


def inpaint_prepare(job_id, image_rel, mask_data, pad=0.35, areas=None, numbers=True, explicit=False, mark=True):
    """Cut out the painted area of Picture 1 (with margin) as a new input; return (crop_rel, info)."""
    import base64
    from PIL import Image, ImageOps
    raw = base64.b64decode(str(mask_data).split(",", 1)[-1])
    if len(raw) > 12 * 1024 * 1024:
        raise ValueError("That mask is too large.")
    src_full = os.path.abspath(os.path.join(INPUT, image_rel.replace("/", os.sep)))
    with Image.open(src_full) as im:
        src = ImageOps.exif_transpose(im).convert("RGB")
    m = Image.open(io.BytesIO(raw)).convert("L")
    if m.size != src.size:
        m = m.resize(src.size, Image.BILINEAR)
    m = m.point(lambda v: 255 if v > 40 else 0)
    box = m.getbbox()
    if not box:
        raise ValueError("Paint over the area you want to change first.")
    x0, y0, x1, y1 = box
    bw, bh = x1 - x0, y1 - y0
    padx = max(64, int(bw * pad))
    pady = max(64, int(bh * pad))
    cx0, cy0 = max(0, x0 - padx), max(0, y0 - pady)
    cx1, cy1 = min(src.width, x1 + padx), min(src.height, y1 + pady)
    # keep the cut-out between 2:1 and 1:2: edit models re-frame (shift / zoom) very wide or tall strips
    for _ in range(2):
        if (cx1 - cx0) < (cy1 - cy0) / 2:
            extra = int(((cy1 - cy0) / 2 - (cx1 - cx0)) / 2) + 1
            cx0, cx1 = max(0, cx0 - extra), min(src.width, cx1 + extra)
        if (cy1 - cy0) < (cx1 - cx0) / 2:
            extra = int(((cx1 - cx0) / 2 - (cy1 - cy0)) / 2) + 1
            cy0, cy1 = max(0, cy0 - extra), min(src.height, cy1 + extra)
            if cy1 - cy0 < (cx1 - cx0) / 2 and cy0 == 0:
                cy1 = min(src.height, cy0 + int((cx1 - cx0) / 2))
            if cy1 - cy0 < (cx1 - cx0) / 2 and cy1 == src.height:
                cy0 = max(0, cy1 - int((cx1 - cx0) / 2))
    folder = os.path.join(INPUT, INPUT_SUB, "_inpaint")
    os.makedirs(folder, exist_ok=True)
    crop_name = "%s_crop.png" % job_id
    mask_name = "%s_mask.png" % job_id
    crop = src.crop((cx0, cy0, cx1, cy1))
    if not explicit:                       # areas you made yourself (Separate) are never joined
        areas = merge_areas(m, areas)
    marked = False
    if mark:
        try:
            crop = inpaint_mark(crop, m.crop((cx0, cy0, cx1, cy1)), areas, (cx0, cy0), src.size, numbers)
            marked = True
        except Exception as e:
            log.warning("inpaint marking skipped: %s", e)
    crop.save(os.path.join(folder, crop_name))
    m.save(os.path.join(folder, mask_name))
    crop_mp = (cx1 - cx0) * (cy1 - cy0) / 1e6
    info = {"box": [cx0, cy0, cx1, cy1], "mask": INPUT_SUB + "/_inpaint/" + mask_name, "source": image_rel,
            "size": [src.width, src.height], "crop_mp": round(crop_mp, 3), "area": [x0, y0, x1, y1], "marked": marked,
            "numbered": bool(marked and numbers and len(areas or []) > 1), "areas": areas}
    return INPUT_SUB + "/_inpaint/" + crop_name, info


_live_bg = {}


def inpaint_live(job, preview):
    """While an inpaint runs, show the cut-out's live preview inside the whole picture (so the stage keeps the
    picture's own shape instead of the cut-out's, e.g. a wide strip)."""
    try:
        from PIL import Image, ImageOps
        info = job["inpaint"]
        key = job["id"]
        if key not in _live_bg:
            src = os.path.abspath(os.path.join(INPUT, info["source"].replace("/", os.sep)))
            with Image.open(src) as im:
                bg = ImageOps.exif_transpose(im).convert("RGB")
            bg.thumbnail((1280, 1280))
            _live_bg.clear()
            _live_bg[key] = bg
        bg = _live_bg[key].copy()
        k = bg.width / float(info["size"][0])
        x0, y0, x1, y1 = [int(round(v * k)) for v in info["box"]]
        with Image.open(io.BytesIO(preview)) as pv:
            patch = pv.convert("RGB").resize((max(1, x1 - x0), max(1, y1 - y0)))
        bg.paste(patch, (x0, y0))
        out = io.BytesIO()
        bg.save(out, "JPEG", quality=82)
        return out.getvalue()
    except Exception:
        return None


def inpaint_align(orig, edited, mask):
    """Some edit models (Qwen Edit especially) zoom or shift the whole picture a little. Find that zoom and shift
    from the parts outside your area and undo it, so the edit lands exactly where you painted. Returns the
    re-aligned edited picture (or the same one when it was already aligned)."""
    try:
        import numpy as np
        from PIL import Image, ImageFilter
    except Exception:
        return edited
    W, H = orig.size
    k = 384.0 / max(W, H)
    w, h = max(16, int(W * k)), max(16, int(H * k))
    O = np.asarray(orig.convert("L").resize((w, h), Image.BILINEAR), dtype=np.float64)
    E0 = edited.convert("L").resize((w, h), Image.BILINEAR)
    keep = np.asarray(mask.resize((w, h), Image.BILINEAR).filter(ImageFilter.MaxFilter(9)), dtype=np.float64) < 20
    win = np.outer(np.hanning(h), np.hanning(w)) * keep
    def prep(a):
        a = a - a[keep].mean() if keep.any() else a - a.mean()
        return a * win
    Of = np.fft.fft2(prep(O))
    cx, cy = w / 2.0, h / 2.0
    def score(sc):
        Es = E0.transform((w, h), Image.AFFINE, (sc, 0, cx * (1 - sc), 0, sc, cy * (1 - sc)), Image.BILINEAR)
        Ea = np.asarray(Es, dtype=np.float64)
        R = Of * np.conj(np.fft.fft2(prep(Ea)))
        r = np.real(np.fft.ifft2(R / (np.abs(R) + 1e-9)))
        iy, ix = np.unravel_index(np.argmax(r), r.shape)
        dy = iy - h if iy > h // 2 else iy
        dx = ix - w if ix > w // 2 else ix
        return r[iy, ix], -dx, -dy
    best = (score(1.0), 1.0)
    for sc in np.arange(0.80, 1.2001, 0.01):
        if abs(sc - 1.0) < 1e-6:
            continue
        r = score(float(sc))
        if r[0] > best[0][0]:
            best = (r, float(sc))
    (peak, dx, dy), sc = best
    ident = score(1.0)
    if (abs(sc - 1.0) < 0.005 and dx == 0 and dy == 0) or peak < ident[0] * 1.15:
        return edited
    # a model that re-framed a little: believable. Anything bigger means it redrew the picture: don't "fix" that
    if not (0.9 <= sc <= 1.1) or abs(dx) > w * 0.06 or abs(dy) > h * 0.06:
        log.info("inpaint: alignment not applied (zoom %.2f, shift %d,%d looks like a redraw)", sc, dx, dy)
        return edited
    # edited pixel for original position x:  sc * (x + d - c) + c   (full-size units)
    f = W / float(w)
    DX, DY, CX, CY = dx * f, dy * f, W / 2.0, H / 2.0
    # finer pass: at higher resolution, measure what shift is left (to a fraction of a pixel) and add it
    try:
        k2 = min(1.0, 1280.0 / max(W, H))
        w2, h2 = max(16, int(W * k2)), max(16, int(H * k2))
        f2 = W / float(w2)
        O2 = np.asarray(orig.convert("L").resize((w2, h2), Image.BILINEAR), dtype=np.float64)
        A2 = edited.convert("L").transform((W, H), Image.AFFINE, (sc, 0, sc * (DX - CX) + CX, 0, sc, sc * (DY - CY) + CY),
                                           Image.BILINEAR).resize((w2, h2), Image.BILINEAR)
        A2 = np.asarray(A2, dtype=np.float64)
        keep2 = np.asarray(mask.resize((w2, h2), Image.BILINEAR).filter(ImageFilter.MaxFilter(15)), dtype=np.float64) < 20
        win2 = np.outer(np.hanning(h2), np.hanning(w2)) * keep2
        pa = lambda a: (a - (a[keep2].mean() if keep2.any() else a.mean())) * win2
        R = np.fft.fft2(pa(O2)) * np.conj(np.fft.fft2(pa(A2)))
        r = np.real(np.fft.ifft2(R / (np.abs(R) + 1e-9)))
        iy, ix = np.unravel_index(np.argmax(r), r.shape)
        def sub(c, n, get):
            l, m0, rr = get((c - 1) % n), get(c), get((c + 1) % n)
            den = l - 2 * m0 + rr
            return c + (0.5 * (l - rr) / den if abs(den) > 1e-12 else 0.0)
        fy = sub(iy, h2, lambda j: r[j, ix]); fx = sub(ix, w2, lambda j: r[iy, j])
        fy = fy - h2 if fy > h2 / 2 else fy
        fx = fx - w2 if fx > w2 / 2 else fx
        if abs(fx) < 8 and abs(fy) < 8:
            DX -= fx * f2 / sc
            DY -= fy * f2 / sc
    except Exception:
        pass
    log.info("inpaint: re-aligned the model's result (zoom %.2f, shift %d,%d px)", sc, int(DX), int(DY))
    print("ALIGN", sc, DX, DY) if os.environ.get("ALIGN_DEBUG") else None
    data_ = (sc, 0, sc * (DX - CX) + CX, 0, sc, sc * (DY - CY) + CY)
    moved_img = edited.transform((W, H), Image.AFFINE, data_, Image.BICUBIC)
    inside = Image.new("L", edited.size, 255).transform((W, H), Image.AFFINE, data_, Image.NEAREST)
    out = orig.copy()                       # edges the shifted result doesn't cover keep the original
    out.paste(moved_img, (0, 0), inside)
    return out


def _box_blur_axis(a, rad, axis):
    """Mean over 2*rad+1 values along one axis (edges repeated), with a running sum."""
    import numpy as np
    if rad < 1:
        return a
    pad = [(0, 0)] * a.ndim
    pad[axis] = (rad + 1, rad)
    c = np.cumsum(np.pad(a, pad, mode="edge"), axis=axis, dtype=np.float64)
    n = a.shape[axis]
    hi = np.take(c, np.arange(2 * rad + 1, 2 * rad + 1 + n), axis=axis)
    lo = np.take(c, np.arange(0, n), axis=axis)
    return ((hi - lo) / (2 * rad + 1)).astype(np.float32)


def _soft_blur(a, sigma):
    """Gaussian-like blur of a float array (three box passes per axis; no scipy needed)."""
    if sigma <= 0.3:
        return a
    rad = max(1, int(round(((12 * sigma * sigma / 3.0) + 1) ** 0.5 / 2)))
    for _ in range(3):
        a = _box_blur_axis(_box_blur_axis(a, rad, 0), rad, 1)
    return a


def inpaint_detail_restore(orig, edited, scale, mask=None):
    """An edit made smaller than your cut-out (e.g. 1.5 MP for a 6 MP area of a phone photo) comes back soft when it's
    stretched to size. Where the edited picture still has the SAME structure as the original (the same edges and
    texture, maybe in a new colour), put the original's fine detail back; new things (a new object, a changed shape)
    have a different structure there and are left exactly as the model made them. Only inside your area (+ margin)."""
    if scale < 1.2:
        return edited
    import numpy as np
    from PIL import Image, ImageFilter
    W, H = edited.size
    x0, y0, x1, y1 = 0, 0, W, H
    if mask is not None:
        bb = mask.point(lambda v: 255 if v > 20 else 0).getbbox()
        if not bb:
            return edited
        g = int(max(W, H) * 0.05 + 8 * scale)
        x0, y0, x1, y1 = max(0, bb[0] - g), max(0, bb[1] - g), min(W, bb[2] + g), min(H, bb[3] + g)
    O = np.asarray(orig.crop((x0, y0, x1, y1)).convert("RGB"), dtype=np.float32)
    E = np.asarray(edited.crop((x0, y0, x1, y1)).convert("RGB"), dtype=np.float32)
    lum = lambda a: a[..., 0] * 0.299 + a[..., 1] * 0.587 + a[..., 2] * 0.114
    OL, EL = lum(O), lum(E)
    r = 0.6 * scale                               # detail finer than this is what the stretched edit lacks
    hf_o, hf_e = OL - _soft_blur(OL, r), EL - _soft_blur(EL, r)
    band = lambda L: _soft_blur(L, r) - _soft_blur(L, 4 * r)     # structure (a new colour / brightness still matches)
    bo, be = band(OL), band(EL)
    norm = _soft_blur(np.abs(bo), 2 * r) + _soft_blur(np.abs(be), 2 * r) + 3.0
    d = _soft_blur(np.abs(bo - be), 1.5 * r) / norm
    s = _soft_blur(np.clip(1.0 - (d - 0.12) / 0.25, 0.0, 1.0), r)
    out = np.clip(E + (s * (hf_o - hf_e))[..., None], 0, 255).astype(np.uint8)
    res = edited.copy()
    res.paste(Image.fromarray(out), (x0, y0))
    log.info("inpaint: restored fine detail (edit was made %.1fx smaller; %.0f%% of the area matched)", scale, 100 * s.mean())
    return res


def inpaint_tone_match(orig, edited, mask):
    """Edit models shift colour and contrast a little. Measure that in a band just outside your area (where the
    edit and the original should look the same) and correct the whole edit, so fabric, skin and ground match."""
    try:
        import numpy as np
        from PIL import Image, ImageFilter
    except Exception:
        return edited
    W, H = orig.size
    k = min(1.0, 768.0 / max(W, H))
    w, h = max(8, int(W * k)), max(8, int(H * k))
    mk = mask.resize((w, h), Image.BILINEAR).point(lambda v: 255 if v > 100 else 0)
    near = mk.filter(ImageFilter.MaxFilter(5))
    far = near
    for _ in range(max(1, int(min(w, h) * 0.06) // 4)):
        far = far.filter(ImageFilter.MaxFilter(9))
    ring = (np.asarray(far) > 0) & ~(np.asarray(near) > 0)
    if ring.sum() < 200:
        return edited
    o = np.asarray(orig.resize((w, h), Image.BILINEAR), dtype=np.float64)[ring]
    e = np.asarray(edited.resize((w, h), Image.BILINEAR), dtype=np.float64)[ring]
    mo, me = o.mean(0), e.mean(0)
    so, se = o.std(0) + 1e-6, e.std(0) + 1e-6
    gain = np.clip(so / se, 0.85, 1.18)
    if np.all(np.abs(mo - me) < 1.5) and np.all(np.abs(gain - 1) < 0.02):
        return edited
    if np.any(np.abs(mo - me) > 14):
        return edited                       # that's different content around the area, not a colour drift
    arr = np.asarray(edited, dtype=np.float64)
    arr = (arr - me) * gain + me + np.clip(mo - me, -25, 25)
    log.info("inpaint: matched tone (shift %s)", np.round(mo - me, 1).tolist())
    return Image.fromarray(np.clip(arr, 0, 255).astype("uint8"))


def face_skin_match(ref, edited, mask, face_box=None):
    """A face taken from another picture keeps that person's complexion and studio light, so it doesn't match the body
    it now sits on. Re-tone the NEW skin to the skin that was there before (step 1's revealed face: the body's own tone,
    in the photo's light) and give it the photo's grain.
    - target colour: the centre of the face box found in step 1 (certainly skin; a colour test can't tell this neck's
      shadowed skin from a beige wall)
    - which pixels: only those step 2 really redrew (the wall around the head barely changes and is left alone), and
      only skin-toned ones (near-black hair keeps its colour)."""
    import numpy as np
    from PIL import Image, ImageFilter
    W, H = edited.size
    if not face_box:
        return edited
    m = np.asarray(mask.convert("L").resize((W, H)), dtype=np.float64) / 255.0
    ref = ref.resize((W, H))
    R = np.asarray(ref.convert("YCbCr"), dtype=np.float64)
    E = np.asarray(edited.convert("YCbCr"), dtype=np.float64)
    fx0, fy0, fx1, fy1 = [int(v) for v in face_box]
    sx, sy = int((fx1 - fx0) * 0.2), int((fy1 - fy0) * 0.22)
    core = np.zeros((H, W), bool)
    core[max(0, fy0 + sy):min(H, fy1 - sy), max(0, fx0 + sx):min(W, fx1 - sx)] = True
    if core.sum() < 400:
        return edited
    changed = np.abs(np.asarray(edited, dtype=np.float64) - np.asarray(ref, dtype=np.float64)).mean(2) > 14
    skinlike = (E[..., 0] > 40) & (E[..., 0] < 235) & (E[..., 2] > 136)
    tgt = core
    src = core & skinlike
    if src.sum() < 400:
        return edited
    out = E.copy()
    for c in range(3):
        mr, sr = R[..., c][tgt].mean(), R[..., c][tgt].std() + 1e-6
        me, se = E[..., c][src].mean(), E[..., c][src].std() + 1e-6
        g = float(np.clip(sr / se, 0.75, 1.3))
        out[..., c] = (E[..., c] - me) * g + mr
    def hf(a):
        img = Image.fromarray(np.clip(a, 0, 255).astype("uint8"))
        return a - np.asarray(img.filter(ImageFilter.GaussianBlur(1.5)), dtype=np.float64)
    nr, ne = hf(R[..., 0])[tgt].std(), hf(E[..., 0])[src].std()
    if nr > ne + 0.3:
        out[..., 0] += np.random.default_rng(7).normal(0, (nr ** 2 - ne ** 2) ** 0.5, out[..., 0].shape)
    wt = Image.fromarray(((changed & skinlike) * 255).astype("uint8"))
    wt = wt.filter(ImageFilter.MaxFilter(5)).filter(ImageFilter.GaussianBlur(max(2, W / 250)))
    w = (np.asarray(wt, dtype=np.float64) / 255.0) * m
    blended = E * (1 - w[..., None]) + out * w[..., None]
    log.info("face skin match: Y %.0f->%.0f, Cr %.0f->%.0f, grain %.1f->%.1f", E[..., 0][src].mean(), R[..., 0][tgt].mean(),
             E[..., 2][src].mean(), R[..., 2][tgt].mean(), ne, nr)
    return Image.fromarray(np.clip(blended, 0, 255).astype("uint8"), "YCbCr").convert("RGB")


def inpaint_blend_mask(orig, edited, mask, intent=None):
    """Where to take the edit from. Your painted area, plus whatever the model changed right next to it (the rest
    of a pool's edging, the end of a path), so new things are never cut off at the brush edge. Far-away changes are
    ignored, and the edge is kept tight so it doesn't look smeared."""
    from PIL import Image, ImageChops, ImageFilter
    W, H = orig.size
    k = min(1.0, 1024.0 / max(W, H))
    w, h = max(8, int(W * k)), max(8, int(H * k))
    o, e = orig.resize((w, h), Image.BILINEAR), edited.resize((w, h), Image.BILINEAR)
    mk = mask.resize((w, h), Image.BILINEAR).point(lambda v: 255 if v > 100 else 0)
    side = min(w, h)
    # what the model really changed (small colour drift everywhere is ignored)
    # (blurred first, so re-drawn fine detail like leaves and windows doesn't count, only real new things)
    diff = ImageChops.difference(o, e).convert("L").filter(ImageFilter.GaussianBlur(max(2, max(w, h) * 0.006)))
    changed = diff.point(lambda v: 255 if v > 34 else 0)
    # and never further than about a seventh of the cut-out from your area
    cap = mk
    for _ in range(max(1, int(max(w, h) * (0.3 if intent in ("change", "mixed") else 0.15)) // 4)):
        cap = cap.filter(ImageFilter.MaxFilter(9))
    changed = ImageChops.multiply(changed, cap)
    # only changes connected to your area count: grow out from it, step by step, through changed pixels only
    # (up to about a fifth of the cut-out), so a pool keeps all its edging but unrelated changes elsewhere don't
    far = ImageChops.invert(cap)
    nz = lambda im: im.width * im.height - im.histogram()[0]
    far_px = nz(far) or 1
    moved = nz(ImageChops.multiply(diff.point(lambda v: 255 if v > 34 else 0), far))
    if moved / far_px > 0.45:   # (alignment already fixed small shifts; reshaping a body changes a lot nearby)
        # the model shifted or zoomed the whole picture: only your area can be used
        log.info("inpaint: model moved the picture (%.0f%% changed far away), strict blend", 100.0 * moved / far_px)
        strict = mk.filter(ImageFilter.MaxFilter(5)).resize((W, H), Image.BILINEAR)
        return strict.filter(ImageFilter.GaussianBlur(max(2, min(W, H) * 0.012)))
    keep = mk
    for _ in range(max(4, int(max(w, h) * 0.2) // 2)):
        grown = ImageChops.lighter(mk, ImageChops.multiply(keep.filter(ImageFilter.MaxFilter(5)), changed))
        if grown.tobytes() == keep.tobytes():
            break
        keep = grown
    # close pin-holes, drop specks
    keep = keep.filter(ImageFilter.MaxFilter(5)).filter(ImageFilter.MinFilter(5))
    # drop thin slivers that crept out along an edge (they show as stray bits), keep solid shapes
    sl = max(3, (min(w, h) // 90) | 1)
    keep = keep.filter(ImageFilter.MinFilter(sl)).filter(ImageFilter.MaxFilter(sl))
    keep = ImageChops.lighter(keep, mk)
    # a slight grow and a short soft edge, at full size
    keep = keep.filter(ImageFilter.MaxFilter(3)).resize((W, H), Image.BILINEAR)
    soft = 0.01 if intent in ("change", "mixed") else 0.006       # a subject blends over a slightly wider edge
    alpha = keep.filter(ImageFilter.GaussianBlur(max(1.5, min(W, H) * soft)))
    # where the edit and the original are very different (red dress vs white floor), a soft edge mixes them into a
    # see-through ghost: there, the edge is made crisp; where they're alike (fabric to fabric) it stays soft
    strong = diff.point(lambda v: 255 if v > 55 else 0).resize((W, H), Image.BILINEAR)
    hard = alpha.point(lambda v: 255 if v > 110 else 0).filter(ImageFilter.GaussianBlur(max(1.0, min(W, H) * 0.0015)))
    return Image.composite(hard, alpha, strong)


def outline_band(mask_crop):
    """Where the magenta outline was drawn (mark_areas: a ring along the painted area's edge), a little wider."""
    from PIL import ImageChops, ImageFilter
    w = max(3, (min(mask_crop.size) // 200) | 1)
    k = w * 2 + 5
    binm = mask_crop.convert("L").point(lambda v: 255 if v > 127 else 0)
    return ImageChops.subtract(binm.filter(ImageFilter.MaxFilter(k)), binm.filter(ImageFilter.MinFilter(k)))


def leftover_magenta(img, src=None, band=None):
    """Where the model left the magenta marking (it drew something smaller than the area): those spots keep the
    original picture. Returns a soft mask (white = leftover magenta), a little wider so no pink fringe remains.
    With src (the original crop): also FAINT copies of the outline - pixels that turned pinker than they were. Krea
    copies its reference closely and left a pale pink frame on a gray backdrop that the strong test missed
    (2026-11-16, side-profile turn)."""
    from PIL import Image, ImageChops, ImageFilter
    strong = _leftover_magenta_strong(img)
    if src is None:
        return strong
    W, H = img.size
    k = min(1.0, 1536.0 / max(W, H))
    size = (max(8, int(W * k)), max(8, int(H * k)))
    er, eg, eb = img.resize(size, Image.BILINEAR).split()
    sr, sg, sb = src.convert("RGB").resize(size, Image.BILINEAR).split()
    # pinkness = red over green and blue over green; how much MORE pink than the original is each pixel
    d_rg = ImageChops.subtract(ImageChops.subtract(er, eg), ImageChops.subtract(sr, sg))
    d_bg = ImageChops.subtract(ImageChops.subtract(eb, eg), ImageChops.subtract(sb, sg))
    faint = ImageChops.multiply(d_rg.point(lambda v: 255 if v > 9 else 0), d_bg.point(lambda v: 255 if v > 7 else 0))
    if band is not None:
        # right where the outline was drawn even a trace of extra pink is the copied outline
        near = ImageChops.multiply(d_rg.point(lambda v: 255 if v > 2 else 0), d_bg.point(lambda v: 255 if v > 1 else 0))
        near = ImageChops.multiply(near, band.convert("L").resize(size, Image.BILINEAR).point(lambda v: 255 if v > 0 else 0))
        faint = ImageChops.lighter(faint, near)
    if not faint.getbbox():
        return strong
    faint = faint.filter(ImageFilter.MaxFilter(5))          # the whole width of the line, plus its soft edge
    faint = faint.resize((W, H), Image.BILINEAR).filter(ImageFilter.GaussianBlur(max(1.0, min(W, H) * 0.002)))
    return ImageChops.lighter(strong, faint)


def _leftover_magenta_strong(img):
    from PIL import Image, ImageChops, ImageFilter
    W, H = img.size
    k = min(1.0, 1536.0 / max(W, H))
    sm = img.resize((max(8, int(W * k)), max(8, int(H * k))), Image.BILINEAR)
    r, g, b = sm.split()
    rg = ImageChops.subtract(r, g)
    bg = ImageChops.subtract(b, g)
    # magenta: red and blue both well above green, and blue not far below red
    hit = ImageChops.multiply(rg.point(lambda v: 255 if v > 60 else 0), bg.point(lambda v: 255 if v > 45 else 0))
    hit = hit.filter(ImageFilter.MinFilter(3)).filter(ImageFilter.MaxFilter(3))    # ignore single specks
    if not hit.getbbox():
        return Image.new("L", (W, H), 0)
    hit = hit.filter(ImageFilter.MaxFilter(15)).filter(ImageFilter.MinFilter(9))   # closes over digits inside tags
    return hit.resize((W, H), Image.BILINEAR).filter(ImageFilter.GaussianBlur(max(1.5, min(W, H) * 0.003)))


NATIVE_RATIO = 2.5          # an edit over 2.5x Picture 1's pixels is made at Picture 1's scale, then upscaled
UPSCALE_MODELS = ("4x-UltraSharpV2.pth", "4x_foolhardy_Remacri.pth")


def add_graph_upscale(graph, tw, th):
    """Decode -> upscale model (4x, tiled by ComfyUI) -> exact size -> Save. Without an upscale model: exact size
    with lanczos. Replaces whatever fed the Save node."""
    save = next((k for k, v in graph.items() if v.get("class_type") == "SaveImage"), None)
    dec = next((k for k, v in graph.items() if v.get("class_type") == "VAEDecode"), None)
    if not save or not dec:
        return False
    src = [dec, 0]
    try:
        names = combo_list(object_info(), "UpscaleModelLoader", "model_name") or []
    except Exception:
        names = []
    pick = next((n for want in UPSCALE_MODELS for n in names if os.path.basename(n.replace("\\", "/")) == want), None)
    if pick:
        graph["cs_up_load"] = {"class_type": "UpscaleModelLoader", "inputs": {"model_name": pick},
                               "_meta": {"title": "Upscale model"}}
        graph["cs_up_run"] = {"class_type": "ImageUpscaleWithModel", "inputs": {"upscale_model": ["cs_up_load", 0], "image": src},
                              "_meta": {"title": "Upscale"}}
        src = ["cs_up_run", 0]
    graph["cs_up_size"] = {"class_type": "ImageScale", "inputs": {"upscale_method": "lanczos", "width": int(tw), "height": int(th),
                                                                  "crop": "disabled", "image": src},
                           "_meta": {"title": "To the size you picked"}}
    graph[save]["inputs"]["images"] = ["cs_up_size", 0]
    return True


def native_upscale(job):
    """After an edit made at Picture 1's scale: it is already upscaled in the graph; where the edit kept Picture 1's
    shape, put the photo's own fine detail back wherever nothing changed (as removals do)."""
    from PIL import Image, ImageOps
    tw, th = [int(v) for v in job["hold_size"]]
    first = job["images"][0]
    path = output_path(first.get("subfolder") or "", first["filename"])
    with Image.open(path) as im:
        out = im.convert("RGB")
    with Image.open(os.path.join(INPUT, (job.get("source_images") or [""])[0].replace("/", os.sep))) as im:
        src = ImageOps.exif_transpose(im).convert("RGB")
    if out.size != (tw, th):
        out = out.resize((tw, th), Image.LANCZOS)
    same_shape = abs((tw / float(th)) / (src.width / float(src.height)) - 1.0) < 0.03
    made = job.get("made_size") or [src.width, src.height]
    if same_shape:
        out = inpaint_detail_restore(src.resize((tw, th), Image.LANCZOS), out, tw / float(made[0] or tw))
    name = "edit_%s.png" % job["id"]
    sub = (first.get("subfolder") or APP_OUT).replace("\\", "/")
    out.save(os.path.join(OUTPUT, sub.replace("/", os.sep), name))
    job["images"] = [{"filename": name, "subfolder": sub, "type": "output", "kind": "image"}] + job["images"][1:]
    job["width"], job["height"] = tw, th


def removal_upscale(job):
    """A removal made small (MiniMax H3 only removes reliably at about 2 MP: bigger, it copies Picture 1 and keeps the
    person) is brought back to the size you picked, with the photo's own fine detail wherever nothing was removed."""
    from PIL import Image, ImageOps
    tw, th = [int(v) for v in job["hold_size"]]
    first = job["images"][0]
    path = output_path(first.get("subfolder") or "", first["filename"])
    with Image.open(path) as im:
        small = im.convert("RGB")
    if small.width >= tw * 0.95:
        return
    with Image.open(os.path.join(INPUT, (job.get("source_images") or [""])[0].replace("/", os.sep))) as im:
        src = ImageOps.exif_transpose(im).convert("RGB")
    up = small.resize((tw, th), Image.LANCZOS)
    ref = src if src.size == (tw, th) else src.resize((tw, th), Image.LANCZOS)
    up = inpaint_detail_restore(ref, up, tw / float(small.width))
    name = "removal_%s.png" % job["id"]
    sub = (first.get("subfolder") or APP_OUT).replace("\\", "/")
    up.save(os.path.join(OUTPUT, sub.replace("/", os.sep), name))
    job["images"] = [{"filename": name, "subfolder": sub, "type": "output", "kind": "image"}] + job["images"][1:]
    job["width"], job["height"] = tw, th


def inpaint_finish(job):
    """Blend the edited close-up back into the original with a soft edge; replace the job's result."""
    from PIL import Image, ImageChops, ImageFilter, ImageOps
    info = job["inpaint"]
    first = job["images"][0]
    edited_path = output_path(first.get("subfolder") or "", first["filename"])
    cx0, cy0, cx1, cy1 = info["box"]
    with Image.open(edited_path) as im:
        made_at = im.size                  # the size the model made it at (often smaller than the cut-out)
        edited = im.convert("RGB").resize((cx1 - cx0, cy1 - cy0), Image.LANCZOS)
    with Image.open(os.path.join(INPUT, info["source"].replace("/", os.sep))) as im:
        src = ImageOps.exif_transpose(im).convert("RGB")
    with Image.open(os.path.join(INPUT, info["mask"].replace("/", os.sep))) as im:
        m = im.convert("L").crop((cx0, cy0, cx1, cy1))
    m0 = m.copy()                          # the painted area as drawn (the magenta outline ran along its edge)
    edited = inpaint_align(src.crop((cx0, cy0, cx1, cy1)), edited, m)
    edited = inpaint_tone_match(src.crop((cx0, cy0, cx1, cy1)), edited, m)
    if info.get("face_pass") and info.get("skin_retone"):
        # (off: re-toning pixels after the model caught the wall and the lips; the reference is pre-graded instead)
        try:
            fb = info.get("face_box")
            fb = [fb[0] - cx0, fb[1] - cy0, fb[2] - cx0, fb[3] - cy0] if fb else None
            edited = face_skin_match(src.crop((cx0, cy0, cx1, cy1)), edited, m, fb)
        except Exception as e:
            log.warning("face skin match skipped: %s", e)
    try:
        if info.get("face_pass"):
            raise ValueError("face pass")
        ws = info.get("work_size") or made_at      # a workflow may scale its result up before saving: use the real one
        ws = (min(ws[0], made_at[0]), min(ws[1], made_at[1]))
        scale = max((cx1 - cx0) / float(ws[0] or 1), (cy1 - cy0) / float(ws[1] or 1))
        edited = inpaint_detail_restore(src.crop((cx0, cy0, cx1, cy1)), edited, scale, m)
    except Exception as e:
        if str(e) != "face pass":
            log.warning("inpaint: detail restore skipped: %s", e)
    m = inpaint_blend_mask(src.crop((cx0, cy0, cx1, cy1)), edited, m, info.get("intent"))
    if info.get("marked"):
        m = ImageChops.subtract(m, leftover_magenta(edited, src.crop((cx0, cy0, cx1, cy1)), outline_band(m0)))
    out = src.copy()
    out.paste(edited, (cx0, cy0), m)
    name = "inpaint_%s.png" % job["id"]
    # next to the raw result, in its engine / model / type folder
    sub = (first.get("subfolder") or APP_OUT).replace("\\", "/")
    if not (sub == APP_OUT or sub.startswith(APP_OUT + "/")):
        sub = APP_OUT
    os.makedirs(os.path.join(OUTPUT, sub.replace("/", os.sep)), exist_ok=True)
    out.save(os.path.join(OUTPUT, sub.replace("/", os.sep), name))
    job["images"] = [{"filename": name, "subfolder": sub, "type": "output", "kind": "image"}] + job["images"][1:]
    job["width"], job["height"] = src.width, src.height


def _clean_request(data):
    """Wrong-typed fields (a list where text belongs, text where a dict belongs ...) become a clear 400, never a crash."""
    for k in ("pe_mode", "prompt", "negative", "mode", "workflow_id", "sampler_name", "scheduler", "edit_intent",
              "unet_name", "clip_name", "vae_name", "pe_clip_name"):
        v = data.get(k)
        if v is not None and not isinstance(v, str):
            if isinstance(v, (dict, list)):
                raise ValueError("That request wasn't understood (%s)." % k)
            data[k] = str(v)
    for k in ("models", "camera", "overrides"):
        if data.get(k) is not None and not isinstance(data[k], dict):
            raise ValueError("That request wasn't understood (%s)." % k)
    # a pasted book would make ComfyUI's text encoder crawl or run out of memory: say so instead
    for k, cap in (("prompt", 20000), ("negative", 8000)):
        if len(data.get(k) or "") > cap:
            raise ValueError("That %s is very long (%d characters). Please keep it under %d." % (
                "prompt" if k == "prompt" else "negative prompt", len(data[k]), cap))
    for k in ("images", "loras", "image_roles", "inpaint_areas", "videos", "audios"):
        if data.get(k) is not None and not isinstance(data[k], list):
            raise ValueError("That request wasn't understood (%s)." % k)
    return data


_WEIGHT_RX = re.compile(r"([A-Za-z][\w'-]*)\s*=\s*([+-]?\s?(?:\d*\.\d+|\d+(?:\.\d+)?))")


def strip_lora_weights(prompt):
    """'macromastia=0.4' sets that LoRA's strength in the page (static/lora_match.js); the model only reads the word."""
    if not prompt or "=" not in prompt:
        return prompt

    def one(m):
        try:
            neg = float(m.group(2).replace(" ", "")) < 0
        except ValueError:
            neg = False
        # "fat=-6" is the skinny end of a slider: the word itself would pull the other way, so it goes too
        return "" if neg else m.group(1)
    out = _WEIGHT_RX.sub(one, prompt)
    out = re.sub(r"\s*,\s*(?=,|$)", "", out)            # "light, , fat" / trailing ", "
    out = re.sub(r"(^|[.!?]\s*),\s*", r"\1", out)          # a leading comma left behind
    return re.sub(r"[ \t]{2,}", " ", out).strip()


# ------------------------------------------------------------------ Character swap (MiniMax H3 Image + BFS swap LoRA)
_swap_people_cache = {}        # (image, mtime, mp, concepts, threshold) -> people result


def swap_status():
    """What the character swap needs on this PC -> {'ready': bool, 'missing': [plain names], 'card': id}."""
    missing = []
    try:
        oi = object_info()
    except Exception:
        return {"ready": False, "missing": ["ComfyUI isn't running"], "card": CSW.CARD_ID, "comfy": False}
    if "BFSVideoSegmentPicker" not in oi or "BFSH3ImageAutoCharacterSwapConditioning" not in oi:
        missing.append("the BFS Nodes add-on")

    def has(cls, field, rx):
        try:
            return any(re.search(rx, n, re.I) for n in combo_list(oi, cls, field) or [])
        except Exception:
            return False
    if not has("LoraLoaderModelOnly", "lora_name", r"character_swap_multiple_by_color"):
        missing.append("the character swap LoRA (75 MB)")
    if not has("UNETLoader", "unet_name", r"minimax_h3_image_pruned"):
        missing.append("the MiniMax H3 Image model")
    if not has("VAELoader", "vae_name", r"minimax_h3_image_vae"):
        missing.append("the H3 Image VAE")
    if not has("CLIPLoader", "clip_name", r"qwen3vl_32b_minimax_h3"):
        missing.append("the H3 text encoder")
    if not has("CheckpointLoaderSimple", "ckpt_name", r"sam3"):
        missing.append("SAM 3.1 (finds the people)")
    return {"ready": not missing, "missing": missing, "card": CSW.CARD_ID, "comfy": True}


def _swap_base():
    _card, g = WF.get(CSW.CARD_ID)
    return g


def _run_quick(graph, timeout=240):
    """Send a small graph to the front of ComfyUI's queue and wait for its /history entry."""
    pid = str(uuid.uuid4())
    comfy("POST", "/prompt", {"prompt": graph, "client_id": CLIENT_ID, "prompt_id": pid, "front": True}, timeout=60)
    t0 = time.time()
    while time.time() - t0 < timeout:
        h = comfy("GET", "/history/" + pid, timeout=30)
        e = h.get(pid) if isinstance(h, dict) else None
        if e and (e.get("status") or {}).get("completed") is not None:
            st = e.get("status") or {}
            if st.get("status_str") == "error":
                msg = next((m[1].get("exception_message") for m in st.get("messages") or [] if m[0] == "execution_error"), "")
                raise ValueError("Finding the people failed: %s" % (str(msg).strip()[:200] or "ComfyUI error"))
            return e
        time.sleep(0.7)
    raise ValueError("Finding the people took too long (ComfyUI may be busy with another job). Try again in a moment.")


def swap_people(image, mp=2.0, settings=None):
    """Find the people in Picture 1 (SAM 3.1). Cached per picture and size."""
    s = CSW.clean_settings(settings, True)
    image = str(image or "").replace("\\", "/")
    full = os.path.abspath(os.path.join(INPUT, image.replace("/", os.sep)))
    if not image or not (full.startswith(os.path.abspath(INPUT) + os.sep) and os.path.isfile(full)):
        raise ValueError("Picture 1 wasn't found. Add it again.")
    bake_orientation_file(full)
    key = (image, os.path.getmtime(full), round(float(mp), 2), s["concepts"], s["threshold"])
    if key in _swap_people_cache:
        return _swap_people_cache[key]
    entry = _run_quick(CSW.segment_graph(_swap_base(), image, mp, s))
    res = CSW.people_from_history(entry)
    res["mp"] = round(float(mp), 2)
    _swap_people_cache[key] = res
    while len(_swap_people_cache) > 40:
        _swap_people_cache.pop(next(iter(_swap_people_cache)))
    return res


def swap_people_view(res):
    """The finder's result for the page: boxes + each person's mask as a small PNG (data URL)."""
    import base64 as _b64
    out = []
    try:
        from PIL import Image as _Im
    except Exception:
        _Im = None
    real = {p["id"] for p in CSW.real_people(res.get("people") or [])}
    for p in res.get("people") or []:
        item = {"id": p["id"], "box": p["box"], "area": round(p["area"], 4), "score": round(p["score"], 3),
                "likely": p["id"] in real, "mask": ""}
        m = p.get("mask") or {}
        if _Im and m.get("filename"):
            try:
                q = urllib.parse.urlencode({"filename": m["filename"], "subfolder": m.get("subfolder") or "",
                                            "type": m.get("type") or "temp"})
                raw = comfy("GET", "/view?" + q, timeout=30, raw=True)
                im = _Im.open(io.BytesIO(raw))
                # the picker's masks are white with the person in the alpha channel
                im = im.getchannel("A") if "A" in im.getbands() else im.convert("L")
                im.thumbnail((720, 720))
                buf = io.BytesIO()
                im.save(buf, "PNG", optimize=True)
                item["mask"] = "data:image/png;base64," + _b64.b64encode(buf.getvalue()).decode()
            except Exception as e:
                log.info("swap mask %s: %s", p["id"], e)
        out.append(item)
    return {"people": out, "width": res.get("width"), "height": res.get("height"), "mp": res.get("mp")}


def swap_route_wanted(data):
    """Should this request be made with the character swap? -> (yes, why). Picked on purpose (its card or the Swap
    pill), or the words ask to replace a person with someone from another picture (any wording) while routing is on."""
    images = [x for x in (data.get("images") or []) if str(x).strip()]
    if str(data.get("workflow_id") or "") == CSW.CARD_ID:
        return True, "picked"
    if isinstance(data.get("swap"), dict) and data["swap"].get("on") and len(images) >= 2:
        return True, "picked"
    if data.get("swap_route") is False or len(images) < 2:
        return False, ""
    if data.get("inpaint_mask") or data.get("ref_mode"):
        return False, ""
    return (True, "words") if CSW.wants_swap(data.get("prompt") or "", len(images)) else (False, "")


def submit_char_swap(data, why="picked"):
    """A character swap job: Picture 1 = the photo, Pictures 2-4 = who goes in (red, blue, green)."""
    images = [str(x).replace("\\", "/") for x in (data.get("images") or []) if str(x).strip()]
    if len(images) < 2:
        raise ValueError("A character swap needs two pictures: Picture 1 = the photo to change, Picture 2 = the new "
                         "person. Add the new person with +.")
    stt = swap_status()
    if not stt["ready"]:
        raise NeedsAction("Character swap needs a one-time setup: %s. Open Workflows, find “MiniMax H3 · "
                          "Character swap” and press Set up (it downloads and installs everything)."
                          % ", ".join(stt["missing"]), "setup", workflow_id=CSW.CARD_ID, missing=stt["missing"])
    for name in images:
        full = os.path.abspath(os.path.join(INPUT, name.replace("/", os.sep)))
        if not (full.startswith(os.path.abspath(INPUT) + os.sep) and os.path.isfile(full)):
            raise ValueError("Image %s was not found. Upload it again." % name)
        bake_orientation_file(full)
    sw = data.get("swap") if isinstance(data.get("swap"), dict) else {}
    manual = bool(sw.get("manual"))
    prompt_user = (data.get("prompt") or "").strip()
    settings = dict(sw.get("settings") or {})
    if settings.get("body") in (None, "", "auto"):
        settings["body"] = CSW.body_mode(prompt_user)
    if not settings.get("mp"):
        try:
            settings["mp"] = float(data.get("swap_mp") or 0) or CSW.DEFAULTS["mp"]
        except (TypeError, ValueError):
            settings["mp"] = CSW.DEFAULTS["mp"]
    s = CSW.clean_settings(settings, manual)
    refs = images[1:1 + CSW.MAX_PEOPLE]
    picks = {k: v for k, v in (sw.get("picks") or {}).items() if k in ("1", "2", "3") and isinstance(v, str) and v}
    seed = data.get("seed")
    if data.get("random_seed") or seed in (None, "", "random"):
        seed = random.randint(1, 2 ** 48)
    try:
        seed = int(seed)
    except (TypeError, ValueError):
        seed = random.randint(1, 2 ** 48)
    card, _g = WF.get(CSW.CARD_ID)
    prefix = out_dir(engine_label(card), "minimax_h3_image", kind_label(card)) + "/" + _seg(card["id"], "workflow")
    override = (sw.get("prompt") or "").strip() if manual and sw.get("own_prompt") else ""
    notes = []
    if why == "words":
        notes.append("Your words ask to swap a person, so this was made with MiniMax H3 · Character swap.")
    if s["body"] == "keep":
        notes.append("Keeping the original body shape (only the face, hair, skin and outfit change).")
    job = {
        "id": _new_job_id(), "mode": "edit", "media": "image", "task": "edit",
        "workflow_id": CSW.CARD_ID, "workflow_name": card.get("name") or "Character swap",
        "model_name": "MiniMax H3 Image", "prompt": prompt_user or "Character swap", "prompt_user": prompt_user,
        "prompt_sent": "", "status": "queued", "graph": None, "t": time.time(), "images": [],
        "source_images": list(images), "note": " ".join(notes), "inpaint": None, "edit_kind": "char_swap",
        "auto_assist": False, "assist_intent": "body_swap", "dialect": "minimax_h3_image", "alias_warnings": [],
        "message": "Waiting to start…", "progress": 0, "progress_max": 0, "error": "", "prompt_id": None,
        "seed": seed, "steps": s["steps"], "width": None, "height": None, "sampler_name": "euler_ancestral",
        "scheduler": "ddim_uniform", "cfg": 1, "pe": False, "camera": None, "camera_mode": None, "models": {},
        "resolution_in": "", "long_clips": None, "ref_extend_on": False, "ref_picture": images[0], "_lcp": None,
        # completed by the worker (finding the people takes a few seconds): swap_prepare()
        "swap_plan": {"image": images[0], "refs": refs, "picks": picks, "picks_mp": sw.get("picks_mp"), "settings": s,
                      "seed": seed, "override": override, "prefix": prefix, "prompt_user": prompt_user,
                      "picked_people": sw.get("people") or [],
                      "overrides": data.get("overrides") if isinstance(data.get("overrides"), dict) else {},
                      "models": data.get("models") if why == "picked" and isinstance(data.get("models"), dict) else {}},
    }
    jobs[job["id"]] = job
    order.append(job["id"])
    with q_cv:
        job_q.append(job["id"])
        q_cv.notify()
    return job


def swap_prepare(job):
    """Worker step: find the people (when needed), choose who is swapped, build the graph. Raises ValueError."""
    plan = job["swap_plan"]
    s = plan["settings"]
    job["status"] = "running"
    job["message"] = "Finding the people in Picture 1…"
    res = swap_people(plan["image"], s["mp"], s)
    people = res.get("people") or []
    if not people:
        raise ValueError("No person was found in Picture 1, so there is no one to swap. Use a photo where the person "
                         "is clearly visible.")
    picks = dict(plan.get("picks") or {})
    if picks and plan.get("picks_mp") not in (None, res.get("mp")) and plan.get("picked_people"):
        picks = CSW.remap_picks(plan["picked_people"], people, picks)       # picked at another size: same people
    ids = {p["id"] for p in people}
    picks = {k: v for k, v in picks.items() if v in ids}
    auto = not picks
    if auto:
        picks = CSW.auto_pick(people, len(plan["refs"]), plan.get("prompt_user") or "")
    ordered = [picks[k] for k in sorted(picks) if picks.get(k)][:len(plan["refs"])]
    picks = {str(i + 1): pid for i, pid in enumerate(ordered)}
    if not picks:
        raise ValueError("Couldn't tell who to swap. Tap the Swap pill and choose the person.")
    g, prompt = CSW.build_graph(_swap_base(), plan["image"], plan["refs"][:len(picks)], picks, s, plan["seed"],
                                plan.get("override") or "", plan["prefix"])
    oi = object_info()
    try:
        card, base = WF.get(CSW.CARD_ID)
        for i, m in enumerate((card.get("slots") or {}).get("models") or []):
            pick, node = (plan.get("models") or {}).get(str(i)), g.get(str(m.get("node")))
            if pick and node and pick in (combo_list(oi, m.get("class_type"), m.get("input")) or []):
                node["inputs"][m["input"]] = pick
        if plan.get("overrides"):
            WF.apply_overrides(g, plan["overrides"], WF.workflow_knobs(card, base, oi))
    except Exception as e:
        log.info("swap board values skipped: %s", e)
    try:
        WF.fix_moved_files(g, oi)
        for n_ in WF.use_installed_models(g, oi) or []:
            job["note"] = (job.get("note", "") + " " + n_).strip()
    except Exception as e:
        log.info("swap model fit skipped: %s", e)
    problems = validate_graph(g, oi, input_root=INPUT)
    if problems:
        raise explain_problems(g, problems)
    who = ", ".join("%s mark → Picture %d" % (CSW.COLORS[int(k) - 1], int(k) + 1) for k in sorted(picks))
    extra = "Swapping %d %s (%s)%s." % (len(picks), "person" if len(picks) == 1 else "people", who,
                                        ", chosen automatically" if auto else "")
    job["note"] = (job.get("note", "") + " " + extra).strip()
    job["graph"] = g
    job["prompt_sent"] = prompt
    job["swap_picks"] = picks
    job["width"], job["height"] = res.get("width"), res.get("height")



# ------------------------------------------------------------------ News page: releases + commits from GitHub
NEWS_REPO_DEFAULT = "AjCozie123/ComfyStudio"
_news_cache = {"t": 0, "data": None}


def news_remote():
    """The app's GitHub releases and latest commits (read-only, public API, cached 30 min). Never installs anything."""
    if _news_cache["data"] and time.time() - _news_cache["t"] < 1800:
        return _news_cache["data"]
    try:
        repo = UPD.release_repo() or NEWS_REPO_DEFAULT
    except Exception:
        repo = NEWS_REPO_DEFAULT
    out = {"repo": repo, "releases": [], "commits": [], "error": ""}

    def get(path):
        req = urllib.request.Request("https://api.github.com/repos/" + repo + path,
                                     headers={"Accept": "application/vnd.github+json", "User-Agent": "ComfyStudio-news"})
        with urllib.request.urlopen(req, timeout=8) as f:
            return json.loads(f.read().decode("utf-8", "replace"))
    try:
        for r in get("/releases?per_page=15") or []:
            out["releases"].append({"tag": r.get("tag_name"), "name": r.get("name") or r.get("tag_name"),
                                    "date": (r.get("published_at") or "")[:10], "url": r.get("html_url"),
                                    "body": (r.get("body") or "")[:4000]})
        for c in get("/commits?per_page=25") or []:
            msg = ((c.get("commit") or {}).get("message") or "").split("\n")[0]
            out["commits"].append({"sha": (c.get("sha") or "")[:7], "msg": msg[:200],
                                   "date": (((c.get("commit") or {}).get("author") or {}).get("date") or "")[:10],
                                   "url": c.get("html_url")})
    except Exception as e:
        out["error"] = "Couldn't reach GitHub just now (%s). The list fills in when the PC is online." % type(e).__name__
        if _news_cache["data"]:
            return _news_cache["data"]
        return out
    _news_cache.update(t=time.time(), data=out)
    return out


def submit_job(data):
    _clean_request(data)
    try:
        _sw_on, _sw_why = swap_route_wanted(data)
    except Exception as e:
        log.info("swap routing check: %s", e)
        _sw_on, _sw_why = False, ""
    if _sw_on and (_sw_why == "picked" or swap_status().get("ready")):
        return submit_char_swap(data, _sw_why)
    if data.get("prompt"):
        data["prompt"] = strip_lora_weights(data["prompt"])
        # a prompt reused from a painted-area edit already carries the instruction: back to the person's own words
        data["prompt"] = unwrap_instruction(data["prompt"])
        if data.get("auto_assist") is not False and auto_words(data):
            data["_typed"] = data["prompt"]             # what the gallery and Reuse show
            data["_typed_words"] = (UND.apply_words(data["prompt"], DATA, data.get("workflow_id") or "builtin")
                                    if data.get("understanding") is not False else data["prompt"]).strip()
            data["prompt"] = WORDS.plain_english(UND.apply_words(data["prompt"], DATA, data.get("workflow_id") or "builtin")
                                                 if data.get("understanding") is not False else data["prompt"])
    # a removal with LoRAs selected: they stay (your pick), with a plain tip about what they can do to it
    removal_note = ""
    if (data.get("images") or []) and (data.get("loras") or []) and edit_intent(data.get("prompt") or "") == "remove":
        removal_note = "Tip: if it isn't removed cleanly, try again without LoRAs (some redraw the person)."
    face_plan = None
    if str(data.get("mode") or "").strip().lower() not in ("workflow", "wf"):
        try:
            data, face_plan = two_step_plan(data)
        except Exception as e:
            log.info("two-step face plan: %s", e)
            face_plan = None
    if str(data.get("mode") or "").strip().lower() in ("workflow", "wf"):
        job = submit_workflow_job(data)
        if removal_note:
            job["note"] = ((job.get("note") or "") + " " + removal_note).strip()
        return job
    mode = (data.get("mode") or "t2i").strip().lower()
    if mode in ("text-to-image", "txt2img", "t2i"):
        mode = "t2i"
    elif mode in ("edit", "image-edit", "image_edit"):
        mode = "edit"
    else:
        raise ValueError("Choose Text to Image or Image Edit.")
    prompt = (data.get("prompt") or "").strip()
    if prompt and data.get("understanding") is not False:
        prompt = UND.apply_words(prompt, DATA, "builtin")
    if not prompt:
        raise ValueError("Enter a prompt.")
    resolution = data.get("resolution") or ("2048x2048")
    # Enhance works for new pictures AND edits. Edits get the H3 edit caption (Subject definitions + "is fully
    # preserved"), which is what keeps the rest of Picture 1 unchanged. Brush numbers are turned into place words
    # before the enhancer sees the prompt. Inpaint keeps your own words: its crop + marked-area wording is exact.
    pe = bool(data.get("pe")) and not data.get("inpaint_mask")
    pe_mode = (data.get("pe_mode") or "fast").strip().lower()
    if pe_mode not in ("fast", "quality"):
        pe_mode = "fast"
    seed = data.get("seed")
    if data.get("random_seed") or seed in (None, "", "random"):
        seed = None
    steps = data.get("steps")
    models = {k: data[k] for k in ("unet_name", "clip_name", "vae_name", "pe_clip_name", "sampler_name", "scheduler", "cfg", "denoise", "weight_dtype", "clip_type", "ref_megapixels") if k in data and data[k] not in (None, "")}
    alias_info = {"text": prompt, "refs": [], "warnings": []}
    input_size = None
    pe_clip_used, pe_small = PE.pe_clip_choose(pe_mode, _clip_names(), models.get("pe_clip_name") or graphs.DEFAULTS["pe_clip_name"], data.get("pe_clip_choice"))
    pe_models = dict(models)
    pe_models["pe_clip_name"] = pe_clip_used
    ref_mode = bool(data.get("ref_mode")) and mode == "edit"
    edit_kind = "ref" if ref_mode else mode
    # Auto Prompt Assist is on by default for Edit / Reference mode; off for t2i unless the client sends true.
    if "auto_assist" in data:
        auto_assist = bool(data.get("auto_assist"))
    else:
        auto_assist = mode == "edit"
    if data.get("inpaint_mask"):
        auto_assist = False      # the inpaint instruction says what to do; extra rules contradicted it
    roles = data.get("image_roles") if data.get("image_roles") is not None else data.get("roles")
    if roles is None:
        roles = []
    camera = CAMERA.normalize_camera(data.get("camera") or {})
    if camera and mode == "edit" and not data.get("ref_mode"):
        camera = CAMERA.filter_for_edit(camera, CAMERA.edit_family(builtin=True))
    pe_system_extra = ""
    pe_task_extra = ""
    assist_info = {"prompt": prompt, "added": False, "roles": {}, "notes": []}
    inpaint = None
    orig_images = None
    prompt_user = prompt
    prompt_sent = prompt
    hold_size, size_note, native_from = None, "", None
    outpaint, boosted, boost_notes = None, False, []
    if mode == "t2i":
        images = []
        if auto_assist or camera:
            assist_info = ASSIST.build_assist_prompt(
                prompt_user, image_roles=roles, n_images=0, ref_mode=False,
                enabled=bool(auto_assist), camera=camera, mode="t2i", plain=auto_words(data), family="minimax_h3_image",
            )
            prompt_sent = assist_info.get("prompt") or prompt_user
        if guard_on(data, "keep_clothing", 0) and (assist_info or {}).get("intent") not in ("body_swap", "subject_into_environment", "clothing_transfer"):
            prompt_sent, _cg = CG.apply(prompt_sent, data.get("prompt") or "", "edit" if mode == "edit" else "t2i",
                                        undressed=pic_undressed(data.get("images")) if mode == "edit" else False)
        prompt_sent, _hg = CG.apply_headgear(prompt_sent, data.get("prompt") or "", "edit" if mode == "edit" else "t2i")
        if data.get("understanding") is not False:
            prompt_sent = UND.apply_extra(prompt_sent, DATA, "builtin")
        hold = mode == "edit" and guard_on(data, "keep_clothing", len(images or []))
        prompt_sent = head_cover_final(prompt_sent, data.get("prompt") or "", edit=(mode == "edit"), hold=hold,
                                       undressed=hold and pic_undressed(data.get("images")))
        prompt_sent = lora_trigger_prompt(prompt_sent, data.get("loras"))
        graph, meta = build_main_graph(mode, prompt_sent, resolution, seed, steps, models, images, input_size, ref_mode=False)
        apply_file_choices(graph, "builtin")
    else:
        images = list(data.get("images") or [])
        images = [str(x).replace("\\", "/") for x in images if str(x).strip()]
        if not images:
            raise ValueError("Add at least one reference image first." if ref_mode else "Add a main image (Picture 1) first.")
        if len(images) > 16:
            raise ValueError("MiniMax H3 Image takes at most 16 images.")
        for name in images:
            rel = name.replace("/", os.sep)
            full = os.path.abspath(os.path.join(INPUT, rel))
            root = os.path.abspath(INPUT)
            if not (full.startswith(root + os.sep) and os.path.isfile(full)):
                raise ValueError("Image %s was not found. Upload it again." % name)
        loaded = set(range(1, len(images) + 1))
        alias_info = aliases.normalize(prompt, loaded)
        prompt_user = alias_info["text"]
        n_imgs = len(images)
        # Bake EXIF orientation into Studio copies so Comfy LoadImage and our
        # W/H agree with the upright pixels (phone photos are often stored landscape).
        for name in images:
            rel = name.replace("/", os.sep)
            full = os.path.abspath(os.path.join(INPUT, rel))
            bake_orientation_file(full)
        if data.get("inpaint_mask"):
            orig_images = list(images)
            pre_id = uuid.uuid4().hex[:12]
            crop_rel, inpaint = inpaint_prepare(pre_id, images[0], data["inpaint_mask"], areas=data.get("inpaint_areas"),
                                                  explicit=bool(data.get("inpaint_explicit")))
            inpaint["pre_id"] = pre_id
            images[0] = crop_rel
            # MiniMax H3 only removes reliably at about 2 MP (bigger, it copies the picture and keeps what was asked
            # to go); the paste-back restores the photo's detail afterwards
            resolution = "picture1:%g" % round(max(1.5, min(2.0 if edit_intent(prompt_user) == "remove" else 4.0,
                                                               inpaint["crop_mp"])), 1)
            intent = edit_intent(prompt_user)
            inpaint["intent"] = intent
            prompt_user = area_refs(prompt_user, inpaint.get("areas") or data.get("inpaint_areas"), inpaint_frame(inpaint), inpaint.get("marked"),
                                    inpaint.get("numbered", True))
            if inpaint.get("marked"):
                prompt_user = inpaint_instruction(prompt_user, inpaint.get("areas") or [], inpaint.get("numbered", True), intent)
            else:
                prompt_user = (prompt_user.rstrip(" .") + ". Keep the framing, lighting, colours and edges of <Picture 1> "
                               "the same so the change blends in seamlessly.")
        try:
            outpaint = boost_outpaint(data, mode, images, resolution, models, boost_notes)
        except Exception as e:
            log.exception("outpaint helper")
            boost_notes.append("Consistency boost had a problem (%s), so this was made without it." % str(e)[:120])
        if outpaint:
            resolution, pe = "%dx%d" % outpaint["draw"], False      # the LoRA knows one wording: Enhance would lose it
        input_size = picture_size(images[0])
        if not outpaint and not inpaint and not ref_mode and edit_intent(prompt_user) == "remove" and guard_on(data, "native_size", len(images)):
            # tested 2026-11-20: "Remove the person" removed them at 2 MP but left them in at 4 and 8 MP (H3 copies a
            # big Picture 1 too closely). Make it at 2 MP; removal_upscale brings it back to this size with the
            # photo's own detail.
            try:
                full = graphs.resolve_size(resolution, mode="edit", input_size=input_size)
                fw = int(full.get("output_width") or full.get("width"))
                fh = int(full.get("output_height") or full.get("height"))
                if fw * fh > 2.3e6:
                    hold_size, resolution = [fw, fh], "picture1:2"
                    size_note = ("Removals are made at 2 MP (MiniMax H3 keeps the person at bigger sizes), then brought "
                                 "back to %dx%d with the photo's own detail." % (fw, fh))
            except Exception as e:
                log.info("removal size: %s", e)
        native_from = None
        if (not outpaint and not hold_size and not inpaint and not ref_mode and input_size and input_size[0]
                and guard_on(data, "native_size", len(images or []))):
            # tested 2026-11-21: a 12 MP edit of a 1.9 MP photo redrew the whole person (body, room, light), because
            # H3 shrinks Picture 1 back to its own working size and the two no longer line up. Make the edit at
            # Picture 1's own scale (only the asked change happens), then upscale it to the size you picked.
            try:
                full = graphs.resolve_size(resolution, mode="edit", input_size=input_size)
                fw = int(full.get("output_width") or full.get("width"))
                fh = int(full.get("output_height") or full.get("height"))
                if fw * fh > NATIVE_RATIO * input_size[0] * input_size[1] and fw * fh > graphs.NATIVE_MP_MAX * 1e6:
                    native_from = resolution
                    hold_size, resolution = [fw, fh], graphs.native_edit_resolution(input_size, fw, fh)
                    made = graphs.resolve_size(resolution, mode="edit", input_size=input_size)
                    mw = int(made.get("output_width") or made.get("width"))
                    mh = int(made.get("output_height") or made.get("height"))
                    size_note = ("Made at %dx%d (Picture 1's own scale) so only your change happens, then upscaled to "
                                 "%dx%d." % (mw, mh, fw, fh))
            except Exception as e:
                log.info("native edit size: %s", e)
                native_from = None
        try:
            size_spec = graphs.resolve_size(resolution, mode="edit", input_size=input_size)
            assist_w = size_spec.get("output_width") or size_spec.get("width")
            assist_h = size_spec.get("output_height") or size_spec.get("height")
        except Exception:
            size_spec, assist_w, assist_h = None, None, None
        try:
            appearances = appearances_for(images, wait=1.0)
        except Exception:
            appearances = [None] * len(images)
        assist_info = ASSIST.build_assist_prompt(
            prompt_user, image_roles=roles, n_images=n_imgs, ref_mode=ref_mode,
            enabled=bool(auto_assist), camera=camera, mode=edit_kind, plain=auto_words(data), family="minimax_h3_image",
            aspect=None, width=assist_w, height=assist_h, resolution=resolution,
            appearances=appearances,
        )
        prompt_sent = assist_info.get("prompt") or prompt_user
        if assist_info.get("auto_ref") or assist_info.get("intent") in getattr(ASSIST, "MULTIPANEL_INTENTS", {"character_sheet"}):
            ref_mode = True
            edit_kind = "ref"
            if native_from:
                resolution, hold_size, size_note, native_from = native_from, None, "", None
            # Keep the user's chosen aspect / Match Picture 1 size. Layout adapts to W x H.
        # the swap read from your words comes first: with Auto understanding off the assist only reports "generic_multi"
        sw_intent = ASSIST.swap_intent(data.get("prompt") or "", len(images or [])) or (assist_info or {}).get("intent")
        if sw_intent in ("head_swap", "face_swap") and not (assist_info or {}).get("added"):
            # Auto understanding off: the swap wording (what comes from which picture) is still the clearest
            # instruction, so it goes in once, short, instead of the generic keep-lines
            try:
                prompt_sent = prompt_sent.rstrip(" .") + ". " + ASSIST.swap_note(sw_intent, data.get("prompt") or "", len(images or []))
            except Exception as e:
                log.info("swap note: %s", e)
        if guard_on(data, "keep_clothing", len(images or [])) and sw_intent not in ("body_swap", "subject_into_environment", "clothing_transfer"):
            prompt_sent, _cg = CG.apply(prompt_sent, data.get("prompt") or "", "edit" if mode == "edit" else "t2i",
                                        undressed=pic_undressed(data.get("images")) if mode == "edit" else False)
        prompt_sent, _hg = CG.apply_headgear(prompt_sent, data.get("prompt") or "", "edit" if mode == "edit" else "t2i")
        if guard_on(data, "only_garment", len(images or [])) and sw_intent not in ("body_swap", "subject_into_environment", "clothing_transfer", "head_swap", "face_swap"):
            prompt_sent, _og = CG.apply_only_garment(prompt_sent, data.get("prompt") or "", "edit")
        if guard_on(data, "only_target", len(images or [])) and not ref_mode:
            prompt_sent, _rg = CG.apply_removal(prompt_sent, data.get("prompt") or "", "edit")
        # an edit keeps the original picture's quality, texture and light (Settings > Keep image quality)
        if guard_on(data, "keep_quality", len(images or [])) and not ref_mode and not inpaint:
            prompt_sent, _qg = CG.apply_quality(prompt_sent, data.get("prompt") or "", "edit")
        if data.get("understanding") is not False:
            prompt_sent = UND.apply_extra(prompt_sent, DATA, "builtin")
        hold = mode == "edit" and guard_on(data, "keep_clothing", len(images or []))
        prompt_sent = head_cover_final(prompt_sent, data.get("prompt") or "", edit=(mode == "edit"), hold=hold,
                                       undressed=hold and pic_undressed(data.get("images")))
        if outpaint:
            prompt_sent = outpaint["prompt"]
        prompt_sent = lora_trigger_prompt(prompt_sent, data.get("loras"))
        graph, meta = build_main_graph(mode, prompt_sent, resolution, seed, steps, models, images, input_size, ref_mode=ref_mode)
        apply_file_choices(graph, "builtin")
        if native_from and hold_size:
            try:
                add_graph_upscale(graph, hold_size[0], hold_size[1])
            except Exception as e:
                log.info("native edit upscale node: %s", e)
        if inpaint and inpaint.get("box"):
            # without this the model may redraw the whole cut-out (new framing, people gone); with it, only your area
            try:
                inpaint["noise_mask"] = inpaint_noise_mask(graph, inpaint, inpaint.get("pre_id") or uuid.uuid4().hex[:12])
            except Exception as e:
                log.warning("inpaint: couldn't lock the rest of the picture: %s", e)
    user_loras = [l for l in (data.get("loras") or []) if isinstance(l, dict) and l.get("name")]
    model_notes = [n for n in (removal_note, size_note) if n]
    if user_loras:
        WF.inject_loras(graph, user_loras, notes=model_notes)
    if outpaint:
        boosted = CB.outpaint_graph(graph, outpaint["pad"], outpaint["done"], outpaint["draw"],
                                    [outpaint["size"][0] + outpaint["pad"]["left"] + outpaint["pad"]["right"],
                                     outpaint["size"][1] + outpaint["pad"]["top"] + outpaint["pad"]["bottom"]], outpaint["lora"])
        meta.update(output_width=outpaint["done"][0], output_height=outpaint["done"][1])
    elif mode == "edit" and not inpaint and boost_wanted(data):
        stem = CB.h3_edit(data.get("prompt") or "", boost_intent(data, assist_info, len(images)), graph_model(graph))
        lora = boost_file(stem, boost_notes) if stem else ""
        boosted = bool(lora) and CB.attach(graph, WF._model_source(graph), lora, 1.0)
    model_notes += boost_notes
    if isinstance(assist_info, dict):
        told = ASSIST.facts_only(assist_info) if enhance_writes(data) else assist_info
        pe_system_extra = ASSIST.pe_system_addon(told)
        pe_task_extra = ASSIST.pe_task_prefix(told)
    else:
        pe_system_extra = ""
        pe_task_extra = ""
    if pe:
        clip_ok = pe_clip_available(pe_models.get("pe_clip_name"))
        if not clip_ok:
            pe = False
            model_notes.append("No Prompt Enhancer model is installed, so your own prompt was used.")
        elif clip_ok != pe_models.get("pe_clip_name"):
            pe_models["pe_clip_name"] = pe_clip_used = clip_ok
    if pe:
        pe_graph, _pe_meta = make_pe_graph(prompt_sent, mode, images, pe_mode, pe_models, pe_system_extra=pe_system_extra,
                                           pe_task_extra=pe_task_extra, pe_system_override=pe_override("builtin", mode),
                                           pe_tokens=pe_tokens_in(data.get("pe_tokens")))
        try:
            pe_problems = validate_graph(pe_graph, object_info(), input_root=INPUT)
        except Exception:
            pe_problems = []
        if pe_problems and any("FreeMemory" in p or "AUSBOSS" in p for p in pe_problems):
            pe_graph, _pe_meta = graphs.build_pe_only(
                prompt_sent, mode=mode, images=images, pe_mode=pe_mode, models=pe_models, free_memory=False,
                pe_system_extra=pe_system_extra, pe_task_extra=pe_task_extra,
            )
            try:
                pe_problems = validate_graph(pe_graph, object_info(), input_root=INPUT)
            except Exception:
                pe_problems = []
        if pe_problems:
            # the enhancer can't run here (its model or nodes aren't on this PC): your own prompt is used instead
            log.info("PE skipped: %s", " | ".join(pe_problems[:4]))
            pe = False
            model_notes.append("The Prompt Enhancer can't run on this PC yet (its model isn't installed), so your own "
                               "prompt was used. Pick a Prompt Enhancer model under Engine, or download one.")
    prompt = prompt_sent
    try:
        model_notes += WF.use_installed_models(graph, object_info())
    except Exception as e:
        log.info("use_installed_models skipped: %s", e)
    try:
        oi = object_info()
        problems = validate_graph(graph, oi, input_root=INPUT)
    except Exception as e:
        log.info("validate skipped (object_info): %s", e)
        problems = []
    if problems:
        raise ValueError("The workflow did not match this ComfyUI install:\n" + "\n".join(problems[:12]))
    job = {
        "id": _new_job_id(),
        "mode": mode,
        "prompt": prompt,
        "status": "queued",
        "graph": graph,
        "t": time.time(),
        "images": [],
        "source_images": orig_images or images,
        "alias_warnings": alias_info.get("warnings") or [],
        "message": " ".join(model_notes) or "Waiting to start…",
        "note": " ".join(model_notes),
        "hold_size": hold_size,
        "native_size": bool(mode == "edit" and native_from and hold_size), "hold_clothes": data.get("keep_clothing") is True,
        "then_face": face_plan,
        "progress": 0,
        "progress_max": 0,
        "error": "",
        "prompt_id": None,
        "consistency": boosted,
        "sampler_name": (models or {}).get("sampler_name") or graphs.DEFAULTS["sampler_name"],
        "scheduler": (models or {}).get("scheduler") or graphs.DEFAULTS["scheduler"],
        "cfg": (models or {}).get("cfg") if (models or {}).get("cfg") not in (None, "") else graphs.DEFAULTS["cfg"],
        **meta,
    }
    job["prompt_user"] = (data.get("_typed") or "").strip() or prompt_user
    job["prompt_sent"] = prompt_sent
    if inpaint:
        job["inpaint"] = inpaint
        job["edit_kind"] = "inpaint"
        if data.get("_face_pass"):
            inpaint["face_pass"] = True      # step 2 of a face reveal: new face, matched to the body's skin
            inpaint["face_box"] = data.get("_face_box")
    job["pe"] = pe
    job["pe_mode"] = pe_mode if pe else None
    job["pe_tokens"] = pe_tokens_in(data.get("pe_tokens")) if pe else None
    job["enhanced_prompt"] = ""
    job["pe_fallback"] = False
    job["pe_cached"] = False
    job["pe_clip_used"] = pe_clip_used if pe else None
    job["pe_small_model"] = bool(pe and pe_small)
    job["resolution_in"] = resolution
    job["models"] = models
    job["input_size"] = input_size
    job["auto_assist"] = bool(auto_assist)
    job["roles"] = assist_info.get("roles") or roles
    job["pe_loras"] = [l for l in (data.get("loras") or []) if isinstance(l, dict)]
    job["camera"] = camera
    job["ref_mode"] = bool(ref_mode)
    job["edit_kind"] = "inpaint" if inpaint else edit_kind
    job["assist_preview"] = assist_info.get("prompt") or prompt_sent
    job["pe_system_extra"] = pe_system_extra
    job["pe_task_extra"] = pe_task_extra
    job["enhance_alone"] = enhance_writes(data)
    if job["enhance_alone"] and not pe:
        enricher_took_over(job)
    jobs[job["id"]] = job
    order.append(job["id"])
    with q_cv:
        job_q.append(job["id"])
        q_cv.notify()
    return job


def _queue_prompt_ids(items):
    """Collect Comfy prompt ids from /queue running or pending lists."""
    out = set()
    for it in items or []:
        if isinstance(it, (list, tuple)) and len(it) > 1 and not isinstance(it[1], dict):
            out.add(str(it[1]))
        elif isinstance(it, (list, tuple)) and len(it) > 1 and isinstance(it[1], dict):
            pid = it[1].get("prompt_id") or it[1].get("promptId")
            if pid:
                out.add(str(pid))
        elif isinstance(it, dict):
            pid = it.get("prompt_id") or it.get("promptId")
            if pid:
                out.add(str(pid))
    return out


def cancel_comfy_actions(pid, queue=None):
    """Return ('interrupt'|'delete'|None, running, pending) for our prompt only.

    Never interrupts a foreign running job. Pending items are deleted from /queue.
    """
    pid = str(pid or "")
    if not pid:
        return None, set(), set()
    q = queue if queue is not None else comfy_queue()
    running = _queue_prompt_ids((q or {}).get("queue_running"))
    pending = _queue_prompt_ids((q or {}).get("queue_pending"))
    if pid in running:
        return "interrupt", running, pending
    if pid in pending:
        return "delete", running, pending
    return None, running, pending


def cancel(job_id):
    job = jobs.get(job_id)
    if not job:
        return "Job not found."
    if job["status"] in ("success", "error", "cancelled"):
        return "That job has already finished."
    job["status"] = "cancelled"
    job["message"] = "Cancelled."
    job["t_done"] = time.time()
    pid = job.get("prompt_id")
    if not pid:
        return "Cancelled."
    try:
        action, _running, _pending = cancel_comfy_actions(pid)
    except Exception as e:
        log.info("cancel queue inspect: %s", e)
        action = None
    if action == "delete":
        try:
            comfy("POST", "/queue", {"delete": [pid]})
        except Exception:
            pass
    elif action == "interrupt":
        # Only when OUR prompt is the one currently running.
        try:
            comfy("POST", "/interrupt", {})
        except Exception as e:
            log.info("interrupt: %s", e)
        try:
            comfy("POST", "/queue", {"delete": [pid]})
        except Exception:
            pass
        _watch_cancel(job, pid)
    return "Cancelled."


def _collect_images(hist_entry):
    out = []
    outputs = (hist_entry or {}).get("outputs") or {}
    # Prefer our SaveImage node, then any image outputs.
    preferred = []
    others = []
    for nid, rec in outputs.items():
        media_list = []
        for key in ("gifs", "videos", "images"):
            media_list += [m for m in (rec.get(key) or []) if isinstance(m, dict) and m.get("filename")]
        for im in media_list:
            if (im.get("type") or "output") != "output":
                continue
            ext = os.path.splitext(im.get("filename") or "")[1].lower()
            item = {"filename": im.get("filename"), "subfolder": im.get("subfolder") or "", "type": "output",
                    "kind": "video" if ext in VIDEO_EXT else "image"}
            if nid == "save" or (item["subfolder"] or "").replace("\\", "/").startswith(APP_OUT):
                preferred.append(item)
            else:
                others.append(item)
    return preferred or others


def _exact_av_copy(src, dst, fps=24.0):
    """Copy a clip with its sound cut / padded to EXACTLY the pictures' length. Extend Video rejects a clip whose
    sound is more than 0.5% off (tested 2026-11-16: MiniMax's own AAC sound runs ~1% long on a 3 s clip, because AAC
    pads to whole blocks), so the copy is a .mov with uncompressed sound; the pictures are copied untouched."""
    import subprocess
    ff = pc_browse.FFMPEG or "ffmpeg"
    flags = 0x08000000 if os.name == "nt" else 0
    r = subprocess.run([ff, "-hide_banner", "-i", src, "-map", "0:v:0", "-f", "null", "-"], capture_output=True,
                       text=True, timeout=120, creationflags=flags)
    frames = re.findall(r"frame=\s*(\d+)", r.stderr)
    rate = re.search(r"Audio:.*?(\d+) Hz", r.stderr)
    if not frames or not rate:
        shutil.copy2(src, dst)
        return dst
    want = int(round(int(frames[-1]) / fps * int(rate.group(1))))
    subprocess.run([ff, "-hide_banner", "-loglevel", "error", "-y", "-i", src, "-map", "0:v:0", "-map", "0:a:0",
                    "-c:v", "copy", "-af", "apad,atrim=end_sample=%d" % want, "-c:a", "pcm_s16le", dst],
                   check=True, timeout=300, creationflags=flags)
    return dst


def last_frame_upload(full):
    """The last frame of a video as a new picture, so a video can be carried on (or its last moment edited)."""
    import subprocess
    tmp = os.path.join(DATA, "_last_%s.png" % uuid.uuid4().hex[:8])
    try:
        subprocess.run([pc_browse.FFMPEG or "ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-sseof", "-1", "-i", full,
                        "-update", "1", tmp], check=True, timeout=120, creationflags=0x08000000 if os.name == "nt" else 0)
        return LIB.copy_output_to_input(tmp, INPUT, INPUT_SUB, save_upload)
    except (OSError, subprocess.SubprocessError):
        raise ValueError("Couldn't read the last frame of that video.")
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass


def _start_ref_extend(job):
    """Pass 2 of a long video from a picture: copy Shot 1's clip into ComfyUI's input folder and queue Extend Video
    (the clip as Video 1, the original picture as Picture 1 = reference). Returns the new prompt id."""
    first = job["images"][0]
    src = os.path.join(OUTPUT, (first.get("subfolder") or "").replace("/", os.sep), first["filename"])
    rel = "ComfyStudio/_extend/%s_shot1.mov" % job["id"]
    dst = os.path.join(INPUT, rel.replace("/", os.sep))
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    _exact_av_copy(src, dst)
    save_prefix = None
    for n in (job.get("graph") or {}).values():
        if n.get("class_type") in ("SaveVideo", "SaveImage"):
            save_prefix = (n.get("inputs") or {}).get("filename_prefix")
            break
    asked = " ".join(str(job.get(k) or "") for k in ("prompt_user", "prompt"))
    g2 = WF.ref_extend_graph(job["then_extend"], rel, save_prefix, lock_camera=not WF.CAMERA_MOVE_RX.search(asked))
    CB.extend_turbo(g2, combo_list(object_info(), "LoraLoaderModelOnly", "lora_name"))
    resp = comfy("POST", "/prompt", {"prompt": g2, "client_id": CLIENT_ID}, timeout=60)
    pid = resp.get("prompt_id") or resp.get("promptId")
    if not pid:
        raise ValueError("ComfyUI did not accept the Extend Video step")
    job["_shot1_images"] = job["images"]
    job["images"] = []
    job["_ext_pid"] = pid
    job["prompt_id"] = pid
    job["graph_extend"] = g2
    n = len(job["then_extend"]["prompts"])
    job["message"] = "Shot 1 done. Extending %d more shot%s with your picture as the reference…" % (n, "" if n == 1 else "s")
    log.info("reference extend queued: %s (%d shots)", pid, n)
    return pid


def _wait_for_job(job):
    """Poll history / live events until our prompt finishes. Never interrupts a foreign job."""
    pid = job["prompt_id"]
    t0 = time.time()
    lost = {}
    stall = {}                     # _stalled(): when the last step came, and how long steps usually take
    # no time limit: a long video, or a job waiting behind others, can take hours. _prompt_lost ends the wait when ComfyUI
    # closed or no longer has the job (the old 40 minute limit lost finished videos: they never reached the Library)
    while True:
        if job["status"] == "cancelled":
            return
        ev = done_events.get(pid)
        if ev:
            if ev.get("ok"):
                try:
                    hist = comfy("GET", "/history/" + pid, timeout=30)
                except Exception:
                    hist = {}
                entry = hist.get(pid) or (next(iter(hist.values())) if hist else {})
                job["images"] = _collect_images(entry)
                if "magic_text" in (job.get("graph") or {}):      # what Ideogram's Magic Prompt (or Smart Edit) wrote
                    wrote = (((entry.get("outputs") or {}).get("magic_text") or {}).get("text") or [""])[0]
                    if job.get("own_writer"):
                        job["enhanced_prompt"] = wrote if isinstance(wrote, str) else ""
                    elif isinstance(wrote, str) and wrote:         # not Enhance: it's simply what was sent
                        job["prompt"] = job["prompt_sent"] = wrote
                if job["images"] and job.get("inpaint") and not job["inpaint"].get("native"):
                    try:
                        inpaint_finish(job)
                    except Exception:
                        log.exception("inpaint blend")
                        job["message"] = "Blending failed; showing the edited close-up."
                if job["images"] and job.get("hold_size") and not job.get("inpaint"):
                    try:
                        (native_upscale if job.get("native_size") else removal_upscale)(job)
                    except Exception:
                        log.exception("size hold upscale")
                if job["images"] and job.get("then_face") and not job.get("_face_started"):
                    job["_face_started"] = True
                    try:
                        start_face_pass(job)
                    except Exception:
                        log.exception("two-step face pass")
                        job["message"] = "Step 2 (the face pass) couldn't start; this is the revealed picture."
                if job["images"] and job.get("then_extend") and not job.get("_ext_pid"):
                    try:
                        pid = _start_ref_extend(job)
                        t0 = time.time()
                        lost = {}
                        stall = {}
                        continue
                    except Exception as e:
                        log.exception("reference extend")
                        job["note"] = (job.get("note", "") + " Extending with your picture failed (%s), so this is Shot 1 only."
                                       % str(e)[:160]).strip()
                if not job["images"]:
                    if job.get("_shot1_images"):           # pass 2 saved nothing: keep Shot 1
                        job["images"] = job["_shot1_images"]
                if not job["images"]:
                    job["status"] = "error"
                    job["error"] = "The run finished but no image was saved."
                else:
                    job["status"] = "success"
                    # a note about how it was made ("Step 1 of 2 ...", "Made at ... then upscaled") stays visible
                    job["message"] = (job.get("note") or "").strip() or "Done."
                    rec = LIB.library_record(job, OUTPUT, APP_OUT, INPUT)
                    first = (job.get("images") or [{}])[0]
                    rec["media"] = first.get("kind") or job.get("media") or "image"
                    if job.get("t_run") and not job.get("no_timing"):
                        rec["took"] = round(time.time() - job["t_run"], 1)
                    for k in ("seconds", "res", "aspect", "more_detail", "consistency"):
                        if job.get(k):
                            rec[k] = job[k]
                    try:
                        rec["scenes"] = redo_save(job)
                    except Exception:
                        log.exception("scenes of %s not kept", job.get("id"))
                    if job.get("workflow_id"):
                        rec.update(workflow_id=job["workflow_id"], workflow_name=job.get("workflow_name"), task=job.get("task"),
                                   model_name=job.get("model_name"))
                    src0 = (job.get("source_images") or [None])[0]
                    parent = lineage_get(src0) if src0 else None
                    if parent:
                        rec["parent_id"] = parent
                    job["input_snapshots"] = rec.get("input_snapshots") or []
                    if not job.get("test_run"):      # a workflow's Test run stays out of the Library
                        gallery_add(rec)
                job["t_done"] = time.time()
                return
            if job.get("_ext_pid") and job.get("_shot1_images") and "interrupt" not in str(ev.get("error") or "").lower():
                # Extend Video failed: keep Shot 1 rather than nothing
                job["note"] = (job.get("note", "") + " Extending with your picture failed (%s), so this is Shot 1 only."
                               % str(ev.get("error") or "error")[:200]).strip()
                job["images"] = job["_shot1_images"]
                job["status"] = "success"
                job["message"] = "Done (Shot 1 only)."
                rec = LIB.library_record(job, OUTPUT, APP_OUT, INPUT)
                rec["media"] = "video"
                if job.get("workflow_id"):
                    rec.update(workflow_id=job["workflow_id"], workflow_name=job.get("workflow_name"), task=job.get("task"),
                               model_name=job.get("model_name"))
                job["input_snapshots"] = rec.get("input_snapshots") or []
                if not job.get("test_run"):
                    gallery_add(rec)
                job["t_done"] = time.time()
                return
            if _maybe_memory_retry(job, ev.get("error") or ""):
                return
            job["status"] = "error"
            job["error"] = ev.get("error") or "ComfyUI stopped the run."
            low = (job["error"] or "").lower()
            if any(s in low for s in ("out of memory", "cuda oom", "cuda out of memory")):
                job["error"] = format_comfy_error({"exception_message": job["error"]})
            if "interrupted" in low:
                job["status"] = "cancelled"
                job["error"] = ""
                job["message"] = "Cancelled."
            job["t_done"] = time.time()
            return
        # live progress
        if live.get("prompt_id") == pid:
            job.setdefault("t_run", time.time())           # it started (not: it was queued)
            job["progress"] = live.get("value") or 0
            job["progress_max"] = live.get("max") or 0
            job["node"] = live.get("node")
            if job["progress_max"]:
                job["message"] = "Generating… %d / %d" % (job["progress"], job["progress_max"])
            quiet = _stalled(job, stall)
            if quiet and not done_events.get(pid):
                _recover_stalled(job, quiet)
                return
        gone = _prompt_lost(pid, lost)
        if gone and not done_events.get(pid):
            if _maybe_memory_retry(job, gone):
                return
            if _STALL["restarting"] and not job.get("test_run") and job.get("_stall_tries", 0) < 1:
                # another run froze and ComfyUI is being restarted: this one was waiting behind it, so go again
                job["_stall_tries"] = job.get("_stall_tries", 0) + 1
                _requeue(job, "ComfyUI is restarting after a frozen run. This will start again by itself…")
                return
            job["status"] = "error"
            job["error"] = gone
            job["t_done"] = time.time()
            return
        # history fallback (if websocket missed the event)
        try:
            hist = comfy("GET", "/history/" + pid, timeout=10)
            if pid in hist or (hist and list(hist)[0] == pid):
                entry = hist.get(pid) or next(iter(hist.values()))
                st = (entry.get("status") or {})
                s = (st.get("status_str") or "").lower()
                if s == "success" or st.get("completed") is True:
                    done_events[pid] = {"ok": True}
                    continue
                if s in ("error", "interrupted"):
                    msgs = st.get("messages") or []
                    err = ""
                    for m in msgs:
                        if isinstance(m, list) and m and m[0] in ("execution_error", "execution_interrupted"):
                            d = m[1] if len(m) > 1 and isinstance(m[1], dict) else {}
                            err = d.get("exception_message") or m[0]
                    done_events[pid] = {"ok": False, "error": err or s}
                    continue
        except Exception:
            pass
        time.sleep(0.4)


class _NotReady(Exception):
    pass


def _comfy_has_prompt(pid):
    try:
        q = comfy("GET", "/queue", timeout=10)
        if pid in _queue_prompt_ids(q.get("queue_running")) | _queue_prompt_ids(q.get("queue_pending")):
            return True
        return bool(comfy("GET", "/history/" + pid, timeout=10))
    except Exception:
        return False


def submit_prompt(job, graph, tries=4):
    """POST /prompt with our own prompt_id. A dropped or timed-out connection (ComfyUI busy loading a model, or
    restarting) is retried after ComfyUI answers again; before each retry ComfyUI is asked whether it already took
    the job, so it never runs twice. ComfyUI rejecting the workflow (ComfyError) is not retried."""
    pid = str(uuid.uuid4())
    body = {"prompt": graph, "client_id": CLIENT_ID, "prompt_id": pid}
    last = None
    for attempt in range(tries):
        if job.get("status") == "cancelled":
            return {"prompt_id": None}
        if attempt:
            err = ensure_comfy(job)
            if err == "cancelled":
                return {"prompt_id": pid}
            if err:
                raise _NotReady(err)
            if _comfy_has_prompt(pid):
                log.info("job %s: ComfyUI had already taken the prompt", job.get("id"))
                return {"prompt_id": pid}
            if job.get("status") == "cancelled":
                return {"prompt_id": None}
            job["status"] = "running"
            job["message"] = "Sending to ComfyUI again (try %d)\u2026" % (attempt + 1)
        try:
            resp = comfy("POST", "/prompt", body, timeout=90)
            return resp if (resp.get("prompt_id") or resp.get("promptId")) else dict(resp, prompt_id=pid)
        except ComfyError as e:
            if (e.payload or {}).get("_http", 400) >= 500 and attempt < tries - 1:
                last = e                # a server error (not a bad workflow): try again
                log.info("job %s: /prompt server error, retrying: %s", job.get("id"), e)
                time.sleep(3 * (attempt + 1))
                continue
            raise
        except Exception as e:        # refused / reset / timed out
            last = e
            log.info("job %s: /prompt failed (try %d): %s", job.get("id"), attempt + 1, e)
            time.sleep(3 * (attempt + 1))
    raise _NotReady("Couldn't hand the job to ComfyUI after %d tries (%s). ComfyUI may have crashed; "
                    "check its window, then try again." % (tries, last))


def _withdraw_prompt(pid):
    """Take one of our prompts back out of ComfyUI: delete it if it waits, interrupt it if it already runs."""
    if not pid:
        return
    try:
        action, _r, _p = cancel_comfy_actions(pid)
        if action == "delete":
            comfy("POST", "/queue", {"delete": [pid]})
        elif action == "interrupt":
            comfy("POST", "/interrupt", {"prompt_id": pid})
        log.info("withdrew prompt %s from ComfyUI (%s)", pid, action or "already gone")
    except Exception as e:
        log.info("withdraw prompt %s: %s", pid, e)


def _worker():
    while True:
        with q_cv:
            while not job_q:
                q_cv.wait()
            jid = job_q.pop(0)
        job = jobs.get(jid)
        if not job or job["status"] == "cancelled":
            continue
        try:
            t_wait = time.time()
            while _STALL["restarting"] and time.time() - t_wait < 600 and job["status"] != "cancelled":
                job["message"] = "Waiting for ComfyUI to restart after a frozen run…"
                time.sleep(2)                # a frozen ComfyUI takes minutes to close: don't hand it new work
            err = ensure_comfy(job)
            if err == "cancelled" or job["status"] == "cancelled":
                continue
            if err:
                job["status"] = "error"
                job["error"] = err
                job["t_done"] = time.time()
                continue
            # Queue behind a foreign job rather than interrupting it.
            # Our own previous jobs are allowed to sit in Comfy's native queue.
            foreign, _, _ = comfy_busy_with_other(_our_prompt_ids())
            if job["status"] == "cancelled":       # cancelled while ComfyUI's queue was being read
                continue
            if foreign:
                job["status"] = "queued"
                job["message"] = "Queued behind another ComfyUI job. This app will not cancel someone else's run."
            if job.get("pe"):
                job["status"] = "running"
                job["message"] = "Enhancing prompt (%s)..." % ("Quality" if job.get("pe_mode") == "quality" else "Fast")
                ran = run_prompt_enhancer(job)
                if not ran and job.get("enhance_alone"):
                    enricher_took_over(job)
                if job["status"] == "cancelled":
                    continue
                if ran and job.get("workflow_id"):
                    apply_wf_enhanced_prompt(job)
                elif ran:
                    try:
                        apply_enhanced_prompt(job)
                    except ValueError as e:
                        job["status"] = "error"
                        job["error"] = str(e)
                        job["t_done"] = time.time()
                        continue
            if job["status"] == "cancelled":       # last look before anything is sent to ComfyUI
                continue
            if job.get("swap_plan") and not job.get("graph"):
                try:
                    swap_prepare(job)
                except Exception as e:
                    log.info("swap prepare: %s", e)
                    job["status"] = "error"
                    job["error"] = str(e)
                    job["t_done"] = time.time()
                    continue
                if job["status"] == "cancelled":
                    continue
            job["status"] = "running"
            job["message"] = "Starting…"
            if job.get("ref_extend_on") and job.get("_lcp") and not job.get("then_extend"):
                try:
                    job["then_extend"] = WF.ref_extend_split(job["graph"], job["_lcp"], job.get("ref_picture"))
                    if job["then_extend"]:
                        job["message"] = "Shot 1 from your picture…"
                except Exception as e:
                    log.info("reference extend skipped: %s", e)
            try:
                resp = submit_prompt(job, job["graph"])
            except ComfyError as e:
                job["status"] = "error"
                job["error"] = str(e)
                job["t_done"] = time.time()
                continue
            except _NotReady as e:
                job["status"] = "error"
                job["error"] = str(e)
                job["t_done"] = time.time()
                continue
            pid = resp.get("prompt_id") or resp.get("promptId")
            if job["status"] == "cancelled":
                # Cancel arrived while the job was being handed to ComfyUI: it is in ComfyUI's queue now, take it
                # back out (it used to run anyway)
                _withdraw_prompt(pid)
                continue
            if not pid:
                job["status"] = "error"
                job["error"] = "ComfyUI did not accept the job."
                job["t_done"] = time.time()
                continue
            job["prompt_id"] = pid
            job["message"] = "Generating…"
            # WAIT_IN_BACKGROUND_FOR_QUEUE
            # Comfy queues natively: do not block this worker on our own job.
            threading.Thread(target=_wait_for_job, args=(job,), daemon=True).start()
        except Exception:
            log.exception("worker")
            job["status"] = "error"
            job["error"] = "Something went wrong in the app: %s" % traceback.format_exc().splitlines()[-1]
            job["t_done"] = time.time()


# ------------------------------------------------------------------ uploads
_MAGIC = {
    b"\xff\xd8\xff": "jpeg",
    b"\x89PNG\r\n\x1a\n": "png",
    b"GIF87a": "gif",
    b"GIF89a": "gif",
    b"RIFF": "webp",  # checked more carefully below
}


def _sniff(data, fname=""):
    if data.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data.startswith(b"GIF87a") or data.startswith(b"GIF89a"):
        return "gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    if data.startswith(b"BM"):
        return "bmp"
    if len(data) > 12 and data[4:8] == b"ftyp":
        brand = data[8:12].lower()
        if brand in (b"heic", b"heif", b"mif1", b"msf1", b"heix", b"hevc", b"avif"):
            # avif is not HEIC, but some phones send similar boxes; only treat heic/heif family as heic
            if brand != b"avif":
                return "heic"
    ext = os.path.splitext(fname or "")[1].lower()
    if ext in (".heic", ".heif"):
        return "heic"
    return None


_HEIC_HELP = (
    "This photo is in HEIC format (common on iPhone), and this PC does not have a HEIC decoder installed. "
    "On your iPhone, export or share it as JPEG, or set Settings > Camera > Formats to Most Compatible, then try again."
)


def _open_image(data, kind, fname):
    from PIL import Image, ImageOps
    if kind == "heic":
        try:
            import pillow_heif
            pillow_heif.register_heif_opener()
        except Exception:
            raise ValueError(_HEIC_HELP)
    try:
        im = Image.open(io.BytesIO(data))
        orient = _exif_orientation(im)
        im = ImageOps.exif_transpose(im) or im
        im.load()
        im.info = dict(im.info or {})
        im.info["h3_baked"] = orient not in (0, 1)
    except ValueError:
        raise
    except Exception as e:
        if kind == "heic":
            raise ValueError(_HEIC_HELP) from e
        raise ValueError("Couldn't read that image: %s" % e) from e
    return im


def find_ffmpeg():
    """ffmpeg on PATH, else ComfyUI's bundled imageio-ffmpeg (video previews; optional)."""
    import glob as _glob, shutil as _sh
    exe = _sh.which("ffmpeg")
    if exe:
        return exe
    base = os.path.dirname(COMFY_ROOT)
    for pat in (os.path.join(base, "python_embeded", "Lib", "site-packages", "imageio_ffmpeg", "binaries", "ffmpeg*.exe"),
                os.path.join(COMFY_ROOT, "venv", "Lib", "site-packages", "imageio_ffmpeg", "binaries", "ffmpeg*.exe")):
        hits = sorted(_glob.glob(pat))
        if hits:
            return hits[-1]
    return None


def _media_sniff(head, ext):
    """Loose check that a video / audio upload is what its name says (no executables renamed to .mp4)."""
    if ext in (".mp4", ".mov", ".m4v", ".m4a", ".aac"):
        return head[4:8] in (b"ftyp", b"moov", b"mdat", b"free", b"wide") or (ext == ".aac" and head[:2] in (b"\xff\xf1", b"\xff\xf9"))
    if ext in (".webm", ".mkv"):
        return head[:4] == b"\x1a\x45\xdf\xa3"
    if ext in (".avi", ".wav"):
        return head[:4] == b"RIFF"
    if ext == ".mp3":
        return head[:3] == b"ID3" or (len(head) > 1 and head[0] == 0xFF and (head[1] & 0xE0) == 0xE0)
    if ext == ".flac":
        return head[:4] == b"fLaC"
    if ext == ".ogg":
        return head[:4] == b"OggS"
    return False


def save_media_upload(data, fname):
    """A video / audio file for a workflow input, saved as-is into the app's input folder."""
    if not data:
        raise ValueError("The file was empty.")
    if len(data) > MAX_MEDIA_UPLOAD:
        raise ValueError("That file is larger than %d MB." % (MAX_MEDIA_UPLOAD // (1024 * 1024)))
    orig = os.path.basename(fname or "upload")
    stem, ext = os.path.splitext(orig)
    ext = ext.lower()
    if ext not in MEDIA_EXT or not _media_sniff(data[:16], ext):
        raise ValueError("Please add an MP4, MOV, WebM, MKV video or an MP3, WAV, FLAC, OGG, M4A audio file.")
    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", stem).strip("._") or "media"
    name = "%s_%s%s" % (time.strftime("%Y%m%d_%H%M%S"), stem[:40], ext)
    dest_dir = os.path.join(INPUT, INPUT_SUB)
    os.makedirs(dest_dir, exist_ok=True)
    with open(os.path.join(dest_dir, name), "wb") as f:
        f.write(data)
    kind = "video" if MEDIA_EXT[ext].startswith("video") else "audio"
    return {"name": INPUT_SUB + "/" + name, "kind": kind, "size": len(data), "label": orig}


_inst_cache = {"t": 0, "fp": None, "idx": None}


def install_index(force=False):
    """ComfyUI's model folders + what's in them (cached a minute; re-read after downloads)."""
    if force or not _inst_cache["fp"] or time.time() - _inst_cache["t"] > 60:
        fp = comfy("GET", "/internal/folder_paths", timeout=15)
        _inst_cache.update(fp=fp, idx=INST.index_present(fp), t=time.time())
    return _inst_cache["fp"], _inst_cache["idx"]


FILE_CHOICES = os.path.join(DATA, "file_choices.json")


def file_choices(engine_id=None):
    """The user's own stand-ins for model files an engine wants but this PC doesn't have:
    {engine id: {wanted file (lower case): the file they already have}}."""
    try:
        d = json.load(open(FILE_CHOICES, encoding="utf-8"))
    except (OSError, ValueError):
        d = {}
    return (d.get(engine_id) or {}) if engine_id is not None else d


def set_file_choice(engine_id, wanted, use):
    d = file_choices()
    m = d.setdefault(engine_id, {})
    if use:
        m[wanted.lower()] = use
    else:
        m.pop(wanted.lower(), None)
    if not m:
        d.pop(engine_id, None)
    tmp = FILE_CHOICES + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, indent=1)
    os.replace(tmp, FILE_CHOICES)


def apply_file_choices(graph, engine_id):
    """Swap in the files the user picked instead of missing ones (by file name; fix_moved_files then finds the
    sub-folder). Only when the wanted file still isn't on this PC, so downloading it later wins by itself."""
    picks = file_choices(engine_id)
    if not picks:
        return []
    try:
        _fp, idx = install_index()
    except Exception:
        idx = {}
    have = {fn for m in (idx or {}).values() for fn in m}
    done = []
    for n in graph.values():
        for k, v in list((n.get("inputs") or {}).items()):
            if not isinstance(v, str):
                continue
            base = re.split(r"[\\/]", v)[-1].lower()
            if base in picks and base not in have:
                n["inputs"][k] = picks[base]
                done.append((v, picks[base]))
    return done


def _builtin_plan_item(idx, fp, hw, oi):
    """The built-in MiniMax H3 image engine (new pictures + edits) as a plan item: the files its own graphs load."""
    seen, nodes = {}, set()
    for g in (build_main_graph("t2i", "x", "1024x1024", 1, 6, {}, [], None)[0],
              build_main_graph("edit", "x", "1024x1024", 1, 6, {}, [INPUT_SUB + "/x.png"], (1024, 1024))[0]):
        for f in INST.plan_for(g, idx, fp, file_choices("builtin")):
            seen.setdefault(f["file"], f)
        nodes |= {n.get("class_type") for n in g.values() if n.get("class_type") and oi and n.get("class_type") not in oi}
    files = list(seen.values())
    missing = [f for f in files if not f["present"]]
    tgt = next((f["target_dir"] for f in missing if f.get("target_dir")), None) or COMFY_ROOT
    return {"id": "builtin", "name": "MiniMax H3 (built-in)", "family": "MiniMax H3", "media": "image",
            "fit": "ok", "fit_reason": "", "files": files, "missing": len(missing),
            "downloadable": sum(1 for f in missing if f.get("url")),
            "no_source": [f["file"] for f in missing if not f.get("url")], "missing_nodes": sorted(nodes),
            "free_gb": INST.free_gb(tgt)}



_FOLDER_WHAT = {"diffusion_models": "Main model", "unet": "Main model", "checkpoints": "Model", "text_encoders": "Text encoder",
                "clip": "Text encoder", "vae": "VAE (turns the result into a picture)", "loras": "LoRA (add-on)",
                "upscale_models": "Upscaler", "latent_upscale_models": "Upscaler", "geometry_estimation": "Body shape model",
                "model_patches": "Model add-on", "controlnet": "ControlNet", "clip_vision": "Picture reader",
                "audio_encoders": "Audio model", "sams": "Person finder"}


def _describe_files(files, card):
    """Add 'what' (plain words: Main model, Text encoder, Swap LoRA ...), 'for' (the workflow's name) and 'for_id' to
    each file of a setup plan, so the Set up box and the Downloads panel can say what is being downloaded and why."""
    labels = {}
    for m in ((card or {}).get("slots") or {}).get("models") or []:
        v = str(m.get("value") or "")
        if v:
            labels[re.split(r"[\\/]", v)[-1].lower()] = m.get("label") or m.get("title") or ""
    for f in files or []:
        base = re.split(r"[\\/]", str(f.get("file") or ""))[-1].lower()
        f["what"] = labels.get(base) or _FOLDER_WHAT.get(str(f.get("folder") or "").split("/")[0], "Model file")
        f["for"] = (card or {}).get("name") or "Comfy Studio"
        f["for_id"] = (card or {}).get("id") or ""
    return files


_SIZES_FILE = os.path.join(DATA, "model_sizes.json")
_sizes_lock = threading.Lock()


def _sizes():
    try:
        return json.load(open(_SIZES_FILE, encoding="utf-8"))
    except Exception:
        return {}


def remote_size_gb(url):
    """Size of a download in GB from its official link without downloading it (cached in data/model_sizes.json)."""
    if not url:
        return None
    cache = _sizes()
    if url in cache:
        return cache[url]
    try:
        req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "ComfyStudio"})
        with urllib.request.urlopen(req, timeout=10) as r:
            n = r.headers.get("X-Linked-Size") or r.headers.get("Content-Length")
        gb = (round(int(n) / 1e9, 2) or round(int(n) / 1e9, 4)) if n else None      # a 2 MB file isn't 0
    except Exception:
        return None
    if gb:
        with _sizes_lock:
            c = _sizes()
            c[url] = gb
            try:
                json.dump(c, open(_SIZES_FILE, "w", encoding="utf-8"))
            except OSError:
                pass
    return gb


def fill_sizes(files, wait=True):
    """size_gb for the missing files of a plan: from the cache at once; the rest asked in parallel (wait) or later."""
    cache = _sizes()
    todo = []
    for f in files or []:
        if f.get("present") or not f.get("url"):
            continue
        if cache.get(f["url"]):
            f["size_gb"] = cache[f["url"]]
        elif not f.get("size_gb"):
            todo.append(f)
    if not todo:
        return files

    def one(f):
        gb = remote_size_gb(f["url"])
        if gb:
            f["size_gb"] = gb
    threads = [threading.Thread(target=one, args=(f,), daemon=True) for f in todo[:12]]
    for th in threads:
        th.start()
    if wait:
        for th in threads:
            th.join(12)
    return files


ENHANCER_FILES = (
    ("fast", "Prompt Enhancer: Fast (Qwen3-VL 4B)", "qwen3vl_4b_fp8_scaled.safetensors"),
    ("quality", "Prompt Enhancer: Quality (Qwen 3.5 9B)", "qwen3.5_9b_w4a8_gptq.safetensors"),
)


def _enhancer_plan_item(idx, fp, oi):
    """The Enhance pill's models as a setup item: Fast (small, quick) and Quality (bigger). A PC without the Fast model
    runs Fast on the Quality one, which is slow on some cards, so this says which is here and offers the download."""
    try:
        have = combo_list(oi, "CLIPLoader", "clip_name") or []
    except Exception:
        have = []
    fast_name, fast_ok = PE.pick_fast_clip(have)
    base = lambda n: re.split(r"[\\/]", str(n)).pop().lower()
    quality_ok = any(base(n) == base(graphs.DEFAULTS["pe_clip_name"]) for n in have)
    files = []
    for key, what, name in ENHANCER_FILES:
        link = INST.links().get(name.lower()) or {}
        present = fast_ok if key == "fast" else quality_ok
        dirs = sorted((fp or {}).get(link.get("directory") or "text_encoders") or [],
                      key=lambda d: (os.path.basename(os.path.normpath(d)).lower() != "text_encoders",
                                     os.path.basename(os.path.dirname(os.path.normpath(d))).lower() != "models"))
        tgt = dirs[0] if dirs else None
        files.append({"file": name, "folder": link.get("directory") or "text_encoders", "present": bool(present),
                      "size_gb": 5.2 if key == "fast" else 7.3, "url": link.get("url"), "target_dir": tgt,
                      "what": what, "for": "Enhance pill", "for_id": "enhancer", "key": key,
                      "using": fast_name if (key == "fast" and fast_ok) else None})
    missing = [f for f in files if not f["present"]]
    return {"id": "enhancer", "name": "Prompt Enhancer (Enhance pill)", "family": "", "media": "text", "fit": "ok",
            "fit_reason": "", "files": files, "missing": len(missing),
            "downloadable": sum(1 for f in missing if f.get("url") and f.get("target_dir")),
            "no_source": [f["file"] for f in missing if not f.get("url")], "missing_nodes": [],
            "free_gb": INST.free_gb(next((f["target_dir"] for f in files if f.get("target_dir")), None) or COMFY_ROOT)}


# Files the app adds to a workflow by itself (Consistency boost, More detail). They are in no workflow file, so Set up
# can't list them: (what it's for, what you get, the workflows it helps, the files).
EXTRAS = (
    ("h3_image", "MiniMax H3 Image edits", "Keeps the same person, outfit and colours when the pose or scene changes, and "
     "extends a picture without moving what's already there.", ("builtin",), (CB.H3_FIDELITY, CB.H3_OUTPAINT)),
    ("qwen", "Qwen Image 2.1 edits", "Recolours, restyles and new backgrounds stay lined up with your photo, and old or "
     "blurry photos are repaired more faithfully.", ("qwen21_edit",), (CB.QWEN_CONSISTENCY, CB.QWEN_RESTORE)),
    ("krea2", "Krea 2 More detail", "A sharper finish when More detail is on.", ("krea2_t2i",), (CB.base(MD.REAL_VAE),)),
    ("moss", "MOSS Image", "Removes faint stripes in skies and plain walls.", ("moss_t2i",), (CB.MOSS_DESTRIPE,)),
    ("h3_long", "Long MiniMax H3 videos", "Faces stay natural from clip to clip instead of getting harsher.",
     ("h3_long_t2v", "h3_long_i2v"), (CB.ANTI_BURN, CB.LONG_TURBO, CB.LONG_TURBO_REF)),
)


def _extras_plan_item(idx, fp, hw, oi):
    """EXTRAS as a setup item, only for workflows this PC can already run."""
    def ready(wid):
        if wid == "builtin":
            return not any(f["folder"] == "diffusion_models" and not f["present"] for f in _builtin_plan_item(idx, fp, hw, oi)["files"])
        card = WF.get(wid)[0]
        return not missing_main_models(card, oi) and fit_verdict(apply_effective(card, hw), hw).get("fit") != "no"

    files, features = [], []
    for key, name, why, wids, stems in EXTRAS if oi else ():
        try:
            if not any(ready(w) for w in wids):
                continue
        except Exception as e:
            log.info("extras (%s): %s", key, e)
            continue
        fs = INST.plan_for({s: {"inputs": {"vae_name" if "vae" in s.lower() else "lora_name": s + ".safetensors"}} for s in stems}, idx, fp)
        for f in fs:
            f.update({"what": "Helper file", "for": name, "for_id": "extras", "page": INST.repo_page(f["url"]) if f.get("url") else None})
        files += fs
        features.append({"id": key, "name": name, "why": why, "files": [f["file"] for f in fs]})
    listed = {CB.base(n).lower() for n in combo_list(oi, "LoraLoaderModelOnly", "lora_name") + combo_list(oi, "VAELoader", "vae_name")}
    if any(f["present"] and CB.base(f["file"]).lower() not in listed for f in files):
        _oi_refresh_bg()          # just downloaded: let the next job find it
    missing = [f for f in files if not f["present"]]
    return {"id": "extras", "name": "Helpers for your workflows", "family": "", "media": "", "fit": "ok", "fit_reason": "",
            "files": files, "features": features, "missing": len(missing),
            "downloadable": sum(1 for f in missing if f.get("url") and f.get("target_dir")),
            "no_source": [f["file"] for f in missing if not f.get("url")], "missing_nodes": [],
            "free_gb": INST.free_gb(next((f["target_dir"] for f in files if f.get("target_dir")), None) or COMFY_ROOT)}


def install_plan(wid=None):
    """For each engine: fit for this PC, files present / missing (with official links), node packs, free space."""
    fp, idx = install_index()
    hw = hardware()
    try:
        oi = object_info()
    except Exception:
        oi = {}
    out = []
    if not wid or wid == "builtin":
        try:
            _b = _builtin_plan_item(idx, fp, hw, oi)
            _describe_files(_b.get("files"), {"name": _b.get("name") or "MiniMax H3 (built-in)", "id": "builtin"})
            out.append(_b)
        except Exception as e:
            log.info("install plan (built-in): %s", e)
    for card in WF.list_cards():
        if wid and card.get("id") != wid:
            continue
        try:
            card, graph = WF.get(card["id"])
        except Exception:
            continue
        files = _describe_files(INST.plan_for(graph, idx, fp, file_choices(card["id"])), card)
        missing = [f for f in files if not f["present"]]
        nodes = sorted({n.get("class_type") for n in graph.values() if n.get("class_type") and oi and n.get("class_type") not in oi})
        verdict = fit_verdict(apply_effective(card, hw), hw)
        tgt = next((f["target_dir"] for f in missing if f.get("target_dir")), None) or COMFY_ROOT
        out.append({
            "id": card["id"], "name": card.get("name"), "family": card.get("family"), "media": card.get("media"),
            "fit": verdict.get("fit"), "fit_reason": verdict.get("reason"),
            "files": files, "missing": len(missing), "downloadable": sum(1 for f in missing if f.get("url")),
            "no_source": [f["file"] for f in missing if not f.get("url")], "missing_nodes": nodes,
            "free_gb": INST.free_gb(tgt),
        })
    if not wid or wid == "enhancer":
        try:
            out.append(_enhancer_plan_item(idx, fp, oi))
        except Exception as e:
            log.info("install plan (enhancer): %s", e)
    if wid == "extras":
        out.append(_extras_plan_item(idx, fp, hw, oi))
    for it in out:          # sizes of what's still to download: one engine asked = wait; the full list = warm the cache
        try:
            fill_sizes(it.get("files"), wait=bool(wid))
        except Exception as e:
            log.info("plan sizes: %s", e)
    return {"hardware": {k: hw.get(k) for k in ("gpu", "vram_gb", "ram_gb", "profile")}, "items": out}


SETUP = {"id": None, "name": "", "state": "idle", "steps": [], "message": "", "t": 0}
SETUP_STEPS = [("nodes", "Node packs"), ("models", "Model files"), ("restart", "Restart ComfyUI"), ("check", "Check it's ready")]


def _setup_step(key, state, detail=""):
    for st in SETUP["steps"]:
        if st["key"] == key:
            st.update(state=state, detail=detail)
    SETUP["t"] = time.time()


def _comfy_back(timeout=240):
    """Wait for ComfyUI to answer again after a restart."""
    t0 = time.time()
    time.sleep(8)
    while time.time() - t0 < timeout:
        try:
            object_info(force=True)
            return True
        except Exception:
            time.sleep(5)
    return False


_REG_CACHE = {}


def _registry_repo(pack_id):
    """GitHub address of a pack in the official Comfy registry (api.comfy.org), or None."""
    if pack_id in _REG_CACHE:
        return _REG_CACHE[pack_id]
    url = None
    try:
        req = urllib.request.Request("https://api.comfy.org/nodes/" + urllib.parse.quote(pack_id),
                                     headers={"User-Agent": "ComfyStudio", "Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=20) as r:
            rep_ = (json.loads(r.read()) or {}).get("repository") or ""
        if CN.parse_github(rep_):
            o, n = CN.parse_github(rep_)
            url = "https://github.com/%s/%s" % (o, n)
    except Exception as e:
        log.info("registry lookup %s: %s", pack_id, e)
    _REG_CACHE[pack_id] = url
    return url


def _pack_urls_for(wid, classes):
    """{node class: GitHub url} for the missing nodes of an engine, from the pack stamps saved with the workflow."""
    out = {}
    try:
        card, _g = WF.get(wid)
    except Exception:
        return out
    for item in ((card.get("requires") or {}).get("custom_nodes") or []):
        cls, mod = item.get("class_type"), str(item.get("module") or item.get("github") or "").strip()
        if cls not in classes or not mod:
            continue
        if CN.parse_github(mod) and ("/" in mod):
            o, n = CN.parse_github(mod) if mod.startswith("http") else (mod.split("/")[0], mod.split("/")[1])
            out[cls] = "https://github.com/%s/%s" % (o, n)
        else:
            url = _registry_repo(mod)
            if url:
                out[cls] = url
    return out


def _setup_run(wid):
    """Everything an engine needs, in order, without more taps: the node packs Comfy Studio needs + any this engine
    uses, its model files (official links), a ComfyUI restart only when nodes were added, then a final check."""
    try:
        plan = (install_plan(wid).get("items") or [None])[0]
        if not plan:
            raise ValueError("That engine wasn't found.")
        if plan.get("fit") == "no":
            raise ValueError("This engine is too big for this PC, so nothing was installed. " + (plan.get("fit_reason") or ""))
        added_nodes, notes = False, []
        # 1. node packs
        _setup_step("nodes", "running", "Checking node packs\u2026")
        try:
            have = set(object_info(force=True))
        except Exception:
            raise ValueError("ComfyUI isn't answering. Start ComfyUI, then press Set up again.")
        req = [p for p in CN.required_status(HERE, NODES_DIR, have) if not p["installed"]]
        if req and os.path.isdir(NODES_DIR):
            jid = CN.start_required(HERE, DATA, NODES_DIR, comfy_py(), have)
            while CN.JOBS.get(jid, {}).get("state") == "running":
                _setup_step("nodes", "running", CN.JOBS[jid].get("message") or "Installing node packs\u2026")
                time.sleep(2)
            job = CN.JOBS.get(jid) or {}
            added_nodes = bool(job.get("done"))
            if job.get("failed"):
                notes.append("Some node packs didn't install: %s." % ", ".join(str(x) for x in job["failed"]))
        engine_nodes = list(plan.get("missing_nodes") or [])
        core_missing = []
        manager_ok = False
        gh_only = {}
        if engine_nodes:
            manager_ok = NM.manager_available()
            res = NM.resolve(engine_nodes) if manager_ok else {"manager": False, "packs": [], "unknown": list(engine_nodes)}
            packs = [pk["id"] for pk in (res.get("packs") or []) if pk.get("registry") and not pk.get("installed")]
            core_missing = list(res.get("unknown") or [])
            # packs the Manager knows but only as a GitHub link: installed straight from GitHub below
            gh_only = {}
            for pk in (res.get("packs") or []):
                if not pk.get("registry") and not pk.get("installed") and CN.parse_github(pk.get("repository") or ""):
                    for n in pk.get("nodes") or []:
                        gh_only[n] = pk["repository"]
            if packs:
                if not NM.manager_available():
                    notes.append("ComfyUI-Manager isn't available, so these node packs couldn't be added: %s." % ", ".join(packs))
                else:
                    r = NM.install(packs)
                    blocked_ids = {b.get("id") for b in (r.get("blocked") or [])}
                    for pk in (res.get("packs") or []):
                        if pk.get("id") in blocked_ids and CN.parse_github(pk.get("repository") or ""):
                            for n in pk.get("nodes") or []:
                                gh_only[n] = pk["repository"]
                            blocked_ids.discard(pk.get("id"))
                    for b in (r.get("blocked") or []):
                        if b.get("id") in blocked_ids:
                            notes.append("%s: %s" % (b.get("id"), b.get("reason")))
                    if r.get("queued"):
                        t0 = time.time()
                        while time.time() - t0 < 900:
                            q = NM.queue_status() or {}
                            busy = q.get("is_processing") or (q.get("total_count") or 0) > (q.get("done_count") or 0)
                            _setup_step("nodes", "running", "Installing %s\u2026" % ", ".join(r["queued"]))
                            if not busy:
                                break
                            time.sleep(3)
                        added_nodes = True
        # nodes the Manager couldn't place (or there is no Manager, as on most fresh installs): the workflow records
        # which pack each custom node comes from, so install those packs straight from GitHub
        left = [n for n in (core_missing if engine_nodes else []) if n not in have]
        if engine_nodes:
            left += [n for n in gh_only if n not in have and n not in left]
        looked_up = False
        if left and os.path.isdir(NODES_DIR):
            urls = _pack_urls_for(wid, left)
            for n, u in gh_only.items():
                urls.setdefault(n, u)
            rest = [n for n in left if n not in urls]
            if rest:
                # no Manager on this PC (or it didn't know them): look the nodes up in its public list instead
                _setup_step("nodes", "running", "Looking up which add-ons provide %s…" % ", ".join(rest[:3]))
                try:
                    urls.update(NM.lookup_public(rest))
                    looked_up = True
                except Exception as e:
                    log.info("public node lookup: %s", e)
            for url in sorted(set(urls.values())):
                try:
                    jid = CN.start_github(url, DATA, NODES_DIR, comfy_py())
                except ValueError as e:
                    if "already installed" in str(e):
                        added_nodes = True          # folder there, not loaded yet: the restart below loads it
                        continue
                    notes.append("%s: %s" % (url, e))
                    continue
                while CN.JOBS.get(jid, {}).get("state") == "running":
                    _setup_step("nodes", "running", "Installing %s from GitHub\u2026" % url.rsplit("/", 1)[-1])
                    time.sleep(2)
                j = CN.JOBS.get(jid) or {}
                if j.get("state") == "done":
                    added_nodes = True
                else:
                    notes.append("Couldn't install %s: %s" % (url.rsplit("/", 1)[-1], j.get("message") or "see the log"))
            core_missing = [n for n in core_missing if n not in urls]
        _setup_step("nodes", "done", "Added" if added_nodes else "Nothing needed")
        # 2. model files
        todo = [f for f in plan["files"] if not f["present"] and f.get("url") and f.get("target_dir")]
        if todo:
            _setup_step("models", "running", "Starting downloads\u2026")
            INST.start(todo, token=(app_paths.load(DATA).get("hf_token") or "").strip() or None)
            _inst_cache["t"] = 0
            time.sleep(1)
            while True:
                st = INST.status()
                a = st.get("active") or {}
                if not a and not (st.get("queue") or []):
                    break
                pct = int(100 * (a.get("got") or 0) / a["total"]) if a.get("total") else None
                left = len(st.get("queue") or [])
                _setup_step("models", "running", "%s%s%s" % (a.get("file") or "\u2026", " \u00b7 %d%%" % pct if pct is not None else "",
                                                             " \u00b7 %d more after this" % left if left else ""))
                time.sleep(2)
            errs = INST.status().get("errors") or []
            if errs:
                e = errs[-1]
                _setup_step("models", "error", "%s: %s" % (e.get("file"), e.get("error")))
                raise ValueError("A download stopped: %s \u2014 %s" % (e.get("file"), e.get("error")))
            _setup_step("models", "done", "%d file%s downloaded" % (len(todo), "" if len(todo) == 1 else "s"))
        else:
            _setup_step("models", "done", "All files already here" if not plan["missing"] else "Nothing downloadable")
        # 3. restart ComfyUI so new node packs load
        if added_nodes:
            _setup_step("restart", "running", "Restarting ComfyUI (about a minute)\u2026")
            ok, msg = restart_comfy_plain()
            if not ok:
                _setup_step("restart", "error", "Restart ComfyUI yourself")
                SETUP.update(state="needs", message="The node packs are installed. " + msg +
                             " Then press Set up again to finish.")
                return
            time.sleep(4)
            if not _comfy_back():
                _setup_step("restart", "error", "ComfyUI didn't come back")
                raise ValueError("ComfyUI didn't come back after the restart. Start it again, then press Set up to finish.")
            _oi["t"] = 0
            _setup_step("restart", "done", "Restarted")
        else:
            _setup_step("restart", "skipped", "Not needed")
        # 4. check
        _setup_step("check", "running", "Checking\u2026")
        _inst_cache["t"] = 0
        after = (install_plan(wid).get("items") or [{}])[0]
        problems = []
        if after.get("no_source"):
            problems.append("These files have no official download, so add them yourself or pick other files in "
                            "Settings: %s." % ", ".join(after["no_source"]))
        elif after.get("missing"):
            problems.append("%d file%s still missing." % (after["missing"], "" if after["missing"] == 1 else "s"))
        if after.get("missing_nodes"):
            still = after["missing_nodes"]
            core = [n for n in still if n in core_missing]
            other = [n for n in still if n not in core_missing]
            if core and (manager_ok or looked_up):
                problems.append("Your ComfyUI is too old for this engine: it doesn't have %s, and no add-on provides "
                                "them. Update ComfyUI (run update\\update_comfyui.bat in your ComfyUI folder, or "
                                "ComfyUI Manager \u203a Update ComfyUI), then press Set up again." % ", ".join(core[:6]))
            elif core:
                problems.append("Comfy Studio couldn't look up which add-on provides %s (no internet, or the list "
                                "didn't answer). Check the internet connection and press Set up again. If it still "
                                "fails, paste the add-on's GitHub link in Workflows \u203a Add-ons \u203a From GitHub."
                                % ", ".join(core[:6]))
            if other:
                problems.append("%s still isn't loaded. If ComfyUI wasn't restarted, close it and start it again, then "
                                "press Set up again." % ", ".join(other[:6]))
        problems += notes
        if problems:
            _setup_step("check", "error", "Not ready yet")
            SETUP.update(state="needs", message=" ".join(problems))
        else:
            _setup_step("check", "done", "Ready")
            SETUP.update(state="done", message="%s is set up and ready to use." % (plan.get("name") or "The engine"))
    except Exception as e:
        log.info("setup %s: %s", wid, e)
        for st in SETUP["steps"]:
            if st["state"] == "running":
                st.update(state="error")
        SETUP.update(state="error", message=str(e))
    SETUP["t"] = time.time()


def start_setup(wid):
    if SETUP.get("state") == "running":
        raise ValueError("Setup is already running for %s. Wait for it to finish." % (SETUP.get("name") or "another engine"))
    name = next((i.get("name") for i in (install_plan(wid).get("items") or [])), None)
    if not name:
        raise ValueError("That engine wasn't found.")
    SETUP.update(id=wid, name=name, state="running", message="",
                 steps=[{"key": k, "label": l, "state": "waiting", "detail": ""} for k, l in SETUP_STEPS], t=time.time())
    threading.Thread(target=_setup_run, args=(wid,), daemon=True).start()
    return dict(SETUP)


UPDATE_STATE = {"checked": 0, "status": None, "phase": "", "phase_until": 0}
# phase: "" | "waiting" (an important update is ready, something is generating) | "installing" (a short countdown so
# every open window can warn you) | "restarting"
UPDATE_GRACE = 60          # seconds of warning before an automatic install starts (an open page asks every minute)
# how often an open app looks for a new release on GitHub (well within GitHub's 60 requests an hour per PC);
# COMFYSTUDIO_UPDATE_EVERY (seconds) shortens it for testing
UPDATE_EVERY = max(60, int(os.environ.get("COMFYSTUDIO_UPDATE_EVERY") or 3600))


def auto_critical_on():
    """Important fixes install by themselves (only while idle) unless the user switched it off in Settings."""
    v = app_paths.load(DATA).get("auto_critical")
    return True if v is None else bool(v)


def _active_job_count():
    return len([j for j in jobs.values() if j.get("status") in ("queued", "running", "waiting_comfy")])


LORA_DIRS = []   # the LoRA folders (set when the page asks for the LoRA index)


def lora_online_on():
    """Looking LoRAs up online by their fingerprint (lora_lookup.py): on unless switched off in Settings."""
    return app_paths.load(DATA).get("lora_online") is not False


def _lora_targets():
    if not LORA_DIRS:
        try:
            fp, _idx = install_index()
            LORA_DIRS[:] = [d for d in (fp.get("loras") or []) if isinstance(d, str)]
        except Exception:
            return []
    if not LI.LAST:
        _lora_info("")
    out = []
    for name in list(LI.LAST):
        full = next((os.path.join(d, name) for d in LORA_DIRS if os.path.isfile(os.path.join(d, name))), None)
        if full and name.lower().endswith(".safetensors"):
            out.append((name, full))
    return out


LORA_WORKER = LL.Worker(DATA, _lora_targets, lora_online_on, lambda: _active_job_count() == 0, log)


def _note_version():
    """Remember which version ran last, so the page can say "Updated to x.y.z" once after an update (also after an
    update installed by an older version that didn't announce anything: its backup folder names the old version)."""
    try:
        st = app_paths.load(DATA)
        cur, prev = UPD.app_version(), st.get("last_version")
        if not prev:
            # first start of a version that remembers this: an update leaves data/_update/backup_<old version>
            olds = []
            for n in os.listdir(os.path.join(DATA, "_update")) if os.path.isdir(os.path.join(DATA, "_update")) else []:
                m = re.match(r"backup_(\d+(?:\.\d+)+)$", n)
                if m and UPD.vtuple(m.group(1)) < UPD.vtuple(cur):
                    olds.append(m.group(1))
            prev = max(olds, key=UPD.vtuple) if olds else cur
        if prev != cur:
            st["updated_from"], st["updated_at"] = prev, time.time()
        st["last_version"] = cur
        app_paths.save(DATA, st)
    except Exception as e:
        log.info("version note: %s", e)


def _set_phase(phase, until=0):
    UPDATE_STATE.update(phase=phase, phase_until=until)


def _auto_install(st):
    """An important update, installed by itself: wait while anything is generating (the page asks you to let it
    finish or stop it), warn every open window for a few seconds, then install and restart."""
    while True:
        if not auto_critical_on():
            _set_phase("")
            return False
        if _active_job_count() > 0:
            _set_phase("waiting")
            time.sleep(10)
            continue
        _set_phase("installing", time.time() + UPDATE_GRACE)
        time.sleep(UPDATE_GRACE)
        if _active_job_count() > 0:          # something was started anyway: wait again
            continue
        log.info("installing critical update %s automatically", st.get("latest"))
        res = UPD.apply()
        if res.get("updated"):
            _set_phase("restarting")
            UPD.restart_soon(port=PORT)
            return True
        _set_phase("")
        UPDATE_STATE["error"] = res.get("message") or "The update couldn't be installed."
        return False


def _update_loop():
    time.sleep(45)
    while True:
        try:
            if UPD.release_repo() or UPD.is_git_install():
                st = UPD.status(fetch=True)
                UPDATE_STATE.update(checked=time.time(), status=st)
                if st.get("critical") and st.get("behind") and auto_critical_on():
                    if _auto_install(st):
                        return
        except Exception as e:
            log.info("update check: %s", e)
            _set_phase("")
        time.sleep(UPDATE_EVERY)


def _pc_media(q):
    m = (q.get("media") or ["image"])[0]
    return m if m in ("image", "video", "audio") else "image"


def save_upload(data, fname):
    if not data:
        raise ValueError("The file was empty.")
    if len(data) > MAX_UPLOAD:
        raise ValueError("That image is larger than 80 MB.")
    kind = _sniff(data, fname)
    if not kind:
        raise ValueError("Please upload a JPEG, PNG, WebP, GIF, or BMP image. HEIC from iPhone needs a JPEG export if conversion is unavailable.")
    im = _open_image(data, kind, fname)
    w, h = im.size
    if w < 8 or h < 8:
        raise ValueError("That image is too small.")
    # Very large phone photos: downscale the working copy so ComfyUI can load them.
    converted = False
    if w * h > 40_000_000:
        from PIL import Image
        im.thumbnail((8192, 8192), Image.Resampling.LANCZOS)
        w, h = im.size
        converted = True
    needs_bake = bool((im.info or {}).get("h3_baked"))
    if kind == "heic" or converted or needs_bake or im.mode not in ("RGB", "L", "RGBA"):
        buf = io.BytesIO()
        rgb = im.convert("RGB") if im.mode != "RGB" else im
        rgb.save(buf, "JPEG", quality=92)
        data = buf.getvalue()
        kind = "jpeg"
        converted = True
    orig = os.path.basename(fname or "upload")
    stem, ext = os.path.splitext(orig)
    ext = {"jpeg": ".jpg", "png": ".png", "gif": ".gif", "webp": ".webp", "bmp": ".bmp", "heic": ".jpg"}.get(kind, ext or ".png")
    if converted:
        ext = ".jpg"
    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", stem).strip("._") or "image"
    name = "%s_%s%s" % (time.strftime("%Y%m%d_%H%M%S"), stem[:40], ext)
    dest_dir = os.path.join(INPUT, INPUT_SUB)
    os.makedirs(dest_dir, exist_ok=True)
    path = os.path.join(dest_dir, name)
    n = 1
    while os.path.exists(path):
        name = "%s_%s_%d%s" % (time.strftime("%Y%m%d_%H%M%S"), stem[:40], n, ext)
        path = os.path.join(dest_dir, name)
        n += 1
    with open(path, "wb") as f:
        f.write(data)
    rel = INPUT_SUB + "/" + name
    return {"name": rel, "filename": name, "width": w, "height": h, "url": "/api/input?name=" + urllib.parse.quote(rel)}


_size_cache = {}


def real_size(it):
    """(width, height) of the saved file itself. The size noted with a job is what was asked for: it can be missing
    (older items) or a little off (models round it), and the page needs the true shape to frame a picture."""
    key = (it.get("subfolder") or "", it.get("filename") or "")
    if key in _size_cache:
        return _size_cache[key]
    size, full = None, output_path(*key) if key[1] else None
    try:
        if full and os.path.isfile(full):
            if os.path.splitext(full)[1].lower() in VIDEO_EXT:
                size = None                      # a video's own size is noted correctly when it is made
            else:
                with open(full, "rb") as fh:
                    b = fh.read(24)
                if b[:8] == b"\x89PNG\r\n\x1a\n":
                    size = (int.from_bytes(b[16:20], "big"), int.from_bytes(b[20:24], "big"))
                else:
                    from PIL import Image
                    with Image.open(full) as im:
                        size = im.size
            _size_cache[key] = size
    except Exception:
        size = None
    return size


def make_thumb(full, size=384):
    cache = os.path.join(THUMBS, hashlib.sha1((full + "|s%d|%s|" % (size, THUMB_CACHE_VER) + str(os.path.getmtime(full))).encode()).hexdigest() + ".jpg")
    if os.path.isfile(cache):
        return open(cache, "rb").read()
    if os.path.splitext(full)[1].lower() in VIDEO_EXT:
        # a video: a frame from its first second (ffmpeg), so the Library shows a picture instead of text
        return open(pc_browse.video_frame_jpeg(full, cache, size), "rb").read()
    from PIL import Image, ImageOps
    im = ImageOps.exif_transpose(Image.open(full))
    im.thumbnail((size, size), Image.Resampling.LANCZOS)
    if im.mode not in ("RGB", "L"):
        im = im.convert("RGB")
    elif im.mode == "L":
        im = im.convert("RGB")
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=86)
    data = buf.getvalue()
    try:
        open(cache, "wb").write(data)
    except OSError:
        pass
    return data


# ------------------------------------------------------------------ HTTP
LOGIN_HTML = """<!doctype html>
<html lang="en"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>Comfy Studio</title>
<link rel="stylesheet" href="/static/app.css">
</head><body class="login-body">
<form class="login-card" method="post" action="/login">
  <p class="eyebrow">Comfy Studio</p>
  <h1>Enter the PIN</h1>
  <p class="lede">This screen is only shown on the tailnet. The PIN is in C:\\ComfyStudio\\data\\PIN.txt on the PC.</p>
  <input name="pin" type="password" inputmode="numeric" autocomplete="current-password" autofocus placeholder="PIN">
  <button type="submit">Unlock</button>
  <p class="err">%ERR%</p>
</form>
</body></html>"""


class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *a):
        log.info("%s " + fmt, self.client_address[0], *a)

    def _ip(self):
        return ipaddress.ip_address(self.client_address[0].removeprefix("::ffff:"))

    def local(self):
        return self._ip().is_loopback and not self.headers.get("X-Forwarded-For")

    def on_host(self):
        """True when the page is open on the PC that runs Comfy Studio (loopback, or this PC's own tailnet address)."""
        try:
            return self.local() or str(self._ip()) == str(ipaddress.ip_address(self.connection.getsockname()[0].removeprefix("::ffff:")))
        except Exception:
            return False

    def network_ok(self):
        ip = self._ip()
        return ip.is_loopback or ip in TAILNET

    def authed(self):
        if self.local():
            return True
        c = self.headers.get("Cookie") or ""
        m = re.search(r"(?:^|;\s*)h3_sess=([^;]+)", c)
        return bool(m and session_ok(m.group(1)))

    def send_bytes(self, code, body, ctype="application/json", headers=None):
        if isinstance(body, str):
            body = body.encode()
        # text (JSON, JS, CSS, HTML) is compressed when the browser accepts it: the library list goes from ~800 KB to
        # ~100 KB, which matters on a phone over Tailscale
        gz = False
        if len(body) > 2048 and ctype.split(";")[0] in ("application/json", "text/javascript", "text/css", "text/html") \
                and "gzip" in (self.headers.get("Accept-Encoding") or "").lower():
            body = gzip.compress(body, compresslevel=5)
            gz = True
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        if gz:
            self.send_header("Content-Encoding", "gzip")
            self.send_header("Vary", "Accept-Encoding")
        if not any((headers or {}) and k.lower() == "cache-control" for k in (headers or {})):
            if ctype.startswith(("application/json", "text/html")):
                self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _send_range(self, full, ctype, download_name=None):
        size = os.path.getsize(full)
        start, end = 0, size - 1
        rng = self.headers.get("Range") or ""
        m = re.match(r"bytes=(\d*)-(\d*)", rng)
        partial = False
        if m and (m.group(1) or m.group(2)):
            partial = True
            if m.group(1):
                start = int(m.group(1))
                if m.group(2):
                    end = min(int(m.group(2)), size - 1)
            else:
                start = max(0, size - int(m.group(2)))
        if start > end or start >= size:
            self.send_response(416)
            self.send_header("Content-Range", "bytes */%d" % size)
            self.end_headers()
            return
        self.send_response(206 if partial else 200)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(end - start + 1))
        self.send_header("Cache-Control", "max-age=3600")
        if partial:
            self.send_header("Content-Range", "bytes %d-%d/%d" % (start, end, size))
        if download_name:
            self.send_header("Content-Disposition", "attachment; filename=\"%s\"" % download_name)
        self.end_headers()
        with open(full, "rb") as f:
            f.seek(start)
            left = end - start + 1
            while left > 0:
                chunk = f.read(min(1 << 20, left))
                if not chunk:
                    break
                try:
                    self.wfile.write(chunk)
                except (BrokenPipeError, ConnectionResetError):
                    return
                left -= len(chunk)

    def j(self, obj, code=200):
        return self.send_bytes(code, json.dumps(obj), "application/json; charset=utf-8")

    def body(self, limit=MAX_UPLOAD):
        n = int(self.headers.get("Content-Length") or 0)
        if n > limit:
            raise ValueError("That upload is too large.")
        return self.rfile.read(n) if n else b""

    def do_GET(self):
        try:
            self._get()
        except (BrokenPipeError, ConnectionError):
            pass
        except Exception as e:
            log.exception("GET")
            try:
                self.j({"error": server_error_text(e)}, 500)
            except Exception:
                pass

    def do_POST(self):
        try:
            self._post()
        except (BrokenPipeError, ConnectionError):
            pass
        except ValueError as e:
            self.j({"error": str(e)}, 400)
        except Exception as e:
            log.exception("POST")
            try:
                self.j({"error": server_error_text(e)}, 500)
            except Exception:
                pass

    def _static(self, name):
        safe = os.path.basename(name)
        path = os.path.abspath(os.path.join(STATIC, safe))
        if not path.startswith(os.path.abspath(STATIC) + os.sep) or not os.path.isfile(path):
            return self.send_bytes(404, "not found", "text/plain")
        ext = os.path.splitext(path)[1].lower()
        ctype = {".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".html": "text/html; charset=utf-8", ".svg": "image/svg+xml", ".png": "image/png", ".ico": "image/x-icon"}.get(ext, "application/octet-stream")
        # app.js / app.css are asked for as ?v=<version>, and index.html (never cached) names a new version whenever
        # they change: so a versioned copy can be kept by the browser instead of re-downloading ~500 KB every time
        versioned = ext in (".js", ".css") and "v=" in urllib.parse.urlsplit(self.path).query
        cache = "public, max-age=31536000, immutable" if versioned else "no-store"
        return self.send_bytes(200, open(path, "rb").read(), ctype, {"Cache-Control": cache})

    def _get(self):
        if not self.network_ok():
            return self.send_bytes(403, "Forbidden", "text/plain")
        u = urllib.parse.urlsplit(self.path)
        path = u.path
        q = urllib.parse.parse_qs(u.query)
        if path.startswith("/static/"):
            return self._static(path[len("/static/"):])
        if not self.authed():
            if path.startswith("/api/"):
                return self.j({"error": "auth"}, 401)
            return self.send_bytes(200, LOGIN_HTML.replace("%ERR%", ""), "text/html; charset=utf-8")
        if path in ("/", "/index.html"):
            return self._static("index.html")
        if path == "/api/workflows":
            items = []
            hw = hardware()
            for c in WF.list_cards():
                it = {k: c.get(k) for k in ("id", "name", "family", "task", "media", "source", "picture_count", "missing_nodes",
                                            "saved", "description", "picture_min", "picture_max", "lengths", "default_length", "tune",
                                            "resolutions", "default_resolution", "aspects", "limits", "needs", "builtin", "alternative")}
                sl = c.get("slots") or {}
                it["has"] = {"seed": bool(sl.get("seed")), "negative": bool(sl.get("negative")),
                             "length": bool(sl.get("length") or sl.get("seconds")),
                             "size": bool(sl.get("width") or sl.get("res_label") or c.get("size_rule"))}
                if it.get("picture_min") is None:
                    it["picture_min"] = it["picture_max"] = len(sl.get("images") or [])
                it["lora_family"] = lora_family_for(c)
                it["camera_edit"] = CAMERA.edit_family(c)
                it["ref_choice"] = ref_mode_matters(c)
                it.update(fit_verdict(c, hw))
                eff = SP.effective(c, hw)
                if eff:
                    it.update(resolutions=eff["resolutions"], limits=eff["limits"], limits_basis=eff["basis"],
                              locked=eff.get("locked") or {})
                req = c.get("requires") or {}
                try:
                    oi_now = object_info()
                except Exception:
                    oi_now = {}
                it["missing_custom"] = sorted({x["class_type"] for x in req.get("custom_nodes") or [] if oi_now and x["class_type"] not in oi_now})
                it["missing_models"] = [m["file"] for m in req.get("loras") or [] if not _model_size_gb(m["file"])]
                it["missing_main"] = missing_main_models(c, oi_now)
                it["requires"] = {"models": [m["file"] for m in req.get("loras") or []],
                                  "custom_nodes": sorted({x.get("module") or x["class_type"] for x in req.get("custom_nodes") or []})}
                items.append(it)
            return self.j({"items": items, "tasks": WF.TASKS, "hardware": hw})
        if path == "/api/workflow":
            if (q.get("id") or [""])[0] == "builtin":
                return self.j({"card": {"id": "builtin", "name": "MiniMax H3 (built-in)"}, "knobs": [], "board": BOARD.builtin()})
            try:
                card, _graph = WF.get((q.get("id") or [""])[0])
            except ValueError as e:
                return self.j({"error": str(e)}, 404)
            clips = scenes_as_clips(card)
            card = dict(apply_effective(card, hardware()), scene_clips=clips)
            if card.get("media") == "image":
                # the user decides how big: up to 100 MP on any image engine; the model family's usual range
                # (MOSS 1-2 MP, MiniMax H3 2-8 MP ...) is only shown as "recommended"
                prof = next((p for p in WF.profiles() if p.get("id") == card.get("profile")), None)
                rec = card.get("mp_max") or (max(prof["mp_options"]) if prof and prof.get("mp_options") else None)
                card = dict(card, mp_max=max(float(card.get("mp_max") or 0), SP.IMAGE_MP_LIMIT), mp_rec=rec)
            try:
                knobs = WF.workflow_knobs(card, _graph, object_info())
            except Exception as e:
                log.info("workflow knobs: %s", e)
                knobs = []
            try:
                board = BOARD.build(card, _graph, object_info(), knobs)
            except Exception as e:
                log.info("workflow board: %s", e)
                board = None
            card["lora_family"] = lora_family_for(card)
            card["ref_choice"] = ref_mode_matters(card)
            card["camera_edit"] = CAMERA.edit_family(card)
            card["consistency"] = CB.fits(card)
            if MD.fits(card) and MD.parts(_graph):
                try:
                    card["more_detail"] = "ready" if MD.NODE in object_info() else "restart"
                except Exception:
                    card["more_detail"] = "restart"
            return self.j({"board": board, "card": card, "options": _wf_model_options(card, _graph), "summary": WF.summary(card), "knobs": knobs})
        if path == "/api/news/remote":
            return self.j(dict(news_remote(), version=UPD.app_version()))
        if path == "/api/swap/status":
            try:
                return self.j(dict(swap_status(), guides=CSW.GUIDE_LABELS, defaults=CSW.DEFAULTS, limits=CSW.LIMITS))
            except Exception as e:
                return self.j({"ready": False, "missing": [str(e)], "card": CSW.CARD_ID})
        if path == "/api/swap/check":
            txt = (q.get("prompt") or [""])[0]
            n = int((q.get("n") or ["0"])[0] or 0)
            return self.j({"swap": CSW.wants_swap(txt, max(2, n)), "body": CSW.body_mode(txt),
                           "places": CSW.position_words(txt)})
        if path == "/api/install/plan":
            try:
                return self.j(install_plan((q.get("id") or [""])[0] or None))
            except Exception as e:
                log.info("install plan: %s", e)
                return self.j({"error": "ComfyUI isn't answering, so the app can't check its model folders.", "items": []}, 503)
        if path == "/api/install/progress":
            return self.j(INST.status())
        if path == "/api/setup/status":
            return self.j(SETUP)
        if path == "/api/comfy/memory":
            return self.j({"mode": comfy_start_mode(), "style": comfy_manual_style(),
                           "active": COMFY_STYLE.get("active") or CM.style_of(COMFY_STYLE.get("argv") or []),
                           "can_restart": bool(comfy_restart_how()), "how": comfy_restart_how(),
                           "busy": bool(COMFY_STYLE.get("busy")), "names": CM.STYLE_NAMES})
        if path == "/api/loras/index":
            # every LoRA with its folder, model family and trigger words (read from the file itself)
            try:
                oi = object_info()
            except Exception:
                oi = {}
            names = [n for n in (combo_list(oi, "LoraLoaderModelOnly", "lora_name") or []) if n and n != "None"]
            try:
                fp, _idx = install_index()
                dirs = [d for d in (fp.get("loras") or []) if isinstance(d, str)]
            except Exception:
                dirs = []
            LORA_DIRS[:] = dirs
            return self.j(dict({"items": LI.build(names, dirs, DATA), "engine_family": LI.ENGINE_FAMILY,
                                "online": dict(LL.status(), on=lora_online_on())}, **LI.client_lists()))
        if path == "/api/loras/lookup":
            return self.j(dict(LL.status(), on=lora_online_on()))
        if path == "/api/console":
            # the Console pill: the app's own activity + ComfyUI's console, newer than what the page already has
            try:
                n = int((q.get("n") or ["0"])[0] or 0)
            except ValueError:
                n = 0
            return self.j(console_state(n, (q.get("t") or [""])[0], (q.get("all") or ["0"])[0] != "1"))
        if path == "/api/loras":
            # one node's info is quick (~0.1 s) and always current (new LoRA files show up at once)
            try:
                with urllib.request.urlopen(COMFY + "/object_info/LoraLoaderModelOnly", timeout=8) as f:
                    oi = json.loads(f.read())
            except Exception:
                try:
                    oi = object_info()
                except Exception:
                    oi = {}
            names = combo_list(oi, "LoraLoaderModelOnly", "lora_name") or []
            return self.j({"items": [n for n in names if n and n != "None"]})
        if path == "/api/hardware":
            hw = hardware()
            hw["image_mp_max"] = SP.image_mp_max(hw)
            hw["image_mp_tested"] = SP.image_mp_tested(hw)
            return self.j(hw)
        if path == "/api/upscale/options":
            it = gallery_get((q.get("id") or [""])[0])
            hw = hardware()
            try:
                oi = object_info()
            except Exception:
                oi = {}
            ms = SP.upscalers(hw, oi, os.path.join(COMFY_ROOT, "models"))
            short = min(it.get("width") or 720, it.get("height") or 720) if it else 720
            for m in ms:
                m["targets"] = [t for t in m["targets"] if dict(SP.TARGETS)[t] > short]
            return self.j({"methods": [m for m in ms if m["targets"]], "source_short": short, "hardware": hw})
        if path == "/api/pe/system":
            eng = (q.get("engine") or ["builtin"])[0] or "builtin"
            mode = "edit" if (q.get("mode") or ["t2i"])[0] == "edit" else "t2i"
            pe_mode = "quality" if (q.get("pe_mode") or ["fast"])[0] == "quality" else "fast"
            note, name, media, modes = "", "MiniMax H3", "image", ["t2i", "edit"]   # built-in: new pictures and edits
            tpl_media = "image"
            if eng != "builtin":
                try:
                    card, _g = WF.get(eng)
                except Exception:
                    return self.j({"error": "Unknown engine."}, 404)
                name = card.get("name") or eng
                note = PD.for_card(card).get("hint") or ""
                media = card.get("media") or "image"
                applies = card.get("enhance", True) is not False and bool((card.get("slots") or {}).get("prompt"))
                if media == "video":
                    lo, hi = int(card.get("picture_min") or 0), int(card.get("picture_max") or 0)
                    modes = (["t2i"] if lo == 0 else []) + (["edit"] if hi > 0 else [])
                else:      # pictures: new pictures (no Picture 1 needed) and edits (takes pictures)
                    modes = (["t2i"] if int(card.get("picture_min") or 0) == 0 else []) \
                        + (["edit"] if int(card.get("picture_max") or 0) > 0 else [])
                    if PD.for_card(card).get("id") != "minimax_h3_image":
                        tpl_media = graphs.GENERIC_MEDIA      # edits for other models: plain instruction
                if not applies or IDEO.own_writer(card, {"pe": True, "pe_mode": pe_mode}):      # (Magic Prompt has its own, fixed)
                    modes = []
                if media == "video":
                    tpl_media = "video"
            if modes and mode not in modes:
                mode = modes[0]
            return self.j({"engine": eng, "engine_name": name, "mode": mode, "pe_mode": pe_mode, "media": media,
                           "modes": modes, "default": graphs.default_pe_system(mode, pe_mode, tpl_media) if modes else "",
                           "custom": pe_override(eng, mode), "model_note": note})
        if path == "/api/understanding":
            eng = (q.get("engine") or ["builtin"])[0] or "builtin"
            d = UND.load(DATA)
            return self.j({"all": d.get("*") or {}, "engine": d.get(eng) or {}, "engine_id": eng})
        if path == "/api/nodes/job":
            j = CN.JOBS.get((q.get("id") or [""])[0])
            return self.j(j) if j else self.j({"error": "unknown job"}, 404)
        if path == "/api/nodes/required":
            try:
                have = object_info()
            except Exception:
                have = {}
            packs = CN.required_status(HERE, NODES_DIR, have, have)
            if have and any((x["installed"] and not x["loaded"]) or (x["outdated"] and time.time() - _oi["t"] > 60) for x in packs):
                try:                                  # on disk but not in the list: ask ComfyUI itself, not the cache
                    have = object_info(force=True)
                    packs = CN.required_status(HERE, NODES_DIR, have, have)
                except Exception:
                    pass
            failed = comfy_import_failures() if have else {}
            for x in packs:
                err = next((m for f, m in failed.items()
                            if f.lower() in [x["folder"].lower()] + [a.lower() for a in x.get("aliases") or []]), "")
                x["load_error"] = err if (x["installed"] and not x["loaded"]) else ""
            return self.j({"packs": packs, "comfy_up": bool(have), "nodes_dir": NODES_DIR,
                           "comfy_python": bool(comfy_py()), "can_restart": bool(comfy_restart_how())})
        if path == "/api/nodes/custom":
            return self.j({"installed": CN.installed(DATA), "comfy_python": bool(comfy_py()), "nodes_dir": NODES_DIR})
        if path == "/api/nodes/status":
            return self.j(NM.queue_status())
        if path == "/api/update/state":
            # what the last background check found (no network), plus the user's auto-fix choice
            st = dict(UPDATE_STATE.get("status") or {"version": UPD.app_version(), "repo": UPD.release_repo()})
            st["auto_critical"] = bool(auto_critical_on())
            st["checked"] = UPDATE_STATE.get("checked")
            st["phase"] = UPDATE_STATE.get("phase") or ""
            st["phase_left"] = max(0, int(round((UPDATE_STATE.get("phase_until") or 0) - time.time())))
            st["busy"] = _active_job_count()
            st["error"] = UPDATE_STATE.get("error") or ""
            saved = app_paths.load(DATA)
            if saved.get("updated_from") and time.time() - float(saved.get("updated_at") or 0) < 3 * 86400:
                st["updated_from"] = saved["updated_from"]       # shown once per browser as "Updated to x.y.z"
            repo = st.get("repo") or UPD.release_repo()
            if repo:
                st["notes_url"] = "https://github.com/%s/releases/tag/v%s" % (repo, st.get("latest") or st.get("version"))
                st["this_notes_url"] = "https://github.com/%s/releases/tag/v%s" % (repo, UPD.app_version())
            return self.j(st)
        if path == "/api/update/check":
            try:
                st = UPD.status(fetch=True)
                UPDATE_STATE.update(checked=time.time(), status=st)
                st = dict(st, auto_critical=bool(auto_critical_on()))
                return self.j(st)
            except Exception as e:
                return self.j({"error": str(e)}, 500)
        if path == "/api/camera/support":
            return self.j({"edit_support": CAMERA.catalog()["edit_support"]})
        if path == "/api/tour":
            return self.j({"seen": int(app_paths.load(DATA).get("tour_seen") or 0)})
        if path == "/api/status":
            foreign, running, pending = (False, [], [])
            up = comfy_up()
            if up:
                foreign, running, pending = comfy_busy_with_other(_our_prompt_ids())
            return self.j({
                "comfy": up,
                "busy": foreign,
                "running": len(running),
                "pending": len(pending),
                "port": PORT,
                "build": page_build(),
            })
        if path == "/api/config":
            try:
                oi = object_info()
                models = model_choices(oi)
            except Exception as e:
                models = model_choices({})
                log.info("config models: %s", e)
            res = [{"id": r[0], "label": r[1], "width": r[2], "height": r[3], "group": r[4]} for r in graphs.RESOLUTIONS]
            fast_clip, pe_small = PE.pe_clip_for("fast", (models.get("pe_clip_name") or []) + _clip_names(), graphs.DEFAULTS["pe_clip_name"])
            return self.j({
                "resolutions": res,
                "defaults": graphs.DEFAULTS,
                "models": models,
                "fast_pe_clip": fast_clip,
                "fast_pe_has_small_model": pe_small,
                "default_resolution": "2048x2048",
                "on_host": self.on_host(),   # this PC: "From my PC" browsing; other devices: their own file picker
                "default_steps": graphs.DEFAULTS["steps_t2i"],
                "default_pe": False,
                "aspects": list(graphs.ASPECT_RATIOS.keys()),
                "mp_min": graphs.MP_MIN,
                "mp_max": graphs.MP_MAX,
                "mp_step": graphs.MP_STEP,
                "mp_note": "The model works from about 4 to 20 megapixels and is at its best around 16 MP.",
                "default_pe_mode": "fast",
                "pe_hint": "Fast is lighter on an 8 GB card and usually finishes in seconds. Quality is the full enhancer and is slower.",
            })
        if path == "/api/size":
            aspect = (q.get("aspect") or ["1:1"])[0]
            mp = (q.get("mp") or ["4"])[0]
            mode = (q.get("mode") or ["t2i"])[0]
            res_token = (q.get("res") or [""])[0].strip()
            iw = (q.get("width") or [None])[0]
            ih = (q.get("height") or [None])[0]
            input_size = None
            if iw and ih:
                try:
                    input_size = (int(iw), int(ih))
                except ValueError:
                    input_size = None
            try:
                if res_token:
                    spec = graphs.resolve_size(res_token, mode=mode or "edit", input_size=input_size)
                else:
                    asp = str(aspect or "").strip()
                    mp_s = str(mp or "").strip().lower()
                    if graphs.is_keep_resolution(asp) or (asp.lower() in {"keep", "original", "picture1"} and mp_s in {"", "original", "orig", "keep"}):
                        spec = graphs.resolve_size("picture1:original", mode=mode or "edit", input_size=input_size)
                    elif asp.lower() in {"picture1", "match", "keep", "original"}:
                        token = "picture1:original" if mp_s in {"original", "orig", "keep", ""} else "picture1:%s" % (mp_s or "8")
                        spec = graphs.resolve_size(token, mode=mode or "edit", input_size=input_size)
                    else:
                        spec = graphs.resolve_size("custom:%s:%s" % (asp, mp), mode=mode, input_size=input_size)
            except ValueError as e:
                return self.j({"error": str(e)}, 400)
            w, h = spec.get("width"), spec.get("height")
            ow, oh = spec.get("output_width") or w, spec.get("output_height") or h
            if ow and oh and (q.get("more_detail") or [""])[0] == "1":
                ow, oh = MD.sizes(ow, oh)[2:]
            info = graphs.describe_size(ow, oh) if ow and oh else {"width": None, "height": None, "mp": None}
            info["width"] = ow
            info["height"] = oh
            info["model_width"] = w
            info["model_height"] = h
            info["original"] = bool(spec.get("original"))
            info["restore"] = bool(spec.get("restore"))
            info["picture1"] = bool(spec.get("picture1") or spec.get("original"))
            info["ref_megapixels"] = graphs.target_ref_megapixels(spec, input_size)
            info["match"] = False
            info["orig_width"] = spec.get("orig_width")
            info["orig_height"] = spec.get("orig_height")
            return self.j(info)
        if path == "/api/workflows/test/status":
            j = jobs.get((q.get("id") or [""])[0])
            if not j:
                return self.j({"error": "That test run wasn't found."}, 404)
            v = job_view(j)
            if v.get("status") == "error":
                v["problem"] = plain_test_problem(v.get("error") or "")
            return self.j(v)
        if path == "/api/jobs":
            out = []
            for i in reversed(order[-80:]):
                if i not in jobs:
                    continue
                if jobs[i].get("test_run"):
                    continue                    # Test runs show on the upload screen, not in the feed
                view = job_view(jobs[i])
                view["has_preview"] = bool(
                    live.get("preview")
                    and live.get("prompt_id") == jobs[i].get("prompt_id")
                    and time.time() - live.get("t", 0) < 30
                )
                jb = jobs[i]
                src0 = (jb.get("source_images") or [None])[0]
                view.update(phase=job_phase(jb), media=jb.get("media") or "image",
                            source0=src0, parent_id=lineage_get(src0) if src0 else None,
                            workflow_name=jb.get("workflow_name") or "", t_start=jb.get("t"))
                out.append(view)
            return self.j(out)
        if path.startswith("/api/job"):
            jid = (q.get("id") or [""])[0]
            job = jobs.get(jid)
            if not job:
                return self.j({"error": "not found"}, 404)
            view = job_view(job)
            view["has_preview"] = bool(live.get("preview") and live.get("prompt_id") == job.get("prompt_id") and time.time() - live.get("t", 0) < 30)
            return self.j(view)
        if path == "/api/live":
            jid = (q.get("id") or [""])[0]
            job = jobs.get(jid) if jid else None
            img = live.get("preview")
            if not img or time.time() - live.get("t", 0) > 30:
                return self.send_bytes(204, b"")
            if job and job.get("prompt_id") and live.get("prompt_id") not in (None, job.get("prompt_id")):
                return self.send_bytes(204, b"")
            if job and (job.get("inpaint") or {}).get("box"):
                img = inpaint_live(job, img) or img
            ctype = "image/jpeg" if img[:2] == b"\xff\xd8" else "image/png"
            return self.send_bytes(200, img, ctype, {"Cache-Control": "no-store"})
        if path == "/api/gallery":
            mode = (q.get("mode") or ["all"])[0].lower()
            fav_only = (q.get("fav") or ["0"])[0] in ("1", "true", "yes")
            items = []
            for it in gallery_all():
                if mode in ("t2i", "edit") and it.get("mode") != mode:
                    continue
                if fav_only and not it.get("fav"):
                    continue
                d = LIB.decorate(it)
                # the page never reads assist_preview, and prompt_sent only as a fall-back for prompt
                d.pop("assist_preview", None)
                if d.get("prompt_sent") == d.get("prompt"):
                    d.pop("prompt_sent", None)
                size = real_size(it)
                if size and size[0] and size[1]:
                    d["pw"], d["ph"] = size
                items.append(d)
                if len(items) >= 5000:       # was 200: older pictures were missing from the Library
                    break
            return self.j({"items": items})
        if path in ("/api/image", "/api/thumb", "/api/download"):
            jid = (q.get("id") or [""])[0]
            it = gallery_get(jid) or (jobs.get(jid) and {"id": jid, "filename": (jobs[jid].get("images") or [{}])[0].get("filename"), "subfolder": (jobs[jid].get("images") or [{}])[0].get("subfolder")})
            if not it or not it.get("filename"):
                return self.send_bytes(404, b"not found", "text/plain")
            full = output_path(it.get("subfolder") or "", it["filename"])
            if not full or not os.path.isfile(full) or not LIB.is_app_output(full, OUTPUT, APP_OUT):
                return self.send_bytes(404, b"not found", "text/plain")
            if path == "/api/thumb":
                try:
                    return self.send_bytes(200, make_thumb(full), "image/jpeg", {"Cache-Control": "max-age=86400"})
                except Exception:
                    pass
            if os.path.splitext(full)[1].lower() in VIDEO_EXT and path != "/api/thumb":
                return self._send_range(full, VIDEO_TYPES[os.path.splitext(full)[1].lower()],
                                        it["filename"] if path == "/api/download" else None)
            if path == "/api/thumb" and os.path.splitext(full)[1].lower() in VIDEO_EXT:
                log.info("video thumbnail failed for %s (is ffmpeg installed?)", it.get("filename"))
                return self.send_bytes(404, b"video", "text/plain")
            data, ctype = serve_oriented_bytes(full)
            headers = {"Cache-Control": "max-age=3600"}
            if path == "/api/download":
                headers["Content-Disposition"] = "attachment; filename=\"%s\"" % it["filename"]
            return self.send_bytes(200, data, ctype, headers)
        if path == "/api/input":
            name = (q.get("name") or [""])[0].replace("\\", "/")
            if not name or ".." in name.split("/"):
                return self.send_bytes(404, b"", "text/plain")
            full = os.path.abspath(os.path.join(INPUT, name.replace("/", os.sep)))
            root = os.path.abspath(INPUT)
            if not (full.startswith(root + os.sep) and os.path.isfile(full)):
                return self.send_bytes(404, b"", "text/plain")
            ext = os.path.splitext(full)[1].lower()
            if ext in MEDIA_EXT:
                if (q.get("frame") or [""])[0] == "1" and MEDIA_EXT[ext].startswith("video"):
                    try:
                        st = os.stat(full)
                        key = hashlib.sha1(("in|%s|%s|%s" % (full, st.st_mtime, st.st_size)).encode()).hexdigest()
                        cache = pc_browse.video_frame_jpeg(full, os.path.join(THUMBS, key + ".jpg"), 384)
                        return self.send_bytes(200, open(cache, "rb").read(), "image/jpeg", {"Cache-Control": "max-age=86400"})
                    except Exception:
                        return self.send_bytes(404, b"", "text/plain")
                if os.path.getsize(full) > MAX_MEDIA_UPLOAD:
                    return self.send_bytes(413, b"", "text/plain")
                return self.send_bytes(200, open(full, "rb").read(), MEDIA_EXT[ext], {"Cache-Control": "max-age=3600"})
            data, ctype = serve_oriented_bytes(full)
            return self.send_bytes(200, data, ctype, {"Cache-Control": "max-age=3600"})
        if path == "/api/source":
            it = gallery_get((q.get("id") or [""])[0])
            if not it:
                return self.send_bytes(404, b"not found", "text/plain")
            slot = (q.get("slot") or ["1"])[0]
            try:
                slot_n = int(slot)
            except ValueError:
                slot_n = 1
            snap = None
            for s in (it.get("input_snapshots") or []):
                if int(s.get("slot") or 0) == slot_n:
                    snap = s
                    break
            if snap is None and slot_n == 1 and it.get("source_filename"):
                snap = {"subfolder": it.get("source_subfolder") or "", "filename": it["source_filename"]}
            if not snap or not snap.get("filename"):
                return self.send_bytes(404, b"not found", "text/plain")
            full = output_path(snap.get("subfolder") or "", snap["filename"])
            if not full or not os.path.isfile(full) or not LIB.is_app_output(full, OUTPUT, APP_OUT):
                return self.send_bytes(404, b"not found", "text/plain")
            ctype = "image/png" if full.lower().endswith(".png") else "image/jpeg"
            return self.send_bytes(200, open(full, "rb").read(), ctype, {"Cache-Control": "max-age=3600"})
        # ----- From PC (read-only browse) -----
        if path == "/api/pc/roots":
            pub = pc_browse.public_roots(DATA)
            if isinstance(pub, dict) and ("shortcuts" in pub or "drives" in pub or "roots" in pub):
                # Flatten {roots, shortcuts, drives} to the top-level JSON object.
                return self.j(pub)
            return self.j({"roots": pub})
        if path == "/api/pc/list":
            try:
                off = max(0, int((q.get("offset") or ["0"])[0]))
                lim = max(1, min(200, int((q.get("limit") or ["80"])[0])))
                return self.j(pc_browse.list_dir(DATA, (q.get("root") or [""])[0], (q.get("path") or [""])[0], off, lim, media=_pc_media(q)))
            except ValueError as e:
                return self.j({"error": str(e)}, 400)
            except Exception:
                return self.j({"error": "Couldn't open that folder.", "dirs": [], "files": [], "total": 0, "more": False}, 400)
        if path == "/api/pc/recent":
            try:
                off = max(0, int((q.get("offset") or ["0"])[0]))
                lim = max(1, min(200, int((q.get("limit") or ["80"])[0])))
                return self.j(pc_browse.recent(DATA, off, lim, media=_pc_media(q)))
            except ValueError as e:
                return self.j({"error": str(e)}, 400)
            except Exception:
                return self.j({"error": "Couldn't list recent images.", "items": [], "total": 0, "more": False}, 400)
        if path == "/api/pc/search":
            try:
                off = max(0, int((q.get("offset") or ["0"])[0]))
                lim = max(1, min(200, int((q.get("limit") or ["80"])[0])))
                return self.j(pc_browse.search(
                    DATA,
                    (q.get("q") or [""])[0],
                    off,
                    lim,
                    rid=(q.get("root") or [""])[0],
                    rel=(q.get("path") or [""])[0],
                    media=_pc_media(q),
                ))
            except ValueError as e:
                return self.j({"error": str(e)}, 400)
            except Exception:
                return self.j({"error": "Couldn't search those folders.", "items": [], "total": 0, "more": False}, 400)
        if path == "/api/pc/thumb":
            try:
                data = pc_browse.thumb_bytes(DATA, THUMBS, (q.get("root") or [""])[0], (q.get("path") or [""])[0], size=384)
                return self.send_bytes(200, data, "image/jpeg", {"Cache-Control": "max-age=86400"})
            except ValueError as e:
                return self.j({"error": str(e)}, 400)
            except Exception:
                return self.send_bytes(404, b"", "text/plain")
        if path == "/api/pc/preview":
            try:
                data = pc_browse.thumb_bytes(DATA, THUMBS, (q.get("root") or [""])[0], (q.get("path") or [""])[0], size=1600, quality=88)
                return self.send_bytes(200, data, "image/jpeg", {"Cache-Control": "max-age=3600"})
            except ValueError as e:
                return self.j({"error": str(e)}, 400)
            except Exception:
                return self.send_bytes(404, b"", "text/plain")
        return self.send_bytes(404, "{}", "application/json")

    def _post(self):
        if not self.network_ok():
            return self.send_bytes(403, "{}", "application/json")
        path = urllib.parse.urlsplit(self.path).path
        if path == "/login":
            ip = str(self._ip())
            f = [t for t in _fails.get(ip, []) if time.time() - t < 600]
            if len(f) >= 6:
                return self.send_bytes(429, LOGIN_HTML.replace("%ERR%", "Too many tries. Wait 10 minutes."), "text/html; charset=utf-8")
            pin = urllib.parse.parse_qs(self.body(4096).decode()).get("pin", [""])[0]
            if hmac.compare_digest(_ph(pin, AUTH["salt"]), AUTH["hash"]):
                _fails.pop(ip, None)
                log.info("tailnet sign-in from %s", ip)
                return self.send_bytes(303, b"", "text/plain", {"Location": "/", "Set-Cookie": "h3_sess=%s; Path=/; Max-Age=2592000; HttpOnly; SameSite=Strict" % make_session()})
            _fails[ip] = f + [time.time()]
            log.info("wrong PIN from %s", ip)
            return self.send_bytes(401, LOGIN_HTML.replace("%ERR%", "Wrong PIN."), "text/html; charset=utf-8")
        if not self.authed():
            return self.j({"error": "auth"}, 401)
        if path == "/api/nodes/zip":
            fname = urllib.parse.unquote(self.headers.get("X-Filename") or "nodes.zip")
            try:
                raw = self.body(CN.MAX_ZIP)
                if not fname.lower().endswith(".zip"):
                    raise ValueError("Pick a .zip file with the node pack in it.")
                os.makedirs(NODES_DIR, exist_ok=True)
                return self.j({"job": CN.start_zip(raw, fname, DATA, NODES_DIR, comfy_py())})
            except ValueError as e:
                return self.j({"error": str(e)}, 400)
        if path == "/api/upload":
            ctype = (self.headers.get("Content-Type") or "")
            fname = urllib.parse.unquote(self.headers.get("X-Filename") or "upload.png")
            is_media = os.path.splitext(fname)[1].lower() in MEDIA_EXT
            try:
                raw = self.body(MAX_MEDIA_UPLOAD if is_media else MAX_UPLOAD)
            except ValueError:
                return self.j({"error": "That file is too large."}, 413)
            if ctype.startswith("multipart/form-data"):
                raw, fname = _parse_multipart(raw, ctype, fname)
                is_media = os.path.splitext(fname)[1].lower() in MEDIA_EXT
            try:
                if is_media:
                    return self.j(save_media_upload(raw, fname))
                return self.j(save_upload(raw, fname))
            except ValueError as e:
                return self.j({"error": str(e)}, 400)
        data = json.loads(self.body(2 * 1024 * 1024) or b"{}")
        if not isinstance(data, dict):
            raise ValueError("Bad request.")
        if path == "/api/clientlog":
            # errors and heartbeats from the page (phones included), for debugging what the PC can't see
            try:
                fp = os.path.join(DATA, "client.log")
                if os.path.exists(fp) and os.path.getsize(fp) > 2_000_000:
                    os.replace(fp, fp + ".old")
                with open(fp, "a", encoding="utf-8") as f:
                    f.write("%s %s %s" % (time.strftime("%H:%M:%S"), self.client_address[0], json.dumps(data)[:3000]) + chr(10))
            except Exception:
                pass
            return self.j({})
        for k in ("prompt", "negative", "mode", "workflow_id", "id"):
            if data.get(k) is not None and not isinstance(data[k], str):
                if isinstance(data[k], (list, dict)):      # never turn a list into the text "['x']" and run it
                    return self.j({"error": "That request wasn't understood (%s)." % k}, 400)
                data[k] = str(data[k])
        if path == "/api/workflows/warm":
            # the Workflows page is open: start the hidden ComfyUI page now, so the first upload is quick
            def _warm():
                try:
                    import comfy_convert
                    with comfy_convert._lock:
                        comfy_convert._ensure_page()
                        comfy_convert._state["t"] = time.time()
                        comfy_convert._schedule_idle_close()
                except Exception as e:
                    log.info("warm converter: %s", e)
            threading.Thread(target=_warm, daemon=True).start()
            return self.j({"ok": True})
        if path == "/api/workflows/inspect":
            text = data.get("text") or ""
            try:
                parsed = json.loads(text) if isinstance(text, str) else text
            except ValueError:
                return self.j({"error": "That file isn't a ComfyUI workflow (it isn't readable JSON). In ComfyUI use "
                                        "Workflow > Save, or Export, and upload that file."}, 400)
            section = data.get("section")
            # several workflows in one file (each in its own group, switched on with buttons): one entry per part
            parts = WF.sections(parsed) if section in (None, "") else []
            if parts:
                try:
                    oi = object_info()
                    # the cached node list may be older than a pack just installed: refresh it once if anything is missing
                    try:
                        g0, _ = WF.load_any(parsed, oi, section=parts[0]["id"])
                        if WF.scan(g0, oi).get("missing_nodes"):
                            oi = object_info(force=True)
                    except Exception:
                        oi = object_info(force=True)
                    out = []
                    for p in parts:
                        try:
                            g, w = WF.load_any(parsed, oi, section=p["id"])
                            c = WF.scan(g, oi)
                            c["task"] = WF.task_from_title(p["title"], c)
                            c["media"] = WF.TASK_MEDIA.get(c["task"], c.get("media") or "image")
                        except Exception as e:
                            log.info("part %s: %s", p["title"], e)
                            continue
                        c["name"] = (WF.plain_part_name(p["title"]) + " · " + ((data.get("name") or "").strip() or "Workflow"))[:80]
                        dkey = uuid.uuid4().hex[:12]
                        _wf_drafts[dkey] = (c, g, time.time())
                        out.append({"draft": dkey, "title": WF.plain_part_name(p["title"]), "task": c.get("task"),
                                    "media": c.get("media"), "plain": WF.plain_what(c),
                                    "ready": bool((c.get("slots") or {}).get("prompt")) and not c.get("missing_nodes"),
                                    "missing_nodes": c.get("missing_nodes") or [], "card": c, "summary": WF.summary(c),
                                    "candidates": _wf_candidates(g)})
                except Exception as e:
                    return self.j({"error": "Couldn't read that workflow: %s" % e}, 400)
                if out:
                    return self.j({"parts": out, "tasks": WF.TASKS,
                                   "message": "This file contains %d different workflows." % len(out)})
            try:
                oi = object_info()
                graph, warnings = WF.load_any(parsed, oi, section=section)
                card = WF.scan(graph, oi)
                if card.get("missing_nodes"):
                    # the cached node list may be older than a pack the user just installed: check once more
                    oi = object_info(force=True)
                    graph, warnings = WF.load_any(parsed, oi, section=section)
                    card = WF.scan(graph, oi)
                if WF.apply_app_mode(card, graph, WF.app_mode_inputs(parsed), oi):
                    warnings = ["Using the controls the workflow's author chose in ComfyUI App Mode."] + list(warnings)
            except ValueError as e:
                return self.j({"error": str(e)}, 400)
            except Exception as e:
                return self.j({"error": "Couldn't read that workflow: %s" % e}, 400)
            card["name"] = (data.get("name") or "").strip()[:80] or "My workflow"
            card["plain"] = WF.plain_what(card)
            draft = uuid.uuid4().hex[:12]
            _wf_drafts[draft] = (card, graph, time.time())
            for k in [k for k, v in _wf_drafts.items() if time.time() - v[2] > 3600]:
                _wf_drafts.pop(k, None)
            nodes = None
            if card.get("missing_nodes"):
                try:
                    nodes = NM.resolve(card["missing_nodes"])
                except Exception as e:
                    nodes = {"manager": False, "packs": [], "unknown": card["missing_nodes"], "message": str(e)}
            # where each missing node comes from (the pack stamps ComfyUI saves into a workflow)
            src = CN.node_sources(data.get("text") or "")
            node_sources = {c: src[c] for c in (card.get("missing_nodes") or []) if c in src}
            return self.j({"draft": draft, "card": card, "summary": WF.summary(card), "warnings": warnings,
                           "nodes": nodes, "node_sources": node_sources, "candidates": _wf_candidates(graph), "tasks": WF.TASKS})
        if path == "/api/swap/people":
            # find the people in Picture 1 (SAM 3.1) for the Swap sheet
            try:
                mp = float(data.get("mp") or CSW.DEFAULTS["mp"])
            except (TypeError, ValueError):
                mp = CSW.DEFAULTS["mp"]
            mp = min(CSW.LIMITS["mp"][1], max(CSW.LIMITS["mp"][0], mp))
            try:
                if not comfy_up():
                    return self.j({"error": "ComfyUI isn't running. Start it first (the app starts it when you press Generate)."}, 409)
                st = swap_status()
                if "the BFS Nodes add-on" in st["missing"] or any("SAM" in m for m in st["missing"]):
                    return self.j({"error": "Character swap isn't set up yet. Open Workflows and press Set up on "
                                            "\u201cMiniMax H3 \u00b7 Character swap\u201d.", "code": "setup"}, 409)
                res = swap_people(data.get("image"), mp, data.get("settings"))
                view = swap_people_view(res)
                view["auto"] = CSW.auto_pick(res.get("people") or [], int(data.get("refs") or 1), data.get("prompt") or "")
                return self.j(view)
            except ValueError as e:
                return self.j({"error": str(e)}, 400)
            except Exception as e:
                log.exception("swap people")
                return self.j({"error": "Couldn't look for people: %s" % e}, 500)
        if path == "/api/install/choose":
            # "I already have this model": use one of the user's own files instead of downloading the wanted one
            wid, want, use = str(data.get("id") or ""), str(data.get("file") or ""), str(data.get("use") or "")
            plan = install_plan(wid).get("items") or []
            if not plan or not want:
                return self.j({"error": "Unknown engine or file."}, 404)
            item = next((f for f in plan[0]["files"] if f["file"].lower() == want.lower()), None)
            if not item:
                return self.j({"error": "That engine doesn't use %s." % want}, 400)
            if use and use not in (item.get("alternatives") or []) and use != item.get("using"):
                return self.j({"error": "%s isn't in that model folder on this PC." % use}, 400)
            set_file_choice(wid, want, use)
            _inst_cache["t"] = 0
            return self.j({"ok": True, "item": (install_plan(wid).get("items") or [None])[0]})
        if path == "/api/install/start":
            wid = str(data.get("id") or "")
            plan = install_plan(wid).get("items") or []
            if not plan:
                return self.j({"error": "Unknown engine."}, 404)
            it = plan[0]
            if it["fit"] == "no":
                return self.j({"error": "This engine is too big for this PC, so nothing was downloaded. " + (it.get("fit_reason") or "")}, 400)
            todo = [f for f in it["files"] if not f["present"] and f.get("url") and f.get("target_dir")]
            only = data.get("files")
            if isinstance(only, list) and only:
                todo = [f for f in todo if f["file"] in only]
            if not todo:
                return self.j({"error": "Nothing to download: " + ("every file is already here." if not it["missing"] else
                                                                  "the missing files have no official link; add them yourself.")}, 400)
            try:
                INST.start(todo, token=(app_paths.load(DATA).get("hf_token") or "").strip() or None)
            except ValueError as e:
                return self.j({"error": str(e)}, 400)
            _inst_cache["t"] = 0
            return self.j({"ok": True, "queued": [f["file"] for f in todo]})
        if path == "/api/install/cancel":
            INST.cancel()
            return self.j({"ok": True})
        if path == "/api/comfy/memory":
            st = app_paths.load(DATA)
            if data.get("mode") in ("auto", "manual"):
                st["comfy_start"] = data["mode"]
            if data.get("style") in CM.STYLES:
                st["comfy_style"] = data["style"]
            app_paths.save(DATA, st)
            msg = "Saved."
            if data.get("apply"):
                if _active_job_count() or (comfy_queue() or {}).get("queue_running"):
                    return self.j({"error": "Something is generating. Let it finish, then press Restart again."}, 409)
                style = comfy_manual_style()
                try:
                    restart_comfy_style(style, wait=False)
                except ValueError as e:
                    return self.j({"error": str(e)}, 400)
                msg = "Restarting ComfyUI in %s mode. This takes about a minute." % CM.STYLE_NAMES[style].lower()
            return self.j({"ok": True, "message": msg, "mode": comfy_start_mode(), "style": comfy_manual_style()})
        if path == "/api/setup/start":
            try:
                return self.j(start_setup(str(data.get("id") or "")))
            except ValueError as e:
                return self.j({"error": str(e)}, 400)
        if path == "/api/workflows/test":
            # Test run: the upload, saved as a hidden test entry, run once small through the normal Generate path
            try:
                card, graph = _card_from_draft(data)
            except ValueError as e:
                return self.j({"error": str(e)}, 400)
            card["id"] = "wft_" + re.sub(r"[^A-Za-z0-9]", "", data.get("draft") or "")[:12]
            card["test_only"] = True
            card["name"] = "Test run: " + (card.get("name") or "workflow")
            WF.save(card, graph)
            _wf_test_ids[data.get("draft")] = card["id"]
            try:
                job = submit_workflow_job(_test_request(card))
            except ValueError as e:
                return self.j({"ok": False, "test_id": card["id"], "problem": plain_test_problem(str(e))})
            except Exception as e:
                log.exception("test run")
                return self.j({"ok": False, "test_id": card["id"], "problem": plain_test_problem(str(e))})
            job["test_run"] = True
            return self.j({"ok": True, "job": job["id"], "test_id": card["id"], "prompt": job.get("prompt_user") or ""})
        if path == "/api/workflows/save":
            d = _wf_drafts.get(data.get("draft") or "")
            if not d:
                return self.j({"error": "This upload expired. Upload the file again."}, 400)
            try:
                card, graph = _card_from_draft(data)
            except ValueError as e:
                return self.j({"error": str(e)}, 400)
            tid = _wf_test_ids.pop(data.get("draft"), None)
            if tid:
                try:
                    WF.delete(tid)          # the hidden test entry: the real one replaces it
                except ValueError:
                    pass
            saved = WF.save(card, graph)
            _wf_drafts.pop(data.get("draft"), None)
            return self.j({"card": saved})
        if path == "/api/workflows/delete":
            try:
                WF.delete(data.get("id") or "")
            except ValueError as e:
                return self.j({"error": str(e)}, 400)
            return self.j({"ok": True})
        if path == "/api/pe/system":
            eng = str(data.get("engine") or "builtin")[:80]
            mode = "edit" if data.get("mode") == "edit" else "t2i"
            if eng != "builtin":
                try:
                    WF.get(eng)
                except Exception:
                    return self.j({"error": "Unknown engine."}, 404)
            text = data.get("text")
            if text is not None and not isinstance(text, str):
                return self.j({"error": "That request wasn't understood (text)."}, 400)
            d = pe_prompts()
            cur = dict(d.get(eng) or {})
            if data.get("reset") or not (text or "").strip():
                cur.pop(mode, None)
            else:
                if len(text) > 20000:
                    return self.j({"error": "That system prompt is too long (20,000 characters at most)."}, 400)
                cur[mode] = text.strip()
            if cur:
                d[eng] = cur
            else:
                d.pop(eng, None)
            tmp = PE_PROMPTS + ".tmp"
            json.dump(d, open(tmp, "w", encoding="utf-8"), indent=1, ensure_ascii=False)
            os.replace(tmp, PE_PROMPTS)
            return self.j({"ok": True, "custom": cur.get(mode, "")})
        if path == "/api/understanding":
            eng = str(data.get("engine") or "builtin")[:80]
            key = "*" if data.get("scope") == "all" else eng
            d = UND.load(DATA)
            if data.get("reset"):
                d.pop(key, None)
            else:
                if not isinstance(data.get("words", []), list) or not isinstance(data.get("extra", ""), str):
                    return self.j({"error": "That request wasn't understood."}, 400)
                entry = UND.clean({"words": data.get("words") or [], "extra": data.get("extra") or ""})
                if entry:
                    d[key] = entry
                else:
                    d.pop(key, None)
            UND.save(DATA, d)
            return self.j({"ok": True, "saved": d.get(key) or {}})
        if path == "/api/nodes/required":
            try:
                if not os.path.isdir(NODES_DIR):
                    raise ValueError("ComfyUI's custom_nodes folder wasn't found.")
                try:
                    have = object_info(force=True)
                except Exception:
                    have = {}
                return self.j({"job": CN.start_required(HERE, DATA, NODES_DIR, comfy_py(), have, oi=have)})
            except ValueError as e:
                return self.j({"error": str(e)}, 400)
        if path == "/api/nodes/github":
            try:
                if not os.path.isdir(NODES_DIR):
                    raise ValueError("ComfyUI's custom_nodes folder wasn't found.")
                return self.j({"job": CN.start_github(str(data.get("url") or ""), DATA, NODES_DIR, comfy_py())})
            except ValueError as e:
                return self.j({"error": str(e)}, 400)
        if path == "/api/nodes/remove":
            try:
                return self.j(CN.remove(str(data.get("name") or ""), DATA, NODES_DIR))
            except ValueError as e:
                return self.j({"error": str(e)}, 400)
        if path == "/api/nodes/install":
            try:
                return self.j(NM.install([str(x) for x in (data.get("packs") or [])][:12]))
            except Exception as e:
                return self.j({"error": "Install failed: %s" % e}, 500)
        if path == "/api/estimate":
            return self.j(estimate_request(data if isinstance(data, dict) else {}) or {})
        if path == "/api/scenes/redo":
            try:
                return self.j({"job": job_view(redo_scene(data))})
            except ValueError as e:
                return self.j({"error": str(e)}, 400)
        if path == "/api/upscale":
            try:
                return self.j({"job": job_view(upscale_submit(data))})
            except ValueError as e:
                return self.j({"error": str(e)}, 400)
        if path == "/api/comfy/start":
            try:
                return self.j({"ok": True, "message": start_comfy(data.get("profile") or "everyday")})
            except ValueError as e:
                return self.j({"error": str(e)}, 400)
        if path == "/api/comfy/stop":
            try:
                return self.j({"ok": True, "message": stop_comfy(bool(data.get("force")))})
            except ValueError as e:
                return self.j({"error": str(e), "busy": "generating" in str(e)}, 400)
        if path == "/api/comfy/switch":
            try:
                return self.j({"ok": True, "message": switch_comfy_profile(data.get("profile") or "")})
            except ValueError as e:
                return self.j({"error": str(e)}, 400)
        if path == "/api/comfy/restart":
            ok, msg = restart_comfy_plain()
            return self.j({"ok": True, "message": msg} if ok else {"ok": False, "error": msg}, 200 if ok else 409)
        if path == "/api/update/apply":
            busy = _active_job_count()
            if busy and not data.get("stop"):
                return self.j({"busy": busy, "error": "Something is generating. Let it finish, or choose Stop and install."}, 409)
            if busy:
                for jid in [k for k, v in list(jobs.items()) if v.get("status") in ("queued", "running", "waiting_comfy")]:
                    try:
                        cancel(jid)
                    except Exception:
                        pass
                for _ in range(30):
                    if not _active_job_count():
                        break
                    time.sleep(1)
            _set_phase("installing")
            try:
                res = UPD.apply()
            except ValueError as e:
                _set_phase("")
                return self.j({"error": str(e)}, 400)
            if res.get("updated"):
                _set_phase("restarting")
                UPD.restart_soon(port=PORT)
            else:
                _set_phase("")
            return self.j(res)
        if path == "/api/loras/user":
            # your own trigger words / "use when the prompt mentions" words / settings for one LoRA
            name = str(data.get("name") or "")
            if not name or not LI.is_lora_file(name):
                return self.j({"error": "Which LoRA? (no name sent)"}, 400)
            try:
                saved = LI.save_user(DATA, name, data)
            except OSError as e:
                return self.j({"error": "Couldn't save that (%s)." % e}, 500)
            LI.LAST.clear()   # rebuilt with your words on the next request
            return self.j({"ok": True, "saved": saved})
        if path == "/api/loras/lookup":
            st = app_paths.load(DATA)
            if "on" in data:
                st["lora_online"] = bool(data.get("on"))
                app_paths.save(DATA, st)
            if lora_online_on():
                LORA_WORKER.kick.set()
            return self.j(dict(LL.status(), on=lora_online_on()))
        if path == "/api/settings/hf_token":
            # the user's own Hugging Face token, only for licence-gated models; kept in data/settings.json on this PC
            tok = str(data.get("token") or "").strip()
            if tok and (not re.fullmatch(r"hf_[A-Za-z0-9]{20,120}", tok)):
                return self.j({"error": "That doesn't look like a Hugging Face token (they start with hf_)."}, 400)
            st = app_paths.load(DATA)
            if tok:
                st["hf_token"] = tok
            else:
                st.pop("hf_token", None)
            app_paths.save(DATA, st)
            return self.j({"ok": True, "saved": bool(tok)})
        if path == "/api/update/auto":
            st = app_paths.load(DATA)
            st["auto_critical"] = bool(data.get("on"))
            app_paths.save(DATA, st)
            return self.j({"auto_critical": st["auto_critical"]})
        if path == "/api/generate":
            if UPDATE_STATE.get("phase") in ("installing", "restarting"):
                return self.j({"error": "Comfy Studio is installing an important update and restarts in a few seconds. "
                                        "Try again in a minute; your library and settings are kept."}, 503)
            if not comfy_up() and _comfy_local():
                # ComfyUI is stopped: start it and build the job once it answers (building it now would skip the
                # checks that need ComfyUI's node list)
                try:
                    _clean_request(data)
                except ValueError as e:
                    return self.j({"error": str(e)}, 400)
                return self.j({"job": job_view(defer_until_comfy(data))})
            try:
                job = submit_job(data)
            except NeedsAction as e:
                if can_auto_switch(data, e):
                    return self.j({"job": job_view(defer_until_comfy(data, e.extra.get("profile")))})
                return self.j(dict({"error": str(e), "code": e.code}, **e.extra), 409)
            except ValueError as e:
                return self.j({"error": str(e)}, 400)
            return self.j({"job": job_view(job)})
        if path == "/api/scenes":
            # the Scenes panel: the prompt as scenes, plus a length / resolution asked for in plain words
            txt = str(data.get("text") or "")[:20000]
            return self.j(dict(SC.parse(txt, data.get("loose") is not False, data.get("by_sentence") is True), wishes=SC.wishes(txt)))
        if path == "/api/aliases":
            loaded = data.get("loaded") or data.get("slots") or []
            prompt = data.get("prompt") or ""
            return self.j(aliases.normalize(prompt, loaded))
        if path == "/api/appearance/prefetch":
            raw_names = data.get("names") if isinstance(data.get("names"), list) else []
            if data.get("name"):
                raw_names = list(raw_names) + [data.get("name")]
            queued = cached = 0
            try:
                for name in raw_names:
                    pth = _safe_input_path(name)
                    if pth:
                        NUDITY.prefetch(pth)        # dressed or not, checked now so Generate never waits
                    if not pth:
                        continue
                    digest = APPEARANCE.file_digest(pth)
                    if digest and APPEARANCE.cache_get(digest):
                        cached += 1
                    elif APPEARANCE.prefetch(pth):
                        queued += 1
            except Exception:
                pass
            return self.j({"ok": True, "queued": queued, "cached": cached})
        if path == "/api/assist":
            prompt = data.get("prompt") or ""
            try:
                n = int(data.get("n_images") or 0)
            except (TypeError, ValueError):
                n = 0
            roles = data.get("image_roles") if data.get("image_roles") is not None else (data.get("roles") or [])
            ref_mode = bool(data.get("ref_mode"))
            enabled = True if "enabled" not in data else bool(data.get("enabled"))
            camera = data.get("camera") or {}
            mode = data.get("mode") or ("ref" if ref_mode else "edit")
            loaded = set(range(1, max(n, 0) + 1))
            plain = auto_words(data)
            typed = prompt
            if plain and enabled:
                prompt = WORDS.plain_english(UND.apply_words(prompt, DATA, str(data.get("workflow_id") or "builtin")))
            slang = WORDS.changes(typed, prompt) if prompt != typed else []
            alias_info = aliases.normalize(prompt, loaded)
            aspect = data.get("aspect")
            resolution = data.get("resolution")
            try:
                aw = int(data["width"]) if data.get("width") else None
                ah = int(data["height"]) if data.get("height") else None
            except (TypeError, ValueError):
                aw = ah = None
            try:
                appearances = appearances_for(data.get("images") or [], wait=0.25)
            except Exception:
                appearances = []
            card = {}                      # each engine is told in its own way, so the preview asks for the one in use
            if data.get("workflow_id"):
                try:
                    card = WF.get(str(data.get("workflow_id")))[0] or {}
                except Exception:
                    card = {}
            if card.get("media") == "video":
                if enhance_writes(dict(data, auto_assist=enabled), card):
                    return self.j({"prompt": alias_info["text"], "read": [], "video": True, "appended": "", "intent": "video", "enhance": True})
                said = PLAIN.video_text(alias_info["text"], n) if enabled and plain else alias_info["text"]
                return self.j({"prompt": said, "read": slang + PLAIN.video_labels(alias_info["text"]) if enabled and plain else [], "video": True,
                               "appended": said if said.strip() != alias_info["text"].strip() else "", "intent": "video"})
            krea = card.get("edit_kind") == "krea_edit"
            data = dict(data, edit_type=IDEO.edit_type(card, data))
            if data["edit_type"] == "precise":
                n = min(n, 1)
            if card and card.get("media") == "image" and not ref_mode_matters(card):
                ref_mode, mode = False, "edit" if mode == "ref" else mode
            if card and card.get("assist", True) is False and not (krea and plain):
                return self.j({"prompt": alias_info["text"], "read": [], "appended": "", "intent": "none"})
            info = ASSIST.build_assist_prompt(
                alias_info["text"], image_roles=roles, n_images=n,
                ref_mode=ref_mode, enabled=enabled, camera=camera, mode=mode,
                aspect=aspect, width=aw, height=ah, resolution=resolution,
                appearances=appearances, style="krea_edit" if krea and n else "", plain=plain, stay=data.get("edit_type") == "precise",
                family=(PD.for_card(card).get("id") or "") if card else "minimax_h3_image",
            )
            info["read"] = slang + (info.get("read") or [])
            pe_on = bool(data.get("pe"))
            if n and mode == "edit" and IDEO.smart_wanted(card, dict(data, auto_assist=enabled), IDEO.own_writer(card, data), pe_on, camera):
                smart = smart_edit_plan(data, info.get("intent"), n, False)
                if smart:                  # Smart Edit writes it: show its reading, not the notes that won't be sent
                    cap = json.loads(smart["caption"])["instruction_caption"]
                    info["read"] = slang + [re.sub(r"^(?:The same [\w ]+? from image 1|Image 1), ", "", cap["high_level_instruction"]).rstrip(".")]
                    info["appended"] = "\n".join(c["desc"] for c in cap["content_change_instructions"] + cap["style_change_instructions"])
            spot = SMART.new_place(alias_info["text"]) if n == 1 and mode == "edit" and plain else None
            info["new_place"] = bool(spot and not spot["thing"])       # the page shows Krea 2 Edit's setting for it
            if enhance_writes(dict(data, auto_assist=enabled), card):      # the enhancer writes it: nothing of this is sent
                info.update(enhance=True, read=[], appended="", layout=None, layout_hint="")
            info["alias_text"] = alias_info["text"]
            info["alias_warnings"] = alias_info.get("warnings") or []
            return self.j(info)
        if path == "/api/tour":
            try:
                st = app_paths.load(DATA)
                st["tour_seen"] = max(int(st.get("tour_seen") or 0), int(data.get("seen") or 0))
                app_paths.save(DATA, st)
            except Exception as e:
                return self.j({"error": str(e)}, 400)
            return self.j({"ok": True})
        if path == "/api/cancel":
            return self.j({"msg": cancel(str(data.get("id") or ""))})
        if path == "/api/setpin":
            if PC_ONLY:
                return self.j({"error": "This version only runs on this PC, so it has no PIN."}, 404)
            if not self.local():
                return self.j({"error": "Change the PIN from the PC itself."}, 403)
            pin = str(data.get("pin") or "")
            if not re.fullmatch(r"\d{4,10}", pin):
                return self.j({"error": "PIN must be 4-10 digits."}, 400)
            return self.j({"msg": set_pin(pin)})
        if path == "/api/pc/pick":
            items = data.get("items")
            if not items:
                items = [{"root": data.get("root", ""), "path": data.get("path", "")}]
            if len(items) > 16:
                return self.j({"error": "You can add at most 16 pictures at once."}, 400)
            out = []
            try:
                for it in items:
                    rid, rel = str(it.get("root") or ""), str(it.get("path") or "")
                    if pc_browse.media_kind(rel) in ("video", "audio"):
                        full, fname, _k = pc_browse.open_media_file(DATA, rid, rel, MAX_MEDIA_UPLOAD)
                        with open(full, "rb") as fh:
                            out.append(save_media_upload(fh.read(), fname))
                        continue
                    raw, fname = pc_browse.open_image_file(DATA, rid, rel, MAX_UPLOAD)
                    out.append(save_upload(raw, fname))
            except ValueError as e:
                return self.j({"error": str(e)}, 400)
            return self.j({"items": out, "item": out[0] if out else None})
        if path == "/api/favourite":
            it = gallery_get(str(data.get("id") or ""))
            if not it:
                return self.j({"error": "not found"}, 404)
            fav = bool(data.get("fav") if "fav" in data else (not it.get("fav")))
            gallery_add({"id": it["id"], "fav": fav, "t": time.time()})
            return self.j({"id": it["id"], "fav": fav})
        if path == "/api/delete":
            ok, msg, code = delete_item(str(data.get("id") or ""))
            return self.j({"msg": msg} if ok else {"error": msg}, 200 if ok else code)
        if path == "/api/delete-many":
            ids = [str(x) for x in (data.get("ids") or []) if x][:20000]
            done, failed = 0, []
            for gid in ids:
                ok, msg, _code = delete_item(gid)
                if ok:
                    done += 1
                else:
                    failed.append(msg)
            out = {"deleted": done, "failed": len(failed)}
            if failed:
                out["error"] = "%d couldn't be deleted: %s" % (len(failed), failed[0])
            return self.j(out)
        if path == "/api/favourite-many":
            fav = bool(data.get("fav", True))
            n = 0
            for gid in [str(x) for x in (data.get("ids") or []) if x][:2000]:
                if gallery_get(gid):
                    gallery_add({"id": gid, "fav": fav, "t": time.time()})
                    n += 1
            return self.j({"count": n, "fav": fav})
        if path == "/api/open-folder":
            # opens File Explorer on THIS PC, so only a request from the PC itself may do it
            if not self.on_host():
                return self.j({"error": "Opening the folder only works on the PC itself."}, 403)
            root = os.path.join(OUTPUT, APP_OUT)
            target, select = root, None
            if data.get("id"):
                it = gallery_get(str(data["id"]))
                full = it and output_path(it.get("subfolder") or "", it.get("filename") or "")
                if full and os.path.isfile(full) and LIB.is_app_output(full, OUTPUT, APP_OUT):
                    select = full
            try:
                os.makedirs(root, exist_ok=True)
                import subprocess
                if select:
                    subprocess.Popen(["explorer", "/select,", os.path.normpath(select)])
                else:
                    os.startfile(os.path.normpath(target))
            except Exception as e:
                return self.j({"error": "Couldn't open File Explorer: %s" % e}, 500)
            return self.j({"path": os.path.normpath(select or target)})
        if path == "/api/library/import":
            it = gallery_get(str(data.get("id") or ""))
            if not it or not it.get("filename"):
                return self.j({"error": "not found"}, 404)
            full = output_path(it.get("subfolder") or "", it["filename"])
            if not full or not os.path.isfile(full) or not LIB.is_app_output(full, OUTPUT, APP_OUT):
                return self.j({"error": "The image file is not in the app output folder."}, 404)
            try:
                out = last_frame_upload(full) if it.get("media") == "video" else LIB.copy_output_to_input(full, INPUT, INPUT_SUB, save_upload)
            except ValueError as e:
                return self.j({"error": str(e)}, 400)
            try:
                if isinstance(out, dict) and out.get("name"):
                    lineage_put(out["name"], it["id"])
            except Exception as e:
                log.info("lineage: %s", e)
            return self.j(out)
        if path == "/api/library/reuse-inputs":
            it = gallery_get(str(data.get("id") or ""))
            if not it:
                return self.j({"error": "not found"}, 404)
            items, missing = reuse_input_images(it)
            return self.j({"items": items, "missing": missing})
        return self.j({"error": "unknown"}, 404)



def reuse_input_images(it):
    """Copy stored input snapshots (or still-present upload files) back into the app input folder."""
    items = []
    missing = []
    snaps = list(it.get("input_snapshots") or [])
    if not snaps and it.get("source_filename"):
        snaps = [{"slot": 1, "subfolder": it.get("source_subfolder") or "", "filename": it.get("source_filename")}]
    # Fall back to original upload paths if this is an older record without snapshots.
    if not snaps:
        for i, rel in enumerate(it.get("source_images") or [], 1):
            snaps.append({"slot": i, "source_name": rel, "filename": None, "subfolder": None})
    snaps.sort(key=lambda s: int(s.get("slot") or 0))
    for s in snaps:
        slot = int(s.get("slot") or (len(items) + 1))
        label = "Picture %d" % slot
        data = None
        fname = s.get("filename") or ("picture_%d.png" % slot)
        full = output_path(s.get("subfolder") or "", s.get("filename") or "") if s.get("filename") else None
        if full and os.path.isfile(full) and LIB.is_app_output(full, OUTPUT, APP_OUT):
            data = open(full, "rb").read()
            fname = os.path.basename(full)
        else:
            rel = str(s.get("source_name") or "").replace("\\", "/").lstrip("/")
            if rel and ".." not in rel.split("/"):
                alt = os.path.abspath(os.path.join(INPUT, rel.replace("/", os.sep)))
                root = os.path.abspath(INPUT)
                if alt.startswith(root + os.sep) and os.path.isfile(alt):
                    data = open(alt, "rb").read()
                    fname = os.path.basename(alt)
        if not data:
            missing.append(label + " could not be found.")
            continue
        try:
            items.append(save_upload(data, fname))
        except ValueError as e:
            missing.append(label + ": " + str(e))
    return items, missing


def _parse_multipart(raw, ctype, fallback):
    m = re.search(r"boundary=([^;]+)", ctype)
    if not m:
        return raw, fallback
    boundary = m.group(1).strip().strip('"').encode()
    parts = raw.split(b"--" + boundary)
    for part in parts:
        if b"Content-Disposition" not in part:
            continue
        head, _, body = part.partition(b"\r\n\r\n")
        if not body:
            continue
        if body.endswith(b"\r\n"):
            body = body[:-2]
        fn = re.search(br'filename="([^"]+)"', head)
        name = fn.group(1).decode("utf-8", "replace") if fn else fallback
        return body, name
    return raw, fallback


class Server(ThreadingHTTPServer):
    allow_reuse_address = False
    daemon_threads = True

    def handle_error(self, request, client_address):
        # A browser dropping a request it no longer needs (a newer live preview, a video seek, leaving the page)
        # is normal; only log real errors.
        exc = sys.exc_info()[1]
        if isinstance(exc, (ConnectionResetError, ConnectionAbortedError, BrokenPipeError, TimeoutError)):
            return
        super().handle_error(request, client_address)


def _studio_answers(port):
    """True when a Comfy Studio page is already served on 127.0.0.1:port (any HTTP answer from our app)."""
    try:
        with urllib.request.urlopen("http://127.0.0.1:%d/" % port, timeout=3) as r:
            return b"Comfy Studio" in r.read(4096)
    except Exception:
        return False


def serve(host):
    told = False
    while True:
        if os.path.exists(STOP_FILE):
            log.info("stop file present, not binding %s", host)
            time.sleep(2)
            continue
        try:
            srv = Server((host, PORT), H)
            log.info("listening on http://%s:%d", host, PORT)
            srv.serve_forever()
        except OSError as e:
            # Another Comfy Studio already answering on this port (the app was opened twice, or an older copy is
            # still running): this copy is not needed. Without this it retried forever and copies piled up.
            if host == "127.0.0.1" and _studio_answers(PORT):
                log.info("another Comfy Studio already serves port %d; this copy exits", PORT)
                os._exit(0)
            if not told:
                log.info("bind %s:%d failed (%s); trying again every 30 s", host, PORT, e)
                told = True
            time.sleep(30)


_served_hosts = set()


def _tailnet_watch():
    """Every 30 s: bind any Tailscale address this PC has that isn't served yet, and remember it so the next start
    keeps retrying it even if Tailscale isn't up yet (serve() retries a failed bind every 30 s)."""
    while True:
        try:
            ips = app_paths.tailnet_ips()
            if ips:
                st = app_paths.load(DATA)
                known = [h for h in (st.get("tailnet_ips") or []) if isinstance(h, str)]
                merged = sorted(set(known) | set(ips))
                if merged != sorted(known):
                    st["tailnet_ips"] = merged
                    app_paths.save(DATA, st)
            for h in ips:
                if h not in _served_hosts and h != "0.0.0.0":
                    _served_hosts.add(h)
                    log.info("tailnet address appeared: %s", h)
                    threading.Thread(target=serve, args=(h,), daemon=True).start()
        except Exception as e:
            log.info("tailnet watch: %s", e)
        time.sleep(30)


def main():
    assert all(h != "0.0.0.0" for h in HOSTS)
    pc_browse.FFMPEG = find_ffmpeg()      # video previews for video inputs (optional)
    if os.path.exists(STOP_FILE):
        try:
            os.remove(STOP_FILE)
        except OSError:
            pass
    threading.Thread(target=_ws_thread, daemon=True).start()
    threading.Thread(target=_update_loop, daemon=True).start()
    threading.Thread(target=_worker, daemon=True).start()
    threading.Thread(target=_lost_watch, daemon=True).start()
    _note_version()       # "Updated to x.y.z" once, after an update
    LORA_WORKER.start()   # LoRA trigger words from CivitAI / CivArchive, only while idle
    threading.Thread(target=_console_jobs, daemon=True).start()   # job changes -> the Console pill
    # Bind the Tailscale IP in a side thread; skip gracefully if it is absent.
    extra = []
    for h in HOSTS[1:]:
        try:
            socket.inet_aton(h)
            # Presence check: is this address on the machine?
            ok = False
            for info in socket.getaddrinfo(h, None, socket.AF_INET):
                ok = True
                break
            # Also try binding later; getaddrinfo may succeed even if the iface is down.
            extra.append(h)
        except Exception as e:
            log.info("skipping host %s (%s)", h, e)
    for h in extra:
        _served_hosts.add(h)
        threading.Thread(target=serve, args=(h,), daemon=True).start()
    # Tailscale may come up after the app (a reboot): keep looking, so the phone link never stays dead
    if not PC_ONLY:
        threading.Thread(target=_tailnet_watch, daemon=True).start()
    print("Comfy Studio  http://127.0.0.1:%d" % PORT, flush=True)
    if extra:
        print("Tailnet            http://%s:%d" % (extra[0], PORT), flush=True)
    if not PC_ONLY:
        print("PIN file           %s" % os.path.join(DATA, "PIN.txt"), flush=True)
    serve(HOSTS[0])


if __name__ == "__main__":
    main()