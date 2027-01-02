"""Runs every few hours on GitHub: looks at the release in progress and moves, stops or leaves it.

The state is rollout.json on the GitHub release. The rules are in rollout.py.

  python pipeline/advance.py            do it
  python pipeline/advance.py --dry-run  only say what it would do
  python pipeline/advance.py --now android   the owner sends this store to everyone; the others wait for the label
"""
import argparse
import json
import os
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import appfile as app  # noqa: E402
import rollout  # noqa: E402

PIPELINE = Path(__file__).resolve().parents[1]
ROOT = app.root()
NEEDS = {
    'android': ('PLAY_SERVICE_ACCOUNT_JSON',),
    'windows': ('MS_TENANT_ID', 'MS_SELLER_ID', 'MS_CLIENT_ID', 'MS_CLIENT_SECRET'),
    'ios': ('ASC_KEY_ID', 'ASC_ISSUER_ID', 'ASC_KEY_P8'),
}


def configured(env, p):
    return [store for store, names in NEEDS.items() if p.get(store) and all(env.get(n) for n in names)]


def run(*cmd, cwd=ROOT, env=None):
    print('>', ' '.join(map(str, cmd)), flush=True)
    return subprocess.run([str(c) for c in cmd], cwd=cwd, check=True, text=True, env={**os.environ, **(env or {})})


def gh(*args):
    return subprocess.run(['gh', *args], check=True, text=True, capture_output=True, encoding='utf-8').stdout


def current(folder):
    """(tag, state) of the newest release that has a rollout, or None."""
    for r in json.loads(gh('release', 'list', '--limit', '10', '--json', 'tagName,isDraft')):
        if r['isDraft'] or not r['tagName'].startswith('v'):
            continue
        assets = json.loads(gh('release', 'view', r['tagName'], '--json', 'assets'))['assets']
        if any(a['name'] == 'rollout.json' for a in assets):
            gh('release', 'download', r['tagName'], '-p', 'rollout.json', '-D', str(folder), '--clobber')
            return r['tagName'], json.loads((folder / 'rollout.json').read_text(encoding='utf-8'))
    return None


def crashes(state, env, p):
    """Sessions of this version since it was uploaded, or None when Sentry cannot be asked."""
    s = p.get('sentry')
    if not s or not env.get('SENTRY_AUTH_TOKEN'):
        return None
    # Sentry has no wildcards here, so it lists every release and ours are picked out below: the iPhone and the
    # Android build of one version have different build numbers.
    query = urllib.parse.urlencode([
        ('field', 'sum(session)'), ('groupBy', 'release'), ('groupBy', 'session.status'), ('statsPeriod', '14d'),
        ('project', '-1'), ('includeSeries', '0'), ('query', f"environment:{s.get('environment', 'production')}")])
    req = urllib.request.Request(f"https://{s['host']}/api/0/organizations/{s['org']}/sessions/?{query}",
                                 headers={'Authorization': f"Bearer {env['SENTRY_AUTH_TOKEN']}"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            groups = json.load(r)['groups']
    except Exception as e:                       # no data is handled as "do not move"
        why = e.read().decode('utf-8', 'replace')[:300] if isinstance(e, urllib.error.HTTPError) else e
        print(f'Sentry: {getattr(e, "code", type(e).__name__)} {why}')
        return None
    return count_sessions(groups, s.get('release', '{version}').format(version=state['version']))


def count_sessions(groups, version):
    ours = [g for g in groups if (g['by']['release'] or '').startswith(version + '+')]
    return {'sessions': sum(g['totals']['sum(session)'] for g in ours),
            'crashed': sum(g['totals']['sum(session)'] for g in ours if g['by']['session.status'] == 'crashed')}


def issue(tag):
    found = json.loads(gh('issue', 'list', '--state', 'all', '--search', f'"Release {tag}" in:title',
                          '--json', 'number,title'))
    return next((i['number'] for i in found if i['title'] == f'Release {tag}'), None)


def approved(number, owner):
    if not number:
        return False
    events = json.loads(gh('api', f'repos/{{owner}}/{{repo}}/issues/{number}/events?per_page=100'))
    last = [e for e in events if e['event'] in ('labeled', 'unlabeled') and e['label']['name'] == 'approved']
    return bool(last) and last[-1]['event'] == 'labeled' and last[-1]['actor']['login'] == owner


def notes_folder(folder, state, p, store, name):
    """What's new as fastlane expects it."""
    text = json.loads((ROOT / 'release' / 'notes' / f"{state['version']}.json").read_text(encoding='utf-8'))
    for lang, codes in p['languages'].items():
        f = folder / codes[store] / name
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text[lang], encoding='utf-8')
    return folder


def fastlane(platform, lane, *args):
    run('bundle', 'exec', 'fastlane', platform, lane, *args, cwd=PIPELINE, env={'APP_ROOT': str(ROOT)})


def android(state, before, env, folder, p):
    if state.get('listing') and not before and state['step'] != 'halted':
        fastlane('android', 'listing')
    share = {'10': '0.1', '50': '0.5'}.get(before, '0.1')
    fastlane('android', 'rollout', f"step:{state['step']}", f"code:{state['build']}", f'at:{share}')


def ios(state, before, env, folder, p):
    if state['step'] == 'halted':
        if before:
            fastlane('ios', 'pause', f"version:{state['version']}")
    elif not before:                             # Apple then runs its own 7-day schedule, unless it goes straight to 100
        notes = notes_folder(folder / 'ios', state, p, 'apple', 'release_notes.txt')
        fastlane('ios', 'submit', f"version:{state['version']}", f'notes:{notes}',
                 f"phased:{str(state['step'] != '100').lower()}", f"listing:{str(bool(state.get('listing'))).lower()}")


def windows(state, before, env, folder, p):
    step, store_id = state['step'], p['windows']['store_id']
    if step == 'halted':
        if before:
            run('msstore', 'submission', 'rollout', 'halt', store_id)
    elif before:
        run('msstore', 'submission', 'rollout', *(('finalize', store_id) if step == '100' else ('update', store_id, step)))
    else:
        package = folder / 'msix'
        gh('release', 'download', f"v{state['version']}+{state['build']}", '-p', '*.msix', '-D', str(package), '--clobber')
        run('msstore', 'publish', ROOT, '-i', package, '-id', store_id,
            *(() if step == '100' else ('-prp', step)), '-rp', '-ut', '3600')


STORES = {'android': android, 'windows': windows, 'ios': ios}


def push_stores(state, env, folder, p):
    """Brings each store to the current step. One store failing never holds back the others."""
    failed = []
    for store in rollout.lagging(state, configured(env, p)):
        try:
            STORES[store](state, state['stores'].get(store), env, folder, p)
            state['stores'][store] = state['step']
        except subprocess.CalledProcessError:
            failed.append(store)
    return failed


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--dry-run', action='store_true')
    ap.add_argument('--crashes', action='store_true', help='only try the Sentry token')
    ap.add_argument('--now', default='', help='send this store to everyone, hold the others')
    args = ap.parse_args()
    p = app.load()
    if args.crashes:
        version = json.loads((ROOT / 'release' / 'release.json').read_text())['version'] if (ROOT / 'release' / 'release.json').exists() else '0'
        seen = crashes({'version': version}, os.environ, p)
        print(f'Sentry token works, {version}: {seen}' if seen is not None else '::error::Sentry did not answer')
        return 0 if seen is not None else 1
    owner = p['owner']
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        found = current(folder)
        if not found:
            print('No release is in progress')
            return 0
        tag, state = found
        number = issue(tag)
        before = json.dumps(state, sort_keys=True)
        health, yes = crashes(state, os.environ, p), approved(number, owner)
        if args.now:
            no = (f'only {owner} can do this' if os.environ.get('GITHUB_ACTOR') != owner else
                  rollout.one_store_now(state, args.now, configured(os.environ, p), health))
            if no:
                print(f'::error::{no}')
                return 1
            action, step, why = 'advance', '100', f'{owner} chose: {args.now} to everyone now'
        elif state.get('held') and yes:
            action, step, why = 'release', state['step'], f"approved: {', '.join(state.pop('held'))}"
        else:
            action, step, why = rollout.decide(state, health, datetime.now(timezone.utc), yes,
                                               p.get('approval', 'major'), p.get('waits'))
        print(f'{tag}: {action} -> {step} ({why})')
        if args.dry_run:
            return 0
        if (args.now or action == 'release' or (action == 'advance' and state['step'] == 'beta')) \
                and not app.run(p, 'before-users', ROOT):
            why = "one of the app's own steps did not pass, see the run"
            if args.now or action == 'release':    # nothing is saved, so it can be asked again
                print(f'::error::{why}')
                return 1
            action, step = 'alert', 'beta'
        if action in ('advance', 'halt'):
            state.update(step=step, since=datetime.now(timezone.utc).isoformat())
        failed = push_stores(state, os.environ, folder, p)
        say = []
        if action in ('advance', 'halt'):
            say.append({'halt': f'**Stopped.** {why}. Phones that already updated keep this version; send a fix.',
                        'advance': f'Now at **{step}%** of users ({why}).'}[action])
            if state.get('held'):
                say.append(f"@{owner} still waiting: {', '.join(state['held'])}. Add the label `approved` here to send it.")
        elif action == 'release':
            say.append(f'Sent ({why}).')
        elif action in ('ask', 'alert') and state.get('told') != action + step:
            state['told'] = action + step
            say.append({'ask': f'@{owner} the test version is ready. Check it on real phones (list above), '
                               'then add the label `approved` here to release it.',
                        'alert': f'@{owner} the release is on hold: {why}.'}[action])
        if failed and state.get('failed') != failed:
            say.append(f"@{owner} not done yet: {', '.join(failed)}. It is tried again every 6 hours "
                       '(normal while a store is still reviewing).')
        state['failed'] = failed
        if json.dumps(state, sort_keys=True) != before:
            (folder / 'rollout.json').write_text(json.dumps(state, indent=2), encoding='utf-8')
            gh('release', 'upload', tag, str(folder / 'rollout.json'), '--clobber')
        if say and number:
            gh('issue', 'comment', str(number), '--body', '\n\n'.join(say))
        if state['step'] == '100' and not failed and not state.get('held') and number:
            gh('release', 'edit', tag, '--prerelease=false', '--latest')
            app.run(p, 'after-release', ROOT)
            gh('issue', 'close', str(number))
    return 0


if __name__ == '__main__':
    sys.exit(main())
