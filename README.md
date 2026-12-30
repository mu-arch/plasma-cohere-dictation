# Plasma Cohere Dictation

**Hold Right Alt to speak. Release it to type.** This small KDE Plasma service runs [Cohere Transcribe 2](https://huggingface.co/CohereLabs/cohere-transcribe-2.0) locally on your CPU. Choose a microphone or follow the system default. The service types into the active window without using the clipboard or pressing Enter.

The original desktop setup was tested on CachyOS with Plasma 6.8 and Wayland. This version targets **English dictation with a single standard US keyboard layout**. Other distributions have not been tested.

## Install

Run these commands from a terminal in the Plasma session where you want to dictate. Review [the installer](install.py) before running it.

```sh
git clone https://github.com/mu-arch/plasma-cohere-dictation.git
cd plasma-cohere-dictation
python3 install.py
```

The installer runs as your desktop user. It expects the following prerequisites.

- KDE Plasma 6 on Wayland with a systemd user session, KWin scripting, and the standard `~/.config` directory
- A C++20 compiler, Linux headers, CMake 3.20 or newer, a build tool such as Make or Ninja, Qt 6 Gui and D-Bus, and KDE Frameworks 6 GlobalAccel and GuiAddons development files
- Python 3.10 or newer with `venv` and pip, plus binary wheels for the [Python dependencies](requirements.txt)
- System Python at `/usr/bin/python3` with PySide6 (Qt Widgets and Qt D-Bus), `xdg-user-dir`, and `pactl` with JSON output for the microphone picker
- `curl`, `xkbcli` with `dump-keymap-wayland`, `kreadconfig6`, `kwriteconfig6`, `qdbus6`, `notify-send`, and `parec` with PulseAudio or PipeWire's PulseAudio server
- Write access to `/dev/uinput` for a virtual keyboard. Check with `test -w /dev/uinput && echo Ready`. If access is missing, review your distribution's virtual input device policy. Avoid running the installer as root or granting everyone write access.
- About 3 GB of free disk space and enough memory for a resident model. The service used about 2 GB of RAM during testing.

Installation compiles the app, creates a private Python environment, downloads about 2.15 GB of model files, checks [SHA-256 hashes](model.sha256), and loads the model before changing the keyboard settings. It enables a user service at Plasma Wayland login. An existing installation with the same service name is left alone.

To prepare the program and check the model **without activating dictation or remapping any keys**, run `python3 install.py prepare`. Run `python3 install.py` to activate it later.

## Microphone and tray controls

Open **Cohere Dictation** from the application menu, desktop shortcut, or microphone icon in the Plasma system tray. The tray starts at login. If you already installed the original version with this repository’s installer, pull the latest changes and run `python3 install.py controls` once to add the controls without downloading the model again.

1. Choose an input under **Dictation microphone** and click **Apply microphone**. This restarts dictation, so finish any current recording first.
2. Click in the test box, hold **Right Alt** while speaking, then release. Closing the window clears the test text and leaves the service running.
3. After plugging in a new device, click **Refresh**. If a selected mic is disconnected, reconnect it or choose **System default**.

The picker saves the input for dictation alone in `~/.config/systemd/user/cohere-dictation.service.d/50-microphone.conf`. Selecting **System default** removes that override. The desktop shortcut is installed when the XDG desktop directory exists and is enabled. Right-click the tray icon and choose **Quit tray icon** to hide it until the next login or launch.

## First dictation

1. Open a blank text document and click in the editing area.
2. Hold **Right Alt** and say a short sentence. Release the key.
3. Keep the same window active while the service types the sentence. Review it before sending.

Left Alt keeps its normal behavior. Right Alt loses its previous Alt or AltGr function. KDE shows the shortcut as **Hangul Hanja** because the installer uses the XKB option `korean:ralt_hanja` to give Right Alt a distinct key symbol. A dedicated Hanja key would share that shortcut.

## Privacy and limitations

- The model stays loaded between holds. Only the recorder starts on key-down and stops on release. Recognition starts after release. No API key is needed. The service keeps audio in memory and writes no recording or transcript history.
- A window switch or screen lock cancels pending output. Moving between fields in the same window can redirect text. Avoid sensitive fields and check the insertion point.
- Holds under 0.2 seconds are ignored. A 15-minute cutoff bounds recording if the keyboard disconnects. Longer speech is split near quiet points for recognition.
- The virtual keyboard emits printable US characters. Accents and typography are simplified, and unsupported characters can become question marks. Some apps inhibit global shortcuts or reject virtual keyboards.

## Manage or remove

```sh
systemctl --user status cohere-dictation.service
journalctl --user -u cohere-dictation.service -n 25
systemctl --user restart cohere-dictation.service
```

If nothing appears, check the selected input in Cohere Dictation and its level meter in Plasma Sound settings. Look for `Cohere Transcribe 2 ready` in the journal and verify that the terminal test for `/dev/uinput` reports `Ready`.

To stop automatic startup, unregister the shortcut and restore the saved keyboard settings, run the following from this checkout.

```sh
python3 install.py uninstall
```

Uninstall removes unmodified launchers and stops the tray. Your microphone preference is retained for reuse. The local program and model remain in `~/.local/share/cohere-dictation` for reuse. After uninstalling, you can delete that directory to reclaim the space.

## Development

```sh
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build
~/.local/share/cohere-dictation/venv/bin/python -m unittest discover -s tests -p test_dictation.py -v
/usr/bin/python3 -m unittest discover -s tests -p test_controls.py -v
```

The recognition and keyboard tests use the installer environment and the local XKB compiler. The controls tests use system Python and the offscreen Qt platform. They require no live microphone or running desktop. The [Qt client](src/main.cpp) handles KDE shortcut events, capture and typing. The [KWin script](src/focus.js) reports window changes without sending titles or keystrokes. The [Python worker](src/recognize.py) receives 16 kHz mono PCM over a pipe and returns one JSON response per hold.

## Model and dependencies

The installer uses [sakurasui's quantized ONNX conversion](https://huggingface.co/sakurasui/cohere-transcribe-2.0-sherpa-onnx-int8/tree/547f4f99834883cb3ce964a83d538ea476f5ccfb) of the 2B model with [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx). The model's LICENSE and NOTICE are downloaded alongside the weights. The repository contains no model weights or bundled runtime libraries. This is an independent project.
