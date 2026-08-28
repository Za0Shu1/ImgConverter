#!/usr/bin/env python3
"""
PNG / JPG 转 WebP 压缩工具

输入一个文件或目录路径，所有转换后的 webp 文件统一输出到当前工作目录。

用法:
    python img2webp.py <文件或目录> [选项]

示例:
    python img2webp.py image.png                          # 单文件 → ./image.webp
    python img2webp.py image.png -q 60                    # 指定质量
    python img2webp.py ./images/                          # 批量转换目录
    python img2webp.py ./images/ -q 85 --resize 1920      # 限制最大边
    python img2webp.py image.png --lossless               # 无损压缩
    python img2webp.py ./images/ -r --delete-originals     # 递归子目录
"""

import argparse
import sys
from pathlib import Path

# 修复 Windows GBK 编码问题
if sys.platform == "win32":
    import io
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

try:
    from PIL import Image
except ImportError:
    print("错误: 需要安装 Pillow 库。请运行: pip install Pillow")
    sys.exit(1)


SUPPORTED_SUFFIXES = {".png", ".jpg", ".jpeg", ".bmp", ".tiff", ".tif"}


def resolve_name(stem: str, out_dir: Path) -> Path:
    """解决文件名冲突，同名加 _1, _2 后缀。"""
    candidate = out_dir / f"{stem}.webp"
    if not candidate.exists():
        return candidate
    i = 1
    while True:
        candidate = out_dir / f"{stem}_{i}.webp"
        if not candidate.exists():
            return candidate
        i += 1


def convert_file(
    src: Path,
    out_dir: Path,
    quality: int = 80,
    lossless: bool = False,
    max_size: int | None = None,
    delete_original: bool = False,
) -> tuple[bool, str, int, int]:
    """转换单个文件。返回 (成功, 消息, 原始大小, 新大小)。"""
    dst = resolve_name(src.stem, out_dir)

    try:
        with Image.open(src) as img:
            original_size = src.stat().st_size

            if img.mode in ("RGBA", "LA", "P", "PA"):
                img = img.convert("RGBA")
            else:
                img = img.convert("RGB")

            if max_size:
                w, h = img.size
                longest = max(w, h)
                if longest > max_size:
                    ratio = max_size / longest
                    img = img.resize((int(w * ratio), int(h * ratio)), Image.LANCZOS)

            save_kwargs: dict = {"format": "WEBP"}
            if lossless:
                save_kwargs["lossless"] = True
            else:
                save_kwargs["quality"] = quality

            img.save(dst, **save_kwargs)

            converted_size = dst.stat().st_size
            saved_pct = (1 - converted_size / original_size) * 100 if original_size > 0 else 0

            if delete_original:
                src.unlink()

            msg = (
                f"[OK] {src.name} -> {dst.name}  "
                f"({original_size / 1024:.1f}KB -> {converted_size / 1024:.1f}KB, "
                f"-{saved_pct:.0f}%)"
            )
            return True, msg, original_size, converted_size

    except Exception as e:
        return False, f"[FAIL] {src.name}: {e}", 0, 0


def main():
    parser = argparse.ArgumentParser(
        description="PNG / JPG 转 WebP — 输出到当前工作目录",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  python img2webp.py photo.jpg
  python img2webp.py photo.png -q 60 --resize 1920
  python img2webp.py ./pictures/ -r
  python img2webp.py ./images/ --lossless --delete-originals
        """,
    )
    parser.add_argument("target", type=str, help="输入文件或目录路径")
    parser.add_argument("-q", "--quality", type=int, default=80,
                        help="压缩质量 0-100，默认 80")
    parser.add_argument("--lossless", action="store_true",
                        help="无损压缩模式")
    parser.add_argument("--resize", type=int, default=None, metavar="PX",
                        help="限制最大边长（像素），超出等比缩放")
    parser.add_argument("-r", "--recursive", action="store_true",
                        help="递归处理子目录（target 为目录时有效）")
    parser.add_argument("--delete-originals", action="store_true",
                        help="转换成功后删除原始文件")

    args = parser.parse_args()

    if not 0 <= args.quality <= 100:
        print("错误: quality 必须在 0-100 之间")
        sys.exit(1)

    src_path = Path(args.target).resolve()

    if not src_path.exists():
        print(f"错误: 路径不存在 - {src_path}")
        sys.exit(1)

    # 收集文件
    files: list[Path] = []

    if src_path.is_file():
        if src_path.suffix.lower() in SUPPORTED_SUFFIXES:
            files.append(src_path)
        else:
            print(f"错误: 不支持的文件类型 - {src_path.suffix}")
            sys.exit(1)
    elif src_path.is_dir():
        glob_method = src_path.rglob if args.recursive else src_path.glob
        for ext in SUPPORTED_SUFFIXES:
            files.extend(glob_method(f"*{ext}"))
            files.extend(glob_method(f"*{ext.upper()}"))
        files = sorted(set(files))
        if not files:
            print(f"目录中没有找到支持的图片文件 ({', '.join(SUPPORTED_SUFFIXES)})")
            sys.exit(0)

    # 输出目录 = 当前工作目录
    out_dir = Path.cwd()

    print(f"输入: {src_path}")
    print(f"输出: {out_dir}")
    print(f"文件数: {len(files)}  |  质量: {args.quality}  |  "
          f"模式: {'无损' if args.lossless else '有损'}"
          f"{f'  |  限制最大边: {args.resize}px' if args.resize else ''}\n")

    success = 0
    fail = 0
    total_orig = 0
    total_new = 0

    for f in files:
        ok, msg, orig_sz, new_sz = convert_file(
            f, out_dir,
            quality=args.quality,
            lossless=args.lossless,
            max_size=args.resize,
            delete_original=args.delete_originals,
        )
        print(msg)

        if ok:
            success += 1
            total_orig += orig_sz
            total_new += new_sz
        else:
            fail += 1

    print(f"\n{'='*50}")
    print(f"完成: 成功 {success}, 失败 {fail}")
    if success > 0:
        saved = (1 - total_new / total_orig) * 100 if total_orig > 0 else 0
        print(f"{total_orig / 1024:.1f} KB -> {total_new / 1024:.1f} KB  (节省 {saved:.0f}%)")


if __name__ == "__main__":
    main()
