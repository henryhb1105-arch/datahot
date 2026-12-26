"""One seven-day selection shared by the reading list and published audio."""
from datetime import timedelta
from html import escape
from urllib.parse import quote

from article_time import TZ
from information_value import promotion_review_required
from pending_original import is_pending_original
from products import source_publication_time
from talk_preview import is_talk_preview
from taxonomy import business_topics, publisher

# Each example has a dated, first-party account. Keep the limitations beside
# the metric, and never turn an author's engineering result into a business KPI.
PRACTICES = {
    "semantic-contract": (
        "美团 · 搜索运营",
        "https://tech.meituan.com/2026/12/10/Agent-Ontology-in-meituan.html",
        "2026-12-10",
        "把关联键、关系粒度和指标口径写入语义层。两轮对照中，真实问题的任务完成率从 31.7% 升到 85%。这里衡量的是答题表现，无法直接推算业务转化。",
    ),
    "data-agent": (
        "Grab · 履约分析",
        "https://engineering.grab.com/part-1-grading-an-analytics-agent",
        "2026-12-09",
        "给每道题指定数据源、表和过滤条件，先排查题目再定位失败。四个月里正确率从 15.1% 升到 91.4%，题库和模型都发生过变化。",
    ),
    "data-quality": (
        "Grab · 配置变更",
        "https://engineering.grab.com/canary-rollout",
        "2026-12-23",
        "初期约 92% 可灰度的配置变更跳过了灰度。团队把推进和回退策略写入配置，连续三次超限可以恢复原快照。",
    ),
}

# Topic, implementation path, product example, and an editorial question.
QUESTIONS = {
    "semantic-contract": ("指标口径", "wren-classic", "换一套指标定义后，同一个业务问题还能得到可解释的答案吗？"),
    "data-agent": ("智能体验收", "genie-agents", "真实任务中，哪些步骤仍需人工核验或接手？"),
    "data-quality": ("质量检查", "opensearch-relevance", "发生异常时，谁来核对变化并决定回退？"),
    "ai-analysis": ("交互式分析", "hex-threads", "业务人员能独立修改结果并复核计算过程吗？"),
    "ai-dashboard": ("可验证的看板", "metabase-metabot", "指标变化能否关联到具体业务动作？"),
    "ai-data-platform": ("平台落地", "sagemaker-notebook", "在自己的数据量和权限边界下，成本和延迟如何变化？"),
}


def path_for(event):
    topics = event.get("topics") or []
    title = event.get("zh_title", "")
    if any(term in title for term in ("仪表盘", "看板", "Charts", "Dashboard")):
        return "ai-dashboard"
    if any(term in title for term in ("统一指标", "语义层", "指标口径")) or "语义层" in topics:
        return "semantic-contract"
    if any(term in title for term in ("DQC", "数据质量", "质量检查", "灰度发布", "数据治理", "数据血缘", "质量报表", "缺陷字典")):
        return "data-quality"
    if any(term in title for term in ("Parquet", "PostgreSQL", "数据库", "集群", "数据仓库")):
        return "ai-data-platform"
    if "Data Agent" in topics or event.get("category") == "agent":
        return "data-agent"
    if "ChatBI" in topics or event.get("category") == "insight":
        return "ai-analysis"
    if "BI变局" in topics or event.get("category") == "bi":
        return "ai-dashboard"
    if "平台AI化" in topics or event.get("category") == "platform":
        return "ai-data-platform"
    return ""


def practice(path):
    if path not in PRACTICES:
        return ""
    name, url, date, lesson = PRACTICES[path]
    return (f'<div class="field-note"><a href="{url}" target="_blank" rel="noopener noreferrer">'
            f'{name} ↗</a> <time datetime="{date}">{date}</time><p>{lesson}</p></div>')


def related_practice(event):
    """Expose deeper material in one optional, contextual section."""
    path = path_for(event)
    if not path or is_pending_original(event) or is_talk_preview(event) or promotion_review_required(event):
        return ""
    task, example, question = QUESTIONS[path]
    topic = next(iter(business_topics(event) or event.get("topics") or []), "")
    follow = (f'<a href="../for-me.html?follow=topic:{quote(topic)}">关注{escape(topic)}</a>'
              if topic else "")
    return f'''<details class="reader-practice" id="practice">
    <summary>{task} · 案例与实施</summary>
    <p>{question}</p>{practice(path)}
    <nav aria-label="案例与实施">
      <a href="../cases/{example}.html">设计案例</a>
      <a href="../cases/compare.html">三种做法对比</a>
      <a href="../paths.html#{path}">实施步骤</a>{follow}
    </nav>
  </details>'''


def selection(events, records, reference):
    """Prefer listenable recent changes. Never fill gaps with archive narration."""
    start = reference.astimezone(TZ).date() - timedelta(days=6)
    playable = {record["id"] for record in records if not record.get("preview")}
    pool = []
    for event in events:
        date = source_publication_time(event)
        if (not date or date > reference or date.astimezone(TZ).date() < start
                or is_pending_original(event) or promotion_review_required(event)
                or is_talk_preview(event) or not event.get("reason")):
            continue
        pool.append(event)
    pool.sort(key=lambda e: (
        e["event_id"] in playable, bool(business_topics(e)),
        int(e.get("quality_score") or e.get("importance") or 0),
        int(e.get("heat") or 0), e["event_id"],
    ), reverse=True)
    result, counts, topics = [], {}, set()
    for listen, cap in ((True, 1), (True, 2), (False, 1), (False, 2)):
        for distinct in (True, False):
            if len(result) >= 5:
                break
            for event in pool:
                if listen and event["event_id"] not in playable:
                    continue
                source = publisher(event["items"][0].get("source"))
                topic = path_for(event) or event.get("category")
                if (distinct and topic in topics) or counts.get(source, 0) >= cap or event in result:
                    continue
                result.append(event)
                topics.add(topic)
                counts[source] = counts.get(source, 0) + 1
                if len(result) == 5:
                    break
    return result, [event["event_id"] for event in result if event["event_id"] in playable]


def render_selection(events, playable, reference):
    if not events:
        return ""
    last = reference.astimezone(TZ).date()
    first = last - timedelta(days=6)
    action = (f'<a class="reader-listen" href="audio.html?list=week">听精选 · {len(playable)} 篇</a>'
              if playable else "")
    entries, asked = [], set()
    for event in events:
        key = event["event_id"]
        path = path_for(event)
        question = QUESTIONS[path][2] if path else "还有哪些独立团队验证了这种做法？"
        if question in asked:
            question = {
                "ai-data-platform": "迁移或扩容时，哪些故障需要人工回退？",
                "data-agent": "换一组真实任务，准确率、耗时和调用成本能否同时改善？",
                "semantic-contract": "更新一条指标口径，会影响哪些已有报表和自动分析？",
            }.get(path, "新方法的适用条件，和你手头的业务有哪些差异？")
        if question in asked:
            alternates = (
                "上线后，团队如何识别偏差并复核失败样本？",
                "是否有第二个团队公开验证过类似结果？",
                "持续使用的维护成本，会由谁承担？",
            )
            question = next(query for query in alternates if query not in asked)
        asked.add(question)
        date = source_publication_time(event).astimezone(TZ).strftime("%m/%d")
        source = escape(event["items"][0]["source"])
        scenes = business_topics(event)
        kind = scenes[0] if scenes else event.get("category_label", "")
        cue = " · 可听" if key in playable else " · 阅读"
        action_link = f'<a href="e/{key}.html#practice">相关案例与实施 →</a>' if path else ""
        entries.append(f"""<li data-change-id="{key}">
          <span>{escape(kind)} · {source} · {date}{cue}</span>
          <h2><a href="e/{key}.html">{escape(event["zh_title"])}</a></h2>
          <p>{escape(event["reason"])}</p>
          <details><summary>接下来关注什么</summary><p>{question}</p>{action_link}</details>
        </li>""")
    return f'''<section class="reader-selection" aria-label="本周精选">
      <header><div><h1>本周精选</h1><p>{first:%m/%d} – {last:%m/%d}</p></div>{action}</header>
      <ol>{"".join(entries)}</ol><a href="#ranking">查看完整热榜 ↓</a>
    </section>'''
