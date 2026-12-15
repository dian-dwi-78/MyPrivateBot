"""Minimal pure-Python ISO/IEC 18004 QR Code SVG generator (Versions 1-6, Byte mode, ECC-L)."""

from html import escape
from typing import List, Optional, Tuple

# (capacity_bytes, total_data_cw, ec_cw_per_block, num_blocks, align_coords)
_VERSION_SPECS = {
    1: (17, 19, 7, 1, []),
    2: (32, 34, 10, 1, [6, 18]),
    3: (53, 55, 15, 1, [6, 22]),
    4: (78, 80, 20, 1, [6, 26]),
    5: (106, 108, 26, 1, [6, 30]),
    6: (134, 136, 18, 2, [6, 34]),
}

_GF_EXP = [0] * 512
_GF_LOG = [0] * 256
_x = 1
for _i in range(255):
    _GF_EXP[_i] = _x
    _GF_LOG[_x] = _i
    _x <<= 1
    if _x & 0x100:
        _x ^= 0x11D
for _i in range(255, 512):
    _GF_EXP[_i] = _GF_EXP[_i - 255]


def _gf_mul(a: int, b: int) -> int:
    if a == 0 or b == 0:
        return 0
    return _GF_EXP[_GF_LOG[a] + _GF_LOG[b]]


def _rs_generator(degree: int) -> List[int]:
    poly = [1]
    for i in range(degree):
        factor = [1, _GF_EXP[i]]
        nxt = [0] * (len(poly) + 1)
        for j, p in enumerate(poly):
            for k, f in enumerate(factor):
                nxt[j + k] ^= _gf_mul(p, f)
        poly = nxt
    return poly


def _rs_remainder(data: List[int], ec_len: int) -> List[int]:
    gen = _rs_generator(ec_len)
    res = list(data) + [0] * ec_len
    for i in range(len(data)):
        coef = res[i]
        if coef != 0:
            for j in range(1, len(gen)):
                res[i + j] ^= _gf_mul(gen[j], coef)
    return res[len(data):]


def _encode_data(payload_bytes: bytes, ver: int) -> List[int]:
    _, total_data, ec_per_blk, num_blocks, _ = _VERSION_SPECS[ver]
    bits: List[int] = []

    def push(val: int, width: int) -> None:
        for shift in range(width - 1, -1, -1):
            bits.append((val >> shift) & 1)

    push(0b0100, 4)  # Byte mode
    push(len(payload_bytes), 8)  # Ver 1-9 byte count is 8 bits
    for b in payload_bytes:
        push(b, 8)

    max_bits = total_data * 8
    rem_term = min(4, max_bits - len(bits))
    push(0, rem_term)
    if len(bits) % 8 != 0:
        push(0, 8 - (len(bits) % 8))

    cw: List[int] = []
    for i in range(0, len(bits), 8):
        byte_val = 0
        for b in bits[i : i + 8]:
            byte_val = (byte_val << 1) | b
        cw.append(byte_val)

    pad_cycle = (0xEC, 0x11)
    idx = 0
    while len(cw) < total_data:
        cw.append(pad_cycle[idx % 2])
        idx += 1

    blk_size = total_data // num_blocks
    data_blocks = [cw[i * blk_size : (i + 1) * blk_size] for i in range(num_blocks)]
    ec_blocks = [_rs_remainder(blk, ec_per_blk) for blk in data_blocks]

    interleaved: List[int] = []
    for i in range(blk_size):
        for blk in data_blocks:
            interleaved.append(blk[i])
    for i in range(ec_per_blk):
        for ec in ec_blocks:
            interleaved.append(ec[i])
    return interleaved


def _draw_finder(mat: List[List[Optional[bool]]], reserved: List[List[bool]], r0: int, c0: int) -> None:
    size = len(mat)
    for dr in range(-1, 8):
        for dc in range(-1, 8):
            r, c = r0 + dr, c0 + dc
            if 0 <= r < size and 0 <= c < size:
                if dr in (-1, 7) or dc in (-1, 7):
                    val = False
                elif dr in (0, 6) or dc in (0, 6) or (2 <= dr <= 4 and 2 <= dc <= 4):
                    val = True
                else:
                    val = False
                mat[r][c] = val
                reserved[r][c] = True


def _draw_align(mat: List[List[Optional[bool]]], reserved: List[List[bool]], cr: int, cc: int) -> None:
    for dr in range(-2, 3):
        for dc in range(-2, 3):
            r, c = cr + dr, cc + dc
            if reserved[r][c]:
                return
    for dr in range(-2, 3):
        for dc in range(-2, 3):
            r, c = cr + dr, cc + dc
            mat[r][c] = max(abs(dr), abs(dc)) != 1
            reserved[r][c] = True


def _apply_format_bits(mat: List[List[bool]], size: int, mask_id: int) -> None:
    # ECC-L = 0b01; 5-bit data = (0b01 << 3) | mask_id, MSB=bit 14 .. LSB=bit 0
    data = (0b01 << 3) | mask_id
    rem = data << 10
    gen = 0b10100110111
    for shift in range(4, -1, -1):
        if rem & (1 << (shift + 10)):
            rem ^= gen << shift
    fmt = ((data << 10) | rem) ^ 0b101010000010010

    # Horizontal top-left: cols 0..5 -> bits 14..9; col 7 -> bit 8; col 8 -> bit 7
    for i in range(6):
        mat[8][i] = bool((fmt >> (14 - i)) & 1)
    mat[8][7] = bool((fmt >> 8) & 1)
    mat[8][8] = bool((fmt >> 7) & 1)

    # Vertical top-left: row 7 -> bit 6; rows 5..0 -> bits 5..0
    mat[7][8] = bool((fmt >> 6) & 1)
    for r in range(6):
        mat[r][8] = bool((fmt >> r) & 1)

    # Bottom-left vertical: rows size-1 .. size-7 -> bits 14..8
    for k in range(7):
        mat[size - 1 - k][8] = bool((fmt >> (14 - k)) & 1)

    # Top-right horizontal: cols size-8 .. size-1 -> bits 7..0
    for k in range(8):
        mat[8][size - 8 + k] = bool((fmt >> (7 - k)) & 1)


def _mask_cond(mask_id: int, r: int, c: int) -> bool:
    if mask_id == 0:
        return (r + c) % 2 == 0
    if mask_id == 1:
        return r % 2 == 0
    if mask_id == 2:
        return c % 3 == 0
    if mask_id == 3:
        return (r + c) % 3 == 0
    if mask_id == 4:
        return (r // 2 + c // 3) % 2 == 0
    if mask_id == 5:
        return ((r * c) % 2) + ((r * c) % 3) == 0
    if mask_id == 6:
        return (((r * c) % 2) + ((r * c) % 3)) % 2 == 0
    return (((r + c) % 2) + ((r * c) % 3)) % 2 == 0


def _penalty(mat: List[List[bool]], size: int) -> int:
    score = 0
    for r in range(size):
        run = 1
        for c in range(1, size):
            if mat[r][c] == mat[r][c - 1]:
                run += 1
            else:
                if run >= 5:
                    score += 3 + (run - 5)
                run = 1
        if run >= 5:
            score += 3 + (run - 5)
    for c in range(size):
        run = 1
        for r in range(1, size):
            if mat[r][c] == mat[r - 1][c]:
                run += 1
            else:
                if run >= 5:
                    score += 3 + (run - 5)
                run = 1
        if run >= 5:
            score += 3 + (run - 5)
    for r in range(size - 1):
        for c in range(size - 1):
            v = mat[r][c]
            if v == mat[r][c + 1] == mat[r + 1][c] == mat[r + 1][c + 1]:
                score += 3
    dark = sum(1 for r in range(size) for c in range(size) if mat[r][c])
    pct = (dark * 100) // (size * size)
    prev5 = (pct // 5) * 5
    next5 = prev5 + 5
    score += min(abs(prev5 - 50) // 5, abs(next5 - 50) // 5) * 10
    return score


def build_qr_matrix(text: str) -> List[List[bool]]:
    payload = text.encode("utf-8")
    ver: Optional[int] = None
    for v in range(1, 7):
        if len(payload) <= _VERSION_SPECS[v][0]:
            ver = v
            break
    if ver is None:
        raise ValueError("Payload QR terlalu panjang (maksimal 134 byte).")

    size = 17 + 4 * ver
    codewords = _encode_data(payload, ver)
    align_coords = _VERSION_SPECS[ver][4]

    base: List[List[Optional[bool]]] = [[None] * size for _ in range(size)]
    reserved: List[List[bool]] = [[False] * size for _ in range(size)]

    _draw_finder(base, reserved, 0, 0)
    _draw_finder(base, reserved, 0, size - 7)
    _draw_finder(base, reserved, size - 7, 0)

    for cr in align_coords:
        for cc in align_coords:
            _draw_align(base, reserved, cr, cc)

    for i in range(8, size - 8):
        if not reserved[6][i]:
            base[6][i] = (i % 2 == 0)
            reserved[6][i] = True
        if not reserved[i][6]:
            base[i][6] = (i % 2 == 0)
            reserved[i][6] = True

    base[4 * ver + 9][8] = True
    reserved[4 * ver + 9][8] = True

    for i in range(9):
        if i != 6:
            reserved[8][i] = True
            reserved[i][8] = True
    for i in range(8):
        reserved[8][size - 1 - i] = True
        reserved[size - 1 - i][8] = True

    # Place codewords zig-zag upward/downward
    bit_idx = 0
    total_bits = len(codewords) * 8
    col = size - 1
    upward = True
    while col > 0:
        if col == 6:
            col -= 1
        rows = range(size - 1, -1, -1) if upward else range(size)
        for r in rows:
            for dc in (0, -1):
                c = col + dc
                if not reserved[r][c]:
                    b = False
                    if bit_idx < total_bits:
                        cw_val = codewords[bit_idx // 8]
                        b = bool((cw_val >> (7 - (bit_idx % 8))) & 1)
                        bit_idx += 1
                    base[r][c] = b
        col -= 2
        upward = not upward

    best_mat: Optional[List[List[bool]]] = None
    best_score = 10**9
    for mask_id in range(8):
        cand: List[List[bool]] = [[False] * size for _ in range(size)]
        for r in range(size):
            for c in range(size):
                val = bool(base[r][c])
                if not reserved[r][c] and _mask_cond(mask_id, r, c):
                    val = not val
                cand[r][c] = val
        _apply_format_bits(cand, size, mask_id)
        sc = _penalty(cand, size)
        if sc < best_score:
            best_score = sc
            best_mat = cand

    return best_mat or [[False] * size for _ in range(size)]


def render_qr_svg(text: str, box_px: int = 240, quiet: int = 4) -> str:
    mat = build_qr_matrix(text)
    dim = len(mat) + quiet * 2
    rects = []
    for r, row in enumerate(mat):
        for c, on in enumerate(row):
            if on:
                rects.append(f'<rect x="{c + quiet}" y="{r + quiet}" width="1" height="1"/>')
    title = escape(text[:64])
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {dim} {dim}" '
        f'width="{box_px}" height="{box_px}" shape-rendering="crispEdges" role="img" aria-label="QR {title}">'
        f'<rect width="{dim}" height="{dim}" fill="#ffffff"/>'
        f'<g fill="#111111">{"".join(rects)}</g>'
        f'</svg>'
    )
