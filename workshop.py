"""Чтение двух проверенных выпусков Pulse. Файлы подписки остаются неизменными."""

import hashlib
import io
import re
import struct
import zlib

from library import ITEM

# SHA-256 пар _dir.vpk и _000.vpk, распространяемых через Steam.
BUILDS = {
    (
        "68f63f9e4797b398d2b99c773ff7a033406a75f2b501a0e7842e4b69627770ba",
        "a7a3437cb87cd3103c488896041ad72a0e1ff4d87d25f6d813e7408c456bb6e7",
    ): "classic",
    (
        "65ffe7dbeb1cbdcb58db724a13736d7260d02f6b2ba9c42d62ab75313c6dc9ad",
        "e6fb5993859c16a7bd770077969a1a00e1d7bd7a60739f8e1420858e63eedc62",
    ): "contour",
}
SCRIPT = "maps/scripts/arena"
STYLE = "panorama/styles/custom_game/arena"


def unpack(folder, target):
    index = (folder / f"{ITEM}_dir.vpk").read_bytes()
    data = (folder / f"{ITEM}_000.vpk").read_bytes()
    build = BUILDS.get(tuple(hashlib.sha256(b).hexdigest() for b in (index, data)))
    if not build:
        raise ValueError("Эта версия Pulse ещё не проверена. Обновите импортёр и подписку в Steam.")
    reader = io.BytesIO(index)
    magic, version, size = struct.unpack("<III", reader.read(12))
    if (magic, version) != (0x55AA1234, 2):
        raise ValueError("Неверная версия VPK")
    reader.seek(28)

    def word():
        pos = reader.tell()
        end = index.index(b"\0", pos)
        reader.seek(end + 1)
        return index[pos:end].decode("ascii")

    while ext := word():
        while directory := word():
            while stem := word():
                name = (directory + "/" if directory != " " else "") + stem + "." + ext
                if not re.fullmatch(r"[a-z0-9_./-]+", name) or ".." in name or name.startswith("/"):
                    raise ValueError("Недопустимый путь VPK")
                crc, prefix, part, offset, length, end = struct.unpack("<IHHIIH", reader.read(18))
                if end != 65535 or part not in (0, 32767):
                    raise ValueError("Неизвестный сегмент VPK")
                body = reader.read(prefix)
                if part == 0:
                    body += data[offset : offset + length]
                else:
                    pos = 28 + size + offset
                    body += index[pos : pos + length]
                if zlib.crc32(body) != crc:
                    raise ValueError("Контрольная сумма файла Pulse не совпадает")
                dest = target / name
                dest.parent.mkdir(parents=True, exist_ok=True)
                with dest.open("xb") as out:
                    out.write(body)
    return build


def get_source(asset, start):
    block = asset.read_bytes()
    for i in range(16, 16 + 12 * struct.unpack_from("<I", block, 12)[0], 12):
        kind, offset, size = struct.unpack_from("<4sII", block, i)
        if kind == b"DATA":
            pos = i + 4 + offset
            raw = block[pos : pos + size]
            return raw[raw.index(start) :].decode("utf8")
    raise ValueError("В сборке Pulse нет исходного текста")
