#!/usr/bin/env python3
"""
Multi-format image conversion core library.

Supports: PNG, JPG/JPEG, BMP, TIFF, ICO, SVG, WEBP
Conversion between any two supported formats.
"""

import io
import shutil
import sys
from pathlib import Path

try:
    from PIL import Image
except ImportError:
    print("Error: Pillow is required. Run: pip install Pillow>=10.0.0")
    sys.exit(1)

# ---------------------------------------------------------------------------
# SVG support — optional dependency
# ---------------------------------------------------------------------------
try:
    import cairosvg  # noqa: F401
    HAS_CAIROSVG = True
except ImportError:
    HAS_CAIROSVG = False


# ===================================================================
# Format Registry — single source of truth for all format behaviour
# ===================================================================

FORMAT_REGISTRY: dict[str, dict] = {
    "PNG": {
        "description": "Portable Network Graphics",
        "extensions": [".png"],
        "can_read": True,
        "can_write": True,
        "has_alpha": True,
        "default_ext": ".png",
        "save_params": {
            "quality_param": None,
            "default_quality": None,
            "extra": ["compress_level", "optimize"],
        },
    },
    "JPEG": {
        "description": "JPEG Image",
        "extensions": [".jpg", ".jpeg"],
        "can_read": True,
        "can_write": True,
        "has_alpha": False,
        "default_ext": ".jpg",
        "save_params": {
            "quality_param": "quality",
            "default_quality": 85,
            "extra": ["optimize", "progressive"],
        },
    },
    "BMP": {
        "description": "Windows Bitmap",
        "extensions": [".bmp"],
        "can_read": True,
        "can_write": True,
        "has_alpha": False,
        "default_ext": ".bmp",
        "save_params": {
            "quality_param": None,
            "default_quality": None,
            "extra": [],
        },
    },
    "TIFF": {
        "description": "Tagged Image File Format",
        "extensions": [".tiff", ".tif"],
        "can_read": True,
        "can_write": True,
        "has_alpha": True,
        "default_ext": ".tiff",
        "save_params": {
            "quality_param": None,
            "default_quality": None,
            "extra": ["compression"],
        },
    },
    "ICO": {
        "description": "Windows Icon",
        "extensions": [".ico"],
        "can_read": True,
        "can_write": True,
        "has_alpha": True,
        "default_ext": ".ico",
        "constraints": {"max_dimension": 256},
        "save_params": {
            "quality_param": None,
            "default_quality": None,
            "extra": ["sizes"],
        },
    },
    "WEBP": {
        "description": "WebP Image",
        "extensions": [".webp"],
        "can_read": True,
        "can_write": True,
        "has_alpha": True,
        "default_ext": ".webp",
        "save_params": {
            "quality_param": "quality",
            "default_quality": 80,
            "extra": ["lossless", "method"],
        },
    },
    "SVG": {
        "description": "Scalable Vector Graphics",
        "extensions": [".svg"],
        "can_read": True,
        "can_write": True,
        "has_alpha": True,
        "default_ext": ".svg",
        "vector": True,
        "save_params": {
            "quality_param": None,
            "default_quality": None,
            "extra": [],
        },
    },
}

# All readable input extensions (for file collection)
ALL_INPUT_EXTENSIONS: set[str] = set()
for _fmt_name, _fmt_info in FORMAT_REGISTRY.items():
    if _fmt_info["can_read"]:
        ALL_INPUT_EXTENSIONS.update(_fmt_info["extensions"])

# All writable output format names
WRITABLE_FORMATS = [
    name for name, info in FORMAT_REGISTRY.items()
    if info["can_write"]
]

# Map user-facing format names to Pillow's expected format strings.
# "JPEG" is the canonical form for Pillow; we accept "JPG" and "JPEG".
_PILLOW_FORMAT_MAP: dict[str, str] = {
    "JPG": "JPEG",
    "JPEG": "JPEG",
    "PNG": "PNG",
    "BMP": "BMP",
    "TIFF": "TIFF",
    "TIF": "TIFF",
    "ICO": "ICO",
    "WEBP": "WEBP",
    "SVG": "SVG",
}


def normalize_format(name: str) -> str:
    """Normalize a user-provided format name to a canonical Pillow format string.

    >>> normalize_format("jpg")    # → "JPEG"
    >>> normalize_format("jpeg")   # → "JPEG"
    >>> normalize_format("webp")   # → "WEBP"
    """
    return _PILLOW_FORMAT_MAP.get(name.upper(), name.upper())


# ===================================================================
# Format lookup helpers
# ===================================================================


def get_format_info(name_or_ext: str) -> dict | None:
    """Look up format metadata by canonical name or file extension."""
    key = name_or_ext.upper()
    if key in FORMAT_REGISTRY:
        return FORMAT_REGISTRY[key]
    # Also check normalized name
    normalized = normalize_format(name_or_ext)
    if normalized in FORMAT_REGISTRY:
        return FORMAT_REGISTRY[normalized]
    # Search by extension
    ext = name_or_ext.lower()
    if not ext.startswith("."):
        ext = f".{ext}"
    for info in FORMAT_REGISTRY.values():
        if ext in info["extensions"]:
            return info
    return None


def detect_input_format(path: Path) -> str | None:
    """Detect the canonical format name from a file's extension."""
    ext = path.suffix.lower()
    for name, info in FORMAT_REGISTRY.items():
        if ext in info["extensions"] and info["can_read"]:
            return name
    return None


def is_vector_format(fmt: str) -> bool:
    """Check if format is vector (currently only SVG)."""
    info = get_format_info(fmt)
    return info is not None and info.get("vector", False)


def is_read_supported(fmt: str) -> bool:
    info = get_format_info(fmt)
    return info is not None and info["can_read"]


def is_write_supported(fmt: str) -> bool:
    info = get_format_info(fmt)
    return info is not None and info["can_write"]


# ===================================================================
# Path resolution
# ===================================================================


def resolve_output_path(src: Path, out_dir: Path, output_format: str) -> Path:
    """Resolve output path with format-aware extension and collision handling.

    If the output filename already exists, appends _1, _2, etc.
    """
    fmt_info = get_format_info(output_format)
    if fmt_info is None:
        raise ValueError(f"Unknown output format: {output_format}")

    ext = fmt_info["default_ext"]

    # Ensure output directory exists
    out_dir.mkdir(parents=True, exist_ok=True)

    candidate = out_dir / f"{src.stem}{ext}"
    if not candidate.exists():
        return candidate

    i = 1
    while True:
        candidate = out_dir / f"{src.stem}_{i}{ext}"
        if not candidate.exists():
            return candidate
        i += 1


# ===================================================================
# Image loading (with SVG / ICO special handling)
# ===================================================================


def load_image(src: Path) -> Image.Image:
    """Load an image, with special handling for SVG and ICO.

    - SVG: rasterized via cairosvg (requires cairosvg package)
    - ICO: extracts the largest-resolution frame
    - All other formats: standard PIL open

    Raises:
        ImportError: SVG requested but cairosvg not installed
        PIL.UnidentifiedImageError: Corrupted or unrecognised file
        ValueError: Unsupported format
    """
    fmt = detect_input_format(src)
    if fmt is None:
        raise ValueError(f"Unsupported input format: {src.suffix}")

    if fmt == "SVG":
        return _load_svg(src)
    elif fmt == "ICO":
        return _load_ico(src)
    else:
        return Image.open(src)


def _load_svg(path: Path) -> Image.Image:
    """Rasterize SVG to RGBA PIL Image via cairosvg."""
    if not HAS_CAIROSVG:
        raise ImportError(
            "SVG conversion requires cairosvg. Install it with:\n"
            "  pip install cairosvg>=2.7.0"
        )
    png_bytes = cairosvg.svg2png(url=str(path), dpi=96)
    return Image.open(io.BytesIO(png_bytes))


def _load_ico(path: Path) -> Image.Image:
    """Load ICO and extract the largest frame by pixel area."""
    with Image.open(path) as img:
        frames: list[tuple[int, int, int]] = []
        n_frames = getattr(img, "n_frames", 1)
        for i in range(n_frames):
            try:
                img.seek(i)
                w, h = img.size
                frames.append((w * h, w, i))
            except EOFError:
                break

        if not frames:
            return img.copy()

        best = max(frames, key=lambda x: x[0])
        img.seek(best[2])
        return img.copy()


# ===================================================================
# Transparency / colour mode handling
# ===================================================================


def _image_has_transparency(img: Image.Image) -> bool:
    """Check whether a PIL image carries transparency information."""
    return img.mode in ("RGBA", "LA", "PA") or (
        img.mode == "P" and "transparency" in (img.info or {})
    )


def prepare_image_mode(img: Image.Image, output_format: str) -> tuple[Image.Image, str]:
    """Convert the image to an appropriate colour mode for the target format.

    Returns (image, warning_message_or_empty_string).
    """
    fmt_info = get_format_info(output_format)
    if fmt_info is None:
        return img.convert("RGB"), ""

    has_alpha_support = fmt_info["has_alpha"]
    has_transparency = _image_has_transparency(img)
    warning = ""

    if has_transparency:
        if has_alpha_support:
            img = img.convert("RGBA")
        else:
            # Composite onto white background
            bg = Image.new("RGBA", img.size, (255, 255, 255, 255))
            if img.mode in ("RGBA", "LA"):
                bg.paste(img, mask=img.split()[-1])
            elif img.mode == "P":
                img = img.convert("RGBA")
                bg.paste(img, mask=img.split()[-1])
            else:
                bg.paste(img)
            img = bg.convert("RGB")
            warning = "alpha channel discarded (composited on white)"
    else:
        if has_alpha_support and img.mode != "RGBA":
            img = img.convert("RGBA")
        else:
            img = img.convert("RGB")

    return img, warning


# ===================================================================
# Resize
# ===================================================================


def resize_image(img: Image.Image, max_size: int) -> Image.Image:
    """Proportionally scale so the longest edge does not exceed max_size."""
    w, h = img.size
    longest = max(w, h)
    if longest <= max_size:
        return img
    ratio = max_size / longest
    new_size = (int(w * ratio), int(h * ratio))
    return img.resize(new_size, Image.LANCZOS)


# ===================================================================
# Save kwargs builder
# ===================================================================


def build_save_kwargs(
    output_format: str,
    quality: int | None = None,
    lossless: bool = False,
    **extra,
) -> dict:
    """Build format-appropriate kwargs for Image.save().

    Maps generic quality/lossless parameters to the correct Pillow arguments
    for each output format.
    """
    pillow_fmt = normalize_format(output_format)
    fmt_info = get_format_info(output_format)
    if fmt_info is None:
        return {"format": pillow_fmt}

    params = fmt_info["save_params"]
    kwargs: dict = {"format": pillow_fmt}
    qp = params["quality_param"]

    # Quality mapping
    if qp is not None and quality is not None:
        kwargs[qp] = quality
    elif qp is not None and params["default_quality"] is not None:
        kwargs[qp] = params["default_quality"]

    # Lossless handling (WEBP specific, PNG is always lossless)
    if lossless and pillow_fmt == "WEBP":
        kwargs["lossless"] = True
        # Pillow ignores quality when lossless=True; remove it for clarity
        kwargs.pop("quality", None)

    # Pass through extra options
    for key in params["extra"]:
        if key in extra and extra[key] is not None:
            kwargs[key] = extra[key]

    return kwargs


# ===================================================================
# ICO multi-resolution saving
# ===================================================================

_ICO_DEFAULT_SIZES = [256, 128, 96, 64, 48, 32, 16]


def _save_ico(img: Image.Image, dst: Path, sizes: list[int] | None = None) -> None:
    """Save as ICO with multiple resolution sizes.

    Pillow's ICO plugin expects ``sizes`` as a list of (width, height) tuples.
    Each dimension must be ≤ 256 and ≤ the source image dimensions.
    """
    if sizes is None:
        sizes = list(_ICO_DEFAULT_SIZES)

    # Ensure image is RGBA for ICO (supports alpha)
    if img.mode != "RGBA":
        img = img.convert("RGBA")

    # Filter sizes: must be ≤ max dimension of source and ≤ 256
    max_src = max(img.size)
    valid_sizes: list[tuple[int, int]] = []
    for s in sizes:
        if s <= max_src and s <= 256:
            # Maintain aspect ratio, pad to square
            w, h = img.size
            ratio = s / max(w, h)
            valid_sizes.append((int(w * ratio), int(h * ratio)))

    if not valid_sizes:
        s = min(max_src, 256)
        w, h = img.size
        ratio = s / max(w, h)
        valid_sizes = [(int(w * ratio), int(h * ratio))]

    img.save(dst, format="ICO", sizes=valid_sizes)


# ===================================================================
# SVG output (base64 raster embed)
# ===================================================================


def _save_as_svg_embed(img: Image.Image, dst: Path) -> None:
    """Embed a raster image as a base64 data URI inside an SVG wrapper.

    This is NOT true vectorisation. The output SVG contains a single
    <image> element referencing the PNG-encoded raster data.
    """
    import base64

    buf = io.BytesIO()
    # Always use PNG inside SVG for lossless quality + alpha support
    if img.mode not in ("RGBA", "RGB"):
        img = img.convert("RGBA")
    img.save(buf, format="PNG")
    b64_data = base64.b64encode(buf.getvalue()).decode("ascii")
    w, h = img.size

    svg = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<svg xmlns="http://www.w3.org/2000/svg"'
        f' width="{w}" height="{h}" viewBox="0 0 {w} {h}">\n'
        f'  <image width="{w}" height="{h}"'
        f' href="data:image/png;base64,{b64_data}"/>\n'
        '</svg>\n'
    )
    dst.write_text(svg, encoding="utf-8")


# ===================================================================
# Main conversion function
# ===================================================================


def convert_image(
    src: Path,
    out_dir: Path,
    output_format: str = "WEBP",
    quality: int | None = None,
    lossless: bool = False,
    max_size: int | None = None,
    delete_original: bool = False,
    **format_options,
) -> tuple[bool, str, int, int]:
    """Convert a single image from any supported input to any supported output format.

    Args:
        src: Source file path.
        out_dir: Output directory.
        output_format: Target format canonical name (e.g. "JPEG", "WEBP").
        quality: 0–100 for lossy formats (JPEG, WEBP). None uses format default.
        lossless: Use lossless mode (WEBP only).
        max_size: Limit longest edge to this many pixels (proportional resize).
        delete_original: Delete source file after successful conversion.
        **format_options: Format-specific extras (compress_level, compression, sizes, etc.).

    Returns:
        (success: bool, message: str, original_bytes: int, converted_bytes: int)
    """
    pillow_fmt = normalize_format(output_format)

    # ---- Validate ----
    input_fmt = detect_input_format(src)
    if input_fmt is None:
        return False, f"[FAIL] {src.name}: unsupported format ({src.suffix})", 0, 0

    if not is_write_supported(output_format):
        return False, f"[FAIL] {src.name}: cannot write format {output_format}", 0, 0

    dst = resolve_output_path(src, out_dir, pillow_fmt)
    original_size = src.stat().st_size
    warnings: list[str] = []

    try:
        # ---- Load ----
        img = load_image(src)

        # ---- SVG passthrough (vector → vector) ----
        if input_fmt == "SVG" and pillow_fmt == "SVG":
            shutil.copy2(src, dst)
            new_size = dst.stat().st_size
            if delete_original:
                src.unlink()
            return True, (
                f"[OK] {src.name} → {dst.name}  "
                f"(SVG passthrough, {original_size / 1024:.1f}KB)"
            ), original_size, new_size

        # ---- Mode / transparency ----
        img, transp_warning = prepare_image_mode(img, pillow_fmt)
        if transp_warning:
            warnings.append(transp_warning)

        # ---- Resize ----
        if max_size:
            img = resize_image(img, max_size)

        # ---- Save ----
        if pillow_fmt == "ICO":
            sizes = format_options.get("sizes", None)
            if sizes is None:
                sizes = list(_ICO_DEFAULT_SIZES)
            _save_ico(img, dst, sizes=sizes)
        elif pillow_fmt == "SVG":
            _save_as_svg_embed(img, dst)
            warnings.append("raster embedded as base64 (not true vector)")
        else:
            save_kwargs = build_save_kwargs(pillow_fmt, quality=quality, lossless=lossless, **format_options)
            img.save(dst, **save_kwargs)

        # ---- Stats ----
        new_size = dst.stat().st_size
        saved_pct = (1 - new_size / original_size) * 100 if original_size > 0 else 0

        # ---- Delete original ----
        if delete_original:
            src.unlink()

        # ---- Build message ----
        msg = (
            f"[OK] {src.name} → {dst.name}  "
            f"({original_size / 1024:.1f}KB → {new_size / 1024:.1f}KB, "
            f"{'-' if saved_pct >= 0 else '+'}{abs(saved_pct):.0f}%)"
        )
        if warnings:
            msg += f"  ⚠ {'; '.join(warnings)}"

        return True, msg, original_size, new_size

    except ImportError as e:
        return False, f"[FAIL] {src.name}: {e}", original_size, 0
    except Exception as e:
        return False, f"[FAIL] {src.name}: {e}", original_size, 0


# ===================================================================
# File collection
# ===================================================================


def collect_files(target: Path, recursive: bool = False) -> list[Path]:
    """Collect all supported image files from a file or directory path.

    Args:
        target: A file path or directory path.
        recursive: If True and target is a directory, recurse into subdirectories.

    Returns:
        Deduplicated, sorted list of Path objects with supported extensions.
    """
    files: list[Path] = []

    if target.is_file():
        if detect_input_format(target) is not None:
            files.append(target)
    elif target.is_dir():
        glob_method = target.rglob if recursive else target.glob
        for ext in ALL_INPUT_EXTENSIONS:
            files.extend(glob_method(f"*{ext}"))
            files.extend(glob_method(f"*{ext.upper()}"))
        files = sorted(set(files))

    return files


# ===================================================================
# Validation
# ===================================================================


def validate_conversion(output_format: str) -> str | None:
    """Check whether the output format is valid and writable.

    Returns an error message string, or None if valid.
    """
    fmt_upper = output_format.upper()
    info = get_format_info(fmt_upper)
    if info is None:
        return f"Unknown output format: {output_format}. Supported: {', '.join(WRITABLE_FORMATS)}"
    if not info["can_write"]:
        return f"Format '{output_format}' does not support writing."
    return None
