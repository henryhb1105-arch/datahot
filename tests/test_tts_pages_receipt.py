"""A green unrelated build must not acknowledge this batch. No network I/O."""
import base64
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ops.tts_delivery.tts_pages_receipt import verify_pages


SOURCE, PAGES, OLD = 'a' * 40, 'b' * 40, 'c' * 40
GENERATOR = 810
GREEN = dict(status='completed', conclusion='success')


class PagesReceipt(unittest.TestCase):
    def setUp(self):
        self.live = dict(source_sha=SOURCE, run_id=str(GENERATOR),
                         generated_at='2026-12-29T08:51:01+00:00', should_publish=True)
        self.stored = dict(self.live)
        self.ref = dict(type='commit', sha=PAGES)
        self.run = dict(id=820, run_attempt=1, name='pages build and deployment',
                        path='dynamic/pages/pages-build-deployment', head_branch='gh-pages',
                        head_sha=PAGES, event='dynamic', **GREEN)
        self.runs = [self.run]
        self.step = dict(name='Deploy to GitHub Pages', **GREEN)
        self.deploy = dict(name='deploy', id=830, run_id=820, run_attempt=1,
                           head_sha=PAGES, steps=[self.step], **GREEN)
        self.jobs = [dict(self.deploy, id=829, name='build', steps=[]), self.deploy]
        self.requests = []

    def api(self, path):
        self.requests.append(path)
        url = urlsplit(path)
        self.assertFalse(url.netloc)
        query = parse_qs(url.query)
        if url.path == 'git/ref/heads/gh-pages':
            return dict(ref='refs/heads/gh-pages', object=self.ref)
        if url.path == 'contents/data/release.json':
            self.assertEqual(query['ref'], [PAGES])  # Immutable ref, not a moving branch.
            data = base64.encodebytes(json.dumps(self.stored).encode()).decode()
            return dict(path='data/release.json', type='file', encoding='base64', content=data)
        if url.path == 'actions/runs':
            self.assertEqual(query['head_sha'], [PAGES])
            return dict(workflow_runs=self.runs)
        self.assertRegex(url.path, r'^actions/runs/[0-9]+/attempts/[0-9]+/jobs$')
        return dict(jobs=self.jobs)

    def matches(self, api=None):
        result, _ = verify_pages(self.live, GENERATOR, SOURCE, api or self.api)
        return result

    def test_binds_jobs_to_deployed_commit_and_latest_attempt(self):
        self.runs.insert(0, dict(self.run, id=999, head_sha=OLD))
        self.runs.append(dict(self.run, id=998, path='other.yml'))
        self.run['run_attempt'] = self.deploy['run_attempt'] = 2
        self.assertTrue(self.matches())
        self.assertIn('actions/runs/820/attempts/2/jobs', [urlsplit(p).path for p in self.requests])

    def test_rejects_wrong_source_or_generator_even_when_live_equals_stored(self):
        for change in (dict(source_sha=OLD), dict(run_id='811'), dict(source_sha=SOURCE[:9]),
                       dict(should_publish=False)):
            with self.subTest(change=change), patch.dict(self.live, change), patch.dict(self.stored, change):
                self.assertFalse(self.matches())

    def test_same_run_and_source_but_different_release_is_not_a_receipt(self):
        self.stored['generated_at'] = '2026-12-29T07:45:00+00:00'
        self.assertFalse(self.matches())

    def test_wrong_dynamic_run_cannot_supply_evidence(self):
        for change in (dict(path='other.yml'), dict(event='push'), dict(head_branch='main'),
                       dict(head_sha=SOURCE), dict(status='in_progress'), dict(conclusion='failure')):
            with self.subTest(change=change), patch.dict(self.run, change):
                self.assertFalse(self.matches())

    def test_earlier_success_does_not_cover_new_pending_run_or_rerun(self):
        for change in (dict(id=821), dict(run_attempt=2)):
            with self.subTest(change=change):
                self.runs = [self.run, dict(self.run, status='in_progress', conclusion=None, **change)]
                self.assertFalse(self.matches())

    def test_build_only_or_deploy_from_another_attempt_is_insufficient(self):
        for change in (dict(name='report-build-status'), dict(run_id=811), dict(run_attempt=2),
                       dict(head_sha=OLD), dict(steps=[])):
            with self.subTest(change=change), patch.dict(self.deploy, change):
                self.assertFalse(self.matches())

    def test_deploy_job_and_deployment_step_must_both_be_successful(self):
        for obj in (self.deploy, self.step):
            for change in (dict(conclusion='skipped'), dict(conclusion='failure'),
                           dict(status='in_progress', conclusion=None)):
                with self.subTest(name=obj['name'], change=change), patch.dict(obj, change):
                    self.assertFalse(self.matches())

    def test_green_step_with_unrelated_name_is_not_the_deployment(self):
        self.step['name'] = 'Upload artifact'
        self.assertFalse(self.matches())

    def test_ambiguous_deploy_or_deployment_step_cannot_pass(self):
        self.jobs.append(dict(self.deploy, id=831, conclusion='failure'))
        self.assertFalse(self.matches())
        self.jobs.pop()
        self.deploy['steps'].append(dict(self.step, conclusion='skipped'))
        self.assertFalse(self.matches())

    def test_damaged_metadata_never_counts_as_a_receipt(self):
        for part, invalid in (('git/ref/', {'ref': 'refs/heads/gh-pages', 'object': None}),
                              ('contents/', {'path': 'data/release.json', 'encoding': 'base64',
                                             'content': '!!!'}),
                              ('actions/runs?', {'workflow_runs': 1}),
                              ('actions/runs/', {'jobs': {}})):
            with self.subTest(part=part):
                self.assertFalse(self.matches(lambda p: invalid if p.startswith(part) else self.api(p)))


if __name__ == '__main__':
    unittest.main()
