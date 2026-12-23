"""Cifrado de las copias de seguridad (AES-256-GCM por bloques).

Formato del fichero:  MAGIC | id de clave (8) | prefijo aleatorio (7) | bloques
Cada bloque cifra hasta 1 MiB y lleva 16 bytes de autenticación. El nonce es
prefijo + número de bloque + marca de último bloque, de modo que se detecta si alguien
altera, reordena o recorta el fichero. La cabecera también va autenticada.
"""
from __future__ import annotations

import base64
import hashlib
import io
import os
import re
import struct

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .branding import APP_NAME
from .errors import ValidationError

MAGIC = b"TAPCOPIA1\n"
_HEADER = len(MAGIC) + 8 + 7
_BLOCK = 1 << 20
_TAG = 16
_KEY_BYTES = 20                     # 160 bits aleatorios: 32 letras en base32


class CryptoError(ValidationError):
    """La copia cifrada está dañada o la clave no sirve."""


# ---------------------------------------------------------------- clave de recuperación
def new_key() -> str:
    return _format(os.urandom(_KEY_BYTES))


def _check(raw: bytes) -> str:
    return base64.b32encode(hashlib.sha256(b"control" + raw).digest()).decode()[:4]


def _format(raw: bytes) -> str:
    text = base64.b32encode(raw).decode() + _check(raw)
    return "-".join(text[i:i + 4] for i in range(0, len(text), 4))


def parse_key(text: str) -> bytes:
    """Clave escrita por una persona -> bytes. Las 4 últimas letras detectan errores al teclear."""
    t = re.sub(r"[\s\-]", "", text or "").upper()
    if not re.fullmatch(r"[A-Z2-7]{36}", t):
        raise CryptoError("La clave de recuperación debe tener 9 grupos de 4 caracteres.")
    raw = base64.b32decode(t[:32])
    if _check(raw) != t[32:]:
        raise CryptoError("La clave de recuperación tiene algún carácter equivocado. Revísela.")
    return raw


def _aes(key: str) -> tuple[AESGCM, bytes]:
    raw = parse_key(key)
    return (AESGCM(hashlib.sha256(b"cifrado" + raw).digest()),
            hashlib.sha256(b"identificador" + raw).digest()[:8])


# ---------------------------------------------------------------- ficheros
def is_encrypted(path) -> bool:
    with open(path, "rb") as f:
        return f.read(len(MAGIC)) == MAGIC


class EncryptedWriter(io.RawIOBase):
    """Destino de escritura que cifra. Hay que cerrarlo para escribir el último bloque."""

    def __init__(self, target, key: str):
        super().__init__()
        self._target = target
        self._aes, key_id = _aes(key)
        self._prefix = os.urandom(7)
        self._header = MAGIC + key_id + self._prefix
        self._buf, self._n = bytearray(), 0
        target.write(self._header)

    def writable(self) -> bool:
        return True

    def write(self, data) -> int:
        self._buf += data
        while len(self._buf) > _BLOCK:         # el último bloque se deja para close()
            self._emit(bytes(self._buf[:_BLOCK]), last=False)
            del self._buf[:_BLOCK]
        return len(data)

    def _emit(self, block: bytes, last: bool) -> None:
        nonce = self._prefix + struct.pack(">IB", self._n, last)
        self._target.write(self._aes.encrypt(nonce, block, self._header))
        self._n += 1

    def close(self) -> None:
        if not self.closed:
            self._emit(bytes(self._buf), last=True)
            self._buf.clear()
        super().close()


class EncryptedReader(io.RawIOBase):
    """Origen de lectura que descifra y comprueba cada bloque antes de entregarlo."""

    def __init__(self, source, key: str):
        super().__init__()
        self._source = source
        self._header = source.read(_HEADER)
        if len(self._header) != _HEADER or not self._header.startswith(MAGIC):
            raise CryptoError(f"El fichero no es una copia cifrada de {APP_NAME}.")
        self._aes, key_id = _aes(key)
        if self._header[len(MAGIC):len(MAGIC) + 8] != key_id:
            raise CryptoError("Esta copia se cifró con otra clave de recuperación.")
        self._prefix = self._header[-7:]
        self._next = source.read(_BLOCK + _TAG)
        self._plain, self._pos, self._n, self._end = b"", 0, 0, False

    def readable(self) -> bool:
        return True

    def readinto(self, out) -> int:
        while self._pos == len(self._plain):
            if self._end:
                return 0
            self._load()
        n = min(len(out), len(self._plain) - self._pos)
        out[:n] = self._plain[self._pos:self._pos + n]
        self._pos += n
        return n

    def _load(self) -> None:
        block, self._next = self._next, self._source.read(_BLOCK + _TAG)
        self._end = not self._next
        try:
            self._plain = self._aes.decrypt(self._prefix + struct.pack(">IB", self._n, self._end),
                                            block, self._header)
        except InvalidTag:
            raise CryptoError("La copia cifrada está dañada o incompleta.") from None
        self._pos, self._n = 0, self._n + 1

    def close(self) -> None:
        if not self.closed:
            self._source.close()
        super().close()
