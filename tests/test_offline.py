import base64
import json
import struct
import tempfile
import unittest
import wave
import zlib
from pathlib import Path
from unittest.mock import patch

from PIL import Image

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

    def test_large_pack(self):
        for i in range(2, 40):
            (self.root / f"slot{i}.wav").write_bytes((self.root / "slot0.wav").read_bytes())
            self.library.append({"song": str(i)})
        for song in self.library:
            song["levels"] = [{"name": "Easy", "notes": [[i * 200, 1, 2] for i in range(50)]}]
        self.save(list(range(len(self.library))))
        _, sounds, _ = offline.verify(self.cfg, self.music)
        self.assertEqual(len(sounds), 40)

        def unpack(prefix):
            parts = []
            while (file := self.cfg / f"{prefix}{len(parts)}.cfg").is_file():
                parts.append(file.read_bytes().split(b"_", 5)[-1][:-2])
            raw = base64.urlsafe_b64decode(b"".join(parts) + b"===")
            return json.loads(zlib.decompress(raw[3:], -15))

        catalog = unpack("part")
        self.assertEqual(catalog["format"], "pulse/2")
        self.assertEqual(len(catalog["tracks"]), 40)
        self.assertEqual(catalog["tracks"][-1]["levels"], [{"name": "Easy", "count": 50}])
        self.assertEqual(unpack("s39d0p")["notes"], self.library[39]["levels"][0]["notes"])
        self.save([39])
        self.assertFalse((self.cfg / "s39d0p0.cfg").exists())
        self.save(None)
        self.assertFalse(self.cfg.exists())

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

    def test_skip_intro_keeps_full_track_and_reuses_identical_starts(self):
        samples = b"".join(bytes([i]) * (44100 * 4) for i in range(10))
        with wave.open(str(self.root / "slot1.wav"), "wb") as target:
            target.setparams((2, 2, 44100, 0, "NONE", ""))
            target.writeframes(samples)
        levels = [{"notes": [[time, 0, 0]]} for time in (2200, 4000, 4000, 8000)]
        self.library[1]["levels"] = levels
        self.save([1])
        saved, sounds, _ = offline.verify(self.cfg, self.music)
        self.assertEqual(len(sounds), 3)
        payload = b"".join(
            (self.cfg / f"part{i}.cfg").read_bytes().split(b"_", 5)[-1][:-2] for i in range(len(saved) - 1)
        )
        raw = base64.urlsafe_b64decode(payload + b"===")
        result = json.loads(zlib.decompress(raw[3:], -15))["tracks"][0]["levels"]
        self.assertEqual([level.get("intro") for level in result], [None, [1, 1000], [1, 1000], [2, 5000]])
        self.assertFalse(any("intro" in level for level in levels))
        for i, second in enumerate((0, 1, 5)):
            data = (self.music / f"slot{i}.vsnd_c").read_bytes()
            self.assertEqual(data[struct.unpack_from("<I", data)[0]:], samples[second * 44100 * 4:])
        self.save(None)
        with patch.object(offline, "SOUND_SLOTS", 1):
            self.save([1])
        self.assertEqual(len(offline.verify(self.cfg, self.music)[1]), 1)
        self.save(None)
        self.assertFalse(self.music.exists())

    def test_cover_tracks_reordering_and_cleanup(self):
        self.library[1]["cover"] = True
        Image.new("RGB", (1280, 720), "purple").save(self.root / "art1.png")
        self.save([1, 0])
        folder = offline.artwork_dir(self.cfg)
        data = (folder / "art0_png.vtex_c").read_bytes()
        offset = struct.unpack_from("<I", data)[0]
        self.assertEqual(data[offset:offset + 4], bytes.fromhex("89504e47"))
        self.save([0, 1])
        self.assertFalse((folder / "art0_png.vtex_c").exists())
        self.assertEqual((folder / "art1_png.vtex_c").read_bytes(), data)
        self.save(None)
        self.assertFalse(folder.exists())

    def test_foreign_cover(self):
        folder = offline.artwork_dir(self.cfg)
        folder.mkdir(parents=True)
        other = folder / "art0_png.vtex_c"
        other.write_bytes(b"keep")
        with self.assertRaises(ValueError):
            self.save([0])
        self.assertEqual(other.read_bytes(), b"keep")

    def test_upgrade_legacy_pack(self):
        self.save([0])
        offline.artwork_dir(self.cfg).rmdir()
        index = self.cfg / offline.INDEX
        record = json.loads(index.read_text("utf8"))
        del record["covers"]
        index.write_text(json.dumps(record), "utf8")
        self.save([1])
        self.assertIn("covers", json.loads(index.read_text("utf8")))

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
