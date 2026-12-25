import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "pipeline"))

import build_site  # noqa: E402


def hot_event(index, *, source=None, extra_source=False):
    source = source or f"Example RSS {index}"
    items = [{"source": source}]
    if extra_source:
        items.append({"source": "Second source"})
    return {
        "event_id": f"event-{index}",
        "zh_title": f"这是一条很长的移动端热榜标题 {index} <测试>",
        "zh_summary": "用于验证完整榜单移动端布局的中文摘要。",
        "category": "agent",
        "importance": 80,
        "reason": "值得关注",
        "heat": 100 - index,
        "published": f"2026-08-{13 - index:02d}T08:00:00+08:00",
        "items": items,
    }


class HotPageTests(unittest.TestCase):
    def test_hot_page_uses_dedicated_responsive_ranking_structure(self):
        page = build_site.render_hot_page([
            hot_event(1, source="主编收录", extra_source=True),
            hot_event(2),
            hot_event(3),
            hot_event(4),
        ], "")

        self.assertIn('<main class="wrap rank-page">', page)
        self.assertIn('<div class="rank-list">', page)
        self.assertNotIn("查看最新", page)
        self.assertIn('href="index.html"', page)
        self.assertEqual(page.count('class="rank-entry"'), 4)
        self.assertEqual(page.count('class="rank-story"'), 4)
        self.assertEqual(page.count('class="rank-no is-top"'), 3)
        self.assertNotIn('<a class="hrow"', page)
        self.assertIn("数据领域近 7 天热度 TOP 9", page)

    def test_hot_page_keeps_source_and_heat_separate_and_escapes_title(self):
        page = build_site.render_hot_page([
            hot_event(1, source="主编收录", extra_source=True),
        ], "")

        self.assertIn('<span class="card-source-name">DataHot 精选</span>', page)
        self.assertIn('另有 <b>1 家信源</b>报道：Second source', page)
        self.assertIn('<span class="heatnum"', page)
        self.assertIn('<details class="why" open>', page)
        self.assertIn('用于验证完整榜单移动端布局的中文摘要。', page)
        self.assertIn('<p>值得关注</p>', page)
        self.assertIn('class="card-time"', page)
        self.assertIn("&lt;测试&gt;", page)
        self.assertNotIn("<测试>", page)

    def test_mobile_ranking_keeps_full_titles_and_collapsed_ranking_explanation(self):
        css = build_site.THEME_ASSET.read_text()
        page = build_site.render_hot_page([hot_event(1)], "")

        self.assertIn(".rank-entry { grid-template-columns: 18px minmax(0,1fr);", css)
        self.assertIn(".rank-story .item h3", css)
        self.assertIn("-webkit-line-clamp: unset; overflow: visible; white-space: normal", css)
        self.assertIn('<h3><a href="e/event-1.html">', page)
        self.assertIn('<details class="rank-note"><summary>热度如何计算</summary>', page)
        self.assertNotIn('<details class="rank-note" open', page)

    def test_hot_page_explains_the_current_ranking_formula(self):
        page = build_site.render_hot_page([hot_event(1)], "")

        self.assertIn("内容质量45%", page)
        self.assertIn("趋势55%（48小时半衰新鲜度、社区信号与多信源印证）", page)
        self.assertIn("按热度降序，同一信源最多 2 条", page)

    def test_hot_page_has_its_own_navigation_state(self):
        page = build_site.render_hot_page([hot_event(1)], "")
        self.assertIn('data-nav-active="hot"', page)
        self.assertIn('href="index.html" class="" data-home-top', page)
        self.assertNotIn('href="index.html" class="on"', page)
        self.assertNotIn('class="mi on" href="index.html"', page)
        self.assertIn('class="tabbar-more on"', page)
        self.assertIn('class="more-link on" href="hot.html" aria-current=page', page)


if __name__ == "__main__":
    unittest.main()
