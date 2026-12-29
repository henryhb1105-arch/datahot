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



TZ = timezone(timedelta(hours=8))
HUB = 'https://datahub.xiahongbin.com/'
MP3 = re.compile(r'audio/\d{4}/\d{2}/([0-9a-f]{12})-[0-9a-f]{12,64}\.mp3')


def first_today(items, now):
    result = {}
    for key, item in items.items():
        if not isinstance(item, dict) or item.get('status') != 'ready':
            continue
        match = MP3.fullmatch(str(item.get('audio_path', '')))
        if not match or match[1] != key:
            continue
        try:
            stamp = datetime.fromisoformat(str(item.get('first_generated_at', item.get('generated_at'))).replace('Z', '+00:00'))
        except ValueError:
            continue
        if stamp.tzinfo and stamp <= now and stamp.astimezone(TZ).date() == now.astimezone(TZ).date():
            result[key] = item
    return result


def public(url, audio=False):
    headers = {'User-Agent': 'DataHotHealth/2.0'}
    if audio:
        headers['Range'] = 'bytes=0-4095'
    with urlopen(Request(url, headers=headers), timeout=20) as response:
        if response.url != url:
            raise ValueError('Unexpected redirect')
        if not audio:
            return response.read(8_000_000)
        data = response.read(4096)
        if (response.status != 206 or len(data) != 4096 or
                not (data.startswith(b'ID3') or data[0] == 255 and data[1] & 224 == 224)):
            raise ValueError('Invalid playback range')
        return data


def audit(items, now, get=public):
    """Do not turn a sync or publication failure into another voice job."""
    today = first_today(items, now)
    local = now.astimezone(TZ)
    # Scheduled runs can arrive several hours late. Never depend on
    # hitting a particular clock hour. The Mac rechecks main under lock.
    rescue = 6 <= local.hour < 23
    if not today:
        if rescue:
            return 'generate', 'no new recording in main'
        return 'missing' if local.hour >= 23 else 'waiting', 'no new ID yet'
    html = get(SITE+'audio.html').decode()
    match = re.search(r'id="audioCatalog"[^>]*>(.*?)</script>', html, re.S)
    if not match:
        raise ValueError('Missing public catalog')
    live = {r['id']:r['audio'] for r in json.loads(match[1])}
    published = {k:v for k,v in today.items() if live.get(k)==v['audio_path']}
    if not published:
        return ('publish' if rescue else 'pending'), 'main ahead of Pages'
    hub = {r['id']:r for r in json.loads(get(HUB+'catalog.json')) if not r.get('archived')}
    for key, item in published.items():
        other = hub.get(key)
        if not other or other['audio'] != '/audio/'+item['audio_path'].split('/')[-1]:
            continue
        if item.get('audio_sha256') and other.get('sha256') != item['audio_sha256']:
            continue
        if not re.fullmatch('/articles/'+key+r'(?:-[a-f0-9]{16})?\.json', other['article']):
            continue
        if get(SITE+item['audio_path'], True) != get(HUB.rstrip('/')+other['audio'], True):
            continue
        doc = json.loads(get(HUB.rstrip('/')+other['article']))
        if doc.get('id') == key and any(b.get('text') for b in doc.get('blocks', [])):
            return 'verified', key
    return 'sync', 'no matching playable episode and article in DataHub'


def main():
    import os
    from pathlib import Path
    items = json.loads(Path('site/data/tts-manifest.json').read_bytes())['items']
    now = datetime.now(timezone.utc)
    state, detail = audit(items, now)
    print(f'{now.astimezone(TZ).isoformat()} {state}: {detail}', flush=True)
    if os.getenv('GITHUB_OUTPUT'):
        with open(os.environ['GITHUB_OUTPUT'], 'a') as f:
            print(f'action={state}', file=f)
    if state == 'missing':
        raise ValueError('今日仍无新节目')
    if state in ('pending','sync'):
        times = [datetime.fromisoformat(v['generated_at'].replace('Z','+00:00')) for v in first_today(items,now).values()]
        if now-min(times) >= timedelta(minutes=60) or now.astimezone(TZ).hour >= 23:
            raise ValueError(detail)
    if state == 'waiting':
        # Retain the original rolling 24h check even before today's deadline.
        _, path = newest(public(SITE+'audio.html').decode(), now)
        public(SITE+path, True)


if __name__ == '__main__':
    main()
