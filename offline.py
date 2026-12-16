"""Постоянный набор песен для локальной карты Pulse."""

import hashlib
import json
import secrets
import shutil

from library import find_game, game_closed, get_library, library_dir
from transfer import packets
from vsnd import write_sound

INDEX = "pulse-pack.json"


def check_path(path):
    if path.is_symlink() or path.is_junction():
        raise ValueError(f"{path.name} — ссылка. Выберите обычную папку.")


def inventory(folder):
    check_path(folder)
    if not folder.exists():
        return {}
    files = {}
    for path in folder.iterdir():
        check_path(path)
        if not path.is_file():
            raise ValueError(f"В папке {folder.name} есть посторонние данные.")
        with path.open("rb") as file:
            files[path.name] = hashlib.file_digest(file, "sha256").hexdigest()
    return files


def verify(cfg, music):
    saved = inventory(cfg)
    sounds = inventory(music)
    if not saved and not sounds and not cfg.exists():
        return saved, sounds
    index = cfg / INDEX
    if INDEX in saved and index.stat().st_size <= 512 * 1024:
        record = json.loads(index.read_text("utf8"))
        charts = {key: value for key, value in saved.items() if key != INDEX}
        if (
            record == {"format": "pulse/local1", "charts": charts, "sounds": sounds}
            and 1 <= len(charts) <= 2048
            and 1 <= len(sounds) <= 32
            and all(f"part{i}.cfg" in charts for i in range(len(charts)))
            and all(f"slot{i}.vsnd_c" in sounds for i in range(len(sounds)))
        ):
            return saved, sounds
    raise ValueError("Файлы Pulse в CS2 изменены или заняты. Проверьте pulse_local_v1 и pulse_music.")


def replace_pack(cfg, music, stage, remove):
    # Обе папки находятся на диске игры. Разметка становится доступна последней.
    moved = []
    try:
        for folder in (cfg, music):
            if folder.exists():
                backup = stage / ("old-" + folder.name)
                folder.rename(backup)
                moved.append((backup, folder))
        if not remove:
            for folder in (music, cfg):
                new = stage / folder.name
                new.rename(folder)
                moved.append((folder, new))
    except OSError:
        for source, dest in reversed(moved):
            source.rename(dest)
        raise


def save_pack(indices, progress):
    game_closed()
    base = find_game() / "game/csgo"
    cfg = base / "cfg/pulse_local_v1"
    music = base / "sounds/pulse_music"
    for folder in (base, cfg.parent, music.parent):
        check_path(folder)
    remove = indices is None
    if remove and not cfg.exists():
        raise ValueError("В CS2 нет сохранённого набора.")
    if not remove and not indices:
        raise ValueError("Выберите хотя бы одну песню.")
    previous = verify(cfg, music)
    stage = base / ("pulse-pack-" + secrets.token_hex(12))
    stage.mkdir()
    try:
        if not remove:
            music.parent.mkdir(exist_ok=True)
            charts, sounds = stage / cfg.name, stage / music.name
            charts.mkdir()
            sounds.mkdir()
            library = get_library()
            tracks = [dict(library[i], playback="native") for i in indices]
            for i, block in enumerate(packets(tracks, secrets.token_hex(6))):
                (charts / f"part{i}.cfg").write_bytes(block)
            for i, slot in enumerate(indices):
                progress(f"Запись в CS2   •   {i + 1} / {len(indices)}")
                wav = library_dir() / f"slot{slot}.wav"
                check_path(wav)
                write_sound(wav, sounds / f"slot{i}.vsnd_c")
            record = {"format": "pulse/local1", "charts": inventory(charts), "sounds": inventory(sounds)}
            (charts / INDEX).write_text(json.dumps(record), encoding="utf8")
            if library != get_library():
                raise RuntimeError("Фонотека изменилась во время записи. Повторите попытку.")
        game_closed()
        if verify(cfg, music) != previous:
            raise RuntimeError("Набор в CS2 изменился. Повторите попытку.")
        replace_pack(cfg, music, stage, remove)
        for folder in (cfg, music):
            backup = stage / ("old-" + folder.name)
            if backup.exists():
                shutil.rmtree(backup)
    finally:
        # При ошибке отката сохраняем резервные копии для восстановления.
        for folder in (stage / cfg.name, stage / music.name):
            if folder.is_dir():
                shutil.rmtree(folder)
        if not any(stage.iterdir()):
            stage.rmdir()
