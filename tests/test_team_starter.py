"""New workspaces contain a route, not another owner's profiles or projects."""
import re
import tempfile
import unittest
from pathlib import Path
from shared_folder.workspace import init_workspace


class TeamStarter(unittest.TestCase):
    def test_fresh_root_and_owner_edits(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / 'memory'
            init_workspace(root)
            guide = (root / 'AGENTS.md').read_text()
            pages = re.findall(r'\((Wiki/Team/[a-z-]+\.md)\)', guide)
            self.assertEqual(set(pages), {'Wiki/Team/roles.md', 'Wiki/Team/decisions.md', 'Wiki/Team/handoff.md',
                                          'Wiki/Team/setup.md', 'Wiki/Team/workflow.md'})
            for page in pages:
                self.assertGreater(len((root / page).read_text()), 100)
            self.assertEqual(list((root / 'Projects').iterdir()), [])
            self.assertEqual(list((root / 'Agents').iterdir()), [])
            roster = root / pages[0]
            roster.write_text('Owner edit')
            self.assertEqual(init_workspace(root)['status'], 'existing')
            self.assertEqual(roster.read_text(), 'Owner edit')

    def test_nonempty_unrelated_destination_is_not_seeded(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            (root / 'keep').write_text('original')
            with self.assertRaises(ValueError):
                init_workspace(root)
            self.assertEqual([p.name for p in root.iterdir()], ['keep'])
