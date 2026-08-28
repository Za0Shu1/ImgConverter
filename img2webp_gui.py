#!/usr/bin/env python3
"""
PNG / JPG 转 WebP — 图形界面版

功能:
  - 选择单个文件或整个文件夹
  - 支持 JPG / PNG 转 WebP
  - 自定义输出路径
  - 质量调节、无损模式、尺寸限制、递归子目录
"""

import sys
import threading
from pathlib import Path

# 修复 Windows GBK 编码问题
if sys.platform == "win32":
    import io
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

try:
    from PIL import Image
except ImportError:
    import subprocess
    print("需要 Pillow，正在尝试安装 ...")
    subprocess.check_call([sys.executable, "-m", "pip", "install", "Pillow>=10.0.0"])
    from PIL import Image

import tkinter as tk
from tkinter import ttk, filedialog, messagebox

SUPPORTED_SUFFIXES = {".png", ".jpg", ".jpeg"}


# ---------------------------------------------------------------------------
# 核心转换逻辑（复用自 CLI 版本）
# ---------------------------------------------------------------------------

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


def convert_file(src: Path, out_dir: Path, quality: int = 80,
                 lossless: bool = False, max_size: int | None = None) -> tuple:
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

            msg = (
                f"{src.name}  ->  {dst.name}    "
                f"({original_size / 1024:.1f}KB → {converted_size / 1024:.1f}KB, "
                f"-{saved_pct:.0f}%)"
            )
            return True, msg, original_size, converted_size

    except Exception as e:
        return False, f"[失败] {src.name}: {e}", 0, 0


def collect_files(target: Path, recursive: bool) -> list[Path]:
    """收集要转换的文件列表。"""
    files: list[Path] = []
    if target.is_file():
        if target.suffix.lower() in SUPPORTED_SUFFIXES:
            files.append(target)
    elif target.is_dir():
        glob_method = target.rglob if recursive else target.glob
        for ext in SUPPORTED_SUFFIXES:
            files.extend(glob_method(f"*{ext}"))
            files.extend(glob_method(f"*{ext.upper()}"))
        files = sorted(set(files))
    return files


# ---------------------------------------------------------------------------
# GUI
# ---------------------------------------------------------------------------

class Img2WebpApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("img2webp — PNG/JPG → WebP 转换工具")
        self.root.geometry("680x620")
        self.root.resizable(True, True)
        self.root.minsize(580, 500)

        # 样式
        style = ttk.Style()
        style.theme_use("clam")

        # 变量
        self.target_path = tk.StringVar()
        self.output_dir = tk.StringVar(value=str(Path.cwd()))
        self.quality = tk.IntVar(value=80)
        self.lossless = tk.BooleanVar(value=False)
        self.max_size = tk.StringVar(value="")
        self.recursive = tk.BooleanVar(value=False)
        self.is_folder = tk.BooleanVar(value=False)
        self._running = False

        self._build_ui()

    # ---------- UI 布局 ----------

    def _build_ui(self):
        pad = {"padx": 12, "pady": 4}

        # --- 输入区域 ---
        input_frame = ttk.LabelFrame(self.root, text="输入", padding=10)
        input_frame.pack(fill="x", **pad)

        # 模式切换
        mode_frame = ttk.Frame(input_frame)
        mode_frame.pack(fill="x", pady=(0, 6))
        ttk.Radiobutton(mode_frame, text="单个文件", variable=self.is_folder,
                        value=False, command=self._on_mode_change).pack(side="left", padx=(0, 20))
        ttk.Radiobutton(mode_frame, text="文件夹", variable=self.is_folder,
                        value=True, command=self._on_mode_change).pack(side="left")

        # 路径选择行
        path_frame = ttk.Frame(input_frame)
        path_frame.pack(fill="x")
        self.path_entry = ttk.Entry(path_frame, textvariable=self.target_path)
        self.path_entry.pack(side="left", fill="x", expand=True, padx=(0, 6))
        self.browse_btn = ttk.Button(path_frame, text="浏览...", command=self._browse_target)
        self.browse_btn.pack(side="right")

        # 递归选项（仅文件夹模式显示）
        self.recursive_cb = ttk.Checkbutton(input_frame, text="包含子目录（递归）",
                                            variable=self.recursive)
        # 初始为文件模式，不显示递归选项

        # --- 输出区域 ---
        out_frame = ttk.LabelFrame(self.root, text="输出", padding=10)
        out_frame.pack(fill="x", **pad)

        out_row = ttk.Frame(out_frame)
        out_row.pack(fill="x")
        self.out_entry = ttk.Entry(out_row, textvariable=self.output_dir)
        self.out_entry.pack(side="left", fill="x", expand=True, padx=(0, 6))
        ttk.Button(out_row, text="选择目录...", command=self._browse_output).pack(side="right")

        # --- 设置区域 ---
        set_frame = ttk.LabelFrame(self.root, text="转换设置", padding=10)
        set_frame.pack(fill="x", **pad)

        # 质量滑块
        q_row = ttk.Frame(set_frame)
        q_row.pack(fill="x", pady=(0, 4))
        ttk.Label(q_row, text="质量:").pack(side="left")
        self.q_scale = ttk.Scale(q_row, from_=1, to=100, variable=self.quality,
                                 orient="horizontal", command=self._on_quality_change)
        self.q_scale.pack(side="left", fill="x", expand=True, padx=8)
        self.q_label = ttk.Label(q_row, text="80", width=4)
        self.q_label.pack(side="left")

        # 无损
        ttk.Checkbutton(set_frame, text="无损压缩 (lossless)", variable=self.lossless,
                        command=self._on_lossless_change).pack(anchor="w")

        # 尺寸限制
        size_row = ttk.Frame(set_frame)
        size_row.pack(fill="x", pady=(4, 0))
        ttk.Label(size_row, text="限制最大边长 (像素):").pack(side="left")
        self.size_entry = ttk.Entry(size_row, textvariable=self.max_size, width=10)
        self.size_entry.pack(side="left", padx=6)
        ttk.Label(size_row, text="留空 = 不缩放").pack(side="left")

        # --- 按钮 ---
        btn_frame = ttk.Frame(self.root)
        btn_frame.pack(fill="x", **pad)
        self.convert_btn = ttk.Button(btn_frame, text="▷ 开始转换", command=self._start_conversion)
        self.convert_btn.pack(side="right", padx=(8, 0))
        self.stop_btn = ttk.Button(btn_frame, text="■ 停止", command=self._stop_conversion,
                                   state="disabled")
        self.stop_btn.pack(side="right")

        # --- 日志区域 ---
        log_frame = ttk.LabelFrame(self.root, text="转换日志", padding=6)
        log_frame.pack(fill="both", expand=True, **pad)

        self.log_text = tk.Text(log_frame, wrap="word", height=14,
                                font=("Consolas", 9), relief="flat",
                                borderwidth=0, state="disabled")
        scrollbar = ttk.Scrollbar(log_frame, orient="vertical", command=self.log_text.yview)
        self.log_text.configure(yscrollcommand=scrollbar.set)
        # 将 Text 和滚动条放进一个 frame 以保持对齐
        log_inner = ttk.Frame(log_frame)
        log_inner.pack(fill="both", expand=True)
        self.log_text.pack(in_=log_inner, side="left", fill="both", expand=True)
        scrollbar.pack(in_=log_inner, side="right", fill="y")

        # 配置 Text 标签颜色
        self.log_text.tag_configure("ok", foreground="#2a7d2a")
        self.log_text.tag_configure("fail", foreground="#cc2222")
        self.log_text.tag_configure("info", foreground="#555555")
        self.log_text.tag_configure("summary", foreground="#1565c0",
                                    font=("Consolas", 9, "bold"))

        # --- 进度条 ---
        self.progress = ttk.Progressbar(self.root, mode="determinate")
        self.progress.pack(fill="x", padx=12, pady=(0, 8))
        self.progress_label = ttk.Label(self.root, text="就绪", foreground="#888")
        self.progress_label.pack(anchor="center", pady=(0, 8))

        # 初始状态
        self._on_mode_change()

    # ---------- 事件处理 ----------

    def _on_mode_change(self):
        if self.is_folder.get():
            self.browse_btn.configure(text="选择文件夹...")
            self.recursive_cb.pack(after=self.path_entry.master, anchor="w", pady=(4, 0))
        else:
            self.browse_btn.configure(text="浏览...")
            self.recursive_cb.pack_forget()
        self.target_path.set("")

    def _on_quality_change(self, *_):
        self.q_label.configure(text=str(self.quality.get()))

    def _on_lossless_change(self):
        if self.lossless.get():
            self.q_scale.configure(state="disabled")
        else:
            self.q_scale.configure(state="normal")

    def _browse_target(self):
        if self.is_folder.get():
            path = filedialog.askdirectory(title="选择图片文件夹")
        else:
            path = filedialog.askopenfilename(
                title="选择图片文件",
                filetypes=[("图片文件", "*.png *.jpg *.jpeg"), ("全部文件", "*.*")],
            )
        if path:
            self.target_path.set(path)

    def _browse_output(self):
        path = filedialog.askdirectory(title="选择输出目录")
        if path:
            self.output_dir.set(path)

    # ---------- 日志 ----------

    def _log(self, text: str, tag: str = ""):
        self.log_text.configure(state="normal")
        self.log_text.insert("end", text + "\n", tag)
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def _clear_log(self):
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", "end")
        self.log_text.configure(state="disabled")

    def _set_ui_state(self, running: bool):
        self._running = running
        widgets = [self.convert_btn, self.browse_btn, self.path_entry, self.out_entry,
                   self.q_scale, self.size_entry, self.recursive_cb]
        for w in widgets:
            w.configure(state="disabled" if running else "normal")
        self.stop_btn.configure(state="normal" if running else "disabled")
        if self.lossless.get():
            self.q_scale.configure(state="disabled")

    # ---------- 转换 ----------

    def _validate(self) -> str | None:
        """校验输入，返回错误信息或 None。"""
        target = self.target_path.get().strip()
        if not target:
            return "请先选择输入文件或文件夹。"
        if not Path(target).exists():
            return f"路径不存在:\n{target}"
        if self.is_folder.get():
            if not Path(target).is_dir():
                return "选择的不是文件夹。"
        else:
            if not Path(target).is_file():
                return "选择的不是文件。"
            if Path(target).suffix.lower() not in SUPPORTED_SUFFIXES:
                return f"不支持的文件类型: {Path(target).suffix}"
        out = self.output_dir.get().strip()
        if not out:
            return "请选择输出目录。"
        max_str = self.max_size.get().strip()
        if max_str:
            try:
                v = int(max_str)
                if v <= 0:
                    return "最大边长必须是正整数。"
            except ValueError:
                return "最大边长必须是整数。"
        return None

    def _start_conversion(self):
        err = self._validate()
        if err:
            messagebox.showwarning("输入错误", err)
            return

        self._set_ui_state(True)
        self._clear_log()
        self.progress["value"] = 0
        self.progress_label.configure(text="正在准备...")

        thread = threading.Thread(target=self._run_conversion, daemon=True)
        thread.start()

    def _stop_conversion(self):
        """请求停止（通过标志位实现）。"""
        self._cancel_flag = True
        self._log("⚠ 正在停止...", "info")

    def _run_conversion(self):
        self._cancel_flag = False

        target = Path(self.target_path.get().strip())
        out_dir = Path(self.output_dir.get().strip())
        quality = self.quality.get()
        lossless = self.lossless.get()
        recursive = self.is_folder.get() and self.recursive.get()
        max_str = self.max_size.get().strip()
        max_size = int(max_str) if max_str else None

        # 确保输出目录存在
        try:
            out_dir.mkdir(parents=True, exist_ok=True)
        except Exception as e:
            self.root.after(0, lambda: self._log(f"[错误] 无法创建输出目录: {e}", "fail"))
            self.root.after(0, lambda: self._set_ui_state(False))
            return

        files = collect_files(target, recursive)
        total = len(files)

        self.root.after(0, lambda: self._log(f"输入: {target}", "info"))
        self.root.after(0, lambda: self._log(f"输出: {out_dir}", "info"))
        self.root.after(0, lambda: self._log(
            f"文件数: {total}  |  质量: {quality}  |  "
            f"模式: {'无损' if lossless else '有损'}"
            f"{'  |  限制: ' + str(max_size) + 'px' if max_size else ''}\n", "info"))

        if total == 0:
            self.root.after(0, lambda: self._log("没有找到支持的图片文件 (.png, .jpg, .jpeg)", "info"))
            self.root.after(0, lambda: self._set_ui_state(False))
            return

        success = fail = 0
        total_orig = total_new = 0

        for i, f in enumerate(files):
            if self._cancel_flag:
                self.root.after(0, lambda: self._log("\n⏹ 用户已停止", "info"))
                break

            ok, msg, orig_sz, new_sz = convert_file(f, out_dir, quality, lossless, max_size)
            tag = "ok" if ok else "fail"
            self.root.after(0, lambda m=msg, t=tag: self._log(f"  {m}", t))

            if ok:
                success += 1
                total_orig += orig_sz
                total_new += new_sz
            else:
                fail += 1

            pct = int((i + 1) / total * 100)
            self.root.after(0, lambda p=pct: self.progress.configure(value=p))
            self.root.after(0,
                            lambda c=i+1, t=total: self.progress_label.configure(
                                text=f"{c}/{t} ({c*100//t}%)"))

        # 总结
        self.root.after(0, lambda: self._log(f"\n{'='*45}", "info"))
        self.root.after(0, lambda: self._log(f"完成: 成功 {success}, 失败 {fail}", "summary"))
        if success > 0:
            saved = (1 - total_new / total_orig) * 100 if total_orig > 0 else 0
            self.root.after(0, lambda: self._log(
                f"总大小: {total_orig/1024:.1f}KB → {total_new/1024:.1f}KB  "
                f"(节省 {saved:.0f}%)", "summary"))

        self.root.after(0, lambda: self._set_ui_state(False))
        self.root.after(0, lambda: self.progress_label.configure(text="就绪"))


# ---------------------------------------------------------------------------
# 入口
# ---------------------------------------------------------------------------

def main():
    root = tk.Tk()

    # 尝试设置图标（不强制）
    try:
        # Windows 上设置应用图标
        if sys.platform == "win32":
            root.iconbitmap(default="")
    except Exception:
        pass

    app = Img2WebpApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
