# Releases

## Versioning

[Semantic versioning](https://semver.org). The version is in `core/version.py`; `version_info.txt`
and `installer/AssistantWorker.iss` repeat it and `tests/test_release.py` holds them together.
A pre-release carries a suffix such as `-beta.1`.

## Make a release

1. Set the version in the three files, add the `CHANGELOG.md` section and
   `docs/releases/<version>.md`.
2. Merge to `main` with the **Windows build** and **Quality** checks green.
3. Tag `v<version>` and push the tag. The **Release** workflow builds, tests, checks the checksum and
   makes a **draft** release.
4. Work through the checklist, then publish the draft by hand.

## Verification checklist

Automated on every build (Windows runner): tests including desktop tests; build; silent install with
desktop shortcut; upgrade over itself; self-check of the installed app; a normal start that stays
open; uninstall that keeps user data; checksum.

By a person, on a clean Windows 11 PC, before publishing a non-beta release:

- [ ] Install from the downloaded file; SmartScreen and antivirus behaviour noted
- [ ] First run with a new key; test connection
- [ ] A spoken question and answer; interrupt it; offline voice with a downloaded model
- [ ] Share a window; let it do a small task; stop it with Ctrl+Alt+F10
- [ ] A browser click and form fill
- [ ] A reminder that fires with the app closed
- [ ] Each connected service: connect, read, one approved change, disconnect
- [ ] Control from a phone
- [ ] Workspace with keyboard only; a screen reader reads the controls
- [ ] 150 % scaling, light and dark theme
- [ ] Upgrade from 1.0.0 keeps memory, settings and reminders
- [ ] A day of use without a crash or a runaway process

## Stable and experimental

Stable means covered by automated tests on Windows. **Experimental** means it needs hardware, an
account or another program that the tests replace with a stand-in: live voice, the wake word,
screen and camera understanding, desktop and browser control of real applications, connected
services and phone control. Every release before the checklist above is done by a person is a beta.

## Feedback

Problems go to [GitHub issues](https://github.com/suragms/assistant-worker-ai/issues/new/choose).
Nothing is sent from the app by itself.

## Signing

Releases are unsigned. Signing needs a code-signing certificate, kept as a GitHub Actions secret;
sign the executable before the installer is built and the installer after.
