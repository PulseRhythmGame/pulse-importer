import itertools
import math
from bisect import bisect_right


def blend(a, b, t):
    return tuple(x + (y - x) * t for x, y in zip(a, b))


def bezier(points):
    if len(points) <= 2:
        return points
    if len(points) > 32:
        return points
    result = []
    for i in range(41):
        row = points
        while len(row) > 1:
            row = [blend(a, b, i / 40) for a, b in itertools.pairwise(row)]
        result.append(row[0])
    return result


def curve(kind, points):
    if kind == "P" and len(points) == 3:
        a, b, c = [complex(*p) for p in points]
        u, v = b - a, c - a
        cross = (u.conjugate() * v).imag
        if cross:
            center = a + 0.5j * (abs(v) ** 2 * u - abs(u) ** 2 * v) / cross
            ratio = (c - center) / (a - center)
            angle = math.atan2(ratio.imag, ratio.real) % math.tau
            if cross < 0:
                angle -= math.tau
            arc = [
                center + (a - center) * complex(math.cos(angle * i / 80), math.sin(angle * i / 80))
                for i in range(81)
            ]
            return [(p.real, p.imag) for p in arc]
    if kind == "L":
        return points
    if kind == "C":
        extended = [points[0], *points, points[-1]]
        return [
            tuple(
                0.5
                * (2 * b + (c - a) * t + (2 * a - 5 * b + 4 * c - d) * t * t + (3 * b - a - 3 * c + d) * t**3)
                for a, b, c, d in zip(*extended[i : i + 4])
            )
            for i in range(len(points) - 1)
            for t in (k / 24 for k in range(24))
        ] + points[-1:]
    path = []
    start = 0
    for i in range(1, len(points)):
        if points[i] == points[i - 1]:
            path.extend(bezier(points[start:i]))
            start = i
    return path + bezier(points[start:])


def world(x, y):
    return [
        round(96 + (max(0, min(512, x)) - 256) * 0.32, 2),
        round(74 - (max(0, min(384, y)) - 192) * 0.26, 2),
    ]


def slider(fields, timing, multiplier):
    start = int(fields[2])
    beat, speed = 500, 1
    for stamp, value in timing:
        if stamp > start:
            break
        if value > 0:
            beat, speed = value, 1
        elif value < 0:
            speed = min(10, max(0.1, -100 / value))
    count, length = int(fields[6]), float(fields[7])
    span = beat * length / (100 * multiplier * speed)
    if span * count < 205 or span * count > 900000 or count > 256:
        return []
    kind, *coords = fields[5].split("|")
    if len(coords) > 512:
        return []
    points = [(int(fields[0]), int(fields[1]))] + [tuple(map(float, s.split(":"))) for s in coords]
    path = curve(kind, points)
    clean = [path[0]]
    distances = [0]
    for point in path[1:]:
        distance = math.dist(clean[-1], point)
        if distance > 0.001:
            distances.append(distances[-1] + distance)
            clean.append(point)
    if len(clean) < 2:
        return []

    def sample(ms):
        d = (1 - abs((ms / span) % 2 - 1)) * length
        i = min(len(clean) - 1, bisect_right(distances, d))
        t = (d - distances[i - 1]) / (distances[i] - distances[i - 1])
        return world(*blend(clean[i - 1], clean[i], t))

    result = []
    prev = 0
    steps = max(1, math.ceil(span / 620))
    for k in range(1, count * steps + 1):
        end = round(k * span / steps)
        if end - prev < 195 or 0 < round(count * span) - end < 195:
            continue
        samples = max(4, math.ceil((end - prev) / 42))
        line = [sample(prev + (end - prev) * j / samples) for j in range(samples + 1)]
        result.append([start + end, *line[-1], line])
        prev = end
    return result
