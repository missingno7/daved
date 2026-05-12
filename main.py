from __future__ import annotations

from dataclasses import dataclass
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from PIL import Image, ImageTk

from dave_data import DaveGameData, GraphicChunk, Level, Monster, VIDEO_MODES, PLAYER_PREVIEW_Y_OFFSET_PX, default_game_paths


APP_TITLE = "Dangerous Dave Viewer / Editor — Tkinter GUI"


class ScrollableImageCanvas(ttk.Frame):
    """A reusable Pillow-image viewer backed by a scrollable Tk canvas."""

    def __init__(self, master: tk.Misc, *, background: str = "#111111") -> None:
        super().__init__(master)
        self._photo: ImageTk.PhotoImage | None = None
        self._image_item: int | None = None

        self.canvas = tk.Canvas(self, background=background, highlightthickness=0)
        self.x_scroll = ttk.Scrollbar(self, orient="horizontal", command=self.canvas.xview)
        self.y_scroll = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(xscrollcommand=self.x_scroll.set, yscrollcommand=self.y_scroll.set)

        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.y_scroll.grid(row=0, column=1, sticky="ns")
        self.x_scroll.grid(row=1, column=0, sticky="ew")
        self.grid_rowconfigure(0, weight=1)
        self.grid_columnconfigure(0, weight=1)

    def set_image(self, image: Image.Image, *, preserve_view: bool = True) -> None:
        """Replace the raster while keeping the editor viewport stable.

        Re-rendering the image is common while painting, selecting entities, or
        updating overlays.  Resetting x/y scroll on every refresh made the level
        editor jump back to the left edge, which is especially painful on Dave's
        very wide maps.  Preserve the current fractional view unless a caller
        explicitly asks for a reset.
        """
        if image.mode not in {"RGB", "RGBA"}:
            image = image.convert("RGB")
        x_fraction = self.canvas.xview()[0] if preserve_view else 0.0
        y_fraction = self.canvas.yview()[0] if preserve_view else 0.0
        self._photo = ImageTk.PhotoImage(image)
        self.canvas.delete("all")
        self._image_item = self.canvas.create_image(0, 0, anchor="nw", image=self._photo)
        self.canvas.configure(scrollregion=(0, 0, image.width, image.height))
        self.canvas.xview_moveto(x_fraction)
        self.canvas.yview_moveto(y_fraction)

    def draw_level_overlay(
        self,
        data: DaveGameData,
        level: Level,
        *,
        scale: int,
        show_tile_ids: bool,
        show_monster_paths: bool,
        show_entities: bool,
    ) -> None:
        """Draw editor-only annotations directly on the Tk canvas.

        Coordinates scale with the game image, while text size and stroke width
        stay in screen-space.  This keeps annotations crisp and readable at all
        zoom levels instead of baking them into the pixel-art raster.
        """
        if show_monster_paths:
            self._draw_monster_path_overlay(data, level, scale)
        if show_tile_ids:
            self._draw_tile_id_overlay(level, scale)
        if show_entities:
            self._draw_entity_labels(level, scale)

    def _draw_tile_id_overlay(self, level: Level, scale: int) -> None:
        for y in range(level.height):
            for x in range(level.width):
                index = y * level.width + x
                if index >= len(level.tiles):
                    continue
                tile_id = level.tiles[index]
                px = x * 16 * scale + 2
                py = y * 16 * scale + 2
                # Dark shadow first, then the readable foreground glyphs.
                self.canvas.create_text(
                    px + 1,
                    py + 1,
                    anchor="nw",
                    text=f"{tile_id:02X}",
                    fill="#000000",
                    font=("Consolas", 8, "bold"),
                    tags=("overlay", "tile-id"),
                )
                self.canvas.create_text(
                    px,
                    py,
                    anchor="nw",
                    text=f"{tile_id:02X}",
                    fill="#ffffff",
                    font=("Consolas", 8, "bold"),
                    tags=("overlay", "tile-id"),
                )

    def _draw_monster_path_overlay(self, data: DaveGameData, level: Level, scale: int) -> None:
        steps = level.decoded_path_steps()
        if not steps:
            return
        colours = ["#ffd750", "#8cff8c", "#ffa0ff", "#78dcff"]
        bounds_w = level.width * 16 * scale
        bounds_h = level.height * 16 * scale
        for monster in level.monsters or []:
            if not monster.enabled:
                continue
            points = data.monster_path_points(monster, steps)
            if len(points) < 2:
                continue
            colour = colours[monster.slot % len(colours)]
            flat: list[float] = []
            for px, py in points:
                flat.extend([px * scale, py * scale])
            self.canvas.create_line(
                *flat,
                fill="#000000",
                width=3,
                tags=("overlay", "monster-path", "path-shadow"),
            )
            self.canvas.create_line(
                *flat,
                fill=colour,
                width=1,
                tags=("overlay", "monster-path"),
            )
            for index, (px, py) in enumerate(points[1:], start=1):
                sx = px * scale
                sy = py * scale
                if index % 4 == 0 or index == len(points) - 1:
                    if 0 <= sx < bounds_w and 0 <= sy < bounds_h:
                        self.canvas.create_rectangle(
                            sx - 2,
                            sy - 2,
                            sx + 2,
                            sy + 2,
                            outline=colour,
                            width=1,
                            tags=("overlay", "monster-path"),
                        )
            start_x, start_y = points[0]
            label_x = start_x * scale + 5
            label_y = max(0, start_y * scale - 11)
            self.canvas.create_text(
                label_x + 1,
                label_y + 1,
                anchor="nw",
                text=f"path M{monster.slot + 1}",
                fill="#000000",
                font=("TkDefaultFont", 8, "bold"),
                tags=("overlay", "monster-path"),
            )
            self.canvas.create_text(
                label_x,
                label_y,
                anchor="nw",
                text=f"path M{monster.slot + 1}",
                fill=colour,
                font=("TkDefaultFont", 8, "bold"),
                tags=("overlay", "monster-path"),
            )

    def _draw_entity_labels(self, level: Level, scale: int) -> None:
        if level.start_x_px is not None and level.start_y_px is not None:
            self._label_box(
                level.start_x_px * scale,
                (level.start_y_px + PLAYER_PREVIEW_Y_OFFSET_PX) * scale,
                "PLAYER",
                "#ffffff",
            )
        for monster in level.monsters or []:
            if monster.enabled:
                self._label_box(
                    monster.pixel_x * scale,
                    monster.pixel_y * scale,
                    f"M{monster.slot + 1}",
                    "#ff5555",
                )
        if level.warp_zone is not None:
            x = min(max(level.warp_zone.estimated_world_start_x_px, 0), level.width * 16 - 1) * scale
            bottom = level.height * 16 * scale
            self.canvas.create_line(x, 0, x, bottom, fill="#55ffff", width=1, tags=("overlay", "warp"))
            self._canvas_text_with_shadow(max(0, x - 8), 3, "W", "#55ffff", ("TkDefaultFont", 8, "bold"))

    def _label_box(self, x: float, y: float, text: str, colour: str) -> None:
        self._canvas_text_with_shadow(x + 2, max(0, y - 12), text, colour, ("TkDefaultFont", 8, "bold"))

    def _canvas_text_with_shadow(
        self,
        x: float,
        y: float,
        text: str,
        colour: str,
        font: tuple[str, int, str],
    ) -> None:
        self.canvas.create_text(
            x + 1,
            y + 1,
            anchor="nw",
            text=text,
            fill="#000000",
            font=font,
            tags=("overlay", "label"),
        )
        self.canvas.create_text(
            x,
            y,
            anchor="nw",
            text=text,
            fill=colour,
            font=font,
            tags=("overlay", "label"),
        )


class LevelPreviewTab(ttk.Frame):
    def __init__(self, master: tk.Misc, data: DaveGameData, monster_paths_var: tk.BooleanVar) -> None:
        super().__init__(master)
        self.data = data
        self.levels = data.levels
        self.monster_paths_var = monster_paths_var

        self.level_by_label: dict[str, Level] = {
            self._level_label(level): level for level in self.levels
        }

        self.level_var = tk.StringVar(value=self._level_label(self.levels[0]) if self.levels else "")
        self.zoom_var = tk.IntVar(value=2)
        self.grid_var = tk.BooleanVar(value=False)
        self.tile_ids_var = tk.BooleanVar(value=False)
        self.entities_var = tk.BooleanVar(value=True)

        split = ttk.Panedwindow(self, orient="horizontal")
        split.pack(fill="both", expand=True)

        side = ttk.Frame(split, padding=8)
        preview = ttk.Frame(split, padding=(0, 8, 8, 8))
        split.add(side, weight=0)
        split.add(preview, weight=1)

        controls = ttk.LabelFrame(side, text="Level Preview", padding=10)
        controls.pack(fill="x")

        ttk.Label(controls, text="Level").grid(row=0, column=0, sticky="w", pady=(0, 4))
        self.level_combo = ttk.Combobox(
            controls,
            textvariable=self.level_var,
            values=list(self.level_by_label.keys()),
            state="readonly",
            width=32,
        )
        self.level_combo.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(0, 10))
        self.level_combo.bind("<<ComboboxSelected>>", self.refresh)

        ttk.Label(controls, text="Zoom").grid(row=2, column=0, sticky="w")
        self.zoom_spin = ttk.Spinbox(
            controls,
            from_=1,
            to=6,
            textvariable=self.zoom_var,
            width=6,
            command=self.refresh,
        )
        self.zoom_spin.grid(row=2, column=1, sticky="e")
        self.zoom_spin.bind("<Return>", self.refresh)
        self.zoom_spin.bind("<FocusOut>", self.refresh)

        ttk.Checkbutton(controls, text="Grid", variable=self.grid_var, command=self.refresh).grid(
            row=3, column=0, columnspan=2, sticky="w", pady=(10, 0)
        )
        ttk.Checkbutton(controls, text="Tile IDs", variable=self.tile_ids_var, command=self.refresh).grid(
            row=4, column=0, columnspan=2, sticky="w"
        )
        ttk.Checkbutton(
            controls,
            text="Player / monsters / warp overlay",
            variable=self.entities_var,
            command=self.refresh,
        ).grid(row=5, column=0, columnspan=2, sticky="w")
        ttk.Checkbutton(
            controls,
            text="Monster paths overlay",
            variable=self.monster_paths_var,
            command=self.refresh,
        ).grid(row=6, column=0, columnspan=2, sticky="w")

        controls.grid_columnconfigure(0, weight=1)

        metadata_frame = ttk.LabelFrame(side, text="Metadata", padding=6)
        metadata_frame.pack(fill="both", expand=True, pady=(10, 0))
        self.metadata = tk.Text(
            metadata_frame,
            width=44,
            height=24,
            wrap="none",
            font=("Consolas", 9),
            background="#f7f7f7",
        )
        metadata_y = ttk.Scrollbar(metadata_frame, orient="vertical", command=self.metadata.yview)
        metadata_x = ttk.Scrollbar(metadata_frame, orient="horizontal", command=self.metadata.xview)
        self.metadata.configure(yscrollcommand=metadata_y.set, xscrollcommand=metadata_x.set)
        self.metadata.grid(row=0, column=0, sticky="nsew")
        metadata_y.grid(row=0, column=1, sticky="ns")
        metadata_x.grid(row=1, column=0, sticky="ew")
        metadata_frame.grid_rowconfigure(0, weight=1)
        metadata_frame.grid_columnconfigure(0, weight=1)

        self.canvas = ScrollableImageCanvas(preview)
        self.canvas.pack(fill="both", expand=True)

        self.refresh()

    @staticmethod
    def _level_label(level: Level) -> str:
        return level.name

    def current_level(self) -> Level | None:
        return self.level_by_label.get(self.level_var.get())

    def refresh(self, *_args: object) -> None:
        level = self.current_level()
        if level is None:
            return
        zoom = self._validated_spin(self.zoom_var, 2, 1, 6)
        image = self.data.render_level(
            level,
            scale=zoom,
            show_grid=self.grid_var.get(),
            show_entities=self.entities_var.get(),
        )
        self.canvas.set_image(image)
        self.canvas.draw_level_overlay(
            self.data,
            level,
            scale=zoom,
            show_tile_ids=self.tile_ids_var.get(),
            show_monster_paths=self.monster_paths_var.get(),
            show_entities=self.entities_var.get(),
        )
        self._set_text(self.metadata, self._metadata_text(level))

    @staticmethod
    def _validated_spin(var: tk.IntVar, fallback: int, minimum: int, maximum: int) -> int:
        try:
            value = int(var.get())
        except (TypeError, ValueError, tk.TclError):
            value = fallback
        value = max(minimum, min(maximum, value))
        var.set(value)
        return value

    @staticmethod
    def _set_text(widget: tk.Text, value: str) -> None:
        widget.configure(state="normal")
        widget.delete("1.0", "end")
        widget.insert("1.0", value)
        widget.configure(state="disabled")

    def _metadata_text(self, level: Level) -> str:
        steps = level.decoded_path_steps()
        lines = [
            f"Name: {level.name}",
            f"Key: {level.key}",
            f"Video mode: {self.data.video_mode}",
            f"File offset: 0x{level.offset:05X}",
            f"Grid: {level.width} × {level.height}",
            f"Tile bytes: {len(level.tiles)}",
            f"Path bytes: {len(level.path_data)}",
            f"Decoded path steps: {len(steps)}",
        ]
        if steps:
            preview = ", ".join(f"({dx:+d},{dy:+d})" for dx, dy in steps[:8])
            if len(steps) > 8:
                preview += ", …"
            lines.append(f"Path preview: {preview}")
        if level.start_x_px is not None and level.start_y_px is not None:
            tile = level.start_tile
            lines.extend([
                "",
                "Player start:",
                f"  pixel: ({level.start_x_px}, {level.start_y_px})",
                f"  tile estimate: {tile}",
                f"  motion flags: 0x{level.motion_flags:02X}" if level.motion_flags is not None else "  motion flags: ?",
            ])
        if level.warp_zone is not None:
            warp = level.warp_zone
            lines.extend([
                "",
                "Warp mapping:",
                f"  target level chunk: {warp.target_level_1_based}",
                f"  scroll estimate: {warp.scroll_tiles} tiles",
                f"  screen start X: {warp.screen_start_x_px} px",
                f"  world X estimate: {warp.estimated_world_start_x_px} px",
            ])
        if level.monsters:
            enabled = [monster for monster in level.monsters if monster.enabled]
            lines.extend(["", f"Monsters enabled: {len(enabled)}"])
            for monster in enabled:
                lines.append(
                    f"  M{monster.slot + 1}: ({monster.pixel_x}, {monster.pixel_y}) px, "
                    f"path={monster.path_offset}, calmness={monster.calmness}"
                )
        return "\n".join(lines)


class TilePaletteCanvas(ttk.Frame):
    """Image-first tile picker for the Level Editor sidebar."""

    CELL_W = 64
    CELL_H = 64
    ICON_SCALE = 2

    def __init__(
        self,
        master: tk.Misc,
        data: DaveGameData,
        on_select: callable,
    ) -> None:
        super().__init__(master)
        self.data = data
        self.on_select = on_select
        self.selected_tile_id: int | None = None
        self.tile_chunks: list[GraphicChunk] = []
        self._photos: dict[int, ImageTk.PhotoImage] = {}
        self._columns = 1

        self.canvas = tk.Canvas(self, background="#171717", highlightthickness=0)
        self.y_scroll = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self.y_scroll.set)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.y_scroll.grid(row=0, column=1, sticky="ns")
        self.grid_rowconfigure(0, weight=1)
        self.grid_columnconfigure(0, weight=1)

        self.canvas.bind("<Button-1>", self._click)
        self.canvas.bind("<Configure>", self._resize)
        self.reload()

    def reload(self) -> None:
        self.tile_chunks = [
            chunk for chunk in self.data.tileset.chunks
            if chunk.width == 16 and chunk.height == 16
        ]
        self._photos.clear()
        for chunk in self.tile_chunks:
            icon = self.data.render_chunk(chunk, scale=self.ICON_SCALE)
            self._photos[chunk.index] = ImageTk.PhotoImage(icon)
        if self.tile_chunks and self.selected_tile_id is None:
            self.selected_tile_id = self.tile_chunks[0].index
        elif self.selected_tile_id is not None and all(c.index != self.selected_tile_id for c in self.tile_chunks):
            self.selected_tile_id = self.tile_chunks[0].index if self.tile_chunks else None
        self.redraw()

    def select(self, tile_id: int, *, notify: bool = False) -> None:
        if any(chunk.index == tile_id for chunk in self.tile_chunks):
            self.selected_tile_id = tile_id
            self.redraw()
            if notify:
                self.on_select(tile_id)

    def _resize(self, event: tk.Event) -> None:
        width = max(self.CELL_W, int(getattr(event, "width", self.CELL_W)))
        columns = max(1, width // self.CELL_W)
        if columns != self._columns:
            self._columns = columns
            self.redraw()

    def redraw(self) -> None:
        y_fraction = self.canvas.yview()[0]
        self.canvas.delete("all")
        columns = max(1, self._columns)
        rows = (len(self.tile_chunks) + columns - 1) // columns
        for pos, chunk in enumerate(self.tile_chunks):
            col = pos % columns
            row = pos // columns
            x0 = col * self.CELL_W
            y0 = row * self.CELL_H
            x1 = x0 + self.CELL_W - 4
            y1 = y0 + self.CELL_H - 4
            selected = chunk.index == self.selected_tile_id
            self.canvas.create_rectangle(
                x0 + 2, y0 + 2, x1, y1,
                fill="#303030" if selected else "#202020",
                outline="#ffeb3b" if selected else "#555555",
                width=3 if selected else 1,
                tags=(f"tile_{chunk.index}", "tile-cell"),
            )
            photo = self._photos.get(chunk.index)
            if photo is not None:
                self.canvas.create_image(
                    x0 + self.CELL_W // 2,
                    y0 + 25,
                    image=photo,
                    anchor="center",
                    tags=(f"tile_{chunk.index}", "tile-cell"),
                )
            self.canvas.create_text(
                x0 + self.CELL_W // 2,
                y0 + self.CELL_H - 13,
                text=f"{chunk.index} / {chunk.index:02X}",
                fill="#f0f0f0",
                font=("Consolas", 8, "bold"),
                tags=(f"tile_{chunk.index}", "tile-cell"),
            )
        total_w = columns * self.CELL_W
        total_h = max(self.CELL_H, rows * self.CELL_H)
        self.canvas.configure(scrollregion=(0, 0, total_w, total_h))
        self.canvas.yview_moveto(y_fraction)

    def _click(self, event: tk.Event) -> None:
        x = self.canvas.canvasx(event.x)
        y = self.canvas.canvasy(event.y)
        col = int(x // self.CELL_W)
        row = int(y // self.CELL_H)
        pos = row * max(1, self._columns) + col
        if 0 <= pos < len(self.tile_chunks):
            tile_id = self.tile_chunks[pos].index
            self.selected_tile_id = tile_id
            self.redraw()
            self.on_select(tile_id)


class SharedPathEditor(ttk.Frame):
    """Graphical editor for the single shared monster path stream in a level."""

    PAD = 28
    POINT_RADIUS = 5
    HIT_RADIUS = 10
    SEGMENT_INSERT_RADIUS = 14

    def __init__(
        self,
        master: tk.Misc,
        *,
        on_change: callable,
        on_status: callable,
    ) -> None:
        super().__init__(master)
        self.on_change = on_change
        self.on_status = on_status
        self.level: Level | None = None
        self.selected_point_index: int | None = None
        self._dragging = False
        self._drag_origin_index: int | None = None
        self._points: list[tuple[int, int]] = []
        self._scale = 1.0
        self._origin_screen = (self.PAD, self.PAD)

        self.canvas = tk.Canvas(self, background="#171717", highlightthickness=0, height=360)
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Configure>", lambda _event: self.redraw())
        self.canvas.bind("<Button-1>", self._on_left_down)
        self.canvas.bind("<B1-Motion>", self._on_drag)
        self.canvas.bind("<ButtonRelease-1>", self._on_left_up)
        self.canvas.bind("<Double-Button-1>", self._on_double_click)
        self.canvas.bind("<Delete>", self._on_delete)
        self.canvas.bind("<BackSpace>", self._on_delete)

    def set_level(self, level: Level | None) -> None:
        self.level = level
        self.selected_point_index = None
        self._dragging = False
        self._drag_origin_index = None
        self._rebuild_points()
        self.redraw()

    def selected_point_text(self) -> str:
        if self.selected_point_index is None:
            return "No path point selected. Click a point in the graph."
        if self.selected_point_index == 0:
            return "Point 0 is the fixed path origin."
        point = self._points[self.selected_point_index]
        return f"Selected point {self.selected_point_index}: ({point[0]}, {point[1]}) relative pixels"

    def _rebuild_points(self) -> None:
        x = 0
        y = 0
        points = [(x, y)]
        if self.level is not None:
            for dx, dy in self.level.decoded_path_steps():
                x += dx
                y += dy
                points.append((x, y))
        self._points = points

    def _canvas_size(self) -> tuple[int, int]:
        return max(180, self.canvas.winfo_width()), max(220, self.canvas.winfo_height())

    def _compute_transform(self) -> None:
        width, height = self._canvas_size()
        points = self._points or [(0, 0)]
        xs = [p[0] for p in points]
        ys = [p[1] for p in points]
        min_x, max_x = min(xs), max(xs)
        min_y, max_y = min(ys), max(ys)
        span_x = max(32, max_x - min_x)
        span_y = max(32, max_y - min_y)
        drawable_w = max(1, width - self.PAD * 2)
        drawable_h = max(1, height - self.PAD * 2)
        self._scale = min(drawable_w / span_x, drawable_h / span_y, 5.0)
        extra_w = drawable_w - (max_x - min_x) * self._scale
        extra_h = drawable_h - (max_y - min_y) * self._scale
        origin_x = self.PAD + extra_w / 2 - min_x * self._scale
        origin_y = self.PAD + extra_h / 2 - min_y * self._scale
        self._origin_screen = (origin_x, origin_y)

    def _to_screen(self, point: tuple[int, int]) -> tuple[float, float]:
        ox, oy = self._origin_screen
        return ox + point[0] * self._scale, oy + point[1] * self._scale

    def _from_screen(self, x: float, y: float) -> tuple[int, int]:
        ox, oy = self._origin_screen
        return (int(round((x - ox) / self._scale)), int(round((y - oy) / self._scale)))

    def redraw(self) -> None:
        self._compute_transform()
        self.canvas.delete("all")
        width, height = self._canvas_size()
        self.canvas.create_rectangle(0, 0, width, height, fill="#171717", outline="")
        self.canvas.create_text(
            12, 12,
            anchor="nw",
            text="Shared monster path — drag points · Delete removes · double-click inserts",
            fill="#d8d8d8",
            font=("TkDefaultFont", 9, "bold"),
        )
        origin_screen = self._to_screen((0, 0))
        self.canvas.create_line(origin_screen[0], 0, origin_screen[0], height, fill="#303030", dash=(2, 4))
        self.canvas.create_line(0, origin_screen[1], width, origin_screen[1], fill="#303030", dash=(2, 4))
        screen_points = [self._to_screen(p) for p in self._points]
        if len(screen_points) >= 2:
            flat = [coord for point in screen_points for coord in point]
            self.canvas.create_line(*flat, fill="#000000", width=5, joinstyle="round")
            self.canvas.create_line(*flat, fill="#7cecff", width=2, joinstyle="round")
        for index, ((sx, sy), (px, py)) in enumerate(zip(screen_points, self._points)):
            selected = index == self.selected_point_index
            radius = self.POINT_RADIUS + (2 if selected else 0)
            if index == 0:
                fill = "#f0c050"
                outline = "#fff1b0"
            else:
                fill = "#ffeb3b" if selected else "#7cecff"
                outline = "#ffffff" if selected else "#bdf7ff"
            self.canvas.create_oval(
                sx - radius, sy - radius, sx + radius, sy + radius,
                fill=fill, outline=outline, width=2,
                tags=(f"point_{index}", "path-point"),
            )
            self.canvas.create_text(
                sx + 8, sy - 8,
                anchor="sw",
                text=str(index),
                fill="#ffffff",
                font=("Consolas", 8, "bold"),
            )
        if not self._points or len(self._points) == 1:
            self.canvas.create_text(
                width / 2, height / 2,
                text="This level currently has an empty path stream.\nDouble-click to append the first point.",
                fill="#bbbbbb",
                justify="center",
                font=("TkDefaultFont", 10),
            )

    def _point_hit(self, x: float, y: float) -> int | None:
        best: tuple[float, int] | None = None
        for idx, point in enumerate(self._points):
            sx, sy = self._to_screen(point)
            dist2 = (sx - x) ** 2 + (sy - y) ** 2
            if dist2 <= self.HIT_RADIUS ** 2 and (best is None or dist2 < best[0]):
                best = (dist2, idx)
        return None if best is None else best[1]

    def _on_left_down(self, event: tk.Event) -> None:
        self.canvas.focus_set()
        idx = self._point_hit(event.x, event.y)
        self.selected_point_index = idx
        self._dragging = idx is not None and idx > 0
        self._drag_origin_index = idx
        self.redraw()
        self.on_status(self.selected_point_text())
        self.on_change(refresh_only=True)

    def _on_drag(self, event: tk.Event) -> None:
        if self.level is None or not self._dragging or self.selected_point_index is None:
            return
        idx = self.selected_point_index
        if idx <= 0 or idx >= len(self._points):
            return
        new_point = self._from_screen(event.x, event.y)
        candidate_points = list(self._points)
        candidate_points[idx] = new_point
        if self._replace_points(candidate_points, quiet=True):
            self.selected_point_index = idx
            self.on_status(f"Moved path point {idx} to ({new_point[0]}, {new_point[1]}).")
            self.on_change(refresh_only=False)

    def _on_left_up(self, _event: tk.Event) -> None:
        self._dragging = False
        self._drag_origin_index = None

    def _on_double_click(self, event: tk.Event) -> None:
        if self.level is None:
            return
        self.canvas.focus_set()
        new_point = self._from_screen(event.x, event.y)
        insert_at = self._nearest_segment_insert_index(event.x, event.y)
        candidate_points = list(self._points)
        if insert_at is None:
            candidate_points.append(new_point)
            insert_at = len(candidate_points) - 1
        else:
            candidate_points.insert(insert_at, new_point)
        if self._replace_points(candidate_points):
            self.selected_point_index = insert_at
            self.on_status(f"Inserted path point {insert_at} at ({new_point[0]}, {new_point[1]}).")
            self.on_change(refresh_only=False)

    def _on_delete(self, _event: tk.Event | None = None) -> str | None:
        if self.level is None or self.selected_point_index is None:
            return "break"
        idx = self.selected_point_index
        if idx == 0:
            self.on_status("Point 0 is the fixed origin and cannot be deleted.")
            return "break"
        candidate_points = list(self._points)
        del candidate_points[idx]
        if self._replace_points(candidate_points):
            self.selected_point_index = min(idx, len(candidate_points) - 1) if candidate_points else None
            self.on_status(f"Deleted path point {idx}.")
            self.on_change(refresh_only=False)
        return "break"

    def _nearest_segment_insert_index(self, x: float, y: float) -> int | None:
        if len(self._points) < 2:
            return None
        best: tuple[float, int] | None = None
        screens = [self._to_screen(point) for point in self._points]
        for segment_start in range(len(screens) - 1):
            ax, ay = screens[segment_start]
            bx, by = screens[segment_start + 1]
            dist = self._distance_to_segment(x, y, ax, ay, bx, by)
            if dist <= self.SEGMENT_INSERT_RADIUS and (best is None or dist < best[0]):
                best = (dist, segment_start + 1)
        return None if best is None else best[1]

    @staticmethod
    def _distance_to_segment(px: float, py: float, ax: float, ay: float, bx: float, by: float) -> float:
        dx = bx - ax
        dy = by - ay
        if dx == 0 and dy == 0:
            return ((px - ax) ** 2 + (py - ay) ** 2) ** 0.5
        t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)))
        qx = ax + t * dx
        qy = ay + t * dy
        return ((px - qx) ** 2 + (py - qy) ** 2) ** 0.5

    def _replace_points(self, points: list[tuple[int, int]], *, quiet: bool = False) -> bool:
        if self.level is None:
            return False
        if not points:
            points = [(0, 0)]
        points[0] = (0, 0)
        steps: list[tuple[int, int]] = []
        for previous, current in zip(points, points[1:]):
            dx = current[0] - previous[0]
            dy = current[1] - previous[1]
            if not -128 <= dx <= 127 or not -128 <= dy <= 127:
                if not quiet:
                    messagebox.showerror(
                        "Invalid path segment",
                        "Each edited path segment must fit Dave's signed 8-bit dx/dy storage (-128..127).",
                        parent=self,
                    )
                self.on_status("Path edit rejected: one segment exceeds signed 8-bit dx/dy range.")
                return False
            steps.append((dx, dy))
        try:
            self.level.replace_path_steps(steps)
        except ValueError as exc:
            if not quiet:
                messagebox.showerror("Invalid monster path", str(exc), parent=self)
            self.on_status(f"Path edit rejected: {exc}")
            return False
        self._points = points
        self.redraw()
        return True


class LevelEditorTab(ttk.Frame):
    """In-memory level editor workspace.

    This tab intentionally edits the parsed Level objects directly so viewer and
    editor share one live model.  Writing the modified structures back into
    DAVE.EXE can be added later without redesigning the UI.
    """

    def __init__(self, master: tk.Misc, data: DaveGameData, monster_paths_var: tk.BooleanVar) -> None:
        super().__init__(master)
        self.data = data
        self.levels = [level for level in data.levels if level.key.startswith("level_")]
        self.monster_paths_var = monster_paths_var
        self.level_by_label = {level.name: level for level in self.levels}

        self.level_var = tk.StringVar(value=self.levels[0].name if self.levels else "")
        self.zoom_var = tk.IntVar(value=2)
        self.grid_var = tk.BooleanVar(value=True)
        self.tile_ids_var = tk.BooleanVar(value=False)
        self.entities_var = tk.BooleanVar(value=True)
        self.selected_tile_var = tk.IntVar(value=0)
        self.status_var = tk.StringVar(value="Left click paints a tile. Right click samples the tile under the cursor.")
        self.selected_cell: tuple[int, int] | None = None
        self._suppress_map_paint_drag = False

        self.monster_slot_var = tk.StringVar(value="")
        self.monster_enabled_var = tk.BooleanVar(value=False)
        self.monster_x_var = tk.IntVar(value=0)
        self.monster_y_var = tk.IntVar(value=0)
        self.monster_path_var = tk.IntVar(value=0)
        self.monster_calmness_var = tk.IntVar(value=0)
        self.monster_sprite_type_var = tk.StringVar(value="")
        self.selected_monster_slot: int | None = None
        self._dragged_monster_slot: int | None = None
        self._monster_drag_offset: tuple[float, float] | None = None
        self._monster_drag_moved = False

        self.path_dx_var = tk.IntVar(value=0)
        self.path_dy_var = tk.IntVar(value=0)
        self.selected_path_index: int | None = None

        split = ttk.Panedwindow(self, orient="horizontal")
        split.pack(fill="both", expand=True)

        left = ttk.Frame(split, padding=8)
        right = ttk.Frame(split, padding=(0, 8, 8, 8))
        split.add(left, weight=1)
        split.add(right, weight=0)

        self._build_editor_left(left)
        self._build_inspector_right(right)
        self._reload_tile_palette()
        self._reload_monster_sprite_selector()
        self._reload_monsters()
        self._reload_path_steps()
        self.refresh()
        self._on_inspector_tab_changed()

    def _build_editor_left(self, parent: ttk.Frame) -> None:
        toolbar = ttk.LabelFrame(parent, text="Level Editor", padding=8)
        toolbar.pack(fill="x", pady=(0, 8))

        ttk.Label(toolbar, text="Level").grid(row=0, column=0, sticky="w")
        self.level_combo = ttk.Combobox(
            toolbar,
            textvariable=self.level_var,
            values=list(self.level_by_label.keys()),
            state="readonly",
            width=22,
        )
        self.level_combo.grid(row=1, column=0, sticky="ew", padx=(0, 10))
        self.level_combo.bind("<<ComboboxSelected>>", self._on_level_changed)

        ttk.Label(toolbar, text="Zoom").grid(row=0, column=1, sticky="w")
        zoom = ttk.Spinbox(toolbar, from_=1, to=6, textvariable=self.zoom_var, width=6, command=self.refresh)
        zoom.grid(row=1, column=1, sticky="w", padx=(0, 10))
        zoom.bind("<Return>", self.refresh)
        zoom.bind("<FocusOut>", self.refresh)

        ttk.Checkbutton(toolbar, text="Grid", variable=self.grid_var, command=self.refresh).grid(row=1, column=2, sticky="w")
        ttk.Checkbutton(toolbar, text="Tile IDs", variable=self.tile_ids_var, command=self.refresh).grid(row=1, column=3, sticky="w", padx=(8, 0))
        ttk.Checkbutton(toolbar, text="Entities", variable=self.entities_var, command=self.refresh).grid(row=1, column=4, sticky="w", padx=(8, 0))
        ttk.Checkbutton(toolbar, text="Monster paths", variable=self.monster_paths_var, command=self.refresh).grid(row=1, column=5, sticky="w", padx=(8, 0))

        selected = ttk.Frame(toolbar)
        selected.grid(row=1, column=6, sticky="e", padx=(20, 0))
        ttk.Label(selected, text="Selected tile:").pack(side="left")
        self.selected_paint_tile_label = ttk.Label(selected, text="Paint: 0 / 0x00", font=("TkDefaultFont", 9, "bold"))
        self.selected_paint_tile_label.pack(side="left", padx=(6, 0))
        toolbar.grid_columnconfigure(0, weight=1)

        self.canvas = ScrollableImageCanvas(parent)
        self.canvas.pack(fill="both", expand=True)
        self.canvas.canvas.bind("<Button-1>", self._map_left_down)
        self.canvas.canvas.bind("<B1-Motion>", self._map_left_drag)
        self.canvas.canvas.bind("<ButtonRelease-1>", self._map_left_up)
        self.canvas.canvas.bind("<Double-Button-1>", self._map_double_left)
        self.canvas.canvas.bind("<Button-3>", self._sample_tile_at_event)
        self.canvas.canvas.bind("<Motion>", self._update_hover_status)

        ttk.Label(parent, textvariable=self.status_var, padding=(4, 6), anchor="w").pack(fill="x")

    def _build_inspector_right(self, parent: ttk.Frame) -> None:
        parent.configure(width=430)
        self.inspector = ttk.Notebook(parent)
        self.inspector.pack(fill="both", expand=True)
        self.inspector.bind("<<NotebookTabChanged>>", self._on_inspector_tab_changed)

        tiles = ttk.Frame(self.inspector, padding=8)
        monsters = ttk.Frame(self.inspector, padding=8)
        paths = ttk.Frame(self.inspector, padding=8)
        self.inspector.add(tiles, text="Tiles")
        self.inspector.add(monsters, text="Monsters")
        self.inspector.add(paths, text="Paths")

        self._build_tiles_card(tiles)
        self._build_monsters_card(monsters)
        self._build_paths_card(paths)

    def _build_tiles_card(self, parent: ttk.Frame) -> None:
        ttk.Label(
            parent,
            text="Click a tile image, then paint it into the level with the left mouse button.",
            wraplength=390,
        ).pack(anchor="w", pady=(0, 8))
        self.tile_palette = TilePaletteCanvas(parent, self.data, self._select_paint_tile)
        self.tile_palette.pack(fill="both", expand=True)

        info = ttk.LabelFrame(parent, text="Selected paint tile", padding=8)
        info.pack(fill="x", pady=(8, 0))
        self.tile_info_var = tk.StringVar(value="Tile 0")
        ttk.Label(info, textvariable=self.tile_info_var, font=("TkDefaultFont", 9, "bold")).pack(anchor="w")
        ttk.Label(
            info,
            text="Left click in the level: paint · right click: sample from the map",
            foreground="#555555",
            wraplength=390,
        ).pack(anchor="w", pady=(4, 0))

    def _build_monsters_card(self, parent: ttk.Frame) -> None:
        ttk.Label(
            parent,
            text="Select a slot or click a monster in the level. In this tab the map is select-and-move only: drag monsters, or double-click to place the selected slot.",
            wraplength=390,
        ).pack(anchor="w", pady=(0, 8))

        self.monster_sprite_frame = ttk.LabelFrame(parent, text="Level monster sprite", padding=8)
        self.monster_sprite_frame.pack(fill="x", pady=(0, 8))
        ttk.Label(
            self.monster_sprite_frame,
            text=(
                "This chooses the creature sprite family for the whole level. "
                "Save DAVE.EXE writes the per-level sprite choice into the executable via the editor's monster-sprite lookup patch."
            ),
            wraplength=390,
            justify="left",
        ).pack(anchor="w", pady=(0, 6))
        self.monster_sprite_buttons_frame = ttk.Frame(self.monster_sprite_frame)
        self.monster_sprite_buttons_frame.pack(fill="x")
        self.monster_sprite_status = ttk.Label(self.monster_sprite_frame, textvariable=self.monster_sprite_type_var, wraplength=390)
        self.monster_sprite_status.pack(anchor="w", pady=(6, 0))
        self._monster_sprite_button_photos: dict[int, ImageTk.PhotoImage] = {}
        self._monster_sprite_button_widgets: dict[int | None, tk.Widget] = {}

        self.monster_cards_frame = ttk.LabelFrame(parent, text="Monster slots", padding=8)
        self.monster_cards_frame.pack(fill="x")
        self.monster_card_widgets: dict[int, dict[str, tk.Widget]] = {}

        form = ttk.LabelFrame(parent, text="Selected monster inspector", padding=8)
        form.pack(fill="x", pady=(10, 0))
        ttk.Label(form, textvariable=self.monster_slot_var, font=("TkDefaultFont", 9, "bold")).grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 6))
        ttk.Checkbutton(form, text="Enabled", variable=self.monster_enabled_var).grid(row=1, column=0, columnspan=2, sticky="w")
        self._number_row(form, 2, "Pixel X", self.monster_x_var, -32768, 32767)
        self._number_row(form, 3, "Pixel Y", self.monster_y_var, -32768, 32767)
        self._number_row(form, 4, "Path offset", self.monster_path_var, 0, 65535)
        self._number_row(form, 5, "Calmness", self.monster_calmness_var, -32768, 32767)
        ttk.Button(form, text="Apply monster slot", command=self._apply_monster_slot).grid(row=6, column=0, columnspan=2, sticky="ew", pady=(8, 0))
        form.grid_columnconfigure(1, weight=1)

    @staticmethod
    def _number_row(parent: ttk.Frame, row: int, label: str, variable: tk.Variable, minimum: int, maximum: int) -> None:
        ttk.Label(parent, text=label).grid(row=row, column=0, sticky="w", pady=2)
        ttk.Spinbox(parent, from_=minimum, to=maximum, textvariable=variable, width=12).grid(row=row, column=1, sticky="ew", pady=2)

    def _build_paths_card(self, parent: ttk.Frame) -> None:
        ttk.Label(
            parent,
            text="Dangerous Dave stores one shared movement path per level. Edit that path visually here; monsters can start from different path offsets.",
            wraplength=390,
        ).pack(anchor="w", pady=(0, 8))
        self.path_editor = SharedPathEditor(
            parent,
            on_change=self._on_graphical_path_changed,
            on_status=self.status_var.set,
        )
        self.path_editor.pack(fill="both", expand=True)

        info = ttk.LabelFrame(parent, text="Path point", padding=8)
        info.pack(fill="x", pady=(8, 0))
        self.path_point_info_var = tk.StringVar(value="No path point selected. Click a point in the graph.")
        ttk.Label(info, textvariable=self.path_point_info_var, wraplength=390).pack(anchor="w")
        ttk.Label(
            info,
            text="Drag a point to move it · Delete removes it · double-click the path to insert a point",
            foreground="#555555",
            wraplength=390,
        ).pack(anchor="w", pady=(4, 0))

    def current_level(self) -> Level | None:
        return self.level_by_label.get(self.level_var.get())

    def _on_level_changed(self, *_args: object) -> None:
        self.selected_cell = None
        self.selected_monster_slot = None
        self.selected_path_index = None
        self._reload_monster_sprite_selector()
        self._reload_monsters()
        self._reload_path_steps()
        self.refresh()

    def _sync_tile_spin(self, *_args: object) -> None:
        tile_id = self._validated_int(self.selected_tile_var, 0, 0, 999)
        self.tile_info_var.set(f"Tile {tile_id} / 0x{tile_id:02X}")

    @staticmethod
    def _validated_int(variable: tk.Variable, fallback: int, minimum: int, maximum: int) -> int:
        try:
            value = int(variable.get())
        except (TypeError, ValueError, tk.TclError):
            value = fallback
        value = max(minimum, min(maximum, value))
        variable.set(value)
        return value

    def _reload_tile_palette(self) -> None:
        self.tile_palette.reload()
        if self.tile_palette.selected_tile_id is not None:
            self._select_paint_tile(self.tile_palette.selected_tile_id)

    def reload_tileset(self) -> None:
        self._reload_tile_palette()
        self._reload_monster_sprite_selector()
        self._reload_monsters(keep_selection=True)
        self.refresh()

    def _select_paint_tile(self, tile_id: int) -> None:
        self.selected_tile_var.set(tile_id)
        self.tile_info_var.set(f"Tile {tile_id} / 0x{tile_id:02X}")
        if hasattr(self, "selected_paint_tile_label"):
            self.selected_paint_tile_label.configure(text=f"Paint: {tile_id} / 0x{tile_id:02X}")

    def _event_to_world(self, event: tk.Event) -> tuple[float, float]:
        zoom = LevelPreviewTab._validated_spin(self.zoom_var, 2, 1, 6)
        canvas_x = self.canvas.canvas.canvasx(event.x)
        canvas_y = self.canvas.canvas.canvasy(event.y)
        return canvas_x / zoom, canvas_y / zoom

    def _event_to_tile(self, event: tk.Event) -> tuple[int, int] | None:
        level = self.current_level()
        if level is None:
            return None
        world_x, world_y = self._event_to_world(event)
        tile_x = int(world_x // 16)
        tile_y = int(world_y // 16)
        if 0 <= tile_x < level.width and 0 <= tile_y < level.height:
            return tile_x, tile_y
        return None

    def _monster_at_event(self, event: tk.Event) -> Monster | None:
        level = self.current_level()
        if level is None:
            return None
        world_x, world_y = self._event_to_world(event)
        sprite = self.data.monster_preview_sprite(level)
        sprite_w, sprite_h = sprite.size if sprite is not None else (16, 16)
        for monster in reversed(list(level.monsters or [])):
            if not monster.enabled:
                continue
            if (
                monster.pixel_x <= world_x <= monster.pixel_x + sprite_w
                and monster.pixel_y <= world_y <= monster.pixel_y + sprite_h
            ):
                return monster
        return None

    def _inspector_mode(self) -> str:
        """Return the active right-hand editor mode."""
        try:
            index = self.inspector.index("current")
        except tk.TclError:
            return "tiles"
        return {0: "tiles", 1: "monsters", 2: "paths"}.get(index, "tiles")

    def _on_inspector_tab_changed(self, _event: tk.Event | None = None) -> None:
        mode = self._inspector_mode()
        if mode == "tiles":
            self.status_var.set("Tiles mode: left click paints · drag paints · right click samples.")
        elif mode == "monsters":
            self.status_var.set("Monsters mode: click selects · drag moves · double-click places the selected monster slot.")
        else:
            self.status_var.set("Paths mode: edit the shared monster path in the path panel on the right.")

    def _replace_monster(self, replacement: Monster) -> None:
        level = self.current_level()
        if level is None:
            return
        level.monsters = [replacement if monster.slot == replacement.slot else monster for monster in list(level.monsters or [])]

    def _selected_monster(self) -> Monster | None:
        level = self.current_level()
        if level is None or self.selected_monster_slot is None:
            return None
        return next((monster for monster in list(level.monsters or []) if monster.slot == self.selected_monster_slot), None)

    def _set_monster_position(self, monster: Monster, pixel_x: int, pixel_y: int, *, update_cards: bool) -> None:
        replacement = Monster(
            slot=monster.slot,
            enabled=monster.enabled,
            pixel_x=pixel_x,
            pixel_y=pixel_y,
            path_offset=monster.path_offset,
            calmness=monster.calmness,
        )
        self._replace_monster(replacement)
        self.selected_monster_slot = replacement.slot
        self.monster_x_var.set(replacement.pixel_x)
        self.monster_y_var.set(replacement.pixel_y)
        if update_cards:
            self._reload_monsters(keep_selection=True)
        self.refresh()

    def _map_left_down(self, event: tk.Event) -> None:
        mode = self._inspector_mode()
        self._suppress_map_paint_drag = False
        if mode == "tiles":
            self._paint_tile_at_event(event)
            return
        if mode != "monsters":
            return

        monster = self._monster_at_event(event)
        self._dragged_monster_slot = None
        self._monster_drag_offset = None
        self._monster_drag_moved = False
        if monster is None:
            return

        self._select_monster_slot(monster.slot, source="map")
        world_x, world_y = self._event_to_world(event)
        self._dragged_monster_slot = monster.slot
        self._monster_drag_offset = (world_x - monster.pixel_x, world_y - monster.pixel_y)
        self.status_var.set(f"Selected M{monster.slot + 1}. Drag to move it, or double-click elsewhere to place it.")
        self.refresh()

    def _map_left_drag(self, event: tk.Event) -> None:
        mode = self._inspector_mode()
        if mode == "tiles":
            self._paint_tile_at_event(event)
            return
        if mode != "monsters" or self._dragged_monster_slot is None or self._monster_drag_offset is None:
            return

        level = self.current_level()
        if level is None:
            return
        monster = next((m for m in list(level.monsters or []) if m.slot == self._dragged_monster_slot), None)
        if monster is None:
            return
        world_x, world_y = self._event_to_world(event)
        offset_x, offset_y = self._monster_drag_offset
        new_x = int(round(world_x - offset_x))
        new_y = int(round(world_y - offset_y))
        if new_x == monster.pixel_x and new_y == monster.pixel_y:
            return
        self._monster_drag_moved = True
        self._set_monster_position(monster, new_x, new_y, update_cards=False)
        self.status_var.set(f"Moved M{monster.slot + 1} to ({new_x}, {new_y}) px.")

    def _map_left_up(self, _event: tk.Event) -> None:
        mode = self._inspector_mode()
        if mode == "monsters" and self._dragged_monster_slot is not None:
            if self._monster_drag_moved:
                self._reload_monsters(keep_selection=True)
            self._dragged_monster_slot = None
            self._monster_drag_offset = None
            self._monster_drag_moved = False
        self._suppress_map_paint_drag = False

    def _map_double_left(self, event: tk.Event) -> None:
        if self._inspector_mode() != "monsters":
            return
        monster = self._selected_monster()
        if monster is None:
            self.status_var.set("Double-click placement needs a selected monster slot first.")
            return
        world_x, world_y = self._event_to_world(event)
        new_x = int(round(world_x))
        new_y = int(round(world_y))
        self._set_monster_position(monster, new_x, new_y, update_cards=True)
        self.status_var.set(f"Placed M{monster.slot + 1} at ({new_x}, {new_y}) px.")

    def _paint_tile_at_event(self, event: tk.Event) -> None:
        if self._inspector_mode() != "tiles":
            return
        cell = self._event_to_tile(event)
        level = self.current_level()
        if level is None or cell is None:
            return
        tile_x, tile_y = cell
        tile_id = self._validated_int(self.selected_tile_var, 0, 0, 999)
        index = tile_y * level.width + tile_x
        if 0 <= index < len(level.tiles):
            level.tiles[index] = tile_id
            self.selected_cell = cell
            self.status_var.set(f"Painted tile {tile_id} / 0x{tile_id:02X} at ({tile_x}, {tile_y}).")
            self.refresh()

    def _sample_tile_at_event(self, event: tk.Event) -> None:
        if self._inspector_mode() != "tiles":
            return
        cell = self._event_to_tile(event)
        level = self.current_level()
        if level is None or cell is None:
            return
        tile_x, tile_y = cell
        tile_id = level.tiles[tile_y * level.width + tile_x]
        self._select_paint_tile(tile_id)
        self.tile_palette.select(tile_id)
        self.selected_cell = cell
        self.status_var.set(f"Sampled tile {tile_id} / 0x{tile_id:02X} from ({tile_x}, {tile_y}).")
        self.refresh()

    def _update_hover_status(self, event: tk.Event) -> None:
        mode = self._inspector_mode()
        if mode == "monsters":
            monster = self._monster_at_event(event)
            if monster is not None:
                self.status_var.set(f"Monsters mode · hover M{monster.slot + 1} at ({monster.pixel_x}, {monster.pixel_y}) · click select · drag move")
            else:
                world_x, world_y = self._event_to_world(event)
                self.status_var.set(f"Monsters mode · cursor ({int(world_x)}, {int(world_y)}) px · double-click places selected slot")
            return
        if mode == "paths":
            self.status_var.set("Paths mode: use the graphical shared-path editor on the right.")
            return
        cell = self._event_to_tile(event)
        level = self.current_level()
        if level is None or cell is None:
            return
        tile_x, tile_y = cell
        tile_id = level.tiles[tile_y * level.width + tile_x]
        self.status_var.set(f"Tiles mode · cursor ({tile_x}, {tile_y}) · tile {tile_id} / 0x{tile_id:02X} · left paint · right sample")

    def _reload_monster_sprite_selector(self) -> None:
        level = self.current_level()
        if level is None or not hasattr(self, "monster_sprite_buttons_frame"):
            return
        for child in self.monster_sprite_buttons_frame.winfo_children():
            child.destroy()
        self._monster_sprite_button_photos.clear()
        self._monster_sprite_button_widgets.clear()

        selected_type = level.monster_sprite_type
        stock_type = self.data.stock_creature_index_for_level(level)
        selected_label = "None" if selected_type is None else f"Creature {selected_type + 1}"
        if selected_type == stock_type:
            source = "stock level mapping"
        elif selected_type is None:
            source = "unspecified; save falls back to a valid creature ID"
        else:
            source = "saved per-level creature choice"
        self.monster_sprite_type_var.set(f"Selected sprite: {selected_label} · {source}")

        def make_button(parent: tk.Misc, *, label: str, creature_type: int | None, image: Image.Image | None) -> tk.Widget:
            active = creature_type == selected_type
            frame = tk.Frame(
                parent,
                background="#303030" if active else "#1f1f1f",
                highlightbackground="#ffeb3b" if active else "#606060",
                highlightcolor="#ffeb3b" if active else "#606060",
                highlightthickness=3 if active else 1,
                bd=0,
                padx=4,
                pady=4,
                cursor="hand2",
            )
            title = tk.Label(
                frame,
                text=label,
                background=frame["background"],
                foreground="#ffffff" if active else "#dddddd",
                font=("TkDefaultFont", 8, "bold"),
                cursor="hand2",
            )
            title.pack(anchor="center")
            if image is not None and creature_type is not None:
                photo = ImageTk.PhotoImage(image)
                self._monster_sprite_button_photos[creature_type] = photo
                icon = tk.Label(frame, image=photo, background=frame["background"], cursor="hand2")
            else:
                icon = tk.Label(
                    frame,
                    text="—",
                    width=6,
                    height=2,
                    background=frame["background"],
                    foreground="#c8c8c8",
                    font=("TkDefaultFont", 10, "bold"),
                    cursor="hand2",
                )
            icon.pack(anchor="center", pady=(3, 0))
            for widget in (frame, title, icon):
                widget.bind("<Button-1>", lambda _event, t=creature_type: self._set_level_monster_sprite_type(t))
            return frame

        options: list[tuple[str, int | None, Image.Image | None]] = [("None", None, None)]
        original_type = level.monster_sprite_type
        try:
            for creature_type in range(8):
                level.monster_sprite_type = creature_type
                sprite = self.data.monster_preview_sprite(level)
                icon = None
                if sprite is not None:
                    icon = sprite.resize((sprite.width * 2, sprite.height * 2), Image.Resampling.NEAREST)
                options.append((f"C{creature_type + 1}", creature_type, icon))
        finally:
            level.monster_sprite_type = original_type

        for idx, (label, creature_type, image) in enumerate(options):
            widget = make_button(self.monster_sprite_buttons_frame, label=label, creature_type=creature_type, image=image)
            widget.grid(row=idx // 3, column=idx % 3, sticky="nsew", padx=3, pady=3)
            self.monster_sprite_buttons_frame.grid_columnconfigure(idx % 3, weight=1)
            self._monster_sprite_button_widgets[creature_type] = widget

    def _set_level_monster_sprite_type(self, creature_type: int | None) -> None:
        level = self.current_level()
        if level is None:
            return
        if creature_type is not None:
            creature_type = max(0, min(7, int(creature_type)))
        level.monster_sprite_type = creature_type
        label = "None" if creature_type is None else f"Creature {creature_type + 1}"
        self.status_var.set(f"Level monster sprite changed to {label}; Save DAVE.EXE will write this choice into the executable.")
        self._reload_monster_sprite_selector()
        self._reload_monsters(keep_selection=True)
        self.refresh()

    def _reload_monsters(self, *, keep_selection: bool = False) -> None:
        level = self.current_level()
        if level is None:
            return
        previous_slot = self.selected_monster_slot if keep_selection else None
        for child in self.monster_cards_frame.winfo_children():
            child.destroy()
        self.monster_card_widgets.clear()
        self._monster_card_photos: dict[int, ImageTk.PhotoImage] = {}

        sprite = self.data.monster_preview_sprite(level)
        icon: Image.Image | None = None
        if sprite is not None:
            icon = sprite.resize((sprite.width * 2, sprite.height * 2), Image.Resampling.NEAREST)

        monsters = list(level.monsters or [])
        for pos, monster in enumerate(monsters):
            selected = monster.slot == previous_slot
            card = tk.Frame(
                self.monster_cards_frame,
                background="#272727" if monster.enabled else "#1f1f1f",
                highlightbackground="#ffeb3b" if selected else "#606060",
                highlightcolor="#ffeb3b" if selected else "#606060",
                highlightthickness=3 if selected else 1,
                bd=0,
                padx=6,
                pady=6,
                cursor="hand2",
            )
            card.grid(row=pos // 2, column=pos % 2, sticky="nsew", padx=4, pady=4)
            self.monster_cards_frame.grid_columnconfigure(pos % 2, weight=1)

            header = tk.Label(
                card,
                text=f"M{monster.slot + 1} {'ON' if monster.enabled else 'OFF'}",
                background=card["background"],
                foreground="#ffffff" if monster.enabled else "#b0b0b0",
                font=("TkDefaultFont", 9, "bold"),
                cursor="hand2",
            )
            header.pack(anchor="w")
            if icon is not None:
                photo = ImageTk.PhotoImage(icon)
                self._monster_card_photos[monster.slot] = photo
                image_label = tk.Label(card, image=photo, background=card["background"], cursor="hand2")
                image_label.pack(anchor="center", pady=(5, 5))
            else:
                image_label = tk.Label(
                    card,
                    text="No sprite\nfor this level",
                    background=card["background"],
                    foreground="#c8c8c8",
                    justify="center",
                    cursor="hand2",
                )
                image_label.pack(anchor="center", pady=(5, 5))
            details = tk.Label(
                card,
                text=f"({monster.pixel_x}, {monster.pixel_y})\npath {monster.path_offset} · calm {monster.calmness}",
                background=card["background"],
                foreground="#dddddd" if monster.enabled else "#9a9a9a",
                justify="left",
                font=("Consolas", 8),
                cursor="hand2",
            )
            details.pack(anchor="w")
            for widget in (card, header, image_label, details):
                widget.bind("<Button-1>", lambda _event, slot=monster.slot: self._select_monster_slot(slot, source="card"))
            self.monster_card_widgets[monster.slot] = {"card": card, "header": header, "details": details}

        target_slot: int | None = previous_slot
        if target_slot is None and monsters:
            target_slot = monsters[0].slot
        if target_slot is not None:
            self._select_monster_slot(target_slot, source="reload", refresh_cards=False)

    def _select_monster_slot(self, slot: int, *, source: str, refresh_cards: bool = True) -> None:
        level = self.current_level()
        if level is None:
            return
        monster = next((m for m in (level.monsters or []) if m.slot == slot), None)
        if monster is None:
            return
        self.selected_monster_slot = slot
        self.monster_slot_var.set(f"Editing M{slot + 1}")
        self.monster_enabled_var.set(monster.enabled)
        self.monster_x_var.set(monster.pixel_x)
        self.monster_y_var.set(monster.pixel_y)
        self.monster_path_var.set(monster.path_offset)
        self.monster_calmness_var.set(monster.calmness)
        if refresh_cards:
            self._reload_monsters(keep_selection=True)
        if source in {"map", "card"}:
            self.inspector.select(1)
            self.status_var.set(f"Selected monster M{slot + 1}.")

    def _apply_monster_slot(self) -> None:
        level = self.current_level()
        if level is None or self.selected_monster_slot is None:
            return
        monsters = list(level.monsters or [])
        slot = self.selected_monster_slot
        replacement = Monster(
            slot=slot,
            enabled=bool(self.monster_enabled_var.get()),
            pixel_x=self._validated_int(self.monster_x_var, 0, -32768, 32767),
            pixel_y=self._validated_int(self.monster_y_var, 0, -32768, 32767),
            path_offset=self._validated_int(self.monster_path_var, 0, 0, 65535),
            calmness=self._validated_int(self.monster_calmness_var, 0, -32768, 32767),
        )
        level.monsters = [replacement if monster.slot == slot else monster for monster in monsters]
        self.status_var.set(f"Updated monster slot M{slot + 1}.")
        self._reload_monsters(keep_selection=True)
        self.refresh()

    def _reload_path_steps(self) -> None:
        level = self.current_level()
        self.path_editor.set_level(level)
        self.path_point_info_var.set(self.path_editor.selected_point_text())

    def _on_graphical_path_changed(self, *, refresh_only: bool) -> None:
        self.path_point_info_var.set(self.path_editor.selected_point_text())
        if not refresh_only:
            self.refresh()

    def refresh(self, *_args: object) -> None:
        level = self.current_level()
        if level is None:
            return
        zoom = LevelPreviewTab._validated_spin(self.zoom_var, 2, 1, 6)
        image = self.data.render_level(
            level,
            scale=zoom,
            show_grid=self.grid_var.get(),
            show_entities=self.entities_var.get(),
        )
        self.canvas.set_image(image)
        self.canvas.draw_level_overlay(
            self.data,
            level,
            scale=zoom,
            show_tile_ids=self.tile_ids_var.get(),
            show_monster_paths=self.monster_paths_var.get(),
            show_entities=self.entities_var.get(),
        )
        if self.selected_cell is not None:
            tile_x, tile_y = self.selected_cell
            px = tile_x * 16 * zoom
            py = tile_y * 16 * zoom
            self.canvas.canvas.create_rectangle(
                px, py, px + 16 * zoom, py + 16 * zoom,
                outline="#ffeb3b", width=2, tags=("overlay", "editor-selection"),
            )
        if self.selected_monster_slot is not None:
            monster = next((m for m in (level.monsters or []) if m.slot == self.selected_monster_slot), None)
            if monster is not None and monster.enabled:
                sprite = self.data.monster_preview_sprite(level)
                sprite_w, sprite_h = sprite.size if sprite is not None else (16, 16)
                x0 = monster.pixel_x * zoom
                y0 = monster.pixel_y * zoom
                self.canvas.canvas.create_rectangle(
                    x0 - 2, y0 - 2,
                    x0 + sprite_w * zoom + 2, y0 + sprite_h * zoom + 2,
                    outline="#ffeb3b", width=2, tags=("overlay", "monster-selection"),
                )


@dataclass
class SimulatorMonsterState:
    slot: int
    x: int
    y: int
    step_index: int = 0
    remaining_dx: int = 0
    remaining_dy: int = 0


class SimulatorTab(ttk.Frame):
    """Gameplay-style visual simulator for the currently loaded level data."""

    FRAME_DELAY_MS = 33

    def __init__(self, master: tk.Misc, data: DaveGameData) -> None:
        super().__init__(master)
        self.data = data
        self.levels = [level for level in data.levels if level.key.startswith("level_")]
        self.level_by_label = {level.name: level for level in self.levels}

        self.level_var = tk.StringVar(value=self.levels[0].name if self.levels else "")
        self.zoom_var = tk.IntVar(value=3)
        self.view_x_var = tk.IntVar(value=0)
        self.playing_var = tk.BooleanVar(value=True)
        self.show_player_var = tk.BooleanVar(value=True)
        self.status_var = tk.StringVar(value="Simulator runs the viewport animation and monster paths from level data.")

        self.tick = 0
        self._after_id: str | None = None
        self._monster_states: list[SimulatorMonsterState] = []
        self._path_steps: list[tuple[int, int]] = []

        split = ttk.Panedwindow(self, orient="horizontal")
        split.pack(fill="both", expand=True)

        side = ttk.Frame(split, padding=8)
        preview = ttk.Frame(split, padding=(0, 8, 8, 8))
        split.add(side, weight=0)
        split.add(preview, weight=1)

        self._build_controls(side)
        self.canvas = ScrollableImageCanvas(preview)
        self.canvas.pack(fill="both", expand=True)

        self._reset_simulation(set_default_view=True)
        self.refresh()
        self._schedule_tick()

    def _build_controls(self, parent: ttk.Frame) -> None:
        controls = ttk.LabelFrame(parent, text="Simulator", padding=10)
        controls.pack(fill="x")

        ttk.Label(controls, text="Level").grid(row=0, column=0, sticky="w", pady=(0, 4))
        level_combo = ttk.Combobox(
            controls,
            textvariable=self.level_var,
            values=list(self.level_by_label.keys()),
            state="readonly",
            width=24,
        )
        level_combo.grid(row=1, column=0, columnspan=3, sticky="ew", pady=(0, 10))
        level_combo.bind("<<ComboboxSelected>>", self._on_level_changed)

        ttk.Label(controls, text="Zoom").grid(row=2, column=0, sticky="w")
        zoom = ttk.Spinbox(
            controls,
            from_=1,
            to=6,
            textvariable=self.zoom_var,
            width=6,
            command=self.refresh,
        )
        zoom.grid(row=2, column=1, sticky="w", padx=(8, 0))
        zoom.bind("<Return>", self.refresh)
        zoom.bind("<FocusOut>", self.refresh)

        button_row = ttk.Frame(controls)
        button_row.grid(row=3, column=0, columnspan=3, sticky="ew", pady=(12, 8))
        ttk.Button(button_row, text="Play / Pause", command=self._toggle_playing).pack(side="left")
        ttk.Button(button_row, text="Reset", command=self._reset_and_refresh).pack(side="left", padx=(8, 0))
        ttk.Button(button_row, text="Step", command=self._step_once).pack(side="left", padx=(8, 0))

        ttk.Checkbutton(
            controls,
            text="Show Dave at spawn",
            variable=self.show_player_var,
            command=self.refresh,
        ).grid(row=4, column=0, columnspan=3, sticky="w", pady=(0, 10))

        viewport_frame = ttk.LabelFrame(controls, text="Viewport X", padding=8)
        viewport_frame.grid(row=5, column=0, columnspan=3, sticky="ew")
        self.view_x_scale = ttk.Scale(
            viewport_frame,
            from_=0,
            to=80,
            orient="horizontal",
            command=self._on_view_scale,
        )
        self.view_x_scale.pack(fill="x")
        self.view_x_label = ttk.Label(viewport_frame, text="tile 0 / 80")
        self.view_x_label.pack(anchor="w", pady=(4, 0))

        controls.grid_columnconfigure(0, weight=1)

        info = ttk.LabelFrame(parent, text="Simulation model", padding=8)
        info.pack(fill="x", pady=(10, 0))
        ttk.Label(
            info,
            justify="left",
            wraplength=320,
            text=(
                "World viewport: 20×10 tiles. Animated environmental frames are drawn from "
                "the tile runs used by the game-style renderer. Monsters consume the level's "
                "relative path steps pixel-by-pixel and loop at the path terminator."
            ),
        ).pack(anchor="w")

        ttk.Label(parent, textvariable=self.status_var, padding=(3, 8), wraplength=340, justify="left").pack(fill="x")

    def current_level(self) -> Level | None:
        return self.level_by_label.get(self.level_var.get())

    def reload_video_mode(self) -> None:
        self.refresh()

    def sync_from_current_level(self) -> None:
        """Reload monster/path simulation state from the live in-memory level model.

        The Level Editor mutates Level objects directly.  Rebuilding simulation
        state when the Simulator tab is entered keeps it aligned with freshly
        edited monster positions and shared path points without resetting the
        user's chosen viewport.
        """
        self._reset_simulation(set_default_view=False)
        self.refresh()

    def _on_level_changed(self, *_args: object) -> None:
        self._reset_simulation(set_default_view=True)
        self.refresh()

    def _toggle_playing(self) -> None:
        self.playing_var.set(not self.playing_var.get())
        state = "playing" if self.playing_var.get() else "paused"
        self.status_var.set(f"Simulator {state}.")
        if self.playing_var.get():
            self._schedule_tick()

    def _reset_and_refresh(self) -> None:
        self._reset_simulation(set_default_view=False)
        self.refresh()
        self.status_var.set("Simulator reset to level spawn positions and path starts.")

    def _step_once(self) -> None:
        self._advance_simulation()
        self.refresh()
        self.status_var.set(f"Advanced to simulation tick {self.tick}.")

    def _schedule_tick(self) -> None:
        if self._after_id is not None:
            return
        self._after_id = self.after(self.FRAME_DELAY_MS, self._on_tick)

    def _on_tick(self) -> None:
        self._after_id = None
        if self.playing_var.get():
            self._advance_simulation()
            self.refresh()
            self._schedule_tick()

    def _reset_simulation(self, *, set_default_view: bool) -> None:
        level = self.current_level()
        self.tick = 0
        self._monster_states = []
        self._path_steps = level.decoded_path_steps() if level is not None else []
        if level is not None:
            for monster in level.monsters or []:
                if not monster.enabled:
                    continue
                start_step = monster.path_offset % len(self._path_steps) if self._path_steps else 0
                self._monster_states.append(
                    SimulatorMonsterState(
                        slot=monster.slot,
                        x=monster.pixel_x,
                        y=monster.pixel_y,
                        step_index=start_step,
                    )
                )
            if set_default_view:
                self._set_default_view_x(level)
        else:
            self.view_x_var.set(0)
            self.view_x_scale.set(0)

    def _set_default_view_x(self, level: Level) -> None:
        if level.start_x_px is not None:
            spawn_tile_x = level.start_x_px // 16
            view_x = max(0, min(max(0, level.width - 20), spawn_tile_x - 2))
        else:
            view_x = 0
        self.view_x_var.set(view_x)
        self.view_x_scale.configure(to=max(0, level.width - 20))
        self.view_x_scale.set(view_x)
        self._update_view_label()

    def _on_view_scale(self, raw_value: str) -> None:
        level = self.current_level()
        maximum = max(0, level.width - 20) if level is not None else 0
        try:
            value = int(round(float(raw_value)))
        except (TypeError, ValueError):
            value = self.view_x_var.get()
        value = max(0, min(maximum, value))
        if value != self.view_x_var.get():
            self.view_x_var.set(value)
            self.refresh()
        self._update_view_label()

    def _update_view_label(self) -> None:
        level = self.current_level()
        maximum = max(0, level.width - 20) if level is not None else 0
        self.view_x_label.configure(text=f"tile {self.view_x_var.get()} / {maximum}")

    def _advance_simulation(self) -> None:
        self.tick += 1
        if not self._path_steps:
            return
        for state in self._monster_states:
            # The original-style loop moves each monster twice per global tick.
            for _ in range(2):
                if state.remaining_dx == 0 and state.remaining_dy == 0:
                    dx, dy = self._path_steps[state.step_index % len(self._path_steps)]
                    state.remaining_dx = int(dx)
                    state.remaining_dy = int(dy)
                    state.step_index = (state.step_index + 1) % len(self._path_steps)

                if state.remaining_dx < 0:
                    state.x -= 1
                    state.remaining_dx += 1
                elif state.remaining_dx > 0:
                    state.x += 1
                    state.remaining_dx -= 1

                if state.remaining_dy < 0:
                    state.y -= 1
                    state.remaining_dy += 1
                elif state.remaining_dy > 0:
                    state.y += 1
                    state.remaining_dy -= 1

    def refresh(self, *_args: object) -> None:
        level = self.current_level()
        if level is None:
            return
        zoom = LevelPreviewTab._validated_spin(self.zoom_var, 3, 1, 6)
        maximum = max(0, level.width - 20)
        view_x = max(0, min(maximum, int(self.view_x_var.get())))
        self.view_x_var.set(view_x)
        self.view_x_scale.configure(to=maximum)
        if int(round(float(self.view_x_scale.get()))) != view_x:
            self.view_x_scale.set(view_x)
        self._update_view_label()

        positions = [(state.x, state.y) for state in self._monster_states]
        image = self.data.render_simulator_view(
            level,
            tick=self.tick,
            view_x_tiles=view_x,
            monster_positions=positions,
            scale=zoom,
            show_player=self.show_player_var.get(),
        )
        self.canvas.set_image(image)



class GraphicsBrowserTab(ttk.Frame):
    def __init__(self, master: tk.Misc, data: DaveGameData) -> None:
        super().__init__(master)
        self.data = data
        self.chunks = data.tileset.chunks
        self.preview_zoom_var = tk.IntVar(value=5)
        self.sheet_zoom_var = tk.IntVar(value=2)
        self.chunk_by_iid: dict[str, GraphicChunk] = {}

        split = ttk.Panedwindow(self, orient="horizontal")
        split.pack(fill="both", expand=True)

        left = ttk.Frame(split, padding=8)
        right = ttk.Frame(split, padding=(0, 8, 8, 8))
        split.add(left, weight=0)
        split.add(right, weight=1)

        self.browser_title = ttk.Label(left, text="")
        self.browser_title.pack(anchor="w", pady=(0, 6))
        table_frame = ttk.Frame(left)
        table_frame.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(
            table_frame,
            columns=("kind", "size", "offset"),
            show="tree headings",
            height=28,
            selectmode="browse",
        )
        self.tree.heading("#0", text="#")
        self.tree.heading("kind", text="Kind")
        self.tree.heading("size", text="Size")
        self.tree.heading("offset", text="Offset")
        self.tree.column("#0", width=62, anchor="e", stretch=False)
        self.tree.column("kind", width=86, stretch=False)
        self.tree.column("size", width=92, stretch=False)
        self.tree.column("offset", width=92, stretch=False)
        tree_y = ttk.Scrollbar(table_frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=tree_y.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        tree_y.grid(row=0, column=1, sticky="ns")
        table_frame.grid_rowconfigure(0, weight=1)
        table_frame.grid_columnconfigure(0, weight=1)
        self.tree.bind("<<TreeviewSelect>>", self.refresh_selected)

        self.notebook = ttk.Notebook(right)
        self.notebook.pack(fill="both", expand=True)

        selected_tab = ttk.Frame(self.notebook, padding=8)
        sheet_tab = ttk.Frame(self.notebook, padding=8)
        self.notebook.add(selected_tab, text="Selected Graphic")
        self.notebook.add(sheet_tab, text="Small Graphics Sheet")

        selected_toolbar = ttk.Frame(selected_tab)
        selected_toolbar.pack(fill="x", pady=(0, 8))
        ttk.Label(selected_toolbar, text="Preview zoom").pack(side="left")
        preview_spin = ttk.Spinbox(
            selected_toolbar,
            from_=1,
            to=12,
            textvariable=self.preview_zoom_var,
            width=6,
            command=self.refresh_selected,
        )
        preview_spin.pack(side="left", padx=(8, 0))
        preview_spin.bind("<Return>", self.refresh_selected)
        preview_spin.bind("<FocusOut>", self.refresh_selected)

        self.preview_canvas = ScrollableImageCanvas(selected_tab)
        self.preview_canvas.pack(fill="both", expand=True)

        info_frame = ttk.LabelFrame(selected_tab, text="Selected graphic metadata", padding=6)
        info_frame.pack(fill="x", pady=(8, 0))
        self.info = tk.Text(
            info_frame,
            height=7,
            wrap="none",
            font=("Consolas", 9),
            background="#f7f7f7",
        )
        self.info.pack(fill="x")
        self.info.configure(state="disabled")

        sheet_toolbar = ttk.Frame(sheet_tab)
        sheet_toolbar.pack(fill="x", pady=(0, 8))
        ttk.Label(sheet_toolbar, text="Sheet zoom").pack(side="left")
        sheet_spin = ttk.Spinbox(
            sheet_toolbar,
            from_=1,
            to=5,
            textvariable=self.sheet_zoom_var,
            width=6,
            command=self.refresh_sheet,
        )
        sheet_spin.pack(side="left", padx=(8, 0))
        sheet_spin.bind("<Return>", self.refresh_sheet)
        sheet_spin.bind("<FocusOut>", self.refresh_sheet)

        self.sheet_canvas = ScrollableImageCanvas(sheet_tab)
        self.sheet_canvas.pack(fill="both", expand=True)

        self.reload_chunks()

    def reload_chunks(self) -> None:
        self.chunks = self.data.tileset.chunks
        self.chunk_by_iid.clear()
        for iid in self.tree.get_children():
            self.tree.delete(iid)
        self.browser_title.configure(
            text=f"Graphics chunks from {self.data.video_mode} tileset · {len(self.chunks)} chunks"
        )
        for chunk in self.chunks:
            iid = f"chunk_{chunk.index}"
            self.chunk_by_iid[iid] = chunk
            self.tree.insert(
                "",
                "end",
                iid=iid,
                text=f"{chunk.index:03d}",
                values=(chunk.kind, f"{chunk.width}×{chunk.height}", f"0x{chunk.data_offset:05X}"),
            )
        if self.chunks:
            first_iid = f"chunk_{self.chunks[0].index}"
            self.tree.selection_set(first_iid)
            self.tree.focus(first_iid)
        self.refresh_selected()
        self.refresh_sheet()

    def selected_chunk(self) -> GraphicChunk | None:
        selection = self.tree.selection()
        if not selection:
            return None
        return self.chunk_by_iid.get(selection[0])

    def refresh_selected(self, *_args: object) -> None:
        chunk = self.selected_chunk()
        if chunk is None:
            return
        zoom = LevelPreviewTab._validated_spin(self.preview_zoom_var, 5, 1, 12)
        image = self.data.render_chunk(chunk, scale=zoom)
        self.preview_canvas.set_image(image)
        LevelPreviewTab._set_text(
            self.info,
            "\n".join([
                f"Video mode: {self.data.video_mode}",
                f"Index: {chunk.index}",
                f"Kind: {chunk.kind}",
                f"Dimensions: {chunk.width} × {chunk.height}",
                f"Data offset: 0x{chunk.data_offset:05X}",
                f"Chunk bytes: {chunk.data_length}",
            ]),
        )

    def refresh_sheet(self, *_args: object) -> None:
        zoom = LevelPreviewTab._validated_spin(self.sheet_zoom_var, 2, 1, 5)
        image = self.data.render_graphics_sheet(scale=zoom, columns=8)
        self.sheet_canvas.set_image(image)


class DaveEditorApp(tk.Tk):
    def __init__(self, data: DaveGameData, source_exe: Path, source_ega: Path) -> None:
        super().__init__()
        self.data = data
        self.source_exe = source_exe
        self.source_ega = source_ega
        self.video_mode_var = tk.StringVar(value=data.video_mode)
        self.monster_paths_var = tk.BooleanVar(value=False)

        self.title(APP_TITLE)
        self.geometry("1500x900")
        self.minsize(1100, 700)

        style = ttk.Style(self)
        try:
            if "vista" in style.theme_names():
                style.theme_use("vista")
            elif "clam" in style.theme_names():
                style.theme_use("clam")
        except tk.TclError:
            pass

        self._build_menu()

        root = ttk.Frame(self)
        root.pack(fill="both", expand=True)

        notebook = ttk.Notebook(root)
        notebook.pack(fill="both", expand=True, padx=8, pady=(8, 0))
        self.notebook = notebook
        self.level_tab = LevelPreviewTab(notebook, data, self.monster_paths_var)
        self.editor_tab = LevelEditorTab(notebook, data, self.monster_paths_var)
        self.simulator_tab = SimulatorTab(notebook, data)
        self.graphics_tab = GraphicsBrowserTab(notebook, data)
        notebook.add(self.level_tab, text="Level Preview")
        notebook.add(self.editor_tab, text="Level Editor")
        notebook.add(self.simulator_tab, text="Simulator")
        notebook.add(self.graphics_tab, text="Graphics Browser")
        notebook.bind("<<NotebookTabChanged>>", self._on_main_tab_changed)

        self.status = ttk.Label(root, padding=(8, 5), anchor="w")
        self.status.pack(fill="x")
        self.update_status()

    def _build_menu(self) -> None:
        menubar = tk.Menu(self)

        file_menu = tk.Menu(menubar, tearoff=False)
        file_menu.add_command(
            label="Save DAVE.EXE",
            accelerator="Ctrl+S",
            command=self.save_exe,
        )
        file_menu.add_command(
            label="Save DAVE.EXE As…",
            accelerator="Ctrl+Shift+S",
            command=self.save_exe_as,
        )
        menubar.add_cascade(label="File", menu=file_menu)

        view_menu = tk.Menu(menubar, tearoff=False)
        for mode in VIDEO_MODES:
            view_menu.add_radiobutton(
                label=mode,
                variable=self.video_mode_var,
                value=mode,
                command=self.apply_video_mode,
            )
        view_menu.add_separator()
        view_menu.add_checkbutton(
            label="Monster Paths Overlay",
            variable=self.monster_paths_var,
            command=self.refresh_level_overlay,
        )
        menubar.add_cascade(label="View", menu=view_menu)
        self.configure(menu=menubar)
        self.bind_all("<Control-s>", self.save_exe)
        self.bind_all("<Control-S>", self.save_exe_as)
        self.bind_all("<Control-Shift-s>", self.save_exe_as)

    def save_exe(self, *_args: object) -> str | None:
        """Write edited levels into the currently loaded decompressed DAVE.EXE."""
        target = self.data.exe_path
        if not messagebox.askyesno(
            "Save Dangerous Dave levels",
            f"Write the edited levels into:\n{target}\n\n"
            "The editor only changes level, monster, and path data; unrelated EXE bytes are preserved.",
            parent=self,
        ):
            return "break"
        try:
            saved_path = self.data.save_exe(target)
        except Exception as exc:
            messagebox.showerror("Save failed", str(exc), parent=self)
            return "break"
        self.source_exe = saved_path
        self.update_status(extra=f"Saved {saved_path.name}")
        messagebox.showinfo("Saved", f"Saved edited Dangerous Dave levels to:\n{saved_path}", parent=self)
        return "break"

    def save_exe_as(self, *_args: object) -> str | None:
        """Write edited levels into a new decompressed DAVE.EXE copy."""
        suggested_name = self.data.exe_path.name or "DAVE.EXE"
        target = filedialog.asksaveasfilename(
            parent=self,
            title="Save edited decompressed DAVE.EXE as",
            initialdir=str(self.data.exe_path.parent),
            initialfile=suggested_name,
            defaultextension=".EXE",
            filetypes=[("Executable", "*.EXE"), ("All files", "*")],
        )
        if not target:
            return "break"
        try:
            saved_path = self.data.save_exe(Path(target))
        except Exception as exc:
            messagebox.showerror("Save failed", str(exc), parent=self)
            return "break"
        self.source_exe = saved_path
        self.update_status(extra=f"Saved as {saved_path.name}")
        messagebox.showinfo("Saved", f"Saved edited Dangerous Dave levels to:\n{saved_path}", parent=self)
        return "break"

    def apply_video_mode(self) -> None:
        mode = self.video_mode_var.get()
        try:
            self.data.set_video_mode(mode)
        except ValueError as exc:
            messagebox.showerror("Unsupported video mode", str(exc))
            self.video_mode_var.set(self.data.video_mode)
            return
        self.level_tab.refresh()
        self.editor_tab.reload_tileset()
        self.simulator_tab.reload_video_mode()
        self.graphics_tab.reload_chunks()
        self.update_status()

    def refresh_level_overlay(self) -> None:
        self.level_tab.refresh()
        self.editor_tab.refresh()

    def _on_main_tab_changed(self, *_args: object) -> None:
        current = self.notebook.select()
        widget = self.nametowidget(current)
        if widget is self.level_tab:
            self.level_tab.refresh()
        elif widget is self.editor_tab:
            self.editor_tab.refresh()
        elif widget is self.simulator_tab:
            self.simulator_tab.sync_from_current_level()
        elif widget is self.graphics_tab:
            self.graphics_tab.refresh_selected()

    def update_status(self, *, extra: str | None = None) -> None:
        message = (
            f"Loaded {self.source_exe.name} + {self.source_ega.name} · "
            f"mode {self.data.video_mode} · {len(self.data.levels)} level views · "
            f"{len(self.data.tileset.chunks)} graphics chunks"
        )
        if extra:
            message += f" · {extra}"
        self.status.configure(text=message)


def choose_game_files(parent: tk.Misc | None = None) -> tuple[Path, Path] | None:
    exe = filedialog.askopenfilename(
        parent=parent,
        title="Select decompressed DAVE.EXE",
        filetypes=[("DAVE.EXE", "DAVE.EXE"), ("Executable", "*.EXE"), ("All files", "*")],
    )
    if not exe:
        return None
    ega = filedialog.askopenfilename(
        parent=parent,
        title="Select EGADAVE.DAV",
        initialdir=str(Path(exe).parent),
        filetypes=[("EGADAVE.DAV", "EGADAVE.DAV"), ("DAV files", "*.DAV"), ("All files", "*")],
    )
    if not ega:
        return None
    return Path(exe), Path(ega)


def load_data_or_show_error(exe_path: Path, ega_path: Path) -> DaveGameData | None:
    try:
        return DaveGameData(exe_path, ega_path)
    except Exception as exc:  # GUI entry point: show a readable error instead of only a traceback.
        messagebox.showerror("Failed to load Dangerous Dave data", str(exc))
        return None


def main() -> int:
    project_dir = Path(__file__).resolve().parent
    exe_path, ega_path = default_game_paths(project_dir)

    if not exe_path.exists() or not ega_path.exists():
        bootstrap = tk.Tk()
        bootstrap.withdraw()
        selected = choose_game_files(bootstrap)
        bootstrap.destroy()
        if selected is None:
            return 1
        exe_path, ega_path = selected

    data = load_data_or_show_error(exe_path, ega_path)
    if data is None:
        return 1

    app = DaveEditorApp(data, exe_path, ega_path)
    app.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
