"""Only drop duplicate Pages bytes when the existing public URL is backed by R2."""
from __future__ import annotations

import hashlib
import json
import re
import time
from pathlib import Path
from urllib.request import Request, urlopen

ORIGIN = "https://datahot.xiahongbin.com/"
AUDIO = re.compile(r"audio/\d{4}/\d{2}/[a-f0-9]{12}-[a-f0-9]{12,64}\.mp3")


def verified_paths(root: Path, files: dict) -> set[str]:
    result = set()
    for file in (root / "audio").rglob("*.mp3"):
        path = file.relative_to(root).as_posix()
        if not AUDIO.fullmatch(path) or file.resolve() != root.resolve() / path or not file.is_file():
            continue
        obj = files.get("audio/" + file.name)
        if not isinstance(obj, dict) or not 0 < file.stat().st_size == obj.get("bytes"):
            continue
        data = file.read_bytes()
        # Require the SHA-256 recorded at ingest AND the current single-part
        # storage ETag. Multipart, missing or changed objects stay on Pages.
        if (hashlib.sha256(data).hexdigest() == obj.get("sha256") and
                hashlib.md5(data, usedforsecurity=False).hexdigest() == obj.get("etag")):
            result.add(path)
    return result


def _read(path, limit, headers=None):
    request = Request(ORIGIN + path, headers={"User-Agent": "DataHot-Verify/1", **(headers or {})})
    with urlopen(request, timeout=25) as response:
        if response.url != request.full_url or response.headers.get("X-DataHot-Audio") != "r2-v1":
            raise ValueError("audio route not active")
        return response.status, response.headers, response.read(limit)


def mirrored_paths(root: Path) -> set[str]:
    for attempt in range(3):
        try:
            code, _, data = _read("audio/_mirrors.json", 8_000_000)
            files = json.loads(data)["files"]
            if code != 200 or not isinstance(files, dict):
                raise ValueError("invalid mirror inventory")
            paths = verified_paths(root, files)
            if paths:
                # Check a real old URL as well as the inventory on every build.
                # Prefer an already commissioned URL. A just-imported object
                # only starts serving after its first receipt is published.
                pinned = Path(__file__).resolve().parents[1] / 'ops/audio-origin/initial.json'
                known = set(json.loads(pinned.read_bytes())) if pinned.is_file() else set()
                path = min(paths & known or paths)
                code, headers, sample = _read(path, 1025, {"Range": "bytes=0-1023"})
                local = root / path
                with local.open("rb") as handle:
                    if (code != 206 or sample != handle.read(1024) or
                            headers.get("Content-Range") != f"bytes 0-1023/{local.stat().st_size}"):
                        raise ValueError("R2 playback check failed")
            return paths
        except (OSError, ValueError, KeyError, TypeError):
            if attempt == 2:
                # Keep every unproven file. The original capacity guard blocks
                # oversized builds and the last successful site remains live.
                print("[tts] mirror unavailable, retaining entire source tree")
                return set()
            time.sleep(2 ** attempt)
