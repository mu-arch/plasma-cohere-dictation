#!/usr/bin/env python3
"""Per-user installer. Run from the signed-in Plasma session without sudo."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parent
APP = Path.home() / ".local/share/cohere-dictation"
CONFIG = Path.home() / ".config"
UNIT = CONFIG / "systemd/user/cohere-dictation.service"
STATE = APP / "keyboard.json"
MARKER = APP / ".plasma-cohere-install"
OPTION = "korean:ralt_hanja"
MODEL_URL = (
    "https://huggingface.co/sakurasui/cohere-transcribe-2.0-sherpa-onnx-int8/"
    "resolve/547f4f99834883cb3ce964a83d538ea476f5ccfb/"
)


def run(*args, **kwargs):
    return subprocess.run(args, check=True, **kwargs)


def read(*args):
    return subprocess.check_output(args, text=True).rstrip("\n")


def require(condition, message):
    if not condition:
        raise SystemExit(message)


def digest(path):
    sha = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            sha.update(chunk)
    return sha.hexdigest()


def fetch_model(directory):
    directory.mkdir(exist_ok=True)
    for entry in (ROOT / "model.sha256").read_text().splitlines():
        expected, name = entry.split()
        target = directory / name
        if target.is_file() and digest(target) == expected:
            continue
        part = directory / (name + ".partial")
        print(f"Fetching {name}", flush=True)
        run("curl", "--fail", "--location", "--proto", "=https", "--retry", "3",
            "--progress-bar", "--output", part, MODEL_URL + name)
        require(digest(part) == expected, f"Checksum mismatch for {name}")
        part.replace(target)


def get_setting(key):
    result = read("kreadconfig6", "--file", "kxkbrc", "--group", "Layout",
                  "--key", key, "--default", "__ABSENT__")
    return None if result == "__ABSENT__" else result


def set_setting(key, value):
    run("kwriteconfig6", "--file", "kxkbrc", "--group", "Layout", "--key", key,
        "--notify", "--delete" if value is None else value)


def keyboard_changes():
    keymap = read("xkbcli", "dump-keymap-wayland")
    names = re.findall(r'\bname\[\d+\]\s*=\s*"([^"]+)"', keymap)
    require(names == ["English (US)"], "This installer requires a single standard US layout.")
    require(re.search(r"key <RALT>\s*\{[^}]*\bAlt_R\b", keymap),
            "Right Alt is already remapped. Leaving the layout unchanged.")
    options = get_setting("Options") or ""
    require("ralt" not in options and get_setting("LayoutList") in (None, "", "us")
            and not get_setting("VariantList"), "Conflicting keyboard settings detected.")
    require(not options or get_setting("ResetOldOptions") == "true",
            "Disabled custom keyboard options found. Review them before installing.")
    return {"LayoutList": "us", "Use": "true", "ResetOldOptions": "true",
            "Options": ",".join(filter(None, [options, OPTION]))}


def restore():
    changes = json.loads(STATE.read_text())
    for key, (before, installed) in changes.items():
        current = get_setting(key)
        if current == installed:
            set_setting(key, before)
        elif key == "Options" and current and OPTION in current.split(","):
            remaining = [x for x in current.split(",") if x != OPTION]
            set_setting(key, ",".join(remaining) or None)
    STATE.unlink()


def prepare():
    if not APP.exists():
        APP.mkdir(parents=True, mode=0o700)
        MARKER.touch()
    require(MARKER.is_file(), f"Existing installation at {APP} will not be overwritten.")
    with tempfile.TemporaryDirectory() as temp:
        run("cmake", "-S", ROOT, "-B", temp, "-DCMAKE_BUILD_TYPE=Release")
        run("cmake", "--build", temp, "--parallel", "2")
        run("cmake", "--install", temp, "--prefix", APP)
    run(sys.executable, "-m", "venv", APP / "venv")
    python = APP / "venv/bin/python"
    run(python, "-m", "pip", "install", "--only-binary=:all:", "-r", ROOT / "requirements.txt")
    fetch_model(APP / "model")
    # Load the real model before changing anything in the desktop session.
    result = subprocess.check_output(
        [python, "-IB", APP / "recognize.py"], input=b"")
    require(result.strip() == b"ready", "Model startup failed.")


def uninstall():
    require(MARKER.is_file(), "No installation managed by this installer.")
    if UNIT.exists():
        require(UNIT.read_bytes() == (APP / UNIT.name).read_bytes(),
                f"Service file was edited. Review {UNIT} before uninstalling.")
        run("systemctl", "--user", "disable", "--now", UNIT.name)
        UNIT.unlink()
        run("systemctl", "--user", "daemon-reload")
    if STATE.exists():
        try:
            run(APP / "cohere-dictation", "--unregister")
        finally:
            restore()
    print(f"Dictation disabled. Local program and model retained in {APP}.")


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["install", "prepare", "uninstall"],
                        default="install", nargs="?")
    action = parser.parse_args().action
    require(os.geteuid() != 0, "Run as the desktop user, without sudo.")
    require(Path(os.getenv("XDG_CONFIG_HOME") or CONFIG) == CONFIG,
            "This installer expects the default ~/.config location.")
    if action == "uninstall":
        uninstall()
        return
    require(not (UNIT.exists() or UNIT.is_symlink() or STATE.exists()),
            "A service or saved configuration already exists. No changes made.")
    if action == "prepare":
        prepare()
        return
    require(os.getenv("XDG_SESSION_TYPE") == "wayland" and "KDE" in os.getenv("XDG_CURRENT_DESKTOP", ""),
            "Run from your Plasma Wayland desktop.")
    for tool in ("cmake", "curl", "systemctl", "kwriteconfig6", "kreadconfig6",
                 "xkbcli", "parec", "notify-send", "qdbus6"):
        require(shutil.which(tool), f"Missing command: {tool}")
    require(os.access("/dev/uinput", os.W_OK), "Your account needs write access to /dev/uinput.")
    run("systemctl", "--user", "is-active", "plasma-workspace-wayland.target")
    keyboard_changes()
    prepare()
    settings = keyboard_changes()
    changes = {k: (get_setting(k), v) for k, v in settings.items() if get_setting(k) != v}
    UNIT.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(changes))
    try:
        shutil.copyfile(APP / UNIT.name, UNIT)
        run("systemctl", "--user", "daemon-reload")
        run("systemctl", "--user", "enable", "--now", UNIT.name)
        time.sleep(6)
        run("systemctl", "--user", "is-active", UNIT.name)
        for key, (_, value) in changes.items():
            set_setting(key, value)
        time.sleep(1)
        live = read("xkbcli", "dump-keymap-wayland")
        require(re.search(r"key <RALT>\s*\{[^}]*Hangul_Hanja", live)
                and not re.search(r"modifier_map Mod1[^}]*<RALT>", live),
                "KDE did not apply the shortcut.")
    except (Exception, KeyboardInterrupt, SystemExit):
        print("Activation failed. Restoring keyboard settings.", file=sys.stderr)
        uninstall()
        raise
    print("Ready. Hold Right Alt to speak and release to type.")


if __name__ == "__main__":
    main()
