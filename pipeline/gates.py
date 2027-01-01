"""The checks a release must pass before anything is built. Prints every problem at once.

  python pipeline/gates.py                    check
  python pipeline/gates.py --write-privacy    accept today's permissions and packages
"""
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import appfile as app  # noqa: E402
import version  # noqa: E402

NOTES_LIMIT = 500        # Google Play's limit per language, the smallest of the stores
LISTING = {              # file: most characters
    'play': {'title.txt': 30, 'short_description.txt': 80, 'full_description.txt': 4000},
    'apple': {'name.txt': 30, 'subtitle.txt': 30, 'promotional_text.txt': 170, 'keywords.txt': 100, 'description.txt': 4000},
}


def release_file(base, p):
    path = base / 'release' / 'release.json'
    if not path.exists():
        return ['release/release.json is missing (made by version.py cut)']
    data = json.loads(path.read_text(encoding='utf-8'))
    parts, build = version.read(base, p)
    out = []
    if (data.get('version'), data.get('build')) != ('.'.join(map(str, parts)), build):
        out.append('release/release.json is not for the version in pubspec.yaml')
    if data.get('type') not in version.TYPES:
        out.append(f"unknown release type {data.get('type')}")
    if data.get('listing'):
        out += listing(base) + no_video_link(base)
    return out


def notes(base, p):
    parts, _ = version.read(base, p)
    name = '.'.join(map(str, parts))
    path = base / 'release' / 'notes' / f'{name}.json'
    if not path.exists():
        return [f"release/notes/{name}.json is missing (What's new, in {' and '.join(p['languages'])})"]
    data = json.loads(path.read_text(encoding='utf-8'))
    out = []
    for lang in p['languages']:
        text = (data.get(lang) or '').strip()
        if not text:
            out.append(f"What's new is empty in {lang}")
        elif 'DRAFT' in text:
            out.append(f"What's new is still a draft in {lang}")
        elif len(text) > NOTES_LIMIT:
            out.append(f"What's new in {lang} has {len(text)} characters, the limit is {NOTES_LIMIT}")
        elif lang == 'ar' and not re.search('[\u0600-\u06ff]', text):
            out.append("What's new in ar has no Arabic")
    return out


def listing(base):
    """Store text that is too long is refused by the stores after an hour of building. Say it now."""
    out = []
    for store, limits in LISTING.items():
        for file, most in limits.items():
            for path in (base / 'release' / 'listing' / store).glob(f'*/{file}'):
                size = len(path.read_text(encoding='utf-8').strip())
                if not 0 < size <= most:
                    out.append(f'{path.relative_to(base).as_posix()} has {size} characters, the limit is {most}')
    if not (base / 'release' / 'listing').is_dir():
        out.append('release/listing is missing')
    return out


def no_video_link(base):
    """Google Play shows a video only from YouTube, as a link in video.txt."""
    return [f'{f.relative_to(base).as_posix()} is not a YouTube link' for f in (base / 'release/listing/play').glob('*/video.txt')
            if not re.match(r'https://(www\.youtube\.com/watch\?v=|youtu\.be/)[\w-]{11}$', f.read_text(encoding='utf-8').strip())]


def collected(base, p):
    """What decides the stores' privacy answers: permissions and packages."""
    home = app.app_dir(base, p)
    out = {'packages': [], 'android': [], 'ios': [], 'windows': []}
    pub = (home / 'pubspec.yaml').read_text(encoding='utf-8')
    block = re.search(r'(?ms)^dependencies:\s*$(.*?)^\S', pub).group(1)
    out['packages'] = sorted(re.findall(r'(?m)^  ([a-z_0-9]+):', block))
    if p.get('android'):
        manifest = re.sub(r'(?s)<!--.*?-->', '',
                          (home / 'android/app/src/main/AndroidManifest.xml').read_text(encoding='utf-8'))
        out['android'] = sorted(re.search(r'name="([^"]+)"', tag).group(1).split('.')[-1]
                                for tag in re.findall(r'<uses-permission\b[^>]*>', manifest) if 'tools:node="remove"' not in tag)
    if p.get('ios'):
        out['ios'] = sorted(set(re.findall(r'<key>(NS\w+UsageDescription)</key>',
                                           (home / 'ios/Runner/Info.plist').read_text(encoding='utf-8'))))
    msix = re.search(r"(?m)^\s*capabilities:\s*'([^']+)'", pub)
    if p.get('windows') and msix:
        out['windows'] = sorted(c.strip() for c in msix.group(1).split(','))
    return out


def privacy(base, p):
    path = base / 'release' / 'privacy.json'
    known = json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}
    return [f'new {kind} entry {new}: check the store privacy answers, then add it to release/privacy.json'
            for kind, items in collected(base, p).items() for new in sorted(set(items) - set(known.get(kind, [])))]


def check(base, p):
    return ([f'version differs in {f}' for f in version.mismatches(base, p)]
            + release_file(base, p) + notes(base, p) + privacy(base, p))


def main():
    sys.stdout.reconfigure(encoding='utf-8')
    base = app.root()
    p = app.load(base)
    if sys.argv[1:] == ['--write-privacy']:
        (base / 'release' / 'privacy.json').write_text(
            json.dumps(collected(base, p), indent=1) + '\n', encoding='utf-8', newline='\n')
        return 0
    found = check(base, p)
    print(*(found or ['Release checks passed']), sep='\n')
    return 1 if found else 0


if __name__ == '__main__':
    sys.exit(main())
