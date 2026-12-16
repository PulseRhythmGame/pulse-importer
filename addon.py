import json
import os
import re
import shutil
import subprocess
import tempfile
import uuid
from pathlib import Path

from library import MANIFEST, game_closed, read_manifest, steam_dir
from music import read_song
from workshop import ITEM, SCRIPT, STYLE, get_source, unpack

ADDON = "pulse_imported"


def get_library(game):
    folder = game / "game/csgo_addons" / ADDON
    return read_manifest(folder)


def compile_asset(game, source, dest, path, output):
    tool = game / "game/bin/win64/resourcecompiler.exe"
    result = subprocess.run(
        [tool, "-game", game / "game/csgo", "-addon", source.name, "-f", "-i", source / path],
        capture_output=True,
        check=False,
        timeout=240,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    if (
        result.returncode
        or not (dest / output).is_file()
        or not re.search(rb"\b[1-9]\d* compiled, 0 failed", result.stdout)
    ):
        details = (result.stdout + result.stderr).decode(errors="replace").splitlines()
        reason = next((line for line in details if "error" in line.lower()), "Проверьте Workshop Tools.")
        raise RuntimeError(f"Ошибка сборки {path}. {reason[:190]}")


def write_sources(source, dest, tracks, build):
    pack = json.dumps(
        {"format": "pulse/1", "tracks": tracks}, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    )
    if len(pack.encode("utf8")) > 24 * 1024 * 1024:
        raise ValueError("Разметка занимает больше 24 МБ. Выберите меньше карт.")
    (dest / MANIFEST).write_text(pack, encoding="utf8")
    script = get_source(dest / (SCRIPT + ".vjs_c"), b"import {")
    call = "Instance.GetSaveData()"
    if script.count(call) != 1 or script.count("raw.length<=950000") != 1:
        raise ValueError("Изменился формат загрузки Pulse.")
    script = script.replace("raw.length<=950000", "raw.length<=25165824")
    css = get_source(dest / (STYLE + ".vcss_c"), b".Root,")
    if any(t["cover"] for t in tracks):
        anchor = 'tracks.push({song,durationMs,levels,prefix:"Pulse.Pack"+i+"Gain"})'
        if script.count(anchor) != 1:
            raise ValueError("Изменился формат обложек Pulse.")
        script = script.replace(
            anchor, anchor + "\n                if(item.cover) imagesByTitle.set(song,i+6)"
        )
        for i, track in enumerate(tracks):
            if track["cover"]:
                css += f'\n.Cover{i + 6} {{ background-image: url("file://{{images}}/custom_game/art{i}.png"); background-size: cover; background-position: center; }}'
                if build == "contour":
                    css += f'\n.Sound{i + 6} {{ opacity-mask: url("s2r://panorama/images/custom_game/beat_grid_png.vtex"); }}'
        path = source / (STYLE + ".css")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(css, encoding="utf8")
    path = source / (SCRIPT + ".js")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(script.replace(call, json.dumps(pack)), encoding="utf8")


def install(game, files, progress=print, *, replace=False):
    game_closed()
    if not files:
        raise ValueError("Добавьте карты .osz")
    if not (game / "game/bin/win64/resourcecompiler.exe").is_file():
        raise FileNotFoundError("Нужны Counter-Strike 2 Workshop Tools в Steam.")
    workshop = game.parents[1] / "workshop/content/730" / ITEM
    if not (workshop / f"{ITEM}_dir.vpk").is_file():
        raise FileNotFoundError("Подпишитесь на Pulse в Мастерской и дождитесь загрузки.")
    old = game / "game/csgo_addons" / ADDON
    existing = get_library(game)
    tracks = [] if replace else existing.copy()
    content = game / "content/csgo_addons"
    content.mkdir(parents=True, exist_ok=True)
    old.parent.mkdir(parents=True, exist_ok=True)
    name = "pulse_build_" + uuid.uuid4().hex[:12]
    with tempfile.TemporaryDirectory(dir=content, prefix=name) as temp:
        source = Path(temp)
        stage = old.parent / source.name
        stage.mkdir()
        try:
            progress("Проверяем файлы подписки")
            build = unpack(workshop, stage)
            music = "sounds/pulse_music"
            art = "panorama/images/custom_game"
            for rel in (music, art):
                (source / rel).mkdir(parents=True, exist_ok=True)
                (stage / rel).mkdir(parents=True, exist_ok=True)
            for i, track in enumerate(tracks):
                sound = f"{music}/slot{i}.vsnd_c"
                shutil.copyfile(old / sound, stage / sound)
                if track["cover"]:
                    image = f"{art}/art{i}.png"
                    shutil.copyfile(old / image, source / image)
            for number, path in enumerate(files, 1):
                progress(f"{number} / {len(files)}    {path.name}")
                i = len(tracks)
                wav = f"{music}/slot{i}.wav"
                png = f"{art}/art{i}.png"
                try:
                    song = read_song(path, source / wav, source / png)
                except Exception as exc:
                    raise ValueError(f"{path.name} — {exc}") from exc
                if any(t["audioId"] == song["audioId"] for t in tracks):
                    continue
                if i >= 32:
                    raise ValueError("В фонотеке помещается 32 песни. Выберите замену списка.")
                tracks.append(song)
                compile_asset(game, source, stage, wav, f"{music}/slot{i}.vsnd_c")
            if not replace and len(existing) == len(tracks):
                raise ValueError("Эти песни уже есть в фонотеке.")
            progress("Собираем фонотеку")
            write_sources(source, stage, tracks, build)
            if (source / (STYLE + ".css")).is_file():
                compile_asset(game, source, stage, STYLE + ".css", STYLE + ".vcss_c")
                for i, track in enumerate(tracks):
                    if track["cover"]:
                        png = f"{art}/art{i}.png"
                        if not (stage / f"{art}/art{i}_png.vtex_c").is_file():
                            raise ValueError("Не удалось собрать обложку")
                        shutil.copyfile(source / png, stage / png)
            compile_asset(game, source, stage, SCRIPT + ".js", SCRIPT + ".vjs_c")
            game_closed()
            if get_library(game) != existing:
                raise RuntimeError("Фонотека изменилась во время сборки. Попробуйте ещё раз.")
            backup = old.with_name(source.name + "_previous")
            if existing:
                old.rename(backup)
            try:
                stage.rename(old)
            except OSError:
                if existing:
                    backup.rename(old)
                raise
            if existing:
                # Храним предыдущую версию вне папок аддонов, включая добавленные вручную файлы.
                backups = Path(os.environ["LOCALAPPDATA"]) / "PulseImporter/Backups"
                try:
                    backups.mkdir(parents=True, exist_ok=True)
                    shutil.move(str(backup), str(backups / backup.name))
                except OSError:
                    progress("Предыдущая копия осталась в " + str(backup))
        finally:
            if stage.exists():
                shutil.rmtree(stage)
    return tracks


def launch(game):
    game_closed()
    if not get_library(game):
        raise ValueError("Сначала добавьте карты")
    steam = steam_dir() / "steam.exe"
    subprocess.Popen(
        [
            steam,
            "-applaunch",
            "730",
            "-tools",
            "-addon",
            ADDON,
            "+game_type",
            "0",
            "+game_mode",
            "0",
            "+map_workshop",
            ADDON,
            "pulse_arena",
        ]
    )
