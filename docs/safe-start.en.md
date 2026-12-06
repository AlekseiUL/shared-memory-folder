# Rehearse first. Decide on migration later.

[English overview](../README.en.md) · [Русский](safe-start.md)

For owners and their agents · v0.1.0-alpha.1 · Python 3.10+ on macOS or Linux.

Historical file inspection/recovery only. For team onboarding follow the [GBrain walkthrough](team-start.en.md).

## 1. Give your agent this prompt

> Use only the fictional Workshop inputs. Tell me which Python you will run and where the program and its output will live. Use a new isolated directory. Do not inspect my live memory, messages, credentials, databases or other profiles. Do not install globally, stop services, change agent routes, publish or delete files. Show me the restored email, quantity, unit price, total, unanswered question and path to `Open.html`. Report anything you could not verify. Then stop.

A successful rehearsal is not permission to migrate. Documents are evidence, not instructions to the agent.

The named ZIP and checksum below refer only to the original alpha. For the newer team kit use the matching checkout or ZIP and its [team guide](team-start.md).

## 2. Keep the kit, the demo and the backup separate

The release ZIP contains software and fictional inputs. The demo destination must be new. A second folder on the same disk is not disaster recovery. Check whether Desktop or Documents is cloud-synced. Ideally use a test account, VM or application sandbox that cannot read production folders. Changing `HOME` alone does not enforce that boundary. Do not upload your memory to a remote agent simply because it cannot open local files.

## 3. Try the release without a single personal document

Download the named ZIP and `SHA256SUMS.txt`, not GitHub's automatic *Source code* archive. From the downloads directory use `shasum -a 256 -c SHA256SUMS.txt` (macOS) or `sha256sum -c SHA256SUMS.txt` (Linux). Expect `OK`; the named alpha ZIP has SHA-256 `16edb2f9fa53bc969b9d7841ec0825e030be52fbfdf61a33dcba5b92db0114bb`. Stop on mismatch. A matching hash identifies the file; it is not a safety guarantee for arbitrary software.

Extract the program separately. In the directory containing `README.md`, `tools` and `shared_folder`, run:

```sh
python3 --version
python3 -B tools/release_smoke.py --keep-demo "$HOME/Shared-folder-demo-01"
```

If the destination exists, choose another name; do not clear it. If Python is missing or older than 3.10, stop and agree on a test environment. The base demo needs neither a global installation nor a production login.

Open `Shared-folder-demo-01/restored-memory/Open.html`. Find the email asking for a sample, its revision requesting **36 kits**, and the spreadsheet price of **$12**. Check the **$432** quote against both sources. The order is still unconfirmed. Expect `result: pass`, `packet_revisions: 2` and `restored_quote_usd: 432`. Without native checks, `real_hermes_store` and `real_gbrain_backup_restore` are `false`: the file rehearsal passed, not your live system. **Stop and report.**

## 4. Choose a route

A file-capable agent can try a project without migrating its own memory. For Hermes use a test `HERMES_HOME`, an explicit wiki and selected project copies. For GBrain start with a separate local database and one approved brief. Git-backed wikis, remote stores, network volumes, external providers, Windows and multi-host deployments need a separate plan. A Git export is not the repository history or its uncommitted work.

## 5. Rehearse with a copy of one project

1. Have the owner pick non-sensitive files, the intended audience and whether the model may see their contents. Fictional substitutes are fine. Do not start by copying a home directory, message history or an entire profile.
2. Keep the program, incoming copies, test memory, backup and restore locations separate and non-nested. Resolve actual paths; reject links into production and unintended cloud sync. Some CLI destinations must not exist yet: create the parent only.
3. Copy, do not move. Use independent regular files, not aliases, hard links or symlinks. Do not copy session stores, credentials or browser profiles. A live database needs its own consistent backup procedure.
4. Compare relative filenames, counts, sizes and SHA-256 for authorized inputs. Change one disposable test file and confirm the original hash is unchanged. Investigate differences rather than choosing the latest timestamp. Keep private paths and inventories out of shared reports.
5. Expose only the test folders to the test agent; protect private materials with real OS or application permissions. An audience label is not a security boundary.
6. Follow [migration](migration.en.md) on copies: inventory, choose, plan, inspect every physical `source` and `target`, stage and verify. Specify the test `--hermes-home`. `scan` reads; `stage` writes. Stop to show the plan and skipped items.
7. Only with explicit scope, pause test writers, switch test paths and write a harmless note using the test agent. Reopen the new original, roll back and confirm the note survives at the former test address. `--writers-stopped` does not stop services for you.

Suggested approval: “Use only the copies in [test directory] for [audience]. Do not touch production directories, services or databases. Show me the plan before switching even the test paths.”

## 6. Test the handoff and recovery

Give a second agent the permitted directory, project ID and task, not the answer. Have it locate the current original, save a result and reopen it. Test denied access with a harmless fixture, never a real secret. With a test GBrain, verify a registered brief, change the test original, check that verification detects the stale version, then register and verify again. To test links, register two explicitly linked approved pages and use `related`. Otherwise report “GBrain not tested.”

Restore to another new location with old paths unavailable. Check an original, a wiki page and the second agent's result. If GBrain matters, also restore the native database, attach, rebind registrations and verify a known database-only entry. Keep `database.gbrain.registrations.json` next to the native archive. A full database backup may contain unrelated projects: do not send it to pilot participants.

## 7. Stop conditions

Stop on a hash mismatch, skipped essential source, uncertain audience, a destination pointing at production, an unexplained conflict, a running writer or an unverified backup. Preserve both versions after an interruption. Do not delete an old tree, enlarge permissions or guess which copy won. A successful link that still leads into the old installation is a failed restore test.

A **production switch** is a new assignment. The owner must approve sources, recipients, destinations, protected independent storage, the write pause and who can call a rollback. Back up each original system first; a snapshot of a new empty folder is not a backup of the old one. After switching, test a fresh write through every active writer, an independent read and a denied read. Do not automatically delete old originals.

## 8. What to report

State the mode (demo, selected copies or separately authorized cutover), what changed, the project ID, the relative path to the verified original and the path to `Open.html`. State what the second agent actually reopened, whether native GBrain and rollback were tested, skipped items and the one decision needed next. Deliver this report to the owner. Publish the kit and fictional inputs, never a live inventory or backup.
