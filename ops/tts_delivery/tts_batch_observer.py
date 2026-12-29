"""Read-only post-run observation. This is never a source of rescue actions."""
import argparse
import base64
from http.client import HTTPException
import json
import os
import re
import subprocess
import time

from .tts_batch_check import batch_plan
from .tts_batch_delivery import public, verify_delivery
from pipeline.tts_freshness import SITE
from .tts_pages_receipt import verify_pages


# Seconds from the first observation. The Pages deployment and the downstream
# import have separate clocks. Don't occupy the Mac or the publishing lock.
CHECK_AT = (0, 30, 90, 180, 300, 450, 600, 750, 900)
READ_ERRORS = (OSError, HTTPException, subprocess.SubprocessError)


def github(path):
    """Use only GET requests in this repository. Never print raw job logs."""
    repo = os.environ['GITHUB_REPOSITORY']
    cmd = ['gh', 'api', '--method', 'GET', '-H', 'X-GitHub-Api-Version: 2026-03-10',
           f'repos/{repo}/{path}']
    cli_refusal = (b'the response contains terminal escape sequences; '
                   b'pass --allow-escape-sequences to output it anyway')
    # A step log contains ANSI-coloured shell commands even on successful runs.
    # Capture bytes privately. Never echo log content, CLI stderr or signed URLs.
    def capture(args):
        return subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              timeout=30, check=True)

    try:
        reply = capture(cmd)
    except subprocess.CalledProcessError as error:
        if (error.returncode != 1 or
                not re.fullmatch(r'actions/jobs/[1-9][0-9]*/steps/[1-9][0-9]*/logs', path) or
                error.stderr not in (cli_refusal, cli_refusal+b'\n', cli_refusal+b'\r\n')):
            raise
        # Only this GET is repeated. Do not change the default for JSON or
        # filter escape sequences out of an invalid receipt to make it valid.
        reply = capture(cmd + ['--allow-escape-sequences'])
    if path.endswith('/logs'):
        log = reply.stdout.decode('utf-8-sig')
        for line in log.replace('\r\n', '\n').split('\n'):
            if ('[tts' in line or ('"generated_at"' in line and '"source_sha"' in line)):
                if re.search(r'[\x00-\x1f\x7f-\x9f\u2028\u2029]', line):
                    raise ValueError('回执包含控制字符')
        return log
    data = json.loads(reply.stdout)
    if not isinstance(data, dict):
        raise ValueError('GitHub 回执格式不正确')
    return data


def _one(rows, name):
    if not isinstance(rows, list):
        raise ValueError('缺少作业或步骤清单')
    found = [r for r in rows if isinstance(r, dict) and r.get('name') == name]
    if len(found) != 1:
        raise ValueError('无法唯一定位本次作业或步骤')
    return found[0]


def _success(row):
    return row.get('status') == 'completed' and row.get('conclusion') == 'success'


def _log(api, job, name):
    step = _one(job.get('steps') or [], name)
    job_id, number = job.get('id'), step.get('number')
    if not _success(step) or any(type(v) is not int or v <= 0 for v in (job_id, number)):
        raise ValueError('缺少成功的回执步骤')
    return api(f'actions/jobs/{job_id}/steps/{number}/logs')


def _visible(receipt, get):
    """A transient error page at the edge does not invalidate the generation log."""
    try:
        return json.loads(get(SITE + 'data/release.json')) == receipt
    except ValueError:
        return False


def _guard(log, run):
    # release_guard emits the complete manifest on its own line. In particular,
    # generated_at differs between attempts with the same run ID and source SHA.
    receipts = []
    for line in log.splitlines():
        if '"generated_at"' in line and '"source_sha"' in line and '{' in line:
            receipts.append(json.loads(line[line.index('{'):]))
    if len(receipts) != 1:
        raise ValueError('缺少唯一的发布清单')
    receipt = receipts[0]
    if (not isinstance(receipt, dict) or receipt.get('run_id') != str(run)
            or receipt.get('should_publish') is not True
            or not isinstance(receipt.get('generated_at'), str) or not receipt['generated_at']
            or not isinstance(receipt.get('source_sha'), str)
            or not re.fullmatch('[a-f0-9]{40}', receipt['source_sha'])):
        raise ValueError('发布清单与本批不符')
    return receipt


def _recordings(api, sha, ready):
    path = 'site/data/tts-manifest.json'
    doc = api(f'contents/{path}?ref={sha}')
    if (doc.get('path') != path or doc.get('encoding') != 'base64'
            or not isinstance(doc.get('content'), str)):
        raise ValueError('缺少发布源版本的音频清单')
    manifest = json.loads(base64.b64decode(''.join(doc['content'].splitlines()), validate=True))
    items = manifest.get('items') if isinstance(manifest, dict) else None
    result = {}
    for key, name in ready.items():
        item = items.get(key) if isinstance(items, dict) else None
        if (not isinstance(item, dict) or item.get('status') != 'ready'
                or item.get('audio_path') != name
                or not all(isinstance(item.get(f), str) and re.fullmatch('[a-f0-9]{64}', item[f])
                           for f in ('audio_sha256', 'content_hash'))
                or not item['content_hash'].startswith(name.rsplit('-', 1)[1][:-4])):
            raise ValueError(f'回执与发布源录音版本不一致 {key}')
        result[key] = item
    return result


def _source(api, run, attempt, report):
    data = api(f'actions/runs/{run}/attempts/{attempt}/jobs?per_page=100')
    jobs = data.get('jobs')
    if (not isinstance(jobs, list) or not jobs or
            any(not isinstance(j, dict) or type(j.get('run_id')) is not int
                or type(j.get('run_attempt')) is not int
                or j['run_id'] != run or j['run_attempt'] != attempt
                for j in jobs)):
        raise ValueError('无法确认本批运行号及尝试序号')
    generate = _one(jobs, 'generate')
    if generate.get('conclusion') == 'skipped':
        if any(j.get('name') == '发布含语音的静态站 / deploy' and _success(j) for j in jobs):
            report.update(state='publish_only', ok=None, detail='本轮仅补发布，没有新生成批次')
        else:
            report.update(state='no_generation', ok=None, detail='本轮跳过生成，不确认新录音')
        return None
    if not _success(generate):
        raise ValueError('生成作业未成功，未确认交付')
    generation, ready, episodes = batch_plan(_log(api, generate, '本地生成正文朗读'))
    report.update(generation=generation, episodes=episodes)
    if not ready:
        if generation == 'completed':
            report.update(state='empty', ok=None, detail='本轮没有新录音')
        else:
            report.update(state=generation, detail='本轮生成未完成')
        return None
    report['episodes'].update(dict.fromkeys(ready, 'pending'))
    publish = _one(jobs, '发布含语音的静态站 / deploy')
    if (not _success(publish) or not _success(_one(generate.get('steps'), '提交音频与 manifest'))
            or not _success(_one(publish.get('steps') or [], '发布到 GitHub Pages'))):
        raise ValueError('本批未完成提交或发布')
    receipt = _guard(_log(api, publish, '发布前数据防缩水与 manifest'), run)
    report['source_sha'] = receipt['source_sha']
    expected = _recordings(api, receipt['source_sha'], ready)
    report['recordings'] = {key: {'path': row['audio_path'], 'sha256': row['audio_sha256']}
                            for key, row in expected.items()}
    return receipt, expected


def observe(run, attempt, api=github, get=public, *, schedule=CHECK_AT,
            clock=time.monotonic, sleep=time.sleep):
    """Return a batch verdict only. Failed observations never request generation."""
    if any(type(n) is not int or n <= 0 for n in (run, attempt)):
        raise ValueError('无效的运行号或尝试序号')
    report = dict(run=run, attempt=attempt, ok=False, state='unconfirmed')
    start, source = clock(), None
    for offset in schedule:
        if clock() - start > schedule[-1] and offset:
            break
        wait = start + offset - clock()
        if wait > 0:
            sleep(wait)
        try:
            if source is None:
                source = _source(api, run, attempt, report)
                if source is None:
                    return report
            receipt, expected = source
            report.pop('pages', None)
            report['episodes'].update(dict.fromkeys(expected, 'pending'))
            if not _visible(receipt, get):
                report['detail'] = '正式站尚未确认本批发布版本'
                continue
            matched, note = verify_pages(receipt, run, receipt['source_sha'], api)
            if not matched:
                report['detail'] = note
                continue
            delivered = verify_delivery(expected, get)
            if not _visible(receipt, get):
                report['detail'] = '核验期间正式版本发生变化'
                continue
            report.update(pages=note)
            report['episodes'].update(delivered)
            if any(state != 'verified' for state in delivered.values()):
                report['detail'] = '部分录音或文章尚未核实'
                continue
            if report['generation'] != 'completed':
                report.update(state='partial', detail='已生成部分已交付，整批未完成')
                return report
            current = api(f'actions/runs/{run}')
            if (not _success(current) or current.get('path') != '.github/workflows/tts.yml'
                    or current.get('head_branch') != 'main'
                    or type(current.get('id')) is not int or current['id'] != run
                    or type(current.get('run_attempt')) is not int or current['run_attempt'] != attempt):
                report.update(state='superseded', detail='上游已重跑或当前任务与回执不符')
                return report
            report.update(state='verified', ok=True, detail='本批逐条通过')
            return report
        except READ_ERRORS:
            report['detail'] = '暂时无法读取发布或交付回执'
        except ValueError as exc:
            report.update(state='invalid', detail=str(exc))
            return report
    return report


def _summary(report, dest):
    title = {True: '全部通过', None: '没有新批次', False: '未通过'}[report['ok']]
    print(f"### 音频交付核验 · {title}\n", file=dest)
    print(f"生成任务 {report['run']}，第 {report['attempt']} 次运行。{report['detail']}。", file=dest)
    if report.get('episodes'):
        print('\n| 文章编号 | 录音版本 | 结果 |\n| --- | --- | --- |', file=dest)
        labels = dict(verified='已核实', failed='生成失败', deferred='延期', pending='待确认发布',
                      missing='目录缺失', stale='版本或时长异常', sync='下游待确认', unreadable='读取异常')
        for key, state in report['episodes'].items():
            path = report.get('recordings', {}).get(key, {}).get('path', '')
            version = path.rsplit('-', 1)[-1].split('.')[0] or '—'
            print(f'| {key} | {version} | {labels[state]} |', file=dest)
    if report.get('pages'):
        print(f"\n    {report['pages']}", file=dest)
    if report['ok'] is False:
        print('\n请先核对发布与同步状态。此次检查不会启动补录或重新发布。', file=dest)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('run', type=int)
    cli.add_argument('attempt', type=int)
    args = cli.parse_args()
    report = observe(args.run, args.attempt)
    output = json.dumps(report, ensure_ascii=False, sort_keys=True)
    print(output)
    if os.getenv('GITHUB_STEP_SUMMARY'):
        with open(os.environ['GITHUB_STEP_SUMMARY'], 'a', encoding='utf-8') as dest:
            _summary(report, dest)
    return int(report['ok'] is False)


if __name__ == '__main__':
    raise SystemExit(main())
