# Shared Memory Folder

**English** · [Русский](README.md) · [Download the ZIP kit](https://github.com/AlekseiUL/shared-memory-folder/releases/download/v0.2.0-alpha.3/shared-memory-folder-0.2.0-alpha.3.zip)

## Why share a folder?

You start a project with one agent and pick it up with another. Instead of retelling the conversation, hand over the project: what was decided, which file supports it and what still needs doing.

In the fictional Workshop project, a partner first asks for a sample, then for a quote. The first agent keeps both letters and records the current decision in the wiki: “Sample approved. Quote requested. No order placed.” The next agent can find that decision, open the latest letter and check the price against the spreadsheet without mistaking a request for a confirmed order.

- **The wiki records decisions and context:** what changed, why, and what to do next. It also holds shared rules, such as who prepares a quote and who checks it.
- **GBrain finds the project brief and verifies its version.** If someone edits the wiki without registering the new version, verified handoff stops. A version match does not prove the calculation is correct.
- **The original files supply the evidence.** Check quantities in the letter, prices in the spreadsheet and completed work in the saved deliverable. A person can open the same files.

Each agent needs a short pointer to the memory folder’s `AGENTS.md`, not a copy of the whole wiki in every conversation. Agents keep their own roles and permissions; only material the owner approves is shared.

## Get started

Open this kit in a local file-capable agent. Ask: **“Help me set up shared memory with a fresh local GBrain. Start with fictional Workshop. Do not open chats or secrets or move my existing Hermes profile.”**

[Run the single-root Workshop walkthrough in English](docs/team-start.en.md).

Follow the [agent-led setup](shared_folder/templates/setup.md) and the [worked read/write handoff](shared_folder/templates/workflow.md) (Russian). Team access requires GBrain: root instructions → GBrain search or verified handoff by ID → physical Wiki brief → authorized original. `handoff ID` now requires verification by default. `handoff ID --files-only` is explicitly unverified inspection, not a successful team setup. The [file-only rehearsal](docs/safe-start.en.md) is separate.

Use Python 3.10+ on macOS or Linux. Run CLI commands from the kit as `python3 -m shared_folder`. Keep data outside the checkout. Connect existing profiles by a pointer first; migration is separate.

## Choose your next step

| What you already have | What to do next |
|---|---|
| A folder of project documents | [Create a project](docs/projects.en.md). Keep the originals, review skipped items, and prepare a team brief with references to the evidence. Add Poppler or Tesseract only if needed. |
| Existing Hermes profiles, a file wiki or project trees | [Rehearse a migration on copies](docs/migration.en.md). Inventory the selected sources, stage a verified copy, pause writers before switching, and test rollback. |
| A compatible local GBrain | [Connect a test database](docs/gbrain.en.md). Register an approved brief, verify it against disk and try a link between two registered pages. |
| Another file-capable agent | Give it the allowed directory, project ID and a specific task. With GBrain configured, `handoff ID --verified` checks the approved brief. Have the agent save a result and reopen it. |

## What you can open on disk

| Path inside the memory folder | Contents |
|---|---|
| `Open.html` | Owner's offline index with relative links |
| `Agents/<profile>/memories/` | Selected Hermes file-memory originals |
| `Wiki/Imported/`, `Imported projects/` | Imported wiki and existing project trees, with their layout preserved |
| `Projects/<id>/` | Originals, packet revisions, extracted text, inventories and private working files |
| `Wiki/Projects/<id>/brief.md` | Approved project brief for the team |
| `TeamResults/<id>/` | Approved team deliverables |
| `.gbrain-runtime/` | Local GBrain data if you create a dedicated database |
| `AGENTS.md` | Starting instructions for the next agent |

Moving a directory does not turn it into a registered project. Give it an ID, import the relevant files and write a brief. The owner's index reveals project names; do not share the entire root with a restricted agent. Use OS permissions or application isolation. Two unrestricted processes under the same account can access the same files.

## Back up, restore and verify

Pause writers and take the [file snapshot](docs/backup.md) and, if used, the [native GBrain backup](docs/gbrain.en.md) in the same window. Keep the database archive and its registration inventory together on an independent, protected disk. Restore to a new directory, reconnect the agents, then open a known original and verify its version. Credentials, external services and access rights on a new machine require separate setup.

This alpha is for a pilot on copies. Git-backed wikis, remote databases, external memory providers and multiple machines need their own checks. The kit does not crawl websites or guarantee complete extraction of scans, complex PDFs or email attachments.

[Verify the release and an independent handoff](docs/acceptance.en.md):

```sh
python3 -m unittest discover -s tests -v
python3 tools/release_smoke.py
```

Without `--hermes-python` and `--gbrain-binary`, this is an offline file rehearsal, not a test of your production services. The project workflow is [MIT licensed](LICENSE). [Hermes Agent](https://github.com/NousResearch/hermes-agent) and [GBrain](https://github.com/garrytan/gbrain) are separate projects with their own installations and licenses. See [credits](NOTICE.md).


## Author resources

- [YouTube — videos on AI agents and automation](https://youtube.com/@alekseiulianov)
- [Sprut AI — Telegram channel](https://t.me/Sprut_AI)
- [Sprut AI — community chat](https://t.me/+eH-qNIDmud8zNDZi)
- [AI Operatsionka — members-only guides and case studies](https://t.me/tribute/app?startapp=sJyg)
