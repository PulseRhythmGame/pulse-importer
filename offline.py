"""Постоянный набор песен для локальной карты Pulse."""

import hashlib
import io
import json
import re
import secrets
import shutil
import struct

from PIL import Image

from library import find_game, game_closed, get_library, library_dir
from transfer import chart_files, packets
from vsnd import write_sound

INDEX = "pulse-pack.json"
SOUND_SLOTS = 2048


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


def artwork_dir(cfg):
    return cfg.parents[1] / "panorama/images/pulse_covers"


def write_cover(source, target):
    check_path(source)
    with Image.open(source, formats=["PNG"]) as image:
        if image.size != (1280, 720):
            raise ValueError("Повреждена обложка песни.")
        data = io.BytesIO()
        image.convert("RGBA").save(data, "PNG")
    texture = struct.pack("<HH4fHHHBBIII", 1, 0x88, 0, 0, 0, 1, 1280, 720, 1, 16, 1, 0, 0, 0)
    header = struct.pack("<IHHII4sII", 28 + len(texture), 12, 1, 8, 1, b"DATA", 8, len(texture))
    target.write_bytes(header + texture + data.getvalue())


def verify(cfg, music):
    saved = inventory(cfg)
    sounds = inventory(music)
    folder = artwork_dir(cfg)
    covers = inventory(folder)
    if not saved and not sounds and not cfg.exists() and not folder.exists():
        return saved, sounds, covers
    index = cfg / INDEX
    if INDEX in saved and index.stat().st_size <= 64 * 1024 * 1024:
        record = json.loads(index.read_text("utf8"))
        charts = {key: value for key, value in saved.items() if key != INDEX}
        expected = {"format": "pulse/local1", "charts": charts, "sounds": sounds}
        if folder.exists():
            expected["covers"] = covers
        if (
            record == expected
            and covers.keys() <= {f"art{i}_png.vtex_c" for i in range(len(sounds))}
            and "part0.cfg" in charts
            and all(re.fullmatch(r"(?:part|s[0-9]+d[0-9]+p)[0-9]+\.cfg", name) for name in charts)
            and 1 <= len(sounds) <= SOUND_SLOTS
            and all(f"slot{i}.vsnd_c" in sounds for i in range(len(sounds)))
        ):
            return saved, sounds, covers
    raise ValueError("Файлы Pulse в CS2 изменены или заняты. Проверьте pulse_local_v1 и pulse_music.")


def replace_pack(cfg, music, stage, remove):
    # Обе папки находятся на диске игры. Разметка становится доступна последней.
    moved = []
    try:
        for folder in (cfg, music, artwork_dir(cfg)):
            if folder.exists():
                backup = stage / ("old-" + folder.name)
                folder.rename(backup)
                moved.append((backup, folder))
        if not remove:
            for folder in (music, artwork_dir(cfg), cfg):
                new = stage / folder.name
                new.rename(folder)
                moved.append((folder, new))
    except OSError:
        for source, dest in reversed(moved):
            source.rename(dest)
        raise


def write_intros(tracks, waves, sounds):
    # У snd_event_point нет перемотки. Одинаковые начала сложностей используют один звук.
    slot = len(tracks)
    for track, wav in zip(tracks, waves, strict=True):
        starts = {}
        for level in track.get("levels", []):
            level.pop("intro", None)
            first = level["notes"][0][0]
            if first < 4000:
                continue
            start = first - 3000
            if start not in starts:
                if slot >= SOUND_SLOTS:
                    continue
                write_sound(wav, sounds / f"slot{slot}.vsnd_c", start)
                starts[start] = slot
                slot += 1
            level["intro"] = [starts[start], start]


def save_pack(indices, progress):
    game_closed()
    base = find_game() / "game/csgo"
    cfg = base / "cfg/pulse_local_v1"
    music = base / "sounds/pulse_music"
    art = artwork_dir(cfg)
    for folder in (base, cfg.parent, music.parent, art.parent.parent, art.parent):
        check_path(folder)
    remove = indices is None
    if remove and not cfg.exists():
        raise ValueError("В CS2 нет сохранённого набора.")
    if not remove and not indices:
        raise ValueError("Выберите хотя бы одну песню.")
    if indices and len(indices) > SOUND_SLOTS:
        raise ValueError(f"В карте доступно {SOUND_SLOTS} звуковых слотов. Выберите меньше песен.")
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
            art.parent.mkdir(parents=True, exist_ok=True)
            covers = stage / art.name
            covers.mkdir()
            tracks = []
            waves = []
            for slot, i in enumerate(indices):
                progress(f"Запись в CS2   •   {slot + 1} / {len(indices)}")
                wav = library_dir() / f"slot{i}.wav"
                check_path(wav)
                write_sound(wav, sounds / f"slot{slot}.vsnd_c")
                waves.append(wav)
                track = dict(library[i], playback="native")
                if "levels" in track:
                    track["levels"] = [dict(level) for level in track["levels"]]
                source = library_dir() / f"art{i}.png"
                if track.get("cover") and source.is_file():
                    write_cover(source, covers / f"art{slot}_png.vtex_c")
                    track["art"] = slot
                tracks.append(track)
            write_intros(tracks, waves, sounds)
            ticket = secrets.token_hex(6)
            if sum(len(part["notes"]) for track in tracks for part in track.get("levels", [])) <= 1000:
                for i, block in enumerate(packets(tracks, ticket)):
                    (charts / f"part{i}.cfg").write_bytes(block)
            else:
                for name, block in chart_files(tracks, ticket):
                    (charts / name).write_bytes(block)
            record = {"format": "pulse/local1", "charts": inventory(charts), "sounds": inventory(sounds)}
            record["covers"] = inventory(covers)
            (charts / INDEX).write_text(json.dumps(record), encoding="utf8")
            if library != get_library():
                raise RuntimeError("Фонотека изменилась во время записи. Повторите попытку.")
        game_closed()
        if verify(cfg, music) != previous:
            raise RuntimeError("Набор в CS2 изменился. Повторите попытку.")
        replace_pack(cfg, music, stage, remove)
        for folder in (cfg, music, artwork_dir(cfg)):
            backup = stage / ("old-" + folder.name)
            if backup.exists():
                shutil.rmtree(backup)
    finally:
        # При ошибке отката сохраняем резервные копии для восстановления.
        for folder in (stage / cfg.name, stage / music.name, stage / art.name):
            if folder.is_dir():
                shutil.rmtree(folder)
        if not any(stage.iterdir()):
            stage.rmdir()
