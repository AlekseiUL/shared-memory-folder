import os
import json
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch
from shared_folder import snapshot, workspace

class SnapshotTests(unittest.TestCase):
    def setUp(self):
        box = tempfile.TemporaryDirectory()
        self.addCleanup(box.cleanup)
        self.base = Path(box.name).resolve()
        self.root = self.base / "owner's memory"
        workspace.init_workspace(self.root)
        self.to = self.base / "snapshot"

    def backup(self):
        return snapshot.backup(SimpleNamespace(root=self.root, to=self.to))

    def restore(self):
        new = self.base / "restored"
        snapshot.restore(SimpleNamespace(root=new, source=self.to))
        return new

    def test_restore_data_permissions_and_excluded_runtime(self):
        file = self.root / "Wiki" / "important.md"
        file.write_text("Keeping my project on disk.")
        (self.root / ".gbrain-runtime").mkdir()
        (self.root / ".gbrain-runtime" / "database").write_text("active DB")
        (self.root / ".shared-folder" / "host-only").write_text("old route")
        self.backup()
        self.assertFalse((self.to / "data/.gbrain-runtime").exists())
        new = self.restore()
        self.assertEqual(file.read_bytes(), (new / "Wiki/important.md").read_bytes())
        self.assertFalse((new / ".shared-folder/host-only").exists())
        self.assertEqual((new / "Wiki/important.md").stat().st_mode & 0o077, 0)

    def test_corruption_leaves_no_installed_root(self):
        self.backup()
        (self.to / "data/AGENTS.md").write_bytes(b"bad")
        with self.assertRaises(ValueError):
            self.restore()
        self.assertFalse((self.base / "restored").exists())

    def test_links_fail_before_publication(self):
        (self.root / "Wiki" / "external").symlink_to(self.base)
        with self.assertRaises(ValueError):
            self.backup()
        self.assertFalse(self.to.exists())

    def test_refuses_output_within_source_and_existing_restore(self):
        with self.assertRaises(ValueError):
            snapshot.backup(SimpleNamespace(root=self.root, to=self.root / "copy"))
        self.backup()
        self.restore()
        with self.assertRaises(ValueError):
            self.restore()

    def test_does_not_initialize_unrelated_existing_directory(self):
        other = self.base / "documents"
        other.mkdir()
        (other / "existing").touch()
        with self.assertRaises(ValueError):
            workspace.init_workspace(other)
        self.assertEqual([p.name for p in other.iterdir()], ["existing"])

    def test_existing_empty_or_populated_racer_is_preserved(self):
        for foreign_entry in (False, True):
            dest = self.base / f"race-{foreign_entry}"
            with self.assertRaises(ValueError):
                with snapshot.publish_directory(dest) as stage:
                    (stage / "ours").write_text("our snapshot")
                    dest.mkdir()
                    identity = dest.stat().st_ino
                    if foreign_entry:
                        (dest / "theirs").write_text("concurrent work")
            self.assertEqual(dest.stat().st_ino, identity)
            self.assertEqual(sorted(p.name for p in dest.iterdir()), ["theirs"] if foreign_entry else [])

    def test_interrupted_flush_keeps_partial_tree_private(self):
        with patch.object(os, "fsync", side_effect=OSError("simulated device error")):
            with self.assertRaisesRegex(OSError, "device error"):
                self.backup()
        self.assertFalse(self.to.exists())
        self.assertEqual(list(self.base.glob(".shared-folder-stage-*")), [])

    def test_file_modified_after_open_is_rejected(self):
        f = self.root / "Wiki" / "facts.md"
        f.write_text("first")
        original = snapshot.file_digest
        def mutate(fd, dest, mode):
            result = original(fd, dest, mode)
            if dest is not None and dest.name == "facts.md":
                replacement = f.with_suffix(".new")
                replacement.write_text("second")
                os.replace(replacement, f)
            return result
        with patch.object(snapshot, "file_digest", side_effect=mutate):
            with self.assertRaisesRegex(ValueError, "changed"):
                self.backup()
        self.assertFalse(self.to.exists())
        self.assertEqual(f.read_text(), "second")

    def test_metadata_and_executable_bit_are_verified(self):
        f = self.root / "Wiki" / "tool.sh"
        f.write_text("exit 0")
        f.chmod(0o711)
        self.backup()
        self.assertEqual((self.to / "snapshot.json").stat().st_mode & 0o777, 0o600)
        new = self.restore()
        self.assertEqual((new / "Wiki/tool.sh").stat().st_mode & 0o777, 0o700)
        manifest = self.to / "snapshot.json"
        data = json.loads(manifest.read_text())
        data["gbrain_database_included"] = True
        manifest.write_text(json.dumps(data))
        other = self.base / "another-root"
        with self.assertRaisesRegex(ValueError, "metadata"):
            snapshot.restore(SimpleNamespace(root=other, source=self.to))
        self.assertFalse(other.exists())

    def test_manifest_size_and_mode_cannot_masquerade_as_each_other(self):
        (self.root / "Wiki" / "one").write_bytes(b"x")
        self.backup()
        index = self.to / "snapshot.json"
        data = json.loads(index.read_text())
        entry = data["entries"]["Wiki/one"]
        entry["bytes"] = True
        entry["executable"] = 0
        index.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, "verification"):
            self.restore()
        self.assertFalse((self.base / "restored").exists())
