"""Run the public archive against fresh working data. No production profile is used."""
import argparse
from contextlib import nullcontext
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

PACKAGE = Path(__file__).resolve().parents[1]

def run(args):
    if args.keep_demo:
        args.keep_demo.mkdir(mode=0o700, exist_ok=False)
    location = nullcontext(args.keep_demo) if args.keep_demo else tempfile.TemporaryDirectory(prefix="shared-folder-rehearsal-")
    with location as temporary:
        sandbox = Path(temporary).resolve()
        home = sandbox / "home"
        home.mkdir(mode=0o700)
        # Pass no model credentials and suppress user-installed Python packages.
        env = {"PATH": os.environ.get("PATH", os.defpath), "HOME": str(home),
               "LANG": "en_US.UTF-8", "PYTHONNOUSERSITE": "1", "PYTHONDONTWRITEBYTECODE": "1"}
        old = sandbox / "fixture" / "old-hermes"
        wiki = old.parent / "old-wiki"
        root = sandbox / "Workspace"
        def proc(command, *, extra=None, must_pass=True):
            result = subprocess.run([str(x) for x in command], cwd=PACKAGE, env={**env, **(extra or {})},
                                    capture_output=True, text=True, timeout=150)
            if must_pass and result.returncode:
                raise RuntimeError(f"{Path(str(command[0])).name} exited {result.returncode}: {result.stderr.strip()}")
            return result
        def cli(*cmd, where=root):
            return json.loads(proc([sys.executable, "-m", "shared_folder", "--root", where, *cmd]).stdout)
        def hermes(code):
            proc([args.hermes_python, "-c",
                  "import sys\nfrom pathlib import Path\nfrom tools import memory_tool\n"
                  "sys.path.insert(0,str(Path(memory_tool.__file__).resolve().parents[1]))\n"
                  "store=memory_tool.load_on_disk_store()\n" + code],
                 extra={"HERMES_HOME": str(old)})
        proc([sys.executable, "examples/make_demo.py", old.parent])
        if args.hermes_python:
            hermes("assert 'Tuesday' in store.format_for_system_prompt('memory')\n"
                   "assert store.add('memory', 'Release rehearsal starts today.')['success']")
        opts = ["--hermes-home", old, "--wiki", wiki]
        cli("scan", *opts)
        assert not root.exists(), "scan created a workspace"
        cli("init")
        plan = cli("plan", *opts, "--profile", "default", "--profile", "studio")["id"]
        cli("stage", plan, "--backup-dir", sandbox / "independent-stage")
        cli("migrate", plan, "--writers-stopped")
        cli("migrate", plan, "--writers-stopped")
        cli("verify-migration", plan)
        real_memory = root / "Agents" / "default" / "memories" / "MEMORY.md"
        old_memory = old / "memories" / "MEMORY.md"
        assert old_memory.samefile(real_memory) and not real_memory.is_symlink()
        assert (wiki / "delivery.md").samefile(root / "Wiki/Imported/delivery.md")
        if args.hermes_python:
            hermes("assert store.patch('memory','Tuesday','Thursday')['success']\n"
                   "assert store.add('memory','New result after moving.')['success']")
        else:
            incoming = old_memory.with_name("next.tmp")
            incoming.write_text(old_memory.read_text().replace("Tuesday", "Thursday") + "\nNew result after moving.")
            os.replace(incoming, old_memory)
        assert "Thursday" in real_memory.read_text() and "New result after moving." in real_memory.read_text()
        cli("create-project", "--title", "Workshop", "--id", "workshop")
        assert "workshop" not in json.dumps(cli("projects", "--team"))
        q = ["--project", "workshop"]
        first = cli("intake", *q, "--from", old.parent / "first/Workshop")
        assert first["files"] == 3 and first["revision"] == "000001"
        assert cli("intake", *q, "--from", old.parent / "first/Workshop")["status"] == "existing"
        draft = sandbox / "approved.md"
        draft.write_text("# Workshop\n\nThe partner requested a sample kit. Source: letter, revision 000001.\n")
        m = cli("project-map", *q, "--team", "--approve-team", "--from", draft, "--expect", "absent")
        def rejected_handoff(reason):
            failed = proc([sys.executable, "-m", "shared_folder", "--root", root,
                           "handoff", "workshop"], must_pass=False)
            assert failed.returncode == 1 and failed.stderr.strip() == "shared-folder: " + reason, failed.stderr
            assert not failed.stdout.strip(), "rejected handoff leaked a successful receipt"
        rejected_handoff("Connect first with gbrain init or gbrain attach.")
        if args.gbrain_binary:
            cli("gbrain", "init", "--binary", args.gbrain_binary)
            cli("gbrain", "wiki-register", "delivery-desk", "--page", "delivery.md", "--approve-team")
            cli("gbrain", "wiki-verify", "delivery-desk")
            assert "delivery-desk" in json.dumps(cli("gbrain", "search", "distribution"))
            cli("gbrain", "register", "workshop")
            cli("gbrain", "verify", "workshop")
        second = cli("intake", *q, "--from", old.parent / "second/Workshop")
        assert second["revision"] == "000002" and second["changes"]["changed"] == ["letter.eml"]
        cli("verify-packet", *q, "--packet", second["packet"], "--from", old.parent / "second/Workshop")
        current = Path(second["path"]) / "Originals"
        assert "36 kits" in (current / "letter.eml").read_text() and "12" in (current / "prices.csv").read_text()
        quote_file = sandbox / "quote-v2.md"
        quote_file.write_text("36 kits at USD 12: USD 432; order unconfirmed.\n", encoding="utf-8")
        artifact = cli("artifact", *q, "--team", "--approve-team", "--from", quote_file, "--name", "quote-v2.md")
        manifest_sha = hashlib.sha256((current.parent / "manifest.json").read_bytes()).hexdigest()
        draft.write_text("# Workshop\n\nThe sample was approved. Quote 36 kits at USD 12: USD 432.\n"
                         "Order unconfirmed. Next: verify quote against these originals.\n"
                         + "\n".join((current / name).relative_to(root).as_posix()
                                     for name in ("letter.eml", "prices.csv")) + "\n"
                         + f"Manifest SHA256: {manifest_sha}\n"
                         + Path(artifact["path"]).relative_to(root).as_posix() + "\n"
                         + f"Artifact SHA256: {artifact['sha256']}\n"
                         + "History: revision 000001 requested a sample, not a quote.\n")
        cli("project-map", *q, "--team", "--approve-team", "--from", draft, "--expect", m["sha256"])
        archive = sandbox / "database.gbrain"
        if args.gbrain_binary:
            stale = proc([sys.executable, "-m", "shared_folder", "--root", root, "gbrain", "verify", "workshop"],must_pass=False)
            assert stale.returncode, "stale index was accepted"
            rejected_handoff("The physical Wiki source changed. Review it and register the approved edition.")
            cli("gbrain", "register", "workshop")
            cli("gbrain", "verify", "workshop")
            assert cli("handoff", "workshop")["state"] == "gbrain-verified"
            cli("gbrain", "backup", "--out", archive)
        def reader(where, *, must_pass=True):
            return proc([sys.executable, "tools/workshop_reader.py", where,
                         *([] if args.gbrain_binary else ["--files-only"])], must_pass=must_pass)
        same_root_quote = json.loads(reader(root).stdout)
        # Alter only our generated fixture. Restore even if the negative check fails.
        prices = current / "prices.csv"
        before = prices.read_bytes()
        try:
            prices.write_bytes(before.replace(b",12,", b",13,"))
            assert prices.read_bytes() != before
            bad = reader(root, must_pass=False)
            assert bad.returncode and "ValueError: Digest mismatch: prices.csv" in bad.stderr
        finally:
            prices.write_bytes(before)
        assert json.loads(reader(root).stdout) == same_root_quote
        snapshot = sandbox / "file-snapshot"
        cli("backup", "--to", snapshot)
        restored = sandbox / "restored-memory"
        cli("restore", "--from", snapshot, where=restored)
        restored_map = restored / "Wiki/Projects/workshop/brief.md"
        assert restored_map.read_bytes() == draft.read_bytes()
        if args.gbrain_binary:
            new_db = sandbox / "restored-database"
            cli("gbrain", "restore", archive, "--into", new_db, "--binary", args.gbrain_binary, where=restored)
            cli("gbrain", "attach", "--home", new_db, "--binary", args.gbrain_binary, where=restored)
            binding = cli("gbrain", "rebind", "--archive", archive, where=restored)
            assert binding["confirmed_count"] == 2, "Missing restored registrations"
            cli("gbrain", "wiki-verify", "delivery-desk", where=restored)
            cli("gbrain", "verify", "workshop", where=restored)
            assert "USD 432" in cli("handoff", "workshop", "--verified", where=restored)["map"]
        assert "Workshop" in (restored / "Open.html").read_text()
        quote = json.loads(reader(restored).stdout)
        assert same_root_quote == quote
        assert quote == {"revision": "000002", "quantity": 36, "unit_usd": 12, "total_usd": 432}
        cli("rollback", plan, "--writers-stopped")
        cli("verify-migration", plan)
        assert not old_memory.parent.is_symlink() and not real_memory.exists()
        if args.hermes_python:
            hermes("text=store.format_for_system_prompt('memory')\n"
                   "assert 'Thursday' in text and 'New result after moving.' in text and 'Tuesday' not in text")
        assert "New result after moving." in old_memory.read_text() and "Thursday" in old_memory.read_text()
        return {"result": "pass", "mode": "verified-team-rehearsal" if args.gbrain_binary else "files-only-rehearsal", "profile_count": 2, "packet_revisions": 2, "restored_quote_usd": quote["total_usd"], "fresh_reader": True,
                "workshop_root": "Workspace", "same_root_reader": True, "altered_price_rejected": True,
                "wiki_sha256": hashlib.sha256(restored_map.read_bytes()).hexdigest(),
                "post_cutover_edits_survived": True, "real_hermes_store": bool(args.hermes_python),
                "real_gbrain_backup_restore": bool(args.gbrain_binary)}

if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("The release checks require Python assertion checks. Remove -O and PYTHONOPTIMIZE.")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--keep-demo", type=Path, help="Keep synthetic inputs and restored memory in a new private directory")
    parser.add_argument("--hermes-python", type=Path, help="Python from an installed Hermes environment")
    parser.add_argument("--gbrain-binary", type=Path, help="Explicit installed GBrain binary")
    print(json.dumps(run(parser.parse_args()), indent=2))
