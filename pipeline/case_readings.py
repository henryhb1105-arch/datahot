"""Image-first reading for existing cases without inventing a walkthrough.

Each view reuses the curated case and cached source figures. Figure order is a
reading order (representative figure first), never evidence of an action flow.
"""
from __future__ import annotations

import json
import re
from datetime import date
from urllib.parse import quote

from design_studies import esc, https_url, viewer_markup, versioned_script
from product_cases import find_case_hero
from case_labels import label_for
from case_view import Frame, gallery, icon, view_header


def reading_path(case):
    identifier = str(case.get("event_id", ""))
    if not re.fullmatch(r"[a-f0-9]{12}", identifier):
        raise ValueError("invalid reference case id")
    return f"cases/case-{identifier}.html"


def material_type(case):
    return {
        "c93bfa7909b8": "架构/方法参考",
        "6c6fc36a363b": "架构/方法参考",
        "bd501c61d0f5": "官方示意",
        "c90518881d01": "官方示意",
        "83357b7d65a2": "社区实操截图",
    }.get(case["event_id"], "产品截图")


def reading_figures(case, event):
    hero = find_case_hero(event, case)
    if hero is None:
        raise ValueError("reference case requires its curated hero")
    pattern = re.compile(r"\.\./media/" + re.escape(case["event_id"]) + r"/[a-zA-Z0-9_-]+\.(?:png|jpe?g|webp)$")
    figures, seen = [], set()
    heading, paragraph = "", ""
    for block in event.get("content_blocks", []):
        if block.get("type") == "heading":
            heading = str(block.get("text") or "")
            paragraph = ""
        elif block.get("type") == "paragraph":
            paragraph = str(block.get("text") or "")
        if block.get("type") != "figure" or not pattern.fullmatch(str(block.get("cached_src", ""))):
            continue
        if block["cached_src"] in seen:
            continue
        seen.add(block["cached_src"])
        caption = str(block.get("caption") or block.get("alt") or "").strip()
        if re.fullmatch(r"(?:image|img)?[\w-]*\.(?:png|jpg|webp)", caption, re.I):
            caption = ""
        figures.append({**block, "reading_caption": caption, "reading_heading": heading,
                        "reading_context": paragraph[:360] + ("…" if len(paragraph) > 360 else "")})
    figures.sort(key=lambda figure: figure["id"] != hero["id"])
    if not figures or figures[0]["id"] != hero["id"]:
        raise ValueError("reference hero has an unsafe media path")
    return figures


def reference_sources(event):
    sources, seen = [], set()
    for item in event.get("items", []):
        url = item.get("link") or item.get("url")
        if https_url(url) and url not in seen:
            sources.append({"url": url, "title": item.get("source") or item.get("title") or "原文来源"})
            seen.add(url)
    if not sources:
        raise ValueError("reference case requires a public source")
    return sources


# Keys are immutable cached figure IDs, not positions in a changing article.
FLEET_VIEWS = {
    "b-871709e2466e": ("车队总览", "731 条记录，涉及多少辆车？",
                       "饼图里标红的是高风险记录。同一辆车可能多次上报，按车辆编号去重后才知道有多少辆车。"),
    "b-9a3cb5989f46": ("风险分布", "找出高风险记录",
                       "车队的 25,000 条遥测记录按风险分成三组。红色部分占比约 2.9%，应优先复查。"),
    "b-fc074fdd0c86": ("使用强度", "对比不同使用强度",
                       "对比不同使用强度下的风险分布，找到需要优先复查的车辆群体。"),
    "b-e02717821797": ("风险线索", "核查长时间运行的影响",
                       "把运行时长和故障风险放到一张散点图上。两者的相关性可以提示检查方向，不能单独证明故障原因。"),
}


def reading_gallery(case, figures, source, site_root):
    identifier = case["event_id"]
    featured = FLEET_VIEWS if identifier == "80834225a78b" else {}
    originals = {figure["id"]: (n, figure) for n, figure in enumerate(figures, 1)}
    if featured and not featured.keys() <= originals.keys():
        raise ValueError("fleet analysis requires its reviewed source figures")
    ordered = [originals[key] for key in featured]
    ordered.extend((n, f) for n, f in enumerate(figures, 1) if f["id"] not in featured)
    frames = []
    for number, figure in ordered:
        caption = figure["reading_caption"]
        src = figure["cached_src"]
        if figure["id"] in featured:
            name, title, body = featured[figure["id"]]
            observed = date.fromisoformat(case["observed_at"])
            checked = f"{observed.year} 年 {observed.month} 月 {observed.day} 日核对"
            note = f'''<div class="bottomnote"><h2>从看板到检修</h2>
  <p>原教程用车辆遥测数据演示了风险分析。要用于实际调度，还需连接车辆档案和维修工单。</p>
  <a href="{esc(source["url"])}" target="_blank" rel="noopener noreferrer">{esc(source["title"].split("（")[0])} · {checked}{icon("external", 14)}</a></div>'''
            frames.append(Frame(number, src, name, title, f"<p>{esc(body)}</p>",
                                "把车辆数和异常次数分开展示。调度员先看哪些车反复出现异常，再安排检修。",
                                note, f"车队预测性维护看板 · {name}"))
            continue
        source_url = figure.get("source_url") if https_url(figure.get("source_url")) else source["url"]
        note = (f'<div class="bottomnote"><a href="{esc(source_url)}" target="_blank" rel="noopener noreferrer">'
                f'{esc(material_type(case))} · {esc(source["title"])}{icon("external", 14)}</a></div>')
        if number == 1:
            name = "界面总览" if material_type(case) == "产品截图" else "概览"
            title, body, insight = "要解决的问题", case["user_problem"], case["takeaways"][0]
        else:
            name = f"配图 {number}"
            title = caption if caption and len(caption) <= 32 else name
            body = figure["reading_context"] or (caption if title != caption else "")
            if not body:
                body = "原文未单独提供图注，可结合原文阅读。"
            insight = ""
        frames.append(Frame(number, src, name, title, f"<p>{esc(body)}</p>", insight, note,
                            caption or case["product"] + " · " + name))
    return gallery(frames, group="case-" + identifier, site_root=site_root, highlights=len(featured))



def render_reading_body(case, event, bookmark_icon, *, site_root=None):
    identifier = case["event_id"]
    figures, sources = reading_figures(case, event), reference_sources(event)
    snapshot = {"event_id": identifier, "title": case["product"], "summary": case["takeaways"][0],
                "source": sources[0]["title"], "category": "product", "topics": ["产品设计", *case["design_questions"]],
                "original_url": sources[0]["url"], "detail_path": reading_path(case)}
    label = label_for(case)
    snapshot["title"] = f"{label.product} · {label.title}"
    view = reading_gallery(case, figures, sources[0], site_root)
    blocks = []
    for title, field in (("公开材料说明", "official_facts"), ("DataHot 解读", "datahot_interpretation"),
                         ("功能模块", "modules"), ("交互方式 · 案例整理", "interactions"),
                         ("可以借鉴", "takeaways"), ("收益与代价", "tradeoffs")):
        items = ''.join(f'<li>{esc(value)}</li>' for value in case[field])
        blocks.append(f'<article><h3>{title}</h3><ul>{items}</ul></article>')
    limits = ' '.join(case['limitations'])
    source_links = ''.join(f'<li><a href="{esc(source["url"])}" target="_blank" rel="noopener noreferrer">{esc(source["title"])} ↗</a></li>' for source in sources)
    questions = ''.join(f'<a href="../cases.html?question={quote(question)}">{esc(question)}</a>' for question in case['design_questions'])
    context = esc(json.dumps({"topics": ["产品设计"], "source": case["product"]}, ensure_ascii=False))
    return f'''<main class="wrap study-page study-reference case-view" data-study-page data-step-label="配图" data-event-id="{identifier}">
  {view_header(label, snapshot, bookmark_icon)}
  {view}
  <div class="case-support">
  <p class="study-version">配图不代表一次连续操作。材料核对于 {esc(case['observed_at'])} · <a href="../e/{identifier}.html">阅读完整原文 →</a></p>
  <section class="study-lessons study-reference-details"><h2>设计拆解</h2><div>{''.join(blocks)}</div></section>
  <p class="study-limits"><b>适用边界</b>{esc(limits)}</p><nav class="study-question-links" aria-label="相关设计问题">{questions}</nav>
  <section class="study-sources"><h2>资料出处</h2><ul>{source_links}</ul><a href="../e/{identifier}.html">阅读站内原文 →</a></section>
  <section class="study-feedback content-feedback" data-content-feedback data-feedback-kind="design" data-event-id="{identifier}" data-feedback-context="{context}" aria-label="案例反馈"><h2>对你的产品设计有帮助吗？</h2><div><button type="button" data-feedback-value="useful" aria-pressed="false">有帮助</button><button type="button" data-feedback-value="not_useful" aria-pressed="false">帮助不大</button></div><p data-feedback-status aria-live="polite">反馈与收藏分开保存在当前设备。</p></section>
  </div>
</main>{viewer_markup()}<script defer src="{versioned_script('design-studies.js', '../')}"></script><script defer src="../content-feedback.js"></script>'''
