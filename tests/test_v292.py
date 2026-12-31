"""v2.9.2 tests — ``01;`` glued number + subtitle gap-fill collision.

2026-12-31: 冰菓 subtitles named
``Hyouka. TV (2012) 01; BD_1080P_h265_flac.chs.ass`` (01-22) were
dropped into Season 01.  The ``;`` glued the episode number to
the next token, so every file looked unnumbered.  Subtitle-only
groups then gap-filled: subtitles do not own episode slots, so
all 22 computed the same gap episode (E20) — the first renamed
wrongly to E20, the other 21 pended on its target.

Fixes: ``;`` / ``,`` are separators in the parser, and a
subtitle-only group with no parseable number pends instead of
gap-filling.
"""
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.mapper import EpisodeMapper
from app.parser import parse_episode
from app.renamer import rename_season_folder


def _hyouka_sub(ep: int) -> str:
    return f"Hyouka. TV (2012) {ep:02d}; BD_1080P_h265_flac.chs.ass"


class TestGluedNumber(unittest.TestCase):
    def test_hyouka_subtitle_names(self):
        for ep in (1, 2, 20, 22):
            guess = parse_episode(_hyouka_sub(ep), "冰菓")
            self.assertEqual(guess.episode, ep, _hyouka_sub(ep))


class TestHyoukaScenario(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.show = os.path.join(self.tmp, "冰菓 (2012)")
        self.s01 = os.path.join(self.show, "Season 01")
        os.makedirs(self.s01)
        # Videos E01-E19 present (gap at E20, as in the incident).
        for ep in range(1, 20):
            with open(os.path.join(
                    self.s01, f"冰菓 - S01E{ep:02d} - 集{ep}.mkv"),
                    "wb") as f:
                f.write(b"x" * ep)
        for ep in range(1, 23):
            with open(os.path.join(self.s01, _hyouka_sub(ep)), "wb") as f:
                f.write(b"s" * ep)
        seasons = {1: {i: f"集{i}" for i in range(1, 23)}}
        self.mapper = EpisodeMapper(seasons, None, None)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_all_subtitles_land_on_their_episodes(self):
        result = rename_season_folder(self.s01, "冰菓", self.show,
                                      self.mapper)
        self.assertEqual(result.pending, [])
        self.assertEqual(len(result.renamed), 22)
        names = sorted(os.listdir(self.s01))
        for ep in range(1, 23):
            self.assertIn(f"冰菓 - S01E{ep:02d} - 集{ep}.chs.ass", names)


class TestSubtitleNeverGapFills(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.show = os.path.join(self.tmp, "冰菓 (2012)")
        self.s01 = os.path.join(self.show, "Season 01")
        os.makedirs(self.s01)
        for ep in range(1, 20):
            with open(os.path.join(
                    self.s01, f"冰菓 - S01E{ep:02d} - 集{ep}.mkv"),
                    "wb") as f:
                f.write(b"x" * ep)
        seasons = {1: {i: f"集{i}" for i in range(1, 23)}}
        self.mapper = EpisodeMapper(seasons, None, None)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_unnumbered_subtitle_batch_pends(self):
        for name in ("subtitle-a.chs.ass", "subtitle-b.chs.ass",
                     "subtitle-c.chs.ass"):
            with open(os.path.join(self.s01, name), "wb") as f:
                f.write(b"s")
        result = rename_season_folder(self.s01, "冰菓", self.show,
                                      self.mapper)
        self.assertEqual(result.renamed, [])
        self.assertEqual(len(result.pending), 3)
        for p in result.pending:
            self.assertIn("not gap-filled", p["reason"])


if __name__ == "__main__":
    unittest.main()
