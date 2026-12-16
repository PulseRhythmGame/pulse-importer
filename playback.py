"""Воспроизведение локального WAV по меткам времени от карты."""

import time
import wave
from collections import deque

import miniaudio


class Playback:
    def __init__(self, paths):
        self.paths = paths
        self.clock = deque(maxlen=22)
        self.device = None
        self.last = 0

    def stop(self):
        if self.device:
            self.device.close()
            self.device = None
        self.clock.clear()

    def stream(self, path, hz):
        with wave.open(str(path), "rb") as sound:
            if sound.getparams()[:3] != (2, 2, 44100):
                raise ValueError("Неверный формат WAV.")
            frames = yield b""
            while True:
                now = time.perf_counter()
                if not self.clock or now - self.last > 0.6:
                    frames = yield bytes(4 * frames)
                    continue
                target = max(0, round((now - min(self.clock)) * hz))
                if target >= sound.getnframes():
                    return
                if abs(target - sound.tell()) > hz * 0.04:
                    sound.setpos(target)
                data = sound.readframes(frames)
                frames = yield data.ljust(4 * frames, b"\0")

    def command(self, parts):
        now = time.perf_counter()
        if parts == ["stop"]:
            self.stop()
        elif len(parts) == 2 and parts[0] == "at" and parts[1].isdigit() and len(parts[1]) <= 7:
            if self.device:
                self.clock.append(now - int(parts[1]) / 1000)
                self.last = now
        elif len(parts) == 4 and parts[0] == "play":
            slot, volume, rate = parts[1:]
            if not (slot.isdigit() and len(slot) <= 2 and int(slot) < len(self.paths)):
                return
            if rate not in ("0.75", "1", "1.5") or volume not in {str(i) for i in range(1, 11)}:
                return
            self.stop()
            self.clock.append(now)
            self.last = now
            hz = int(44100 * float(rate))
            stream = self.stream(self.paths[int(slot)], hz)
            next(stream)
            self.device = miniaudio.PlaybackDevice(sample_rate=hz, buffersize_msec=24, app_name="Pulse")
            miniaudio.lib.ma_device_set_master_volume(self.device._device, (int(volume) / 10) ** 2)
            self.device.start(stream)
