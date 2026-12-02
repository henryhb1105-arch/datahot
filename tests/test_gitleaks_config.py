import os
import shutil
import subprocess
import tempfile
import unittest
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCANNER = os.environ.get("GITLEAKS_BIN") or shutil.which("gitleaks")
if not SCANNER and (ROOT / "gitleaks").exists():
    SCANNER = str(ROOT / "gitleaks")


@unittest.skipUnless(SCANNER, "Gitleaks binary is required for integration checks")
class GitleaksBoundaryTests(unittest.TestCase):
    def scan_header(self, header, value):
        with tempfile.TemporaryDirectory() as directory:
            fixture = Path(directory) / "example.sh"
            fixture.write_text("curl https://example.test -H '" + header + ": " + value + "'\n")
            result = subprocess.run([
                SCANNER, "dir", "--config", str(ROOT / ".gitleaks.toml"),
                "--redact", "--no-banner", directory,
            ], capture_output=True, text=True, timeout=30)
            self.assertIn(result.returncode, (0, 1), "scanner could not run")
            return result.returncode

    def test_documentation_literals_are_accepted(self):
        self.assertEqual(self.scan_header("X-ClickHouse-Key", "YOUR-PASSWORD"), 0)
        self.assertEqual(self.scan_header("Authorization", "Bearer YOUR_COHERE_API_KEY"), 0)

    def test_arbitrary_credentials_and_extended_placeholders_are_blocked(self):
        for value in (uuid.uuid4().hex, "YOUR-PASSWORD-" + uuid.uuid4().hex):
            with self.subTest(kind="nonliteral ClickHouse credential"):
                self.assertEqual(self.scan_header("X-ClickHouse-Key", value), 1)
        self.assertEqual(self.scan_header("Authorization", "Bearer " + uuid.uuid4().hex), 1)


class DataWritebackBoundaryTests(unittest.TestCase):
    def test_staged_content_is_scanned_before_commit(self):
        workflow = (ROOT / ".github/workflows/update.yml").read_text()
        stage = workflow.index("git add -- site/data")
        scan = workflow.index("./gitleaks git --pre-commit --staged --redact .")
        commit = workflow.index('git commit -m "chore:')
        quarantine = workflow.index("python3 pipeline/quarantine_secrets.py")
        build = workflow.index("python3 pipeline/build_site.py")
        self.assertLess(stage, quarantine)
        self.assertLess(quarantine, build)
        self.assertLess(stage, scan)
        self.assertLess(scan, commit)


class ReviewedPublicValueStructureTests(unittest.TestCase):
    def test_reviewed_values_are_exact_and_bound_to_catalog_paths(self):
        import json
        import re
        payload = json.loads((ROOT / 'tests/fixtures/public-sourcegraph-values.json').read_text())
        groups = payload['groups']
        values = [value for group in groups for value in group['values']]
        self.assertEqual([len(group['values']) for group in groups], [77, 251, 1])
        self.assertEqual(len(set(values)), 329)
        self.assertTrue(all(re.fullmatch(r'[a-f0-9]{40}', value) for value in values))
        self.assertTrue(all(group['sources'] and all(url.startswith('https://') for url in group['sources']) for group in groups))
        rule = (ROOT / '.gitleaks.toml').read_text().split('id = "sourcegraph-access-token"', 1)[1]
        self.assertIn('condition = "AND"', rule)
        self.assertIn('regexTarget = "secret"', rule)
        self.assertEqual(re.findall(r'paths\s*=\s*\[(.*?)\]', rule, re.S), ["'''^site/data/latest\\.json$''', '''^data/latest\\.json$'''"])
        exact = re.findall(r"'''\^([a-f0-9]{40})\$'''", rule)
        self.assertTrue(set(exact) == set(values), 'Every exception needs reviewed provenance, with no generic hex pattern')
        self.assertEqual(len(exact), 329)
        self.assertNotIn('regexTarget = "line"', rule)


@unittest.skipUnless(SCANNER, "Gitleaks binary is required for integration checks")
class ReviewedPublicValueScannerTests(unittest.TestCase):
    @staticmethod
    def reviewed_values():
        import json
        data = json.loads((ROOT / 'tests/fixtures/public-sourcegraph-values.json').read_text())
        return [value for group in data['groups'] for value in group['values']]

    def scan_tree(self, files):
        import json
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            def git(*args):
                subprocess.run(['git', *args], cwd=root, check=True, capture_output=True)
            git('init'); git('config', 'user.name', 'Test'); git('config', 'user.email', 'test@example.invalid')
            (root / '.keep').write_text('baseline\n')
            git('add', '.'); git('-c', 'commit.gpgsign=false', 'commit', '-m', 'test baseline')
            shutil.copyfile(ROOT / '.gitleaks.toml', root / '.gitleaks.toml')
            for relative, content in files.items():
                target = root / relative; target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(content if isinstance(content, bytes) else content.encode())
            git('add', '.')
            report = root / 'report.json'
            result = subprocess.run([SCANNER, 'git', '--pre-commit', '--staged', '--redact', '--no-banner',
                '--config', str(root / '.gitleaks.toml'), '--report-format', 'json', '--report-path', str(report), '.'],
                cwd=root, capture_output=True, text=True, timeout=90)
            self.assertIn(result.returncode, (0, 1), 'Original scanner must run successfully')
            return json.loads(report.read_text()) if report.exists() else []

    def test_every_reviewed_value_is_accepted_in_the_catalog(self):
        import json
        payload = {'events': [{'body': 'sourcegraph public reference ' + value} for value in self.reviewed_values()]}
        findings = self.scan_tree({name: json.dumps(payload) for name in ['site/data/latest.json', 'data/latest.json']})
        self.assertEqual(len(findings), 0, 'All reviewed values should be accepted only at the designated catalog path')

    def test_neighboring_tokens_and_prefixed_public_value_stay_blocked(self):
        import json
        approved = self.reviewed_values()[0]
        bare = uuid.uuid4().hex + uuid.uuid4().hex[:8]
        prefixed = 'sgp_' + uuid.uuid4().hex + uuid.uuid4().hex[:8]
        disguised = 'sgp_' + approved
        generic = uuid.uuid4().hex + uuid.uuid4().hex
        # One physical line: a line-level public URL exception would hide neighbors.
        body = 'sourcegraph https://github.com/example/project/commit/' + approved + ' ' + prefixed + ' ' + bare + ' ' + disguised
        findings = self.scan_tree({name: json.dumps({'body': body, 'api_key': generic}) for name in ['site/data/latest.json', 'data/latest.json']})
        # --redact may redact Secret in the JSON report; assert independent match positions.
        source_rows = [row for row in findings if row.get('RuleID') == 'sourcegraph-access-token']
        for name in ['site/data/latest.json', 'data/latest.json']:
            self.assertEqual(sum(row.get('File') == name for row in source_rows), 3, 'Only the exact public value may be exempted, not its same-line neighbors or token-prefixed form')
            self.assertTrue(any(row.get('RuleID') == 'generic-api-key' and row.get('File') == name for row in findings), 'Other credential rules must remain active in each catalog')

    def test_approved_values_are_not_exempted_in_other_paths(self):
        value = self.reviewed_values()[0]
        paths = ['site/data/candidate_cache.json', 'site/data/cluster_cache.json', 'site/data/latest.json.backup',
                 'data/candidate_cache.json', 'data/cluster_cache.json', 'data/latest.json.backup',
                 'nested/data/latest.json', 'notes.txt']
        findings = self.scan_tree({name: 'sourcegraph ' + value for name in paths})
        found_paths = {row.get('File') for row in findings if row.get('RuleID') == 'sourcegraph-access-token'}
        self.assertEqual(found_paths, set(paths), 'The exact-path AND condition must not become a broad file or cache exception')

    def test_new_config_fixtures_tests_and_documentation_do_not_self_trigger(self):
        paths = ['.gitleaks.toml', 'tests/fixtures/public-sourcegraph-values.json',
                 'tests/test_gitleaks_config.py', 'tests/test_quarantine_secrets.py', 'docs/secret-scan-exceptions.md']
        findings = self.scan_tree({name: (ROOT / name).read_bytes() for name in paths})
        self.assertEqual(len(findings), 0, 'New implementation and provenance files must pass the original scanner without widening exceptions')


@unittest.skipUnless(SCANNER, "Gitleaks binary is required for integration checks")
class PublicBrowserStorageScannerTests(unittest.TestCase):
    @staticmethod
    def storage_values():
        import re
        source = (ROOT / 'pipeline/assets/for-me.js').read_text()
        constants = dict(re.findall(r'\b([A-Z_]+KEY)\s*=\s*"([^"]+)"', source))
        return {name: constants[name] for name in ['EXPOSURE_KEY', 'VISIT_KEY']}

    def scan(self, files):
        return ReviewedPublicValueScannerTests.scan_tree(self, files)

    def test_authored_source_test_and_published_asset_are_accepted(self):
        source = (ROOT / 'pipeline/assets/for-me.js').read_bytes()
        findings = self.scan({'pipeline/assets/for-me.js': source, 'for-me.js': source,
                             'tests/for-you-freshness-browser.cjs': (ROOT / 'tests/for-you-freshness-browser.cjs').read_bytes()})
        self.assertEqual(len(findings), 0, 'Only verified public browser identifiers should be excluded')

    def test_neighboring_credentials_remain_blocked_at_every_approved_path(self):
        values = self.storage_values()
        for name, value in values.items():
            paths = ['pipeline/assets/for-me.js', 'for-me.js']
            if name == 'EXPOSURE_KEY':
                paths.append('tests/for-you-freshness-browser.cjs')
            # Keep both assignments on the same physical line to reject line-level exceptions.
            # Deterministic high entropy avoids an occasionally low-entropy random canary.
            canary = 'zQ8nK1mT7vR2sF9bJ4dW6cY0pL3xH5aE'
            content = 'const ' + name + ' = "' + value + '", api_key = "' + canary + '";\n'
            findings = self.scan({path: content for path in paths})
            for path in paths:
                self.assertEqual(sum(row.get('File') == path and row.get('RuleID') == 'generic-api-key' for row in findings), 1,
                                 'An approved public identifier cannot hide its neighboring credential')

    def test_identifier_prefixes_suffixes_and_other_paths_are_not_exempted(self):
        for name, value in self.storage_values().items():
            paths = ['site/for-me.js', 'nested/for-me.js', 'pipeline/assets/other.js', 'tests/other.cjs']
            if name == 'VISIT_KEY':
                paths.append('tests/for-you-freshness-browser.cjs')
            files = {path: 'const ' + name + ' = "' + value + '";\n' for path in paths}
            files['for-me.js'] = '\n'.join('const api_key = "' + variant + '";' for variant in ['Zq8N7m2T-' + value, value + '-Zq8N7m2T'])
            findings = self.scan(files)
            for path in paths:
                self.assertTrue(any(row.get('File') == path and row.get('RuleID') == 'generic-api-key' for row in findings),
                                'Public identifier exceptions must require the exact approved path')
            self.assertEqual(sum(row.get('File') == 'for-me.js' and row.get('RuleID') == 'generic-api-key' for row in findings), 2,
                             'An extended identifier is not the exact public value')
