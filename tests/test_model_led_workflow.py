import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import shared.scripts.model_contract as model_contract
from shared.scripts.audit_inventory import inventory_vault
from shared.scripts.collect_model_judgments import collect_model_judgments, RunnerInvocationError
from shared.scripts.apply_model_judgments import compose_inventory
from shared.scripts.schema_validation import ValidationError, validate_audit_run_pair
from shared.scripts.obsidian_adapter import ObsidianTransportError


class SyntheticRunner:
    def __init__(self, *, broken=False, split=False):
        self.calls = 0
        self.broken = broken
        self.split = split

    def run(self, prompt, *, output_path, stdout_path, stderr_path):
        import re
        self.calls += 1
        if self.broken:
            raise RunnerInvocationError('synthetic runner unavailable')
        paths = re.findall(r'Use this exact `note_path`: `([^`]+)`', prompt)
        if self.split and len(paths) > 1:
            output_path.write_text('invalid JSON')
            return
        output_path.write_text('\n'.join(json.dumps(dict(note_path=p, dimension_adjustments={}, findings=[], factual_risk=False, factual_risk_reason=None, fact_check_required=False, evidence=[])) for p in paths))


class ModelLedWorkflowTest(unittest.TestCase):
    def setup_run(self, d, count=3):
        root = Path(d) / 'vault'
        (root / 'Atomic Notes').mkdir(parents=True)
        for i in range(count):
            (root / 'Atomic Notes' / f'Note {i}.md').write_text(f'---\ntitle: Example {i}\n---\n# Example {i}\n\nSynthetic idea.')
        rows = inventory_vault(root, run_id='synthetic')
        inventory = Path(d) / 'inventory.jsonl'
        inventory.write_text(''.join(json.dumps(row) + '\n' for row in rows))
        return root, rows, inventory, Path(d) / 'judgments.jsonl'

    def collect(self, root, inventory, output, runner, **kwargs):
        return collect_model_judgments(vault_root=root, inventory_jsonl=inventory, output_jsonl=output,
            raw_dir=output.parent / 'raw', max_notes=20, max_chars=50000, runner=runner, **kwargs)

    def test_partial_scope_stays_unscored_and_resume_is_bound(self):
        with tempfile.TemporaryDirectory() as d:
            root, inventory, path, output = self.setup_run(d)
            runner = SyntheticRunner()
            self.collect(root, path, output, runner, limit=1, model_identity='synthetic-model')
            judgments = [json.loads(line) for line in output.read_text().splitlines()]
            self.assertNotIn('schema_version', judgments[0])
            rows, manifest = compose_inventory(inventory, judgments, vault_root=root)
            for artifact in (inventory[0], rows[0], manifest):
                self.assertNotIn('schema_version', artifact)
                self.assertEqual(artifact['config_snapshot']['schema_version'], '1.0.0')
            self.assertEqual(manifest['model_coverage']['reviewed'], 1)
            self.assertEqual(manifest['model_coverage']['pending'], 2)
            self.assertTrue(all(row['score'] is None and not row['clean'] for row in rows[1:]))
            self.collect(root, path, output, runner, model_identity='synthetic-model')
            self.assertEqual(runner.calls, 2)
            self.collect(root, path, output, runner, model_identity='synthetic-model')
            self.assertEqual(runner.calls, 2)

    def test_changed_source_is_stale_at_composition(self):
        with tempfile.TemporaryDirectory() as d:
            root, inventory, path, output = self.setup_run(d, 1)
            self.collect(root, path, output, SyntheticRunner(), model_identity='synthetic-model')
            (root / inventory[0]['note_path']).write_text('Changed content.')
            rows, manifest = compose_inventory(inventory, [json.loads(output.read_text())], vault_root=root)
            self.assertEqual(rows[0]['review_status'], 'stale')
            self.assertIsNone(rows[0]['score'])
            self.assertEqual(manifest['model_coverage']['stale'], 1)

    def test_unknown_identity_has_no_cross_run_cache_reuse(self):
        with tempfile.TemporaryDirectory() as d:
            root, inventory, path, output = self.setup_run(d, 1)
            runner = SyntheticRunner()
            self.collect(root, path, output, runner)
            inventory[0]['run_id'] = 'new-synthetic-run'
            path.write_text(json.dumps(inventory[0]) + '\n')
            self.collect(root, path, output, runner)
            self.assertEqual(runner.calls, 2)

    def test_failed_invocation_does_not_split_and_is_visible(self):
        with tempfile.TemporaryDirectory() as d:
            root, inventory, path, output = self.setup_run(d)
            runner = SyntheticRunner(broken=True)
            with self.assertRaises(RunnerInvocationError):
                self.collect(root, path, output, runner)
            self.assertEqual(runner.calls, 1)
            status = json.loads(output.with_suffix('.status.json').read_text())
            rows, manifest = compose_inventory(inventory, [], vault_root=root, collection_status=status)
            self.assertEqual(manifest['model_coverage']['failed'], 3)
            self.assertTrue(all(row['score'] is None for row in rows))

    def test_invalid_batch_splits_and_persists_validated_results(self):
        with tempfile.TemporaryDirectory() as d:
            root, inventory, path, output = self.setup_run(d, 2)
            runner = SyntheticRunner(split=True)
            self.collect(root, path, output, runner)
            self.assertEqual(runner.calls, 3)
            rows, manifest = compose_inventory(inventory, [json.loads(line) for line in output.read_text().splitlines()], vault_root=root)
            validate_audit_run_pair(rows, manifest)
            self.assertEqual(manifest['model_coverage']['reviewed'], 2)

    def test_inventory_mode_rejects_scored_baseline(self):
        with tempfile.TemporaryDirectory() as d:
            root, rows, path, output = self.setup_run(d, 1)
            path.write_text(json.dumps({'schema_version': '1.0.0', 'score': 100}) + '\n')
            with self.assertRaisesRegex(ValidationError, 'inventory'):
                self.collect(root, path, output, SyntheticRunner())

    def test_changed_model_invalidates_completed_stream(self):
        with tempfile.TemporaryDirectory() as d:
            root, inventory, path, output = self.setup_run(d, 1)
            runner = SyntheticRunner()
            self.collect(root, path, output, runner, model_identity='synthetic-model-a')
            self.collect(root, path, output, runner, model_identity='synthetic-model-b')
            self.assertEqual(runner.calls, 2)

    def test_auto_model_identity_does_not_establish_cross_run_provenance(self):
        with tempfile.TemporaryDirectory() as d:
            root, inventory, path, output = self.setup_run(d, 1)
            runner = SyntheticRunner()
            self.collect(root, path, output, runner, model_identity='Auto')
            inventory[0]['run_id'] = 'new-synthetic-run'
            path.write_text(json.dumps(inventory[0]) + '\n')
            self.collect(root, path, output, runner, model_identity='Auto')
            self.assertEqual(runner.calls, 2)

    def test_quality_is_separate_from_exact_failures(self):
        with tempfile.TemporaryDirectory() as d:
            root, inventory, path, output = self.setup_run(d, 1)
            self.collect(root, path, output, SyntheticRunner())
            rows, manifest = compose_inventory(inventory, [json.loads(output.read_text())], vault_root=root)
            self.assertEqual(rows[0]['score'], 100)
            self.assertTrue(rows[0]['clean'])
            self.assertEqual(rows[0]['priority'], 'P2')  # Missing parent, independently checked.
            self.assertTrue(any(c['source'] == 'anki' and c['status'] == 'not_checked' for c in rows[0]['integrity_checks']))
            manifest['model_coverage']['pending'] += 1
            with self.assertRaises(ValidationError):
                validate_audit_run_pair(rows, manifest)

    def test_collection_records_unavailable_when_app_reader_disconnects(self):
        with tempfile.TemporaryDirectory() as d:
            root, inventory, path, output = self.setup_run(d, 1)
            def reader(path):
                raise ObsidianTransportError('synthetic app unavailable')
            runner = SyntheticRunner()
            with self.assertRaisesRegex(RuntimeError, 'unavailable'):
                self.collect(root, path, output, runner, source_reader=reader)
            self.assertEqual(runner.calls, 0)
            status = json.loads(output.with_suffix('.status.json').read_text())
            self.assertEqual(status['states'][inventory[0]['note_path']]['status'], 'unavailable')

    def test_composition_reports_unavailable_when_app_reader_disconnects(self):
        with tempfile.TemporaryDirectory() as d:
            root, inventory, path, output = self.setup_run(d, 1)
            def reader(path):
                raise ObsidianTransportError('synthetic app unavailable')
            rows, manifest = compose_inventory(inventory, [], vault_root=root, source_reader=reader)
            self.assertEqual(manifest['model_coverage']['unavailable'], 1)
            self.assertIsNone(rows[0]['score'])
            self.assertFalse(rows[0]['clean'])
            self.assertTrue(all(c['status'] == 'not_checked' for c in rows[0]['integrity_checks']))

    def test_source_preflight_failure_leaves_other_notes_pending(self):
        for failure in ('changed', 'unavailable'):
            with self.subTest(failure=failure), tempfile.TemporaryDirectory() as d:
                root, inventory, path, output = self.setup_run(d)
                affected = inventory[1]['note_path']
                def reader(note_path):
                    if note_path == affected:
                        if failure == 'unavailable':
                            raise ObsidianTransportError('synthetic app unavailable')
                        return 'Changed source'
                    return (root / note_path).read_text()
                with self.assertRaises(RuntimeError):
                    self.collect(root, path, output, SyntheticRunner(), source_reader=reader)
                status = json.loads(output.with_suffix('.status.json').read_text())
                expected = {row['note_path']: 'pending' for row in inventory}
                expected[affected] = 'unavailable' if failure == 'unavailable' else 'stale'
                self.assertEqual({key: entry['status'] for key, entry in status['states'].items()}, expected)
                _, manifest = compose_inventory(inventory, [], vault_root=root, collection_status=status, source_reader=reader)
                self.assertEqual(manifest['model_coverage']['pending'], 2)

    def test_doctrine_rubric_and_prompt_edits_invalidate_cache_and_mark_stale(self):
        repo_refs = Path(__file__).resolve().parents[1] / 'shared' / 'references'
        with tempfile.TemporaryDirectory() as d:
            refs_dir = Path(d) / 'references'
            refs_dir.mkdir()
            for name in ('doctrine.md', 'audit-rubric.md'):
                shutil.copy2(repo_refs / name, refs_dir / name)

            with patch.object(model_contract, 'DEFAULT_REFERENCES_DIR', refs_dir):
                root, inventory1, path, output = self.setup_run(d, 1)
                runner = SyntheticRunner()
                self.collect(root, path, output, runner, model_identity='synthetic-model')
                self.assertEqual(runner.calls, 1)
                first_judgment = json.loads(output.read_text(encoding='utf-8').splitlines()[0])
                self.assertNotIn('schema_version', first_judgment)
                self.assertEqual(first_judgment['contract_digest'], inventory1[0]['contract_digest'])
                self.assertTrue(first_judgment['cache_key'].startswith('model-judgment:v2:'))

                # Editing doctrine.md invalidates cached judgment on fresh inventory and marks old judgment stale.
                doctrine_path = refs_dir / 'doctrine.md'
                doctrine_path.write_text(
                    doctrine_path.read_text(encoding='utf-8') + '\nRefinement note.\n',
                    encoding='utf-8',
                )
                inventory2 = inventory_vault(root, run_id='synthetic-2')
                self.assertNotEqual(inventory2[0]['contract_digest'], inventory1[0]['contract_digest'])

                stale_rows, stale_manifest = compose_inventory(inventory2, [first_judgment], vault_root=root)
                self.assertEqual(stale_rows[0]['review_status'], 'stale')
                self.assertIsNone(stale_rows[0]['score'])
                self.assertFalse(stale_rows[0]['clean'])
                self.assertEqual(stale_manifest['model_coverage']['stale'], 1)

                path.write_text(''.join(json.dumps(row) + '\n' for row in inventory2), encoding='utf-8')
                self.collect(root, path, output, runner, model_identity='synthetic-model')
                self.assertEqual(runner.calls, 2)

                # Patching render_model_judgment_prompt also invalidates cached judgments.
                with patch.object(
                    model_contract,
                    'render_model_judgment_prompt',
                    return_value='Updated prompt wording.\n',
                ):
                    inventory3 = inventory_vault(root, run_id='synthetic-3')
                    self.assertNotEqual(inventory3[0]['contract_digest'], inventory2[0]['contract_digest'])
                    path.write_text(''.join(json.dumps(row) + '\n' for row in inventory3), encoding='utf-8')
                    self.collect(root, path, output, runner, model_identity='synthetic-model')
                    self.assertEqual(runner.calls, 3)

    def test_stale_inventory_contract_digest_fails_before_runner_invocation(self):
        with tempfile.TemporaryDirectory() as d:
            root, inventory, path, output = self.setup_run(d, 1)
            inventory[0]['contract_digest'] = '0' * 64
            path.write_text(json.dumps(inventory[0]) + '\n', encoding='utf-8')
            runner = SyntheticRunner()
            with self.assertRaisesRegex(ValidationError, 'contract_digest'):
                self.collect(root, path, output, runner)
            self.assertEqual(runner.calls, 0)
