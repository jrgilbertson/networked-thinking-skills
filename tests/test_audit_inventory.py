from contextlib import redirect_stderr, redirect_stdout
import hashlib
import io
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from shared.scripts.audit_inventory import evidence_directory, inventory_vault, main
from shared.scripts.model_contract import compute_contract_digest
from shared.scripts.obsidian_adapter import ObsidianAdapter, ObsidianTransportError
from shared.scripts.schema_validation import ValidationError, validate_inventory_row
from tests.test_audit_report_publication import AppAdapter


class FakeAnki:
    def __init__(self, disconnected=False):
        self.actions = []
        self.disconnected = disconnected

    def invoke(self, action, params):
        self.actions.append(action)
        if self.disconnected:
            raise RuntimeError('unavailable')
        return []


class AuditInventoryTest(unittest.TestCase):
    def make_note(self, root, name, content):
        p = root / 'Atomic Notes' / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content)

    def run_cli(self, root, *args):
        evidence = root.parent / 'evidence'
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()) as errors:
            status = main(['--vault', str(root), '--run-id', 'synthetic', '--evidence-dir', str(evidence), *args])
        return status, errors.getvalue()

    def assert_invalid_inventory(self, root, *, selected=False, **folders):
        paths = ['First.md'] if selected else None
        with self.assertRaises(ValidationError):
            inventory_vault(root, run_id='synthetic', note_paths=paths, **folders)
        args = ['--note-path', paths[0]] if selected else []
        for name, value in folders.items():
            args.extend(['--' + name.replace('_', '-'), value])
        status, errors = self.run_cli(root, *args)
        self.assertEqual(status, 1)
        self.assertTrue(errors.strip())
        self.assertNotIn('Traceback', errors)

    def test_default_and_custom_folders_ignore_legacy_config(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d) / 'vault'
            self.make_note(root, 'First.md', '# First')
            for folder in ('Structure Notes', 'Library/Ideas', 'Library/Maps', '.networked-thinking'):
                (root / folder).mkdir(parents=True)
            (root / 'Structure Notes/Index.md').write_text('[[First]]')
            (root / 'Library/Ideas/Second.md').write_text('# Second')
            (root / 'Library/Maps/Index.md').write_text('[[Second]]')
            (root / '.networked-thinking/config.json').write_text(json.dumps({
                'atomic_notes_folder': 'Archive', 'structure_notes_folder': 'Old maps',
            }))
            for atomic, structure, expected in (
                (None, None, 'Atomic Notes/First.md'),
                ('Library/Ideas', 'Library/Maps', 'Library/Ideas/Second.md'),
            ):
                with self.subTest(atomic=atomic):
                    folders = dict(atomic_notes_folder=atomic, structure_notes_folder=structure) if atomic else {}
                    rows = inventory_vault(root, run_id='synthetic', **folders)
                    args = ['--atomic-notes-folder', atomic, '--structure-notes-folder', structure] if atomic else []
                    status, errors = self.run_cli(root, *args)
                    self.assertEqual(status, 0, errors)
                    emitted = (root.parent / 'evidence/inventory.jsonl').read_text().splitlines()
                    for result in (rows, [json.loads(line) for line in emitted]):
                        self.assertEqual([row['note_path'] for row in result], [expected])
                        self.assertNotIn('config_snapshot', result[0])
                        parent = next(c for c in result[0]['integrity_checks'] if c['code'] == 'parent_link')
                        self.assertEqual(parent['status'], 'passed')

    def test_scanned_overrides_must_be_directories_even_if_named_like_defaults(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d) / 'vault'
            root.mkdir()
            (root / 'First.md').write_text('# First')
            (root / 'File').touch()
            (root / 'Loop').symlink_to('Loop', target_is_directory=True)
            for name, default in (('atomic_notes_folder', 'Atomic Notes'), ('structure_notes_folder', 'Structure Notes')):
                for folder in ('Missing', 'File', 'Loop', default):
                    with self.subTest(name=name, folder=folder):
                        self.assert_invalid_inventory(root, **{name: folder})
                with self.subTest(default=default):
                    (root / default).touch()
                    self.assert_invalid_inventory(root)
                    self.assert_invalid_inventory(root, selected=True)
                    (root / default).unlink()

    def test_unreadable_scan_folders_do_not_produce_partial_inventories(self):
        with tempfile.TemporaryDirectory() as d:
            root = (Path(d) / 'vault').resolve()
            self.make_note(root, 'First.md', '# First')
            folder = root / 'Library'
            nested = folder / 'Nested'
            nested.mkdir(parents=True)
            (nested / 'Index.md').write_text('[[First]]')
            scandir = os.scandir

            def guarded_scan(path):
                if Path(path) == blocked:
                    raise PermissionError('cannot list folder')
                return scandir(path)

            for flag in ('--atomic-notes-folder', '--structure-notes-folder'):
                for blocked in (folder, nested):
                    with self.subTest(flag=flag, blocked=blocked), patch('os.scandir', guarded_scan):
                        status, errors = self.run_cli(root, flag, 'Library')
                        self.assertEqual(status, 1)
                        self.assertIn('cannot list folder', errors)
                        self.assertFalse((root.parent / 'evidence/inventory.jsonl').exists())

    def test_structure_note_symlink_loop_is_a_handled_cli_error(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d) / 'vault'
            (root / 'Maps').mkdir(parents=True)
            (root / 'Maps/Loop.md').symlink_to('Loop.md')
            status, errors = self.run_cli(root, '--structure-notes-folder', 'Maps')
            self.assertEqual(status, 1)
            self.assertIn('Loop.md', errors)
            self.assertNotIn('Traceback', errors)

    def test_unsafe_folder_syntax_fails_before_path_resolution(self):
        unsafe = ('', '/Absolute', 'A//B', 'A/', 'A/../B', 'A/./B', 'A\\B', 'A:B',
                  'A\nB', 'A\rB', 'A\tB', 'A\x00B', 'A\x1fB', 'A\x7fB')
        with tempfile.TemporaryDirectory() as d:
            root = Path(d) / 'vault'
            root.mkdir()
            (root / 'First.md').write_text('# First')
            with patch.object(Path, 'resolve', side_effect=AssertionError('resolved an unsafe path')):
                for name in ('atomic_notes_folder', 'structure_notes_folder'):
                    for folder in unsafe:
                        for selected in (False, True):
                            with self.subTest(name=name, folder=folder, selected=selected):
                                self.assert_invalid_inventory(root, selected=selected, **{name: folder})

    def test_folder_symlinks_must_stay_in_vault_even_with_explicit_note(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d) / 'vault'
            root.mkdir()
            (root / 'First.md').write_text('# First')
            outside = root.parent / 'outside'
            outside.mkdir()
            (root / 'Escape').symlink_to(outside, target_is_directory=True)
            for name in ('atomic_notes_folder', 'structure_notes_folder'):
                for selected in (False, True):
                    with self.subTest(name=name, selected=selected):
                        self.assert_invalid_inventory(root, selected=selected, **{name: 'Escape'})

    def test_unscanned_folder_overrides_need_not_exist(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d) / 'vault'
            self.make_note(root, 'First.md', '# First')
            rows = inventory_vault(
                root, run_id='synthetic', note_paths=['Atomic Notes/First.md'], parent_targets={'First'},
                atomic_notes_folder='Alternate', structure_notes_folder='Maps',
            )
            self.assertEqual([row['note_path'] for row in rows], ['Atomic Notes/First.md'])

    def test_structure_note_symlink_cannot_read_outside_vault(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d) / 'vault'
            self.make_note(root, 'First.md', '# First')
            outside = root.parent / 'Index.md'
            outside.write_text('[[First]]')
            (root / 'Structure Notes').mkdir()
            (root / 'Structure Notes/Index.md').symlink_to(outside)
            self.assert_invalid_inventory(root)

    def test_note_link_strips_only_a_12_digit_prefix_followed_by_whitespace(self):
        cases = [
            ('202601010101 Sample concept', 'Sample concept'),
            ('2026010101010 Sample concept', '2026010101010 Sample concept'),
            ('20260101010101 Sample concept', '20260101010101 Sample concept'),
            ('202601010101Topic', '202601010101Topic'),
            ('202601010101  Topic|[draft]', 'Topic [draft'),
        ]
        with tempfile.TemporaryDirectory() as d:
            for stem, label in cases:
                with self.subTest(stem=stem):
                    rows = inventory_vault(
                        Path(d), run_id='synthetic', note_paths=[f'Atomic Notes/{stem}.md'],
                        content_reader=lambda path: '# Synthetic', parent_targets=set(),
                        link_resolver=lambda target, source: True,
                    )
                    self.assertEqual(rows[0]['note_link'], f'[[Atomic Notes/{stem}|{label}]]')

    def test_inventory_is_unscored_and_exact_checks_resolve_links(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            self.make_note(root, 'First.md', '# First\n\nEveryone always learns. [[Second]] [[Missing]]')
            self.make_note(root, 'Second.md', '# Second\n\nAnother idea.')
            rows = inventory_vault(root, run_id='synthetic')
            self.assertEqual(len(rows), 2)
            row = rows[0]
            validate_inventory_row(row)
            self.assertNotIn('schema_version', row)
            self.assertEqual(row['contract_digest'], compute_contract_digest())
            self.assertNotIn('score', row)
            self.assertNotIn('findings', row)
            checks = row['integrity_checks']
            self.assertTrue(any(c['code'] == 'parent_link' and c['status'] == 'failed' for c in checks))
            self.assertTrue(any(c['code'] == 'unresolved_link' and c['status'] == 'failed' for c in checks))
            self.assertTrue(any(c['source'] == 'metadata' and c['status'] == 'failed' for c in checks))
            self.assertFalse(any(c['code'] in {'factual_risk', 'invalid_dae', 'weak_dae'} for c in checks))

    def test_duplicate_ids_and_unavailable_anki_remain_distinct(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            text = '# Example\nSTART\nBasic\nFront: A\nBack: B\n<!--ID: 123-->\nEND\n'
            for name in ['A.md', 'B.md']:
                self.make_note(root, name, text)
            client = FakeAnki(disconnected=True)
            rows = inventory_vault(root, run_id='synthetic', anki_client=client)
            for row in rows:
                checks = row['integrity_checks']
                self.assertTrue(any(c['code'] == 'shared_anki_id' and c['status'] == 'failed' for c in checks))
                self.assertTrue(any(c['source'] == 'anki' and c['status'] == 'not_checked' for c in checks))
            self.assertEqual(client.actions, ['notesInfo'])

    def test_missing_anki_target_is_read_only_failure(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            self.make_note(root, 'Example.md', '# Example\n<!--ID: 123-->')
            client = FakeAnki()
            row = inventory_vault(root, run_id='synthetic', anki_client=client)[0]
            self.assertEqual(client.actions, ['notesInfo'])
            self.assertTrue(any(c['code'] == 'missing_anki_target' for c in row['integrity_checks']))

    def test_explicit_selection_and_source_reader(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            reads = []
            def reader(path):
                reads.append(path)
                return '# Snapshot\n\nSynthetic content.'
            with patch.object(Path, 'resolve', side_effect=AssertionError('resolved a vault path in app context')):
                rows = inventory_vault(
                    root, run_id='synthetic', note_paths=['Atomic Notes/Chosen.md'], content_reader=reader,
                    parent_targets=set(), link_resolver=lambda target, source: True,
                )
                with self.assertRaises(ValidationError):
                    inventory_vault(
                        root, run_id='synthetic', note_paths=['../outside.md'], content_reader=reader,
                        parent_targets=set(), link_resolver=lambda target, source: True,
                    )
            self.assertEqual(reads, ['Atomic Notes/Chosen.md'])
            self.assertEqual(rows[0]['note_path'], 'Atomic Notes/Chosen.md')
            with self.assertRaises(ValidationError):
                inventory_vault(root, run_id='synthetic', note_paths=['../outside.md'])

    @unittest.skipUnless(shutil.which('node'), 'Node runs the app reader JavaScript')
    def test_app_reader_verifies_containment_before_reading_selected_notes(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d) / 'vault'
            self.make_note(root, 'First.md', '# On disk')
            outside = root.parent / 'vault-other'
            outside.mkdir()
            (outside / 'Example.md').touch()
            (root / 'Atomic Notes/External').symlink_to(outside, target_is_directory=True)

            external = 'Atomic Notes/External/Example.md'
            app = AppAdapter({'Atomic Notes/First.md': '# From the app', external: '# External'}, vaultRoot=str(root))
            adapter = ObsidianAdapter()
            with patch.object(adapter, 'run', app.run):
                options = dict(run_id='synthetic', content_reader=adapter.read_note, parent_targets=set(),
                               link_resolver=lambda target, source: True)
                rows = inventory_vault(root, note_paths=['Atomic Notes/First.md'], **options)
                self.assertEqual(rows[0]['content'], '# From the app')
                with self.assertRaisesRegex(ObsidianTransportError, 'outside vault'):
                    inventory_vault(root, note_paths=[external], **options)
            self.assertEqual(app.reads, ['Atomic Notes/First.md'])

    def test_external_evidence_default_and_one_explicit_vault_directory(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d) / 'vault'
            root.mkdir()
            self.assertFalse(evidence_directory(root, root.parent / 'run', allow_vault=False).is_relative_to(root))
            with self.assertRaises(ValidationError):
                evidence_directory(root, root / 'run', allow_vault=False)
            self.assertEqual(evidence_directory(root, root / 'run', allow_vault=True), root.resolve() / 'run' / 'Evidence')

    def test_heading_links_and_malformed_card_order(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            self.make_note(root, 'First.md', '# First\nEND\nSTART\n[[Second#Existing]] [[Second#Absent]]')
            self.make_note(root, 'Second.md', '# Second\n## Existing\nText.')
            checks = inventory_vault(root, run_id='synthetic')[0]['integrity_checks']
            self.assertTrue(any(c['code'] == 'card_markers' and c['status'] == 'failed' for c in checks))
            self.assertEqual(sum(c['code'] == 'unresolved_link' for c in checks), 1)

    def test_literal_sentence_case_check_is_preserved_without_semantic_scoring(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            text = '# Three-tier system\n\nA three-tier system organizes an application into presentation, logic, and data layers.\n\na three-tier system is like a restaurant with a dining room, kitchen, and pantry.\n\nFor example, a web app keeps HTML, rules, and orders in separate layers.\n'
            self.make_note(root, 'Example.md', text)
            row = inventory_vault(root, run_id='synthetic')[0]
            self.assertTrue(any(c['code'] == 'dae_sentence_case' and c['status'] == 'failed' for c in row['integrity_checks']))
            self.assertNotIn('score', row)

    def test_dotted_note_titles_attachments_and_ambiguous_targets(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            self.make_note(root, 'Source.md', '# Source\n[[Rate is 3.14 units]] [[Diagram.png]] [[Same]] [[A/Same]]')
            self.make_note(root, 'Rate is 3.14 units.md', '# Rate\nSynthetic content.')
            (root / 'Diagram.png').write_bytes(b'synthetic attachment')
            for folder in ('A', 'B'):
                (root / folder).mkdir()
                (root / folder / 'Same.md').write_text('# Same')
            row = inventory_vault(root, run_id='synthetic', note_paths=['Atomic Notes/Source.md'])[0]
            unresolved = [c['message'] for c in row['integrity_checks'] if c['code'] == 'unresolved_link']
            self.assertEqual(unresolved, ['Repair the unresolved or ambiguous link: Same'])

    def test_card_marker_examples_do_not_request_repairs(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            self.make_note(root, 'Example.md', '# Example\n```text\nSTART\n```\n<!--\nEND\nEND\n-->\n')
            row = inventory_vault(root, run_id='synthetic')[0]
            marker = next(c for c in row['integrity_checks'] if c['code'] == 'card_markers')
            self.assertEqual(marker['status'], 'passed')

    def test_folder_qualified_links_do_not_fall_back_to_other_folders(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            self.make_note(root, 'Source.md', '# Source\n[[Missing/Topic]] [[Other/Topic]] [[Topic]]')
            (root / 'Other').mkdir()
            (root / 'Other/Topic.md').write_text('# Topic')
            row = inventory_vault(root, run_id='synthetic', note_paths=['Atomic Notes/Source.md'])[0]
            failures = [c['message'] for c in row['integrity_checks'] if c['code'] == 'unresolved_link']
            self.assertEqual(failures, ['Repair the unresolved or ambiguous link: Missing/Topic'])

    def test_heading_targets_use_visible_structural_headings(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            self.make_note(root, 'Source.md', '# Source\n[[Target#Example]] [[Target#Visible]] [[Target#^hidden]] [[Target#^visible]]')
            self.make_note(root, 'Target.md', '# Target\n```md\n## Example\nSample ^hidden\n```\n   ## Visible ###\nText ^visible\n')
            row = inventory_vault(root, run_id='synthetic', note_paths=['Atomic Notes/Source.md'])[0]
            failures = [c['message'] for c in row['integrity_checks'] if c['code'] == 'unresolved_link']
            self.assertEqual(failures, ['Repair the unresolved or ambiguous link: Target#Example', 'Repair the unresolved or ambiguous link: Target#^hidden'])

    def test_unsynced_card_does_not_claim_anki_access(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            self.make_note(root, 'Example.md', '# Example\nSTART\nBasic\nFront: A\nBack: B\nEND\n')
            row = inventory_vault(root, run_id='synthetic')[0]
            local = next(c for c in row['integrity_checks'] if c['code'] == 'unsynced_card')
            self.assertEqual((local['source'], local['status']), ('markers', 'failed'))
            anki = [c for c in row['integrity_checks'] if c['source'] == 'anki']
            self.assertEqual([c['status'] for c in anki], ['not_checked'])

    def test_mixed_anki_models_use_each_source_block(self):
        class SyncedAnki:
            def invoke(self, action, params):
                if action == 'notesInfo':
                    return [
                        dict(noteId=123, modelName='Basic', cards=[1], fields={'Front': {'value': 'A'}, 'Back': {'value': 'B'}}),
                        dict(noteId=456, modelName='Cloze', cards=[2, 3], fields={'Text': {'value': '{{c1::A}} {{c2::B}}'}}),
                    ]
                return [dict(cardId=i, deckName='Basic deck' if i == 1 else 'Cloze deck') for i in (1, 2, 3)]
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            text = '# Example\nTARGET DECK: Basic deck\nSTART\nBasic\nFront: A\nBack: B\n<!--ID: 123-->\nEND\nTARGET DECK: Cloze deck\nSTART\nCloze\n{{c1::A}} {{c2::B}}\n<!--ID: 456-->\nEND\n'
            self.make_note(root, 'Example.md', text)
            row = inventory_vault(root, run_id='synthetic', anki_client=SyncedAnki())[0]
            checks = [c for c in row['integrity_checks'] if c['source'] == 'anki']
            self.assertEqual(len(checks), 2)
            self.assertTrue(all(c['status'] == 'passed' for c in checks), checks)

    def test_synced_card_does_not_hide_an_unsynced_supplemental_card(self):
        class SyncedAnki:
            def invoke(self, action, params):
                if action == 'notesInfo':
                    return [dict(noteId=123, modelName='Basic', cards=[1], fields={'Front': {'value': 'A'}, 'Back': {'value': 'B'}})]
                return [dict(cardId=1, deckName='Synthetic')]
        for client in (None, SyncedAnki()):
            with self.subTest(connected=client is not None), tempfile.TemporaryDirectory() as d:
                root = Path(d)
                self.make_note(root, 'Example.md', '# Example\nSTART\nBasic\nFront: A\nBack: B\n<!--ID: 123-->\nEND\nSTART\nCloze\n{{c1::Supplemental idea}}\nEND\n')
                row = inventory_vault(root, run_id='synthetic', anki_client=client)[0]
                local = [c for c in row['integrity_checks'] if c['code'] == 'unsynced_card']
                self.assertEqual(len(local), 1)
                self.assertEqual((local[0]['source'], local[0]['status']), ('markers', 'failed'))
                anki = [c for c in row['integrity_checks'] if c['source'] == 'anki']
                self.assertEqual([c['status'] for c in anki], ['passed' if client else 'not_checked'])

    def test_binary_attachment_fragments_do_not_abort_capture(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            self.make_note(root, 'Source.md', '# Source\n[[Paper.pdf#page=2]] [[Paper.pdf]]')
            (root / 'Paper.pdf').write_bytes(b'%PDF-1.7\n%\xff\xfe\x80\x81\n')
            row = inventory_vault(root, run_id='synthetic')[0]
            links = [c for c in row['integrity_checks'] if c['source'] == 'links']
            self.assertEqual([c['status'] for c in links], ['not_checked', 'passed'])
            self.assertFalse(any(c['code'] == 'unresolved_link' for c in links))

    def test_anki_id_examples_do_not_trigger_live_lookups_or_shared_ids(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            text = '---\nexample: "<!--ID: 123-->"\n---\n# Example\n```md\nSTART\nBasic\n<!--ID: 123-->\nEND\n```\n`<!--ID: 123-->`\n\n    <!--ID: 123-->\n'
            for name in ('A.md', 'B.md'):
                self.make_note(root, name, text)
            client = FakeAnki()
            rows = inventory_vault(root, run_id='synthetic', anki_client=client)
            self.assertEqual(client.actions, [])
            for row in rows:
                self.assertFalse(any(c['code'] in {'missing_anki_target', 'shared_anki_id'} for c in row['integrity_checks']))

    def test_only_active_id_comments_supply_card_expectations(self):
        class ActiveAnki:
            def __init__(self):
                self.requests = []
            def invoke(self, action, params):
                self.requests.append((action, params))
                if action == 'notesInfo':
                    return [dict(noteId=123, modelName='Basic', cards=[1], fields={'Front': {'value': 'A'}, 'Back': {'value': 'B'}})]
                return [dict(cardId=1, deckName='Synthetic')]
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            text = '# Example\nSTART\nBasic\nFront: A\nBack: B\n```md\n<!--ID: 999-->\n```\n<!--ID: 123-->\nEND\nSTART\nCloze\n{{c1::Supplemental idea}}\n`<!--ID: 456-->`\nEND\n'
            self.make_note(root, 'Example.md', text)
            client = ActiveAnki()
            checks = inventory_vault(root, run_id='synthetic', anki_client=client)[0]['integrity_checks']
            self.assertEqual(client.requests[0], ('notesInfo', {'notes': [123]}))
            self.assertEqual(sum(c['code'] == 'unsynced_card' for c in checks), 1)
            self.assertEqual([c['status'] for c in checks if c['source'] == 'anki'], ['passed'])

    def test_structure_parent_match_preserves_periods_in_note_title(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            stem = "202601010110 A dotted title has one sentence. A second sentence stays in the title"
            self.make_note(root, f"{stem}.md", "---\ntitle: Dotted\n---\n# Dotted\n\nSynthetic body.\n")
            structure_dir = root / "Structure Notes"
            structure_dir.mkdir(parents=True, exist_ok=True)
            (structure_dir / "Index.md").write_text(f"- [[{stem}]]\n", encoding="utf-8")
            row = inventory_vault(root, run_id="synthetic")[0]
            parent_check = next(c for c in row["integrity_checks"] if c["code"] == "parent_link")
            self.assertEqual(parent_check["status"], "passed")

    def test_structure_parent_match_preserves_backticks_in_note_title(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            stem = "202601010111 There are multiple ways to use a `for` statement"
            self.make_note(root, f"{stem}.md", "---\ntitle: Loop\n---\n# Loop\n\nSynthetic body.\n")
            structure_dir = root / "Structure Notes"
            structure_dir.mkdir(parents=True, exist_ok=True)
            (structure_dir / "Index.md").write_text(f"- [[{stem}]]\n", encoding="utf-8")
            row = inventory_vault(root, run_id="synthetic")[0]
            parent_check = next(c for c in row["integrity_checks"] if c["code"] == "parent_link")
            self.assertEqual(parent_check["status"], "passed")

    def test_content_hash_uses_normalized_note_text(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            stem = "202601010201 CRLF Note"
            note_path = root / "Atomic Notes" / f"{stem}.md"
            note_path.parent.mkdir(parents=True, exist_ok=True)
            note_path.write_bytes(b"---\ntitle: CRLF\n---\r\n# CRLF\r\n\r\nNormalized text.\r\n")
            row = inventory_vault(root, run_id="crlf-test")[0]
            expected_hash = hashlib.sha256(note_path.read_text(encoding="utf-8").encode("utf-8")).hexdigest()
            self.assertEqual(row["content_hash"], expected_hash)
