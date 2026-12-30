"""Encryption primitives.

The password never touches files directly: scrypt turns it into a key that
wraps a random 256-bit master key (so the password can be changed without
re-encrypting anything). Every stored file is a "blob": AES-256-GCM in 1 MiB
chunks under a per-blob HKDF subkey. Each chunk is bound to its index and a
last-chunk flag, so reordering or truncating a blob is detected, and any byte
range can be decrypted without touching the rest (needed for video seeking).
"""
import base64
import hashlib
import os
import struct

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from .places import patiently

MAGIC = b"LVB1"
CHUNK = 1 << 20
TAG = 16
HEADER = len(MAGIC) + 16 + 4  # magic | salt | chunk size
SCRYPT = {"n": 1 << 17, "r": 8, "p": 1}


class BadPassword(Exception):
    pass


class CorruptBlob(Exception):
    pass


def _b64(data):
    return base64.b64encode(data).decode()


def _unb64(text):
    return base64.b64decode(text)


def _kek(password, salt, n, r, p):
    return hashlib.scrypt(password.encode(), salt=salt, n=n, r=r, p=p,
                          maxmem=512 * 1024 * 1024, dklen=32)


def wrap_master(master, password):
    salt, nonce = os.urandom(16), os.urandom(12)
    key = AESGCM(_kek(password, salt, **SCRYPT))
    return {"version": 1, "kdf": "scrypt", **SCRYPT, "salt": _b64(salt),
            "nonce": _b64(nonce),
            "key": _b64(key.encrypt(nonce, master, b"lv-master"))}


def unwrap_master(keyfile, password):
    kek = _kek(password, _unb64(keyfile["salt"]),
               keyfile["n"], keyfile["r"], keyfile["p"])
    try:
        return AESGCM(kek).decrypt(_unb64(keyfile["nonce"]),
                                   _unb64(keyfile["key"]), b"lv-master")
    except InvalidTag:
        raise BadPassword() from None


def new_master():
    return AESGCM.generate_key(256)


def _cipher(master, salt):
    key = HKDF(algorithm=hashes.SHA256(), length=32, salt=salt,
               info=b"lv-blob").derive(master)
    return AESGCM(key)


def _nonce(i):
    return struct.pack(">IQ", 0, i)


def _aad(header, i, last):
    return header + struct.pack(">Q?", i, last)


class BlobWriter:
    """Streams plaintext into an encrypted blob (written to .part, then
    renamed, so a crash never leaves a half blob under the real name)."""

    def __init__(self, master, path):
        salt = os.urandom(16)
        self.header = MAGIC + salt + struct.pack(">I", CHUNK)
        self.aes = _cipher(master, salt)
        self.path, self.tmp = path, path + ".part"
        os.makedirs(os.path.dirname(path), exist_ok=True)
        self.f = open(self.tmp, "wb")
        self.f.write(self.header)
        self.buf = bytearray()
        self.i = self.size = 0

    def write(self, data):
        self.buf += data
        self.size += len(data)
        # keep one full chunk back: only close() knows which chunk is last
        while len(self.buf) > CHUNK:
            self._seal(bytes(self.buf[:CHUNK]), False)
            del self.buf[:CHUNK]

    def _seal(self, chunk, last):
        self.f.write(self.aes.encrypt(
            _nonce(self.i), chunk, _aad(self.header, self.i, last)))
        self.i += 1

    def close(self):
        self._seal(bytes(self.buf), True)
        self.buf.clear()
        self.f.close()
        patiently(os.replace, self.tmp, self.path)
        return self.size

    def abort(self):
        self.buf.clear()
        self.f.close()
        try:
            os.remove(self.tmp)
        except OSError:
            pass


class BlobReader:
    def __init__(self, master, path):
        self.f = open(path, "rb")
        header = self.f.read(HEADER)
        if len(header) != HEADER or header[:4] != MAGIC:
            self.f.close()
            raise CorruptBlob(path)
        self.header = header
        self.chunk = struct.unpack(">I", header[20:24])[0]
        if not 0 < self.chunk <= 16 * CHUNK:
            self.f.close()
            raise CorruptBlob(path)
        self.aes = _cipher(master, header[4:20])
        body = os.fstat(self.f.fileno()).st_size - HEADER
        if body < TAG:  # not even the (empty) last chunk's tag
            self.f.close()
            raise CorruptBlob(path)
        self.n = max(1, -(-body // (self.chunk + TAG)))
        self.size = body - TAG * self.n
        self.body = body

    def chunk_at(self, i):
        at = i * (self.chunk + TAG)
        self.f.seek(HEADER + at)
        # only what is there: room for a whole chunk (1 MB) at every small
        # preview took three times longer than the reading itself
        data = self.f.read(max(0, min(self.chunk + TAG, self.body - at)))
        try:
            return self.aes.decrypt(
                _nonce(i), data, _aad(self.header, i, i == self.n - 1))
        except InvalidTag:
            raise CorruptBlob(f"chunk {i}") from None

    def iter_range(self, start, end):
        """Yield plaintext for [start, end)."""
        end = min(end, self.size)
        i = start // self.chunk
        while start < end:
            data = self.chunk_at(i)
            off = start - i * self.chunk
            piece = data[off:off + (end - start)]
            if not piece:
                break
            yield piece
            start += len(piece)
            i += 1

    def check(self):
        """Reads it to the end: CorruptBlob if any part doesn't decrypt."""
        for i in range(self.n):
            self.chunk_at(i)

    def read_all(self):
        if self.size <= 0:
            self.chunk_at(0)  # an empty blob still has to authenticate
            return b""
        return b"".join(self.iter_range(0, self.size))

    def close(self):
        self.f.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


SMALL = 1 << 18


def read_small(master, path):
    """A small blob (a preview) whole, in three calls to the system instead
    of ten: at each of them the program's other threads get their turn, and
    the next one has to be waited for (server.py, Thumbs)."""
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_BINARY", 0))
    try:
        data = os.read(fd, SMALL)
    finally:
        os.close(fd)
    header, body = data[:HEADER], data[HEADER:]
    if TAG <= len(body) < SMALL - HEADER and header[:4] == MAGIC and \
            len(body) - TAG <= struct.unpack(">I", header[20:24])[0]:
        try:  # one chunk, the last
            return _cipher(master, header[4:20]).decrypt(
                _nonce(0), body, _aad(header, 0, True))
        except InvalidTag:
            pass
    with BlobReader(master, path) as r:  # a bigger one, or damaged
        return r.read_all()


def key_id(master):
    """A label for a master key that tells nothing about it: a backup
    keeps it to know which key its files were copied under."""
    return hashlib.sha256(b"lv-key-id\0" + master).hexdigest()[:16]


def same_blob(path, other):
    """Two files holding the same blob? Its salt is random, so equal
    headers mean the same encryption of the same content."""
    try:
        with open(path, "rb") as a, open(other, "rb") as b:
            head = a.read(HEADER)
            return len(head) == HEADER and head == b.read(HEADER)
    except OSError:
        return False


def check_file(master, path):
    """Read a blob to the end -> its plaintext size. CorruptBlob if any
    part of it does not decrypt, OSError if it can't be read at all."""
    with BlobReader(master, path) as r:
        r.check()
        return r.size


def rekey_file(old, new, path):
    """Rewrite a blob under another master key, in place -> True (False:
    it is under the new key already). The new file is read back and
    compared before it replaces the old one, so a bad write loses nothing."""
    with BlobReader(new, path) as r:
        try:
            r.chunk_at(0)
            return False
        except CorruptBlob:
            pass
    before, after = hashlib.sha256(), hashlib.sha256()
    fresh = path + ".new"
    writer = BlobWriter(new, fresh)
    try:
        with BlobReader(old, path) as r:
            for i in range(r.n):
                data = r.chunk_at(i)
                before.update(data)
                writer.write(data)
        writer.close()
    except BaseException:
        writer.abort()
        raise
    try:
        with BlobReader(new, fresh) as r:
            for i in range(r.n):
                after.update(r.chunk_at(i))
        if before.digest() != after.digest():
            raise CorruptBlob("re-encrypted copy differs")
        patiently(os.replace, fresh, path)
    except BaseException:
        try:
            os.remove(fresh)
        except OSError:
            pass
        raise
    return True


def write_bytes(master, path, data):
    w = BlobWriter(master, path)
    w.write(data)
    return w.close()
