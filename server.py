#!/usr/bin/env python3
"""AgRemote Open Source v1.0 (Community Edition): control Antigravity IDE from your phone.

  python3 server.py                 start (prompts for a password on first run)
  python3 server.py --set-password  choose a new password
  python3 server.py --no-tunnel     run locally on LAN / localhost only (no Cloudflare quick tunnel)
  python3 server.py --tunnel-only   run only the temporary public quick-tunnel

Official desktop app (fixed permanent link, installers, auto-updates):
  https://agremote.tonytek.store
"""
import atexit, base64, getpass, gzip, hashlib, hmac, io, json, os, platform, re, secrets, shutil
import signal, socket, subprocess, sys, threading, time, urllib.parse, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import agchat, cdp
from i18n import tr

VERSION = "1.0.0-oss"
OFFICIAL_SITE = "https://agremote.tonytek.store"

WINDOWS = platform.system() == "Windows"
MAC = platform.system() == "Darwin"
if WINDOWS:
    try:  # screen grabs and mouse clicks then use the same real pixels on scaled (125%, 150%) displays
        import ctypes
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass
HERE = os.path.dirname(os.path.abspath(__file__))
# Listen on the whole network (for the "same Wi-Fi" link) or only on this computer.
# Windows: this computer only, unless AGR_LAN=1. Listening on the network makes Windows show a firewall
# prompt on first run; the public link works either way (the tunnel connects to 127.0.0.1).
LAN = os.environ.get("AGR_LAN") == "1" or (not WINDOWS and not MAC and not os.environ.get("AGR_LOCAL_ONLY"))  # macOS too: no firewall prompt
DATA = os.environ.get("AGR_DATA") or (
    os.path.join(os.environ.get("APPDATA", HERE), "AntigravityRemote") if WINDOWS
    else os.path.expanduser("~/.config/antigravity-remote"))
os.makedirs(DATA, exist_ok=True)
CONF = os.path.join(DATA, "config.json")
PORT = int(os.environ.get("PORT", "8765"))
SESSION_DAYS = 30
if not WINDOWS:
    os.environ.setdefault("DISPLAY", ":0")
    os.environ.setdefault("XAUTHORITY", os.path.expanduser("~/.Xauthority"))

LOCK = threading.Lock()
SCREEN = {"x": 0, "y": 0, "w": 1, "h": 1}
FAILS = {}            # ip -> (count, first_time)
LASTSEEN = {}         # session hash -> last request time (kept in memory)
LANG = threading.local()


# ---------------- config ----------------
_CONF_CACHE = {"mtime": None, "data": None}
_CONF_LOCK = threading.Lock()


def _clone_conf(d):
    return json.loads(json.dumps(d))


def load():
    with _CONF_LOCK:
        try:
            mtime = os.stat(CONF).st_mtime_ns
            if _CONF_CACHE["data"] is not None and _CONF_CACHE["mtime"] == mtime:
                return _clone_conf(_CONF_CACHE["data"])
            with open(CONF, encoding="utf-8") as f:
                data = json.load(f)
            _CONF_CACHE["mtime"] = mtime
            _CONF_CACHE["data"] = data
            return _clone_conf(data)
        except (OSError, ValueError):
            _CONF_CACHE["mtime"] = None
            _CONF_CACHE["data"] = None
            return {}


def save(c):
    with _CONF_LOCK:
        tmp = CONF + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(c, f, indent=1, ensure_ascii=False)
        os.replace(tmp, CONF)
        if not WINDOWS:
            os.chmod(CONF, 0o600)
        try:
            _CONF_CACHE["mtime"] = os.stat(CONF).st_mtime_ns
            _CONF_CACHE["data"] = _clone_conf(c)
        except OSError:
            _CONF_CACHE["mtime"] = None
            _CONF_CACHE["data"] = None


def update(fn):
    """Change the config under the lock: fn(config) edits it in place."""
    with LOCK:
        c = load()
        fn(c)
        save(c)
        return c


# ---------------- password & devices ----------------
def hash_pw(pw, salt=None, n=200_000):
    salt = salt or secrets.token_bytes(16)
    h = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt, n)
    return f"pbkdf2${n}${base64.b64encode(salt).decode()}${base64.b64encode(h).decode()}"


def check_pw(pw, stored):
    try:
        _, n, salt, _h = stored.split("$")
        return hmac.compare_digest(hash_pw(pw, base64.b64decode(salt), int(n)), stored)
    except Exception:
        return False


def set_password(pw):
    def f(c):
        c["pw"] = hash_pw(pw)
        c["sessions"] = {}  # a new password signs every device out
    update(f)


def _sess(v):
    return v if isinstance(v, dict) else {"exp": v}  # older versions stored only the expiry


def device_name(ua):
    ua = ua or ""
    m = re.search(r"Android [\d.]+; (?:[a-z]{2}-[a-z]{2}; )?([^;)]+)", ua)
    if m and m.group(1).strip() not in ("K", "wv"):
        dev = m.group(1).strip()
    elif "Android" in ua:
        dev = "Android"
    elif "iPhone" in ua:
        dev = "iPhone"
    elif "iPad" in ua:
        dev = "iPad"
    elif "Windows" in ua:
        dev = "Windows"
    elif "Mac OS" in ua:
        dev = "Mac"
    elif "Linux" in ua:
        dev = "Linux"
    else:
        dev = "?"
    for b in ("Edg", "SamsungBrowser", "Firefox", "OPR", "Chrome", "Safari"):
        if b in ua:
            return f"{dev} · {'Edge' if b == 'Edg' else 'Opera' if b == 'OPR' else 'Samsung' if b.startswith('Samsung') else b}"
    return dev


def new_session(ua=""):
    tok = secrets.token_urlsafe(24)
    now = time.time()

    def f(c):
        sess = {k: _sess(v) for k, v in c.get("sessions", {}).items() if _sess(v)["exp"] > now}
        sess[hashlib.sha256(tok.encode()).hexdigest()] = {
            "exp": now + SESSION_DAYS * 86400, "name": device_name(ua), "created": now, "last": now}
        c["sessions"] = sess
    update(f)
    return tok


def valid_session(tok):
    if not tok:
        return False
    h = hashlib.sha256(tok.encode()).hexdigest()
    s = load().get("sessions", {}).get(h)
    if not s or _sess(s)["exp"] <= time.time():
        return False
    LASTSEEN[h] = time.time()
    return True


def devices():
    now = time.time()
    out = []
    for h, v in load().get("sessions", {}).items():
        v = _sess(v)
        if v["exp"] <= now:
            continue
        out.append({"id": h[:16], "name": v.get("name") or "?", "created": v.get("created", 0),
                    "last": max(LASTSEEN.get(h, 0), v.get("last", 0))})
    return sorted(out, key=lambda d: -d["last"])


def remove_device(dev_id):
    def f(c):
        c["sessions"] = {k: v for k, v in c.get("sessions", {}).items() if not k.startswith(dev_id)}
    update(f)
    return "اتشال الجهاز"


def ask_password():
    while True:
        a = getpass.getpass("اختار باسورد للينك (8 حروف على الأقل): ")
        if len(a) < 8:
            print("قصير. 8 حروف على الأقل.")
            continue
        if getpass.getpass("اكتبه تاني: ") != a:
            print("مش متطابق، جرّب تاني.")
            continue
        set_password(a)
        print("تمام، الباسورد اتحفظ.")
        return


# ---------------- Antigravity process ----------------
def ag_path():
    c = load()
    if c.get("ag_path") and os.path.exists(c["ag_path"]):
        return c["ag_path"]
    for name in ("antigravity-ide", "antigravity", "Antigravity"):
        p = shutil.which(name)
        if p:
            return p
    if WINDOWS:
        la = os.environ.get("LOCALAPPDATA", "")
        pf = os.environ.get("ProgramFiles", r"C:\Program Files")
        cands = [os.path.join(la, "Programs", "Antigravity", "Antigravity.exe"),
                 os.path.join(la, "Programs", "Antigravity IDE", "Antigravity IDE.exe"),
                 os.path.join(pf, "Antigravity", "Antigravity.exe")]
    elif MAC:
        cands = [os.path.join(base, app, "Contents", "MacOS", exe)
                 for base in ("/Applications", os.path.expanduser("~/Applications"))
                 for app, exe in (("Antigravity.app", "Antigravity"), ("Antigravity IDE.app", "Antigravity IDE"))]
    else:
        cands = ["/opt/antigravity-ide/antigravity-ide", "/usr/share/antigravity/antigravity",
                 "/opt/Antigravity/antigravity"]
    return next((p for p in cands if os.path.exists(p)), None)


def ag_connected():
    try:
        return cdp.main_page() is not None
    except Exception:
        return False


RUNNING = {"at": 0.0, "val": False}


def ag_running(fresh=False):
    """Is Antigravity open at all (with or without the phone link)? Cached 5 s: it spawns ps."""
    if not fresh and time.time() - RUNNING["at"] < 5:
        return RUNNING["val"]
    RUNNING.update(at=time.time(), val=_ag_running())
    return RUNNING["val"]


def _ag_running():
    exe = ag_path()
    names = {os.path.basename(exe)} if exe else set()
    names |= {"antigravity-ide", "antigravity", "Antigravity.exe", "Antigravity IDE.exe"}
    try:
        if WINDOWS:
            out = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True, text=True,
                                 creationflags=0x08000000).stdout
            return any(f'"{n}"' in out for n in names)
        out = subprocess.run(["ps", "-axo", "comm"], capture_output=True, text=True).stdout.splitlines()
        running = {os.path.basename(line.strip())[:15] for line in out}  # Linux cuts names at 15 characters
        return any(n[:15] in running for n in names)
    except Exception:
        return False


def act_open(d=None):
    if ag_connected():
        return "Antigravity مفتوح ومتوصل"
    exe = ag_path()
    if not exe:
        return "مش لاقي Antigravity على الجهاز. حط مساره في config.json (ag_path)"
    if ag_running(fresh=True):  # opened the normal way: reopen it so the phone can reach it
        return act_restart(d)
    args = [exe, f"--remote-debugging-port={cdp.PORT}"]
    kw = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
    if WINDOWS:
        kw["creationflags"] = 0x00000008 | 0x00000200  # DETACHED | NEW_GROUP
    else:
        kw["start_new_session"] = True
    subprocess.Popen(args, **kw)
    for _ in range(40):
        time.sleep(1)
        if ag_connected():
            return "اتفتح Antigravity ومتوصل"
    return "بدأ يفتح، استنى شوية"


def act_restart(d=None):
    exe = ag_path()
    if exe:
        name = os.path.basename(exe)
        if WINDOWS:
            subprocess.run(["taskkill", "/IM", name, "/F"], capture_output=True, creationflags=0x08000000)
        else:
            subprocess.run(["pkill", "-x", name[:15]], capture_output=True)
        for _ in range(20):
            time.sleep(0.5)
            if not ag_running(fresh=True):
                break
    if ag_connected():
        return "Antigravity مفتوح ومتوصل"
    exe = ag_path()
    if not exe:
        return "مش لاقي Antigravity على الجهاز. حط مساره في config.json (ag_path)"
    kw = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
    if WINDOWS:
        kw["creationflags"] = 0x00000008 | 0x00000200
    else:
        kw["start_new_session"] = True
    subprocess.Popen([exe, f"--remote-debugging-port={cdp.PORT}"], **kw)
    for _ in range(40):
        time.sleep(1)
        if ag_connected():
            return "اتفتح Antigravity ومتوصل"
    return "بدأ يفتح، استنى شوية"


# ---------------- live state (one reader, pushed to every phone) ----------------
STATE = {"data": {"error": "..."}, "ver": 0, "at": 0}
COND = threading.Condition()
LISTENERS = {"n": 0}
WAKE_WATCH = threading.Event()


def snapshot():
    try:
        data = agchat.read()
    except Exception:
        data = None
    if data is None:
        if not ag_connected():
            if ag_running():
                data = {"error": "Antigravity مفتوح بالطريقة العادية، فالموبايل مش قادر يوصله", "code": "wrong_launch"}
            else:
                data = {"error": "Antigravity مقفول", "code": "closed"}
        else:
            data = {"error": "لوحة الـ Agent مش ظاهرة في Antigravity", "code": "no_panel"}
        try:
            data["health"] = agchat.health()
        except Exception:
            data["health"] = []
        return data
    try:
        data["ide"] = agchat.ide_prompts()
    except Exception:
        data["ide"] = []
    return data


def waiting_kind(d):
    if d.get("question"):
        q = d["question"]
        return "approve" if re.match(r"(?i)^(allow|run|approve|permit)\b", q.get("text", "")) else "question"
    if d.get("buttons"):
        return "approve"
    if d.get("dialogs") or d.get("ide"):
        return "dialog"
    return ""


def chat_changed():
    """True when the chat panel looks different from last time (or we cannot tell)."""
    try:
        sig = agchat.probe()
    except Exception:
        return True
    if sig is None or sig != PROBE.get("sig"):
        PROBE["sig"] = sig
        return True
    return False


PROBE = {"sig": None}


def _sig_data(data):
    """Strip time-varying fields (turn.time, conv.when) so sig only changes on real content updates."""
    if not isinstance(data, dict) or "error" in data:
        return data
    d = dict(data)
    if isinstance(d.get("turns"), list):
        d["turns"] = [{k: v for k, v in t.items() if k != "time"} if isinstance(t, dict) else t for t in d["turns"]]
    if isinstance(d.get("convs"), list):
        d["convs"] = [{k: v for k, v in c.items() if k != "when"} if isinstance(c, dict) else c for c in d["convs"]]
    return d


def _turn_eq(a, b):
    if not (isinstance(a, dict) and isinstance(b, dict)):
        return a == b
    return {k: v for k, v in a.items() if k != "time"} == {k: v for k, v in b.items() if k != "time"}


def watcher():
    """Reads Antigravity and pushes changes to the phones.
    The full read is heavy for the IDE, so between full reads only a cheap probe runs, and
    the pace drops when no phone is watching or Antigravity is closed."""
    prev = {"busy": False, "wait": "", "turns": 0}
    last_full = 0.0
    while True:
        watching = LISTENERS["n"] > 0
        notify = bool(load().get("ntfy", {}).get("enabled"))
        if not watching and not notify:
            WAKE_WATCH.wait(5)
            WAKE_WATCH.clear()
            continue
        closed = "error" in STATE["data"]
        full_every = 5 if watching else 15
        if closed or time.time() - last_full > full_every or (time.time() - last_full >= 1.5 and chat_changed()):
            data = snapshot()
            last_full = time.time()
        else:
            with COND:
                STATE["at"] = time.time()
            time.sleep(0.8 if watching else 2)
            continue
        sig = json.dumps(_sig_data(data), ensure_ascii=False, sort_keys=True)
        with COND:
            if sig != STATE.get("sig"):
                STATE.update(data=data, sig=sig, ver=STATE["ver"] + 1)
                COND.notify_all()
            STATE["at"] = time.time()
        if "error" not in data:
            busy = bool(data.get("busy"))
            wait = waiting_kind(data)
            last = next((t for t in reversed(data.get("turns", [])) if t["role"] == "agent"), None)
            if prev["busy"] and not busy and not wait and last:
                push_notification("done", last.get("text", ""))
            if wait and wait != prev["wait"]:
                push_notification(wait, (data.get("question") or {}).get("text", ""))
            prev.update(busy=busy, wait=wait)
        if "error" in data:
            interval = 2 if watching else 6  # Antigravity closed or not linked: check now and then
        else:
            interval = (1.5 if data.get("busy") else 0.8) if watching else 2
        time.sleep(interval)


def _refresh_now():
    data = snapshot()
    sig = json.dumps(_sig_data(data), ensure_ascii=False, sort_keys=True)
    with COND:
        if sig != STATE.get("sig") or STATE["at"] == 0:
            STATE.update(data=data, sig=sig, ver=STATE["ver"] + 1)
            COND.notify_all()
        STATE["at"] = time.time()
    return STATE["data"]


def current_state(max_age=3):
    if time.time() - STATE["at"] > max_age:  # watcher stalled: read now
        return _refresh_now()
    return STATE["data"]


# ---------------- phone notifications (ntfy, no account) ----------------
LINK_TTL = 120  # seconds; the tunnel keeps link.txt fresh while it is alive


def public_link():
    """The current public link, or "" when the tunnel is not running. A link left over from a
    tunnel that has stopped is dead (DNS_PROBE_FINISHED_NXDOMAIN), so it is never shown."""
    path = os.path.join(DATA, "link.txt")
    try:
        if time.time() - os.path.getmtime(path) > LINK_TTL:
            return ""
        with open(path, encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return ""


def ntfy_conf():
    n = load().get("ntfy") or {}
    if not n.get("topic"):
        def f(c):
            c.setdefault("ntfy", {})
            c["ntfy"].setdefault("topic", "agr-" + secrets.token_urlsafe(12).replace("_", "x").replace("-", "y"))
            c["ntfy"].setdefault("server", "https://ntfy.sh")
            c["ntfy"].setdefault("enabled", False)
            c["ntfy"].setdefault("preview", False)
        n = update(f)["ntfy"]
    return n


NOTE_TEXT = {
    "done": ("الوكيل خلّص", "white_check_mark", 3),
    "approve": ("الوكيل مستني موافقتك", "warning", 4),
    "question": ("الوكيل بيسألك", "question", 4),
    "dialog": ("Antigravity مستني منك حاجة", "bell", 4),
    "test": ("AgRemote", "tada", 3),
}


def push_notification(kind, detail="", force=False):
    n = ntfy_conf()
    if not (n.get("enabled") or force):
        return False
    lang = load().get("lang", "ar")
    title, tag, prio = NOTE_TEXT[kind]
    if kind == "test":
        msg = "الإشعارات شغالة ✓" if lang != "en" else "Notifications work ✓"
    elif n.get("preview") and detail:
        msg = detail.strip()[:180]
    else:
        msg = "افتح التطبيق علشان تشوف" if lang != "en" else "Open the app to see"
    body = {"topic": n["topic"], "title": tr(title, lang), "message": msg, "tags": [tag], "priority": prio}
    link = public_link()
    if link:
        body["click"] = link

    def go():
        try:
            req = urllib.request.Request(n.get("server", "https://ntfy.sh").rstrip("/"),
                                         data=json.dumps(body).encode(), method="POST",
                                         headers={"Content-Type": "application/json"})
            urllib.request.urlopen(req, timeout=10).read()
            return True
        except Exception:
            return False
    if force:
        return go()
    threading.Thread(target=go, daemon=True).start()
    return True


# ---------------- screen (view + tap) ----------------
MONS = {"t": 0.0, "list": []}


def monitors():
    """Each monitor as {x, y, w, h, p} in desktop pixels, left to right; p marks the primary one.
    macOS: an empty list, so the main display is shown."""
    if MAC:
        return []
    if time.time() - MONS["t"] < 15 and MONS["list"]:
        return MONS["list"]
    out = []
    try:
        if WINDOWS:
            import ctypes
            from ctypes import wintypes
            rects = []
            proc = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(wintypes.RECT), ctypes.c_void_p)

            def cb(_h, _dc, r, _p):
                c = r.contents
                rects.append({"x": c.left, "y": c.top, "w": c.right - c.left, "h": c.bottom - c.top, "p": c.left == 0 and c.top == 0})
                return 1
            ctypes.windll.user32.EnumDisplayMonitors(None, None, proc(cb), 0)
            out = rects
        else:
            txt = subprocess.run(["xrandr", "--listmonitors"], capture_output=True, text=True, timeout=5).stdout
            for line in txt.splitlines()[1:]:
                m = re.search(r"\s\+?(\*?)\S+\s+(\d+)/\d+x(\d+)/\d+\+(-?\d+)\+(-?\d+)", line)
                if m:
                    out.append({"x": int(m[4]), "y": int(m[5]), "w": int(m[2]), "h": int(m[3]), "p": m[1] == "*"})
    except Exception:
        out = []
    out.sort(key=lambda r: (r["x"], r["y"]))
    MONS["t"], MONS["list"] = time.time(), out
    return out


def pick_monitor(m):
    """-1 = all screens together; anything else out of range = the primary screen."""
    mons = monitors()
    if m == -1 or len(mons) < 2:
        return -1, None
    if not 0 <= m < len(mons):
        m = next((i for i, r in enumerate(mons) if r["p"]), 0)
    return m, mons[m]


def grab(box):
    """Grab the desktop (or one monitor). Returns the image and its top-left in desktop pixels."""
    from PIL import Image, ImageGrab
    if WINDOWS:
        import ctypes
        if box:
            return ImageGrab.grab(bbox=(box["x"], box["y"], box["x"] + box["w"], box["y"] + box["h"]), all_screens=True), (box["x"], box["y"])
        u = ctypes.windll.user32
        return ImageGrab.grab(all_screens=True), (u.GetSystemMetrics(76), u.GetSystemMetrics(77))
    try:
        im = ImageGrab.grab()  # X11 directly: about 6x faster than scrot
    except Exception:
        raw = subprocess.run(["scrot", "-o", "-"], capture_output=True).stdout
        im = Image.open(io.BytesIO(raw))
    if box:
        im = im.crop((box["x"], box["y"], box["x"] + box["w"], box["y"] + box["h"]))
    return im, (box["x"], box["y"]) if box else (0, 0)


def screenshot(m=-2, prev="", quality=50, width=1280):
    """JPEG of one monitor (or all), or None when nothing changed since the frame the phone already has."""
    width = max(640, min(1920, int(width)))
    quality = max(30, min(80, int(quality)))
    m, box = pick_monitor(m)
    im, (ox, oy) = grab(box)
    im = im.convert("RGB")
    SCREEN.update({"x": ox, "y": oy, "w": im.width, "h": im.height})
    if im.width > width:
        im = im.resize((width, int(im.height * width / im.width)))
    thumb = im.resize((160, max(1, int(im.height * 160 / im.width))))
    digest = hashlib.md5(bytes(b & 0xF8 for b in thumb.tobytes())).hexdigest()[:16]
    if prev and prev == digest:
        return None, digest, m
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=quality, optimize=True)
    return buf.getvalue(), digest, m


def _mac_click(fx, fy):
    """Click on the main display of a Mac. Needs the Accessibility permission for AgRemote's Python."""
    import ctypes, ctypes.util

    class Pt(ctypes.Structure):
        _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double)]

    class Sz(ctypes.Structure):
        _fields_ = [("w", ctypes.c_double), ("h", ctypes.c_double)]

    class Rect(ctypes.Structure):
        _fields_ = [("o", Pt), ("s", Sz)]
    cg = ctypes.cdll.LoadLibrary(ctypes.util.find_library("CoreGraphics")
                                 or "/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
    cf = ctypes.cdll.LoadLibrary(ctypes.util.find_library("CoreFoundation")
                                 or "/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
    cg.CGMainDisplayID.restype = ctypes.c_uint32
    cg.CGDisplayBounds.restype, cg.CGDisplayBounds.argtypes = Rect, [ctypes.c_uint32]
    cg.CGEventCreateMouseEvent.restype = ctypes.c_void_p
    cg.CGEventCreateMouseEvent.argtypes = [ctypes.c_void_p, ctypes.c_uint32, Pt, ctypes.c_uint32]
    cg.CGEventPost.argtypes = [ctypes.c_uint32, ctypes.c_void_p]
    cf.CFRelease.argtypes = [ctypes.c_void_p]
    b = cg.CGDisplayBounds(cg.CGMainDisplayID())  # in points, not Retina pixels
    p = Pt(b.o.x + fx * b.s.w, b.o.y + fy * b.s.h)
    for kind in (5, 1, 2):  # mouse moved, left down, left up
        e = cg.CGEventCreateMouseEvent(None, kind, p, 0)
        cg.CGEventPost(0, e)
        cf.CFRelease(e)
    return int(p.x), int(p.y)


def act_click(d):
    if MAC:
        x, y = _mac_click(float(d["x"]), float(d["y"]))
        return f"ضغطة عند {x},{y}"
    m, box = pick_monitor(int(d.get("m", -2)))
    if box:
        ox, oy, w, h = box["x"], box["y"], box["w"], box["h"]
    else:
        ox, oy, w, h = SCREEN.get("x", 0), SCREEN.get("y", 0), SCREEN["w"], SCREEN["h"]
    x, y = ox + int(float(d["x"]) * w), oy + int(float(d["y"]) * h)
    if WINDOWS:
        import ctypes
        u = ctypes.windll.user32
        u.SetCursorPos(x, y)
        u.mouse_event(2, 0, 0, 0, 0)
        u.mouse_event(4, 0, 0, 0, 0)
    else:
        subprocess.run(["xdotool", "mousemove", str(x), str(y), "click", "1"])
    return f"ضغطة عند {x},{y}"


IMG_CACHE = {}


def chat_image(url):
    """Images the agent posts live on Antigravity's local server; resend them to the phone."""
    from PIL import Image
    if not re.match(r"^http://127\.0\.0\.1:\d+/", url):
        raise ValueError("bad image url")
    if url not in IMG_CACHE:
        with urllib.request.urlopen(url, timeout=10) as r:
            im = Image.open(io.BytesIO(r.read())).convert("RGB")
        if im.width > 1400:
            im = im.resize((1400, int(im.height * 1400 / im.width)))
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=80)
        if len(IMG_CACHE) > 40:
            IMG_CACHE.clear()
        IMG_CACHE[url] = buf.getvalue()
    return IMG_CACHE[url]


# ---------------- actions from the phone ----------------
def act_password(d):
    if not check_pw(d.get("old", ""), load().get("pw", "")):
        return {"ok": False, "msg": "الباسورد القديم غلط"}
    new = d.get("new", "")
    if len(new) < 8:
        return {"ok": False, "msg": "الباسورد الجديد لازم 8 حروف على الأقل"}
    set_password(new)
    return {"ok": True, "msg": "اتغير الباسورد. كل الأجهزة التانية اتعملها خروج", "token": new_session(d.get("_ua", ""))}


def act_send(d):
    text = (d.get("text") or "").strip()
    image = None
    if d.get("image"):
        try:
            image = (base64.b64decode(d["image"]), d.get("mime") or "image/jpeg", d.get("name") or "photo.jpg")
        except Exception:
            image = None
    if not text and not image:
        return "النص فاضي"
    return agchat.send(text, image)


MODELS = {"list": [], "at": 0}


def act_models(d):
    if time.time() - MODELS["at"] > 120 or d.get("refresh"):
        MODELS["list"] = agchat.models()
        MODELS["at"] = time.time()
    return {"models": MODELS["list"]}


ACTIONS = {
    "send": act_send,
    "press": lambda d: agchat.press(d.get("i", -1), d.get("label")),
    "press_dialog": lambda d: agchat.press_dialog(d.get("i", -1)),
    "new": lambda d: agchat.new_conversation(),
    "conv": lambda d: agchat.open_conversation(d.get("i", -1)),
    "older": lambda d: agchat.load_older(),
    "models": act_models,
    "model": lambda d: agchat.set_model(d.get("name", "")),
    "press_ide": lambda d: agchat.press_ide(d.get("i", -1)),
    "answer": lambda d: agchat.answer(d.get("i", -1)),
    "writein": lambda d: agchat.writein(d.get("text", "").strip()) if d.get("text", "").strip() else "النص فاضي",
    "stop": lambda d: agchat.stop(),
    "open": act_open,
    "restart": act_restart,
    "click": act_click,
    "password": act_password,
    "health": lambda d: {"health": agchat.health()},
}


def client_ip(h):
    # behind the tunnel every request comes from localhost; trust forwarding headers only from loopback
    peer = h.client_address[0]
    if peer in ("127.0.0.1", "::1", "::ffff:127.0.0.1"):
        fwd = h.headers.get("Cf-Connecting-Ip") or h.headers.get("X-Forwarded-For")
        if fwd:
            return fwd.split(",")[-1].strip()
    return peer


def too_many_fails(ip):
    return _fails("*", 30) or _fails(ip, 5)


def _fails(ip, limit):
    n, t0 = FAILS.get(ip, (0, time.time()))
    if time.time() - t0 > 900:
        FAILS.pop(ip, None)
        return False
    return n >= limit


def note_fail(ip):
    for k in (ip, "*"):
        n, t0 = FAILS.get(k, (0, time.time()))
        FAILS[k] = (n + 1, t0)


class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = 30

    def handle(self):
        try:
            super().handle()
        except (ConnectionResetError, BrokenPipeError, TimeoutError, OSError):
            pass

    def log_message(self, *a):
        pass

    def lang(self):
        q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        return (self.headers.get("X-Lang") or q.get("lang", ["ar"])[0])[:2]

    def send(self, body, ctype="application/json", code=200, headers=None):
        if isinstance(body, dict):
            lang = self.lang()
            body = {k: (tr(v, lang) if k in ("msg", "error") else v) for k, v in body.items()}
            body = json.dumps(body, ensure_ascii=False).encode()
        hdrs = dict(headers or {})
        if "Set-Cookie" not in hdrs and code < 400:
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            req_tok = self.headers.get("X-Token") or q.get("t", [""])[0]
            if req_tok and valid_session(req_tok) and self.cookie_token() != req_tok:
                hdrs["Set-Cookie"] = self._auth_cookie(req_tok)
        if (
            len(body) > 512
            and "gzip" in (self.headers.get("Accept-Encoding") or "").lower()
            and (ctype.startswith("application/json") or ctype.startswith("text/") or ctype.startswith("application/manifest"))
        ):
            body = gzip.compress(body, compresslevel=6)
            hdrs["Content-Encoding"] = "gzip"
            hdrs["Vary"] = f"{hdrs['Vary']}, Accept-Encoding" if "Vary" in hdrs else "Accept-Encoding"
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        for k, v in hdrs.items():
            self.send_header(k, v)
        self.end_headers()
        if body:
            self.wfile.write(body)

    def file(self, name, ctype):
        with open(os.path.join(HERE, name), "rb") as f:
            self.send(f.read(), ctype)

    def cookie_token(self):
        raw = self.headers.get("Cookie") or ""
        for part in raw.split(";"):
            k, _, v = part.strip().partition("=")
            if k == "ag_tok" and v:
                return urllib.parse.unquote(v)
        return ""

    def token(self):
        q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        return self.headers.get("X-Token") or q.get("t", [""])[0] or self.cookie_token()

    def _auth_cookie(self, tok):
        c = f"ag_tok={tok}; HttpOnly; SameSite=Lax; Path=/; Max-Age={SESSION_DAYS * 86400}"
        if (self.headers.get("X-Forwarded-Proto") or "").lower() == "https":
            c += "; Secure"
        return c

    def localized_state(self, raw=None):
        d = dict(current_state() if raw is None else raw)
        d["edition"] = "oss-v1"
        lang = self.lang()
        if lang == "en":
            if "error" in d:
                d["error"] = tr(d["error"], lang)
            if d.get("health"):
                d["health"] = [dict(h, label=tr(h["label"], lang)) for h in d["health"]]
        return d

    def events(self):
        """Server-sent events: push the chat to the phone whenever it changes."""
        self.connection.settimeout(None)
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache, no-transform")
        self.send_header("X-Accel-Buffering", "no")
        self.send_header("Connection", "keep-alive")
        self.end_headers()
        LISTENERS["n"] += 1
        WAKE_WATCH.set()
        if time.time() - STATE["at"] > 3 or STATE["at"] == 0:
            _refresh_now()
        try:
            ver = -1
            prev_title = None
            prev_turns = None
            last_ping = time.time()
            while True:
                with COND:
                    if STATE["ver"] == ver:
                        COND.wait(timeout=20)
                    cur_ver = STATE["ver"]
                    raw = dict(STATE["data"])
                if cur_ver != ver:
                    ver = cur_ver
                    d = self.localized_state(raw)
                    turns = d.get("turns")
                    if (
                        prev_turns is not None
                        and "error" not in d
                        and d.get("title") == prev_title
                        and isinstance(turns, list)
                        and len(turns) >= len(prev_turns)
                    ):
                        k = 0
                        while k < len(prev_turns) and _turn_eq(prev_turns[k], turns[k]):
                            k += 1
                        payload = {**d, "delta": True, "ver": ver, "keep": k, "turns": turns[k:]}
                    else:
                        payload = {**d, "full": True, "ver": ver}
                    if "error" not in d and isinstance(turns, list):
                        prev_title = d.get("title")
                        prev_turns = list(turns)
                    else:
                        prev_title = None
                        prev_turns = None
                    data = json.dumps(payload, ensure_ascii=False)
                    self.wfile.write(f"data: {data}\n\n".encode())
                    self.wfile.flush()
                    last_ping = time.time()
                elif time.time() - last_ping >= 20:
                    self.wfile.write(f'event: ping\ndata: {{"v": {ver}}}\n\n'.encode())
                    self.wfile.flush()
                    last_ping = time.time()
                if not valid_session(self.token()):
                    break
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            LISTENERS["n"] -= 1
            self.close_connection = True

    def do_GET(self):
        path = urllib.parse.urlparse(self.path).path
        if path in ("/", "/app"):
            return self.file("chat.html", "text/html; charset=utf-8")
        if path == "/ping":
            body = json.dumps({"ok": True, "v": VERSION, "edition": "open-source"}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            return self.wfile.write(body)
        if path == "/manifest.json":
            return self.file("manifest.json", "application/manifest+json")
        if path == "/icon.png":
            return self.file("icon.png", "image/png")
        if not valid_session(self.token()):
            return self.send({"error": "auth"}, code=403)
        if path == "/events":
            return self.events()
        if path == "/chat":
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            v = q.get("v", [""])[0]
            if v and v == str(STATE["ver"]):
                return self.send(b"", "application/json", 304)
            d = self.localized_state()
            d.setdefault("ver", STATE["ver"])
            d["full"] = True
            self.send(d)
        elif path == "/screen":
            self.file("screen.html", "text/html; charset=utf-8")
        elif path == "/screen.jpg":
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            try:
                m = int(q.get("m", ["-2"])[0])
            except ValueError:
                m = -2
            try:
                w = int(q.get("w", ["1280"])[0])
            except ValueError:
                w = 1280
            try:
                qual = int(q.get("q", ["50"])[0])
            except ValueError:
                qual = 50
            img, digest, m = screenshot(m, q.get("h", [""])[0][:32], quality=qual, width=w)
            hdr = {"X-Hash": digest, "X-Mon": str(m), "X-Mons": json.dumps([{"w": r["w"], "h": r["h"], "p": r["p"]} for r in monitors()])}
            if img is None:
                self.send(b"", "image/jpeg", 204, hdr)
            else:
                self.send(img, "image/jpeg", 200, hdr)
        elif path == "/img":
            u = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get("u", [""])[0]
            try:
                self.send(chat_image(u), "image/jpeg")
            except Exception:
                self.send({"error": "image"}, code=404)
        else:
            self.send({"error": "not found"}, code=404)

    def do_POST(self):
        path = urllib.parse.urlparse(self.path).path.strip("/")
        limit = 15_000_000 if path == "send" else 200_000
        n = int(self.headers.get("Content-Length", 0) or 0)
        if n > limit:
            return self.send({"error": "too big"}, code=413)
        try:
            d = json.loads(self.rfile.read(n) or b"{}")
        except ValueError:
            d = {}
        if path == "login":
            ip = client_ip(self)
            if too_many_fails(ip):
                return self.send({"error": "محاولات كتير غلط. استنى 15 دقيقة"}, code=429)
            ua = self.headers.get("User-Agent", "")
            if check_pw(str(d.get("password", "")), load().get("pw", "")):
                FAILS.pop(ip, None)
                tok = new_session(ua)
                return self.send({"token": tok}, headers={"Set-Cookie": self._auth_cookie(tok)})
            note_fail(ip)
            time.sleep(1)
            return self.send({"error": "الباسورد غلط"}, code=403)
        if path == "logout":
            tok = self.token()
            if tok:
                h = hashlib.sha256(tok.encode()).hexdigest()
                update(lambda c: c.get("sessions", {}).pop(h, None))
            clear = "ag_tok=; HttpOnly; SameSite=Lax; Path=/; Max-Age=0"
            if (self.headers.get("X-Forwarded-Proto") or "").lower() == "https":
                clear += "; Secure"
            return self.send({"ok": True}, headers={"Set-Cookie": clear})
        if not valid_session(self.token()):
            return self.send({"error": "auth"}, code=403)
        fn = ACTIONS.get(path)
        if not fn:
            return self.send({"error": "not found"}, code=404)
        d["_ua"] = self.headers.get("User-Agent", "")
        try:
            res = fn(d)
        except Exception as e:
            res = f"خطأ: {e}"
        hdr = {"Set-Cookie": self._auth_cookie(res["token"])} if path == "password" and isinstance(res, dict) and res.get("ok") and res.get("token") else None
        self.send(res if isinstance(res, dict) else {"msg": res}, headers=hdr)


# ---------------- public link (Cloudflare quick tunnel, no account) ----------------
def cloudflared_path():
    name = "cloudflared.exe" if WINDOWS else "cloudflared"
    for d in (HERE, os.path.dirname(HERE)):
        if os.path.exists(os.path.join(d, name)):
            return os.path.join(d, name)
    return shutil.which("cloudflared")


def notify_link(url):
    with open(os.path.join(DATA, "link.txt"), "w", encoding="utf-8") as f:
        f.write(url + "\n")
    if sys.stdout:
        print("اللينك العام: " + url, flush=True)
    if not WINDOWS and shutil.which("notify-send"):
        subprocess.run(["notify-send", "AgRemote", "اللينك: " + url], capture_output=True)


TUNNEL = {}


def clear_link():
    try:
        os.remove(os.path.join(DATA, "link.txt"))
    except OSError:
        pass


def _doh_has(host):
    """True/False: does the public DNS know this name yet? None: could not ask.
    Only DNS-over-HTTPS is used: asking the computer's own resolver too early would make it
    remember "no such name" and the link would stay broken on this computer for a while."""
    try:
        req = urllib.request.Request(f"https://cloudflare-dns.com/dns-query?name={host}&type=A",
                                     headers={"accept": "application/dns-json"})
        with urllib.request.urlopen(req, timeout=6) as r:
            return bool(json.loads(r.read()).get("Answer"))
    except Exception:
        return None


def publish_when_ready(url):
    """A new quick-tunnel name needs a few seconds before it exists on the internet.
    Publish the link only once it does, so nobody opens it too early (NXDOMAIN)."""
    host = urllib.parse.urlparse(url).hostname
    t0, unknown = time.time(), 0
    while time.time() - t0 < 90 and TUNNEL.get("url") == url:
        ok = _doh_has(host)
        if ok:
            break
        if ok is None:
            unknown += 1
            if unknown >= 3:  # cannot ask public DNS from here: do not wait forever
                break
        time.sleep(2)
    if TUNNEL.get("url") == url:
        notify_link(url + "/app")


def _keep_link_fresh(p):
    while p.poll() is None:
        try:
            os.utime(os.path.join(DATA, "link.txt"))
        except OSError:
            pass
        time.sleep(20)


def renew_tunnel():
    """Make a brand-new public link (the old one may be dead). True if a restart was started."""
    TUNNEL["fast"] = True
    p = TUNNEL.get("proc")
    if p is not None and p.poll() is None:  # the tunnel runs inside this process
        p.terminate()
        return True
    if not WINDOWS and shutil.which("systemctl"):  # Linux: the tunnel is its own service
        try:
            r = subprocess.run(["systemctl", "--user", "restart", "antigravity-remote-tunnel.service"],
                               capture_output=True, timeout=30)
            return r.returncode == 0
        except Exception:
            return False
    return False


def lan_url():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return f"http://{ip}:{PORT}/app"
    except OSError:
        return ""


_JOB = None


def _attach_job(p):
    """Windows: bind cloudflared to a Job Object with KILL_ON_JOB_CLOSE so it never remains orphaned."""
    global _JOB
    if not WINDOWS:
        return
    try:
        import ctypes
        from ctypes import wintypes
        k32 = ctypes.windll.kernel32
        if _JOB is None:
            class JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
                _fields_ = [
                    ("PerProcessUserTimeLimit", ctypes.c_int64),
                    ("PerJobUserTimeLimit", ctypes.c_int64),
                    ("LimitFlags", wintypes.DWORD),
                    ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t),
                    ("ActiveProcessLimit", wintypes.DWORD),
                    ("Affinity", ctypes.c_size_t),
                    ("PriorityClass", wintypes.DWORD),
                    ("SchedulingClass", wintypes.DWORD),
                ]

            class IO_COUNTERS(ctypes.Structure):
                _fields_ = [(n, ctypes.c_uint64) for n in (
                    "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
                    "ReadTransferCount", "WriteTransferCount", "OtherTransferCount",
                )]

            class JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
                _fields_ = [
                    ("BasicLimitInformation", JOBOBJECT_BASIC_LIMIT_INFORMATION),
                    ("IoInfo", IO_COUNTERS),
                    ("ProcessMemoryLimit", ctypes.c_size_t),
                    ("JobMemoryLimit", ctypes.c_size_t),
                    ("PeakProcessMemoryUsed", ctypes.c_size_t),
                    ("PeakJobMemoryUsed", ctypes.c_size_t),
                ]

            job = k32.CreateJobObjectW(None, None)
            if job:
                info = JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
                info.BasicLimitInformation.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
                k32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info))
                _JOB = job
        if _JOB:
            k32.AssignProcessToJobObject(_JOB, int(p._handle))
    except Exception:
        pass


def _cleanup_tunnel(*_a):
    p = TUNNEL.get("proc")
    if p is not None and p.poll() is None:
        try:
            p.terminate()
            p.wait(timeout=3)
        except Exception:
            try:
                p.kill()
            except Exception:
                pass
    clear_link()


atexit.register(_cleanup_tunnel)


def tunnel_loop():
    exe = cloudflared_path()
    if not exe:
        return
    kw = {"creationflags": 0x08000000} if WINDOWS else {}  # no console window
    while True:
        clear_link()  # whatever was here belonged to a tunnel that is gone
        TUNNEL.pop("url", None)
        proto = os.environ.get("AGR_TUNNEL_PROTOCOL", "http2")
        cmd = [exe, "tunnel", "--no-autoupdate", "--protocol", proto, "--ha-connections", "1",
               "--url", f"http://127.0.0.1:{PORT}"]
        p = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, **kw)
        _attach_job(p)
        TUNNEL["proc"] = p
        threading.Thread(target=_keep_link_fresh, args=(p,), daemon=True).start()
        for line in p.stderr:
            m = re.search(r"https://(?!api\.)[a-z0-9-]+\.trycloudflare\.com", line)
            if m and TUNNEL.get("url") != m.group(0):
                TUNNEL["url"] = m.group(0)
                threading.Thread(target=publish_when_ready, args=(m.group(0),), daemon=True).start()
        p.wait()
        TUNNEL.pop("url", None)
        clear_link()
        time.sleep(2 if TUNNEL.pop("fast", False) else 10)  # tunnel dropped: start again


def auto_open_later():
    """Open Antigravity (ready for the phone) when the computer starts, if the owner asked for it."""
    time.sleep(20)
    if load().get("auto_open") and not ag_running():
        act_open()


def main():
    for sig_name in ("SIGTERM", "SIGINT"):
        sig_val = getattr(signal, sig_name, None)
        if sig_val is not None:
            def _on_sig(_s, _f):
                _cleanup_tunnel()
                raise SystemExit(0)
            try:
                signal.signal(sig_val, _on_sig)
            except Exception:
                pass
    if os.environ.get("AGR_PASSWORD"):  # non-interactive setup
        set_password(os.environ.pop("AGR_PASSWORD"))
        if "--set-password" in sys.argv:
            return
    if "--tunnel-only" not in sys.argv and ("--set-password" in sys.argv or not load().get("pw")):
        if sys.stdin and sys.stdin.isatty():
            ask_password()
        # no terminal (started in the background): the desktop app asks for the password
        if "--set-password" in sys.argv:
            return
    if "--tunnel-only" in sys.argv:
        tunnel_loop()
        sys.exit("cloudflared not found")
    if "--no-tunnel" not in sys.argv and not os.environ.get("AGR_NO_TUNNEL"):
        threading.Thread(target=tunnel_loop, daemon=True).start()
    threading.Thread(target=watcher, daemon=True).start()
    threading.Thread(target=auto_open_later, daemon=True).start()
    if sys.stdout:
        print(f"AgRemote Open Source v1.0 شغال على: http://127.0.0.1:{PORT}/app", flush=True)
        lu = lan_url()
        if LAN and lu:
            print(f"رابط الشبكة المحلية (Wi-Fi): {lu}", flush=True)
        print(f"للنسخة الجاهزة بلينك ثابت: {OFFICIAL_SITE}", flush=True)
    srv = ThreadingHTTPServer(("0.0.0.0" if LAN else "127.0.0.1", PORT), H)
    srv.daemon_threads = True
    srv.serve_forever()


if __name__ == "__main__":
    main()
