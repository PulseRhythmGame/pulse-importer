"""Запуск карты из Steam и приём команд воспроизведения."""

import re
import subprocess
import time
from contextlib import ExitStack, closing

from library import (
    ITEM,
    find_game,
    game_closed,
    game_running,
    get_library,
    library_dir,
    steam_dir,
)
from playback import Playback
from transfer import exchange


def launch():
    subprocess.Popen(
        [
            steam_dir() / "steam.exe",
            "-applaunch",
            "730",
            "-condebug",
            "+game_type",
            "0",
            "+game_mode",
            "0",
            "+map_workshop",
            ITEM,
            "pulse_arena",
        ]
    )


def signals(path, ticket, stop):
    marker = re.compile(
        rb"^(?:[0-9/: ]+)?\[cs_script\] PULSE1 " + ticket.encode("ascii") + rb" ([^\r\n]{1,256})\r?\n$"
    )
    start = check = time.monotonic()
    running = False
    ready = False
    with ExitStack() as stack:
        log = None
        while not stop.is_set():
            now = time.monotonic()
            if now >= check:
                active = game_running()
                if not active and running:
                    return
                running = active
                check = now + 2
                if not ready and now - start > 240:
                    raise RuntimeError("Pulse не получил песни. Проверьте подписку на Pulse — Rhythm Game.")
            if log is None:
                if not running or not path.is_file():
                    stop.wait(0.1)
                    continue
                log = stack.enter_context(path.open("rb"))
                log.seek(max(0, path.stat().st_size - 524288))
            pos = log.tell()
            line = log.readline(8192)
            if not line:
                if pos > path.stat().st_size:
                    log.seek(0)
                stop.wait(0.005)
                continue
            if len(line) < 8192 and not line.endswith(b"\n"):
                log.seek(pos)
                stop.wait(0.01)
                continue
            match = marker.fullmatch(line)
            if match:
                if match[1].startswith(b"error "):
                    raise RuntimeError("Pulse не смог прочитать разметку. Попробуйте выбрать один трек.")
                if not re.fullmatch(rb"[a-z0-9. ]{1,80}", match[1]):
                    continue
                parts = match[1].decode("ascii").split()
                if parts and parts[0] == "ready":
                    ready = True
                yield parts


def run(indices, stop, progress):
    game_closed()
    cfg = find_game() / "game/csgo/cfg"
    folder = library_dir()
    library = get_library()
    tracks = [library[i] for i in indices]
    paths = [folder / f"slot{i}.wav" for i in indices]
    if not tracks or not all(path.is_file() for path in paths):
        raise ValueError("Добавьте песни в фонотеку.")
    player = Playback(paths)
    try:
        with ExitStack() as files:
            ticket = files.enter_context(exchange(cfg, tracks))
            launch()
            progress("Запускаем CS2 через Steam…")
            with closing(signals(cfg.parent / "console.log", ticket, stop)) as stream:
                for parts in stream:
                    if parts[:1] == ["loading"]:
                        progress("Передаём песни в Pulse…")
                    elif parts[:1] == ["ready"]:
                        files.close()
                        if parts[1:] != [str(len(tracks))]:
                            raise RuntimeError("Карта приняла не все песни. Попробуйте выбрать один трек.")
                        progress("Фонотека загружена. Оставьте это окно открытым.")
                    elif parts[:1] == ["play"]:
                        player.command(parts)
                        progress("Музыка играет в Pulse")
                    elif parts[:1] == ["stop"]:
                        player.stop()
                        progress("Ожидаем следующую песню…")
                    else:
                        player.command(parts)
    finally:
        player.stop()
