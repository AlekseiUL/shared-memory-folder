import concurrent.futures
import contextlib
import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import warnings
import zipfile

from shared_folder import cli, extraction, projects


class ProjectFlow(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.work = Path(self.tmp.name).resolve()
        self.root = self.work / "Memory shelf"
        self.cli("init")
        self.cli("create-project", "--title", "North Studio", "--id", "studio")
        self.packet = self.work / "Partner packet"
        self.packet.mkdir()

    def cli(self, *args, fail=False):
        run = subprocess.run([sys.executable, "-B", "-m", "shared_folder", "--root", str(self.root), *map(str, args)],
                             capture_output=True, text=True)
        if fail:
            self.assertNotEqual(run.returncode, 0, run.stdout)
            return run.stderr
        self.assertEqual(run.returncode, 0, run.stderr)
        return json.loads(run.stdout)

    def accept(self, **kwargs):
        return self.cli("intake", "--project", "studio", "--from", self.packet, **kwargs)

    def test_two_revisions_repeat_review_delete_and_corruption(self):
        (self.packet / "empty").mkdir()
        (self.packet / "brief.md").write_text("Prepare the sample.\n")
        (self.packet / "quote.csv").write_text("units,price\n10,4\n")
        (self.packet / "pattern.bin").write_bytes(bytes(range(16)))
        (self.packet / ".env").write_text("synthetic fixture")
        (self.packet / "link").symlink_to(self.packet / "brief.md")
        first = self.accept()
        self.assertEqual((first["revision"], first["files"], first["skipped"], first["needs_review"]),
                         ("000001", 3, 2, 1))
        manifest = json.loads(Path(first["manifest"]).read_text())
        self.assertTrue((Path(first["path"]) / "Originals" / "empty").is_dir())
        self.assertIn("North Studio", (self.root / "Projects" / "index.html").read_text())
        self.assertIn("Partner%20packet", (self.root / "Projects" / "studio" / "index.html").read_text())
        self.assertIn("Originals/brief.md", Path(first["navigator"]).read_text())
        self.assertEqual(manifest["files"]["pattern.bin"]["status"], "needs_review")
        orig = Path(first["path"]) / "Originals" / "quote.csv"
        self.assertEqual(orig.read_bytes(), (self.packet / "quote.csv").read_bytes())
        self.assertEqual(manifest["files"]["quote.csv"]["sha256"], hashlib.sha256(orig.read_bytes()).hexdigest())
        self.assertEqual(self.accept()["status"], "existing")
        (self.packet / "brief.md").write_text("Sample approved. Prepare quote.\n")
        (self.packet / "next.md").write_text("Confirm delivery")
        (self.packet / "quote.csv").unlink()
        second = self.accept()
        self.assertEqual(second["revision"], "000002")
        self.assertEqual(second["changes"], {"added": ["next.md"], "changed": ["brief.md"], "removed": ["quote.csv"]})
        self.assertTrue(orig.exists())
        latest = Path(second["path"]) / "Originals" / "brief.md"
        latest.write_text("tampered")
        self.assertIn("differs from manifest", self.accept(fail=True))

    def test_independent_verification_reports_new_material_before_cleanup(self):
        (self.packet / "one.md").write_text("one")
        (self.packet / ".sample").write_text("skipped")
        self.accept()
        verf = ["verify-packet", "--project", "studio", "--packet", self.packet.name, "--from", self.packet]
        before = self.cli(*verf)
        self.assertTrue(before["current_matches_manifest"])
        self.assertIn(".sample", before["current_skips"])
        (self.packet / "two.md").write_text("two")
        self.assertIn("differs", self.cli(*verf, fail=True))
        self.accept()
        self.assertTrue(self.cli(*verf)["current_matches_manifest"])

    def test_team_approval_cas_and_separate_delivery(self):
        self.assertEqual(self.cli("projects", "--team")["projects"], [])
        self.assertEqual(self.cli("projects", "--find", "studio")["projects"][0]["title"], "North Studio")
        d = self.work / "draft.md"
        d.write_text("# Shared trial\nFirst agreement")
        cmd = ["project-map", "--project", "studio", "--team", "--from", d]
        self.cli(*cmd, "--expect", "absent", fail=True)
        result = self.cli(*cmd, "--approve-team", "--expect", "absent")
        self.assertEqual(Path(result["path"]), self.root / "Wiki" / "Projects" / "studio" / "brief.md")
        self.assertEqual(self.cli(*cmd, "--approve-team", "--expect", "absent")["status"], "existing")
        self.assertEqual(self.cli("projects", "--team")["projects"][0]["title"], "Shared trial")
        d.write_text("# Shared trial\nUpdated agreement")
        self.cli(*cmd, "--approve-team", "--expect", "absent", fail=True)
        new = self.cli(*cmd, "--approve-team", "--expect", result["sha256"])
        d.write_bytes(b"M\x00a\x00p\x00")
        self.cli(*cmd, "--approve-team", "--expect", new["sha256"], fail=True)
        self.assertEqual(self.cli("project-map", "--project", "studio", "--team")["sha256"], new["sha256"])
        d.write_text("First result")
        deliver = ["artifact", "--project", "studio", "--team", "--approve-team", "--from", d, "--name", "Result.md"]
        path = Path(self.cli(*deliver)["path"])
        self.assertEqual(path.relative_to(self.root).as_posix(), "TeamResults/studio/Result.md")
        self.assertEqual(self.cli(*deliver)["status"], "existing")
        d.write_text("A conflicting result")
        self.cli(*deliver, fail=True)
        self.assertEqual(path.read_text(), "First result")
        self.assertEqual(self.cli("create-project", "--title", "North Studio")["id"], "studio")

    def test_concurrent_publish_and_retries(self):
        (self.packet / "notes.md").write_text("Synthetic trial")
        with concurrent.futures.ThreadPoolExecutor(5) as ex:
            outcomes = list(ex.map(lambda _: self.accept(), range(5)))
        self.assertCountEqual([o["status"] for o in outcomes], ["accepted"] + ["existing"] * 4)
        self.assertEqual({o["revision"] for o in outcomes}, {"000001"})
        def create(n):
            draft = self.work / f"draft-{n}"
            draft.write_text(f"# Version {n}\n")
            return subprocess.run([sys.executable, "-B", "-m", "shared_folder", "--root", str(self.root),
                                   "project-map", "--project", "studio", "--from", str(draft), "--expect", "absent"],
                                  capture_output=True).returncode
        with concurrent.futures.ThreadPoolExecutor(5) as ex:
            codes = list(ex.map(create, range(5)))
        self.assertEqual(codes.count(0), 1)

    def test_docx_xlsx_and_plain_email(self):
        docx = self.packet / "sample.docx"
        with zipfile.ZipFile(docx, "w") as z:
            z.writestr("word/document.xml", '<w:document xmlns:w="urn:w"><w:p><w:t>hello</w:t></w:p></w:document>')
        self.assertIn("hello", extraction.extract(docx)[2])
        xlsx = self.packet / "values.xlsx"
        with zipfile.ZipFile(xlsx, "w") as z:
            z.writestr("xl/worksheets/sheet1.xml", '<worksheet><row><c r="B2"><v>42</v></c></row></worksheet>')
        self.assertIn("B2=42", extraction.extract(xlsx)[2])
        msg = self.packet / "reply.eml"
        msg.write_text("Subject: Trial\n\nQuote requested")
        self.assertIn("Quote requested", extraction.extract(msg)[2])
        (self.packet / "wrong.docx").write_bytes(b"broken")
        self.assertEqual(self.accept()["needs_review"], 1)

    def test_office_archives_and_plain_zip_preserve_each_original(self):
        fixtures = {
            "documents.zip": [("folder/brief.md", "A synthetic document")],
            "catalog.xlsx": [("xl/sharedStrings.xml", '<sst><si><t>Price</t></si></sst>'),
                             ("xl/worksheets/sheet1.xml", '<worksheet><row><c r="A1" t="s"><v>0</v></c>'
                              '<c r="B2"><v>87</v></c></row></worksheet>')],
            "letter.docx": [("word/document.xml", "<document><p><t>Confirmed quote</t></p></document>")],
            "duplicate.docx": [("word/document.xml", "<document/>"), ("word/document.xml", "<document/>")],
            "large.xlsx": [("xl/worksheets/sheet1.xml", " " * (extraction.MAX_XML + 1))],
            "invalid.xml.docx": [("word/document.xml", "<document>")],
            "declared.docx": [("word/document.xml", '<!DOCTYPE document><document/>'.encode("utf-16"))],
        }
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)
            for filename, members in fixtures.items():
                with zipfile.ZipFile(self.packet / filename, "w", compression=zipfile.ZIP_DEFLATED) as z:
                    for member, data in members:
                        z.writestr(member, data)
        (self.packet / "broken.docx").write_bytes(b"PK empty truncated package")
        receipt = self.accept()
        manifest = json.loads(Path(receipt["manifest"]).read_text())
        self.assertEqual((receipt["files"], receipt["needs_review"], receipt["skipped"]), (8, 6, 0))
        for name, row in manifest["files"].items():
            copy = Path(receipt["path"]) / "Originals" / name
            self.assertEqual(row["sha256"], hashlib.sha256((self.packet / name).read_bytes()).hexdigest())
            self.assertEqual(copy.read_bytes(), (self.packet / name).read_bytes())
        sheet = manifest["files"]["catalog.xlsx"]
        self.assertIn("B2=87", (Path(receipt["path"]) / "Text" / sheet["text"]).read_text())
        self.assertEqual(self.accept()["status"], "existing")
        checked = self.cli("verify-packet", "--project", "studio", "--packet", self.packet.name, "--from", self.packet)
        self.assertTrue(checked["current_matches_manifest"])

    def test_source_change_aborts_incomplete_revision(self):
        original = self.packet / "notes.md"
        original.write_text("First")
        first = self.accept()
        original.write_text("Second")
        implementation = projects.extract

        def change_source(path):
            original.write_text("Written during intake")
            return implementation(path)

        with patch.object(projects, "extract", side_effect=change_source):
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                code = cli.main(["--root", str(self.root), "intake", "--project", "studio",
                                 "--from", str(self.packet)])
        self.assertNotEqual(code, 0)
        previous = Path(first["path"])
        self.assertEqual((previous / "Originals" / "notes.md").read_text(), "First")
        self.assertFalse((previous.parent / "000002").exists())
        final = self.accept()
        self.assertEqual((Path(final["path"]) / "Originals" / "notes.md").read_text(), "Written during intake")

    @unittest.skipUnless(sys.platform == "darwin", "Finder aliases are specific to macOS")
    def test_finder_alias_and_resource_fork_are_reported_skips(self):
        candidate = self.packet / "old location"
        candidate.write_text("Synthetic Finder metadata")
        fields = bytearray(32)
        fields[8] = 0x80
        try:
            subprocess.run(["/usr/bin/xattr", "-wx", "com.apple.FinderInfo", fields.hex(), str(candidate)],
                           check=True, capture_output=True)
        except (OSError, subprocess.SubprocessError) as exc:
            self.skipTest(str(exc))
        forked = self.packet / "two forks"
        forked.write_text("Ordinary data fork")
        try:
            (forked / "..namedfork" / "rsrc").write_bytes(b"Synthetic resource fork")
        except OSError as exc:
            self.skipTest(str(exc))
        manifest = json.loads(Path(self.accept()["manifest"]).read_text())
        self.assertEqual(manifest["skipped"]["two forks"], "resource fork needs a native archive")
        self.assertEqual(manifest["skipped"]["old location"], "Finder alias")
        self.assertEqual(manifest["files"], {})

    def test_unsafe_destination_or_recursive_intake_refused(self):
        base = self.root / "Projects" / "studio"
        (base / "Packets").symlink_to(self.packet)
        self.accept(fail=True)
        self.assertFalse(list(self.packet.iterdir()))
        self.cli("intake", "--project", "studio", "--from", self.root.parent, fail=True)


if __name__ == "__main__":
    unittest.main()
