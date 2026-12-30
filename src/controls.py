"""KDE controls for the local Right Alt dictation service."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

from PySide6.QtCore import ClassInfo, QObject, Qt, Slot
from PySide6.QtDBus import QDBusConnection, QDBusMessage
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (QApplication, QComboBox, QHBoxLayout, QLabel,
    QPlainTextEdit, QPushButton, QVBoxLayout, QWidget, QMessageBox, QMenu, QSystemTrayIcon)

UNIT = 'cohere-dictation.service'
CONF = Path.home() / '.config/systemd/user' / (UNIT + '.d') / '50-microphone.conf'
DEFAULT = '@DEFAULT_SOURCE@'


def run(*args):
    p = subprocess.run(args, text=True, capture_output=True, timeout=10)
    if p.returncode:
        raise RuntimeError(p.stderr.strip() or ' '.join(args) + ' failed')
    return p.stdout.strip()


def systemd(*args):
    return run('/usr/bin/systemctl', '--user', *args)


def sources():
    info = json.loads(run('/usr/bin/pactl', '-f', 'json', 'list', 'sources'))
    return {s['name']:s['description'] + (' (muted)' if s.get('mute') else '')
            for s in info if not s['name'].endswith('.monitor') and
            s.get('properties', {}).get('device.class') != 'monitor'}


def configured():
    if CONF.is_symlink():
        raise RuntimeError('Cannot edit a linked microphone setting.')
    if CONF.exists():
        lines = CONF.read_text().splitlines()
        if len(lines) == 2 and lines[0] == '[Service]' and lines[1].startswith('Environment=COHERE_SOURCE='):
            return lines[1].split('=', 2)[2]
        raise RuntimeError('Unrecognized microphone setting in ' + str(CONF))
    return DEFAULT


def save(data):
    if data is None:
        CONF.unlink(missing_ok=True)
        return
    CONF.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=CONF.parent, delete=False) as f:
        f.write(data)
    os.replace(f.name, CONF)


def apply_source(name):
    if name != DEFAULT and (not re.fullmatch(r'[a-zA-Z0-9_.:+-]+', name) or name not in sources()):
        raise RuntimeError('Microphone unavailable. Reconnect it and click Refresh.')
    if name == configured():
        systemd('start', UNIT)
        return
    old = CONF.read_bytes() if CONF.exists() else None
    try:
        save(None if name == DEFAULT else f'[Service]\nEnvironment=COHERE_SOURCE={name}\n'.encode())
        systemd('daemon-reload')
        systemd('restart', UNIT)
    except Exception:
        save(old)
        systemd('daemon-reload')
        systemd('restart', UNIT)
        raise


class Controls(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle('Cohere Dictation')
        self.setWindowIcon(QIcon.fromTheme('audio-input-microphone'))
        self.setMinimumWidth(480)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(12)
        self.status = QLabel()
        layout.addWidget(self.status)
        layout.addWidget(QLabel('<b>Dictation microphone</b>'))
        row = QHBoxLayout()
        self.mic = QComboBox()
        self.mic.setAccessibleName('Dictation microphone')
        self.mic.currentIndexChanged.connect(self.changed)
        row.addWidget(self.mic, 1)
        refresh = QPushButton('Refresh')
        refresh.clicked.connect(self.refresh)
        row.addWidget(refresh)
        layout.addLayout(row)
        self.hint = QLabel()
        self.hint.setTextFormat(Qt.TextFormat.PlainText)
        self.hint.setWordWrap(True)
        layout.addWidget(self.hint)
        row = QHBoxLayout()
        row.addStretch()
        self.start = QPushButton()
        self.start.clicked.connect(self.restart)
        row.addWidget(self.start)
        self.apply = QPushButton('Apply microphone')
        self.apply.clicked.connect(self.choose)
        row.addWidget(self.apply)
        layout.addLayout(row)
        guide = QLabel('Click in the box or any text field. Hold <b>Right Alt</b> while speaking, then release it to type. Keep the window active until the words appear.')
        guide.setWordWrap(True)
        layout.addWidget(guide)
        self.test = QPlainTextEdit()
        self.test.setAccessibleName('Test dictation')
        self.test.setPlaceholderText('Test dictation here…')
        self.test.setFixedHeight(105)
        layout.addWidget(self.test)
        bottom = QHBoxLayout()
        bottom.addWidget(QLabel('Closing this window leaves dictation running.'))
        bottom.addStretch()
        clear = QPushButton('Clear')
        clear.clicked.connect(self.test.clear)
        bottom.addWidget(clear)
        layout.addLayout(bottom)
        self.refresh()
        self.test.setFocus()

    def refresh(self):
        try:
            active = systemd('show', '-p', 'ActiveState', '--value', UNIT) == 'active'
            self.status.setText('<b>Right Alt dictation</b>  ·  ' + ('Running' if active else 'Stopped'))
            self.start.setText('Restart dictation' if active else 'Start dictation')
            self.current = configured()
            self.inputs = sources()
            self.default = run('/usr/bin/pactl', 'get-default-source')
            self.mic.blockSignals(True)
            self.mic.clear()
            self.mic.addItem('System default', DEFAULT)
            for name, label in self.inputs.items():
                self.mic.addItem(label, name)
            if self.mic.findData(self.current) == -1:
                self.mic.addItem(self.current.replace('_',' ').capitalize() + ' (disconnected)', self.current)
            self.mic.setCurrentIndex(self.mic.findData(self.current))
            self.mic.blockSignals(False)
            self.changed()
        except Exception as exc:
            self.apply.setEnabled(False)
            self.hint.setText(str(exc))

    def changed(self):
        name = self.mic.currentData()
        target = self.default if name == DEFAULT else name
        self.apply.setEnabled(name != self.current)
        if target not in self.inputs:
            msg = 'Input unavailable. Connect the microphone and click Refresh, or choose another input.'
        elif target in ('cisco_microphone', 'yealink_microphone'):
            msg = 'Keep the phone connected to PC audio while dictating.'
        else:
            msg = 'This setting affects only dictation.'
        if name == DEFAULT:
            msg = 'Current default is ' + self.inputs.get(target, 'unavailable') + '. ' + msg
        self.hint.setText(msg)

    def action(self, fn):
        try:
            fn()
        except Exception as exc:
            QMessageBox.warning(self, 'Cohere Dictation', str(exc))
        self.refresh()
        self.test.setFocus()

    def choose(self):
        self.action(lambda: apply_source(self.mic.currentData()))

    def restart(self):
        self.action(lambda: systemd('restart', UNIT))

    def closeEvent(self, event):
        self.test.clear()
        super().closeEvent(event)


BUS_NAME = 'local.CohereDictation.Controls'


@ClassInfo(**{'D-Bus Interface': BUS_NAME})
class Launcher(QObject):
    def __init__(self, app):
        super().__init__(app)
        self.window = None
        self.menu = QMenu()
        self.menu.addAction('Open Cohere Dictation', self.Open)
        self.menu.addSeparator()
        self.menu.addAction('Quit tray icon', app.quit)
        self.tray = QSystemTrayIcon(app.windowIcon(), self)
        self.tray.setToolTip('Cohere Dictation — Hold Right Alt to speak')
        self.tray.setContextMenu(self.menu)
        self.tray.activated.connect(lambda reason: self.activated(reason))

    def activated(self, reason):
        if reason in (QSystemTrayIcon.ActivationReason.Trigger,
                      QSystemTrayIcon.ActivationReason.DoubleClick):
            self.Open()

    @Slot()
    def QuitTray(self):
        QApplication.quit()

    @Slot()
    def Open(self):
        if self.window is None:
            self.window = Controls()
        elif not self.window.isVisible():
            self.window.refresh()
        self.window.showNormal()
        self.window.raise_()
        self.window.activateWindow()
        self.window.test.setFocus()


def main():
    app = QApplication(sys.argv)
    app.setApplicationName('cohere-controls')
    app.setApplicationDisplayName('Cohere Dictation')
    app.setDesktopFileName('cohere-controls')
    app.setWindowIcon(QIcon.fromTheme('audio-input-microphone'))
    app.setQuitOnLastWindowClosed(False)
    background = '--tray' in sys.argv
    bus = QDBusConnection.sessionBus()
    launcher = Launcher(app)
    if not bus.registerObject('/Controls', launcher, QDBusConnection.RegisterOption.ExportAllSlots):
        raise RuntimeError(bus.lastError().message())
    if not bus.registerService(BUS_NAME):
        if background:
            return 0
        request = QDBusMessage.createMethodCall(BUS_NAME, '/Controls', BUS_NAME, 'Open')
        reply = bus.call(request)
        if reply.type() == QDBusMessage.MessageType.ErrorMessage:
            raise RuntimeError(reply.errorMessage())
        return 0
    launcher.tray.show()
    if not background:
        launcher.Open()
    return app.exec()


if __name__ == '__main__':
    sys.exit(main())
