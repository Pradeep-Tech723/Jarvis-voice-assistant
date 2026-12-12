"""
jarvis_actions.py - everything Jarvis can do on a Windows laptop.

Each ability is a "tool". The offline command matcher and the AI brain both
call tools through run_tool(), so risky actions always ask for a spoken "yes".
"""
import ctypes
import datetime
import email
import email.header
import imaplib
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.parse
import webbrowser
from pathlib import Path

import jarvis_market

HOME = Path.home()
BASE = Path(__file__).resolve().parent
DATA = HOME / ".openjarvis"
NOWINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

# Replaced by jarvis_voice.py. Default is "no", so nothing risky runs unasked.
confirm = lambda question: False
notify = print

TOOLS = {}


def tool(description, risk=None, **params):
    """Register a tool. risk(args) returns a question to ask first, or None."""
    def wrap(fn):
        TOOLS[fn.__name__] = {"fn": fn, "description": description,
                              "params": params, "risk": risk}
        return fn
    return wrap


def run_tool(name, args=None):
    args = args or {}
    spec = TOOLS.get(name)
    if not spec:
        return f"I don't have a tool called {name}."
    try:
        question = spec["risk"](args) if spec["risk"] else None
        if question and not confirm(question):
            return "Cancelled. I did not do it."
        return spec["fn"](**args)
    except ImportError as e:
        return f"A package is missing: {e.name}. Run install.bat again."
    except Exception as e:
        print(f"[{name} error] {e}")
        return f"That failed: {e}"


def S(desc):
    return {"type": "string", "description": desc}


# ---------------------------------------------------------------- helpers
def _ps(script, timeout=40):
    r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                       capture_output=True, text=True, timeout=timeout,
                       creationflags=NOWINDOW)
    return r.returncode, (r.stdout or r.stderr).strip()


def _gui():
    import pyautogui
    return pyautogui


def _active_title():
    try:
        import pygetwindow
        w = pygetwindow.getActiveWindow()
        return w.title if w else ""
    except Exception:
        return ""


def _in_terminal():
    """True if typing here could run a command."""
    t = _active_title().lower()
    return t in ("run", "search") or any(w in t for w in (
        "command prompt", "powershell", "cmd.exe", "terminal", "windows\\system32"))


# ---------------------------------------------------------------- apps and web
_apps_cache = None


def _installed_apps():
    """Every app in the Start menu (desktop and Microsoft Store)."""
    global _apps_cache
    if _apps_cache is None:
        code, out = _ps("Get-StartApps | ConvertTo-Json -Compress")
        data = json.loads(out) if code == 0 and out else []
        data = [data] if isinstance(data, dict) else data
        _apps_cache = {a["Name"].lower(): a["AppID"] for a in data}
    return _apps_cache


APP_ALIASES = {"vs code": "visual studio code", "vscode": "visual studio code",
               "chrome": "google chrome", "calc": "calculator",
               "explorer": "file explorer", "cmd": "command prompt",
               "power shell": "powershell"}

SITES = {"youtube": "https://www.youtube.com", "whatsapp": "https://web.whatsapp.com",
         "gmail": "https://mail.google.com", "google": "https://www.google.com",
         "github": "https://github.com", "maps": "https://maps.google.com",
         "calendar": "https://calendar.google.com", "drive": "https://drive.google.com"}


def find_app(name):
    name = APP_ALIASES.get(name.lower().strip(), name.lower().strip())
    apps = _installed_apps()
    if name in apps:
        return name
    for test in (lambda a: a.startswith(name),
                 lambda a: re.search(rf"\b{re.escape(name)}\b", a)):
        hits = sorted((a for a in apps if test(a)), key=len)
        if hits:
            return hits[0]
    return None


@tool("Open an installed application or a well-known website by name.",
      name=S("App or site name, e.g. 'spotify'"))
def open_app(name):
    key = name.lower().strip()
    if key in SITES:
        webbrowser.open(SITES[key])
        return f"Opening {key}."
    found = find_app(key)
    if not found:
        folder = next((f for f in _folders() if f.name.lower() == key.replace(" folder", "")), None)
        if folder:
            os.startfile(str(folder))
            return f"Opening {folder.name}."
        return f"I couldn't find an app called {name}."
    subprocess.Popen(["explorer.exe", "shell:AppsFolder\\" + _installed_apps()[found]])
    return f"Opening {found}."


@tool("Open a web address in the default browser.", url=S("Full http or https URL"))
def open_url(url):
    if not url.lower().startswith(("http://", "https://")):
        url = "https://" + url
    webbrowser.open(url)
    return "Opened."


@tool("Search Google or YouTube in the browser.",
      query=S("What to search"), site={"type": "string", "enum": ["google", "youtube"]})
def web_search(query, site="google"):
    q = urllib.parse.quote(query)
    base = ("https://www.youtube.com/results?search_query=" if site == "youtube"
            else "https://www.google.com/search?q=")
    webbrowser.open(base + q)
    return f"Searching {site} for {query}."


@tool("Play a song or video on YouTube.", query=S("What to play"))
def play_youtube(query):
    import urllib.request
    search = "https://www.youtube.com/results?search_query=" + urllib.parse.quote(query)
    try:
        req = urllib.request.Request(search, headers={"User-Agent": jarvis_market.UA})
        page = urllib.request.urlopen(req, timeout=10, context=jarvis_market._CTX).read()
        video = re.search(rb'"videoId":"([\w-]{11})"', page)
    except Exception:
        video = None
    if not video:
        webbrowser.open(search)
        return f"I opened the YouTube results for {query}."
    webbrowser.open("https://www.youtube.com/watch?v=" + video.group(1).decode())
    return f"Playing {query}."


# ---------------------------------------------------------------- windows
def _window(title):
    import pygetwindow
    wins = [w for w in pygetwindow.getAllWindows()
            if w.title and title.lower() in w.title.lower()]
    return wins[0] if wins else None


@tool("List the titles of open windows.")
def list_windows():
    import pygetwindow
    return "; ".join(t for t in pygetwindow.getAllTitles() if t.strip())[:1500] or "No windows."


@tool("Switch to, minimise, maximise or close a window. Omit title for the current one.",
      risk=lambda a: (f"Close {a.get('title') or _active_title() or 'this window'}?"
                      if a.get("action") == "close" else None),
      action={"type": "string", "enum": ["focus", "minimize", "maximize", "close"]},
      title=S("Part of the window title"))
def window_control(action, title=""):
    import pygetwindow
    w = _window(title) if title else pygetwindow.getActiveWindow()
    if not w:
        return f"I can't find a window called {title}."
    if action == "focus":
        if w.isMinimized:
            w.restore()
        w.activate()
    else:
        getattr(w, action)()
    return f"Done: {action} {w.title[:40]}."


# ---------------------------------------------------------------- keyboard, mouse, screen
@tool("Type text into the focused field.",
      risk=lambda a: f"Type this into a terminal: {a.get('text')}?" if _in_terminal() else None,
      text=S("Text to type"))
def type_text(text):
    import pyperclip
    old = pyperclip.paste()
    pyperclip.copy(text)          # paste so Telugu, Hindi and emoji work
    _gui().hotkey("ctrl", "v")
    time.sleep(0.2)
    pyperclip.copy(old)
    return "Typed."


def _keys(text):
    """'control shift escape' or 'ctrl+s' -> ['ctrl', ...]"""
    text = re.sub(r"page (up|down)", r"page\1", text.lower())
    names = {"control": "ctrl", "windows": "win", "escape": "esc", "plus": "+"}
    return [names.get(k, k) for k in re.split(r"[+\s]+", text) if k]


def _key_risk(a):
    keys = _keys(a.get("keys", ""))
    risky = ({"delete", "del"} & set(keys) or keys in (["alt", "f4"], ["win", "r"])
             or (_in_terminal() and ({"enter", "return"} & set(keys) or "v" in keys)))
    return f"Press {a.get('keys')}?" if risky else None


@tool("Press a key or shortcut, e.g. 'ctrl+s', 'alt+tab', 'win+d', 'enter'.",
      risk=_key_risk, keys=S("Keys joined with +"))
def press_keys(keys):
    parts = _keys(keys)
    gui = _gui()
    bad = [k for k in parts if k not in gui.KEYBOARD_KEYS]
    if bad or not parts:
        return f"Unknown key: {keys}"
    gui.hotkey(*parts)
    return f"Pressed {keys}."


@tool("Scroll the current window.",
      direction={"type": "string", "enum": ["up", "down"]})
def scroll(direction):
    _gui().scroll(600 if direction == "up" else -600)
    return f"Scrolled {direction}."


def _controls():
    from pywinauto import Desktop
    handle = ctypes.windll.user32.GetForegroundWindow()
    window = Desktop(backend="uia").window(handle=handle)
    return [c for c in window.descendants() if c.window_text().strip() and c.is_visible()]


@tool("Read the names of buttons, links and text in the current window. "
      "Use before clicking if you don't know the exact name.")
def read_screen():
    seen = dict.fromkeys(c.window_text().strip()[:80] for c in _controls())
    return " | ".join(seen)[:2500] or "I can't read anything in this window."


RISKY_WORDS = r"\b(delete|remove|erase|format|send|pay|buy|purchase|order|confirm|submit|uninstall|reset|yes|ok)\b"


def _click_risk(a):
    name = a.get("name", "")
    if re.search(RISKY_WORDS, name.lower()) or _in_terminal():
        return f"Click {name}?"
    return None


@tool("Click a button, link, tab or menu item in the current window by its visible name.",
      risk=_click_risk, name=S("Visible name of the item"))
def click(name):
    want = name.lower().strip()
    items = _controls()
    exact = [c for c in items if c.window_text().strip().lower() == want]
    # Partial matches could hit a different, riskier button, so only when unambiguous.
    loose = [c for c in items if want in c.window_text().lower()]
    if exact:
        target = exact[0]
    elif len(loose) == 1 and not re.search(RISKY_WORDS, loose[0].window_text().lower()):
        target = loose[0]
    elif loose:
        return "Which one? " + "; ".join(c.window_text()[:40] for c in loose[:6])
    else:
        return f"I can't see {name} on screen."
    target.click_input()
    return f"Clicked {target.window_text()[:40]}."


@tool("Take a screenshot and save it to Pictures.")
def screenshot():
    folder = HOME / "Pictures" / "Jarvis"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"shot_{datetime.datetime.now():%Y%m%d_%H%M%S}.png"
    _gui().screenshot(str(path))
    return f"Screenshot saved in Pictures, Jarvis folder."


# ---------------------------------------------------------------- system
def _endpoint():
    from pycaw.pycaw import AudioUtilities
    device = AudioUtilities.GetSpeakers()
    if hasattr(device, "EndpointVolume"):          # newer pycaw
        return device.EndpointVolume
    from comtypes import CLSCTX_ALL                # older pycaw
    from pycaw.pycaw import IAudioEndpointVolume
    face = device.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
    return face.QueryInterface(IAudioEndpointVolume)


@tool("Change volume. Give level 0-100, or an action.",
      level={"type": "integer"},
      action={"type": "string", "enum": ["up", "down", "mute", "unmute"]})
def volume(level=None, action=None):
    v = _endpoint()
    if action in ("mute", "unmute"):
        v.SetMute(action == "mute", None)
        return f"{action.title()}d."
    now = round(v.GetMasterVolumeLevelScalar() * 100)
    if level is None:
        level = now + {"up": 10, "down": -10}.get(action, 0)
    level = max(0, min(100, int(level)))
    v.SetMasterVolumeLevelScalar(level / 100, None)
    return f"Volume {level} percent."


@tool("Set screen brightness. Give level 0-100, or an action.",
      level={"type": "integer"}, action={"type": "string", "enum": ["up", "down"]})
def brightness(level=None, action=None):
    import screen_brightness_control as sbc
    if level is None:
        level = sbc.get_brightness()[0] + (15 if action == "up" else -15)
    level = max(5, min(100, int(level)))
    sbc.set_brightness(level)
    return f"Brightness {level} percent."


@tool("Play/pause, next or previous track in whatever is playing.",
      action={"type": "string", "enum": ["playpause", "nexttrack", "prevtrack"]})
def media(action):
    _gui().press(action)
    return "Done."


@tool("Open a Windows settings page.",
      page={"type": "string", "enum": ["wifi", "bluetooth", "display", "sound",
                                       "battery", "update", "apps", "home"]})
def open_settings(page="home"):
    pages = {"wifi": "network-wifi", "bluetooth": "bluetooth", "display": "display",
             "sound": "sound", "battery": "batterysaver", "update": "windowsupdate",
             "apps": "appsfeatures", "home": ""}
    os.startfile("ms-settings:" + pages.get(page, ""))
    return f"Opening {page} settings."


@tool("Battery, CPU, memory and disk status.")
def system_status():
    import psutil
    b = psutil.sensors_battery()
    bat = f"Battery {round(b.percent)} percent{', charging' if b.power_plugged else ''}. " if b else ""
    disk = psutil.disk_usage(str(HOME))
    return (f"{bat}CPU {round(psutil.cpu_percent(0.5))} percent, memory "
            f"{round(psutil.virtual_memory().percent)} percent, "
            f"{disk.free // 2**30} gigabytes free.")


@tool("Lock, sleep, shut down or restart the laptop, or cancel a pending shutdown.",
      risk=lambda a: (f"Do you really want to {a.get('action')} the laptop?"
                      if a.get("action") in ("sleep", "shutdown", "restart") else None),
      action={"type": "string", "enum": ["lock", "sleep", "shutdown", "restart", "cancel"]})
def power(action):
    if action == "lock":
        ctypes.windll.user32.LockWorkStation()
        return "Locked."
    if action == "sleep":
        ctypes.windll.powrprof.SetSuspendState(0, 0, 0)
        return "Going to sleep."
    flags = {"shutdown": ["/s", "/t", "30"], "restart": ["/r", "/t", "30"], "cancel": ["/a"]}
    subprocess.run(["shutdown"] + flags[action], creationflags=NOWINDOW, check=True)
    return "Cancelled." if action == "cancel" else f"I will {action} in 30 seconds."


@tool("Run a PowerShell command, only when no other tool can do the job.",
      risk=lambda a: f"I want to run this command: {a.get('command')}. Should I?",
      command=S("PowerShell command"))
def run_powershell(command):
    code, out = _ps(command, timeout=60)
    return (out[:1500] or "Done.") if code == 0 else f"Command failed: {out[:500]}"


# ---------------------------------------------------------------- files
def _folders():
    roots = [HOME / n for n in ("Desktop", "Documents", "Downloads", "Pictures", "Music", "Videos")]
    onedrive = os.environ.get("OneDrive")
    if onedrive:
        roots += [Path(onedrive) / n for n in ("Desktop", "Documents", "Pictures")]
    return [r for r in roots if r.exists()]


def _search(name, limit=8):
    want, hits, deadline = name.lower(), [], time.time() + 15
    for root in _folders():
        for dirpath, dirs, files in os.walk(root):
            dirs[:] = [d for d in dirs if not d.startswith(".") and d != "node_modules"]
            hits += [Path(dirpath) / f for f in files + dirs if want in f.lower()]
            if len(hits) >= 200 or time.time() > deadline:
                break
    return sorted(hits, key=lambda p: (p.stem.lower() != want, len(p.name)))[:limit]


@tool("Find files or folders by name in the user's folders. Returns full paths.",
      name=S("Part of the name"))
def find_files(name):
    return "\n".join(map(str, _search(name))) or f"Nothing called {name}."


def _resolve(target):
    p = Path(os.path.expandvars(os.path.expanduser(target)))
    if p.is_absolute() and p.exists():
        return p
    for folder in _folders():
        if folder.name.lower() == target.lower().replace(" folder", "").strip():
            return folder
    hits = _search(target, 1)
    return hits[0] if hits else None


RUNNABLE = {".exe", ".bat", ".cmd", ".ps1", ".vbs", ".js", ".msi", ".scr", ".lnk",
            ".com", ".reg", ".hta", ".wsf", ".py", ".pyw", ".jar"}


def _open_risk(a):
    p = _resolve(a.get("target", ""))
    return f"{p.name} is a program. Run it?" if p and p.suffix.lower() in RUNNABLE else None


@tool("Open a file or folder by name or path.", risk=_open_risk, target=S("Name or full path"))
def open_path(target):
    p = _resolve(target)
    if not p:
        return f"I couldn't find {target}."
    os.startfile(str(p))
    return f"Opening {p.name}."


@tool("Create a folder on the Desktop.", name=S("Folder name"))
def create_folder(name):
    safe = re.sub(r'[<>:"/\\|?*]', "", name).strip(" .")
    if not safe:
        return "That is not a valid folder name."
    desktop = next((f for f in _folders() if f.name == "Desktop"), HOME)
    (desktop / safe).mkdir(exist_ok=True)
    return f"Created folder {safe}."


@tool("Move a file or folder to the Recycle Bin. Needs the full path from find_files.",
      risk=lambda a: f"Move {a.get('path')} to the recycle bin?", path=S("Full path"))
def delete_file(path):
    p = Path(path)
    if not p.is_absolute() or not p.exists():
        return "I need the full path of an existing file."
    if p == HOME or p in _folders() or len(p.parts) < 3:
        return "I won't delete a main folder."
    from send2trash import send2trash
    send2trash(str(p))
    return f"{p.name} is in the recycle bin."


# ---------------------------------------------------------------- messages, notes, time
def load_contacts():
    f = BASE / "contacts.json"
    try:
        data = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
        return {k.lower().strip(): str(v) for k, v in data.items()}
    except Exception as e:
        print(f"[contacts.json error] {e}")
        return {}


def phone_number(contact):
    raw = load_contacts().get(contact.lower().strip(), contact)
    digits = re.sub(r"\D", "", raw)
    if len(digits) == 10:
        digits = "91" + digits        # India country code
    return digits if len(digits) >= 11 else None


@tool("Write a WhatsApp message to a contact, and send it after the user says yes.",
      contact=S("Contact name or number"), message=S("Message text"))
def send_whatsapp(contact, message):
    number = phone_number(contact)
    if not number:
        return f"I don't have a number for {contact}. Add it to contacts.json."
    webbrowser.open(f"https://web.whatsapp.com/send?phone={number}&text={urllib.parse.quote(message)}")
    time.sleep(10)
    if not confirm(f"The message to {contact} says: {message}. Shall I send it?"):
        return "Not sent. It is still in the message box."
    if "whatsapp" not in _active_title().lower():
        return "WhatsApp is not in front, so I did not press send."
    _gui().press("enter")
    return "Sent."


def read_mail():
    """Unread Gmail senders and subjects. Stays on the laptop; not sent to the AI."""
    user, pwd = os.environ.get("JARVIS_EMAIL"), os.environ.get("JARVIS_EMAIL_APP_PASSWORD")
    if not (user and pwd):
        return "Email is not set up yet. See the README."
    def clean(v):
        return str(email.header.make_header(email.header.decode_header(v or "")))
    with imaplib.IMAP4_SSL("imap.gmail.com") as box:
        box.login(user, pwd)
        box.select("INBOX", readonly=True)
        ids = box.search(None, "UNSEEN")[1][0].split()
        lines = []
        for i in reversed(ids[-5:]):
            msg = email.message_from_bytes(box.fetch(i, "(BODY.PEEK[HEADER])")[1][0][1])
            sender = clean(msg["From"]).split("<")[0].strip(' "')
            lines.append(f"From {sender}: {clean(msg['Subject'])}.")
    return f"You have {len(ids)} unread emails. " + " ".join(lines)


@tool("Set a timer or reminder.", minutes={"type": "number"}, message=S("What to say"))
def set_timer(minutes, message="Time is up."):
    t = threading.Timer(float(minutes) * 60, lambda: notify(f"Reminder: {message}"))
    t.daemon = True
    t.start()
    return f"Okay, in {float(minutes):g} minutes."


@tool("Save a note.", text=S("Note text"))
def take_note(text):
    DATA.mkdir(exist_ok=True)
    with open(DATA / "notes.txt", "a", encoding="utf-8") as f:
        f.write(f"{datetime.datetime.now():%d-%m-%Y %H:%M}  {text}\n")
    return "Noted."


@tool("Current date and time.")
def date_time():
    return datetime.datetime.now().strftime("It is %I:%M %p, %A, %d %B %Y.")


@tool("Stock prices and a simple momentum signal.",
      symbol=S("Yahoo symbol such as RELIANCE.NS; empty for a summary"))
def market(symbol=""):
    if not symbol:
        return jarvis_market.market_briefing() or "I couldn't reach the market feed."
    d = jarvis_market.analyze_ticker(symbol)
    if not d:
        return f"I couldn't get data for {symbol}."
    return (f"{d['name']} is at {d['currency']}{d['price']:,}, {d['pct_change']} percent. "
            f"Short-term signal: {d['signal']}. This is not financial advice.")


# ---------------------------------------------------------------- offline commands
STOCKS = {"reliance": "RELIANCE.NS", "tcs": "TCS.NS", "infosys": "INFY.NS",
          "hdfc": "HDFCBANK.NS", "nvidia": "NVDA", "apple": "AAPL",
          "bitcoin": "BTC-USD", "nifty": "^NSEI", "sensex": "^BSESN"}

# Each pattern must match the whole sentence, so longer requests go to the AI.
PATTERNS = [
    (r"(?:what(?:'s| is) the )?(?:time|date)(?: is it| today)?|what time is it", "date_time", {}),
    (r"play (.+?) (?:on|in) youtube", "play_youtube", {"query": 1}),
    (r"search (?:for )?(.+?) (?:on|in) youtube", "web_search", {"query": 1, "site": "youtube"}),
    (r"(?:search|google) (?:for )?(.+)", "web_search", {"query": 1}),
    (r"volume (up|down)", "volume", {"action": 1}),
    (r"(mute|unmute)", "volume", {"action": 1}),
    (r"(?:set )?volume (?:to )?(\d+)(?: ?%| percent)?", "volume", {"level": 1}),
    (r"brightness (up|down)", "brightness", {"action": 1}),
    (r"(?:set )?brightness (?:to )?(\d+)(?: ?%| percent)?", "brightness", {"level": 1}),
    (r"(?:pause|resume|play)(?: the)?(?: music| video)?", "media", {"action": "playpause"}),
    (r"next(?: song| track| video)?", "media", {"action": "nexttrack"}),
    (r"previous(?: song| track| video)?", "media", {"action": "prevtrack"}),
    (r"(?:take a )?screenshot", "screenshot", {}),
    (r"lock(?: the| my)?(?: laptop| computer| screen)?", "power", {"action": "lock"}),
    (r"(shutdown|restart|sleep)(?: the| my)?(?: laptop| computer)?", "power", {"action": 1}),
    (r"shut down(?: the| my)?(?: laptop| computer)?", "power", {"action": "shutdown"}),
    (r"cancel (?:the )?(?:shutdown|restart)", "power", {"action": "cancel"}),
    (r"(?:battery|system) status|battery", "system_status", {}),
    (r"scroll (up|down)", "scroll", {"direction": 1}),
    (r"type (.+)", "type_text", {"text": 1}),
    (r"press (.+)", "press_keys", {"keys": 1}),
    (r"click (?:on )?(.+)", "click", {"name": 1}),
    (r"(minimize|maximize|close)(?: this| the)?(?: window)?", "window_control", {"action": 1}),
    (r"(?:send )?(?:a )?whatsapp (?:message )?to (.+?) (?:saying|message) (.+)",
     "send_whatsapp", {"contact": 1, "message": 2}),
    (r"(?:open|launch|start) ([\w .+-]+?)", "open_app", {"name": 1}),
    (r"(?:stock )?market (?:report|update)", "market", {}),
]


def try_action(q):
    """Handle a simple command with no AI. Returns a reply, or None."""
    q = re.sub(r"^(please|can you|could you) ", "", q.strip().rstrip(".!?"), flags=re.I)
    low = q.lower()
    if re.fullmatch(r"(check|read)( my)?( unread)? (e?mails?|inbox)", low):
        try:
            return read_mail()
        except Exception as e:
            return f"I couldn't read your email: {e}"
    m = re.fullmatch(r"(?:should i (?:buy|sell)|analy[sz]e) (\w+)(?: stock)?", low)
    if m and m.group(1) in STOCKS:
        return run_tool("market", {"symbol": STOCKS[m.group(1)]})
    if " and " in low and re.match(r"(open|launch|start) ", low):
        return None                                   # multi-step: let the AI do it
    for pattern, name, spec in PATTERNS:
        m = re.fullmatch(pattern, q, flags=re.I)
        if m:
            args = {k: (m.group(v) if isinstance(v, int) else v) for k, v in spec.items()}
            if "action" in args or "direction" in args:
                args = {k: v.lower() for k, v in args.items()}
            if "level" in args:
                args["level"] = int(args["level"])
            return run_tool(name, args)
    return None
