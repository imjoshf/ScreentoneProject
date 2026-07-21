from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from PIL import Image, ImageTk

try:
    from tkinterdnd2 import DND_FILES, TkinterDnD  # type: ignore[import-not-found]
except ImportError:
    DND_FILES = None
    TkinterDnD = None


def _tk_hidden_owner() -> tk.Tk:
    """
    Tk master for dialogs. On Windows, a withdrawn() root often breaks modal
    Toplevels and native file dialogs (process hangs with no visible UI).
    """
    r = tk.Tk()
    r.title("Screentone")
    r.resizable(False, False)
    r.overrideredirect(True)
    sw = r.winfo_screenwidth()
    sh = r.winfo_screenheight()
    r.geometry(f"1x1+{sw + 500}+{sh + 500}")
    r.update_idletasks()
    return r


def _tk_window_owner() -> tk.Tk:
    if TkinterDnD is not None:
        root = TkinterDnD.Tk()
    else:
        root = tk.Tk()
    root.title("Screentone")
    return root


def _error_log_path() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent / "screentone_error.log"
    return Path(__file__).resolve().parent / "screentone_error.log"


def _is_frozen_exe() -> bool:
    return bool(getattr(sys, "frozen", False))


def _notify_gui_done_saved(output_paths: list[Path]) -> None:
    """Windowed exe has no console; confirm where files were written."""
    if not _is_frozen_exe() or not output_paths:
        return
    if len(output_paths) == 1:
        p = output_paths[0]
        msg = (
            f"Saved screentone image to:\n{p}\n\n"
            "Files are saved where you chose in the save/folder dialog, "
            "not automatically next to Screentone.exe."
        )
    else:
        folder = output_paths[0].parent
        names = "\n".join(f"• {p.name}" for p in output_paths[:15])
        extra = ""
        if len(output_paths) > 15:
            extra = f"\n… and {len(output_paths) - 15} more"
        msg = (
            f"Saved {len(output_paths)} images to:\n{folder}\n\n{names}{extra}\n\n"
            "The folder above is what you picked—not necessarily the same folder as the .exe."
        )
    r = _tk_hidden_owner()
    try:
        messagebox.showinfo("Screentone", msg, parent=r)
    finally:
        r.destroy()


def _report_fatal(exc: BaseException) -> None:
    import traceback

    text = traceback.format_exc()
    log_path = _error_log_path()
    try:
        log_path.write_text(text, encoding="utf-8")
    except OSError:
        pass
    msg = (
        f"{type(exc).__name__}: {exc}\n\n"
        f"Full details were saved to:\n{log_path}"
    )
    try:
        r = _tk_hidden_owner()
        try:
            messagebox.showerror("Screentone", msg, parent=r)
        finally:
            r.destroy()
    except Exception:
        try:
            import ctypes

            ctypes.windll.user32.MessageBoxW(0, msg[:1023], "Screentone error", 0x10)
        except Exception:
            pass


def build_screentone(
    gray_img: Image.Image,
    cell_size: int,
    min_dot_scale: float = 0.0,
    max_dot_scale: float = 1.0,
    darkness_gamma: float = 0.85,
) -> Image.Image:
    """
    Convert a grayscale image (0=black, 255=white) to screentone dots.

    The image is split into square cells. Each cell's average darkness controls
    the radius of one centered black dot.
    """
    if cell_size < 2:
        raise ValueError("cell_size must be >= 2")
    if not (0.0 <= min_dot_scale <= max_dot_scale <= 1.0):
        raise ValueError("dot scales must satisfy 0.0 <= min <= max <= 1.0")
    if darkness_gamma <= 0.0:
        raise ValueError("darkness_gamma must be > 0.0")

    if gray_img.mode != "L":
        raise ValueError("gray_img must be in mode 'L'")

    w, h = gray_img.size
    pad_h = (cell_size - (h % cell_size)) % cell_size
    pad_w = (cell_size - (w % cell_size)) % cell_size
    ph = h + pad_h
    pw = w + pad_w

    # Edge-pad by extending border pixels.
    padded = Image.new("L", (pw, ph), color=255)
    padded.paste(gray_img, (0, 0))
    if pad_w:
        right_edge = gray_img.crop((w - 1, 0, w, h)).resize((pad_w, h))
        padded.paste(right_edge, (w, 0))
    if pad_h:
        bottom_edge = padded.crop((0, h - 1, pw, h)).resize((pw, pad_h))
        padded.paste(bottom_edge, (0, h))

    out = Image.new("L", (pw, ph), color=255)
    padded_px = padded.load()
    out_px = out.load()

    center = (cell_size - 1) / 2.0
    cell_area = float(cell_size * cell_size)

    # Allow darkest tones to reach full black by extending radius to corners.
    cell_corner_radius = math.hypot(center, center)
    max_radius = cell_corner_radius * max_dot_scale
    min_radius = max_radius * min_dot_scale

    for y in range(0, ph, cell_size):
        for x in range(0, pw, cell_size):
            total = 0
            for yy in range(y, y + cell_size):
                for xx in range(x, x + cell_size):
                    total += padded_px[xx, yy]
            avg_gray = total / float(cell_size * cell_size)

            # Darkness: white->0, black->1
            darkness = 1.0 - (avg_gray / 255.0)
            # Gamma < 1.0 deepens dark/mid tones and gives a smoother ramp.
            darkness = darkness**darkness_gamma

            # Match circle area to desired tone coverage as closely as possible.
            target_coverage = darkness * cell_area
            radius = math.sqrt(target_coverage / math.pi)
            radius = max(min_radius, min(radius, max_radius))
            if radius <= 0:
                continue

            inner = max(0.0, radius - 0.5)
            outer = radius + 0.5
            for yy in range(cell_size):
                for xx in range(cell_size):
                    dx = xx - center
                    dy = yy - center
                    dist = math.hypot(dx, dy)
                    if dist <= inner:
                        out_px[x + xx, y + yy] = 0
                    elif dist < outer:
                        # Subpixel soft edge reduces hard banding between tones.
                        edge_mix = (dist - inner) / (outer - inner)
                        value = int(round(edge_mix * 255.0))
                        if value < out_px[x + xx, y + yy]:
                            out_px[x + xx, y + yy] = value

    return out.crop((0, 0, w, h))


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Convert grayscale images into screentone dot images."
    )
    parser.add_argument(
        "input",
        type=Path,
        nargs="?",
        help="Input image path (optional; opens file picker if omitted)",
    )
    parser.add_argument(
        "output",
        type=Path,
        nargs="?",
        help="Output image path (optional; opens save dialog if omitted)",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        help="Output directory for batch conversion",
    )
    parser.add_argument(
        "--cell-size",
        type=int,
        default=8,
        help="Size of each screentone cell in pixels (default: 8)",
    )
    parser.add_argument(
        "--min-dot-scale",
        type=float,
        default=0.0,
        help="Minimum dot radius as fraction of max radius (default: 0.0)",
    )
    parser.add_argument(
        "--max-dot-scale",
        type=float,
        default=1.0,
        help="Maximum dot radius as fraction of max radius (default: 1.0)",
    )
    parser.add_argument(
        "--invert",
        action="store_true",
        help="Invert input brightness before conversion",
    )
    parser.add_argument(
        "--darkness-gamma",
        type=float,
        default=0.85,
        help=(
            "Tone curve for darkness mapping (>0). "
            "Lower than 1.0 deepens shadows (default: 0.85)"
        ),
    )
    return parser.parse_args()


def show_settings_dialog(parent: tk.Misc, args: argparse.Namespace) -> bool:
    """
    Modal dialog to adjust conversion options. Updates args in place.
    Returns True if OK, False if cancelled.
    """
    ok_clicked = False

    win = tk.Toplevel(parent)
    win.title("Screentone settings")
    win.resizable(False, False)
    win.transient(parent)

    cell_var = tk.IntVar(value=args.cell_size)
    min_var = tk.StringVar(value=str(args.min_dot_scale))
    max_var = tk.StringVar(value=str(args.max_dot_scale))
    gamma_var = tk.StringVar(value=str(args.darkness_gamma))
    invert_var = tk.BooleanVar(value=args.invert)

    main = ttk.Frame(win, padding=12)
    main.grid(row=0, column=0, sticky="nsew")

    ttk.Label(main, text="Cell size (pixels)").grid(row=0, column=0, sticky="w", pady=(0, 2))
    ttk.Spinbox(main, from_=2, to=128, textvariable=cell_var, width=8).grid(
        row=0, column=1, sticky="w", pady=(0, 2)
    )
    ttk.Label(
        main,
        text="Larger = bigger dots / coarser screen.",
        font=("TkDefaultFont", 8),
        foreground="gray",
    ).grid(row=1, column=0, columnspan=2, sticky="w")

    ttk.Label(main, text="Min dot scale (0–1)").grid(row=2, column=0, sticky="w", pady=(8, 2))
    ttk.Entry(main, textvariable=min_var, width=10).grid(row=2, column=1, sticky="w", pady=(8, 2))

    ttk.Label(main, text="Max dot scale (0–1)").grid(row=3, column=0, sticky="w", pady=(0, 2))
    ttk.Entry(main, textvariable=max_var, width=10).grid(row=3, column=1, sticky="w", pady=(0, 2))

    ttk.Label(main, text="Darkness gamma (>0)").grid(row=4, column=0, sticky="w", pady=(0, 2))
    ttk.Entry(main, textvariable=gamma_var, width=10).grid(row=4, column=1, sticky="w", pady=(0, 2))
    ttk.Label(
        main,
        text="Lower deepens shadows; 1.0 is linear.",
        font=("TkDefaultFont", 8),
        foreground="gray",
    ).grid(row=5, column=0, columnspan=2, sticky="w")

    ttk.Checkbutton(main, text="Invert brightness before conversion", variable=invert_var).grid(
        row=6, column=0, columnspan=2, sticky="w", pady=(8, 0)
    )

    btn_row = ttk.Frame(main)
    btn_row.grid(row=7, column=0, columnspan=2, pady=(16, 0), sticky="e")

    def on_ok() -> None:
        nonlocal ok_clicked
        try:
            c = int(cell_var.get())
            mn = float(min_var.get().strip())
            mx = float(max_var.get().strip())
            g = float(gamma_var.get().strip())
        except ValueError:
            messagebox.showerror(
                "Invalid value",
                "Please enter valid numbers for all fields.",
                parent=win,
            )
            return
        if c < 2:
            messagebox.showerror(
                "Invalid value",
                "Cell size must be at least 2.",
                parent=win,
            )
            return
        if not (0.0 <= mn <= mx <= 1.0):
            messagebox.showerror(
                "Invalid value",
                "Dot scales must satisfy 0.0 ≤ min ≤ max ≤ 1.0.",
                parent=win,
            )
            return
        if g <= 0.0:
            messagebox.showerror(
                "Invalid value",
                "Darkness gamma must be greater than 0.",
                parent=win,
            )
            return
        args.cell_size = c
        args.min_dot_scale = mn
        args.max_dot_scale = mx
        args.darkness_gamma = g
        args.invert = invert_var.get()
        ok_clicked = True
        win.destroy()

    def on_cancel() -> None:
        win.destroy()

    ttk.Button(btn_row, text="Cancel", command=on_cancel).pack(side="right", padx=(8, 0))
    ttk.Button(btn_row, text="OK", command=on_ok).pack(side="right")
    win.protocol("WM_DELETE_WINDOW", on_cancel)

    win.update_idletasks()
    try:
        win.wait_visibility()
    except tk.TclError:
        pass
    win.grab_set()
    try:
        win.attributes("-topmost", True)
    except tk.TclError:
        pass
    win.lift()
    win.focus_force()
    parent.update()

    parent.wait_window(win)
    return ok_clicked


def choose_input_output_paths(
    master: tk.Misc,
) -> tuple[list[Path], Path | None, Path | None]:
    input_paths = filedialog.askopenfilenames(
        parent=master,
        title="Select one or more input images",
        filetypes=[
            ("Image files", "*.png *.jpg *.jpeg *.bmp *.gif *.tif *.tiff *.webp"),
            ("All files", "*.*"),
        ],
    )
    if not input_paths:
        raise SystemExit("No input files selected.")

    selected_inputs = [Path(p) for p in input_paths]
    if len(selected_inputs) == 1:
        input_suffix = selected_inputs[0].suffix.lower() or ".png"
        output_path = filedialog.asksaveasfilename(
            parent=master,
            title="Save screentone image as",
            defaultextension=input_suffix,
            initialfile=f"{selected_inputs[0].stem}_screentone{input_suffix}",
            filetypes=[
                ("PNG image", "*.png"),
                ("JPEG image", "*.jpg *.jpeg"),
                ("BMP image", "*.bmp"),
                ("TIFF image", "*.tif *.tiff"),
                ("WebP image", "*.webp"),
                ("All files", "*.*"),
            ],
        )
        if not output_path:
            raise SystemExit("No output file selected.")
        return selected_inputs, Path(output_path), None

    output_dir = filedialog.askdirectory(
        parent=master,
        title="Select output folder for batch conversion",
        mustexist=True,
    )
    if not output_dir:
        raise SystemExit("No output folder selected.")
    return selected_inputs, None, Path(output_dir)


def convert_one_file(args: argparse.Namespace, input_path: Path, output_path: Path) -> None:
    if not input_path.exists():
        raise FileNotFoundError(f"Input file not found: {input_path}")

    with Image.open(input_path) as src:
        has_alpha = ("A" in src.getbands()) or ("transparency" in src.info)
        rgba = src.convert("RGBA") if has_alpha else None
        img = (rgba if rgba is not None else src).convert("L")
    if args.invert:
        img = Image.eval(img, lambda p: 255 - p)

    tone = build_screentone(
        gray_img=img,
        cell_size=args.cell_size,
        min_dot_scale=args.min_dot_scale,
        max_dot_scale=args.max_dot_scale,
        darkness_gamma=args.darkness_gamma,
    )

    out_image: Image.Image = tone
    if rgba is not None:
        alpha = rgba.getchannel("A")
        out_image = Image.merge("LA", (tone, alpha))

    if rgba is not None and output_path.suffix.lower() in {".jpg", ".jpeg"}:
        raise ValueError(
            "JPEG does not support transparency. Choose PNG/WebP/TIFF to preserve alpha."
        )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    out_image.save(output_path)
    print(f"Saved screentone image to: {output_path}")


def _parse_drop_files(raw: str) -> list[Path]:
    paths: list[Path] = []
    i = 0
    while i < len(raw):
        if raw[i].isspace():
            i += 1
            continue
        if raw[i] == "{":
            j = raw.find("}", i + 1)
            if j == -1:
                part = raw[i + 1 :]
                i = len(raw)
            else:
                part = raw[i + 1 : j]
                i = j + 1
        else:
            j = i
            while j < len(raw) and not raw[j].isspace():
                j += 1
            part = raw[i:j]
            i = j
        part = part.strip().strip('"')
        if part:
            p = Path(part)
            if p.exists():
                paths.append(p)
    return paths


class ScreentoneWindow:
    def __init__(self, root: tk.Tk, args: argparse.Namespace) -> None:
        self.root = root
        self.args = args
        self.input_path: Path | None = None
        self.source_luma: Image.Image | None = None
        self.source_rgba: Image.Image | None = None
        self.preview_photo: ImageTk.PhotoImage | None = None
        self.preview_job: str | None = None

        self.cell_var = tk.IntVar(value=args.cell_size)
        self.min_var = tk.DoubleVar(value=args.min_dot_scale)
        self.max_var = tk.DoubleVar(value=args.max_dot_scale)
        self.gamma_var = tk.DoubleVar(value=args.darkness_gamma)
        self.invert_var = tk.BooleanVar(value=args.invert)
        self.status_var = tk.StringVar(
            value="Drop an image here or click Open Image."
        )

        self._build_ui()
        self._update_drop_support_message()

    def _build_ui(self) -> None:
        self.root.geometry("1200x780")
        self.root.minsize(980, 620)
        self.root.columnconfigure(1, weight=1)
        self.root.rowconfigure(0, weight=1)

        controls = ttk.Frame(self.root, padding=12)
        controls.grid(row=0, column=0, sticky="ns")

        ttk.Button(controls, text="Open Image", command=self.open_image).grid(
            row=0, column=0, sticky="ew"
        )
        ttk.Button(controls, text="Export", command=self.export_image).grid(
            row=1, column=0, sticky="ew", pady=(8, 12)
        )

        ttk.Label(controls, text="Cell size").grid(row=2, column=0, sticky="w")
        cell_spin = ttk.Spinbox(
            controls,
            from_=2,
            to=128,
            textvariable=self.cell_var,
            width=10,
            command=self.request_preview_update,
        )
        cell_spin.grid(row=3, column=0, sticky="ew", pady=(0, 10))
        cell_spin.bind("<KeyRelease>", self.request_preview_update)

        ttk.Label(controls, text="Min dot scale").grid(row=4, column=0, sticky="w")
        min_scale = ttk.Scale(
            controls,
            from_=0.0,
            to=1.0,
            variable=self.min_var,
            command=lambda _x: self.request_preview_update(),
        )
        min_scale.grid(row=5, column=0, sticky="ew")

        ttk.Label(controls, text="Max dot scale").grid(
            row=6, column=0, sticky="w", pady=(10, 0)
        )
        max_scale = ttk.Scale(
            controls,
            from_=0.0,
            to=1.0,
            variable=self.max_var,
            command=lambda _x: self.request_preview_update(),
        )
        max_scale.grid(row=7, column=0, sticky="ew")

        ttk.Label(controls, text="Darkness gamma").grid(
            row=8, column=0, sticky="w", pady=(10, 0)
        )
        gamma_scale = ttk.Scale(
            controls,
            from_=0.2,
            to=2.0,
            variable=self.gamma_var,
            command=lambda _x: self.request_preview_update(),
        )
        gamma_scale.grid(row=9, column=0, sticky="ew")

        ttk.Checkbutton(
            controls,
            text="Invert brightness",
            variable=self.invert_var,
            command=self.request_preview_update,
        ).grid(row=10, column=0, sticky="w", pady=(10, 0))

        ttk.Label(controls, textvariable=self.status_var, wraplength=220).grid(
            row=11, column=0, sticky="w", pady=(14, 0)
        )
        controls.columnconfigure(0, weight=1)

        preview_frame = ttk.Frame(self.root, padding=12)
        preview_frame.grid(row=0, column=1, sticky="nsew")
        preview_frame.columnconfigure(0, weight=1)
        preview_frame.rowconfigure(0, weight=1)

        self.preview_label = ttk.Label(
            preview_frame,
            text="No image loaded",
            anchor="center",
            justify="center",
            background="#1e1e1e",
            foreground="#e9e9e9",
        )
        self.preview_label.grid(row=0, column=0, sticky="nsew")
        self.preview_label.bind("<Configure>", self.request_preview_update)

    def _update_drop_support_message(self) -> None:
        if DND_FILES is None:
            self.status_var.set(
                "Drop support unavailable. Install tkinterdnd2 for drag and drop.\n"
                "You can still use Open Image."
            )
            return
        self.preview_label.drop_target_register(DND_FILES)
        self.preview_label.dnd_bind("<<Drop>>", self._on_drop)

    def _on_drop(self, event: tk.Event) -> None:
        dropped = _parse_drop_files(getattr(event, "data", ""))
        if not dropped:
            self.status_var.set("No valid file path in drop data.")
            return
        self.load_image(dropped[0])

    def open_image(self) -> None:
        selected = filedialog.askopenfilename(
            parent=self.root,
            title="Select input image",
            filetypes=[
                ("Image files", "*.png *.jpg *.jpeg *.bmp *.gif *.tif *.tiff *.webp"),
                ("All files", "*.*"),
            ],
        )
        if not selected:
            return
        self.load_image(Path(selected))

    def load_image(self, path: Path) -> None:
        if not path.exists():
            messagebox.showerror("Screentone", f"File not found:\n{path}", parent=self.root)
            return
        with Image.open(path) as src:
            has_alpha = ("A" in src.getbands()) or ("transparency" in src.info)
            self.source_rgba = src.convert("RGBA") if has_alpha else None
            self.source_luma = (
                self.source_rgba.convert("L") if self.source_rgba is not None else src.convert("L")
            )
        self.input_path = path
        self.status_var.set(f"Loaded: {path.name}")
        self.request_preview_update()

    def _current_args(self) -> tuple[int, float, float, float, bool]:
        c = int(self.cell_var.get())
        mn = float(self.min_var.get())
        mx = float(self.max_var.get())
        g = float(self.gamma_var.get())
        inv = bool(self.invert_var.get())
        return c, mn, mx, g, inv

    def request_preview_update(self, _event: tk.Event | None = None) -> None:
        if self.preview_job is not None:
            self.root.after_cancel(self.preview_job)
        self.preview_job = self.root.after(120, self.render_preview)

    def render_preview(self) -> None:
        self.preview_job = None
        if self.source_luma is None:
            return

        c, mn, mx, g, inv = self._current_args()
        if c < 2:
            self.status_var.set("Cell size must be at least 2.")
            return
        if mn > mx:
            self.status_var.set("Min dot scale cannot be greater than max dot scale.")
            return

        img = self.source_luma
        if inv:
            img = Image.eval(img, lambda p: 255 - p)

        tone = build_screentone(
            gray_img=img,
            cell_size=c,
            min_dot_scale=max(0.0, min(1.0, mn)),
            max_dot_scale=max(0.0, min(1.0, mx)),
            darkness_gamma=max(g, 0.01),
        )

        area_w = max(160, self.preview_label.winfo_width())
        area_h = max(160, self.preview_label.winfo_height())
        shown = tone.convert("RGB")
        shown.thumbnail((area_w - 8, area_h - 8), Image.Resampling.NEAREST)

        self.preview_photo = ImageTk.PhotoImage(shown)
        self.preview_label.configure(image=self.preview_photo, text="")
        self.status_var.set(
            f"Preview {tone.width}x{tone.height}  |  cell={c}, min={mn:.2f}, max={mx:.2f}, gamma={g:.2f}"
        )

    def _build_output_image(self) -> Image.Image:
        assert self.source_luma is not None
        c, mn, mx, g, inv = self._current_args()
        if c < 2:
            raise ValueError("Cell size must be at least 2.")
        if not (0.0 <= mn <= mx <= 1.0):
            raise ValueError("Dot scales must satisfy 0.0 <= min <= max <= 1.0.")
        if g <= 0.0:
            raise ValueError("Darkness gamma must be greater than 0.")

        img = self.source_luma
        if inv:
            img = Image.eval(img, lambda p: 255 - p)
        tone = build_screentone(
            gray_img=img,
            cell_size=c,
            min_dot_scale=mn,
            max_dot_scale=mx,
            darkness_gamma=g,
        )
        if self.source_rgba is None:
            return tone
        alpha = self.source_rgba.getchannel("A")
        return Image.merge("LA", (tone, alpha))

    def export_image(self) -> None:
        if self.source_luma is None or self.input_path is None:
            messagebox.showinfo("Screentone", "Load an image first.", parent=self.root)
            return
        suffix = self.input_path.suffix.lower() or ".png"
        save_path = filedialog.asksaveasfilename(
            parent=self.root,
            title="Save screentone image as",
            defaultextension=suffix,
            initialfile=f"{self.input_path.stem}_screentone{suffix}",
            filetypes=[
                ("PNG image", "*.png"),
                ("JPEG image", "*.jpg *.jpeg"),
                ("BMP image", "*.bmp"),
                ("TIFF image", "*.tif *.tiff"),
                ("WebP image", "*.webp"),
                ("All files", "*.*"),
            ],
        )
        if not save_path:
            return
        out = Path(save_path)
        out_img = self._build_output_image()
        if self.source_rgba is not None and out.suffix.lower() in {".jpg", ".jpeg"}:
            messagebox.showerror(
                "Screentone",
                "JPEG does not support transparency. Choose PNG/WebP/TIFF.",
                parent=self.root,
            )
            return
        out.parent.mkdir(parents=True, exist_ok=True)
        out_img.save(out)
        self.status_var.set(f"Saved: {out}")
        _notify_gui_done_saved([out])


def main() -> None:
    args = parse_args()

    # CLI single-file mode: explicit input/output paths.
    if args.input is not None and args.output is not None:
        convert_one_file(args, args.input, args.output)
        return

    # CLI batch mode: explicit input file + output directory.
    if args.input is not None and args.output_dir is not None:
        out = args.output_dir / f"{args.input.stem}_screentone{args.input.suffix}"
        convert_one_file(args, args.input, out)
        return

    # GUI mode: full app window with preview + export.
    root = _tk_window_owner()
    app = ScreentoneWindow(root, args)
    root.mainloop()


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except BaseException as exc:
        _report_fatal(exc)
        sys.exit(1)
