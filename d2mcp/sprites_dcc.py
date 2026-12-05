"""
DCC, Legacy Diablo II's compressed animation format (characters, monsters, missiles, objects): reading the headers,
decoding to frames and encoding from frames. All on bytes; frames are sprites.Frame.

    info = parse_dcc(data)                     # headers only: fast, for sizes and counts
    sprite = decode_dcc(data)                  # Sprite: directions -> frames -> palette indices
    data = encode_dcc(sprite.directions)       # and back

The format, after Paul Siramy's description of it:

File header: u8 0x74, u8 version (6), u8 directions, u32 frames per direction, u32 tag (1), u32 size of the same
art as an uncompressed DC6, then one u32 file offset per direction.

Each direction is one bit stream, lowest bit first: u32 size of its frames as DC6 data, 2 flag bits (2: has the
equal-cell stream, 1: has the raw-pixel streams), seven 4-bit codes giving the width in bits (FIELD_BITS) of the
frame header fields: variable0, width, height, x offset, y offset, optional bytes, coded bytes. Then a header per
frame with those fields and a bottom-up bit; the optional bytes, byte aligned, if any frame has some; the lengths in
bits (20 bits each) of the equal-cell stream (if flagged), the pixel-mask stream, and the encoding-type and
raw-pixel streams (if flagged); 256 bits saying which palette indices the direction uses; then the streams end to
end: equal cells, pixel masks, encoding types, raw pixels, and one last stream of pixel codes.

A direction's box (the union of its frames' boxes) is cut into a grid of 4x4 cells; each frame covers part of the
grid, with its first and last columns and rows resized so that its edges fall on the frame's own edges (a sliver of
one pixel joins the cell before it). Frame by frame, cell by cell:
- a cell the direction has drawn before may be 'equal' (1 bit): it keeps the earlier pixels. Otherwise 4 mask bits
  say which of its four colour slots change; a cell drawn for the first time changes all four;
- the new colours are read as raw bytes or as 4-bit steps (15 = add and read another) up from the previous one, the
  first being a step from 0; a step of 0 ends the list early. They index the list of used palette indices, and fill
  the changed slots from the last one read down;
- once every cell's four colours are known, the pixels are read from what remains of the last stream: nothing if
  slots 0 and 1 are the same colour, 1 bit a pixel if slots 1 and 2 are, else 2 bits.

Encoding is exact, not lossy, so every cell must already have at most 4 colours counting transparency;
reduce_cell_colours() gets an arbitrary image there, and changes pixels to do it.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field

from .sprites import Frame, Sprite, SpriteError, bounds, dc6_row_runs

FIELD_BITS = (0, 1, 2, 4, 6, 8, 10, 12, 14, 16, 20, 24, 26, 28, 30, 32)
_MASK_COUNT = tuple(bin(m).count("1") for m in range(16))
MAX_STREAM_BITS = (1 << 20) - 1


class _Bits:
    """Reads a bit stream, lowest bit of each byte first, from any bit position."""

    def __init__(self, data: bytes, pos: int = 0):
        self.data = data
        self.pos = pos
        self.end = len(data) * 8

    def take(self, n: int) -> int:
        p = self.pos
        self.pos = p + n
        if self.pos > self.end:
            raise SpriteError("The DCC ends in the middle of its data.")
        return (int.from_bytes(self.data[p >> 3:(p + n + 7) >> 3], "little") >> (p & 7)) & ((1 << n) - 1)

    def signed(self, n: int) -> int:
        v = self.take(n)
        return v - (1 << n) if n and v >> (n - 1) else v


@dataclass
class DccFrameHeader:
    width: int
    height: int
    offset_x: int
    offset_y: int
    optional_bytes: int
    coded_bytes: int
    bottom_up: bool


@dataclass
class DccDirection:
    offset: int
    out_size: int
    flags: int
    frames: list[DccFrameHeader]
    streams: int = 0  # the bit position where the stream lengths start (after the frame headers and optional bytes)

    def box(self) -> tuple[int, int, int, int]:
        return bounds([Frame(f.width, f.height, f.offset_x, f.offset_y) for f in self.frames])


@dataclass
class DccFile:
    version: int
    frames_per_direction: int
    tag: int
    dc6_size: int
    directions: list[DccDirection]
    warnings: list[str] = field(default_factory=list)


def parse_dcc(data: bytes) -> DccFile:
    """The file's headers: directions, and every frame's size and offsets, without decoding any pixels."""
    if len(data) < 15 or data[0] != 0x74:
        raise SpriteError("Not a DCC file (it doesn't start with byte 0x74).")
    version, ndirs = data[1], data[2]
    per_dir, tag, dc6_size = struct.unpack_from("<III", data, 3)
    if not ndirs or not 0 < per_dir <= 0x1000 or 15 + 4 * ndirs > len(data):
        raise SpriteError(f"Not a DCC file ({ndirs} directions, {per_dir} frames per direction).")
    warnings = []
    if version != 6:
        warnings.append(f"Version byte is {version}, not 6.")
    if ndirs not in (1, 4, 8, 16, 32):
        warnings.append(f"{ndirs} directions; the game's files have 1, 4, 8, 16 or 32.")
    directions = []
    for d, offset in enumerate(struct.unpack_from(f"<{ndirs}I", data, 15)):
        if offset >= len(data):
            raise SpriteError(f"Direction {d} lies outside the file (offset {offset}).")
        bits = _Bits(data, offset * 8)
        out_size = bits.take(32)
        flags = bits.take(2)
        widths = [FIELD_BITS[bits.take(4)] for _ in range(7)]
        frames = []
        for _ in range(per_dir):
            bits.take(widths[0])
            w, h = bits.take(widths[1]), bits.take(widths[2])
            x, y = bits.signed(widths[3]), bits.signed(widths[4])
            optional, coded = bits.take(widths[5]), bits.take(widths[6])
            frames.append(DccFrameHeader(w, h, x, y, optional, coded, bool(bits.take(1))))
        skip = sum(f.optional_bytes for f in frames)
        if skip:
            bits.pos = ((bits.pos + 7) & ~7) + 8 * skip
        directions.append(DccDirection(offset, out_size, flags, frames, bits.pos))
    return DccFile(version, per_dir, tag, dc6_size, directions, warnings)


def _spans(size: int, first: int) -> list[int]:
    """How one side of a frame is cut into cells: `first` pixels up to the next grid line, then fours, the rest in
    the last cell; a rest of a single pixel joins the cell before it."""
    if size - first <= 1:
        return [size]
    rest = size - first - 1
    count = 2 + rest // 4 - (0 if rest % 4 else 1)
    return [first] + [4] * (count - 2) + [size - first - 4 * (count - 2)]


def _cells(left: int, top: int, width: int, height: int) -> tuple[list[tuple[int, int, int, int]], int]:
    """A frame's cells as (x, y, w, h) in the direction's box, in stream order, and how many there are per row.
    left and top are the frame's corner within the box."""
    widths = _spans(width, 4 - left % 4)
    heights = _spans(height, 4 - top % 4)
    cells = []
    y = top
    for ch in heights:
        x = left
        for cw in widths:
            cells.append((x, y, cw, ch))
            x += cw
        y += ch
    return cells, len(widths)


def decode_dcc(data: bytes, directions: list[int] | None = None) -> Sprite:
    """Decode a DCC to frames. directions: decode only these (the sprite's directions are then in that order)."""
    info = parse_dcc(data)
    wanted = list(range(len(info.directions))) if directions is None else directions
    out = []
    for d in wanted:
        if not 0 <= d < len(info.directions):
            raise SpriteError(f"The file has directions 0 to {len(info.directions) - 1}; there's no direction {d}.")
        out.append(_decode_direction(data, info.directions[d], d))
    header = {"version": info.version, "tag": info.tag, "dc6_size": info.dc6_size, "directions": wanted}
    return Sprite("dcc", out, header, list(info.warnings))


def _decode_direction(data: bytes, direction: DccDirection, number: int) -> list[Frame]:
    heads = direction.frames
    if any(f.bottom_up for f in heads):
        raise SpriteError(f"Direction {number} has bottom-up frames, which this decoder doesn't read.")
    bx, by, right, bottom = direction.box()
    bw, bh = right - bx, bottom - by
    if bw <= 0 or bh <= 0:
        return [Frame(f.width, f.height, f.offset_x, f.offset_y, bytes(f.width * f.height)) for f in heads]
    if bw > 0x4000 or bh > 0x4000:
        raise SpriteError(f"Direction {number} claims to be {bw}x{bh}.")

    bits = _Bits(data, direction.streams)
    equal_size = bits.take(20) if direction.flags & 2 else 0
    mask_size = bits.take(20)
    type_size = raw_size = 0
    if direction.flags & 1:
        type_size, raw_size = bits.take(20), bits.take(20)
    used = [i for i in range(256) if bits.take(1)]
    equal = _Bits(data, bits.pos)
    masks = _Bits(data, equal.pos + equal_size)
    types = _Bits(data, masks.pos + mask_size)
    raws = _Bits(data, types.pos + type_size)
    codes = _Bits(data, raws.pos + raw_size)

    grid_w = 1 + (bw - 1) // 4
    grid_n = grid_w * (1 + (bh - 1) // 4)
    layouts = []
    for f in heads:
        left, top = f.offset_x - bx, f.offset_y - f.height + 1 - by
        layouts.append(_cells(left, top, f.width, f.height) if f.width and f.height else ([], 0))

    # First pass: the four colours of every cell that isn't 'equal', in stream order.
    colours = []  # per frame: {cell number in the frame: [4 values]}
    latest = [None] * grid_n
    for cells, _per_row in layouts:
        mine = {}
        for n, (x, y, _cw, _ch) in enumerate(cells):
            g = x // 4 + (y // 4) * grid_w
            before = latest[g]
            if before is None:
                mask = 0xF
            else:
                if equal_size and equal.take(1):
                    continue
                mask = masks.take(4)
            count = _MASK_COUNT[mask]
            raw = bool(count and type_size and types.take(1))
            read, last = [], 0
            for _ in range(count):
                if raw:
                    value = raws.take(8)
                else:
                    value = last
                    step = codes.take(4)
                    value += step
                    while step == 15:
                        step = codes.take(4)
                        value += step
                if value == last:
                    break
                read.append(value)
                last = value
            values = [0, 0, 0, 0]
            for slot in range(4):
                if mask >> slot & 1:
                    if read:
                        values[slot] = read.pop()
                elif before is not None:
                    values[slot] = before[slot]
            mine[n] = values
            latest[g] = values
        colours.append(mine)

    # Second pass: paint. `canvas` is the direction's running picture; `drawn` remembers where each grid cell was
    # last painted, which is where an 'equal' cell copies from.
    index = [used[v] if v < len(used) else 0 for v in range(256)]
    canvas = bytearray(bw * bh)
    drawn = [None] * grid_n
    frames = []
    for f, (cells, _per_row), mine in zip(heads, layouts, colours):
        for n, (x, y, cw, ch) in enumerate(cells):
            g = x // 4 + (y // 4) * grid_w
            values = mine.get(n)
            if values is None:
                src = drawn[g]
                if src is None or src[2] != cw or src[3] != ch:
                    for yy in range(ch):
                        r = (y + yy) * bw + x
                        canvas[r:r + cw] = bytes(cw)
                elif (src[0], src[1]) != (x, y):
                    rows = [canvas[(src[1] + yy) * bw + src[0]:(src[1] + yy) * bw + src[0] + cw] for yy in range(ch)]
                    for yy in range(ch):
                        r = (y + yy) * bw + x
                        canvas[r:r + cw] = rows[yy]
            else:
                a, b, c, d = (index[v] if v < 256 else 0 for v in values)
                if a == b:
                    for yy in range(ch):
                        r = (y + yy) * bw + x
                        canvas[r:r + cw] = bytes([a]) * cw
                else:
                    table = (a, b, c, d)
                    nb = 2 if values[1] != values[2] else 1
                    packed = codes.take(nb * cw * ch)
                    low = (1 << nb) - 1
                    for yy in range(ch):
                        r = (y + yy) * bw + x
                        for xx in range(cw):
                            canvas[r + xx] = table[packed & low]
                            packed >>= nb
            drawn[g] = (x, y, cw, ch)
        left, top = f.offset_x - bx, f.offset_y - f.height + 1 - by
        px = b"".join(bytes(canvas[(top + yy) * bw + left:(top + yy) * bw + left + f.width]) for yy in range(f.height))
        frames.append(Frame(f.width, f.height, f.offset_x, f.offset_y, px))
    return frames


# ----------------------------------------------------------------------
# Encoding
# ----------------------------------------------------------------------


class _BitWriter:
    def __init__(self):
        self.value = 0
        self.length = 0
        self._done = bytearray()

    def put(self, value: int, n: int) -> None:
        pending = self.length - 8 * len(self._done)
        self.value |= (value & ((1 << n) - 1)) << pending
        self.length += n
        while self.length - 8 * len(self._done) >= 64:
            self._done += (self.value & 0xFFFFFFFFFFFFFFFF).to_bytes(8, "little")
            self.value >>= 64

    def as_int(self) -> int:
        return int.from_bytes(self._done, "little") | self.value << (8 * len(self._done))


def _field_code(values: list[int], signed: bool = False) -> int:
    """The smallest field-width code that holds every value."""
    for code, bits in enumerate(FIELD_BITS):
        if signed:
            ok = all(v == 0 for v in values) if not bits else all(-(1 << (bits - 1)) <= v < 1 << (bits - 1) for v in values)
        else:
            ok = all(0 <= v < 1 << bits for v in values)
        if ok:
            return code
    raise SpriteError("A frame's size or offset is too large for a DCC.")


def dc6_data_size(frame: Frame) -> int:
    """The length of the frame's pixel data in a DC6: what a DCC frame header's 'coded bytes' holds."""
    w = frame.width
    return sum(len(dc6_row_runs(frame.pixels[y * w:(y + 1) * w])) for y in range(frame.height))


def cell_layout(frames: list[Frame]) -> tuple[tuple[int, int, int, int], list[list[tuple[int, int, int, int]]]]:
    """A direction's box (left, top, right, bottom) and, per frame, its cells as (x, y, w, h) inside that box."""
    box = bounds(frames)
    return box, [_cells(f.left - box[0], f.top - box[1], f.width, f.height)[0] for f in frames]


def crowded_cells(frames: list[Frame]) -> list[tuple[int, int, int, int]]:
    """The cells of a direction with more than 4 colours (counting transparency), which can't be encoded, as
    (frame number, x, y, colours), x and y inside the frame."""
    (bx, by, _r, _b), layout = cell_layout(frames)
    out = []
    for n, (f, cells) in enumerate(zip(frames, layout)):
        ox, oy = f.left - bx, f.top - by
        for x, y, cw, ch in cells:
            seen = set()
            for yy in range(y - oy, y - oy + ch):
                seen.update(f.pixels[yy * f.width + x - ox:yy * f.width + x - ox + cw])
            if len(seen) > 4:
                out.append((n, x - ox, y - oy, len(seen)))
    return out


def reduce_cell_colours(frames: list[Frame], palette: list[tuple[int, int, int]]) -> int:
    """Bring every cell of a direction down to 4 colours (counting transparency), in place: while a cell has too
    many, its opaque colour that costs least to give up (pixels times squared RGB distance to the nearest colour
    that stays) is redrawn as that neighbour. Transparent pixels stay transparent and opaque ones opaque. Returns
    how many pixels changed."""
    (bx, by, _r, _b), layout = cell_layout(frames)
    changed = 0
    for f, cells in zip(frames, layout):
        ox, oy = f.left - bx, f.top - by
        px = None
        for x, y, cw, ch in cells:
            where = [yy * f.width + xx for yy in range(y - oy, y - oy + ch) for xx in range(x - ox, x - ox + cw)]
            source = px if px is not None else f.pixels
            counts = {}
            for i in where:
                counts[source[i]] = counts.get(source[i], 0) + 1
            if len(counts) <= 4:
                continue
            remap = {}
            while len(counts) > 4:
                opaque = [c for c in counts if c]
                best = None
                for c in opaque:
                    r, g, b = palette[c]
                    near = min((o for o in opaque if o != c),
                               key=lambda o: (palette[o][0] - r) ** 2 + (palette[o][1] - g) ** 2 + (palette[o][2] - b) ** 2)
                    cost = counts[c] * sum((p - q) ** 2 for p, q in zip(palette[c], palette[near]))
                    if best is None or cost < best[0]:
                        best = (cost, c, near)
                _cost, gone, to = best
                counts[to] += counts.pop(gone)
                remap[gone] = to
            if px is None:
                px = bytearray(f.pixels)
            for i in where:
                c = px[i]
                while c in remap:
                    c = remap[c]
                if c != px[i]:
                    px[i] = c
                    changed += 1
        if px is not None:
            f.pixels = bytes(px)
    return changed


def _encode_direction(frames: list[Frame], number: int) -> tuple[bytes, int]:
    (bx, by, right, bottom), layout = cell_layout(frames)
    bw, bh = right - bx, bottom - by
    grid_w = 1 + (bw - 1) // 4
    use_equal = len(frames) > 1

    used = sorted({0}.union(*(set(f.pixels) for f in frames)))
    key = {v: i for i, v in enumerate(used)}

    equal, masks, steps, codes = _BitWriter(), _BitWriter(), _BitWriter(), _BitWriter()
    canvas = bytearray(bw * bh)  # what the decoder will have painted so far
    drawn = {}
    for n, (f, cells) in enumerate(zip(frames, layout)):
        ox, oy = f.left - bx, f.top - by
        for x, y, cw, ch in cells:
            g = x // 4 + (y // 4) * grid_w
            want = b"".join(f.pixels[(y - oy + yy) * f.width + x - ox:(y - oy + yy) * f.width + x - ox + cw]
                            for yy in range(ch))
            before = drawn.get(g)
            if before is not None:
                if use_equal and before[2] == cw and before[3] == ch:
                    have = b"".join(bytes(canvas[(before[1] + yy) * bw + before[0]:(before[1] + yy) * bw + before[0] + cw])
                                    for yy in range(ch))
                    if have == want:
                        equal.put(1, 1)
                        for yy in range(ch):
                            r = (y + yy) * bw + x
                            canvas[r:r + cw] = want[yy * cw:(yy + 1) * cw]
                        drawn[g] = (x, y, cw, ch)
                        continue
                if use_equal:
                    equal.put(0, 1)
                masks.put(0xF, 4)
            present = sorted({key[v] for v in want})
            if len(present) > 4:
                raise SpriteError(
                    f"Direction {number}, frame {n}: the cell at {x - ox},{y - oy} ({cw}x{ch}) has {len(present)} "
                    "colours counting transparency; a DCC cell holds 4."
                )
            sent = [v for v in present if v]  # transparency is what an unsent slot reads as
            last = 0
            for v in sent:
                step = v - last
                while step >= 15:
                    steps.put(15, 4)
                    step -= 15
                steps.put(step, 4)
                last = v
            if len(sent) < 4:
                steps.put(0, 4)
            values = sent[::-1] + [0] * (4 - len(sent))
            if values[0] != values[1]:
                nb = 1 if values[1] == values[2] else 2
                slot = {v: i for i, v in reversed(list(enumerate(values)))}
                for v in want:
                    codes.put(slot[key[v]], nb)
            for yy in range(ch):
                r = (y + yy) * bw + x
                canvas[r:r + cw] = want[yy * cw:(yy + 1) * cw]
            drawn[g] = (x, y, cw, ch)

    if equal.length > MAX_STREAM_BITS or masks.length > MAX_STREAM_BITS:
        raise SpriteError(f"Direction {number} is too large for a DCC (a stream longer than {MAX_STREAM_BITS} bits).")

    coded = [dc6_data_size(f) for f in frames]
    out_size = sum(c + 35 for c in coded)  # each frame's DC6 header (32), data and termination (3)
    head = _BitWriter()
    head.put(out_size, 32)
    head.put(2 if use_equal else 0, 2)
    field_codes = [
        0,
        _field_code([f.width for f in frames]),
        _field_code([f.height for f in frames]),
        _field_code([f.offset_x for f in frames], signed=True),
        _field_code([f.offset_y for f in frames], signed=True),
        0,
        _field_code(coded),
    ]
    for c in field_codes:
        head.put(c, 4)
    bits = [FIELD_BITS[c] for c in field_codes]
    for f, c in zip(frames, coded):
        head.put(f.width, bits[1])
        head.put(f.height, bits[2])
        head.put(f.offset_x, bits[3])
        head.put(f.offset_y, bits[4])
        head.put(c, bits[6])
        head.put(0, 1)  # top-down
    if use_equal:
        head.put(equal.length, 20)
    head.put(masks.length, 20)
    for i in range(256):
        head.put(1 if i in key else 0, 1)
    value, length = head.as_int(), head.length
    for stream in (equal, masks, steps, codes):
        value |= stream.as_int() << length
        length += stream.length
    return value.to_bytes((length + 7) // 8, "little"), out_size


def encode_dcc(directions: list[list[Frame]]) -> bytes:
    """Write a DCC from frames (every direction with the same number of them). Raises SpriteError when a cell has
    more than 4 colours counting transparency: see crowded_cells() and reduce_cell_colours().

    The header sizes are written as the game's own files have them: a frame's coded bytes is the length of its
    pixel data as a DC6, a direction's size the sum of its frames as DC6 (32 + data + 3 each), the file's the size
    of the whole DC6 (24 + 4 per frame + the directions). Streams: equal cells when a direction has more than one
    frame, never raw pixels; a cell that isn't equal sends all four slots."""
    if not directions or not directions[0] or any(len(d) != len(directions[0]) for d in directions):
        raise SpriteError("A DCC needs at least one frame, and the same number of frames in every direction.")
    if len(directions) > 255:
        raise SpriteError("A DCC holds at most 255 directions.")
    for d, frames in enumerate(directions):
        for n, f in enumerate(frames):
            if f.width <= 0 or f.height <= 0 or len(f.pixels) != f.width * f.height:
                raise SpriteError(f"Direction {d}, frame {n} is empty or its pixels don't match its size.")
    per_dir = len(directions[0])
    blobs, total = [], 24
    for d, frames in enumerate(directions):
        blob, out_size = _encode_direction(frames, d)
        blobs.append(blob)
        total += out_size + 4 * per_dir
    out = bytearray(struct.pack("<BBBIII", 0x74, 6, len(directions), per_dir, 1, total))
    pos = 15 + 4 * len(directions)
    for blob in blobs:
        out += struct.pack("<I", pos)
        pos += len(blob)
    return bytes(out) + b"".join(blobs)
