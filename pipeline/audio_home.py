"""A listen-first catalog over already published, locally verified narration assets."""
import html
import json
import math
import re
from pathlib import Path
from urllib.parse import urlsplit

from article_time import article_time, fmt_date
from cover_art import listening_art
from taxonomy import business_topics
from talk_preview import is_talk_preview, is_untranslated

AUDIO_PATH = re.compile(r"^audio/\d{4}/\d{2}/[a-f0-9]{12}-[a-f0-9]{12,64}\.mp3$")
MODE_LABELS = {"full": "正文朗读", "excerpt": "原文选读", "summary": "摘要朗读"}
PAGE_SIZE = 20
# The subject of the story matters more than its platform, vendor or format.
# Older items often only have a technology topic, even for a business case.
BUSINESS_TITLE = re.compile(
    r"复购|客户留存|客户流失|竞品监控|竞品自动监控|品牌营销|销售线索|电商运营|"
    r"智能制造|质量报表|工业质检|工厂.{0,5}看板|陆港|物流配送|库存预测|"
    r"业务决策|业务问题到|一线业务|业务自助|数据资源入表|金融机构|金融行业|银行业|信贷|保险理赔"
)
INDUSTRY_TITLE = re.compile(
    r"市场分析|全景报告|厂商评估|国际标准|评估.{0,10}平台|爱分析报告|"
    r"规模化应用卡在哪|AI原生组织|企业AI下一关"
)


def audio_category(event):
    title = str(event.get("zh_title") or event.get("title") or "")
    if business_topics(event) or BUSINESS_TITLE.search(title):
        return "business"
    if event.get("category") == "insight" or INDUSTRY_TITLE.search(title):
        return "industry"
    return "technology"


def original_url(value):
    if not isinstance(value, str) or re.search(r'[\s\x00-\x1f\x7f\\]', value):
        return ""
    try:
        url = urlsplit(value)
        if url.scheme in ("http", "https") and url.hostname and url.username is None:
            _ = url.port  # reject invalid ports
            return value
    except ValueError:
        pass
    return ""


def article_info(event, primary):
    stamp = article_time(event)
    day = "原文 " if event.get("published") else "收录 "
    return {
        "original": original_url(primary.get("link")), "date": stamp.day,
        "dateLabel": day + stamp.day if stamp.day and not event.get("source_date_label") else stamp.full,
        "dateInfo": stamp.full, "displayDate": stamp.compact,
        "dateNote": bool(event.get("source_date_label") or not stamp.day),
    }


def catalog(events, manifest, site_root):
    records = []
    for event in events:
        event_id = str(event.get("event_id") or "")
        item = manifest.get("items", {}).get(event_id)
        if not isinstance(item, dict) or item.get("status") != "ready":
            continue
        path = str(item.get("audio_path") or "")
        if not AUDIO_PATH.fullmatch(path) or not (Path(site_root) / path).is_file():
            continue
        try:
            duration = float(item.get("duration_seconds") or 0)
        except (TypeError, ValueError):
            continue
        if not math.isfinite(duration) or duration <= 0:
            continue
        title = str(event.get("zh_title") or event.get("title") or "").strip()
        if not title or not re.fullmatch(r"[a-f0-9]{12}", event_id):
            continue
        items = event.get("items") or []
        primary = next((entry for entry in items if entry.get("id") == event.get("primary_item_id")), None) or (items[0] if items else {})
        mode = item.get("narration_mode")
        mode = mode if mode in MODE_LABELS else "summary"
        generated = str(item.get("generated_at") or "")
        try:
            recording = "音频生成 " + fmt_date(generated) if generated else ""
        except (ValueError, OverflowError):
            recording = ""
        # Editorial audio headline. Keep the original for search and the article.
        short = "Snowflake CEO 谈企业智能体的边界" if event_id == "0de66765cb34" else ""
        records.append({
            **({"shortTitle": short} if short else {}),
            "id": event_id, "title": title, "category": audio_category(event),
            "scenes": business_topics(event),
            "summary": str(event.get("zh_summary") or event.get("reason") or "").strip(),
            "source": str(primary.get("source") or "DataHot"),
            **article_info(event, primary),
            "preview": is_talk_preview(event), "untranslated": is_untranslated(event),
            "duration": round(duration), "mode": mode, "modeLabel": MODE_LABELS[mode],
            "audio": path, "href": "e/" + event_id + ".html",
            "generated": generated, "recording": recording,
        })
    return sorted(records, key=lambda item: (
        0 if item.get("preview") else 1, item["date"], item["generated"], item["id"],
    ), reverse=True)


def time_label(duration):
    seconds = max(0, int(duration))
    return f"{seconds // 60}:{seconds % 60:02d}"


CATEGORIES = {'business': '业务应用', 'technology': '技术实现', 'industry': '行业观察'}


def cover_name(item):
    if item['category'] != 'technology':
        return item['category']
    if re.search(r'agent|智能体', item['title'], re.I):
        return 'agents'
    # The first hex digit is stable across filtering, playback and new releases.
    return 'ribbons' if re.match(r'^[13579bdf]', item['id'], re.I) else 'technology'


def explore(records):
    # Pick one distinct non-preview per topic after the lead. Retain the
    # chronological catalog for search, category filters and the full list.
    if not records or records[0].get('preview'):
        return records
    picked = {}
    for item in records[1:]:
        if not item.get('preview'):
            picked.setdefault(item['category'], item)
    topics = [picked[key] for key in CATEGORIES if key in picked]
    return [records[0], *topics, *(item for item in records[1:] if item not in topics)]


def row(item, index=0):
    e = html.escape
    lead = index == 0 and not item.get('preview')
    category = item['category']
    title = item.get('shortTitle') if lead and item.get('shortTitle') else item['title']
    # Keep clauses together if they fit. CSS still wraps long clauses and narrow screens.
    headline = e(title)
    if '：' in title:
        parent, _, child = title.partition('：')
        headline = f'<span>{e(parent)}：</span><span>{e(child)}</span>'
    label = CATEGORIES[category]
    stamp = (f'<time datetime="{e(item["date"])}" title="{e(item["dateInfo"])}" aria-label="{e(item["dateInfo"])}">{e(item["displayDate"])}</time>' if item.get('date') else '')
    if item.get("dateNote"):
        stamp = f'<span class="audio-date-note">{e(item["displayDate"])}</span>'
    tooltip = f' title="{e(item["recording"])}"' if item.get("recording") else ""
    duration = time_label(item['duration'])
    kicker = (f'<div class="audio-kicker"><strong>今日精选</strong><span>{label}</span><span>{duration}</span></div>'
              if lead else '')
    dial = '<svg class="audio-dial" aria-hidden="true" viewBox="-80 -80 160 160"><use href="#radio-dial"/></svg>' if lead else ''
    name, mark, suffix = item['source'].partition('（')
    detail = f'<span class="audio-source-detail">{e(mark + suffix)}</span>' if mark else ''
    source = f'<span class="audio-source">{e(name)}{detail}</span>'
    original = original_url(item.get("original"))
    if original:
        source = (
            f'<a class="audio-original" href="{e(original)}" target="_blank" rel="noopener noreferrer" '
            f'aria-label="{e(item["source"])}原文：{e(item["title"])}">'
            f'{source}<span class="audio-source-short">原文</span> ↗</a>'
        )
    return f'''<li class="audio-row{' audio-lead' if lead else ''}" data-audio-id="{e(item['id'])}">
  <svg class="audio-cover" aria-hidden="true" viewBox="0 0 100 100" preserveAspectRatio="xMidYMid slice"><use href="#art-{cover_name(item)}"/></svg>
  <button class="audio-row-play" type="button" data-audio-play="{e(item['id'])}" aria-label="播放：{e(item['title'])}" aria-pressed="false"><span class="audio-play-symbol" aria-hidden="true">▶</span>{dial}</button>
  <div class="audio-row-copy">{kicker}<h2><a href="{e(item['href'])}" aria-label="{e(item['title'])}">{headline}</a></h2>
    <p class="audio-description">{e(item['summary'])}</p>
    <div class="audio-row-meta"><span class="audio-topic">{label}</span><span class="audio-duration"{tooltip}>{duration}</span><span>{e(item['modeLabel'])}</span>{'<span>正文未翻译</span>' if item.get('untranslated') else ''}{stamp}{source}{'<span>会议预告</span>' if item.get('preview') else ''}</div>
  </div>
</li>'''


def body(records, asset_version, player_version="", *, week_ids=(), listening_version=""):
    e = html.escape
    data = json.dumps(records, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c").replace("&", "\\u0026").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
    ordered = explore(records)
    rows = [row(item, i) for i, item in enumerate(ordered[:PAGE_SIZE])]
    lead = rows.pop(0) if rows and not ordered[0].get('preview') else ''
    listing = "".join(rows)
    positions = {item["id"]: i for i, item in enumerate(ordered)}
    order = ",".join(str(positions[item["id"]]) for item in records)
    return f'''<div class="audio-layout wrap">
<main class="audio-home" id="audioHome" data-order="{order}" data-week="{e(",".join(week_ids))}">
  {listening_art()}
  <header class="audio-heading">
    <h1><span class="audio-masthead" aria-hidden="true">DataHot</span><span class="audio-heading-label">音频</span></h1><span id="audioCount" role="status" aria-live="polite">{len(records)} 篇</span>
    <button type="button" id="audioSearchToggle" aria-label="搜索音频" aria-expanded="false" aria-controls="audioSearchPanel">
      <svg aria-hidden="true" width="21" height="21" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="10.5" cy="10.5" r="7"/><path d="m16 16 5 5"/></svg>
    </button>
    <button type="button" id="audioModeToggle" aria-label="筛选朗读类型" aria-expanded="false" aria-controls="audioSearchPanel">
      <svg aria-hidden="true" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><path d="M2 6h19M2 17h19M15 3v6M7 14v6"/></svg>
    </button>
  </header>
  <ul class="audio-stage" id="audioStage" aria-label="今日精选">{lead}</ul>
  <section class="audio-library" aria-label="音频列表">
    <div class="audio-library-head">
      <div class="audio-filters" role="group" aria-label="内容分类">
        <button type="button" data-audio-category="all" aria-pressed="true">全部</button>
        <button type="button" data-audio-category="business" aria-pressed="false">业务应用</button>
        <button type="button" data-audio-category="technology" aria-pressed="false">技术实现</button>
        <button type="button" data-audio-category="industry" aria-pressed="false">行业观察</button>
      </div>
    </div>
    <div id="audioSearchPanel">
      <div class="audio-search">
        <label for="audioSearch">搜索音频</label><input id="audioSearch" type="search" placeholder="搜索音频" autocomplete="off" enterkeyhint="search" aria-controls="audioList">
        <select id="audioMode" aria-label="朗读类型" aria-controls="audioList"><option value="all">全部朗读</option><option value="source">原文朗读</option><option value="summary">摘要朗读</option></select>
      </div>
    </div>
    <button type="button" id="audioClear" hidden aria-label="清除搜索与朗读类型"><span></span><span aria-hidden="true">×</span></button>
    <div id="audioSelection" hidden>
      <strong id="audioSelectionName"></strong><span id="audioSelectionTime"></span>
      <button type="button" id="audioPlaySelection">播放全部</button>
      <button type="button" id="audioResetSelection" aria-label="退出听单">×</button>
    </div>
    <div id="audioScenes" role="group" aria-label="业务专题" hidden></div>
    <ul class="audio-list" id="audioList" aria-label="精选和主题之后，按原文或收录日期从新到旧排列，会议预告置后">{listing}</ul>
    <p class="audio-empty" id="audioEmpty" {'hidden' if records else ''}>暂时没有可播放的音频。<a href="index.html">先读最新资讯</a></p>
    <button class="audio-more" id="audioMore" type="button" {'hidden' if len(records) <= PAGE_SIZE else ''}>加载更多</button>
    <noscript><p>启用 JavaScript 后可在这里播放、搜索和连续收听。你也可以打开文章，使用详情页的朗读入口。</p></noscript>
  </section>
</main>
<section class="audio-dock" id="audioDock" aria-label="当前播放" hidden>
  <svg class="audio-cover" aria-hidden="true" viewBox="0 0 100 100" preserveAspectRatio="xMidYMid slice"><use id="audioArtwork"/></svg>
  <div class="audio-dock-inner">
    <button type="button" id="audioExpand" aria-label="展开播放控制" aria-expanded="false" aria-controls="audioBack audioRate audioTimeline">
      <span id="audioMiniTitle"></span>
      <svg aria-hidden="true" width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="m6 15 6-6 6 6"/></svg>
    </button>
    <div class="audio-now">
      <div class="audio-kicker"><strong id="audioState"></strong><span id="audioCategory"></span><span id="audioLength"></span></div>
      <a id="audioNowTitle" href="index.html"></a>
      <p class="audio-description" id="audioSummary"></p>
      <div class="audio-credit"><span id="audioClock"></span><span id="audioNarration"></span><span id="audioOrigin"></span></div>
      <div id="audioStatus" role="status" aria-live="polite"></div>
    </div>
    <div class="audio-timeline" id="audioTimeline">
      <span id="audioElapsed">0:00</span>
      <input autocomplete="off" id="audioProgress" type="range" min="0" max="1" value="0" step="1" aria-label="播放进度">
      <span id="audioDuration">0:00</span>
    </div>
    <div class="audio-controls">
      <button type="button" id="audioBack" aria-label="后退15秒" title="后退15秒">
        <svg aria-hidden="true" width="32" height="32" viewBox="0 0 32 32">
          <path d="M11 2.5 6 7l5 4 M6 7h10a11 11 0 1 1-10.8 9" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>
          <text x="16" y="22" text-anchor="middle" fill="currentColor" font-size="12" font-weight="bold">15</text>
        </svg>
      </button>
      <button type="button" id="audioToggle" aria-label="播放" class="audio-main-play"><span id="audioToggleLabel">播放</span><svg class="audio-dial" aria-hidden="true" viewBox="-80 -80 160 160"><use href="#radio-dial"/></svg></button>
      <button type="button" id="audioNext" aria-label="播放下一篇" title="播放下一篇"><svg aria-hidden="true" width="24" height="24" viewBox="0 0 24 24" fill="currentColor"><path d="M5 4v16l12-8z"/><rect x="17" y="4" width="2.5" height="16" rx="1.25"/></svg></button>
      <select autocomplete="off" id="audioRate" aria-label="播放速度" title="播放速度"><option value="1">1×</option><option value="1.2">1.2×</option><option value="1.5">1.5×</option><option value="2">2×</option></select>
    </div>
    <audio id="audioElement" preload="none"></audio>
  </div>
</section>
</div>
<script type="application/json" id="audioCatalog">{data}</script>
<script defer src="tts-player.js?v={e(player_version)}"></script>
<script defer src="listening.js?v={e(listening_version)}"></script>
<script defer src="audio-home.js?v={e(asset_version)}"></script>'''
