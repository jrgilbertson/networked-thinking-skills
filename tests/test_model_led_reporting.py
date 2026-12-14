import json
from copy import deepcopy
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from shared.scripts.audit_inventory import inventory_vault
from shared.scripts.collect_model_judgments import collect_model_judgments
from shared.scripts.apply_model_judgments import compose_inventory
from shared.scripts.model_contract import inventory_cache_key
from shared.scripts.reporting import render_markdown_report
from shared.scripts.base_generation import render_base
from shared.scripts.record_audit_outcome import prepare_outcome
from shared.scripts.audit_review_report import ReviewError, parse_report, note_target, render_report
from tests.test_apply_model_judgments import judgment_for


class ReportRunner:
    def run(self, prompt, *, output_path, stdout_path, stderr_path):
        import re
        output = []
        for path in re.findall(r'Use this exact `note_path`: `([^`]+)`', prompt):
            number = int(Path(path).stem.split()[-1])
            code = 'multi_note' if number < 2 else ('not_atomic' if number < 4 else ('title_body_mismatch' if number == 4 else None))
            output.append(dict(note_path=path, dimension_adjustments={},
                findings=[dict(code=code, message='This synthetic note needs a focused change.')] if code else [],
                factual_risk=False, factual_risk_reason=None, fact_check_required=False, evidence=[]))
        output_path.write_text('\n'.join(json.dumps(j) for j in output))


class ModelLedReportingTest(unittest.TestCase):
    def fixture(self, directory, *, limit=None, count=100):
        root = directory / 'vault'
        (root / 'Atomic Notes').mkdir(parents=True)
        for i in range(count):
            (root / 'Atomic Notes' / f'Note {i:03}.md').write_text(f'---\ntitle: Idea {i}\n---\n# Idea {i}\n\nSynthetic content.')
        inventory = inventory_vault(root, run_id='synthetic-report', parent_targets={f'Note {i:03}' for i in range(count)})
        if inventory:
            inventory[0]['integrity_checks'].append(dict(code='missing_anki_target', source='anki',
                status='failed', priority='P1', message='Repair the stale card link.'))
        evidence = directory / 'evidence'
        evidence.mkdir()
        source = evidence / 'inventory.jsonl'
        source.write_text(''.join(json.dumps(r) + '\n' for r in inventory))
        judgments = evidence / 'judgments.jsonl'
        collect_model_judgments(vault_root=root, inventory_jsonl=source, output_jsonl=judgments,
            raw_dir=evidence / 'raw', max_notes=100, max_chars=100000, runner=ReportRunner(), limit=limit)
        rows, manifest = compose_inventory(inventory, [json.loads(line) for line in judgments.read_text().splitlines()],
            vault_root=root, outputs={'evidence': str(evidence)})
        return root, rows, manifest, evidence

    def test_plain_markdown_recommends_first_and_lists_each_action_note_once(self):
        with tempfile.TemporaryDirectory() as d:
            root, rows, manifest, evidence = self.fixture(Path(d))
            report = render_markdown_report(rows, manifest)
            self.assertLess(report.index('## Recommendation'), report.index('## Coverage'))
            self.assertLess(report.index('## Coverage'), report.index('| # | Priority |'))
            recommendation = report.split('## Recommendation')[1].split('## Coverage')[0]
            self.assertIn('Repair the stale card link.', recommendation)
            self.assertIn('Split bundled ideas', recommendation)
            self.assertIn('100 / 100 model-reviewed', report)
            self.assertIn('5 notes flagged', report)
            self.assertIn('95 need no changes', report)
            parsed = parse_report(report)
            self.assertEqual([i.priority for i in parsed.items], ['P1', 'P1', 'P2', 'P2', 'P3'])
            self.assertEqual([i.number for i in parsed.items], [1, 2, 3, 4, 5])
            self.assertEqual([note_target(i.note) for i in parsed.items].count('Atomic Notes/Note 000.md'), 1)
            self.assertIn('Repair the stale card link.', report)
            self.assertIn('Anki integrity', report)
            self.assertIn('Supporting evidence', report)
            self.assertNotIn('![', report)
            self.assertEqual(report.count('| # | Priority | Note | Recommendation | Action taken |'), 1)
            self.assertNotIn('## P1', report)
            self.assertNotIn('## No Changes', report)
            golden = Path(__file__).parent / 'golden' / 'fixture-model-led-report.md'
            self.assertEqual(report.replace(evidence.resolve().as_uri(), 'evidence/'), golden.read_text())

    def test_concept_order_and_outcomes_survive_regeneration_with_new_items(self):
        with tempfile.TemporaryDirectory() as d:
            _, rows, manifest, _ = self.fixture(Path(d), count=6)
            for row, name in zip(rows, ('Variance', 'Retry', 'Standard deviation', 'Idempotency', 'Standard error', 'New concept')):
                row['note_path'] = 'Atomic Notes/' + name + '.md'
            report = parse_report(render_markdown_report(rows, manifest))
            # Joint review of a three-note probability group and two retry notes.
            by_name = {Path(note_target(i.note)).stem: i for i in report.items}
            report.items = [by_name[name] for name in ('Variance', 'Standard deviation', 'Standard error', 'Retry', 'Idempotency')]
            groups = 'Concept groups: Probability — items ' + ', '.join(str(i.number) for i in report.items[:3])
            groups += '; Retry behavior — items ' + ', '.join(str(i.number) for i in report.items[3:]) + '.'
            report.prefix = report.prefix.replace('| # | Priority |', groups + '\n\n| # | Priority |')
            original_ids = [(i.number, i.identity, [a.id for a in i.actions]) for i in report.items]
            item = report.items[0]
            text = prepare_outcome(render_report(report), dict(
                run_id=report.run_id, item=item.number, action_id=item.actions[0].id,
                event_id='decline-one', status='Declined', timestamp='2030-01-02T03:04:00+00:00',
                description='Keep the concept; formula recall is unnecessary.', actor='Learner'))
            rows[-1]['priority'] = 'P1'
            rows[-1]['findings'] = [dict(code='not_atomic', message='Clarify the new concept.')]
            refreshed = render_markdown_report(rows, manifest, existing_report=text)
            recovered = parse_report(refreshed)
            self.assertEqual([(i.number, i.identity, [a.id for a in i.actions])
                              for i in recovered.items[:-1]], original_ids)
            self.assertEqual(recovered.items[-1].number, 6)
            self.assertIn(groups, refreshed)
            self.assertIn('Keep the concept; formula recall is unnecessary.', refreshed)
            self.assertIn('1 Declined', refreshed)
            self.assertIn('At audit capture:', refreshed)

    def test_partial_coverage_and_pending_base_are_honest(self):
        with tempfile.TemporaryDirectory() as d:
            _, rows, manifest, evidence = self.fixture(Path(d), limit=24)
            report = render_markdown_report(rows, manifest)
            self.assertIn('24 / 100 model-reviewed', report)
            self.assertIn('76 pending', report)
            self.assertIn('19 need no changes', report)
            path = evidence / 'results.jsonl'
            path.write_text(''.join(json.dumps(row) + '\n' for row in rows))
            base = render_base(str(path))
            no_changes = base.split('name: "No Changes"')[1].split('  - type:')[0]
            self.assertNotIn('Note 099.md', no_changes)
            self.assertIn('name: "Unreviewed"', base)

    def test_interrupted_review_paths_and_ids_survive_without_working_files(self):
        with tempfile.TemporaryDirectory() as d:
            _, rows, manifest, _ = self.fixture(Path(d), count=6, limit=1)
            before = deepcopy(rows)
            text = render_markdown_report(rows, manifest)
            self.assertEqual(rows, before)
            self.assertTrue(all(row['score'] is None and row['priority'] is None
                                for row in rows if row['review_status'] != 'reviewed'))
        recovered = parse_report(text)
        self.assertEqual({note_target(item.note) for item in recovered.items},
                         {f'Atomic Notes/Note {i:03}.md' for i in range(6)})
        unfinished = [item for item in recovered.items if any('Complete model review' in a.text for a in item.actions)]
        self.assertEqual(len(unfinished), 5)
        self.assertTrue(all(item.priority == 'P3' for item in unfinished))
        self.assertTrue(all(item.outcomes[0].text == '**Pending**' for item in unfinished))
        self.assertTrue(all('quality is unscored' in item.actions[0].text for item in unfinished))

    def test_legacy_generated_advice_and_coverage_refresh_without_losing_prose(self):
        with tempfile.TemporaryDirectory() as d:
            _, rows, manifest, _ = self.fixture(Path(d), count=2)
            text = render_markdown_report(rows, manifest)
            text = text.replace(' Review related concepts together, with priority ordered within each group. Address urgent integrity failures first.',
                                ' Start with P1 (2 notes), then work through the remaining priorities.')
            text = text.replace('At audit capture: ', '').replace('2 notes flagged;', '2 need action;')
            text = '\n'.join(line for line in text.split('\n') if not line.startswith('Current action outcomes:'))
            text += 'Learner-selected concept group: items 1, 2.\n'
            refreshed = render_markdown_report(rows, manifest, existing_report=text)
            self.assertIn('At audit capture:', refreshed)
            self.assertIn('Current action outcomes:', refreshed)
            self.assertIn('Learner-selected concept group: items 1, 2.', refreshed)
            self.assertNotIn('Start with P1', refreshed)

    def test_generated_advice_uses_the_same_deduplicated_actions_as_the_table(self):
        with tempfile.TemporaryDirectory() as d:
            _, rows, manifest, _ = self.fixture(Path(d), count=1)
            rows[0]['findings'] = [dict(code='missing_frontmatter', message='Add the required frontmatter.')]
            rows[0]['integrity_checks'] = [dict(code='frontmatter', source='frontmatter', status='failed',
                priority='P1', message='Add the required frontmatter.')]
            report = render_markdown_report(rows, manifest)
            rows[0]['priority'] = 'P0'
            revised = render_markdown_report(rows, manifest, existing_report=report)
            self.assertIn('Review related concepts together', revised)
            opening = report.split('## Recommendation\n\n')[1].split('\n\n## Coverage')[0]
            self.assertNotIn("Add YAML frontmatter with the note's metadata.", opening)
            self.assertIn('Add the required frontmatter.', opening)

    def test_sentence_case_action_prefers_failed_exact_check_with_model_fallback(self):
        advice = 'Capitalize the first visible letter of the affected DAE sentence.'
        finding = dict(code='dae_sentence_case', message=advice)
        for first_word, label in [('a', 'Exact integrity check.'), ('A', 'Note quality.')]:
            with self.subTest(first_word=first_word), tempfile.TemporaryDirectory() as d:
                root = Path(d)
                note = root / 'Atomic Notes' / 'Retry.md'
                note.parent.mkdir()
                note.write_text(f'---\ntitle: Retry\n---\n# Retry\n\n{first_word} retry repeats an operation.\n',
                                encoding='utf-8')
                inventory = inventory_vault(root, run_id='sentence-case', parent_targets={'Retry'})
                judgment = judgment_for(inventory[0], findings=[finding])
                rows, manifest = compose_inventory(inventory, [judgment], vault_root=root)
                report = render_markdown_report(rows, manifest)
                opening = report.split('## Recommendation')[1].split('## Coverage')[0]
                self.assertEqual(opening.count(advice), 1)
                actions = parse_report(report).items[0].actions
                self.assertEqual([action.text for action in actions], [f'**{advice}** {label}'])

    def test_regeneration_recovers_ids_and_keeps_source_revisions_pending(self):
        with tempfile.TemporaryDirectory() as d:
            _, rows, manifest, _ = self.fixture(Path(d), count=5)
            first = render_markdown_report(rows, manifest)
            mapping = {note_target(i.note): i.number for i in parse_report(first).items}
            rows.reverse()
            rows[0]['priority'] = 'P0'
            revised = render_markdown_report(rows, manifest, existing_report=first)
            self.assertEqual({note_target(i.note): i.number for i in parse_report(revised).items}, mapping)
            self.assertEqual([i.number for i in parse_report(revised).items], list(mapping.values()))
            changed_number = mapping[rows[0]['note_path']]
            self.assertEqual(next(i for i in parse_report(revised).items if i.number == changed_number).priority, 'P0')
            rows[0]['content_hash'] = 'revised-source'
            newer = parse_report(render_markdown_report(rows, manifest, existing_report=revised))
            changed = next(i for i in newer.items if i.number == changed_number)
            self.assertEqual(len(changed.actions), 2)
            self.assertTrue(all(o.text == '**Pending**' for o in changed.outcomes))

    def test_regeneration_stops_before_discarding_edited_coverage(self):
        with tempfile.TemporaryDirectory() as d:
            _, rows, manifest, _ = self.fixture(Path(d), count=2, limit=1)
            rows[0]['fact_check_required'] = True
            original = render_markdown_report(rows, manifest)
            for prefix in ('At audit capture:', 'Unfinished:', 'Fact-checks pending:', 'Anki:'):
                line = next(line for line in original.splitlines() if line.startswith(prefix))
                edited = original.replace(line, line + ' Learner annotation: preserve this context.')
                with self.subTest(prefix=prefix), self.assertRaisesRegex(ReviewError, 'Coverage.*edited'):
                    render_markdown_report(rows, manifest, existing_report=edited)
            annotated = original.replace('## Coverage\n\n', '## Coverage\n\nA learner observation.\n')
            self.assertIn('A learner observation.', render_markdown_report(rows, manifest, existing_report=annotated))

    def test_regeneration_refreshes_generated_advice_and_preserves_learner_edits(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            partial, complete = root / 'partial', root / 'complete'
            partial.mkdir()
            complete.mkdir()
            _, rows, manifest, _ = self.fixture(partial, count=5, limit=1)
            report = render_markdown_report(rows, manifest)
            self.assertIn('Finish model review for 4 notes before treating this audit as complete.', report)
            _, rows, manifest, _ = self.fixture(complete, count=5)
            rows[0]['priority'] = 'P0'
            refreshed = render_markdown_report(rows, manifest, existing_report=report)
            opening = refreshed.split('## Recommendation\n\n')[1].split('\n\n## Coverage')[0]
            expected = render_markdown_report(rows, manifest).split('## Recommendation\n\n')[1].split('\n\n## Coverage')[0]
            self.assertEqual(opening, expected)
            self.assertIn('Review related concepts together', opening)
            self.assertNotIn('Finish model review', opening)
            edited = report.replace(' Review related concepts together', ' Learner preference: keep this context. Review related concepts together', 1)
            with self.assertRaisesRegex(ReviewError, 'Recommendation.*edited'):
                render_markdown_report(rows, manifest, existing_report=edited)
            pending_rows, pending_manifest = deepcopy(rows), deepcopy(manifest)
            for row in pending_rows:
                row.update(findings=[], integrity_checks=[], review_status='pending', priority='P1')
            pending_manifest['model_coverage'].update(reviewed=0, pending=5)
            pending = render_markdown_report(pending_rows, pending_manifest)
            self.assertIn('Finish model review for 5 notes', pending)
            completed = render_markdown_report(rows, manifest, existing_report=pending)
            self.assertIn(expected, completed)

    def test_special_character_paths_and_math_recommendations_keep_their_content(self):
        with tempfile.TemporaryDirectory() as d:
            _, rows, manifest, _ = self.fixture(Path(d), count=1)
            rows[0]['note_path'] = 'Atomic Notes/λ [example]|math.md'
            rows[0]['findings'][0]['message'] = r'Use $\theta$ with a|b and λ.'
            text = render_markdown_report(rows, manifest)
            item = parse_report(text).items[0]
            self.assertEqual(note_target(item.note), rows[0]['note_path'])
            self.assertIn(r'$\theta$', text)
            self.assertIn(r'a\|b', text)

    def test_large_report_and_zero_action_report_preserve_coverage(self):
        with tempfile.TemporaryDirectory() as d:
            _, rows, manifest, _ = self.fixture(Path(d), count=1)
            large = []
            for n in range(2000):
                row = deepcopy(rows[0])
                row['note_path'] = f'Atomic Notes/Synthetic {n}.md'
                large.append(row)
            manifest['total_notes'] = manifest['model_coverage']['reviewed'] = 2000
            report = parse_report(render_markdown_report(large, manifest))
            self.assertEqual(len(report.items), 2000)
            self.assertEqual(len({i.number for i in report.items}), 2000)
            self.assertTrue(all(len(i.actions) == 2 for i in report.items))
            rows[0].update(priority=None, clean=True, findings=[], integrity_checks=[])
            manifest['total_notes'] = manifest['model_coverage']['reviewed'] = 1
            empty = render_markdown_report(rows, manifest)
            self.assertEqual(parse_report(empty).items, [])
            self.assertIn('1 need no changes', empty)

    def test_held_decision_stays_held_without_claiming_a_fix(self):
        with tempfile.TemporaryDirectory() as d:
            _, rows, manifest, _ = self.fixture(Path(d), count=1)
            manifest['decisions'] = [dict(note_path=rows[0]['note_path'], status='held', message='Learner will review the card later.')]
            report = render_markdown_report(rows, manifest)
            self.assertIn('Held', report)
            self.assertIn('Learner will review the card later.', report)
            self.assertNotIn('Completed:', report)

    def test_generate_cli_publishes_only_one_report_and_resolves_evidence(self):
        with tempfile.TemporaryDirectory() as d:
            root, rows, manifest, evidence = self.fixture(Path(d), count=5)
            row_path, manifest_path = evidence / 'results.jsonl', evidence / 'manifest.json'
            row_path.write_text(''.join(json.dumps(row) + '\n' for row in rows))
            manifest_path.write_text(json.dumps(manifest))
            output = root / 'Reviews' / 'Synthetic run' / 'Audit.md'
            result = subprocess.run([sys.executable, '-m', 'shared.scripts.generate_report', '--jsonl', str(row_path), '--manifest', str(manifest_path), '--output', str(output)], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual([p.name for p in output.parent.iterdir()], ['Audit.md'])
            self.assertIn(evidence.resolve().as_uri(), output.read_text())

    def test_report_preserves_literal_corruption_and_dae_sentence_case_with_empty_model_findings(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d) / 'vault'
            (root / 'Atomic Notes').mkdir(parents=True)
            (root / 'Atomic Notes' / 'Decayed equation.md').write_text(
                '---\ntitle: Decayed equation\n---\n# Decayed equation\n\n'
                'A product formula uses $a \times b$.\n\n'
                'Think of multiplying grid rows by columns.\n\n'
                'For example, compute $2 \times 3 = 6$.\n',
                encoding='utf-8',
            )
            (root / 'Atomic Notes' / 'Lowercase DAE.md').write_text(
                '---\ntitle: Lowercase DAE\n---\n# Lowercase DAE\n\n'
                'a lowercase sentence start should still surface.\n\n'
                'Think of starting a title with a lowercase letter.\n\n'
                'For example, capitalize the first word of the sentence.\n',
                encoding='utf-8',
            )
            inventory = inventory_vault(
                root,
                run_id='integrity-report',
                parent_targets={'Decayed equation', 'Lowercase DAE'},
            )
            judgments = [
                {
                    'contract_digest': item['contract_digest'],
                    'run_id': item['run_id'],
                    'note_path': item['note_path'],
                    'content_hash': item['content_hash'],
                    'cache_key': inventory_cache_key(
                        item,
                        model_identity='synthetic-model',
                        runner_identity='synthetic-runner',
                    ),
                    'model_identity': 'synthetic-model',
                    'runner_identity': 'synthetic-runner',
                    'dimension_adjustments': {},
                    'findings': [],
                    'factual_risk': False,
                    'factual_risk_reason': None,
                    'fact_check_required': False,
                    'evidence': [],
                }
                for item in inventory
            ]
            rows, manifest = compose_inventory(inventory, judgments, vault_root=root)
            report = render_markdown_report(rows, manifest)
            parsed = parse_report(report)
            by_target = {note_target(item.note): item for item in parsed.items}
            self.assertEqual(
                set(by_target),
                {'Atomic Notes/Decayed equation.md', 'Atomic Notes/Lowercase DAE.md'},
            )
            self.assertEqual(by_target['Atomic Notes/Decayed equation.md'].priority, 'P1')
            self.assertTrue(
                any(r'\times' in action.text for action in by_target['Atomic Notes/Decayed equation.md'].actions)
            )
            self.assertEqual(by_target['Atomic Notes/Lowercase DAE.md'].priority, 'P3')
            self.assertTrue(
                any(
                    'Exact integrity check.' in action.text
                    for action in by_target['Atomic Notes/Lowercase DAE.md'].actions
                )
            )
