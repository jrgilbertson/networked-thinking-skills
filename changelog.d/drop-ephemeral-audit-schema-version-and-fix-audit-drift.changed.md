- Drop `schema_version` and its shared constant from temporary audit data,
  superseding the unreleased `3.0.0` schema change in #101. Inventory rows,
  model judgments, audit rows, and run manifests reject the old field. The
  collector status file and judgment prompt also omit it. Start a fresh run
  and update custom runners to omit the field. Published reports, configs,
  remediation plans, and package versions stay unchanged.
- Show one sentence-case action when both checks flag the same DAE issue.
  Include failed parent links in Missing Parent Candidates even before model
  review. Remove unused display-math fence code and refresh audit guidance.
