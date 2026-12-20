import io
import json
import tempfile
import unittest
import wave
import zipfile
from pathlib import Path
from unittest.mock import patch

from PIL import Image

import addon
import library
from music import key, read_song
from workshop import ITEM, unpack

CHART = """osu file format v14
[General]
AudioFilename: test.wav
Mode: 0

[Metadata]
Title: Sunny
Artist: Pulse
Version: Easy
Creator: Example
[Difficulty]
SliderMultiplier: 1.4
[Events]
0,0,"bg.png",0,0
[TimingPoints]
0,500,4,1,1,80,1,0
[HitObjects]
128,128,1000,1,0,0:0:0:0:
224,120,1600,2,0,L|364:120,1,140
400,100,2500,1,0,0:0:0:0:
"""


class ImportTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.archive = self.root / "sample.osz"
        isolated = patch.dict("os.environ", LOCALAPPDATA=str(self.root))
        isolated.start()
        self.addCleanup(isolated.stop)

    def make(self, chart=CHART, seconds=3):
        audio = io.BytesIO()
        with wave.open(audio, "wb") as w:
            w.setparams((1, 2, 44100, 0, "NONE", ""))
            w.writeframes(bytes(44100 * 2 * seconds))
        art = io.BytesIO()
        Image.new("RGB", (72, 48), "navy").save(art, format="PNG")
        with zipfile.ZipFile(self.archive, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("Maps/A.osu", chart)
            z.writestr("Maps/B.osu", chart.replace("Easy", "Hard"))
            z.writestr("Maps/Test.WAV", audio.getvalue())
            z.writestr("Maps/bg.png", art.getvalue())

    def read(self):
        return read_song(self.archive, self.root / "music.wav", self.root / "art.png")

    def test_combo_boundaries(self):
        self.make(CHART.replace("1600,2,", "1600,22,").replace(
            "400,100,2500", "256,192,2180,8,0,2400\n400,100,2500"
        ))
        self.assertEqual(self.read()["levels"][0]["combos"], [0, 1, 3])

    def test_upgrade_old_combos_without_replacing_audio(self):
        self.make()
        tracks = library.install([self.archive], lambda msg: None)
        folder = library.library_dir()
        manifest = folder / library.MANIFEST
        pack = json.loads(manifest.read_text("utf8"))
        for level in pack["tracks"][0]["levels"]:
            del level["combos"]
            self.assertGreater(level.pop("stars"), 0)
        manifest.write_text(json.dumps(pack), "utf8")
        stamp = (folder / "slot0.wav").stat().st_mtime_ns
        self.assertEqual(library.install([self.archive], lambda msg: None), tracks)
        self.assertEqual((folder / "slot0.wav").stat().st_mtime_ns, stamp)
        self.assertEqual(library.get_library(), tracks)

    def test_timing_sliders_and_art(self):
        self.make()
        song = self.read()
        self.assertEqual(song["durationMs"], 4200)
        self.assertEqual([level["name"] for level in song["levels"]], ["Easy", "Hard"])
        level = song["levels"][0]
        self.assertEqual([n[0] for n in level["notes"]], [2200, 2800, 3300, 3700])
        self.assertGreater(len(level["notes"][2][3]), 2)
        self.assertEqual(level["tempo"], [[1200, 500.0]])
        self.assertTrue(song["cover"])
        with Image.open(self.root / "art.png") as img:
            self.assertEqual(img.size, (1280, 720))

    @patch("library.subprocess.Popen", side_effect=AssertionError("unexpected process"))
    def test_offline_import(self, popen):
        self.make()
        songs = library.install([self.archive, self.archive], lambda msg: None)
        self.assertEqual(len(songs), 1)
        self.assertEqual(library.get_library(), songs)
        folder = library.library_dir()
        self.assertEqual({p.name for p in folder.iterdir()}, {"slot0.wav", "art0.png", library.MANIFEST})
        with wave.open(str(folder / "slot0.wav")) as audio:
            self.assertEqual(audio.getnframes(), 44100 * 42 // 10)
        popen.assert_not_called()

    def test_failed_import_and_replace(self):
        self.make()
        first = library.install([self.archive], lambda msg: None)
        self.make(CHART.replace("Sunny", "Rain"))
        bad = self.root / "bad.osz"
        bad.write_bytes(b"bad")
        with self.assertRaises(ValueError):
            library.install([self.archive, bad], lambda msg: None, replace=True)
        self.assertEqual(library.get_library(), first)
        library.install([self.archive], lambda msg: None, replace=True)
        self.assertIn("Rain", library.get_library()[0]["song"])
        (backup,) = (library.library_dir().parent / "Backups").iterdir()
        self.assertEqual(library.read_manifest(backup), first)

    def test_separate_library(self):
        old = library.library_dir()
        old.mkdir(parents=True)
        self.make()
        song = self.read()
        folder = old.with_name("Library-v2")
        folder.mkdir()
        (folder / library.MANIFEST).write_text(json.dumps({"format": "pulse/1", "tracks": [song]}), "utf8")
        self.assertEqual(library.get_library(), [song])
        self.assertFalse(any(old.iterdir()))

    def test_append_after_32_songs(self):
        self.make()
        folder = library.library_dir()
        folder.mkdir(parents=True)
        song = self.read()
        tracks = [dict(song, audioId=f"{i:064x}") for i in range(32)]
        (folder / library.MANIFEST).write_text(json.dumps({"format": "pulse/1", "tracks": tracks}), "utf8")
        songs = library.install([self.archive], lambda msg: None)
        self.assertEqual(len(songs), 33)
        self.assertEqual(library.get_library(), songs)
        self.assertTrue((folder / "slot32.wav").is_file())

    def test_append_and_duplicate(self):
        self.make()
        first = library.install([self.archive], lambda msg: None)
        with self.assertRaises(ValueError):
            library.install([self.archive], lambda msg: None)
        self.make(CHART.replace("Sunny", "Rain"), seconds=4)
        songs = library.install([self.archive], lambda msg: None)
        self.assertEqual(songs[:1], first)
        self.assertEqual(library.get_library(), songs)
        self.assertTrue((library.library_dir() / "slot1.wav").is_file())

    @patch("library.game_closed")
    @patch("library.steam_dir", return_value=Path("Steam"))
    @patch("library.subprocess.Popen")
    def test_standard_launch(self, popen, steam, closed):
        library.open_warmup()
        closed.assert_called_once()
        popen.assert_called_once_with(
            [
                Path("Steam/steam.exe"),
                "-applaunch",
                "730",
                "+game_type",
                "0",
                "+game_mode",
                "0",
                "+map_workshop",
                "3856867796",
                "pulse_arena",
            ]
        )

    def test_wrong_mode(self):
        self.make(CHART.replace("Mode: 0", "Mode: 3"))
        with self.assertRaises(ValueError):
            self.read()

    def test_archive_paths(self):
        for name in ("../music.ogg", "C:\\data", "/file", "\\\\server\\a", "song:stream"):
            with self.assertRaises(ValueError):
                key(name)
        self.make(CHART.replace("test.wav", "../test.wav"))
        with self.assertRaises(ValueError):
            self.read()

    def test_bad_zip_and_vpk(self):
        self.archive.write_bytes(b"not an osz")
        with self.assertRaises(zipfile.BadZipFile):
            self.read()
        for part in ("dir", "000"):
            (self.root / f"{ITEM}_{part}.vpk").write_bytes(b"bad")
        with self.assertRaises(ValueError):
            unpack(self.root, self.root / "target")
        self.assertFalse((self.root / "target").exists())

    def test_unrelated_folder(self):
        folder = self.root / "game/csgo_addons" / addon.ADDON
        folder.mkdir(parents=True)
        with self.assertRaises(ValueError):
            addon.get_library(self.root)

    def test_bad_library(self):
        folder = self.root / "game/csgo_addons" / addon.ADDON
        folder.mkdir(parents=True)
        for value in (None, [], {"format": "pulse/1", "tracks": [{}]}):
            (folder / addon.MANIFEST).write_text(json.dumps(value))
            with self.assertRaises(ValueError):
                addon.get_library(self.root)

    def test_metadata_is_data(self):
        self.make(CHART.replace("Title: Sunny", 'Title: "') + "\n")
        result = self.read()
        self.assertIn('"', result["song"])
        self.assertEqual(json.loads(json.dumps(result)), result)

    @patch("addon.game_closed")
    @patch("addon.unpack", return_value="classic")
    @patch("addon.compile_asset", side_effect=RuntimeError("compile"))
    def test_compiler_failure_keeps_library(self, *mocks):
        self.make()
        game = self.root / "common/CS2"
        for path in [
            game / "game/bin/win64/resourcecompiler.exe",
            self.root / "workshop/content/730" / ITEM / f"{ITEM}_dir.vpk",
        ]:
            path.parent.mkdir(parents=True)
            path.touch()
        folder = game / "game/csgo_addons" / addon.ADDON
        folder.mkdir(parents=True)
        original = {
            "format": "pulse/1",
            "tracks": [{"song": "Existing", "audioId": "0" * 64, "levels": [{}], "cover": False}],
        }
        (folder / addon.MANIFEST).write_text(json.dumps(original))
        with self.assertRaisesRegex(RuntimeError, "compile"):
            addon.install(game, [self.archive], lambda msg: None, replace=True)
        self.assertEqual(addon.get_library(game), original["tracks"])
        self.assertEqual(list(folder.parent.iterdir()), [folder])
