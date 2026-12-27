"""Build a single catalogue shared by the featured and filtered views."""
from __future__ import annotations

import html
import json
from typing import NamedTuple

from case_labels import LABELS, CASE_CATEGORIES, CaseLabel, label_for
from case_readings import material_type, reading_figures, reading_path
from design_studies import library_records, resolved_steps, study_path
from image_derivatives import responsive_image

FEATURED = (8, 16, 2)
HEADLINE = 17
# The second CoWork image is the scheduling form, independent of article order.
SCHEDULE_FORM = "b-fcd8c546e5e5"


class CatalogEntry(NamedTuple):
    case: dict
    event: dict
    label: CaseLabel
    href: str
    src: str
    material: str
    schedule_src: str = ""


def catalog_entries(product_cases, events, studies):
    cases, event_map = library_records(product_cases, events, studies)
    entries = []
    for case in cases:
        event = event_map[case["event_id"]]
        label = label_for(case)
        study = case.get("study")
        schedule = ""
        if study:
            steps = resolved_steps(study, events)
            preview_step = label.step if label.number else study["hero_step"]
            src = steps[preview_step - 1]["src"]
            href = study_path(study)
            material = study["material_type"]
        else:
            figures = reading_figures(case, event)
            src = figures[0]["cached_src"].removeprefix("../")
            href = reading_path(case)
            material = material_type(case)
            if label.number == HEADLINE:
                schedule = next((f["cached_src"].removeprefix("../") for f in figures if f["id"] == SCHEDULE_FORM), "")
        entries.append(CatalogEntry(case, event, label, href, src, material, schedule))

    # Keep the homepage and the business list in editorial order. No DOM copies.
    priority = (*FEATURED, 9, 18, 15)
    return sorted(entries, key=lambda row: priority.index(row.label.number) if row.label.number in priority
                  else len(priority) + (row.label.number or len(LABELS) + 1))


def cover_image(entry, site_root, priority=False):
    """Scale the full local screenshot. The separate viewer links to the original."""
    src = entry.src
    alt = html.escape(f"{entry.label.product} · {entry.material}", quote=True)
    preview = responsive_image(src, site_root, widths=(400, 800, 1200))
    attrs = ""
    if preview:
        src = preview["src"]
        attrs = (f' srcset="{preview["srcset"]}" sizes="(max-width:760px) 95vw, '
                 f'(max-width:1020px) 46vw, 552px" width="{preview["width"]}" height="{preview["height"]}"')
    loading = 'loading="eager" fetchpriority="high"' if priority else 'loading="lazy"'
    return f'<img src="{html.escape(src, quote=True)}"{attrs} alt="{alt}" {loading} decoding="async">'


def icon(name, size):
    paths = {
        "next": '<path d="m9 5 7 7-7 7"/>',
        "arrow": '<path d="M4 12h16M13 5l7 7-7 7"/>',
        "back": '<path d="M20 12H4m7-7-7 7 7 7"/>',
        "snow": ''.join(f'<path transform="rotate({n * 60} 12 12)" d="M12 9.8V1.7M9.5 4.25 12 6.7l2.5-2.45"/>' for n in range(6)),
    }
    return (f'<svg aria-hidden="true" width="{size}" height="{size}" viewBox="0 0 24 24" fill="none" '
            f'stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round">{paths[name]}</svg>')


def render_headline(entry):
    if not entry:
        return ""
    waves = []
    for i in range(45):
        p = i / 44
        waves.append(f'<path stroke-opacity="{.49 - .35 * p:.3f}" d="M-15 {318 - 88 * p:.1f} C195 355 330 {318 - 235 * p:.1f} '
                     f'491 {208 - 123 * p:.1f} S850 {179 - 281 * p:.1f} 1140 {32 + 238 * p:.1f}"/>')
    form = (f'<div class="autosheet"><img alt="创建自动分析任务" src="{html.escape(entry.schedule_src)}"></div>'
            if entry.schedule_src else "")
    title = html.escape(entry.label.title).replace("，", "，<br>", 1)
    return f'''<a href="{html.escape(entry.href)}" class="headline" data-home-only data-analytics-list="1" data-event-id="{entry.case['event_id']}">
  <svg class="ribbon" aria-hidden="true" viewBox="0 0 1120 295" preserveAspectRatio="none" fill="none" stroke="#abf683" stroke-width="1.05">{''.join(waves)}</svg>
  <div class="lead-copy"><div class="who">{icon("snow", 21)}{html.escape(entry.label.product)}</div>
    <h2>{title}</h2><span class="go">查看案例{icon("arrow", 17)}</span></div>
  <div class="leadscene"><div class="sheet"><img alt="Snowflake 每周收入分析" src="{html.escape(entry.src)}" fetchpriority="high"></div>{form}</div>
</a>'''


def render_card(entry, site_root, first, heart):
    case, event, label = entry.case, entry.event, entry.label
    study = case.get("study") or {}
    product = case["product"]
    identifier = case["event_id"]
    problem = study.get("problem") or case["user_problem"]
    solution = (case.get("datahot_interpretation") or [""])[0]
    takeaway = study.get("takeaway") or (case.get("takeaways") or [""])[0]
    tradeoff = (case.get("tradeoffs") or [""])[0]
    modules = case.get("modules") or []
    questions = case.get("design_questions") or []
    primary = (event.get("items") or [{}])[0]
    source = (study.get("sources") or [{}])[0]
    category = CASE_CATEGORIES[label.category]
    search_text = " ".join([
        label.title, label.product, label.tag, label.keywords, category, product, study.get("title", ""),
        case["product_type"], case["task_type"], problem, solution, takeaway, tradeoff,
        *questions, *modules, *(case.get("interactions") or []),
    ]).casefold()
    attrs = {
        "case-id": identifier, "analytics-list": "1", "event-id": identifier,
        "category": event.get("category") or "", "source": primary.get("source") or "",
        "case-category": label.category, "case-tag": label.tag,
        "product-type": case["product_type"], "task-type": case["task_type"],
        "design-questions": "|".join(questions), "search": search_text,
        "compare-product": product, "compare-problem": problem, "compare-pattern": solution,
        "compare-modules": " · ".join(modules), "compare-takeaway": takeaway,
        "compare-tradeoff": tradeoff, "compare-url": entry.href,
    }
    data = " ".join(f'data-{key}="{html.escape(value)}"' for key, value in attrs.items())
    # Keep the same event key as the detail page, including standalone studies.
    saved = {
        "event_id": identifier, "title": f"{label.product} · {label.title}", "summary": takeaway,
        "source": source.get("title") or primary.get("source") or product, "category": "product",
        "topics": ["产品设计", *questions],
        "original_url": source.get("url") or primary.get("link") or primary.get("url") or "",
        "detail_path": entry.href,
    }
    record = html.escape(json.dumps(saved, ensure_ascii=False, separators=(",", ":")))
    front = label.number in FEATURED
    featured = " data-front" if front else ""
    caption = html.escape(f"{label.product} · {entry.material}")
    return f'''<article class="piece id{label.number} case-card" data-case-card {data}{featured}>
  <div class="case-card-main">
    <a class="case-card-title" href="{html.escape(entry.href)}">
      <div class="linkblock">
        <div class="photobox pic{label.number} {'home' if front else 'list'} case-card-media">{cover_image(entry, site_root, first)}</div>
        <div class="copy"><h3>{html.escape(label.title)}</h3>
          <div class="meta"><span>{html.escape(label.product)}</span><i></i><span data-card-classification>{html.escape(category if front else label.tag)}</span></div>
        </div>
      </div>
    </a>
    <button class="save action" type="button" data-fav="{identifier}" data-fav-record="{record}" aria-label="收藏案例" aria-pressed="false">{heart}</button>
  </div>
  <div class="case-extra" data-all-only hidden>
    <a href="{html.escape(entry.src)}" data-case-image data-image-group="library" data-image-caption="{caption}" data-case-target="{html.escape(entry.href)}" aria-label="放大 {caption}">查看原图</a>
    <button class="case-card-compare" type="button" data-case-compare-toggle aria-pressed="false">加入对比</button>
  </div>
</article>'''


def category_links(entries):
    cards = []
    for index, (slug, title) in enumerate(CASE_CATEGORIES.items()):
        count = sum(entry.label.category == slug for entry in entries)
        if count:
            cards.append(f'''<a href="cases.html?category={slug}" class="category c{index}" data-category-link="{slug}">
  <span class="ctext"><strong>{title}</strong><small>{count} 个案例{icon("next", 14)}</small></span>
  <span aria-hidden="true" class="sprite s{index}"></span></a>''')
    return "".join(cards)


def filter_row(kind, values):
    buttons = []
    for value in ("", *values):
        text = html.escape(value)
        pressed = "false" if value else "true"
        classes = "cases-filter" if kind != "tag" else ""
        tag = f' data-tag="{text}"' if kind == "tag" else ""
        classes += "" if value else " active"
        buttons.append(f'<button type="button" class="{classes.strip()}" data-case-filter-kind="{kind}" '
                       f'data-case-filter-value="{text}"{tag} aria-pressed="{pressed}">{text or "全部"}</button>')
    return "".join(buttons)
