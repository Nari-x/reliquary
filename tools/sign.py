"""The signature «Проверить обновления» asks for (reliquary/update.py).

    python tools/sign.py new              # once: makes the key
    python tools/sign.py dist/release     # every release: SHA256SUMS.txt.sig

The private key stays on this computer, locked with a password, in
<home>/Reliquary key/. Keep a copy of that file somewhere else: without it the
programs people already have won't take updates any more (they would have to
download the new one by hand). Never put it on GitHub.
"""
import base64
import getpass
import hashlib
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from cryptography.hazmat.primitives import serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric.ed25519 import (  # noqa: E402
    Ed25519PrivateKey)

from reliquary import update  # noqa: E402

KEY = os.path.join(os.path.expanduser("~"), "Reliquary key", "reliquary-signing.pem")
MODULE = os.path.join(ROOT, "reliquary", "update.py")


def public(key):
    return key.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw).hex()


def new(path, password, module=MODULE):
    """-> the public key, also written into update.py's KEYS."""
    if os.path.exists(path):
        sys.exit(f"Ключ уже есть: {path}")
    key = Ed25519PrivateKey.generate()
    with open(module, encoding="utf-8", newline="") as f:
        code = f.read()
    code, n = re.subn(r"^KEYS = \(\)(?=\r?$)", f'KEYS = ("{public(key)}",)', code, flags=re.M)
    if n != 1:
        sys.exit("В reliquary/update.py уже вписан ключ (KEYS): новый не создан")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "xb") as f:
        f.write(key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
            serialization.BestAvailableEncryption(password.encode())))
    with open(module, "w", encoding="utf-8", newline="") as f:
        f.write(code)
    return public(key)


def sign(folder, path, password, keys=None):
    """Checks every file against SHA256SUMS.txt, then signs that."""
    with open(os.path.join(folder, update.SUMS), "rb") as f:
        sums = f.read()
    names = re.findall(r"^[0-9a-f]{64}  (\S+)$", sums.decode(), re.M)
    if not any(n.endswith("-setup.exe") for n in names):
        sys.exit("В SHA256SUMS.txt нет установщика")
    for name in names:
        with open(os.path.join(folder, name), "rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != update.sum_of(sums, name):
                sys.exit(f"{name}: не тот файл, что в SHA256SUMS.txt")
    with open(path, "rb") as f:
        key = serialization.load_pem_private_key(f.read(), password.encode())
    if public(key) not in (update.KEYS if keys is None else keys):
        sys.exit("Этим ключом подписывать нельзя: его нет в reliquary/update.py")
    out = os.path.join(folder, update.SIGNATURE)
    with open(out, "wb") as f:
        f.write(base64.b64encode(key.sign(sums)) + b"\n")
    return out, names


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    if sys.argv[1] == "new":
        if os.path.exists(KEY):
            sys.exit(f"Ключ уже есть: {KEY}")
        password = getpass.getpass("Придумай пароль для ключа (при вводе не видно): ")
        if len(password) < 8:
            sys.exit("Минимум 8 символов")
        if password != getpass.getpass("Ещё раз: "):
            sys.exit("Пароли не совпали")
        new(KEY, password)
        print(f"Готово: {KEY}\nСкопируй этот файл ещё куда-нибудь (флешка, другой диск) "
              "и не забудь пароль. На GitHub его не выкладывай.")
    else:
        try:
            out, names = sign(sys.argv[1], KEY, getpass.getpass("Пароль ключа: "))
        except (ValueError, TypeError):
            sys.exit("Пароль не подошёл")
        print("Подписано:", ", ".join(names), "\n" + out)


if __name__ == "__main__":
    main()
