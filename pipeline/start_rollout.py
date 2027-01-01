"""The small steps around a release on GitHub.

  default-notes        writes What's new for a fix that has none of its own
  play-notes <folder>  What's new as Google Play wants it
  begin                publishes the release page, starts the rollout and opens its issue
"""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import advance  # noqa: E402
import appfile as app  # noqa: E402
import rollout  # noqa: E402

ROOT = advance.ROOT
FIX_NOTES = {'en': 'Fixes and small improvements.', 'ar': 'إصلاحات وتحسينات بسيطة.'}


def release():
    return json.loads((ROOT / 'release' / 'release.json').read_text(encoding='utf-8'))


def notes_path(version):
    return ROOT / 'release' / 'notes' / f'{version}.json'


def default_notes(p):
    r = release()
    texts = {**FIX_NOTES, **p.get('default_notes', {})}
    path = notes_path(r['version'])
    if r['type'] == 'fix' and not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        text = json.dumps({lang: texts[lang] for lang in p['languages']}, ensure_ascii=False, indent=2)
        path.write_text(text + '\n', encoding='utf-8', newline='\n')


def play_notes(p, folder):
    r = release()
    advance.notes_folder(Path(folder), r, p, 'play', f"changelogs/{r['build']}.txt")


def issue_text(p, r, notes):
    first = notes[next(iter(p['languages']))]
    where = 'Going to **everyone** at once' if r.get('straight') else 'Now with **testers**'
    lines = [f"Type: **{r['type']}**. {where}. This page is updated by the pipeline.", '',
             f'> {first}', '']
    if r['type'] == 'major' or p.get('approval') == 'always':
        lines += ['Check on a real phone, then add the label `approved`:', '', *(f'- [ ] {c}' for c in p.get('phone_checks', []))]
    elif r.get('straight'):
        lines += ['Nothing to do: it is sent to the stores at the next run of `rollout` (every 6 hours, or press it).']
    else:
        lines += ['Nothing to do: it goes out by itself unless it crashes. Closing this issue keeps it from going to more people.']
    return '\n'.join(lines)


def begin(p):
    r = release()
    tag = f"v{r['version']}+{r['build']}"
    notes = json.loads(notes_path(r['version']).read_text(encoding='utf-8'))
    first = rollout.new_state(r['version'], r['build'], r['type'], straight=r.get('straight', False))
    if r.get('listing'):
        first['listing'] = True
    with tempfile.TemporaryDirectory() as tmp:
        state = Path(tmp) / 'rollout.json'
        state.write_text(json.dumps(first, indent=2), encoding='utf-8')
        advance.gh('release', 'upload', tag, str(state), '--clobber')
    advance.gh('release', 'edit', tag, '--draft=false', '--prerelease', '--notes', '\n\n'.join(notes[lang] for lang in p['languages']))
    for name, colour in (('release', '1D4ED8'), ('approved', '15803D')):
        subprocess.run(['gh', 'label', 'create', name, '--color', colour], capture_output=True)   # may exist
    if advance.issue(tag) is None:
        advance.gh('issue', 'create', '--title', f'Release {tag}', '--label', 'release', '--assignee', p['owner'],
                   '--body', issue_text(p, r, notes))


if __name__ == '__main__':
    command, *rest = sys.argv[1:]
    {'default-notes': default_notes, 'play-notes': play_notes, 'begin': begin}[command](app.load(), *rest)
