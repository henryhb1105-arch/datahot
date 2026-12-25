import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "pipeline"))

import build_site  # noqa: E402


class ForMeBuildTests(unittest.TestCase):
    def test_latest_and_recommend_precede_audio_in_shared_navigation(self):
        sidebar = build_site.sidebar("for-me")
        self.assertLess(sidebar.index(">最新</a>"), sidebar.index(">推荐</a>"))
        self.assertLess(sidebar.index(">推荐</a>"), sidebar.index(">案例</a>"))
        self.assertLess(sidebar.index(">案例</a>"), sidebar.index(">主题</a>"))
        self.assertIn('class="mi on" href="for-me.html"', sidebar)

        primary = build_site.tabbar("for-me").split("</nav>", 1)[0]
        self.assertEqual(primary.count("<a "), 4)
        self.assertEqual(primary.count("<button "), 1)
        self.assertLess(primary.index("<span>最新</span>"), primary.index("<span>推荐</span>"))
        self.assertLess(primary.index("<span>推荐</span>"), primary.index("<span>音频</span>"))
        self.assertNotIn("<span>案例</span>", primary)
        self.assertIn('href="cases.html"', build_site.tabbar("for-me").split("</nav>", 1)[1])
        self.assertIn('href="for-me.html" class="on"', primary)

    def test_page_exposes_non_empty_preview_and_transparent_personalization(self):
        page = build_site.render_for_me_page("", "data/latest-lite.json")
        self.assertNotIn("值得读的变化，打开就看", page)
        script = (ROOT / "pipeline" / "assets" / "for-me.js").read_text(encoding="utf-8")
        self.assertIn("近期精选", script)
        self.assertIn('id="fmSettings"', page)
        self.assertIn('href="products.html"', page)
        self.assertIn('href="paths.html"', page)
        self.assertNotIn("为什么重要", script)
        self.assertNotIn("为你推荐", script)
        self.assertIn("fm-impact", script)
        self.assertIn("与你选择的 ", script)
        self.assertRegex(page, r'src="for-me\.js\?v=[a-f0-9]{12}"')
        self.assertRegex(page, r'src="content-affinity\.js\?v=[a-f0-9]{12}"')
        self.assertLess(page.index('content-affinity.js?'), page.index('for-me.js?'))
        self.assertIn('data-lite-url="data/latest-lite.json"', page)
        self.assertIn('data-nav-active="for-me"', page)

    def test_topic_page_can_seed_a_local_follow(self):
        topic = {"name": "Data Agent", "slug": "data-agent", "desc": "desc"}
        page = build_site.render_topic_page(topic, [], "")
        self.assertIn('../for-me.html?follow=topic:Data%20Agent', page)
        self.assertIn("＋ 关注此主题，在为你查看", page)

    def test_mobile_navigation_uses_five_slots_without_overflow_prone_labels(self):
        self.assertIn("grid-template-columns:repeat(5,minmax(0,1fr))", build_site.SHARED_CSS)
        primary = build_site.tabbar("home").split("</nav>", 1)[0]
        for label in ("最新", "推荐", "音频", "收藏", "更多"):
            self.assertIn(f"<span>{label}</span>", primary)
        self.assertNotIn("<span>主题</span>", primary)
        self.assertIn('href="topics.html"', build_site.tabbar("home").split("</nav>", 1)[1])

    def test_privacy_page_discloses_local_for_me_state(self):
        page = build_site.render_privacy_page("")
        self.assertIn("为你、收藏与内容反馈", page)
        self.assertIn("默认保存在本机", page)
        self.assertIn("关闭匿名统计后不上传", page)


if __name__ == "__main__":
    unittest.main()
