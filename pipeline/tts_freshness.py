"""Check what listeners can actually reach, independent of the Mac runner."""
import json
import re
from datetime import datetime, timedelta, timezone
from urllib.request import Request, urlopen

SITE = 'https://datahot.xiahongbin.com/'


def newest(html, now):
    catalog = re.search(r'<script[^>]* id="audioCatalog"[^>]*>(.*?)</script>', html, re.S)
    if not catalog:
        raise ValueError('找不到线上音频列表')
    records = json.loads(catalog.group(1))
    ready = []
    for row in records:
        path = row.get('audio', '')
        if not re.fullmatch(r'audio/[a-zA-Z0-9_./-]+\.mp3', path) or '..' in path:
            continue
        if not row.get('generated') or row.get('duration', 0) <= 0:
            continue
        when = datetime.fromisoformat(row['generated'].replace('Z', '+00:00'))
        if when.tzinfo and when <= now + timedelta(minutes=5):
            ready.append((when, path))
    if not ready:
        raise ValueError('线上没有带有效生成时间的音频')
    when, path = max(ready)
    if now - when >= timedelta(hours=24):
        raise ValueError(f'已连续 24 小时没有新增可听音频，上次生成于 {when.isoformat()}。检查主机资源回执、断点和发布记录')
    return when, path


def main():
    with urlopen(Request(SITE + 'audio.html', headers={'User-Agent': 'DataHotHealth/1.0'}), timeout=30) as response:
        when, path = newest(response.read().decode(), datetime.now(timezone.utc))
    request = Request(SITE + path, headers={'User-Agent': 'DataHotHealth/1.0', 'Range': 'bytes=0-4095'})
    with urlopen(request, timeout=30) as response:
        header = response.read(4096)
        if len(header) < 256 or not (header.startswith(b'ID3') or
                                    (header[0] == 255 and header[1] & 224 == 224)):
            raise ValueError('最新音频无法读取 MP3 数据')
    print(f'最新可听音频生成于 {when.isoformat()}，{path}')


if __name__ == '__main__':
    main()
