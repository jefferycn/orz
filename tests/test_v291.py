"""v2.9.1 tests — ``#NN`` episode marker (BD rips) + 青之箱 repair.

2026-12-29: 青之箱 already held season 2 as S01E26-E37.  Season 1
BD rips (``[Magic-Raws] アオのハコ #01「...」.mkv``) were dropped
in; the parser did not recognise ``#NN``, so all 25 files looked
unnumbered and gap-fill appended them as S01E38-E62.  ``#NN`` is
now an explicit high-confidence marker, and
``tools/fix_bluebox_s1.py`` renumbers the appended block back.
"""
import importlib.util
import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.mapper import EpisodeMapper
from app.parser import parse_episode
from app.renamer import rename_season_folder

_spec = importlib.util.spec_from_file_location(
    "fix_bluebox_s1",
    os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "tools", "fix_bluebox_s1.py"))
fix_bluebox = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fix_bluebox)


def _magic(ep: int) -> str:
    return (f"[Magic-Raws] アオのハコ #{ep:02d}「タイトル{ep}」"
            "(BD 1920x1080 x265 FLAC SUP).mkv")


class TestHashMarker(unittest.TestCase):
    def test_magic_raws_names(self):
        for ep in (1, 15, 24, 25):
            guess = parse_episode(_magic(ep), "青之箱")
            self.assertEqual(guess.episode, ep, _magic(ep))
            self.assertEqual(guess.confidence, "high")
            self.assertEqual(guess.reason, "#NN")

    def test_hash_year_is_not_an_episode(self):
        guess = parse_episode("Show #2024 special.mkv", "Show")
        self.assertIsNone(guess.episode)

    def test_sxxeyy_still_wins(self):
        guess = parse_episode("Show S01E05 #12.mkv", "Show")
        self.assertEqual((guess.season, guess.episode), (1, 5))


class TestBlueBoxScenario(unittest.TestCase):
    """S2 present as E26-E37; S1 #01-#25 dropped in -> E01-E25."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.show = os.path.join(self.tmp, "青之箱 (2024)")
        self.s01 = os.path.join(self.show, "Season 01")
        os.makedirs(self.s01)
        for ep in range(26, 38):
            with open(os.path.join(
                    self.s01, f"青之箱 - S01E{ep} - 集{ep}.mkv"),
                    "wb") as f:
                f.write(b"x" * ep)
        for ep in range(1, 26):
            with open(os.path.join(self.s01, _magic(ep)), "wb") as f:
                f.write(b"y" * ep)
        seasons = {1: {i: f"集{i}" for i in range(1, 38)}}
        air = {1: {i: ("2024-10-03" if i <= 25 else "2026-01-01")
                   for i in range(1, 38)}}
        self.mapper = EpisodeMapper(seasons, None, air)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_s1_lands_on_e01_e25(self):
        result = rename_season_folder(self.s01, "青之箱", self.show,
                                      self.mapper)
        self.assertEqual(result.pending, [])
        self.assertEqual(len(result.renamed), 25)
        names = sorted(os.listdir(self.s01))
        for ep in range(1, 38):
            self.assertIn(f"青之箱 - S01E{ep:02d} - 集{ep}.mkv"
                          if ep < 26 else
                          f"青之箱 - S01E{ep} - 集{ep}.mkv", names)


class TestFixBlueBoxTool(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.show = os.path.join(self.tmp, "青之箱 (2024)")
        self.s01 = os.path.join(self.show, "Season 01")
        os.makedirs(os.path.join(self.show, ".orz"))
        os.makedirs(self.s01)
        # Season 2 with titles, appended S1 block title-less.
        for ep in range(26, 38):
            open(os.path.join(self.s01, f"青之箱 - S01E{ep} - 集{ep}.mkv"),
                 "wb").write(b"x" * ep)
        for ep in range(38, 63):
            open(os.path.join(self.s01, f"青之箱 - S01E{ep}.mkv"),
                 "wb").write(b"y" * ep)
        open(os.path.join(self.s01, "青之箱 - S01E38.zh.srt"),
             "wb").write(b"sub")
        with open(os.path.join(self.show, ".orz", "episodes.json"),
                  "w", encoding="utf-8") as f:
            json.dump({"seasons": {"1": {str(i): f"集{i}"
                                         for i in range(1, 38)}}}, f)
        for state in ("state.json", "snapshots.json"):
            open(os.path.join(self.show, ".orz", state), "w").write("{}")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_dry_run_changes_nothing(self):
        rc = fix_bluebox.main(["--dry-run", self.show])
        self.assertEqual(rc, 0)
        self.assertTrue(os.path.exists(
            os.path.join(self.s01, "青之箱 - S01E38.mkv")))

    def test_renumbers_block_back(self):
        rc = fix_bluebox.main([self.show])
        self.assertEqual(rc, 0)
        names = sorted(os.listdir(self.s01))
        for ep in range(1, 26):
            self.assertIn(f"青之箱 - S01E{ep:02d} - 集{ep}.mkv", names)
        self.assertIn("青之箱 - S01E01 - 集1.zh.srt", names)
        self.assertFalse(any("S01E38" in n for n in names))
        self.assertFalse(os.path.exists(
            os.path.join(self.show, ".orz", "state.json")))
        self.assertFalse(os.path.exists(
            os.path.join(self.show, ".orz", "snapshots.json")))

    def test_wrong_shape_stops(self):
        os.remove(os.path.join(self.s01, "青之箱 - S01E62.mkv"))
        rc = fix_bluebox.main([self.show])
        self.assertEqual(rc, 1)
        self.assertTrue(os.path.exists(
            os.path.join(self.s01, "青之箱 - S01E38.mkv")))


if __name__ == "__main__":
    unittest.main()
