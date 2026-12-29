"""Bind the visible DataHot release to its exact GitHub Pages deployment."""
import base64
import json
import re


def _success(row):
    return row.get('status') == 'completed' and row.get('conclusion') == 'success'


def _positive(value):
    return type(value) is int and value > 0


def _named(rows, name):
    if not isinstance(rows, list):
        return {}
    matches = [r for r in rows if isinstance(r, dict) and r.get('name') == name]
    return matches[0] if len(matches) == 1 else {}


def verify_pages(release, expected_run, source_sha, api):
    """Read repository-relative REST routes. API transport failures go to the caller."""
    if (not isinstance(release, dict) or not re.fullmatch(r'[1-9][0-9]*', str(expected_run))
            or not isinstance(source_sha, str) or not re.fullmatch(r'[0-9a-f]{40}', source_sha)
            or release.get('run_id') != str(expected_run) or release.get('source_sha') != source_sha
            or release.get('should_publish') is not True):
        return False, '公开发布清单与本批运行号或源提交不符'

    # The Pages commit differs from both the workflow trigger and the source
    # checkout. Pin the manifest lookup to the commit, never to a moving ref.
    ref = api('git/ref/heads/gh-pages')
    obj = ref.get('object')
    if (ref.get('ref') != 'refs/heads/gh-pages' or not isinstance(obj, dict)
            or obj.get('type') != 'commit' or not isinstance(obj.get('sha'), str)
            or not re.fullmatch(r'[0-9a-f]{40}', obj['sha'])):
        return False, '无法确定 gh-pages 发布提交'
    sha = obj['sha']
    file = api(f'contents/data/release.json?ref={sha}')
    if (file.get('path') != 'data/release.json' or file.get('encoding') != 'base64'
            or not isinstance(file.get('content'), str)):
        return False, '缺少 gh-pages 对应的发布清单'
    try:
        raw = base64.b64decode(''.join(file['content'].splitlines()), validate=True)
        committed = json.loads(raw)
    except ValueError:
        return False, 'gh-pages 发布清单不可读'
    if committed != release:
        return False, 'gh-pages 与正式站发布清单不同'

    listing = api(f'actions/runs?head_sha={sha}&per_page=100').get('workflow_runs')
    if not isinstance(listing, list):
        return False, 'Pages 运行列表不可读'
    runs = [r for r in listing if isinstance(r, dict)
            and r.get('path') == 'dynamic/pages/pages-build-deployment'
            and r.get('event') == 'dynamic' and r.get('head_branch') == 'gh-pages'
            and r.get('head_sha') == sha]
    if not runs or any(not _positive(r.get('id')) or not _positive(r.get('run_attempt')) for r in runs):
        return False, '没有对应提交的 Pages 运行回执'
    # Choose before checking success: an earlier green attempt cannot cover a rerun.
    run = max(runs, key=lambda r: (r['id'], r['run_attempt']))
    number, attempt = run['id'], run['run_attempt']
    receipt = f'gh-pages={sha} pages_run={number} attempt={attempt}'
    if not _success(run):
        return False, f'当前 Pages 运行尚未成功 {receipt}'
    jobs = api(f'actions/runs/{number}/attempts/{attempt}/jobs')
    deploy = _named(jobs.get('jobs'), 'deploy')
    if (not _success(deploy) or not _positive(deploy.get('id')) or deploy.get('head_sha') != sha
            or not _positive(deploy.get('run_id')) or deploy['run_id'] != number
            or not _positive(deploy.get('run_attempt')) or deploy['run_attempt'] != attempt
            or not _success(_named(deploy.get('steps'), 'Deploy to GitHub Pages'))):
        return False, f'缺少本次成功的 Pages 部署步骤 {receipt}'
    return True, f'{receipt} deploy_job={deploy["id"]}'
