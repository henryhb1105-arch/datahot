import html
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "pipeline"))

import build_site  # noqa: E402


def case_event():
    return {
        "event_id": "abcdef123456",
        "zh_title": "Genie One 如何让业务用户直接完成数据分析",
        "zh_summary": "从桌面入口、文件协作到创建 Agent 的完整产品流程。",
        "reason": "展示真实产品流程",
        "category": "agent",
        "topics": ["Data Agent"],
        "vendors": ["Databricks"],
        "heat": 82,
        "importance": 82,
        "shelf": "evergreen",
        "published": "2026-08-26T10:00:00+08:00",
        "first_seen": "2026-08-26T10:00:00+08:00",
        "items": [{
            "source": "Databricks",
            "link": "https://example.com/genie-one",
            "title": "Introducing Genie One",
            "published": "2026-08-26T10:00:00+08:00",
        }],
        "content_blocks": [{
            "type": "figure",
            "id": "b-hero12345678",
            "cached_src": "../media/abcdef123456/hero123456789.png",
            "media_status": "cached",
            "alt": "Genie One 桌面入口",
            "source_url": "https://example.com/genie-one",
        }],
        "full_zh": "这是原文正文。",
    }


def product_case():
    return {
        "event_id": "abcdef123456",
        "product": "Databricks Genie One",
        "product_type": "Data Agent",
        "task_type": "问数据",
        "design_questions": ["入口与提问", "可信与溯源"],
        "hero_figure_id": "b-hero12345678",
        "user_problem": "业务用户难以在多个工具间完成从问题到结果的分析。",
        "modules": ["桌面入口", "文件协作", "Agent 配置"],
        "interactions": ["上传文件后直接追问", "从对话进入配置"],
        "official_facts": ["官方演示展示了桌面应用和文件上传流程。"],
        "datahot_interpretation": ["把入口前移，减少业务用户寻找数据工具的成本。"],
        "tradeoffs": ["入口更简单，但复杂配置仍需专业用户完成。"],
        "takeaways": ["把高频任务放在用户已有工作环境中。"],
        "limitations": ["不能据此推断所有权限治理能力。"],
        "observed_at": "2026-08-26",
    }


class ProductCasesPageTests(unittest.TestCase):
    def test_navigation_keeps_cases_in_desktop_and_mobile_more(self):
        desktop = build_site.sidebar("cases")
        self.assertLess(desktop.index(">推荐</a>"), desktop.index(">案例</a>"))
        self.assertLess(desktop.index(">案例</a>"), desktop.index(">收藏</a>"))
        self.assertIn('class="mi on" href="cases.html"', desktop)

        mobile = build_site.tabbar("cases")
        primary, more = mobile.split("</nav>", 1)
        for label in ("最新", "推荐", "音频", "收藏", "更多"):
            self.assertIn(f"<span>{label}</span>", primary)
        self.assertNotIn("<span>主题</span>", primary)
        self.assertNotIn('href="topics.html"', more)
        self.assertIn('class="more-link on" href="cases.html"', more)

    def test_cases_page_keeps_search_filters_and_comparison_for_new_records(self):
        page = build_site.render_cases_page(
            [product_case()], [case_event()], build_site.load_css(),
        )
        self.assertIn("数据产品设计库", page)
        self.assertIn("data-case-search", page)
        self.assertIn('data-case-filter-kind="question"', page)
        self.assertIn('data-case-filter-kind="product"', page)
        self.assertIn('data-case-filter-kind="task"', page)
        self.assertIn('data-product-type="Data Agent"', page)
        self.assertIn('data-task-type="问数据"', page)
        self.assertIn('data-design-questions="入口与提问|可信与溯源"', page)
        self.assertIn('data-analytics-list="1" data-event-id="abcdef123456"', page)
        self.assertIn('src="media/abcdef123456/hero123456789.png"', page)
        self.assertIn('aria-label="设计问题"', page)
        self.assertIn(f'data-compare-problem="{product_case()["user_problem"]}"', page)
        self.assertIn(f'data-compare-takeaway="{product_case()["takeaways"][0]}"', page)
        self.assertIn('data-case-category="agent"', page)
        self.assertIn('data-case-tag="问数据"', page)
        self.assertIn("产品截图", page)
        self.assertNotIn("张原文图", page)
        self.assertIn("data-case-image", page)
        self.assertIn('class="case-card-title"', page)
        self.assertIn('class="grid front"', page)
        self.assertRegex(page, r'href="case-library\.css\?v=[a-f0-9]{12}"')
        self.assertIn("data-case-compare-toggle", page)
        self.assertIn("data-case-compare-dialog", page)
        self.assertIn("@media(max-width:600px)", page)
        self.assertRegex(page, r'src="cases\.js\?v=[a-f0-9]{12}"')

    def test_catalog_uses_the_original_identifiers_and_local_screens(self):
        events = json.loads((ROOT / "site/data/latest.json").read_text(encoding="utf-8"))["events"]
        cases = build_site.load_product_cases(events=events)
        studies = build_site.load_studies(events)
        page = build_site.render_cases_page(cases, events, "", studies)
        self.assertIn('<h1>案例</h1>', page)
        self.assertIn('href="cases.html?category=all"', page)
        self.assertIn('href="paths.html"', page)
        self.assertIn('href="products.html"', page)
        self.assertIn('href="cases/compare.html"', page)
        self.assertIn('一次分析，<br>如何变成自动周报？', page)
        self.assertIn('href="cases/case-83357b7d65a2.html" class="headline"', page)
        self.assertNotIn('.oil-ui', page)
        self.assertNotIn('ui-mockup', page)
        cards = re.findall(r'<article class="piece .*?</article>', page, re.S)
        self.assertEqual(len(cards), 21)
        for slug, expected in (("agent", 10), ("platform", 5), ("bi", 2), ("business", 4)):
            self.assertIn(f'href="cases.html?category={slug}"', page)
            self.assertEqual(sum(f'data-case-category="{slug}"' in c for c in cards), expected)
            self.assertRegex(page, f'data-category-link="{slug}">[^<]*<span.*?<small>{expected} 个案例')
        ids = set()
        for card in cards:
            saved = json.loads(html.unescape(re.search(r'data-fav-record="([^"]+)"', card)[1]))
            self.assertIn(f'data-case-id="{saved["event_id"]}"', card)
            self.assertIn(f'data-fav="{saved["event_id"]}"', card)
            self.assertIn(f'class="case-card-title" href="{saved["detail_path"]}"', card)
            self.assertIn('data-case-compare-toggle', card)
            self.assertIn('data-case-image', card)
            ids.add(saved["event_id"])
        self.assertEqual(len(ids), len(cards))
        for src in re.findall(r'<img [^>]*?src="([^"]+)"', page):
            local = ROOT / ("pipeline/assets" if src.startswith("case-media/") else "site") / src
            self.assertTrue(local.is_file(), src)
        by_name = lambda card: re.search(r'<h3>([^<]*)</h3>', card)[1]
        self.assertEqual([by_name(c) for c in cards if " data-front" in c],
                         ["车队里，哪些车该优先检修？", "AI 如何选对图表类型？", "如何把一次对话变成分析项目？"])
        self.assertEqual([by_name(c) for c in cards if 'data-case-category="business"' in c],
                         ["车队里，哪些车该优先检修？", "停电后，抢修人员该先去哪？", "云成本如何追溯到具体项目？", "如何监测工地设备的电池？"])
        for term, path in (("修改 sql", "metabase-metabot"), ("结果不对", "wren-classic"), ("指标口径", "case-6c6fc36a363b")):
            matching = next(c for c in cards if f'href="cases/{path}.html"' in c)
            self.assertIn(term, re.search(r'data-search="([^"]+)"', matching)[1])

    def test_selected_detail_adds_design_breakdown_without_removing_reader_actions(self):
        event = case_event()
        page = build_site.render_detail(
            event, [event], build_site.load_css(), product_case=product_case(),
        )
        self.assertIn("产品设计拆解", page)
        self.assertIn("cases.html?question=", page)
        self.assertIn("官方说明", page)
        self.assertIn("DataHot 解读", page)
        self.assertIn("不能据此推断所有权限治理能力", page)
        self.assertIn('href="../cases.html"', page)
        self.assertIn('class="sbtn ghost favbtn"', page)
        self.assertIn('class="meta-source-link" href="https://example.com/genie-one"', page)
        self.assertIn('href="#articleBodyTitle"', page)
        self.assertIn('data-content-feedback', page)
        self.assertIn('class="more-link on" href="../cases.html"', page)

    def test_detail_writer_enriches_only_manifest_selected_events(self):
        event = case_event()
        with tempfile.TemporaryDirectory() as directory:
            detail_dir = Path(directory) / "e"
            build_site.write_detail_pages(
                [event], "", detail_dir=detail_dir,
                tts_manifest={"items": {}}, site_root=Path(directory),
                product_cases=[product_case()],
            )
            rendered = (detail_dir / "abcdef123456.html").read_text(encoding="utf-8")
        self.assertIn("产品设计拆解", rendered)
        self.assertIn("这篇内容对你有用吗", rendered)


if __name__ == "__main__":
    unittest.main()
