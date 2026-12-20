import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from shared.scripts.audit_inventory import inventory_vault
from shared.scripts.collect_model_judgments import CommandRunner, _runner_identity
from shared.scripts.model_contract import compute_contract_digest, inventory_cache_key


ROOT = Path(__file__).resolve().parents[1]


class ModelLedInstallTest(unittest.TestCase):
    def test_standalone_default_cli_pipeline_without_repository_imports(self):
        with tempfile.TemporaryDirectory() as d:
            temp = Path(d)
            skill = temp / 'standalone skill'
            shutil.copytree(ROOT / 'skills' / 'atomic-note-audit', skill, ignore=shutil.ignore_patterns('__pycache__'))
            vault = temp / 'note fixture'
            shutil.copytree(ROOT / 'tests' / 'fixtures' / 'tiny-vault', vault)
            evidence, raw = temp / 'evidence', temp / 'raw'
            fake = temp / 'synthetic_runner.py'
            fake.write_text('''import json,re,sys
prompt=sys.stdin.read()
for path in re.findall(r'Use this exact `note_path`: `([^`]+)`',prompt):
 print(json.dumps(dict(note_path=path,dimension_adjustments={},findings=[],factual_risk=False,factual_risk_reason=None,fact_check_required=False,evidence=[])))
''')
            environment = dict(os.environ, PYTHONPATH='', PYTHONDONTWRITEBYTECODE='1')
            def run(script, *args, expected_status=0):
                result = subprocess.run([sys.executable, str(skill / 'scripts' / script), *map(str, args)], cwd=temp,
                    env=environment, capture_output=True, text=True)
                self.assertEqual(result.returncode, expected_status, result.stderr)
                return result
            run('audit_inventory.py', '--vault', vault, '--run-id', 'synthetic-installed', '--evidence-dir', evidence)
            captured = [json.loads(line) for line in (evidence / 'inventory.jsonl').read_text().splitlines()]
            self.assertEqual(len(captured), 13)
            self.assertTrue(all('score' not in row for row in captured))
            expected_digest = compute_contract_digest()
            repo_inventory = {
                row['note_path']: row
                for row in inventory_vault(vault, run_id='synthetic-installed')
            }
            for row in captured:
                self.assertNotIn('schema_version', row)
                self.assertEqual(row['contract_digest'], expected_digest)
                self.assertEqual(row['contract_digest'], repo_inventory[row['note_path']]['contract_digest'])
            command_template = shlex.join([sys.executable, str(fake)])
            expected_runner_identity = _runner_identity(
                CommandRunner(vault_root=vault, command_template=command_template, timeout_seconds=900)
            )
            run('collect_model_judgments.py', '--runner', 'command', '--command', command_template,
                '--model-identity', 'synthetic-model', '--vault', vault, '--inventory-jsonl', evidence / 'inventory.jsonl',
                '--output-jsonl', evidence / 'judgments.jsonl', '--raw-dir', raw)
            collected = [json.loads(line) for line in (evidence / 'judgments.jsonl').read_text().splitlines()]
            self.assertEqual(len(collected), 13)
            for judgment in collected:
                self.assertNotIn('schema_version', judgment)
                self.assertEqual(judgment['contract_digest'], expected_digest)
                expected_key = inventory_cache_key(
                    repo_inventory[judgment['note_path']],
                    model_identity='synthetic-model',
                    runner_identity=expected_runner_identity,
                )
                self.assertEqual(judgment['cache_key'], expected_key)
            run('apply_model_judgments.py', '--vault', vault, '--inventory-jsonl', evidence / 'inventory.jsonl',
                '--model-judgments', evidence / 'judgments.jsonl', '--output-jsonl', evidence / 'results.jsonl',
                '--output-manifest', evidence / 'manifest.json')
            run('validate_jsonl.py', evidence / 'results.jsonl')
            report = temp / 'draft.md'
            run('generate_report.py', '--jsonl', evidence / 'results.jsonl', '--manifest', evidence / 'manifest.json', '--output', report)
            manifest = json.loads((evidence / 'manifest.json').read_text())
            rows = [json.loads(line) for line in (evidence / 'results.jsonl').read_text().splitlines()]
            for artifact in [*captured, *rows, manifest]:
                self.assertNotIn('config_snapshot', artifact)
            self.assertEqual(manifest['model_coverage']['reviewed'], 13)
            self.assertLess(report.read_text().index('## Recommendation'), report.read_text().index('## Coverage'))
            self.assertFalse(evidence.resolve().is_relative_to(vault.resolve()))
            self.assertTrue((skill/'references/audit-review-record.md').is_file())
            self.assertIn('| # | Priority | Note | Recommendation | Action taken |', report.read_text())
            before = {p.relative_to(vault).as_posix():p.read_text() for p in vault.rglob('*.md')}
            first = report.read_text()
            import re
            item_number = int(re.search(r'\| ([0-9]+) <!-- item:', first)[1])
            action_id = re.search(r'<!-- action:([^ ]+) -->', first)[1]
            event = temp/'event.json'
            event.write_text(json.dumps(dict(run_id='synthetic-installed', item=item_number, action_id=action_id,
                event_id='learner-decline', status='Declined', timestamp='2030-01-02T03:04:00+00:00',
                description='Learner chooses to retain this wording.', actor='Learner')))
            shutil.rmtree(evidence)
            shutil.rmtree(raw)
            snapshot = temp/'snapshot.md'
            snapshot.write_text(first)
            resumed = temp/'resumed.md'
            run('record_audit_outcome.py', '--report-snapshot', snapshot, '--event', event, '--draft', resumed)
            self.assertIn('Learner chooses to retain this wording.', resumed.read_text())
            self.assertEqual(resumed.read_text().count('outcome:learner-decline '), 1)
            if shutil.which('node'):
                from tests.test_audit_report_publication import NODE_APP
                state = temp/'simulated-app.json'
                binary = temp/'simulated-obsidian'
                binary.write_text(f'''#!{sys.executable}
import json,subprocess,sys
from pathlib import Path
state=Path({str(state)!r})
code=next(arg[5:] for arg in sys.argv if arg.startswith('code='))
result=subprocess.run(['node','-e',{NODE_APP!r}],input=json.dumps(dict(code=code,files=json.loads(state.read_text()))),capture_output=True,text=True)
value=json.loads(result.stdout)
state.write_text(json.dumps(value['files']))
print(value.get('stdout',''))
print(value.get('stderr',''),file=sys.stderr)
sys.exit(0 if value['ok'] else 1)
''')
                binary.chmod(0o755)
                publish = ['publish_audit_report.py', '--vault', 'Simulated app only', '--obsidian-binary', binary]
                for folder, flags in [('Reviews/Atomic Note Audits', []), ('Reviews/Audits', ['--output-folder', 'Reviews/Audits'])]:
                    with self.subTest(folder=folder):
                        state.write_text(json.dumps(before))
                        receipt = run(*publish, '--draft', report, '--timestamp', '203001020304', *flags)
                        path = json.loads(receipt.stdout)['path']
                        self.assertEqual(path, f'{folder}/203001020304 Atomic note audit.md')
                        refresh = [*publish, '--draft', resumed, '--report-path', path, '--expected-snapshot', snapshot]
                        if flags:
                            rejected = run(*refresh, expected_status=1)
                            self.assertIn('unexpected report destination', rejected.stderr)
                            self.assertEqual(json.loads(state.read_text()), {**before, path: first})
                        run(*refresh, *flags)
                        self.assertEqual(json.loads(state.read_text()), {**before, path: resumed.read_text()})
            self.assertEqual({p.relative_to(vault).as_posix():p.read_text() for p in vault.rglob('*.md')}, before)

            (vault / 'Library/Ideas').mkdir(parents=True)
            (vault / 'Library/Maps').mkdir()
            (vault / 'Library/Ideas/Concept.md').write_text('# Concept')
            (vault / 'Library/Maps/Index.md').write_text('[[Concept]]')
            run('audit_inventory.py', '--vault', vault, '--run-id', 'custom', '--evidence-dir', evidence,
                '--atomic-notes-folder', 'Library/Ideas', '--structure-notes-folder', 'Library/Maps')
            custom = json.loads((evidence / 'inventory.jsonl').read_text())
            self.assertEqual(custom['note_path'], 'Library/Ideas/Concept.md')
            parent = next(check for check in custom['integrity_checks'] if check['code'] == 'parent_link')
            self.assertEqual(parent['status'], 'passed')
