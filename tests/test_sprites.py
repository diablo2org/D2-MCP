"""
The sprites group: DC6, DCC, COF and palette code on tiny sprites built here, and the four tools on files in a
temporary folder. No game files, no network. The PNG tests are skipped without Pillow.
"""

import asyncio
import os
import random
import struct
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("D2MCP_DATA_DIR", tempfile.mkdtemp(prefix="d2mcp-test-"))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest  # noqa: E402

from d2mcp import sprites, sprites_dcc, sprites_png, tools_sprites  # noqa: E402
from d2mcp.sprites import Frame, SpriteError  # noqa: E402

TOOLS = {f.__name__: f for f in tools_sprites.tools()}
needs_pillow = pytest.mark.skipif(not sprites_png.available(), reason="Pillow isn't installed")


def _palette_bytes() -> bytes:
    """256 distinct colours as a pal.dat (blue, green, red); index 0 is black."""
    out = bytearray()
    for i in range(256):
        out += bytes([(i * 7) % 256, (i * 3) % 256, i])
    return bytes(out)


def _frame(w, h, seed, colours=(0, 1, 2, 3, 200, 255), ox=0, oy=0) -> Frame:
    rnd = random.Random(seed)
    return Frame(w, h, ox, oy, bytes(rnd.choice(colours) for _ in range(w * h)))


def _fit(frames: list) -> list:
    """Random frames of one direction made encodable as DCC: at most 4 colours in every cell."""
    sprites_dcc.reduce_cell_colours(frames, sprites.parse_palette(_palette_bytes()))
    return frames


def _solid(w, h, seed, ox=0, oy=0) -> Frame:
    """A frame with opaque edges (so trimming keeps its size) and some holes inside."""
    f = _frame(w, h, seed, colours=(0, *range(1, 40)), ox=ox, oy=oy)
    px = bytearray(f.pixels)
    for y in range(h):
        for x in range(w):
            if x in (0, w - 1) or y in (0, h - 1):
                px[y * w + x] = px[y * w + x] or 9
    f.pixels = bytes(px)
    return f


def _rgba(image) -> list:
    raw = image.convert("RGBA").tobytes()
    return [tuple(raw[i:i + 4]) for i in range(0, len(raw), 4)]


def _cof(layers, frames, directions, extra=b"") -> bytes:
    out = bytearray([len(layers), frames, directions, 20]) + bytes(4) + struct.pack("<4ii", -10, 10, -40, 2, 256)
    for comp, wclass in layers:
        out += bytes([comp, 1, 1, 0, 0]) + wclass.encode().ljust(4, b"\0")
    out += bytes([0] * (frames - 1) + [1])
    for _ in range(directions * frames):
        out += bytes(c for c, _ in layers)
    return bytes(out) + extra


@pytest.fixture
def folder(tmp_path):
    (tmp_path / "palette" / "ACT1").mkdir(parents=True)
    (tmp_path / "palette" / "ACT1" / "pal.dat").write_bytes(_palette_bytes())
    return tmp_path


# ----------------------------------------------------------------------
# Bytes
# ----------------------------------------------------------------------


def test_dc6_round_trip_and_layout():
    dirs = [[_frame(5, 4, 1, ox=-2, oy=3), _frame(300 // 100, 7, 2)], [_frame(130, 2, 3), _frame(1, 1, 4, colours=(0,))]]
    data = sprites.encode_dc6(dirs)
    sprite = sprites.decode_dc6(data)
    assert sprite.directions == dirs and not sprite.warnings
    assert sprite.header["termination"] == b"\xee" * 4
    assert struct.unpack_from("<iII", data) == (6, 1, 0) and struct.unpack_from("<II", data, 16) == (2, 2)
    # Rows are stored bottom-up; a transparent row is a lone 0x80; runs stop at 127.
    one = Frame(3, 2, 0, 0, bytes([0, 0, 0, 0, 5, 0]))
    assert sprites.dc6_frame_data(one) == bytes([0x81, 1, 5, 0x80, 0x80])
    assert sprites.dc6_row_runs(bytes([7] * 130)) == bytes([127]) + bytes([7] * 127) + bytes([3, 7, 7, 7, 0x80])
    assert sprites.decode_dc6(data, pixels=False).frames()[0].pixels == b""
    assert sprites.sniff(data) == "dc6" and sprites.sniff(b"", "x.COF") == "cof"


def test_dc6_warnings_and_refusals():
    big = [[Frame(257, 1, 0, 0, bytes([1]) * 257)]]
    with pytest.raises(SpriteError, match="256"):
        sprites.encode_dc6(big)
    sprite = sprites.decode_dc6(sprites.encode_dc6(big, allow_large=True))
    assert any("256" in w and "257x1" in w for w in sprite.warnings)
    odd = sprites.decode_dc6(sprites.encode_dc6([[_frame(2, 2, 1)]], termination=b"\x01\x02\x03\x04"))
    assert any("termination" in w for w in odd.warnings)
    good = sprites.encode_dc6([[Frame(2, 2, 0, 0, bytes([1, 1, 1, 1]))]])
    cut = sprites.decode_dc6(good[:-6] + b"\xee" * 6)  # the frame loses its last row
    assert any("doesn't fit" in w for w in cut.warnings)
    for junk in (b"", b"\x06\0\0\0" + bytes(30), bytes(100)):
        with pytest.raises(SpriteError):
            sprites.decode_dc6(junk)
    with pytest.raises(SpriteError):
        sprites.encode_dc6([[_frame(2, 2, 1)], []])


def test_frame_box_and_bounds():
    f = Frame(10, 4, -3, 2)
    assert f.box() == (-3, -1, 7, 3)
    assert sprites.bounds([f, Frame(2, 2, 8, 10)]) == (-3, -1, 10, 11)


def test_cof():
    cof = sprites.parse_cof(_cof([(1, "hth"), (5, "1hs"), (8, "")], frames=3, directions=2))
    assert (cof.directions, cof.frames_per_direction, cof.speed) == (2, 3, 256)
    assert [(layer.name, layer.weapon_class) for layer in cof.layers] == [("TR", "hth"), ("RH", "1hs"), ("S1", "")]
    assert cof.box == (-10, 10, -40, 2) and cof.triggers == [0, 0, 1]
    assert cof.draw_order(1, 2) == [1, 5, 8] and not cof.warnings
    assert sprites.parse_cof(_cof([(1, "hth")], 1, 1, extra=b"xx")).warnings
    with pytest.raises(SpriteError):
        sprites.parse_cof(_cof([(1, "hth")], 4, 8)[:-1])


def test_palette_and_colormap():
    pal = sprites.parse_palette(_palette_bytes())
    assert pal[1] == (1, 3, 7) and len(pal) == 256
    with pytest.raises(SpriteError):
        sprites.parse_palette(bytes(100))
    assert sprites.nearest_index(pal, pal[77]) == (77, True)
    assert sprites.nearest_index(pal, pal[0])[0] != 0  # an opaque pixel never becomes the transparent index
    tables = bytes(range(256)) + bytes(reversed(range(256)))
    assert sprites.colormap(tables, 1)[3] == 252
    with pytest.raises(SpriteError):
        sprites.colormap(tables, 2)


@pytest.mark.parametrize("ndirs,nframes", [(1, 1), (1, 5), (4, 3)])
def test_dcc_round_trip(ndirs, nframes):
    rnd = random.Random(ndirs * 10 + nframes)
    dirs = [_fit([_solid(rnd.randrange(1, 40), rnd.randrange(1, 40), rnd.random(), rnd.randrange(-30, 5), rnd.randrange(-5, 30))
                  for _ in range(nframes)]) for _ in range(ndirs)]
    data = sprites_dcc.encode_dcc(dirs)
    assert sprites_dcc.decode_dcc(data).directions == dirs
    info = sprites_dcc.parse_dcc(data)
    assert len(info.directions) == ndirs and info.frames_per_direction == nframes
    assert [(f.width, f.height, f.offset_x, f.offset_y) for f in info.directions[-1].frames] == \
        [(f.width, f.height, f.offset_x, f.offset_y) for f in dirs[-1]]
    # The sizes in the headers are those of the same art as a DC6.
    assert info.dc6_size == len(sprites.encode_dc6(dirs))
    assert info.directions[0].frames[0].coded_bytes == len(sprites.dc6_frame_data(dirs[0][0]))
    assert sprites_dcc.decode_dcc(data, [ndirs - 1]).directions == [dirs[-1]]
    assert sprites.sniff(data) == "dcc"


def test_dcc_equal_cells_and_moving_frames():
    rnd = random.Random(5)
    flat = bytes(rnd.choice((0, 3, 4)) for _ in range(256))  # three colours: fits any cell layout
    other = bytes(rnd.choice((0, 5, 6)) for _ in range(256))
    still = Frame(16, 16, -8, 8, flat)
    moved = Frame(16, 16, -6, 9, flat)  # the same picture two pixels right, one down: other cell edges
    empty = Frame(16, 16, -8, 8, bytes(256))
    dirs = [[still, still, moved, empty, still, Frame(3, 2, -1, 0, bytes([3, 0, 4, 4, 3, 0]))]]
    data = sprites_dcc.encode_dcc(dirs)
    assert sprites_dcc.decode_dcc(data).directions == dirs
    repeat = sprites_dcc.encode_dcc([[still] * 6])
    change = sprites_dcc.encode_dcc([[still, Frame(16, 16, -8, 8, other)] * 3])
    assert sprites_dcc.decode_dcc(change).directions[0][3].pixels == other
    assert len(repeat) < len(change)  # frames that repeat cost a bit per cell


def test_dcc_cell_limit_and_reduction():
    pal = sprites.parse_palette(_palette_bytes())
    busy = [_frame(12, 12, 9, colours=tuple(range(0, 60)))]
    assert sprites_dcc.crowded_cells(busy)
    with pytest.raises(SpriteError, match="4"):
        sprites_dcc.encode_dcc([busy])
    before = busy[0].pixels
    changed = sprites_dcc.reduce_cell_colours(busy, pal)
    after = busy[0].pixels
    assert changed == sum(a != b for a, b in zip(before, after)) > 0
    assert all((a == 0) == (b == 0) for a, b in zip(before, after))  # transparency is untouched
    assert not sprites_dcc.crowded_cells(busy)
    assert sprites_dcc.decode_dcc(sprites_dcc.encode_dcc([busy])).directions == [busy]
    with pytest.raises(SpriteError):
        sprites_dcc.parse_dcc(b"\x00" * 40)
    with pytest.raises(SpriteError):
        sprites_dcc.decode_dcc(sprites_dcc.encode_dcc([busy])[:40])


# ----------------------------------------------------------------------
# Tools
# ----------------------------------------------------------------------


def test_tools_register_and_describe():
    from mcp.server.fastmcp import FastMCP

    mcp = FastMCP("test")
    for f in TOOLS.values():
        mcp.add_tool(f)
    listed = asyncio.run(mcp.list_tools())
    assert [t.name for t in listed] == ["sprite_info", "sprite_to_png", "png_to_dc6", "png_to_dcc"]
    assert all(t.description and "\n        " not in t.description for t in listed)


def test_sprite_info(folder):
    dc6 = folder / "panel.dc6"
    dc6.write_bytes(sprites.encode_dc6([[_frame(300, 3, 1, colours=(1, 2)), _frame(4, 4, 2)]], b"\0\0\0\0", allow_large=True))
    text = TOOLS["sprite_info"](str(dc6))
    assert "1 direction(s) x 2 frame(s)" in text and "0: 300x3 at 0,0" in text and "Legacy Diablo II" in text
    assert "wider or taller than 256" in text and "termination" in text

    frames = [_fit([_solid(20, 30, d * 10 + n, -10, 2) for n in range(3)]) for d in range(4)]
    dcc = folder / "walk.dcc"
    dcc.write_bytes(sprites_dcc.encode_dcc(frames))
    good, bad = folder / "good.cof", folder / "bad.cof"
    good.write_bytes(_cof([(1, "hth")], frames=3, directions=4))
    bad.write_bytes(_cof([(1, "hth")], frames=5, directions=4))
    text = TOOLS["sprite_info"](str(dcc), cof=str(good))
    assert "4 direction(s) x 3 frame(s)" in text and "20x30 px, x -10 to 9, y -27 to 2" in text and "Matches good.cof" in text
    assert "WARNING" in TOOLS["sprite_info"](str(dcc), cof=str(bad)) and "4 directions x 5 frames" in TOOLS["sprite_info"](str(dcc), cof=str(bad))
    assert "Direction 2:" in TOOLS["sprite_info"](str(dcc), direction=2) and "no direction 9" in TOOLS["sprite_info"](str(dcc), direction=9)

    text = TOOLS["sprite_info"](str(bad))
    assert "4 directions x 5 frames, 1 layers" in text and "TR hth" in text and "frame 4 attack" in text and "0: TR" in text

    assert "no file" in TOOLS["sprite_info"](str(folder / "missing.dc6"))
    (folder / "notes.txt").write_text("hello")
    assert "isn't a DC6" in TOOLS["sprite_info"](str(folder / "notes.txt"))
    (folder / "broken.dcc").write_bytes(b"\x74\x06\x08" + bytes(5))
    assert TOOLS["sprite_info"](str(folder / "broken.dcc")).startswith("Couldn't read")


def test_tools_without_pillow(folder, monkeypatch):
    monkeypatch.setattr(sprites_png, "available", lambda: False)
    dc6 = folder / "a.dc6"
    dc6.write_bytes(sprites.encode_dc6([[_frame(4, 4, 1)]]))
    for text in (
        TOOLS["sprite_to_png"](str(dc6), str(folder / "a.png"), "act1", palette_dir=str(folder / "palette")),
        TOOLS["png_to_dc6"]([str(folder / "a.png")], str(folder / "b.dc6"), "act1"),
        TOOLS["png_to_dcc"]([str(folder / "a.png")], str(folder / "b.dcc"), "act1"),
    ):
        assert "images extra" in text and "d2mcp[images]" in text
    assert "1 direction(s) x 1 frame(s)" in TOOLS["sprite_info"](str(dc6))
    assert not list(folder.glob("*.png"))


@needs_pillow
def test_dc6_to_png_and_back(folder):
    from PIL import Image

    pal_dir = str(folder / "palette")
    pal = sprites.parse_palette(_palette_bytes())
    dirs = [[_frame(9, 6, 1, ox=-4, oy=2), _frame(5, 8, 2, ox=1, oy=0)], [_frame(7, 7, 3), _frame(2, 3, 4, ox=3, oy=3)]]
    src = folder / "icon.dc6"
    src.write_bytes(sprites.encode_dc6(dirs))

    # One frame, at its own size, through the palette, index 0 transparent.
    text = TOOLS["sprite_to_png"](str(src), str(folder / "one.png"), "act1", direction=1, frame=1, palette_dir=pal_dir)
    assert text.startswith("Wrote") and "offsets=[[3, 3]]" in text
    image = Image.open(folder / "one.png").convert("RGBA")
    f = dirs[1][1]
    assert image.size == (2, 3)
    assert _rgba(image) == [(*pal[v], 255) if v else (*pal[0], 0) for v in f.pixels]

    # Frame files and back: the same frames exactly.
    text = TOOLS["sprite_to_png"](str(src), str(folder / "f.png"), str(folder / "palette" / "ACT1" / "pal.dat"), sheet=False)
    assert "4 PNG files" in text and "offsets=[[-4, 2], [1, 0], [0, 0], [3, 3]]" in text
    files = [str(folder / f"f_d{d:02d}_f{n:03d}.png") for d in range(2) for n in range(2)]
    text = TOOLS["png_to_dc6"](files, str(folder / "back.dc6"), "ACT1", directions=2, palette_dir=pal_dir,
                               offsets=[[-4, 2], [1, 0], [0, 0], [3, 3]])
    assert text.startswith("Wrote") and "exact palette colour" in text
    assert sprites.decode_dc6((folder / "back.dc6").read_bytes()).directions == dirs

    # A sheet and back: every frame becomes a whole cell, and the picture is the same.
    text = TOOLS["sprite_to_png"](str(src), str(folder / "sheet.png"), pal_dir + "/ACT1")
    assert "directions=2, frames_per_direction=2, offsets=[[-4, 3]]" in text
    sheet = Image.open(folder / "sheet.png")
    assert sheet.size == (2 * 11, 2 * 11)
    text = TOOLS["png_to_dc6"]([str(folder / "sheet.png")], str(folder / "sheet.dc6"), "act1", directions=2,
                               frames_per_direction=2, offsets=[[-4, 3]], palette_dir=pal_dir)
    assert text.startswith("Wrote")
    TOOLS["sprite_to_png"](str(folder / "sheet.dc6"), str(folder / "sheet2.png"), "act1", palette_dir=pal_dir)
    assert Image.open(folder / "sheet2.png").tobytes() == sheet.tobytes()

    # Scale, colour shift, and the refusals.
    shift = folder / "shift.dat"
    shift.write_bytes(bytes(range(256)) + bytes([9] * 256))
    TOOLS["sprite_to_png"](str(src), str(folder / "tint.png"), "act1", direction=0, frame=0, scale=2, palette_dir=pal_dir,
                           colormap=str(shift), colormap_index=1)
    tint = Image.open(folder / "tint.png").convert("RGBA")
    assert tint.size == (18, 12)
    assert set(_rgba(tint)) == {(*pal[9], 255), (*pal[0], 0)}
    assert "no table 2" in TOOLS["sprite_to_png"](str(src), str(folder / "t2.png"), "act1", palette_dir=pal_dir,
                                                  colormap=str(shift), colormap_index=2)
    assert "already exists" in TOOLS["sprite_to_png"](str(src), str(folder / "one.png"), "act1", palette_dir=pal_dir)
    assert "No palette" in TOOLS["sprite_to_png"](str(src), str(folder / "x.png"), "act9", palette_dir=pal_dir)
    assert "no frame 7" in TOOLS["sprite_to_png"](str(src), str(folder / "x.png"), "act1", frame=7, palette_dir=pal_dir)
    assert "being read" in TOOLS["png_to_dc6"]([str(folder / "one.png")], str(folder / "one.png"), "act1", palette_dir=pal_dir, overwrite=True)


@needs_pillow
def test_png_to_dc6_matching_and_large(folder):
    from PIL import Image

    pal_dir = str(folder / "palette")
    pal = sprites.parse_palette(_palette_bytes())
    image = Image.new("RGBA", (3, 1))
    r, g, b = pal[40]
    image.putdata([(r, g, b, 255), (r, g + 1, b, 255), (r, g, b, 100)])
    image.save(folder / "near.png")
    text = TOOLS["png_to_dc6"]([str(folder / "near.png")], str(folder / "near.dc6"), "act1", palette_dir=pal_dir)
    assert "1 of 2 opaque pixels weren't palette colours" in text and "1 half-transparent" in text
    assert sprites.decode_dc6((folder / "near.dc6").read_bytes()).frames()[0].pixels == bytes([40, 40, 0])

    Image.new("RGBA", (257, 2), (*pal[5], 255)).save(folder / "wide.png")
    text = TOOLS["png_to_dc6"]([str(folder / "wide.png")], str(folder / "wide.dc6"), "act1", palette_dir=pal_dir)
    assert "257x2" in text and "256" in text and not (folder / "wide.dc6").exists()
    text = TOOLS["png_to_dc6"]([str(folder / "wide.png")], str(folder / "wide.dc6"), "act1", palette_dir=pal_dir, allow_large=True)
    assert text.startswith("Wrote") and "WARNING" in text
    assert "doesn't divide" in TOOLS["png_to_dc6"]([str(folder / "wide.png")], str(folder / "w2.dc6"), "act1",
                                                   palette_dir=pal_dir, frames_per_direction=2)
    assert "one pair per frame" in TOOLS["png_to_dc6"]([str(folder / "near.png")], str(folder / "o.dc6"), "act1",
                                                       palette_dir=pal_dir, offsets=[[0, 0], [1, 1]])


@needs_pillow
def test_dcc_to_png_and_back(folder):
    from PIL import Image

    pal_dir = str(folder / "palette")
    dirs = [_fit([_solid(18 + n, 25 - d, d * 7 + n, -9 - n, 3 + d) for n in range(3)]) for d in range(4)]
    src = folder / "walk.dcc"
    src.write_bytes(sprites_dcc.encode_dcc(dirs))
    text = TOOLS["sprite_to_png"](str(src), str(folder / "walk.png"), "act1", palette_dir=pal_dir)
    assert "directions=4, frames_per_direction=3, offsets=[[-11, 6]]" in text
    text = TOOLS["png_to_dcc"]([str(folder / "walk.png")], str(folder / "again.dcc"), "act1", directions=4,
                               frames_per_direction=3, offsets=[[-11, 6]], palette_dir=pal_dir)
    assert text.startswith("Wrote") and "hasn't been tried in the game" in text
    assert sprites_dcc.decode_dcc((folder / "again.dcc").read_bytes()).directions == dirs  # trimmed back to the same boxes
    TOOLS["sprite_to_png"](str(folder / "again.dcc"), str(folder / "walk2.png"), "act1", palette_dir=pal_dir)
    assert Image.open(folder / "walk2.png").tobytes() == Image.open(folder / "walk.png").tobytes()

    one = TOOLS["sprite_to_png"](str(src), str(folder / "d2.png"), "act1", direction=2, palette_dir=pal_dir)
    assert "a sheet of direction 2" in one and Image.open(folder / "d2.png").size[0] % 3 == 0

    # Art with too many colours per cell is refused, then reduced on request.
    rnd = random.Random(3)
    noisy = Image.new("RGBA", (16, 16))
    pal = sprites.parse_palette(_palette_bytes())
    noisy.putdata([(*pal[rnd.randrange(1, 256)], 255) for _ in range(256)])
    noisy.save(folder / "noisy.png")
    text = TOOLS["png_to_dcc"]([str(folder / "noisy.png")], str(folder / "noisy.dcc"), "act1", palette_dir=pal_dir)
    assert text.startswith("Not encoded") and "reduce_colours" in text and not (folder / "noisy.dcc").exists()
    text = TOOLS["png_to_dcc"]([str(folder / "noisy.png")], str(folder / "noisy.dcc"), "act1", palette_dir=pal_dir,
                               reduce_colours=True)
    assert text.startswith("Wrote") and "pixels were redrawn" in text
    assert sprites_dcc.decode_dcc((folder / "noisy.dcc").read_bytes()).frames()[0].width == 16
    (folder / "x.cof").write_bytes(_cof([(1, "hth")], 1, 1))
    assert "holds no pictures" in TOOLS["sprite_to_png"](str(folder / "x.cof"), str(folder / "c.png"), "act1")


def test_trimmed():
    f = Frame(4, 3, -2, 5, bytes([0, 0, 0, 0, 0, 7, 8, 0, 0, 0, 0, 0]))
    t = sprites_png.trimmed(f)
    assert (t.width, t.height, t.offset_x, t.offset_y, t.pixels) == (2, 1, -1, 4, bytes([7, 8]))
    assert f.left + 1 == t.left and f.top + 1 == t.top
    assert sprites_png.trimmed(Frame(2, 2, 1, 1, bytes(4))).pixels == b"\0"
