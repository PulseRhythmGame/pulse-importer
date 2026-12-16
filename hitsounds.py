from bisect import bisect_right
from collections import defaultdict


def sample_id(value, fallback):
    return int(value) if value in ("1", "2", "3") else fallback


def number(value, default=0):
    return int(value) if value.isascii() and value.isdigit() and len(value) < 5 else default


def hit_events(text):
    section = ""
    default = 1
    timing = [(-float("inf"), 1, 100, 500, 1)]
    multiplier = 1.4
    objects = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("//"):
            continue
        if line.startswith("["):
            section = line
        elif section == "[General]" and line.startswith("SampleSet:"):
            default = {"soft": 2, "drum": 3}.get(line.partition(":")[2].strip().lower(), 1)
            timing[0] = (timing[0][0], default, 100, 500, 1)
        elif section == "[Difficulty]" and line.startswith("SliderMultiplier:"):
            multiplier = float(line.partition(":")[2])
        elif section == "[TimingPoints]":
            fields = line.split(",") + [""] * 8
            stamp, length = map(float, fields[:2])
            beat = length if length > 0 else timing[-1][3]
            speed = min(10, max(0.1, -100 / length)) if length < 0 else 1
            timing.append((stamp, sample_id(fields[3], default), number(fields[5], 100), beat, speed))
        elif section == "[HitObjects]":
            objects.append(line.split(",") + [""] * 12)
    times = [entry[0] for entry in timing]
    events = defaultdict(dict)
    for fields in objects:
        start, flags = map(int, fields[2:4])
        if start < 0 or not flags & 3:
            continue
        slide = flags & 2
        sample = (fields[10] if slide else fields[5]).split(":") + [""] * 4
        count = number(fields[6]) if slide else 0
        if count > 256:
            count = 0
        span = 0
        if count:
            _, _, _, beat, speed = timing[bisect_right(times, start) - 1]
            span = beat * float(fields[7]) / (100 * multiplier * speed)
        masks = fields[8].split("|") if slide else []
        banks = fields[9].split("|") if slide else []
        for edge in range(count + 1):
            t = start + round(edge * span)
            _, bank, volume, _, _ = timing[bisect_right(times, t) - 1]
            pair = (banks[edge] if edge < len(banks) else "").split(":") + ["", ""]
            normal = sample_id(pair[0], sample_id(sample[0], bank))
            extra = sample_id(pair[1], sample_id(sample[1], normal))
            mask = number(masks[edge], number(fields[4])) if edge < len(masks) else number(fields[4])
            gain = min(100, number(sample[3]) or volume)
            events[t][bool(edge)] = normal | (extra << 2) | ((mask & 14) << 3) | (gain << 7)
    return events


def sounds_for(notes, events, delay):
    sounds = []
    for row in notes:
        t = row[0] - delay
        end = bool(row[3:])
        value = events.get(t, {}).get(end)
        if value is None and end:
            value = next(
                (events.get(t + d, {}).get(True) for d in (-1, 1) if True in events.get(t + d, {})), None
            )
        sounds.append(value if value is not None else (70 << 7) | 5)
    return sounds
