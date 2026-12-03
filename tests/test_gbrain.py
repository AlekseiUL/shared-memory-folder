import argparse
import errno
from pathlib import Path
import hashlib
import json
import os
import shutil
import tempfile
import unittest
import uuid
from unittest import mock

from shared_folder import gbrain


class GBrainCases(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name).resolve()
        self.root = self.base / "memory"
        self.map = self.root / "Wiki" / "Projects" / "paper-beacon" / "brief.md"
        self.map.parent.mkdir(parents=True)
        self.map.write_text("# Team map\n\nCobalt delivery needs 12 boxes.\n", encoding="utf-8")
        self.parser = argparse.ArgumentParser()
        gbrain.add_commands(self.parser.add_subparsers())

    def call(self, *arguments, root=None):
        args = self.parser.parse_args(["gbrain", *map(str, arguments)])
        args.root = root or self.root
        return args.func(args)

    def test_physical_approved_map_only(self):
        item = gbrain.Document("paper-beacon").local(self.root)
        self.assertEqual(item["sha256"], hashlib.sha256(self.map.read_bytes()).hexdigest())
        with self.assertRaises(ValueError):
            gbrain.Document("../private").local(self.root)
        private = self.base / "private.md"
        private.write_text("private", encoding="utf-8")
        self.map.unlink()
        self.map.symlink_to(private)
        with self.assertRaises(ValueError):
            gbrain.Document("paper-beacon").local(self.root)
        self.map.unlink()
        os.link(private, self.map)
        with self.assertRaises(ValueError):
            gbrain.Document("paper-beacon").local(self.root)

    def test_imported_wiki_stays_inside_approved_area(self):
        page = gbrain.Document("old-fact", "wiki")
        for path in ("../../Agents/private.md", "/elsewhere/private.md", ".hidden.md", "bundle.zip"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                page.local(self.root, path)
        old = self.root / "Wiki/Imported"
        old.mkdir()
        (old / "published.md").symlink_to(self.map)
        with self.assertRaises(ValueError):
            page.local(self.root, "published.md")

    def test_attach_requires_real_configuration(self):
        home = self.base / "absent-brain"
        home.mkdir()
        with self.assertRaises(FileNotFoundError):
            self.call("attach", "--home", home, "--binary", "/bin/sh")
        self.assertFalse((self.root / gbrain.STATE / "connection.json").exists())

    def test_external_page_is_preserved(self):
        page = {"revision": "1234", "compiled_truth": "Existing team record"}
        state = self.base / "test-state"
        state.mkdir()
        args = argparse.Namespace(root=self.root, project="paper-beacon", gbrain_action="register", adopt_identical=False)
        with mock.patch.object(gbrain, "get_page", return_value=page), mock.patch.object(gbrain, "native") as native:
            with self.assertRaisesRegex(ValueError, "already exists"):
                gbrain.register(args, state, {"source": "default"})
            native.assert_not_called()

    def test_exclusive_publish_fallback_on_usb_filesystems(self):
        original = self.base / "backup-source"
        original.write_bytes(b"fixture")
        target = self.base / "destination"
        with mock.patch.object(os, "link", side_effect=OSError(errno.ENOTSUP, "unsupported")):
            gbrain.publish_new(original, target)
            self.assertEqual(b"fixture", target.read_bytes())
            target.write_bytes(b"independent file")
            with self.assertRaises(FileExistsError):
                gbrain.publish_new(original, target)
            self.assertEqual(b"independent file", target.read_bytes())

    def test_backup_collision_preserves_foreign_file(self):
        dest = self.base / "backup.gbrain"
        sidecar = gbrain.sidecar_path(dest)
        args = argparse.Namespace(root=self.root, out=dest)
        conn = {"source": "default", "home": str(self.root)}
        def concurrent_archive(conn, *cmd):
            Path(cmd[-1]).write_bytes(b"synthetic backup")
            dest.write_bytes(b"independent file")
            return {"ok": True}
        with mock.patch.object(gbrain, "native", side_effect=concurrent_archive):
            with self.assertRaises(FileExistsError):
                gbrain.backup(args, self.base, conn)
        self.assertEqual(dest.read_bytes(), b"independent file")
        self.assertFalse(sidecar.exists())
        dest.unlink()
        sidecar.write_text("pre-existing")
        with mock.patch.object(gbrain, "native") as native:
            with self.assertRaises(ValueError):
                gbrain.backup(args, self.base, conn)
            native.assert_not_called()
        self.assertEqual(sidecar.read_text(), "pre-existing")

    def test_source_change_detected_before_trusting_page(self):
        item = gbrain.Document("paper-beacon").local(self.root)
        page = {"revision": "v1", "compiled_truth": item["body"], "timeline": ""}
        receipt = {"revision": "v1", "sha256": item["sha256"]}
        self.map.write_text("New state", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "physical Wiki"):
            gbrain.verify_page(gbrain.Document("paper-beacon"), gbrain.Document("paper-beacon").local(self.root), receipt, page)

    @unittest.skipUnless(os.environ.get("GBRAIN_TEST_BINARY"), "Set GBRAIN_TEST_BINARY to run a real offline PGLite round trip")
    def test_native_round_trip(self):
        binary = os.environ["GBRAIN_TEST_BINARY"]
        self.call("init", "--binary", binary)
        self.call("init", "--binary", binary)
        first = self.call("register", "paper-beacon")
        self.assertEqual("verified", first["status"])
        self.assertEqual(first, self.call("register", "paper-beacon"))
        self.assertEqual(first, self.call("verify", "paper-beacon"))
        self.assertEqual([first], self.call("search", "Cobalt")["projects"])
        self.map.write_text("# Team map\n\nCobalt delivery now needs 19 boxes.\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "physical Wiki"):
            self.call("verify", "paper-beacon")
        new = self.call("register", "paper-beacon")
        self.assertNotEqual(new["revision"], first["revision"])
        self.assertEqual(self.call("verify", "paper-beacon"), new)

        other = self.root / "Wiki/Projects/packing/brief.md"
        other.parent.mkdir()
        other.write_text("# Packing\n\nSee [[shared-folder/projects/paper-beacon]].\n", encoding="utf-8")
        self.call("register", "packing")
        graph = self.call("related", "paper-beacon")
        self.assertIn({"from": "shared-folder/projects/packing", "to": "shared-folder/projects/paper-beacon", "type": "mentions"}, graph["edges"])

        old_wiki = self.root / "Wiki/Imported/Existing notes/Shipping.md"
        old_wiki.parent.mkdir(parents=True)
        old_wiki.write_text("# Legacy notes\n\nOrchid shipment. [[shared-folder/projects/packing]]\n", encoding="utf-8")
        wargs = ("wiki-register", "shipping", "--page", "Existing notes/Shipping.md", "--approve-team")
        registered = self.call(*wargs)
        self.assertEqual(registered, self.call("wiki-verify", "shipping"))
        self.assertEqual([registered], self.call("search", "Orchid")["wiki"])
        graph = self.call("wiki-related", "shipping")
        self.assertIn({"from": "shared-folder/wiki/shipping", "to": "shared-folder/projects/packing",
                       "type": "mentions"}, graph["edges"])
        old_wiki.write_text("# Legacy notes\n\nOrchid shipment approved.\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "physical Wiki"):
            self.call("wiki-verify", "shipping")
        self.assertNotEqual(self.call(*wargs)["sha256"], registered["sha256"])
        with self.assertRaisesRegex(ValueError, "different page"):
            self.call("wiki-register", "shipping", "--page", "different.md", "--approve-team")

        conn = gbrain.connection(self.root / gbrain.STATE)
        gbrain.native(conn, "put", "unrelated", "--source-id", "default",
                      "--content-origin", "tool_output", "--request-id", str(uuid.uuid4()),
                      "--reason", "Synthetic restore test", stdin="# Other record\n\nDatabase only.")
        original = gbrain.native(conn, "get", "unrelated", "--source-id", "default", "--include-content")
        archive = self.base / "archive.gbrain"
        saved = self.call("backup", "--out", archive)
        self.assertEqual(3, saved["confirmed_count"])
        records = gbrain.read_registry(archive)
        self.assertEqual(3, len(records["registrations"]))
        self.assertNotIn(str(self.base), json.dumps(records))
        restored_home = self.base / "restored-native"
        self.call("restore", archive, "--into", restored_home, "--binary", binary)
        root2 = self.base / "restored-files"
        shutil.copytree(self.root / "Wiki", root2 / "Wiki")
        wiki2 = root2 / old_wiki.relative_to(self.root)
        self.call("attach", "--home", restored_home, "--binary", binary, root=root2)
        with self.assertRaisesRegex(ValueError, "already exists"):
            self.call("register", "paper-beacon", root=root2)
        adopted = self.call("register", "paper-beacon", "--adopt-identical", root=root2)
        self.assertEqual(adopted["sha256"], new["sha256"])
        wiki2.write_text("# Local edit not in the archive", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "differs from physical or native"):
            self.call("rebind", "--archive", archive, root=root2)
        self.assertFalse((root2 / gbrain.STATE / "project-packing.json").exists())
        wiki2.write_bytes(old_wiki.read_bytes())
        reattached = self.call("rebind", "--archive", archive, root=root2)
        self.assertEqual(reattached["confirmed_count"], 3)
        self.assertEqual(reattached, self.call("rebind", "--archive", archive, root=root2))
        self.assertEqual(self.call("wiki-verify", "shipping", root=root2)["file"], str(wiki2))
        self.assertEqual(self.call("search", "Orchid", root=root2)["wiki"][0]["file"], str(wiki2))
        conn2 = gbrain.connection(root2 / gbrain.STATE)
        foreign = gbrain.native(conn2, "get", "unrelated", "--source-id", "default", "--include-content")
        self.assertEqual(foreign["compiled_truth"], original["compiled_truth"])
        page = gbrain.get_page(conn2, gbrain.Document("paper-beacon"))
        gbrain.native(conn2, "put", page["slug"], "--source-id", "default", "--expected-revision",
                      page["revision"], "--content-origin", "tool_output", "--request-id", str(uuid.uuid4()),
                      "--reason", "Independent writer", stdin="# Independent edit\n\nOther content.")
        with self.assertRaisesRegex(ValueError, "changed externally"):
            self.call("register", "paper-beacon", root=root2)


if __name__ == "__main__":
    unittest.main()
