"""SEG-01: una copia cifrada no se lee sin la clave y cualquier alteración se detecta."""
import io

import pytest

from tapiceria.core import crypto
from tapiceria.core.crypto import CryptoError, EncryptedReader, EncryptedWriter


def encrypt(data: bytes, key: str) -> bytes:
    out = io.BytesIO()
    w = EncryptedWriter(out, key)
    w.write(data)
    w.close()
    return out.getvalue()


def decrypt(blob: bytes, key: str) -> bytes:
    return EncryptedReader(io.BytesIO(blob), key).readall()


@pytest.fixture
def small(monkeypatch):
    monkeypatch.setattr(crypto, "_BLOCK", 16)


@pytest.mark.parametrize("size", [0, 1, 15, 16, 17, 32, 33, 1000])
def test_ida_y_vuelta_en_los_limites_de_bloque(small, size):
    key, data = crypto.new_key(), bytes(i % 251 for i in range(size))
    blob = encrypt(data, key)
    assert decrypt(blob, key) == data
    assert size < 15 or data[:15] not in blob


def test_dos_cifrados_del_mismo_texto_son_distintos():
    key = crypto.new_key()
    assert encrypt(b"hola", key) != encrypt(b"hola", key)


def test_otra_clave_no_sirve():
    blob = encrypt(b"datos", crypto.new_key())
    with pytest.raises(CryptoError, match="otra clave"):
        decrypt(blob, crypto.new_key())


def test_detecta_alteracion_recorte_reordenacion_y_anadidos(small):
    key = crypto.new_key()
    blob = encrypt(b"a" * 16 + b"b" * 16 + b"c" * 5, key)
    head, body = blob[:25], blob[25:]
    b1, b2, b3 = body[:32], body[32:64], body[64:]
    flipped = bytearray(blob)
    flipped[40] ^= 1
    for bad in (bytes(flipped), head + b1 + b2, head + b2 + b1 + b3, head + b1 + b3, head,
                blob + b"x", blob[:-1]):
        with pytest.raises(CryptoError):
            decrypt(bad, key)


def test_clave_tolera_formato_y_detecta_erratas():
    key = crypto.new_key()
    assert len(key.split("-")) == 9
    assert crypto.parse_key(key.lower().replace("-", " ")) == crypto.parse_key(key)
    wrong = ("B" if key[0] != "B" else "C") + key[1:]
    with pytest.raises(CryptoError, match="equivocado"):
        crypto.parse_key(wrong)
    for bad in ("", None, "ABCD", key + "-AAAA"):
        with pytest.raises(CryptoError, match="9 grupos"):
            crypto.parse_key(bad)
