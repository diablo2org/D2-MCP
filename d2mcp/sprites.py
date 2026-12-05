"""
Legacy Diablo II sprite files, from bytes to frames and back: DC6 (interface and item art), COF (which layers an
animation has, and how they're drawn) and palettes. DCC, the compressed animation format, is in sprites_dcc.py (a
module nothing here needs, so a build can leave it out) and PNG reading and writing (which needs Pillow) in
sprites_png.py.

Everything here works on bytes, so the caller decides where a file comes from (disk, an MPQ member, a test):

    sprite = decode_dc6(data)                  # Sprite: directions -> frames -> palette indices
    data = encode_dc6(sprite.directions)       # and back
    cof = parse_cof(data)
    palette = parse_palette(pal_dat_bytes)     # 256 (r, g, b)

A frame is a rectangle of palette indices, top row first, 0 meaning transparent, with the two offsets its header
carries. A frame's box is taken as the DCC format defines it: the left edge at origin x + offset_x, the bottom row
at origin y + offset_y (y grows downwards); `left` and `top` give that box relative to the sprite's origin. DC6
frames carry the same two fields and are treated the same way.

Formats (little-endian):

DC6   header, 24 bytes: i32 version (6), u32 flags, u32 encoding (0), 4 termination bytes, u32 directions,
      u32 frames per direction; then one u32 file offset per frame, direction by direction.
      Frame, 32 bytes: u32 flip (0: rows are stored bottom-up), u32 width, u32 height, i32 offset x, i32 offset y,
      u32 unused, u32 offset of the next frame, u32 data length; then the data and 3 termination bytes.
      Data, row by row: 0x80 ends the row, 0x80 | n skips n transparent pixels, n (below 0x80) is followed by n
      palette indices.
COF   header, 28 bytes: u8 layers, u8 frames per direction, u8 directions, u8 version (20), u32 unknown,
      i32 x min, x max, y min, y max (the animation's bounding box), i32 speed.
      Layer, 9 bytes: u8 component (0 HD, 1 TR ... 15 S8), u8 casts a shadow, u8 selectable, u8 override
      transparency, u8 draw effect, 4 characters of weapon class.
      Then one trigger byte per frame, and directions * frames * layers bytes of draw order: the component to draw
      at each depth, back to front.
pal.dat  256 colours, 3 bytes each, blue green red.
Colour-shift tables (data/global/items/palette/*.dat, monsters' palshift.dat and RandTransforms.dat): any number of
      256-byte tables, each mapping a palette index to another.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field

GAME = "Legacy Diablo II (1.00 to 1.14d; not Resurrected's .sprite files)"

# The game's sprite cache takes cells up to 256 pixels a side.
MAX_CELL = 256
DC6_TERMINATIONS = (b"\xee\xee\xee\xee", b"\xcd\xcd\xcd\xcd")
COMPONENTS = ("HD", "TR", "LG", "RA", "LA", "RH", "LH", "SH", "S1", "S2", "S3", "S4", "S5", "S6", "S7", "S8")
COF_TRIGGERS = {1: "attack", 2: "missile", 3: "sound", 4: "skill"}


class SpriteError(ValueError):
    """The bytes aren't the format they were taken for, or can't be encoded as asked."""


@dataclass
class Frame:
    width: int
    height: int
    offset_x: int = 0
    offset_y: int = 0
    pixels: bytes = b""  # width * height palette indices, top row first, 0 = transparent

    @property
    def left(self) -> int:
        return self.offset_x

    @property
    def top(self) -> int:
        return self.offset_y - self.height + 1

    def box(self) -> tuple[int, int, int, int]:
        """left, top, right, bottom relative to the sprite's origin; right and bottom are exclusive."""
        return self.left, self.top, self.left + self.width, self.top + self.height


@dataclass
class Sprite:
    kind: str  # "dc6" or "dcc"
    directions: list[list[Frame]]
    header: dict = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)

    @property
    def frames_per_direction(self) -> int:
        return len(self.directions[0]) if self.directions else 0

    def frames(self) -> list[Frame]:
        return [f for d in self.directions for f in d]


def bounds(frames: list[Frame]) -> tuple[int, int, int, int]:
    """The box that holds every frame: left, top, right, bottom relative to the origin (0, 0, 0, 0 for none)."""
    boxes = [f.box() for f in frames]
    if not boxes:
        return 0, 0, 0, 0
    return min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)


def sniff(data: bytes, name: str = "") -> str | None:
    """'dc6', 'dcc' or 'cof', from the file's name and first bytes; None when it's none of them."""
    ext = name.lower().rsplit(".", 1)[-1] if "." in name else ""
    if ext in ("dc6", "dcc", "cof"):
        return ext
    if len(data) >= 24 and data[:4] == b"\x06\x00\x00\x00" and data[8:12] == b"\x00\x00\x00\x00":
        return "dc6"
    if len(data) >= 15 and data[0] == 0x74 and data[1] == 6:
        return "dcc"
    return None


# ----------------------------------------------------------------------
# DC6
# ----------------------------------------------------------------------


def decode_dc6(data: bytes, pixels: bool = True) -> Sprite:
    """Read a DC6. pixels=False reads the headers only (frames then have empty pixels). Problems that don't stop
    the reading are collected in the sprite's warnings."""
    if len(data) < 24:
        raise SpriteError("Too short for a DC6 file.")
    version, flags, encoding = struct.unpack_from("<iII", data, 0)
    termination = bytes(data[12:16])
    ndirs, per_dir = struct.unpack_from("<II", data, 16)
    count = ndirs * per_dir
    if version != 6 or not 0 < count <= 0x10000 or 24 + 4 * count > len(data):
        raise SpriteError(f"Not a DC6 file (version {version}, {ndirs} directions, {per_dir} frames per direction).")
    warnings = []
    if termination not in DC6_TERMINATIONS:
        warnings.append(
            f"Header termination bytes are {termination.hex(' ').upper()}; files are usually written with EE EE EE EE "
            "or CD CD CD CD (some of the game's own files differ too)."
        )
    if encoding:
        warnings.append(f"Encoding field is {encoding}, not 0.")
    offsets = struct.unpack_from(f"<{count}I", data, 24)
    frames, large, bad_rle, bad_end, last_end = [], [], [], [], 24 + 4 * count
    for i, off in enumerate(offsets):
        if off + 32 > len(data):
            raise SpriteError(f"Frame {i}'s header lies outside the file (offset {off}).")
        flip, w, h, ox, oy, _unused, _next, length = struct.unpack_from("<IIIiiIII", data, off)
        if w > 0x4000 or h > 0x4000:
            raise SpriteError(f"Frame {i} claims to be {w}x{h}.")
        end = off + 32 + length
        if end > len(data):
            warnings.append(f"Frame {i}'s data runs past the end of the file.")
            end = len(data)
        last_end = max(last_end, end)
        px = b""
        if pixels:
            px, clean = _dc6_rows(data, off + 32, end, w, h, bool(flip))
            if not clean:
                bad_rle.append(i)
        tail = bytes(data[end:end + 3])
        if len(tail) == 3 and len(set(tail)) != 1:
            bad_end.append(i)
        if w > MAX_CELL or h > MAX_CELL:
            large.append(f"{i} ({w}x{h})")
        frames.append(Frame(w, h, ox, oy, px))
    if large:
        warnings.append(
            f"{len(large)} frame(s) wider or taller than {MAX_CELL} px, which the game's sprite cache refuses: "
            f"{_some(large)}. Split the image into frames of at most {MAX_CELL}x{MAX_CELL}."
        )
    if bad_rle:
        warnings.append(f"Pixel data doesn't fit the frame's size in frame(s) {_some(bad_rle)}.")
    if bad_end:
        warnings.append(f"The 3 bytes after the data aren't a repeated termination byte in frame(s) {_some(bad_end)}.")
    if len(data) - last_end > 3:
        warnings.append(f"{len(data) - last_end - 3} unused byte(s) after the last frame.")
    return Sprite(
        "dc6",
        [frames[d * per_dir:(d + 1) * per_dir] for d in range(ndirs)],
        {"version": version, "flags": flags, "encoding": encoding, "termination": termination},
        warnings,
    )


def _some(items: list, limit: int = 12) -> str:
    text = ", ".join(str(i) for i in items[:limit])
    return text + (f" and {len(items) - limit} more" if len(items) > limit else "")


def _dc6_rows(data: bytes, p: int, end: int, w: int, h: int, flip: bool) -> tuple[bytes, bool]:
    px = bytearray(w * h)
    clean = True
    col, row = 0, 0 if flip else h - 1
    step = 1 if flip else -1
    while p < end:
        b = data[p]
        p += 1
        if b == 0x80:
            col = 0
            row += step
        elif b & 0x80:
            col += b & 0x7F
        else:
            run = data[p:p + b]
            p += b
            if 0 <= row < h and col + len(run) <= w and p <= end:
                px[row * w + col:row * w + col + len(run)] = run
            else:
                clean = False
            col += b
    if h and row != (h if flip else -1):
        clean = False  # fewer or more rows than the height
    return bytes(px), clean


def dc6_row_runs(row: bytes) -> bytes:
    """One row of a DC6 frame: skips and runs of at most 127, nothing for the transparent end of the row, 0x80."""
    out = bytearray()
    w = len(row)
    i = 0
    while i < w:
        j = i
        while j < w and row[j] == 0:
            j += 1
        if j == w:
            break
        skip = j - i
        while skip > 0:
            n = min(skip, 127)
            out.append(0x80 | n)
            skip -= n
        i = j
        while i < w and row[i] != 0:
            i += 1
        while j < i:
            n = min(i - j, 127)
            out.append(n)
            out += row[j:j + n]
            j += n
    out.append(0x80)
    return bytes(out)


def dc6_frame_data(frame: Frame) -> bytes:
    """A frame's pixel data as a DC6 stores it: rows from the bottom one up."""
    w = frame.width
    return b"".join(dc6_row_runs(frame.pixels[y * w:(y + 1) * w]) for y in range(frame.height - 1, -1, -1))


def encode_dc6(directions: list[list[Frame]], termination: bytes = b"\xee\xee\xee\xee", allow_large: bool = False) -> bytes:
    """Write a DC6 from frames (every direction with the same number of them). Frames wider or taller than 256 px
    are refused unless allow_large, because the game doesn't draw them."""
    if not directions or not directions[0] or any(len(d) != len(directions[0]) for d in directions):
        raise SpriteError("A DC6 needs at least one frame, and the same number of frames in every direction.")
    if len(termination) != 4:
        raise SpriteError("The termination is 4 bytes.")
    frames = [f for d in directions for f in d]
    for i, f in enumerate(frames):
        if f.width <= 0 or f.height <= 0 or len(f.pixels) != f.width * f.height:
            raise SpriteError(f"Frame {i} is empty or its pixels don't match its size ({f.width}x{f.height}).")
        if not allow_large and (f.width > MAX_CELL or f.height > MAX_CELL):
            raise SpriteError(
                f"Frame {i} is {f.width}x{f.height}: the game's sprite cache refuses frames wider or taller than "
                f"{MAX_CELL} px. Split the image into frames of at most {MAX_CELL}x{MAX_CELL} (the game's own large "
                "panels are tiled that way), or pass allow_large to write it anyway."
            )
    out = bytearray(struct.pack("<iII4sII", 6, 1, 0, termination, len(directions), len(directions[0])))
    out += bytes(4 * len(frames))
    for i, f in enumerate(frames):
        body = dc6_frame_data(f)
        struct.pack_into("<I", out, 24 + 4 * i, len(out))
        out += struct.pack("<IIIiiIII", 0, f.width, f.height, f.offset_x, f.offset_y, 0, len(out) + 32 + len(body) + 3,
                           len(body))
        out += body + termination[:1] * 3
    return bytes(out)


# ----------------------------------------------------------------------
# COF
# ----------------------------------------------------------------------


@dataclass
class CofLayer:
    component: int
    shadow: int
    selectable: int
    transparent: int
    draw_effect: int
    weapon_class: str

    @property
    def name(self) -> str:
        return COMPONENTS[self.component] if self.component < len(COMPONENTS) else f"#{self.component}"


@dataclass
class Cof:
    layers: list[CofLayer]
    frames_per_direction: int
    directions: int
    version: int
    box: tuple[int, int, int, int]  # x min, x max, y min, y max
    speed: int
    triggers: list[int]  # one per frame; see COF_TRIGGERS
    priority: bytes  # directions * frames * layers component numbers
    warnings: list[str] = field(default_factory=list)

    def draw_order(self, direction: int, frame: int = 0) -> list[int]:
        """Component numbers, back to front, for one frame of one direction."""
        n = len(self.layers)
        base = (direction * self.frames_per_direction + frame) * n
        return list(self.priority[base:base + n])


def parse_cof(data: bytes) -> Cof:
    if len(data) < 28:
        raise SpriteError("Too short for a COF file.")
    nlayers, per_dir, ndirs, version = data[0:4]
    box = struct.unpack_from("<4i", data, 8)
    speed = struct.unpack_from("<i", data, 24)[0]
    if not nlayers or nlayers > 16 or not per_dir or not ndirs:
        raise SpriteError(f"Not a COF file ({nlayers} layers, {ndirs} directions, {per_dir} frames per direction).")
    need = 28 + 9 * nlayers + per_dir + ndirs * per_dir * nlayers
    warnings = []
    if len(data) < need:
        raise SpriteError(f"The COF is {len(data)} bytes, but its header needs {need}.")
    if len(data) > need:
        warnings.append(f"{len(data) - need} byte(s) more than the header accounts for.")
    if version != 20:
        warnings.append(f"Version byte is {version}, not 20.")
    layers = []
    p = 28
    for _ in range(nlayers):
        comp, shadow, selectable, transparent, effect = data[p:p + 5]
        wclass = bytes(data[p + 5:p + 9]).split(b"\0")[0].decode("latin-1")
        layers.append(CofLayer(comp, shadow, selectable, transparent, effect, wclass))
        p += 9
    triggers = list(data[p:p + per_dir])
    p += per_dir
    priority = bytes(data[p:p + ndirs * per_dir * nlayers])
    have = {layer.component for layer in layers}
    if len(have) != nlayers:
        warnings.append("A component is listed in more than one layer.")
    if set(priority) - have:
        warnings.append("The draw order names components that have no layer: "
                        + ", ".join(COMPONENTS[c] if c < 16 else str(c) for c in sorted(set(priority) - have)) + ".")
    return Cof(layers, per_dir, ndirs, version, box, speed, triggers, priority, warnings)


# ----------------------------------------------------------------------
# Palettes and colour-shift tables
# ----------------------------------------------------------------------


def parse_palette(data: bytes) -> list[tuple[int, int, int]]:
    """A pal.dat (256 colours as blue, green, red bytes) as 256 (r, g, b)."""
    if len(data) != 768:
        raise SpriteError(f"A pal.dat palette is 768 bytes (256 blue-green-red triples); this is {len(data)}.")
    return [(data[i + 2], data[i + 1], data[i]) for i in range(0, 768, 3)]


def colormap(data: bytes, index: int) -> bytes:
    """Table `index` of a colour-shift file: 256 bytes, the palette index each palette index is drawn as."""
    count = len(data) // 256
    if not count or len(data) % 256:
        raise SpriteError(f"A colour-shift file is a whole number of 256-byte tables; this is {len(data)} bytes.")
    if not 0 <= index < count:
        raise SpriteError(f"The file has tables 0 to {count - 1}; there's no table {index}.")
    return bytes(data[index * 256:(index + 1) * 256])


def nearest_index(palette: list[tuple[int, int, int]], rgb: tuple[int, int, int]) -> tuple[int, bool]:
    """The palette index (1 to 255, never the transparent 0) closest to a colour, and whether it's that exact colour.
    Of equally close entries the lowest wins."""
    r, g, b = rgb
    best, best_d = 1, 1 << 30
    for i in range(1, 256):
        pr, pg, pb = palette[i]
        d = (pr - r) ** 2 + (pg - g) ** 2 + (pb - b) ** 2
        if d < best_d:
            best, best_d = i, d
            if not d:
                break
    return best, best_d == 0
