"""Подготовка песен в профиле Windows и запуск карты по подписке."""

import json
import os
import re
import subprocess
import tempfile
import uuid
import winreg
from pathlib import Path

from music import read_song

ITEM = "3856867796"
MANIFEST = "pulse-import.json"
MANIFEST_BYTES = 256 * 1024 * 1024


def steam_dir():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
            return Path(winreg.QueryValueEx(key, "SteamPath")[0])
    except FileNotFoundError:
        return Path(os.environ["ProgramFiles(x86)"]) / "Steam"


CS_NAME = "Counter-Strike Global Offensive"


def find_game():
    steam = steam_dir()
    config = steam / "steamapps/libraryfolders.vdf"
    roots = [steam]
    if config.is_file():
        for path in re.findall(r'"path"\s+"([^"]+)"', config.read_text("utf8")):
            roots.append(Path(path.replace("\\\\", "\\")))
    for root in roots:
        game = root / "steamapps/common" / CS_NAME
        if (game / "game/bin/win64/cs2.exe").is_file():
            return game
    raise FileNotFoundError("Не удалось найти CS2 в библиотеках Steam.")


def game_running():
    tasklist = Path(os.environ["SystemRoot"]) / "System32/tasklist.exe"
    tasks = subprocess.check_output(
        [tasklist, "/FI", "IMAGENAME eq cs2.exe", "/NH"],
        creationflags=subprocess.CREATE_NO_WINDOW,
        timeout=15,
    )
    return b"cs2.exe" in tasks.lower()


def game_closed():
    if game_running():
        raise RuntimeError("Закройте CS2 и повторите попытку.")


def open_warmup():
    game_closed()
    steam = steam_dir() / "steam.exe"
    subprocess.Popen(
        [
            steam,
            "-applaunch",
            "730",
            "+game_type",
            "0",
            "+game_mode",
            "0",
            "+map_workshop",
            ITEM,
            "pulse_arena",
        ]
    )


def read_manifest(folder):
    if folder.is_symlink() or folder.is_junction():
        raise ValueError("Папка фонотеки не должна быть ссылкой")
    if not folder.exists():
        return []
    manifest = folder / MANIFEST
    if not manifest.is_file() or manifest.stat().st_size > MANIFEST_BYTES:
        raise ValueError("Папка фонотеки уже занята. Импорт остановлен.")
    pack = json.loads(manifest.read_text("utf8"))
    if not isinstance(pack, dict) or pack.get("format") != "pulse/1":
        raise ValueError("Неизвестный формат фонотеки")
    tracks = pack.get("tracks")
    if not isinstance(tracks, list) or not tracks:
        raise ValueError("Некорректный список песен")
    for song in tracks:
        if not (
            isinstance(song, dict)
            and isinstance(song.get("song"), str)
            and isinstance(song.get("levels"), list)
            and isinstance(song.get("cover"), bool)
            and re.fullmatch("[0-9a-f]{64}", str(song.get("audioId")))
        ):
            raise ValueError("Повреждена запись фонотеки")
    return tracks


def library_dir():
    root = Path(os.environ["LOCALAPPDATA"]) / "PulseImporter"
    if (root / "Library-v2").exists():
        return root / "Library-v2"
    return root / "Library"


def get_library():
    return read_manifest(library_dir())


def install(files, progress=print, *, replace=False):
    if not files:
        raise ValueError("Добавьте карты .osz")
    folder = library_dir()
    original = get_library()
    tracks = [] if replace else original.copy()
    folder.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=folder.parent) as tmp:
        stage = Path(tmp)
        for number, path in enumerate(files, 1):
            progress(f"{number} / {len(files)}    {path.name}")
            try:
                song = read_song(path, stage / "track.wav", stage / "cover.png")
            except Exception as exc:
                raise ValueError(f"{path.name} — {exc}") from exc
            slot = next((i for i, t in enumerate(tracks) if t["audioId"] == song["audioId"]), None)
            if slot is not None:
                old = tracks[slot]
                if old["durationMs"] == song["durationMs"]:
                    updated = {v["name"]: v for v in song["levels"]}
                    levels = []
                    for level in old["levels"]:
                        match = updated.get(level["name"])
                        if match and match["notes"] == level["notes"]:
                            level = dict(level, combos=match["combos"])
                            if "stars" in match:
                                level["stars"] = match["stars"]
                        levels.append(level)
                    tracks[slot] = dict(old, levels=levels)
                (stage / "track.wav").unlink()
                (stage / "cover.png").unlink(missing_ok=True)
                continue
            slot = len(tracks)
            (stage / "track.wav").rename(stage / f"slot{slot}.wav")
            if song["cover"]:
                (stage / "cover.png").rename(stage / f"art{slot}.png")
            tracks.append(song)
        if not replace and tracks == original:
            raise ValueError("Все выбранные песни уже есть в фонотеке.")
        pack = json.dumps(
            {"format": "pulse/1", "tracks": tracks},
            ensure_ascii=False,
            separators=(",", ":"),
            allow_nan=False,
        )
        if len(pack.encode("utf8")) > MANIFEST_BYTES:
            raise ValueError("Разметка занимает больше 256 МБ. Выберите меньше карт.")
        index = stage / MANIFEST
        index.write_text(pack, encoding="utf8")
        if get_library() != original:
            raise RuntimeError("Фонотека изменилась во время импорта. Попробуйте ещё раз.")
        if original and not replace:
            added = []
            try:
                for path in [*stage.glob("slot*.wav"), *stage.glob("art*.png")]:
                    added.append(path.rename(folder / path.name))
                index.replace(folder / MANIFEST)
            except OSError:
                for path in added:
                    path.rename(stage / path.name)
                raise
        else:
            backup = folder.parent / "Backups" / uuid.uuid4().hex
            if original:
                backup.parent.mkdir(exist_ok=True)
                folder.rename(backup)
            try:
                stage.rename(folder)
            except OSError:
                if original:
                    backup.rename(folder)
                raise
    return tracks
