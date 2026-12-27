#!/usr/bin/env python3
"""Build deterministic, bounded scripts for DataHot article narration."""

from __future__ import annotations

import hashlib
import html
import re
from dataclasses import asdict, dataclass, field
from typing import Iterable

from content_blocks import sanitize_blocks


TEXT_VERSION = "tts-text-v1"
SOURCE_TEXT_VERSION = "tts-source-v2"
SOURCE_TARGET_CHARACTERS = 3000
DEFAULT_MAX_CHARACTERS = 350
MIN_SEGMENT_CHARACTERS = 18

URL_RE = re.compile(r"(?:https?://|www\.)\S+", re.IGNORECASE)
MARKDOWN_LINK_RE = re.compile(r"\[([^\]]+)\]\((?:https?://)?[^)]+\)")
HTML_TAG_RE = re.compile(r"<[^>]+>")
SPACE_RE = re.compile(r"\s+")
LEADING_REASON_RE = re.compile(r"^\s*推荐理由\s*[:：]\s*")
FENCE_RE = re.compile(r"```.*?```", re.DOTALL)
SENTENCE_BREAKS = "。！？；.!?;"
CLAUSE_BREAKS = "，、：,"


def clean_tts_text(value: object) -> str:
    """Remove markup and URL noise while retaining readable punctuation."""
    text = html.unescape(str(value or "")).replace("\x00", " ")
    text = FENCE_RE.sub(" ", text)
    text = MARKDOWN_LINK_RE.sub(r"\1", text)
    text = URL_RE.sub(" ", text)
    text = HTML_TAG_RE.sub(" ", text)
    text = text.replace("`", "").replace("#", "")
    text = SPACE_RE.sub(" ", text).strip(" \t\r\n-|_")
    return text


def _nodes_text(nodes: object) -> str:
    if not isinstance(nodes, list):
        return ""
    return clean_tts_text("".join(
        str(node.get("text") or "")
        for node in nodes
        if isinstance(node, dict) and node.get("type") == "text"
    ))


def _structured_candidates(event: dict) -> Iterable[str]:
    items = event.get("items") if isinstance(event.get("items"), list) else []
    base_url = str(items[0].get("link") or "") if items and isinstance(items[0], dict) else ""
    blocks = sanitize_blocks(event.get("content_blocks", []), base_url)
    for block in blocks:
        kind = block.get("type")
        if kind in {"heading", "paragraph", "blockquote"}:
            text = _nodes_text(block.get("children"))
            if text:
                yield text
        elif kind == "list":
            parts = [
                _nodes_text(item.get("children"))
                for item in block.get("items", [])
                if isinstance(item, dict)
            ]
            text = clean_tts_text("；".join(part for part in parts if part))
            if text:
                yield text


def _legacy_candidates(event: dict) -> Iterable[str]:
    raw = FENCE_RE.sub(" ", str(event.get("full_zh") or ""))
    for paragraph in re.split(r"\n\s*\n|\n(?=##?\s)", raw):
        paragraph = re.sub(r"^\s*#{1,6}\s*", "", paragraph)
        if paragraph.lstrip().startswith(("|", "【免责声明", "免责声明")):
            continue
        text = clean_tts_text(paragraph)
        if text:
            yield text


def _fingerprint(value: str) -> str:
    return re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "", value.casefold())


def _is_duplicate(candidate: str, accepted: list[str]) -> bool:
    current = _fingerprint(candidate)
    if not current:
        return True
    for value in accepted:
        prior = _fingerprint(value)
        if current == prior:
            return True
        shorter, longer = sorted((current, prior), key=len)
        if len(shorter) >= 24 and shorter in longer:
            return True
    return False


def _clip_sentence(text: str, maximum: int, allow_fragment: bool = False) -> str:
    if len(text) <= maximum:
        return text
    if maximum < MIN_SEGMENT_CHARACTERS:
        return ""
    window = text[:maximum]
    split_at = max(window.rfind(mark) for mark in SENTENCE_BREAKS)
    if split_at >= max(MIN_SEGMENT_CHARACTERS, maximum // 2):
        return window[:split_at + 1].strip()
    clause_at = max(window.rfind(mark) for mark in CLAUSE_BREAKS)
    if clause_at >= max(MIN_SEGMENT_CHARACTERS, maximum // 2):
        return window[:clause_at].rstrip("，、：,") + "。"
    if not allow_fragment:
        return ""
    window = re.sub(r"[A-Za-z0-9_+.-]+$", "", window).rstrip("，、；;：: ")
    return window + "。" if window else ""


def _append_segment(segments: list[str], candidate: object, maximum: int) -> bool:
    text = clean_tts_text(candidate)
    if not text or _is_duplicate(text, segments):
        return False
    used = sum(len(segment) for segment in segments) + len(segments)
    remaining = maximum - used
    clipped = _clip_sentence(text, remaining, allow_fragment=not segments)
    minimum = 1 if not segments else MIN_SEGMENT_CHARACTERS
    if len(clipped) < minimum:
        return False
    segments.append(clipped)
    return len(clipped) < len(text) or sum(len(segment) for segment in segments) >= maximum


def build_tts_script(event: dict, maximum: int = DEFAULT_MAX_CHARACTERS) -> str:
    """Return title, summary, reason and selected body paragraphs within a hard limit."""
    maximum = max(120, min(1200, int(maximum)))
    segments: list[str] = []
    if _append_segment(segments, event.get("zh_title"), maximum):
        return "\n".join(segments)
    if _append_segment(segments, event.get("zh_summary"), maximum):
        return "\n".join(segments)

    reason = LEADING_REASON_RE.sub("", str(event.get("reason") or ""))
    if reason and _append_segment(segments, f"推荐理由：{reason}", maximum):
        return "\n".join(segments)

    candidates = list(_structured_candidates(event)) or list(_legacy_candidates(event))
    for candidate in candidates:
        if _append_segment(segments, candidate, maximum):
            break
        if len(segments) >= 8:
            break
    return "\n".join(segments)


def narration_hash(text: str, voice_version: str, text_version: str = TEXT_VERSION) -> str:
    payload = "\0".join((text_version, voice_version, text)).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


@dataclass(frozen=True)
class NarrationPlan:
    """An auditable extraction, not an invented synopsis of the article."""

    text: str
    mode: str
    source_hash: str
    source_characters: int
    selected_characters: int
    sections: list[dict]
    selected: list[dict]
    omitted: list[dict]
    text_version: str = SOURCE_TEXT_VERSION
    spoken_normalizations: list[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


_END_RE = re.compile(r'[。！？!?](?:[”’」』）)\"]*)$|(?<!\d)\.(?:[”’\"]*)$')
_NOISE_RE = re.compile(
    r'^(?:查看[中英]文原文|阅读原文|原文链接|版权声明|免责声明|关注我们|订阅|'
    r'本文字数|阅读[需时]|下载报告|Download the report)|'
    r'图片来源|图[片表]来自|阅读完需'
)
_SUMMARY_LABEL_RE = re.compile(r'^AI\s*摘要[:：]?$', re.I)
_PUBLICATION_DATE_RE = re.compile(r'^\d{4}-\d{2}-\d{2}(?:\s+\d{2}:\d{2})?\s*[\u4e00-\u9fff]{0,5}[。；]?$', re.I)
_ARGUMENT_RE = re.compile(r'首先|其次|还有.{0,6}问题|例如|比如|举例|如果|但是|但|然而|因此|所以|因为|取决于|不意味着|并不|不能|需要|必须|前提|条件|限制|只有|否则')


def complete_sentences(value: str) -> list[str]:
    """Only complete source sentences; never turn a clipped clause into a claim."""
    value = clean_tts_text(value)
    # A period inside 1.7, a hostname, or an abbreviation is not a boundary.
    parts = re.findall(r'.+?(?:[。！？!?][”’」』）)\"]*|(?<!\d)\.(?=\s|$))', value)
    return [part.strip() for part in parts if part.strip()]


def _source_records(event: dict) -> tuple[list[dict], list[dict]]:
    """Retain block identities and order, excluding explicit publishing chrome."""
    items = event.get('items') or []
    base = str(items[0].get('link') or '') if items else ''
    blocks = sanitize_blocks(event.get('content_blocks', []), base)
    if not blocks:
        blocks = [{'type': 'paragraph', 'children': [{'type': 'text', 'text': text}]} for text in _legacy_candidates(event)]
    records, omitted = [], []
    summary_end = -1
    # Publisher-inserted AI summaries precede the formal article. End at the
    # next visual/section boundary, rather than fingerprinting away real prose.
    for index, block in enumerate(blocks):
        kind = block.get('type')
        text = _nodes_text(block.get('children'))
        if kind == 'list':
            parts = [_nodes_text(item.get('children')) for item in block.get('items', [])]
            text = '；'.join(part.rstrip('；;') for part in parts if part)
            if text and not _END_RE.search(text):
                text += '。'  # A source list is complete even without terminal punctuation.
        reason = None
        if kind == 'list' and index < 3 and len(parts) == 1 and len(parts[0]) < 12 and not _END_RE.search(parts[0]) and index + 1 < len(blocks):
            following = blocks[index+1]
            following_text = _nodes_text(following.get('children')) + ' '.join(_nodes_text(item.get('children')) for item in following.get('items', []))
            if re.search(r'\d{4}-\d{2}-\d{2}|本文字数|阅读完需', following_text):
                reason = 'publication_byline'
        if _SUMMARY_LABEL_RE.fullmatch(text):
            # Only an explicitly labelled short publisher AI panel followed by
            # a nearby visual delimiter is removed. A normal heading such as
            # "核心观点" or "摘要" can be the article itself and is preserved.
            for end in range(index + 1, min(len(blocks), index + 7)):
                if blocks[end].get('type') == 'figure':
                    if sum(len(_nodes_text(b.get('children'))) for b in blocks[index+1:end]) <= 600:
                        summary_end = end
                    break
                if blocks[end].get('type') == 'heading':
                    break
            reason = 'publisher_summary'
        elif index < summary_end:
            reason = 'publisher_summary'
        if kind not in {'heading', 'paragraph', 'blockquote', 'list'}:
            reason = reason or 'non_narrative_' + str(kind)
        if not text:
            reason = reason or 'empty'
        elif _NOISE_RE.search(text) or _PUBLICATION_DATE_RE.fullmatch(text):
            reason = reason or 'publishing_metadata'
        elif kind != 'heading' and len(text) < 12 and not _END_RE.search(text):
            reason = reason or 'byline_or_label'
        # A bare noun followed by an illustrative fragment has no main clause.
        # Preserve the source as-is in the article, but don't invent a missing
        # clause in audio. Record the omission and label narration as an excerpt.
        lead = re.match(r'^([^，。！？：]{1,12})[，,]\s*(?:比如|例如)', text)
        if kind == 'paragraph' and lead and not re.search(r'是|有|可|会|能|需|要|让|在|将|不|为|支持|运行|提供|使用|决定|发现|执行', lead[1]):
            reason = reason or 'incomplete_example_lead'
        if reason:
            omitted.append({'block': index, 'id': block.get('id'), 'reason': reason})
            continue
        # Do not repair unfinished source prose with fabricated punctuation.
        # Headings/list items are structural labels, not truncated sentences.
        leads_to_block = text.endswith(('：', ':')) and index + 1 < len(blocks) and blocks[index+1].get('type') in {'list', 'blockquote', 'heading'}
        if kind not in {'heading', 'list'} and not _END_RE.search(text) and not leads_to_block:
            sentences = complete_sentences(text)
            complete = ' '.join(sentences)
            if not complete:
                omitted.append({'block': index, 'id': block.get('id'), 'reason': 'unfinished_source'})
                continue
            omitted.append({'block': index, 'id': block.get('id'), 'reason': 'unfinished_source_tail'})
            text = complete
        records.append({'block': index, 'id': block.get('id'), 'kind': kind,
                        'level': block.get('level', 2), 'text': text})
    return records, omitted


def _balanced_extract(records: list[dict], target: int) -> tuple[list[dict], list[dict]]:
    """Keep section context and concrete arguments, then fill each section fairly.

    The target is an editing guide, not a head truncation limit. A 70% floor
    preserves interconnected explanations; required section/list context may
    exceed it. The generator's file/time/storage admission remains the hard cap.
    """
    sections: list[dict] = []
    for record in records:
        if not sections or record['kind'] == 'heading':
            sections.append({'title': record['text'] if record['kind'] == 'heading' else '导言', 'records': []})
        sections[-1]['records'].append(record)
    total = sum(len(record['text']) for record in records)
    budget = max(target, round(total * .70))
    selected: set[int] = set()
    section_map = []
    for section in sections:
        rows = section['records']
        prose = [r for r in rows if r['kind'] != 'heading']
        if not prose:
            continue
        section_budget = max(160, round(budget * sum(len(r['text']) for r in rows) / max(1, total)))
        chosen = {prose[0]['block'], prose[-1]['block']}
        # Lists carry parallel steps/conditions; keep the complete list and its
        # introducing paragraph so dropping a later item cannot change meaning.
        for i, row in enumerate(rows):
            if row['kind'] == 'list':
                chosen.add(row['block'])
                if i and rows[i-1]['kind'] != 'heading':
                    chosen.add(rows[i-1]['block'])
        def score(row: dict) -> tuple:
            text = row['text']
            evidence = len(re.findall(r'\d|[一二三四五六七八九十百千万]+(?:元|年|秒|倍)', text)) > 0
            argument = min(3, len(_ARGUMENT_RE.findall(text)))
            return (int(evidence)*3 + argument*2 + int(row['kind']=='blockquote')*3,
                    min(len(text), 120), -row['block'])
        used = sum(len(r['text']) for r in rows if r['block'] in chosen)
        for row in sorted(prose, key=score, reverse=True):
            if row['block'] in chosen:
                continue
            if used >= section_budget:
                break
            chosen.add(row['block']); used += len(row['text'])
        # Preserve short connective/speaker paragraphs adjacent to an extract.
        # This keeps e.g. an interview speaker's answer and a three-part example
        # from turning into disembodied assertions or missing a middle step.
        for i, row in enumerate(rows):
            if row['block'] not in chosen or not i:
                continue
            previous = rows[i-1]
            if previous['kind'] != 'heading' and re.match(r'^(?:这|那|它|其|现在|职责|因此|所以)', row['text']):
                chosen.add(previous['block'])
        for row in rows:
            if row['kind'] == 'heading':
                chosen.add(row['block'])
        selected.update(chosen)
        section_map.append({'title': section['title'], 'source_blocks': [r['block'] for r in rows],
                            'selected_blocks': [r['block'] for r in rows if r['block'] in chosen]})
    return [row for row in records if row['block'] in selected], section_map


_INTERVIEW_QUESTION = re.compile(r'^[^：:]{1,16}[:：].*[？?]$')


def _interview_extract(records: list[dict], target: int) -> tuple[list[dict], list[dict]] | None:
    """Interview questions and their answers are indivisible editorial units."""
    questions = [r for r in records if _INTERVIEW_QUESTION.match(r['text'])]
    if len(questions) < 3:
        return None
    speakers = {}
    for row in questions:
        speaker = re.split(r'[:：]', row['text'], maxsplit=1)[0]
        speakers[speaker] = speakers.get(speaker, 0) + 1
    interviewers = {speaker for speaker,count in speakers.items() if count >= 3}
    if not interviewers:
        return None
    def is_question(row: dict) -> bool:
        return bool(_INTERVIEW_QUESTION.match(row['text']) and re.split(r'[:：]',row['text'],maxsplit=1)[0] in interviewers)
    chapters, intro = [], []
    pending_heading = None
    for row in records:
        if row['kind'] == 'heading':
            pending_heading = row
        elif is_question(row):
            if not chapters or pending_heading is not None:
                chapters.append({'heading': pending_heading, 'units': []})
            chapters[-1]['units'].append([row])
            pending_heading = None
        elif chapters:
            chapters[-1]['units'][-1].append(row)
        else:
            intro.append(row)
    total = sum(len(row['text']) for chapter in chapters for unit in chapter['units'] for row in unit)
    budget = max(target, round(total * .60))
    # Preserve the source's own introductory attribution, not its duplicated
    # opening summary. The last introductory paragraph normally introduces the
    # interview; only use one explicitly mentioning the conversation/interview.
    selected = [row for row in intro if row['kind']=='paragraph' and re.search(r'采访|访谈|交流|对话', row['text'])][-1:]
    mappings = []
    for chapter in chapters:
        units = chapter['units']
        sizes = [sum(len(row['text']) for row in unit) for unit in units]
        # A short chapter is a single connected explanation. Saving a few
        # paragraphs here is not worth removing its middle question/condition.
        chosen = set(range(len(units))) if len(units) <= 3 else {0, len(units)-1}
        # Conditions and objections are not optional marketing detail. Keep
        # whole answers to questions explicitly asking about adoption friction,
        # risks, limits, or ongoing costs even if this exceeds the guide budget.
        chosen.update(i for i,unit in enumerate(units) if re.search(r'容易|压力|风险|局限|限制|代价|成本|避免|难点',unit[0]['text']))
        chosen.update(i for i,unit in enumerate(units) if any(
            re.search(r'比如|例如|举例',row['text']) and re.search(r'\d|[一二三四五六七八九十百千万]+(?:元|秒|倍)',row['text'])
            for row in unit))
        quota = round(budget * sum(sizes) / max(1,total))
        used = sum(sizes[index] for index in chosen)
        def rank(index: int) -> tuple:
            text = ''.join(row['text'] for row in units[index])
            examples = len(re.findall(r'比如|例如|举例|首先|其次', text))
            numbers = len(re.findall(r'\d+|[一二三四五六七八九十百千万]+(?:元|秒|倍)',text))
            return (examples*5+min(numbers,4)*2+min(len(_ARGUMENT_RE.findall(text)),6), -index)
        for index in sorted(range(len(units)),key=rank,reverse=True):
            if index in chosen or used >= quota:
                continue
            chosen.add(index);used += sizes[index]
        context = set()
        for i in chosen:
            question = re.split(r'[:：]',units[i][0]['text'],maxsplit=1)[-1]
            if i and i-1 not in chosen and re.match(r'^(?:这个|这些|这种|这样的|上述|那)',question):
                context.update(row['block'] for row in units[i-1][-2:])
        rows = ([chapter['heading']] if chapter['heading'] else []) + [r for i,unit in enumerate(units) for r in unit if i in chosen or r['block'] in context]
        selected.extend(rows)
        mappings.append({'title': chapter['heading']['text'] if chapter['heading'] else '访谈',
                         'source_blocks': [r['block'] for unit in units for r in unit],
                         'selected_blocks': [r['block'] for r in rows], 'unit': 'whole_question_and_answer'})
    return sorted(selected,key=lambda r:r['block']), mappings


def _limit_long_excerpt(selected: list[dict], sections: list[dict], limit: int) -> list[dict]:
    """Cover the beginning, middle and conclusion using intact source passages."""
    if sum(len(row['text']) + 1 for row in selected) <= limit:
        return selected
    interview = any(section.get('unit') == 'whole_question_and_answer' for section in sections)
    groups = []
    heading = None
    for row in selected:
        if row['kind'] == 'heading':
            heading = row
            continue
        # Never separate a list from its lead-in or answers from the question.
        if (groups and heading is None and (row['kind'] == 'list' or
                (interview and not _INTERVIEW_QUESTION.match(row['text'])))):
            groups[-1].append(row)
        else:
            groups.append(([heading] if heading else []) + [row])
        heading = None
    if not groups:
        return selected
    # Farthest-first sampling distributes the budget across the article instead
    # of abandoning later chapters. Keep each section heading with its opener.
    order = [0, len(groups)-1]
    intervals = [(0, len(groups)-1)]
    for left, right in intervals:
        if right - left > 1:
            middle = (left + right) // 2
            order.append(middle)
            intervals.extend(((left, middle), (middle, right)))
    chosen = set()
    for i in dict.fromkeys(order):
        cost = sum(len(r['text']) + 1 for r in groups[i])
        if cost <= limit:
            chosen.update(r['block'] for r in groups[i])
            limit -= cost
    if not chosen:
        return selected  # No complete unit fits; keep the capacity guard authoritative.
    for section in sections:
        section['selected_blocks'] = [n for n in section['selected_blocks'] if n in chosen]
    return [row for row in selected if row['block'] in chosen]


def _without_publisher_tail(records: list[dict], omitted: list[dict], blocks: list[dict]) -> list[dict]:
    """Only strip explicit publisher notices at the end of the source."""
    end = len(records)
    # A submission receipt, error message and placeholder heading on one
    # short page are a failed extraction, not an article about form design.
    headings = {r['text'] for r in records if r['kind'] == 'heading'}
    if ('文章标题' in headings and len(records) <= 12
            and any(re.match(r'^谢谢[！!].*(提交.*收到|收到.*提交)', r['text']) for r in records)
            and any(re.search(r'提交表单时(?:出错了|出了点问题)', r['text']) for r in records)
            and sum(len(r['text']) for r in records) <= 300):
        end = 0  # The existing summary-only path excludes this from source-v2.
    elif '最受欢迎' in headings:
        # An affiliate disclosure alone may be a preface. Require the actual
        # recommendations section with multiple linked headlines after it.
        for i, row in enumerate(records):
            if (i and row['kind'] == 'paragraph'
                    and re.match(r'^当[您你]通过我们文章中的链接(?:进行)?购买时.{0,35}佣金', row['text'])):
                tail = records[i+1:]
                if (any(r['kind'] == 'heading' and r['text'] == '最受欢迎' for r in tail[:4])
                        and sum(r['kind'] == 'heading' for r in tail) >= 3
                        and sum(r['kind'] == 'list' for r in tail) >= 2):
                    end = i
                    break
    # Unpunctuated linked titles and the label may already be absent from
    # records. Use the original IDs, so sanitization cannot shift the cutoff.
    if end and len(blocks) >= 3:
        links = set()
        for block in reversed(blocks):
            if not isinstance(block, dict):
                break
            nodes = [n for n in block.get('children') or [] if isinstance(n, dict) and str(n.get('text', '')).strip()]
            if len(links) >= 2 and _nodes_text(nodes) == '更多信息':
                while end and records[end-1]['id'] in links:
                    end -= 1
                break
            if (not nodes or not block.get('id') or not all(
                    any(isinstance(mark, dict) and mark.get('type') == 'link' for mark in n.get('marks') or [])
                    for n in nodes)):
                break
            links.add(block['id'])
    if (end and len(blocks) >= 2 and records[end-1]['kind'] == 'list'
            and records[end-1]['text'] == '数据分析。'
            and isinstance(blocks[-2], dict) and isinstance(blocks[-1], dict)
            and _nodes_text(blocks[-2].get('children')) == '发布于'
            and any(isinstance(mark, dict) and mark.get('type') == 'link'
                    and mark.get('href') == 'https://cloud.google.com/blog/products/data-analytics'
                    for item in blocks[-1].get('items') or [] if isinstance(item, dict)
                    for node in item.get('children') or [] if isinstance(node, dict)
                    for mark in node.get('marks') or [])):
        end -= 1
        if end and re.fullmatch(r'准备好构建你自己的.{1,30}了吗？', records[end-1]['text']):
            end -= 1
    ticket_notice = False
    while end and records[end - 1]['kind'] == 'paragraph':
        text = records[end - 1]['text']
        if (text.endswith('请点击此处。') and len(text) < 60 and blocks and isinstance(blocks[-1], dict)
                and _nodes_text(blocks[-1].get('children')) == '[CTA_MODULE]'):
            end -= 1
        elif re.match(r'^\d{4}\s*InfoQ\s*技术大会\s*PPT\s*合集.{0,120}限时领取。$', text):
            end -= 1
            if (end and records[end-1]['kind'] == 'paragraph'
                    and records[end-1]['text'].startswith('除此之外，本次大会还策划了')
                    and '专题论坛' in records[end-1]['text']):
                end -= 1
        elif (end >= 2 and records[end-2]['kind'] == 'heading' and records[end-2]['text'] == '立即开始'
              and re.match(r'^想知道\s*ClickHouse.{0,80}ClickHouse Cloud.{0,50}免费额度。$', text)):
            end -= 2
        elif re.search(r'。(?:本文转载自[^。]{1,100}LinkedIn\s*通讯[^。]*。订阅现在|如需开始[^。]*立即开始\s*Google Cloud\s*免费试用[^。]*)。$', text):
            # Preserve the author's attribution and the original source hash.
            kept = text[:max(text.rfind('。本文转载自'), text.rfind('。如需开始'))+1]
            records = records.copy()
            records[end-1] = {**records[end-1], 'text': kept}
            omitted.append({'block': records[end-1]['block'], 'id': records[end-1]['id'],
                            'reason': 'publishing_metadata', 'source_start': len(kept)})
            break
        elif re.match(r'^[【（(]?(?:版权)?声明[:：].{0,100}(?:禁止转载|不得转载|版权所有)', text):
            end -= 1
        elif re.match(r'^(?:大会即将开幕|查看更多详情|扫码|请联系).{0,80}票务经理', text):
            ticket_notice = True
            end -= 1
        elif ticket_notice and re.match(r'^\d{1,2}\s*月.{0,70}大会.{0,60}(?:举办|举行)', text):
            end -= 1
            break
        else:
            break
    omitted.extend({'block': r['block'], 'id': r['id'], 'reason': 'publishing_metadata'}
                   for r in records[end:])
    return records[:end]


# Only a self-contained publisher credit. A human sentence mentioning
# handles, a source statistic, or a thank-you paragraph remains narration.
_CONTRIBUTOR_CREDITS = re.compile(
    r'欢迎(?:我们)?的?(?:首次|新)贡献者[：:]\s*'
    r'@[A-Za-z0-9][A-Za-z0-9_-]{0,38}'
    r'(?:\s*(?:、|，|,|和|及)\s*@[A-Za-z0-9][A-Za-z0-9_-]{0,38}){2,}[。！!.]?'
)


def build_narration_plan(event: dict, target: int = SOURCE_TARGET_CHARACTERS, *, excerpt_limit: int | None = None) -> NarrationPlan:
    """Select whole source passages with explicit full/excerpt/summary identity."""
    records, omitted = _source_records(event)
    canonical = {'title': event.get('zh_title'), 'summary': event.get('zh_summary'),
                 'translation_status': event.get('translation_status'), 'records': records,
                 'sources': [{k:item.get(k) for k in ('source','link')} for item in event.get('items',[]) if isinstance(item,dict)]}
    import json
    source_hash = hashlib.sha256(json.dumps(canonical, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    records = _without_publisher_tail(records, omitted, event.get("content_blocks") or [])
    # Keep the unedited source hash and block IDs for audit and attribution.
    readable = []
    for row in records:
        if row['kind'] == 'paragraph' and _CONTRIBUTOR_CREDITS.fullmatch(row['text']):
            omitted.append({'block': row['block'], 'id': row['id'], 'reason': 'contributor_credits'})
        else:
            readable.append(row)
    records = readable
    body = '\n'.join(row['text'] for row in records)
    chinese = len(re.findall(r'[\u4e00-\u9fff]', body))
    latin = len(re.findall(r'[A-Za-z]', body))
    title = clean_tts_text(event.get('zh_title'))
    source = clean_tts_text((event.get('items') or [{}])[0].get('source'))
    attribution = f'本文来源：{source}。' if source else ''
    # A failed/missing translation is not permission to invent a Chinese body.
    if chinese < 12 or (event.get('translation_status') != 'complete' and latin > chinese * 2):
        summary = ' '.join(complete_sentences(str(event.get('zh_summary') or '')))
        text = '\n'.join(filter(None, [title, attribution, '以下为中文摘要。', summary]))
        return NarrationPlan(text, 'summary', source_hash, len(body), len(summary), [],
                             [{'field': 'zh_summary', 'text': summary}], omitted)
    total = sum(len(row['text']) for row in records)
    target = max(1200, min(6000, int(target)))
    if total <= target:
        selected = records
        sections = [{'title': '正文', 'source_blocks': [r['block'] for r in records],
                     'selected_blocks': [r['block'] for r in records]}]
    else:
        selected, sections = _interview_extract(records, target) or _balanced_extract(records, target)
        # Tiny cuts create more discontinuity than useful listening-time savings.
        if sum(len(row['text']) for row in selected) >= total * .90:
            selected = records
            for section in sections:
                section['selected_blocks'] = section['source_blocks'][:]
    if excerpt_limit:
        selected = _limit_long_excerpt(selected, sections, excerpt_limit)
    # Some publishers encode example headings as short italic-bold paragraphs.
    # Do not read a detached label if the example itself was omitted.
    if excerpt_limit and selected:
        labels = {b.get('id') for b in event.get('content_blocks') or []
                  if isinstance(b, dict) and b.get('id') and b.get('type') == 'paragraph'
                  and len(b.get('children') or []) == 1 and isinstance(b['children'][0], dict)
                  and all(mark in (b['children'][0].get('marks') or []) for mark in ('em', 'strong'))}
        original = {r['block'] for r in selected}
        selected = [r for r in selected if r['id'] not in labels or len(r['text']) > 20
                    or r['block'] + 1 in original]
        retained = {r['block'] for r in selected}
        for section in sections:
            section['selected_blocks'] = [n for n in section['selected_blocks'] if n in retained]
    kept = {row['block'] for row in selected}
    omitted += [{'block': row['block'], 'id': row['id'], 'reason': 'editorial_excerpt'}
                for row in records if row['block'] not in kept]
    mode = 'excerpt' if len(selected) < len(records) else 'full'
    # Figures/tables/code are inherently not a complete spoken representation.
    if mode == 'full' and any(row['reason'] in {'non_narrative_table', 'non_narrative_code', 'unfinished_source', 'unfinished_source_tail', 'incomplete_example_lead', 'contributor_credits'} for row in omitted):
        mode = 'excerpt'
    identity = '以下为原文选读，图表请查看文章。' if mode == 'excerpt' else '以下朗读文字正文，图表请查看文章。'
    segments = [title, attribution, identity]
    normalizations = []
    postgres_context = bool(re.search(r'\bPostgres(?:ql)?\b|write[- ]ahead log|预写日志', body, re.I))
    for row in selected:
        if _fingerprint(row['text']) == _fingerprint(title):
            continue
        spoken, changes = _spoken_source_text(row['text'], postgres_context, row['kind'])
        segments.append(spoken)
        normalizations.extend(dict(change, block=row['block'], id=row['id']) for change in changes)
    return NarrationPlan('\n'.join(filter(None, segments)), mode, source_hash, total,
                         sum(len(row['text']) for row in selected), sections, selected, omitted,
                         spoken_normalizations=normalizations)


def _spoken_source_text(text: str, postgres_context: bool, kind: str = '') -> tuple[str, list[dict]]:
    """Expand known speech ambiguities without rewriting the source mapping.

    Offsets refer to the unchanged selected block, not the expanded speech.
    Identifiers, paths and arithmetic expressions are not pronunciation aliases.
    """
    changes = []
    # Match presentation-only markup alongside pronunciations so offsets
    # always refer to the original block, even after an earlier substitution.
    pattern = r'(?<![A-Za-z0-9_./-])(?:WAL|24/7)(?![A-Za-z0-9_./-])'
    # Byte counts keep their numeric literal and distinguish IEC from SI.
    # Match standalone measurements only, never identifiers or file paths.
    byte_units = {
        'KiB': '二进制千字节', 'MiB': '二进制兆字节', 'GiB': '二进制吉字节', 'TiB': '二进制太字节',
        'KB': '千字节', 'MB': '兆字节', 'GB': '吉字节', 'TB': '太字节',
    }
    pattern += (r'|(?<![A-Za-z0-9_./\\-])(?<![0-9],)'
                r'(?:(?<=[\u3400-\u9fff]) +)?(?P<amount>[0-9]+(?:,[0-9]{3})*(?:\.[0-9]+)?)[ \t]*'
                r'(?P<unit>KiB|MiB|GiB|TiB|KB|MB|GB|TB)'
                r'(?![A-Za-z0-9_/\\-]|\.[A-Za-z0-9_])(?: +(?=[\u3400-\u9fff]))?')
    pattern += (r'|(?<![./\\_-])(?P<yearly>每年 *x% *每年增长)(?![/\\_-])'
                r'|(?<![A-Za-z0-9_./\\*×÷-])x%(?![A-Za-z0-9_/\\*×÷-]|\.[A-Za-z0-9_])')
    # Keep checksum labels out of number/range normalization. Restrict both
    # speech aliases to unambiguous prose and retain original block offsets.
    pattern += (r'|(?<![A-Za-z0-9_./\\-])SHA-512(?=[ \t]*校验和)'
                r'|(?<=面临)两类(?=问题[：:]一是)')
    if kind == 'heading':
        pattern += r'|(?<=\S) *🔗$'
    elif kind == 'list':
        pattern += r'|(?<=。)；'
    token = re.compile(pattern)
    def replace(match: re.Match) -> str:
        original = match.group()
        spoken = None
        if match['unit']:
            spoken = match['amount'] + byte_units[match['unit']]
        elif match['yearly']:
            spoken = '每年增长百分之艾克斯'
        elif original == 'x%':
            spoken = '百分之艾克斯'
        elif original == 'SHA-512':
            spoken = 'S H A 五一二'
        elif original == '两类':
            spoken = '两种'
        elif original.strip() in {'🔗', '；'}:
            spoken = ''
        elif original == 'WAL' and postgres_context:
            spoken = '预写日志'
        elif original == '24/7':
            start = max(text.rfind(mark, 0, match.start()) for mark in '。！？；;') + 1
            ends = [text.find(mark, match.end()) for mark in '。！？；;']
            end = min((pos for pos in ends if pos >= 0), default=len(text))
            sentence = text[start:end]
            # Require a direct availability/billing phrase, not merely a
            # nearby keyword in a sentence that may contain arithmetic.
            direct_phrase = re.match(r'\s*(?:运行|运转|在线|可用|付费|计费|提供服务|为[^。！？；;]{1,24}(?:付费|计费))', text[match.end():end])
            if (direct_phrase
                    and not re.search(r'[=+*×÷<>^]|等于|分数|除以|计算结果|公式|算式|运算|的结果|的值', sentence)):
                spoken = '全天候'
        if spoken is None:
            return original
        changes.append({'source_start': match.start(), 'source_end': match.end(),
                        'original': original, 'spoken': spoken})
        return spoken
    return token.sub(replace, text), changes


def safe_narration_cuts(text: str) -> list[int]:
    """Punctuation/space boundaries that do not split numbers or their units."""
    cuts=[]
    for match in re.finditer(r'[。！？!?；;，,：:]|\.(?=\s)|\s+',text):
        start,end=match.span()
        before=text[start-1] if start else ''
        after=text[end] if end<len(text) else ''
        if before.isdigit() and after.isdigit():continue  # 1,000; 12:30
        if match.group().isspace() and before.isdigit() and (after.isalnum() or after in '%％'):continue
        cuts.append(end)
    return cuts


def narration_chunks(text: str, maximum: int = 100) -> list[str]:
    """Split at punctuation/word boundaries without deleting or completing prose.

    Short chunks keep the existing host memory guard from hard-slicing words.
    Oversized uninterrupted tokens are rejected rather than silently damaged.
    """
    maximum = max(32, min(108, int(maximum)))
    chunks = []
    for paragraph in text.splitlines():
        remaining = paragraph.strip()
        while remaining:
            if len(remaining) <= maximum:
                chunks.append(remaining)
                break
            window = remaining[:maximum+1]
            boundaries = [cut for cut in safe_narration_cuts(window) if cut <= maximum]
            # A clause boundary is safe even when it produces a short chunk.
            cut = max(boundaries, default=0)
            if not cut:
                # A missing clause/word boundary is a source quality problem;
                # defer this article rather than cutting a term in half.
                raise ValueError('narration passage has no safe chunk boundary')
            chunks.append(remaining[:cut].strip())
            remaining = remaining[cut:].lstrip()
    packed: list[str] = []
    for chunk in filter(None, chunks):
        if packed and len(packed[-1]) + 1 + len(chunk) <= maximum:
            packed[-1] += '\n' + chunk
        else:
            packed.append(chunk)
    return packed
