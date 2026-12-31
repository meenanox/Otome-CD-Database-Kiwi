import os
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

from core import db
from core import collection, jobs


def touch(path, size=1):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(b"x" * size)


class CollectionScan(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = os.path.join(self.tmp.name, "lib")
        data = os.path.join(self.tmp.name, "data")
        db._con = None
        self.saved = (db.DATA_DIR, db.COVERS_DIR, db.DB_PATH)
        db.DATA_DIR, db.COVERS_DIR = data, os.path.join(data, "covers")
        db.DB_PATH = os.path.join(data, "c.db")
        jobs._all.clear()
        os.makedirs(self.root)
        collection.set_directory(self.root)

    def tearDown(self):
        if db._con:
            db._con.close()
        db._con = None
        db.DATA_DIR, db.COVERS_DIR, db.DB_PATH = self.saved
        self.tmp.cleanup()

    def scan(self):
        job = collection.start_scan()
        while job["state"] == "running":
            time.sleep(0.02)
        return job

    def test_multiple_roots_one_per_line(self):
        other = os.path.join(self.tmp.name, "other")
        touch(os.path.join(self.root, "Work A", "a.mp3"))
        touch(os.path.join(other, "Work B", "b.mp3"))
        st = collection.set_directories("\n".join([self.root, "", other, self.root]))
        self.assertEqual(st["directories"], [os.path.abspath(self.root), os.path.abspath(other)])
        with self.assertRaises(ValueError):
            collection.set_directories(os.path.join(self.tmp.name, "nope"))
        os.makedirs(other, exist_ok=True)
        job = self.scan()
        self.assertEqual(job["added"], 2)
        self.assertEqual(self.scan()["added"], 0)

    def test_nested_works_codes_and_rescan(self):
        r = self.root
        touch(os.path.join(r, "[RJ01188323] Title A", "01.mp3"))
        touch(os.path.join(r, "[RJ01188323] Title A", "cover.jpg"), 20000)
        touch(os.path.join(r, "Circle X", "2024", "[BJ01127015]Deep Work", "01_main", "a.m4a"))
        touch(os.path.join(r, "Plain Work", "本編", "a.mp3"))
        touch(os.path.join(r, "Plain Work", "特典", "b.mp3"))
        job = self.scan()
        self.assertEqual(job["state"], "done")
        self.assertEqual(job["added"], 3)
        cds = {c["title"]: c for c in db.list_cds()}
        self.assertEqual(set(cds), {"Title A", "Deep Work", "Plain Work"})
        self.assertEqual(cds["Title A"]["catalog_no"], "RJ01188323")
        self.assertTrue(cds["Title A"]["cover_path"])
        self.assertTrue(cds["Title A"]["owned"])
        self.assertIn("/bl/", cds["Deep Work"]["links"][0]["url"])
        # re-scan: nothing new, nothing re-imported
        self.assertEqual(self.scan()["added"], 0)
        # a new folder (3 deep) is the only thing added
        touch(os.path.join(r, "A", "B", "[RJ99999999] New", "x.mp3"))
        job = self.scan()
        self.assertEqual((job["added"], job["found"]), (1, 1))
        self.assertEqual(len(db.list_cds()), 4)


if __name__ == "__main__":
    unittest.main()
