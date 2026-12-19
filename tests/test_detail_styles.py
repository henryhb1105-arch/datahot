import hashlib
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "pipeline"))

import build_site  # noqa: E402


def event():
    return {
        "event_id": "abcdef123456",
        "zh_title": "详情页样式测试事件",
        "zh_summary": "验证共享样式外置。",
        "reason": "减少重复内联样式。",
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
        "content_blocks": [],
        "full_zh": "这是原文正文。",
    }


def product_case():
    return {
        "event_id": "abcdef123456",
        "product": "Databricks Genie One",
        "product_type": "Data Agent",
        "task_type": "问数据",
        "design_questions": ["入口与提问"],
        "hero_figure_id": "",
        "user_problem": "业务用户难以在多个工具间完成从问题到结果的分析。",
        "modules": ["桌面入口"],
        "interactions": ["上传文件后直接追问"],
        "official_facts": ["官方演示展示了桌面应用和文件上传流程。"],
        "datahot_interpretation": ["把入口前移，减少业务用户寻找数据工具的成本。"],
        "tradeoffs": ["入口更简单，但复杂配置仍需专业用户完成。"],
        "takeaways": ["把高频任务放在用户已有工作环境中。"],
        "limitations": ["不能据此推断所有权限治理能力。"],
        "observed_at": "2026-08-26",
    }


class DetailStylesheetTests(unittest.TestCase):
    def test_detail_stylesheet_keeps_cascade_order_without_template_braces(self):
        css = build_site.load_css()
        sheet = build_site.detail_stylesheet(css)
        layers = [
            css,
            build_site.SHARED_CSS,
            build_site.CASE_DETAIL_CSS,
            build_site.DETAIL_PAGE_CSS,
            build_site.SHARE_CSS,
        ]
        positions = [sheet.index(layer) for layer in layers]
        self.assertEqual(positions, sorted(positions))
        self.assertIn(".article{max-width:1040px", build_site.DETAIL_PAGE_CSS)
        self.assertIn(".article-layout.has-toc{display:grid", build_site.DETAIL_PAGE_CSS)
        self.assertNotIn("{{", build_site.DETAIL_PAGE_CSS)
        self.assertIn("@media(max-width:600px){.article{padding-left:16px", build_site.DETAIL_PAGE_CSS)
        # 案例样式只使用 .product-case-* 作用域，可安全放入全站共享文件。
        self.assertIn(".product-case-breakdown{", build_site.CASE_DETAIL_CSS)

    def test_unversioned_render_detail_keeps_inline_styles_for_existing_callers(self):
        item = event()
        css = ".legacy-css{color:red}"
        page = build_site.render_detail(item, [item], css)
        self.assertNotIn("detail.css", page)
        self.assertIn("<style>" + css, page)
        self.assertIn(build_site.DETAIL_PAGE_CSS, page)
        self.assertNotIn(build_site.CASE_DETAIL_CSS, page)
        self.assertIn(build_site.SHARE_CSS, page)

    def test_external_stylesheet_replaces_all_inline_detail_styles(self):
        item = event()
        css = ".legacy-css{color:red}"
        page = build_site.render_detail(
            item, [item], css, detail_css_url="../detail.css?v=abcdef123456",
        )
        head = page.split("</head>", 1)[0]
        self.assertIn('<link rel="stylesheet" href="../detail.css?v=abcdef123456">', head)
        self.assertNotIn("<style", page)
        self.assertNotIn("</style>", page)
        self.assertNotIn(css, page)
        self.assertNotIn(build_site.DETAIL_PAGE_CSS, page)
        self.assertLess(head.index("../detail.css?v="), head.index("theme.css?v="))
        self.assertIn("Content-Security-Policy", head)

    def test_external_stylesheet_keeps_product_case_breakdown(self):
        item = event()
        page = build_site.render_detail(
            item, [item], ".legacy-css{color:red}", product_case=product_case(),
            detail_css_url="../detail.css?v=abcdef123456",
        )
        self.assertIn('<link rel="stylesheet" href="../detail.css?v=abcdef123456">', page)
        self.assertNotIn("<style", page)
        self.assertIn("产品设计拆解", page)

    def test_write_detail_stylesheet_versions_content_hash_and_overwrites(self):
        with tempfile.TemporaryDirectory() as directory:
            site = Path(directory)
            css = ".a{color:red}"
            first = build_site.write_detail_stylesheet(css, site)
            content = (site / "detail.css").read_text(encoding="utf-8")
            digest = hashlib.sha256(content.encode("utf-8")).hexdigest()[:12]
            self.assertEqual(first, f"../detail.css?v={digest}")
            self.assertEqual(content, build_site.detail_stylesheet(css))

            second = build_site.write_detail_stylesheet(css + "\n.b{color:blue}", site)
            self.assertNotEqual(first, second)
            self.assertEqual(
                (site / "detail.css").read_text(encoding="utf-8"),
                build_site.detail_stylesheet(css + "\n.b{color:blue}"),
            )

    def test_write_detail_pages_forwards_external_stylesheet_url(self):
        item = event()
        with tempfile.TemporaryDirectory() as directory:
            detail_dir = Path(directory) / "e"
            build_site.write_detail_pages(
                [item], "", detail_dir=detail_dir,
                detail_css_url="../detail.css?v=abcdef123456",
            )
            page = (detail_dir / "abcdef123456.html").read_text(encoding="utf-8")
        self.assertIn('<link rel="stylesheet" href="../detail.css?v=abcdef123456">', page)
        self.assertNotIn("<style", page)

    def test_write_detail_pages_default_keeps_inline_styles(self):
        item = event()
        with tempfile.TemporaryDirectory() as directory:
            detail_dir = Path(directory) / "e"
            build_site.write_detail_pages([item], ".legacy-css{color:red}", detail_dir=detail_dir)
            page = (detail_dir / "abcdef123456.html").read_text(encoding="utf-8")
        self.assertIn("<style>", page)
        self.assertNotIn("detail.css", page)


if __name__ == "__main__":
    unittest.main()
