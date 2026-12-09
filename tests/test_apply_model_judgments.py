from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
import io
import json
from pathlib import Path
import tempfile
import unittest

from shared.scripts.apply_model_judgments import _read_jsonl, compose_inventory, main
from shared.scripts.audit_inventory import inventory_vault
from shared.scripts.model_contract import inventory_cache_key
from shared.scripts.schema_validation import (
    AUDIT_SCHEMA_VERSION,
    ValidationError,
    validate_audit_row,
    validate_audit_run_pair,
    validate_run_manifest,
)


REPO_ROOT = Path(__file__).resolve().parents[1]
FIXTURE_VAULT = REPO_ROOT / "tests" / "fixtures" / "tiny-vault"


def judgment_for(
    item: dict[str, object],
    *,
    contract_digest: str | None = None,
    findings: list[dict[str, object]] | None = None,
    dimension_adjustments: dict[str, int] | None = None,
    factual_risk: bool = False,
    factual_risk_reason: str | None = None,
    fact_check_required: bool = False,
    model_identity: str = "synthetic-model",
    runner_identity: str = "command:v1",
) -> dict[str, object]:
    digest = contract_digest if contract_digest is not None else str(item["contract_digest"])
    cache_item = {**item, "contract_digest": digest}
    return {
        "schema_version": AUDIT_SCHEMA_VERSION,
        "contract_digest": digest,
        "note_path": str(item["note_path"]),
        "dimension_adjustments": dimension_adjustments or {},
        "findings": findings or [],
        "factual_risk": factual_risk,
        "factual_risk_reason": factual_risk_reason,
        "fact_check_required": fact_check_required,
        "evidence": [
            {
                "excerpt": "Definition: A compact note has one idea.",
                "reason": "Synthetic evidence for contract validation.",
            }
        ],
        "content_hash": str(item["content_hash"]),
        "cache_key": inventory_cache_key(
            cache_item,
            model_identity=model_identity,
            runner_identity=runner_identity,
        ),
        "model_identity": model_identity,
        "runner_identity": runner_identity,
        "run_id": str(item["run_id"]),
    }


class ApplyModelJudgmentsTest(unittest.TestCase):
    def test_cli_rejects_retired_audit_jsonl_flag(self):
        stderr = io.StringIO()
        with redirect_stderr(stderr), self.assertRaises(SystemExit) as ctx:
            main(
                [
                    "--inventory-jsonl",
                    "/tmp/inventory.jsonl",
                    "--vault",
                    str(FIXTURE_VAULT),
                    "--audit-jsonl",
                    "/tmp/legacy.jsonl",
                    "--model-judgments",
                    "/tmp/judgments.jsonl",
                    "--output-jsonl",
                    "/tmp/results.jsonl",
                    "--output-manifest",
                    "/tmp/manifest.json",
                ]
            )
        self.assertEqual(ctx.exception.code, 2)
        self.assertIn("--audit-jsonl", stderr.getvalue())

    def test_full_composition_recomputes_score_priority_clean_dimensions_and_manifest(self):
        inventory = inventory_vault(FIXTURE_VAULT, run_id="compose-1")
        judgments = [judgment_for(item) for item in inventory]
        judgments[0] = judgment_for(
            inventory[0],
            findings=[
                {
                    "code": "weak_analogy",
                    "message": "The analogy does not use a familiar concrete referent.",
                    "evidence": [
                        {
                            "excerpt": "Analogy: The idea maps to another idea.",
                            "reason": "The referent is abstract.",
                        }
                    ],
                }
            ],
            dimension_adjustments={"dae_quality": -10},
        )

        rows, manifest = compose_inventory(
            inventory,
            judgments,
            vault_root=FIXTURE_VAULT,
            outputs={
                "audit_rows": "model.jsonl",
                "model_judgments": "judgments.jsonl",
                "manifest": "model-manifest.json",
            },
        )

        changed = next(row for row in rows if row["note_path"] == inventory[0]["note_path"])
        self.assertEqual(changed["schema_version"], AUDIT_SCHEMA_VERSION)
        self.assertEqual(changed["contract_digest"], inventory[0]["contract_digest"])
        self.assertEqual(changed["score"], 85)
        self.assertEqual(changed["priority"], "P3")
        self.assertFalse(changed["clean"])
        self.assertFalse(changed["pending_model"])
        self.assertEqual(changed["cache_status"], "miss")
        self.assertEqual(changed["dimensions"]["dae_quality"], 90)
        self.assertEqual(changed["model_judgment"]["findings"][0]["code"], "weak_analogy")
        self.assertEqual(manifest["schema_version"], AUDIT_SCHEMA_VERSION)
        self.assertEqual(manifest["model_coverage"]["reviewed"], len(inventory))
        self.assertEqual(manifest["validation_status"], "passed")

        for row in rows:
            validate_audit_row(row, default_scan=True)
        validate_run_manifest(manifest)
        validate_audit_run_pair(rows, manifest)

    def test_model_factual_risk_flag_adds_finding_and_loss(self):
        inventory = inventory_vault(FIXTURE_VAULT, run_id="compose-fact")[:1]
        judgments = [
            judgment_for(
                inventory[0],
                factual_risk=True,
                factual_risk_reason="The note makes a factual claim that needs verification.",
                fact_check_required=True,
            )
        ]

        rows, _ = compose_inventory(inventory, judgments, vault_root=FIXTURE_VAULT)

        changed = rows[0]
        self.assertEqual(changed["score"], 92)
        self.assertEqual(changed["priority"], "P3")
        self.assertFalse(changed["clean"])
        self.assertTrue(changed["factual_risk"])
        self.assertTrue(changed["fact_check_required"])
        self.assertIn(
            {
                "code": "factual_risk",
                "message": "Mark empirical, current, attributed, or sensitive-domain claims for fact checking.",
            },
            changed["findings"],
        )

    def test_invalid_dae_suppresses_component_model_findings(self):
        inventory = inventory_vault(FIXTURE_VAULT, run_id="compose-dae")[:1]
        judgments = [
            judgment_for(
                inventory[0],
                findings=[
                    {
                        "code": "invalid_dae",
                        "message": "The note does not contain a valid DAE structure.",
                    },
                    {
                        "code": "weak_analogy",
                        "message": "The analogy is too abstract.",
                    },
                ],
            )
        ]

        rows, _ = compose_inventory(inventory, judgments, vault_root=FIXTURE_VAULT)

        changed = rows[0]
        self.assertEqual(changed["score"], 65)
        self.assertNotIn("weak_analogy", {finding["code"] for finding in changed["findings"]})

    def test_stale_contract_digest_marks_row_stale_without_score(self):
        inventory = inventory_vault(FIXTURE_VAULT, run_id="compose-stale")[:1]
        stale_judgment = judgment_for(inventory[0], contract_digest="0" * 64)

        rows, manifest = compose_inventory(inventory, [stale_judgment], vault_root=FIXTURE_VAULT)

        self.assertEqual(rows[0]["review_status"], "stale")
        self.assertEqual(rows[0]["row_status"], "skipped")
        self.assertIsNone(rows[0]["score"])
        self.assertFalse(rows[0]["clean"])
        self.assertIsNone(rows[0]["model_judgment"])
        self.assertEqual(manifest["model_coverage"]["stale"], 1)

    def test_missing_judgment_marks_row_pending(self):
        inventory = inventory_vault(FIXTURE_VAULT, run_id="compose-pending")[:2]
        judgments = [judgment_for(inventory[0])]

        rows, manifest = compose_inventory(inventory, judgments, vault_root=FIXTURE_VAULT)

        self.assertEqual(rows[0]["review_status"], "reviewed")
        self.assertEqual(rows[1]["review_status"], "pending")
        self.assertIsNone(rows[1]["score"])
        self.assertFalse(rows[1]["clean"])
        self.assertEqual(manifest["model_coverage"]["pending"], 1)
        validate_audit_run_pair(rows, manifest)

    def test_duplicate_judgment_fails(self):
        inventory = inventory_vault(FIXTURE_VAULT, run_id="compose-dup")[:1]
        judgment = judgment_for(inventory[0])

        with self.assertRaises(ValidationError):
            compose_inventory(inventory, [judgment, deepcopy(judgment)], vault_root=FIXTURE_VAULT)

    def test_read_jsonl_wraps_malformed_json_as_validation_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bad.jsonl"
            path.write_text('{"ok": true}\n{"broken":\n', encoding="utf-8")

            with self.assertRaisesRegex(ValidationError, "bad.jsonl:2"):
                _read_jsonl(path)

    def test_cli_writes_valid_outputs(self):
        inventory = inventory_vault(FIXTURE_VAULT, run_id="compose-cli")
        judgments = [judgment_for(item) for item in inventory]
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            inventory_path = tmp_path / "inventory.jsonl"
            judgments_path = tmp_path / "model-judgments.jsonl"
            output_jsonl = tmp_path / "audit-model.jsonl"
            output_manifest = tmp_path / "manifest-model.json"
            inventory_path.write_text(
                "\n".join(json.dumps(item, sort_keys=True) for item in inventory) + "\n",
                encoding="utf-8",
            )
            judgments_path.write_text(
                "\n".join(json.dumps(judgment, sort_keys=True) for judgment in judgments) + "\n",
                encoding="utf-8",
            )

            with redirect_stdout(io.StringIO()):
                result = main(
                    [
                        "--inventory-jsonl",
                        str(inventory_path),
                        "--vault",
                        str(FIXTURE_VAULT),
                        "--model-judgments",
                        str(judgments_path),
                        "--output-jsonl",
                        str(output_jsonl),
                        "--output-manifest",
                        str(output_manifest),
                    ]
                )

            self.assertEqual(result, 0)
            self.assertTrue(output_jsonl.exists())
            self.assertTrue(output_manifest.exists())
            composed_rows = [
                json.loads(line)
                for line in output_jsonl.read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
            composed_manifest = json.loads(output_manifest.read_text(encoding="utf-8"))
            for row in composed_rows:
                validate_audit_row(row, default_scan=True)
            validate_run_manifest(composed_manifest)
            validate_audit_run_pair(composed_rows, composed_manifest)

    def test_decayed_latex_and_sentence_case_checks_survive_empty_model_findings(self):
        inventory = inventory_vault(FIXTURE_VAULT, run_id="compose-integrity")
        judgments = [judgment_for(item) for item in inventory]
        rows, _ = compose_inventory(inventory, judgments, vault_root=FIXTURE_VAULT)
        by_path = {row["note_path"]: row for row in rows}

        for note_path, expected_command in (
            ("Atomic Notes/202601010111 Tab decayed equation note.md", r"\times"),
            ("Atomic Notes/202601010112 Newline decayed equation note.md", r"\neq"),
        ):
            row = by_path[note_path]
            self.assertEqual(row["review_status"], "reviewed")
            self.assertEqual(row["findings"], [])
            self.assertEqual(row["priority"], "P1")
            failed = [
                check
                for check in row["integrity_checks"]
                if check["code"] == "literal_corruption" and check["status"] == "failed"
            ]
            self.assertEqual(len(failed), 1)
            self.assertIn(expected_command, failed[0]["message"])

        with tempfile.TemporaryDirectory() as tmp:
            vault = Path(tmp) / "vault"
            (vault / "Atomic Notes").mkdir(parents=True)
            note_file = vault / "Atomic Notes" / "Lowercase start.md"
            note_file.write_text(
                "---\n"
                "id: 202601010999\n"
                "title: Lowercase start\n"
                "---\n"
                "# Lowercase start\n\n"
                "a lowercase sentence start violates DAE casing.\n\n"
                "Think of forgetting the first capital letter on a street sign.\n\n"
                "For example, write a capitalized sentence instead.\n",
                encoding="utf-8",
            )
            temp_inventory = inventory_vault(
                vault,
                run_id="compose-casing",
                parent_targets={"Lowercase start"},
            )
            temp_rows, _ = compose_inventory(
                temp_inventory,
                [judgment_for(temp_inventory[0])],
                vault_root=vault,
            )
            row = temp_rows[0]
            self.assertEqual(row["review_status"], "reviewed")
            self.assertEqual(row["findings"], [])
            self.assertEqual(row["priority"], "P3")
            failed = [
                check
                for check in row["integrity_checks"]
                if check["code"] == "dae_sentence_case" and check["status"] == "failed"
            ]
            self.assertEqual(len(failed), 1)


if __name__ == "__main__":
    unittest.main()
