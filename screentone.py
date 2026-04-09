from __future__ import annotations

import argparse
import math
from pathlib import Path
import tkinter as tk
from tkinter import filedialog

from PIL import Image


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


def choose_paths_with_dialog() -> tuple[list[Path], Path | None, Path | None]:
    root = tk.Tk()
    root.withdraw()
    root.attributes("-topmost", True)

    input_paths = filedialog.askopenfilenames(
        title="Select one or more input images",
        filetypes=[
            ("Image files", "*.png *.jpg *.jpeg *.bmp *.gif *.tif *.tiff *.webp"),
            ("All files", "*.*"),
        ],
    )
    if not input_paths:
        root.destroy()
        raise SystemExit("No input files selected.")

    selected_inputs = [Path(p) for p in input_paths]
    if len(selected_inputs) == 1:
        input_suffix = selected_inputs[0].suffix.lower() or ".png"
        output_path = filedialog.asksaveasfilename(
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
        root.destroy()
        if not output_path:
            raise SystemExit("No output file selected.")
        return selected_inputs, Path(output_path), None

    output_dir = filedialog.askdirectory(
        title="Select output folder for batch conversion",
        mustexist=True,
    )
    root.destroy()
    if not output_dir:
        raise SystemExit("No output folder selected.")
    return selected_inputs, None, Path(output_dir)


def convert_one_file(args: argparse.Namespace, input_path: Path, output_path: Path) -> None:
    if not input_path.exists():
        raise FileNotFoundError(f"Input file not found: {input_path}")

    img = Image.open(input_path).convert("L")
    if args.invert:
        img = Image.eval(img, lambda p: 255 - p)

    tone = build_screentone(
        gray_img=img,
        cell_size=args.cell_size,
        min_dot_scale=args.min_dot_scale,
        max_dot_scale=args.max_dot_scale,
        darkness_gamma=args.darkness_gamma,
    )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    tone.save(output_path)
    print(f"Saved screentone image to: {output_path}")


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

    # GUI mode: choose files (single or multiple) and matching output target(s).
    input_paths, single_output, output_dir = choose_paths_with_dialog()
    if single_output is not None:
        convert_one_file(args, input_paths[0], single_output)
        return

    assert output_dir is not None
    for input_path in input_paths:
        output_path = output_dir / f"{input_path.stem}_screentone{input_path.suffix}"
        convert_one_file(args, input_path, output_path)


if __name__ == "__main__":
    main()
