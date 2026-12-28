"""Class schedule desktop widget (Google Calendar API).

Signs into your Google account (read-only) and shows classes from all the
calendars you have ticked in Google Calendar.

- Mouse wheel over the widget scrolls the list (scroll bar on the right).
- Shift + wheel (or the arrows / day strip) moves between days or weeks.
- Click a class to see its full details.  Drag to move.  Right-click for the menu.
See SETUP.md for first-time setup.
"""
import collections
import ctypes
import json
import os
import re
import sys
import threading
import time as _time
import tkinter as tk
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from ctypes import wintypes
from datetime import date, datetime, time, timedelta
from html import unescape
from pathlib import Path
from urllib.parse import quote

from google.auth.transport.requests import AuthorizedSession, Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow

# files live next to the .exe when frozen, next to the script otherwise
APP_DIR = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).parent
CONFIG = APP_DIR / "config.json"
TOKEN = APP_DIR / "token.json"
CLIENT = APP_DIR / "credentials.json"
SCOPES = ["https://www.googleapis.com/auth/calendar.readonly"]
API = "https://www.googleapis.com/calendar/v3"
REFRESH_MIN = 15
# local folder with COURSE/Session N/{pre reads, Slides}; the first words of a class title pick the course
DEFAULT_MATERIALS = Path(r"D:\Documents\Souradeep Ghosh\STUDIES PGPM\BROAD CUSTOMISATION")
COURSES = {"projectmng": "PROJECT MANAGEMENT", "cgbe": "CGBE", "dv&st": "DVST",
           "buscon": "BUS CON", "dpm": "DPM", "lab": "LAB"}

KEY = "#010203"  # colour-keyed (fully see-through) on the content window; a tinted panel sits behind it
THEMES = {
    "dark": dict(RED="#ff7b7b", PLATE="#202439", BG="#1b1e30", FG="#ffffff", DIM="#b4b9d2", ACCENT="#7aa5ff", CARD="#2d3350",
                 CARD_LIVE="#3c4678", PAST="#6a6f90", SHADOW="#0a0b14", TRACK="#3a3f5c",
                 INK="#0b0d18", OK="#6ee7a8"),
    "light": dict(RED="#c62828", PLATE="#f6f8ff", BG="#eef1fa", FG="#161a2e", DIM="#566080", ACCENT="#2f63e0", CARD="#ffffff",
                  CARD_LIVE="#dbe6ff", PAST="#a3a8c0", SHADOW="#f6f7fc", TRACK="#cfd4e8",
                  INK="#ffffff", OK="#12805a"),
}


def apply_theme(name):
    globals().update(THEMES.get(name, THEMES["dark"]))


apply_theme("dark")
W_DAY, COL_W, PAD, FOOT_H, SB_W = 340, 98, 10, 22, 14
WEEK_W = 2 * PAD + 7 * COL_W
DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def load_config():
    try:
        return json.loads(CONFIG.read_text())
    except Exception:
        return {}


def save_config(cfg):
    CONFIG.write_text(json.dumps(cfg, indent=2))


# --- Google ------------------------------------------------------------
def get_creds(interactive=False):
    """Saved credentials (refreshed if needed); with interactive=True opens the browser sign-in."""
    creds = None
    if TOKEN.exists():
        creds = Credentials.from_authorized_user_file(str(TOKEN), SCOPES)
        if not creds.valid and creds.refresh_token:
            try:
                creds.refresh(Request())
                TOKEN.write_text(creds.to_json())
            except Exception:  # Google revoked / expired the saved sign-in (weekly for apps in Testing mode)
                creds = None
    if (not creds or not creds.valid) and interactive:
        flow = InstalledAppFlow.from_client_secrets_file(str(CLIENT), SCOPES)
        creds = flow.run_local_server(port=0, prompt="consent")
        TOKEN.write_text(creds.to_json())
    return creds if creds and creds.valid else None


def clean_html(s):
    s = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</li>|</h\d>", "\n", s or "")
    s = re.sub(r"(?i)<li[^>]*>", "• ", s)
    s = unescape(re.sub(r"<[^>]+>", "", s))
    return re.sub(r"\n{3,}", "\n\n", s).strip()


def fetch_events(creds, start, end):
    """List of event dicts for dates start..end (exclusive) across all visible calendars."""
    tmin = datetime.combine(start, time.min).astimezone().isoformat()
    tmax = datetime.combine(end, time.min).astimezone().isoformat()
    cals = AuthorizedSession(creds).get(f"{API}/users/me/calendarList", params={"minAccessRole": "reader"})
    cals.raise_for_status()
    cals = [c for c in cals.json().get("items", [])
            if c.get("selected") and "holiday" not in c["id"]
            and not c["id"].endswith("#contacts@group.v.calendar.google.com")]

    def one(cal):
        r = AuthorizedSession(creds).get(f"{API}/calendars/{quote(cal['id'], safe='')}/events", params={
            "timeMin": tmin, "timeMax": tmax, "singleEvents": "true",
            "orderBy": "startTime", "maxResults": 250})
        if r.status_code != 200:
            return []
        res = []
        for ev in r.json().get("items", []):
            if ev.get("status") == "cancelled" or "dateTime" not in ev.get("start", {}):
                continue
            a = datetime.fromisoformat(ev["start"]["dateTime"]).astimezone().replace(tzinfo=None)
            b = datetime.fromisoformat(ev["end"]["dateTime"]).astimezone().replace(tzinfo=None)
            meet = ev.get("hangoutLink") or next(
                (p.get("uri") for p in ev.get("conferenceData", {}).get("entryPoints", [])
                 if p.get("entryPointType") == "video"), "")
            org = ev.get("organizer", {})
            res.append(dict(
                start=a, end=b, title=ev.get("summary", "(no title)").replace("_", " "),
                loc=ev.get("location", "") or "", color=cal.get("backgroundColor", ACCENT),
                course=cal.get("summaryOverride") or cal.get("summary", ""),
                desc=clean_html(ev.get("description", "")), link=ev.get("htmlLink", ""),
                meet=meet or "", who=org.get("displayName") or org.get("email", ""),
                guests=len(ev.get("attendees", []))))
        for d in res:
            if d["title"].startswith("⏰"):
                d["kind"] = "deadline"
                d["title"] = d["title"].replace("DEADLINE: ", "")
            elif d["title"].startswith("🎤"):
                d["kind"] = "ppt"
            if d.get("kind"):
                d["color"], d["course"] = ("#e5484d" if d["kind"] == "deadline" else "#5b8cff"), "Placement tracker"
            found = re.search(r"https?://[^\s<>\"']+", d["loc"]) or re.search(r"https?://[^\s<>\"']+", d["desc"])
            d["url"] = found.group(0).rstrip(").,;") if found else ""
        return res

    with ThreadPoolExecutor(max_workers=8) as pool:  # calendars are fetched in parallel
        batches = list(pool.map(one, cals))
    seen, out = set(), []
    for ev in (e for batch in batches for e in batch):
        key = (ev["start"], ev["end"], ev["title"])
        if key not in seen:
            seen.add(key)
            out.append(ev)
    return sorted(out, key=lambda e: (e["start"], e["title"]))


# --- Windows helpers ---------------------------------------------------
def hwnd_of(w):
    return ctypes.windll.user32.GetParent(w.winfo_id()) or w.winfo_id()


def round_corners(hwnd):
    try:  # Windows 11: rounded corners for the backing panel
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(ctypes.c_int(2)), 4)
    except Exception:
        pass


def ellipsize(s, n):
    return s if len(s) <= n else s[:n - 1] + "…"


def rrect(c, x0, y0, x1, y1, r, **kw):
    pts = [x0 + r, y0, x1 - r, y0, x1, y0, x1, y0 + r, x1, y1 - r, x1, y1, x1 - r, y1,
           x0 + r, y1, x0, y1, x0, y1 - r, x0, y0 + r, x0, y0]
    return c.create_polygon(pts, smooth=True, splinesteps=5, **kw)


def monday_of(d):
    return d - timedelta(days=d.weekday())


def human(delta):
    mins = int(delta.total_seconds() // 60)
    d, rem = divmod(mins, 1440)
    h, m = divmod(rem, 60)
    return " ".join(p for p in (f"{d}d" if d else "", f"{h}h" if h else "", f"{m}m" if m or not (d or h) else "") if p)


class Widget(tk.Tk):
    def __init__(self):
        super().__init__()
        self.cfg = load_config()
        self.cache, self.loading, self.retry_at = {}, set(), {}
        self.status, self.signed_in = "Starting…", False
        self.dirty, self._min = True, -1
        self._mat_cache = {}
        self.view = self.cfg.get("view", "day")
        self.sel, self.follow_today = date.today(), True
        self.detail = None
        self.scroll, self.content_h = 0, 0
        self.hits, self.hhits = [], []
        self.H = int(self.cfg.get("height", 480))
        self._size = None
        self._mode, self._moved, self._ly = "win", False, 0

        # Two windows: the root is a tinted, semi-transparent panel; the content window is OWNED by it
        # (Windows keeps an owned window above its owner) and has its background colour keyed out - so
        # text and cards stay fully solid at any panel opacity.
        apply_theme(self.cfg.get("theme", "dark"))
        top = bool(self.cfg.get("top", False))
        opacity = float(self.cfg.get("opacity", 0.5))
        self.bgwin = self  # the panel
        self.win = tk.Toplevel(self)  # the content
        for w in (self, self.win):
            w.overrideredirect(True)
            w.attributes("-topmost", top)
        self.configure(bg=BG)
        self.attributes("-alpha", opacity)
        self.win.attributes("-transparentcolor", KEY)
        self.win.configure(bg=KEY)
        # keep the widget on screen even if it was last left near / past an edge
        px = max(0, min(int(self.cfg.get("x", 60)), self.winfo_screenwidth() - 160))
        py = max(0, min(int(self.cfg.get("y", 60)), self.winfo_screenheight() - 160))
        self.set_geo(f"{W_DAY}x{self.H}+{px}+{py}")
        self.update_idletasks()
        round_corners(hwnd_of(self))
        bg = KEY
        self.head = tk.Canvas(self.win, bg=bg, highlightthickness=0, height=98)
        self.foot = tk.Canvas(self.win, bg=bg, highlightthickness=0, height=FOOT_H)
        self.body = tk.Canvas(self.win, bg=bg, highlightthickness=0)
        self.head.pack(side="top", fill="x")
        self.foot.pack(side="bottom", fill="x")
        self.body.pack(fill="both", expand=True)

        menu = tk.Menu(self, tearoff=0)
        menu.add_command(label="Switch view (Day / Week)", command=self.toggle_view)
        menu.add_command(label="Go to today", command=self.go_today)
        menu.add_command(label="Refresh now", command=self.refresh)
        op = tk.Menu(menu, tearoff=0)
        for pct in (100, 80, 65, 50, 35, 20):
            op.add_command(label=f"{pct}%", command=lambda p=pct: self.set_opacity(p / 100))
        menu.add_cascade(label="Background opacity", menu=op)
        th = tk.Menu(menu, tearoff=0)
        for name in ("dark", "light"):
            th.add_command(label=name.capitalize(), command=lambda n=name: self.set_theme(n))
        menu.add_cascade(label="Theme", menu=th)
        hm = tk.Menu(menu, tearoff=0)
        for name, h in (("Compact", 340), ("Medium", 480), ("Tall", 640), ("Extra tall", 800)):
            hm.add_command(label=name, command=lambda h=h: self.set_height(h))
        menu.add_cascade(label="Height", menu=hm)
        menu.add_command(label="Set materials folder…", command=self.set_materials)
        menu.add_command(label="Toggle always on top", command=self.toggle_top)
        menu.add_command(label="Sign in with Google…", command=self.sign_in)
        menu.add_command(label="Open setup folder", command=lambda: os.startfile(APP_DIR))
        menu.add_separator()
        menu.add_command(label="Quit", command=self.destroy)
        for c in (self.head, self.body, self.foot, self.bgwin):
            c.bind("<ButtonPress-1>", lambda e, c=c: self.press(e, c))
            c.bind("<B1-Motion>", lambda e, c=c: self.motion(e, c))
            c.bind("<ButtonRelease-1>", lambda e, c=c: self.release(e, c))
            c.bind("<Button-3>", lambda e: menu.tk_popup(e.x_root, e.y_root))
        self.bgwin.bind("<Button-3>", lambda e: menu.tk_popup(e.x_root, e.y_root))
        # Wheel works without clicking first: a mouse hook is installed only while the pointer is
        # over the widget (a permanent system-wide hook would slow the whole PC down).
        self.hook, self._poll_job = None, None
        for c in (self.head, self.body, self.foot, self.bgwin):
            c.bind("<Enter>", self._hover_in)
            c.bind("<Leave>", lambda e: self.after(250, self._hover_check))
        self.protocol("WM_DELETE_WINDOW", self.destroy)
        self.tick()

    def set_geo(self, spec):
        self.geometry(spec)
        self.win.geometry(spec)

    def restack(self):
        pass  # not needed: the owned content window always stays above the panel

    def raise_both(self):
        self.lift()  # owned windows follow their owner
        self.win.lift()

    def destroy(self):
        self._remove_hook()
        super().destroy()

    # --- wheel ------------------------------------------------------------
    def _pointer_inside(self):
        px, py = self.winfo_pointerxy()
        return (self.winfo_rootx() <= px < self.winfo_rootx() + self.winfo_width()
                and self.winfo_rooty() <= py < self.winfo_rooty() + self.winfo_height())

    def _hover_in(self, _=None):
        if self.hook is None:
            self.hook = self._start_hook_thread()
            if self.hook:
                self._poll_wheel()

    def _hover_check(self):
        if not self._pointer_inside():
            self._remove_hook()

    def _remove_hook(self):
        if self.hook:
            try:
                ctypes.windll.user32.PostThreadMessageW(self.hook, 0x0012, 0, 0)  # WM_QUIT -> thread unhooks
            except Exception:
                pass
        self.hook = None

    def _start_hook_thread(self):
        """Mouse hook on its own thread (a hook callback inside Tk's thread crashes Python).
        Wheel deltas are queued there and picked up by _poll_wheel on the Tk thread."""
        self._wheel_q = q = collections.deque()
        ready, info = threading.Event(), {}

        def run():
            try:
                u32, k32 = ctypes.WinDLL("user32", use_last_error=True), ctypes.WinDLL("kernel32")
                PROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)

                class MSLL(ctypes.Structure):
                    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long), ("data", wintypes.DWORD),
                                ("flags", wintypes.DWORD), ("time", wintypes.DWORD),
                                ("extra", ctypes.c_size_t)]

                u32.SetWindowsHookExW.argtypes = [ctypes.c_int, PROC, wintypes.HINSTANCE, wintypes.DWORD]
                u32.SetWindowsHookExW.restype = ctypes.c_void_p
                u32.CallNextHookEx.argtypes = [ctypes.c_void_p, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
                u32.CallNextHookEx.restype = ctypes.c_ssize_t
                u32.UnhookWindowsHookEx.argtypes = [ctypes.c_void_p]
                u32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
                k32.GetModuleHandleW.restype = wintypes.HMODULE

                def proc(n, w, l):
                    try:
                        if n >= 0 and w == 0x020A:  # WM_MOUSEWHEEL
                            q.append(ctypes.c_short(ctypes.cast(l, ctypes.POINTER(MSLL)).contents.data >> 16).value)
                    except Exception:
                        pass
                    return u32.CallNextHookEx(None, n, w, l)

                cb = PROC(proc)
                h = u32.SetWindowsHookExW(14, cb, k32.GetModuleHandleW(None), 0)
                info["tid"], info["ok"] = k32.GetCurrentThreadId(), bool(h)
                ready.set()
                if h:
                    msg = wintypes.MSG()
                    while u32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                        pass
                    u32.UnhookWindowsHookEx(h)
            except Exception:
                ready.set()

        threading.Thread(target=run, daemon=True).start()
        ready.wait(2)
        return info.get("tid") if info.get("ok") else None

    def _poll_wheel(self):
        if not self.hook:
            return
        total = 0
        while self._wheel_q:
            total += self._wheel_q.popleft()
        if total:
            self.on_wheel(total)
        self._poll_job = self.after(30, self._poll_wheel)

    def on_wheel(self, delta):
        if not self._pointer_inside():
            return
        if ctypes.windll.user32.GetAsyncKeyState(0x10) & 0x8000 and not self.detail:  # Shift
            self.step(-1 if delta > 0 else 1)
        else:
            self.scroll_by(-delta / 120 * 48)

    # --- interaction ---------------------------------------------------
    def view_h(self):
        return self.H - self.head_h() - FOOT_H

    def head_h(self):
        return 48 if self.detail else (86 if self.view == "week" else 98)

    def press(self, e, c):
        self._p, self._o, self._moved = (e.x_root, e.y_root), (self.winfo_x(), self.winfo_y()), False
        self._ly = e.y
        overflow = self.content_h > self.view_h()
        if c is self.body and overflow and e.x >= self.winfo_width() - SB_W - 4:
            self._mode = "bar"
            self.scrollbar_to(e.y)
        elif c is self.body and overflow:
            self._mode = "list"  # drag inside the list scrolls it, like on a phone
        else:
            self._mode = "win"  # drag header / footer / empty background moves the widget

    def motion(self, e, c):
        if self._mode == "bar":
            return self.scrollbar_to(e.y)
        dx, dy = e.x_root - self._p[0], e.y_root - self._p[1]
        if abs(dx) + abs(dy) > 4:
            self._moved = True
        if not self._moved:
            return
        if self._mode == "list":
            self.scroll_by(self._ly - e.y)
            self._ly = e.y
        else:
            self.set_geo(f"+{self._o[0] + dx}+{self._o[1] + dy}")

    def release(self, e, c):
        # raise only now: lifting during the press drops the mouse capture and swallows the click
        self.after_idle(self.raise_both)
        if self._moved:
            if self._mode == "win":
                self.cfg.update(x=self.winfo_x(), y=self.winfo_y())
                save_config(self.cfg)
            return
        if self._mode == "bar":
            return
        if c is self.head:
            hits, y = self.hhits, e.y
        elif c is self.body:
            hits, y = self.hits, e.y + self.scroll
        else:
            return
        for x0, y0, x1, y1, fn in reversed(hits):
            if x0 <= e.x <= x1 and y0 <= y <= y1:
                fn()
                return

    def scroll_by(self, dy):
        """Cheap scrolling: shift the existing items instead of redrawing everything."""
        vh = self.view_h()
        new = max(0, min(max(0, self.content_h - vh), self.scroll + dy))
        if new == self.scroll:
            return
        self.body.move("content", 0, self.scroll - new)
        self.scroll = new
        self.body.delete("sb")
        self.draw_scrollbar(self._size[0], vh)

    def scrollbar_to(self, y):
        vh, ch = self.view_h(), self.content_h
        thumb = max(28, vh * vh / ch)
        self.scroll_by((y - thumb / 2) / max(1, vh - thumb) * (ch - vh) - self.scroll)

    def step(self, n):
        """Move n days (Day view) or n weeks (Week view)."""
        self.sel += timedelta(days=n * (7 if self.view == "week" else 1))
        self.follow_today, self.scroll = self.sel == date.today(), 0
        self.draw()

    def select(self, d):
        self.sel, self.follow_today, self.scroll = d, d == date.today(), 0
        self.draw()

    def go_today(self):
        self.select(date.today())

    def toggle_view(self):
        self.view = "week" if self.view == "day" else "day"
        self.detail, self.scroll = None, 0
        self.cfg["view"] = self.view
        save_config(self.cfg)
        self.draw()

    def open_detail(self, ev):
        self.detail, self.scroll = ev, 0
        self.draw()

    def close_detail(self):
        self.detail, self.scroll = None, 0
        self.draw()

    def toggle_top(self):
        on = not self.attributes("-topmost")
        for w in (self, self.win):
            w.attributes("-topmost", on)
        self.cfg["top"] = on
        save_config(self.cfg)

    def set_opacity(self, o):
        self.cfg["opacity"] = o
        save_config(self.cfg)
        self.attributes("-alpha", o)

    def set_theme(self, name):
        apply_theme(name)
        self.cfg["theme"] = name
        save_config(self.cfg)
        self.bgwin.configure(bg=BG)
        self.draw()

    def set_height(self, h):
        self.H, self.scroll = h, 0
        self.cfg["height"] = h
        save_config(self.cfg)
        self.draw()

    # --- local pre-reads / slides --------------------------------------
    def set_materials(self):
        from tkinter import filedialog
        d = filedialog.askdirectory(title="Folder that contains COURSE / Session N / pre reads")
        if d:
            self.cfg["materials"] = d
            save_config(self.cfg)
            self._mat_cache.clear()
            self.dirty = True

    def materials_for(self, ev):
        """Session folders (with pre-read and slide files) that belong to this class, if any."""
        hit = self._mat_cache.get(ev["title"])
        if hit and _time.time() - hit[0] < 30:
            return hit[1]
        out = []
        try:
            root = Path(self.cfg.get("materials") or DEFAULT_MATERIALS)
            norm = re.sub(r"[\s_]+", "", ev["title"]).lower()
            courses = {**COURSES, **self.cfg.get("course_folders", {})}
            folder = next((v for k, v in sorted(courses.items(), key=lambda kv: -len(kv[0]))
                           if norm.startswith(k)), None)
            m = re.search(r"session\s*(\d+(?:\s*(?:&|and|,)\s*\d+)*)", ev["title"], re.I)
            if folder and m:
                for n in re.findall(r"\d+", m.group(1)):
                    sd = root / folder / f"Session {n}"
                    if not sd.is_dir():
                        continue
                    subs = [d for d in sd.iterdir() if d.is_dir()]
                    pre = next((d for d in subs if "pre" in d.name.lower() and "read" in d.name.lower()), None)
                    slides = next((d for d in subs if "slide" in d.name.lower()), None)
                    files = lambda d: sorted(f for f in d.iterdir() if f.is_file()) if d else []
                    out.append(dict(n=n, dir=sd, pre=pre, files=files(pre), slides=slides, sfiles=files(slides)))
        except Exception:
            out = []
        self._mat_cache[ev["title"]] = (_time.time(), out)
        return out

    def preread_chip(self, c, ev, x0, y0, x1, y1):
        """Small one-click button on a class card that opens its pre-read folder."""
        target = next((m["pre"] for m in self.materials_for(ev) if m["files"]), None)
        if not target:
            return
        rrect(c, x0, y0, x1, y1, 8, fill=ACCENT, outline="", tags=("content",))
        self.T(c, (x0 + x1) / 2, (y0 + y1) / 2 - 1, "📄 Pre-read", 8, True, INK, "center", content=True)
        self.hits.append((x0, y0, x1, y1, lambda t=target: os.startfile(str(t))))

    def materials_block(self, c, ev, x, y, tw):
        for m in self.materials_for(ev):
            self.T(c, x, y, f"SESSION {m['n']} · PRE-READS", 8, True, DIM, content=True)
            y += 20
            if m["files"]:
                for f in m["files"][:8]:
                    rrect(c, x, y, x + tw, y + 30, 8, fill=CARD, outline="", tags=("content",))
                    self.T(c, x + 10, y + 7, "📄 " + ellipsize(f.name, 38), 9, content=True)
                    self.hits.append((x, y, x + tw, y + 30, lambda f=f: os.startfile(str(f))))
                    y += 36
                if len(m["files"]) > 8:
                    self.T(c, x, y, f"+ {len(m['files']) - 8} more in the folder", 8, fill=DIM, content=True)
                    y += 20
            else:
                self.T(c, x, y, "No pre-reads in this session folder yet", 9, fill=DIM, content=True)
                y += 24
            bx = x
            if m["pre"]:
                self.button(c, bx, y, bx + 160, y + 28, "Open pre-reads folder",
                            lambda d=m["pre"]: os.startfile(str(d)), self.hits, content=True)
                bx += 168
            if m["slides"]:
                self.button(c, bx, y, bx + 104, y + 28, f"Slides ({len(m['sfiles'])})",
                            lambda d=m["slides"]: os.startfile(str(d)), self.hits, content=True)
            y += 46
        return y

    # --- data --------------------------------------------------------
    def _st(self, msg):
        self.status, self.dirty = msg, True

    def sign_in(self):
        if not CLIENT.exists():
            self._st("credentials.json missing - see SETUP.md")
            os.startfile(APP_DIR)
            return
        self._st("Sign in in your browser…")
        threading.Thread(target=self._signin_thread, daemon=True).start()

    def _signin_thread(self):
        try:
            get_creds(True)
            self.refresh()
        except Exception as ex:
            self._st(f"Error: {str(ex)[:40]}")

    def refresh(self):
        """Mark everything stale; old data stays on screen until the new data arrives."""
        self.cache = {k: (v[0], 0) for k, v in self.cache.items()}
        self.retry_at.clear()
        self.dirty = True

    def week_events(self, monday):
        """Events of that week (possibly slightly stale), or None if never loaded."""
        ent = self.cache.get(monday)
        stale = ent is None or _time.time() - ent[1] > REFRESH_MIN * 60
        if stale and monday not in self.loading and self.retry_at.get(monday, 0) <= _time.time():
            self.loading.add(monday)
            threading.Thread(target=self._load, args=(monday,), daemon=True).start()
        return ent[0] if ent else None

    def _load(self, monday):
        try:
            creds = get_creds(False)
            if not creds:
                self.signed_in = False
                self._st("Sign-in expired - click the box above to sign in again" if TOKEN.exists()
                         else "Click the box above to sign in" if CLIENT.exists()
                         else "Setup needed - see SETUP.md")
                self.retry_at[monday] = _time.time() + 20
                return
            self.signed_in = True
            self.cache[monday] = (fetch_events(creds, monday, monday + timedelta(days=7)), _time.time())
            self._st(f"Updated {datetime.now():%H:%M}")
        except Exception as ex:
            self._st(f"Error: {str(ex)[:40]}")
            self.retry_at[monday] = _time.time() + 60
        finally:
            self.loading.discard(monday)

    # --- drawing helpers ---------------------------------------------
    def T(self, c, x, y, text, size=10, bold=False, fill=None, anchor="nw", width=None,
          strike=False, content=False):
        fill = fill or FG
        kw = dict(anchor=anchor, text=text, font=("Segoe UI Semibold" if bold else "Segoe UI",
                                                  size, "overstrike" if strike else "normal"))
        if width:
            kw["width"] = width
        tags = ("content",) if content else ()
        return c.create_text(x, y, fill=fill, tags=tags, **kw)

    def button(self, c, x0, y0, x1, y1, label, fn, hits, primary=False, content=False):
        tags = ("content",) if content else ()
        rrect(c, x0, y0, x1, y1, 9, fill=ACCENT if primary else CARD, outline="", tags=tags)
        self.T(c, (x0 + x1) / 2, (y0 + y1) / 2 - 1, label, 9, True, INK if primary else ACCENT,
               "center", content=content)
        hits.append((x0, y0, x1, y1, fn))

    # --- drawing -----------------------------------------------------
    def tick(self):
        now = datetime.now()
        if self.follow_today and self.sel != now.date():
            self.sel, self.dirty = now.date(), True
        if self.dirty or now.minute != self._min:  # redraw only when something changed
            self._min, self.dirty = now.minute, False
            self.draw()
        self.restack()
        self.after(1000, self.tick)

    def draw(self):
        now = datetime.now()
        w = WEEK_W if (self.view == "week" and not self.detail) else W_DAY
        if (w, self.H) != self._size:
            self._size = (w, self.H)
            self.set_geo(f"{w}x{self.H}")
        self.head.config(height=self.head_h())
        for c in (self.head, self.body, self.foot):
            c.delete("all")
        self.hits, self.hhits = [], []
        hh = self.head_h()
        rrect(self.head, 6, 4, w - 6, hh - 2, 14, fill=PLATE, outline="")
        rrect(self.foot, 6, 0, w - 6, FOOT_H - 2, 8, fill=PLATE, outline="")
        if self.detail:
            self.head_detail(w)
            self.content_h = self.body_detail(w, now)
        elif self.view == "week":
            self.head_week(w, now)
            self.content_h = self.body_week(now)
        else:
            self.head_day(w, now)
            self.content_h = self.body_day(w, now)
        vh = self.view_h()
        self.scroll = max(0, min(self.scroll, max(0, self.content_h - vh)))
        self.body.move("content", 0, -self.scroll)
        self.draw_scrollbar(w, vh)
        self.T(self.foot, 18, 3, self.status, 8, fill=DIM)
        nd = self.next_deadline(now)
        if nd:
            self.T(self.foot, w - 18, 3, f"⏰ {ellipsize(nd['title'].replace('⏰ ', ''), 22)} · {human(nd['end'] - now)}",
                   8, True, RED, "ne")
        else:
            self.T(self.foot, w - 18, 3, "wheel: scroll · shift+wheel: next day", 8, fill=DIM, anchor="ne")

    def next_deadline(self, now):
        """Soonest upcoming placement deadline in this and next week (loads them if needed)."""
        mon = monday_of(now.date())
        found = []
        for m in (mon, mon + timedelta(days=7)):
            found += [e for e in (self.week_events(m) or []) if e.get("kind") == "deadline" and e["end"] > now]
        return min(found, key=lambda e: e["end"]) if found else None

    def draw_scrollbar(self, w, vh):
        c, ch = self.body, self.content_h
        x0, x1 = w - SB_W + 1, w - SB_W + 7
        rrect(c, x0, 2, x1, vh - 2, 2, fill=TRACK, outline="", tags=("sb",))
        if ch > vh:
            thumb = max(28, vh * vh / ch)
            y = 2 + self.scroll / (ch - vh) * (vh - 4 - thumb)
            rrect(c, x0 - 1, y, x1 + 1, y + thumb, 3, fill=ACCENT, outline="", tags=("sb",))

    def head_nav(self, w, title, sub, now):
        self.T(self.head, 18, 10, title, 16, True)
        self.T(self.head, 18, 35, sub, 9, fill=DIM)
        self.hhits.append((0, 0, w - 140, 52, self.toggle_view))
        label = "Week" if self.view == "day" else "Day"
        self.button(self.head, w - 136, 12, w - 88, 34, label, self.toggle_view, self.hhits)
        for sym, x, n in (("‹", w - 62, -1), ("›", w - 24, 1)):
            self.T(self.head, x, 22, sym, 17, anchor="center")
            self.hhits.append((x - 14, 8, x + 14, 40, lambda n=n: self.step(n)))
        if not (self.sel == now.date() and self.view == "day") and not (
                self.view == "week" and monday_of(self.sel) == monday_of(now.date())):
            self.T(self.head, w - 18, 37, "↩ TODAY", 8, True, ACCENT, "ne")
            self.hhits.append((w - 80, 32, w, 50, self.go_today))

    def head_day(self, w, now):
        d = self.sel
        self.head_nav(w, f"{d:%A}", f"{d:%d %B %Y}", now)
        mon = monday_of(d)
        evs = (self.cache.get(mon) or ([],))[0]
        cw = (w - 2 * PAD) / 7
        for i in range(7):
            day = mon + timedelta(days=i)
            x0 = PAD + i * cw
            sel, today = day == d, day == now.date()
            if sel:
                rrect(self.head, x0 + 2, 56, x0 + cw - 2, 92, 9, fill=ACCENT, outline="")
            elif today:
                rrect(self.head, x0 + 2, 56, x0 + cw - 2, 92, 9, fill="", outline=ACCENT)
            ink = INK if sel else FG
            self.T(self.head, x0 + cw / 2, 63, DAYS[i], 8, False, ink if sel else DIM, "center")
            self.T(self.head, x0 + cw / 2, 77, str(day.day), 11, True, ink, "center")
            if any(e["start"].date() == day for e in evs):
                self.head.create_oval(x0 + cw / 2 - 2, 90, x0 + cw / 2 + 2, 94,
                                      fill=INK if sel else ACCENT, outline="")
            self.hhits.append((x0, 54, x0 + cw, 94, lambda day=day: self.select(day)))

    def head_week(self, w, now):
        mon = monday_of(self.sel)
        self.head_nav(w, "This week" if mon == monday_of(now.date()) else "Week",
                      f"{mon:%d %b} – {mon + timedelta(days=6):%d %b %Y}", now)
        for i in range(7):
            day = mon + timedelta(days=i)
            x = PAD + i * COL_W
            today = day == now.date()
            if today:
                rrect(self.head, x + 14, 56, x + COL_W - 14, 76, 8, fill=ACCENT, outline="")
            self.T(self.head, x + COL_W / 2, 66, f"{DAYS[i]} {day.day}", 9, True,
                   INK if today else DIM, "center")

    def head_detail(self, w):
        self.button(self.head, 14, 10, 84, 36, "‹ Back", self.close_detail, self.hhits)
        self.T(self.head, 98, 12, "Class details", 13, True)

    # day list ------------------------------------------------------------
    def message(self, text, y=6):
        right = self._size[0] - SB_W - PAD + 2
        rrect(self.body, PAD, y, right, y + 40, 12, fill=PLATE, outline="", tags=("content",))
        self.T(self.body, 22, y + 11, text, 11, fill=DIM, content=True)
        if not self.signed_in:
            self.hits.append((PAD, y, right, y + 40, self.sign_in))  # click the notice to sign in again
        return y + 52

    def body_day(self, w, now):
        c, d = self.body, self.sel
        evs = self.week_events(monday_of(d))
        events = [e for e in (evs or []) if e["start"].date() == d]
        is_today = d == now.date()
        y = 6
        if evs is None:
            y = self.message("Loading…")
        elif not events:
            y = self.message("No classes 🎉" if self.signed_in else "Signed out - click here to sign in")
        right = w - SB_W - PAD + 2
        for ev in events:
            s, e = ev["start"], ev["end"]
            live, past = is_today and s <= now < e, is_today and e <= now
            rrect(c, PAD, y, right, y + 70, 11, fill=CARD_LIVE if live else CARD,
                  outline=ev["color"] if live else "", tags=("content",))
            rrect(c, PAD + 6, y + 9, PAD + 10, y + 61, 2, fill=PAST if past else ev["color"],
                  outline="", tags=("content",))
            dl = ev.get("kind") == "deadline"
            self.T(c, PAD + 20, y + 8, f"DUE {e:%H:%M}" if dl else f"{s:%H:%M} – {e:%H:%M}", 9, True,
                   ev["color"] if dl and not past else (ACCENT if live else DIM), content=True)
            if live:
                self.T(c, right - 10, y + 8, f"{int((e - now).total_seconds() // 60)} min left", 9, True,
                       ACCENT, "ne", content=True)
            elif ev["loc"]:
                self.T(c, right - 10, y + 9, ellipsize(ev["loc"], 18), 8, fill=DIM, anchor="ne", content=True)
            self.T(c, PAD + 20, y + 26, ellipsize(ev["title"], 30), 11, True,
                   PAST if past else FG, strike=past, content=True)
            self.T(c, PAD + 20, y + 49, ellipsize(ev["course"], 28), 8, fill=DIM, content=True)
            self.hits.append((PAD, y, right, y + 70, lambda ev=ev: self.open_detail(ev)))
            self.preread_chip(c, ev, right - 84, y + 44, right - 10, y + 62)
            y += 78
        up = [e for e in events if e["end"] > now]
        if is_today and up and up[0]["start"] > now:
            self.T(c, 18, y + 2, f"Next: {ellipsize(up[0]['title'], 24)} in {human(up[0]['start'] - now)}",
                   9, True, ACCENT, content=True)
            y += 26
        return y + 6

    # week grid -----------------------------------------------------------
    def body_week(self, now):
        c, mon = self.body, monday_of(self.sel)
        evs = self.week_events(mon)
        if evs is None:
            return self.message("Loading…")
        if not evs:
            return self.message("No classes this week" if self.signed_in else "Signed out - click here to sign in")
        tallest = 0
        for i in range(7):
            day = mon + timedelta(days=i)
            x, y = PAD + i * COL_W, 6
            today = day == now.date()
            for ev in (e for e in evs if e["start"].date() == day):
                s, e = ev["start"], ev["end"]
                live, past = today and s <= now < e, today and e <= now
                rrect(c, x + 3, y, x + COL_W - 3, y + 86, 9, fill=CARD_LIVE if live else CARD,
                      outline=ev["color"] if live else "", tags=("content",))
                rrect(c, x + 8, y + 9, x + 11, y + 77, 1.5, fill=PAST if past else ev["color"],
                      outline="", tags=("content",))
                dl = ev.get("kind") == "deadline"
                self.T(c, x + 17, y + 6, f"DUE {e:%H:%M}" if dl else f"{s:%H:%M}-{e:%H:%M}", 8, True,
                       ev["color"] if dl and not past else (ACCENT if live else DIM), content=True)
                self.T(c, x + 17, y + 22, ellipsize(ev["title"], 27), 9, False,
                       PAST if past else FG, width=COL_W - 28, content=True)
                self.hits.append((x + 3, y, x + COL_W - 3, y + 86, lambda ev=ev: self.open_detail(ev)))
                self.preread_chip(c, ev, x + 16, y + 64, x + COL_W - 9, y + 80)
                y += 92
            tallest = max(tallest, y)
        return tallest + 6

    # detail --------------------------------------------------------------
    def body_detail(self, w, now):
        c, ev = self.body, self.detail
        s, e = ev["start"], ev["end"]
        x, tw = 24, w - SB_W - 52
        y = 14
        rrect(c, x, y + 2, x + 5, y + 18, 2, fill=ev["color"], outline="", tags=("content",))
        item = self.T(c, x + 14, y, ellipsize(ev["course"], 44), 9, True, DIM, width=tw - 14, content=True)
        y = c.bbox(item)[3] + 8
        item = self.T(c, x, y, ev["title"], 15, True, width=tw, content=True)
        y = c.bbox(item)[3] + 14

        if s <= now < e:
            st, col = f"In progress · {human(e - now)} left", OK
        elif now < s:
            st, col = f"Starts in {human(s - now)}", ACCENT
        else:
            st, col = "Completed", DIM
        self.T(c, x, y, st, 10, True, col, content=True)
        y += 28

        rows = [("📅", f"{s:%A, %d %B %Y}"),
                ("🕒", f"{s:%H:%M} – {e:%H:%M}  ·  {human(e - s)}")]
        if ev["loc"]:
            rows.append(("📍", ev["loc"]))
        if ev["who"]:
            rows.append(("👤", ev["who"]))
        if ev["guests"]:
            rows.append(("👥", f"{ev['guests']} invited"))
        for icon, text in rows:
            self.T(c, x, y, icon, 10, content=True)
            item = self.T(c, x + 28, y, text, 10, width=tw - 28, content=True)
            y = c.bbox(item)[3] + 10
        y += 4

        y = self.materials_block(c, ev, x, y, tw)

        btns = []
        if ev["meet"]:
            btns.append(("Join meeting", ev["meet"], True, 130))
        if ev.get("url") and ev["url"] != ev["meet"]:
            btns.append(("Open link", ev["url"], not ev["meet"], 100))
        if ev["link"]:
            btns.append(("Open in Google Calendar", ev["link"], False, 170))
        bx = x
        for label, u, prim, bw in btns:
            if bx > x and bx + bw > x + tw:
                bx, y = x, y + 38
            self.button(c, bx, y, bx + bw, y + 30, label, lambda u=u: webbrowser.open(u), self.hits,
                        primary=prim, content=True)
            bx += bw + 8
        if btns:
            y += 46
        if ev["desc"]:
            self.T(c, x, y, "DESCRIPTION", 8, True, DIM, content=True)
            y += 18
            item = self.T(c, x, y, ev["desc"], 10, width=tw, content=True)
            y = c.bbox(item)[3] + 12
        plate = rrect(c, PAD, 2, w - SB_W - PAD + 2, y + 6, 14, fill=PLATE, outline="", tags=("content",))
        c.tag_lower(plate)
        return y + 12


def _log(msg):
    try:
        with open(APP_DIR / "widget.log", "a", encoding="utf-8") as f:
            f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {msg}\n")
    except Exception:
        pass


if __name__ == "__main__":
    import faulthandler
    import traceback
    try:
        faulthandler.enable(open(APP_DIR / "widget.log", "a"))
    except Exception:
        pass
    # only one copy at a time (autostart + manual launches used to pile up)
    _mutex = ctypes.windll.kernel32.CreateMutexW(None, False, "ClassWidgetSingleInstance")
    if ctypes.windll.kernel32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
        _log("another instance is already running - exiting")
        raise SystemExit
    _log("started")
    app = Widget()
    app.report_callback_exception = lambda *a: _log("".join(traceback.format_exception(*a)))
    try:
        app.mainloop()
    except Exception:
        _log(traceback.format_exc())
    _log("exited")
