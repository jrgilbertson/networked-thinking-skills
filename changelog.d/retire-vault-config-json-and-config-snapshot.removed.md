- Audits now ignore `.networked-thinking/config.json`. Record custom folders in
  the vault guide and pass `--atomic-notes-folder`, `--structure-notes-folder`,
  or `--output-folder` as needed. Repeat `--output-folder` for custom report
  refreshes. Start a fresh run after upgrading because temporary audit files
  containing `config_snapshot` no longer validate.
