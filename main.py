"""
Librarian Scanner
==================
A little helper for "Librarian: Tidy Up the Arcane Library!"

It puts a movable, resizable red-bordered box on your screen. Drag that box
over the part of the game showing the list of books, and it automatically
OCRs whatever's inside it and stamps a small tag right next to each book it
recognizes -- showing the section code plus a Left/Right arrow (shelf
letter A = left, B = right, C = left, D = right, and so on) -- updating
live as you pick up, reorder, or drop books. That arrow is the point: with
a stack of mixed books, you can sort the whole stack into a left pile and
a right pile at a glance, without reading section codes one by one.

------------------------------------------------------------------------
SETUP
------------------------------------------------------------------------
1. Install the Tesseract OCR *engine* (this is separate from the python
   package below — pytesseract is just a wrapper around it):
     Windows : https://github.com/UB-Mannheim/tesseract/wiki  (run the installer)
     macOS   : brew install tesseract
     Linux   : sudo apt install tesseract-ocr

   If, after installing on Windows, you get a "tesseract is not installed"
   error, uncomment the line below and point it at tesseract.exe:
       pytesseract.pytesseract.tesseract_cmd = r"C:\\Program Files\\Tesseract-OCR\\tesseract.exe"

2. Install the python dependencies:
     pip install -r requirements.txt

3. Keep books.txt in the same folder as this script. Edit it any time —
   it's just plain "Title - Section" lines, one per book.

4. Run it:
     python main.py

------------------------------------------------------------------------
USE
------------------------------------------------------------------------
- A red box appears on screen. Click+drag its body to move it.
- Click+drag the little solid square in its bottom-right corner to resize it.
- Line the box up over the in-game list of books (10-15 at a time is fine).
- It scans on its own (the "Live" checkbox, on by default) every N seconds
  (the "every __ sec" box, default 0.75s) -- as you pick up, drop, or
  reorder books, a small tag with the section code and a Left/Right arrow
  appears pinned to the right edge of the box, lined up with each
  recognized title. The arrow comes from the shelf letter: A/C/E/... = Left
  (green, ◀), B/D/F/... = Right (blue, ▶).
- The side table is a secondary reference (same info, sortable list form,
  plus its own Side column tinted the same green/blue). It only redraws
  when results actually change, so it won't flicker.
- "Scan now" forces an immediate scan; F9 does the same.
- Untick "Live" to pause auto-scanning (handy if you want to read the
  current results without them changing under you).
- "Hide border" hides just the red border/corner grip -- the tags keep
  showing and updating even with the border hidden.
"""

import os
import re
import tkinter as tk
from tkinter import ttk

import mss
from PIL import Image, ImageOps
import pytesseract

try:
    from rapidfuzz import fuzz, process as rf_process
    HAVE_RAPIDFUZZ = True
except ImportError:
    import difflib
    HAVE_RAPIDFUZZ = False

# If Tesseract isn't on your PATH (common on Windows), set the full path
# to tesseract.exe here. Example:
pytesseract.pytesseract.tesseract_cmd = r"C:\Program Files\Tesseract-OCR\tesseract.exe"

BOOKS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "books.txt")
BORDER = 4      # px, drawn border thickness of the overlay box
GRIP = 16       # px, size of the resize grip (bottom-right corner)
MIN_W, MIN_H = 120, 60


# ------------------------------------------------------------------ data ---

def load_books(path):
    """Parse books.txt into a list of (title, section) tuples."""
    pattern = re.compile(r'^(.*\S)\s*-\s*([0-9][A-Za-z])\s*$')
    books = []
    with open(path, encoding="utf-8") as f:
        for raw_line in f:
            line = raw_line.strip()
            if not line or line.lower().startswith("all books continued"):
                continue
            m = pattern.match(line)
            if m:
                title, section = m.group(1).strip(), m.group(2).upper()
                books.append((title, section))
    return books


def best_match(line, books, score_cutoff=65):
    """Return (title, section, score 0-100) for the closest book, or None."""
    titles = [b[0] for b in books]
    if HAVE_RAPIDFUZZ:
        result = rf_process.extractOne(
            line, titles, scorer=fuzz.WRatio, score_cutoff=score_cutoff
        )
        if not result:
            return None
        _matched_title, score, idx = result
        return books[idx][0], books[idx][1], score
    else:
        matches = difflib.get_close_matches(line, titles, n=1, cutoff=score_cutoff / 100)
        if not matches:
            return None
        idx = titles.index(matches[0])
        return books[idx][0], books[idx][1], 100  # difflib gives no usable score


# --------------------------------------------------------------- side -----

LEFT_COLOR = "#5BA974"   # green
RIGHT_COLOR = "#4E7FCC"  # blue
LEFT_ARROW = "◀"
RIGHT_ARROW = "▶"


def side_for_section(section):
    """A/C/E/... -> Left, B/D/F/... -> Right, based on the shelf letter
    (the trailing letter of the section code, e.g. '3B' -> 'B' -> Right)."""
    letter = section[-1].upper()
    idx = ord(letter) - ord("A")
    return "Left" if idx % 2 == 0 else "Right"


def side_color(side):
    return LEFT_COLOR if side == "Left" else RIGHT_COLOR


def side_arrow(side):
    return LEFT_ARROW if side == "Left" else RIGHT_ARROW


def contrast_text_color(hex_color):
    """Pick black or white text for readability against a given fill color."""
    hex_color = hex_color.lstrip("#")
    r, g, b = int(hex_color[0:2], 16), int(hex_color[2:4], 16), int(hex_color[4:6], 16)
    luminance = (0.299 * r + 0.587 * g + 0.114 * b) / 255
    return "#1a1a1a" if luminance > 0.6 else "#ffffff"


# ------------------------------------------------------------------- OCR ---

OCR_SCALE = 2  # upscale factor applied before OCR, for accuracy


def ocr_region_lines(bbox, scale=OCR_SCALE):
    """bbox: dict(left, top, width, height).

    Returns a list of dicts: {"text", "left", "top", "right", "bottom"}
    where the coordinates are in the *original* (unscaled) pixel space of
    the captured region -- i.e. (0, 0) is the top-left corner of bbox.
    """
    with mss.mss() as sct:
        raw = sct.grab(bbox)
        img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")

    # Light preprocessing helps OCR accuracy on game UI text.
    proc = img.convert("L")
    proc = ImageOps.autocontrast(proc)
    proc = proc.resize((proc.width * scale, proc.height * scale), Image.LANCZOS)

    data = pytesseract.image_to_data(proc, output_type=pytesseract.Output.DICT)

    grouped = {}
    n = len(data["text"])
    for i in range(n):
        word = data["text"][i].strip()
        if not word:
            continue
        key = (data["block_num"][i], data["par_num"][i], data["line_num"][i])
        l, t = data["left"][i], data["top"][i]
        r, b = l + data["width"][i], t + data["height"][i]
        if key not in grouped:
            grouped[key] = {"words": [], "left": l, "top": t, "right": r, "bottom": b}
        g = grouped[key]
        g["words"].append(word)
        g["left"] = min(g["left"], l)
        g["top"] = min(g["top"], t)
        g["right"] = max(g["right"], r)
        g["bottom"] = max(g["bottom"], b)

    lines = []
    for g in grouped.values():
        text = " ".join(g["words"])
        if len(text) < 4:
            continue
        lines.append({
            "text": text,
            "left": g["left"] / scale,
            "top": g["top"] / scale,
            "right": g["right"] / scale,
            "bottom": g["bottom"] / scale,
        })
    return lines


# --------------------------------------------------------------- overlay ---

class Overlay(tk.Toplevel):
    """The draggable / resizable red-bordered capture box."""

    def __init__(self, master, x, y, w, h, on_change):
        super().__init__(master)
        self.on_change = on_change
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.geometry(f"{w}x{h}+{x}+{y}")

        try:
            self.attributes("-transparentcolor", "magenta")
            bg = "magenta"
        except tk.TclError:
            # transparentcolor isn't available on this platform (e.g. some
            # Linux WMs) -- fall back to a faint, semi-transparent box.
            self.attributes("-alpha", 0.35)
            bg = "black"

        self.canvas = tk.Canvas(self, bg=bg, highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)

        self.canvas.bind("<ButtonPress-1>", self._press)
        self.canvas.bind("<B1-Motion>", self._drag)
        self.bind("<Configure>", lambda e: self._draw())

        self._mode = None
        self._start = (0, 0)
        self._start_geom = (x, y, w, h)
        self._chrome_visible = True

        self.after(10, self._draw)

    def _draw(self):
        self.canvas.delete("chrome")
        if not self._chrome_visible:
            return
        w = max(self.winfo_width(), 1)
        h = max(self.winfo_height(), 1)
        self.canvas.create_rectangle(
            BORDER // 2, BORDER // 2, w - BORDER // 2, h - BORDER // 2,
            outline="red", width=BORDER, tags=("chrome",),
        )
        self.canvas.create_rectangle(
            w - GRIP, h - GRIP, w, h, fill="red", outline="", tags=("chrome",)
        )

    def set_chrome_visible(self, visible):
        """Show/hide the red border + grip only -- the color tags stay
        showing even with the border hidden."""
        self._chrome_visible = visible
        self._draw()

    def set_annotations(self, items):
        """items: list of (canvas_y, text, color). Each label is pinned to a
        fixed x position right at the box's right border (so labels line up
        in a column and don't jump left/right depending on matched title
        length), at the given vertical position, with a background tinted
        to that book's Left/Right color. Replaces any previous labels."""
        self.canvas.delete("label")
        w = max(self.winfo_width(), 1)
        anchor_x = w - BORDER - 6
        for cy, text, color in items:
            text_color = contrast_text_color(color)
            txt_id = self.canvas.create_text(
                anchor_x, cy, text=text, anchor="e",
                fill=text_color, font=("Segoe UI", 10, "bold"), tags=("label",),
            )
            bbox = self.canvas.bbox(txt_id)
            if bbox:
                x0, y0, x1, y1 = bbox
                pad = 2
                rect_id = self.canvas.create_rectangle(
                    x0 - pad, y0 - pad, x1 + pad, y1 + pad,
                    fill=color, outline="#333333", width=1, tags=("label",),
                )
                self.canvas.tag_lower(rect_id, txt_id)

    def _press(self, event):
        w, h = self.winfo_width(), self.winfo_height()
        x, y = self.winfo_x(), self.winfo_y()
        self._start = (event.x_root, event.y_root)
        self._start_geom = (x, y, w, h)
        self._mode = "resize" if (event.x > w - GRIP and event.y > h - GRIP) else "move"

    def _drag(self, event):
        dx = event.x_root - self._start[0]
        dy = event.y_root - self._start[1]
        x, y, w, h = self._start_geom
        if self._mode == "move":
            self.geometry(f"+{x + dx}+{y + dy}")
        else:
            nw = max(MIN_W, w + dx)
            nh = max(MIN_H, h + dy)
            self.geometry(f"{nw}x{nh}")
        self.after_idle(self._report)

    def _report(self):
        self.on_change(self.winfo_x(), self.winfo_y(), self.winfo_width(), self.winfo_height())

    def capture_bbox(self):
        """Interior bbox (inset by the border) used for screenshotting,
        so the red border itself never ends up in the captured image."""
        x, y = self.winfo_x(), self.winfo_y()
        w, h = self.winfo_width(), self.winfo_height()
        return {
            "left": x + BORDER,
            "top": y + BORDER,
            "width": max(1, w - 2 * BORDER),
            "height": max(1, h - 2 * BORDER),
        }


# ------------------------------------------------------------------- app ---

class App:
    def __init__(self):
        self.books = load_books(BOOKS_FILE)

        self.root = tk.Tk()
        self.root.title("Librarian Scanner")
        self.root.geometry("440x480+40+40")
        self.root.attributes("-topmost", True)

        self.overlay = Overlay(
            self.root, x=500, y=120, w=420, h=260, on_change=self._on_overlay_change
        )

        self._last_results = None
        self._build_ui()
        self.root.bind("<F9>", lambda e: self.scan())

        self._auto_loop()

    def _on_overlay_change(self, x, y, w, h):
        self.geom_label.config(text=f"Box: x={x}  y={y}  w={w}  h={h}")

    def _build_ui(self):
        frm = ttk.Frame(self.root, padding=10)
        frm.pack(fill="both", expand=True)

        ttk.Label(
            frm,
            text="Drag the red box over the book list (drag the corner to "
                 "resize). Each book gets a tag with its section code and "
                 "a Left/Right arrow (A/C/E.. = Left, B/D/F.. = Right) -- "
                 "pinned to the box's right edge, lined up with each book.",
            wraplength=400, justify="left",
        ).pack(anchor="w")

        self.geom_label = ttk.Label(frm, text="")
        self.geom_label.pack(anchor="w", pady=(4, 8))
        self._on_overlay_change(
            self.overlay.winfo_x(), self.overlay.winfo_y(),
            self.overlay.winfo_width(), self.overlay.winfo_height(),
        )

        btns = ttk.Frame(frm)
        btns.pack(fill="x", pady=(0, 8))

        self.live_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(
            btns, text="Live", variable=self.live_var
        ).pack(side="left")

        ttk.Label(btns, text="every").pack(side="left", padx=(8, 2))
        self.interval_var = tk.DoubleVar(value=0.75)
        ttk.Spinbox(
            btns, from_=0.25, to=5.0, increment=0.25, width=4,
            textvariable=self.interval_var,
        ).pack(side="left")
        ttk.Label(btns, text="sec").pack(side="left", padx=(2, 10))

        ttk.Button(btns, text="Scan now (F9)", command=self.scan).pack(side="left")
        self.hide_btn = ttk.Button(btns, text="Hide border", command=self._toggle_overlay)
        self.hide_btn.pack(side="left", padx=6)

        self.status = ttk.Label(frm, text=f"Loaded {len(self.books)} books from books.txt.")
        self.status.pack(anchor="w", pady=(0, 6))

        cols = ("title", "section", "side", "score")
        self.tree = ttk.Treeview(frm, columns=cols, show="headings", height=16)
        self.tree.heading("title", text="Book")
        self.tree.heading("section", text="Section")
        self.tree.heading("side", text="Side")
        self.tree.heading("score", text="Match%")
        self.tree.column("title", width=250)
        self.tree.column("section", width=60, anchor="center")
        self.tree.column("side", width=70, anchor="center")
        self.tree.column("score", width=60, anchor="center")
        self.tree.pack(fill="both", expand=True)

        # Two Treeview tags -- Left/Right -- tinted to match the overlay
        # arrows, so the side table doubles as a sorting reference.
        self.tree.tag_configure(
            "Left", background=LEFT_COLOR, foreground=contrast_text_color(LEFT_COLOR)
        )
        self.tree.tag_configure(
            "Right", background=RIGHT_COLOR, foreground=contrast_text_color(RIGHT_COLOR)
        )

    def _toggle_overlay(self):
        showing = self.overlay._chrome_visible
        self.overlay.set_chrome_visible(not showing)
        self.hide_btn.config(text="Show border" if showing else "Hide border")

    def scan(self):
        self.root.update_idletasks()
        bbox = self.overlay.capture_bbox()
        line_infos = ocr_region_lines(bbox)

        seen = set()
        results = []
        annotations = []
        for info in line_infos:
            m = best_match(info["text"], self.books)
            if not m or m[0] in seen:
                continue
            seen.add(m[0])
            title, section, score = m
            results.append((title, section, score))

            # info coords are relative to the captured interior; convert to
            # canvas-local y (canvas covers the whole overlay window, and
            # the interior starts BORDER px in from the window edge). The
            # x position is fixed by Overlay.set_annotations (right border).
            cy = BORDER + (info["top"] + info["bottom"]) / 2
            side = side_for_section(section)
            tag_text = f"{section} {side_arrow(side)}"
            annotations.append((cy, tag_text, side_color(side)))

        # Sort by floor, then shelf letter, then title -- easiest reading order.
        results.sort(key=lambda r: (r[1][0], r[1][1:], r[0]))

        self.overlay.set_annotations(annotations)

        # Only touch the table when something actually changed, so it
        # doesn't flicker/reset scroll position on every tick.
        fingerprint = tuple((t, s) for t, s, _ in results)
        if fingerprint != self._last_results:
            self._last_results = fingerprint
            for row in self.tree.get_children():
                self.tree.delete(row)
            for title, section, score in results:
                side = side_for_section(section)
                self.tree.insert(
                    "", "end",
                    values=(title, section, side, f"{score:.0f}"),
                    tags=(side,),
                )

        self.status.config(
            text=f"OCR found {len(line_infos)} line(s), matched {len(results)} book(s)."
        )

    def _auto_loop(self):
        if self.live_var.get():
            try:
                self.scan()
            except Exception as e:
                self.status.config(text=f"Scan error: {e}")
        try:
            interval = max(0.25, float(self.interval_var.get()))
        except (tk.TclError, ValueError):
            interval = 0.75
        self.root.after(int(interval * 1000), self._auto_loop)

    def run(self):
        self.root.mainloop()


if __name__ == "__main__":
    App().run()