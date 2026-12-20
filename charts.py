import collections
import math

import rosu_pp_py

from hitsounds import hit_events, sounds_for
from sliders import slider, world


def describe(text):
    tags = {}
    section = ""
    tempi = collections.Counter()
    for line in text.splitlines():
        if line.startswith("["):
            section = line.strip()
            if section == "[HitObjects]":
                break
        elif section == "[TimingPoints]" and "," in line:
            try:
                duration = float(line.split(",")[1])
                if duration > 0 and math.isfinite(duration):
                    tempi[round(60000 / duration)] += 1
            except (ValueError, OverflowError):
                continue
        elif section in ("[Metadata]", "[General]", "[Difficulty]") and ":" in line:
            key, _, value = line.partition(":")
            tags[key.strip()] = value.strip()
    result = {"bpm": tempi.most_common(1)[0][0] if tempi else 0, "mode": "osu"}
    for key, field in [
        ("Creator", "mapper"),
        ("Source", "source"),
        ("Tags", "tags"),
        ("TitleUnicode", "nativeTitle"),
        ("ArtistUnicode", "nativeArtist"),
    ]:
        if tags.get(key):
            result[field] = tags[key][:320]
    for key, field in [("BeatmapID", "id"), ("BeatmapSetID", "set")]:
        value = tags.get(key, "")
        if value.isascii() and value.isdigit() and len(value) <= 10:
            result[field] = int(value)
    for key, field in [
        ("CircleSize", "cs"),
        ("OverallDifficulty", "od"),
        ("ApproachRate", "ar"),
        ("HPDrainRate", "hp"),
    ]:
        try:
            n = float(tags.get(key, tags.get("OverallDifficulty", 5) if field == "ar" else 5))
            result[field] = n if math.isfinite(n) else 5
        except ValueError:
            result[field] = 5
    try:
        beatmap = rosu_pp_py.Beatmap(content=text)
        if not beatmap.is_suspicious():
            stars = rosu_pp_py.Difficulty().calculate(beatmap).stars
            if math.isfinite(stars) and stars > 0:
                result["stars"] = max(0.01, round(stars, 2))
    except (ValueError, RuntimeError, OverflowError):
        pass
    return result


def tempo_map(text, delay):
    section = False
    points = []
    for line in text.splitlines():
        if line.startswith("["):
            if section:
                break
            section = line.strip() == "[TimingPoints]"
        elif section and "," in line:
            fields = line.split(",")
            try:
                start, beat = map(float, fields[:2])
                if 80 <= beat <= 5000 and math.isfinite(start) and abs(start) < 3600000:
                    point = [round(start + delay), round(beat, 4)]
                    if not points or point[0] != points[-1][0]:
                        points.append(point)
                    else:
                        points[-1] = point
            except (ValueError, OverflowError):
                continue
    return sorted(points)


def parse_chart(text):
    section = ""
    meta = {}
    objects = []
    starts = set()
    after_spinner = False
    budget = 0
    timing = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("//"):
            continue
        if line.startswith("["):
            section = line
        elif section in ("[General]", "[Metadata]", "[Difficulty]"):
            key, _, value = line.partition(":")
            meta[key.strip()] = value.strip()
        elif section == "[TimingPoints]":
            if len(timing) >= 4096:
                raise ValueError("Слишком много смен темпа")
            timing.append(tuple(map(float, line.split(",")[:2])))
        elif section == "[HitObjects]":
            if meta.get("Mode", "0") != "0":
                return None
            if len(line) > 16384:
                raise ValueError("Слишком длинная строка карты")
            x, y, time, flags = map(int, line.split(",")[:4])
            if flags & 8:
                after_spinner = True
                continue
            if not flags & 3 or time < 0:
                continue
            while objects and len(objects[-1]) == 4 and time - objects[-1][0] < 130:
                objects.pop()
            if len(objects) >= 30000:
                raise ValueError("Слишком много нот в карте")
            if time > 1800000:
                raise ValueError("Карта длиннее 30 минут")
            if after_spinner or flags & 4:
                starts.add(time)
            after_spinner = False
            objects.append([time, *world(x, y)])
            if flags & 2:
                fields = line.split(",")
                count = int(fields[6])
                if not 1 <= count <= 256 or not 0 < float(meta.get("SliderMultiplier", 1.4)) <= 100:
                    raise ValueError("Некорректный слайдер")
                budget += count + len(fields[5])
                if budget > 350000:
                    raise ValueError("Слишком много повторов в карте")
                objects.extend(slider(fields, timing, float(meta.get("SliderMultiplier", 1.4))))
    if meta.get("Mode", "0") != "0" or not objects:
        return None
    objects.sort(key=lambda note: note[0])
    meta["combo_starts"] = starts
    return meta, objects


def make_level(meta, objects, text, delay, duration):
    chart = []
    combos = []
    new_combo = True
    for i, (stamp, x, z, *route) in enumerate(objects):
        if not route and stamp in meta["combo_starts"]:
            new_combo = True
        if route and (
            not chart or chart[-1][0] != objects[i - 1][0] + delay or stamp - objects[i - 1][0] > 740
        ):
            route = []
        time = stamp + delay
        if chart and time <= chart[-1][0] or len(chart) >= 8 and time - chart[-8][0] <= 885:
            continue
        if new_combo and not route:
            combos.append(len(chart))
            new_combo = False
        chart.append([time, x, z, *route])
    if len(chart) > 16000 or chart[-1][0] > duration + 100:
        raise ValueError("Разметка слишком длинная для этого трека")
    return dict(
        describe(text),
        name=meta.get("Version", "Normal").strip()[:150] or "Normal",
        tempo=tempo_map(text, delay),
        notes=chart,
        combos=combos,
        sounds=sounds_for(chart, hit_events(text), delay),
    )
