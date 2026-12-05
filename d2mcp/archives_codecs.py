"""
Codecs of the MPQ archive format as Diablo II uses it (format version 1), in pure Python:

- explode / implode      PKWARE Data Compression Library ("imploded" files and multi-compression bit 0x08)
- huffman_decompress /   the format's adaptive Huffman coding (bit 0x01), used on wave data
  huffman_compress
- adpcm_decompress /     its ADPCM wave coding, mono (bit 0x40) and stereo (bit 0x80)
  adpcm_compress
- decompress             a multi-compressed sector: the leading mask byte says which of the above, zlib (0x02)
                         and bzip2 (0x10) were applied

The encoders exist so archives can be written and the decoders tested; they favour simplicity over ratio.

Credits and licences
--------------------
The adaptive Huffman coder and the ADPCM decoder are ports to Python of the algorithms in StormLib
(https://github.com/ladislav-zezula/StormLib, huff.cpp and adpcm.cpp), and the nine Huffman starting-weight tables
are StormLib's. That code carries this notice:

    Copyright (c) 1999-2013 Ladislav Zezula

    Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated
    documentation files (the "Software"), to deal in the Software without restriction, including without limitation
    the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and
    to permit persons to whom the Software is furnished to do so, subject to the following conditions:

    The above copyright notice and this permission notice shall be included in all copies or substantial portions
    of the Software.

    THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO
    THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
    AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF
    CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS
    IN THE SOFTWARE.

The PKWARE DCL code-length tables (_LIT_LENGTHS, _LEN_LENGTHS, _DIST_LENGTHS, in blast's run-length packing) and the
length base and extra-bit tables are taken from blast.c in zlib's contrib/blast; the decoder and encoder around them
are written here and are not blast's code (altered from the original, as its licence asks). blast carries this
notice:

    Copyright (C) 2003, 2012, 2013 Mark Adler
    version 1.3, 24 Aug 2013

    This software is provided 'as-is', without any express or implied warranty.  In no event will the author be
    held liable for any damages arising from the use of this software.

    Permission is granted to anyone to use this software for any purpose, including commercial applications, and to
    alter it and redistribute it freely, subject to the following restrictions:

    1. The origin of this software must not be misrepresented; you must not claim that you wrote the original
       software. If you use this software in a product, an acknowledgment in the product documentation would be
       appreciated but is not required.
    2. Altered source versions must be plainly marked as such, and must not be misrepresented as being the original
       software.
    3. This notice may not be removed or altered from any source distribution.

    Mark Adler    madler@alumni.caltech.edu

The ADPCM step sizes (_STEP_SIZE) are the standard IMA ADPCM table; the 32-entry step-change table (_STEP_CHANGE)
is StormLib's.
"""

from __future__ import annotations

import bz2
import struct
import zlib

MASK_HUFFMAN = 0x01
MASK_ZLIB = 0x02
MASK_PKWARE = 0x08
MASK_BZIP2 = 0x10
MASK_ADPCM_MONO = 0x40
MASK_ADPCM_STEREO = 0x80
SUPPORTED_MASK = MASK_HUFFMAN | MASK_ZLIB | MASK_PKWARE | MASK_BZIP2 | MASK_ADPCM_MONO | MASK_ADPCM_STEREO
MASK_NAMES = {MASK_HUFFMAN: "huffman", MASK_ZLIB: "zlib", MASK_PKWARE: "pkware", MASK_BZIP2: "bzip2",
              MASK_ADPCM_MONO: "adpcm-mono", MASK_ADPCM_STEREO: "adpcm-stereo", 0x20: "sparse", 0x12: "lzma"}


class CodecError(ValueError):
    """Compressed data that can't be decoded."""


def mask_names(mask: int) -> str:
    if mask == 0x12:
        return "lzma"
    return "+".join(name for bit, name in MASK_NAMES.items() if bit != 0x12 and mask & bit) or "none"


# ----------------------------------------------------------------------
# PKWARE DCL
# ----------------------------------------------------------------------

# Code lengths, run-length packed: each byte is (repeat - 1) << 4 | length.
_LIT_LENGTHS = (11, 124, 8, 7, 28, 7, 188, 13, 76, 4, 10, 8, 12, 10, 12, 10, 8, 23, 8, 9, 7, 6, 7, 8, 7, 6, 55, 8, 23,
                24, 12, 11, 7, 9, 11, 12, 6, 7, 22, 5, 7, 24, 6, 11, 9, 6, 7, 22, 7, 11, 38, 7, 9, 8, 25, 11, 8, 11, 9,
                12, 8, 12, 5, 38, 5, 38, 5, 11, 7, 5, 6, 21, 6, 10, 53, 8, 7, 24, 10, 27, 44, 253, 253, 253, 252, 252,
                252, 13, 12, 45, 12, 45, 12, 61, 12, 45, 44, 173)
_LEN_LENGTHS = (2, 35, 36, 53, 38, 23)
_DIST_LENGTHS = (2, 20, 53, 230, 247, 151, 248)
_LEN_BASE = (3, 2, 4, 5, 6, 7, 8, 9, 10, 12, 16, 24, 40, 72, 136, 264)
_LEN_EXTRA = (0, 0, 0, 0, 0, 0, 0, 0, 1, 2, 3, 4, 5, 6, 7, 8)
_END_LENGTH = 519


def _code_table(packed) -> tuple[list[tuple[int, int]], list[tuple[int, int]], int]:
    """(encode, decode, max length) for one code. encode[symbol] is (bits, length) with the bits in stream order,
    first bit lowest; decode[next max-length bits of the stream] is (symbol, length)."""
    lengths = []
    for b in packed:
        lengths += [b & 15] * ((b >> 4) + 1)
    longest = max(lengths)
    encode = [(0, 0)] * len(lengths)
    decode = [(0, 0)] * (1 << longest)
    code = 0
    for length in range(1, longest + 1):
        for symbol, l in enumerate(lengths):
            if l != length:
                continue
            # The stream carries the canonical code inverted, most significant bit first.
            bits = 0
            for i in range(length):
                if not (code >> (length - 1 - i)) & 1:
                    bits |= 1 << i
            encode[symbol] = (bits, length)
            for high in range(1 << (longest - length)):
                decode[bits | (high << length)] = (symbol, length)
            code += 1
        code <<= 1
    return encode, decode, longest


_LIT_ENC, _LIT_DEC, _LIT_MAX = _code_table(_LIT_LENGTHS)
_LEN_ENC, _LEN_DEC, _LEN_MAX = _code_table(_LEN_LENGTHS)
_DIST_ENC, _DIST_DEC, _DIST_MAX = _code_table(_DIST_LENGTHS)


def explode(src: bytes) -> bytes:
    """Decompress a PKWARE DCL stream (binary or text literals, dictionary of 1, 2 or 4 KiB)."""
    if len(src) < 3:
        raise CodecError("PKWARE stream too short")
    coded_literals, dict_bits = src[0], src[1]
    if coded_literals not in (0, 1) or dict_bits not in (4, 5, 6):
        raise CodecError(f"not a PKWARE stream (header {src[0]:#04x} {src[1]:#04x})")
    dict_mask = (1 << dict_bits) - 1
    lit_mask, len_mask, dist_mask = (1 << _LIT_MAX) - 1, (1 << _LEN_MAX) - 1, (1 << _DIST_MAX) - 1
    out = bytearray()
    pos, bits, count = 2, 0, 0
    while True:
        if count < 48:
            chunk = src[pos:pos + 8]
            bits |= int.from_bytes(chunk, "little") << count
            count += len(chunk) * 8
            pos += len(chunk)
        if bits & 1:
            symbol, n = _LEN_DEC[(bits >> 1) & len_mask]
            bits >>= n + 1
            count -= n + 1
            extra = _LEN_EXTRA[symbol]
            length = _LEN_BASE[symbol] + (bits & ((1 << extra) - 1))
            bits >>= extra
            count -= extra
            if length == _END_LENGTH:
                if count < 0:
                    raise CodecError("PKWARE stream is cut short")
                return bytes(out)
            symbol, n = _DIST_DEC[bits & dist_mask]
            bits >>= n
            count -= n
            if length == 2:
                distance = (symbol << 2) + (bits & 3) + 1
                bits >>= 2
                count -= 2
            else:
                distance = (symbol << dict_bits) + (bits & dict_mask) + 1
                bits >>= dict_bits
                count -= dict_bits
            if count < 0:
                raise CodecError("PKWARE stream is cut short")
            start = len(out) - distance
            if start < 0:
                raise CodecError("PKWARE stream points before its start")
            if distance >= length:
                out += out[start:start + length]
            else:
                for i in range(length):
                    out.append(out[start + i])
        else:
            if coded_literals:
                symbol, n = _LIT_DEC[(bits >> 1) & lit_mask]
                bits >>= n + 1
                count -= n + 1
            else:
                symbol = (bits >> 1) & 0xFF
                bits >>= 9
                count -= 9
            if count < 0:
                raise CodecError("PKWARE stream is cut short")
            out.append(symbol)


class _BitWriter:
    def __init__(self, head: bytes = b""):
        self.out = bytearray(head)
        self.bits = 0
        self.count = 0

    def put(self, value: int, n: int) -> None:
        self.bits |= value << self.count
        self.count += n
        while self.count >= 8:
            self.out.append(self.bits & 0xFF)
            self.bits >>= 8
            self.count -= 8

    def done(self) -> bytes:
        if self.count:
            self.out.append(self.bits & 0xFF)
        return bytes(self.out)


def implode(data: bytes, coded_literals: bool = False) -> bytes:
    """Compress to a PKWARE DCL stream. A plain greedy matcher: valid output, not the best ratio."""
    dict_bits = 4 if len(data) <= 1024 else 5 if len(data) <= 2048 else 6
    window = 64 << dict_bits
    w = _BitWriter(bytes((1 if coded_literals else 0, dict_bits)))
    put = w.put
    seen: dict[bytes, list[int]] = {}
    i, n = 0, len(data)
    while i < n:
        best_len = best_dist = 0
        key = data[i:i + 3]
        if len(key) == 3:
            for j in reversed(seen.get(key, ())):
                if i - j > window:
                    break
                length = 3
                limit = min(518, n - i)
                while length < limit and data[j + length] == data[i + length]:
                    length += 1
                if length > best_len:
                    best_len, best_dist = length, i - j
                    if length == limit:
                        break
        if best_len >= 3:
            symbol = max(s for s in range(16) if _LEN_BASE[s] <= best_len and s != 1)
            put(1, 1)
            put(*_LEN_ENC[symbol])
            put(best_len - _LEN_BASE[symbol], _LEN_EXTRA[symbol])
            put(*_DIST_ENC[(best_dist - 1) >> dict_bits])
            put((best_dist - 1) & ((1 << dict_bits) - 1), dict_bits)
            step = best_len
        else:
            put(0, 1)
            if coded_literals:
                put(*_LIT_ENC[data[i]])
            else:
                put(data[i], 8)
            step = 1
        for k in range(i, min(i + step, n - 2)):
            chain = seen.setdefault(data[k:k + 3], [])
            chain.append(k)
            if len(chain) > 24:
                del chain[0]
        i += step
    put(1, 1)
    put(*_LEN_ENC[15])
    put(_END_LENGTH - _LEN_BASE[15], 8)
    return w.done()


# ----------------------------------------------------------------------
# Adaptive Huffman
# ----------------------------------------------------------------------

# For each of the nine data types, the starting weight of every byte value. A byte with weight 0 isn't in the
# starting tree; it's added the first time it appears.
_HUFFMAN_WEIGHTS = tuple(bytes.fromhex(h) for h in (
    # sparse
    "0a0000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000"
    "000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000"
    "000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000"
    "000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000"
    "000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000"
    "00000000000000000000000000000002",
    # binary
    "5416160d0c08060506050603040403050e0b141313090b0605040302030202020d070906060403020403030303030202"
    "090604040404030203020202020302040803040709050303030302020203020203020202020202020201010102010202"
    "060a0808060704030404020204020303040307070906040303020102020202020a020203020201010202020603050203"
    "0201010101010101010101020301010102010101010101020404040709080c0201010101010101010101010102010103"
    "040102040501010101010101020101010401010101010201010101010101010102010101010101010301010101010101"
    "0201010101010102020101020202064b",
    # text
    "0000000000000000000327000023000000000000000000000000000000000000ff0101010101010102020101060e1004"
    "060805040403030202030301010201010104020402020201010401010203030203010306040101010101010201020101"
    "0129071612400a0a112501031710262a100123232f100607020901010101010000000000000000000000000000000000"
    "000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000"
    "000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000"
    "00000000000000000000000000000000",
    # general
    "ff0b07050b020202060202010402010309010101030401010201010102010101050101010d0101010101010101010101"
    "020101030101010101010102010101010a04020106030201010101010301010105020304030303020101010201020303"
    "01030101020501010403050103010303020104030a06010101010101010101010202010a020501010207021701050101"
    "0e0101010101010101010101010101010101010101010101010101010101010101010101010101010101010101010101"
    "060201040501010201010101020101010101010101010101010101010101010101010101010101010701010201010101"
    "02010101010101010201010101010111",
    # ADPCM 4-bit
    "fffb989a848563643e3e2222131318170000000000000000000000000000000000000000000000000000000000000000"
    "000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000"
    "000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000"
    "000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000"
    "000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000"
    "00000000000000000000000000000000",
    # ADPCM 6-bit
    "fff19d9e9a9b9a9793938c8e868880827c7c7273696b5f6055564a4b404137372f2f272721211b1c1717131310100d0d"
    "0b0b09090808070706050504040419180000000000000000000000000000000000000000000000000000000000000000"
    "000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000"
    "000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000"
    "000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000"
    "00000000000000000000000000000000",
    # stereo 3-bit
    "c3cbf541ff7bf72100000000000000000000000000000000000000000000000000000000000000000000000000000000"
    "00000000000000000000000000000000bfccf240fd7cf722000000000000000000000000000000000000000000000000"
    "00000000000000000000000000000000000000000000000000000000000000007a460000000000000000000000000000"
    "000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000"
    "000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000"
    "00000000000000000000000000000000",
    # stereo 4-bit
    "c3d9ef3df97ce91efdabf12cfc5bfe170000000000000000000000000000000000000000000000000000000000000000"
    "00000000000000000000000000000000bdd9ec3df57de81dfbaef02cfb5cff1800000000000000000000000000000000"
    "0000000000000000000000000000000000000000000000000000000000000000706c0000000000000000000000000000"
    "000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000"
    "000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000"
    "00000000000000000000000000000000",
    # stereo 5-bit
    "bac5da33e36dd818e594da23df4ad110eeafe42cea5ade15f487e921f643fc1200000000000000000000000000000000"
    "00000000000000000000000000000000b0c7d833e36bd618e795d823db49d011e9b2e22be85cdd15f187e720f744ff13"
    "00000000000000000000000000000000000000000000000000000000000000005f9e0000000000000000000000000000"
    "000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000"
    "000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000"
    "00000000000000000000000000000000",
))
_END, _NEW = 0x100, 0x101


class _HuffmanTree:
    """The coding tree, kept as a list of nodes ordered by falling weight. The two children of a node sit next to
    each other in that list, the heavier first; the root is the first node."""

    def __init__(self, data_type: int):
        if data_type & 0x0F >= len(_HUFFMAN_WEIGHTS):
            raise CodecError(f"unknown Huffman data type {data_type}")
        self.value: list[int] = []
        self.weight: list[int] = []
        self.parent: list[int] = []
        self.child: list[int] = []    # the lighter child, or -1 for a leaf
        self.pos: list[int] = []      # where the node is in `order`
        self.order: list[int] = []
        self.leaf: dict[int, int] = {}
        heaviest = 0
        for value, weight in enumerate(_HUFFMAN_WEIGHTS[data_type & 0x0F]):
            if weight:
                self.leaf[value] = node = self._new(value, weight)
                heaviest = self._place(node, heaviest)
        for value in (_END, _NEW):
            self.leaf[value] = node = self._new(value, 1)
            self.order.append(node)
        # Pair the nodes up from the light end; each parent goes in by its weight and is paired in turn.
        low = len(self.order) - 1
        while low >= 1:
            a, b = self.order[low], self.order[low - 1]
            node = self._new(0, self.weight[a] + self.weight[b])
            self.parent[a] = self.parent[b] = node
            self.child[node] = a
            before = len(self.order)
            heaviest = self._place(node, heaviest)
            low -= 1                    # the parent went in at or before the heavier child, which moved one down
            assert len(self.order) == before + 1
        for i, node in enumerate(self.order):
            self.pos[node] = i

    def _new(self, value: int, weight: int) -> int:
        self.value.append(value)
        self.weight.append(weight)
        self.parent.append(-1)
        self.child.append(-1)
        self.pos.append(-1)
        return len(self.value) - 1

    def _place(self, node: int, heaviest: int) -> int:
        """Put a new node in the list: first if nothing is heavier, else after the last node at least as heavy."""
        w = self.weight[node]
        if w >= heaviest:
            self.order.insert(0, node)
            return w
        i = len(self.order) - 1
        while i >= 0 and self.weight[self.order[i]] < w:
            i -= 1
        self.order.insert(i + 1, node)
        return heaviest

    def add(self, value: int) -> None:
        """Split the last (lightest) leaf into itself and a new leaf for `value`."""
        last = self.order[-1]
        twin = self._new(self.value[last], self.weight[last])
        self.parent[twin] = last
        self.leaf[self.value[last]] = twin
        self.pos[twin] = len(self.order)
        self.order.append(twin)
        new = self._new(value, 0)
        self.parent[new] = last
        self.child[last] = new
        self.leaf[value] = new
        self.pos[new] = len(self.order)
        self.order.append(new)
        self.bump(new)

    def bump(self, node: int) -> None:
        """Add one to the weight of a node and of each node above it, keeping the list in order by swapping a node
        that has outgrown its place with the first node of its old weight."""
        weight, order, pos, parent, child = self.weight, self.order, self.pos, self.parent, self.child
        while node != -1:
            weight[node] += 1
            w = weight[node]
            i = pos[node] - 1
            while i >= 0 and weight[order[i]] < w:
                i -= 1
            other = order[i + 1]
            if other != node:
                a, b = pos[node], pos[other]
                order[a], order[b] = other, node
                pos[node], pos[other] = b, a
                p_node, p_other = parent[node], parent[other]
                other_was_low = child[p_other] == other
                if child[p_node] == node:
                    child[p_node] = other
                if other_was_low:
                    child[p_other] = node
                parent[node], parent[other] = p_other, p_node
            node = parent[node]


def huffman_decompress(src: bytes, limit: int | None = None) -> bytes:
    """Decode the format's adaptive Huffman coding. limit: stop once this many bytes are out."""
    if not src:
        raise CodecError("empty Huffman stream")
    tree = _HuffmanTree(src[0])
    adapt = src[0] == 0
    child, order, pos, value = tree.child, tree.order, tree.pos, tree.value
    bits = int.from_bytes(src[1:], "little")
    total = (len(src) - 1) * 8
    at = 0
    out = bytearray()
    while True:
        node = order[0]
        while child[node] != -1:
            if at >= total:
                raise CodecError("Huffman stream is cut short")
            low = child[node]
            node = order[pos[low] - 1] if (bits >> at) & 1 else low
            at += 1
        v = value[node]
        if v == _END:
            break
        if v == _NEW:
            if at + 8 > total:
                raise CodecError("Huffman stream is cut short")
            v = (bits >> at) & 0xFF
            at += 8
            tree.add(v)
            if not adapt:
                tree.bump(tree.leaf[v])
        if limit is not None and len(out) >= limit:
            break
        out.append(v)
        if adapt:
            tree.bump(tree.leaf[v])
    return bytes(out)


def huffman_compress(data: bytes, data_type: int = 0) -> bytes:
    """Encode with the format's adaptive Huffman coding, starting from the weight table of data_type (0 to 8)."""
    tree = _HuffmanTree(data_type)
    adapt = data_type == 0
    w = _BitWriter(bytes((data_type,)))

    def emit(node: int) -> None:
        path, n = 0, 0
        while tree.parent[node] != -1:
            up = tree.parent[node]
            path = (path << 1) | (tree.child[up] != node)
            n += 1
            node = up
        w.put(path, n)

    for v in data:
        if v not in tree.leaf:
            emit(tree.leaf[_NEW])
            w.put(v, 8)
            tree.add(v)
            tree.bump(tree.leaf[v])
            if adapt:
                continue
        else:
            emit(tree.leaf[v])
        if adapt:
            tree.bump(tree.leaf[v])
    emit(tree.leaf[_END])
    return w.done()


# ----------------------------------------------------------------------
# ADPCM
# ----------------------------------------------------------------------

_STEP_CHANGE = (-1, 0, -1, 4, -1, 2, -1, 6, -1, 1, -1, 5, -1, 3, -1, 7,
                -1, 1, -1, 5, -1, 3, -1, 7, -1, 2, -1, 4, -1, 6, -1, 8)
_STEP_SIZE = (7, 8, 9, 10, 11, 12, 13, 14, 16, 17, 19, 21, 23, 25, 28, 31, 34, 37, 41, 45, 50, 55, 60, 66, 73, 80, 88,
              97, 107, 118, 130, 143, 157, 173, 190, 209, 230, 253, 279, 307, 337, 371, 408, 449, 494, 544, 598, 658,
              724, 796, 876, 963, 1060, 1166, 1282, 1411, 1552, 1707, 1878, 2066, 2272, 2499, 2749, 3024, 3327, 3660,
              4026, 4428, 4871, 5358, 5894, 6484, 7132, 7845, 8630, 9493, 10442, 11487, 12635, 13899, 15289, 16818,
              18500, 20350, 22385, 24623, 27086, 29794, 32767)
_FIRST_STEP = 0x2C


def _adpcm_step(sample: int, code: int, step: int, shift: int) -> int:
    diff = step >> shift
    for bit in range(6):
        if code & (1 << bit):
            diff += step >> bit
    if code & 0x40:
        return max(sample - diff, -32768)
    return min(sample + diff, 32767)


def adpcm_decompress(src: bytes, channels: int, limit: int | None = None) -> bytes:
    """Decode ADPCM wave data to 16-bit little-endian samples (interleaved when stereo). limit: output bytes."""
    if len(src) < 2 + 2 * channels:
        raise CodecError("ADPCM stream too short")
    shift = src[1]
    samples = list(struct.unpack_from(f"<{channels}h", src, 2))
    steps = [_FIRST_STEP] * channels
    out = list(samples)
    max_samples = None if limit is None else limit // 2
    channel = channels - 1
    for code in memoryview(src)[2 + 2 * channels:]:
        if max_samples is not None and len(out) >= max_samples:
            break
        channel = (channel + 1) % channels
        if code == 0x80:            # repeat the last sample
            if steps[channel]:
                steps[channel] -= 1
            out.append(samples[channel])
        elif code == 0x81:          # a jump in step size; the next code is for the same channel
            steps[channel] = min(steps[channel] + 8, 0x58)
            channel = (channel + 1) % channels
        else:
            index = steps[channel]
            samples[channel] = _adpcm_step(samples[channel], code, _STEP_SIZE[index], shift)
            out.append(samples[channel])
            steps[channel] = min(max(index + _STEP_CHANGE[code & 0x1F], 0), 0x58)
    return struct.pack(f"<{len(out)}h", *out)


def adpcm_compress(pcm: bytes, channels: int, shift: int = 4) -> bytes:
    """Encode 16-bit little-endian samples as ADPCM (lossy). Uses no repeat or step-jump codes."""
    count = len(pcm) // 2
    data = struct.unpack(f"<{count}h", pcm[:count * 2])
    if count < channels:
        raise CodecError("ADPCM needs one sample per channel")
    out = bytearray((0, shift))
    out += struct.pack(f"<{channels}h", *data[:channels])
    samples = list(data[:channels])
    steps = [_FIRST_STEP] * channels
    for i in range(channels, count):
        channel = i % channels
        index = steps[channel]
        step = _STEP_SIZE[index]
        diff = data[i] - samples[channel]
        code = 0x40 if diff < 0 else 0
        rest = abs(diff) - (step >> shift)
        for bit in range(6):
            if rest >= step >> bit:
                code |= 1 << bit
                rest -= step >> bit
        samples[channel] = _adpcm_step(samples[channel], code, step, shift)
        steps[channel] = min(max(index + _STEP_CHANGE[code & 0x1F], 0), 0x58)
        out.append(code)
    return bytes(out)


# ----------------------------------------------------------------------
# Multi-compression
# ----------------------------------------------------------------------


def decompress(data: bytes, size: int) -> bytes:
    """Undo a multi-compressed sector: data[0] is the mask of methods, size the length it unpacks to."""
    if not data:
        raise CodecError("empty compressed sector")
    mask, data = data[0], data[1:]
    if mask & ~SUPPORTED_MASK or mask == 0x12:
        raise CodecError(f"compression {mask:#04x} ({mask_names(mask)}) isn't supported")
    try:
        if mask & MASK_BZIP2:
            data = bz2.decompress(data)
        if mask & MASK_PKWARE:
            data = explode(data)
        if mask & MASK_ZLIB:
            data = zlib.decompress(data)
        if mask & MASK_HUFFMAN:
            data = huffman_decompress(data, None if mask & (MASK_ADPCM_MONO | MASK_ADPCM_STEREO) else size)
        if mask & MASK_ADPCM_STEREO:
            data = adpcm_decompress(data, 2, size)
        if mask & MASK_ADPCM_MONO:
            data = adpcm_decompress(data, 1, size)
    except CodecError:
        raise
    except (OSError, ValueError, zlib.error, IndexError, struct.error) as e:
        raise CodecError(f"compression {mask:#04x} ({mask_names(mask)}): {e}") from None
    return data


def compress(data: bytes, mask: int) -> bytes:
    """Multi-compress with the methods in mask (zlib, bzip2, pkware, huffman), mask byte first. Wave data isn't
    encoded here: use adpcm_compress, then this with huffman, and set the ADPCM bit yourself."""
    if mask & ~(MASK_HUFFMAN | MASK_ZLIB | MASK_PKWARE | MASK_BZIP2):
        raise CodecError(f"can't compress with {mask:#04x}")
    if mask & MASK_HUFFMAN:
        data = huffman_compress(data)
    if mask & MASK_ZLIB:
        data = zlib.compress(data, 9)
    if mask & MASK_PKWARE:
        data = implode(data)
    if mask & MASK_BZIP2:
        data = bz2.compress(data)
    return bytes((mask,)) + data
