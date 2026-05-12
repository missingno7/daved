from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import math
import struct

from PIL import Image, ImageDraw, ImageFont


# Offsets documented for the decompressed DAVE.EXE and verified against the supplied file.
NORMAL_LEVELS_OFFSET = 0x26E0A
NORMAL_LEVEL_SIZE = 0x500
NORMAL_LEVEL_COUNT = 10
SPECIAL_LEVEL_OFFSET = 0x25EA4
SPECIAL_LEVEL_SIZE = 70
BUGGY_LEVEL_OFFSET = 0x2932B
BUGGY_LEVEL_SIZE = 0x500
INITIAL_STATE_OFFSET = 0x257E8
WARP_MAPPING_OFFSET = 0x2583A
WARP_ZONE_DATA_OFFSET = 0x25862
MONSTER_DATA_OFFSET = 0x25B66
MONSTER_RECORD_SIZE = 0x50

# Dave's stock executable derives the creature family from (current_level - 2)
# in three graphics-mode-specific code paths.  The editor patches those code
# paths to instead read these tables from a zero-filled data gap immediately
# after the documented tileinfo arrays.  Each table contains one UINT16LE base
# sprite index per normal level.
MONSTER_SPRITE_TABLE_OFFSET = 0x25932
MONSTER_SPRITE_TABLE_LEVEL_COUNT = NORMAL_LEVEL_COUNT
MONSTER_SPRITE_TABLE_BYTES_PER_MODE = MONSTER_SPRITE_TABLE_LEVEL_COUNT * 2
MONSTER_SPRITE_TABLE_DS_OFFSETS = {
    "CGA": 0x0262,
    "EGA": 0x0276,
    "VGA": 0x028A,
}
MONSTER_SPRITE_BASE = {
    "CGA": 0x007D,
    "EGA": 0x00C5,
    "VGA": 0x0059,
}
MONSTER_SPRITE_STRIDE = {
    "CGA": 8,
    "EGA": 16,
    "VGA": 4,
}
MONSTER_SPRITE_LOOKUP_PATCHES = (
    # (file_offset, preserved_block_length, graphics_mode)
    (0x1485, 15, "CGA"),
    (0x149E, 17, "EGA"),
    (0x14B9, 13, "VGA"),
)

CGA_TILESET_OFFSET = 0x0C620
CGA_TILESET_LENGTH = 0x5AD0
VGA_TILESET_OFFSET = 0x120F0
VGA_TILESET_LENGTH = 0xA3F0
VGA_PALETTE_OFFSET = 0x26B0A
VGA_PALETTE_LENGTH = 0x300

TILE_SIZE = 16
VIDEO_MODES = ("CGA", "EGA", "VGA")

# The stored Dave start Y points at the gameplay spawn baseline; for a static
# whole-level viewer the sprite looks visually planted one tile too low.
# Keep the raw level data intact and offset only the preview sprite/label.
PLAYER_PREVIEW_Y_OFFSET_PX = -TILE_SIZE

# Representative first animation frame used by the viewer.  The game keeps the
# full sprite runs in mode-specific tileset ranges; for a static level preview we
# only need a clear, recognisable initial frame.
PLAYER_PREVIEW_SPRITE_INDEX = {
    "CGA": 53,
    "EGA": 53,
    "VGA": 53,
}

# Neutral standing Dave frame used by the simulator viewport.
PLAYER_SIMULATOR_SPRITE_INDEX = {
    "CGA": 56,
    "EGA": 56,
    "VGA": 56,
}

# The DOS tile stream stores only base IDs for animated environmental tiles.
# These contiguous runs are the same groups used by known Dave reimplementations
# and match the visible frame runs in the extracted tilesets.
SIMULATOR_TILE_ANIMATION_LENGTH = {
    6: 4,   # flame
    25: 4,  # animated hazard / plant
    10: 5,  # trophy
    36: 5,  # sparkling field / stars
}

# Creature order follows the level progression documented for Dangerous Dave:
# level 3 = creature 1, level 4 = creature 2, ... level 10 = creature 8.
MONSTER_PREVIEW_SPRITE_INDEX = {
    "CGA": [125, 133, 141, 149, 157, 165, 173, 181],
    "EGA": [197, 213, 229, 245, 261, 277, 293, 309],
    "VGA": [89, 93, 97, 101, 105, 109, 113, 117],
}


# EGA's standard 16-colour palette.
EGA_PALETTE: list[tuple[int, int, int]] = [
    (0, 0, 0),
    (0, 0, 170),
    (0, 170, 0),
    (0, 170, 170),
    (170, 0, 0),
    (170, 0, 170),
    (170, 85, 0),
    (170, 170, 170),
    (85, 85, 85),
    (85, 85, 255),
    (85, 255, 85),
    (85, 255, 255),
    (255, 85, 85),
    (255, 85, 255),
    (255, 255, 85),
    (255, 255, 255),
]

# Dangerous Dave's CGA data uses the bright cyan / magenta / white palette family.
CGA_PALETTE_1I: list[tuple[int, int, int]] = [
    (0, 0, 0),
    (85, 255, 255),
    (255, 85, 255),
    (255, 255, 255),
]


@dataclass(frozen=True)
class Monster:
    slot: int
    enabled: bool
    pixel_x: int
    pixel_y: int
    path_offset: int
    calmness: int


@dataclass(frozen=True)
class WarpZoneInfo:
    target_level_1_based: int
    scroll_tiles: int
    screen_start_x_px: int
    estimated_world_start_x_px: int


@dataclass
class Level:
    key: str
    name: str
    width: int
    height: int
    tiles: list[int]
    path_data: bytes
    offset: int
    start_x_px: int | None = None
    start_y_px: int | None = None
    motion_flags: int | None = None
    monsters: list[Monster] | None = None
    # Creature family used by the level.  Stock Dangerous Dave derives this from
    # the level number in executable code; the editor can patch DAVE.EXE so this
    # becomes level data backed by dedicated per-mode sprite-index tables.
    monster_sprite_type: int | None = None
    warp_zone: WarpZoneInfo | None = None

    @property
    def start_tile(self) -> tuple[int, int] | None:
        if self.start_x_px is None or self.start_y_px is None:
            return None
        return (self.start_x_px // TILE_SIZE, (self.start_y_px // TILE_SIZE) - 1)

    def decoded_path_steps(self) -> list[tuple[int, int]]:
        """Decode path bytes into signed relative pixel steps, excluding EA EA terminator."""
        steps: list[tuple[int, int]] = []
        data = self.path_data
        for pos in range(0, len(data) - 1, 2):
            raw_dx, raw_dy = data[pos], data[pos + 1]
            if raw_dx == 0xEA and raw_dy == 0xEA:
                break
            steps.append((_to_signed_i8(raw_dx), _to_signed_i8(raw_dy)))
        return steps

    def replace_path_steps(self, steps: list[tuple[int, int]]) -> None:
        """Replace the editable path stream while preserving Dangerous Dave's 256-byte block size."""
        encoded = bytearray()
        # 127 steps + terminator fit in the 256-byte path space.
        for dx, dy in steps[:127]:
            if not -128 <= int(dx) <= 127 or not -128 <= int(dy) <= 127:
                raise ValueError("Path deltas must fit signed 8-bit values (-128..127).")
            encoded.extend((int(dx) & 0xFF, int(dy) & 0xFF))
        encoded.extend((0xEA, 0xEA))
        if len(encoded) > 256:
            raise ValueError("Path stream does not fit into Dangerous Dave's 256-byte path block.")
        encoded.extend(b"\x00" * (256 - len(encoded)))
        self.path_data = bytes(encoded)


@dataclass(frozen=True)
class GraphicChunk:
    index: int
    width: int
    height: int
    image: Image.Image
    kind: str
    data_offset: int
    data_length: int


def _to_signed_i8(value: int) -> int:
    return value - 256 if value >= 128 else value


def decompress_keen_rle(blob: bytes, *, chunk_length: int = 0xFF00) -> bytes:
    """Reveal the Keen 1-3 / Dangerous Dave RLE stream, including Dave's segment bug behaviour."""
    if len(blob) < 4:
        raise ValueError("Compressed RLE block is too short to contain an output length.")

    output_length = struct.unpack_from("<I", blob, 0)[0]
    stream = memoryview(blob)[4:]
    # A small reserve helps with overrun/overwrite cases around the segment boundary.
    out = bytearray(max(output_length + 64, 64))
    src = 0
    dst = 0
    max_written = 0
    output_seg = 0

    def write_byte(value: int) -> None:
        nonlocal dst, max_written, out
        if dst >= len(out):
            out.extend(b"\x00" * max(64, dst - len(out) + 1))
        out[dst] = value & 0xFF
        dst += 1
        if dst > max_written:
            max_written = dst

    def write_bytes(values: memoryview) -> None:
        nonlocal dst, max_written, out
        length = len(values)
        if length <= 0:
            return
        end = dst + length
        if end > len(out):
            out.extend(b"\x00" * max(64, end - len(out)))
        out[dst:end] = values
        dst = end
        if dst > max_written:
            max_written = dst

    while src < len(stream):
        code = int(stream[src])
        src += 1
        if code & 0x80:
            count = (code & 0x7F) + 1
            available = min(count, len(stream) - src)
            write_bytes(stream[src:src + available])
            src += available
        else:
            if src >= len(stream):
                break
            value = int(stream[src])
            src += 1
            for _ in range(code + 3):
                write_byte(value)

        output_mem_offset = dst - output_seg
        if output_mem_offset >= chunk_length:
            # Match the original normalisation bug: the remainder is discarded and future output
            # overwrites the partially written tail of the previous segment.
            output_seg += output_mem_offset & ~0x0F
            dst = output_seg

    if output_length:
        if len(out) < output_length:
            out.extend(b"\x00" * (output_length - len(out)))
        return bytes(out[:output_length])
    return bytes(out[:max_written])


class BaseTileset:
    mode: str = "?"

    def __init__(self, raw: bytes, *, source_name: str):
        self.raw = raw
        self.source_name = source_name
        self.chunks: list[GraphicChunk] = self._parse_chunks()
        self._chunk_lookup = {chunk.index: chunk for chunk in self.chunks}

    def _parse_chunks(self) -> list[GraphicChunk]:
        if len(self.raw) < 4:
            raise ValueError(f"Tileset too small: {self.source_name}")
        count = struct.unpack_from("<I", self.raw, 0)[0]
        table_size = 4 + count * 4
        if count <= 0 or table_size > len(self.raw):
            raise ValueError(f"Invalid tileset header in {self.source_name}")

        offsets = list(struct.unpack_from(f"<{count}I", self.raw, 4))
        chunks: list[GraphicChunk] = []
        for index, data_offset in enumerate(offsets):
            next_offset = offsets[index + 1] if index + 1 < len(offsets) else len(self.raw)
            if data_offset >= len(self.raw) or next_offset < data_offset:
                continue
            blob = self.raw[data_offset:next_offset]
            if not blob:
                continue
            chunk = self._parse_chunk(index, data_offset, blob)
            if chunk is not None:
                chunks.append(chunk)
        return chunks

    def _parse_chunk(self, index: int, data_offset: int, blob: bytes) -> GraphicChunk | None:
        raise NotImplementedError

    def chunk_by_index(self, index: int) -> GraphicChunk | None:
        return self._chunk_lookup.get(index)

    def tile_image(self, tile_index: int) -> Image.Image | None:
        chunk = self.chunk_by_index(tile_index)
        if chunk is None or chunk.width != TILE_SIZE or chunk.height != TILE_SIZE:
            return None
        return chunk.image


class EgaTileset(BaseTileset):
    """Reader for EGADAVE.DAV graphics stored as row-planar 4bpp EGA data."""

    mode = "EGA"

    def __init__(self, path: str | Path):
        self.path = Path(path)
        super().__init__(self.path.read_bytes(), source_name=str(self.path))

    def _parse_chunk(self, index: int, data_offset: int, blob: bytes) -> GraphicChunk | None:
        if len(blob) == 128:
            width = height = TILE_SIZE
            planar = blob
            kind = "tile"
        else:
            if len(blob) < 4:
                return None
            width, height = struct.unpack_from("<HH", blob, 0)
            planar = blob[4:]
            kind = "graphic"
            if width == 0 or height == 0:
                return None

        expected = self._planar_size(width, height)
        planar = _fit_payload(planar, expected)
        image = self.decode_row_planar_ega(planar, width, height)
        return GraphicChunk(index, width, height, image, kind, data_offset, len(blob))

    @staticmethod
    def _planar_size(width: int, height: int) -> int:
        return math.ceil(width / 8) * 4 * height

    @staticmethod
    def decode_row_planar_ega(data: bytes, width: int, height: int) -> Image.Image:
        row_bytes = math.ceil(width / 8)
        img = Image.new("RGB", (width, height))
        pixels = img.load()
        pos = 0
        for y in range(height):
            plane_rows: list[bytes] = []
            for _plane in range(4):
                plane_rows.append(data[pos:pos + row_bytes])
                pos += row_bytes
            for x in range(width):
                byte_i = x // 8
                bit = 7 - (x % 8)
                intensity = (plane_rows[0][byte_i] >> bit) & 1
                red = (plane_rows[1][byte_i] >> bit) & 1
                green = (plane_rows[2][byte_i] >> bit) & 1
                blue = (plane_rows[3][byte_i] >> bit) & 1
                palette_index = (intensity << 3) | (red << 2) | (green << 1) | blue
                pixels[x, y] = EGA_PALETTE[palette_index]
        return img


class CgaTileset(BaseTileset):
    mode = "CGA"

    def __init__(self, compressed_blob: bytes):
        raw = decompress_keen_rle(compressed_blob)
        super().__init__(raw, source_name="DAVE.EXE CGA graphics")

    def _parse_chunk(self, index: int, data_offset: int, blob: bytes) -> GraphicChunk | None:
        tile_payload_size = TILE_SIZE * math.ceil(TILE_SIZE / 4)
        if len(blob) == tile_payload_size:
            width = height = TILE_SIZE
            payload = blob
            kind = "tile"
        else:
            if len(blob) < 4:
                return None
            width, height = struct.unpack_from("<HH", blob, 0)
            payload = blob[4:]
            kind = "graphic"
            if width == 0 or height == 0:
                return None
        expected = math.ceil(width / 4) * height
        payload = _fit_payload(payload, expected)
        image = self.decode_linear_cga(payload, width, height)
        return GraphicChunk(index, width, height, image, kind, data_offset, len(blob))

    @staticmethod
    def decode_linear_cga(data: bytes, width: int, height: int) -> Image.Image:
        row_bytes = math.ceil(width / 4)
        img = Image.new("RGB", (width, height))
        pixels = img.load()
        for y in range(height):
            row = data[y * row_bytes:(y + 1) * row_bytes]
            for x in range(width):
                byte = row[x // 4]
                shift = 6 - 2 * (x % 4)
                pixels[x, y] = CGA_PALETTE_1I[(byte >> shift) & 0x03]
        return img


class VgaTileset(BaseTileset):
    mode = "VGA"

    def __init__(self, compressed_blob: bytes, palette: list[tuple[int, int, int]]):
        self.palette = palette
        raw = decompress_keen_rle(compressed_blob)
        super().__init__(raw, source_name="DAVE.EXE VGA graphics")

    def _parse_chunk(self, index: int, data_offset: int, blob: bytes) -> GraphicChunk | None:
        if len(blob) == TILE_SIZE * TILE_SIZE:
            width = height = TILE_SIZE
            payload = blob
            kind = "tile"
        else:
            if len(blob) < 4:
                return None
            width, height = struct.unpack_from("<HH", blob, 0)
            payload = blob[4:]
            kind = "graphic"
            if width == 0 or height == 0:
                return None
        expected = width * height
        payload = _fit_payload(payload, expected)
        image = self.decode_linear_vga(payload, width, height, self.palette)
        return GraphicChunk(index, width, height, image, kind, data_offset, len(blob))

    @staticmethod
    def decode_linear_vga(data: bytes, width: int, height: int, palette: list[tuple[int, int, int]]) -> Image.Image:
        img = Image.new("RGB", (width, height))
        pixels = img.load()
        pos = 0
        for y in range(height):
            for x in range(width):
                palette_index = data[pos] if pos < len(data) else 0
                pos += 1
                pixels[x, y] = palette[palette_index] if palette_index < len(palette) else (255, 0, 255)
        return img


def _fit_payload(payload: bytes, expected: int) -> bytes:
    if expected > len(payload):
        return payload + bytes(expected - len(payload))
    if expected < len(payload):
        return payload[:expected]
    return payload


def _write_exact(blob: bytearray, offset: int, payload: bytes, *, label: str) -> None:
    """Overwrite an existing byte range while failing loudly on truncated EXEs."""
    end = int(offset) + len(payload)
    if offset < 0 or end > len(blob):
        raise ValueError(f"Cannot write {label}: DAVE.EXE is too short for range 0x{offset:05X}..0x{end:05X}.")
    blob[offset:end] = payload


def _black_key_to_transparent(image: Image.Image) -> Image.Image:
    """Turn tileset's black sprite background into alpha for editor preview compositing."""
    rgba = image.convert("RGBA")
    pixels = []
    for r, g, b, a in rgba.getdata():
        if r == 0 and g == 0 and b == 0:
            pixels.append((0, 0, 0, 0))
        else:
            pixels.append((r, g, b, a))
    rgba.putdata(pixels)
    return rgba


def decode_vga_palette(exe: bytes) -> list[tuple[int, int, int]]:
    raw = exe[VGA_PALETTE_OFFSET:VGA_PALETTE_OFFSET + VGA_PALETTE_LENGTH]
    if len(raw) != VGA_PALETTE_LENGTH:
        raise ValueError("DAVE.EXE does not contain a complete VGA palette block.")
    palette: list[tuple[int, int, int]] = []
    for pos in range(0, len(raw), 3):
        r, g, b = raw[pos], raw[pos + 1], raw[pos + 2]
        palette.append((min(255, r * 4), min(255, g * 4), min(255, b * 4)))
    return palette


class DaveGameData:
    def __init__(self, exe_path: str | Path, ega_tileset_path: str | Path):
        self.exe_path = Path(exe_path)
        self.ega_tileset_path = Path(ega_tileset_path)
        self.exe = self.exe_path.read_bytes()
        self.vga_palette = decode_vga_palette(self.exe)
        self.tilesets: dict[str, BaseTileset] = {
            "CGA": CgaTileset(self.exe[CGA_TILESET_OFFSET:CGA_TILESET_OFFSET + CGA_TILESET_LENGTH]),
            "EGA": EgaTileset(self.ega_tileset_path),
            "VGA": VgaTileset(self.exe[VGA_TILESET_OFFSET:VGA_TILESET_OFFSET + VGA_TILESET_LENGTH], self.vga_palette),
        }
        self.video_mode = "EGA"
        self.levels = self._parse_levels()

    @property
    def tileset(self) -> BaseTileset:
        return self.tilesets[self.video_mode]

    def set_video_mode(self, mode: str) -> None:
        mode = mode.upper()
        if mode not in self.tilesets:
            raise ValueError(f"Unsupported video mode: {mode}")
        self.video_mode = mode

    # ------------------------------------------------------------------
    # Saving / serialisation
    # ------------------------------------------------------------------

    def build_saved_exe(self) -> bytes:
        """Return a DAVE.EXE byte stream with editable level data written back.

        Dangerous Dave keeps the pieces we edit in three independent places of
        the decompressed executable:

        * the intro mini-map (tiles only),
        * the ten normal 1280-byte level blocks (path + tiles + padding),
        * the ten monster metadata records.

        The editor intentionally leaves every unrelated byte untouched.  This
        means graphics, executable code, warp metadata, initial player state,
        and unused/padding bytes are preserved exactly as loaded.
        """
        blob = bytearray(self.exe)
        self._write_intro_level(blob)
        self._write_normal_levels(blob)
        self._write_monster_records(blob)
        self._write_monster_sprite_tables(blob)
        self._patch_monster_sprite_lookup(blob)
        return bytes(blob)

    def save_exe(self, output_path: str | Path | None = None) -> Path:
        """Write the currently edited level data to an EXE and keep editing it."""
        target = Path(output_path) if output_path is not None else self.exe_path
        target.parent.mkdir(parents=True, exist_ok=True)
        saved = self.build_saved_exe()
        target.write_bytes(saved)

        # Continue editing the file that was just saved.  Keeping `self.exe`
        # in sync is important for Save → Save As → Save workflows.
        self.exe_path = target
        self.exe = saved
        return target

    def _write_intro_level(self, blob: bytearray) -> None:
        intro = next((level for level in self.levels if level.key == "intro"), None)
        if intro is None:
            return
        if intro.width * intro.height != SPECIAL_LEVEL_SIZE:
            raise ValueError("Intro level dimensions no longer match Dangerous Dave's 10×7 mini-map.")
        payload = bytes(self._normalised_tile_bytes(intro.tiles, SPECIAL_LEVEL_SIZE, level_name=intro.name))
        _write_exact(blob, SPECIAL_LEVEL_OFFSET, payload, label="intro mini-map tiles")

    def _write_normal_levels(self, blob: bytearray) -> None:
        normal_levels = {
            level.key: level
            for level in self.levels
            if level.key.startswith("level_")
        }
        for level_number in range(1, NORMAL_LEVEL_COUNT + 1):
            key = f"level_{level_number:02d}"
            level = normal_levels.get(key)
            if level is None:
                raise ValueError(f"Missing editable data for {key}.")
            if level.width != 100 or level.height != 10:
                raise ValueError(f"{level.name} no longer has Dangerous Dave's required 100×10 size.")

            level_offset = NORMAL_LEVELS_OFFSET + (level_number - 1) * NORMAL_LEVEL_SIZE
            path_bytes = bytes(level.path_data)
            if len(path_bytes) != 256:
                raise ValueError(f"{level.name} path data must be exactly 256 bytes, found {len(path_bytes)}.")
            tiles = bytes(self._normalised_tile_bytes(level.tiles, 1000, level_name=level.name))

            # Preserve the trailing 24 bytes of the original record byte-for-byte.
            padding_offset = level_offset + 256 + 1000
            padding = bytes(blob[padding_offset:padding_offset + 24])
            if len(padding) != 24:
                raise ValueError(f"{level.name} padding area is truncated in DAVE.EXE.")
            _write_exact(blob, level_offset, path_bytes + tiles + padding, label=f"{level.name} block")

    def _write_monster_records(self, blob: bytearray) -> None:
        normal_levels = {
            level.key: level
            for level in self.levels
            if level.key.startswith("level_")
        }
        for level_number in range(1, NORMAL_LEVEL_COUNT + 1):
            key = f"level_{level_number:02d}"
            level = normal_levels.get(key)
            if level is None:
                raise ValueError(f"Missing monster data for {key}.")
            monsters_by_slot = {monster.slot: monster for monster in list(level.monsters or [])}
            monsters: list[Monster] = []
            for slot in range(4):
                monster = monsters_by_slot.get(slot)
                if monster is None:
                    raise ValueError(f"{level.name} is missing monster slot {slot + 1}.")
                monsters.append(monster)

            record_offset = MONSTER_DATA_OFFSET + (level_number - 1) * MONSTER_RECORD_SIZE
            # Only the first 40 bytes are understood/editable.  Keep the remaining
            # 40 record bytes unchanged because the game data reserves the full 0x50.
            preserved_tail = bytes(blob[record_offset + 40:record_offset + MONSTER_RECORD_SIZE])
            if len(preserved_tail) != MONSTER_RECORD_SIZE - 40:
                raise ValueError(f"Monster record for {level.name} is truncated in DAVE.EXE.")

            record = bytearray()
            record.extend(struct.pack("<4H", *[1 if monster.enabled else 0 for monster in monsters]))
            record.extend(struct.pack("<4H", *[self._checked_u16(monster.pixel_x, f"{level.name} M{monster.slot + 1} X") for monster in monsters]))
            record.extend(struct.pack("<4H", *[self._checked_u16(monster.pixel_y, f"{level.name} M{monster.slot + 1} Y") for monster in monsters]))
            record.extend(struct.pack("<4H", *[self._checked_u16(monster.path_offset, f"{level.name} M{monster.slot + 1} path offset") for monster in monsters]))
            record.extend(struct.pack("<4h", *[self._checked_i16(monster.calmness, f"{level.name} M{monster.slot + 1} calmness") for monster in monsters]))
            record.extend(preserved_tail)
            _write_exact(blob, record_offset, bytes(record), label=f"{level.name} monster record")

    def _write_monster_sprite_tables(self, blob: bytearray) -> None:
        """Write per-level creature sprite bases for CGA/EGA/VGA.

        The original game computes these bases from ``current_level - 2``.
        Our EXE patch replaces that arithmetic with reads from these tables so
        each level can use any of the eight creature families.
        """
        normal_levels = {
            level.key: level
            for level in self.levels
            if level.key.startswith("level_")
        }
        table_bytes = bytearray()
        for mode in ("CGA", "EGA", "VGA"):
            entries: list[int] = []
            base = MONSTER_SPRITE_BASE[mode]
            stride = MONSTER_SPRITE_STRIDE[mode]
            for level_number in range(1, NORMAL_LEVEL_COUNT + 1):
                level = normal_levels.get(f"level_{level_number:02d}")
                if level is None:
                    raise ValueError(f"Missing editable data for level_{level_number:02d}.")
                creature_type = self._saved_creature_index_for_level(level)
                entries.append(base + creature_type * stride)
            table_bytes.extend(struct.pack(f"<{NORMAL_LEVEL_COUNT}H", *entries))
        _write_exact(
            blob,
            MONSTER_SPRITE_TABLE_OFFSET,
            bytes(table_bytes),
            label="per-level monster sprite tables",
        )

    def _patch_monster_sprite_lookup(self, blob: bytearray) -> None:
        """Patch DAVE.EXE to load creature sprite bases from our tables.

        Each replacement fits inside the original mode-specific arithmetic
        block, so no code cave or relocation edit is needed.
        """
        for file_offset, block_len, mode in MONSTER_SPRITE_LOOKUP_PATCHES:
            ds_offset = MONSTER_SPRITE_TABLE_DS_OFFSETS[mode]
            replacement = bytes((
                0x8B, 0x1E, 0xF4, 0x56,  # mov bx, [current_level]
                0xD1, 0xE3,              # shl bx, 1
                0x8B, 0x87, ds_offset & 0xFF, (ds_offset >> 8) & 0xFF,  # mov ax, [bx + table]
            ))
            if len(replacement) > block_len:
                raise AssertionError("Monster sprite lookup patch no longer fits its original code block.")
            replacement += b"\x90" * (block_len - len(replacement))
            _write_exact(blob, file_offset, replacement, label=f"{mode} monster sprite lookup patch")

    @classmethod
    def _saved_creature_index_for_level(cls, level: Level) -> int:
        selected = level.monster_sprite_type
        if selected is None:
            selected = cls.stock_creature_index_for_level(level)
        if selected is None:
            selected = 0
        return max(0, min(7, int(selected)))

    @staticmethod
    def _normalised_tile_bytes(tiles: list[int], expected: int, *, level_name: str) -> list[int]:
        if len(tiles) != expected:
            raise ValueError(f"{level_name} must contain exactly {expected} tiles, found {len(tiles)}.")
        normalised: list[int] = []
        for index, tile in enumerate(tiles):
            value = int(tile)
            if not 0 <= value <= 0xFF:
                raise ValueError(f"{level_name} tile #{index} is outside byte range: {value}.")
            normalised.append(value)
        return normalised

    @staticmethod
    def _checked_u16(value: int, label: str) -> int:
        value = int(value)
        if not 0 <= value <= 0xFFFF:
            raise ValueError(f"{label} must fit an unsigned 16-bit value, found {value}.")
        return value

    @staticmethod
    def _checked_i16(value: int, label: str) -> int:
        value = int(value)
        if not -0x8000 <= value <= 0x7FFF:
            raise ValueError(f"{label} must fit a signed 16-bit value, found {value}.")
        return value

    def _parse_levels(self) -> list[Level]:
        levels: list[Level] = []

        intro_tiles = list(self.exe[SPECIAL_LEVEL_OFFSET:SPECIAL_LEVEL_OFFSET + SPECIAL_LEVEL_SIZE])
        levels.append(Level(
            key="intro",
            name="Intro title-screen mini-map",
            width=10,
            height=7,
            tiles=intro_tiles,
            path_data=b"",
            offset=SPECIAL_LEVEL_OFFSET,
        ))

        motion_flags = list(self.exe[INITIAL_STATE_OFFSET:INITIAL_STATE_OFFSET + NORMAL_LEVEL_COUNT])
        start_x = struct.unpack_from(f"<{NORMAL_LEVEL_COUNT}H", self.exe, INITIAL_STATE_OFFSET + NORMAL_LEVEL_COUNT)
        start_y = struct.unpack_from(f"<{NORMAL_LEVEL_COUNT}H", self.exe, INITIAL_STATE_OFFSET + NORMAL_LEVEL_COUNT + NORMAL_LEVEL_COUNT * 2)
        warp_mappings = struct.unpack_from(f"<{NORMAL_LEVEL_COUNT}H", self.exe, WARP_MAPPING_OFFSET)
        warp_start_screen_x = struct.unpack_from(f"<{NORMAL_LEVEL_COUNT}H", self.exe, WARP_ZONE_DATA_OFFSET)
        warp_scroll_px = struct.unpack_from(f"<{NORMAL_LEVEL_COUNT}H", self.exe, WARP_ZONE_DATA_OFFSET + NORMAL_LEVEL_COUNT * 2)

        monsters_by_level = self._parse_monsters()
        creature_types = self._parse_saved_monster_sprite_types()

        for idx in range(NORMAL_LEVEL_COUNT):
            block_offset = NORMAL_LEVELS_OFFSET + idx * NORMAL_LEVEL_SIZE
            block = self.exe[block_offset:block_offset + NORMAL_LEVEL_SIZE]
            path_data = block[:256]
            tiles = list(block[256:256 + 1000])
            mapping = warp_mappings[idx]
            warp_zone = None
            if mapping:
                scroll_tiles = warp_scroll_px[idx] // TILE_SIZE
                estimated_world_start = warp_scroll_px[idx] + warp_start_screen_x[idx]
                warp_zone = WarpZoneInfo(
                    target_level_1_based=mapping,
                    scroll_tiles=scroll_tiles,
                    screen_start_x_px=warp_start_screen_x[idx],
                    estimated_world_start_x_px=estimated_world_start,
                )
            levels.append(Level(
                key=f"level_{idx + 1:02d}",
                name=f"Level {idx + 1}",
                width=100,
                height=10,
                tiles=tiles,
                path_data=path_data,
                offset=block_offset,
                start_x_px=start_x[idx],
                start_y_px=start_y[idx],
                motion_flags=motion_flags[idx],
                monsters=monsters_by_level[idx],
                monster_sprite_type=creature_types[idx],
                warp_zone=warp_zone,
            ))

        buggy = self.exe[BUGGY_LEVEL_OFFSET:BUGGY_LEVEL_OFFSET + BUGGY_LEVEL_SIZE]
        levels.append(Level(
            key="buggy_warp_6",
            name="Buggy level 6 warp readout",
            width=100,
            height=10,
            tiles=list(buggy[256:256 + 1000]) if len(buggy) >= 1280 else list(buggy[:1000]),
            path_data=buggy[:256],
            offset=BUGGY_LEVEL_OFFSET,
        ))
        return levels

    def _parse_monsters(self) -> list[list[Monster]]:
        all_levels: list[list[Monster]] = []
        for level_idx in range(NORMAL_LEVEL_COUNT):
            offset = MONSTER_DATA_OFFSET + level_idx * MONSTER_RECORD_SIZE
            enabled = struct.unpack_from("<4H", self.exe, offset)
            xs = struct.unpack_from("<4H", self.exe, offset + 8)
            ys = struct.unpack_from("<4H", self.exe, offset + 16)
            path_offsets = struct.unpack_from("<4H", self.exe, offset + 24)
            calmness = struct.unpack_from("<4h", self.exe, offset + 32)
            monsters: list[Monster] = []
            for slot in range(4):
                monsters.append(Monster(
                    slot=slot,
                    enabled=enabled[slot] != 0,
                    pixel_x=xs[slot],
                    pixel_y=ys[slot],
                    path_offset=path_offsets[slot],
                    calmness=calmness[slot],
                ))
            all_levels.append(monsters)
        return all_levels

    def _parse_saved_monster_sprite_types(self) -> list[int | None]:
        """Decode editor-patched creature tables, or fall back to stock mapping.

        Stock executables do not contain these tables in a meaningful form, so
        the patch signatures must be present before the bytes are interpreted as
        saved per-level creature choices.
        """
        if not self._has_monster_sprite_lookup_patch():
            return [self.default_creature_index_for_level_number(i + 1) for i in range(NORMAL_LEVEL_COUNT)]

        per_mode: dict[str, tuple[int, ...]] = {}
        for mode_index, mode in enumerate(("CGA", "EGA", "VGA")):
            table_offset = MONSTER_SPRITE_TABLE_OFFSET + mode_index * MONSTER_SPRITE_TABLE_BYTES_PER_MODE
            per_mode[mode] = struct.unpack_from(f"<{NORMAL_LEVEL_COUNT}H", self.exe, table_offset)

        creature_types: list[int | None] = []
        for level_idx in range(NORMAL_LEVEL_COUNT):
            decoded: list[int] = []
            valid = True
            for mode in ("CGA", "EGA", "VGA"):
                value = per_mode[mode][level_idx]
                base = MONSTER_SPRITE_BASE[mode]
                stride = MONSTER_SPRITE_STRIDE[mode]
                delta = value - base
                if delta < 0 or delta % stride != 0:
                    valid = False
                    break
                creature_type = delta // stride
                if not 0 <= creature_type <= 7:
                    valid = False
                    break
                decoded.append(creature_type)
            if valid and decoded[0] == decoded[1] == decoded[2]:
                creature_types.append(decoded[0])
            else:
                creature_types.append(self.default_creature_index_for_level_number(level_idx + 1))
        return creature_types

    def _has_monster_sprite_lookup_patch(self) -> bool:
        for file_offset, block_len, mode in MONSTER_SPRITE_LOOKUP_PATCHES:
            ds_offset = MONSTER_SPRITE_TABLE_DS_OFFSETS[mode]
            expected_prefix = bytes((
                0x8B, 0x1E, 0xF4, 0x56,
                0xD1, 0xE3,
                0x8B, 0x87, ds_offset & 0xFF, (ds_offset >> 8) & 0xFF,
            ))
            block = self.exe[file_offset:file_offset + block_len]
            if block[:len(expected_prefix)] != expected_prefix:
                return False
            if block[len(expected_prefix):] != b"\x90" * (block_len - len(expected_prefix)):
                return False
        return True

    def render_level(
        self,
        level: Level,
        *,
        scale: int = 2,
        show_grid: bool = False,
        show_entities: bool = True,
    ) -> Image.Image:
        scale = max(1, int(scale))
        base = Image.new("RGBA", (level.width * TILE_SIZE, level.height * TILE_SIZE), (0, 0, 0, 255))
        draw = ImageDraw.Draw(base)

        for y in range(level.height):
            for x in range(level.width):
                tile_index = level.tiles[y * level.width + x] if y * level.width + x < len(level.tiles) else 0
                tile = self.tileset.tile_image(tile_index)
                if tile is None:
                    tile = Image.new("RGB", (TILE_SIZE, TILE_SIZE), (35, 35, 35))
                    tdraw = ImageDraw.Draw(tile)
                    tdraw.rectangle((0, 0, TILE_SIZE - 1, TILE_SIZE - 1), outline=(120, 120, 120))
                    tdraw.line((0, 0, TILE_SIZE - 1, TILE_SIZE - 1), fill=(120, 120, 120))
                    tdraw.line((TILE_SIZE - 1, 0, 0, TILE_SIZE - 1), fill=(120, 120, 120))
                base.paste(tile, (x * TILE_SIZE, y * TILE_SIZE))

        if show_entities:
            self._paste_entity_sprites(base, level)

        if show_grid:
            for x in range(level.width + 1):
                px = x * TILE_SIZE
                draw.line((px, 0, px, level.height * TILE_SIZE), fill=(80, 80, 80))
            for y in range(level.height + 1):
                py = y * TILE_SIZE
                draw.line((0, py, level.width * TILE_SIZE, py), fill=(80, 80, 80))

        if scale != 1:
            base = base.resize((base.width * scale, base.height * scale), Image.Resampling.NEAREST)
        return base

    def _paste_entity_sprites(self, base: Image.Image, level: Level) -> None:
        if level.start_x_px is not None and level.start_y_px is not None:
            player = self._preview_sprite(PLAYER_PREVIEW_SPRITE_INDEX[self.video_mode])
            if player is not None:
                base.alpha_composite(player, (level.start_x_px, level.start_y_px + PLAYER_PREVIEW_Y_OFFSET_PX))

        monster_sprite = self.monster_preview_sprite(level)
        if monster_sprite is None:
            return
        for monster in level.monsters or []:
            if monster.enabled:
                base.alpha_composite(monster_sprite, (monster.pixel_x, monster.pixel_y))

    def _preview_sprite(self, chunk_index: int) -> Image.Image | None:
        chunk = self.tileset.chunk_by_index(chunk_index)
        if chunk is None:
            return None
        return _black_key_to_transparent(chunk.image)

    def monster_preview_sprite(self, level: Level) -> Image.Image | None:
        creature_index = self.creature_index_for_level(level)
        if creature_index is None:
            return None
        indices = MONSTER_PREVIEW_SPRITE_INDEX[self.video_mode]
        if creature_index < 0 or creature_index >= len(indices):
            return None
        return self._preview_sprite(indices[creature_index])

    @staticmethod
    def default_creature_index_for_level_number(level_no: int) -> int | None:
        # Stock Dangerous Dave uses creature families 1..8 in main levels 3..10.
        if 3 <= int(level_no) <= 10:
            return int(level_no) - 3
        return None

    @classmethod
    def stock_creature_index_for_level(cls, level: Level) -> int | None:
        if not level.key.startswith("level_"):
            return None
        try:
            level_no = int(level.key.rsplit("_", 1)[1])
        except (IndexError, ValueError):
            return None
        return cls.default_creature_index_for_level_number(level_no)

    @classmethod
    def creature_index_for_level(cls, level: Level) -> int | None:
        override = level.monster_sprite_type
        if override is not None:
            override = int(override)
            if 0 <= override < 8:
                return override
            return None
        return cls.stock_creature_index_for_level(level)

    @staticmethod
    def monster_path_points(monster: Monster, steps: list[tuple[int, int]]) -> list[tuple[int, int]]:
        if not steps:
            return []
        start_index = monster.path_offset % len(steps) if len(steps) else 0
        ordered = steps[start_index:] + steps[:start_index]
        x = monster.pixel_x + TILE_SIZE // 2
        y = monster.pixel_y + TILE_SIZE // 2
        points = [(x, y)]
        for dx, dy in ordered:
            x += dx
            y += dy
            points.append((x, y))
        return points

    @staticmethod
    def simulator_tile_frame(tile_index: int, tick: int, salt: int) -> int:
        """Return the frame ID that should be shown for an animated world tile."""
        frame_count = SIMULATOR_TILE_ANIMATION_LENGTH.get(tile_index, 1)
        return tile_index + ((int(tick) // 5 + int(salt)) % frame_count)

    def simulator_player_sprite(self) -> Image.Image | None:
        return self._preview_sprite(PLAYER_SIMULATOR_SPRITE_INDEX[self.video_mode])

    def simulator_monster_sprite(self, level: Level, tick: int) -> Image.Image | None:
        creature_index = self.creature_index_for_level(level)
        if creature_index is None:
            return None
        indices = MONSTER_PREVIEW_SPRITE_INDEX[self.video_mode]
        if creature_index < 0 or creature_index >= len(indices):
            return None
        base_index = indices[creature_index]
        return self._preview_sprite(base_index + ((int(tick) // 3) % 4))

    def render_simulator_view(
        self,
        level: Level,
        *,
        tick: int,
        view_x_tiles: int,
        monster_positions: list[tuple[int, int]] | None = None,
        scale: int = 2,
        show_player: bool = True,
    ) -> Image.Image:
        """Render a 20x10 gameplay-style viewport for the Simulator tab.

        This is intentionally a visual simulator rather than a full game engine:
        it draws the viewport, environmental animation frames, the spawned Dave
        sprite, and monsters at simulation-provided pixel positions.
        """
        scale = max(1, int(scale))
        view_x_tiles = max(0, min(max(0, level.width - 20), int(view_x_tiles)))
        base = Image.new("RGBA", (20 * TILE_SIZE, level.height * TILE_SIZE), (0, 0, 0, 255))

        for y in range(level.height):
            for screen_x in range(20):
                world_x = view_x_tiles + screen_x
                if world_x >= level.width:
                    continue
                tile_pos = y * level.width + world_x
                tile_index = level.tiles[tile_pos] if tile_pos < len(level.tiles) else 0
                frame_index = self.simulator_tile_frame(tile_index, tick, screen_x)
                tile = self.tileset.tile_image(frame_index)
                if tile is None:
                    tile = Image.new("RGB", (TILE_SIZE, TILE_SIZE), (35, 35, 35))
                    tdraw = ImageDraw.Draw(tile)
                    tdraw.rectangle((0, 0, TILE_SIZE - 1, TILE_SIZE - 1), outline=(120, 120, 120))
                    tdraw.line((0, 0, TILE_SIZE - 1, TILE_SIZE - 1), fill=(120, 120, 120))
                    tdraw.line((TILE_SIZE - 1, 0, 0, TILE_SIZE - 1), fill=(120, 120, 120))
                base.paste(tile, (screen_x * TILE_SIZE, y * TILE_SIZE))

        if show_player and level.start_x_px is not None and level.start_y_px is not None:
            player = self.simulator_player_sprite()
            if player is not None:
                self._alpha_composite_clipped(
                    base,
                    player,
                    level.start_x_px - view_x_tiles * TILE_SIZE,
                    level.start_y_px + PLAYER_PREVIEW_Y_OFFSET_PX,
                )

        monster_sprite = self.simulator_monster_sprite(level, tick)
        if monster_sprite is not None:
            positions = monster_positions or [
                (monster.pixel_x, monster.pixel_y)
                for monster in level.monsters or []
                if monster.enabled
            ]
            for pixel_x, pixel_y in positions:
                self._alpha_composite_clipped(
                    base,
                    monster_sprite,
                    int(pixel_x) - view_x_tiles * TILE_SIZE,
                    int(pixel_y),
                )

        if scale != 1:
            base = base.resize((base.width * scale, base.height * scale), Image.Resampling.NEAREST)
        return base

    @staticmethod
    def _alpha_composite_clipped(base: Image.Image, sprite: Image.Image, x: int, y: int) -> None:
        """Alpha-composite a sprite even when it is partially outside the viewport."""
        if sprite.mode != "RGBA":
            sprite = sprite.convert("RGBA")
        left = max(0, int(x))
        top = max(0, int(y))
        right = min(base.width, int(x) + sprite.width)
        bottom = min(base.height, int(y) + sprite.height)
        if left >= right or top >= bottom:
            return
        crop = sprite.crop((left - int(x), top - int(y), right - int(x), bottom - int(y)))
        base.alpha_composite(crop, (left, top))

    def render_chunk(self, chunk: GraphicChunk, *, scale: int = 4, checkerboard: bool = False) -> Image.Image:
        img = chunk.image.copy()
        if checkerboard:
            bg = Image.new("RGB", img.size, (36, 36, 36))
            bg.paste(img, (0, 0))
            img = bg
        scale = max(1, int(scale))
        if scale != 1:
            img = img.resize((img.width * scale, img.height * scale), Image.Resampling.NEAREST)
        return img

    def render_graphics_sheet(self, *, scale: int = 2, columns: int = 10, include_labels: bool = True) -> Image.Image:
        tile_chunks = [chunk for chunk in self.tileset.chunks if chunk.width <= 64 and chunk.height <= 64]
        if not tile_chunks:
            return Image.new("RGB", (1, 1), (0, 0, 0))
        padding = 8
        cell_w = max(chunk.width for chunk in tile_chunks) * scale + padding * 2
        label_h = 12 if include_labels else 0
        cell_h = max(chunk.height for chunk in tile_chunks) * scale + padding * 2 + label_h
        rows = math.ceil(len(tile_chunks) / columns)
        sheet = Image.new("RGB", (columns * cell_w, rows * cell_h), (18, 18, 18))
        draw = ImageDraw.Draw(sheet)
        font = ImageFont.load_default()
        for i, chunk in enumerate(tile_chunks):
            col = i % columns
            row = i // columns
            x0 = col * cell_w
            y0 = row * cell_h
            draw.rectangle((x0, y0, x0 + cell_w - 1, y0 + cell_h - 1), outline=(60, 60, 60))
            img = self.render_chunk(chunk, scale=scale)
            px = x0 + padding + max(0, (cell_w - padding * 2 - img.width) // 2)
            py = y0 + padding + max(0, (cell_h - padding * 2 - label_h - img.height) // 2)
            sheet.paste(img, (px, py))
            if include_labels:
                draw.text((x0 + padding, y0 + cell_h - label_h), f"#{chunk.index} {chunk.width}x{chunk.height}", fill=(220, 220, 220), font=font)
        return sheet


def default_game_paths(project_dir: str | Path) -> tuple[Path, Path]:
    project_dir = Path(project_dir)
    data_dir = project_dir / "game_data"
    return data_dir / "DAVE.EXE", data_dir / "EGADAVE.DAV"
