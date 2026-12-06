# Verify the release and an independent handoff

[English overview](../README.en.md) · [Русский](acceptance.md)

The primary acceptance path is the [single Workspace walkthrough](team-start.en.md). Running without `--gbrain-binary` below checks only file inspection/recovery.

Download the named ZIP and `SHA256SUMS.txt` together. In the download directory use `shasum -a 256 -c SHA256SUMS.txt` on macOS or `sha256sum -c SHA256SUMS.txt` on Linux. Extract separately from memory. From the program directory:

```sh
python3 -m unittest discover -s tests -v
python3 tools/release_smoke.py
```

For a native rehearsal, supply absolute paths to existing Hermes and GBrain installations. Hermes uses a real file-memory loader with a synthetic home; no model or Telegram call is needed. GBrain uses a separate PGLite.

```sh
python3 tools/release_smoke.py --hermes-python "/path/to/hermes/venv/bin/python" --gbrain-binary "/path/to/gbrain"
```

| Check | Evidence |
|---|---|
| Existing memory and wiki | Two profiles exist at the start; after switching, old and new paths open the same physical original. |
| New writes and rollback | Hermes changes the meeting day and adds a note. Both edits survive at the former address after rollback. |
| Intake | The project contains an email, spreadsheet and PDF. An identical repeat reuses a revision; changing one email changes one record. |
| GBrain | Find an approved wiki page. Edit the project original, observe stale verification, re-register and verify again. |
| Restore | Open files and database from new paths. Rebind the wiki/project pages and confirm the $432 quote. |
| Fresh agent | Supply the restored directory and the task “Draft a reply for Workshop and save it in the project.” Verify the amount, order status and actual reopened deliverable. |

In the JSON, `real_hermes_store` and `real_gbrain_backup_restore` are true only if those checks ran. `--keep-demo` retains fictional inputs, working memory, backup and restore in a new directory. The release has an `acceptance.json` receipt. Before a live switch, test every real access path including active gateways, providers and restricted agents. A synthetic pass does not certify production.
