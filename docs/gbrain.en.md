# Connect GBrain to the file wiki

[English overview](../README.en.md) · [Русский](gbrain.md)

Register one approved project brief or imported Markdown page at a time. Registration does not publish private sources or profile memory. Use an authorized agent. The examples use the fictional project `paper-beacon`.

## Choose a database

Install the [official GBrain CLI](https://github.com/garrytan/gbrain/blob/v0.60.765.0/INSTALL_FOR_AGENTS.md); the release was tested with `0.60.765.0`. Set `MEMORY` to an initialized memory directory. To create a separate local PGLite, with no API keys:

```sh
shared-folder --root "$MEMORY" gbrain init
```

Its `GBRAIN_HOME` is inside `.gbrain-runtime`. If needed, specify the absolute executable with `--binary`. This does not change global agent settings. For optional MCP select the same home/source and coordinate CLI use with the running server. [Hermes MCP](https://github.com/garrytan/gbrain/blob/v0.60.765.0/docs/mcp/HERMES.md) · [Codex MCP](https://github.com/garrytan/gbrain/blob/v0.60.765.0/docs/mcp/CODEX.md).

To attach an existing compatible local database, `--home` is the parent of `.gbrain/config.json`. Choose an approved source: if it manages a Markdown repository, native publishing may update that repository. Replace all example paths with authorized local paths.

```sh
shared-folder --root "$MEMORY" gbrain attach --home "/путь/к/GBRAIN_HOME" --source default
```

The adapter checks the configuration and source. Remote MCP, Postgres, custom symlink layouts and external providers retain their own connection procedures. No automatic wholesale import or reassignment of existing pages is performed.

## Register a project brief

Prepare and approve the team brief first. Register and verify separately:

```sh
shared-folder --root "$MEMORY" gbrain register paper-beacon
shared-folder --root "$MEMORY" gbrain verify paper-beacon
shared-folder --root "$MEMORY" gbrain search "маяк"
shared-folder --root "$MEMORY" gbrain related paper-beacon
```

The slug `shared-folder/projects/paper-beacon` holds the approved text, relative path and original SHA-256. `verify` rereads the stored record and compares revision, hash and text. Use explicit links such as `[[shared-folder/projects/packing]]`; register both briefs, then `related` shows incoming and outgoing one-hop links. Use a search term occurring in your brief (`маяк` means “beacon”).

## Register a wiki page

Review the specific file in `Wiki/Imported/` and obtain approval for the team source. Select a stable ID and a path relative to that directory. Spaces and subfolders are supported; the example path means “Instructions/Delivery.md.”

```sh
shared-folder --root "$MEMORY" gbrain wiki-register shipping --page "Инструкции/Доставка.md" --approve-team
shared-folder --root "$MEMORY" gbrain wiki-verify shipping
shared-folder --root "$MEMORY" gbrain search "доставка"
shared-folder --root "$MEMORY" gbrain wiki-related shipping
```

The page slug is `shared-folder/wiki/shipping`. Re-register edits using the same ID and path. Ordinary file links are not registrations; use explicit slugs for graph links. Search filters the first page of up to 100 native lexical results to this workspace's registered pages. Stale maps get `needs-review`. No match does not establish absence: check by ID. Recheck dependent conclusions when the original changes. Native revision checks detect conflicts and stable request IDs support safe retries. [Concurrent writes](https://github.com/garrytan/gbrain/blob/v0.60.765.0/docs/guides/concurrent-writes.md).

## Back up and recover

The [file backup](backup.md) includes the wiki but excludes `.gbrain-runtime` and `.shared-folder-gbrain`. For database-only decisions and versions, take a native backup in the same write pause on independent protected storage. That unencrypted archive can contain other projects. Point the command at a new filename outside both the memory root and the database.

```sh
shared-folder --root "$MEMORY" gbrain backup --out "/путь/к/копии/database.gbrain"
```

Keep the adjacent `database.gbrain.registrations.json`; it records source IDs, paths, original hashes and the archive hash. If `pending_count` is positive, review pending registrations and take a fresh pair. Existing outputs are protected. Unsupported PGLite locations outside `.gbrain/brain.pglite` may be refused: refusal means no usable backup. Follow the provider's procedure for nonstandard stores.

Restore files first, then restore the database into a **new, nonexistent directory**. Reconfigure permissions and connections deliberately.

```sh
shared-folder --root "$RESTORED_MEMORY" gbrain restore "/путь/к/копии/database.gbrain" --into "$NEW_BRAIN_HOME"
shared-folder --root "$RESTORED_MEMORY" gbrain attach --home "$NEW_BRAIN_HOME" --source default
shared-folder --root "$RESTORED_MEMORY" gbrain rebind --archive "/путь/к/копии/database.gbrain"
shared-folder --root "$RESTORED_MEMORY" gbrain verify paper-beacon
shared-folder --root "$RESTORED_MEMORY" gbrain wiki-verify shipping
```

`rebind` checks the restored records against their physical originals before saving bindings. It is safe to repeat. Investigate mismatches. With an older archive without its manifest, compare known records individually using `gbrain register ID --adopt-identical` or `gbrain wiki-register ID --page "path.md" --approve-team --adopt-identical`. Read a known database-only record and test a second authorized agent's access. A backup receipt alone does not prove recovery.
