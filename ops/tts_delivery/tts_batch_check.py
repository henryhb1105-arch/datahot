"""Read-only check of one DataHot generation log against the listener endpoints.

Pass a single generate job log on stdin or by filename. This is independent of
the daily rescue policy: it never emits a workflow action or retries generation.
"""
import argparse
import json
from pathlib import Path
import re
import sys

from .tts_batch_delivery import public, verify_delivery
from pipeline.tts_freshness import MP3

ID = re.compile(r'[a-f0-9]{12}')
READY = re.compile(r'\[tts\] ready ([a-f0-9]{12}): [0-9]+(?:\.[0-9]+)?s -> (\S+)')
TOTALS = re.compile(r'\[tts\] completed=(\d+) failed=(\d+)(?: deferred=(\d+))? pruned=\d+')
DEFAULT_MANIFEST = Path(__file__).resolve().parents[2] / 'site/data/tts-manifest.json'


def _ids(values):
    if (not isinstance(values, list) or
            not all(isinstance(k, str) and ID.fullmatch(k) for k in values) or
            len(set(values)) != len(values)):
        raise ValueError('回执中有重复或无效的文章编号')
    return set(values)


def _parse(log):
    """An automatic memory backoff is the only valid nonterminal receipt."""
    ready, failed, deferred = {}, set(), set()
    summary = totals = None
    delays = iter((60, 120))
    for line in log.splitlines():
        # Raw runner output and GitHub's timestamp/job-prefixed logs.
        start = line.find('[tts')
        if start < 0:
            continue
        msg = line[start:].strip()
        if msg.startswith('[tts] yielding for '):
            delay = next(delays, None)
            if (not summary or ready or failed or deferred or totals or delay is None or
                    msg != f'[tts] yielding for {delay}s before a fresh startup check' or
                    summary.get('status') != 'deferred' or summary.get('completed_articles') != 0 or
                    summary.get('reason') not in ('memory_pressure', 'memory_headroom') or
                    summary.get('failed_jobs') or summary.get('failed_articles') or
                    not isinstance(summary.get('snapshot'), dict) or
                    summary['snapshot'].get('pressure') not in (1, 2)):
                raise ValueError('退让记录与生成流程不一致')
            summary = None
        elif msg.startswith('[tts-resource]'):
            if summary is not None:
                raise ValueError('一次只能核对一批音频')
            summary = json.loads(msg[len('[tts-resource]'):])
            if not isinstance(summary, dict) or summary.get('receipt_unavailable'):
                raise ValueError('本批缺少可靠的生成回执')
        elif msg.startswith('[tts] ready '):
            row = READY.fullmatch(msg)
            match = MP3.fullmatch(row[2]) if row and row[2].isascii() else None
            if not match or match[1] != row[1] or row[1] in ready or summary is not None:
                raise ValueError('已生成条目重复或音频路径与文章不符')
            ready[row[1]] = row[2]
        elif msg.startswith(('[tts] failed ', '[tts] deferred ')):
            if msg.startswith('[tts] failed to write '):
                continue  # Diagnostic for writing retry state, not an episode.
            row = re.match(r'\[tts\] (failed|deferred) ([a-f0-9]{12}):', msg)
            if not row or row[2] in failed or row[2] in deferred or summary is not None:
                raise ValueError('失败或延期记录含混或重复')
            (failed if row[1] == 'failed' else deferred).add(row[2])
        elif msg.startswith('[tts] completed='):
            row = TOTALS.fullmatch(msg)
            if not row or totals or not summary:
                raise ValueError('生成汇总不完整或混入其他批次')
            totals = tuple(int(n or 0) for n in row.groups())
    if not summary or summary.get('status') not in ('completed', 'failed', 'deferred'):
        raise ValueError('缺少最终生成回执')
    return ready, failed, deferred, summary, totals


def batch_plan(log):
    """Reconcile every planned ID before looking at the deployed manifest."""
    ready, failed, deferred, summary, totals = _parse(log)
    status = summary['status']
    if 'failed_jobs' in summary:
        jobs = summary['failed_jobs']
        if not isinstance(jobs, list) or not all(isinstance(j, dict) for j in jobs):
            raise ValueError('失败记录格式不正确')
        recorded = _ids([j.get('event_id') for j in jobs])
        if not failed.issubset(recorded):
            raise ValueError('失败记录与汇总矛盾')
        failed = recorded
    if failed.intersection(ready) or deferred.intersection(ready.keys() | failed):
        raise ValueError('录音清单或生成结果有冲突')

    # Older logs and interrupted checkpoints can lack a plan. A failed or
    # deferred run still has useful ready items, but cannot pass as a batch.
    known = ready.keys() | failed
    if 'planned_ids' in summary:
        planned = _ids(summary['planned_ids'])
        if not (known | deferred).issubset(planned):
            raise ValueError('生成条目超出本批计划')
        required = ('planned_articles', 'completed_articles', 'failed_articles', 'deferred_articles')
        if any(k not in summary for k in required):
            raise ValueError('本批计数不完整')
    else:
        if status == 'completed' and (not totals or 'planned_articles' in summary or 'failed_jobs' in summary):
            raise ValueError('缺少本批计划')
        planned = known | deferred
    if deferred and deferred != planned - known:
        raise ValueError('延期记录与本批计划不一致')
    deferred = planned - known
    counts = (len(ready), len(failed), len(deferred))
    for field, n in zip(('completed_articles', 'failed_articles', 'deferred_articles'), counts):
        value = summary.get(field, n)
        if type(value) is not int or value != n:
            raise ValueError('生成计数与实际条目不符')
    if (type(summary.get('planned_articles', len(planned))) is not int or
            summary.get('planned_articles', len(planned)) != len(planned) or
            'completed_articles' not in summary or totals and totals != counts or
            status == 'completed' and (failed or deferred) or status == 'failed' and not failed):
        raise ValueError('生成汇总与明细不一致')

    episodes = {key: 'failed' for key in sorted(failed)}
    episodes.update(dict.fromkeys(sorted(deferred), 'deferred'))
    return status, ready, episodes


def check_batch(log, items, get=public):
    """Match receipt, exact manifest version, first playable catalog row and media."""
    status, ready, episodes = batch_plan(log)
    if not isinstance(items, dict):
        raise ValueError('音频清单不是有效的对象')
    expected = {}
    for key, path in ready.items():
        item = items.get(key)
        if not isinstance(item, dict) or item.get('status') != 'ready' or item.get('audio_path') != path:
            episodes[key] = 'manifest_mismatch'
        else:
            expected[key] = item
    if expected:
        episodes.update(verify_delivery(expected, get))
    ok = status == 'completed' and bool(ready) and all(v == 'verified' for v in episodes.values())
    return {'ok': ok, 'generation': status, 'episodes': episodes}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('log', help='单次生成任务日志文件，或 - 读取标准输入')
    parser.add_argument('--manifest', type=Path, default=DEFAULT_MANIFEST)
    args = parser.parse_args(argv)
    try:
        log = sys.stdin.read() if args.log == '-' else Path(args.log).read_text(encoding='utf-8')
        manifest = json.loads(args.manifest.read_bytes())
        if not isinstance(manifest, dict) or 'items' not in manifest:
            raise ValueError('缺少音频清单')
        result = check_batch(log, manifest['items'])
    except (OSError, ValueError) as error:
        print(json.dumps({'ok': False, 'error': str(error)}, ensure_ascii=False))
        return 2
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result['ok'] else 1


if __name__ == '__main__':
    sys.exit(main())
