"""Shared, progressively enhanced gallery for evidence-backed case pages."""
from __future__ import annotations

import html
import json
from typing import NamedTuple

from case_labels import CASE_CATEGORIES
from case_visuals import detail_image, focus_caption
from image_derivatives import responsive_image


def esc(value):
    return html.escape(str(value or ""), quote=True)


def icon(name, size):
    path = {
        "back": "M20 12H4m7-7-7 7 7 7",
        "share": "M5 10H4v11h16V10h-1M12 15V2M7 7l5-5 5 5",
        "expand": "M8.5 4H4v4.5m11.5-4.5H20v4.5m0 7V20h-4.5M4 15.5V20h4.5",
        "external": "M5 19 19 5M6.8 5H19v12.2",
        "idea": "M9 18h6m-5 3h4m-4.5-6C9 12 6 12 6 8a6 6 0 0112 0c0 4-3 4-3.5 7Z",
    }[name]
    return (f'<svg aria-hidden="true" width="{size}" height="{size}" viewBox="0 0 24 24" '
            f'fill="none" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" '
            f'stroke-linejoin="round"><path d="{path}"/></svg>')


def view_header(label, snapshot, bookmark):
    record = esc(json.dumps(snapshot, ensure_ascii=False))
    source = esc(snapshot["original_url"])
    return f'''<div class="detailbar">
  <div class="bread"><a class="back" data-case-back href="../cases.html?category={label.category}">{icon("back", 21)}{CASE_CATEGORIES[label.category]}</a></div>
  <div class="tools">
    <button class="action save" type="button" data-fav="{snapshot['event_id']}" data-fav-record="{record}" aria-label="收藏案例" aria-pressed="false">{bookmark}</button>
    <button class="action share" type="button" data-case-share aria-label="分享" hidden>{icon("share", 20)}</button>
    <span data-share-status role="status"></span>
  </div>
</div>
<header class="article-head"><h1>{esc(label.title)}</h1>
  <div class="origin"><div class="meta"><span>{esc(label.product)}</span><i></i>{esc(label.tag)}</div>
  <a href="{source}" target="_blank" rel="noopener noreferrer">查看原文{icon("external", 14)}</a></div>
</header>'''


class Frame(NamedTuple):
    number: int  # Stable pre-existing #step-N link, independent of presentation order.
    src: str
    name: str
    title: str
    body_html: str
    insight: str
    note_html: str
    alt: str = ""


def gallery(frames, *, group, site_root=None, highlights=0):
    """Keep all originals and deep links. Without JS each figure retains its own copy."""
    nav, panels, more = [], [], []
    for index, frame in enumerate(frames, 1):
        number, src = frame.number, esc(frame.src)
        extra = highlights and index > highlights
        position = index - highlights if extra else index
        count = len(frames) - highlights if extra else highlights or len(frames)
        heading = "原文配图" if extra else "案例拆解"
        thumb = responsive_image(frame.src, site_root, widths=(360,))
        thumb_src = esc(thumb["src"]) if thumb else src
        label = esc(frame.name)
        button = f'''<button type="button" class="thumb" data-step-select="{number}" aria-controls="step-{number}" aria-pressed="false">
  <img src="{thumb_src}" loading="lazy" decoding="async" alt=""><span><em>{position:02}</em>{label}</span></button>'''
        (more if extra else nav).append(button)
        image = detail_image(frame.src, frame.alt or frame.title,
                             'fetchpriority="high"' if index == 1 else 'loading="lazy"')
        insight = (f'<div class="takeaway"><h3>{icon("idea", 20)}DataHot 解读</h3>'
                   f'<p>{esc(frame.insight)}</p></div>') if frame.insight else ""
        panels.append(f'''<section id="step-{number}" class="case-frame" data-study-step="{number}" aria-labelledby="stepTitle{number}">
  <figure><a class="bigview" href="{src}" data-case-image data-image-group="{esc(group)}" data-image-caption="{esc(frame.title)}" aria-label="放大原图，{label}">{image}<span class="expand">{icon("expand", 19)}</span></a></figure>
  <div class="reader">
    <h2>{heading}<span class="pcounter">{position:02} / {count:02}</span></h2>
    <div class="steps-copy"><h3 id="stepTitle{number}">{esc(frame.title)}</h3>{focus_caption(frame.src)}{frame.body_html}</div>
    {insight}{frame.note_html}
  </div>
</section>''')
    extras = (f'<details class="case-originals" data-originals hidden><summary>其余原文配图（{len(more)}）</summary>'
              f'<div class="thumbs">{"".join(more)}</div></details>') if more else ""
    return f'''<div class="study">
  <nav class="thumbs" data-step-nav aria-label="关键配图" hidden>{''.join(nav)}</nav>
  {''.join(panels)}
</div>{extras}<span class="case-live" data-step-status aria-live="polite"></span>'''
