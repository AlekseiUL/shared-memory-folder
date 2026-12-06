"""Independent reproducible reader for the generated Workshop rehearsal ONLY."""
import argparse
import csv
import hashlib
import io
import json
from pathlib import Path
import re
import subprocess
import sys


def read_quote(root, verified=True):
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
    def pinned(label):
        values = re.findall(r'^' + label + r': ([a-f0-9]{64})$', receipt['map'], re.MULTILINE)
        if len(values) != 1:
            raise ValueError('Missing or ambiguous digest: ' + label)
        return values[0]

    def checked(path, expected):
        if path.resolve(strict=True) != path:
            raise ValueError('Unexpected indirect fixture source')
        blob = path.read_bytes()
        if hashlib.sha256(blob).hexdigest() != expected:
            raise ValueError('Digest mismatch: ' + path.name)
        return blob.decode('utf-8')

    manifest = json.loads(checked(originals.parent / 'manifest.json', pinned('Manifest SHA256')))
    if (manifest.get('schema'), manifest.get('project'), manifest.get('packet'), manifest.get('revision')) != (1, 'workshop', packet, revision):
        raise ValueError('Wrong manifest identity')
    def original(name):
        return checked(originals / name, manifest['files'][name]['sha256'])
    letter = original('letter.eml')
    match = re.search(r'quote (\d+) kits; order not yet placed', letter)
    if not match:
        raise ValueError('Not a request for a quote')
    price, = csv.DictReader(io.StringIO(original('prices.csv')))
    if price['currency'] != 'USD' or price['item'] != 'sample kit':
        raise ValueError('Unexpected item or currency')
    qty, unit = int(match[1]), int(price['unit_price'])
    result_path = 'TeamResults/workshop/quote-v2.md'
    if result_path not in receipt['map'].splitlines():
        raise ValueError('Missing shared result reference')
    result = checked(root / result_path, pinned('Artifact SHA256'))
    if f'USD {qty * unit}' not in result or 'order unconfirmed' not in result:
        raise ValueError('Result disagrees with evidence')
    return {'revision': revision, 'quantity': qty, 'unit_usd': unit, 'total_usd': qty * unit}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('fixture', type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--verified', dest='verified', action='store_true', default=True)
    mode.add_argument('--files-only', dest='verified', action='store_false', help='Unverified preview/recovery only')
    args = parser.parse_args()
    print(json.dumps(read_quote(args.fixture.resolve(strict=True), args.verified)))
