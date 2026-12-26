#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""V1.1：读取 latest.json（事件结构），生成首页 + 每个事件的站内详情页（带 OG meta）"""
import base64, hashlib, io, json, html, os, re, shutil
import qrcode
from pathlib import Path
from datetime import datetime, timezone, timedelta
from collections import defaultdict
from urllib.parse import quote, urlparse
from article_time import TZ, article_time, fmt_date
from source_dates import repair_source_dates
import reader_brief
from audio_home import catalog as audio_catalog, body as audio_body, spectrum_art
from agent_page import AGENT_PAGE_CSS, publish_skill_bundle, render_agent_body
from agent_feed import build_agent_feed, validate_agent_feed
from content_blocks import (
    blocks_plain_text, render_blocks_html, sanitize_blocks, sanitize_url,
    trim_article_blocks,
)
from check_links import check_site_links, format_broken_links
from feed import build_atom_feed, validate_atom_feed
from information_value import promotion_review_required, reader_body_gap, suppress_from_lists
from talk_preview import is_talk_preview, is_untranslated
from pending_original import is_pending_original
from editorial_picks import editorial_pick_event_ids
from import_manual_batch import import_registered_batches
from content_metadata import repair_content_metadata
from lite_data import (
    DEFAULT_PAGE_SIZE, FIRST_PAGE_SOURCE_CAPS, HOME_WINDOW_DAYS,
    build_lite_payload, pack_lite_payload, event_timestamp, find_forbidden_fields,
    is_list_eligible, rank_hot_events, rank_timeline_events,
    select_home_events, select_timeline_events, reason_break,
)
from taxonomy import CATEGORY_LABELS, normalize_category_labels, enrich_business_topics
from site_config import SITE_BASE_URL, SITE_HOST
from social_cards import social_image_for_event
from seo import absolute_public_url, public_sitemap_paths, write_search_discovery
from indexnow import write_key_file as write_indexnow_key_file
from product_cases import DESIGN_QUESTIONS, find_case_hero, load_product_cases
from design_studies import (
    load_studies, library_records, resolved_steps, study_path, viewer_markup,
    render_study_body, render_comparison_body, COMPARISON_TITLE, versioned_script,
)
from case_readings import reading_path, render_reading_body
from case_visuals import card_image
from pangu import pangu
from products import load_products, load_paths, render_product_index, render_product_body, render_paths_body

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "site"
DETAIL_DIR = SITE / "e"
QR_DIR = SITE / "qr"
TOPIC_DIR = SITE / "topics"
ANALYTICS_ASSET = ROOT / "pipeline" / "assets" / "analytics.js"
CONTENT_FEEDBACK_ASSET = ROOT / "pipeline" / "assets" / "content-feedback.js"
HOME_ASSET = ROOT / "pipeline" / "assets" / "home.js"
AFFINITY_ASSET = ROOT / "pipeline" / "assets" / "content-affinity.js"
READING_ASSET = ROOT / "pipeline" / "assets" / "reading-profile.js"
FOR_ME_ASSET = ROOT / "pipeline" / "assets" / "for-me.js"
FAVORITES_ASSET = ROOT / "pipeline" / "assets" / "favorites.js"
DETAIL_ASSET = ROOT / "pipeline" / "assets" / "detail.js"
CASES_ASSET = ROOT / "pipeline" / "assets" / "cases.js"
THEME_ASSET = ROOT / "pipeline" / "assets" / "theme.css"
TTS_ASSET = ROOT / "pipeline" / "assets" / "tts-player.js"
LISTENING_ASSET = ROOT / "pipeline" / "assets" / "listening.js"
TTS_MANIFEST = SITE / "data" / "tts-manifest.json"
SITE_BASE = SITE_BASE_URL
BLUESKY_DID = "did:plc:hw6oq3mktrtycjkskm4nokbl"
BLUESKY_HANDLE = "datahot.xiahongbin.com"
BLUESKY_PROFILE_URL = f"https://bsky.app/profile/{BLUESKY_HANDLE}"
BLUESKY_FOOTER_LINK = (
    f'<a href="{BLUESKY_PROFILE_URL}" target="_blank" rel="noopener noreferrer" '
    'data-analytics="outbound" data-source="Bluesky" '
    'style="color:var(--sub);text-decoration:underline">Bluesky</a>'
)
CAT_BADGE = {
    "agent": "b-agent", "platform": "b-platform", "bi": "b-bi",
    "product": "b-product", "insight": "b-insight",
}
CAT_LABEL = CATEGORY_LABELS
WEEK_CN = "一二三四五六日"
HEAT_FORMULA = "内容质量45% + 趋势55%（48小时半衰新鲜度、社区信号与多信源印证）"
UPDATE_MECHANISM = (
    "DataHot 计划在北京时间 02:17、08:17、14:17、20:17 启动内容更新。"
    "信源采集、筛选去重、内容整理和发布需要时间，也可能延迟或失败；"
    "内容是否已更新，以页面显示的实际内容时间为准。"
)

ICONS = {
 "flame": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 22c4.4 0 8-3.5 8-7.8 0-3.9-2.9-6-4.6-9.1C14.9 3.6 13.4 2.4 12 2c-.4 2.9-1.9 4.4-3.4 6C6.6 9.6 4 11.6 4 15.1 4 19 7.6 22 12 22z"/></svg>',
 "map": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M9 4 3 6v14l6-2 6 2 6-2V4l-6 2-6-2z"/><path d="M9 4v14M15 6v14"/></svg>',
 "search": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="11" cy="11" r="7"/><path d="M21 21l-4.3-4.3"/></svg>',
 "clock": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 3"/></svg>',
 "building": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 21h18M5 21V8l7-5 7 5v13"/><path d="M9 10h1.5M9 14h1.5M13.5 10H15M13.5 14H15"/></svg>',
 "tag": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 2H2v10l9.3 9.3a2 2 0 0 0 2.8 0l7-7a2 2 0 0 0 0-2.8L12 2z"/><circle cx="7.5" cy="7.5" r="1.3"/></svg>',
 "calendar": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="5" width="18" height="16" rx="2"/><path d="M3 10h18M8 3v4M16 3v4"/></svg>',
 "arrow": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M7 17 17 7M8 7h9v9"/></svg>',
 "image": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="5" width="18" height="14" rx="2"/><circle cx="8.5" cy="10" r="1.5"/><path d="M3 17l5-5 4 4 3-3 6 6"/></svg>',
 "link": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M10 14a5 5 0 0 0 7 0l3-3a5 5 0 0 0-7-7l-1.7 1.7"/><path d="M14 10a5 5 0 0 0-7 0l-3 3a5 5 0 0 0 7 7l1.7-1.7"/></svg>',
 "share": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3v12M7 8l5-5 5 5"/><path d="M5 13v6a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2v-6"/></svg>',
 "sparkle": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3l1.9 4.8L18.7 9.7l-4.8 1.9L12 16.4l-1.9-4.8-4.8-1.9 4.8-1.9L12 3z"/><path d="M19 15l.8 2 2 .8-2 .8-.8 2-.8-2-2-.8.8-2z"/></svg>',
 "radar": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="8"/><circle cx="12" cy="12" r="2"/><path d="M12 2v2M12 20v2M2 12h2M20 12h2M13.5 10.5 18 6"/></svg>',
 "file": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M6 2h8l5 5v13a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2z"/><path d="M14 2v5h5M9 13h6M9 17h6"/></svg>',
 "list": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M9 6h12M9 12h12M9 18h12"/><circle cx="4.5" cy="6" r="1"/><circle cx="4.5" cy="12" r="1"/><circle cx="4.5" cy="18" r="1"/></svg>',
 "news": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M4 4h16v16H4z M8 9h8M8 13h8M8 17h4"/></svg>',
 "discover": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M12 2 Q13 11 22 12 Q13 13 12 22 Q11 13 2 12 Q11 11 12 2Z"/></svg>',
 "heart": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M12 21 3 12A5.8 5.8 0 0 1 12 5 5.8 5.8 0 0 1 21 12Z"/></svg>',
 "more": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M4 12h1m6 0h1m6 0h1"/></svg>',
 "rss": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M4 11a9 9 0 0 1 9 9M4 4a16 16 0 0 1 16 16"/><circle cx="5" cy="19" r="1.5"/></svg>',
 "star": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 2.5l2.9 6 6.6.9-4.8 4.6 1.2 6.5L12 17.4 6.1 20.5l1.2-6.5L2.5 9.4l6.6-.9 2.9-6z"/></svg>',
 "bookmark": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M19 21l-7-4.5L5 21V4a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2v17z"/></svg>',
 "headphones": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M4 14v-2a8 8 0 0 1 16 0v2"/><path d="M18 19h1a2 2 0 0 0 2-2v-2a2 2 0 0 0-2-2h-1v6zM6 19H5a2 2 0 0 1-2-2v-2a2 2 0 0 1 2-2h1v6z"/></svg>',
 "x": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M6 6l12 12M18 6 6 18"/></svg>',
}
def ic(name, size=15):
    return ICONS[name].replace("<svg ", '<svg width="{}" height="{}" style="vertical-align:-2px" aria-hidden="true" '.format(size, size))

TOPICS_META = json.load(open(ROOT / "pipeline" / "topics.json"))
SOURCES_META = {x["name"]: x for x in json.load(open(ROOT / "pipeline" / "sources.json"))}

HOME_FILTER_TOPIC_ORDER = (
    "Data Agent", "平台AI化", "语义层", "实时分析", "ChatBI",
    "湖仓", "BI变局", "数据人", "组织人才",
)
HOME_FILTER_TOPIC_LABELS = {
    "Data Agent": "Agent",
    "平台AI化": "AI平台",
    "实时分析": "实时",
}

# 首页筛选允许标签重叠；主题地图则提供稳定的阅读层级。
TOPIC_TECH_MAINLINES = (
    "Data Agent", "语义层", "平台AI化", "BI变局", "湖仓", "实时分析", "数据人",
)
TOPIC_BUSINESS_SCENES = (
    "组织人才", "财务经营", "销售增长", "客户运营", "供应链", "风险管理",
)
TOPIC_CHILDREN = {"Data Agent": ("ChatBI",)}
TOPIC_PARENTS = {
    child: parent
    for parent, children in TOPIC_CHILDREN.items()
    for child in children
}
TOPIC_RECENT_DAYS = 7
TOPIC_READING_LIMIT = 3
TOPIC_UPDATE_PAGE_SIZE = 10

def src_display(name):
    """信源显示名：站内术语转外部可读 + 英文语境半角括号"""
    if name == "主编收录":
        return "DataHot 精选"
    return re.sub(r"（(?=[A-Za-z])", " (", name).replace("）", ")")


def render_home_filter_chips(timeline_events):
    """Keep common filters visible and group canonical topics in a disclosure."""
    active_topics = {t for e in timeline_events for t in e.get("topics", [])}
    names = [name for name in HOME_FILTER_TOPIC_ORDER if name in active_topics]
    names += [t["name"] for t in TOPICS_META if t["name"] in active_topics and t["name"] not in names]
    def chips(topics):
        return "".join(f'<button class="fchip" type="button" aria-pressed="false" data-topic="{esc(name)}">'
                       f'{esc(HOME_FILTER_TOPIC_LABELS.get(name, name))}</button>' for name in topics)
    technical = chips([name for name in names if name not in TOPIC_BUSINESS_SCENES and name != "Data Agent"])
    business = chips([name for name in names if name in TOPIC_BUSINESS_SCENES])
    return f'''<div class="home-filters">
  <div class="home-filterbar">
    <div class="chiprow" id="chiprow" role="group" aria-label="筛选时间轴">
      <button class="fchip on" type="button" aria-pressed="true" data-topic="all">全部</button>
      <button class="fchip" type="button" aria-pressed="false" data-editorial="true">编辑精选</button>
      <button class="fchip" type="button" aria-pressed="false" data-primary="true" data-topic="Data Agent">Agent</button>
      <button class="fchip" type="button" aria-pressed="false" data-primary="true" data-category="platform">数据平台</button>
      <button class="fchip" type="button" aria-pressed="false" data-primary="true" data-category="bi">分析应用</button>
    </div>
    <details class="filter-more" id="filterMore">
      <summary aria-label="更多主题">更多 <span aria-hidden="true">⌄</span></summary>
      <div class="filter-options">
        <fieldset><legend>技术主题</legend><div class="filter-option-grid">{technical}</div>
          <a class="quality-path" href="paths.html#data-quality">数据治理与质量 · DQC 实战 →</a>
        </fieldset>
        <fieldset><legend>业务场景</legend><div class="filter-option-grid">{business}</div></fieldset>
        <fieldset><legend>内容类型</legend><div class="filter-option-grid">
          <button class="fchip" type="button" aria-pressed="false" data-category="insight">AI分析</button>
          <button class="fchip" type="button" aria-pressed="false" data-category="product">产品动态</button>
        </div></fieldset>
      </div>
    </details>
  </div>
  <div class="timeline-result-tools" id="filterTools" hidden>
    <p class="filter-selection" id="filterSelection"></p>
    <span class="timeline-count" role="status" aria-live="polite" aria-atomic="true"><span id="rCount">{len(timeline_events)}</span> <span id="rCountLabel">条资讯</span></span>
    <button id="filterReset" class="timeline-reset" type="button" aria-label="清除搜索和筛选">重置</button>
  </div>
  <a class="quality-path" id="qualityPath" href="paths.html#data-quality" hidden>DQC 实战 · 日报少了 5 家店，能发布吗？ →</a>
</div>'''

def src_badge(source_name):
    """信源类型标识：公众号/RSS/官网/HN/Bluesky/收录（参考 AI HOT 的信源标注）"""
    if source_name.startswith("公众号"):
        return "公众号"
    if source_name.startswith("X 线索·"):
        return "X 线索"
    if source_name == "主编收录":
        return "收录"
    meta = SOURCES_META.get(source_name, {})
    kind, stype = meta.get("kind", ""), meta.get("type", "")
    if kind == "bluesky":
        return "Bluesky"
    if kind == "hn_algolia":
        return "HN"
    if kind in ("sitemap", "snowflake_rn"):
        return "官网"
    if stype == "vendor":
        return "RSS"
    if stype == "community":
        return "社区"
    return "RSS"

def source_public_url(source):
    """Return a reader-safe source URL without exposing sitemap endpoints."""
    kind_fallbacks = {
        "hn_algolia": "https://news.ycombinator.com/",
        "bluesky": "https://bsky.app/",
    }
    candidates = [source.get("homepage"), source.get("url"), *(source.get("urls") or [])]
    for candidate in candidates:
        if not isinstance(candidate, str):
            continue
        candidate = sanitize_url(candidate)
        if not candidate:
            continue
        parsed = urlparse(candidate)
        if source.get("kind") == "sitemap" and candidate in (source.get("urls") or []):
            return f"{parsed.scheme}://{parsed.netloc}/"
        return candidate
    return kind_fallbacks.get(source.get("kind"), "")
TOPIC_SLUG = {t["name"]: t["slug"] for t in TOPICS_META}

SHARED_CSS = """
body{overflow-x:clip}
main,.layout>*,.hotlist>*{min-width:0}
.d-only{display:inline-block}
@media(max-width:1199px){.d-only{display:none}}
.chip{display:inline-block;font-size:11px;background:#eef2ff;color:var(--blue);border-radius:99px;padding:1px 10px;text-decoration:none}
.tlsearch{margin-left:auto;border:1px solid var(--line);border-radius:99px;padding:5px 12px;font-size:12.5px;width:120px;outline:none;background:var(--card)}
.tlsearch:focus{width:160px;border-color:var(--accent);transition:width .2s}
.chiprow{display:flex;flex-wrap:nowrap;gap:8px;overflow-x:auto;overflow-y:hidden;-webkit-overflow-scrolling:touch;scrollbar-width:none;padding:4px 18px 12px 0;margin-bottom:4px;position:relative;scroll-padding-inline:8px}
.chiprow::after{display:block;content:"";position:sticky;right:0;flex:0 0 18px;width:18px;margin-left:-18px;background:linear-gradient(to right,transparent,var(--bg));pointer-events:none}
.chiprow::-webkit-scrollbar{display:none}
.chiprow .fchip{appearance:none;flex-shrink:0;min-height:36px;font:inherit;font-size:12.5px;line-height:1.4;border:1px solid var(--line);border-radius:99px;padding:4px 14px;color:var(--sub);cursor:pointer;background:var(--card)}
.chiprow .fchip.on{background:var(--ink);color:#fff;border-color:var(--ink);font-weight:600}
@media(max-width:600px){
  .home-page>.wrap{padding-left:var(--mobile-page-left);padding-right:var(--mobile-page-right)}
  .chiprow{gap:6px;margin-left:calc(-1 * var(--mobile-page-left));margin-right:calc(-1 * var(--mobile-page-right));padding:4px calc(var(--mobile-page-right) + 18px) 12px var(--mobile-page-left);scroll-padding-left:var(--mobile-page-left);scroll-padding-right:var(--mobile-page-right)}
  .chiprow .fchip{font-size:12px;padding:4px 12px;min-height:44px;display:inline-flex;align-items:center}
}
@media (prefers-color-scheme: dark){
  .chip{background:rgba(110,168,255,.16);color:#6ea8ff}
  .chiprow .fchip.on{background:var(--ink);color:#121417;border-color:var(--ink)}
  .chiprow .fchip{background:var(--card);color:var(--sub);border-color:var(--line)}
}
.scard{background:var(--card);border:1px solid var(--line);border-radius:var(--radius);padding:16px 20px;margin-bottom:14px}
.source-page{padding:30px 20px 60px;max-width:820px}
.source-intro{position:static;margin-bottom:30px}
.source-intro h1{font-size:27px;line-height:1.35;margin:0 0 10px}
.source-intro p{font-size:14px;line-height:1.8;color:var(--txt2);margin:0;max-width:720px}
.source-alert{margin-top:14px;padding:10px 12px;border-left:3px solid var(--amber);background:var(--soft);border-radius:0 8px 8px 0;font-size:12.5px;line-height:1.7;color:var(--txt2)}
.source-alert b{color:var(--ink);margin-right:6px}
.source-group{margin:0 0 28px}
.source-group-head{display:flex;align-items:baseline;justify-content:space-between;border-bottom:1px solid var(--line);padding-bottom:8px}
.source-group-head h2{font-size:16px;line-height:1.4;margin:0}
.source-group-head span{font-size:11.5px;color:var(--sub)}
.source-row{display:flex;align-items:center;gap:12px;min-height:49px;border-bottom:1px solid var(--soft)}
.source-name{display:inline-flex;align-items:center;gap:4px;min-width:0;color:var(--ink);font-size:13.5px;font-weight:650;line-height:1.5;text-decoration:none}
.source-name svg{flex:0 0 auto}
.source-focus{margin-left:auto;color:var(--sub);font-size:11.5px;line-height:1.45;text-align:right}
.source-health{color:var(--amber);font-size:11.5px;white-space:nowrap}
.source-disabled{margin:2px 0 28px;border-top:1px solid var(--line);border-bottom:1px solid var(--line)}
.source-disabled summary{cursor:pointer;padding:13px 0;font-size:13px;font-weight:650;color:var(--txt2)}
.source-disabled .source-row{align-items:flex-start;padding:11px 0;min-height:0}
.source-disabled-reason{margin-left:auto;max-width:62%;font-size:11.5px;line-height:1.6;color:var(--sub);text-align:right}
.source-contribute{display:flex;align-items:center;gap:18px;background:var(--soft);border-radius:var(--radius);padding:17px 18px;margin-bottom:20px}
.source-contribute-copy{min-width:0;flex:1}
.source-contribute h2{font-size:15px;margin:0 0 4px}
.source-contribute p{font-size:12.5px;line-height:1.6;color:var(--sub);margin:0}
.source-cta{display:inline-flex;align-items:center;justify-content:center;white-space:nowrap;border-radius:99px;background:var(--ink);color:var(--bg);padding:8px 14px;font-size:12px;font-weight:650;text-decoration:none}
.source-principle{font-size:12px;line-height:1.75;color:var(--sub);margin:0}
@media(max-width:600px){
  .source-page{padding:22px 18px 52px}
  .source-intro{margin-bottom:25px}
  .source-intro h1{font-size:24px}
  .source-row{gap:8px}
  .source-name{font-size:13px;min-height:44px}
  .source-focus{max-width:45%;font-size:11px}
  .source-disabled .source-row{display:block}
  .source-disabled-reason{max-width:none;margin:4px 0 0;text-align:left}
  .source-contribute{align-items:flex-start;flex-direction:column;gap:12px}
}
.crow{display:flex;align-items:baseline;gap:8px;padding:9px 0;border-bottom:1px solid var(--soft);text-decoration:none;color:var(--ink)}
.crow:last-child{border-bottom:none}
.cpin{width:18px;flex-shrink:0;font-size:12px}
.ctitle{font-size:13.5px;font-weight:600;line-height:1.55;flex:1}
.cmeta{font-size:11px;color:var(--sub);white-space:nowrap}
.favbtn{appearance:none;min-width:36px;min-height:36px;border:none;background:none;color:var(--sub);cursor:pointer;padding:6px;display:inline-flex;align-items:center;justify-content:center;border-radius:50%}
.favbtn.on{color:var(--accent)}
.favbtn.on svg{fill:currentColor}
.favbtn svg{pointer-events:none}
.favbtn .sbtn-label{pointer-events:none}
.fav-toast{position:fixed;left:50%;bottom:28px;z-index:100;display:flex;align-items:center;gap:12px;max-width:calc(100vw - 28px);min-height:44px;padding:8px 10px 8px 16px;border-radius:99px;background:rgba(26,29,35,.94);box-shadow:0 10px 30px rgba(0,0,0,.18);color:#fff;font-size:13px;line-height:1.4;opacity:0;pointer-events:none;transform:translate(-50%,12px);transition:opacity .2s ease,transform .2s ease}
.fav-toast.show{opacity:1;pointer-events:auto;transform:translate(-50%,0)}
.fav-toast-action{appearance:none;min-height:36px;border:0;border-radius:99px;padding:6px 12px;background:rgba(255,255,255,.14);color:#fff;font:inherit;font-size:12px;font-weight:750;cursor:pointer;white-space:nowrap}
.fav-entry{display:inline-flex;align-items:center;gap:4px;font-size:11.5px;color:var(--sub);white-space:nowrap;text-decoration:none}
.privacy-btn{min-height:44px;border:none;background:var(--accent);color:#fff;border-radius:99px;padding:9px 16px;font-size:12.5px;font-weight:650;cursor:pointer;margin:4px 6px 4px 0}
.privacy-btn.ghost{background:var(--card);color:var(--ink);border:1px solid var(--line)}
.load-more{display:block;margin:18px auto 4px;border:1px solid var(--line);background:var(--card);color:var(--txt2);border-radius:99px;padding:9px 22px;font-size:12.5px;font-weight:650;cursor:pointer}
.load-more[hidden]{display:none}
.load-more[disabled]{opacity:.65;cursor:default}
.filter-error b{display:block;margin-bottom:5px;color:var(--ink);font-size:14px}
.filter-error p{margin:0;color:var(--sub);font-size:12.5px;line-height:1.7}
.filter-error-actions{display:flex;gap:8px;margin-top:12px;flex-wrap:wrap}
.filter-error-actions button{min-height:44px;border:1px solid var(--line);border-radius:99px;padding:8px 15px;background:var(--card);color:var(--ink);font:inherit;font-size:12.5px;font-weight:650;cursor:pointer}
.filter-error-actions button:first-child{border-color:var(--accent);background:var(--accent);color:#fff}
.today-hot{margin-bottom:12px;border:1px solid var(--line);border-radius:var(--radius);background:var(--card);overflow:hidden}
.today-hot-head{display:flex;align-items:center;justify-content:space-between;gap:12px;min-height:34px;padding:0 12px;border-bottom:1px solid var(--soft)}
.today-hot-head h2{margin:0;font-size:12px;line-height:1.3;font-weight:800;letter-spacing:.04em;color:var(--ink)}
.today-hot-more{flex:0 0 auto;color:var(--accent);font-size:11.5px;font-weight:700;text-decoration:none;white-space:nowrap}
.today-hot-list{display:block}
.today-hot-row{display:grid;grid-template-columns:22px minmax(0,1fr) auto;align-items:center;gap:8px;min-height:35px;padding:0 12px;color:var(--ink);text-decoration:none}
.today-hot-row+.today-hot-row{border-top:1px solid var(--soft)}
.today-hot-rank{display:inline-flex;align-items:center;justify-content:center;width:19px;height:19px;border-radius:5px;background:var(--soft);color:var(--sub);font-size:10px;font-weight:800;font-variant-numeric:tabular-nums}
.today-hot-row.is-lead .today-hot-rank{background:var(--accent);color:#fff}
.today-hot-title{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.today-hot-heat{display:inline-flex;align-items:center;gap:3px;flex:0 0 auto;color:var(--accent);font-size:11px;font-weight:700;font-variant-numeric:tabular-nums;white-space:nowrap}
.top-rank{flex:0 0 auto;border-radius:5px;padding:2px 6px;background:var(--accent);color:#fff;font-size:10px;font-weight:800;line-height:1.3;white-space:nowrap}
.vendor-card-head{justify-content:space-between}
.vendor-card-title{display:inline-flex;align-items:center;gap:6px}
.vendor-card-link{margin-left:auto;color:var(--accent);font-size:11px;font-weight:650;text-decoration:none;white-space:nowrap}
.vendor-row{color:var(--ink);text-decoration:none}
@media(max-width:600px){
  .today-hot{margin-bottom:8px}
  .today-hot-head{min-height:32px;padding:0 10px}
  .today-hot-head h2{font-size:11.5px}
  .today-hot-more{font-size:11px}
  .today-hot-row{grid-template-columns:20px minmax(0,1fr) auto;gap:7px;min-height:34px;padding:0 10px}
  .today-hot-rank{width:18px;height:18px;font-size:9.5px}
  .today-hot-heat{font-size:10.5px}
  .top-rank{padding:2px 5px;font-size:9.5px}
}
.hrow{display:flex;align-items:center;gap:12px;padding:12px 0;border-bottom:1px solid var(--soft);text-decoration:none;color:var(--ink)}
.hrow:last-child{border-bottom:none}
.hrow .rk{font-size:15px;font-weight:800;color:var(--accent);width:26px;flex-shrink:0;text-align:center}
.hrow .ht{flex:1;font-size:14px;font-weight:600;line-height:1.5}
.hrow .hm{font-size:11px;color:var(--sub);white-space:nowrap}
.rank-page{padding:28px 20px 60px;max-width:900px}
.rank-head{display:flex;align-items:baseline;gap:10px;margin-bottom:12px}
.rank-head h1{display:flex;align-items:center;gap:7px;font-size:20px;line-height:1.4;margin:0}
.rank-head p{font-size:12px;color:var(--sub);margin:0}
.rank-list{padding:6px 18px;background:var(--card);border:1px solid var(--line);border-radius:var(--radius)}
.rank-row{display:grid;grid-template-columns:26px minmax(0,1fr) minmax(150px,auto);align-items:center;gap:12px;min-height:48px;padding:12px 0;border-bottom:1px solid var(--soft);color:var(--ink);text-decoration:none}
.rank-row:last-child{border-bottom:none}
.rank-no{font-size:14px;font-weight:750;color:var(--sub);font-variant-numeric:tabular-nums;text-align:center}
.rank-no.is-top{color:var(--accent);font-size:16px;font-weight:850}
.rank-title{min-width:0;font-size:14px;font-weight:650;line-height:1.5}
.rank-meta{display:flex;align-items:center;justify-content:flex-end;gap:9px;min-width:0;max-width:280px;color:var(--sub);font-size:11px}
.rank-source{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.rank-heat{display:inline-flex;align-items:center;gap:3px;flex:0 0 auto;color:var(--accent);font-weight:700;white-space:nowrap}
.rank-note{margin-top:8px;color:var(--sub);font-size:12px}
.rank-note summary{display:flex;align-items:center;width:max-content;max-width:100%;min-height:44px;cursor:pointer;list-style:none}
.rank-note summary::-webkit-details-marker{display:none}
.rank-note summary::after{content:" ↓";margin-left:4px}
.rank-note[open] summary::after{content:" ↑"}
.rank-note p{margin:0 0 8px;line-height:1.7}
@media(max-width:600px){
  .rank-page{padding:18px 14px calc(32px + env(safe-area-inset-bottom))}
  .rank-head{display:block;margin-bottom:14px}
  .rank-head h1{font-size:22px}
  .rank-head p{margin-top:4px;font-size:12px}
  .rank-list{display:grid;gap:10px;padding:0;background:transparent;border:0;border-radius:0}
  .rank-row{grid-template-columns:30px minmax(0,1fr);grid-template-rows:auto auto;align-items:start;gap:5px 10px;min-height:76px;padding:13px 14px;background:var(--card);border:1px solid var(--line);border-radius:12px}
  .rank-row:last-child{border-bottom:1px solid var(--line)}
  .rank-no{grid-row:1/3;padding-top:1px;font-size:14px;text-align:left}
  .rank-no.is-top{font-size:17px}
  .rank-title{display:-webkit-box;overflow:hidden;-webkit-box-orient:vertical;-webkit-line-clamp:2;font-size:15px;line-height:1.5}
  .rank-meta{grid-column:2;justify-content:flex-start;max-width:none;width:100%;gap:8px}
  .rank-source{flex:1}
  .rank-note{margin-top:4px}
}
.srcbadge{font-size:10px;border:1px solid var(--line);border-radius:5px;padding:0 5px;color:var(--sub);flex-shrink:0;line-height:1.6}
.sidebar{display:none}
@media(min-width:1200px){
  body.has-sb{padding-left:224px}
  body.has-sb>header{display:none}
  .sidebar{display:flex;position:fixed;left:0;top:0;bottom:0;width:224px;flex-direction:column;overflow-y:auto;background:var(--card);border-right:1px solid var(--line);padding:22px 16px;z-index:40}
  .sidebar .slogo{font-size:20px;font-weight:800;margin-bottom:26px}
  .sidebar .slogo em{font-style:normal;color:var(--accent)}
  .sidebar .sidebar-nav{display:grid}
  .sidebar a.mi{display:flex;align-items:center;gap:10px;padding:10px 12px;border-radius:10px;font-size:14px;color:var(--sub);text-decoration:none;margin-bottom:2px}
  .sidebar a.mi.on{background:var(--ink);color:var(--bg);font-weight:600}
  .sidebar .sidebar-tools{margin-top:auto;padding-top:14px;border-top:1px solid var(--line)}
  .sidebar .sidebar-tools a.mi{margin-bottom:0;font-size:12.5px}
  .sidebar .sfoot{margin-top:10px;font-size:11.5px;color:var(--sub);line-height:1.8}
}
.hot .hsum{font-size:12.5px;color:var(--txt2);line-height:1.65;margin:6px 0 10px;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.hot .htime{margin-left:auto;font-size:11px;color:var(--sub)}
.hot .sources{align-items:center}
.hot .sources .favbtn{flex:0 0 auto;margin:-8px -8px -8px 0}
.tabbar{display:none}
.more-mask,.more-sheet{display:none}
@media(max-width:1199px){
  body{padding-bottom:64px}
  footer{padding-bottom:96px}
  body.mobile-section{padding-top:env(safe-area-inset-top)}
  .section-brand-header,.detail-brand-header{display:none}
  .tabbar{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));position:fixed;bottom:0;left:0;right:0;background:var(--tabbar-bg);backdrop-filter:blur(10px);border-top:1px solid var(--line);z-index:70;padding:0 0 env(safe-area-inset-bottom)}
  .tabbar a,.tabbar button{appearance:none;border:0;background:transparent;min-width:0;min-height:56px;display:flex;flex-direction:column;align-items:center;justify-content:center;padding:7px 2px 5px;font:inherit;font-size:11px;color:var(--sub);text-decoration:none;gap:2px;cursor:pointer;touch-action:manipulation}
  .tabbar .ico{display:grid;place-items:center;height:22px}
  .tabbar a.on,.tabbar button.on{color:var(--accent);font-weight:650}
  .more-mask{display:block;position:fixed;inset:0;background:rgba(0,0,0,.42);opacity:0;pointer-events:none;transition:opacity .22s ease;z-index:78}
  .more-mask.show{opacity:1;pointer-events:auto}
  .more-sheet{display:block;position:fixed;left:0;right:0;bottom:0;z-index:80;max-height:70vh;overflow:auto;background:var(--card);border-radius:18px 18px 0 0;padding:8px 16px calc(18px + env(safe-area-inset-bottom));box-shadow:0 -14px 40px rgba(0,0,0,.18);transform:translateY(110%);transition:transform .28s cubic-bezier(.32,.72,.35,1)}
  .more-sheet.show{transform:translateY(0)}
  .more-handle{width:36px;height:4px;border-radius:99px;background:var(--line);margin:2px auto 12px}
  .more-head{display:flex;align-items:center;justify-content:space-between;margin-bottom:12px}
  .more-head h2{font-size:18px}
  .more-close{appearance:none;border:0;background:var(--soft);color:var(--sub);width:44px;height:44px;border-radius:50%;font-size:18px;cursor:pointer}
  .more-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}
  .more-link{display:flex;align-items:center;gap:11px;min-height:58px;padding:11px 12px;border:1px solid var(--line);border-radius:12px;background:var(--bg);text-decoration:none;color:var(--ink)}
  .more-link .more-icon{display:grid;place-items:center;width:30px;height:30px;border-radius:9px;background:var(--accent-soft);color:var(--accent);flex:0 0 auto}
  .more-link span:last-child{min-width:0;font-size:13px;font-weight:650}
  .more-link.on{border-color:var(--accent);box-shadow:0 0 0 1px var(--accent) inset}
  body.more-open{overflow:hidden}
}
.fchip:focus-visible,.timeline-clear:focus-visible,.favbtn:focus-visible,.fav-toast-action:focus-visible,.favorites-search:focus-visible,.favorites-filter:focus-visible,.favorites-empty-cta:focus-visible,.favorite-card-main:focus-visible,.load-more:focus-visible,.today-hot-row:focus-visible,.today-hot-more:focus-visible,.rank-row:focus-visible,.rank-note summary:focus-visible,.more-close:focus-visible,.more-link:focus-visible,.tabbar a:focus-visible,.tabbar button:focus-visible,.sidebar a:focus-visible,.source-name:focus-visible,.source-cta:focus-visible,.tcard-main:focus-visible,.tchild-link:focus-visible,.scenario-row:focus-visible,.topic-back:focus-visible,.topic-follow:focus-visible,.topic-recent-card:focus-visible,.topic-update-row:focus-visible,.topic-load-more:focus-visible,.topic-vendors summary:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
@media(max-width:600px){.favbtn{min-width:44px;min-height:44px}}
@media(prefers-reduced-motion:reduce){
  *,*::before,*::after{scroll-behavior:auto!important;animation-duration:.01ms!important;animation-iteration-count:1!important;transition-duration:.01ms!important}
}
.topic-map-page,.topic-page{max-width:900px;padding-top:28px;padding-bottom:60px}
.topic-family{margin-top:26px}
.topic-family:first-of-type{margin-top:0}
.topic-family-head{display:flex;align-items:baseline;gap:10px;margin-bottom:12px}
.topic-family-head h2{font-size:17px;font-weight:800}
.topic-family-head p{font-size:12px;color:var(--sub)}
.tgrid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px;min-width:0}
@media(max-width:960px){.tgrid{grid-template-columns:minmax(0,1fr)}}
.tcard{min-width:0;width:100%;overflow:hidden;background:var(--card);border:1px solid var(--line);border-radius:var(--radius);display:flex;flex-direction:column;transition:.15s}
.tcard-main{display:block;min-width:0;padding:18px 20px;text-decoration:none;color:var(--ink);flex:1}
.tcard h3{font-size:17px;font-weight:800;margin-bottom:6px}
.tcard .td{font-size:12.5px;color:var(--sub);line-height:1.6;margin-bottom:12px}
.topic-counts{display:flex;align-items:center;gap:8px;flex-wrap:wrap;font-size:12px;font-weight:650}
.topic-counts .recent{color:var(--accent)}
.topic-counts .total{color:var(--sub);font-weight:500}
.tchildren{display:flex;align-items:center;gap:7px;border-top:1px solid var(--soft);padding:10px 20px;font-size:11.5px;color:var(--sub)}
.tchild-link{display:inline-flex;align-items:center;min-height:30px;border-radius:99px;background:var(--accent-soft);color:var(--accent);font-weight:650;padding:3px 10px;text-decoration:none}
.scenario-list{background:var(--card);border:1px solid var(--line);border-radius:var(--radius);overflow:hidden}
.scenario-row{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:8px 16px;align-items:center;min-height:58px;padding:10px 16px;border-bottom:1px solid var(--soft);color:var(--ink);text-decoration:none}
.scenario-row:last-child{border-bottom:none}
.scenario-copy{min-width:0}
.scenario-name{display:block;font-size:14px;font-weight:750}
.scenario-desc{display:block;margin-top:2px;font-size:11.5px;color:var(--sub);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.scenario-count{font-size:11.5px;color:var(--sub);white-space:nowrap}
.scenario-count.is-active{color:var(--accent);font-weight:650}
.topic-hero{margin-bottom:24px}
.topic-back{display:inline-flex;align-items:center;min-height:36px;color:var(--sub);font-size:13px;text-decoration:none}
.topic-hero h1{font-size:28px;font-weight:800;margin:10px 0 6px}
.topic-hero-desc{font-size:14px;color:var(--sub);line-height:1.7;margin:0 0 8px}
.topic-follow{display:inline-flex;align-items:center;justify-content:center;min-height:40px;margin:7px 0 4px;padding:0 12px;border:1px solid var(--line);border-radius:9px;background:var(--card);color:var(--ink);font-size:12.5px;font-weight:700;text-decoration:none}
.topic-parent{font-size:12px;color:var(--sub);margin-top:9px}
.topic-parent a{color:var(--accent);font-weight:650;text-decoration:none}
.topic-section{margin-top:24px}
.topic-section-head{display:flex;align-items:baseline;justify-content:space-between;gap:12px;margin-bottom:10px}
.topic-section-head h2{font-size:16px;font-weight:800}
.topic-section-head p{font-size:11.5px;color:var(--sub);text-align:right}
.topic-recent-grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px}
.topic-recent-wrap{position:relative;min-width:0}
.topic-recent-card{min-width:0;background:var(--card);border:1px solid var(--line);border-radius:var(--radius);padding:14px;text-decoration:none;color:var(--ink)}
.topic-recent-wrap .topic-recent-card{display:block;height:100%;padding-right:54px}
.topic-recent-fav{position:absolute;top:7px;right:7px;z-index:2}
.topic-recent-card h3{font-size:14px;line-height:1.55;margin:6px 0}
.topic-recent-card p{display:-webkit-box;-webkit-line-clamp:3;-webkit-box-orient:vertical;overflow:hidden;font-size:12px;line-height:1.65;color:var(--txt2)}
.topic-recent-meta{font-size:10.5px;color:var(--sub)}
.topic-empty{background:var(--card);border:1px solid var(--line);border-radius:var(--radius);padding:15px 16px;color:var(--sub);font-size:12.5px}
.topic-reading{background:var(--card);border:1px solid var(--line);border-radius:var(--radius);padding:6px 16px 10px}
.topic-updates{background:var(--card);border:1px solid var(--line);border-radius:var(--radius);overflow:hidden}
.topic-update-row{display:grid;grid-template-columns:88px minmax(0,1fr) 150px;gap:12px;align-items:center;min-height:52px;padding:9px 14px;border-bottom:1px solid var(--soft);color:var(--ink);text-decoration:none}
.topic-update-row:last-child{border-bottom:none}
.topic-update-row.is-extra{display:none}
.topic-update-date{font-size:11px;color:var(--sub);font-variant-numeric:tabular-nums}
.topic-update-title{min-width:0;font-size:13px;font-weight:650;line-height:1.5}
.topic-update-source{min-width:0;font-size:11px;color:var(--sub);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;text-align:right}
.topic-load-more{appearance:none;width:100%;min-height:48px;margin-top:10px;border:1px solid var(--line);border-radius:10px;background:var(--card);color:var(--ink);font-size:12.5px;font-weight:650;cursor:pointer}
.topic-vendors{background:var(--card);border:1px solid var(--line);border-radius:var(--radius);padding:0 14px}
.topic-vendors summary{display:flex;align-items:center;justify-content:space-between;min-height:48px;font-size:12.5px;font-weight:650;cursor:pointer;list-style:none}
.topic-vendors summary::-webkit-details-marker{display:none}
.topic-vendors summary span{color:var(--sub);font-size:11px;font-weight:500}
.topic-vendors[open] summary span{color:var(--accent)}
.topic-vendors .vendors{padding:0 0 14px;margin-top:0}
@media(max-width:720px){.topic-recent-grid{grid-template-columns:minmax(0,1fr)}}
@media(max-width:600px){
  .topic-map-page,.topic-page{padding-top:18px;padding-right:var(--mobile-page-right);padding-left:var(--mobile-page-left)}
  .topic-family-head{display:block}
  .topic-family-head p{margin-top:3px}
  .tcard-main{padding:15px 16px}
  .tchildren{padding:8px 16px}
  .scenario-row{padding:10px 14px}
  .scenario-desc{white-space:normal;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical}
  .topic-hero h1{font-size:26px}
  .topic-follow{min-height:44px}
  .topic-section-head{display:block}
  .topic-section-head p{text-align:left;margin-top:3px}
  .topic-update-row{grid-template-columns:70px minmax(0,1fr);gap:3px 10px;padding:10px 12px}
  .topic-update-source{grid-column:2;text-align:left}
}
.favorites-page{max-width:900px;min-height:calc(100vh - 145px);padding:28px 20px 60px}
.favorites-head{display:flex;align-items:flex-start;justify-content:space-between;gap:20px;margin-bottom:18px}
.favorites-title{display:flex;align-items:center;gap:8px;margin:0;font-size:22px;line-height:1.35}
.favorites-count{color:var(--sub);font-size:12px;font-weight:500;white-space:nowrap}
.favorites-trust{margin:6px 0 0;color:var(--sub);font-size:12px;line-height:1.6}
.favorites-trust a{color:inherit;text-decoration:underline;text-underline-offset:2px}
.favorites-tools{margin-bottom:16px}
.favorites-search{width:min(360px,100%);min-height:44px;border:1px solid var(--line);border-radius:99px;padding:9px 15px;background:var(--card);color:var(--ink);font:inherit;font-size:13px;outline:none}
.favorites-search:focus{border-color:var(--accent);box-shadow:0 0 0 3px var(--accent-soft)}
.favorites-filters{display:flex;gap:7px;overflow-x:auto;margin-top:10px;padding-bottom:2px;scrollbar-width:none}
.favorites-filters::-webkit-scrollbar{display:none}
.favorites-filter{appearance:none;flex:0 0 auto;min-height:36px;border:1px solid var(--line);border-radius:99px;padding:6px 13px;background:var(--card);color:var(--sub);font:inherit;font-size:12px;cursor:pointer}
.favorites-filter.on{border-color:var(--ink);background:var(--ink);color:var(--bg);font-weight:700}
.favorites-group{margin:0 0 18px}
.favorites-group h2{margin:0 0 8px;color:var(--sub);font-size:12px;font-weight:700}
.favorites-list{display:grid;gap:10px}
.favorite-card{display:grid;grid-template-columns:minmax(0,1fr) 48px;align-items:start;background:var(--card);border:1px solid var(--line);border-radius:var(--radius)}
.favorite-card-main{min-width:0;padding:15px 4px 15px 17px;color:var(--ink);text-decoration:none}
.favorite-card-top{display:flex;align-items:center;gap:7px;margin-bottom:6px;color:var(--sub);font-size:10.5px;line-height:1.4}
.favorite-card-topic{max-width:55%;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;border-radius:99px;padding:2px 8px;background:var(--soft);color:var(--txt2)}
.favorite-card-saved{margin-left:auto;white-space:nowrap}
.favorite-card h3{margin:0;font-size:15px;line-height:1.5}
.favorite-card-summary{display:-webkit-box;overflow:hidden;-webkit-box-orient:vertical;-webkit-line-clamp:2;margin:6px 0 0;color:var(--txt2);font-size:12.5px;line-height:1.65}
.favorite-card-meta{display:flex;align-items:center;gap:7px;margin-top:8px;color:var(--sub);font-size:11px;line-height:1.4}
.favorite-card-meta span{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.favorite-card>.favbtn{align-self:center;margin:4px 4px 4px 0}
.favorites-empty{display:grid;place-items:center;min-height:330px;padding:34px 20px;border:1px solid var(--line);border-radius:var(--radius);background:var(--card);text-align:center}
.favorites-empty-inner{max-width:360px}
.favorites-empty-icon{display:grid;place-items:center;width:54px;height:54px;margin:0 auto 14px;border-radius:50%;background:var(--soft);color:var(--sub)}
.favorites-empty h2{margin:0 0 7px;font-size:17px}
.favorites-empty p{margin:0;color:var(--sub);font-size:12.5px;line-height:1.75}
.favorites-empty-cta{display:inline-flex;align-items:center;justify-content:center;min-height:44px;margin-top:17px;border-radius:99px;padding:8px 17px;background:var(--ink);color:var(--bg);font-size:12.5px;font-weight:700;text-decoration:none}
.favorites-loading{padding:22px 0;color:var(--sub);font-size:13px}
@media(max-width:600px){
  .favorites-page{min-height:calc(100dvh - 145px - env(safe-area-inset-bottom));padding:20px 14px calc(36px + env(safe-area-inset-bottom))}
  .favorites-head{display:block;margin-bottom:15px}
  .favorites-title{font-size:21px}
  .favorites-trust{font-size:11.5px}
  .favorites-search{width:100%}
  .favorite-card{grid-template-columns:minmax(0,1fr) 52px}
  .favorite-card-main{padding:14px 2px 14px 14px}
  .favorite-card h3{font-size:15px}
  .favorite-card>.favbtn{margin-right:4px}
  .favorites-empty{min-height:350px;padding:32px 18px}
  .fav-toast{bottom:calc(68px + env(safe-area-inset-bottom))}
}
@media(hover:hover) and (pointer:fine){
  .chip:hover{background:#dbe4ff}
  a.source-name:hover,.crow:hover .ctitle,.fav-entry:hover,.hrow:hover .ht,.rank-row:hover .rank-title{color:var(--accent)}
  .source-cta:hover{opacity:.86}
  .load-more:hover{border-color:var(--accent);color:var(--accent)}
  .today-hot-row:hover .today-hot-title,.today-hot-more:hover{color:var(--accent)}
  .sidebar a.mi:hover{background:var(--hover);color:var(--ink)}
  .tcard:hover,.topic-recent-card:hover{border-color:#d1d5db;box-shadow:0 4px 16px rgba(0,0,0,.05)}
  .tcard-main:hover h3,.scenario-row:hover .scenario-name,.topic-update-row:hover .topic-update-title,.topic-follow:hover{color:var(--accent)}
}
@media(prefers-color-scheme:dark) and (hover:hover) and (pointer:fine){
  .chip:hover{background:rgba(110,168,255,.26)}
}
"""

CASES_CSS = """
.cases-page{max-width:1180px;padding:28px 20px 96px}
.cases-head{display:flex;align-items:flex-start;justify-content:space-between;gap:24px;margin-bottom:18px}
.cases-eyebrow{margin:0 0 7px;color:var(--accent);font-size:11px;font-weight:800;letter-spacing:.12em;text-transform:uppercase}
.cases-head h1{margin:0;font-size:30px;line-height:1.25;letter-spacing:-.025em}
.cases-head p{max-width:690px;margin:7px 0 0;color:var(--txt2);font-size:13.5px;line-height:1.7}
.cases-count{flex:0 0 auto;margin-top:25px;color:var(--sub);font-size:12px;white-space:nowrap}
.cases-question-nav{margin-bottom:14px}
.cases-question-label{display:flex;align-items:center;justify-content:space-between;gap:16px;margin-bottom:8px;color:var(--ink);font-size:12px;font-weight:800}
.cases-question-label span{color:var(--sub);font-size:10.5px;font-weight:500}
.cases-question-row{display:grid;grid-template-columns:repeat(7,minmax(0,1fr));gap:7px;min-width:0}
.cases-question{appearance:none;min-width:0;min-height:68px;border:1px solid var(--line);border-radius:11px;padding:9px 10px;background:var(--card);color:var(--ink);font:inherit;text-align:left;cursor:pointer;transition:border-color .15s ease,background .15s ease,transform .15s ease}
.cases-question b,.cases-question span{display:block}
.cases-question b{font-size:11.5px;line-height:1.35}
.cases-question span{display:-webkit-box;overflow:hidden;margin-top:3px;color:var(--sub);font-size:9.5px;line-height:1.4;-webkit-box-orient:vertical;-webkit-line-clamp:2}
.cases-question.on{border-color:var(--accent);background:var(--accent-soft);color:var(--accent)}
.cases-question.on span{color:var(--accent)}
.cases-controls{display:grid;grid-template-columns:minmax(260px,1fr) auto auto;gap:10px;align-items:start;margin-bottom:17px;padding:11px 12px;border:1px solid var(--line);border-radius:12px;background:var(--card)}
.cases-search-wrap{display:flex;align-items:center;position:relative}
.cases-search-wrap svg{position:absolute;left:13px;color:var(--sub);pointer-events:none}
.cases-search{width:100%;min-height:44px;border:1px solid var(--line);border-radius:10px;padding:9px 13px 9px 39px;background:var(--bg);color:var(--ink);font:inherit;font-size:13px;outline:none}
.cases-search:focus{border-color:var(--accent);box-shadow:0 0 0 3px var(--accent-soft)}
.cases-more-filters{position:relative;min-width:122px}
.cases-more-filters summary{display:flex;align-items:center;justify-content:center;min-height:44px;border:1px solid var(--line);border-radius:10px;padding:8px 12px;background:var(--bg);color:var(--txt2);font-size:11.5px;font-weight:700;cursor:pointer;list-style:none;white-space:nowrap}
.cases-more-filters summary::-webkit-details-marker{display:none}
.cases-more-filters summary::after{content:"⌄";margin-left:7px;color:var(--sub);font-size:12px}
.cases-more-filters[open] summary{border-color:var(--ink);color:var(--ink)}
.cases-more-filters[open] summary::after{transform:rotate(180deg)}
.cases-filter-groups{display:grid;position:absolute;right:0;top:50px;z-index:12;width:min(580px,calc(100vw - 48px));gap:10px;padding:13px;border:1px solid var(--line);border-radius:12px;background:var(--card);box-shadow:0 14px 34px rgba(0,0,0,.13)}
.cases-filter-group{display:grid;grid-template-columns:66px minmax(0,1fr);gap:9px;align-items:center;min-width:0}
.cases-filter-label{color:var(--sub);font-size:11.5px;font-weight:700;white-space:nowrap}
.cases-filter-row{display:flex;gap:6px;min-width:0;overflow-x:auto;scrollbar-width:none}
.cases-filter-row::-webkit-scrollbar{display:none}
.cases-filter{appearance:none;flex:0 0 auto;min-height:36px;border:1px solid var(--line);border-radius:99px;padding:6px 11px;background:var(--bg);color:var(--sub);font:inherit;font-size:11.5px;cursor:pointer;white-space:nowrap}
.cases-filter.on{border-color:var(--ink);background:var(--ink);color:var(--bg);font-weight:750}
.cases-result-tools{display:flex;align-items:center;justify-content:flex-end;gap:8px;min-height:44px;color:var(--sub);font-size:11.5px;white-space:nowrap}
.cases-reset{appearance:none;min-height:34px;border:0;border-radius:8px;padding:5px 8px;background:transparent;color:var(--accent);font:inherit;font-size:11px;font-weight:700;cursor:pointer}
.cases-reset[hidden]{display:none}
.cases-grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:14px}
.case-card{display:flex;min-width:0;flex-direction:column;overflow:hidden;border:1px solid var(--line);border-radius:15px;background:var(--card);transition:border-color .15s ease,box-shadow .15s ease,transform .15s ease}
.case-card[hidden]{display:none}
.case-card-media{display:block;position:relative;aspect-ratio:16/9;overflow:hidden;border-bottom:1px solid var(--line);background:var(--soft)}
.case-card-media img{display:block;width:100%;height:100%;object-fit:contain;background:var(--soft)}
.case-card-type{position:absolute;left:10px;top:10px;display:inline-flex;align-items:center;min-height:24px;padding:3px 8px;border-radius:99px;background:rgba(26,29,35,.84);color:#fff;font-size:10px;font-weight:800;backdrop-filter:blur(6px)}
.case-card-figures{position:absolute;right:9px;top:9px;display:inline-flex;align-items:center;min-height:23px;padding:3px 7px;border-radius:99px;background:rgba(255,255,255,.88);color:#35383f;font-size:9px;font-weight:750;backdrop-filter:blur(6px)}
.case-card-body{display:flex;min-width:0;flex:1;flex-direction:column;padding:14px}
.case-card-kicker{display:flex;align-items:center;gap:7px;min-width:0;margin-bottom:7px;color:var(--accent);font-size:10.5px;font-weight:750}
.case-card-kicker span:first-child{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.case-card-kicker span+span::before{content:"·";margin-right:7px;color:var(--line)}
.case-card h2{margin:0;font-size:16.5px;line-height:1.42;letter-spacing:-.01em}
.case-card-title{color:var(--ink);text-decoration:none}
.case-card-problem{display:-webkit-box;overflow:hidden;margin:8px 0 0;color:var(--txt2);font-size:11.5px;line-height:1.58;-webkit-box-orient:vertical;-webkit-line-clamp:2}
.case-card-problem b{color:var(--ink);font-size:10px}
.case-card-takeaway{display:-webkit-box;overflow:hidden;margin:10px 0 0;padding:9px 10px;border-radius:9px;background:var(--accent-soft);color:var(--txt2);font-size:11.5px;line-height:1.55;-webkit-box-orient:vertical;-webkit-line-clamp:3}
.case-card-takeaway b{display:block;margin-bottom:2px;color:var(--accent);font-size:9.5px;letter-spacing:.06em}
.case-card-tags{display:flex;gap:5px;flex-wrap:wrap;margin-top:10px}
.case-card-tags span{display:inline-flex;align-items:center;min-height:23px;padding:3px 7px;border-radius:7px;background:var(--soft);color:var(--txt2);font-size:9.5px}
.case-card-foot{display:flex;align-items:center;justify-content:space-between;gap:8px;margin-top:auto;padding-top:12px}
.case-card-compare{display:inline-flex;align-items:center;justify-content:center;min-height:38px;border-radius:9px;padding:6px 9px;font:inherit;font-size:10.5px;font-weight:750;white-space:nowrap}
.case-card-compare{appearance:none;border:1px solid var(--line);background:var(--bg);color:var(--txt2);cursor:pointer}
.case-card-compare[aria-pressed="true"]{border-color:var(--accent);background:var(--accent-soft);color:var(--accent)}
.cases-empty{display:none;min-height:240px;padding:40px 18px;border:1px solid var(--line);border-radius:14px;background:var(--card);place-items:center;text-align:center;color:var(--sub);font-size:13px;line-height:1.7}
.cases-empty.show{display:grid}
.case-compare-bar{position:fixed;left:calc(50% + 92px);bottom:18px;z-index:42;display:flex;align-items:center;gap:12px;width:min(720px,calc(100vw - 230px));min-height:58px;border:1px solid rgba(255,255,255,.16);border-radius:14px;padding:8px 10px 8px 15px;background:rgba(25,28,34,.94);box-shadow:0 15px 38px rgba(0,0,0,.24);color:#fff;backdrop-filter:blur(12px)}
.case-compare-bar[hidden]{display:none}
.case-compare-status{min-width:0;flex:1;font-size:11.5px;line-height:1.5}
.case-compare-status b{display:block;font-size:12.5px}
.case-compare-clear,.case-compare-open,.case-compare-close{appearance:none;min-height:40px;border-radius:9px;padding:7px 12px;font:inherit;font-size:11px;font-weight:750;cursor:pointer}
.case-compare-clear{border:0;background:transparent;color:#cfd3dc}
.case-compare-open{border:1px solid #fff;background:#fff;color:#1a1d23}
.case-compare-open:disabled{opacity:.42;cursor:not-allowed}
.case-compare-dialog{width:min(1040px,calc(100vw - 36px));max-height:86dvh;border:1px solid var(--line);border-radius:16px;padding:0;background:var(--card);color:var(--ink);box-shadow:0 24px 80px rgba(0,0,0,.28)}
.case-compare-dialog::backdrop{background:rgba(16,18,22,.6);backdrop-filter:blur(3px)}
.case-compare-head{display:flex;align-items:flex-start;justify-content:space-between;gap:20px;padding:17px 18px;border-bottom:1px solid var(--line)}
.case-compare-head h2{margin:0;font-size:19px}
.case-compare-head p{margin:4px 0 0;color:var(--sub);font-size:11px}
.case-compare-close{border:1px solid var(--line);background:var(--bg);color:var(--txt2)}
.case-compare-scroll{max-height:calc(86dvh - 82px);overflow:auto}
.case-compare-table{width:100%;min-width:720px;border-collapse:separate;border-spacing:0;font-size:12px;line-height:1.65}
.case-compare-table th,.case-compare-table td{min-width:210px;padding:13px 15px;border-right:1px solid var(--line);border-bottom:1px solid var(--line);vertical-align:top;text-align:left}
.case-compare-table th:first-child{position:sticky;left:0;z-index:3;min-width:120px;width:120px;background:var(--soft);color:var(--sub);font-size:10.5px}
.case-compare-table thead th{position:sticky;top:0;z-index:2;background:var(--card);color:var(--ink);font-size:13px}
.case-compare-table thead th:first-child{z-index:4}
.case-compare-table a{color:var(--accent);font-weight:750;text-decoration:none}
.cases-search:focus-visible,.cases-filter:focus-visible,.cases-question:focus-visible,.cases-reset:focus-visible,.cases-more-filters summary:focus-visible,.case-card-media:focus-visible,.case-card-title:focus-visible,.case-card-compare:focus-visible,.case-compare-clear:focus-visible,.case-compare-open:focus-visible,.case-compare-close:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
@media(hover:hover) and (pointer:fine){.case-card:hover{border-color:#c9ced8;box-shadow:0 8px 24px rgba(0,0,0,.07);transform:translateY(-1px)}.case-card:hover h2{color:var(--accent)}.cases-question:hover{border-color:#c9ced8;transform:translateY(-1px)}}
@media(max-width:1080px){.cases-question-row{display:flex;overflow-x:auto;padding-bottom:3px;scrollbar-width:none;scroll-snap-type:x proximity}.cases-question-row::-webkit-scrollbar{display:none}.cases-question{flex:0 0 150px;scroll-snap-align:start}.cases-grid{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media(max-width:720px){.cases-grid{grid-template-columns:1fr}.case-compare-bar{left:50%;width:calc(100vw - 28px)}}
@media(max-width:600px){
  .cases-page{padding:18px var(--mobile-page-right) calc(108px + env(safe-area-inset-bottom)) var(--mobile-page-left)}
  .cases-head{display:block;margin-bottom:14px}.cases-head h1{font-size:24px}.cases-head p{font-size:12.5px}.cases-count{display:none}
  .cases-question-label span{display:none}.cases-question-row{margin-left:calc(-1 * var(--mobile-page-left));margin-right:calc(-1 * var(--mobile-page-right));padding:0 var(--mobile-page-right) 3px var(--mobile-page-left)}
  .cases-question{flex-basis:142px;min-height:64px}
  .cases-controls{grid-template-columns:minmax(0,1fr) auto;margin-left:calc(-1 * var(--mobile-page-left));margin-right:calc(-1 * var(--mobile-page-right));padding:10px var(--mobile-page-right) 10px var(--mobile-page-left);border-left:0;border-right:0;border-radius:0}
  .cases-result-tools{grid-column:1/-1;justify-content:space-between;min-height:22px}.cases-more-filters{min-width:112px}.cases-filter-groups{position:fixed;left:14px;right:14px;top:auto;bottom:calc(72px + env(safe-area-inset-bottom));width:auto;max-height:50dvh;overflow:auto}
  .cases-filter-group{grid-template-columns:1fr;gap:6px}.cases-filter{min-height:40px;padding:7px 12px}
  .cases-grid{gap:11px}.case-card{display:grid;grid-template-columns:116px minmax(0,1fr)}.case-card-media{height:100%;min-height:238px;aspect-ratio:auto;border-right:1px solid var(--line);border-bottom:0}.case-card-type,.case-card-figures{display:none}.case-card-body{padding:12px}.case-card h2{font-size:15px}.case-card-kicker{margin-bottom:5px}.case-card-problem{font-size:11px}.case-card-takeaway{padding:8px;font-size:11px;-webkit-line-clamp:3}.case-card-tags{display:none}.case-card-foot{padding-top:9px}.case-card-compare{min-height:44px;padding:6px 8px}
  .case-compare-bar{bottom:calc(68px + env(safe-area-inset-bottom));gap:7px;min-height:58px;padding-left:12px}.case-compare-status{font-size:10px}.case-compare-status b{font-size:11.5px}.case-compare-clear{display:none}.case-compare-open{padding-left:10px;padding-right:10px}
  .case-compare-dialog{width:calc(100vw - 18px);max-height:88dvh}.case-compare-head{padding:14px}.case-compare-head h2{font-size:17px}.case-compare-scroll{max-height:calc(88dvh - 74px)}
}
"""

CASE_DETAIL_CSS = """
.product-case-breakdown{max-width:700px;margin:18px auto 30px;padding:0;border:1px solid var(--line);border-radius:14px;background:var(--card);overflow:hidden}
.product-case-head{padding:18px 20px;background:var(--soft);background:linear-gradient(135deg,color-mix(in srgb,var(--accent-soft) 62%,var(--card)),var(--card));border-bottom:1px solid var(--line)}
.product-case-kicker{display:flex;align-items:center;justify-content:space-between;gap:12px;margin-bottom:8px;color:var(--accent);font-size:10.5px;font-weight:800;letter-spacing:.08em}
.product-case-kicker a{display:inline-flex;align-items:center;min-height:32px;color:var(--accent);font-size:11px;letter-spacing:0;text-decoration:none}
.product-case-head h2{margin:0;font-size:20px;line-height:1.4}
.product-case-meta{display:flex;gap:6px;flex-wrap:wrap;margin-top:10px}
.product-case-meta span,.product-case-meta a{display:inline-flex;align-items:center;min-height:24px;padding:3px 8px;border:1px solid var(--line);border-radius:99px;background:var(--card);color:var(--txt2);font-size:10.5px;text-decoration:none}
.product-case-meta a{border-color:var(--accent-soft);color:var(--accent)}
.product-case-problem{margin:0;padding:16px 20px;border-bottom:1px solid var(--soft);color:var(--txt2);font-size:13.5px;line-height:1.75}
.product-case-problem b{display:block;margin-bottom:3px;color:var(--ink);font-size:11px}
.product-case-sections{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:0}
.product-case-section{padding:16px 20px;border-bottom:1px solid var(--soft)}
.product-case-section:nth-child(odd){border-right:1px solid var(--soft)}
.product-case-section h3{margin:0 0 8px;color:var(--ink);font-size:12px;line-height:1.4}
.product-case-section ul{margin:0;padding-left:18px;color:var(--txt2);font-size:12.5px;line-height:1.7}
.product-case-section li+li{margin-top:5px}
.product-case-section.is-official h3{color:var(--ink)}
.product-case-section.is-interpretation{background:var(--soft);background:color-mix(in srgb,var(--accent-soft) 30%,var(--card))}
.product-case-section.is-interpretation h3{color:var(--accent)}
.product-case-note{grid-column:1/-1;margin:0;padding:12px 20px;color:var(--sub);font-size:10.5px;line-height:1.6}
.product-case-kicker a:focus-visible,.product-case-meta a:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
@media(hover:hover) and (pointer:fine){.product-case-kicker a:hover{color:var(--ink)}.product-case-meta a:hover{border-color:var(--accent)}}
@media(max-width:600px){.product-case-breakdown{margin:16px auto 24px}.product-case-head,.product-case-problem,.product-case-section{padding-left:15px;padding-right:15px}.product-case-sections{grid-template-columns:1fr}.product-case-section:nth-child(odd){border-right:0}.product-case-head h2{font-size:18px}}
"""

FOR_ME_CSS = """
.fm-home-choice{margin:0 0 24px;padding:14px 0;border-block:1px solid var(--line);font-size:13px}
#reading-settings{scroll-margin-top:72px}
.fm-home-choice summary{cursor:pointer;min-height:44px;padding:10px 0;scroll-margin-top:72px}
.fm-home-choice label{display:flex;align-items:center;gap:10px;min-height:44px;cursor:pointer}
.fm-home-choice p{color:var(--sub);margin:4px 0}
.fm-setup-actions{display:flex;gap:16px;flex-wrap:wrap;margin-top:18px}
#fmTaskStep h3,#fmFollowStep h3{font-size:16px;margin:22px 0 8px}
#fmNotice{padding:12px;border:1px solid var(--line);margin-bottom:16px}
.for-me-page [hidden]{display:none!important}
.for-me-page summary{cursor:pointer;min-height:44px}

.for-me-page{max-width:1040px;padding:34px 20px 72px}
.fm-hero{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:18px;align-items:start;margin-bottom:18px}
.fm-eyebrow{margin:0 0 8px;color:var(--accent);font-size:11px;font-weight:800;letter-spacing:.12em;text-transform:uppercase}
.fm-hero h1{margin:0;font-size:38px;line-height:1.05;letter-spacing:-.04em}
.fm-customize{appearance:none;min-height:44px;padding:0 16px;border:1px solid var(--line);border-radius:10px;background:var(--card);color:var(--ink);font:inherit;font-size:13px;font-weight:700;cursor:pointer}
.fm-visit{grid-column:1/-1;display:flex;align-items:center;justify-content:space-between;gap:12px;margin-top:3px;padding:13px 16px;border:1px solid var(--line);border-radius:13px;background:var(--card);font-size:12.5px;color:var(--sub)}
.fm-visit strong{color:var(--ink);font-size:13px;white-space:nowrap}
.fm-setup{margin-bottom:24px;padding:20px;border:1px solid color-mix(in srgb,var(--accent) 35%,var(--line));border-radius:16px;background:color-mix(in srgb,var(--accent-soft) 72%,var(--card))}
.fm-setup-head{display:flex;align-items:flex-end;justify-content:space-between;gap:14px;margin-bottom:14px}
.fm-setup-head h2{margin:0 0 4px;font-size:17px}
.fm-setup-head p{margin:0;color:var(--sub);font-size:12.5px;line-height:1.6}
.fm-progress{color:var(--accent);font-size:12px;font-weight:750;white-space:nowrap}
.fm-suggestions{display:flex;flex-wrap:wrap;gap:9px}
.fm-follow-chip{appearance:none;display:inline-flex;align-items:center;gap:7px;min-height:40px;padding:7px 11px;border:1px solid var(--line);border-radius:10px;background:var(--card);color:var(--ink);font:inherit;font-size:13px;cursor:pointer}
.fm-follow-chip.on{border-color:var(--accent);background:var(--accent);color:#fff}
.fm-follow-kind{font-size:9px;line-height:1.4;padding:2px 5px;border-radius:4px;background:var(--soft);color:var(--sub);font-weight:800;letter-spacing:.05em}
.fm-follow-chip.on .fm-follow-kind{background:rgba(255,255,255,.2);color:#fff}
.fm-privacy{margin:12px 0 0;color:var(--sub);font-size:11.5px}
.fm-loading,.fm-error,.fm-empty{padding:28px 20px;border:1px solid var(--line);border-radius:14px;background:var(--card);color:var(--sub);font-size:13px;line-height:1.8;text-align:center}
.fm-error button{appearance:none;min-height:40px;margin-top:10px;padding:0 14px;border:1px solid var(--line);border-radius:9px;background:var(--bg);color:var(--ink);font:inherit;font-weight:700;cursor:pointer}
.fm-section{margin-top:28px}
.fm-section-head{display:flex;align-items:flex-end;justify-content:space-between;gap:16px;margin-bottom:12px}
.fm-section-head h2{margin:0;font-size:19px;letter-spacing:-.01em}
.fm-section-head p{margin:0;color:var(--sub);font-size:12px;text-align:right}
.fm-must-list{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px}
.fm-feed-list,.fm-discovery-list{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}
.fm-signal{display:flex;min-width:0;flex-direction:column;padding:17px;border:1px solid var(--line);border-radius:14px;background:var(--card)}
.fm-signal.is-read{opacity:.7}
.fm-signal-top{display:flex;flex-wrap:wrap;align-items:center;gap:7px;min-width:0;margin-bottom:6px}
.fm-signal-badge,.fm-new{display:inline-flex;flex-shrink:0;white-space:nowrap;align-items:center;min-height:21px;padding:2px 7px;border-radius:99px;background:var(--accent-soft);color:var(--accent);font-size:10px;font-weight:800}
.fm-new{background:var(--accent);color:#fff}
.fm-date{flex-shrink:0;white-space:nowrap;font-variant-numeric:tabular-nums;color:var(--sub);font-size:11px}
.fm-source{margin-bottom:9px;overflow-wrap:anywhere;color:var(--sub);font-size:11px;line-height:1.5}
.fm-signal-summary{display:-webkit-box;overflow:hidden;-webkit-box-orient:vertical;-webkit-line-clamp:3;margin:9px 0 0;color:var(--txt2);font-size:12.5px;line-height:1.7}
.fm-why{display:flex;align-items:flex-start;gap:7px;margin-top:13px;padding:9px 10px;border-radius:9px;background:var(--soft);color:var(--txt2);font-size:11.5px;line-height:1.55}
.fm-impact{margin:10px 0 0;color:var(--txt2);font-size:11.5px;line-height:1.65}
.fm-impact b{color:var(--ink)}
.fm-actions{display:flex;align-items:center;gap:4px;margin-top:auto;padding-top:13px}
.fm-action{appearance:none;min-height:36px;padding:0 9px;border:0;border-radius:8px;background:transparent;color:var(--sub);font:inherit;font-size:11.5px;cursor:pointer}
.fm-action[aria-pressed=true]{background:var(--soft);color:var(--ink);font-weight:700}
.fm-dismiss{margin-left:auto}
.fm-watch-list{display:grid;gap:8px}
.fm-watch-row{display:flex;align-items:center;justify-content:space-between;gap:16px;min-height:62px;padding:10px 14px;border:1px solid var(--line);border-radius:12px;background:var(--card)}
.fm-watch-label{display:grid;grid-template-columns:auto auto;align-items:center;gap:3px 8px;min-width:0}
.fm-watch-label b{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:13.5px}
.fm-watch-count{grid-column:2;color:var(--sub);font-size:11px}
.fm-watch-remove{appearance:none;min-height:40px;padding:0 9px;border:0;background:transparent;color:var(--sub);font:inherit;font-size:11.5px;cursor:pointer;white-space:nowrap}
.fm-customize:focus-visible,.fm-follow-chip:focus-visible,.fm-action:focus-visible,.fm-watch-remove:focus-visible,.fm-error button:focus-visible,.fm-signal-title:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
@media(hover:hover) and (pointer:fine){
  .fm-customize:hover,.fm-follow-chip:hover{border-color:var(--accent)}
  .fm-signal:hover{border-color:#d1d5db;box-shadow:0 4px 16px rgba(0,0,0,.05)}
  .fm-signal-title:hover,.fm-watch-remove:hover,.fm-action:hover{color:var(--accent)}
}
@media(max-width:820px){
  .fm-must-list,.fm-feed-list,.fm-discovery-list{grid-template-columns:1fr}
  .fm-signal-summary{-webkit-line-clamp:2}
}
@media(max-width:600px){
  .for-me-page{padding:22px 14px 48px}
  .fm-hero{grid-template-columns:minmax(0,1fr) auto;gap:12px}
  .fm-hero h1{font-size:31px}
  .fm-customize{padding:0 12px}
  .fm-visit{display:grid;gap:4px;padding:12px 13px}
  .fm-visit strong{white-space:normal}
  .fm-setup{padding:16px 14px}
  .fm-setup-head{display:block}
  .fm-progress{display:block;margin-top:5px;white-space:normal}
  .fm-follow-chip{min-height:44px}
  .fm-section{margin-top:24px}
  .fm-section-head{display:block}
  .fm-section-head p{margin-top:3px;text-align:left}
  .fm-signal{padding:15px}
  .fm-action,.fm-watch-remove{min-height:44px}
}
/* Reading comes first; settings must never occupy the feed's first viewport. */
.for-me-page .fm-hero{position:static;top:auto;z-index:auto;padding:0;border:0;background:transparent;backdrop-filter:none;align-items:center;gap:12px;margin:0 0 24px}
.fm-hero h1{font-size:28px;line-height:1.2}
#fmMust{margin-top:0}
#fmMust .fm-section-head{display:flex;align-items:center;gap:10px}
#fmMust .fm-section-head h2{font-size:16px}
#fmMust .fm-section-head p{text-align:right;font-size:11px}
.fm-settings{box-sizing:border-box;margin:auto;width:min(640px,calc(100% - 32px));max-height:85dvh;padding:0 24px 24px;border:1px solid var(--line);border-radius:18px;background:var(--bg);color:var(--ink);overscroll-behavior:contain}
.fm-settings::backdrop{background:rgba(15,23,42,.42)}
body:has(#fmSettings[open]){overflow:hidden}
.fm-settings-head{position:sticky;top:0;z-index:1;display:flex;align-items:center;justify-content:space-between;gap:16px;padding:16px 0;background:var(--bg);border-bottom:1px solid var(--line)}
.fm-settings-head h2{font-size:19px;margin:0}
.fm-settings-intro{font-size:13px;line-height:1.7;color:var(--sub);margin:16px 0}
.fm-settings .fm-setup{padding:0;border:0;background:none;margin:20px 0}
.fm-settings .fm-home-choice{margin-bottom:16px}
.fm-settings-links{display:flex;gap:20px;font-size:13px;padding-top:8px}
@media(max-width:600px){
  .for-me-page{padding-top:18px}
  .for-me-page .fm-hero{margin-bottom:20px}
  .fm-hero h1{font-size:25px}
  .fm-settings{width:100%;max-width:none;max-height:90dvh;margin:auto 0 0;border-radius:18px 18px 0 0;padding:0 18px max(22px,env(safe-area-inset-bottom));border-bottom:0}
}

"""

def sidebar(active, gen=None, prefix=""):
    """桌面端左侧菜单栏（≥1200px 显示，窄屏由底部 Tab 承担导航）"""
    menu_active = active
    items = [("最新", "news", "index.html", "home"),
             ("推荐", "discover", "for-me.html", "for-me"),
             ("音频", "headphones", "audio.html", "audio"),
             ("案例", "image", "cases.html", "cases")]
    items += [("主题", "map", "topics.html", "topics"),
             ("收藏", "heart", "favorites.html", "favorites"),
             ("信源", "rss", "sources.html", "sources")]
    menu = '<nav class="sidebar-nav" aria-label="主导航">' + "".join(
        f'<a class="mi{" on" if k == menu_active else ""}" href="{prefix}{u}"'
        f'{" data-smart-home-return" if k == "home" else ""}>{ic(i,16)}{n}</a>'
        for n, i, u, k in items) + "</nav>"
    tools = (
        '<nav class="sidebar-tools" aria-label="工具">'
        f'<a class="mi{" on" if active == "agent" else ""}" href="{prefix}agent.html">'
        f'{ic("sparkle",16)}接入 Agent</a></nav>'
    )
    foot = (f'<div class="sfoot"><a href="{prefix}sources.html#updates" class="content-updated">'
            f'<time datetime="{esc(gen.isoformat())}">{gen.strftime("%m-%d %H:%M")} 内容更新</time></a>'
            f'<span class="content-freshness" data-content-freshness data-generated-at="{esc(gen.isoformat())}" hidden></span></div>') if gen else ""
    logo_label = ' aria-label="刷新 DataHot 首页" title="刷新首页"' if active == "home" else ""
    return ('<aside class="sidebar">'
            f'<div class="slogo"><a href="{prefix}audio.html" style="text-decoration:none;color:inherit">Data<em>Hot</em></a></div>'
            + menu +
            tools + foot + '</aside>')


def render_home_brand_update(gen):
    """首页保留实际内容时间，更新机制在信源页集中说明。"""
    return f'''<a class="logo home-logo" href="audio.html" aria-label="DataHot 音频首页">Data<em>Hot</em></a>
  <a class="upd-time content-updated" href="sources.html#updates" aria-label="查看内容更新时间与更新说明">{ic("clock",12)} <time datetime="{esc(gen.isoformat())}">{gen.strftime("%m-%d %H:%M")} 内容更新</time><span id="contentFreshness" class="content-freshness" data-content-freshness data-generated-at="{esc(gen.isoformat())}" hidden></span></a>'''


def site_footer(prefix=""):
    return f'''<footer class="site-footer" aria-label="网站信息"><a href="{prefix}sources.html">信源与更新</a><a href="{prefix}privacy.html">隐私</a><a href="https://github.com/henryhb1105-arch/datahot" target="_blank" rel="noopener noreferrer">GitHub</a>{BLUESKY_FOOTER_LINK}</footer>'''


def render_timeline_toolbar():
    """Offer search and ranking as peers above the stream."""
    return f'''<div class="section-title timeline-toolbar">
  <div class="timeline-searchbox">
    <span class="timeline-search-icon" aria-hidden="true">{ic("search",18)}</span>
    <input id="q" class="tlsearch" type="search" enterkeyhint="search" autocomplete="off" placeholder="搜索资讯" aria-label="搜索时间轴" aria-controls="timeline" title="搜索范围：全部在站时间轴的标题、摘要与标签；多个关键词用空格分隔，不限词序">
    <button id="qClear" class="timeline-clear" type="button" style="display:none" aria-label="清除搜索" title="清除搜索">✕</button>
  </div>
  <a class="reading-view-link" href="hot.html">本周精选 <span aria-hidden="true">↗</span></a>
</div>'''


def analytics_head(prefix=""):
    enabled_value = os.getenv("ANALYTICS_ENABLED", "false").strip().lower()
    endpoint = os.getenv("ANALYTICS_ENDPOINT", "").strip()
    environment = os.getenv("ANALYTICS_ENV", "production").strip().lower()
    site_id = re.sub(r"[^a-z0-9_-]", "", os.getenv("ANALYTICS_SITE_ID", "datahot").lower())[:40] or "datahot"
    production_host = os.getenv("ANALYTICS_PRODUCTION_HOST", SITE_HOST).strip().lower()
    production_host = production_host if re.fullmatch(r"[a-z0-9.-]+", production_host) else SITE_HOST
    safe_https_endpoint = sanitize_url(endpoint)
    parsed = urlparse(safe_https_endpoint)
    endpoint_valid = bool(parsed.scheme == "https" and parsed.netloc)
    enabled = enabled_value in {"1", "true", "yes", "on"} and environment == "production" and endpoint_valid
    safe_endpoint = safe_https_endpoint if endpoint_valid else ""
    asset_version = hashlib.sha256(ANALYTICS_ASSET.read_bytes()).hexdigest()[:12]
    return (
        f'<meta name="datahot-analytics" data-enabled="{str(enabled).lower()}" '
        f'data-endpoint="{esc(safe_endpoint)}" data-site-id="{esc(site_id)}" '
        f'data-environment="{esc(environment)}" data-production-host="{esc(production_host)}">\n'
        f'<script defer src="{prefix}analytics.js?v={asset_version}"></script>'
    )


def favorites_head(prefix=""):
    version = hashlib.sha256(FAVORITES_ASSET.read_bytes()).hexdigest()[:12]
    return f'<script defer src="{prefix}favorites.js?v={version}"></script>'

def feed_enabled():
    return os.getenv("FEED_ENABLED", "true").strip().lower() in {"1", "true", "yes", "on"}


def lite_home_enabled():
    return os.getenv("LITE_HOME_ENABLED", "true").strip().lower() in {"1", "true", "yes", "on"}


def feed_discovery():
    if not feed_enabled():
        return ""
    return f'<link rel="alternate" type="application/atom+xml" title="DataHot Feed" href="{SITE_BASE}/feed.xml">'


# Root URLs with these filters open the timeline instead of redirecting to audio.
ROOT_READING_PARAMS = ['q', 'topic', 'category', 'view', 'page']


def tabbar(active, prefix=""):
    items = [("最新", ic("news",20), "index.html", "home"),
             ("推荐", ic("discover",20), "for-me.html", "for-me"),
             ("音频", ic("headphones",20), "audio.html", "audio"),
             ("收藏", ic("heart",20), "favorites.html", "favorites")]
    primary = "".join(
        f'<a href="{prefix}{u}" class="{"on" if k == active else ""}"'
        f'{" data-home-top" if k == "home" else ""}{" aria-current=page" if k == active else ""}><span class="ico">{i}</span><span>{n}</span></a>'
        for n, i, u, k in items)
    more_items = [("案例", "image", "cases.html", "cases")]
    more_items += [
        ("主题", "map", "topics.html", "topics"),
        ("完整榜单", "list", "hot.html", "hot"),
        ("信源", "rss", "sources.html", "sources"),
        ("接入 Agent", "sparkle", "agent.html", "agent"),
        ("隐私说明", "file", "privacy.html", "privacy"),
    ]
    more_keys = {item[3] for item in more_items}
    more_on = active in more_keys
    more_links = "".join(
        f'<a class="more-link{" on" if key == active else ""}" href="{prefix}{url}"'
        f'{" aria-current=page" if key == active else ""}>'
        f'<span class="more-icon">{ic(icon,18)}</span><span>{name}</span></a>'
        for name, icon, url, key in more_items)
    return f'''<nav class="tabbar" aria-label="移动端主导航">
  {primary}
  <button class="tabbar-more{" on" if more_on else ""}" type="button" data-more-open aria-expanded="false" aria-controls="mobileMoreSheet"><span class="ico">{ic("more",20)}</span><span>更多</span></button>
</nav>
<div class="more-mask" data-more-mask aria-hidden="true"></div>
<section class="more-sheet" id="mobileMoreSheet" role="dialog" aria-modal="true" aria-labelledby="mobileMoreTitle" aria-hidden="true">
  <div class="more-handle" aria-hidden="true"></div>
  <div class="more-head"><h2 id="mobileMoreTitle">更多</h2><button class="more-close" type="button" data-more-close aria-label="关闭更多导航">×</button></div>
  <div class="more-grid">{more_links}</div>
</section>
<script>
(function(){{
  var homeLink=document.querySelector('[data-home-top]');
  if(homeLink) homeLink.addEventListener('click',function(event){{
    if(document.body&&document.body.classList.contains('home-page')) return;
    var button=event.button==null?0:event.button;
    if(event.defaultPrevented||button!==0||event.metaKey||event.ctrlKey||event.shiftKey||event.altKey) return;
    try{{
      if(window.localStorage.getItem('dh_default_home_v1')==='for-you') return;
      var current=new URL(window.location.href);
      var target=new URL(homeLink.href,current);
      var source=new URL(document.referrer,current);
      var targetRoot=target.pathname.replace(/index\.html$/,'');
      if(source.origin!==target.origin||window.history.length<=1) return;
      if(source.pathname===targetRoot){{
        // location.replace leaves a root referrer but no list to go back to.
        // Fragments are stripped from referrers, so verify the actual entry.
        var reading={ROOT_READING_PARAMS}.some(function(key){{return source.searchParams.has(key)}});
        if(!reading){{
          var nav=window.navigation;
          var previous=nav&&nav.currentEntry&&nav.entries()[nav.currentEntry.index-1];
          if(!previous||!previous.url.startsWith(source.href+'#')) return;
        }}
      }}else if(source.pathname!==target.pathname) return;
      window.sessionStorage.setItem('datahotForceHomeTop','1');
      if(document.body&&document.body.dataset.page==='detail') return;
      event.preventDefault();window.history.back();
    }}catch(error){{}}
  }});
  var trigger=document.querySelector('[data-more-open]');
  var sheet=document.getElementById('mobileMoreSheet');
  var mask=document.querySelector('[data-more-mask]');
  var closeBtn=document.querySelector('[data-more-close]');
  if(!trigger||!sheet||!mask||!closeBtn) return;
  var background=Array.from(document.body.children).filter(function(node){{return node!==sheet&&node!==mask&&node.tagName!=='SCRIPT'}});
  function setMore(open){{
    if(!open) background.forEach(function(node){{node.removeAttribute('inert')}});
    trigger.setAttribute('aria-expanded',open?'true':'false');
    sheet.setAttribute('aria-hidden',open?'false':'true');
    sheet.classList.toggle('show',open);
    mask.classList.toggle('show',open);
    document.body.classList.toggle('more-open',open);
    if(open){{background.forEach(function(node){{node.setAttribute('inert','')}});closeBtn.focus()}}else trigger.focus();
  }}
  trigger.addEventListener('click',function(){{setMore(true)}});
  closeBtn.addEventListener('click',function(){{setMore(false)}});
  mask.addEventListener('click',function(){{setMore(false)}});
  document.addEventListener('keydown',function(event){{
    if(!sheet.classList.contains('show')) return;
    if(event.key==='Escape'){{setMore(false);return}}
    if(event.key!=='Tab') return;
    var focusable=Array.from(sheet.querySelectorAll('a[href],button:not([disabled]),[tabindex]:not([tabindex="-1"])'));
    if(!focusable.length) return;
    var first=focusable[0],last=focusable[focusable.length-1];
    if(event.shiftKey&&document.activeElement===first){{event.preventDefault();last.focus()}}
    else if(!event.shiftKey&&document.activeElement===last){{event.preventDefault();first.focus()}}
  }});
}})();
</script>'''

def esc(s):
    return html.escape(s or "", quote=True)


EVENT_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
INLINE_SCRIPT_RE = re.compile(
    r"<script\b(?![^>]*\bsrc\s*=)[^>]*>(.*?)</script\s*>", re.I | re.S,
)
INLINE_EVENT_HANDLER_RE = re.compile(r"<[^>]+\son[a-z]+\s*=", re.I)


def safe_event_id(value):
    """Return a path/attribute-safe event id or fail the build closed."""
    value = str(value or "")
    if not EVENT_ID_RE.fullmatch(value):
        raise ValueError(f"unsafe event_id: {value!r}")
    return value


def json_for_html(value):
    """Serialize JSON without HTML parser breakouts inside script elements."""
    return (
        json.dumps(value, ensure_ascii=False, separators=(",", ":"))
        .replace("&", "\\u0026")
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def _analytics_connect_origin():
    endpoint = sanitize_url(os.getenv("ANALYTICS_ENDPOINT", "").strip())
    parsed = urlparse(endpoint)
    if parsed.scheme != "https" or not parsed.netloc:
        return ""
    return f"{parsed.scheme}://{parsed.netloc}"


def apply_site_theme(document):
    """Load the shared, content-versioned theme after each page's component CSS."""
    icon = re.search(r'<link rel="icon" href="((?:\.\./)*)favicon.ico"', document)
    if not icon or 'id="datahot-theme"' in document:
        return document
    version = hashlib.sha256(THEME_ASSET.read_bytes()).hexdigest()[:12]
    theme = f'<link id="datahot-theme" rel="stylesheet" href="{icon.group(1)}theme.css?v={version}">'
    document = document.replace('</head>', theme + '\n</head>', 1)
    return document.replace(
        '<meta name="theme-color" content="#1a1d23">',
        '<meta name="theme-color" content="#f2f5fb" media="(prefers-color-scheme: light)">'
        '<meta name="theme-color" content="#0e1527" media="(prefers-color-scheme: dark)">',
    )


DEFAULT_HOME_REDIRECT = r"""<script>
try {
  var readingParams = """ + repr(ROOT_READING_PARAMS) + r""";
  var params = new URLSearchParams(location.search);
  if (/\/$/.test(location.pathname) && !location.hash &&
      !readingParams.some(function (key) { return params.has(key); })) {
    location.replace('audio.html' + location.search);
  }
} catch (_) {}
</script>"""


def optimize_loading(document):
    """Discover deferred scripts and follow data in the head, preserving script order."""
    icon = re.search(r'<link rel="icon" href="((?:\.\./)*)favicon.ico"', document)
    if not icon:
        return document
    prefix = icon.group(1)
    # Default to listening before CSS, deferred scripts or body bytes.
    # Explicit index.html and query/hash links must remain on the public feed.
    if re.search(r'<script defer src="home\.js\?v=', document):
        document = document.replace('<meta charset="UTF-8">', '<meta charset="UTF-8">' + DEFAULT_HOME_REDIRECT, 1)
    pattern = r'<script defer src="[^"]+"></script>'
    scripts = re.findall(pattern, document)
    document = re.sub(pattern, '', document)
    nav_version = hashlib.sha256((ROOT / "pipeline/assets/navigation.js").read_bytes()).hexdigest()[:12]
    scripts.append(f'<script defer src="{prefix}navigation.js?v={nav_version}"></script>')
    preload = ''
    config = re.search(r'id="forMeDataConfig" data-lite-url="([^"]+)"', document)
    if config:
        preload = f'<link rel="preload" as="fetch" href="{config.group(1)}" crossorigin="anonymous">'
    return document.replace('</head>', preload + '\n' + '\n'.join(scripts) + '\n</head>', 1)


def finalize_html_security(document):
    """Inject a restrictive CSP after all trusted inline scripts are finalized."""
    document = optimize_loading(document)
    document = apply_site_theme(document)
    if INLINE_EVENT_HANDLER_RE.search(document):
        raise ValueError("inline event handlers are forbidden by the site CSP")
    hashes = sorted({
        "'sha256-" + base64.b64encode(
            hashlib.sha256(script.encode("utf-8")).digest()
        ).decode("ascii") + "'"
        for script in INLINE_SCRIPT_RE.findall(document)
    })
    connect_sources = ["'self'"]
    analytics_origin = _analytics_connect_origin()
    if analytics_origin:
        connect_sources.append(analytics_origin)
    directives = [
        "default-src 'self'",
        "base-uri 'none'",
        "object-src 'none'",
        ("frame-src 'self'" if 'id="audioHome"' in document or 'data-tts-player data-id=' in document
         else "frame-src 'none'"),
        "form-action 'none'",
        "worker-src 'none'",
        "manifest-src 'self'",
        "font-src 'self' data:",
        "media-src 'self' blob:",
        "img-src 'self' data: blob:",
        "connect-src " + " ".join(connect_sources),
        "style-src 'self' 'unsafe-inline'",
        "script-src 'self'" + ((" " + " ".join(hashes)) if hashes else ""),
        "script-src-attr 'none'",
        "upgrade-insecure-requests",
    ]
    meta = (
        '<meta http-equiv="Content-Security-Policy" content="'
        + "; ".join(directives)
        + '">\n<meta name="referrer" content="strict-origin-when-cross-origin">'
    )
    marker = '<meta charset="UTF-8">'
    if marker not in document:
        raise ValueError("HTML document is missing the UTF-8 charset marker")
    return document.replace(marker, marker + "\n" + meta, 1)

def clean_reason(reason):
    """统一由界面添加“推荐理由：”，避免历史数据中的前缀重复。"""
    return re.sub(r"^\s*推荐理由\s*[:：]\s*", "", reason or "")

def md(iso):
    """MM-DD 格式"""
    if not iso:
        return "未知"
    d = datetime.fromisoformat(iso).astimezone(TZ)
    return d.strftime("%m-%d" if d.year == datetime.now(TZ).year else "%Y-%m-%d")

def _mdhm(iso):
    d = datetime.fromisoformat(iso).astimezone(TZ)
    return d.strftime("%m-%d %H:%M" if d.year == datetime.now(TZ).year else "%Y-%m-%d %H:%M")


def card_time(e):
    """Label whether a list time is the source date or the collection date."""
    pub, fs = e.get("published"), e.get("first_seen")
    curated = e.get("curated_at") if e.get("editorial_pick") else None
    if e.get("source_date_label"):
        prefix = f"{md(curated)} 收录 · " if curated else ""
        return prefix + str(e["source_date_label"])
    if curated:
        return (
            f"{md(curated)} 收录 · 原文 {md(pub)}"
            if pub else f"{md(curated)} 收录"
        )
    if pub:
        if e.get("publication_precision") == "day":
            return article_time(e).full
        return "原文 " + _mdhm(pub)
    return f"收录 {_mdhm(fs)}" if fs else ""

def fmt_time(iso):
    if not iso:
        return ""
    return datetime.fromisoformat(iso).astimezone(TZ).strftime("%H:%M")

def sitemap_date(iso, fallback):
    """Return a conservative Shanghai calendar date for sitemap lastmod."""
    if not iso:
        return fallback
    try:
        value = datetime.fromisoformat(str(iso))
        if value.tzinfo is None:
            value = value.replace(tzinfo=TZ)
        return value.astimezone(TZ).date().isoformat()
    except (TypeError, ValueError):
        return fallback

def day_key(iso):
    return datetime.fromisoformat(iso).astimezone(TZ).date()

def detail_url(e):
    return f'e/{safe_event_id(e["event_id"])}.html'

def load_css():
    css = (ROOT / "ui-mockup" / "index.html").read_text(encoding="utf-8")
    return css.split("<style>", 1)[1].split("</style>", 1)[0]

def detail_stylesheet(css):
    """One versioned stylesheet shared by every detail page."""
    return "\n".join((css, SHARED_CSS, CASE_DETAIL_CSS, DETAIL_PAGE_CSS, SHARE_CSS))


def write_detail_stylesheet(css, site_root=SITE):
    """Write site/detail.css and return its path relative to /e/*.html pages."""
    content = detail_stylesheet(css)
    (Path(site_root) / "detail.css").write_text(content, encoding="utf-8")
    version = hashlib.sha256(content.encode("utf-8")).hexdigest()[:12]
    return f"../detail.css?v={version}"

def sources_html(e, link=False):
    """信源列表：首页纯展示，详情页带链接（按名称去重，多家同名合并）"""
    parts = []
    seen_src = set()
    for sub in e["items"]:
        if sub["source"] in seen_src:
            continue
        seen_src.add(sub["source"])
        safe_link = _safe_source_url(sub.get("link"))
        if link and safe_link:
            parts.append(f'<a class="src" href="{esc(safe_link)}" target="_blank" rel="noopener noreferrer">{esc(sub["source"])} ↗</a>')
        else:
            parts.append(f'<span class="src">{esc(sub["source"])}</span>')
    return "".join(parts)

def is_classic_review(e):
    """发布超过 30 天的 evergreen 内容 → 打「经典回顾」而非新闻"""
    pub = e.get("published")
    if not pub or e.get("shelf") != "evergreen":
        return False
    return (datetime.now(TZ) - datetime.fromisoformat(pub).astimezone(TZ)).days > 30


def favorite_snapshot(e):
    """Return the metadata-only record persisted by the local favourites client."""
    primary = (e.get("items") or [{}])[0]
    return {
        "event_id": safe_event_id(e.get("event_id")),
        "title": str(e.get("zh_title") or ""),
        "summary": str(e.get("zh_summary") or ""),
        "source": src_display(str(primary.get("source") or "")),
        "category": str(e.get("category") or ""),
        "topics": [str(topic) for topic in (e.get("topics") or []) if str(topic).strip()],
        "published": str(e.get("published") or e.get("first_seen") or ""),
        "original_url": _safe_source_url(primary.get("link")),
    }


def favorite_button(e, *, class_name="favbtn", icon_size=18, label=""):
    record = esc(json.dumps(favorite_snapshot(e), ensure_ascii=False, separators=(",", ":")))
    event_id = safe_event_id(e.get("event_id"))
    label_html = f'<span class="sbtn-label">{esc(label)}</span>' if label else ""
    return (
        f'<button class="{esc(class_name)}" type="button" data-fav="{event_id}" '
        f'data-fav-record="{record}" title="收藏" aria-label="收藏" aria-pressed="false">'
        f'{ic("heart", icon_size)}{label_html}</button>'
    )

def reading_cover_css():
    # Include the image only on the two pages that display a lead story.
    artwork = quote(spectrum_art(lead_only=True), safe="")
    return f'body{{--reading-art:url("data:image/svg+xml,{artwork}")}}'


def card_summary(text, pending):
    """Stop after a whole sentence. Preserve unprocessed publisher copy."""
    if pending or not text:
        return text
    return re.sub(r"^(.{22,}?[。！？][”’」』]?).*$", r"\1", text, flags=re.S)


def render_card(e, prefix="", top_rank=None, *, compact=False):
    event_id = safe_event_id(e["event_id"])
    pending = is_pending_original(e)
    review_required = bool(reader_body_gap(e)) and not pending
    status_label = "原文待处理" if pending else ("正文待核验" if review_required else ("编辑精选" if e.get("editorial_pick") else ""))
    if not status_label and is_classic_review(e):
        status_label = "经典回顾"
    status_class = " is-featured" if status_label and not review_required and not pending else ""
    status_text = status_label if pending else (f"{status_label} {e['heat']}" if status_label else str(e["heat"]))
    status_title = "中文标题、摘要和推荐理由待处理" if pending else f"综合评分 {e['heat']} · 热度分：{HEAT_FORMULA}"
    status_icon = "" if pending else ic("flame", 13) + " "
    # Count distinct displayed sources, not multiple entries from one publisher.
    seen_sources = {str(e["items"][0].get("source") or "").strip().casefold()}
    additional_sources = []
    for item in e["items"][1:]:
        source = str(item.get("source") or "").strip()
        if source and source.casefold() not in seen_sources:
            seen_sources.add(source.casefold())
            additional_sources.append(source)
    also = ""
    if additional_sources:
        names = " · ".join(esc(source) for source in additional_sources)
        also = f'<div class="also">另有 <b>{len(additional_sources)} 家信源</b>报道：{names}</div>'
    reason = (f'<details class="why" open><summary>{"收录理由（正文待核验）" if review_required else "为什么值得关注"}</summary>'
              f'<p>{esc(pangu(clean_reason(e["reason"])))}</p></details>') if e.get("reason") and not pending else ""
    summary = f'<p class="sum">{esc(pangu(card_summary(e["zh_summary"], pending)))}</p>'
    if compact and reason:
        value = clean_reason(e["reason"])
        split = reason_break(value)
        short = esc(pangu(value[:split] if split else value))
        more = f'<span class="reason-more">{esc(pangu(value[split:]))}</span>' if split else ""
        hint = "收录理由（正文待核验）" if review_required else "为什么值得关注"
        reason = (f'<details class="why"><summary title="{hint}"><span class="glance">{short}{more}</span>'
                  f'</summary>{summary}</details>')
        summary = ""
    tchips = "".join(
        f'<a class="chip" href="{prefix}topics/{TOPIC_SLUG[t]}.html">{esc(t)}</a>'
        for t in e.get("topics", []) if t in TOPIC_SLUG)
    vtags = "".join(f'<span class="vtag">{esc(v)}</span>' for v in e.get("vendors", []))
    vbox = f'<div class="vendors">{tchips}{vtags}</div>' if (tchips or vtags) else ""
    url = prefix + detail_url(e)
    rank_html = (
        f'<span class="top-rank" aria-label="热点第 {int(top_rank)} 名">TOP {int(top_rank)}</span>'
        if top_rank and not pending else ""
    )
    flags = []
    if compact and review_required:
        flags.append("正文待核验")
    if is_talk_preview(e):
        flags.append("会议预告")
    if is_untranslated(e) and not pending:
        flags.append("英文原文")
    flag_spans = "".join('<span class="vtag">%s</span>' % esc(flag) for flag in flags)
    flag_html = flag_spans
    return f'''<div class="item" data-cat="{esc(e["category"])}" data-topics="{esc("|".join(e.get("topics", [])))}" data-editorial="{str(bool(e.get("editorial_pick")) and not pending).lower()}" data-link="{url}" data-analytics-list="1" data-event-id="{event_id}" data-category="{esc(e["category"])}" data-source="{esc(e["items"][0]["source"])}">
      <h3><a href="{url}">{esc(pangu(e["zh_title"]))}</a></h3>
      {summary}{reason}
      <div class="top card-meta"><span class="card-source"><span class="srcbadge">{src_badge(e["items"][0]["source"])}</span><span class="card-source-name">{esc(src_display(e["items"][0]["source"]))}</span><span class="card-time">{card_time(e)}</span>{flag_html}</span>
      {rank_html}
      <span class="heatnum{status_class}" title="{esc(status_title)}">{status_icon}{esc(status_text)}</span>
      {favorite_button(e)}</div>
      {vbox}{also}
    </div>'''


def render_today_hot(events):
    """Give the leading story a short introduction, with two secondary headlines."""
    ranked = list(events or [])[:3]
    if not ranked:
        return ""
    rows = []
    for rank, event in enumerate(ranked, 1):
        event_id = safe_event_id(event["event_id"])
        lead_class = " is-lead" if rank == 1 else ""
        intro = str(event.get("zh_summary") or "").strip()
        # A short excerpt from existing copy; never invent a separate headline/claim.
        if len(intro) > 140:
            intro = intro[:140].rstrip() + "…"
        intro_html = f'<span class="today-hot-intro">{esc(intro)}</span>' if rank == 1 and intro else ""
        rows.append(f'''<a class="today-hot-row{lead_class}" href="{detail_url(event)}" data-event-id="{event_id}" data-analytics="today_hot" aria-label="TOP {rank}：{esc(event["zh_title"])}，热度 {int(event.get("heat") or 0)}">
    <span class="today-hot-rank" aria-hidden="true">{rank}</span>
    <span class="today-hot-copy"><span class="today-hot-title">{esc(event["zh_title"])}</span>{intro_html}</span>
    <span class="today-hot-heat">{ic("flame",11)} {int(event.get("heat") or 0)}</span>
  </a>''')
    return f'''<section class="today-hot" aria-labelledby="todayHotTitle">
  <div class="today-hot-head"><h2 id="todayHotTitle">今日热榜</h2><a class="today-hot-more" href="hot.html" aria-label="查看完整榜单">完整榜单 →</a></div>
  <div class="today-hot-list">{"".join(rows)}</div>
</section>'''

def title_bigrams(t):
    t = re.sub(r"[^\w一-鿿]+", "", (t or "").lower())
    return {t[i:i+2] for i in range(len(t) - 1)} if len(t) > 1 else {t} if t else set()

def sim(a, b):
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def _event_terms(event, key):
    return {
        str(value).strip().casefold()
        for value in (event.get(key) or [])
        if str(value).strip()
    }


def related_event_score(event, candidate):
    """Return a conservative relevance score, or None when evidence is weak."""
    shared_topics = _event_terms(event, "topics") & _event_terms(candidate, "topics")
    shared_vendors = _event_terms(event, "vendors") & _event_terms(candidate, "vendors")
    title_similarity = sim(
        title_bigrams(event.get("zh_title", "")),
        title_bigrams(candidate.get("zh_title", "")),
    )
    signals = sum((bool(shared_topics), bool(shared_vendors), title_similarity >= 0.14))
    if signals < 2:
        return None
    same_category = event.get("category") == candidate.get("category")
    return (
        signals,
        min(len(shared_topics), 3),
        min(len(shared_vendors), 3),
        title_similarity,
        int(same_category),
        int(candidate.get("importance") or 0),
    )


def select_related_events(event, all_events, limit=3):
    scored = []
    for candidate in all_events:
        if (candidate.get("enrichment_status") == "rejected"
                or is_pending_original(candidate) or suppress_from_lists(candidate)
                or promotion_review_required(candidate)
                or candidate.get("event_id") == event.get("event_id")):
            continue
        score = related_event_score(event, candidate)
        if score is not None:
            scored.append((score, candidate))
    scored.sort(key=lambda pair: pair[0], reverse=True)
    return [candidate for _score, candidate in scored[:limit]]


def article_toc_entries(blocks, minimum=6):
    headings = []
    for block in blocks:
        if block.get("type") != "heading":
            continue
        label = blocks_plain_text([block]).strip()
        if not label:
            continue
        headings.append({
            "id": f"article-section-{len(headings) + 1}",
            "label": label[:120],
            "level": min(4, max(2, int(block.get("level") or 2))),
        })
    return headings if len(headings) >= minimum else []


def render_article_toc(entries):
    if not entries:
        return "", ""
    links = "".join(
        f'<li class="toc-level-{entry["level"]}"><a href="#{entry["id"]}" '
        f'data-toc-link data-toc-target="{entry["id"]}">{esc(entry["label"])}</a></li>'
        for entry in entries
    )
    mobile = (
        '<details class="article-toc-mobile">'
        f'<summary>本文目录 <span>{len(entries)} 节</span></summary>'
        f'<ol>{links}</ol></details>'
    )
    desktop = (
        '<aside class="article-toc-rail" aria-label="本文目录">'
        f'<div class="article-toc-title">本文目录 <span>{len(entries)} 节</span></div>'
        f'<ol>{links}</ol></aside>'
    )
    return mobile, desktop

def human_time(iso):
    dt = datetime.fromisoformat(iso).astimezone(TZ)
    delta = datetime.now(TZ) - dt
    if delta.days >= 1:
        return f"{delta.days} 天前"
    h = delta.seconds // 3600
    return f"{h} 小时前" if h >= 1 else "刚刚"

TTS_AUDIO_PATH_RE = re.compile(
    r"^audio/\d{4}/\d{2}/[a-f0-9]{12}-[a-f0-9]{12,64}\.mp3$"
)


def load_tts_manifest(path=TTS_MANIFEST):
    path = Path(path)
    if not path.exists():
        return {"items": {}}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"items": {}}
    return payload if isinstance(payload, dict) and isinstance(payload.get("items"), dict) else {"items": {}}


def tts_item_for_event(manifest, event_id, site_root=SITE):
    item = manifest.get("items", {}).get(event_id) if isinstance(manifest, dict) else None
    if not isinstance(item, dict) or item.get("status") != "ready":
        return None
    audio_path = str(item.get("audio_path") or "")
    if not TTS_AUDIO_PATH_RE.fullmatch(audio_path) or not (Path(site_root) / audio_path).is_file():
        return None
    return item


def render_tts_ui(item, event_id=""):
    if not isinstance(item, dict) or item.get("status") != "ready":
        return "", "", ""
    audio_path = str(item.get("audio_path") or "")
    if not TTS_AUDIO_PATH_RE.fullmatch(audio_path):
        return "", "", ""
    try:
        duration = max(0, int(round(float(item.get("duration_seconds") or 0))))
    except (TypeError, ValueError):
        duration = 0
    mode = item.get('narration_mode', 'legacy-summary')
    label = {'full': '正文朗读', 'excerpt': '原文选读', 'summary': '摘要朗读'}.get(mode, '摘要朗读')
    button = (
        '<button class="sbtn ghost tts-open" type="button" data-tts-open data-tts-toggle disabled '
        'aria-expanded="false" aria-controls="ttsPlayer" aria-label="朗读" title="朗读">'
        f'{ic("headphones",15)} <span class="sbtn-label" data-tts-open-label>朗读</span></button>'
    )
    player = f'''<section class="tts-player" id="ttsPlayer" data-tts-player data-id="{esc(event_id)}" data-duration="{duration}" hidden aria-label="{label}">
  <audio data-tts-audio preload="none" data-src="../{esc(audio_path)}"></audio>
  <div class="tts-copy"><b>{label}</b><span role="status" data-tts-status>约 {max(1, round(duration / 60))} 分钟</span></div>
  <input autocomplete="off" class="tts-progress" type="range" data-tts-progress min="0" max="{duration}" value="0" step="0.1" aria-label="朗读进度">
  <span class="tts-time" data-tts-time>0:00 / {duration // 60}:{duration % 60:02d}</span>
  <select autocomplete="off" data-tts-rate aria-label="朗读语速" title="朗读语速">
    <option value="1">1×</option><option value="1.2">1.2×</option><option value="1.5">1.5×</option><option value="2">2×</option>
  </select>
</section>'''
    assets = (LISTENING_ASSET, TTS_ASSET)
    scripts = "".join(
        f'<script defer src="../{asset.name}?v={hashlib.sha256(asset.read_bytes()).hexdigest()[:12]}"></script>'
        for asset in assets
    )
    return button, player, scripts


def detail_primary_item(event):
    """Return the event's editorial primary item without inferring it from time."""
    items = event.get("items") or []
    if not items:
        raise ValueError("detail event must contain at least one source item")
    primary_id = event.get("primary_item_id")
    if primary_id:
        for item in items:
            if item.get("id") == primary_id:
                return item
    return items[0]


def render_supplement_sources(event, primary_item):
    """Render non-primary reports, grouped by source and kept individually reachable."""
    supplements = [item for item in (event.get("items") or []) if item is not primary_item]
    if not supplements:
        return ""

    grouped = {}
    for item in supplements:
        grouped.setdefault(item.get("source") or "未知来源", []).append(item)

    def report_row(item, source_name):
        title = str(item.get("title") or "查看报道").strip() or "查看报道"
        published = item.get("published")
        stamp = article_time(item).day if item.get("publication_precision") == "day" else fmt_date(published)
        date = f'<span class="source-report-date">{stamp}</span>' if published else ""
        safe_link = _safe_source_url(item.get("link"))
        if not safe_link:
            return (
                '<div class="source-report source-report-unavailable">'
                f'<span class="source-report-title">{esc(title)}</span>{date}</div>'
            )
        return (
            f'<a class="source-report" href="{esc(safe_link)}" target="_blank" '
            f'rel="noopener noreferrer" data-analytics="outbound" data-source="{esc(source_name)}">'
            f'<span class="source-report-title">{esc(title)} <span aria-hidden="true">↗</span></span>{date}</a>'
        )

    def source_group(source_name, reports):
        rows = "".join(report_row(item, source_name) for item in reports)
        report_count = f'<span>{len(reports)} 篇</span>' if len(reports) > 1 else ""
        return (
            '<div class="source-group">'
            f'<div class="source-group-head"><b>{esc(src_display(source_name))}</b>{report_count}</div>'
            f'{rows}</div>'
        )

    groups = list(grouped.items())
    visible_groups = groups if len(groups) <= 3 else groups[:2]
    hidden_groups = [] if len(groups) <= 3 else groups[2:]
    visible_html = "".join(source_group(name, reports) for name, reports in visible_groups)
    hidden_html = ""
    if hidden_groups:
        remainder = "".join(source_group(name, reports) for name, reports in hidden_groups)
        hidden_html = (
            '<details class="source-more">'
            f'<summary>展开另外 {len(hidden_groups)} 个信源</summary>{remainder}</details>'
        )

    return (
        '<section class="source-section" aria-labelledby="supplementSourcesTitle">'
        '<div class="source-heading">'
        '<h4 id="supplementSourcesTitle">补充来源</h4>'
        f'<span class="source-summary">{len(groups)} 个信源 · {len(supplements)} 篇报道</span>'
        f'</div>{visible_html}{hidden_html}</section>'
    )


def _case_list_section(title, values, class_name=""):
    values = [str(value).strip() for value in (values or []) if str(value).strip()]
    if not values:
        return ""
    items = "".join(f"<li>{esc(value)}</li>" for value in values)
    suffix = f" {class_name}" if class_name else ""
    return f'''<section class="product-case-section{suffix}">
  <h3>{esc(title)}</h3>
  <ul>{items}</ul>
</section>'''


def render_product_case_breakdown(product_case):
    """Render an editorial product-design lens without presenting inference as fact."""
    if not product_case:
        return ""
    observed_at = str(product_case.get("observed_at") or "")[:10]
    sections = "".join([
        _case_list_section("功能模块", product_case.get("modules")),
        _case_list_section("关键交互", product_case.get("interactions")),
        _case_list_section("官方说明", product_case.get("official_facts"), "is-official"),
        _case_list_section("DataHot 解读", product_case.get("datahot_interpretation"), "is-interpretation"),
        _case_list_section("收益与代价", product_case.get("tradeoffs")),
        _case_list_section("可以借鉴", product_case.get("takeaways")),
        _case_list_section("不宜照搬", product_case.get("limitations")),
    ])
    meta = "".join(
        f"<span>{esc(value)}</span>"
        for value in (
            product_case.get("product_type"), product_case.get("task_type"),
            f"核验 {observed_at}" if observed_at else "",
        ) if value
    )
    meta += "".join(
        f'<a href="../cases.html?question={quote(str(question))}">{esc(question)}</a>'
        for question in (product_case.get("design_questions") or [])
        if str(question).strip()
    )
    return f'''<section class="product-case-breakdown" aria-labelledby="productCaseTitle">
  <header class="product-case-head">
    <div class="product-case-kicker"><span>产品设计拆解 · PRODUCT DESIGN CASE</span><a href="../cases.html">查看案例库 →</a></div>
    <h2 id="productCaseTitle">{esc(product_case.get("product") or "产品设计拆解")}</h2>
    <div class="product-case-meta">{meta}</div>
  </header>
  <p class="product-case-problem"><b>要解决的问题</b>{esc(product_case.get("user_problem") or "")}</p>
  <div class="product-case-sections">{sections}
    <p class="product-case-note">“官方说明”仅记录公开材料明确表达的事实；“DataHot 解读”是基于界面与流程的产品判断。</p>
  </div>
</section>'''


AUDIO_RANGE_CSS = """\
:is(.audio-timeline input,.tts-progress){min-width:0;flex:1;height:44px;appearance:none;cursor:pointer;margin:0;padding:0;border:0;background:transparent;--track:linear-gradient(to right,var(--accent) var(--played,0%),var(--rail,#586783) var(--played,0%))}
:is(.audio-timeline input,.tts-progress)::-webkit-slider-runnable-track{height:4px;background:var(--track);border-radius:4px}
:is(.audio-timeline input,.tts-progress)::-moz-range-track{height:4px;background:var(--track);border-radius:4px}
:is(.audio-timeline input,.tts-progress)::-webkit-slider-thumb{appearance:none;width:14px;height:14px;border-radius:50%;background:var(--accent);margin-top:-5px}
:is(.audio-timeline input,.tts-progress)::-moz-range-thumb{width:14px;height:14px;border:0;border-radius:50%;background:var(--accent)}
@media(forced-colors:active){:is(.audio-timeline input,.tts-progress){appearance:auto}}

"""

DETAIL_PAGE_CSS = AUDIO_RANGE_CSS + """\
.article{max-width:1040px;margin:0 auto;padding:36px 20px 60px}
.article-layout{max-width:1000px;margin:0 auto}
.article-content{max-width:840px;margin:0 auto}
.article-layout.has-toc{display:grid;grid-template-columns:minmax(0,840px) 144px;gap:16px;align-items:start}
.article-layout.has-toc .article-content{min-width:0;margin:0}
.article .back{font-size:13px;color:var(--sub);display:inline-block;margin-bottom:18px}
.article h1{max-width:700px;font-size:30px;font-weight:800;line-height:1.38;margin:14px auto 20px}
.article .meta{font-size:12.5px;color:var(--sub);overflow-wrap:anywhere}
.article .meta>span+span,.article .meta>a+span{margin-left:6px}
.article .meta h1{color:var(--ink)}
.article .meta,.article-brief,.tts-player{max-width:700px;margin-left:auto;margin-right:auto}
.meta-source-link{text-decoration:none}
.meta-source-link svg{flex:0 0 auto}
.meta-source-text{display:inline-flex;align-items:center;gap:3px;color:var(--txt3);font-weight:650;max-width:100%}
.meta-content-mode{display:inline-flex;align-items:center;min-height:22px;padding:2px 8px;border-radius:99px;background:var(--soft);color:var(--txt2);font-size:10.5px;font-weight:700}
.article .card{background:var(--card);border:1px solid var(--line);border-radius:var(--radius);padding:18px 22px;margin:18px 0}
.article h4{font-size:14px;font-weight:800;margin-bottom:10px}
.article-brief{border-top:1px solid var(--line);border-bottom:1px solid var(--line);margin-top:18px;margin-bottom:30px}
.article-brief>summary{cursor:pointer;list-style:none;padding:13px 0;font-size:13px;font-weight:750;color:var(--txt2)}
.article-brief>summary::-webkit-details-marker{display:none}
.article-brief>summary::after{content:" ↓";color:var(--sub)}
.article-brief[open]>summary::after{content:" ↑"}
.article-brief-body{padding:0 0 16px;color:var(--txt3)}
.article-brief-body p{font-size:14px;line-height:1.8;margin:0}
.article-brief-body .brief-why{margin-top:9px;color:var(--txt2)}
.content-section{margin:0 0 30px}
.content-heading{max-width:700px;margin:0 auto 22px;display:flex;align-items:baseline;gap:8px;flex-wrap:wrap;border-bottom:1px solid var(--line);padding-bottom:10px}
.content-heading h2{display:flex;align-items:center;gap:7px;font-size:15px;line-height:1.5;margin:0;color:var(--ink)}
.content-origin-badge{font-size:11px;color:var(--sub);font-weight:500}
.article .vendor-row{text-decoration:none}
.related-title{min-width:0;flex:1;line-height:1.55}
.related-meta{flex:0 0 auto;max-width:120px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:var(--sub);font-size:11px}
.article-toc-mobile{display:none;max-width:700px;margin:0 auto 24px;border:1px solid var(--line);border-radius:10px;background:var(--card)}
.article-toc-mobile>summary{display:flex;align-items:center;justify-content:space-between;min-height:46px;padding:0 14px;cursor:pointer;list-style:none;color:var(--ink);font-size:13px;font-weight:750}
.article-toc-mobile>summary::-webkit-details-marker{display:none}
.article-toc-mobile>summary span,.article-toc-title span{color:var(--sub);font-size:10.5px;font-weight:500}
.article-toc-mobile ol,.article-toc-rail ol{list-style:none;margin:0;padding:0}
.article-toc-mobile ol{max-height:50vh;overflow-y:auto;padding:0 14px 12px;border-top:1px solid var(--soft)}
.article-toc-mobile li{margin:0}
.article-toc-mobile a{display:block;padding:8px 0;border-bottom:1px solid var(--soft);color:var(--txt2);font-size:12px;line-height:1.5;text-decoration:none}
.article-toc-mobile li:last-child a{border-bottom:0}
.article-toc-mobile .toc-level-3 a,.article-toc-mobile .toc-level-4 a{padding-left:12px}
.article-toc-rail{position:sticky;top:82px;max-height:calc(100vh - 104px);overflow-y:auto;padding:10px 0 12px 14px;border-left:1px solid var(--line);scrollbar-width:thin}
.article-toc-title{display:flex;justify-content:space-between;gap:6px;margin-bottom:7px;color:var(--ink);font-size:11.5px;font-weight:800}
.article-toc-rail a{display:block;padding:5px 0;color:var(--sub);font-size:10.5px;line-height:1.45;text-decoration:none}
.article-toc-rail .toc-level-3 a,.article-toc-rail .toc-level-4 a{padding-left:9px}
.article-toc-rail a[aria-current="location"]{color:var(--accent);font-weight:750}
[data-article-heading]{scroll-margin-top:88px}
.reading-progress{position:absolute;left:0;right:0;bottom:-1px;height:2px;overflow:hidden;background:transparent}
.reading-progress>span{display:block;width:100%;height:100%;background:var(--accent);transform:scaleX(0);transform-origin:left center;will-change:transform}
.source-section{border-top:1px solid var(--line);margin:26px 0 18px;padding-top:16px}
.source-heading{display:flex;align-items:baseline;gap:10px;flex-wrap:wrap;margin-bottom:4px}
.source-heading h4{margin:0}
.source-summary{font-size:11.5px;color:var(--sub)}
.source-group{padding:10px 0;border-bottom:1px solid var(--soft)}
.source-group-head{display:flex;align-items:center;gap:8px;font-size:12px;color:var(--txt3);margin-bottom:2px}
.source-group-head b{font-weight:700}
.source-group-head span{font-size:10.5px;color:var(--sub)}
.source-report{display:grid;grid-template-columns:minmax(0,1fr) auto;align-items:baseline;gap:14px;padding:4px 0;color:var(--ink);text-decoration:none;font-size:13px;line-height:1.55}
.source-report-title{min-width:0;overflow-wrap:anywhere}
.source-report-date{font-size:11px;color:var(--sub);font-variant-numeric:tabular-nums;white-space:nowrap}
.source-more{padding-top:8px}
.source-more>summary{width:max-content;max-width:100%;font-size:12px;color:var(--accent);cursor:pointer;list-style:none;padding:4px 0}
.source-more>summary::-webkit-details-marker{display:none}
.source-more>summary::after{content:" ↓"}
.source-more[open]>summary::after{content:" ↑"}
.content-feedback{max-width:700px;margin:28px auto 22px;padding:18px 0;border-top:1px solid var(--line);border-bottom:1px solid var(--line)}
.content-feedback-main{display:flex;align-items:center;justify-content:space-between;gap:18px}
.content-feedback h2{font-size:14px;line-height:1.5;margin:0 0 3px;color:var(--ink)}
.content-feedback p{font-size:11.5px;line-height:1.5;margin:0;color:var(--sub)}
.content-feedback-actions{display:flex;gap:8px;flex:0 0 auto}
.content-feedback button{min-height:38px;border:1px solid var(--line);border-radius:99px;background:var(--card);color:var(--txt2);font-size:12px;font-weight:700;padding:7px 14px;cursor:pointer}
.content-feedback button.on{border-color:var(--accent);background:var(--accent-soft);color:var(--accent)}
.content-feedback-reasons{display:flex;align-items:center;gap:7px;flex-wrap:wrap;margin-top:12px}
.content-feedback-reasons[hidden]{display:none}
.content-feedback-reasons span{font-size:11px;color:var(--sub)}
.content-feedback-reasons button{min-height:32px;font-size:11px;font-weight:600;padding:5px 10px}
@media(max-width:600px){.content-feedback-main{align-items:flex-start;flex-direction:column;gap:12px}.content-feedback-actions{width:100%}.content-feedback-actions button{flex:1}}
@media(max-width:600px){.source-report{grid-template-columns:1fr;gap:0}.source-report-date{margin-top:1px}}
.fulltext>:not(.cb-figure):not(.cb-table-shell){max-width:700px;margin-left:auto;margin-right:auto}
.fulltext .cb-heading{font-size:19px;line-height:1.55;margin-top:32px;margin-bottom:12px;color:var(--ink)}
.fulltext p{margin-top:0;margin-bottom:18px}
.fulltext strong{font-weight:750;color:var(--ink)}
.fulltext em{font-style:italic}
.fulltext a{color:var(--blue);text-decoration:underline;text-underline-offset:2px;overflow-wrap:anywhere}
.fulltext ul,.fulltext ol{padding-left:26px;margin-top:10px;margin-bottom:22px}
.fulltext li{margin:6px 0;padding-left:2px}
.fulltext blockquote{margin-top:20px;margin-bottom:20px;padding:12px 18px;border-left:4px solid var(--accent);background:var(--soft);border-radius:0 8px 8px 0;color:var(--txt2)}
.fulltext code{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:.9em;background:var(--soft);border:1px solid var(--line);border-radius:5px;padding:1px 5px}
.fulltext pre{overflow:auto;background:#171a20;color:#e8ebf0;border-radius:10px;padding:14px 16px;margin:16px 0;line-height:1.65}
.fulltext pre code{background:none;border:none;padding:0;color:inherit}
.cb-table-shell{position:relative;margin:16px 0}
.cb-table{overflow-x:auto;overscroll-behavior-inline:contain;-webkit-overflow-scrolling:touch;margin:0;border:1px solid var(--line);border-radius:9px}
.cb-table:focus-visible{outline:2px solid var(--blue);outline-offset:2px}
.cb-table table{border-collapse:collapse;width:100%;min-width:480px;font-size:13px}
.cb-table th,.cb-table td{padding:9px 12px;border-bottom:1px solid var(--line);border-right:1px solid var(--line);text-align:left;vertical-align:top}
.cb-table th{background:var(--soft);color:var(--ink);font-weight:700}
.cb-table tr:last-child td{border-bottom:none}
.cb-table th:first-child,.cb-table td:first-child{position:sticky;left:0;z-index:1;background:var(--card);box-shadow:1px 0 0 var(--line)}
.cb-table th:first-child{z-index:2;background:var(--soft)}
.table-scroll-hint{display:none;position:absolute;right:8px;bottom:8px;z-index:3;padding:4px 8px;border-radius:99px;background:rgba(26,29,35,.88);color:#fff;font-size:10.5px;font-weight:700;pointer-events:none;box-shadow:0 3px 12px rgba(0,0,0,.16)}
.cb-table-shell.is-overflowing:not(.has-scrolled) .table-scroll-hint{display:block}
.cb-table-shell.is-overflowing:not(.at-end)::after{content:"";position:absolute;top:1px;right:1px;bottom:1px;width:24px;border-radius:0 8px 8px 0;background:linear-gradient(90deg,transparent,var(--card));pointer-events:none}
.cb-figure{margin:20px 0;background:var(--soft);border:1px solid var(--line);border-radius:12px;overflow:hidden}
.cb-media-link{display:block;background:#f5f7fa;text-decoration:none}
.cb-figure img{display:block;width:100%;height:auto;max-height:72vh;object-fit:contain;margin:0 auto}
@media(max-width:600px){.cb-figure{margin:16px -8px;border-radius:9px}.cb-table-shell{max-width:100%;margin-left:0;margin-right:0}}
@media (prefers-color-scheme: dark){.cb-media-link{background:#171a20}}
.tone-accent{color:var(--accent);font-weight:650}.tone-warning{color:var(--amber);font-weight:650}
.tone-positive{color:var(--green);font-weight:650}.tone-info{color:var(--blue);font-weight:650}.tone-emphasis{color:var(--ink);font-weight:650}
.cta{display:inline-block;background:var(--accent);color:#fff;font-size:14px;font-weight:700;border-radius:10px;padding:11px 26px;margin:6px 0 4px}
.fulltext h5.fh{font-size:15px;font-weight:800;color:var(--ink);margin:20px 0 8px;padding-left:10px;border-left:3px solid var(--accent)}
.fulltext p.fwarn{font-size:12.5px;color:var(--amber);background:var(--accent-soft);border-radius:8px;padding:8px 12px}
.fulltext p,.fulltext li{font-size:16px;line-height:1.86;color:var(--txt3);overflow-wrap:anywhere}
.tts-player{display:grid;grid-template-columns:auto minmax(100px,1fr) auto auto;align-items:center;gap:0 14px;background:var(--card);border:1px solid var(--line);border-radius:14px;padding:8px 14px;margin:2px auto 18px}
.tts-player[hidden]{display:none}
.tts-open:disabled{visibility:hidden}
.tts-copy{display:flex;flex-direction:column;line-height:1.5;font-size:13px;color:var(--ink)}
.tts-copy span{font-size:11px;color:var(--sub)}
.tts-time{font-size:12px;color:var(--sub);font-variant-numeric:tabular-nums;white-space:nowrap}
.tts-player select{appearance:none;cursor:pointer;text-align:center;text-align-last:center;background:none;color:var(--accent);border:0;width:48px;height:44px;padding:0;font-family:inherit;font-size:16px;font-weight:600}
.tts-progress{width:100%;--rail:var(--line)}
@media(max-width:600px){
  .tts-player{grid-template-columns:1fr auto auto;padding:4px 12px;gap:0 10px}
  .tts-progress{grid-column:1/-1;grid-row:2}
}
@media(prefers-reduced-motion:reduce){.tts-player *{scroll-behavior:auto!important;transition:none!important}}
@media(hover:hover) and (pointer:fine){
  .article .back:hover,.meta-source-link:hover :is(h1,.meta-source-text),.source-report:hover .source-report-title,.article-toc-mobile a:hover,.article-toc-rail a:hover{color:var(--accent)}
  .cta:hover{opacity:.9}
}
.content-footer{max-width:700px;display:flex;align-items:center;justify-content:flex-end;gap:12px;border-top:1px dashed var(--line);padding-top:10px;margin:20px auto 0}
.disclaimer{flex:1;font-size:12px;color:var(--sub)}
.article-review-note{margin:18px 0;padding:12px 16px;border:1px solid var(--line);border-left:3px solid var(--accent);border-radius:10px;font-size:13px;color:var(--txt2)}
.article-review-note p{margin:5px 0;line-height:1.7}
.meta-source-link:focus-visible,.article-toc-mobile summary:focus-visible,.article-toc-mobile a:focus-visible,.article-toc-rail a:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
@media(max-width:1199px){.article-layout.has-toc{display:block}.article-layout.has-toc .article-content{margin:0 auto}.article-toc-rail{display:none}.article-toc-mobile{display:block}}
@media(max-width:600px){.article{padding-left:16px;padding-right:16px}.article h1{font-size:24px;line-height:1.45}.fulltext>:not(.cb-figure):not(.cb-table-shell){max-width:none}.fulltext p,.fulltext li{font-size:16px;line-height:1.82}.content-footer{align-items:flex-start;flex-direction:column;gap:4px}.related-meta{max-width:88px}}
"""

SHARE_CSS = """
.topbar{display:flex;align-items:center;justify-content:space-between;gap:12px;min-width:0;margin-bottom:14px}
.topbar .back{flex:0 0 auto;white-space:nowrap}
.sharebtns{display:flex;justify-content:flex-end;gap:8px;min-width:0;max-width:100%;margin-left:auto}
.sharebtns .sbtn{min-width:76px}
.sbtn{display:inline-flex;align-items:center;justify-content:center;gap:4px;flex:0 0 auto;min-height:44px;white-space:nowrap;line-height:1.2;border:none;background:var(--accent);color:#fff;border-radius:99px;padding:7px 14px;font-size:12.5px;font-weight:600;cursor:pointer}
.sbtn svg{flex:0 0 auto}
.sbtn.ghost{background:var(--card);color:var(--ink);border:1px solid var(--line)}
.sbtn:active{transform:scale(.95)}
.topbar.detail-context{position:sticky;top:0;z-index:55;margin:-36px -20px 16px;padding:calc(10px + env(safe-area-inset-top)) 20px 10px;background:var(--header-bg);backdrop-filter:blur(10px);border-bottom:1px solid var(--line)}
.topbar.detail-context .back{display:inline-flex;align-items:center;justify-content:center;align-self:center;min-width:88px;min-height:44px;margin-bottom:0;padding:0 14px;border-radius:99px;font-size:14px;font-weight:650;color:var(--ink);text-decoration:none}
.topbar.detail-context .back{gap:5px}
.topbar.detail-context .back:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
@media(max-width:600px){
.article{padding:20px 14px 48px}
.topbar{align-items:center;flex-direction:row;gap:8px}
.topbar.detail-context{margin:-20px -14px 14px;padding:calc(10px + env(safe-area-inset-top)) 14px 10px}
.topbar.detail-context .back{align-self:center}
.sharebtns{width:auto;gap:4px;overflow:visible;padding-bottom:0}
.sharebtns .sbtn{width:56px;min-width:56px;height:44px;padding:0 6px;font-size:12px}
.sharebtns .sbtn-label{display:inline}
}
@media(max-width:359px){
.topbar.detail-context .back{width:44px;min-width:44px;padding:0}
.topbar.detail-context .back-label{display:none}
}
.sh-mask{position:fixed;inset:0;background:rgba(0,0,0,.45);opacity:0;pointer-events:none;transition:.25s;z-index:80}
.sh-mask.show{opacity:1;pointer-events:auto}
.sh-sheet{position:fixed;left:0;right:0;bottom:0;z-index:90;transform:translateY(110%);transition:transform .3s cubic-bezier(.32,.72,.35,1);padding:0 10px calc(10px + env(safe-area-inset-bottom))}
.sh-sheet.show{transform:translateY(0)}
.sh-panel{max-width:430px;margin:0 auto}
.sh-group{background:var(--card);border-radius:16px;overflow:hidden;margin-bottom:8px}
.sh-title{font-size:12px;color:var(--sub);text-align:center;padding:12px;border-bottom:.5px solid var(--line)}
.sh-opt{display:flex;align-items:center;justify-content:center;gap:8px;padding:15px;font-size:16px;font-weight:500;border:none;border-bottom:.5px solid var(--line);cursor:pointer;background:none;width:100%;color:var(--ink)}
.sh-opt:last-child{border-bottom:none}
.sh-opt:active{background:var(--hover)}
.sh-cancel{background:var(--card);border-radius:16px;padding:15px;text-align:center;font-size:16px;font-weight:600;color:var(--blue);cursor:pointer;width:100%;border:none}
.sh-poster-modal{position:fixed;inset:0;z-index:95;background:rgba(15,17,20,.92);display:none;flex-direction:column;align-items:center;justify-content:center;padding:20px}
.sh-poster-modal.show{display:flex}
.sh-poster-wrap{width:min(340px,86vw);border-radius:18px;overflow:hidden;box-shadow:0 20px 60px rgba(0,0,0,.5)}
.sh-poster-wrap img{width:100%;display:block}
.sh-poster-actions{margin-top:18px;display:flex;gap:10px}
.sh-save,.sh-close{display:inline-flex;align-items:center;justify-content:center;min-height:44px;border:none;border-radius:99px;padding:11px 22px;font-size:14px;font-weight:600;cursor:pointer;text-decoration:none}
.sbtn:focus-visible,.sh-opt:focus-visible,.sh-cancel:focus-visible,.sh-save:focus-visible,.sh-close:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
.sh-save{background:var(--accent);color:#fff}
.sh-close{background:rgba(255,255,255,.15);color:#fff}
.sh-poster-tip{margin-top:10px;font-size:11px;color:#8b919b}
.sh-toast{position:fixed;top:18%;left:50%;transform:translateX(-50%);background:rgba(26,29,35,.92);color:#fff;font-size:13px;padding:10px 20px;border-radius:99px;opacity:0;transition:.25s;z-index:99;pointer-events:none}
.sh-toast.show{opacity:1}
"""


def render_detail(e, all_events, css, tts_item=None, product_case=None, site_root=None, detail_css_url=None):
    event_id = safe_event_id(e["event_id"])
    pending = is_pending_original(e)
    tts_button, tts_player, tts_script = render_tts_ui(None if pending else tts_item, event_id)
    related = select_related_events(e, all_events)
    rel_html = "".join(
        f'<a class="vendor-row" href="../{detail_url(x)}">'
        f'<span class="n">›</span><span class="related-title">{esc(x["zh_title"])}</span>'
        f'<span class="related-meta">{esc(x.get("category_label") or x.get("category") or "同主题")}</span></a>'
        for x in related
    )
    related_html = (
        f'<section class="card related-events" aria-labelledby="relatedEventsTitle">'
        f'<h4 id="relatedEventsTitle">{ic("list")} 相关事件</h4>{rel_html}</section>'
        if rel_html else ""
    )
    case_breakdown_html = render_product_case_breakdown(product_case)
    detail_back_href = "../cases.html" if product_case else "../index.html"
    detail_back_label = "返回案例" if product_case else "返回"
    primary_item = detail_primary_item(e)
    supplement_sources = render_supplement_sources(e, primary_item)
    tchips = "".join(
        f'<a class="chip" href="../topics/{TOPIC_SLUG[t]}.html">{esc(t)}</a>'
        for t in e.get("topics", []) if t in TOPIC_SLUG)
    vtags = tchips + "".join(f'<span class="vtag">{esc(v)}</span>' for v in e.get("vendors", []))
    desc = esc(e["zh_summary"][:150])
    main_url = _safe_source_url(primary_item.get("link"))
    main_link = esc(main_url)
    main_src_name = primary_item["source"]
    main_src = esc(main_src_name)
    feedback_context = esc(json.dumps({
        "topics": list(e.get("topics") or [])[:8],
        "vendors": list(e.get("vendors") or [])[:8],
        "source": main_src_name,
    }, ensure_ascii=False, separators=(",", ":")))
    feedback_html = f'''<section class="content-feedback" data-content-feedback data-event-id="{event_id}" data-feedback-context="{feedback_context}" aria-labelledby="contentFeedbackTitle">
  <div class="content-feedback-main">
    <div><h2 id="contentFeedbackTitle">这篇内容对你有用吗？</h2><p data-feedback-status aria-live="polite">反馈只用于改善内容筛选，不等同于收藏</p></div>
    <div class="content-feedback-actions">
      <button type="button" data-feedback-value="useful" aria-pressed="false">有用</button>
      <button type="button" data-feedback-value="not_useful" aria-pressed="false">没用</button>
    </div>
  </div>
  <div class="content-feedback-reasons" data-feedback-reasons="useful" hidden aria-label="有用的原因">
    <span>可选原因</span><button type="button" data-feedback-reason="solid">内容扎实</button><button type="button" data-feedback-reason="relevant">贴合工作</button><button type="button" data-feedback-reason="novel">提供新观点</button><button type="button" data-feedback-reason="source_discovery">发现好信源</button>
  </div>
  <div class="content-feedback-reasons" data-feedback-reasons="not_useful" hidden aria-label="没用的原因">
    <span>可选原因</span><button type="button" data-feedback-reason="irrelevant">不相关</button><button type="button" data-feedback-reason="shallow">太浅</button><button type="button" data-feedback-reason="marketing">营销软文</button><button type="button" data-feedback-reason="duplicate">内容重复</button><button type="button" data-feedback-reason="body_quality">正文质量差</button>
  </div>
</section>'''
    article_stamp = article_time(e)
    display_time = article_stamp.full
    modified = e.get("source_modified")
    source_update = f'<span>原站修订 {esc(modified)}</span>' if modified else ""
    if article_stamp.title == "原文日期":
        display_time = display_time.replace("原文 ", "发布于 ", 1)
    # One keyboard stop for both the headline and its publisher. Metadata
    # such as dates and translation state stays outside the outbound link.
    headline = f'<h1>{esc(e["zh_title"])}</h1>'
    publisher = esc(src_display(main_src_name))
    main_source_meta = (
        f'<a class="meta-source-link" href="{main_link}" target="_blank" '
        f'rel="noopener noreferrer" data-analytics="outbound" data-source="{main_src}" '
        f'aria-label="{esc(e["zh_title"])} · {publisher}原文（新窗口）">'
        f'{headline}<span class="meta-source-text">{publisher}{ic("arrow", 12)}</span></a>'
        if main_url else
        f'{headline}<span class="meta-source-text">{publisher}</span>'
    )
    # blocks-v1 先经本地白名单清洗再渲染；异常或旧数据安全降级到 full_zh。
    safe_blocks, _display_quality = trim_article_blocks(
        sanitize_blocks(e.get("content_blocks", []), main_url)
    )
    if (
        len(safe_blocks) >= 2 and safe_blocks[0].get("type") == "figure"
        and not (safe_blocks[0].get("alt") or safe_blocks[0].get("caption"))
        and safe_blocks[1].get("type") == "heading"
    ):
        safe_blocks = safe_blocks[1:]
    if safe_blocks and safe_blocks[0].get("type") == "heading":
        import difflib as _dl
        leading = blocks_plain_text([safe_blocks[0]]).strip()
        known_titles = [e.get("zh_title", ""), primary_item.get("title", "")]
        if leading and max(
            (_dl.SequenceMatcher(None, leading.casefold(), title.casefold()).ratio() for title in known_titles if title),
            default=0,
        ) >= 0.72:
            safe_blocks = safe_blocks[1:]
    render_media = os.getenv("MEDIA_BLOCKS_ENABLED", "true").strip().lower() not in {"0", "false", "no", "off"}
    toc_entries = article_toc_entries(safe_blocks)
    heading_ids = [entry["id"] for entry in toc_entries]
    full_paras = (
        render_blocks_html(safe_blocks, render_media=render_media, heading_ids=heading_ids, site_root=site_root)
        if safe_blocks else ""
    )
    if not full_paras:
        paras_all = [pp.strip() for pp in re.split(r"\n\s*\n", e.get("full_zh", "")) if pp.strip()]
        if paras_all and paras_all[0].startswith("## "):
            import difflib as _dl
            if _dl.SequenceMatcher(None, paras_all[0][3:], e["zh_title"]).ratio() > 0.6:
                paras_all = paras_all[1:]
        legacy_labels = [para[3:].strip() for para in paras_all if para.startswith("## ") and para[3:].strip()]
        if len(legacy_labels) >= 6:
            toc_entries = [
                {"id": f"article-section-{index}", "label": label[:120], "level": 3}
                for index, label in enumerate(legacy_labels, 1)
            ]
        legacy_heading_index = 0
        for para in paras_all:
            if para.startswith("## "):
                navigation_attrs = ""
                if toc_entries:
                    navigation_attrs = (
                        f' id="{toc_entries[legacy_heading_index]["id"]}" data-article-heading'
                    )
                    legacy_heading_index += 1
                full_paras += f'<h5 class="fh"{navigation_attrs}>{esc(para[3:])}</h5>'
            elif para.startswith("【"):
                full_paras += f'<p class="fwarn">{esc(para)}</p>'
            else:
                full_paras += "".join(f"<p>{esc(x)}</p>" for x in para.split("\n") if x.strip())
    content_mode = e.get("content_mode") or "legacy_ai"
    if content_mode == "editorial_excerpt":
        content_title = "阅读提示"
        content_badge = "编辑导读"
        content_note = "编辑导读仅涵盖部分内容，完整论述、代码与图表见原文。"
        meta_mode_label = "编辑导读"
    elif content_mode == "translated":
        content_title = "译文"
        content_badge = ""
        content_note = ""
        meta_mode_label = "AI 逐段翻译"
    elif content_mode == "original" and e.get("source_language") == "zh":
        content_title = "原文"
        content_badge = ""
        content_note = "正文来自 RSS 或原网页；DataHot 仅做安全清洗和版式整理，未使用 AI 改写"
        meta_mode_label = "原文"
    elif content_mode == "original":
        content_title = "原文"
        content_badge = ""
        content_note = "当前直接显示英文原文，未进行 AI 摘写或重组"
        meta_mode_label = "英文原文"
    elif content_mode == "ai_fallback":
        content_title = "内容摘要"
        content_badge = "原文不可用 · 降级展示"
        content_note = "未获得可用全文，当前为降级内容，仅供定位原始信源"
        meta_mode_label = "内容摘要"
    else:
        content_title = "历史编译稿"
        content_badge = "旧版 AI 基于原文编译"
        content_note = "这是改版前生成的历史 AI 编译内容，后续将由原文或忠实译文替换"
        meta_mode_label = "历史编译稿"
    jump_label = "跳到正文" if content_mode in ("original", "translated") else f"跳到{content_title}"
    toc_mobile_html, toc_rail_html = render_article_toc(toc_entries)
    progress_html = (
        '<span class="reading-progress" aria-hidden="true"><span data-reading-progress></span></span>'
        if toc_entries else ""
    )
    full_block = ""
    if full_paras:
        heading = (
            f'<div class="content-heading"><h2>{ic("file")} {content_title}</h2>'
            f'<span class="content-origin-badge">{content_badge}</span></div>'
            if content_badge else ""
        )
        footer_html = (
            f'<div class="content-footer"><div class="disclaimer">{content_note}</div></div>'
            if content_note else ""
        )
        full_block = f'''<section class="content-section" id="articleBodyTitle" tabindex="-1" aria-label="正文 · {meta_mode_label}">
  {heading}
  <div class="fulltext">{full_paras}</div>
  {footer_html}
</section>'''
    body_gap = reader_body_gap(e)
    review_required = bool(body_gap) and not pending
    review_note = (
        '<aside class="article-review-note" aria-label="正文状态">'
        f'<strong>正文待核验</strong><p>{esc(body_gap)}'
        '已有原文或译文仍保留。</p>'
        '</aside>'
        if body_gap else ''
    )
    preview_note = (
        '<aside class="article-review-note" aria-label="内容类型">'
        '<strong>会议预告</strong><p>原文是会前发布的预告，不是会后实录。正文保留大会介绍、提纲和原文里的票务信息；活动是否已举行，以主办方信息为准。</p>'
        '</aside>'
        if is_talk_preview(e) else ''
    )
    pending_note = (
        '<aside class="article-review-note article-pending-note" aria-label="AI 处理状态">'
        '<strong>原文待处理</strong><p>中文标题、摘要和推荐理由仍待 AI 处理；'
        '当前保留来源标题、摘要和可用原文。</p>'
        '</aside>'
        if pending else ''
    )
    brief_reason = "" if pending else clean_reason(e.get("reason", ""))
    brief_reason_label = "原收录理由（待核验）：" if review_required else "为什么值得关注："
    brief_open = " open" if is_untranslated(e) and e.get("zh_summary") else ""
    brief_html = f'''<details class="article-brief"{brief_open}>
  <summary>{"来源摘要" if pending else "DataHot 速览"}</summary>
  <div class="article-brief-body"><p>{esc(e["zh_summary"])}</p>
  {f'<p class="brief-why"><b>{brief_reason_label}</b>{esc(brief_reason)}</p>' if brief_reason else ''}</div>
</details>'''
    if pending and not e.get("zh_summary"):
        brief_html = ""
    topic_html = (
        f'<div class="vendors article-tags" aria-label="文章主题">{vtags}</div>'
        if vtags else ""
    )
    page_url = f"{SITE_BASE}/e/{event_id}.html"
    social_image = social_image_for_event(e, SITE_BASE)
    if social_image:
        social_image_meta = (
            f'<meta property="og:image" content="{esc(social_image["url"])}">\n'
            f'<meta property="og:image:alt" content="{esc(social_image["alt"])}">\n'
            f'<meta name="twitter:card" content="summary_large_image">\n'
            f'<meta name="twitter:image" content="{esc(social_image["url"])}">\n'
            f'<meta name="twitter:image:alt" content="{esc(social_image["alt"])}">'
        )
    else:
        social_image_meta = '<meta name="twitter:card" content="summary">'
    jsonld_payload = {
        "@context": "https://schema.org", "@type": "NewsArticle",
        "headline": e["zh_title"], "description": e["zh_summary"][:150],
        "datePublished": e.get("published"), "inLanguage": "zh-CN",
        "publisher": {"@type": "Organization", "name": "DataHot"},
    }
    if not e.get("published"):
        jsonld_payload.pop("datePublished")
    elif e.get("publication_precision") == "day":
        jsonld_payload["datePublished"] = article_stamp.day
    if modified:
        jsonld_payload["dateModified"] = modified
    if pending:
        if e.get("source_language"):
            jsonld_payload["inLanguage"] = e["source_language"]
        else:
            jsonld_payload.pop("inLanguage")
    if main_url:
        jsonld_payload["isBasedOn"] = main_url
    if social_image:
        jsonld_payload["image"] = social_image["url"]
    jsonld = json_for_html(jsonld_payload)
    if detail_css_url:
        detail_style = f'<link rel="stylesheet" href="{esc(detail_css_url)}">'
    else:
        detail_style = (
            f'<style>{css}\n{SHARED_CSS}\n'
            f'{CASE_DETAIL_CSS if product_case else ""}\n{DETAIL_PAGE_CSS}</style>'
        )
    page = f'''<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0, viewport-fit=cover">
<title>{esc(e["zh_title"])} · DataHot</title>
<meta name="description" content="{desc}">
<link rel="canonical" href="{page_url}">
<meta property="og:title" content="{esc(e["zh_title"])}">
<meta property="og:description" content="{desc}">
<meta property="og:type" content="article">
<meta property="og:url" content="{page_url}">
<meta property="og:site_name" content="DataHot · 数据领域 AI 热榜">
{social_image_meta}
<link rel="icon" href="../favicon.ico" sizes="any">
<link rel="icon" type="image/png" sizes="32x32" href="../icons/favicon-32.png">
<link rel="apple-touch-icon" href="../icons/apple-touch-icon.png">
<meta name="theme-color" content="#1a1d23">
{feed_discovery()}
{tts_script}
<script defer src="../detail.js?v={hashlib.sha256(DETAIL_ASSET.read_bytes()).hexdigest()[:12]}"></script>
{analytics_head("../")}
{favorites_head("../")}
<script defer src="../content-feedback.js"></script>
<script defer src="../reading-profile.js?v={hashlib.sha256(READING_ASSET.read_bytes()).hexdigest()[:12]}"></script>
<script type="application/ld+json">{jsonld}</script>
{detail_style}</head><body class="has-sb mobile-detail" data-page="detail" data-event-id="{event_id}" data-category="{esc(e["category"])}" data-source="{main_src}">
{sidebar("cases" if product_case else "home", prefix="../")}
<header class="detail-brand-header"><div class="wrap nav">
  <div class="logo"><a href="../audio.html">Data<em>Hot</em></a></div>
</div></header>
<div class="article">
  <div class="topbar detail-context">
    <a class="back" href="{detail_back_href}" data-smart-back aria-label="{detail_back_label}"><span aria-hidden="true">←</span><span class="back-label">{detail_back_label}</span></a>
    <span class="sharebtns">
      {favorite_button(e, class_name="sbtn ghost favbtn", label="收藏")}
{("      " + tts_button) if tts_button else ""}
      <button class="sbtn ghost" type="button" data-share-action="poster" data-poster-qr-src="../qr/{event_id}.png" title="海报" aria-label="海报">{ic("image",15)}<span class="sbtn-label">海报</span></button>
      <button class="sbtn" type="button" data-share-action="open" title="分享" aria-label="分享">{ic("share",15)}<span class="sbtn-label">分享</span></button>
    </span>
    {progress_html}
  </div>
  <div class="article-layout{' has-toc' if toc_entries else ''}">
  <main class="article-content">
  <div class="meta">
    {main_source_meta}
    <span class="meta-content-mode">{esc(meta_mode_label)}</span>
    {'<span class="editorial-pick">编辑精选</span>' if e.get("editorial_pick") and not pending else ''}
    <span title="{article_stamp.title}">{esc(display_time)}</span>
    {source_update}
    {f'<span style="color:var(--sub);font-size:11px" title="加入编辑精选的时间">精选于 {fmt_date(e.get("curated_at"))}</span>' if e.get("editorial_pick") and e.get("curated_at") and not pending else (f'<span style="color:var(--sub);font-size:11px" title="DataHot 收录此内容的时间">收录于 {md(e.get("first_seen"))}</span>' if e.get("published") and e.get("first_seen") and e["published"][:10] != e["first_seen"][:10] else "")}
  </div>
  {pending_note}
  {preview_note}
  {review_note}
{("  " + tts_player) if tts_player else ""}
  {f'<a class="jump-to-body" href="#articleBodyTitle">{jump_label} <span aria-hidden="true">↓</span></a>' if full_paras else ''}
  {case_breakdown_html}
  {brief_html}
  {toc_mobile_html}
  {full_block}
  {reader_brief.related_practice(e)}
  <p class="reading-local-note">阅读记录仅保存在当前浏览器，用于「为你」推荐。<a href="../for-me.html#reading-settings">管理阅读记录</a></p>
  {topic_html}
{supplement_sources}
  {feedback_html}
  {related_html}
  </main>
  {toc_rail_html}
  </div>
</div>
{site_footer("../")}
{tabbar("cases" if product_case else "home", "../")}
</body></html>'''
    share = share_ui(e, page_url)
    # The share component also styles the article topbar. These rules must
    # precede first paint, including when the document arrives in chunks.
    share_styles = re.findall(r"<style>.*?</style>", share, flags=re.S)
    share = re.sub(r"<style>.*?</style>", "", share, flags=re.S)
    if not detail_css_url:
        page = page.replace("</head>", "".join(share_styles) + "</head>", 1)
    return finalize_html_security(page.replace("</body></html>", share + "</body></html>"))

def share_ui(e, page_url):
    """详情页分享组件：Action Sheet（复制链接/海报/系统分享）+ Canvas 海报生成。普通字符串，非 f-string"""
    pending = is_pending_original(e)
    ev_json = json_for_html({
        "title": e["zh_title"], "summary": e.get("zh_summary", ""),
        "reason": "" if pending else e.get("reason", ""), "topic": (e.get("topics") or [""])[0],
        "heat": None if pending else e["heat"], "source": src_display(detail_primary_item(e)["source"]),
        "status": "原文待处理" if pending else "",
        "date": (e.get("published") or e.get("first_seen") or "")[:10], "url": page_url,
        "qr": f'../qr/{safe_event_id(e["event_id"])}.png',
    })
    return """
<div class="sh-mask" id="shMask" data-share-action="close"></div>
<div class="sh-sheet" id="shSheet"><div class="sh-panel">
  <div class="sh-group">
    <div class="sh-title">分享这条资讯</div>
    <button class="sh-opt" type="button" data-share-action="copy"><svg width="17" height="17" style="vertical-align:-3px" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M10 14a5 5 0 0 0 7 0l3-3a5 5 0 0 0-7-7l-1.7 1.7"/><path d="M14 10a5 5 0 0 0-7 0l-3 3a5 5 0 0 0 7 7l1.7-1.7"/></svg> 复制链接</button>
    <button class="sh-opt" type="button" data-share-action="native"><svg width="17" height="17" style="vertical-align:-3px" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3v12M7 8l5-5 5 5"/><path d="M5 13v6a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2v-6"/></svg> 系统分享…</button>
  </div>
  <button class="sh-cancel" type="button" data-share-action="close">取消</button>
</div></div>
<div class="sh-poster-modal" id="shPoster">
  <div class="sh-poster-wrap"><img id="shPosterImg" alt="分享海报"></div>
  <div class="sh-poster-actions">
    <a class="sh-save" id="shSave" href="#" data-share-action="save">保存图片</a>
    <button class="sh-close" type="button" data-share-action="close">关闭</button>
  </div>
  <div class="sh-poster-tip">iOS 也可以长按图片保存</div>
</div>
<div class="sh-toast" id="shToast"></div>
<style>__SHARE_CSS__</style>
<script>
if(window.CanvasRenderingContext2D&&!CanvasRenderingContext2D.prototype.roundRect){
  CanvasRenderingContext2D.prototype.roundRect=function(x,y,w,h,r){this.rect(x,y,w,h);return this;};
}
var SH_EV = __EV_JSON__;
function shClose(){
  document.getElementById('shMask').classList.remove('show');
  document.getElementById('shSheet').classList.remove('show');
  document.getElementById('shPoster').classList.remove('show');
}
function openSheet(){
  document.getElementById('shMask').classList.add('show');
  document.getElementById('shSheet').classList.add('show');
}
function shToast(t){
  var el=document.getElementById('shToast'); el.textContent=t; el.classList.add('show');
  setTimeout(function(){el.classList.remove('show')},1600);
}
function shCopy(){
  shClose();
  function fallbackCopy(text){
    var i=document.createElement('input');i.value=text;i.setAttribute('readonly','');document.body.appendChild(i);i.select();
    var ok=false;try{ok=document.execCommand('copy');}catch(e){ok=false}i.remove();return ok;
  }
  var copied=navigator.clipboard&&navigator.clipboard.writeText
    ?navigator.clipboard.writeText(SH_EV.url).then(function(){return true},function(){return fallbackCopy(SH_EV.url)})
    :Promise.resolve(fallbackCopy(SH_EV.url));
  copied.then(function(ok){shToast(ok?'链接已复制，去粘贴吧':'复制失败，请手动复制链接');});
}
function shSaveClick(ev){
  ev.preventDefault();
  if(!posterURL){return;}
  var blob=dataToBlob(posterURL);
  // iOS 相册直存：Web Share API 文件分享 → 原生面板选「存储图像」
  try{
    var file=new File([blob],'datahot-'+SH_EV.title.slice(0,20)+'.png',{type:'image/png'});
    if(navigator.canShare&&navigator.canShare({files:[file]})){
      navigator.share({files:[file],title:SH_EV.title}).then(function(){
        shToast('已调起系统分享，选择"存储图像"即可存入相册');
      }).catch(function(){});
      return;
    }
  }catch(e){}
  // 降级：新标签页打开，长按保存
  var bu=URL.createObjectURL(blob);
  var w=window.open(bu,'_blank');
  if(!w){shToast('请长按图片保存到相册');}
  else{shToast('已在新页面打开，长按图片保存');}
}
function shNative(){
  shClose();
  if(navigator.share){
    navigator.share({title:SH_EV.title,text:(SH_EV.reason||SH_EV.summary).slice(0,60)+' | DataHot',url:SH_EV.url}).catch(function(){});
  }else{shCopy();}
}
function wrapText(ctx,text,x,y,maxW,lineH,maxLines){
  var line='',lines=0;
  for(var i=0;i<text.length;i++){
    var t=line+text[i];
    if(ctx.measureText(t).width>maxW&&line){
      ctx.fillText(line,x,y);y+=lineH;lines++;line=text[i];
      if(lines>=maxLines-1){
        line=line+text.slice(i+1);
        while(ctx.measureText(line+'…').width>maxW&&line.length>1){line=line.slice(0,-1);}
        ctx.fillText(line+'…',x,y);return y+lineH;
      }
    }else{line=t;}
  }
  if(line){ctx.fillText(line,x,y);y+=lineH;}
  return y;
}
function posterPalette(dark){
  return dark ? {
    bg:['#0e1527','#162341','#1a2849'], title:'#eef2ff', sum:'#c7d2ea',
    reasonBg:'#253769', reasonHd:'#a3b8ff', reasonTxt:'#d8e0fd',
    meta:'#aebbd8', dash:'#303f5e', name:'#eef2ff', foot:'#aebbd8',
    qrBox:'#ffffff', qrBorder:null, topic:'#a3b8ff', topicBd:'#5873bf', brand:'#304cde'
  } : {
    bg:['#ffffff','#f2f5fb','#e6eaff'], title:'#15213d', sum:'#475572',
    reasonBg:'#e6eaff', reasonHd:'#304cde', reasonTxt:'#344368',
    meta:'#5b6881', dash:'#dce1eb', name:'#15213d', foot:'#5b6881',
    qrBox:'#ffffff', qrBorder:'#dce1eb', topic:'#304cde', topicBd:'#9faff9', brand:'#304cde'
  };
}
function posterLayout(x,W,P,qrImg){
  // 绘制一遍并返回内容结束 y（用于动态高度）
  var g=x.createLinearGradient(0,0,W,2000);
  g.addColorStop(0,P.bg[0]);g.addColorStop(.55,P.bg[1]);g.addColorStop(1,P.bg[2]);
  x.fillStyle=g;x.fillRect(0,0,W,2000);
  x.fillStyle=P.brand;x.beginPath();x.roundRect(64,60,72,72,18);x.fill();
  x.fillStyle='#fff';x.font='800 44px -apple-system,sans-serif';x.textBaseline='middle';
  x.fillText('D',88,98);
  x.fillStyle=P.name;x.font='800 38px -apple-system,sans-serif';x.fillText('DataHot',152,100);
  if(SH_EV.topic){
    x.font='500 26px -apple-system,PingFang SC,sans-serif';
    var tw=x.measureText(SH_EV.topic).width;
    x.strokeStyle=P.topicBd;x.lineWidth=2;
    x.beginPath();x.roundRect(W-64-tw-48,66,tw+48,56,28);x.stroke();
    x.fillStyle=P.topic;x.fillText(SH_EV.topic,W-64-tw-24,96);
  }
  var y=210;x.fillStyle=P.title;x.font='800 58px -apple-system,PingFang SC,sans-serif';x.textBaseline='top';
  y=wrapText(x,SH_EV.title,64,y,W-128,84,3)+16;
  x.fillStyle=P.sum;x.font='400 32px -apple-system,PingFang SC,sans-serif';
  y=wrapText(x,SH_EV.summary,64,y,W-128,52,5)+20;
  if(SH_EV.reason){
    // 先测量推荐理由行数，动态确定色块高度（不再截断在中间）
    var reasonLines=1,rl='',lineW=W-176;
    x.font='400 28px -apple-system,PingFang SC,sans-serif';
    for(var ri=0;ri<SH_EV.reason.length;ri++){
      var rt=rl+SH_EV.reason[ri];
      if(x.measureText(rt).width>lineW&&rl){reasonLines++;rl=SH_EV.reason[ri];}else{rl=rt;}
    }
    reasonLines=Math.min(reasonLines,3);
    var boxH=56+reasonLines*44+22;
    var ry=y+8;
    x.fillStyle=P.reasonBg;x.fillRect(64,ry,W-128,boxH);
    x.fillStyle=P.brand;x.fillRect(64,ry,8,boxH);
    x.fillStyle=P.reasonHd;x.font='700 28px -apple-system,PingFang SC,sans-serif';
    x.fillText('推荐理由',92,ry+26);
    x.fillStyle=P.reasonTxt;x.font='400 28px -apple-system,PingFang SC,sans-serif';
    wrapText(x,SH_EV.reason,92,ry+66,W-176,44,3);
    y=ry+boxH+30;
  }
  x.fillStyle=P.meta;x.font='400 26px -apple-system,sans-serif';
  x.fillText((SH_EV.status||('热度 '+SH_EV.heat))+' · '+SH_EV.source+' · '+SH_EV.date,64,y+4);
  y=y+4+56;
  // 分隔线 + 二维码区（紧跟内容，不再锚底）
  x.strokeStyle=P.dash;x.setLineDash([8,8]);x.lineWidth=2;
  x.beginPath();x.moveTo(64,y);x.lineTo(W-64,y);x.stroke();x.setLineDash([]);
  x.fillStyle=P.qrBox;x.beginPath();x.roundRect(64,y+36,150,150,14);x.fill();
  if(P.qrBorder){x.strokeStyle=P.qrBorder;x.lineWidth=2;x.beginPath();x.roundRect(64,y+36,150,150,14);x.stroke();}
  x.drawImage(qrImg,74,y+46,130,130);
  x.fillStyle=P.name;x.font='700 30px -apple-system,PingFang SC,sans-serif';
  x.fillText('扫码阅读全文或忠实译文',240,y+60);
  x.fillStyle=P.foot;x.font='400 24px -apple-system,PingFang SC,sans-serif';
  x.fillText('DataHot · 数据领域 AI 热榜',240,y+110);
  x.fillText('henryhb1105-arch.github.io/datahot',240,y+150);
  return y+186+56; // 二维码块底 + 下边距
}
function drawPoster(qrImg,dark){
  var P=posterPalette(dark),W=1080;
  var m=document.createElement('canvas');m.width=W;m.height=2000;
  var H=posterLayout(m.getContext('2d'),W,P,qrImg);
  var c=document.createElement('canvas');c.width=W;c.height=H;
  posterLayout(c.getContext('2d'),W,P,qrImg);
  return c.toDataURL('image/png');
}
var posterURL=null,posterDark=null,posterLoading=false;
function openPoster(){
  var dark=window.matchMedia&&matchMedia('(prefers-color-scheme: dark)').matches;
  if(posterURL&&posterDark===dark){showPoster();return;}
  if(posterLoading){return;}
  posterLoading=true;
  posterDark=dark;
  var qr=new Image();
  qr.onload=function(){
    try{posterURL=drawPoster(qr,dark);posterLoading=false;showPoster();}
    catch(error){posterLoading=false;posterURL=null;shToast('海报生成失败，请稍后重试');}
  };
  qr.onerror=function(){posterLoading=false;posterURL=null;shToast('海报生成失败，请稍后重试');};
  qr.src=SH_EV.qr;
}
function dataToBlob(d){
  var p=d.split(','),m=p[0].match(/:(.*?);/)[1],b=atob(p[1]),a=new Uint8Array(b.length);
  for(var i=0;i<b.length;i++){a[i]=b.charCodeAt(i);}
  return new Blob([a],{type:m});
}
function showPoster(){
  document.getElementById('shPosterImg').src=posterURL;
  var a=document.getElementById('shSave');
  a.href=URL.createObjectURL(dataToBlob(posterURL)); a.target='_blank';a.rel='noopener noreferrer';
  document.getElementById('shPoster').classList.add('show');
}
document.querySelectorAll('[data-share-action]').forEach(function(control){
  control.addEventListener('click',function(event){
    var action=control.dataset.shareAction;
    if(action==='open'){openSheet();}
    else if(action==='close'){shClose();}
    else if(action==='copy'){shCopy();}
    else if(action==='poster'){shClose();openPoster();}
    else if(action==='native'){shNative();}
    else if(action==='save'){shSaveClick(event);}
  });
});
</script>""".replace("__EV_JSON__", ev_json).replace("__SHARE_CSS__", SHARE_CSS)

def _topic_reference_time(events, reference_time=None):
    if reference_time is not None:
        return reference_time if reference_time.tzinfo else reference_time.replace(tzinfo=TZ)
    timestamps = [event_timestamp(event) for event in events]
    timestamps = [timestamp for timestamp in timestamps if timestamp is not None]
    return max(timestamps) if timestamps else datetime.now(TZ)


def _topic_sorted_events(events):
    floor = datetime(1970, 1, 1, tzinfo=timezone.utc)

    def key(event):
        timestamp = event_timestamp(event) or floor
        try:
            importance = int(event.get("importance", 50))
        except (TypeError, ValueError):
            importance = 50
        try:
            heat = int(event.get("heat", 0))
        except (TypeError, ValueError):
            heat = 0
        return timestamp, importance, heat

    return sorted(events, key=key, reverse=True)


def _topic_recent_events(events, reference_time):
    window = timedelta(days=TOPIC_RECENT_DAYS)
    recent = []
    for event in events:
        timestamp = event_timestamp(event)
        age = reference_time - timestamp.astimezone(reference_time.tzinfo) if timestamp else None
        if age is not None and timedelta(0) <= age <= window:
            recent.append(event)
    return _topic_sorted_events(recent)


def _topic_event_date(event):
    timestamp = event_timestamp(event)
    return timestamp.astimezone(TZ).strftime("%Y-%m-%d") if timestamp else "未知日期"


def _topic_event_source(event):
    items = event.get("items") or []
    return src_display(items[0].get("source", "")) if items else ""


def _topic_event_status(event):
    if is_pending_original(event):
        return " · 原文待处理"
    return " · 正文待核验" if reader_body_gap(event) else ""


def render_topics_map(events, css, reference_time=None):
    """主题地图页：稳定呈现技术主线，业务场景作为第二层导航。"""
    reference_time = _topic_reference_time(events, reference_time)
    meta_by_name = {topic["name"]: topic for topic in TOPICS_META}

    cards = []
    for name in TOPIC_TECH_MAINLINES:
        topic = meta_by_name.get(name)
        if not topic:
            continue
        topic_events = [event for event in events if name in event.get("topics", [])]
        if not topic_events:
            continue
        recent_count = len(_topic_recent_events(topic_events, reference_time))
        children = []
        for child_name in TOPIC_CHILDREN.get(name, ()):
            child = meta_by_name.get(child_name)
            if child and any(child_name in event.get("topics", []) for event in events):
                children.append(
                    f'<a class="tchild-link" href="topics/{child["slug"]}.html">{esc(child_name)}</a>'
                )
        children_html = (
            f'<div class="tchildren"><span>子议题</span>{"".join(children)}</div>'
            if children else ""
        )
        recent_copy = f"近 7 天新增 {recent_count}" if recent_count else "近 7 天暂无新增"
        cards.append(f'''<article class="tcard">
  <a class="tcard-main" href="topics/{topic["slug"]}.html">
    <h3>{esc(name)}</h3>
    <div class="td">{esc(topic["desc"])}</div>
    <div class="topic-counts"><span class="recent">{recent_copy}</span><span class="total">累计 {len(topic_events)}</span></div>
  </a>{children_html}
</article>''')

    scenarios = []
    for name in TOPIC_BUSINESS_SCENES:
        topic = meta_by_name.get(name)
        if not topic:
            continue
        topic_events = [event for event in events if name in event.get("topics", [])]
        if not topic_events:
            continue
        recent_count = len(_topic_recent_events(topic_events, reference_time))
        count_class = "scenario-count is-active" if recent_count else "scenario-count"
        count_copy = (
            f"近 7 天 +{recent_count} · 累计 {len(topic_events)}"
            if recent_count else f"观察中 · 累计 {len(topic_events)}"
        )
        scenarios.append(f'''<a class="scenario-row" href="topics/{topic["slug"]}.html">
  <span class="scenario-copy"><span class="scenario-name">{esc(name)}</span><span class="scenario-desc">{esc(topic["desc"])}</span></span>
  <span class="{count_class}">{count_copy}</span>
</a>''')

    body = f'''
<main class="wrap topic-map-page">
  <div class="section-title"><h1 class="topic-map-title">{ic("map",18)} 主题地图</h1></div>
  <section class="topic-family" aria-labelledby="techMainlines">
    <div class="topic-family-head"><h2 id="techMainlines">技术主线</h2><p>稳定的长期议题，不按短期热度排名</p></div>
    <div class="tgrid">{"".join(cards)}</div>
  </section>
  <section class="topic-family" aria-labelledby="businessScenes">
    <div class="topic-family-head"><h2 id="businessScenes">业务场景</h2><p>用分析回答具体业务问题</p></div>
    <div class="scenario-list">{"".join(scenarios)}</div>
  </section>
</main>'''
    return page_shell(
        "主题地图 · DataHot", "按主题理解数据领域持续演进的技术主线与业务场景",
        css, body, tabbar("topics"), active="topics", canonical_path="topics.html",
    )


def render_topic_page(t, events, css, reference_time=None):
    """单个主题页：近期进展、入门阅读与渐进式历史动态。"""
    reference_time = _topic_reference_time(events, reference_time)
    topic_events = _topic_sorted_events([
        event for event in events if t["name"] in event.get("topics", [])
    ])
    recent = _topic_recent_events(topic_events, reference_time)
    vendors = sorted({vendor for event in topic_events for vendor in event.get("vendors", [])})

    recent_cards = "".join(f'''<article class="topic-recent-wrap" data-event-id="{safe_event_id(event["event_id"])}">
  <a class="topic-recent-card" href="../{detail_url(event)}">
  <span class="topic-recent-meta">{_topic_event_date(event)} · {esc(_topic_event_source(event))}{_topic_event_status(event)}</span>
  <h3>{esc(event["zh_title"])}</h3>
  <p>{esc(event.get("zh_summary", ""))}</p>
</a>
  {favorite_button(event, class_name="favbtn topic-recent-fav")}
</article>''' for event in recent[:3])
    recent_html = (
        f'<div class="topic-recent-grid">{recent_cards}</div>'
        if recent_cards else '<div class="topic-empty">近 7 天暂无新增，以下保留该主题的历史脉络。</div>'
    )

    reading = sorted(
        (event for event in topic_events if event.get("shelf") == "evergreen" and not is_pending_original(event)),
        key=lambda event: (
            not event.get("pinned"),
            -int(event.get("importance", 50) or 50),
            -(event_timestamp(event) or datetime(1970, 1, 1, tzinfo=timezone.utc)).timestamp(),
        ),
    )[:TOPIC_READING_LIMIT]
    reading_html = ""
    if reading:
        rows = "".join(f'''<a class="crow" href="../{detail_url(event)}">
  <span class="cpin">{"📌" if event.get("pinned") else ""}</span>
  <span class="ctitle">{esc(event["zh_title"])}{_topic_event_status(event)}</span>
  <span class="cmeta">{_topic_event_date(event)}</span>
</a>''' for event in reading)
        reading_html = f'''
  <section class="topic-section" aria-labelledby="topicReading">
    <div class="topic-section-head"><h2 id="topicReading">{ic("bookmark",14)} 入门阅读</h2><p>精选长期内容，最多 {TOPIC_READING_LIMIT} 篇</p></div>
    <div class="topic-reading">{rows}</div>
  </section>'''

    update_rows = []
    for index, event in enumerate(topic_events):
        extra_class = " is-extra" if index >= TOPIC_UPDATE_PAGE_SIZE else ""
        update_rows.append(f'''<a class="topic-update-row{extra_class}" data-topic-update href="../{detail_url(event)}">
  <time class="topic-update-date">{_topic_event_date(event)}</time>
  <span class="topic-update-title">{esc(event["zh_title"])}{_topic_event_status(event)}</span>
  <span class="topic-update-source">{esc(_topic_event_source(event))}</span>
</a>''')
    visible_count = min(TOPIC_UPDATE_PAGE_SIZE, len(topic_events))
    load_more = ""
    progressive_fallback = ""
    if len(topic_events) > TOPIC_UPDATE_PAGE_SIZE:
        load_more = (
            f'<button class="topic-load-more" type="button" data-topic-load-more '
            f'data-step="{TOPIC_UPDATE_PAGE_SIZE}" aria-controls="topicUpdates">'
            f'加载更多（{visible_count}/{len(topic_events)}）</button>'
        )
        progressive_fallback = '''<noscript><style>
.topic-update-row.is-extra{display:grid!important}.topic-load-more{display:none!important}
</style></noscript>
<script>
document.addEventListener('DOMContentLoaded',function(){
  var button=document.querySelector('[data-topic-load-more]');
  if(!button){return;}
  var rows=Array.from(document.querySelectorAll('[data-topic-update]'));
  var step=parseInt(button.getAttribute('data-step')||'10',10);
  var shown=rows.filter(function(row){return !row.classList.contains('is-extra');}).length;
  button.addEventListener('click',function(){
    rows.slice(shown,shown+step).forEach(function(row){row.classList.remove('is-extra');});
    shown=Math.min(shown+step,rows.length);
    if(shown>=rows.length){button.remove();return;}
    button.textContent='加载更多（'+shown+'/'+rows.length+'）';
  });
});
</script>'''

    vendor_html = ""
    if vendors:
        vtags = "".join(f'<span class="vtag">{esc(vendor)}</span>' for vendor in vendors)
        vendor_html = f'''
  <section class="topic-section" aria-label="相关厂商">
    <details class="topic-vendors"><summary>涉及 {len(vendors)} 个厂商 <span>展开查看</span></summary><div class="vendors">{vtags}</div></details>
  </section>'''

    parent_html = ""
    parent_name = TOPIC_PARENTS.get(t["name"])
    if parent_name:
        parent = next((topic for topic in TOPICS_META if topic["name"] == parent_name), None)
        if parent:
            parent_html = f'<p class="topic-parent">所属主线：<a href="{parent["slug"]}.html">{esc(parent_name)}</a></p>'

    body = f'''
<main class="wrap topic-page">
  <header class="topic-hero">
    <a class="topic-back" href="../topics.html">← 主题地图</a>
    <h1>{esc(t["name"])}</h1>
    <p class="topic-hero-desc">{esc(t["desc"])}</p>
    <a class="topic-follow" href="../for-me.html?follow=topic:{quote(t['name'], safe='')}">＋ 关注此主题，在为你查看</a>
    <div class="topic-counts"><span class="recent">近 7 天新增 {len(recent)}</span><span class="total">累计 {len(topic_events)}</span></div>
    {parent_html}
  </header>
  <section class="topic-section" aria-labelledby="recentProgress">
    <div class="topic-section-head"><h2 id="recentProgress">近期进展</h2><p>最近 7 天内最新的 3 条</p></div>
    {recent_html}
  </section>
  {reading_html}
  <section class="topic-section" aria-labelledby="allUpdates">
    <div class="topic-section-head"><h2 id="allUpdates">全部动态</h2><p>按发布时间倒序</p></div>
    <div class="topic-updates" id="topicUpdates">{"".join(update_rows)}</div>
    {load_more}
  </section>
  {vendor_html}
</main>
{progressive_fallback}'''
    return page_shell(
        f"{t['name']} · DataHot 主题", t["desc"], css, body,
        tabbar("topics", "../"), prefix="../", active="topics",
        canonical_path=f"topics/{t['slug']}.html",
    )

def page_shell(
    title, desc, css, body, tabbar_html, prefix="", active="", *,
    canonical_path=None, indexable=True,
):
    canonical_head = ""
    if canonical_path is not None:
        page_url = absolute_public_url(canonical_path, SITE_BASE)
        canonical_head = (
            f'<link rel="canonical" href="{page_url}">\n'
            f'<meta property="og:url" content="{page_url}">'
        )
    robots_head = "" if indexable else '<meta name="robots" content="noindex,follow">'
    return finalize_html_security(f'''<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0, viewport-fit=cover">
<title>{esc(title)}</title>
<meta name="description" content="{esc(desc)}">
{canonical_head}
{robots_head}
<link rel="icon" href="{prefix}favicon.ico" sizes="any">
<link rel="apple-touch-icon" href="{prefix}icons/apple-touch-icon.png">
<meta name="theme-color" content="#1a1d23">
{feed_discovery()}
{analytics_head(prefix)}
{favorites_head(prefix)}
<style>{css}
{SHARED_CSS}
</style></head><body class="has-sb mobile-section" data-nav-active="{esc(active)}">
{sidebar(active, prefix=prefix)}
<header class="section-brand-header"><div class="wrap nav">
  <div class="logo"><a href="{prefix}audio.html" style="text-decoration:none">Data<em>Hot</em></a></div>
</div></header>
{body}
{site_footer(prefix)}
{tabbar_html}
</body></html>''')

def _case_root_media_url(cached_src):
    """Convert a validated detail-relative cache path for a root-level page."""
    value = str(cached_src or "").replace("\\", "/")
    while value.startswith("../"):
        value = value[3:]
    return value


def render_cases_page(product_cases, events, css, studies=(), site_root=None):
    """A question-led product-design reference and comparison workspace."""
    product_cases, event_map = library_records(product_cases, events, studies)
    study_order = {study["slug"]: index for index, study in enumerate(studies)}
    product_type_order = ("Data Agent", "数据平台", "BI/数据应用")
    task_type_order = ("找数据", "问数据", "做分析", "看结果", "管任务", "做治理")
    question_prompts = {
        "入口与提问": "如何降低开始成本？",
        "任务编排": "如何展示过程与进度？",
        "结果表达": "如何让结果可行动？",
        "可信与溯源": "如何让结论可核验？",
        "语义与上下文": "如何让 Agent 懂业务？",
        "治理与评估": "如何控制并持续变好？",
    }
    prepared = []
    for product_case in product_cases:
        event = event_map.get(str(product_case.get("event_id") or ""))
        study = product_case.get("study")
        if study:
            step = resolved_steps(study, events)[study["hero_step"] - 1]
            hero = {"cached_src": "../" + step["src"], "alt": step["title"]}
        else:
            hero = find_case_hero(event, product_case) if event else None
        if not event or not hero:
            continue
        prepared.append((product_case, event, hero))
    prepared.sort(
        key=lambda item: (
            bool(item[0].get("study")),
            -study_order.get((item[0].get("study") or {}).get("slug"), 99),
            str(item[0].get("observed_at") or ""),
            str(item[1].get("published") or item[1].get("first_seen") or ""),
        ),
        reverse=True,
    )

    product_types = sorted(
        {str(case.get("product_type") or "") for case, _, _ in prepared if case.get("product_type")},
        key=lambda value: (product_type_order.index(value) if value in product_type_order else len(product_type_order), value),
    )
    task_types = sorted(
        {str(case.get("task_type") or "") for case, _, _ in prepared if case.get("task_type")},
        key=lambda value: (task_type_order.index(value) if value in task_type_order else len(task_type_order), value),
    )
    question_counts = {
        question: sum(
            question in (case.get("design_questions") or [])
            for case, _, _ in prepared
        )
        for question in DESIGN_QUESTIONS
    }

    def filter_row(kind, values):
        buttons = [
            f'<button class="cases-filter on" type="button" data-case-filter-kind="{kind}" '
            f'data-case-filter-value="" aria-pressed="true">全部</button>'
        ]
        buttons.extend(
            f'<button class="cases-filter" type="button" data-case-filter-kind="{kind}" '
            f'data-case-filter-value="{esc(value)}" aria-pressed="false">{esc(value)}</button>'
            for value in values
        )
        return "".join(buttons)

    question_buttons = [
        f'''<button class="cases-question on" type="button" data-case-filter-kind="question" data-case-filter-value="" aria-pressed="true">
  <b>全部案例</b><span>浏览 {len(prepared)} 个已拆解案例</span>
</button>'''
    ]
    question_buttons.extend(
        f'''<button class="cases-question" type="button" data-case-filter-kind="question" data-case-filter-value="{esc(question)}" aria-pressed="false">
  <b>{esc(question)} · {question_counts[question]}</b><span>{esc(question_prompts[question])}</span>
</button>'''
        for question in DESIGN_QUESTIONS
    )

    cards = []
    for card_index, (product_case, event, hero) in enumerate(prepared):
        study = product_case.get("study")
        product = str(product_case.get("product") or event.get("zh_title") or "产品案例")
        product_type = str(product_case.get("product_type") or "")
        task_type = str(product_case.get("task_type") or "")
        design_questions = [
            str(value) for value in (product_case.get("design_questions") or [])
            if str(value).strip()
        ]
        problem = str((study or {}).get("problem") or product_case.get("user_problem") or "")
        solution_values = product_case.get("datahot_interpretation") or []
        solution = str(solution_values[0]) if solution_values else ""
        takeaway_values = product_case.get("takeaways") or []
        takeaway = str(takeaway_values[0]) if takeaway_values else ""
        if study:
            takeaway = study["takeaway"]
        tradeoff_values = product_case.get("tradeoffs") or []
        tradeoff = str(tradeoff_values[0]) if tradeoff_values else ""
        all_modules = [
            str(value) for value in (product_case.get("modules") or [])
            if str(value).strip()
        ]
        modules = all_modules[:2]
        tags = "".join(f"<span>{esc(value)}</span>" for value in modules)
        material = "产品截图"
        if event['event_id'] in {"c93bfa7909b8", "6c6fc36a363b"}:
            material = "架构/方法参考"
        elif event['event_id'] in {"bd501c61d0f5", "c90518881d01"}:
            material = "官方示意"
        elif event['event_id'] == "83357b7d65a2":
            material = "社区实操截图"
        if study:
            material = f"{len(study['steps'])} 个操作 · " + study['material_type']
        search_text = " ".join([
            product, product_type, task_type, problem, solution, takeaway, tradeoff,
            *design_questions, *all_modules,
            *[str(value) for value in (product_case.get("interactions") or [])],
        ]).casefold()
        alt = str(hero.get("alt") or hero.get("caption") or f"{product} 设计案例代表图")
        source_name = str(((event.get("items") or [{}])[0]).get("source") or "")
        detail_href = study_path(study) if study else reading_path(product_case)
        study_title = f'<small>{esc(study["title"])}</small>' if study else ''
        media_url = esc(_case_root_media_url(hero.get('cached_src')))
        cards.append(f'''<article class="case-card" data-case-card data-case-id="{esc(event['event_id'])}" data-analytics-list="1" data-event-id="{esc(event['event_id'])}" data-category="{esc(event.get('category') or '')}" data-source="{esc(source_name)}" data-product-type="{esc(product_type)}" data-task-type="{esc(task_type)}" data-design-questions="{esc('|'.join(design_questions))}" data-search="{esc(search_text)}" data-compare-product="{esc(product)}" data-compare-problem="{esc(problem)}" data-compare-pattern="{esc(solution)}" data-compare-modules="{esc(' · '.join(all_modules))}" data-compare-takeaway="{esc(takeaway)}" data-compare-tradeoff="{esc(tradeoff)}" data-compare-url="{esc(detail_href)}">
  <a class="case-card-media" href="{media_url}" data-case-image data-image-group="library" data-image-caption="{esc(product)}：{esc(alt)}" data-case-target="{esc(detail_href)}" aria-label="放大 {esc(product)} 的界面">
    {card_image(_case_root_media_url(hero.get("cached_src")), alt, site_root=site_root, priority=card_index == 0)}
    <span class="case-card-type">{esc(product_type)}</span>
    <span class="case-card-figures">{esc(material)}</span>
  </a>
  <div class="case-card-body">
    <div class="case-card-kicker"><span>{esc(task_type)}</span>{f'<span>{esc(design_questions[0])}</span>' if design_questions else ''}</div>
    <h2><a class="case-card-title" href="{detail_href}">{esc(product)}{study_title}</a></h2>
    <p class="case-card-problem"><b>要解决：</b>{esc(problem)}</p>
    {f'<p class="case-card-takeaway"><b>可借鉴</b>{esc(takeaway)}</p>' if takeaway else ''}
    {f'<div class="case-card-tags" aria-label="主要功能模块">{tags}</div>' if tags else ''}
    <div class="case-card-foot"><button class="case-card-compare" type="button" data-case-compare-toggle aria-pressed="false">加入对比</button></div>
  </div>
</article>''')

    cards_html = "".join(cards)
    body = f'''
<main class="wrap cases-page" data-cases-page>
  <header class="cases-head">
    <div><p class="cases-eyebrow">PRODUCT DESIGN LIBRARY</p><h1>数据产品设计库</h1><p>带着设计问题来，比较真实产品的界面、交互与取舍，把灵感带回你的 Data Agent 和数据平台。</p></div>
    <span class="cases-count"><span data-case-count>{len(prepared)}</span> 个案例</span>
  </header>
  <nav class="cases-question-nav" aria-label="从设计问题开始">
    <div style="display:flex;gap:20px;flex-wrap:wrap;font-size:12px;margin-bottom:16px"><a href="paths.html">按实施路径动手 →</a><a href="products.html">按产品找资料 →</a></div>
    <div class="cases-question-label">从设计问题开始<span>先选困惑，再看不同产品如何处理</span></div>
    <div class="cases-question-row">{''.join(question_buttons)}</div>
  </nav>
  <section class="cases-controls" aria-label="筛选案例">
    <label class="cases-search-wrap">{ic("search", 17)}<input class="cases-search" type="search" data-case-search placeholder="搜索产品、问题或功能" aria-label="搜索案例" autocomplete="off"></label>
    <details class="cases-more-filters" data-case-more-filters><summary>更多筛选</summary><div class="cases-filter-groups">
      <div class="cases-filter-group"><span class="cases-filter-label">产品形态</span><div class="cases-filter-row">{filter_row("product", product_types)}</div></div>
      <div class="cases-filter-group"><span class="cases-filter-label">用户任务</span><div class="cases-filter-row">{filter_row("task", task_types)}</div></div>
    </div></details>
    <div class="cases-result-tools"><span><span data-case-count>{len(prepared)}</span> 个匹配</span><button class="cases-reset" type="button" data-case-reset hidden>清除筛选</button></div>
  </section>
  {f'<a class="cases-study-link" href="cases/compare.html"><span>同题对比：{COMPARISON_TITLE}</span><span>三种做法 →</span></a>' if studies else ''}
  <div class="cases-grid" data-case-grid aria-live="polite">{cards_html}</div>
  <div class="cases-empty{' show' if not prepared else ''}" data-case-empty><div><b>没有匹配的案例</b><br>换个设计问题、产品形态、用户任务或关键词试试。</div></div>
  <noscript><p class="cases-empty show">启用 JavaScript 后可以搜索和筛选；案例内容仍可直接浏览。</p></noscript>
</main>
<aside class="case-compare-bar" data-case-compare-bar hidden aria-live="polite">
  <div class="case-compare-status" data-case-compare-status><b>已选 0 / 3</b>至少选择 2 个案例</div>
  <button class="case-compare-clear" type="button" data-case-compare-clear>清空</button>
  <button class="case-compare-open" type="button" data-case-compare-open disabled>开始对比</button>
</aside>
<dialog class="case-compare-dialog" data-case-compare-dialog aria-labelledby="caseCompareTitle">
  <header class="case-compare-head"><div><h2 id="caseCompareTitle">案例对比</h2><p>按问题、设计模式、模块、可借鉴点与边界比较。</p></div><button class="case-compare-close" type="button" data-case-compare-close>关闭</button></header>
  <div class="case-compare-scroll" data-case-compare-content></div>
</dialog>
{viewer_markup()}
<script defer src="{versioned_script('cases.js')}"></script><script defer src="{versioned_script('design-studies.js')}"></script>'''
    return page_shell(
        "数据产品设计库 · DataHot",
        "按真实设计问题比较 Data Agent、数据平台、BI 与数据应用的界面、交互和取舍。",
        css + CASES_CSS + (ROOT / "pipeline/assets/design-studies.css").read_text(encoding="utf-8"), body, tabbar("cases"), prefix="", active="cases",
        canonical_path="cases.html",
    )


def source_health_text(row):
    """Say what failed and when collection last succeeded."""
    fails = int((row or {}).get("fails") or 0)
    if not fails:
        return ""
    error = str((row or {}).get("error") or "")
    if "429" in error:
        label = "抓取被限流"
    elif "404" in error:
        label = "抓取地址返回 404"
    elif error:
        label = "抓取失败"
    else:
        label = "暂时异常" if fails >= 2 else "更新延迟"
    last_ok = (row or {}).get("last_ok")
    if last_ok:
        try:
            label += " · 上次成功 " + md(last_ok)
        except (TypeError, ValueError):
            pass
    return label


def render_sources_page(events, payload, css):
    """公开信源页：信源目录、异常提示与单一推荐入口。"""
    ss_path = SITE / "data" / "sources_status.json"
    ss = json.load(open(ss_path)) if ss_path.exists() else {}
    all_sources = json.load(open(ROOT / "pipeline" / "sources.json"))
    gen = datetime.fromisoformat(payload["generated_at"])
    enabled_sources = [source for source in all_sources if source.get("enabled")]
    disabled_sources = [source for source in all_sources if not source.get("enabled")]

    def source_row(source, *, disabled=False):
        public_url = source_public_url(source)
        name = esc(source["name"])
        if public_url:
            name_html = (
                f'<a class="source-name" href="{esc(public_url)}" target="_blank" rel="noopener noreferrer" '
                f'data-analytics="outbound" data-source="{esc(source["name"])}">'
                f'{name}{ic("arrow", 13)}</a>'
            )
        else:
            name_html = f'<span class="source-name">{name}</span>'

        if disabled:
            reason = esc(source.get("note") or "暂不更新")
            return (
                f'<div class="source-row">{name_html}'
                f'<span class="source-disabled-reason">{reason}</span></div>'
            )

        focus = " · ".join(
            CAT_LABEL.get(category, category)
            for category in (source.get("focus_categories") or [])
        )
        focus_html = f'<span class="source-focus">{esc(focus)}</span>' if focus else ""
        fails = int((ss.get(source["name"]) or {}).get("fails", 0) or 0)
        health_html = (
            f'<span class="source-health">{esc(source_health_text(ss.get(source["name"]) or {}))}</span>'
            if fails else ""
        )
        return f'<div class="source-row">{name_html}{focus_html}{health_html}</div>'

    group_specs = (
        ("官方与厂商", "vendor"),
        ("行业媒体", "media"),
        ("社区", "community"),
    )
    group_html = []
    for label, source_type in group_specs:
        sources = [source for source in enabled_sources if source.get("type") == source_type]
        if not sources:
            continue
        rows = "".join(source_row(source) for source in sources)
        group_html.append(f'''<section class="source-group">
  <div class="source-group-head"><h2>{label}</h2><span>{len(sources)} 个</span></div>
  <div class="source-list">{rows}</div>
</section>''')

    failed_sources = [
        source for source in enabled_sources
        if int((ss.get(source["name"]) or {}).get("fails", 0) or 0) > 0
    ]
    alert_html = ""
    if failed_sources:
        alert_html = (
            f'<div class="source-alert"><b>{len(failed_sources)} 个信源更新异常</b>'
            '其余信源继续正常更新，异常项已在下方标出。</div>'
        )

    disabled_html = ""
    if disabled_sources:
        rows = "".join(source_row(source, disabled=True) for source in disabled_sources)
        disabled_html = f'''<details class="source-disabled">
  <summary>已停用信源（{len(disabled_sources)}）</summary>
  <div class="source-list">{rows}</div>
</details>'''

    body = f'''
<main class="wrap source-page">
  <header class="source-intro">
    <h1>信源</h1>
    <p>DataHot 当前监控 {len(enabled_sources)} 个信源，覆盖 Data Agent、AI 数据平台、BI、数据产品和 AI 分析。</p>
    {alert_html}
  </header>

  <section class="source-update" id="updates" aria-labelledby="sourceUpdateTitle">
    <h2 id="sourceUpdateTitle">内容更新</h2>
    <p><time datetime="{esc(gen.isoformat())}">{gen.strftime("%Y-%m-%d %H:%M")} 内容更新</time></p>
    <p>{esc(UPDATE_MECHANISM)}</p>
  </section>

  {''.join(group_html)}
  {disabled_html}

  <section class="source-contribute">
    <div class="source-contribute-copy">
      <h2>推荐新信源</h2>
      <p>没有你关注的官方博客、行业媒体或数据社区？</p>
    </div>
    <a class="source-cta" href="https://github.com/henryhb1105-arch/datahot/issues/new" target="_blank" rel="noopener noreferrer" data-analytics="outbound">推荐新信源</a>
  </section>

  <p class="source-principle">DataHot 优先收录官方发布、工程实践和有明确数据行业价值的内容；提供摘要、可用的原文或译文及来源链接，正文状态以文章页说明为准。</p>
</main>
'''
    return page_shell("信源 · DataHot", "DataHot 正在监控的公开信源与选源原则", css, body,
                      tabbar("sources"), prefix="", active="sources", canonical_path="sources.html")

def render_hot_page(events, css, reference_time=None, *, selection_html=""):
    """热度排序沿用主阅读流的文章语法，完整显示标题与阅读价值。"""
    top = rank_hot_events(
        events, limit=9, source_cap=2, reference_time=reference_time,
    )
    row_parts = []
    for i, event in enumerate(top, 1):
        top_class = " is-top" if i <= 3 else ""
        row_parts.append(f'''<article class="rank-entry">
  <span class="rank-no{top_class}">{i}</span>
  <div class="rank-story">{render_card(event)}</div>
</article>''')
    rows = "".join(row_parts)
    heading = "h2" if selection_html else "h1"
    body = f"""
<main class="wrap rank-page">
  {selection_html}
  <header class="rank-head" id="ranking"><div><{heading}>本周热榜</{heading}><p>近 7 天 · 按热度排序</p></div></header>
  <div class="rank-list">{rows}</div>
  <details class="rank-note"><summary>热度如何计算</summary><p>{HEAT_FORMULA}；按热度降序，同一信源最多 2 条。会前发布的演讲或活动预告不占前面的名次。</p></details>
</main>"""
    return page_shell(
        "本周精选与热榜 · DataHot" if selection_html else "完整榜单 · DataHot",
        "数据领域近 7 天精选与热榜" if selection_html else "数据领域近 7 天热度 TOP 9", css, body,
        tabbar("hot"), prefix="", active="hot", canonical_path="hot.html",
    )

def write_research_pages(events, product_cases, studies, css):
    research_css = css + (ROOT / "pipeline/assets/products.css").read_text(encoding="utf-8")
    records, _ = library_records(product_cases, events, studies)
    cases = {}
    for case in records:
        study = case.get("study")
        key = study["slug"] if study else "case-" + case["event_id"]
        cases[key] = {"product":case["product"], "problem":(study or {}).get("problem") or case.get("user_problem"),
                      "href":study_path(study) if study else reading_path(case)}
    paths = load_paths(events, cases)
    eligible = [e for e in events if is_list_eligible(e)]
    (SITE / "products").mkdir(exist_ok=True)
    pages = [("products.html", "产品雷达", "按产品持续跟踪数据与 AI 产品动态", render_product_index(eligible), ""),
             ("paths.html", "实施参考路径", "数据 Agent、AI 数据平台、语义层、AI 分析、看板与数据治理的实施参考路径", render_paths_body(paths, events, cases), "")]
    for product in load_products():
        pages.append(("products/" + product["id"] + ".html", product["name"], product["focus"],
                      render_product_body(product, eligible, list(cases.values()), render_card), "../"))
    for path, title, description, body, prefix in pages:
        if path == "products.html":
            asset = ROOT / "pipeline/assets/products.js"
            shutil.copyfile(asset, SITE / "products.js")
            body += f'<script defer src="products.js?v={hashlib.sha256(asset.read_bytes()).hexdigest()[:12]}"></script>'
        (SITE / path).write_text(page_shell(
            title + " · DataHot", description, research_css, body, tabbar("for-me", prefix),
            prefix=prefix, active="for-me", canonical_path=path,
        ), encoding="utf-8")
    return [p[0] for p in pages]


def render_favorites_page(css, data_url="data/latest-lite.json"):
    """收藏页：本机快照优先，数据索引只用于补全旧版 event_id 收藏。"""
    body = f'''
<main class="wrap favorites-page" data-favorites-page data-favorites-data-url="{esc(data_url)}">
  <header class="favorites-head">
    <div>
      <h1 class="favorites-title">{ic("heart",22)} 我的收藏 <span class="favorites-count" id="favoritesCount">0 条</span></h1>
      <p class="favorites-trust">仅保存在当前浏览器 · 不上传；清除浏览器数据可能丢失。<a href="privacy.html">了解隐私</a></p>
    </div>
  </header>
  <section class="project-tools" aria-label="项目资料夹">
    <div class="project-toolbar"><label for="projectFilter">项目资料夹</label><select id="projectFilter"><option value="">全部收藏</option></select><button type="button" id="projectExport" hidden disabled>导出当前结果 · Markdown</button></div>
    <details class="project-manager"><summary>管理项目</summary><div class="project-manage-row"><input id="projectName" maxlength="80" placeholder="例如：销售数据 Agent" aria-label="项目名称"><button type="button" id="projectCreate">新建项目</button><button type="button" id="projectRename" disabled>重命名</button><button type="button" id="projectDelete" disabled>移除项目</button></div><p>移除项目会保留其中的收藏和笔记，归回未分类。</p></details>
    <p id="projectStatus" class="project-status" role="status" aria-live="polite"></p>
  </section>
  <section class="favorites-tools" id="favoritesTools" aria-label="查找收藏" hidden>
    <input class="favorites-search" id="favoritesSearch" type="search" placeholder="搜索收藏与笔记" aria-label="搜索收藏与笔记">
    <div class="favorites-filters" id="favoritesFilters" aria-label="按主题筛选收藏"></div>
  </section>
  <div id="favList" aria-live="polite" aria-busy="true"><div class="favorites-loading">正在读取本机收藏…</div></div>
  <noscript><div class="favorites-empty"><div class="favorites-empty-inner"><h2>需要启用 JavaScript</h2><p>收藏保存在当前浏览器中，启用 JavaScript 后即可读取。</p></div></div></noscript>
</main>'''
    return page_shell(
        "我的收藏 · DataHot", "收藏、项目资料夹与个人笔记", css + (ROOT / "pipeline/assets/projects.css").read_text(encoding="utf-8"), body,
        tabbar("favorites"), prefix="", active="favorites", indexable=False,
    )


def render_for_me_page(css, data_url="data/latest-lite.json"):
    """For Me：显式关注优先的本地个性化变化入口。"""
    body = f'''
<div id="forMeDataConfig" data-lite-url="{esc(data_url)}" hidden></div>
<main class="wrap for-me-page">
  <header class="fm-hero">
    <h1>为你</h1>
    <button class="fm-customize" id="fmCustomize" type="button" aria-haspopup="dialog" aria-expanded="false" aria-controls="fmSettings">推荐设置</button>
  </header>
  <dialog id="fmSettings" class="fm-settings" aria-labelledby="fmSettingsTitle">
    <div class="fm-settings-head"><h2 id="fmSettingsTitle">推荐设置</h2><button type="button" class="fm-customize" id="fmCloseSettings" autofocus>完成</button></div>
    <p class="fm-settings-intro">按需调整，选择即时保存。也可以直接阅读，让推荐逐渐了解你。</p>
  <section class="fm-setup" id="fmSetup" hidden aria-labelledby="fmSetupTitle">
    <div class="fm-setup-head">
      <div><h2 id="fmSetupTitle">让内容与你的工作相关</h2><p>选择工作和关注对象，帮助推荐更贴近你</p></div>
      <span class="fm-progress" id="fmProgress">选择一个关注对象</span>
    </div>
    <div id="fmTaskStep"><h3>1 · 你正在做什么？</h3><p>可多选，先选当前最重要的工作。</p><div class="fm-suggestions" id="fmTasks"></div><button type="button" class="fm-customize" id="fmNext">下一步：选择关注对象 →</button></div>
    <div id="fmFollowStep" hidden><h3>2 · 你关心哪些产品和主题？</h3><div class="fm-suggestions" id="fmSuggestions" aria-label="可关注的产品、主题与厂商"></div><div class="fm-setup-actions"><button type="button" class="fm-action" id="fmBack">上一步</button><button type="button" class="fm-customize" id="fmDone">查看为你推荐</button></div></div>
    <div class="fm-setup-actions"><button type="button" class="fm-action" id="fmSkip">返回阅读</button><button type="button" class="fm-action" id="fmReset">重置工作与关注</button></div>
    <p class="fm-privacy">工作选择、关注和已读保存在当前浏览器，不需要登录；换设备不会自动同步。</p>
  </section>


  <details class="fm-home-choice" id="reading-settings"><summary>浏览行为推荐 · 仅保存在当前浏览器</summary><label><input type="checkbox" id="fmBehaviorEnabled" checked> 用浏览行为改善推荐</label><p id="fmBehaviorStatus" role="status">正在读取本地阅读记录…</p><p>依据有效阅读文章的标题与内容介绍匹配具体问题，收藏与反馈权重更高；不上传阅读历史。最多保留 200 篇、90 天，旧兴趣逐渐减弱。</p><button type="button" class="fm-action" id="fmClearReading">清除阅读记录</button></details>
    <nav class="fm-settings-links" aria-label="更多发现"><a href="products.html">产品雷达 →</a><a href="paths.html">实施参考 →</a></nav>
  </dialog>
  <div id="fmNotice" role="status" hidden><span></span> <button type="button" class="fm-action">撤销</button></div>
  <div class="fm-loading" id="fmLoading" role="status">正在整理与你相关的变化…</div>
  <div class="fm-error" id="fmError" hidden>暂时无法读取最新内容。<br><button type="button">重新加载</button></div>

  <div id="fmContent" hidden>
    <section class="fm-section" id="fmMust" aria-labelledby="fmMustTitle">
      <div class="fm-section-head"><h2 id="fmMustTitle">今天优先看</h2><p>近 7 天 · 最多 3 条</p></div>
      <div class="fm-must-list" id="fmMustList"></div>
    </section>
    <div class="fm-empty" id="fmEmpty" hidden>近期没有更多与你相关的未读重点。可以查看工作参考、调整兴趣，或浏览最新资讯。</div>

    <section class="fm-section" id="fmFeed" aria-labelledby="fmFeedTitle">
      <div class="fm-section-head"><h2 id="fmFeedTitle">你关注的新收录</h2><p><span id="fmVisit">近 7 天</span> · <span id="fmNewCount">—</span> 条未读</p></div>
      <div class="fm-feed-list" id="fmFeedList"></div>
    </section>

    <section class="fm-section" id="fmWork" aria-labelledby="fmWorkTitle"><div class="fm-section-head"><h2 id="fmWorkTitle">对你的工作有用</h2><p>匹配工作任务的内容与实践参考 · <a href="cases.html">浏览案例库 →</a></p></div><div class="fm-feed-list" id="fmWorkList"></div></section>
    <section class="fm-section" aria-labelledby="fmWatchTitle">
      <div class="fm-section-head"><h2 id="fmWatchTitle">持续关注</h2><p>你的关注对象与当前覆盖</p></div>
      <div class="fm-watch-list" id="fmWatch"></div>
    </section>

    <section class="fm-section" id="fmDiscovery" aria-labelledby="fmDiscoveryTitle" hidden>
      <div class="fm-section-head"><h2 id="fmDiscoveryTitle">顺便看看</h2><p>关注范围外，最多 2 条</p></div>
      <div class="fm-discovery-list" id="fmDiscoveryList"></div>
    </section>

    <details class="fm-section"><summary>已读内容（最近排序最多 12 条）</summary><div class="fm-feed-list" id="fmReadList"></div></details>
  </div>
  <noscript><div class="fm-error">为你页面需要浏览器 JavaScript 来保存本地关注。你仍可继续浏览最新资讯和主题。</div></noscript>
</main>
<script defer src="content-affinity.js?v={hashlib.sha256(AFFINITY_ASSET.read_bytes()).hexdigest()[:12]}"></script>
<script defer src="reading-profile.js?v={hashlib.sha256(READING_ASSET.read_bytes()).hexdigest()[:12]}"></script>
<script defer src="for-me.js?v={hashlib.sha256(FOR_ME_ASSET.read_bytes()).hexdigest()[:12]}"></script>'''
    return page_shell(
        "为你 · DataHot", "只看与你相关的数据与 AI 重要变化",
        css + FOR_ME_CSS + reading_cover_css(), body, tabbar("for-me"), prefix="", active="for-me",
        indexable=False,
    )


def _safe_source_url(value):
    return sanitize_url(value)


def render_privacy_page(css):
    body = f'''
<main class="wrap privacy-page" style="padding:28px 20px 60px;max-width:760px">
  <div class="section-title"><h1>{ic("file",18)} 隐私与匿名统计</h1><span>最小化 · 可关闭 · 不跨站</span></div>
  <div class="scard" style="font-size:13.5px;color:var(--txt2);line-height:1.85">
    <p>DataHot 的匿名行为统计默认关闭，只有站点配置了 HTTPS 第一方接收端后才会启用。启用时仅记录页面类型、事件 ID、分类、来源、匿名会话与 30 天轮换的随机设备 ID。</p>
    <p style="margin-top:10px"><b>不会采集：</b>正文内容、完整搜索词、Cookie、姓名/邮箱、API Key、浏览器指纹、精确位置或跨站行为。浏览器的 Global Privacy Control / Do Not Track 会被自动尊重。</p>
    <p style="margin-top:10px"><b>搜索：</b>只记录长度区间（1–3 / 4–8 / 9+）和结果数量，不发送输入文字。</p>
    <p style="margin-top:10px"><b>本地阅读推荐：</b>有效阅读的文章 ID 与日期只保存在当前浏览器，不上传。最多保留 200 篇、90 天；后台与闲置时间不计。你可以在「为你」暂停或清除阅读记录；收藏、反馈及主动关注单独保留。换设备不会同步。</p>
    <p style="margin-top:10px"><b>音频续听</b>　音频页和文章页在当前浏览器共用倍速和收听进度，最多保留 200 篇，不上传或跨设备同步。清除本站数据会一并删除这些记录。</p>
    <p style="margin-top:10px"><b>为你、收藏与内容反馈：</b>工作任务、默认首页、关注、已读、收藏和文章反馈默认保存在本机，用于立即调整个人排序。匿名统计启用时，文章反馈只会发送事件 ID、“有用/没用”和预设原因，不发送评价文字或正文；关闭匿名统计后不上传。</p>
  </div>
  <div class="scard">
    <div data-analytics-status style="font-size:13px;color:var(--txt2);margin-bottom:12px">读取状态中…</div>
    <button class="privacy-btn" data-analytics-opt-out>关闭匿名统计并删除本机随机 ID</button>
    <button class="privacy-btn ghost" data-analytics-opt-in>恢复匿名统计</button>
  </div>
</main>'''
    return page_shell(
        "隐私与匿名统计 · DataHot", "DataHot 的隐私友好匿名统计说明与关闭开关",
        css, body, tabbar("privacy"), prefix="", active="privacy", canonical_path="privacy.html",
    )

def write_detail_pages(
    all_events, css, detail_dir=None, tts_manifest=None, site_root=SITE,
    product_cases=None, detail_css_url=None,
):
    """All events retained in latest.json keep a stable detail page."""
    detail_dir = Path(detail_dir) if detail_dir is not None else DETAIL_DIR
    detail_dir.mkdir(parents=True, exist_ok=True)
    valid_ids = set()
    tts_manifest = tts_manifest or {"items": {}}
    case_by_event_id = {
        str(product_case.get("event_id") or ""): product_case
        for product_case in (product_cases or [])
    }
    for event in all_events:
        event_id = safe_event_id(event["event_id"])
        filename = event_id + ".html"
        valid_ids.add(filename)
        (detail_dir / filename).write_text(
            render_detail(
                event, all_events, css,
                tts_item=tts_item_for_event(tts_manifest, event_id, site_root=site_root),
                product_case=case_by_event_id.get(event_id),
                site_root=site_root,
                detail_css_url=detail_css_url,
            ), encoding="utf-8",
        )
    for path in detail_dir.glob("*.html"):
        if path.name not in valid_ids:
            path.unlink()
    return valid_ids


def write_qr_assets(all_events, qr_dir=None, site_base=SITE_BASE):
    """Generate same-origin QR PNGs for every stable detail URL and remove stale assets."""
    qr_dir = Path(qr_dir) if qr_dir is not None else QR_DIR
    qr_dir.mkdir(parents=True, exist_ok=True)
    valid_ids = set()
    for event in all_events:
        event_id = safe_event_id(event["event_id"])
        filename = event_id + ".png"
        valid_ids.add(filename)
        detail_url = f'{site_base.rstrip("/")}/e/{event_id}.html'
        code = qrcode.QRCode(
            error_correction=qrcode.constants.ERROR_CORRECT_M,
            box_size=5,
            border=4,
        )
        code.add_data(detail_url)
        code.make(fit=True)
        image = code.make_image(fill_color="black", back_color="white")
        output = io.BytesIO()
        image.save(output, format="PNG", optimize=True)
        payload = output.getvalue()
        target = qr_dir / filename
        if not target.exists() or target.read_bytes() != payload:
            target.write_bytes(payload)
    for path in qr_dir.glob("*.png"):
        if path.name not in valid_ids:
            path.unlink()
    return valid_ids


RETIRED_PUBLIC_PAGES = ("classics.html", "weekly.html", "daily.html")


def remove_retired_public_pages(site_root=SITE):
    """删除已下线的公开页面，避免增量构建把旧入口重新发布。"""
    site_root = Path(site_root)
    for name in RETIRED_PUBLIC_PAGES:
        retired_page = site_root / name
        if retired_page.exists():
            retired_page.unlink()
    # Never traverse a linked archive or delete the original report data.
    archive = site_root / "weekly"
    if archive.is_dir() and not archive.is_symlink():
        for page in archive.glob("*.html"):
            if re.fullmatch(r"[0-9]{4}-W[0-9]{2}\.html", page.name):
                page.unlink()


def write_bluesky_handle_verification(site_root=SITE):
    """Publish the DID proof required for the DataHot domain handle."""
    path = Path(site_root) / ".well-known" / "atproto-did"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(BLUESKY_DID, encoding="utf-8")
    return path


def build_subscription_feed(events, generated_at):
    """Retain dated reviewed entries independently of the homepage hot window."""
    qualified = [event for event in events if is_list_eligible(event)]
    return build_atom_feed(qualified, generated_at, site_base=SITE_BASE)


def load_build_catalog(latest_path):
    """Materialize missing approved picks before all build/release checks.

    A registry-only editorial change must build the same catalog in PR checks
    and publication. Existing catalogs are untouched when no pick is missing.
    """
    payload = json.loads(Path(latest_path).read_text(encoding="utf-8"))
    present = {event.get("event_id") for event in payload["events"]}
    if editorial_pick_event_ids() - present:
        import_registered_batches(Path(latest_path))
        payload = json.loads(Path(latest_path).read_text(encoding="utf-8"))
    return payload


def main():
    SITE.mkdir(parents=True, exist_ok=True)
    remove_retired_public_pages()
    write_bluesky_handle_verification()
    if not all(asset.exists() for asset in (ANALYTICS_ASSET, CONTENT_FEEDBACK_ASSET, HOME_ASSET, AFFINITY_ASSET, READING_ASSET, FOR_ME_ASSET, FAVORITES_ASSET, DETAIL_ASSET, CASES_ASSET, TTS_ASSET, LISTENING_ASSET)):
        raise FileNotFoundError("missing browser asset")
    shutil.copyfile(THEME_ASSET, SITE / "theme.css")
    shutil.copyfile(ROOT / "pipeline/assets/navigation.js", SITE / "navigation.js")
    shutil.copyfile(ANALYTICS_ASSET, SITE / "analytics.js")
    shutil.copyfile(CONTENT_FEEDBACK_ASSET, SITE / "content-feedback.js")
    shutil.copyfile(HOME_ASSET, SITE / "home.js")
    shutil.copyfile(AFFINITY_ASSET, SITE / "content-affinity.js")
    shutil.copyfile(READING_ASSET, SITE / "reading-profile.js")
    shutil.copyfile(FOR_ME_ASSET, SITE / "for-me.js")
    shutil.copyfile(FAVORITES_ASSET, SITE / "favorites.js")
    shutil.copyfile(DETAIL_ASSET, SITE / "detail.js")
    shutil.copyfile(CASES_ASSET, SITE / "cases.js")
    shutil.copyfile(ROOT / "pipeline/assets/design-studies.js", SITE / "design-studies.js")
    shutil.copytree(ROOT / "pipeline/assets/case-media", SITE / "case-media", dirs_exist_ok=True)
    shutil.copyfile(TTS_ASSET, SITE / "tts-player.js")
    shutil.copyfile(LISTENING_ASSET, SITE / "listening.js")
    shutil.copyfile(ROOT / "pipeline/assets/audio-home.js", SITE / "audio-home.js")
    payload = load_build_catalog(SITE / "data" / "latest.json")
    all_events = payload["events"]
    date_repairs = repair_source_dates(all_events)
    topic_repairs = enrich_business_topics(all_events)
    if repair_content_metadata(all_events) or date_repairs or topic_repairs:
        # Keep raw/lite feeds, social metadata and detail pages consistent.
        with open(SITE / "data" / "latest.json", "w", encoding="utf-8") as output:
            json.dump(payload, output, ensure_ascii=False, indent=2)
            output.write("\n")
    normalize_category_labels(all_events)
    for event in all_events:
        safe_event_id(event.get("event_id"))
    product_cases = load_product_cases(events=all_events)
    design_studies = load_studies(all_events)
    qualified_events = [event for event in all_events if is_list_eligible(event)]
    gen = datetime.fromisoformat(payload["generated_at"])
    css = load_css()
    detail_css_url = write_detail_stylesheet(css, SITE)
    # 首页以发布时间为准；缺少发布时间才使用收录时间，旧文补录不冒充当天新闻。
    window = timedelta(days=HOME_WINDOW_DAYS)
    window_events = []
    for event in all_events:
        timestamp = event_timestamp(event)
        age = gen - timestamp.astimezone(TZ) if timestamp else None
        if age is not None and timedelta(0) <= age <= window:
            window_events.append(event)
    # 热点保持近 7 天；时间轴使用全部在站合格内容，避免旧洞察无法发现。
    hot_window_events = select_home_events(window_events)
    timeline_events = select_timeline_events(all_events)
    top_events = rank_hot_events(
        hot_window_events, limit=3, source_cap=2, reference_time=gen,
    )
    top_ids = [event["event_id"] for event in top_events]
    top_ranks = {event_id: rank for rank, event_id in enumerate(top_ids, 1)}
    payload["top"] = top_ids
    lite_enabled = lite_home_enabled()
    home_ranking = rank_timeline_events(
        timeline_events, page_size=DEFAULT_PAGE_SIZE,
        source_caps=FIRST_PAGE_SOURCE_CAPS, prevent_adjacent_sources=True,
    )
    home_first_page = home_ranking[:DEFAULT_PAGE_SIZE]
    lite_payload = build_lite_payload(
        all_events, payload["generated_at"], ranking=home_ranking, page_size=DEFAULT_PAGE_SIZE,
        source_badge_resolver=src_badge,
    )
    violations = find_forbidden_fields(lite_payload)
    if violations:
        raise RuntimeError(f"latest-lite.json contains forbidden body fields: {', '.join(violations[:5])}")
    lite_path = SITE / "data" / "latest-lite.json"
    lite_bytes = (json.dumps(lite_payload, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
    full_bytes = (SITE / "data" / "latest.json").stat().st_size
    if len(lite_bytes) >= full_bytes:
        raise RuntimeError(f"latest-lite.json must be smaller than latest.json ({len(lite_bytes)} >= {full_bytes})")
    lite_path.write_bytes(lite_bytes)
    lite_data_url = "data/latest-lite.json?v=" + hashlib.sha256(lite_bytes).hexdigest()[:12]
    # Keep the public object payload and all other consumers unchanged.
    column_bytes = (json.dumps(pack_lite_payload(lite_payload), ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
    (SITE / "data" / "latest-lite-columns.json").write_bytes(column_bytes)
    for_me_data_url = "data/latest-lite-columns.json?v=" + hashlib.sha256(column_bytes).hexdigest()[:12]
    reduction = round((1 - len(lite_bytes) / full_bytes) * 100, 1)
    print(f"[lite] latest.json {full_bytes:,} B → latest-lite.json {len(lite_bytes):,} B（减少 {reduction}%）")

    # ── 详情页及其同源海报二维码 ──
    valid_qr_ids = write_qr_assets(all_events)
    valid_ids = write_detail_pages(
        all_events, css, tts_manifest=load_tts_manifest(), site_root=SITE,
        product_cases=product_cases, detail_css_url=detail_css_url,
    )
    if {Path(name).stem for name in valid_qr_ids} != {Path(name).stem for name in valid_ids}:
        raise RuntimeError("detail pages and local QR assets are inconsistent")
    print(f"[qr] 本地二维码 {len(valid_qr_ids)} 个")

    # ── Agent JSON Feed：供轮询器做增量、阈值与单条推送 ──
    agent_feed_payload = build_agent_feed(
        all_events, payload["generated_at"], site_base=SITE_BASE,
    )
    agent_feed_errors = validate_agent_feed(
        agent_feed_payload, site_base=SITE_BASE, site_root=SITE,
    )
    if agent_feed_errors:
        raise RuntimeError(f"invalid Agent feed: {', '.join(agent_feed_errors[:10])}")
    agent_feed_path = SITE / "data" / "agent-feed.json"
    agent_feed_path.write_bytes(
        (json.dumps(agent_feed_payload, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
    )
    print(f"[agent-feed] schema v1 校验通过：{len(agent_feed_payload['events'])} 条")

    # ── Atom 1.0 Feed：只包含 DataHot 摘要与稳定站内详情链接 ──
    feed_path = SITE / "feed.xml"
    if feed_enabled():
        feed_payload = build_subscription_feed(all_events, payload["generated_at"])
        feed_errors = validate_atom_feed(feed_payload, site_base=SITE_BASE, site_root=SITE)
        if feed_errors:
            raise RuntimeError(f"invalid Atom feed: {', '.join(feed_errors)}")
        feed_path.write_bytes(feed_payload)
        print(f"[feed] Atom 1.0 校验通过：{feed_payload.count(b'<entry>')} 条")
    elif feed_path.exists():
        feed_path.unlink()

    # ── 主题地图 + 主题页 ──
    TOPIC_DIR.mkdir(parents=True, exist_ok=True)
    (SITE / "topics.html").write_text(
        render_topics_map(qualified_events, css, reference_time=gen), encoding="utf-8",
    )
    valid_topic_slugs = set()
    for t in TOPICS_META:
        if any(t["name"] in e.get("topics", []) for e in qualified_events):
            valid_topic_slugs.add(t["slug"] + ".html")
            (TOPIC_DIR / (t["slug"] + ".html")).write_text(
                render_topic_page(t, qualified_events, css, reference_time=gen), encoding="utf-8",
            )
    for f in TOPIC_DIR.glob("*.html"):
        if f.name not in valid_topic_slugs:
            f.unlink()

    # ── 时间轴 ──
    initial_events = home_first_page if lite_enabled else home_ranking
    days = defaultdict(list)
    for e in initial_events:
        timestamp = event_timestamp(e)
        if timestamp:
            days[timestamp.astimezone(TZ).date()].append(e)
    timeline = ""
    today = gen.astimezone(TZ).date()
    for d in sorted(days, reverse=True):
        head = f'{d.month}月{d.day}日'
        visible_head = f'今天 · {head}' if d == today else head
        info = f'星期{WEEK_CN[d.weekday()]} · {len(days[d])} 个事件'
        timeline += (f'<div class="day" data-day-key="{d.isoformat()}"><div class="day-head">'
                     f'<span class="date" data-date-base="{head}">{visible_head}</span>'
                     f'<span class="info">{info}</span></div>')
        timeline += "\n".join(
            render_card(e, top_rank=top_ranks.get(e["event_id"]), compact=True) for e in days[d]
        )
        timeline += "</div>"

    # 首页筛选顺序保持稳定；短名称只用于显示，底层筛选值继续兼容旧 URL。
    topic_fchips = render_home_filter_chips(timeline_events)
    home_config = (
        f'<meta id="homeDataConfig" data-lite-url="{lite_data_url}" '
        f'data-page-size="{DEFAULT_PAGE_SIZE}" data-total="{len(timeline_events)}" '
        f'data-top-ids="{esc(",".join(top_ids))}">'
        if lite_enabled else ""
    )
    timeline_html = f'<div id="timeline">{timeline}</div>' if lite_enabled else timeline
    load_more = (
        f'<button class="load-more" id="loadMore" type="button" '
        f'{"hidden" if len(timeline_events) <= DEFAULT_PAGE_SIZE else ""}>'
        f'加载更多（{len(home_first_page)}/{len(timeline_events)}）</button>'
        if lite_enabled else ""
    )
    home_version = hashlib.sha256(HOME_ASSET.read_bytes()).hexdigest()[:12]
    listening_version = hashlib.sha256(LISTENING_ASSET.read_bytes()).hexdigest()[:12]
    home_asset = (f'<script defer src="listening.js?v={listening_version}"></script>'
                  f'<script defer src="home.js?v={home_version}"></script>')

    page = f'''<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0, viewport-fit=cover">
<title>DataHot · AI 与数据的新变化</title>
<meta name="description" content="过滤噪音，只留 AI 与数据栈的一线实践与架构变化。中文摘要、价值说明及可追溯来源。">
<meta property="og:title" content="DataHot · AI 与数据的新变化">
<meta property="og:description" content="从 AI 与数据的新进展到真实实践，帮你判断什么值得关注。">
<meta property="og:type" content="website">
<meta property="og:url" content="{SITE_BASE}/index.html">
<meta property="og:site_name" content="DataHot · 数据领域 AI 热榜">
<meta name="twitter:card" content="summary">
<link rel="canonical" href="{SITE_BASE}/index.html">
<link rel="icon" href="favicon.ico" sizes="any">
<link rel="icon" type="image/png" sizes="32x32" href="icons/favicon-32.png">
<link rel="apple-touch-icon" href="icons/apple-touch-icon.png">
<link rel="manifest" href="icons/manifest.json">
<meta name="theme-color" content="#1a1d23">
{feed_discovery()}
{analytics_head("")}
{favorites_head("")}
{home_config}
{home_asset}
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-title" content="DataHot">
<meta name="apple-mobile-web-app-status-bar-style" content="default">
<style>{css}
{SHARED_CSS}
{reading_cover_css()}
#ptr{{position:fixed;top:0;left:0;right:0;height:0;overflow:hidden;display:flex;align-items:flex-end;justify-content:center;background:var(--bg);z-index:60;transition:height .12s ease-out}}
#ptr span{{font-size:12.5px;color:var(--sub);padding-bottom:8px}}
</style></head><body class="has-sb home-page" data-page="home">
{sidebar("home", gen)}
<div id="ptr"><span>下拉刷新</span></div>
<header class="home-header"><div class="wrap nav">
  {render_home_brand_update(gen)}
  <a class="tab d-only" href="topics.html" style="text-decoration:none">{ic("map",14)} 主题</a>
  <a class="tab d-only" href="sources.html" style="text-decoration:none">{ic("rss",14)} 信源</a>
</div></header>

<div class="wrap"><div class="layout"><main>
  <h1 id="homeTitle">AI 与数据资讯</h1>
  <section class="timeline-panel" aria-label="资讯时间轴">
  {render_timeline_toolbar()}
  {topic_fchips}
  {timeline_html}
  {load_more}
  </section>
</main>
</div></div>

{site_footer()}
<button id="backToTop" class="back-to-top" type="button" aria-label="回到顶部" title="回到顶部" aria-hidden="true" tabindex="-1"><span aria-hidden="true">↑</span></button>
{tabbar("home")}

<script>
if(!document.getElementById('homeDataConfig')){{
function applyFilter(pred){{
  let total=0;
  document.querySelectorAll('.item').forEach(el=>{{
    const show=pred(el);el.style.display=show?'':'none';if(show)total++;
  }});
  document.querySelectorAll('.day').forEach(d=>{{
    const all=d.querySelectorAll('.item');
    const vis=Array.from(all).filter(el=>el.style.display!=='none');
    d.style.display=vis.length?'':'none';
    const info=d.querySelector('.info');
    if(info){{
      if(!info.dataset.base)info.dataset.base=info.textContent;
      info.textContent=(vis.length<all.length)?info.dataset.base+' · 筛选后 '+vis.length:info.dataset.base;
    }}
  }});
  const rc=document.getElementById('rCount');
  if(rc)rc.textContent=total;
  const tools=document.getElementById('filterTools');
  if(tools)tools.hidden=!qEl.value&&!document.querySelector('.fchip.on:not([data-topic="all"])');
}}
// 主题筛选条（支持再点取消）
document.querySelectorAll('.home-filters .fchip').forEach(c=>c.addEventListener('click',()=>{{
  const wasOn=c.classList.contains('on');
  document.querySelectorAll('.home-filters .fchip').forEach(x=>{{x.classList.remove('on');x.setAttribute('aria-pressed','false');}});
  if(!wasOn&&c.dataset.editorial==='true'){{
    c.classList.add('on');
    c.setAttribute('aria-pressed','true');
    applyFilter(el=>el.dataset.editorial==='true');
  }}else if(!wasOn&&c.dataset.topic!=='all'){{
    c.classList.add('on');
    c.setAttribute('aria-pressed','true');
    if(c.dataset.category)applyFilter(el=>el.dataset.cat===c.dataset.category);
    else{{const t=c.dataset.topic;applyFilter(el=>(el.dataset.topics||'').split('|').includes(t));}}
  }}else{{
    document.querySelector('[data-topic="all"]').classList.add('on');
    document.querySelector('[data-topic="all"]').setAttribute('aria-pressed','true');
    applyFilter(()=>true);
  }}
}}));
const qEl=document.getElementById('q'),qClear=document.getElementById('qClear');
function doSearch(){{
  const q=qEl.value.toLowerCase();
  if(qClear)qClear.style.display=q?'':'none';
  applyFilter(el=>el.textContent.toLowerCase().includes(q));
}}
qEl.addEventListener('input',doSearch);
document.getElementById('filterReset').addEventListener('click',()=>{{
  qEl.value='';
  if(qClear)qClear.style.display='none';
  document.querySelector('.fchip[data-topic="all"]').click();
  qEl.focus();
}});
if(qClear)qClear.addEventListener('click',()=>{{qEl.value='';doSearch();}});
// 整卡可点：进入站内详情页
document.querySelectorAll('.item,.hot').forEach(el=>{{
  el.addEventListener('click',e=>{{
    if(e.target.closest('a,button,details,summary')) return;
    const url=el.dataset.link;
    if(url) location.href=url;
  }});
}});
}}
// 移动端下拉刷新
(function(){{
  const ind=document.getElementById('ptr');
  let startY=null,dy=0;
  const THRESH=72;
  window.addEventListener('touchstart',e=>{{
    startY=(window.scrollY<=0)?e.touches[0].clientY:null;
    dy=0;
  }},{{passive:true}});
  window.addEventListener('touchmove',e=>{{
    if(startY===null) return;
    dy=e.touches[0].clientY-startY;
    if(dy<=0||window.scrollY>0){{ind.style.height='0px';return;}}
    if(dy>8&&e.cancelable) e.preventDefault();
    const h=Math.min(dy*0.5,THRESH+20);
    ind.style.height=h+'px';
    ind.firstElementChild.textContent=dy>THRESH?'松开刷新':'下拉刷新';
  }},{{passive:false}});
  window.addEventListener('touchend',()=>{{
    if(dy>THRESH){{
      ind.firstElementChild.textContent='刷新中…';
      location.reload();
    }}else{{
      ind.style.height='0px';
    }}
    startY=null;dy=0;
  }},{{passive:true}});
}})();
</script>
</body></html>'''

    page = finalize_html_security(page)
    audio_records = audio_catalog(all_events, load_tts_manifest(), SITE)
    changes, week_ids = reader_brief.selection(hot_window_events, audio_records, gen)
    weekly_selection = reader_brief.render_selection(changes, week_ids, gen)
    audio_version = hashlib.sha256((ROOT / "pipeline/assets/audio-home.js").read_bytes()).hexdigest()[:12]
    audio_page = page_shell(
        "音频 · DataHot", "用听的理解 AI 与数据的新变化。已发布的原文选读、正文朗读和摘要，点开就听。",
        css + AUDIO_RANGE_CSS + (ROOT / "pipeline/assets/audio-home.css").read_text(encoding="utf-8"),
        audio_body(audio_records, audio_version, hashlib.sha256(TTS_ASSET.read_bytes()).hexdigest()[:12],
                   week_ids=week_ids, listening_version=listening_version),
        tabbar("audio"), active="audio", canonical_path="audio.html",
    )
    (SITE / "audio.html").write_text(audio_page, encoding="utf-8")
    print(f"[audio] 可播放音频 {len(audio_records)} 篇")
    (SITE / "sources.html").write_text(render_sources_page(timeline_events, payload, css), encoding="utf-8")
    (SITE / "cases.html").write_text(render_cases_page(product_cases, all_events, css, design_studies, site_root=SITE), encoding="utf-8")
    study_css = css + (ROOT / "pipeline/assets/design-studies.css").read_text(encoding="utf-8")
    (SITE / "cases").mkdir(exist_ok=True)
    for study in design_studies:
        study_html = page_shell(
            study["product"] + " · " + study["title"] + " · DataHot",
            study["problem"], study_css,
            render_study_body(study, design_studies, all_events, ic("heart", 18)),
            tabbar("cases", "../"), prefix="../", active="cases",
            canonical_path=study_path(study),
        )
        (SITE / study_path(study)).write_text(study_html, encoding="utf-8")
    upgraded_case_ids = {study.get("event_id") for study in design_studies}
    reference_cases = [case for case in product_cases if case["event_id"] not in upgraded_case_ids]
    reference_events = {event["event_id"]: event for event in all_events}
    for case in reference_cases:
        reference_html = page_shell(
            case["product"] + " · 设计案例 · DataHot", case["user_problem"], study_css,
            render_reading_body(case, reference_events[case["event_id"]], ic("heart", 18)),
            tabbar("cases", "../"), prefix="../", active="cases", canonical_path=reading_path(case),
        )
        (SITE / reading_path(case)).write_text(reference_html, encoding="utf-8")
    (SITE / "cases/compare.html").write_text(page_shell(
        COMPARISON_TITLE + " · DataHot", "比较 Metabase、Wren Classic 与 SageMaker 的修改、核验与恢复操作。",
        study_css, render_comparison_body(design_studies, all_events),
        tabbar("cases", "../"), prefix="../", active="cases", canonical_path="cases/compare.html",
    ), encoding="utf-8")
    (SITE / "hot.html").write_text(
        render_hot_page(hot_window_events, css, reference_time=gen, selection_html=weekly_selection), encoding="utf-8",
    )
    favorite_data_url = lite_data_url if lite_enabled else "data/latest.json"
    (SITE / "favorites.html").write_text(render_favorites_page(css, favorite_data_url), encoding="utf-8")
    (SITE / "for-me.html").write_text(render_for_me_page(css, for_me_data_url), encoding="utf-8")
    research_paths = write_research_pages(all_events, product_cases, design_studies, css)
    (SITE / "privacy.html").write_text(render_privacy_page(css), encoding="utf-8")
    (SITE / "agent.html").write_text(
        page_shell(
            "接入 Agent · DataHot",
            "安装 DataHot Skill，让支持 Skills 的 Agent 持续读取最新数据与 AI 资讯。",
            css + AGENT_PAGE_CSS,
            render_agent_body(),
            tabbar("agent"),
            active="agent",
            canonical_path="agent.html",
        ),
        encoding="utf-8",
    )
    publish_skill_bundle(ROOT / "skills" / "datahot-news", SITE / "datahot-skill")

    out = SITE / "index.html"
    out.write_text(page, encoding="utf-8")
    sitemap_paths = public_sitemap_paths(
        valid_ids, valid_topic_slugs,
    )
    sitemap_paths = (*sitemap_paths, "audio.html", *research_paths, *(study_path(study) for study in design_studies),
                     *(reading_path(case) for case in reference_cases), "cases/compare.html")
    sitemap_day = gen.astimezone(TZ).date().isoformat()
    sitemap_lastmod = {path: sitemap_day for path in sitemap_paths}
    for study in design_studies:
        sitemap_lastmod[study_path(study)] = study["observed_at"]
    for case in reference_cases:
        sitemap_lastmod[reading_path(case)] = case["observed_at"]
    sitemap_lastmod["cases/compare.html"] = max(study["observed_at"] for study in design_studies)
    for event in all_events:
        detail_path = f'e/{safe_event_id(event["event_id"])}.html'
        if detail_path in sitemap_lastmod:
            sitemap_lastmod[detail_path] = sitemap_date(
                event.get("first_seen") or event.get("published"), sitemap_day,
            )
    sitemap_count = write_search_discovery(
        SITE, sitemap_paths, site_base=SITE_BASE,
        lastmod_by_path=sitemap_lastmod,
    )
    print(f"[seo] sitemap.xml + robots.txt 校验通过：{sitemap_count} 个规范 URL")
    indexnow_key = write_indexnow_key_file(SITE)
    print(f"[seo] IndexNow 域名验证文件校验通过：{indexnow_key.name}")
    broken = check_site_links(SITE)
    if broken:
        print(f"[links] 构建失败：发现 {len(broken)} 个失效本地引用")
        print(format_broken_links(broken, SITE))
        raise RuntimeError("generated site contains broken local links")
    print("[links] 本地 href/src 100% 有效")
    print(f"[render] 首页 ({len(page.encode('utf-8')):,} B) + 详情页 {len(valid_ids)} 个")

if __name__ == "__main__":
    main()
