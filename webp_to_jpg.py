#!/usr/bin/env python3
"""
Batch WebP -> JPG converter
---------------------------
Drag & drop files/folders, or use the Add buttons. Choose an output folder
and control naming. Runs conversions in a background thread.

Install:   pip install pillow tkinterdnd2
Run:       python webp_to_jpg.py

(tkinterdnd2 is optional; without it the app still works, minus drag & drop.)
"""

import json
import os
import queue
import re
import subprocess
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import colorchooser, filedialog, messagebox, ttk
from tkinter import font as tkfont

from PIL import Image, ImageDraw, ImageOps, ImageTk

try:
    from tkinterdnd2 import DND_FILES, TkinterDnD

    HAS_DND = True
    BaseTk = TkinterDnD.Tk
except ImportError:
    HAS_DND = False
    BaseTk = tk.Tk

INVALID_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def sanitize(name: str) -> str:
    name = INVALID_CHARS.sub("_", name).strip().rstrip(".")
    return name or "image"


def open_folder(path: Path):
    try:
        if sys.platform.startswith("win"):
            os.startfile(path)  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(path)])
        else:
            subprocess.Popen(["xdg-open", str(path)])
    except Exception:
        pass


def convert_image(src: Path, dst: Path, quality: int, bg: tuple):
    """Convert one image to JPEG. Animated WebP -> first frame."""
    with Image.open(src) as im:
        icc = im.info.get("icc_profile")
        im = ImageOps.exif_transpose(im)
        has_alpha = (
            im.mode in ("RGBA", "LA", "PA")
            or "A" in im.getbands()
            or (im.mode == "P" and "transparency" in im.info)
        )
        if has_alpha:
            rgba = im.convert("RGBA")
            flat = Image.new("RGB", rgba.size, bg)
            flat.paste(rgba, mask=rgba.getchannel("A"))
            im = flat
        else:
            im = im.convert("RGB")
        save_kwargs = {"quality": quality, "optimize": True}
        if icc:
            save_kwargs["icc_profile"] = icc
        im.save(dst, "JPEG", **save_kwargs)


CONFIG_PATH = Path.home() / ".webp_to_jpg_config.json"

PALETTES = {
    "light": dict(
        bg="#f0f0f0", fg="#1e1e1e", field="#ffffff", button="#e1e1e1", button_active="#d0d0d0",
        border="#b8b8b8", button_fg="#1e1e1e", select="#3b82c4", select_fg="#ffffff", disabled_fg="#9a9a9a",
        disabled_field="#ebebeb", trough="#d9d9d9", accent="#2a6bb0",
        switch_on="#3b82c4", switch_off="#b0b0b0", knob="#ffffff",
    ),
    "dark": dict(
        bg="#1f2125", fg="#e6e6e6", field="#2b2e33", button="#363a40", button_active="#444950",
        border="#4a4e55", button_fg="#e6e6e6", select="#4a90d9", select_fg="#ffffff", disabled_fg="#777b82",
        disabled_field="#25282c", trough="#2b2e33", accent="#6cb2ff",
        switch_on="#4a90d9", switch_off="#555a61", knob="#f2f2f2",
    ),
    "lcars": dict(
        bg="#000000", fg="#ffcc99", field="#000000", button="#cc99cc", button_active="#e0b4e0",
        border="#9999cc", button_fg="#000000", select="#ff9900", select_fg="#000000",
        disabled_fg="#7a6a50", disabled_field="#0d0d0d", trough="#1a1208", accent="#ff9900",
        switch_on="#ff9900", switch_off="#5a4a6a", knob="#ffcc99",
    ),
}

# --- LCARS design constants -------------------------------------------------
BLACK = "#000000"
ORANGE, PEACH, LAVENDER = "#ff9900", "#ffcc99", "#cc99cc"
PERIWINKLE, SALMON = "#9999cc", "#cc6666"
SW = 150          # width of the sidebar / elbow column
HB = 24           # thickness of the horizontal bars
GAP = 4           # gap between LCARS segments
HEADER_H = 78
FOOTER_H = 52
# ttk button style -> pill colour (all of these get rounded LCARS pill images)
PILL_STYLES = {
    "TButton": ORANGE,
    "Alt.TButton": LAVENDER,
    "Soft.TButton": PEACH,
    "Stop.TButton": SALMON,
}
LCARS_FONTS = ("Antonio", "Swiss 911 Ultra Compressed", "Swiss911 UCm BT", "Bahnschrift SemiCondensed",
               "Roboto Condensed", "Oswald", "Arial Narrow", "Liberation Sans Narrow",
               "DejaVu Sans Condensed", "Helvetica Neue", "Segoe UI", "Helvetica")


def shade(hex_color: str, amount: float) -> str:
    """Lighten (amount > 0) or darken (amount < 0) a #rrggbb colour."""
    r, g, b = (int(hex_color[i:i + 2], 16) for i in (1, 3, 5))
    f = (lambda c: int(c + (255 - c) * amount)) if amount >= 0 else (lambda c: int(c * (1 + amount)))
    return "#%02x%02x%02x" % (f(r), f(g), f(b))


def make_pill(color: str, w: int = 64, h: int = 32, scale: int = 4) -> "ImageTk.PhotoImage":
    """Anti-aliased pill-shaped button image (transparent corners)."""
    big = Image.new("RGBA", (w * scale, h * scale), (0, 0, 0, 0))
    ImageDraw.Draw(big).rounded_rectangle((0, 0, w * scale - 1, h * scale - 1), radius=h * scale // 2, fill=color)
    resample = Image.Resampling.LANCZOS if hasattr(Image, "Resampling") else Image.LANCZOS
    return ImageTk.PhotoImage(big.resize((w, h), resample))


class ToggleSwitch(tk.Canvas):
    """Small iOS-style on/off switch bound to a tk.BooleanVar."""

    W, H = 46, 24

    def __init__(self, master, variable: tk.BooleanVar, **kw):
        super().__init__(master, width=self.W, height=self.H, highlightthickness=0,
                         bd=0, cursor="hand2", **kw)
        self.variable = variable
        self.colors = dict(on="#3b82c4", off="#b0b0b0", knob="#ffffff")
        self.bind("<Button-1>", lambda _e: self.variable.set(not self.variable.get()))
        self.variable.trace_add("write", lambda *_: self.redraw())
        self.redraw()

    def set_colors(self, bg, on, off, knob):
        self.colors = dict(on=on, off=off, knob=knob)
        self.configure(bg=bg)
        self.redraw()

    def redraw(self):
        self.delete("all")
        on = bool(self.variable.get())
        track = self.colors["on"] if on else self.colors["off"]
        knob = self.colors["knob"]
        r = self.H / 2
        self.create_oval(0, 0, self.H, self.H, fill=track, outline=track)
        self.create_oval(self.W - self.H, 0, self.W, self.H, fill=track, outline=track)
        self.create_rectangle(r, 0, self.W - r, self.H, fill=track, outline=track)
        pad = 3
        x0 = self.W - self.H + pad if on else pad
        self.create_oval(x0, pad, x0 + self.H - 2 * pad, self.H - pad, fill=knob, outline=knob)


class App(BaseTk):
    def __init__(self):
        super().__init__()
        self.title("WebP → JPG Batch Converter")
        self.geometry("1100x880")
        self.minsize(1040, 780)

        self.files: list[Path] = []
        self.msg_q: queue.Queue = queue.Queue()
        self.cancel_event = threading.Event()
        self.worker: threading.Thread | None = None
        self.bg_color = (255, 255, 255)

        # --- variables ---
        self.recursive = tk.BooleanVar(value=True)
        self.same_dir = tk.BooleanVar(value=False)
        self.out_dir = tk.StringVar(value=str(Path.home() / "Pictures" / "converted"))
        self.open_after = tk.BooleanVar(value=True)
        self.name_mode = tk.StringVar(value="keep")
        self.pattern = tk.StringVar(value="{name}")
        self.start_num = tk.IntVar(value=1)
        self.pad = tk.IntVar(value=3)
        self.quality = tk.IntVar(value=90)
        self.on_exists = tk.StringVar(value="Auto-rename")
        self.status = tk.StringVar(value="Add some .webp files to begin.")
        self.preview = tk.StringVar()
        cfg = self._load_config()
        self.dark = tk.BooleanVar(value=cfg.get("dark", False))
        self.lcars = tk.BooleanVar(value=cfg.get("lcars", False))
        self.lcars_font = next((f for f in LCARS_FONTS if f in set(tkfont.families(self))), "Helvetica")
        self._default_btn_layout = None
        self._pill_imgs: dict = {}
        self._texts: list = []

        self._build_ui()
        self._collect_texts()
        for v in (self.name_mode, self.pattern, self.start_num, self.pad):
            v.trace_add("write", lambda *_: self._update_preview())
        self.name_mode.trace_add("write", lambda *_: self._toggle_naming())
        self.same_dir.trace_add("write", lambda *_: self._toggle_output())
        self._toggle_naming()
        self._toggle_output()
        self._update_preview()
        self.dark.trace_add("write", lambda *_: self._on_theme_toggle())
        self.lcars.trace_add("write", lambda *_: self._on_theme_toggle())
        self.apply_theme()
        self.after(100, self._poll_queue)

    # ------------------------------------------------------------------ UI
    def _build_ui(self):
        pad = {"padx": 10, "pady": 5}
        self.shell = ttk.Frame(self)
        self.shell.pack(fill="both", expand=True)
        self.shell.columnconfigure(1, weight=1)
        self.shell.rowconfigure(1, weight=1)
        canvas_kw = dict(highlightthickness=0, bd=0, bg=BLACK)
        self.header = tk.Canvas(self.shell, height=HEADER_H, **canvas_kw)
        self.sidebar = tk.Canvas(self.shell, width=SW, **canvas_kw)
        self.footer = tk.Canvas(self.shell, height=FOOTER_H, **canvas_kw)
        self.header.grid(row=0, column=0, columnspan=2, sticky="ew")
        self.sidebar.grid(row=1, column=0, sticky="ns")
        self.footer.grid(row=2, column=0, columnspan=2, sticky="ew")
        self.header.bind("<Configure>", lambda _e: self._draw_header())
        self.sidebar.bind("<Configure>", lambda _e: self._draw_sidebar())
        self.footer.bind("<Configure>", lambda _e: self._draw_footer())
        root = self.content = ttk.Frame(self.shell)
        root.grid(row=1, column=1, sticky="nsew")

        # Top buttons
        bar = ttk.Frame(root)
        bar.pack(fill="x", **pad)
        ttk.Button(bar, text="Add Files…", command=self.add_files).pack(side="left")
        ttk.Button(bar, text="Add Folder…", command=self.add_folder).pack(side="left", padx=5)
        ttk.Checkbutton(bar, text="Include subfolders", variable=self.recursive).pack(side="left", padx=10)
        self.theme_box = ttk.Frame(bar)
        self.theme_box.pack(side="right", padx=(15, 0))
        self.dark_label = ttk.Label(self.theme_box, text="Dark mode")
        self.theme_switch = ToggleSwitch(self.theme_box, self.dark)
        self.lcars_label = ttk.Label(self.theme_box, text="LCARS")
        self.lcars_switch = ToggleSwitch(self.theme_box, self.lcars)
        self.dark_label.grid(row=0, column=0, padx=(0, 6))
        self.theme_switch.grid(row=0, column=1)
        self.lcars_label.grid(row=0, column=2, padx=(16, 6))
        self.lcars_switch.grid(row=0, column=3)
        ttk.Button(bar, text="Clear All", style="Alt.TButton", command=self.clear_all).pack(side="right")
        ttk.Button(bar, text="Remove Selected", style="Alt.TButton", command=self.remove_selected).pack(side="right", padx=5)

        # File list
        list_frame = ttk.LabelFrame(
            root,
            text="Drag & drop .webp files or folders here" if HAS_DND
            else "Files (drag & drop unavailable: pip install tkinterdnd2)",
        )
        list_frame.pack(fill="both", expand=True, **pad)
        cols = ("name", "folder", "status")
        self.tree = ttk.Treeview(list_frame, columns=cols, show="headings", selectmode="extended", height=6)
        self.tree.heading("name", text="File")
        self.tree.heading("folder", text="Folder")
        self.tree.heading("status", text="Status")
        self.tree.column("name", width=260)
        self.tree.column("folder", width=360)
        self.tree.column("status", width=120, anchor="center")
        sb = ttk.Scrollbar(list_frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.tree.bind("<Delete>", lambda e: self.remove_selected())

        if HAS_DND:
            for w in (self.tree, list_frame):
                w.drop_target_register(DND_FILES)
                w.dnd_bind("<<Drop>>", self.on_drop)

        # Output
        out = ttk.LabelFrame(root, text="Output folder")
        out.pack(fill="x", **pad)
        ttk.Checkbutton(out, text="Save next to each original file", variable=self.same_dir).grid(
            row=0, column=0, columnspan=3, sticky="w", padx=8, pady=(6, 0))
        self.out_entry = ttk.Entry(out, textvariable=self.out_dir)
        self.out_entry.grid(row=1, column=0, columnspan=2, sticky="ew", padx=8, pady=6)
        self.out_btn = ttk.Button(out, text="Browse…", style="Soft.TButton", command=self.choose_output)
        self.out_btn.grid(row=1, column=2, padx=8)
        out.columnconfigure(0, weight=1)

        # Naming
        nm = ttk.LabelFrame(root, text="Naming")
        nm.pack(fill="x", **pad)
        ttk.Radiobutton(nm, text="Keep original names", variable=self.name_mode, value="keep").grid(
            row=0, column=0, columnspan=4, sticky="w", padx=8, pady=(6, 0))
        ttk.Radiobutton(nm, text="Custom pattern:", variable=self.name_mode, value="custom").grid(
            row=1, column=0, sticky="w", padx=8, pady=4)
        self.pattern_entry = ttk.Entry(nm, textvariable=self.pattern, width=34)
        self.pattern_entry.grid(row=1, column=1, sticky="w", pady=4)
        ttk.Label(nm, text="{name} = original name, {n} = counter").grid(
            row=1, column=2, columnspan=2, sticky="w", padx=8)
        ttk.Label(nm, text="Counter starts at:").grid(row=2, column=0, sticky="e", padx=8)
        self.start_spin = ttk.Spinbox(nm, from_=0, to=999999, textvariable=self.start_num, width=8)
        self.start_spin.grid(row=2, column=1, sticky="w")
        ttk.Label(nm, text="Digits:").grid(row=2, column=2, sticky="e")
        self.pad_spin = ttk.Spinbox(nm, from_=1, to=8, textvariable=self.pad, width=5)
        self.pad_spin.grid(row=2, column=3, sticky="w", padx=8)
        ttk.Label(nm, textvariable=self.preview, style="Accent.TLabel").grid(
            row=3, column=0, columnspan=4, sticky="w", padx=8, pady=(4, 6))

        # Settings
        st = ttk.LabelFrame(root, text="JPG settings")
        st.pack(fill="x", **pad)
        ttk.Label(st, text="Quality:").grid(row=0, column=0, padx=8, pady=6, sticky="w")
        ttk.Scale(st, from_=1, to=100, variable=self.quality, orient="horizontal",
                  command=lambda v: self.quality.set(int(float(v)))).grid(row=0, column=1, sticky="ew")
        ttk.Label(st, textvariable=self.quality, width=4).grid(row=0, column=2)
        ttk.Label(st, text="Transparent areas:").grid(row=0, column=3, padx=(16, 4))
        self.bg_btn = tk.Button(st, width=3, bg="#ffffff", command=self.pick_bg, relief="groove")
        self.bg_btn.grid(row=0, column=4, padx=(0, 8))
        ttk.Label(st, text="If file exists:").grid(row=1, column=0, padx=8, pady=(0, 6), sticky="w")
        self.exists_combo = ttk.Combobox(st, textvariable=self.on_exists, state="readonly", width=14,
                                         values=["Auto-rename", "Overwrite", "Skip"])
        self.exists_combo.grid(row=1, column=1, sticky="w", pady=(0, 6))
        ttk.Checkbutton(st, text="Open output folder when done", variable=self.open_after).grid(
            row=1, column=3, columnspan=2, sticky="w", padx=8, pady=(0, 6))
        st.columnconfigure(1, weight=1)

        # Bottom
        bot = ttk.Frame(root)
        bot.pack(fill="x", padx=10, pady=(5, 10))
        self.progress = ttk.Progressbar(bot, mode="determinate")
        self.progress.pack(fill="x", pady=(0, 4))
        row = ttk.Frame(bot)
        row.pack(fill="x")
        ttk.Label(row, textvariable=self.status).pack(side="left")
        self.cancel_btn = ttk.Button(row, text="Cancel", style="Stop.TButton", command=self.cancel, state="disabled")
        self.cancel_btn.pack(side="right")
        self.convert_btn = ttk.Button(row, text="Convert", command=self.start)
        self.convert_btn.pack(side="right", padx=5)

    # -------------------------------------------------------------- theme
    @staticmethod
    def _load_config() -> dict:
        try:
            return json.loads(CONFIG_PATH.read_text())
        except Exception:
            return {}

    def _on_theme_toggle(self):
        self.apply_theme()
        try:
            CONFIG_PATH.write_text(json.dumps({"dark": bool(self.dark.get()), "lcars": bool(self.lcars.get())}))
        except OSError:
            pass

    def _collect_texts(self):
        """Remember static widget captions so LCARS mode can show them in capitals."""
        self._texts = []

        def walk(w):
            for ch in w.winfo_children():
                try:
                    keys = ch.keys()
                    if "text" in keys:
                        has_var = "textvariable" in keys and str(ch.cget("textvariable"))
                        txt = str(ch.cget("text"))
                        if txt and not has_var:
                            self._texts.append((ch, txt))
                except tk.TclError:
                    pass
                walk(ch)

        walk(self.shell)

    def _register_pills(self, style):
        """Create rounded pill images + ttk elements for each button colour (once)."""
        for name, col in PILL_STYLES.items():
            imgs = {
                "normal": make_pill(col),
                "active": make_pill(shade(col, 0.25)),
                "pressed": make_pill(shade(col, -0.25)),
                "disabled": make_pill(shade(col, -0.7)),
            }
            self._pill_imgs[name] = imgs  # keep references alive
            style.element_create(
                f"Lcars.{name}.pill", "image", imgs["normal"],
                ("disabled", imgs["disabled"]), ("pressed", imgs["pressed"]), ("active", imgs["active"]),
                border=(16, 16, 16, 16), padding=(14, 3, 14, 3), sticky="nswe")

    def apply_theme(self):
        lcars = bool(self.lcars.get())
        key = "lcars" if lcars else ("dark" if self.dark.get() else "light")
        p = PALETTES[key]
        style = ttk.Style(self)
        style.theme_use("clam")  # clam honours custom colours on every platform
        if self._default_btn_layout is None:
            self._default_btn_layout = style.layout("TButton")
            self._register_pills(style)

        base_font = (self.lcars_font, 11) if lcars else "TkDefaultFont"
        bold_font = (self.lcars_font, 12, "bold") if lcars else "TkDefaultFont"
        head_font = (self.lcars_font, 11, "bold") if lcars else "TkHeadingFont"

        self.configure(bg=p["bg"])
        style.configure(".", background=p["bg"], foreground=p["fg"], fieldbackground=p["field"],
                        bordercolor=p["border"], lightcolor=p["bg"], darkcolor=p["bg"],
                        troughcolor=p["trough"], selectbackground=p["select"],
                        selectforeground=p["select_fg"], insertcolor=p["fg"],
                        focuscolor=p["bg"], font=base_font)
        style.map(".", foreground=[("disabled", p["disabled_fg"])])

        style.configure("TLabelframe", background=p["bg"], bordercolor=p["border"])
        style.configure("TLabelframe.Label", background=p["bg"],
                        foreground=p["accent"] if lcars else p["fg"], font=bold_font if lcars else base_font)
        style.configure("Accent.TLabel", foreground=p["accent"])

        # Buttons: LCARS pills use image elements; other themes use clam's default layout.
        for name in PILL_STYLES:
            if lcars:
                style.layout(name, [(f"Lcars.{name}.pill", {"sticky": "nswe", "children": [
                    ("Button.padding", {"sticky": "nswe", "children": [
                        ("Button.label", {"sticky": "nswe"})]})]})])
                style.configure(name, background=p["bg"], foreground="#000000", padding=(2, 0), font=bold_font)
            else:
                style.layout(name, self._default_btn_layout)
                style.configure(name, background=p["button"], foreground=p["button_fg"],
                                bordercolor=p["border"], padding=(10, 4), font=base_font)
            style.map(name,
                      background=[] if lcars else [("disabled", p["disabled_field"]),
                                                   ("pressed", p["button_active"]),
                                                   ("active", p["button_active"])],
                      foreground=[("disabled", p["disabled_fg"])])

        for w in ("TCheckbutton", "TRadiobutton"):
            style.configure(w, background=p["bg"], foreground=p["fg"],
                            indicatorbackground=p["field"], indicatorforeground=p["fg"])
            style.map(w,
                      background=[("active", p["bg"])],
                      foreground=[("disabled", p["disabled_fg"])],
                      indicatorbackground=[("selected", p["select"]), ("disabled", p["disabled_field"])],
                      indicatorforeground=[("selected", p["select_fg"])])

        for w in ("TEntry", "TSpinbox", "TCombobox"):
            style.configure(w, fieldbackground=p["field"], foreground=p["fg"],
                            insertcolor=p["fg"], bordercolor=p["border"])
            style.map(w,
                      fieldbackground=[("disabled", p["disabled_field"]), ("readonly", p["field"])],
                      foreground=[("disabled", p["disabled_fg"])])
        style.configure("TSpinbox", arrowcolor=p["button_fg"], background=p["button"])
        style.configure("TCombobox", arrowcolor=p["button_fg"], background=p["button"])
        style.map("TCombobox", selectbackground=[("readonly", p["field"])],
                  selectforeground=[("readonly", p["fg"])])

        style.configure("Treeview", background=p["field"], fieldbackground=p["field"],
                        foreground=p["fg"], bordercolor=p["border"], rowheight=24, font=base_font)
        style.map("Treeview", background=[("selected", p["select"])],
                  foreground=[("selected", p["select_fg"])])
        style.configure("Treeview.Heading", background=p["button"], foreground=p["button_fg"],
                        bordercolor=p["border"], relief="flat", font=head_font)
        style.map("Treeview.Heading", background=[("active", p["button_active"])])

        style.configure("TScale", background=p["button"], troughcolor=p["trough"], bordercolor=p["border"])
        style.configure("Horizontal.TProgressbar", background=p["select"], troughcolor=p["trough"],
                        bordercolor=p["border"], lightcolor=p["select"], darkcolor=p["select"])
        style.configure("Vertical.TScrollbar", background=p["button"], troughcolor=p["trough"],
                        bordercolor=p["border"], arrowcolor=p["button_fg"])
        style.map("Vertical.TScrollbar", background=[("active", p["button_active"])])

        # Pieces ttk styles can't reach
        for sw in (self.theme_switch, self.lcars_switch):
            sw.set_colors(p["bg"], p["switch_on"], p["switch_off"], p["knob"])
        self.bg_btn.configure(highlightbackground=p["bg"], activebackground="#%02x%02x%02x" % self.bg_color)
        try:  # combobox dropdown list is a plain tk Listbox
            popdown = self.tk.eval(f"ttk::combobox::PopdownWindow {self.exists_combo}")
            self.tk.call(f"{popdown}.f.l", "configure", "-background", p["field"],
                         "-foreground", p["fg"], "-selectbackground", p["select"],
                         "-selectforeground", p["select_fg"], "-font", base_font)
        except tk.TclError:
            pass

        # Captions in capitals for LCARS
        for w, original in self._texts:
            try:
                w.configure(text=original.upper() if lcars else original)
            except tk.TclError:
                pass

        # Show / hide the LCARS frame (header, sidebar, footer) and the dark-mode switch
        if lcars:
            for c in (self.header, self.sidebar, self.footer):
                c.grid()
            self.content.grid_configure(row=1, column=1, columnspan=1)
            self.dark_label.grid_remove()
            self.theme_switch.grid_remove()
            self.after_idle(self._draw_lcars)
        else:
            for c in (self.header, self.sidebar, self.footer):
                c.grid_remove()
            self.content.grid_configure(row=1, column=0, columnspan=2)
            self.dark_label.grid()
            self.theme_switch.grid()

        self._apply_titlebar(key != "light")

    # ----------------------------------------------------- LCARS drawing
    def _draw_lcars(self):
        self._draw_header()
        self._draw_sidebar()
        self._draw_footer()

    @staticmethod
    def _bar(c, x0, y0, x1, y1, color, round_right=False):
        """Horizontal bar segment, optionally with a rounded right end."""
        if round_right:
            h = y1 - y0
            c.create_rectangle(x0, y0, x1 - h / 2, y1, fill=color, outline=color)
            c.create_oval(x1 - h, y0, x1, y1, fill=color, outline=color)
        else:
            c.create_rectangle(x0, y0, x1, y1, fill=color, outline=color)

    def _segments(self, c, y0, y1, W, spec):
        """Lay out coloured segments from the elbow to the right edge."""
        x = SW
        span = W - SW - 10
        for i, (frac, color) in enumerate(spec):
            x1 = x + frac * span
            last = i == len(spec) - 1
            self._bar(c, x, y0, W - 10 if last else x1, y1, color, round_right=last)
            x = x1 + GAP

    def _draw_header(self):
        c, W, H = self.header, self.header.winfo_width(), HEADER_H
        if not self.lcars.get() or W < SW + 160:
            return
        c.delete("all")
        R, r = 44, 20
        c.create_rectangle(0, 0, SW, H, fill=ORANGE, outline=ORANGE)                      # elbow column
        c.create_rectangle(0, 0, R, R, fill=BLACK, outline=BLACK)                         # round outer corner
        c.create_arc(0, 0, 2 * R, 2 * R, start=90, extent=90, fill=ORANGE, outline=ORANGE, style="pieslice")
        self._segments(c, 0, HB, W, [(0.46, ORANGE), (0.14, PEACH), (0.10, LAVENDER), (0.30, SALMON)])
        c.create_rectangle(SW, HB, SW + r, HB + r, fill=ORANGE, outline=ORANGE)           # concave inner corner
        c.create_oval(SW, HB, SW + 2 * r, HB + 2 * r, fill=BLACK, outline=BLACK)
        c.create_text(W - 16, HB + (H - HB) // 2 + 2, text="WEBP TO JPG CONVERTER", anchor="e",
                      fill=PEACH, font=(self.lcars_font, 24, "bold"))
        c.create_text(SW - 12, H - 6, text="47-1701", anchor="se", fill=BLACK,
                      font=(self.lcars_font, 18, "bold"))

    def _draw_sidebar(self):
        c, H = self.sidebar, self.sidebar.winfo_height()
        if not self.lcars.get() or H < 120:
            return
        c.delete("all")
        fixed = [(46, ORANGE, f"QUEUE {len(self.files):03d}"), (30, PEACH, "WEBP"), (30, LAVENDER, "JPG")]
        tail = [(40, SALMON, "READY")]
        used = sum(h for h, _, _ in fixed + tail)
        flex = max(12, H - GAP * (len(fixed) + len(tail) + 2) - used)
        blocks = fixed + [(flex, PERIWINKLE, "")] + tail
        y = GAP
        for h, color, label in blocks:
            c.create_rectangle(0, y, SW, y + h, fill=color, outline=color)
            if label:
                c.create_text(SW - 10, y + h - 5, text=label, anchor="se", fill=BLACK,
                              font=(self.lcars_font, 16, "bold"))
            y += h + GAP

    def _draw_footer(self):
        c, W, H = self.footer, self.footer.winfo_width(), FOOTER_H
        if not self.lcars.get() or W < SW + 160:
            return
        c.delete("all")
        R, r = 44, 20
        c.create_rectangle(0, 0, SW, H, fill=LAVENDER, outline=LAVENDER)
        c.create_rectangle(0, H - R, R, H, fill=BLACK, outline=BLACK)
        c.create_arc(0, H - 2 * R, 2 * R, H, start=180, extent=90, fill=LAVENDER, outline=LAVENDER, style="pieslice")
        self._segments(c, H - HB, H, W, [(0.30, LAVENDER), (0.12, PEACH), (0.18, ORANGE), (0.40, PERIWINKLE)])
        c.create_rectangle(SW, H - HB - r, SW + r, H - HB, fill=LAVENDER, outline=LAVENDER)
        c.create_oval(SW, H - HB - 2 * r, SW + 2 * r, H - HB, fill=BLACK, outline=BLACK)

    def _apply_titlebar(self, dark: bool):
        """Dark title bar on Windows 10/11 (no-op elsewhere)."""
        if not sys.platform.startswith("win"):
            return
        try:
            import ctypes

            self.update_idletasks()
            hwnd = ctypes.windll.user32.GetParent(self.winfo_id())
            value = ctypes.c_int(1 if dark else 0)
            for attr in (20, 19):  # DWMWA_USE_IMMERSIVE_DARK_MODE (new / old id)
                ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(value), ctypes.sizeof(value))
        except Exception:
            pass

    # ------------------------------------------------------------ toggles
    def _toggle_naming(self):
        state = "normal" if self.name_mode.get() == "custom" else "disabled"
        for w in (self.pattern_entry, self.start_spin, self.pad_spin):
            w.configure(state=state)

    def _toggle_output(self):
        state = "disabled" if self.same_dir.get() else "normal"
        self.out_entry.configure(state=state)
        self.out_btn.configure(state=state)

    def _safe_int(self, var, default):
        try:
            return int(var.get())
        except (tk.TclError, ValueError):
            return default

    def build_name(self, stem: str, index: int) -> str:
        if self.name_mode.get() == "keep":
            return sanitize(stem)
        n = str(self._safe_int(self.start_num, 1) + index).zfill(max(1, self._safe_int(self.pad, 3)))
        result = self.pattern.get().replace("{name}", stem).replace("{n}", n)
        return sanitize(result)

    def _update_preview(self):
        stem = self.files[0].stem if self.files else "photo"
        self.preview.set(f"Preview: {stem}.webp  →  {self.build_name(stem, 0)}.jpg")
        if hasattr(self, "sidebar") and self.lcars.get():
            self._draw_sidebar()

    # ------------------------------------------------------------- adding
    def gather(self, paths):
        found, skipped = [], 0
        for p in map(Path, paths):
            if p.is_dir():
                it = p.rglob("*") if self.recursive.get() else p.glob("*")
                for f in sorted(it):
                    if f.is_file() and f.suffix.lower() == ".webp":
                        found.append(f)
            elif p.is_file() and p.suffix.lower() == ".webp":
                found.append(p)
            else:
                skipped += 1
        return found, skipped

    def add_paths(self, paths):
        found, skipped = self.gather(paths)
        existing = set(self.files)
        added = 0
        for f in found:
            if f in existing:
                continue
            existing.add(f)
            self.files.append(f)
            self.tree.insert("", "end", iid=str(f), values=(f.name, str(f.parent), "Queued"))
            added += 1
        msg = f"Added {added} file(s). Total: {len(self.files)}."
        if skipped:
            msg += f" Ignored {skipped} non-WebP item(s)."
        self.status.set(msg)
        self._update_preview()

    def on_drop(self, event):
        self.add_paths(self.tk.splitlist(event.data))

    def add_files(self):
        paths = filedialog.askopenfilenames(
            title="Select WebP images", filetypes=[("WebP images", "*.webp"), ("All files", "*.*")])
        if paths:
            self.add_paths(paths)

    def add_folder(self):
        folder = filedialog.askdirectory(title="Select a folder containing WebP images")
        if folder:
            self.add_paths([folder])

    def remove_selected(self):
        if self.worker and self.worker.is_alive():
            return
        for iid in self.tree.selection():
            self.tree.delete(iid)
            try:
                self.files.remove(Path(iid))
            except ValueError:
                pass
        self.status.set(f"{len(self.files)} file(s) in list.")
        self._update_preview()

    def clear_all(self):
        if self.worker and self.worker.is_alive():
            return
        self.tree.delete(*self.tree.get_children())
        self.files.clear()
        self.progress["value"] = 0
        self.status.set("List cleared.")
        self._update_preview()

    def choose_output(self):
        d = filedialog.askdirectory(title="Choose output folder", initialdir=self.out_dir.get() or None)
        if d:
            self.out_dir.set(d)

    def pick_bg(self):
        c = colorchooser.askcolor(color="#%02x%02x%02x" % self.bg_color, title="Background for transparency")
        if c and c[0]:
            self.bg_color = tuple(int(x) for x in c[0])
            self.bg_btn.configure(bg=c[1])

    # --------------------------------------------------------- conversion
    def start(self):
        if not self.files:
            messagebox.showinfo("Nothing to convert", "Add some WebP files first.")
            return
        same = self.same_dir.get()
        out_dir = None
        if not same:
            text = self.out_dir.get().strip()
            if not text:
                messagebox.showwarning("Output folder", "Please choose an output folder.")
                return
            out_dir = Path(text)
            try:
                out_dir.mkdir(parents=True, exist_ok=True)
            except OSError as e:
                messagebox.showerror("Output folder", f"Cannot create folder:\n{e}")
                return

        for iid in self.tree.get_children():
            self.tree.set(iid, "status", "Queued")
        jobs = [(i, f) for i, f in enumerate(self.files)]
        settings = dict(
            out_dir=out_dir,
            quality=int(self.quality.get()),
            bg=self.bg_color,
            on_exists=self.on_exists.get(),
            # snapshot naming so edits mid-run don't matter
            names={f: self.build_name(f.stem, i) for i, f in jobs},
        )
        self.cancel_event.clear()
        self.progress.configure(maximum=len(jobs), value=0)
        self.convert_btn.configure(state="disabled")
        self.cancel_btn.configure(state="normal")
        self.status.set("Converting…")
        self.worker = threading.Thread(target=self._run, args=(jobs, settings), daemon=True)
        self.worker.start()

    def cancel(self):
        self.cancel_event.set()
        self.status.set("Cancelling…")

    def _run(self, jobs, s):
        ok = fail = skipped = 0
        used: set[Path] = set()  # outputs created during this run
        for done, (_, src) in enumerate(jobs, start=1):
            if self.cancel_event.is_set():
                break
            iid = str(src)
            try:
                folder = s["out_dir"] or src.parent
                dst = folder / f"{s['names'][src]}.jpg"
                mode = s["on_exists"]
                clash = dst.exists() or dst in used
                if clash and mode == "Skip":
                    self.msg_q.put(("row", iid, "Skipped"))
                    skipped += 1
                else:
                    if dst in used or (clash and mode == "Auto-rename"):
                        dst = self._unique(dst, used)  # never clobber our own output
                    self.msg_q.put(("row", iid, "Working…"))
                    convert_image(src, dst, s["quality"], s["bg"])
                    used.add(dst)
                    ok += 1
                    self.msg_q.put(("row", iid, "✔ Done"))
            except Exception as e:  # noqa: BLE001
                fail += 1
                self.msg_q.put(("row", iid, "✖ Failed"))
                self.msg_q.put(("error", f"{src.name}: {e}"))
            self.msg_q.put(("progress", done))
        self.msg_q.put(("done", ok, fail, skipped, s["out_dir"]))

    @staticmethod
    def _unique(path: Path, used: set) -> Path:
        if not path.exists() and path not in used:
            return path
        i = 1
        while True:
            cand = path.with_name(f"{path.stem}_{i}{path.suffix}")
            if not cand.exists() and cand not in used:
                return cand
            i += 1

    def _poll_queue(self):
        errors = []
        try:
            while True:
                msg = self.msg_q.get_nowait()
                kind = msg[0]
                if kind == "row":
                    if self.tree.exists(msg[1]):
                        self.tree.set(msg[1], "status", msg[2])
                elif kind == "progress":
                    self.progress["value"] = msg[1]
                    self.status.set(f"Converting… {msg[1]}/{len(self.files)}")
                elif kind == "error":
                    errors.append(msg[1])
                elif kind == "done":
                    _, ok, fail, skipped, out_dir = msg
                    cancelled = self.cancel_event.is_set()
                    self.status.set(
                        f"{'Cancelled. ' if cancelled else 'Finished. '}"
                        f"{ok} converted, {fail} failed, {skipped} skipped.")
                    self.convert_btn.configure(state="normal")
                    self.cancel_btn.configure(state="disabled")
                    if self.open_after.get() and out_dir and ok and not cancelled:
                        open_folder(out_dir)
        except queue.Empty:
            pass
        if errors:
            print("\n".join(errors), file=sys.stderr)
        self.after(100, self._poll_queue)


if __name__ == "__main__":
    App().mainloop()
