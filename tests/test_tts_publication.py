"""Validate public audio capacity without mutating long-term source files."""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipeline"))
from release_guard import assess_site_capacity
import tts_generate
from tts_publication import archived_tracks, MANIFEST, stage_site


class PublicationTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.site = Path(directory.name) / "site"
        self.dest = self.site.parent / "pages"
        for folder in ("data", "e", "audio/2026/12"):
            (self.site / folder).mkdir(parents=True)
        self.now = datetime.now(timezone.utc)
        self.ids = ["%012x" % i for i in range(12)]
        self.paths = [f"audio/2026/12/{k}-aaaaaaaaaaaa.mp3" for k in self.ids]
        self.items = {}
        for key, file in zip(self.ids, self.paths):
            (self.site / file).write_bytes(b"speech")
            self.items[key] = {"audio_path": file, "status": "ready",
                               "generated_at": (self.now - timedelta(days=9)).isoformat()}
        self.manifest = self.site / MANIFEST
        self.latest = self.site / "data/latest.json"
        self.save(self.ids[0])

    def save(self, *keys):
        self.manifest.write_text(json.dumps({"items": self.items}))
        self.latest.write_text(json.dumps({"events": [{"event_id": key} for key in keys]}))

    def test_only_known_unreferenced_tracks_stay_in_source(self):
        # Keep a recent file, an ambiguous date, an unfinished item, an
        # existing detail, JSON/HTML references, orphans and duplicate owners.
        self.items[self.ids[1]]["generated_at"] = self.now.isoformat()
        self.items[self.ids[2]]["generated_at"] = "invalid"
        self.items[self.ids[3]]["status"] = "pending"
        (self.site / "e" / (self.ids[4] + ".html")).write_text("old")
        (self.site / "embed.json").write_text(" " * 131047 + self.paths[5].replace("/", "\\/"))
        (self.site / "other.html").write_text('<audio src="../' + self.paths[6] + '">')
        del self.items[self.ids[7]]
        self.items["f" * 12] = dict(self.items[self.ids[8]])
        self.items[self.ids[9]]["audio_path"] = self.paths[10]
        self.save(self.ids[0])
        before = self.manifest.read_bytes()
        omitted = stage_site(self.site, self.dest)
        self.assertEqual(omitted, {self.ids[11]: self.paths[11]})
        self.assertEqual(self.manifest.read_bytes(), before)
        self.assertTrue(all((self.site / p).read_bytes() == b"speech" for p in self.paths))
        self.assertEqual(assess_site_capacity(self.dest)["audio_bytes"], 11 * 6)
        self.assertEqual(set(json.loads((self.dest / MANIFEST).read_bytes())["items"]),
                         set(self.items) - set(omitted))
        self.assertFalse((self.dest / self.paths[11]).exists())
        self.save(self.ids[0], self.ids[11])
        restored = self.dest.with_name("restored")
        self.assertEqual(stage_site(self.site, restored), {})
        self.assertEqual((restored / self.paths[11]).read_bytes(), b"speech")

    def test_preflight_only_subtracts_provably_absent_recordings(self):
        listing = "".join("100644 blob aabbcc 6\t" + p + "\n" for p in [
            "data/latest.json", "audio/unknown.mp3", self.paths[1], self.paths[2],
            "e/" + self.ids[1] + ".html",
        ])
        with patch.object(tts_generate.subprocess, "run", return_value=SimpleNamespace(stdout=listing)):
            cap = tts_generate.published_capacity(self.site, "origin/gh-pages")
        self.assertIn(self.paths[0], cap["files"])
        self.assertIn(self.paths[1], cap["files"])
        self.assertNotIn(self.paths[2], cap["files"])
        self.assertEqual(cap["audio_bytes"], 3 * 6)

    def test_incomplete_catalog_and_unsafe_trees_never_drop_audio(self):
        self.save()
        self.assertEqual(archived_tracks(self.site), {})
        self.save(self.ids[0], self.ids[0])
        self.assertEqual(archived_tracks(self.site), {})
        with self.assertRaises(ValueError):
            stage_site(self.site, self.site / "copy")
        self.save(self.ids[0])
        (self.site / "link").symlink_to(self.site / self.paths[0])
        with self.assertRaises(ValueError):
            stage_site(self.site, self.dest)


if __name__ == "__main__":
    unittest.main()
