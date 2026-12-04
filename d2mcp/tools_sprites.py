"""
The sprites group: tools that read and write Legacy Diablo II sprite files (DC6, DCC, COF) at paths on the machine
the server runs on. tools() returns them; a host that shouldn't touch local files leaves the group out.

DCC support lives in sprites_dcc.py alone. Without that module everything else works: the tools answer NO_DCC for a
.dcc file, and png_to_dcc isn't among the tools.

No `from __future__ import annotations` here: the tools' annotations must be real objects.
"""

import inspect
from pathlib import Path
from typing import Callable

from . import sprites, sprites_png
from .config import DATA_DIR
from .sprites import COMPONENTS, GAME, MAX_CELL, Frame, SpriteError

try:  # DCC support is a module of its own, which a build may leave out
    from . import sprites_dcc
except ImportError:
    sprites_dcc = None

MAX_FILE = 64 << 20
MAX_FILES_OUT = 1024
INFO_FRAMES = 48  # frames listed one by one before sprite_info summarises
NOTE = f"Format: {GAME}."
NO_DCC = ("DCC support isn't included in this build (the package has no sprites_dcc module), so DCC files can't be "
          "read or written here. DC6 and COF files work.")


def _read(path: str, what: str = "file") -> bytes:
    p = Path(path).expanduser()
    if not p.is_file():
        raise SpriteError(f"There's no {what} at {p}.")
    if p.stat().st_size > MAX_FILE:
        raise SpriteError(f"{p} is larger than this reads ({MAX_FILE >> 20} MB).")
    return p.read_bytes()


def _child(folder: Path, name: str) -> Path | None:
    """The entry of a folder with this name, whatever its case."""
    try:
        return next((c for c in folder.iterdir() if c.name.lower() == name.lower()), None)
    except OSError:
        return None


def _palette(palette: str, palette_dir: str | None) -> tuple[list[tuple[int, int, int]], Path]:
    """The palette named by the tools' palette and palette_dir parameters."""
    given = Path(palette).expanduser()
    tried = []
    if given.is_file():
        return sprites.parse_palette(given.read_bytes()), given
    if given.is_dir():
        found = _child(given, "pal.dat")
        if found:
            return sprites.parse_palette(found.read_bytes()), found
        tried.append(f"{given} has no pal.dat")
    for base in ([Path(palette_dir).expanduser()] if palette_dir else []) + [DATA_DIR / "palette"]:
        folder = _child(base, palette) if base.is_dir() and palette and "/" not in palette and "\\" not in palette else None
        found = _child(folder, "pal.dat") if folder and folder.is_dir() else None
        if found:
            return sprites.parse_palette(found.read_bytes()), found
        tried.append(f"no {palette}/pal.dat under {base}")
    raise SpriteError(
        f"No palette found for '{palette}' ({'; '.join(tried)}). Give the path of a pal.dat (256 blue-green-red "
        "triples; the game's are data\\global\\palette\\<ACT1..ACT5, Units, ...>\\pal.dat in d2data.mpq and d2exp.mpq: "
        "extract one), or an act folder's name together with palette_dir, the folder that holds those act folders."
    )


def _shift(colormap: str | None, index: int) -> bytes | None:
    return sprites.colormap(_read(colormap, "colour-shift file"), index) if colormap else None


def _load(path: str) -> tuple[str, bytes]:
    data = _read(path)
    kind = sprites.sniff(data, Path(path).name)
    if kind is None:
        raise SpriteError(f"{Path(path).name} isn't a DC6, DCC or COF file by its name or its first bytes.")
    return kind, data


def _out_path(out: str, overwrite: bool, sources: list[str]) -> Path:
    p = Path(out).expanduser()
    if not p.parent.is_dir():
        raise SpriteError(f"The folder {p.parent} doesn't exist.")
    if p.is_dir():
        raise SpriteError(f"{p} is a folder; give a file name.")
    if any(p.resolve() == Path(s).expanduser().resolve() for s in sources):
        raise SpriteError(f"{p} is one of the files being read; write somewhere else.")
    if p.exists() and not overwrite:
        raise SpriteError(f"{p} already exists. Pass overwrite=True to replace it, or choose another name.")
    return p


def _box_text(box: tuple[int, int, int, int]) -> str:
    left, top, right, bottom = box
    return f"{right - left}x{bottom - top} px, x {left} to {right - 1}, y {top} to {bottom - 1} from the origin (y grows downwards)"


def _frame_text(n: int, f) -> str:
    return f"{n}: {f.width}x{f.height} at {f.offset_x},{f.offset_y}"


def _frames_summary(frames: list) -> str:
    ws, hs = [f.width for f in frames], [f.height for f in frames]
    size = f"{ws[0]}x{hs[0]}" if len(set(ws)) == 1 and len(set(hs)) == 1 else f"{min(ws)} to {max(ws)} wide, {min(hs)} to {max(hs)} tall"
    offs = {(f.offset_x, f.offset_y) for f in frames}
    return f"{len(frames)} frames, {size}, " + (f"offsets {frames[0].offset_x},{frames[0].offset_y}" if len(offs) == 1 else "offsets vary")


def _directions_text(dirs: list[list], only: int | None) -> list[str]:
    """Per direction: its box and its frames (width x height at offset x,y), one by one if there are few enough."""
    total = sum(len(d) for d in dirs)
    lines = []
    for n, frames in enumerate(dirs):
        if only is not None and n != only:
            continue
        box = sprites.bounds([Frame(f.width, f.height, f.offset_x, f.offset_y) for f in frames])
        head = f"Direction {n}: box {box[2] - box[0]}x{box[3] - box[1]} at {box[0]},{box[1]}"
        if only is not None or total <= INFO_FRAMES:
            lines.append(head + "; frames " + "; ".join(_frame_text(i, f) for i, f in enumerate(frames)))
        else:
            lines.append(head + "; " + _frames_summary(frames))
    if only is None and total > INFO_FRAMES:
        lines.append("(Pass direction to list one direction's frames one by one.)")
    return lines


def _cof_check(cof_path: str, ndirs: int, per_dir: int) -> list[str]:
    cof = sprites.parse_cof(_read(cof_path, "COF"))
    name = Path(cof_path).name
    if (cof.directions, cof.frames_per_direction) == (ndirs, per_dir):
        return [f"Matches {name}: {ndirs} directions x {per_dir} frames."]
    return [
        f"WARNING: {name} says {cof.directions} directions x {cof.frames_per_direction} frames, this sprite has "
        f"{ndirs} x {per_dir}. Every layer of an animation needs the counts its COF gives."
    ]


def _cof_text(name: str, data: bytes) -> str:
    cof = sprites.parse_cof(data)
    lines = [
        f"{name}: COF (animation layout), {len(data):,} bytes. {NOTE}",
        f"{cof.directions} directions x {cof.frames_per_direction} frames, {len(cof.layers)} layers. Speed {cof.speed} "
        "(256 is the usual base; animdata.d2 holds a speed and trigger frames per COF too, which this doesn't read).",
        f"Bounding box: x {cof.box[0]} to {cof.box[1]}, y {cof.box[2]} to {cof.box[3]} from the origin.",
        "Layers (component, weapon class of its DCC, shadow, selectable, transparency override, draw effect):",
    ]
    for layer in cof.layers:
        lines.append(f"  {layer.name} {layer.weapon_class or '-'}: shadow {layer.shadow}, selectable {layer.selectable}, "
                     f"transparent {layer.transparent}, effect {layer.draw_effect}")
    triggers = [f"frame {i} {sprites.COF_TRIGGERS.get(t, f'type {t}')}" for i, t in enumerate(cof.triggers) if t]
    lines.append("Frame triggers: " + (", ".join(triggers) if triggers else "none") + ".")
    lines.append("Draw order, back to front (frame 0 of each direction; how many frames draw in another order):")
    for d in range(cof.directions):
        orders = [tuple(cof.draw_order(d, f)) for f in range(cof.frames_per_direction)]
        other = sum(1 for o in orders if o != orders[0])
        names = " ".join(COMPONENTS[c] if c < len(COMPONENTS) else f"#{c}" for c in orders[0])
        lines.append(f"  {d}: {names}" + (f" ({other} of {len(orders)} frames differ)" if other else ""))
    lines += [f"WARNING: {w}" for w in cof.warnings]
    return "\n".join(lines)


def _frames_from_pngs(pngs: list[str], palette, directions: int, per_dir: int | None,
                      offsets: list[list[int]] | None) -> tuple[list[list[Frame]], sprites_png.MatchStats, str]:
    """The frames the encoders' PNG parameters describe, by direction, with how well the colours matched."""
    if not pngs:
        raise SpriteError("Give at least one PNG.")
    if directions < 1 or (per_dir is not None and per_dir < 1):
        raise SpriteError("directions and frames_per_direction start at 1.")
    if len(pngs) == 1 and (per_dir is not None or directions > 1):
        if per_dir is None:
            raise SpriteError("For a sheet give frames_per_direction (its columns) as well as directions (its rows).")
        images = sprites_png.split_sheet(sprites_png.open_image(_read(pngs[0], "PNG")), per_dir, directions)
        source = f"sheet of {directions} rows x {per_dir} columns"
    else:
        if len(pngs) % directions or (per_dir is not None and len(pngs) != directions * per_dir):
            raise SpriteError(f"{len(pngs)} PNG(s) can't be {directions} direction(s)"
                              + (f" of {per_dir} frames." if per_dir is not None else " of equal length."))
        per_dir = len(pngs) // directions
        images = [sprites_png.open_image(_read(p, "PNG")) for p in pngs]
        source = f"{len(pngs)} PNG file(s)"
    pairs = offsets or [[0, 0]]
    if any(len(p) != 2 for p in pairs) or len(pairs) not in (1, len(images)):
        raise SpriteError(f"offsets is one [x, y] pair for every frame, or one pair per frame ({len(images)}).")
    stats = sprites_png.MatchStats()
    frames = []
    for i, image in enumerate(images):
        pixels, s = sprites_png.match_palette(image, palette)
        stats.add(s)
        x, y = pairs[i if len(pairs) > 1 else 0]
        frames.append(Frame(image.width, image.height, int(x), int(y), pixels))
    return [frames[d * per_dir:(d + 1) * per_dir] for d in range(directions)], stats, source


def _match_text(stats: sprites_png.MatchStats) -> str:
    if not stats.inexact and not stats.translucent:
        return "Every opaque pixel was an exact palette colour."
    parts = []
    if stats.inexact:
        parts.append(f"{stats.inexact:,} of {stats.pixels:,} opaque pixels weren't palette colours and took the nearest "
                     f"entry (largest RGB distance {stats.worst ** 0.5:.0f} of 441)")
    if stats.translucent:
        parts.append(f"{stats.translucent:,} half-transparent pixels became fully transparent or fully opaque "
                     "(the formats have no partial alpha)")
    return "; ".join(parts) + "."


def _doc(f):
    """The docstring as it reads on a module-level function, as tools.py does for its nested tools."""
    lines = inspect.cleandoc(f.__doc__).split("\n")
    f.__doc__ = "\n".join([lines[0], *(("    " + line) if line else "" for line in lines[1:])])
    return f


def tools() -> list[Callable]:
    @_doc
    def sprite_info(path: str, cof: str | None = None, direction: int | None = None) -> str:
        """Describe a Legacy Diablo II sprite file on this machine: a DC6 (interface and item art), a DCC (character,
        monster, missile and object animations) or a COF (an animation's layers). Not Resurrected's .sprite files.
        For DC6 and DCC: directions, frames per direction, each frame's width x height and offsets, each direction's
        box and the bounds of the whole sprite, plus warnings: DC6 frames wider or taller than 256 px (the game's
        sprite cache refuses them), unusual termination bytes, damaged data, and frame counts that disagree with a
        COF. For a COF: directions, frames, speed, bounding box, the layers (component, weapon class, shadow,
        transparency and draw effect), the frame triggers (attack, missile, sound, skill) and the back-to-front draw
        order per direction.
        path: the file; its type is taken from the extension, or the first bytes.
        cof: optionally the path of the COF this DC6/DCC is a layer of, to check directions and frame counts.
        direction: list every frame of this one direction (sprites with many frames are otherwise summarised).
        Reads the file only; it works without Pillow."""
        try:
            kind, data = _load(path)
            name = Path(path).name
            if kind == "cof":
                return _cof_text(name, data)
            if kind == "dcc" and sprites_dcc is None:
                return NO_DCC
            if kind == "dc6":
                sprite = sprites.decode_dc6(data)
                dirs, warnings = sprite.directions, sprite.warnings
                h = sprite.header
                extra = f"flags {h['flags']}, termination {h['termination'].hex(' ').upper()}"
            else:
                info = sprites_dcc.parse_dcc(data)
                dirs, warnings = [d.frames for d in info.directions], list(info.warnings)
                extra = f"version {info.version}, size as DC6 {info.dc6_size:,} bytes"
                for n, d in enumerate(info.directions):
                    if any(f.bottom_up for f in d.frames):
                        warnings.append(f"Direction {n} has bottom-up frames, which sprite_to_png can't decode.")
                    if any(f.optional_bytes for f in d.frames):
                        warnings.append(f"Direction {n} carries optional frame bytes (skipped).")
            if direction is not None and not 0 <= direction < len(dirs):
                return f"{name} has directions 0 to {len(dirs) - 1}; there's no direction {direction}."
            every = [Frame(f.width, f.height, f.offset_x, f.offset_y) for d in dirs for f in d]
            lines = [
                f"{name}: {kind.upper()} sprite, {len(data):,} bytes, {extra}. {NOTE}",
                f"{len(dirs)} direction(s) x {len(dirs[0])} frame(s). Bounds of all frames: {_box_text(sprites.bounds(every))}.",
                "Frames are width x height at offset x,y: the left edge is drawn at origin x + offset x, the bottom row "
                "at origin y + offset y.",
                *_directions_text(dirs, direction),
            ]
            if cof:
                lines += _cof_check(cof, len(dirs), len(dirs[0]))
            lines += [f"WARNING: {w}" for w in warnings]
            return "\n".join(lines)
        except Exception as e:  # a tool never raises to the caller
            return f"Couldn't read the sprite: {e}"

    @_doc
    def sprite_to_png(path: str, out: str, palette: str, direction: int | None = None, frame: int | None = None,
                      sheet: bool = True, scale: int = 1, palette_dir: str | None = None, colormap: str | None = None,
                      colormap_index: int = 0, overwrite: bool = False) -> str:
        """Decode a Legacy Diablo II DC6 or DCC sprite on this machine to PNG, with palette index 0 transparent.
        path: the .dc6 or .dcc file. out: the .png to write (its folder must exist).
        palette: the colours, which sprite files don't carry: the path of a pal.dat (256 blue-green-red triples, as
        in data/global/palette/<act>/pal.dat), or of a folder holding one, or an act folder's name ('act1', 'units',
        'loading'...) looked up under palette_dir (or the data folder's palette/). Use the palette the game shows the
        art with (in a game, the current act's); a wrong palette gives wrong colours, not an error.
        What is written: with frame, that one frame (of `direction`, default 0) at its own size. Otherwise with
        sheet=True one picture: a row per direction (or only `direction`), a column per frame, every cell the size of
        the box holding all those frames and each frame placed by its offsets. With sheet=False one PNG per frame,
        named <out>_d00_f000.png and so on. The reply gives the cell size and the directions, frames_per_direction and
        offsets to pass to png_to_dc6 or png_to_dcc to rebuild the sprite from what was written.
        scale: 1 to 8, enlarges without smoothing (for looking at; encode from scale 1).
        colormap, colormap_index: a colour-shift file (.dat of 256-byte tables: data/global/items/palette/*.dat for
        item tints, a monster's palshift.dat, RandTransforms.dat) and which table of it to draw the sprite through,
        counting from 0.
        overwrite: replace files that exist. Needs Pillow (the images extra)."""
        if not sprites_png.available():
            return sprites_png.MISSING
        try:
            if not 1 <= scale <= 8:
                return "scale is 1 to 8."
            kind, data = _load(path)
            if kind == "cof":
                return "A COF holds no pictures: it lists an animation's layers. Use sprite_info on it, and decode the DCC files of its layers."
            if kind == "dcc" and sprites_dcc is None:
                return NO_DCC
            colours, palette_path = _palette(palette, palette_dir)
            shift = _shift(colormap, colormap_index)
            if kind == "dc6":
                sprite = sprites.decode_dc6(data)
                count = len(sprite.directions)
            else:
                count = len(sprites_dcc.parse_dcc(data).directions)
            if direction is not None and not 0 <= direction < count:
                return f"The sprite has directions 0 to {count - 1}; there's no direction {direction}."
            wanted = [direction if direction is not None else 0] if frame is not None or direction is not None else list(range(count))
            if kind == "dcc":
                sprite = sprites_dcc.decode_dcc(data, wanted)
                rows = sprite.directions
            else:
                rows = [sprite.directions[d] for d in wanted]
            per_dir = len(rows[0])
            name = Path(path).name
            tail = (f" From {name} ({kind.upper()}, {GAME}), palette {palette_path}"
                    + (f", colour shift {Path(colormap).name} table {colormap_index}" if colormap else "") + "."
                    + "".join(f" WARNING: {w}" for w in sprite.warnings))
            again = "" if scale == 1 else " (decode at scale 1 for that)"

            if frame is not None:
                if not 0 <= frame < per_dir:
                    return f"The sprite has frames 0 to {per_dir - 1} per direction; there's no frame {frame}."
                f = rows[0][frame]
                target = _out_path(out, overwrite, [path])
                image = sprites_png.scaled(sprites_png.render_frame(f, colours, shift), scale)
                target.write_bytes(sprites_png.png_bytes(image))
                return (f"Wrote {target}: direction {wanted[0]} frame {frame}, {f.width}x{f.height} px"
                        f"{f' shown at {scale}x' if scale > 1 else ''}. To encode it back{again}: offsets=[[{f.offset_x}, "
                        f"{f.offset_y}]].{tail}")

            if sheet:
                target = _out_path(out, overwrite, [path])
                made = sprites_png.render_sheet(rows, colours, shift, scale)
                target.write_bytes(sprites_png.png_bytes(made.image))
                which = f"direction {wanted[0]}" if len(wanted) == 1 and count > 1 else f"{len(wanted)} direction(s)"
                return (f"Wrote {target}: {made.image.width}x{made.image.height} px, a sheet of {which} (rows) x {per_dir} "
                        f"frame(s) (columns), cells {made.cell_width}x{made.cell_height} px"
                        f"{f' shown at {scale}x' if scale > 1 else ''}. To encode it back{again}: directions={made.rows}, "
                        f"frames_per_direction={made.columns}, offsets=[[{made.offset_x}, {made.offset_y}]].{tail}")

            if len(rows) * per_dir > MAX_FILES_OUT:
                return f"That would be {len(rows) * per_dir} files; ask for one direction or a sheet."
            base = Path(out).expanduser()
            stem = base.with_suffix("") if base.suffix.lower() == ".png" else base
            targets = [[_out_path(f"{stem}_d{d:02d}_f{n:03d}.png", overwrite, [path]) for n in range(per_dir)] for d in wanted]
            pairs = []
            for row, files in zip(rows, targets):
                for f, target in zip(row, files):
                    target.write_bytes(sprites_png.png_bytes(sprites_png.scaled(sprites_png.render_frame(f, colours, shift), scale)))
                    pairs.append(f"[{f.offset_x}, {f.offset_y}]")
            offsets = pairs[0] if len(set(pairs)) == 1 else ", ".join(pairs)
            return (f"Wrote {len(pairs)} PNG files, {targets[0][0].name} to {targets[-1][-1].name} in {targets[0][0].parent}: "
                    f"{len(rows)} direction(s) x {per_dir} frame(s), each frame at its own size. To encode them back{again}: "
                    f"directions={len(rows)}, offsets=[{offsets}].{tail}")
        except Exception as e:
            return f"Couldn't convert the sprite: {e}"

    @_doc
    def png_to_dc6(pngs_or_sheet: list[str], out: str, palette: str, directions: int = 1,
                   offsets: list[list[int]] | None = None, frames_per_direction: int | None = None,
                   allow_large: bool = False, palette_dir: str | None = None, overwrite: bool = False) -> str:
        """Encode PNG pictures on this machine as a Legacy Diablo II DC6 sprite (interface art, inventory items,
        cursors...). Pixels with alpha below 128 become transparent (palette index 0); every other pixel takes the
        palette entry of its exact colour, or the nearest one by RGB distance (no dithering), and the reply says how
        many weren't exact.
        pngs_or_sheet: the frames' PNG paths in order (all of direction 0, then direction 1...), each becoming a
        frame of its own size; or a single sheet, cut into `directions` rows of `frames_per_direction` columns of
        equal cells. One path without frames_per_direction is a single frame.
        out: the .dc6 to write. palette, palette_dir: as for sprite_to_png (a pal.dat path, or an act name under a
        palette folder); use the palette the game shows that art with.
        directions: how many directions (default 1). offsets: [[x, y]] for every frame or one pair per frame: the
        frames' offset fields (the left edge is drawn at origin x + offset x, the bottom row at origin y + offset y).
        Default 0,0, which is what inventory and panel art has.
        allow_large: a frame wider or taller than 256 px is refused, because the game's sprite cache refuses such
        frames; nothing is split for you. Split large art into tiles of at most 256x256 as separate frames (the
        game's panels are built that way), or pass allow_large=True to write the file regardless.
        overwrite: replace `out` if it exists. Inventory art is 28 px per grid square, in the game's own files.
        Needs Pillow (the images extra)."""
        if not sprites_png.available():
            return sprites_png.MISSING
        try:
            colours, palette_path = _palette(palette, palette_dir)
            target = _out_path(out, overwrite, pngs_or_sheet)
            dirs, stats, source = _frames_from_pngs(pngs_or_sheet, colours, directions, frames_per_direction, offsets)
            data = sprites.encode_dc6(dirs, allow_large=allow_large)
            check = sprites.decode_dc6(data)
            if check.directions != dirs:
                return "The encoded DC6 didn't decode back to the same frames, so nothing was written. That's a bug in the encoder: please report it."
            target.write_bytes(data)
            return (f"Wrote {target}: DC6, {len(data):,} bytes, {len(dirs)} direction(s) x {len(dirs[0])} frame(s) from "
                    f"{source}; {_frames_summary(check.frames())}. {_match_text(stats)} Palette {palette_path}. {NOTE}"
                    + "".join(f" WARNING: {w}" for w in check.warnings))
        except Exception as e:
            return f"Couldn't encode the DC6: {e}"

    @_doc
    def png_to_dcc(pngs_or_sheet: list[str], out: str, palette: str, directions: int = 1,
                   offsets: list[list[int]] | None = None, frames_per_direction: int | None = None, trim: bool = True,
                   reduce_colours: bool = False, palette_dir: str | None = None, overwrite: bool = False) -> str:
        """Encode PNG pictures on this machine as a Legacy Diablo II DCC sprite (the compressed format of character,
        monster, missile and object animations). The result is decoded again before it's written and must match
        pixel for pixel; files made this way have NOT been confirmed in the game itself, so test in game, and keep
        the DC6 route (png_to_dc6) in mind where the game accepts either.
        pngs_or_sheet, out, palette, palette_dir, directions, frames_per_direction, offsets, overwrite: as for
        png_to_dc6; colours are matched to the palette the same way. For a sheet written by sprite_to_png, pass the
        directions, frames_per_direction and offsets its reply gave.
        trim: cut each frame down to its opaque pixels and move its offsets to match (default; a DCC stores a box per
        frame, and sheet cells are mostly empty).
        reduce_colours: a DCC stores pixels in cells of about 4x4, each holding at most 4 colours counting
        transparency. Art decoded from a DCC already fits. Other art usually doesn't: it's refused, with the number of
        cells over the limit, unless reduce_colours=True, which redraws the least-used colours of those cells as
        their nearest neighbours in the cell (lossy, and it shows on detailed art).
        Every direction needs the same number of frames, and a COF with the same counts. Needs Pillow (the images
        extra)."""
        if not sprites_png.available():
            return sprites_png.MISSING
        if sprites_dcc is None:
            return NO_DCC
        try:
            colours, palette_path = _palette(palette, palette_dir)
            target = _out_path(out, overwrite, pngs_or_sheet)
            dirs, stats, source = _frames_from_pngs(pngs_or_sheet, colours, directions, frames_per_direction, offsets)
            if trim:
                dirs = [[sprites_png.trimmed(f) for f in frames] for frames in dirs]
            crowded = [(d, *c) for d, frames in enumerate(dirs) for c in sprites_dcc.crowded_cells(frames)]
            changed = 0
            if crowded and not reduce_colours:
                d, n, x, y, count = crowded[0]
                cells = sum(len(layout) for frames in dirs for layout in sprites_dcc.cell_layout(frames)[1])
                return (f"Not encoded: {len(crowded):,} of {cells:,} cells have more than 4 colours counting transparency, "
                        f"which a DCC cell can't hold (the first: direction {d}, frame {n}, at {x},{y} with {count}). "
                        "Pass reduce_colours=True to merge the extra colours in those cells (lossy), simplify the art, "
                        "or write a DC6 instead.")
            if crowded:
                changed = sum(sprites_dcc.reduce_cell_colours(frames, colours) for frames in dirs)
            data = sprites_dcc.encode_dcc(dirs)
            check = sprites_dcc.decode_dcc(data)
            if check.directions != dirs:
                return "The encoded DCC didn't decode back to the same frames, so nothing was written. That's a bug in the encoder: please report it."
            target.write_bytes(data)
            reduced = (f" {len(crowded):,} cells had too many colours: {changed:,} pixels were redrawn in a neighbouring colour."
                       if crowded else "")
            return (f"Wrote {target}: DCC, {len(data):,} bytes, {len(dirs)} direction(s) x {len(dirs[0])} frame(s) from "
                    f"{source}; {_frames_summary(check.frames())}. {_match_text(stats)}{reduced} Decoding the file again gives "
                    f"the same pixels; it hasn't been tried in the game. Palette {palette_path}. {NOTE}")
        except Exception as e:
            return f"Couldn't encode the DCC: {e}"

    if sprites_dcc is None:
        for f in (sprite_info, sprite_to_png):
            f.__doc__ += "\n    This build has no DCC support: DC6 and COF files only, and there is no png_to_dcc."
        return [sprite_info, sprite_to_png, png_to_dc6]
    return [sprite_info, sprite_to_png, png_to_dc6, png_to_dcc]
