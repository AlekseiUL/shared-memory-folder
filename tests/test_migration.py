import fcntl
import contextlib
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from shared_folder import migration
from shared_folder.cli import main


class MigrationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.box = Path(temp.name).resolve()
        self.root = self.box / "Memory"
        self.home = self.box / "Hermes"
        self.primary = self.home / "memories"
        self.profile = self.home / "profiles" / "studio" / "memories"
        for base in (self.primary, self.profile):
            base.mkdir(parents=True)
            (base / "MEMORY.md").write_text("Original fact\n")
        self.wiki = self.box / "existing wiki"
        self.wiki.mkdir()
        (self.wiki / "Rules.md").write_text("[Diagram](<Assets/diagram.bin>)\n")
        (self.wiki / "Assets").mkdir()
        (self.wiki / "Assets/diagram.bin").write_bytes(bytes(range(256)))
        self.selection = ["--hermes-home", str(self.home), "--wiki", str(self.wiki)]
        self.backup = self.box / "separate backup"

    def command(self, *argv, expected=0):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(["--root", str(self.root), *argv])
        self.assertEqual(code, expected, out.getvalue() + err.getvalue())
        return json.loads(out.getvalue()) if code == 0 else err.getvalue()

    def plan(self):
        self.command("init")
        return self.command("plan", *self.selection, "--profile", "default", "--profile", "studio")["id"]

    def state(self, plan):
        return json.loads((self.root / ".shared-folder/migrations" / plan / "plan.json").read_text())

    def test_inspection_creates_nothing_and_scopes_selected_profiles(self):
        found = self.command("scan", *self.selection)["sources"]
        self.assertEqual([entry["status"] for entry in found], ["available"] * 3)
        self.assertFalse(self.root.exists())
        self.command("init")
        result = self.command("plan", *self.selection, "--profile", "studio")
        self.assertEqual([entry["key"] for entry in result["sources"]], ["studio", "wiki"])
        self.command("migrate", result["id"], "--writers-stopped")
        self.assertFalse(self.primary.is_symlink())

    def test_switch_restage_independent_copy_and_rollback_with_new_content(self):
        plan = self.plan()
        self.command("stage", plan, "--backup-dir", str(self.backup))
        (self.profile / "USER.md").write_text("Added after the rehearsal")
        self.command("migrate", plan, "--writers-stopped")
        target = self.root / "Agents/studio/memories"
        self.assertEqual(self.profile.resolve(), target)
        self.assertFalse(target.is_symlink())
        self.assertEqual((target / "USER.md").read_text(), "Added after the rehearsal")
        for row in self.state(plan)["sources"]:
            self.assertTrue(Path(row["backup_snapshot"]).is_relative_to(self.backup))
            self.assertTrue(Path(row["backup_snapshot"]).is_dir())
        # Hermes-like atomic replacement through the old stable directory.
        temp = self.profile / "new.md"
        temp.write_text("Updated afterwards")
        os.replace(temp, self.profile / "MEMORY.md")
        (self.wiki / "New.md").write_text("Fresh page")
        (self.primary / "MEMORY.md").unlink()
        result = self.command("verify-migration", plan)
        self.assertEqual([row["changed_entries"] for row in result["sources"]], [1, 1, 1])
        self.command("migrate", plan, "--writers-stopped")
        self.command("rollback", plan, "--writers-stopped")
        self.command("rollback", plan, "--writers-stopped")
        self.assertFalse(self.profile.is_symlink())
        self.assertFalse(target.exists())
        self.assertEqual((self.profile / "MEMORY.md").read_text(), "Updated afterwards")
        self.assertEqual((self.wiki / "New.md").read_text(), "Fresh page")
        self.assertFalse((self.primary / "MEMORY.md").exists())
        self.assertEqual(self.command("verify-migration", plan)["sources"][0]["phase"], "restored")

    def test_independent_backup_tamper_refuses_switch(self):
        plan = self.plan()
        self.command("stage", plan, "--backup-dir", str(self.backup))
        backup = Path(self.state(plan)["sources"][0]["backup_snapshot"])
        (backup / "MEMORY.md").write_text("Edited backup")
        self.assertIn("snapshot changed", self.command("migrate", plan, "--writers-stopped", expected=1))
        self.assertFalse(self.primary.is_symlink())
        self.assertFalse((self.root / "Agents/default/memories").exists())

    def test_native_hermes_lock_file_can_be_migrated_only_when_idle(self):
        lock = self.profile / "MEMORY.md.lock"
        lock.touch(mode=0o600)
        plan = self.plan()
        with lock.open("rb") as occupied:
            fcntl.flock(occupied, fcntl.LOCK_EX)
            self.assertIn("writer is active", self.command("migrate", plan, "--writers-stopped", expected=1))
        self.assertFalse(self.profile.is_symlink())
        self.command("migrate", plan, "--writers-stopped")
        self.assertEqual(lock.read_bytes(), b"")
        self.command("rollback", plan, "--writers-stopped")
        self.assertEqual(lock.read_bytes(), b"")

    def test_unknown_links_secrets_and_git_stay_in_place(self):
        self.command("init")
        v = self.wiki / "item"
        (self.wiki / "External.md").write_text("[Outside](../Outside.md)")
        self.assertIn("External file", self.command("plan", *self.selection, expected=1))
        (self.wiki / "External.md").unlink()
        v.symlink_to(self.home, target_is_directory=True)
        self.assertIn("special", self.command("plan", *self.selection, expected=1))
        v.unlink()
        os.link(self.wiki / "Rules.md", v)
        self.assertIn("special", self.command("plan", *self.selection, expected=1))
        v.unlink()
        (self.wiki / ".env").write_text("synthetic")
        self.assertIn("sensitive", self.command("plan", *self.selection, expected=1))
        (self.wiki / ".env").unlink()
        (self.wiki / ".git").mkdir()
        self.assertIn("Git", self.command("plan", *self.selection, expected=1))
        self.assertFalse(self.wiki.is_symlink())

    def test_original_backup_diverged_no_automatic_merge(self):
        plan = self.plan()
        self.command("migrate", plan, "--writers-stopped")
        original = self.home / f".shared-folder-{plan}-0-original" / "MEMORY.md"
        original.write_text("Independent change in old baseline")
        self.assertIn("divergent", self.command("rollback", plan, "--writers-stopped", expected=1))
        self.assertEqual(original.read_text(), "Independent change in old baseline")
        self.assertEqual((self.primary / "MEMORY.md").read_text(), "Original fact\n")

    def test_interrupted_install_and_restore_can_resume(self):
        plan = self.plan()
        self.command("stage", plan)
        orig = os.symlink
        with mock.patch("shared_folder.migration.os.symlink", side_effect=OSError("simulated interruption")):
            self.command("migrate", plan, "--writers-stopped", expected=1)
        self.assertFalse(self.primary.exists())
        self.assertIs(os.symlink, orig)
        self.command("migrate", plan, "--writers-stopped")
        (self.wiki / "New.md").write_text("Editing after switch")
        relocate = migration.rename_new
        def interrupt(a, b):
            if b == self.wiki:
                raise OSError("simulated interruption in rollback")
            return relocate(a, b)
        with mock.patch("shared_folder.migration.rename_new", side_effect=interrupt):
            self.command("rollback", plan, "--writers-stopped", expected=1)
        self.command("rollback", plan, "--writers-stopped")
        self.assertEqual((self.wiki / "New.md").read_text(), "Editing after switch")

    def test_conflicting_destination_is_preserved(self):
        plan = self.plan()
        self.command("stage", plan)
        target = self.root / "Wiki/Imported"
        target.mkdir()
        (target / "user.md").write_text("Preserve me.")
        self.command("migrate", plan, "--writers-stopped", expected=1)
        self.assertFalse(self.primary.is_symlink())
        self.assertEqual((target / "user.md").read_text(), "Preserve me.")

    def test_portable_backup_cannot_reactivate_foreign_machine(self):
        import shutil
        plan = self.plan()
        cloned = self.box / "other memory"
        shutil.copytree(self.root, cloned)
        self.root = cloned
        self.assertIn("different installation", self.command("migrate", plan, "--writers-stopped", expected=1))

    def test_explicit_imported_project_preserves_owner_executable_bit(self):
        self.command("init")
        project = self.box / "business"
        project.mkdir()
        script = project / "run.sh"
        script.write_text("#!/bin/sh\n")
        script.chmod(0o755)
        plan = self.command("plan", "--hermes-home", str(self.home),
                            "--project", "Books=" + str(project))["id"]
        self.command("migrate", plan, "--writers-stopped")
        self.assertTrue(os.access(script, os.X_OK))
        self.command("rollback", plan, "--writers-stopped")
        self.assertTrue(os.access(script, os.X_OK))
