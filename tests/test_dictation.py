"""Offline tests. No microphone, desktop session or model files required."""

import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

import install
from src import recognize


class AudioTests(unittest.TestCase):
    def test_short_tap_and_silence_skip_model(self):
        self.assertEqual(recognize.transcribe(None, b"\xff\x7f" * 1600), "")
        self.assertEqual(recognize.transcribe(None, bytes(32000)), "")

    def test_long_recordings_preserve_every_sample(self):
        data = np.arange(101 * recognize.RATE, dtype=np.float32)
        chunks = list(recognize.segments(data))
        self.assertTrue(all(0 < len(x) <= 30 * recognize.RATE for x in chunks))
        np.testing.assert_array_equal(np.concatenate(chunks), data)

    def test_cut_near_pause(self):
        data = np.ones(35 * recognize.RATE, dtype=np.float32)
        data[21 * recognize.RATE:22 * recognize.RATE] = 0
        cut = len(next(recognize.segments(data))) / recognize.RATE
        self.assertTrue(21 < cut < 22)


class KeyboardTests(unittest.TestCase):
    def check_layout(self, layout="us", option=""):
        args = ["xkbcli", "compile-keymap", "--layout", layout]
        if option:
            args.extend(["--options", option])
        keymap = subprocess.check_output(args, text=True)
        with patch.object(install, "read", return_value=keymap), \
             patch.object(install, "get_setting", return_value=None):
            return install.keyboard_changes()

    def test_standard_us(self):
        self.assertEqual(self.check_layout()["Options"], install.OPTION)

    def test_reject_existing_remap(self):
        with self.assertRaises(SystemExit):
            self.check_layout(option="compose:ralt")

    def test_reject_other_layout(self):
        with self.assertRaises(SystemExit):
            self.check_layout("de")

    def test_restore_keeps_new_options(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp) / "keyboard.json"
            state.write_text(json.dumps({"Options": [None, install.OPTION]}))
            with patch.object(install, "STATE", state), \
                 patch.object(install, "get_setting", return_value=f"caps:escape,{install.OPTION}"), \
                 patch.object(install, "set_setting") as write:
                install.restore()
                write.assert_called_once_with("Options", "caps:escape")


if __name__ == "__main__":
    unittest.main()
