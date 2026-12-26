"""Shared article date semantics for the detail page and audio library."""
from datetime import datetime, timedelta, timezone
from typing import NamedTuple

TZ = timezone(timedelta(hours=8))


def fmt_date(iso):
    if not iso:
        return "未知"
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(TZ).strftime("%Y-%m-%d %H:%M")


class ArticleTime(NamedTuple):
    title: str
    full: str
    compact: str
    day: str


def article_time(event, reference=None):
    special = event.get("source_date_label")
    published = event.get("published")
    raw = published or event.get("first_seen")
    try:
        stamp = fmt_date(raw)
    except (AttributeError, ValueError):
        stamp = "未知"
    day = stamp[:10] if stamp != "未知" else ""
    if special:
        return ArticleTime("来源日期", str(special), str(special), day)
    if published and day and event.get("publication_precision") == "day":
        return ArticleTime("原文日期", "原文 " + day, day.replace("-", "/") + " 发布", day)
    full = ("原文 " if published else "收录 ") + stamp
    current_year = (reference or datetime.now(TZ)).astimezone(TZ).strftime("%Y")
    label = day[5:] if day[:4] == current_year else day
    compact = label.replace("-", "/") + (" 发布" if published else " 收录") if day else full
    return ArticleTime("原文日期" if published else "收录时间", full, compact, day)
