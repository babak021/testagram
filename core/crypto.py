import os
from cryptography.fernet import Fernet

_f = Fernet(os.environ["FERNET_KEY"])


def enc(s: str) -> str:
    return _f.encrypt(s.encode()).decode()


def dec(s: str) -> str:
    return _f.decrypt(s.encode()).decode()
