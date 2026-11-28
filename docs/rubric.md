# Rubric Companion

This is the human-readable companion for the audit rubric. The source of truth
for installed-skill users is `scripts/finding_codes.py`.

Maintainer note: in this repo, the canonical development source remains
[`shared/scripts/finding_codes.py`](../shared/scripts/finding_codes.py); change
that module first when changing scoring doctrine.

## Score

Scores use a single loss budget from finding codes:

```text
score = clamp(100 - total_loss, 1, 100)
```

Finding codes must come from the controlled vocabulary. Unknown codes fail
validation. The loss table and de-duplication rules live in the source module
and the generated model prompt.

## Bucket

The model-quality bucket is derived from score:

- P0: Critical structural hazards.
- P1: High-impact doctrine failures.
- P2: Meaningful improvements.
- P3: Polish.
- No changes: Score 100.

Only reviewed notes have quality scores. Pending, failed, unavailable and stale reviews have null quality values.
A quality-clean note scores 100, has no pending model audit flag, and has no pending fact-check-required flag.
Exact integrity and Anki actions remain independent; the report uses the most urgent applicable action bucket and does not count those notes as unchanged.

An overlong Definition is a P1 DAE doctrine failure reported as
`definition_too_long`. This means the note should be shortened in place, not
automatically split or rehomed.

`decayed_latex_command` flags a LaTeX command that decayed into the control
character its escape sequence decodes to, such as `\times` stored as a tab
followed by `imes`. The finding names the command it reconstructs so the repair
restores the equation rather than replacing it with prose. It is deterministic
and survives model judgment.

`dae_sentence_case` flags a Definition, Analogy, or Example whose first visible
letter is lowercase, including a leading wikilink alias. Inline-math openers
such as `$n$ is like...`, inline-code openers such as `` `range` is like...``,
mixed-case first words such as `gRPC`, and first words with no letter to
capitalize such as `404 is...` or `https://example.com is...` are allowed.
A note gets the finding once however many sections start lowercase. The finding
is deterministic and survives model judgment.

`factual_risk` is for sentence-level claims that need verification before
reliance: empirical numbers, current/versioned claims, source-attributed claims,
sensitive-domain claims with a check-worthy predicate, causal claims, or named
product configuration/classification/lifecycle claims. Formal math, logic,
acronym, stable definition quantifiers, and generic examples do not count by
themselves.

`anki_yagni` is a low-severity sanity check for synced Anki notes that may not
be worth memorizing for the intended learner. It is not an automatic delete
recommendation. Remediation pauses for learner judgment because specialized
learners may need cards that look unnecessary outside their domain.

## How To Read Results

- Read the recommendation first, then the P0-P3 action buckets.
- Use quality scores only for reviewed notes; exact checks can independently raise action priority.
- Use dimension scores as diagnostics for what kind of edit is needed.
- Use findings and recommendations to choose a remediation mode.
- Use the Markdown audit report as the durable review record for model-led audits;
  JSONL rows and manifests remain optional supporting evidence or historical
  deterministic artifacts.
