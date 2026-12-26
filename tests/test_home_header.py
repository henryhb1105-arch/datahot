import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "pipeline"))

import build_site  # noqa: E402


class HomeHeaderTests(unittest.TestCase):
    def test_opening_sentence_retains_the_point_and_preserves_original_copy(self):
        lead = "上新了。数据湖支持多种分析引擎，团队可以从同一份数据里验证结论。"
        summary = lead + "详情里还有相关技术说明。"
        self.assertEqual(build_site.card_summary(summary, False), lead)
        self.assertEqual(build_site.card_summary(summary, True), summary)
        self.assertEqual(build_site.card_summary("版本号 3.5.1", False), "版本号 3.5.1")

    def test_mobile_navigation_uses_the_same_icons_on_nested_routes(self):
        for active, prefix in (("audio", ""), ("home", "../"), ("cases", "../../")):
            bar = build_site.tabbar(active, prefix)
            for icon in ("news", "discover", "headphones", "heart", "more"):
                self.assertIn(build_site.ic(icon, 20), bar)
            self.assertIn(f'href="{prefix}audio.html"', bar)

    def test_additional_sources_count_publishers_not_duplicate_entries(self):
        item = {
            "event_id": "123456789abc", "zh_title": "标题", "zh_summary": "摘要",
            "reason": "理由", "category": "platform", "topics": [], "vendors": [],
            "heat": 59, "published": "2026-08-13T12:00:00+08:00",
            "first_seen": "2026-08-13T12:00:00+08:00",
            "items": [{"source": "Primary"}, {"source": " primary "},
                      {"source": "Independent & Co"}, {"source": "INDEPENDENT & CO"},
                      {"source": ""}, {"source": "中文信源"}],
        }
        card = build_site.render_card(item)
        self.assertIn("2 家信源", card)
        self.assertIn("Independent &amp; Co · 中文信源", card)
        item["items"] = [{"source": "Primary"}] * 41
        self.assertNotIn('class="also"', build_site.render_card(item))

    def test_secondary_links_remain_in_footer_without_crowding_sidebar(self):
        sidebar = build_site.sidebar("home")
        footer = build_site.site_footer("../")
        self.assertEqual(
            build_site.BLUESKY_PROFILE_URL,
            "https://bsky.app/profile/datahot.xiahongbin.com",
        )
        self.assertIn('data-analytics="outbound"', build_site.BLUESKY_FOOTER_LINK)
        self.assertIn('data-source="Bluesky"', build_site.BLUESKY_FOOTER_LINK)
        self.assertIn(build_site.BLUESKY_FOOTER_LINK, footer)
        self.assertIn('href="../privacy.html"', footer)
        self.assertIn('href="../sources.html"', footer)
        self.assertNotIn("GitHub", sidebar)
        self.assertNotIn("Bluesky", sidebar)
        self.assertNotIn("每 6 小时", sidebar)
        self.assertNotIn('class="mi" href="https://bsky.app/', sidebar)

    def test_domain_handle_verification_contains_only_the_account_did(self):
        with tempfile.TemporaryDirectory() as directory:
            path = build_site.write_bluesky_handle_verification(directory)
            self.assertEqual(path, Path(directory) / ".well-known" / "atproto-did")
            self.assertEqual(path.read_bytes(), build_site.BLUESKY_DID.encode("utf-8"))

    def test_brand_returns_to_audio_and_update_explanation_is_accessible(self):
        generated = datetime(2026, 8, 12, 8, 20, tzinfo=timezone.utc)
        header = build_site.render_home_brand_update(generated)
        self.assertIn('href="audio.html"', header)
        self.assertNotIn("data-home-refresh", header)
        self.assertIn('aria-label="DataHot 音频首页"', header)
        self.assertIn('href="sources.html#updates"', header)
        self.assertIn('datetime="2026-08-12T08:20:00+00:00"', header)
        self.assertIn("08-12 08:20 内容更新", header)
        self.assertIn("data-content-freshness", header)
        self.assertNotIn("每 6 小时", header)
        self.assertNotIn(build_site.UPDATE_MECHANISM, header)

    def test_sources_explain_schedule_without_promising_completion(self):
        page = build_site.render_sources_page([], {"generated_at": "2026-08-12T08:20:00+08:00"}, "")
        self.assertIn('id="updates"', page)
        self.assertEqual(page.count(build_site.UPDATE_MECHANISM), 1)
        self.assertIn("02:17、08:17、14:17、20:17", page)
        self.assertIn("可能延迟或失败", page)
        self.assertEqual(page.count('<main '), 1)
        self.assertEqual(page.count('</main>'), 1)

    def test_privacy_has_one_main_and_headline(self):
        page = build_site.render_privacy_page("")
        self.assertEqual(page.count('<main '), 1)
        self.assertEqual(page.count('</main>'), 1)
        self.assertEqual(page.count('<h1>'), 1)

    def test_home_build_uses_compact_timeline_copy_and_insight_chip(self):
        source = (ROOT / "pipeline" / "build_site.py").read_text(encoding="utf-8")
        self.assertNotIn("不限时间 · 每批 {DEFAULT_PAGE_SIZE} 条", source)
        self.assertIn('data-category="insight">AI分析</button>', source)
        self.assertIn('placeholder="搜索资讯"', source)
        chips = build_site.render_home_filter_chips([])
        self.assertIn('data-topic="all">全部</button>', chips)
        self.assertIn('data-editorial="true">编辑精选</button>', chips)

    def test_quality_guide_stays_in_more_or_relevant_search_only(self):
        chips = build_site.render_home_filter_chips([])
        primary, rest = chips.split('<details', 1)
        menu, results = rest.split('</details>', 1)
        self.assertNotIn("DQC", primary)
        self.assertIn('href="paths.html#data-quality">数据治理与质量', menu)
        self.assertIn('id="qualityPath" href="paths.html#data-quality" hidden', results)

    def test_completed_progressive_timeline_hides_load_more_button(self):
        self.assertIn(".load-more[hidden]{display:none}", build_site.SHARED_CSS)

    def test_home_filter_chips_use_short_labels_and_stable_order(self):
        events = [{"topics": [
            "ChatBI", "Data Agent", "语义层", "平台AI化", "BI变局",
            "湖仓", "实时分析", "数据人", "组织人才", "财务经营",
        ]}]
        chips = build_site.render_home_filter_chips(events)
        primary, more = chips.split('<details', 1)
        self.assertEqual(primary.count('class="fchip'), 5)
        self.assertIn('data-topic="Data Agent">Agent</button>', primary)
        self.assertIn('data-category="platform">数据平台</button>', primary)
        self.assertIn('data-category="bi">分析应用</button>', primary)
        self.assertNotIn('data-topic="语义层"', primary)
        technical, business = more.split('<legend>业务场景</legend>', 1)
        self.assertIn('data-topic="语义层"', technical)
        self.assertNotIn('data-topic="组织人才"', technical)
        self.assertIn('data-topic="组织人才"', business)
        self.assertIn('data-topic="财务经营"', business)
        self.assertNotIn('<details class="filter-more" id="filterMore" open', chips)

    def test_insight_chip_stays_available_when_agent_topic_is_inactive(self):
        chips = build_site.render_home_filter_chips([{"topics": ["语义层"]}])
        self.assertIn('data-category="insight">AI分析</button>', chips)
        self.assertIn('data-category="product">产品动态</button>', chips)

    def test_home_filter_chips_keep_canonical_topic_values_for_urls(self):
        chips = build_site.render_home_filter_chips([
            {"topics": ["Data Agent", "平台AI化", "实时分析"]},
        ])
        self.assertIn('data-topic="Data Agent">Agent</button>', chips)
        self.assertIn('data-topic="平台AI化">AI平台</button>', chips)
        self.assertIn('data-topic="实时分析">实时</button>', chips)

    def test_filter_chips_stay_single_line_and_scroll_on_desktop_and_mobile(self):
        self.assertIn(
            ".chiprow{display:flex;flex-wrap:nowrap;gap:8px;overflow-x:auto;overflow-y:hidden",
            build_site.SHARED_CSS,
        )
        self.assertIn(
            ".chiprow{gap:6px;margin-left:calc(-1 * var(--mobile-page-left))",
            build_site.SHARED_CSS,
        )
        self.assertIn(".chiprow::after{display:block;", build_site.SHARED_CSS)
        self.assertIn(
            "margin-left:calc(-1 * var(--mobile-page-left));margin-right:calc(-1 * var(--mobile-page-right))",
            build_site.SHARED_CSS,
        )
        self.assertIn(
            "padding:4px calc(var(--mobile-page-right) + 18px) 12px var(--mobile-page-left)",
            build_site.SHARED_CSS,
        )
        self.assertNotIn("padding-right:28px", build_site.SHARED_CSS)
        self.assertIn(
            ".chiprow .fchip{font-size:12px;padding:4px 12px;min-height:44px",
            build_site.SHARED_CSS,
        )

    def test_topic_map_cards_shrink_to_the_ios_content_width(self):
        page = build_site.render_topics_map([
            {"topics": ["Data Agent"], "zh_title": "很长的主题事件标题" * 8},
        ], build_site.load_css())
        self.assertIn('class="wrap topic-map-page"', page)
        self.assertNotIn('style="padding:28px 20px 60px;max-width:900px"', page)
        self.assertIn(
            ".tgrid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr))",
            build_site.SHARED_CSS,
        )
        self.assertIn(
            "@media(max-width:960px){.tgrid{grid-template-columns:minmax(0,1fr)}}",
            build_site.SHARED_CSS,
        )
        self.assertIn(".tcard{min-width:0;width:100%;overflow:hidden", build_site.SHARED_CSS)
        self.assertIn(
            ".topic-map-page,.topic-page{padding-top:18px;padding-right:var(--mobile-page-right)",
            build_site.SHARED_CSS,
        )

    def test_filter_chips_are_semantic_toggle_buttons(self):
        chips = build_site.render_home_filter_chips([{"topics": ["Data Agent"]}])
        self.assertIn('<button class="fchip" type="button" aria-pressed="false"', chips)
        source = (ROOT / "pipeline" / "build_site.py").read_text(encoding="utf-8")
        self.assertIn('role="group" aria-label="筛选时间轴"', source)
        self.assertIn('aria-pressed="true" data-topic="all"', source)
        home_js = (ROOT / "pipeline" / "assets" / "home.js").read_text(encoding="utf-8")
        self.assertIn('chip.setAttribute("aria-pressed", selected ? "true" : "false")', home_js)

    def test_responsive_shell_avoids_mid_width_three_column_squeeze(self):
        css = build_site.load_css()
        self.assertIn("@media(max-width:1199px){.layout{grid-template-columns:1fr}}", css)
        self.assertIn("@media(max-width:600px){.hotlist{grid-template-columns:1fr;gap:10px}}", css)
        self.assertIn(
            "@media(max-width:1399px) and (min-width:601px){.hotlist{grid-template-columns:repeat(2,minmax(0,1fr))}}",
            css,
        )
        self.assertIn("@media(min-width:1200px){", build_site.SHARED_CSS)
        self.assertIn("@media(max-width:1199px){\n  body{padding-bottom:64px}", build_site.SHARED_CSS)

    def test_more_navigation_is_a_focus_trapped_modal(self):
        markup = build_site.tabbar("home")
        self.assertIn('role="dialog" aria-modal="true"', markup)
        self.assertIn('aria-labelledby="mobileMoreTitle"', markup)
        self.assertIn("node.setAttribute('inert','')", markup)
        self.assertIn("node.removeAttribute('inert')", markup)
        self.assertIn("event.key!=='Tab'", markup)
        self.assertIn("event.preventDefault();last.focus()", markup)
        self.assertIn("event.preventDefault();first.focus()", markup)

    def test_core_controls_have_touch_targets_focus_and_reduced_motion(self):
        toolbar = build_site.render_timeline_toolbar()
        self.assertIn('<button id="qClear"', toolbar)
        self.assertIn('aria-label="清除搜索"', toolbar)
        self.assertIn(".more-close{appearance:none;border:0", build_site.SHARED_CSS)
        self.assertIn("width:44px;height:44px", build_site.SHARED_CSS)
        self.assertIn("@media(prefers-reduced-motion:reduce)", build_site.SHARED_CSS)
        self.assertIn(".agent-copy{appearance:none;min-height:44px", build_site.AGENT_PAGE_CSS)

    def test_quality_star_does_not_look_like_a_human_editorial_pick(self):
        item = {
            "event_id": "123456789abc", "zh_title": "标题", "zh_summary": "摘要",
            "reason": "理由", "category": "platform", "topics": [], "vendors": [],
            "heat": 59, "star": True, "shelf": "news",
            "published": "2026-08-13T12:00:00+08:00", "first_seen": "2026-08-13T12:00:00+08:00",
            "items": [{"source": "Google BigQuery Release Notes"}],
        }
        card = build_site.render_card(item)
        css = build_site.load_css()
        self.assertIn('class="top card-meta"', card)
        self.assertIn('class="srcbadge">RSS</span>', card)
        self.assertIn('class="card-source-name">Google BigQuery Release Notes</span>', card)
        self.assertIn('class="heatnum"', card)
        self.assertNotIn('class="heatnum is-featured"', card)
        self.assertNotIn("编辑精选", card)
        self.assertNotIn("精选 59", card)
        self.assertIn('aria-label="收藏"', card)
        self.assertIn('aria-pressed="false"', card)
        self.assertIn(build_site.ic('heart', 18), card)
        self.assertNotIn("官网·RSS", card)
        self.assertNotIn('<span class="star">精选</span>', card)
        self.assertIn(".card-source-name{min-width:0;overflow:hidden;text-overflow:ellipsis", css)
        self.assertIn(".item .top{display:flex;align-items:center;gap:8px", css)
        self.assertNotIn(".item .top{display:flex;align-items:center;gap:8px;font-size:12px;color:var(--sub);flex-wrap:wrap}", css)
        favorite_js = (ROOT / "pipeline" / "assets" / "favorites.js").read_text(encoding="utf-8")
        self.assertIn('button.setAttribute("aria-pressed", on ? "true" : "false")', favorite_js)

    def test_timeline_previews_do_not_lose_content_or_imply_a_time_of_day(self):
        item = {
            "event_id": "123456789abc", "zh_title": "场景标题", "zh_summary": "对应摘要",
            "reason": "报告给出了95亿到912.8亿、76.1%复合增速的具体测算，并把智能体拆成基础设施和应用场景两大类。",
            "category": "agent", "heat": 59, "star": False, "published": "2022-11-01T00:00:00+08:00",
            "publication_precision": "day", "first_seen": "2026-12-18T09:55:00+08:00",
            "items": [{"source":"公开资料"}],
        }
        card = build_site.render_card(item, compact=True)
        self.assertIn('<details class="why"><summary title="为什么值得关注">', card)
        self.assertIn('<span class="reason-more">，并把', card)
        self.assertIn('</summary><p class="sum">对应摘要</p></details>', card)
        self.assertIn("原文 2022-11-01</span>", card)
        del item["publication_precision"]
        self.assertEqual(build_site.card_time(item), "原文 2022-11-01 00:00")

    def test_editorial_card_shows_collection_and_original_dates(self):
        item = {
            "event_id": "123456789abc", "zh_title": "标题", "zh_summary": "摘要",
            "reason": "理由", "category": "agent", "topics": [], "vendors": [],
            "heat": 59, "star": False, "editorial_pick": True,
            "curated_at": "2026-09-04T09:55:00+08:00", "shelf": "evergreen",
            "published": "2026-03-10T22:00:21+08:00",
            "first_seen": "2026-09-04T09:55:00+08:00",
            "items": [
                {"source": "a16z"},
                {"source": "X 线索·@JasonSCui"},
            ],
        }
        card = build_site.render_card(item)
        self.assertIn('data-editorial="true"', card)
        self.assertIn('class="heatnum is-featured"', card)
        self.assertIn("编辑精选 59", card)
        self.assertIn("09-04 收录 · 原文 03-10", card)
        self.assertIn("X 线索·@JasonSCui", card)

    def test_home_hot_list_has_one_lead_intro_and_two_secondary_links(self):
        items = []
        for rank, heat in enumerate((66, 62, 59), 1):
            items.append({
                "event_id": f"{rank:012d}", "zh_title": f"热点标题 {rank}", "zh_summary": "不应出现在榜单的摘要",
                "reason": "不应出现在榜单的理由", "category": "platform", "topics": [], "vendors": ["Snowflake"],
                "heat": heat, "star": rank == 1, "shelf": "news",
                "published": "2026-08-13T12:00:00+08:00", "first_seen": "2026-08-13T12:00:00+08:00",
                "items": [{"source": "Snowflake Blog"}],
            })
        hot = build_site.render_today_hot(items)
        card = build_site.render_card(items[0], top_rank=1)
        source = (ROOT / "pipeline" / "build_site.py").read_text(encoding="utf-8")

        self.assertIn('class="today-hot"', hot)
        self.assertIn('<h2 id="todayHotTitle">今日热榜</h2>', hot)
        self.assertEqual(hot.count('class="today-hot-row'), 3)
        self.assertIn('class="today-hot-row is-lead"', hot)
        self.assertEqual(hot.count('class="today-hot-rank"'), 3)
        self.assertIn('href="e/000000000001.html"', hot)
        self.assertIn('href="e/000000000002.html"', hot)
        self.assertIn('href="e/000000000003.html"', hot)
        self.assertIn('href="hot.html"', hot)
        self.assertEqual(hot.count("不应出现在榜单的摘要"), 1)
        self.assertEqual(hot.count('class="today-hot-intro"'), 1)
        self.assertLess(card.index("<h3>"), card.index('class="top card-meta"'))
        self.assertIn('<details class="why" open><summary>为什么值得关注</summary>', card)
        self.assertLess(card.index('class="why"'), card.index('class="top card-meta"'))
        self.assertNotIn("不应出现在榜单的理由", hot)
        self.assertNotIn('class="hot"', hot)
        self.assertIn('class="top-rank"', card)
        self.assertIn('TOP 1', card)
        self.assertNotIn('精选 66', card)
        self.assertNotIn("本期热点</h2>", source)
        self.assertNotIn("今日重点", source)
        self.assertNotIn("栏目说明", source)
        self.assertNotIn("更新状态", source)
        self.assertNotIn('class="home-secondary"', source)
        self.assertIn('href="sources.html"', build_site.site_footer())
        self.assertIn(".today-hot-row:focus-visible,.today-hot-more:focus-visible", build_site.SHARED_CSS)

    def test_home_hot_list_limits_output_to_top_three(self):
        items = [{
            "event_id": f"{rank:012d}", "zh_title": f"热点标题 {rank}", "heat": 70 - rank,
        } for rank in range(1, 5)]
        hot = build_site.render_today_hot(items)
        self.assertEqual(hot.count('class="today-hot-row'), 3)
        self.assertNotIn("热点标题 4", hot)

    def test_timeline_search_has_named_result_status_and_clear_action(self):
        toolbar = build_site.render_timeline_toolbar()
        self.assertIn('aria-label="搜索时间轴"', toolbar)
        self.assertIn('aria-controls="timeline"', toolbar)
        self.assertIn('type="search"', toolbar)
        self.assertIn('enterkeyhint="search"', toolbar)
        self.assertIn('href="hot.html"', toolbar)
        self.assertNotIn('id="rCount"', toolbar)
        self.assertIn('aria-label="清除搜索"', toolbar)
        filters = build_site.render_home_filter_chips([{}] * 126)
        self.assertIn('role="status" aria-live="polite" aria-atomic="true"', filters)
        self.assertIn('<span id="rCount">126</span>', filters)
        self.assertIn('<span id="rCountLabel">条资讯</span>', filters)
        self.assertIn('id="filterTools" hidden', filters)
        self.assertIn('aria-label="清除搜索和筛选"', filters)

    def test_mobile_timeline_has_sticky_dates_and_accessible_back_to_top(self):
        css = build_site.load_css()
        source = (ROOT / "pipeline" / "build_site.py").read_text(encoding="utf-8")
        home_js = (ROOT / "pipeline" / "assets" / "home.js").read_text(encoding="utf-8")
        self.assertIn(
            ".home-page #timeline .day-head{position:sticky;top:0;z-index:35",
            css,
        )
        self.assertIn(".home-page .home-header{position:static}", css)
        self.assertIn(".back-to-top{position:fixed;right:16px", css)
        self.assertIn("width:44px;height:44px", css)
        self.assertIn("bottom:calc(70px + env(safe-area-inset-bottom))", css)
        self.assertIn('id="backToTop"', source)
        self.assertIn('aria-label="回到顶部"', source)
        self.assertIn('aria-hidden="true" tabindex="-1"', source)
        self.assertIn('doc.querySelectorAll("[data-home-top]")', home_js)
        self.assertIn('scrollHomeToTop(preferredScrollBehavior(win))', home_js)

    def test_mobile_home_tab_has_distinct_go_home_top_semantics(self):
        markup = build_site.tabbar("home")
        primary = markup.split("</nav>", 1)[0]
        self.assertIn('href="index.html" class="on" data-home-top', primary)
        self.assertNotIn("data-smart-home-return", primary)
        self.assertIn("datahotForceHomeTop", markup)
        self.assertIn("window.history.back()", markup)

    def test_latest_navigation_describes_the_chronological_home(self):
        self.assertIn('<span>最新</span>', build_site.tabbar("home"))
        self.assertNotIn('<span>热榜</span>', build_site.tabbar("home"))
        sidebar = build_site.sidebar("home")
        self.assertIn('href="index.html" data-smart-home-return', sidebar)
        self.assertIn('</svg>最新</a>', sidebar)
        self.assertIn('class="mi on" href="index.html"', sidebar)

    def test_card_feedback_uses_hover_only_for_fine_pointers(self):
        css = build_site.load_css()
        self.assertIn("@media(hover:hover) and (pointer:fine){", css)
        self.assertIn(
            ".hot:hover,.item:hover{border-color:#d1d5db;"
            "box-shadow:0 4px 16px rgba(0,0,0,.05)}",
            css,
        )
        self.assertIn(".hot a:hover,.item a:hover{color:var(--accent)}", css)
        self.assertIn("@media(hover:none) and (pointer:coarse){", css)
        self.assertIn(
            ".hot:active,.item:active{border-color:#d1d5db;"
            "box-shadow:0 2px 8px rgba(0,0,0,.04)}",
            css,
        )
        self.assertNotIn("\n  .hot:hover{", css)
        self.assertNotIn("\n  .item:hover{", css)

        builder = (ROOT / "pipeline" / "build_site.py").read_text(encoding="utf-8")
        self.assertNotIn(".item a:hover{{", builder)
        self.assertNotIn(".hot a:hover{{", builder)

    def test_all_visual_hover_feedback_is_scoped_by_input_capability(self):
        css = build_site.load_css()
        shared = build_site.SHARED_CSS
        agent_css = (ROOT / "pipeline" / "agent_page.py").read_text(encoding="utf-8")
        builder = (ROOT / "pipeline" / "build_site.py").read_text(encoding="utf-8")

        self.assertIn(
            "@media(hover:hover) and (pointer:fine){\n"
            "    .update-info:hover .upd-time,.tab:hover",
            css,
        )
        self.assertIn(
            "@media(hover:hover) and (pointer:fine){\n"
            "  .chip:hover{background:#dbe4ff}",
            shared,
        )
        for selector in (
            "a.source-name:hover", ".crow:hover .ctitle", ".fav-entry:hover",
            ".hrow:hover .ht", ".source-cta:hover",
            ".load-more:hover",
            ".sidebar a.mi:hover", ".tcard:hover",
        ):
            self.assertIn(selector, shared)
        self.assertIn(
            "@media(hover:hover) and (pointer:fine){.agent-copy:hover",
            agent_css,
        )
        self.assertIn(
            "@media(hover:hover) and (pointer:fine){\n"
            "  .article .back:hover,.meta-source-link:hover :is(h1,.meta-source-text),.source-report:hover",
            build_site.DETAIL_PAGE_CSS,
        )

        for unscoped_rule in (
            "\n.chip:hover{", "\na.source-name:hover{", "\n.source-cta:hover{",
            "\n.crow:hover", "\n.fav-entry:hover{", "\n.load-more:hover{",
            "\n.weekly-teaser:hover{", "\n.weekly-waiting:hover{",
            "\n.weekly-evidence-row:hover", "\n.hrow:hover", "\n.tcard:hover{",
            "\n.agent-copy:hover{", "\n.article .back:hover{",
            "\n.source-report:hover", "\n.cta:hover{",
        ):
            self.assertNotIn(unscoped_rule, builder + agent_css)


if __name__ == "__main__":
    unittest.main()
