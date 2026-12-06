# Shared Memory Folder

**English** · [Русский](README.md)

Keep the original files where a person can open them. One agent can save a project, another can pick it up by ID, and both can check a decision against the same source. Hermes can use the folder for file-based memory; GBrain can index approved project briefs and wiki pages. Neither is required to try the demo.

**[Start safely](docs/safe-start.en.md)** · [Instructions for your agent](AGENTS.en.md) · [Previous file-only alpha](https://github.com/AlekseiUL/shared-memory-folder/releases/tag/v0.1.0-alpha.1)

**New team setup:** use this checkout or its matching ZIP, not the older alpha. Run `python3 -m shared_folder --root "$HOME/Memory" init` from the kit to create your own workspace. Read its `AGENTS.md`, assign roles in `Wiki/Team/`, and grant each agent an explicit filesystem scope. See the [team walkthrough (Russian)](docs/team-start.md) and [GBrain setup](docs/gbrain.en.md).

## Try it without exposing your files

On macOS or Linux with Python 3.10+, unpack this version or use its Git checkout, separately from any existing memory. From the extracted directory, give a local agent this request:

> Run the Workshop demo using only the supplied fictional data. Use a new folder. Open the restored project and show me the revised email, the unit price in the spreadsheet, the decision in the wiki and the path to `Open.html`. Do not touch my real memory.

```sh
python3 tools/release_smoke.py --keep-demo "$HOME/Shared-folder-demo-01"
```

Choose an unused destination. Open `Shared-folder-demo-01/restored-memory/Open.html`. In the first email the partner asks for a sample; in the second they ask for a quote for **36 kits at $12 each**. The brief records **$432**, not a confirmed order. The next agent should be able to show both revisions, not just repeat the number.

The base CLI uses the Python standard library. Where a guide says `shared-folder`, you can run `python3 -m shared_folder` from the program directory instead. For a permanent install, use a virtual environment and `python -m pip install .`.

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
