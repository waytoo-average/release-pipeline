# Release pipeline

One pipeline that releases any of the apps, and behaves differently for each one.

It does what every app needs: version number, checks, builds, Google Play, App Store, Microsoft Store, testers > 10% > 50% > 100%,
and stopping when the app crashes. Everything special about an app is in that app's own repo. No key and no app code is kept here,
which is why this repo can be public (GitHub only lets repos of different owners share a public one).

## What an app keeps in its own repo

| File | What |
|---|---|
| `release/app.json` | The profile: stores, languages, who approves, waits, crash reports, its own steps |
| `release/steps/` | The scripts of its own steps |
| `release/notes/<version>.json` | What's new, one text per language |
| `release/privacy.json` | Permissions and packages the store privacy answers were given for |
| `release/listing/` | Store text and pictures (optional): `play/<lang>/`, `apple/<lang>/`, `apple-screenshots/<lang>/`. Videos: `play/<lang>/video.txt` holds the YouTube link; Apple's are files of a GitHub release named `store-media` (`apple.<lang>.<name>.mp4`) |
| `release/dry/` | Made-up copies of the private files, for practice runs |
| `.github/workflows/` | Three short files that call this repo (copy them from an app that has them) |

## The profile

| Field | Meaning |
|---|---|
| `name`, `owner` | The app; the only GitHub account that can approve |
| `app_dir` | Folder with `pubspec.yaml`, when it is not the top one |
| `flutter` | Exact Flutter version |
| `approval` | `major`: only a major release waits for the owner. `always`: every release does, and the yes replaces the wait with testers |
| `phone_checks` | What to check on a real phone before the yes |
| `languages` | `{"ar": {"play": "ar", "apple": "ar-SA"}}` |
| `version_files` | Other files with the version: `file`, `pattern` (its first group is kept), `value` |
| `private_files`, `config` | Build files that are not in git; the one passed to Flutter as `--dart-define-from-file` |
| `android` | `package`, `flavor` |
| `ios` | `bundle`, `contains` (texts the finished app must hold, such as its server), `min_build` (Apple is never sent a lower build number) |
| `windows` | `store_id` |
| `sentry` | `host`, `org`, `release` (such as `my-app@{version}`), `environment` |
| `waits` | Other waiting hours: `{"fix": {"10": 6}}` |
| `steps` | The app's own steps |

A step: `name`, `when`, `run`, and optionally `required` (false: only a warning), `flutter`, `node`, `runner`, `minutes`.

| `when` | Runs |
|---|---|
| `before-build` | side by side, before anything is built |
| `after-build` | with the built app in `out/` |
| `before-users` | right before the first users get it |
| `after-release` | when everyone has it |

## Making a release

App repo > Actions > **release** > Run workflow: `fix` (bugs), `update` (screens), `major` (a new way of working).

| Type | Testers | 10% | 50% |
|---|---|---|---|
| fix | 6 h | 12 h | 12 h |
| update | 48 h | 48 h | 48 h |
| major | 72 h and the owner's yes | 72 h | 72 h |

GitHub opens an issue "Release v..." that says where it is.

- **Approve:** add the label `approved` to that issue. It goes out within minutes.
- **One store now:** Actions > **rollout** > Run workflow, pick the store in `now`. It goes to everyone; the other stores wait for the label.
- **Stop it from reaching more people:** close the issue.
- **It failed before the stores:** fix the cause on `main` and start again with the same version in `exact`.
- **It stopped by itself:** phones that updated keep the version. Fix the cause and release a `fix`.
- **Practice:** `git tag dry-1; git push origin dry-1` builds with throwaway keys and publishes nothing.

Apple has its own 7-day rollout after review, and none for the first version of an app.

## Keys, once per app

```powershell
.\pipeline\set_keys.ps1 -App "D:\path\to\the app repo"
```

It reads the files, asks for the rest and saves straight into the app's GitHub repo. Then run **release-tools** > `keys` there.
The iPhone app is built by Xcode Cloud, which needs a workflow made once in Xcode; **release-tools** > `iphone-setup` does the rest.

## Changing this repo

`python -m unittest discover -s pipeline/tests`. Apps follow the tag `v1`: move it only after the tests pass on `main`.

```powershell
git tag -f v1; git push -f origin v1
```

Not here yet: building the Windows app (only sending it to the Store is).
