import csv
import hashlib
import io
import wave
import zipfile
from pathlib import PurePosixPath

import miniaudio
from PIL import Image, ImageOps

from charts import make_level, parse_chart

MB = 1024 * 1024
RATE = 44100


def key(name):
    path = PurePosixPath(name.replace("\\", "/"))
    if path.is_absolute() or ".." in path.parts or ":" in name or not path.name:
        raise ValueError("Недопустимый путь внутри .osz")
    return str(path).casefold()


def read_entry(archive, item, limit):
    if not 0 < item.file_size <= limit:
        raise ValueError("Неверный размер файла в архиве")
    with archive.open(item) as source:
        data = source.read(limit + 1)
    if len(data) != item.file_size:
        raise ValueError("Повреждённый архив")
    return data


def write_audio(data, target, delay):
    if delay < 0 or delay > 2200:
        raise ValueError("Некорректное начало трека")
    frames = round(delay * RATE / 1000)
    with wave.open(str(target), "wb") as out:
        out.setparams((2, 2, RATE, 0, "NONE", ""))
        out.writeframesraw(bytes(frames * 4))
        for chunk in miniaudio.stream_memory(data, nchannels=2, sample_rate=RATE, frames_to_read=16384):
            frames += len(chunk) // 2
            if frames > RATE * 1800:
                raise ValueError("Максимальная длина трека с отсчётом — 30 минут")
            out.writeframesraw(chunk.tobytes())
    if frames < RATE:
        raise ValueError("Аудиозапись короче секунды")
    return round(frames * 1000 / RATE)


def cover(archive, files, parent, text, target):
    section = text.partition("[Events]")[2].split("\n[", 1)[0]
    try:
        for row in csv.reader(section.splitlines(), skipinitialspace=True):
            if len(row) < 3 or row[0].lower() not in ("0", "background"):
                continue
            entry = files.get(key(str(parent / key(row[2]))))
            if not entry:
                return False
            data = read_entry(archive, entry, 16 * MB)
            with Image.open(io.BytesIO(data), formats=["PNG", "JPEG", "WEBP"]) as img:
                if img.width * img.height > 24000000:
                    return False
                ImageOps.fit(img.convert("RGB"), (1280, 720), Image.Resampling.LANCZOS).save(target)
            return True
    except (ValueError, OSError, csv.Error, Image.DecompressionBombError):
        return False
    return False


def read_song(path, wav, image):
    if path.suffix.lower() != ".osz" or path.stat().st_size > 256 * MB:
        raise ValueError("Нужен файл .osz до 256 МБ")
    with zipfile.ZipFile(path) as archive:
        if len(archive.infolist()) > 8192:
            raise ValueError("Слишком много файлов в архиве")
        files = {}
        for item in archive.infolist():
            if item.is_dir():
                continue
            name = key(item.filename)
            if name in files:
                raise ValueError("Повторяющееся имя внутри архива")
            files[name] = item
        charts = []
        size = 0
        count = 0
        for name, item in files.items():
            if not name.endswith(".osu"):
                continue
            size += item.file_size
            if size > 16 * MB or len(charts) >= 64:
                raise ValueError("В одном наборе допускается до 64 сложностей и 16 МБ разметки")
            text = read_entry(archive, item, 4 * MB).decode("utf-8-sig")
            parsed = parse_chart(text)
            if not parsed:
                continue
            meta, notes = parsed
            count += sum(len(note[3]) if len(note) > 3 else 1 for note in notes)
            if count > 300000:
                raise ValueError("Слишком много точек в наборе")
            parent = PurePosixPath(name).parent
            audio = key(str(parent / key(meta["AudioFilename"].strip('"'))))
            charts.append((meta, notes, text, parent, audio))
        if not charts:
            raise ValueError("В архиве нет сложностей osu!standard")
        first, _, text, parent, audio = charts[0]
        if any(c[4] != audio for c in charts):
            raise ValueError("В одном архиве обнаружены разные песни")
        if audio not in files or not audio.endswith((".mp3", ".ogg", ".wav")):
            raise ValueError("В наборе нет указанного MP3, OGG или WAV")
        data = read_entry(archive, files[audio], 64 * MB)
        delay = max(0, 2200 - min(c[1][0][0] for c in charts))
        duration = write_audio(data, wav, delay)
        levels = [make_level(m, notes, txt, delay, duration) for m, notes, txt, _, _ in charts]
        title = " · ".join(filter(None, (first.get("Artist"), first.get("Title")))) or path.stem
        return {
            "song": title[:240],
            "durationMs": duration,
            "levels": levels,
            "audioId": hashlib.sha256(data).hexdigest(),
            "cover": cover(archive, files, parent, text, image),
        }
