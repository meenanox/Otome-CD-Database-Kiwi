"""Run the PC side for trying the phone app, on a throwaway demo library (never your real one).

    python src/mobile/dev/demo_pc.py [--port 8772] [--data DIR]

Builds DIR (default src/mobile/dev/.demo-data) with two CDs, one of them with generated audio
tracks and a transcript, then starts the app with --mobile. An emulator reaches it at
10.0.2.2:<port>; a phone on the same Wi-Fi at the address the Phone page shows.
"""
import argparse
import math
import os
import struct
import sys
import wave

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))


def tone(path, seconds, freq):
    rate = 22050
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"".join(struct.pack("<h", int(6000 * math.sin(2 * math.pi * freq * n / rate)))
                               for n in range(rate * seconds)))


def seed(data_dir):
    from core import db
    if db.list_cds():
        return
    audio = os.path.join(data_dir, "audio", "Midnight Tea Party")
    os.makedirs(audio, exist_ok=True)
    lines = ["お嬢様、紅茶をどうぞ。", "今日は少し、甘めにしてみました。", "…気に入っていただけましたか？", "では、もう一杯。"]
    for n, (name, freq) in enumerate((("01 Prologue", 440), ("02 Tea for two", 523)), 1):
        tone(os.path.join(audio, name + ".wav"), 16, freq)
        with open(os.path.join(audio, name + ".srt"), "w", encoding="utf-8") as f:
            for k, text in enumerate(lines):
                f.write(f"{k + 1}\n00:00:{k * 4:02d},000 --> 00:00:{k * 4 + 4:02d},000\n{text}\n\n")
    cd = db.insert_cd({"title": "Midnight Tea Party vol.1", "title_jp": "真夜中のお茶会 vol.1", "series": "Midnight Tea Party",
                       "catalog_no": "DEMO-0001", "source": "demo", "source_id": "1",
                       "synopsis": "A demo CD for trying the phone app.",
                       "tracks": [{"no": 1, "title": "Prologue"}, {"no": 2, "title": "Tea for two"}],
                       "voice_actors": [{"name": "Demo Voice"}]})
    db.update_cd(cd, {"audio_dir": audio})
    db.insert_cd({"title": "Clockwork Butler", "series": "Clockwork Butler", "catalog_no": "DEMO-0002",
                  "source": "demo", "source_id": "2", "owned": True, "rating": 4})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default="8772")
    ap.add_argument("--data", default=os.path.join(HERE, ".demo-data"))
    args = ap.parse_args()
    os.makedirs(args.data, exist_ok=True)
    os.environ["OTOME_DATA_DIR"] = os.path.abspath(args.data)       # before anything imports core
    sys.path.insert(0, ROOT)
    sys.path.insert(1, os.path.join(ROOT, "src"))
    os.chdir(ROOT)
    seed(os.environ["OTOME_DATA_DIR"])
    import app
    sys.argv = ["app.py", "--mobile", "--no-browser", "--port", args.port]
    app.main()


if __name__ == "__main__":
    main()
