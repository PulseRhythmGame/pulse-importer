import base64
import json
import struct
import tempfile
import unittest
import wave
import zlib
from pathlib import Path
from unittest.mock import patch

import offline


class PackTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.cfg = self.root / "game/csgo/cfg/pulse_local_v1"
        self.cfg.parent.mkdir(parents=True)
        self.music = self.root / "game/csgo/sounds/pulse_music"
        self.library = [{"song": "Первый"}, {"song": "Второй"}]
        for i in range(2):
            with wave.open(str(self.root / f"slot{i}.wav"), "wb") as target:
                target.setparams((2, 2, 44100, 0, "NONE", ""))
                target.writeframes(bytes([i]) * (8000 + i * 4))
        for name, value in (
            ("get_library", self.library),
            ("library_dir", self.root),
            ("find_game", self.root),
            ("game_closed", None),
        ):
            self.enterContext(patch.object(offline, name, return_value=value))

    def save(self, indices):
        offline.save_pack(indices, lambda msg: None)

    def test_select_replace_and_remove(self):
        self.save([1, 0])
        saved = offline.verify(self.cfg, self.music)
        payload = b"".join(
            (self.cfg / f"part{i}.cfg").read_bytes().split(b"_", 5)[-1][:-2] for i in range(len(saved[0]) - 1)
        )
        raw = base64.urlsafe_b64decode(payload + b"===")
        tracks = json.loads(zlib.decompress(raw[3:], -15))["tracks"]
        self.assertEqual(tracks, [dict(t, playback="native") for t in reversed(self.library)])
        for slot, i in enumerate([1, 0]):
            data = (self.music / f"slot{slot}.vsnd_c").read_bytes()
            start = struct.unpack_from("<I", data)[0]
            self.assertEqual(data[start:], (self.root / f"slot{i}.wav").read_bytes()[44:])
            self.assertEqual(struct.unpack_from("<d", data, start - 27)[0], (2000 + i) / 44100)
        self.save([0])
        self.assertFalse((self.music / "slot1.vsnd_c").exists())
        self.save(None)
        self.assertFalse(self.music.exists())
        self.assertFalse(self.cfg.exists())
        self.assertTrue((self.root / "slot0.wav").exists())

    def test_foreign_file(self):
        self.music.mkdir(parents=True)
        foreign = self.music / "slot0.vsnd_c"
        foreign.write_bytes(b"keep")
        with self.assertRaises(ValueError):
            self.save([0])
        self.assertEqual(foreign.read_bytes(), b"keep")

    def test_edited_file(self):
        self.save([0])
        target = self.cfg / "part0.cfg"
        target.write_bytes(b"changed")
        for indices in ([1], None):
            with self.assertRaises(ValueError):
                self.save(indices)
        self.assertEqual(target.read_bytes(), b"changed")

    def test_failed_conversion(self):
        self.save([0])
        before = offline.verify(self.cfg, self.music)
        (self.root / "slot1.wav").unlink()
        with self.assertRaises(OSError):
            self.save([0, 1])
        self.assertEqual(before, offline.verify(self.cfg, self.music))

    def test_rollback(self):
        self.save([0])
        before = offline.verify(self.cfg, self.music)
        rename = Path.rename

        def fail(path, dest):
            if dest == self.cfg and path.name == self.cfg.name:
                raise PermissionError()
            return rename(path, dest)

        with patch.object(Path, "rename", fail), self.assertRaises(PermissionError):
            self.save([1])
        self.assertEqual(before, offline.verify(self.cfg, self.music))

    def test_cs2_started_during_write(self):
        with (
            patch.object(offline, "game_closed", side_effect=[None, RuntimeError()]),
            self.assertRaises(RuntimeError),
        ):
            self.save([1])
        self.assertFalse(self.cfg.exists())
        self.assertFalse(self.music.exists())
