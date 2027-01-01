"""Puts the settings and signing key that are not in git where the build expects them. GitHub only.

  python pipeline/app_files.py android

APP_FILES_B64 is one key that holds every file named in the profile's private_files.
A dry run (DRY=true) never sees it: it uses the made-up files in release/dry and a throwaway signing key.
"""
import base64
import json
import os
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import appfile as app  # noqa: E402


def unpack(text, wanted):
    """{path: bytes}. Only the files the profile names, and all of them."""
    files = {k: base64.b64decode(v) for k, v in json.loads(base64.b64decode(text)).items()}
    if set(files) != set(wanted):
        raise ValueError('APP_FILES_B64 does not hold the files of private_files: run set_keys.ps1 -Only files again')
    return files


def gradle(text):
    """gradle.properties without what only fits the owner's own computer."""
    text = re.sub(r'(?m)^.*aapt2FromMavenOverride.*\n?', '', text)
    text = re.sub(r'-Xmx\d+[GgMm]', '-Xmx3G', text)
    text = re.sub(r'MaxMetaspaceSize=\d+[GgMm]', 'MaxMetaspaceSize=1G', text)
    return text.rstrip('\n') + '\nkotlin.daemon.jvmargs=-Xmx1536m\norg.gradle.parallel=false\n'


def main():
    if os.environ.get('GITHUB_ACTIONS') != 'true':
        sys.exit('GitHub only: on a computer this would overwrite the real files')
    base = app.root()
    p = app.load(base)
    dry = os.environ.get('DRY') == 'true'
    wanted = p.get('private_files', [])
    if dry:
        files = {f: (base / 'release' / 'dry' / f).read_bytes() for f in wanted}
    elif wanted:
        if not os.environ.get('APP_FILES_B64'):
            sys.exit('::error::the APP_FILES_B64 key is not set (set_keys.ps1 -Only files)')
        files = unpack(os.environ['APP_FILES_B64'], wanted)
    else:
        files = {}
    for name, data in files.items():
        path = base / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    if sys.argv[1:] != ['android']:
        return 0
    home = app.app_dir(base, p) / 'android'
    settings = home / 'gradle.properties'
    settings.write_text(gradle(settings.read_text(encoding='utf-8')), encoding='utf-8', newline='\n')
    store = Path(os.environ['RUNNER_TEMP']) / 'upload.jks'
    if dry:
        subprocess.run(['keytool', '-genkeypair', '-keystore', str(store), '-alias', 'dry', '-storepass', 'drydry',
                        '-keypass', 'drydry', '-keyalg', 'RSA', '-validity', '2', '-dname', 'CN=dry'],
                       check=True, capture_output=True)
        lines = ['storePassword=drydry', 'keyPassword=drydry', 'keyAlias=dry']
    else:
        if not os.environ.get('ANDROID_KEYSTORE_B64') or not os.environ.get('ANDROID_KEY_PROPERTIES_B64'):
            sys.exit('::error::the Android signing keys are not set (set_keys.ps1 -Only android)')
        store.write_bytes(base64.b64decode(os.environ['ANDROID_KEYSTORE_B64']))
        text = base64.b64decode(os.environ['ANDROID_KEY_PROPERTIES_B64']).decode('utf-8-sig')
        lines = [x for x in text.splitlines() if x.strip() and not x.strip().startswith('storeFile')]
    (home / 'key.properties').write_text('\n'.join([*lines, f'storeFile={store.as_posix()}']) + '\n',
                                         encoding='utf-8', newline='\n')
    return 0


if __name__ == '__main__':
    sys.exit(main())
