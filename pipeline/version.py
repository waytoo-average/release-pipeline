"""Cuts a release: one number, written everywhere it is needed.

  python pipeline/version.py show
  python pipeline/version.py cut fix|update|major

fix    5.0.1 -> 5.0.2   bugs only
update 5.0.2 -> 5.1.0   new or changed screens
major  5.1.0 -> 6.0.0   new role or a change of how the app is used
"""
import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import appfile as app  # noqa: E402

TYPES = ('fix', 'update', 'major')
PUBSPEC = r'(?m)^(version:\s*)(\d+)\.(\d+)\.(\d+)\+(\d+)[ \t]*(?=\r?$)'


def pubspec(base, p):
    return app.app_dir(base, p) / 'pubspec.yaml'


def read(base, p):
    m = re.search(PUBSPEC, pubspec(base, p).read_text(encoding='utf-8'))
    if not m:
        raise ValueError("pubspec.yaml has no 'version: x.y.z+N' line")
    return tuple(int(m.group(i)) for i in (2, 3, 4)), int(m.group(5))


def bump(name, kind):
    a, b, c = name
    return {'fix': (a, b, c + 1), 'update': (a, b + 1, 0), 'major': (a + 1, 0, 0)}[kind]


def others(base, p, text, build):
    """(path, pattern, value) of the app's other files with a version. The pattern's first group is kept."""
    return [(base / f['file'], f['pattern'], f.get('value', '{version}').format(version=text, build=build))
            for f in p.get('version_files', [])]


def write(base, p, name, build):
    text = '.'.join(map(str, name))

    def put(path, pattern, value):
        raw = path.read_bytes().decode('utf-8')
        new, n = re.subn(pattern, lambda m: m.group(1) + value, raw)
        if n != 1:
            raise ValueError(f'{path.name}: expected one version, found {n}')
        path.write_bytes(new.encode('utf-8'))

    put(pubspec(base, p), PUBSPEC, f'{text}+{build}')
    for path, pattern, value in others(base, p, text, build):
        put(path, pattern, value)
    return text


def mismatches(base, p):
    """Files whose version differs from pubspec.yaml."""
    name, build = read(base, p)
    out = []
    for path, pattern, value in others(base, p, '.'.join(map(str, name)), build):
        m = re.search(pattern, path.read_bytes().decode('utf-8'))
        if not m or m.group(0) != m.group(1) + value:
            out.append(path.relative_to(base).as_posix())
    return out


def cut(base, p, kind, exact=None, straight=False, listing=False):
    if straight and (kind == 'major' or p.get('approval') == 'always'):
        raise ValueError('this release always goes to testers first')
    old, build = read(base, p)
    name = tuple(int(x) for x in exact.split('.')) if exact else bump(old, kind)
    # The same version again, with the next build number: after a release that stopped before the stores.
    if len(name) != 3 or name < old:
        raise ValueError(f'{exact} is below {old} or is not x.y.z')
    text = write(base, p, name, build + 1)
    release = {'version': text, 'build': build + 1, 'type': kind,
               **({'straight': True} if straight else {}), **({'listing': True} if listing else {})}
    (base / 'release' / 'release.json').write_text(json.dumps(release, indent=2) + '\n', encoding='utf-8', newline='\n')
    return text, build + 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('action', choices=('show', 'cut'))
    ap.add_argument('kind', nargs='?', choices=TYPES)
    ap.add_argument('--exact', help='use this version instead of the next one; the current one again gives it a new build number')
    ap.add_argument('--straight', action='store_true', help='to everyone at once: no testers, no 10%% and 50%%')
    ap.add_argument('--listing', action='store_true', help='also send the store text and pictures in release/listing')
    args = ap.parse_args()
    base = app.root()
    p = app.load(base)
    if args.action == 'cut':
        if not args.kind:
            ap.error('cut needs fix, update or major')
        name, build = cut(base, p, args.kind, args.exact, args.straight, args.listing)
    else:
        parts, build = read(base, p)
        name = '.'.join(map(str, parts))
    print(f'v{name}+{build}')


if __name__ == '__main__':
    sys.exit(main())
