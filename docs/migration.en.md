# Migrate an existing Hermes team

[English overview](../README.en.md) · [Русский](migration.md)

Start with a read-only inventory. Selection, staging and switching are separate operations. Commands assume physical local paths on macOS or Linux and Python 3.10+. In a rehearsal every source must be a copy.

## Discover sources

`scan` checks the main `memories` under `HERMES_HOME` (default `~/.hermes`) and `profiles/<name>/memories`. It recognizes standard `MEMORY.md`, `USER.md` and empty lock files. `default` selects the main profile; `profiles/default` identifies a separate profile of that name. `available` describes a physical tree, not proof that a running agent uses it. Check active loaders/providers separately.

Pass `--wiki PATH` and repeat `--project NAME=PATH` for known project trees. A wiki found under the Hermes home is still opt-in. Selected file memory lands in `Agents/<profile>/memories/`, the wiki in `Wiki/Imported/` and old project trees in `Imported projects/<name>/`. Links, special files, protected databases/config, keys, Git metadata, hard links or significant macOS resource forks can mark a source `review`; it stays at its old address. Use provider-specific tools for external stores. Copying a wiki does not register it with GBrain or grant team access.

## Plan and stage

Set the variables below to owner-selected absolute paths. Use a test `HERMES_HOME` for a rehearsal. Inspect the JSON `source` and `target` entries, then take `PLAN_ID` from the returned `id`.

```sh
shared-folder --root "$MEMORY_ROOT" scan --hermes-home "$HERMES_HOME" --wiki "$OLD_WIKI"
shared-folder --root "$MEMORY_ROOT" init
shared-folder --root "$MEMORY_ROOT" plan --hermes-home "$HERMES_HOME" \
  --profile default --profile studio --wiki "$OLD_WIKI" --project "Books=$OLD_PROJECT"
```

```sh
shared-folder --root "$MEMORY_ROOT" stage "$PLAN_ID" --backup-dir "$BACKUP_DIR"
shared-folder --root "$MEMORY_ROOT" verify-migration "$PLAN_ID"
```

Staging copies and rereads bytes with SHA-256. Keep the backup outside both trees. Staged files are plaintext with owner permissions; for disaster recovery use an independently protected encrypted drive and verify that you can read it.

## Switch only with approval

Pause all selected writers, including scheduled jobs and wiki editors. Open a known decision and attachment in the independent backup before switching.

```sh
shared-folder --root "$MEMORY_ROOT" migrate "$PLAN_ID" --writers-stopped
shared-folder --root "$MEMORY_ROOT" verify-migration "$PLAN_ID"
```

The flag records your confirmation; it does not stop processes. The tool also checks file-memory locks, refreshes changed trees, checks their bytes and installs the physical directory. The old tree is renamed to a hidden adjacent `.shared-folder-<ID>-<number>-original`; its original address becomes a link to the new tree. Whole-directory redirection preserves the route when Hermes replaces individual files atomically.

Confirm every source is `active`. From a fresh test session read a known fact, write a neutral note and open the new physical original. Test every real writer and intended audience. Owner execute bits are preserved, not arbitrary ACLs, provider metadata or gateway state.

## Interruption and rollback

Keep writers paused. Resume the same plan ID, not a second migration. The journal is under `.shared-folder/migrations/<ID>/`. Do not manually recreate a temporarily missing source. For conflicting edits keep both copies for review. Trees switch sequentially; a partially switched group can be rolled back.

```sh
shared-folder --root "$MEMORY_ROOT" rollback "$PLAN_ID" --writers-stopped
shared-folder --root "$MEMORY_ROOT" verify-migration "$PLAN_ID"
```

Rollback rereads the active tree, including post-switch edits and deletions, and restores the former address. Confirm `restored`; the retained original and `<number>/after-cutover` preserve evidence. If the retained copy changed independently, resolve the conflict first. A later cutover needs a new plan.

## Git-backed wikis

For a rehearsal, export an approved commit (for example with `git archive`) outside the working tree. This omits uncommitted changes, history, submodules and LFS objects unless handled separately. To retain history use a native Git backup or bundle, `git bundle verify` and a test clone. Check branch, attachments, pending edits, permissions and external links. Markdown and wiki-link checks do not validate every plugin, anchor or virtual page; open representative pages in the actual wiki application.
