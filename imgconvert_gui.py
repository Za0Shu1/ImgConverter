#!/usr/bin/env python3
"""
Multi-format Image Converter — GUI

Convert images between PNG, JPG, BMP, TIFF, ICO, SVG, and WEBP.
FreeConvert-inspired modern interface with drag & drop, format selectors,
file list with size comparison, and colour-coded conversion log.
"""

import sys
import threading
from pathlib import Path

# Fix Windows GBK encoding (skip in PyInstaller --windowed mode where stdout is None)
if sys.platform == "win32" and sys.stdout is not None:
    import io
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

# ---- Pillow ----
try:
    from PIL import Image
except ImportError:
    import subprocess
    print("Pillow required, attempting install ...")
    subprocess.check_call([sys.executable, "-m", "pip", "install", "Pillow>=10.0.0"])
    from PIL import Image

# ---- Tkinter ----
import os
import subprocess
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

# ---- Core library ----
from imgconvert_core import (
    FORMAT_REGISTRY,
    WRITABLE_FORMATS,
    ALL_INPUT_EXTENSIONS,
    convert_image,
    collect_files,
    validate_conversion,
    detect_input_format,
    get_format_info,
)

# ---- Drag & drop (optional) ----
try:
    from tkinterdnd2 import DND_FILES, TkinterDnD
    HAS_DND = True
except ImportError:
    HAS_DND = False

# ===================================================================
# Colour / style constants
# ===================================================================

PURPLE       = "#6C5CE7"
PURPLE_LIGHT = "#A29BFE"
PURPLE_DARK  = "#5A4BD1"
PURPLE_BG    = "#F0EDFF"
BG_LIGHT     = "#F8F9FA"
CARD_WHITE   = "#FFFFFF"
TEXT_DARK    = "#2D3436"
TEXT_MUTED   = "#636E72"
SUCCESS_CLR  = "#00B894"
ERROR_CLR    = "#FF6B6B"
WARNING_CLR  = "#E17055"
BORDER_CLR   = "#DFE6E9"

INPUT_FORMATS = [name for name in FORMAT_REGISTRY if FORMAT_REGISTRY[name]["can_read"]]
OUTPUT_FORMATS = [name for name in FORMAT_REGISTRY if FORMAT_REGISTRY[name]["can_write"]]

WIN_WIDTH  = 820
WIN_HEIGHT = 720
WIN_MIN_W  = 680
WIN_MIN_H  = 540


# ===================================================================
# Application
# ===================================================================

class ImgConvertApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("imgconvert — Multi-format Image Converter")
        self.root.geometry(f"{WIN_WIDTH}x{WIN_HEIGHT}")
        self.root.minsize(WIN_MIN_W, WIN_MIN_H)
        self.root.configure(bg=BG_LIGHT)

        # ---- State ----
        self.files: list[Path] = []
        self._running = False
        self._cancel_flag = False

        # ---- Tk variables ----
        self.input_format_var = tk.StringVar(value="Auto")
        self.output_format_var = tk.StringVar(value="WEBP")
        self.output_dir_var = tk.StringVar(value=str(Path.cwd() / "output"))
        self.quality_var = tk.IntVar(value=80)
        self.lossless_var = tk.BooleanVar(value=False)
        self.max_size_var = tk.StringVar(value="")
        self.recursive_var = tk.BooleanVar(value=False)
        self.delete_originals_var = tk.BooleanVar(value=False)
        self.settings_visible = tk.BooleanVar(value=False)

        # ---- Build ----
        self._setup_styles()
        self._build_ui()
        self._setup_drag_drop()

    # ================================================================
    # Styles
    # ================================================================

    def _setup_styles(self):
        style = ttk.Style()
        style.theme_use("clam")

        # --- Accent button (purple) ---
        style.configure(
            "Accent.TButton",
            background=PURPLE, foreground="white",
            borderwidth=0, focusthickness=0,
            padding=(24, 10), font=("Segoe UI", 10, "bold"),
        )
        style.map("Accent.TButton",
                  background=[("active", PURPLE_DARK), ("disabled", "#B2BEC3")])

        # --- Drop zone frame ---
        style.configure(
            "Drop.TFrame",
            background=PURPLE_BG, relief="solid", borderwidth=2,
        )

        # --- Card LabelFrame ---
        style.configure(
            "Card.TLabelframe",
            background=CARD_WHITE, foreground=TEXT_DARK,
            relief="groove", borderwidth=1,
            font=("Segoe UI", 9, "bold"),
        )
        style.configure(
            "Card.TLabelframe.Label",
            background=CARD_WHITE, foreground=TEXT_DARK,
            font=("Segoe UI", 9, "bold"),
        )

        # --- Misc labels ---
        style.configure("Muted.TLabel", foreground=TEXT_MUTED, font=("Segoe UI", 9))
        style.configure("Title.TLabel", foreground=TEXT_DARK, font=("Segoe UI", 16, "bold"))

        # --- Progress bar ---
        style.configure(
            "Purple.Horizontal.TProgressbar",
            background=PURPLE, troughcolor=BORDER_CLR,
            borderwidth=0, lightcolor=PURPLE, darkcolor=PURPLE_DARK,
        )

        # --- Small accent button ---
        style.configure(
            "SmallAccent.TButton",
            background=PURPLE, foreground="white",
            borderwidth=0, padding=(12, 6), font=("Segoe UI", 9),
        )
        style.map("SmallAccent.TButton",
                  background=[("active", PURPLE_DARK), ("disabled", "#B2BEC3")])

    # ================================================================
    # UI Construction
    # ================================================================

    def _build_ui(self):
        main = ttk.Frame(self.root)
        main.pack(fill="both", expand=True, padx=16, pady=(12, 8))

        self._build_drop_zone(main)
        self._build_format_row(main)
        self._build_settings_panel(main)
        self._build_file_list(main)
        self._build_action_row(main)
        self._build_progress(main)
        self._build_log(main)

    # ----------------------------------------------------------------
    # 1. Drop zone
    # ----------------------------------------------------------------

    def _build_drop_zone(self, parent: ttk.Frame):
        self.drop_frame = ttk.Frame(parent, style="Drop.TFrame")
        self.drop_frame.pack(fill="x", pady=(0, 8))

        inner = ttk.Frame(self.drop_frame)
        inner.pack(expand=True, pady=20)

        ttk.Label(
            inner, text="Drag & drop images here",
            font=("Segoe UI", 14), foreground=TEXT_MUTED,
        ).pack()

        ttk.Label(
            inner, text="or",
            font=("Segoe UI", 10), foreground=TEXT_MUTED,
        ).pack(pady=2)

        self.choose_btn = ttk.Button(
            inner, text="+  Choose Files",
            style="Accent.TButton",
            command=self._choose_files,
        )
        self.choose_btn.pack(pady=6)

        fmt_names = ", ".join(INPUT_FORMATS)
        ttk.Label(
            inner,
            text=f"Supported: {fmt_names}",
            font=("Segoe UI", 8), foreground=TEXT_MUTED,
        ).pack()

        self.file_count_label = ttk.Label(
            inner, text="",
            foreground=PURPLE, font=("Segoe UI", 9, "bold"),
        )
        self.file_count_label.pack(pady=(2, 0))

    # ----------------------------------------------------------------
    # 2. Format selector row
    # ----------------------------------------------------------------

    def _build_format_row(self, parent: ttk.Frame):
        card = ttk.LabelFrame(parent, text="Convert", style="Card.TLabelframe")
        card.pack(fill="x", pady=(0, 6))
        card.columnconfigure(0, weight=1)

        inner = ttk.Frame(card)
        inner.pack(fill="x", padx=10, pady=8)

        # Left: format selectors
        fmt_frame = ttk.Frame(inner)
        fmt_frame.pack(side="left")

        ttk.Label(fmt_frame, text="From:", font=("Segoe UI", 9)).pack(side="left")
        self.input_combo = ttk.Combobox(
            fmt_frame, values=["Auto"] + INPUT_FORMATS,
            state="readonly", width=8,
            textvariable=self.input_format_var,
        )
        self.input_combo.pack(side="left", padx=4)

        ttk.Label(
            fmt_frame, text="→", font=("Segoe UI", 12, "bold"),
            foreground=PURPLE,
        ).pack(side="left", padx=4)

        ttk.Label(fmt_frame, text="To:", font=("Segoe UI", 9)).pack(side="left")
        self.output_combo = ttk.Combobox(
            fmt_frame, values=OUTPUT_FORMATS,
            state="readonly", width=8,
            textvariable=self.output_format_var,
        )
        self.output_combo.pack(side="left", padx=4)
        self.output_combo.bind("<<ComboboxSelected>>", self._on_format_change)

        # Separator
        sep = ttk.Separator(inner, orient="vertical")
        sep.pack(side="left", fill="y", padx=12)

        # Right: output dir + checkboxes
        right = ttk.Frame(inner)
        right.pack(side="left", fill="x", expand=True)

        out_row = ttk.Frame(right)
        out_row.pack(fill="x")
        ttk.Label(out_row, text="Output:", font=("Segoe UI", 9)).pack(side="left")
        out_entry = ttk.Entry(out_row, textvariable=self.output_dir_var, width=30)
        out_entry.pack(side="left", fill="x", expand=True, padx=4)
        ttk.Button(out_row, text="Browse...", command=self._browse_output).pack(side="left", padx=(0, 4))
        ttk.Button(out_row, text="Open", command=self._open_output_dir).pack(side="left")

        cb_row = ttk.Frame(right)
        cb_row.pack(fill="x", pady=(2, 0))
        ttk.Checkbutton(
            cb_row, text="Recursive", variable=self.recursive_var,
        ).pack(side="left", padx=(0, 12))
        ttk.Checkbutton(
            cb_row, text="Delete originals", variable=self.delete_originals_var,
        ).pack(side="left")

    # ----------------------------------------------------------------
    # 3. Settings panel (collapsible)
    # ----------------------------------------------------------------

    def _build_settings_panel(self, parent: ttk.Frame):
        self.settings_card = ttk.LabelFrame(parent, text="Settings", style="Card.TLabelframe")
        self.settings_card.pack(fill="x", pady=(0, 6))

        # Toggle button
        self.settings_toggle = ttk.Button(
            self.settings_card, text="▼ Show settings",
            command=self._toggle_settings,
        )
        self.settings_toggle.pack(anchor="w", padx=8, pady=4)

        # Collapsible content
        self.settings_inner = ttk.Frame(self.settings_card)

        # -- Quality --
        q_row = ttk.Frame(self.settings_inner)
        q_row.pack(fill="x", padx=8, pady=2)
        ttk.Label(q_row, text="Quality:", font=("Segoe UI", 9)).pack(side="left")
        self.q_scale = ttk.Scale(
            q_row, from_=1, to=100, variable=self.quality_var,
            orient="horizontal", command=self._on_quality_change,
        )
        self.q_scale.pack(side="left", fill="x", expand=True, padx=8)
        self.q_label = ttk.Label(q_row, text="80", width=4, font=("Segoe UI", 9))
        self.q_label.pack(side="left")

        # -- Lossless --
        self.lossless_cb = ttk.Checkbutton(
            self.settings_inner, text="Lossless compression",
            variable=self.lossless_var, command=self._on_lossless_change,
        )
        self.lossless_cb.pack(anchor="w", padx=8, pady=2)

        # -- Max dimension --
        size_row = ttk.Frame(self.settings_inner)
        size_row.pack(fill="x", padx=8, pady=2)
        ttk.Label(size_row, text="Max dimension (px):", font=("Segoe UI", 9)).pack(side="left")
        self.size_entry = ttk.Entry(size_row, textvariable=self.max_size_var, width=8)
        self.size_entry.pack(side="left", padx=6)
        ttk.Label(size_row, text="0 = no limit", style="Muted.TLabel").pack(side="left")

        # Settings start hidden
        # (content frame exists but is not packed)

    def _toggle_settings(self):
        if self.settings_visible.get():
            self.settings_inner.pack_forget()
            self.settings_visible.set(False)
            self.settings_toggle.configure(text="▼ Show settings")
        else:
            self.settings_inner.pack(fill="x", pady=(0, 8))
            self.settings_visible.set(True)
            self.settings_toggle.configure(text="▲ Hide settings")

    # ----------------------------------------------------------------
    # 4. File list
    # ----------------------------------------------------------------

    def _build_file_list(self, parent: ttk.Frame):
        card = ttk.LabelFrame(parent, text="Files (0)", style="Card.TLabelframe")
        card.pack(fill="both", expand=True, pady=(0, 6))

        columns = {
            "#0":       {"text": "",   "width": 0,  "stretch": False},
            "filename": {"text": "Filename", "width": 200, "stretch": True},
            "format":   {"text": "Format",   "width": 60,  "stretch": False},
            "size":     {"text": "Size",     "width": 80,  "stretch": False},
            "new_size": {"text": "New Size", "width": 80,  "stretch": False},
            "savings":  {"text": "Save",     "width": 60,  "stretch": False},
        }

        self.file_tree = ttk.Treeview(
            card, columns=list(columns.keys()),
            show="tree headings", height=6,
            selectmode="extended",
        )

        for col_id, col_def in columns.items():
            if col_id == "#0":
                self.file_tree.column(col_id, width=col_def["width"], stretch=col_def["stretch"])
            else:
                self.file_tree.heading(col_id, text=col_def["text"])
                self.file_tree.column(
                    col_id, width=col_def["width"],
                    minwidth=30, stretch=col_def["stretch"],
                )

        scrollbar = ttk.Scrollbar(card, orient="vertical", command=self.file_tree.yview)
        self.file_tree.configure(yscrollcommand=scrollbar.set)
        self.file_tree.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

        # Clear button
        btn_row = ttk.Frame(card)
        btn_row.pack(fill="x", padx=4, pady=2)
        ttk.Button(btn_row, text="Clear List", command=self._clear_files).pack(side="left")

    # ----------------------------------------------------------------
    # 5. Action buttons
    # ----------------------------------------------------------------

    def _build_action_row(self, parent: ttk.Frame):
        row = ttk.Frame(parent)
        row.pack(fill="x", pady=(0, 4))

        self.convert_btn = ttk.Button(
            row, text="▶  Convert All",
            style="Accent.TButton",
            command=self._start_conversion,
        )
        self.convert_btn.pack(side="left", padx=(0, 8))

        self.stop_btn = ttk.Button(
            row, text="■  Stop",
            state="disabled",
            command=self._stop_conversion,
        )
        self.stop_btn.pack(side="left", padx=(0, 8))

        self.clear_log_btn = ttk.Button(
            row, text="Clear Log",
            command=self._clear_log,
        )
        self.clear_log_btn.pack(side="left")

    # ----------------------------------------------------------------
    # 6. Progress bar
    # ----------------------------------------------------------------

    def _build_progress(self, parent: ttk.Frame):
        self.progress = ttk.Progressbar(
            parent, mode="determinate",
            style="Purple.Horizontal.TProgressbar",
        )
        self.progress.pack(fill="x", pady=(0, 2))

        self.progress_label = ttk.Label(
            parent, text="Ready",
            style="Muted.TLabel",
        )
        self.progress_label.pack(anchor="center")

    # ----------------------------------------------------------------
    # 7. Log area
    # ----------------------------------------------------------------

    def _build_log(self, parent: ttk.Frame):
        card = ttk.LabelFrame(parent, text="Conversion Log", style="Card.TLabelframe")
        card.pack(fill="both", expand=False, pady=(4, 0))

        inner = ttk.Frame(card)
        inner.pack(fill="both", expand=True, padx=2, pady=2)

        self.log_text = tk.Text(
            inner, wrap="word", height=7,
            font=("Consolas", 9), relief="flat",
            borderwidth=0, state="disabled",
            bg="#FAFAFA",
        )
        log_scroll = ttk.Scrollbar(inner, orient="vertical", command=self.log_text.yview)
        self.log_text.configure(yscrollcommand=log_scroll.set)
        self.log_text.pack(side="left", fill="both", expand=True)
        log_scroll.pack(side="right", fill="y")

        # Colour tags
        self.log_text.tag_configure("ok", foreground=SUCCESS_CLR)
        self.log_text.tag_configure("fail", foreground=ERROR_CLR)
        self.log_text.tag_configure("info", foreground=TEXT_MUTED)
        self.log_text.tag_configure("summary", foreground=PURPLE_DARK,
                                     font=("Consolas", 9, "bold"))
        self.log_text.tag_configure("warning", foreground=WARNING_CLR)

    # ================================================================
    # Drag & drop
    # ================================================================

    def _setup_drag_drop(self):
        if not HAS_DND:
            return
        try:
            # Register the drop frame AND its inner content for DnD
            self.drop_frame.drop_target_register(DND_FILES)
            self.drop_frame.dnd_bind("<<DropEnter>>", self._on_drag_enter)
            self.drop_frame.dnd_bind("<<DropLeave>>", self._on_drag_leave)
            self.drop_frame.dnd_bind("<<Drop>>", self._on_drop)
            self._log("Drag & drop enabled", "info")
        except Exception as e:
            self._log(f"Drag & drop unavailable: {e}", "info")

    def _on_drag_enter(self, event):
        try:
            self.drop_frame.configure(style="Drop.TFrame")
        except Exception:
            pass
        return event.action if hasattr(event, "action") else "copy"

    def _on_drag_leave(self, event):
        try:
            self.drop_frame.configure(style="Drop.TFrame")
        except Exception:
            pass

    def _on_drop(self, event):
        try:
            raw = event.data
            paths = self._parse_drop_data(raw)

            added = 0
            for p in paths:
                path = Path(p.strip())
                if not path.exists():
                    continue
                if detect_input_format(path) and path not in self.files:
                    self.files.append(path)
                    added += 1

            if added:
                self._refresh_file_list()
                self._log(f"+ {added} file(s) added via drop", "info")
        except Exception as e:
            self._log(f"Drop error: {e}", "fail")

        try:
            self.drop_frame.configure(style="Drop.TFrame")
        except Exception:
            pass

    @staticmethod
    def _parse_drop_data(data: str) -> list[str]:
        """Parse tkinterdnd2 drop data into a list of file paths.

        Handles Windows brace-wrapped paths with spaces, null terminators,
        and mixed line terminators.
        """
        import re

        # Remove null chars and normalise line endings
        data = data.replace("\0", "\n").replace("\r\n", "\n").replace("\r", "\n")

        # Try brace-wrapped paths first: {C:\path\a.png} {C:\path\b.png}
        if "{" in data:
            matches = re.findall(r'\{(.+?)\}', data)
            if matches:
                return [m.strip() for m in matches]

        # Try newline-separated
        lines = [s.strip() for s in data.split("\n") if s.strip()]
        if lines and all(("." in l or "\\" in l or "/" in l) for l in lines):
            return lines

        # Fallback: space-separated (fragile with paths containing spaces)
        return [p for p in data.split() if "." in p or "\\" in p or "/" in p]

    # ================================================================
    # File selection
    # ================================================================

    def _choose_files(self):
        exts = ["*" + e for e in sorted(ALL_INPUT_EXTENSIONS)]
        pattern = " ".join(exts)
        filetypes = [
            ("All supported images", pattern),
            ("All files", "*.*"),
        ]

        selected = filedialog.askopenfilenames(
            title="Choose image files",
            filetypes=filetypes,
        )
        if not selected:
            return

        added = 0
        for p in selected:
            path = Path(p)
            if detect_input_format(path) and path not in self.files:
                self.files.append(path)
                added += 1

        if added:
            self._refresh_file_list()
            self._log(f"+ {added} file(s) added", "info")

    def _clear_files(self):
        self.files.clear()
        self._refresh_file_list()

    def _browse_output(self):
        path = filedialog.askdirectory(title="Select output directory")
        if path:
            self.output_dir_var.set(path)

    def _open_output_dir(self):
        """Open the output directory in the system file explorer."""
        out_dir = Path(self.output_dir_var.get().strip())
        out_dir.mkdir(parents=True, exist_ok=True)
        path = str(out_dir.resolve())
        try:
            if sys.platform == "win32":
                os.startfile(path)
            elif sys.platform == "darwin":
                subprocess.run(["open", path])
            else:
                subprocess.run(["xdg-open", path])
        except Exception as e:
            messagebox.showwarning("Error", f"Cannot open folder:\n{e}")

    # ================================================================
    # File list rendering
    # ================================================================

    def _refresh_file_list(self):
        # Clear
        for item in self.file_tree.get_children():
            self.file_tree.delete(item)

        for f in self.files:
            fmt = detect_input_format(f) or "?"
            size_kb = f.stat().st_size / 1024
            if size_kb < 1024:
                size_str = f"{size_kb:.1f} KB"
            else:
                size_str = f"{size_kb / 1024:.1f} MB"

            self.file_tree.insert(
                "", "end", iid=str(f),
                values=(f.name, fmt, size_str, "--", "--"),
            )

        # Update card label
        card = self.file_tree.master
        card.configure(text=f"Files ({len(self.files)})")
        self.file_count_label.configure(
            text=f"{len(self.files)} file{'s' if len(self.files) != 1 else ''} selected"
            if self.files else ""
        )

    def _update_file_result(self, src_path: Path, new_size: int, orig_size: int):
        """Update a file's row with conversion results (called from main thread)."""
        item_id = str(src_path)
        if not self.file_tree.exists(item_id):
            return

        new_kb = new_size / 1024
        if new_kb < 1024:
            new_str = f"{new_kb:.1f} KB"
        else:
            new_str = f"{new_kb / 1024:.1f} MB"

        if orig_size > 0:
            pct = (1 - new_size / orig_size) * 100
            sign = "-" if pct >= 0 else "+"
            save_str = f"{sign}{abs(pct):.0f}%"
        else:
            save_str = "--"

        self.file_tree.set(item_id, "new_size", new_str)
        self.file_tree.set(item_id, "savings", save_str)

    # ================================================================
    # Format-aware UI updates
    # ================================================================

    def _on_format_change(self, event=None):
        """Toggle settings based on selected output format."""
        fmt = self.output_format_var.get().upper()
        info = get_format_info(fmt)
        if info is None:
            return

        has_quality = info["save_params"]["quality_param"] is not None
        if has_quality:
            self.q_scale.configure(state="normal")
            # Restore quality label
            self.q_label.configure(text=str(self.quality_var.get()))
        else:
            self.q_scale.configure(state="disabled")
            self.q_label.configure(text="N/A")

        # Lossless only for WEBP
        if fmt == "WEBP":
            self.lossless_cb.configure(state="normal")
        else:
            self.lossless_var.set(False)
            self.lossless_cb.configure(state="disabled")

    def _on_quality_change(self, *_):
        self.q_label.configure(text=str(self.quality_var.get()))

    def _on_lossless_change(self):
        if self.lossless_var.get():
            self.q_scale.configure(state="disabled")
        else:
            fmt = self.output_format_var.get().upper()
            info = get_format_info(fmt)
            if info and info["save_params"]["quality_param"] is not None:
                self.q_scale.configure(state="normal")

    # ================================================================
    # Logging
    # ================================================================

    def _log(self, text: str, tag: str = ""):
        self.log_text.configure(state="normal")
        self.log_text.insert("end", text + "\n", tag)
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def _clear_log(self):
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", "end")
        self.log_text.configure(state="disabled")

    # ================================================================
    # UI state management
    # ================================================================

    def _set_ui_state(self, running: bool):
        self._running = running
        disable_on_run = [
            self.convert_btn, self.choose_btn,
            self.input_combo, self.output_combo,
            self.q_scale, self.size_entry,
            self.lossless_cb,
        ]
        for w in disable_on_run:
            try:
                w.configure(state="disabled" if running else "normal")
            except Exception:
                pass

        self.stop_btn.configure(state="normal" if running else "disabled")

        # Re-apply format-aware state
        if not running:
            self._on_format_change()
            if self.lossless_var.get():
                self.q_scale.configure(state="disabled")

    # ================================================================
    # Validation
    # ================================================================

    def _validate(self) -> str | None:
        if not self.files:
            return "No files selected. Choose files or drag & drop them."

        out = self.output_dir_var.get().strip()
        if not out:
            return "Please select an output directory."

        fmt = self.output_format_var.get().strip()
        err = validate_conversion(fmt)
        if err:
            return err

        max_str = self.max_size_var.get().strip()
        if max_str:
            try:
                v = int(max_str)
                if v <= 0:
                    return "Max dimension must be a positive integer."
            except ValueError:
                return "Max dimension must be an integer."

        return None

    # ================================================================
    # Conversion
    # ================================================================

    def _start_conversion(self):
        err = self._validate()
        if err:
            messagebox.showwarning("Validation Error", err)
            return

        self._set_ui_state(True)
        self._clear_log()
        self.progress["value"] = 0
        self.progress_label.configure(text="Preparing...")

        thread = threading.Thread(target=self._run_conversion, daemon=True)
        thread.start()

    def _stop_conversion(self):
        self._cancel_flag = True
        self._log("⏹  Stopping after current file...", "warning")

    def _run_conversion(self):
        self._cancel_flag = False

        output_format = self.output_format_var.get().upper()
        out_dir = Path(self.output_dir_var.get().strip())
        quality = self.quality_var.get()
        lossless = self.lossless_var.get()
        max_str = self.max_size_var.get().strip()
        max_size = int(max_str) if max_str else None
        delete_orig = self.delete_originals_var.get()

        # Ensure output directory exists
        try:
            out_dir.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            self.root.after(0, lambda: self._log(f"[ERROR] Cannot create output dir: {e}", "fail"))
            self.root.after(0, lambda: self._set_ui_state(False))
            return

        total = len(self.files)

        self.root.after(0, lambda: self._log(
            f"Format: → {output_format}  |  "
            f"Quality: {quality}{' (lossless)' if lossless else ''}  |  "
            f"Files: {total}"
            f"{'  |  Max: ' + str(max_size) + 'px' if max_size else ''}",
            "info",
        ))
        self.root.after(0, lambda: self._log(f"Output: {out_dir}\n", "info"))

        ok_count = fail_count = 0
        total_orig = total_new = 0

        for i, f in enumerate(self.files):
            if self._cancel_flag:
                self.root.after(0, lambda: self._log("\n⏹  Stopped by user", "warning"))
                break

            ok, msg, orig_sz, new_sz = convert_image(
                f, out_dir,
                output_format=output_format,
                quality=quality,
                lossless=lossless,
                max_size=max_size,
                delete_original=delete_orig,
            )

            tag = "ok" if ok else "fail"
            self.root.after(0, lambda m=msg, t=tag: self._log(f"  {m}", t))

            if ok:
                ok_count += 1
                total_orig += orig_sz
                total_new += new_sz
                self.root.after(0, lambda p=f, ns=new_sz, os=orig_sz: self._update_file_result(p, ns, os))
            else:
                fail_count += 1

            pct = int((i + 1) / total * 100)
            self.root.after(0, lambda p=pct: self.progress.configure(value=p))
            self.root.after(
                0,
                lambda c=i + 1, t=total: self.progress_label.configure(
                    text=f"{c}/{t} ({c * 100 // t}%)"
                ),
            )

        # ---- Summary ----
        self.root.after(0, lambda: self._log(f"\n{'─' * 48}", "info"))
        self.root.after(0, lambda: self._log(
            f"Complete: {ok_count} succeeded, {fail_count} failed", "summary",
        ))
        if ok_count > 0:
            saved = (1 - total_new / total_orig) * 100 if total_orig > 0 else 0
            self.root.after(0, lambda: self._log(
                f"Size: {total_orig / 1024:.1f} KB → {total_new / 1024:.1f} KB"
                f"  (saved {saved:.0f}%)",
                "summary",
            ))

        self.root.after(0, lambda: self._set_ui_state(False))
        self.root.after(0, lambda: self.progress_label.configure(text="Ready"))


# ===================================================================
# Entry point
# ===================================================================

def main():
    if HAS_DND:
        root = TkinterDnD.Tk()
    else:
        root = tk.Tk()

    # Attempt window icon (Windows)
    try:
        if sys.platform == "win32":
            root.iconbitmap(default="")
    except Exception:
        pass

    app = ImgConvertApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
