"""Exercise the controls without touching a real microphone or desktop settings."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import call, patch

import install

os.environ["QT_QPA_PLATFORM"] = "offscreen"
try:
    from src import controls
except ModuleNotFoundError as exc:
    if exc.name != "PySide6":
        raise
    controls = None


@unittest.skipUnless(controls, "Use system Python with PySide6 for the controls tests")
class ControlsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = controls.QApplication.instance() or controls.QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.conf = Path(tmp.name) / "service.d/50-microphone.conf"
        for key, value in (("CONF", self.conf),
                           ("run", self.audio)):
            mock = patch.object(controls, key, value)
            mock.start()
            self.addCleanup(mock.stop)
        service = patch.object(controls, "systemd", return_value="active")
        self.service = service.start()
        self.addCleanup(service.stop)

    @staticmethod
    def audio(*args):
        if "list" in args:
            return json.dumps([{"name": "usb", "description": "USB mic"}])
        return "usb"

    def test_source_list_excludes_monitors(self):
        data = [{"name": "usb", "description": "USB", "mute": True},
                {"name": "speaker.monitor"}, {"name": "other", "properties": {"device.class": "monitor"}}]
        with patch.object(controls, "run", return_value=json.dumps(data)):
            self.assertEqual(controls.sources(), {"usb": "USB (muted)"})

    def test_picker_and_tray_reuse_window(self):
        launcher = controls.Launcher(self.app)
        self.assertIsNone(launcher.window)
        launcher.tray.activated.emit(controls.QSystemTrayIcon.ActivationReason.Trigger)
        window = launcher.window
        window.mic.setCurrentIndex(window.mic.findData("usb"))
        window.apply.click()
        self.assertEqual(controls.configured(), "usb")
        self.service.assert_has_calls([call("daemon-reload"), call("restart", controls.UNIT)])
        window.test.setPlainText("example")
        window.close()
        launcher.menu.actions()[0].trigger()
        self.assertIs(launcher.window, window)
        self.assertTrue(window.isVisible())
        self.assertEqual(window.test.toPlainText(), "")
        self.assertEqual(window.mic.currentData(), "usb")
        window.mic.setCurrentIndex(0)
        window.apply.click()
        self.assertFalse(self.conf.exists())
        window.close()

    def test_missing_or_malformed_source(self):
        for name in ("unplugged", "usb\nOther=value"):
            with self.assertRaises(RuntimeError):
                controls.apply_source(name)
        self.assertFalse(self.conf.exists())
        self.service.assert_not_called()

    def test_restart_failure_restores_previous_input(self):
        controls.apply_source("usb")
        self.service.side_effect = [None, RuntimeError("failed"), None, None]
        with self.assertRaises(RuntimeError):
            controls.apply_source(controls.DEFAULT)
        self.assertEqual(controls.configured(), "usb")


class LauncherInstallTests(unittest.TestCase):
    def test_install_and_remove(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = Path(tmp) / "test app"
            desktop = Path(tmp) / "Desktop"
            app.mkdir()
            desktop.mkdir()
            def read(*args):
                return str(desktop) if args[0] == "xdg-user-dir" else install.TRAY_BUS
            with patch.object(install, "APP", app), patch.object(install, "CONFIG", Path(tmp)), \
                 patch.dict(os.environ, XDG_DATA_HOME=tmp), patch.object(install, "read", read), \
                 patch.object(install, "subprocess"):
                install.install_controls()
                shortcut = desktop / "Cohere Dictation.desktop"
                tray = Path(tmp) / "autostart/cohere-dictation-tray.desktop"
                menu = Path(tmp) / "applications/cohere-controls.desktop"
                self.assertTrue(os.access(shortcut, os.X_OK))
                self.assertIn(f'"{app}/controls.py" --tray', tray.read_text())
                self.assertEqual(shortcut.read_bytes(), menu.read_bytes())
                shortcut.write_text("edited")
                install.remove_controls()
                self.assertFalse(menu.exists() or tray.exists())
                self.assertEqual(shortcut.read_text(), "edited")
