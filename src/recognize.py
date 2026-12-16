"""Read length-prefixed 16 kHz mono PCM and write one JSON line per hold."""

import json
from pathlib import Path
import struct
import sys

import numpy as np
import sherpa_onnx

RATE = 16_000


def load_model():
    model = Path(__file__).resolve().parent / "model"
    return sherpa_onnx.OfflineRecognizer.from_cohere_transcribe(
        encoder=str(model / "encoder.onnx"),
        decoder=str(model / "decoder.onnx"),
        tokens=str(model / "tokens.txt"),
        language="en",
        use_punct=True,
        use_itn=True,
        num_threads=6,
        provider="cpu",
    )


def segments(samples):
    """Split long holds at a quiet 100 ms interval inside the model window."""
    while len(samples) > RATE * 30:
        start = RATE * 17
        frames = samples[start:RATE * 29].reshape(-1, 160)
        power = np.mean(frames * frames, axis=1)
        quiet = np.convolve(power, np.ones(10), "valid").argmin()
        cut = start + 160 * (5 + int(quiet))
        yield samples[:cut]
        samples = samples[cut:]
    yield samples


def transcribe(engine, raw):
    if len(raw) < 6400:
        return ""
    samples = np.frombuffer(raw, dtype="<i2").astype(np.float32)
    peak = np.max(np.abs(samples))
    if peak < 30:
        return ""
    samples *= min(6.0, 22000.0 / peak) / 32768.0
    words = []
    for chunk in segments(samples):
        stream = engine.create_stream()
        stream.accept_waveform(RATE, chunk)
        engine.decode_stream(stream)
        words.append(stream.result.text.strip())
    return " ".join(" ".join(words).split())


def main():
    engine = load_model()
    print("ready", flush=True)
    while header := sys.stdin.buffer.read(4):
        length, = struct.unpack("<I", header)
        raw = sys.stdin.buffer.read(length)
        if len(raw) != length:
            break
        try:
            print(json.dumps({"text": transcribe(engine, raw)}), flush=True)
        except Exception as error:
            print(json.dumps({"error": type(error).__name__}), flush=True)
        finally:
            del raw


if __name__ == "__main__":
    main()
