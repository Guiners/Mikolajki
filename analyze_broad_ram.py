"""Inspect project-specific hits without printing unrelated RAM contents."""
import base64
import collections
import json
from pathlib import Path
import quopri
import re
import struct

folder = Path('tmp/ram_recovery')
data = json.loads((folder / 'broad_hits.json').read_text(encoding='utf-8'))
users = json.loads(Path('losowanie.json').read_text(encoding='utf-8-sig'))
targets = re.compile(r'u.{0,35}?ytkownika:\s*(' + '|'.join(map(re.escape, users)) + r')\.')
report = []
categories = collections.Counter()
objects = []

with Path(data['image']).open('rb') as ram:
    for kind in ('phrase_prefix_ascii', 'phrase_prefix_utf16', 'body_base64_short'):
        for offset in data['hits'][kind]:
            ram.seek(offset)
            raw = ram.read(4096)
            if kind == 'phrase_prefix_utf16':
                value = raw.decode('utf-16-le', errors='replace')
            elif kind == 'body_base64_short':
                chunk = re.match(rb'[A-Za-z0-9+/=\r\n]+', raw)
                try:
                    value = base64.b64decode(chunk.group()).decode('utf-8', errors='replace') if chunk else ''
                except ValueError:
                    value = ''
            else:
                value = quopri.decodestring(raw).decode('utf-8', errors='replace')
            value = re.sub(r'\\+u([0-9a-fA-F]{4})', lambda m: chr(int(m[1], 16)), value)
            value = value.replace('\\r', ' ').replace('\\n', ' ')
            match = targets.search(value[:220])
            if match:
                report.append({'offset': offset, 'kind': kind, 'target': match[1]})
                categories['concrete_target'] += 1
            elif '{' in value[:130] or ' X' in value[:130] or 'Example' in value[:130]:
                categories['template'] += 1
            else:
                categories['other'] += 1
                report.append({'offset': offset, 'kind': kind, 'unclassified': True,
                               'has_target_phrase': 'użytkownika:' in value[:110]})

    for i, email in enumerate(users.values()):
        for offset in data['hits'][f'email_{i}']:
            ram.seek(max(0, offset - 96))
            raw = ram.read(96 + len(email) + 1)
            for header in (40, 48, 56, 64, 72, 80):
                start = 96 - header
                for length_pos in (16, 24, 32):
                    if start + length_pos + 20 > 96:
                        continue
                    length = struct.unpack_from('<q', raw, start + length_pos)[0]
                    state = struct.unpack_from('<I', raw, start + length_pos + 16)[0]
                    if length == len(email) and state & 0x7c == 0x64 and raw[-1:] == b'\0':
                        objects.append({'offset': offset, 'participant': list(users)[i], 'header': header,
                                        'length_pos': length_pos, 'state': state})

(folder / 'broad_analysis.json').write_text(json.dumps({'categories': categories, 'candidates': report,
    'python_string_candidates': objects}, ensure_ascii=False, indent=2), encoding='utf-8')
print(json.dumps({'categories': categories, 'targets': dict(collections.Counter(r['target'] for r in report if 'target' in r)),
    'python_string_candidates': objects}, ensure_ascii=True))
