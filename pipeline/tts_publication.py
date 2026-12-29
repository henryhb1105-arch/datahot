"""Stage the public site without losing source recordings or linked MP3s."""
from __future__ import annotations

import argparse
import hashlib
from collections import Counter
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import re
import shutil

from tts_mirror import mirrored_paths

AUDIO_PATH = re.compile(r"audio/\d{4}/\d{2}/([a-f0-9]{12})-[a-f0-9]{12,64}\.mp3")
MANIFEST = "data/tts-manifest.json"
# Older *unlisted* recordings stay in main until existing retention expires.
# A returning article is automatically staged again with its original URL.
MIN_AGE = timedelta(days=7)


def archived_tracks(root: Path, *, active=None, now=None) -> dict[str, str]:
    """Conservative projection used both before synthesis and after rendering."""
    if not (root / MANIFEST).is_file() or not (root / "data/latest.json").is_file():
        return {}
    if active is None:
        events = json.loads((root / "data/latest.json").read_bytes())["events"]
        if not isinstance(events, list) or not events:
            return {}
        active = {row.get("event_id") for row in events if isinstance(row, dict)}
        if len(active) != len(events):
            return {}
        del events
    if not active or not all(active):
        return {}
    items = json.loads((root / MANIFEST).read_bytes())["items"]
    owners = Counter(item.get("audio_path") for item in items.values() if isinstance(item, dict))
    cutoff = (now or datetime.now(timezone.utc)) - MIN_AGE
    archived = {}
    for key, item in items.items():
        if key in active or not isinstance(item, dict) or item.get("status") != "ready":
            continue
        path = str(item.get("audio_path") or "")
        match = AUDIO_PATH.fullmatch(path)
        if not match or key != match[1] or owners[path] != 1:
            continue
        file = root / path
        if (root / "e" / f"{key}.html").exists() or not file.is_file() or file.resolve() != root.resolve() / path:
            continue
        try:
            created = datetime.fromisoformat(str(item.get("generated_at")).replace("Z", "+00:00"))
        except ValueError:
            continue
        if created.tzinfo and created <= cutoff:
            archived[key] = path
    if not archived:
        return {}
    # Also protect literal references in other articles, feeds or player data.
    # Match basenames so relative links, JSON escaped paths and absolute URLs agree.
    names = {Path(path).name.encode(): key for key, path in archived.items()}
    for file in root.rglob("*"):
        if file.suffix.lower() not in {".html", ".js", ".xml", ".json", ".md", ".css", ".txt"}:
            continue
        if file == root / MANIFEST or not file.is_file():
            continue
        with file.open("rb") as stream:
            tail = b""
            for block in iter(lambda: stream.read(131072), b""):
                data = tail + block
                if b".mp3" in data:
                    for name in re.findall(rb"[0-9a-f]{12}-[0-9a-f]{12,64}\.mp3", data):
                        archived.pop(names.get(name), None)
                tail = data[-96:]
    return archived


def stage_site(root: Path, dest: Path, *, mirror=False):
    """Never modify the source checkout. Only the staging tree goes to Pages."""
    root, dest = root.resolve(), dest.resolve()
    if dest == root or root in dest.parents or dest.exists():
        raise ValueError("staging requires a fresh output directory outside the site")
    # Production retains all manifest entries, including temporarily unlisted
    # articles. Only verified bytes are delegated, never a URL or a recording.
    archived = {} if mirror else archived_tracks(root)
    paths = mirrored_paths(root) if mirror else archived.values()
    skip = {root / path for path in paths}

    def exclude(directory, files):
        directory = Path(directory)
        if any((directory / f).is_symlink() for f in files):
            raise ValueError("site symlink in publication input")
        return [f for f in files if directory / f in skip]

    shutil.copytree(root, dest, ignore=exclude)
    if mirror:
        pins = {path: [(root/path).stat().st_size,
                       hashlib.md5((root/path).read_bytes(), usedforsecurity=False).hexdigest()]
                for path in sorted(paths)}
        (dest / "data").mkdir(exist_ok=True)
        (dest / "data/tts-mirrors.json").write_text(json.dumps(pins, sort_keys=True))
    if archived:
        manifest = json.loads((root / MANIFEST).read_bytes())
        for key in archived:
            del manifest["items"][key]
        (dest / MANIFEST).write_text(json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
    print(f"[tts] mirror={mirror}, omitted {len(skip)} duplicate files, {sum(p.stat().st_size for p in skip)} bytes")
    return archived


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    stage_site(args.source, args.output, mirror=True)
