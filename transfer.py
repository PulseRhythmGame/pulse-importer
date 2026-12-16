"""Обмен данными с локальной картой Pulse."""

import base64
import json
import re
import secrets
import zlib
from contextlib import contextmanager


def packets(tracks, ticket):
    raw = json.dumps(
        {"format": "pulse/1", "tracks": tracks}, ensure_ascii=True, separators=(",", ":"), allow_nan=False
    ).encode("ascii")
    if len(raw) > 8 * 1024 * 1024:
        raise ValueError("Выберите меньше песен для одного запуска.")
    zipped = len(raw).to_bytes(3, "little") + zlib.compress(raw, 6, wbits=-15)
    payload = base64.urlsafe_b64encode(zipped).rstrip(b"=")
    count = (len(payload) + 439) // 440
    if count > 2048:
        raise ValueError("Выберите меньше песен для одного запуска.")
    for i in range(count):
        chunk = payload[440 * i : 440 * (i + 1)]
        token = f"PLS1_{ticket}_{i}_{count}_".encode("ascii") + chunk
        if not re.fullmatch(rb"[A-Za-z0-9_-]{1,480}", token):
            raise ValueError("Ошибка формата данных Pulse.")
        yield b'bot_prefix "' + token + b'"\n'


@contextmanager
def exchange(cfg, tracks):
    if cfg.is_symlink() or cfg.is_junction() or not cfg.is_dir():
        raise ValueError("Проверьте папку cfg в CS2.")
    folder = cfg / "pulse_local_v1"
    ticket = secrets.token_hex(6)
    created = {}
    try:
        folder.mkdir()
    except FileExistsError as exc:
        if (folder / "pulse-pack.json").is_file():
            raise ValueError("В CS2 уже записан набор. Откройте карту в игре или нажмите «Убрать из CS2».") from exc
        raise ValueError("Папка pulse_local_v1 уже занята. Проверьте другой запуск Pulse.") from exc
    try:
        for i, block in enumerate(packets(tracks, ticket)):
            path = folder / f"part{i}.cfg"
            with path.open("xb") as f:
                created[path] = block
                f.write(block)
        yield ticket
    finally:
        if not folder.is_symlink() and not folder.is_junction() and folder.is_dir():
            for path, block in created.items():
                if (
                    not path.is_symlink()
                    and path.is_file()
                    and path.stat().st_size <= 512
                    and path.read_bytes() == block
                ):
                    path.unlink()
            if not any(folder.iterdir()):
                folder.rmdir()
