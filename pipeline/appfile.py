"""Reads an app's profile, release/app.json. README.md explains every field.

  python pipeline/appfile.py outputs          the profile as GitHub job outputs
  python pipeline/appfile.py command <when> <n>  what the app's n-th step of that moment runs
  python pipeline/appfile.py run <when>       runs them here, one after the other
"""
import json
import os
import subprocess
import sys
from pathlib import Path

WHEN = ('before-build', 'after-build', 'before-users', 'after-release')
STORES = ('android', 'ios', 'windows')
KNOWN = {'name', 'app_dir', 'owner', 'flutter', 'approval', 'phone_checks', 'languages', 'default_notes', 'version_files',
         'private_files', 'config', 'android', 'ios', 'windows', 'sentry', 'waits', 'steps'}
STEP = {'name', 'when', 'run', 'runner', 'flutter', 'node', 'required', 'minutes'}


def root():
    return Path(os.environ.get('APP_ROOT') or os.getcwd()).resolve()


def problems(p):
    out = [f'release/app.json: unknown field {k}' for k in sorted(set(p) - KNOWN)]
    out += [f'release/app.json: {k} is missing' for k in ('name', 'owner', 'languages') if not p.get(k)]
    if not any(p.get(s) for s in STORES):
        out.append('release/app.json: no store (android, ios or windows)')
    for store, key in (('android', 'package'), ('ios', 'bundle'), ('windows', 'store_id')):
        if p.get(store) is not None and not p[store].get(key):
            out.append(f'release/app.json: {store}.{key} is missing')
    if p.get('approval', 'major') not in ('major', 'always'):
        out.append('release/app.json: approval is major or always')
    for i, s in enumerate(p.get('steps', [])):
        label = s.get('name') or f'number {i + 1}'
        out += [f'step {label}: unknown field {k}' for k in sorted(set(s) - STEP)]
        if s.get('when') not in WHEN:
            out.append(f"step {label}: when is one of {', '.join(WHEN)}")
        if not s.get('name') or not s.get('run'):
            out.append(f'step {label}: needs name and run')
    return out


def load(base=None):
    p = json.loads(((base or root()) / 'release' / 'app.json').read_text(encoding='utf-8'))
    bad = problems(p)
    if bad:
        raise ValueError('\n'.join(bad))
    return p


def app_dir(base, p):
    return base / p.get('app_dir', '.')


def steps(p, when):
    return [{'name': s['name'], 'run': s['run'], 'runner': s.get('runner', 'ubuntu-24.04'), 'flutter': s.get('flutter', False),
             'node': str(s.get('node', '')), 'required': s.get('required', True), 'minutes': s.get('minutes', 30)}
            for s in p.get('steps', []) if s['when'] == when]


def run(p, when, base):
    """False when a required step failed."""
    fine = True
    for s in steps(p, when):
        print(f"::group::{s['name']}", flush=True)
        code = subprocess.run(['bash', '-euo', 'pipefail', '-c', s['run']], cwd=base).returncode
        print('::endgroup::', flush=True)
        if code:
            print(f"::{'error' if s['required'] else 'warning'}::{s['name']} did not pass")
            fine = fine and not s['required']
    return fine


def outputs(p):
    a = p.get('android') or {}
    before = steps(p, 'before-build')
    return {
        'app_dir': p.get('app_dir', '.'), 'flutter': p.get('flutter', ''), 'config': p.get('config', ''),
        'android': str(bool(p.get('android'))).lower(), 'ios': str(bool(p.get('ios'))).lower(),
        'windows': str(bool(p.get('windows'))).lower(), 'package': a.get('package', ''), 'flavor': a.get('flavor', ''),
        # Plain lists, never objects: GitHub hides '{' as soon as a saved key has it alone on a line, and then drops the output.
        'before': json.dumps(list(range(len(before)))), 'after': json.dumps(list(range(len(steps(p, 'after-build'))))),
        **{f'before_{k}': json.dumps([s[k] for s in before]) for k in ('name', 'runner', 'flutter', 'node', 'required', 'minutes')},
    }


def main():
    sys.stdout.reconfigure(encoding='utf-8')
    command, *rest = sys.argv[1:]
    p = load()
    if command == 'outputs':
        for k, v in outputs(p).items():
            print(f'{k}={v}')
    elif command == 'command':
        print(steps(p, rest[0])[int(rest[1])]['run'])
    elif command == 'run':
        return 0 if run(p, rest[0], root()) else 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
