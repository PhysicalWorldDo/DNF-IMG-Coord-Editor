from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from PIL import Image, ImageTk

from .autosave import default_autosave_path, default_origin_backup_path, update_origin_backup
from .dnflib_runtime import DnfLib, FMT_LINK, FMT_NAMES
from .editor_state import CoordinateEditState, FrameRecord
from .img_patch import parse_frame_xy_slots, patch_npk_entry_img_xy


@dataclass
class EntryView:
    index: int
    name: str
    offset: int
    size: int


class ImgCoordEditorApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("DNF IMG 坐标编辑器")
        self.geometry("1320x820")
        self.minsize(1080, 680)

        self._lib: DnfLib | None = None
        self._npk_ptr = None
        self._img_ptr = None
        self._npk_path: Path | None = None
        self._npk_bytes = b""
        self._autosave_path: Path | None = None
        self._origin_backup_path: Path | None = None
        self._autosave_bytes = b""
        self._entries: list[EntryView] = []
        self._visible_entries: list[EntryView] = []
        self._modified_entry_indices: set[int] = set()
        self._entry_updates: dict[int, dict[int, tuple[int, int]]] = {}
        self._current_entry: EntryView | None = None
        self._state: CoordinateEditState | None = None
        self._current_frame = -1

        self._image_refs: list[ImageTk.PhotoImage] = []
        self._zoom_factor = 1.0
        self._pan_x = 0.0
        self._pan_y = 0.0
        self._view = (1.0, 0.0, 0.0)
        self._drag = None
        self._pan_drag = None
        self._edge_lock_var = tk.BooleanVar(value=False)

        self._build_style()
        self._build_ui()
        self._load_library()

    def _build_style(self) -> None:
        style = ttk.Style(self)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure(".", font=("Microsoft YaHei UI", 9))
        style.configure("TFrame", background="#f4f6f8")
        style.configure("Panel.TFrame", background="#ffffff")
        style.configure("Toolbar.TFrame", background="#eef2f5")
        style.configure("TLabel", background="#f4f6f8", foreground="#1f2933")
        style.configure("Panel.TLabel", background="#ffffff", foreground="#1f2933")
        style.configure("Muted.TLabel", background="#ffffff", foreground="#637381")
        style.configure("Accent.TButton", padding=(10, 5))
        style.map("Treeview", background=[("selected", "#d8e8ff")])

    def _build_ui(self) -> None:
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)

        toolbar = ttk.Frame(self, style="Toolbar.TFrame", padding=(10, 8))
        toolbar.grid(row=0, column=0, sticky="ew")
        toolbar.columnconfigure(3, weight=1)

        ttk.Button(toolbar, text="打开 NPK", command=self._open_npk).grid(row=0, column=0, padx=(0, 6))
        ttk.Button(toolbar, text="保存副本", command=self._save_copy).grid(row=0, column=1, padx=6)
        ttk.Button(toolbar, text="重置全部", command=self._reset_all).grid(row=0, column=2, padx=6)
        self._status_var = tk.StringVar(value="就绪")
        ttk.Label(toolbar, textvariable=self._status_var, anchor="e").grid(row=0, column=3, sticky="ew", padx=(16, 0))

        paned = ttk.PanedWindow(self, orient=tk.HORIZONTAL)
        paned.grid(row=1, column=0, sticky="nsew")

        left = ttk.Frame(paned, style="Panel.TFrame", padding=10)
        right = ttk.Frame(paned, style="Panel.TFrame", padding=10)
        paned.add(left, weight=0)
        paned.add(right, weight=1)

        self._build_left(left)
        self._build_right(right)

    def _build_left(self, parent: ttk.Frame) -> None:
        parent.columnconfigure(0, weight=1)
        parent.rowconfigure(3, weight=1)
        parent.rowconfigure(6, weight=2)

        self._npk_info_var = tk.StringVar(value="未打开 NPK")
        ttk.Label(parent, textvariable=self._npk_info_var, style="Panel.TLabel").grid(row=0, column=0, sticky="ew")

        self._filter_var = tk.StringVar()
        self._filter_var.trace_add("write", lambda *_: self._refresh_entry_list())
        filter_entry = ttk.Entry(parent, textvariable=self._filter_var)
        filter_entry.grid(row=1, column=0, sticky="ew", pady=(8, 6))
        filter_entry.insert(0, "")

        entry_frame = ttk.Frame(parent, style="Panel.TFrame")
        entry_frame.grid(row=2, column=0, rowspan=2, sticky="nsew")
        entry_frame.columnconfigure(0, weight=1)
        entry_frame.rowconfigure(0, weight=1)

        self._entry_list = tk.Listbox(
            entry_frame,
            height=11,
            exportselection=False,
            activestyle="dotbox",
            borderwidth=1,
            relief="solid",
            selectbackground="#d8e8ff",
            selectforeground="#172b4d",
            font=("Consolas", 9),
        )
        entry_scroll = ttk.Scrollbar(entry_frame, command=self._entry_list.yview)
        self._entry_list.configure(yscrollcommand=entry_scroll.set)
        self._entry_list.grid(row=0, column=0, sticky="nsew")
        entry_scroll.grid(row=0, column=1, sticky="ns")
        self._entry_list.bind("<<ListboxSelect>>", self._on_entry_selected)

        ttk.Label(parent, text="帧", style="Panel.TLabel").grid(row=4, column=0, sticky="w", pady=(12, 4))
        frame_box = ttk.Frame(parent, style="Panel.TFrame")
        frame_box.grid(row=5, column=0, rowspan=2, sticky="nsew")
        frame_box.columnconfigure(0, weight=1)
        frame_box.rowconfigure(0, weight=1)

        columns = ("idx", "fmt", "xy", "delta", "size", "canvas", "status")
        self._frame_tree = ttk.Treeview(frame_box, columns=columns, show="headings", selectmode="extended", height=15)
        headings = {
            "idx": "帧",
            "fmt": "格式",
            "xy": "x,y",
            "delta": "Δ",
            "size": "图像",
            "canvas": "帧域",
            "status": "状态",
        }
        widths = {"idx": 42, "fmt": 76, "xy": 76, "delta": 70, "size": 70, "canvas": 70, "status": 58}
        for col in columns:
            self._frame_tree.heading(col, text=headings[col])
            self._frame_tree.column(col, width=widths[col], anchor="center", stretch=False)
        self._frame_tree.tag_configure("dirty", background="#fff3cd")
        self._frame_tree.tag_configure("link", foreground="#8492a6")
        frame_scroll = ttk.Scrollbar(frame_box, command=self._frame_tree.yview)
        self._frame_tree.configure(yscrollcommand=frame_scroll.set)
        self._frame_tree.grid(row=0, column=0, sticky="nsew")
        frame_scroll.grid(row=0, column=1, sticky="ns")
        self._frame_tree.bind("<<TreeviewSelect>>", self._on_frame_selected)

    def _build_right(self, parent: ttk.Frame) -> None:
        parent.columnconfigure(0, weight=1)
        parent.columnconfigure(1, weight=0)
        parent.rowconfigure(1, weight=1)

        top = ttk.Frame(parent, style="Panel.TFrame")
        top.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 8))
        top.columnconfigure(5, weight=1)

        self._show_original = tk.BooleanVar(value=True)
        ttk.Checkbutton(top, text="显示原位置", variable=self._show_original, command=self._redraw_canvas).grid(row=0, column=0, padx=(0, 10))
        ttk.Checkbutton(top, text="边缘锁定", variable=self._edge_lock_var).grid(row=0, column=1, padx=(0, 10))
        ttk.Button(top, text="适应", width=7, command=self._fit_view).grid(row=0, column=2, padx=3)
        ttk.Button(top, text="放大", width=7, command=lambda: self._zoom(1.18)).grid(row=0, column=3, padx=3)
        ttk.Button(top, text="缩小", width=7, command=lambda: self._zoom(1 / 1.18)).grid(row=0, column=4, padx=3)
        self._coord_var = tk.StringVar(value="")
        ttk.Label(top, textvariable=self._coord_var, style="Panel.TLabel", anchor="e").grid(row=0, column=5, sticky="ew")

        self._canvas = tk.Canvas(parent, bg="#f7f9fb", highlightthickness=1, highlightbackground="#d9e2ec", cursor="crosshair")
        self._canvas.grid(row=1, column=0, sticky="nsew")
        self._canvas.bind("<Configure>", lambda _event: self._redraw_canvas())
        self._canvas.bind("<Motion>", self._on_canvas_motion)
        self._canvas.bind("<ButtonPress-1>", self._on_canvas_press)
        self._canvas.bind("<B1-Motion>", self._on_canvas_drag)
        self._canvas.bind("<ButtonRelease-1>", self._on_canvas_release)
        self._canvas.bind("<ButtonPress-3>", self._on_pan_press)
        self._canvas.bind("<B3-Motion>", self._on_pan_drag)
        self._canvas.bind("<MouseWheel>", self._on_mousewheel)

        inspector = ttk.Frame(parent, style="Panel.TFrame", padding=(12, 0, 0, 0))
        inspector.grid(row=1, column=1, sticky="ns")
        inspector.columnconfigure(1, weight=1)

        self._frame_info_var = tk.StringVar(value="未选择帧")
        ttk.Label(inspector, textvariable=self._frame_info_var, style="Panel.TLabel", wraplength=240).grid(row=0, column=0, columnspan=3, sticky="ew", pady=(0, 10))

        self._x_var = tk.StringVar()
        self._y_var = tk.StringVar()
        self._dx_var = tk.StringVar(value="0")
        self._dy_var = tk.StringVar(value="0")
        self._make_labeled_entry(inspector, 1, "X", self._x_var)
        self._make_labeled_entry(inspector, 2, "Y", self._y_var)
        ttk.Button(inspector, text="应用坐标", command=self._apply_xy).grid(row=3, column=0, columnspan=3, sticky="ew", pady=(6, 12))

        ttk.Separator(inspector).grid(row=4, column=0, columnspan=3, sticky="ew", pady=8)
        self._make_labeled_entry(inspector, 5, "dX", self._dx_var)
        self._make_labeled_entry(inspector, 6, "dY", self._dy_var)
        ttk.Button(inspector, text="移动选中帧", command=self._move_selected_by_inputs).grid(row=7, column=0, columnspan=3, sticky="ew", pady=(6, 4))
        ttk.Button(inspector, text="移动全部帧", command=self._move_all_by_inputs).grid(row=8, column=0, columnspan=3, sticky="ew", pady=4)
        ttk.Button(inspector, text="重置选中帧", command=self._reset_selected).grid(row=9, column=0, columnspan=3, sticky="ew", pady=(12, 4))

        ttk.Separator(inspector).grid(row=10, column=0, columnspan=3, sticky="ew", pady=8)
        self._dirty_var = tk.StringVar(value="未修改")
        ttk.Label(inspector, textvariable=self._dirty_var, style="Muted.TLabel").grid(row=11, column=0, columnspan=3, sticky="ew")

    def _make_labeled_entry(self, parent: ttk.Frame, row: int, label: str, variable: tk.StringVar) -> None:
        ttk.Label(parent, text=label, style="Panel.TLabel").grid(row=row, column=0, sticky="w", pady=3)
        entry = ttk.Entry(parent, textvariable=variable, width=10, justify="right")
        entry.grid(row=row, column=1, columnspan=2, sticky="ew", pady=3)

    def _load_library(self) -> None:
        try:
            self._lib = DnfLib()
            self._status_var.set(f"dnflib: {self._lib.dll_path}")
        except Exception as exc:
            self._lib = None
            self._status_var.set("dnflib.dll 未加载")
            self.after(200, lambda: messagebox.showerror("dnflib.dll 未加载", str(exc)))

    def _open_npk(self) -> None:
        if self._lib is None:
            self._load_library()
            if self._lib is None:
                return
        path = filedialog.askopenfilename(title="打开 NPK", filetypes=[("NPK 文件", "*.npk"), ("所有文件", "*.*")])
        if not path:
            return
        self._load_npk(Path(path))

    def _load_npk(self, path: Path) -> None:
        self._free_current()
        try:
            assert self._lib is not None
            self._npk_ptr = self._lib.npk_open_file(path)
            entries = self._lib.npk_entries(self._npk_ptr)
            self._npk_bytes = path.read_bytes()
        except Exception as exc:
            messagebox.showerror("打开失败", str(exc))
            return

        self._npk_path = path
        self._autosave_path = default_autosave_path(path)
        self._origin_backup_path = default_origin_backup_path(path)
        self._autosave_bytes = self._npk_bytes
        self._modified_entry_indices.clear()
        self._entry_updates.clear()
        self._entries = [EntryView(i, entry.name_str, entry.offset, entry.size) for i, entry in enumerate(entries)]
        self._npk_info_var.set(f"{path.name}  |  {len(self._entries)} 个 IMG  |  自动保存: {self._autosave_path.name}")
        self._status_var.set(f"已打开: {path}")
        self._refresh_entry_list()

    def _refresh_entry_list(self) -> None:
        text = self._filter_var.get().strip().lower()
        self._visible_entries = [entry for entry in self._entries if not text or text in entry.name.lower()]
        self._entry_list.delete(0, tk.END)
        selected_row = None
        selected_entry_index = self._current_entry.index if self._current_entry else None
        for row, entry in enumerate(self._visible_entries):
            marker = "* " if entry.index in self._modified_entry_indices else "  "
            self._entry_list.insert(tk.END, f"{marker}{entry.index:04d}  {entry.name}")
            if entry.index in self._modified_entry_indices:
                self._entry_list.itemconfig(row, background="#fff3cd", foreground="#7c2d12")
            if entry.index == selected_entry_index:
                selected_row = row
        if selected_row is not None:
            self._entry_list.selection_set(selected_row)
            self._entry_list.see(selected_row)

    def _on_entry_selected(self, _event=None) -> None:
        sel = self._entry_list.curselection()
        if not sel:
            return
        self._load_img_entry(self._visible_entries[sel[0]])

    def _load_img_entry(self, entry: EntryView) -> None:
        self._free_img()
        try:
            assert self._lib is not None and self._npk_ptr is not None
            self._img_ptr = self._lib.npk_read_img(self._npk_ptr, entry.index)
            raw = self._npk_bytes[entry.offset : entry.offset + entry.size]
            slots = {slot.frame_index: slot for slot in parse_frame_xy_slots(raw)}
            img = self._img_ptr.contents
            records: list[FrameRecord] = []
            for index in range(img.frame_count):
                frame = img.frames[index]
                slot = slots.get(index)
                editable = slot is not None and frame.format != FMT_LINK
                rgba = None
                width = frame.w
                height = frame.h
                if editable:
                    try:
                        rgba, width, height = self._lib.image_decode(self._img_ptr, index)
                    except Exception:
                        rgba = None
                records.append(
                    FrameRecord(
                        index=index,
                        format=int(frame.format),
                        compress=int(frame.compress),
                        width=int(width if width > 0 else frame.w),
                        height=int(height if height > 0 else frame.h),
                        canvas_width=int(frame.mw),
                        canvas_height=int(frame.mh),
                        original_x=int(slot.x if slot else frame.x),
                        original_y=int(slot.y if slot else frame.y),
                        link_index=int(frame.link_index),
                        editable=editable,
                        rgba=rgba,
                    )
                )
            for frame_index, (x, y) in self._entry_updates.get(entry.index, {}).items():
                if 0 <= frame_index < len(records) and records[frame_index].editable:
                    records[frame_index].current_x = x
                    records[frame_index].current_y = y
        except Exception as exc:
            messagebox.showerror("读取失败", str(exc))
            return

        self._current_entry = entry
        self._state = CoordinateEditState(records)
        self._current_frame = 0 if records else -1
        self._zoom_factor = 1.0
        self._pan_x = 0.0
        self._pan_y = 0.0
        self._load_frame_tree()
        if records:
            self._frame_tree.selection_set("0")
            self._frame_tree.focus("0")
        self._status_var.set(f"已加载 IMG: {entry.name}")
        self._redraw_canvas()
        self._update_dirty_label()

    def _load_frame_tree(self) -> None:
        self._frame_tree.delete(*self._frame_tree.get_children())
        if not self._state:
            return
        for record in self._state.records:
            self._frame_tree.insert("", tk.END, iid=str(record.index), values=self._row_values(record), tags=self._row_tags(record))

    def _row_values(self, record: FrameRecord) -> tuple:
        dx, dy = record.delta
        delta = "" if (dx, dy) == (0, 0) else f"{dx:+d},{dy:+d}"
        status = "已改" if record.dirty else ("LINK" if not record.editable else "")
        return (
            record.index,
            record.display_format,
            f"{record.current_x},{record.current_y}",
            delta,
            f"{record.width}x{record.height}" if record.width and record.height else "",
            f"{record.canvas_width}x{record.canvas_height}" if record.canvas_width and record.canvas_height else "",
            status,
        )

    def _row_tags(self, record: FrameRecord) -> tuple[str, ...]:
        tags = []
        if record.dirty:
            tags.append("dirty")
        if not record.editable:
            tags.append("link")
        return tuple(tags)

    def _refresh_record_row(self, record: FrameRecord) -> None:
        iid = str(record.index)
        if self._frame_tree.exists(iid):
            self._frame_tree.item(iid, values=self._row_values(record), tags=self._row_tags(record))

    def _on_frame_selected(self, _event=None) -> None:
        focus = self._frame_tree.focus()
        selection = self._frame_tree.selection()
        target = focus or (selection[0] if selection else "")
        if not target:
            return
        self._current_frame = int(target)
        self._sync_inspector()
        self._redraw_canvas()

    def _sync_inspector(self) -> None:
        record = self._selected_record()
        if not record:
            self._frame_info_var.set("未选择帧")
            self._x_var.set("")
            self._y_var.set("")
            return
        self._x_var.set(str(record.current_x))
        self._y_var.set(str(record.current_y))
        if record.editable:
            dx, dy = record.delta
            self._frame_info_var.set(
                f"帧 {record.index}  {record.display_format}\n"
                f"原始 ({record.original_x}, {record.original_y})  当前 ({record.current_x}, {record.current_y})\n"
                f"位移 ({dx:+d}, {dy:+d})"
            )
        else:
            self._frame_info_var.set(f"帧 {record.index}  LINK -> {record.link_index}")

    def _selected_record(self) -> FrameRecord | None:
        if not self._state or self._current_frame < 0:
            return None
        try:
            return self._state.get(self._current_frame)
        except IndexError:
            return None

    def _selected_indices(self) -> list[int]:
        return [int(iid) for iid in self._frame_tree.selection()] if self._state else []

    def _apply_xy(self) -> None:
        record = self._selected_record()
        if not record or not self._state:
            return
        try:
            self._state.set_absolute(record.index, int(self._x_var.get()), int(self._y_var.get()), **self._edge_limits())
        except Exception as exc:
            messagebox.showerror("坐标无效", str(exc))
            return
        self._after_coordinate_change([record.index])

    def _move_selected_by_inputs(self) -> None:
        if not self._state:
            return
        try:
            dx, dy = int(self._dx_var.get()), int(self._dy_var.get())
            indices = self._selected_indices() or ([self._current_frame] if self._current_frame >= 0 else [])
            self._state.move_selection(indices, dx, dy, **self._edge_limits())
        except Exception as exc:
            messagebox.showerror("移动失败", str(exc))
            return
        self._after_coordinate_change(indices)

    def _move_all_by_inputs(self) -> None:
        if not self._state:
            return
        try:
            dx, dy = int(self._dx_var.get()), int(self._dy_var.get())
            self._state.move_all(dx, dy, **self._edge_limits())
        except Exception as exc:
            messagebox.showerror("移动失败", str(exc))
            return
        self._after_coordinate_change([record.index for record in self._state.records])

    def _reset_selected(self) -> None:
        if not self._state:
            return
        indices = self._selected_indices() or ([self._current_frame] if self._current_frame >= 0 else [])
        self._state.reset(indices)
        self._after_coordinate_change(indices)

    def _reset_all(self) -> None:
        if not self._state:
            return
        self._state.reset_all()
        self._after_coordinate_change([record.index for record in self._state.records])

    def _after_coordinate_change(self, indices: list[int]) -> None:
        if not self._state:
            return
        for index in indices:
            try:
                self._refresh_record_row(self._state.get(index))
            except IndexError:
                pass
        self._sync_inspector()
        self._redraw_canvas()
        self._auto_save_current()
        self._update_dirty_label()

    def _edge_limits(self) -> dict[str, int | None]:
        if self._edge_lock_var.get():
            return {"min_x": 0, "min_y": 0}
        return {"min_x": None, "min_y": None}

    def _update_dirty_label(self) -> None:
        frame_count = len(self._state.updates()) if self._state else 0
        img_count = len(self._modified_entry_indices)
        if frame_count or img_count:
            self._dirty_var.set(f"当前 {frame_count} 帧已改  |  共 {img_count} 个 IMG 已自动保存")
        else:
            self._dirty_var.set("未修改")

    def _auto_save_current(self) -> None:
        if not self._state or not self._current_entry or not self._npk_path or not self._autosave_path:
            return
        all_current = {
            record.index: (int(record.current_x), int(record.current_y))
            for record in self._state.records
            if record.editable
        }
        if not all_current:
            return
        try:
            patched = patch_npk_entry_img_xy(self._autosave_bytes or self._npk_bytes, self._current_entry.index, all_current)
            self._autosave_path.write_bytes(patched)
            self._autosave_bytes = patched
            if self._origin_backup_path:
                update_origin_backup(
                    self._origin_backup_path,
                    source_npk=self._npk_path,
                    autosave_npk=self._autosave_path,
                    entry_index=self._current_entry.index,
                    entry_name=self._current_entry.name,
                    records=self._state.records,
                )
        except Exception as exc:
            self._status_var.set(f"自动保存失败: {exc}")
            return

        updates = self._state.updates()
        if updates:
            self._entry_updates[self._current_entry.index] = dict(updates)
            self._modified_entry_indices.add(self._current_entry.index)
        else:
            self._entry_updates.pop(self._current_entry.index, None)
            self._modified_entry_indices.discard(self._current_entry.index)
        self._refresh_entry_list()
        self._status_var.set(f"已自动保存: {self._autosave_path}")

    def _save_copy(self) -> None:
        if not self._npk_path:
            messagebox.showinfo("保存", "请先打开 NPK 并选择 IMG")
            return
        if not self._modified_entry_indices:
            messagebox.showinfo("保存", "没有坐标修改")
            return
        default_name = self._autosave_path.name if self._autosave_path else f"%{self._npk_path.name}"
        path = filedialog.asksaveasfilename(
            title="保存为新 NPK",
            initialdir=str(self._npk_path.parent),
            initialfile=default_name,
            defaultextension=".npk",
            filetypes=[("NPK 文件", "*.npk"), ("所有文件", "*.*")],
        )
        if not path:
            return
        try:
            patched = self._autosave_bytes or self._npk_bytes
            Path(path).write_bytes(patched)
            for entry_index, updates in self._entry_updates.items():
                entry = self._entries[entry_index]
                verify_slots = {slot.frame_index: slot for slot in parse_frame_xy_slots(patched[entry.offset : entry.offset + entry.size])}
                for frame_index, (x, y) in updates.items():
                    slot = verify_slots[frame_index]
                    if (slot.x, slot.y) != (x, y):
                        raise RuntimeError(f"保存校验失败: IMG {entry_index} 帧 {frame_index}")
        except Exception as exc:
            messagebox.showerror("保存失败", str(exc))
            return
        self._status_var.set(f"已保存: {path}")
        messagebox.showinfo("保存成功", f"已保存并校验:\n{path}")

    def _redraw_canvas(self) -> None:
        canvas = self._canvas
        canvas.delete("all")
        self._image_refs.clear()
        record = self._selected_record()
        if not record:
            canvas.create_text(canvas.winfo_width() // 2, canvas.winfo_height() // 2, text="选择一个 IMG 帧", fill="#637381", font=("Microsoft YaHei UI", 14))
            return
        if not record.editable:
            canvas.create_text(canvas.winfo_width() // 2, canvas.winfo_height() // 2, text=f"LINK 帧 -> {record.link_index}", fill="#637381", font=("Microsoft YaHei UI", 14))
            return
        if not record.rgba:
            canvas.create_text(canvas.winfo_width() // 2, canvas.winfo_height() // 2, text="该帧无法解码预览，但仍可在表格中编辑坐标", fill="#9b2c2c", font=("Microsoft YaHei UI", 12))
            return

        scale, ox, oy = self._compute_view(record)
        self._view = (scale, ox, oy)
        self._draw_grid(record, scale, ox, oy)
        self._draw_frame_domain(record, scale, ox, oy)
        if self._show_original.get() and record.dirty:
            self._draw_image(record, record.original_x, record.original_y, scale, ox, oy, alpha=80, outline="#f59e0b", dash=(5, 3))
            self._draw_displacement(record, scale, ox, oy)
        self._draw_image(record, int(record.current_x), int(record.current_y), scale, ox, oy, alpha=255, outline="#2563eb", dash=None)

    def _compute_view(self, record: FrameRecord) -> tuple[float, float, float]:
        canvas_w = max(200, self._canvas.winfo_width())
        canvas_h = max(200, self._canvas.winfo_height())
        xs = [0, record.canvas_width, record.original_x, record.original_x + record.width, int(record.current_x), int(record.current_x) + record.width]
        ys = [0, record.canvas_height, record.original_y, record.original_y + record.height, int(record.current_y), int(record.current_y) + record.height]
        min_x, max_x = min(xs) - 20, max(xs) + 20
        min_y, max_y = min(ys) - 20, max(ys) + 20
        width = max(1, max_x - min_x)
        height = max(1, max_y - min_y)
        fit = min((canvas_w - 40) / width, (canvas_h - 40) / height)
        scale = max(0.1, min(12.0, fit * self._zoom_factor))
        ox = (canvas_w - width * scale) / 2 - min_x * scale + self._pan_x
        oy = (canvas_h - height * scale) / 2 - min_y * scale + self._pan_y
        return scale, ox, oy

    def _draw_grid(self, record: FrameRecord, scale: float, ox: float, oy: float) -> None:
        step = max(8, int(10 * scale))
        canvas_w = self._canvas.winfo_width()
        canvas_h = self._canvas.winfo_height()
        for x in range(int(ox % step), canvas_w, step):
            self._canvas.create_line(x, 0, x, canvas_h, fill="#edf2f7")
        for y in range(int(oy % step), canvas_h, step):
            self._canvas.create_line(0, y, canvas_w, y, fill="#edf2f7")
        self._canvas.create_line(0, oy, canvas_w, oy, fill="#cbd5e1")
        self._canvas.create_line(ox, 0, ox, canvas_h, fill="#cbd5e1")
        self._canvas.create_text(ox + 8, oy + 12, text="0,0", fill="#64748b", anchor="nw", font=("Consolas", 9))

    def _draw_frame_domain(self, record: FrameRecord, scale: float, ox: float, oy: float) -> None:
        if record.canvas_width <= 0 or record.canvas_height <= 0:
            return
        x0, y0 = self._logical_to_screen(0, 0, scale, ox, oy)
        x1, y1 = self._logical_to_screen(record.canvas_width, record.canvas_height, scale, ox, oy)
        self._canvas.create_rectangle(x0, y0, x1, y1, outline="#94a3b8", width=2)

    def _draw_image(self, record: FrameRecord, x: int, y: int, scale: float, ox: float, oy: float, *, alpha: int, outline: str, dash) -> None:
        image = Image.frombytes("RGBA", (record.width, record.height), record.rgba)
        if alpha < 255:
            image = image.copy()
            alpha_channel = image.getchannel("A").point(lambda value: value * alpha // 255)
            image.putalpha(alpha_channel)
        if scale != 1.0:
            w = max(1, int(record.width * scale))
            h = max(1, int(record.height * scale))
            image = image.resize((w, h), Image.Resampling.NEAREST)
        photo = ImageTk.PhotoImage(_checker_composite(image))
        self._image_refs.append(photo)
        sx, sy = self._logical_to_screen(x, y, scale, ox, oy)
        self._canvas.create_image(sx, sy, anchor="nw", image=photo)
        self._canvas.create_rectangle(sx, sy, sx + image.width, sy + image.height, outline=outline, width=2, dash=dash)

    def _draw_displacement(self, record: FrameRecord, scale: float, ox: float, oy: float) -> None:
        old_cx = record.original_x + record.width / 2
        old_cy = record.original_y + record.height / 2
        new_cx = int(record.current_x) + record.width / 2
        new_cy = int(record.current_y) + record.height / 2
        x0, y0 = self._logical_to_screen(old_cx, old_cy, scale, ox, oy)
        x1, y1 = self._logical_to_screen(new_cx, new_cy, scale, ox, oy)
        if abs(x1 - x0) + abs(y1 - y0) > 4:
            self._canvas.create_line(x0, y0, x1, y1, fill="#dc2626", width=2, arrow=tk.LAST)
            dx, dy = record.delta
            self._canvas.create_text((x0 + x1) / 2 + 8, (y0 + y1) / 2, text=f"{dx:+d},{dy:+d}", fill="#b91c1c", anchor="w", font=("Consolas", 9, "bold"))

    def _logical_to_screen(self, x: float, y: float, scale: float, ox: float, oy: float) -> tuple[float, float]:
        return ox + x * scale, oy + y * scale

    def _screen_to_logical(self, x: float, y: float) -> tuple[float, float]:
        scale, ox, oy = self._view
        return (x - ox) / scale, (y - oy) / scale

    def _on_canvas_motion(self, event) -> None:
        lx, ly = self._screen_to_logical(event.x, event.y)
        self._coord_var.set(f"画布 {int(round(lx))}, {int(round(ly))}")

    def _on_canvas_press(self, event) -> None:
        record = self._selected_record()
        if not record or not record.editable:
            return
        lx, ly = self._screen_to_logical(event.x, event.y)
        if not (int(record.current_x) <= lx <= int(record.current_x) + record.width and int(record.current_y) <= ly <= int(record.current_y) + record.height):
            return
        selected = self._selected_indices()
        indices = selected if record.index in selected else [record.index]
        starts = {index: (self._state.get(index).current_x, self._state.get(index).current_y) for index in indices if self._state.get(index).editable}
        self._drag = {"x": event.x, "y": event.y, "indices": list(starts), "starts": starts}

    def _on_canvas_drag(self, event) -> None:
        if not self._drag or not self._state:
            return
        scale, _ox, _oy = self._view
        dx = int(round((event.x - self._drag["x"]) / scale))
        dy = int(round((event.y - self._drag["y"]) / scale))
        for index, (start_x, start_y) in self._drag["starts"].items():
            self._state.set_absolute(index, int(start_x) + dx, int(start_y) + dy, **self._edge_limits())
            self._refresh_record_row(self._state.get(index))
        self._sync_inspector()
        self._redraw_canvas()
        self._update_dirty_label()

    def _on_canvas_release(self, _event) -> None:
        if self._drag:
            indices = list(self._drag.get("indices", []))
            self._drag = None
            self._after_coordinate_change(indices)
            return
        self._drag = None

    def _on_pan_press(self, event) -> None:
        self._pan_drag = (event.x, event.y, self._pan_x, self._pan_y)

    def _on_pan_drag(self, event) -> None:
        if not self._pan_drag:
            return
        start_x, start_y, pan_x, pan_y = self._pan_drag
        self._pan_x = pan_x + event.x - start_x
        self._pan_y = pan_y + event.y - start_y
        self._redraw_canvas()

    def _on_mousewheel(self, event) -> None:
        self._zoom(1.12 if event.delta > 0 else 1 / 1.12)

    def _zoom(self, factor: float) -> None:
        self._zoom_factor = max(0.2, min(8.0, self._zoom_factor * factor))
        self._redraw_canvas()

    def _fit_view(self) -> None:
        self._zoom_factor = 1.0
        self._pan_x = 0.0
        self._pan_y = 0.0
        self._redraw_canvas()

    def _free_img(self) -> None:
        if self._img_ptr and self._lib:
            self._lib.img_free(self._img_ptr)
        self._img_ptr = None
        self._state = None
        self._current_entry = None
        self._current_frame = -1
        self._frame_tree.delete(*self._frame_tree.get_children())
        self._redraw_canvas()
        self._update_dirty_label()

    def _free_current(self) -> None:
        self._free_img()
        if self._npk_ptr and self._lib:
            self._lib.npk_free(self._npk_ptr)
        self._npk_ptr = None
        self._entries = []
        self._visible_entries = []
        self._entry_list.delete(0, tk.END)

    def destroy(self) -> None:
        self._free_current()
        super().destroy()


def _checker_composite(image: Image.Image) -> Image.Image:
    if image.mode != "RGBA":
        image = image.convert("RGBA")
    w, h = image.size
    bg = Image.new("RGBA", (w, h), "#ffffff")
    pixels = bg.load()
    for y in range(h):
        for x in range(w):
            if ((x // 8) + (y // 8)) % 2 == 0:
                pixels[x, y] = (214, 222, 232, 255)
    bg.alpha_composite(image)
    return bg
