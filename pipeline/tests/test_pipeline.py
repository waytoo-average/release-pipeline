import base64
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
os.environ['APP_ROOT'] = str(HERE / 'app')
sys.path.insert(0, str(HERE.parent))
import advance  # noqa: E402
import app_files  # noqa: E402
import appfile as app  # noqa: E402
import gates  # noqa: E402
import rollout  # noqa: E402
import start_rollout  # noqa: E402
import version  # noqa: E402

NOW = datetime(2027, 1, 10, tzinfo=timezone.utc)
P = app.load()


class Copy(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / 'app'
        shutil.copytree(HERE / 'app', self.root)
        (self.root / 'release/notes').mkdir(exist_ok=True)
        (self.root / 'release/privacy.json').write_text(json.dumps(gates.collected(self.root, P)))

    def notes(self, en='Faster', ar='أسرع'):
        name = '.'.join(map(str, version.read(self.root, P)[0]))
        (self.root / f'release/notes/{name}.json').write_text(json.dumps({'en': en, 'ar': ar}))


class Profile(unittest.TestCase):
    def test_mistakes_are_named(self):
        bad = {'name': 'x', 'owner': 'y', 'languages': {'en': {}}, 'androd': {}, 'android': {},
               'steps': [{'name': 'a', 'when': 'later', 'run': 'x', 'colour': 1}]}
        found = ' '.join(app.problems(bad))
        for word in ('androd', 'android.package', 'colour', 'before-build'):
            self.assertIn(word, found)

    def test_steps_by_moment(self):
        self.assertEqual([s['name'] for s in app.steps(P, 'before-build')], ['Tests'])
        self.assertEqual(json.loads(app.outputs(P)['after']), [])

    def test_no_output_holds_a_brace(self):
        out = app.outputs(P)
        self.assertEqual((out['before'], json.loads(out['before_name'])), ('[0]', ['Tests']))
        self.assertFalse([k for k, v in out.items() if '{' in v or '}' in v])

    @unittest.skipUnless(shutil.which('bash'), 'needs bash')
    def test_only_a_required_step_stops_it(self):
        self.assertFalse(app.run(P, 'before-users', HERE))
        self.assertTrue(app.run(P, 'after-release', HERE))


class Version(Copy):
    def test_each_type(self):
        self.assertEqual([version.bump((5, 1, 2), k) for k in version.TYPES], [(5, 1, 3), (5, 2, 0), (6, 0, 0)])

    def test_cut_writes_every_file_and_keeps_the_rest(self):
        before = (self.root / 'pubspec.yaml').read_bytes()
        self.assertEqual(version.cut(self.root, P, 'fix'), ('5.0.1', 31))
        self.assertEqual(version.mismatches(self.root, P), [])
        after = (self.root / 'pubspec.yaml').read_bytes()
        self.assertEqual(before.replace(b'5.0.0+30', b'5.0.1+31').replace(b'5.0.0.0', b'5.0.1.0'), after)

    def test_exact_version_never_goes_down(self):
        self.assertEqual(version.cut(self.root, P, 'update', '5.0.0'), ('5.0.0', 31))
        for wrong in ('4.9.9', '5.1'):
            with self.assertRaises(ValueError):
                version.cut(self.root, P, 'update', wrong)

    def test_straight_is_refused_when_the_owner_must_approve(self):
        for p, kind in ((P, 'major'), ({**P, 'approval': 'always'}, 'fix')):
            with self.assertRaises(ValueError):
                version.cut(self.root, p, kind, straight=True)
        version.cut(self.root, P, 'update', straight=True, listing=True)
        r = json.loads((self.root / 'release/release.json').read_text())
        self.assertTrue(r['straight'] and r['listing'])

    def test_a_forgotten_file_is_named(self):
        f = self.root / 'installer/setup.iss'
        f.write_text(f.read_text().replace('5.0.0', '4.9.9'))
        self.assertEqual(version.mismatches(self.root, P), ['installer/setup.iss'])


class Gates(Copy):
    def test_a_complete_release_passes(self):
        version.cut(self.root, P, 'fix')
        self.notes()
        self.assertEqual(gates.check(self.root, P), [])

    def test_missing_draft_long_and_untranslated_notes(self):
        version.cut(self.root, P, 'fix')
        self.assertIn('missing', gates.notes(self.root, P)[0])
        for given, word in (({'en': 'DRAFT x'}, 'draft'), ({'en': 'x' * 501}, '501'), ({'ar': 'Faster'}, 'no Arabic')):
            self.notes(**given)
            self.assertIn(word, gates.notes(self.root, P)[0])

    def test_only_the_languages_of_the_app_are_needed(self):
        version.cut(self.root, P, 'fix')
        self.notes(en='')
        self.assertEqual(gates.notes(self.root, {**P, 'languages': {'ar': {}}}), [])

    def test_new_permission_and_package_stop_the_release(self):
        f = self.root / 'android/app/src/main/AndroidManifest.xml'
        f.write_text(f.read_text().replace('</manifest>', '<uses-permission android:name="a.READ_CONTACTS"/></manifest>'))
        f = self.root / 'pubspec.yaml'
        f.write_text(f.read_text().replace('\ndependencies:\n', '\ndependencies:\n  spy_sdk: ^1.0.0\n'))
        found = ' '.join(gates.privacy(self.root, P))
        self.assertIn('READ_CONTACTS', found)
        self.assertIn('spy_sdk', found)

    def test_what_is_collected(self):
        self.assertEqual(gates.collected(self.root, P), {
            'packages': ['flutter', 'http'], 'android': ['CAMERA'], 'ios': ['NSCameraUsageDescription'],
            'windows': ['internetClient', 'webcam']})

    def test_store_text_that_is_too_long(self):
        self.assertEqual(gates.listing(self.root), ['release/listing is missing'])
        f = self.root / 'release/listing/play/ar/title.txt'
        f.parent.mkdir(parents=True)
        f.write_text('x' * 31)
        self.assertIn('31 characters', gates.listing(self.root)[0])
        video = f.with_name('video.txt')
        for link, fine in (('https://www.youtube.com/watch?v=abcdefghijk', True), ('https://youtu.be/abcdefghijk', True), ('showcase.mp4', False)):
            video.write_text(link)
            self.assertEqual(gates.no_video_link(self.root) == [], fine)


class Files(unittest.TestCase):
    def pack(self, files):
        return base64.b64encode(json.dumps({k: base64.b64encode(v).decode() for k, v in files.items()}).encode()).decode()

    def test_private_files_come_back_exactly(self):
        self.assertEqual(app_files.unpack(self.pack({'a.json': b'\x00{'}), ['a.json']), {'a.json': b'\x00{'})

    def test_a_missing_or_strange_file_is_refused(self):
        for files in ({}, {'a.json': b'', '../b': b''}):
            with self.assertRaises(ValueError):
                app_files.unpack(self.pack(files), ['a.json'])

    def test_gradle_fits_githubs_machine(self):
        text = app_files.gradle('org.gradle.jvmargs=-Xmx8G -XX:MaxMetaspaceSize=4G\nandroid.aapt2FromMavenOverride=C:/x\nandroid.useAndroidX=true')
        self.assertIn('-Xmx3G -XX:MaxMetaspaceSize=1G', text)
        self.assertNotIn('aapt2', text)
        self.assertIn('useAndroidX=true\n', text)


class Rollout(unittest.TestCase):
    good = {'sessions': 500, 'crashed': 1}

    def act(self, step, kind='update', hours=0, health=good, **k):
        state = {'type': kind, 'step': step, 'since': (NOW - timedelta(hours=hours)).isoformat(), 'stores': {}}
        return rollout.decide(state, health, NOW, **k)[:2]

    def test_walks_through_every_step(self):
        self.assertEqual(self.act('beta', hours=48), ('advance', '10'))
        self.assertEqual(self.act('10', hours=48), ('advance', '50'))
        self.assertEqual(self.act('50', hours=48), ('advance', '100'))
        self.assertEqual(self.act('100', hours=999), ('done', '100'))

    def test_waits(self):
        self.assertEqual(self.act('10', hours=47), ('wait', '10'))
        self.assertEqual(self.act('10', hours=13, waits={'update': {'10': 12}}), ('advance', '50'))

    def test_crashes_stop_it_even_before_the_wait_is_over(self):
        self.assertEqual(self.act('10', hours=1, health={'sessions': 1000, 'crashed': 11}), ('halt', 'halted'))
        self.assertEqual(self.act('10', hours=1, health={'sessions': 1000, 'crashed': 10}), ('wait', '10'))

    def test_few_users_are_judged_by_count(self):
        self.assertEqual(self.act('10', hours=48, health={'sessions': 20, 'crashed': 2}), ('advance', '50'))
        self.assertEqual(self.act('10', hours=48, health={'sessions': 20, 'crashed': 3}), ('halt', 'halted'))

    def test_never_advances_without_crash_data(self):
        self.assertEqual(self.act('10', hours=50, health=None), ('wait', '10'))
        self.assertEqual(self.act('10', hours=72, health=None), ('alert', '10'))

    def test_testers_must_have_opened_it(self):
        nobody = {'sessions': 0, 'crashed': 0}
        self.assertEqual(self.act('beta', hours=48, health=nobody), ('wait', 'beta'))
        self.assertEqual(self.act('beta', hours=72, health=nobody), ('alert', 'beta'))
        self.assertEqual(self.act('10', hours=48, health=nobody), ('advance', '50'))

    def test_major_waits_for_the_owner_only_at_beta(self):
        self.assertEqual(self.act('beta', kind='major', hours=72), ('ask', 'beta'))
        self.assertEqual(self.act('beta', kind='major', hours=72, approved=True), ('advance', '10'))
        self.assertEqual(self.act('beta', kind='major', hours=1, approved=True), ('wait', 'beta'))
        self.assertEqual(self.act('beta', kind='fix', hours=6), ('advance', '10'))

    def test_always_approval(self):
        always = {'approval': 'always'}
        self.assertEqual(self.act('beta', kind='fix', hours=999, **always), ('ask', 'beta'))
        self.assertEqual(self.act('beta', hours=0, health=None, approved=True, **always), ('advance', '10'))
        self.assertEqual(self.act('beta', health={'sessions': 9, 'crashed': 3}, approved=True, **always), ('halt', 'halted'))
        self.assertEqual(self.act('10', hours=1, approved=True, **always), ('wait', '10'))

    def test_a_halted_release_stays_halted(self):
        self.assertEqual(self.act('halted', hours=999), ('done', 'halted'))

    def test_slow_store_is_retried(self):
        self.assertEqual(rollout.lagging({'step': '10', 'stores': {'android': '10'}}, ['android', 'windows']), ['windows'])


ALL = {n: 'x' for names in advance.NEEDS.values() for n in names}
AT_10 = {'android': '10', 'windows': '10', 'ios': '10'}


class Stores(unittest.TestCase):
    def push(self, step, done=None, broken=(), given=ALL, p=P, **more):
        ran = []

        def run(*cmd, **k):
            ran.append(' '.join(str(c) for c in cmd))
            if any(b in ran[-1] for b in broken):
                raise subprocess.CalledProcessError(1, cmd)
        state = {'version': '5.0.1', 'build': 31, 'type': 'fix', 'step': step, 'stores': dict(done or {}), **more}
        with mock.patch.object(advance, 'run', run), mock.patch.object(advance, 'gh'), \
                mock.patch.object(advance, 'notes_folder', return_value='notes'):
            failed = advance.push_stores(state, given, Path('t'), p)
        return ran, state['stores'], failed

    def test_first_step_goes_to_all_three(self):
        ran, stores, failed = self.push('10')
        self.assertEqual((stores, failed), (AT_10, []))
        self.assertTrue(any('fastlane ios submit' in r and 'phased:true' in r and 'listing:false' in r for r in ran))
        self.assertTrue(any('msstore publish' in r and '-prp 10' in r for r in ran))

    def test_the_listing_goes_once_and_before_the_app(self):
        ran, _, _ = self.push('10', listing=True)
        self.assertIn('android listing', ran[0])
        self.assertIn('android rollout step:10', ran[1])
        self.assertTrue(any('ios submit' in r and 'listing:true' in r for r in ran))
        ran, _, _ = self.push('50', AT_10, listing=True)
        self.assertFalse(any('listing' in r for r in ran))

    def test_straight_goes_to_everyone_at_once(self):
        ran, stores, failed = self.push('100')
        self.assertEqual((set(stores.values()), failed), ({'100'}, []))
        self.assertTrue(any('step:100 code:31' in r for r in ran))
        self.assertTrue(any('msstore publish' in r and '-prp' not in r for r in ran))
        self.assertTrue(any('ios submit' in r and 'phased:false' in r for r in ran))

    def test_apple_is_submitted_once(self):
        ran, _, _ = self.push('50', AT_10)
        self.assertFalse(any('ios submit' in r for r in ran))
        self.assertIn('msstore submission rollout update 9NEXAMPLE 50', ran)

    def test_a_store_in_review_does_not_hold_the_others(self):
        _, stores, failed = self.push('50', AT_10, broken=['msstore'])
        self.assertEqual((stores['android'], stores['windows'], failed), ('50', '10', ['windows']))

    def test_halt_reaches_every_store_and_keeps_the_share(self):
        ran, _, _ = self.push('halted', {k: '50' for k in AT_10})
        self.assertIn('step:halted code:31 at:0.5', ran[0])
        self.assertTrue(any('rollout halt' in r for r in ran) and any('ios pause' in r for r in ran))

    def test_only_stores_of_the_app_with_keys(self):
        self.assertEqual(list(self.push('10', given={'PLAY_SERVICE_ACCOUNT_JSON': 'x'})[1]), ['android'])
        self.assertEqual(set(self.push('10', p={**P, 'windows': None})[1]), {'android', 'ios'})

    def test_only_the_owner_can_approve(self):
        def events(who):
            return json.dumps([{'event': 'labeled', 'label': {'name': 'approved'}, 'actor': {'login': who}}])
        for who, yes in (('waytoo-average', True), ('github-actions[bot]', False)):
            with mock.patch.object(advance, 'gh', return_value=events(who)):
                self.assertEqual(advance.approved(1, P['owner']), yes)

    def test_sessions_of_both_phones_and_of_no_other_version(self):
        def g(release, status, n):
            return {'by': {'release': release, 'session.status': status}, 'totals': {'sum(session)': n}}
        groups = [g('a@1.1.3+33', 'healthy', 90), g('a@1.1.3+40', 'crashed', 2), g('a@1.1.30+50', 'crashed', 9),
                  g('b@1.1.3+33', 'crashed', 9), g(None, 'healthy', 5)]
        self.assertEqual(advance.count_sessions(groups, 'a@1.1.3'), {'sessions': 92, 'crashed': 2})

    def test_the_issue_lists_the_phone_checks(self):
        r = {'type': 'fix'}
        notes = {'en': 'a', 'ar': 'b'}
        self.assertNotIn('- [ ] Sign in', start_rollout.issue_text(P, r, notes))
        self.assertIn('- [ ] Sign in', start_rollout.issue_text({**P, 'approval': 'always'}, r, notes))


class Main(unittest.TestCase):
    """The whole run of advance.py, with GitHub and the stores replaced."""

    def go(self, state, approved, steps, health=None):
        said, sent = [], []

        def gh(*args):
            if args[:2] == ('issue', 'comment'):
                said.append(args[-1])
            if args[:2] == ('release', 'upload'):
                sent.append(json.loads(Path(args[3]).read_text(encoding='utf-8')))
            return ''
        p = {**P, 'approval': 'always', 'steps': steps, 'windows': None}
        pushed = []
        with mock.patch.object(app, 'load', return_value=p), mock.patch.object(advance, 'gh', gh), \
                mock.patch.object(advance, 'current', return_value=('v5.0.1+31', state)), \
                mock.patch.object(advance, 'issue', return_value=7), mock.patch.object(advance, 'crashes', return_value=health), \
                mock.patch.object(advance, 'approved', return_value=approved), \
                mock.patch.object(advance, 'push_stores', side_effect=lambda s, *a: pushed.append(s['step']) or []), \
                mock.patch.object(sys, 'argv', ['advance.py']):
            self.assertEqual(advance.main(), 0)
        return said, sent[-1] if sent else None, pushed

    def state(self):
        return rollout.new_state('5.0.1', 31, 'update', now=NOW)

    def test_asks_once_then_goes_out_after_the_yes(self):
        said, saved, _ = self.go(self.state(), False, [])
        self.assertIn('`approved`', said[0])
        self.assertEqual(self.go(saved, False, [])[0], [])
        said, saved, pushed = self.go(saved, True, [])
        self.assertEqual((saved['step'], pushed), ('10', ['10']))

    @unittest.skipUnless(shutil.which('bash'), 'needs bash')
    def test_a_failed_step_of_the_app_holds_it_back(self):
        said, saved, pushed = self.go(self.state(), True, [{'name': 'x', 'when': 'before-users', 'run': 'exit 1'}])
        self.assertIn('on hold', said[0])
        self.assertEqual((saved['step'], pushed), ('beta', ['beta']))


class OneStore(unittest.TestCase):
    """One store to everyone, the others when the owner adds the label."""
    def go(self, state, yes, *args, actor='waytoo-average', steps=(), broken=False, health=None):
        said, saved, pushed, closed = [], [], [], []

        def gh(*a):
            if a[:2] == ('issue', 'comment'):
                said.append(a[-1])
            if a[:2] == ('release', 'upload'):
                saved.append(json.loads(Path(a[3]).read_text(encoding='utf-8')))
            if a[:2] == ('issue', 'close'):
                closed.append(a[2])
            return ''

        def store(name):
            def go(s, *a):
                if broken:
                    raise subprocess.CalledProcessError(1, name)
                pushed.append((name, s['step']))
            return go
        p = {**P, 'owner': 'waytoo-average', 'approval': 'always', 'steps': list(steps)}
        env = {**{k: 'x' for s in ('android', 'ios') for k in advance.NEEDS[s]}, 'GITHUB_ACTOR': actor}
        with mock.patch.object(advance, 'gh', gh), mock.patch.object(advance.app, 'load', return_value=p), \
                mock.patch.object(advance, 'current', return_value=('v1', json.loads(json.dumps(state)))), \
                mock.patch.object(advance, 'issue', return_value=7), mock.patch.object(advance, 'crashes', return_value=health), \
                mock.patch.object(advance, 'approved', return_value=yes), \
                mock.patch.object(advance, 'STORES', {n: store(n) for n in advance.NEEDS}), \
                mock.patch.object(advance.app, 'run', return_value='fails' not in steps), \
                mock.patch.dict(advance.os.environ, env, clear=True), mock.patch.object(sys, 'argv', ['advance.py', *args]):
            code = advance.main()
        return code, saved[-1] if saved else None, pushed, closed, said

    def setUp(self):
        self.beta = rollout.new_state('1.2.0', 35, 'update', now=NOW)

    def test_android_now_then_the_iphone_after_the_yes(self):
        code, s, pushed, closed, said = self.go(self.beta, False, '--now', 'android')
        self.assertEqual((code, pushed, closed, s['held']), (0, [('android', '100')], [], ['ios']))
        self.assertIn('ios', said[0])
        self.assertEqual(self.go(s, False), (0, None, [], [], []))       # every 6 hours: nothing happens
        code, s, pushed, closed, _ = self.go(s, True)
        self.assertEqual((code, pushed, closed, 'held' in s), (0, [('ios', '100')], ['7'], False))

    def test_a_store_that_failed_is_tried_again_alone(self):
        _, s, _, closed, _ = self.go(self.beta, False, '--now', 'android', broken=True)
        self.assertEqual((s['failed'], closed), (['android'], []))
        self.assertEqual(self.go(s, False)[2], [('android', '100')])

    def test_what_is_refused(self):
        for more in ({'actor': 'someone'}, {'steps': ['fails']}, {'health': {'sessions': 5, 'crashed': 4}}):
            self.assertEqual(self.go(self.beta, False, '--now', 'android', **more)[:4], (1, None, [], []), more)
        self.assertEqual(self.go(self.beta, False, '--now', 'windows')[0], 1)
        self.assertEqual(self.go({**self.beta, 'step': '10'}, False, '--now', 'android')[0], 1)

    def test_a_dry_run_changes_nothing(self):
        self.assertEqual(self.go(self.beta, False, '--now', 'android', '--dry-run'), (0, None, [], [], []))


class Workflows(unittest.TestCase):
    def test_every_script_they_name_exists(self):
        root = HERE.parents[1]
        for file in (root / '.github/workflows').glob('*.yml'):
            for name in re.findall(r'(?<![\w/])(?:\.pipeline/)?pipeline/(\w+\.(?:py|sh))', file.read_text(encoding='utf-8')):
                self.assertTrue((root / 'pipeline' / name).exists(), f'{file.name}: {name}')

    def test_every_lane_they_name_exists(self):
        root = HERE.parents[1]
        lanes = set(re.findall(r'lane :(\w+)', (root / 'fastlane/Fastfile').read_text(encoding='utf-8')))
        for file in [*(root / '.github/workflows').glob('*.yml'), root / 'pipeline/advance.py']:
            for lane in re.findall(r"(?:fastlane|fast)[ (]'?(?:android|ios)'?,? '?(\w+)", file.read_text(encoding='utf-8')):
                self.assertIn(lane, lanes, file.name)


if __name__ == '__main__':
    unittest.main()
