from pathlib import Path
from tempfile import TemporaryDirectory
import argparse
import unittest
from shared_folder import cli, navigation, workspace


class NavigationTests(unittest.TestCase):
    def setUp(self):
        box = TemporaryDirectory()
        self.addCleanup(box.cleanup)
        self.root = Path(box.name).resolve() / "Memory"
        workspace.init_workspace(self.root)

    def test_user_file_preserved_and_links_portable(self):
        result = navigation.catalogue(self.root)
        index = Path(result["file"])
        html = index.read_text()
        self.assertIn('href="Wiki"', html)
        self.assertNotIn(str(self.root), html)
        index.write_text("owner notes")
        with self.assertRaises(ValueError):
            navigation.catalogue(self.root)
        self.assertEqual(index.read_text(), "owner notes")

    def test_handoff_reads_only_existing_project_map(self):
        args = argparse.Namespace(root=self.root, project="studio", verified=False)
        with self.assertRaises((ValueError, FileNotFoundError)):
            navigation.handoff(args)
        folder = self.root / "Wiki/Projects/studio"
        folder.mkdir(parents=True)
        source = folder / "brief.md"
        source.write_text("Current team map.")
        default = cli.parser().parse_args(['--root', str(self.root), 'handoff', 'studio'])
        with self.assertRaises((ValueError, FileNotFoundError)):
            default.func(default)
        args = cli.parser().parse_args(['--root', str(self.root), 'handoff', 'studio', '--files-only'])
        receipt = navigation.handoff(args)
        self.assertEqual(receipt["map"], source.read_text())
        self.assertEqual(receipt["source"], str(source))
        self.assertEqual(receipt["state"], "local-original")
