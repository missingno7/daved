# Dangerous Dave Viewer / Editor — Tkinter GUI

A dedicated **Tkinter** project for **Dangerous Dave**, kept in the same general desktop-editor spirit as the Ancient Empires tooling. This version contains the read-only viewer tools, the visual level editor, a simulator, and binary write-back to the decompressed `DAVE.EXE`.

## Included tabs

- **Level Preview**
  - Loads the intro mini-map, 10 regular level chunks, and a diagnostic readout for the well-known buggy level-6 warp source region.
  - Renders levels in **CGA**, **EGA**, or **VGA** mode.
  - Optional grid, tile-ID overlay, entity overlay, and **monster path overlay**.
  - Shows player start, monster start slots, decoded path-step count, and basic warp metadata where present.

- **Level Editor**
  - Persistent level view on the left, editor inspectors on the right.
  - Right-side tabs:
    - **Tiles** — image-based tile palette; click the tile you want, then paint directly into the level.
    - **Monsters** — visual monster-slot cards plus inspector fields for enable state, X/Y pixel position, path offset, and calmness. Clicking a monster directly in the level selects its slot. The panel also includes a graphical **level monster sprite** selector for choosing which creature family that level uses in the viewer, simulator, and saved EXE.
    - **Paths** — graphical editor for the one shared monster path stream in the level. Drag points, press **Delete** to remove the selected point, or double-click the path area to insert a new point.
  - Left click paints the selected tile; right click samples the tile under the cursor.
  - Level view scroll position is preserved while painting, selecting monsters, and redrawing overlays.
  - Edits can now be written back into the decompressed `DAVE.EXE`.


- **Simulator**
  - Gameplay-style **20×10 tile viewport** instead of the whole-map editor canvas.
  - **Play / Pause**, **Reset**, and **Step** controls.
  - Horizontal viewport scrubber for exploring the wide Dave levels.
  - Animated environmental tiles and animated enemy sprites.
  - Enemies move along the level's shared monster path stream, respecting each monster slot's path offset.
  - Re-syncs from the live in-memory Level Editor model when the tab is opened.

- **Graphics Browser**
  - Browses the active **CGA / EGA / VGA** tileset.
  - Lists every discovered graphics chunk with dimensions and source offset.
  - Selected-graphic preview plus a compact atlas sheet for smaller graphics.

## File / View menu

```text
File
  Save DAVE.EXE
  Save DAVE.EXE As…
```

Saving writes back:

- intro mini-map tiles,
- all 10 normal level tilemaps,
- each level's 256-byte monster path stream,
- all monster slot records: enabled state, X/Y, path offset, calmness,
- per-level monster creature-family choice, via a small executable lookup patch.

The monster-sprite save patch uses a compact table stored in an otherwise zero-filled data gap after Dave's tileinfo arrays, and replaces the original hardcoded level→creature arithmetic with table lookups for CGA/EGA/VGA. Unrelated bytes in the EXE are otherwise preserved.

The top menu includes:

```text
View
  CGA
  EGA
  VGA
  ─────────
  Monster Paths Overlay
```

The video mode switch affects **Level Preview**, **Level Editor**, **Simulator**, and **Graphics Browser**.

## Run

```bash
python -m pip install -r requirements.txt
python main.py
```

The app first looks for:

```text
game_data/DAVE.EXE
game_data/EGADAVE.DAV
```

If they are not there, it asks you to select them manually.

## Notes

- `DAVE.EXE` must be the **UNLZEXE-decompressed** executable. The archive supplied with this project already contains such a file.
- **EGA** graphics come from `EGADAVE.DAV`.
- **CGA** and **VGA** graphics are decompressed from the embedded resource blocks in `DAVE.EXE`; the VGA renderer also uses the palette stored in the executable.
- GUI stack: **Tkinter + ttk**, not Qt/PySide.
- The editor tab mutates the parsed level model directly; **File → Save DAVE.EXE** serialises the editable regions back into the EXE and keeps all unrelated executable/resource bytes intact.
- The original DOS executable hard-codes creature families by level number. This editor now applies the required executable patch during **Save DAVE.EXE**, so a changed **level monster sprite** selector is persisted into the playable EXE as well.
