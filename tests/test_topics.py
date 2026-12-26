import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "pipeline"))
import build_site  # noqa: E402


class RetiredDirectoryTests(unittest.TestCase):
    def assert_redirect(self, path, home):
        page = path.read_text(encoding="utf-8")
        self.assertIn('name="robots" content="noindex,follow"', page)
        self.assertIn('Content-Security-Policy', page)
        self.assertIn(f'http-equiv="refresh" content="0;url={home}"', page)
        self.assertIn(f'<a href="{home}">DataHot</a>', page)
        self.assertNotIn('<script', page)
        self.assertNotIn('旧内容', page)
        self.assertNotIn('<nav', page)

    def test_all_known_bookmarks_return_to_the_latest_feed(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            build_site.write_retired_navigation_redirects(root)
            for name in ("topics.html", "sources.html"):
                self.assert_redirect(root / name, "index.html")
            for topic in build_site.TOPICS_META:
                self.assert_redirect(root / "topics" / (topic["slug"] + ".html"), "../index.html")

    def test_incremental_rebuild_replaces_stale_unlisted_slugs(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "topics").mkdir()
            stale = root / "topics" / "retired.html"
            stale.write_text("旧内容", encoding="utf-8")
            build_site.write_retired_navigation_redirects(root)
            self.assert_redirect(stale, "../index.html")

    def test_retired_directory_cannot_overwrite_a_linked_target(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            target = root / "protected"
            target.write_text("preserve", encoding="utf-8")
            (root / "topics.html").symlink_to(target)
            with self.assertRaises(ValueError):
                build_site.write_retired_navigation_redirects(root)
            self.assertEqual(target.read_text(encoding="utf-8"), "preserve")

    def test_reader_filters_remain_available_without_a_directory(self):
        filters = build_site.render_home_filter_chips([{"topics": ["Data Agent", "财务经营"]}])
        self.assertIn('data-topic="Data Agent"', filters)
        self.assertIn('data-topic="财务经营"', filters)
        self.assertNotIn('href="topics', filters)
        for prefix in ("", "../"):
            markup = build_site.sidebar("cases", prefix=prefix) + build_site.tabbar("cases", prefix) + build_site.site_footer(prefix)
            for name in ("topics.html", "sources.html", "topics/"):
                self.assertNotIn(name, markup)


if __name__ == "__main__":
    unittest.main()
