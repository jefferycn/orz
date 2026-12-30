"""v2.9.0 tests — movie directories (one folder per movie).

The folder name is the TMDB movie query (``Title (Year)``), exactly
like a show folder: a new folder is matched against TMDB movies,
``movie.nfo`` is written, and the video + subtitles inside rename
to ``Title (Year)``.  Renames then read only the local nfo.
Events only, same as shows: existing movie folders are not
touched at startup, unchanged folders are snapshot-skipped, and
nothing is ever overwritten or guessed (several videos without
part markers pend instead of picking one).
"""
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import cli
from app.nfo import generate_movie_nfo, read_movie_nfo
from app.renamer import rename_movie_folder
from app.tmdb import find_exact_match
from app.watcher import EventWatcher, Watcher, process_movie_folder

MOVIE = {"id": 535167, "title": "流浪地球", "original_title": "流浪地球",
         "overview": "太阳即将毁灭", "vote_average": 7.0,
         "vote_count": 1000, "release_date": "2019-02-05"}


class FakeTmdb:
    def __init__(self):
        self.find_calls = 0

    def find_movie(self, title, year):
        self.find_calls += 1
        if (title, year) == ("流浪地球", 2019):
            return dict(MOVIE)
        return None

    def get_movie(self, movie_id):
        return dict(MOVIE)


def _write(path: str, data: bytes = b"x") -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)


def _wait_for(predicate, timeout=10.0, step=0.05):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(step)
    return predicate()


class TestFindMovie(unittest.TestCase):
    def test_exact_match_movie_fields(self):
        results = [
            {"title": "流浪地球2", "original_title": "流浪地球2",
             "release_date": "2023-01-22"},
            {"title": "流浪地球", "original_title": "流浪地球",
             "release_date": "2019-02-05"},
        ]
        hit = find_exact_match(results, "流浪地球", 2019,
                               name_keys=("title", "original_title"),
                               date_key="release_date")
        self.assertEqual(hit["release_date"], "2019-02-05")

    def test_no_match_returns_none(self):
        results = [{"title": "别的片", "original_title": "Other",
                    "release_date": "2020-01-01"}]
        self.assertIsNone(find_exact_match(
            results, "流浪地球", 2019,
            name_keys=("title", "original_title"),
            date_key="release_date"))


class TestMovieNfo(unittest.TestCase):
    def test_round_trip(self):
        tmp = tempfile.mkdtemp()
        try:
            generate_movie_nfo(MOVIE, tmp)
            self.assertEqual(read_movie_nfo(tmp),
                             {"tmdbid": 535167, "title": "流浪地球",
                              "year": 2019})
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_jellyfin_forms(self):
        # Jellyfin writes <uniqueid type="tmdb"> and may leave
        # <year> empty; the year then comes from <premiered>.
        tmp = tempfile.mkdtemp()
        try:
            with open(os.path.join(tmp, "movie.nfo"), "w",
                      encoding="utf-8") as f:
                f.write('<?xml version="1.0" encoding="utf-8"?>\n'
                        "<movie><title>流浪地球</title>"
                        '<uniqueid type="tmdb">535167</uniqueid>'
                        "<year></year><premiered>2019-02-05</premiered>"
                        "</movie>")
            self.assertEqual(read_movie_nfo(tmp),
                             {"tmdbid": 535167, "title": "流浪地球",
                              "year": 2019})
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class TestRenameMovieFolder(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.movie_dir = os.path.join(self.tmp, "流浪地球 (2019)")
        os.makedirs(self.movie_dir)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _ls(self):
        return sorted(os.listdir(self.movie_dir))

    def test_single_video_and_subtitles(self):
        for name in ("The.Wandering.Earth.2019.1080p.WEB-DL.mkv",
                     "The.Wandering.Earth.2019.1080p.WEB-DL.zh.srt",
                     "The.Wandering.Earth.2019.1080p.WEB-DL.en.ass",
                     "sample.mkv", "poster.jpg"):
            _write(os.path.join(self.movie_dir, name))
        result = rename_movie_folder(self.movie_dir, "流浪地球", 2019)
        self.assertEqual(result.pending, [])
        self.assertEqual(len(result.renamed), 3)
        self.assertEqual(self._ls(), [
            "poster.jpg", "sample.mkv",
            "流浪地球 (2019).en.ass", "流浪地球 (2019).mkv",
            "流浪地球 (2019).zh.srt"])

    def test_already_named_video_late_subtitle(self):
        _write(os.path.join(self.movie_dir, "流浪地球 (2019).mkv"))
        _write(os.path.join(self.movie_dir, "whatever.zh.srt"))
        result = rename_movie_folder(self.movie_dir, "流浪地球", 2019)
        self.assertEqual(result.pending, [])
        self.assertEqual(result.renamed,
                         [("whatever.zh.srt", "流浪地球 (2019).zh.srt")])
        self.assertEqual(result.skipped, ["流浪地球 (2019).mkv"])

    def test_multiple_videos_no_markers_pend(self):
        _write(os.path.join(self.movie_dir, "movie-a.mkv"))
        _write(os.path.join(self.movie_dir, "movie-b.mkv"))
        result = rename_movie_folder(self.movie_dir, "流浪地球", 2019)
        self.assertEqual(result.renamed, [])
        self.assertEqual(len(result.pending), 1)
        self.assertIn("part markers", result.pending[0]["reason"])
        self.assertEqual(self._ls(), ["movie-a.mkv", "movie-b.mkv"])

    def test_parts_rename_with_subtitles(self):
        for name in ("earth-cd1.mkv", "earth-cd1.zh.srt",
                     "earth-cd2.mkv", "earth-cd2.zh.srt"):
            _write(os.path.join(self.movie_dir, name))
        result = rename_movie_folder(self.movie_dir, "流浪地球", 2019)
        self.assertEqual(result.pending, [])
        self.assertEqual(len(result.renamed), 4)
        self.assertEqual(self._ls(), [
            "流浪地球 (2019) - part1.mkv",
            "流浪地球 (2019) - part1.zh.srt",
            "流浪地球 (2019) - part2.mkv",
            "流浪地球 (2019) - part2.zh.srt"])

    def test_subtitle_collision_never_overwrites(self):
        _write(os.path.join(self.movie_dir, "earth.mkv"))
        _write(os.path.join(self.movie_dir, "a.zh.srt"), b"first")
        _write(os.path.join(self.movie_dir, "b.zh.srt"), b"second")
        result = rename_movie_folder(self.movie_dir, "流浪地球", 2019)
        self.assertEqual(len(result.pending), 1)
        self.assertIn("already exists", result.pending[0]["reason"])
        # One subtitle won the name; the other kept its own name
        # and its content — nothing was overwritten.
        with open(os.path.join(self.movie_dir,
                               "流浪地球 (2019).zh.srt"), "rb") as f:
            self.assertIn(f.read(), (b"first", b"second"))
        self.assertEqual(len(self._ls()), 3)


class TestProcessMovieFolder(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.movie_dir = os.path.join(self.tmp, "流浪地球 (2019)")
        os.makedirs(self.movie_dir)
        _write(os.path.join(self.movie_dir, "earth.2019.1080p.mkv"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_creates_nfo_and_renames_in_one_pass(self):
        result = process_movie_folder(self.movie_dir, client=FakeTmdb())
        self.assertIsNotNone(result)
        self.assertEqual(result.pending, [])
        self.assertTrue(os.path.exists(
            os.path.join(self.movie_dir, "movie.nfo")))
        self.assertTrue(os.path.exists(
            os.path.join(self.movie_dir, "流浪地球 (2019).mkv")))

    def test_no_match_leaves_files_alone(self):
        other = os.path.join(self.tmp, "不存在的片 (2099)")
        os.makedirs(other)
        _write(os.path.join(other, "x.mkv"))
        result = process_movie_folder(other, client=FakeTmdb())
        self.assertIsNone(result)
        self.assertEqual(sorted(os.listdir(other)), ["x.mkv"])

    def test_offline_rename_from_nfo(self):
        generate_movie_nfo(MOVIE, self.movie_dir)
        result = process_movie_folder(self.movie_dir, client=None)
        self.assertIsNotNone(result)
        self.assertEqual(len(result.renamed), 1)
        self.assertTrue(os.path.exists(
            os.path.join(self.movie_dir, "流浪地球 (2019).mkv")))

    def test_bad_nfo_left_alone(self):
        with open(os.path.join(self.movie_dir, "movie.nfo"), "w",
                  encoding="utf-8") as f:
            f.write("<movie><title>流浪地球</title></movie>")
        result = process_movie_folder(self.movie_dir, client=FakeTmdb())
        self.assertIsNone(result)
        self.assertTrue(os.path.exists(
            os.path.join(self.movie_dir, "earth.2019.1080p.mkv")))


class TestMovieRoots(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.movie_root = os.path.join(self.tmp, "Movie")
        os.makedirs(self.movie_root)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _drop_movie(self, name="流浪地球 (2019)"):
        movie_dir = os.path.join(self.movie_root, name)
        os.makedirs(movie_dir)
        _write(os.path.join(movie_dir, "earth.2019.1080p.mkv"))
        return movie_dir

    def test_scan_once_movie_root(self):
        movie_dir = self._drop_movie()
        watcher = Watcher(FakeTmdb(), roots=[], stable_seconds=0,
                          movie_roots=[self.movie_root])
        watcher.scan_once()
        self.assertTrue(os.path.exists(
            os.path.join(movie_dir, "movie.nfo")))
        self.assertTrue(os.path.exists(
            os.path.join(movie_dir, "流浪地球 (2019).mkv")))
        # Second scan: snapshot unchanged, folder not re-opened.
        watcher.scan_once()
        self.assertTrue(os.path.exists(
            os.path.join(movie_dir, "流浪地球 (2019).mkv")))

    def test_event_watcher_movie_drop(self):
        # Pre-existing folder: untouched at startup (events only).
        old_dir = self._drop_movie()
        watcher = EventWatcher(FakeTmdb(), roots=[],
                               stable_seconds=0.3,
                               movie_roots=[self.movie_root])
        t = threading.Thread(target=watcher.watch, daemon=True)
        t.start()
        try:
            time.sleep(1.0)
            self.assertFalse(os.path.exists(
                os.path.join(old_dir, "movie.nfo")))
            # A new file event in the folder processes it.
            _write(os.path.join(old_dir, "earth.2019.zh.srt"))
            self.assertTrue(_wait_for(lambda: os.path.exists(
                os.path.join(old_dir, "流浪地球 (2019).mkv"))))
            self.assertTrue(os.path.exists(
                os.path.join(old_dir, "流浪地球 (2019).zh.srt")))
        finally:
            watcher.stop()


class TestCliMovieFlag(unittest.TestCase):
    def test_create_movie_flag(self):
        tmp = tempfile.mkdtemp()
        try:
            movie_dir = os.path.join(tmp, "流浪地球 (2019)")
            os.makedirs(movie_dir)
            with mock.patch.dict(os.environ, {"TMDB_API_KEY": "x"}), \
                    mock.patch.object(cli, "TmdbClient",
                                      lambda *a, **k: FakeTmdb()):
                rc = cli.main(["create", "--movie", movie_dir])
            self.assertEqual(rc, 0)
            self.assertTrue(os.path.exists(
                os.path.join(movie_dir, "movie.nfo")))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_folder_command_autodetects_movie(self):
        # `orz folder` on a folder holding movie.nfo renames the
        # movie offline (no API key needed).
        tmp = tempfile.mkdtemp()
        try:
            movie_dir = os.path.join(tmp, "流浪地球 (2019)")
            os.makedirs(movie_dir)
            generate_movie_nfo(MOVIE, movie_dir)
            _write(os.path.join(movie_dir, "earth.2019.1080p.mkv"))
            with mock.patch.dict(os.environ, {}, clear=True):
                rc = cli.main(["folder", movie_dir])
            self.assertEqual(rc, 0)
            self.assertTrue(os.path.exists(
                os.path.join(movie_dir, "流浪地球 (2019).mkv")))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
