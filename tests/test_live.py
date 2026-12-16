import base64
import json
import re
import tempfile
import threading
import unittest
import zlib
from pathlib import Path
from unittest.mock import patch

import session
from playback import Playback
from transfer import exchange, packets


class LiveTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.ticket = "12abcd345678"
        self.tracks = [{"song": 'A";echo data\nЯ', "notes": list(range(932))}]

    def test_roundtrip(self):
        chunks = list(packets(self.tracks, self.ticket))
        self.assertGreater(len(chunks), 1)
        payload = bytearray()
        for i, block in enumerate(chunks):
            self.assertLessEqual(len(block), 512)
            pattern = f'bot_prefix "PLS1_{self.ticket}_{i}_{len(chunks)}_([a-zA-Z0-9_-]+)"\n'
            payload.extend(re.fullmatch(pattern, block.decode("ascii"))[1].encode("ascii"))
        raw = base64.urlsafe_b64decode(payload + b"===")
        text = zlib.decompress(raw[3:], wbits=-15)
        self.assertEqual(len(text), int.from_bytes(raw[:3], "little"))
        self.assertEqual(json.loads(text), {"format": "pulse/1", "tracks": self.tracks})

    def test_cleanup_after_error(self):
        with self.assertRaises(RuntimeError), exchange(self.root, self.tracks):
            self.assertTrue((self.root / "pulse_local_v1/part0.cfg").exists())
            raise RuntimeError("cancel")
        self.assertFalse(any(self.root.iterdir()))

    def test_no_overwrites(self):
        with exchange(self.root, self.tracks):
            path = self.root / "pulse_local_v1/part0.cfg"
            path.write_bytes(b"changed")
        self.assertEqual(path.read_bytes(), b"changed")
        with self.assertRaises(ValueError), exchange(self.root, self.tracks):
            self.fail("directory occupied")

    @patch("session.game_running", return_value=True)
    def test_signals(self, running):
        log = self.root / "console.log"
        log.write_text(
            "12/16 21:00:00 [cs_script] PULSE1 123456789abc play 2 9 1\n"
            "12/16 21:00:00 [chat] [cs_script] PULSE1 12abcd345678 play 2 9 1\n"
            "12/16 21:00:01 [cs_script] PULSE1 12abcd345678 ready 1\n"
            "12/16 21:00:02 [cs_script] PULSE1 12abcd345678 play 0 8 1.5\n"
            "12/16 21:00:03 [cs_script] PULSE1 12abcd345678 stop\n"
            "12/16 21:00:04 [cs_script] PULSE1 12abcd345678 error invalid\n",
            encoding="ascii",
        )
        event = threading.Event()
        timer = threading.Timer(2, event.set)
        timer.start()
        self.addCleanup(timer.cancel)
        stream = session.signals(log, self.ticket, event)
        self.addCleanup(stream.close)
        self.assertEqual(next(stream), ["ready", "1"])
        self.assertEqual(next(stream), ["play", "0", "8", "1.5"])
        self.assertEqual(next(stream), ["stop"])
        with self.assertRaises(RuntimeError):
            next(stream)

    @patch("session.steam_dir", return_value=Path("Steam"))
    @patch("session.subprocess.Popen")
    def test_launch(self, popen, steam):
        session.launch()
        self.assertEqual(
            popen.call_args.args[0],
            [
                Path("Steam/steam.exe"),
                "-applaunch",
                "730",
                "-condebug",
                "+game_type",
                "0",
                "+game_mode",
                "0",
                "+map_workshop",
                "3856867796",
                "pulse_arena",
            ],
        )

    def test_invalid_audio_messages(self):
        player = Playback([self.root / "missing.wav"])
        for text in ["play 1 5 1", "play 0 20 1", "play 0 5 2", "play ../x 1 1", "at 150", "stop"]:
            player.command(text.split())
        self.assertIsNone(player.device)
