"""Keep source publication dates distinct from crawls, syndication and edits."""
from __future__ import annotations

import html
import json
import re
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit

from article_time import TZ

# A sitemap's lastmod, a social post and an Atom updated field are discovery
# signals. Fivetran also republishes its archive with fresh RSS pubDate values.
DISCOVERY_ONLY = {"sitemap", "hn_algolia", "bluesky"}
ARTICLE_TYPES = {"article", "blogposting", "newsarticle", "techarticle", "report", "analysisnewsarticle"}
DATE_FIELDS = ("published", "publication_precision", "source_modified")


def original_required(url):
    parsed = urlsplit(url or "")
    return parsed.hostname in {"wf.fivetran.com", "www.fivetran.com", "fivetran.com"} and parsed.path.startswith("/blog/")


def parse_stamp(text):
    value = str(text or "").strip()
    for fmt in ("%Y-%m-%d", "%b %d, %Y", "%B %d, %Y"):
        try:
            return datetime.strptime(value, fmt).replace(tzinfo=TZ), "day"
        except ValueError:
            pass
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            # The publisher gave local wall time without the UTC offset.
            # Do not claim an exact moment or silently move to the next day.
            return parsed.replace(hour=0, minute=0, second=0, microsecond=0, tzinfo=TZ), "day"
        return parsed.astimezone(TZ), "time"
    except (ValueError, OverflowError):
        return None, ""


def article_dates(document):
    """Read explicit page-level signals only. Never use a related story's time."""
    stamps = {"datePublished": [], "dateModified": []}
    for tag in re.findall(r"(?is)<meta\b[^>]*>", document):
        attrs = {name.lower(): html.unescape(value) for name, _, value in
                 re.findall(r'''([\w:-]+)\s*=\s*(["'])(.*?)\2''', tag, re.S)}
        field = (attrs.get("property") or attrs.get("name") or attrs.get("itemprop") or "").lower()
        if field in ("article:published_time", "datepublished"):
            stamps["datePublished"].append(attrs.get("content"))
        if field in ("article:modified_time", "datemodified"):
            stamps["dateModified"].append(attrs.get("content"))
    for block in re.findall(r'''(?is)<script\b[^>]*\btype\s*=\s*["']application/ld\+json["'][^>]*>(.*?)</script>''', document):
        try:
            data = json.loads(block)
        except (ValueError, RecursionError):
            continue
        roots = data if isinstance(data, list) else [data]
        for root in roots:
            if not isinstance(root, dict):
                continue
            nodes = root.get("@graph") or [root]
            for node in nodes if isinstance(nodes, list) else []:
                if not isinstance(node, dict):
                    continue
                types = node.get("@type", [])
                types = types if isinstance(types, list) else [types]
                if types and not any(str(t).lower() in ARTICLE_TYPES for t in types):
                    continue
                for name in stamps:
                    if name in node:
                        stamps[name].append(node[name])
    result = {}
    for name, values in stamps.items():
        valid = [parse_stamp(value) for value in values]
        valid = [(dt, p) for dt, p in valid if dt and dt.year >= 2005]
        if len({dt.date() for dt, _ in valid}) == 1:
            dt, precision = max(valid, key=lambda pair: pair[1] == "time")
            result[name] = dt.date().isoformat() if precision == "day" else dt.isoformat()
        elif values:
            result[name] = None  # Explicit but ambiguous. Do not fall back to lastmod.
    return result


def source_stamp(raw_date, evidence, *, require_original=False, now=None):
    """Resolve a single article without inventing time precision for a day."""
    now = now or datetime.now(TZ)
    published, precision = parse_stamp(evidence.get("datePublished"))
    modified, _ = parse_stamp(evidence.get("dateModified"))
    if not evidence and not require_original:
        published, precision = parse_stamp(raw_date)
    if published and (published.year < 2005 or published > now):
        published = None
    result = {"published": published.isoformat() if published else None}
    if published and precision == "day":
        result["publication_precision"] = "day"
    if modified and modified <= now and (not published or modified.date() > published.date()):
        result["source_modified"] = modified.date().isoformat()
    return result


@lru_cache(maxsize=1)
def verified_archive():
    # One deterministic read per build. No remote requests on the release path.
    return json.loads(Path(__file__).with_name("source_dates.json").read_text(encoding="utf-8"))


def repair_source_dates(events, archive=None):
    """Reapply the original publisher's date to archived items and their lead."""
    archive = verified_archive() if archive is None else archive
    changes = 0
    for event in events:
        if event.get("source_date_label"):
            continue  # Deliberately annotated uncertainties stay as reviewed.
        items = event.get("items") or []
        if not items:
            continue
        lead = event.get("primary_item_id")
        primary = next((i for i in items if lead and i.get("id") == lead), items[0])
        for item in items:
            evidence = archive.get(item.get("link"))
            if evidence is not None:
                dates = source_stamp(None, evidence, require_original=True)
            elif item.get("publication_precision") or item.get("source_modified"):
                dates = {key: item[key] for key in DATE_FIELDS if key in item}
            else:
                continue
            for target in ([item, event] if item is primary else [item]):
                for key in DATE_FIELDS:
                    if target.get(key) != dates.get(key):
                        if key in dates:
                            target[key] = dates[key]
                        else:
                            target.pop(key, None)
                        changes += 1
    return changes
