"""Tiny pure-Python AES decryptor (CBC). Used only to answer InfinityFree's browser-check page
(the same calculation a browser does with its aes.js). No external packages needed."""

def _build():
    sbox = [0] * 256; p = q = 1
    def rotl8(x, n): return ((x << n) | (x >> (8 - n))) & 0xFF
    while True:
        p = p ^ ((p << 1) & 0xFF) ^ (0x1B if p & 0x80 else 0)
        q ^= q << 1; q ^= q << 2; q ^= q << 4; q &= 0xFF
        if q & 0x80: q ^= 0x09
        x = q ^ rotl8(q, 1) ^ rotl8(q, 2) ^ rotl8(q, 3) ^ rotl8(q, 4)
        sbox[p] = (x ^ 0x63) & 0xFF
        if p == 1: break
    sbox[0] = 0x63
    inv = [0] * 256
    for i, v in enumerate(sbox): inv[v] = i
    return sbox, inv

SBOX, INV_SBOX = _build()

def _xtime(a): return ((a << 1) ^ 0x1B) & 0xFF if a & 0x80 else a << 1
def _mul(a, b):
    r = 0
    while b:
        if b & 1: r ^= a
        a = _xtime(a); b >>= 1
    return r

def _expand(key):
    nk = len(key) // 4
    if len(key) not in (16, 24, 32): raise ValueError('bad AES key length')
    nr = nk + 6; w = [list(key[4 * i:4 * i + 4]) for i in range(nk)]; rcon = 1
    for i in range(nk, 4 * (nr + 1)):
        t = list(w[i - 1])
        if i % nk == 0:
            t = t[1:] + t[:1]; t = [SBOX[b] for b in t]; t[0] ^= rcon; rcon = _xtime(rcon)
        elif nk > 6 and i % nk == 4:
            t = [SBOX[b] for b in t]
        w.append([w[i - nk][j] ^ t[j] for j in range(4)])
    return [sum(w[4 * r:4 * r + 4], []) for r in range(nr + 1)], nr

def decrypt_block(block, rks, nr):
    s = [b ^ k for b, k in zip(block, rks[nr])]
    for rnd in range(nr - 1, -1, -1):
        n = [0] * 16                                   # inverse shift rows
        for r in range(4):
            for c in range(4): n[r + 4 * ((c + r) % 4)] = s[r + 4 * c]
        s = [INV_SBOX[b] for b in n]                   # inverse sub bytes
        s = [b ^ k for b, k in zip(s, rks[rnd])]       # add round key
        if rnd:                                        # inverse mix columns
            m = []
            for c in range(4):
                a = s[4 * c:4 * c + 4]
                m += [_mul(a[0], 14) ^ _mul(a[1], 11) ^ _mul(a[2], 13) ^ _mul(a[3], 9),
                      _mul(a[0], 9) ^ _mul(a[1], 14) ^ _mul(a[2], 11) ^ _mul(a[3], 13),
                      _mul(a[0], 13) ^ _mul(a[1], 9) ^ _mul(a[2], 14) ^ _mul(a[3], 11),
                      _mul(a[0], 11) ^ _mul(a[1], 13) ^ _mul(a[2], 9) ^ _mul(a[3], 14)]
            s = m
    return bytes(s)

def cbc_decrypt(data, key, iv):
    if len(data) == 0 or len(data) % 16: raise ValueError('cipher length must be a multiple of 16')
    rks, nr = _expand(bytes(key)); out = []; prev = bytes(iv)
    for i in range(0, len(data), 16):
        blk = data[i:i + 16]; d = decrypt_block(blk, rks, nr)
        out.append(bytes(x ^ y for x, y in zip(d, prev))); prev = blk
    return b''.join(out)
