# From Git or ZIP to the second agent

Open the program directory. Use only the fictional inputs. Install a compatible local GBrain CLI with the owner's approval if missing; never silently drop the GBrain argument. Do not open live profiles, secrets or chats. Use a new demo directory outside the kit.

```sh
# From the extracted kit or the Git checkout (macOS/Linux, Python 3.10+).
demo="$HOME/Workshop-demo-01"           # must NOT already exist
gbrain_bin="$(command -v gbrain)"       # or set the absolute executable path
memory="$demo/Workspace"
test -x "$gbrain_bin" && python3 -B tools/release_smoke.py --gbrain-binary "$gbrain_bin" --keep-demo "$demo" &&
  python3 -m shared_folder --root "$memory" handoff workshop &&
  python3 -B tools/workshop_reader.py "$memory"
```

One training root throughout: `$demo/Workspace`. The writer accepts both packets there. With the owner's approval it uses `artifact --team --approve-team`, updates `project-map --team --approve-team --expect <old-sha>`, runs `gbrain register workshop`, then `handoff workshop`. The default handoff checks the physical brief against the registered edition. It refuses an absent connection or stale brief. The fresh reader searches GBrain in this same root and checks the packet manifest pinned in the brief, the hashes of the bytes read from the letter and price table, and the shared result. `restored-memory` is a separate recovery exercise, not the handoff destination.

Give a second agent only the absolute path to **Workspace** and the task: “Continue Workshop. Open AGENTS.md, identify the current request, verify the price, evidence revision and saved deliverable. Do not send anything.” It should distinguish a quote from a placed order. A fresh Python process is not evidence of two live agents. For trusted local training both agents may use the CLI; a restricted read-only agent should receive an approved snapshot or access to an authorized verification service. Local CLI commands may write lock files. `handoff workshop --files-only` is inspection/recovery, not verified team handoff. Only after the exercise, initialize a separate blank production workspace. See [GBrain setup](gbrain.en.md), [project operations](projects.en.md), [optional migration](migration.en.md).
