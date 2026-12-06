"""Independent reproducible reader for the generated Workshop rehearsal ONLY."""
import argparse
import csv
import io
import json
from pathlib import Path
import re
import subprocess
import sys


def read_quote(root, verified=False):
    # The only input from the writer is the restored fixture, never its chat or draft.
    if 'Wiki/Team/handoff.md' not in (root / 'AGENTS.md').read_text(encoding='utf-8'):
        raise ValueError('Missing handoff route')
    if 'gbrain search' not in (root / 'Wiki/Team/handoff.md').read_text(encoding='utf-8'):
        raise ValueError('Missing project discovery step')
    def cli(*args):
        return json.loads(subprocess.check_output([sys.executable, '-m', 'shared_folder',
                          '--root', str(root), *args], cwd=Path(__file__).resolve().parents[1]))
    if verified:
        hits = cli('gbrain', 'search', 'Workshop')['projects']
        matches = [r['project_id'] for r in hits if r.get('status') == 'verified'
                   and r['project_id'] == 'workshop']
    else:
        projects = cli('projects', '--team', '--find', 'Workshop')
        matches = [item['id'] for item in projects['projects'] if item['title'] == 'Workshop']
    if len(matches) != 1:
        raise ValueError('Expected one synthetic project')
    receipt = cli('handoff', matches[0], *([] if verified else ['--files-only']))
    # Read only the two named synthetic sources, not arbitrary paths in a brief.
    pattern = r'^Projects/workshop/Packets/([a-zA-Z0-9_-]+)/(\d{6})/Originals/(letter\.eml|prices\.csv)$'
    sources = re.findall(pattern, receipt['map'], re.MULTILINE)
    if len(sources) != 2 or {s[2] for s in sources} != {'letter.eml', 'prices.csv'} or sources[0][:2] != sources[1][:2]:
        raise ValueError('Missing or inconsistent evidence links')
    packet, revision = sources[0][:2]
    originals = root / 'Projects/workshop/Packets' / packet / revision / 'Originals'
    def original(name):
        path = originals / name
        if path.resolve(strict=True) != path:
            raise ValueError('Unexpected indirect fixture source')
        return path.read_text(encoding='utf-8')
    letter = original('letter.eml')
    match = re.search(r'quote (\d+) kits; order not yet placed', letter)
    if not match:
        raise ValueError('Not a request for a quote')
    price, = csv.DictReader(io.StringIO(original('prices.csv')))
    if price['currency'] != 'USD' or price['item'] != 'sample kit':
        raise ValueError('Unexpected item or currency')
    qty, unit = int(match[1]), int(price['unit_price'])
    return {'revision': revision, 'quantity': qty, 'unit_usd': unit, 'total_usd': qty * unit}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('fixture', type=Path)
    parser.add_argument('--verified', action='store_true')
    args = parser.parse_args()
    print(json.dumps(read_quote(args.fixture.resolve(strict=True), args.verified)))
