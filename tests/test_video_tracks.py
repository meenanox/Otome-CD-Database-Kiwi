"""A disc ripped as .mp4 files is found by Scan folder to add; PVs and trailers are not."""
import os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
from scanning import folderparts, scanner

tracks = folderparts.tracks_in
assert tracks("S/Vol.4", ["track1.mp4", "track2.mp4", "cover.jpg"]) == ["track1.mp4", "track2.mp4"]
assert tracks("S/Vol.1", ["01.mp3", "02.mp3", "Vol.1 PV.mp4"]) == ["01.mp3", "02.mp3"]   # audio wins
assert tracks("S/PV", ["a.mp4", "b.mp4"]) == []                                           # a PV folder
assert tracks("S/特典映像", ["a.mp4", "b.mp4"]) == []
assert tracks("S/Vol.1", ["Vol1 PV.mp4", "Vol1 trailer.mp4"]) == []
assert tracks("S/Vol.1", ["movie.mp4"]) == []                                             # one video alone

root = tempfile.mkdtemp()
def touch(*parts):
    p = os.path.join(root, *parts)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    open(p, "wb").close()
for n in (1, 2):
    touch("Versus III", "Vol.1 Ayato VS Carla", f"0{n}.mp3")
    touch("Versus III", "Vol.4 Reiji VS Ruki", f"track{n}.mp4")
    touch("Versus III", "PV", f"pv{n}.mp4")
touch("Versus III", "Vol.1 Ayato VS Carla", "PV.mp4")
items = {i["name"]: i for i in scanner.walk(os.path.join(root, "Versus III"))}
assert set(items) == {"Vol.1 Ayato VS Carla", "Vol.4 Reiji VS Ruki"}, items
assert [os.path.basename(p) for p in items["Vol.4 Reiji VS Ruki"]["audio"]] == ["track1.mp4", "track2.mp4"]
assert [os.path.basename(p) for p in items["Vol.1 Ayato VS Carla"]["audio"]] == ["01.mp3", "02.mp3"]
assert any(p.endswith("PV.mp4") for p in items["Vol.1 Ayato VS Carla"]["extra"])
print("ok")
