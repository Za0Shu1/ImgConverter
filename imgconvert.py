#!/usr/bin/env python3
"""
Multi-format image converter — CLI

Convert images between PNG, JPG, BMP, TIFF, ICO, SVG, and WEBP.

Usage examples:
    python imgconvert.py image.png                          # → image.webp (default)
    python imgconvert.py image.png -f jpg -q 85            # → image.jpg
    python imgconvert.py icon.png -f ico                   # → icon.ico
    python imgconvert.py graphic.svg -f webp               # SVG rasterised → webp
    python imgconvert.py ./images/ -f png -r               # batch folder→png, recursive
    python imgconvert.py image.png -f webp --lossless      # lossless WEBP
    python imgconvert.py image.png -f tiff --tiff-compression lzw
    python imgconvert.py ./images/ -f jpg --dry-run        # preview only
"""

import argparse
import sys
from pathlib import Path

# Fix Windows GBK encoding
if sys.platform == "win32":
    import io
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

from imgconvert_core import (
    FORMAT_REGISTRY,
    WRITABLE_FORMATS,
    convert_image,
    collect_files,
    resolve_output_path,
    validate_conversion,
    detect_input_format,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="imgconvert",
        description="Multi-format image converter — PNG, JPG, BMP, TIFF, ICO, WEBP, SVG",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python imgconvert.py photo.jpg                          # → photo.webp (default)
  python imgconvert.py photo.png -f jpg -q 85             # PNG → JPG
  python imgconvert.py logo.svg -f webp                   # SVG → WebP (rasterise)
  python imgconvert.py icon.png -f ico                    # PNG → multi-size ICO
  python imgconvert.py ./pictures/ -f webp -r             # batch, recursive
  python imgconvert.py image.png -f webp --lossless       # lossless WebP
  python imgconvert.py image.png -f jpg --resize 1920     # resize before convert
  python imgconvert.py ./images/ -f png --dry-run         # preview only
        """,
    )

    # ---- Positional ----
    parser.add_argument(
        "target", type=str,
        help="Input file or directory path",
    )

    # ---- Output format ----
    parser.add_argument(
        "-f", "--format", type=str, default="WEBP",
        dest="output_format",
        help=f"Output format: {', '.join(WRITABLE_FORMATS).lower()} (default: WEBP)",
    )

    # ---- Output directory ----
    parser.add_argument(
        "-o", "--output-dir", type=str, default=None,
        help="Output directory (default: current working directory)",
    )

    # ---- Quality ----
    parser.add_argument(
        "-q", "--quality", type=int, default=None,
        help="Quality 0–100 for lossy formats (JPEG, WEBP). "
             f"Defaults: JPEG=85, WEBP=80",
    )

    # ---- Lossless ----
    parser.add_argument(
        "--lossless", action="store_true",
        help="Lossless compression mode (WEBP only)",
    )

    # ---- Resize ----
    parser.add_argument(
        "--resize", type=int, default=None, metavar="PX",
        help="Limit longest edge to PX pixels (proportional, LANCZOS)",
    )

    # ---- Format-specific ----
    parser.add_argument(
        "--png-compress", type=int, default=None, metavar="LEVEL",
        help="PNG compression level 0–9 (0=none, 9=max; default: 6)",
    )
    parser.add_argument(
        "--tiff-compression", type=str, default=None,
        choices=["none", "lzw", "deflate", "jpeg"],
        help="TIFF compression method (default: lzw)",
    )
    parser.add_argument(
        "--ico-sizes", type=str, default=None,
        help="ICO sizes, comma-separated. Example: '256,128,64,32' "
             "(default: 256,128,96,64,48,32,16)",
    )

    # ---- Behaviour ----
    parser.add_argument(
        "-r", "--recursive", action="store_true",
        help="Recurse into subdirectories when target is a directory",
    )
    parser.add_argument(
        "--delete-originals", action="store_true",
        help="Delete source files after successful conversion",
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="List files that would be converted, without converting",
    )

    return parser


def _validate_args(args) -> str | None:
    """Validate argument combinations. Returns error string or None."""
    # Output format
    err = validate_conversion(args.output_format)
    if err:
        return err

    # Quality range
    if args.quality is not None and not (0 <= args.quality <= 100):
        return "Quality must be between 0 and 100."

    # ICO sizes
    if args.ico_sizes is not None:
        try:
            sizes = [int(s.strip()) for s in args.ico_sizes.split(",")]
            for s in sizes:
                if s < 1 or s > 256:
                    return f"ICO size {s} out of range (1–256)."
        except ValueError:
            return "ICO sizes must be integers, e.g. '256,128,64'."

    # Target path
    target = Path(args.target)
    if not target.exists():
        return f"Path does not exist: {target}"

    return None


def _build_format_options(args) -> dict:
    """Translate CLI args into format_options for convert_image()."""
    opts: dict = {}
    fmt = args.output_format.upper()

    if fmt == "PNG" and args.png_compress is not None:
        opts["compress_level"] = args.png_compress
    if fmt == "TIFF" and args.tiff_compression is not None:
        comp_map = {
            "none": None,
            "lzw": "tiff_lzw",
            "deflate": "tiff_adobe_deflate",
            "jpeg": "tiff_jpeg",
        }
        opts["compression"] = comp_map[args.tiff_compression]
    if fmt == "ICO" and args.ico_sizes is not None:
        opts["sizes"] = [int(s.strip()) for s in args.ico_sizes.split(",")]

    return opts


def main():
    parser = build_parser()
    args = parser.parse_args()

    # ---- Validate ----
    err = _validate_args(args)
    if err:
        print(f"Error: {err}", file=sys.stderr)
        sys.exit(1)

    # ---- Paths ----
    src_path = Path(args.target).resolve()
    out_dir = Path(args.output_dir).resolve() if args.output_dir else Path.cwd()
    out_fmt = args.output_format.upper()

    # ---- Collect ----
    files = collect_files(src_path, args.recursive)

    if not files:
        print("No supported image files found.")
        sys.exit(0)

    # ---- Dry run ----
    if args.dry_run:
        print(f"Dry run — {len(files)} file(s) would be converted:\n")
        for f in files:
            dst = resolve_output_path(f, out_dir, out_fmt)
            in_fmt = detect_input_format(f) or "?"
            print(f"  {f.name}  [{in_fmt}]  →  {dst.name}")
        return

    # ---- Convert ----
    format_opts = _build_format_options(args)

    print(f"Input:    {src_path}")
    print(f"Output:   {out_dir}")
    print(f"Format:   → {out_fmt}")
    print(f"Files:    {len(files)}")
    print(f"Quality:  {args.quality if args.quality is not None else 'default'}"
          f"{' (lossless)' if args.lossless else ''}"
          f"{'  |  max ' + str(args.resize) + 'px' if args.resize else ''}")
    print()

    success = fail = 0
    total_orig = total_new = 0

    for f in files:
        ok, msg, orig_sz, new_sz = convert_image(
            f, out_dir,
            output_format=out_fmt,
            quality=args.quality,
            lossless=args.lossless,
            max_size=args.resize,
            delete_original=args.delete_originals,
            **format_opts,
        )
        print(msg)

        if ok:
            success += 1
            total_orig += orig_sz
            total_new += new_sz
        else:
            fail += 1

    # ---- Summary ----
    print(f"\n{'=' * 52}")
    print(f"Done: {success} succeeded, {fail} failed")
    if success > 0:
        saved = (1 - total_new / total_orig) * 100 if total_orig > 0 else 0
        print(
            f"Size:  {total_orig / 1024:.1f} KB → {total_new / 1024:.1f} KB"
            f"  (saved {saved:.0f}%)"
        )

    sys.exit(1 if fail > 0 else 0)


if __name__ == "__main__":
    main()
