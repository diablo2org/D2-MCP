**Sprites: DCC** (the compressed animation format of characters, monsters, missiles and objects; Legacy Diablo II)

This part is one module, `d2mcp/sprites_dcc.py`, with its tests in `tests/test_sprites_dcc.py`. Nothing else in the package needs it: without the module the rest of the sprites group ([sprites.md](sprites.md)) works unchanged, `sprite_info` and `sprite_to_png` answer "DCC support isn't included in this build" for a `.dcc` file, and `png_to_dcc` isn't registered.

With it:

- `sprite_info` and `sprite_to_png` also take `.dcc` files: directions, frames, every frame's size and offsets, each direction's box; frame counts checked against a COF; PNG sheets and frames as for DC6.
- `png_to_dcc`: encode PNG frames or a sheet as a DCC. Experimental: see the limits.

**What it needs.** The same as the rest of the group: Pillow for the converters, and a palette.

**Python API.**

```python
from d2mcp import sprites_dcc

info = sprites_dcc.parse_dcc(data)             # headers only
sprite = sprites_dcc.decode_dcc(data)          # the same Sprite and Frame objects as sprites.decode_dc6
dcc = sprites_dcc.encode_dcc(sprite.directions)
```

**Limits.**

- `png_to_dcc`: a DCC cell (about 4x4 px) holds 4 colours counting transparency. Art that came out of a DCC fits and encodes exactly; other art needs `reduce_colours=True`, which is lossy and simple (it merges each crowded cell's least-used colours into their neighbours). The encoder doesn't use the format's raw-pixel streams, so its files are somewhat larger than the game's. Every file is decoded again and compared before it's written, but DCCs made this way have not been confirmed in the game: test in game.
- Frames stored bottom-up are not decoded (none were met in the game's files that were tried); optional frame bytes are skipped.
- A frame's box follows the format's description: the left edge at origin x + offset x, the bottom row at origin y + offset y.
