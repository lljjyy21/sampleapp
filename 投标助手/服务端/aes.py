# -*- coding: utf-8 -*-
"""纯 Python 的 AES（128/192/256 位，ECB 和 CBC）。只为读加密的 PDF 用：招标文件常带“禁止复制”的限制，
内容其实是 AES 加密的。标准库里没有 AES，装第三方加密库又要按系统编译，所以自己写一份。速度慢，够读文字用。"""

SBOX = [0] * 256
p = q = 1
while True:            # 生成 S 盒
    p = p ^ ((p << 1) & 0xFF) ^ (0x1B if p & 0x80 else 0)
    q ^= q << 1
    q ^= q << 2
    q ^= q << 4
    q &= 0xFF
    if q & 0x80:
        q ^= 0x09
    x = q ^ ((q << 1 | q >> 7) & 0xFF) ^ ((q << 2 | q >> 6) & 0xFF) ^ ((q << 3 | q >> 5) & 0xFF) ^ ((q << 4 | q >> 4) & 0xFF)
    SBOX[p] = x ^ 0x63
    if p == 1:
        break
SBOX[0] = 0x63
INV = [0] * 256
for i, v in enumerate(SBOX):
    INV[v] = i


def _mul(a, b):
    r = 0
    while b:
        if b & 1:
            r ^= a
        a = ((a << 1) ^ 0x11B) if a & 0x80 else a << 1
        b >>= 1
    return r


# 把“字节替换 + 列混合”合成四张表，一轮只做 16 次查表
TE = [[0] * 256 for _ in range(4)]
TD = [[0] * 256 for _ in range(4)]
for i in range(256):
    s, v = SBOX[i], INV[i]
    e = (_mul(s, 2) << 24) | (s << 16) | (s << 8) | _mul(s, 3)
    d = (_mul(v, 14) << 24) | (_mul(v, 9) << 16) | (_mul(v, 13) << 8) | _mul(v, 11)
    for k in range(4):
        TE[k][i] = ((e >> (8 * k)) | (e << (32 - 8 * k))) & 0xFFFFFFFF
        TD[k][i] = ((d >> (8 * k)) | (d << (32 - 8 * k))) & 0xFFFFFFFF
del p, q, x, i, v, s, e, d, k


class AES:
    def __init__(self, key):
        if len(key) not in (16, 24, 32):
            raise ValueError('AES 密钥长度只能是 16、24 或 32 字节')
        nk = len(key) // 4
        self.rounds = nk + 6
        w = [int.from_bytes(key[4 * i:4 * i + 4], 'big') for i in range(nk)]
        rcon = 1
        for i in range(nk, 4 * (self.rounds + 1)):
            t = w[i - 1]
            if i % nk == 0:
                t = ((t << 8) | (t >> 24)) & 0xFFFFFFFF
                t = (SBOX[t >> 24] << 24) | (SBOX[(t >> 16) & 255] << 16) | (SBOX[(t >> 8) & 255] << 8) | SBOX[t & 255]
                t ^= rcon << 24
                rcon = _mul(rcon, 2)
            elif nk > 6 and i % nk == 4:
                t = (SBOX[t >> 24] << 24) | (SBOX[(t >> 16) & 255] << 16) | (SBOX[(t >> 8) & 255] << 8) | SBOX[t & 255]
            w.append(w[i - nk] ^ t)
        self.ek = w
        # 解密用的轮密钥：倒过来，中间各轮先做一次逆列混合
        dk = []
        for r in range(self.rounds, -1, -1):
            for c in range(4):
                t = w[4 * r + c]
                if 0 < r < self.rounds:
                    t = TD[0][SBOX[t >> 24]] ^ TD[1][SBOX[(t >> 16) & 255]] ^ TD[2][SBOX[(t >> 8) & 255]] ^ TD[3][SBOX[t & 255]]
                dk.append(t)
        self.dk = dk

    def encrypt_block(self, block):
        k, (T0, T1, T2, T3) = self.ek, TE
        a, b, c, d = (int.from_bytes(block[i:i + 4], 'big') ^ k[i // 4] for i in (0, 4, 8, 12))
        for r in range(4, 4 * self.rounds, 4):
            a, b, c, d = (T0[a >> 24] ^ T1[(b >> 16) & 255] ^ T2[(c >> 8) & 255] ^ T3[d & 255] ^ k[r],
                          T0[b >> 24] ^ T1[(c >> 16) & 255] ^ T2[(d >> 8) & 255] ^ T3[a & 255] ^ k[r + 1],
                          T0[c >> 24] ^ T1[(d >> 16) & 255] ^ T2[(a >> 8) & 255] ^ T3[b & 255] ^ k[r + 2],
                          T0[d >> 24] ^ T1[(a >> 16) & 255] ^ T2[(b >> 8) & 255] ^ T3[c & 255] ^ k[r + 3])
        r, S = 4 * self.rounds, SBOX
        out = (((S[a >> 24] << 24) | (S[(b >> 16) & 255] << 16) | (S[(c >> 8) & 255] << 8) | S[d & 255]) ^ k[r],
               ((S[b >> 24] << 24) | (S[(c >> 16) & 255] << 16) | (S[(d >> 8) & 255] << 8) | S[a & 255]) ^ k[r + 1],
               ((S[c >> 24] << 24) | (S[(d >> 16) & 255] << 16) | (S[(a >> 8) & 255] << 8) | S[b & 255]) ^ k[r + 2],
               ((S[d >> 24] << 24) | (S[(a >> 16) & 255] << 16) | (S[(b >> 8) & 255] << 8) | S[c & 255]) ^ k[r + 3])
        return b''.join(x.to_bytes(4, 'big') for x in out)

    def decrypt_block(self, block):
        k, (T0, T1, T2, T3) = self.dk, TD
        a, b, c, d = (int.from_bytes(block[i:i + 4], 'big') ^ k[i // 4] for i in (0, 4, 8, 12))
        for r in range(4, 4 * self.rounds, 4):
            a, b, c, d = (T0[a >> 24] ^ T1[(d >> 16) & 255] ^ T2[(c >> 8) & 255] ^ T3[b & 255] ^ k[r],
                          T0[b >> 24] ^ T1[(a >> 16) & 255] ^ T2[(d >> 8) & 255] ^ T3[c & 255] ^ k[r + 1],
                          T0[c >> 24] ^ T1[(b >> 16) & 255] ^ T2[(a >> 8) & 255] ^ T3[d & 255] ^ k[r + 2],
                          T0[d >> 24] ^ T1[(c >> 16) & 255] ^ T2[(b >> 8) & 255] ^ T3[a & 255] ^ k[r + 3])
        r, S = 4 * self.rounds, INV
        out = (((S[a >> 24] << 24) | (S[(d >> 16) & 255] << 16) | (S[(c >> 8) & 255] << 8) | S[b & 255]) ^ k[r],
               ((S[b >> 24] << 24) | (S[(a >> 16) & 255] << 16) | (S[(d >> 8) & 255] << 8) | S[c & 255]) ^ k[r + 1],
               ((S[c >> 24] << 24) | (S[(b >> 16) & 255] << 16) | (S[(a >> 8) & 255] << 8) | S[d & 255]) ^ k[r + 2],
               ((S[d >> 24] << 24) | (S[(c >> 16) & 255] << 16) | (S[(b >> 8) & 255] << 8) | S[a & 255]) ^ k[r + 3])
        return b''.join(x.to_bytes(4, 'big') for x in out)


def _whole_blocks(data):
    if len(data) % 16:
        raise ValueError('AES 数据长度必须是 16 字节的整数倍')


def ecb_encrypt(key, data):
    _whole_blocks(data)
    a = AES(key)
    return b''.join(a.encrypt_block(data[i:i + 16]) for i in range(0, len(data), 16))


def ecb_decrypt(key, data):
    _whole_blocks(data)
    a = AES(key)
    return b''.join(a.decrypt_block(data[i:i + 16]) for i in range(0, len(data), 16))


def cbc_encrypt(key, iv, data):
    _whole_blocks(data)
    a, prev, out = AES(key), int.from_bytes(iv, 'big'), []
    for i in range(0, len(data), 16):
        block = a.encrypt_block((int.from_bytes(data[i:i + 16], 'big') ^ prev).to_bytes(16, 'big'))
        prev = int.from_bytes(block, 'big')
        out.append(block)
    return b''.join(out)


def cbc_decrypt(key, iv, data):
    _whole_blocks(data)
    a, prev, out = AES(key), int.from_bytes(iv, 'big'), []
    for i in range(0, len(data), 16):
        block = data[i:i + 16]
        out.append((int.from_bytes(a.decrypt_block(block), 'big') ^ prev).to_bytes(16, 'big'))
        prev = int.from_bytes(block, 'big')
    return b''.join(out)
