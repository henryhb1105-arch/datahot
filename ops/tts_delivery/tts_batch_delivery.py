"""Read-only delivery checks for every exact recording in a generation receipt."""
from http.client import HTTPException
import json
import math
import re
from urllib.request import HTTPRedirectHandler, Request, build_opener

from pipeline.tts_freshness import HUB, MP3, SITE


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


_open = build_opener(_NoRedirect).open
_READ_ERRORS = (OSError, HTTPException, ValueError)


def public(url, audio=False):
    """Read the exact public endpoint, never following a redirect or fetching a full MP3."""
    headers = {'User-Agent': 'DataHotHealth/2.0'}
    if audio:
        headers['Range'] = 'bytes=0-4095'
    with _open(Request(url, headers=headers), timeout=20) as response:
        if response.url != url or response.status != (206 if audio else 200):
            raise ValueError('Unexpected public response')
        if audio:
            span = re.fullmatch(r'bytes 0-4095/([0-9]+)', response.headers.get('Content-Range', ''))
            if not span or int(span[1]) < 4096:
                raise ValueError('Invalid playback range')
            return response.read(4096)
        return response.read(8_000_000)


def _catalog(data, *, hub=False):
    rows = json.loads(data)
    if not isinstance(rows, list):
        raise ValueError('Invalid public catalog')
    result = {}
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get('id'), str):
            continue
        if not hub or not row.get('archived'):
            # audio-home.js selects the first matching ID, even when a later one is fresh.
            result.setdefault(row['id'], row)
    return result


def _sample(get, url):
    data = get(url, True)
    if (not isinstance(data, bytes) or len(data) != 4096 or
            not (data.startswith(b'ID3') or data[0] == 255 and data[1] & 224 == 224)):
        raise ValueError('Invalid MP3 sample')
    return data


def _check(key, item, other, get):
    path = item['audio_path']
    # A downstream delay must not hide an unreadable recording on DataHot.
    local = _sample(get, SITE + path)
    audio = '/audio/' + path.rsplit('/', 1)[1]
    article = other.get('article')
    if (other.get('audio') != audio or
            item.get('audio_sha256') and other.get('sha256') != item['audio_sha256'] or
            not isinstance(article, str) or
            not re.fullmatch('/articles/' + key + r'(?:-[a-f0-9]{16})?\.json', article)):
        return 'sync'
    if local != _sample(get, HUB.rstrip('/') + audio):
        return 'sync'
    doc = json.loads(get(HUB.rstrip('/') + article))
    if isinstance(doc, dict) and doc.get('id') == key and isinstance(doc.get('blocks'), list):
        if any(isinstance(b, dict) and isinstance(b.get('text'), str) and b['text'].strip()
               for b in doc['blocks']):
            return 'verified'
    return 'sync'


def verify_delivery(expected, get=public):
    """Return one status per expected ID. A batch passes only if all are verified."""
    if not isinstance(expected, dict) or not expected:
        raise ValueError('Missing expected recordings')
    for key, item in expected.items():
        path = item.get('audio_path') if isinstance(item, dict) else None
        match = MP3.fullmatch(path) if isinstance(path, str) and path.isascii() else None
        if not match or match[1] != key or item.get('status', 'ready') != 'ready':
            raise ValueError('Invalid expected recording')

    result = dict.fromkeys(expected, 'unreadable')
    try:
        html = get(SITE + 'audio.html').decode()
        match = re.search(r'<script\b[^>]*\bid="audioCatalog"[^>]*>(.*?)</script>', html, re.S)
        if not match:
            raise ValueError('Missing public catalog')
        live = _catalog(match[1])
    except _READ_ERRORS:
        return result

    pending = {}
    for key, item in expected.items():
        if key not in live:
            result[key] = 'missing'
            continue
        duration = live[key].get('duration')
        if (live[key].get('audio') != item['audio_path'] or
                type(duration) not in (int, float) or not duration > 0 or
                isinstance(duration, float) and not math.isfinite(duration)):
            result[key] = 'stale'
        else:
            pending[key] = item
    if not pending:
        return result
    try:
        hub = _catalog(get(HUB + 'catalog.json'), hub=True)
    except _READ_ERRORS:
        hub = {}  # Keep checking the public DataHot files even during a sync outage.
    for key, item in pending.items():
        try:
            result[key] = _check(key, item, hub.get(key, {}), get)
        except _READ_ERRORS:
            result[key] = 'unreadable'
    return result
