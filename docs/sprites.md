**Sprites** (DC6, DCC and COF files on your own disk; Legacy Diablo II, not Resurrected's `.sprite`)

- `sprite_info`: what a DC6, DCC or COF holds: directions, frames, every frame's size and offsets, bounds; a COF's layers, speed, triggers and draw order; warnings (DC6 frames over 256 px, unusual termination bytes, damaged data, frame counts that disagree with a COF).
- `sprite_to_png`: decode a DC6 or DCC to PNG with transparency: one frame, a sheet of one direction or of all of them, or a file per frame; optionally through a colour-shift table (item and monster tints).
- `png_to_dc6`: encode PNG frames or a sheet as a DC6, matching colours to the nearest palette entries; refuses frames over 256 px unless told otherwise.
- `png_to_dcc`: encode PNG frames or a sheet as a DCC. Experimental: see the limits.

**What it needs.** No data to set up: the tools read and write files at paths you give them, on the machine the server runs on. They are a group of their own (`d2mcp.tools_sprites.tools()`), so a hosted server can leave them out.

- `sprite_info` needs nothing else. The other three need Pillow: `pip install "d2mcp[images]"`. Without it they answer with that instruction.
- A palette. Sprite files hold palette indices, not colours, so the converters take `palette`: the path of a `pal.dat` (256 blue-green-red triples; the game's are `data\global\palette\<ACT1...>\pal.dat` inside its MPQs, which you extract yourself), or of a folder holding one, or an act folder's name such as `act1` together with `palette_dir`, the folder holding the act folders. A folder named `palette` in the data folder is searched too.
- Colour-shift tables, if you want tints: any `.dat` made of 256-byte tables (`data\global\items\palette\*.dat`, a monster's `palshift.dat`, `RandTransforms.dat`), given as `colormap` with `colormap_index`.

**Python API.** The same code works on bytes, for callers that get files from somewhere else (an archive, say):

```python
from d2mcp import sprites, sprites_dcc, sprites_png

sprite = sprites.decode_dc6(data)              # or sprites_dcc.decode_dcc(data); sprites.parse_cof(data)
palette = sprites.parse_palette(pal_dat)
png = sprites_png.png_bytes(sprites_png.render_sheet(sprite.directions, palette).image)
pixels, stats = sprites_png.match_palette(sprites_png.open_image(png), palette)
dc6 = sprites.encode_dc6(sprite.directions)    # or sprites_dcc.encode_dcc(...)
```

**Limits.**

- A sheet's cells are all the size of the box that holds every frame, with each frame placed by its offsets. Encoding a sheet to DC6 makes every frame a whole cell; to keep frames of different sizes, write a file per frame (`sheet=False`) and pass the offsets the reply lists.
- Colours are matched by plain RGB distance with no dithering; partial alpha becomes on or off at 128. Where a palette holds the same colour twice the lower index is used.
- `png_to_dc6` writes rows the way the game's own files have them; the output of a decode and re-encode is byte for byte the original for most of the game's files that were tried.
- `png_to_dcc`: a DCC cell (about 4x4 px) holds 4 colours counting transparency. Art that came out of a DCC fits and encodes exactly; other art needs `reduce_colours=True`, which is lossy and simple (it merges each crowded cell's least-used colours into their neighbours). The encoder doesn't use the format's raw-pixel streams, so its files are somewhat larger than the game's. Every file is decoded again and compared before it's written, but DCCs made this way have not been confirmed in the game: test in game.
- DCC frames stored bottom-up are not decoded (none were met in the game's files that were tried); optional frame bytes are skipped.
- The offsets are reported as stored. The box shown for a frame follows the DCC convention (left edge at origin x + offset x, bottom row at origin y + offset y), also for DC6.
- No MPQ reading here: extract files first. No DT1 (tiles), no D2R `.sprite`, no animdata.d2.
