# Copyright (c) 2023, exiledkingcc
# All rights reserved.
#
# Redistribution and use in source and binary forms, with or without
# modification, are permitted provided that the following conditions are
# met:
#
# * Redistributions of source code must retain the above copyright notice,
# this list of conditions and the following disclaimer.
# * Redistributions in binary form must reproduce the above copyright notice,
# this list of conditions and the following disclaimer in the documentation
# and/or other materials provided with the distribution.
# * The name of the author may not be used to endorse or promote products
# derived from this software without specific prior written permission.
#
# THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS"
# AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE
# IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE
# ARE DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT OWNER OR CONTRIBUTORS BE
# LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR
# CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF
# SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS
# INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN
# CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE)
# ARISING IN ANY WAY OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE
# POSSIBILITY OF SUCH DAMAGE.

import secrets

import aes  # 投标助手自带：服务端/aes.py

from pypdf._crypt_providers._base import CryptBase
from pypdf.errors import PdfStreamError



crypt_provider = ("bid_assistant_pure_python", "1.0")


class CryptRC4(CryptBase):
    def __init__(self, key: bytes) -> None:
        s = bytearray(range(256))
        key_length = len(key)
        j = 0
        for i in range(256):
            s_i = s[i]
            j = (j + s_i + key[i % key_length]) & 0xFF
            s[i] = s[j]
            s[j] = s_i
        self.s = s

    def encrypt(self, data: bytes) -> bytes:
        s = bytearray(self.s)
        keystream = bytearray(len(data))
        i = j = 0
        for k in range(len(data)):
            i = (i + 1) & 0xFF
            s_i = s[i]
            j = (j + s_i) & 0xFF
            s_j = s[j]
            s[i] = s_j
            s[j] = s_i
            keystream[k] = s[(s_i + s_j) & 0xFF]
        # XOR the whole keystream with the data at once instead of byte by byte.
        xored = int.from_bytes(data, "big") ^ int.from_bytes(keystream, "big")
        return xored.to_bytes(len(data), "big")

    def decrypt(self, data: bytes, *, strict: bool = True) -> bytes:
        return self.encrypt(data)


class CryptAES(CryptBase):
    # 投标助手改动：原版这里直接报“需要安装 cryptography”。改为用程序自带的纯 Python AES（服务端/aes.py）。
    def __init__(self, key: bytes) -> None:
        self.key = key

    def encrypt(self, data: bytes) -> bytes:
        iv = secrets.token_bytes(16)
        pad = 16 - len(data) % 16
        return iv + aes.cbc_encrypt(self.key, iv, data + bytes([pad]) * pad)

    def decrypt(self, data: bytes, *, strict: bool = True) -> bytes:
        iv, data = data[:16], data[16:]
        if not data:
            return data
        if len(data) % 16:
            if strict:
                raise PdfStreamError("AES data is not a multiple of the block size")
            pad = 16 - len(data) % 16
            data += bytes([pad]) * pad
        out = aes.cbc_decrypt(self.key, iv, data)
        pad = out[-1]
        if 0 < pad <= 16 and out.endswith(bytes([pad]) * pad):
            return out[:-pad]
        if strict:
            raise PdfStreamError("Invalid AES padding")
        return out[:-pad] if 0 < pad <= 16 else out


def rc4_encrypt(key: bytes, data: bytes) -> bytes:
    return CryptRC4(key).encrypt(data)


def rc4_decrypt(key: bytes, data: bytes) -> bytes:
    return CryptRC4(key).decrypt(data)


def aes_ecb_encrypt(key: bytes, data: bytes) -> bytes:
    return aes.ecb_encrypt(key, data)


def aes_ecb_decrypt(key: bytes, data: bytes) -> bytes:
    return aes.ecb_decrypt(key, data)


def aes_cbc_encrypt(key: bytes, iv: bytes, data: bytes) -> bytes:
    return aes.cbc_encrypt(key, iv, data)


def aes_cbc_decrypt(key: bytes, iv: bytes, data: bytes) -> bytes:
    return aes.cbc_decrypt(key, iv, data)
