# Knowledge Check Breaker

*Pass every knowledge check — no frame data homework required.*

A missed-punish and frame-trap finder for **Street Fighter 6** replays (beta).
Play a replay with the REFramework script installed, and a report opens in your browser:
missed punishes, gaps in the opponent's pressure, turns you could have taken, mashing while minus,
and where your own offense got you hit — each with ▶ (jump the replay there) and 🎬 (watch it on video).

**Download: [GitHub Releases](https://github.com/NakoRock/KnowledgeCheckBreaker/releases/latest) or [Nexus Mods](https://www.nexusmods.com/streetfighter6/mods/4535)**
(the standard zip bundles Python, so users don't need to install anything; the `_NoPython` zip is for people who already have Python 3.11+).
User documentation: [release/README.md](release/README.md) (English) / [release/README_JA.md](release/README_JA.md) (日本語).

This repository is the source code. Everything in the release is plain text (Lua / Python / .bat);
the only binaries in the release zip are the unmodified official
[Python embeddable package](https://www.python.org/downloads/windows/) for Windows.

## Layout

| Path | What it is |
|---|---|
| `reframework/autorun/sf6_punish_capture.lua` | REFramework script. Records per-frame state (recovery, position, hitboxes, HP…) while a replay plays and saves it as JSON in `reframework/data` |
| `analyzer/sf6_punish.py` | Analyzer and report server (`watch` / `analyze`). Python standard library only |
| `analyzer/kcb_setup.py` | Interactive setup behind `setup.bat` (language, CFN name, ffmpeg) |
| `analyzer/framedata.json` | Punish candidates built from the official frame data (move names and frame data © CAPCOM) |
| `release/` | User READMEs and the default `punish_config.json` that go into the release zip |
| `setup.bat`, `start_watch.bat` | Launchers (use the bundled Python, or an installed one) |
| `tools/make_release.py` | Builds the release zips |
| `.github/workflows/release.yml` | Pushing a `v*` tag runs the tests, builds the four zips and publishes them as a GitHub Release |
| `tools/build_framedata.py`, `verify_raw.py`, `extract_*.js`, `raw*/` | Rebuild / verify the frame data from the official website (see `release/README_tools.md`) |
| `tests/test_analyzer.py` | Tests (`python tests/test_analyzer.py`) |
| `sample/` | A small synthetic capture and its report |

## Running from source

Requires Windows, SF6 with [REFramework](https://github.com/praydog/REFramework), and Python 3 (tested with 3.11 and 3.14).

1. Copy `reframework/autorun/sf6_punish_capture.lua` into `<SF6>/reframework/autorun/`.
2. Run `python analyzer/kcb_setup.py` (or edit `analyzer/punish_config.json`), then `python analyzer/sf6_punish.py watch`.
3. Play a replay to the end at normal speed; the report opens at http://127.0.0.1:8765/.

Analyze a single capture: `python analyzer/sf6_punish.py analyze <capture.json>`.

## Tests

```
cd tests
python test_analyzer.py
```

## Building the release

```
python tools/make_release.py dist --python python-3.14.11-embed-amd64.zip
python tools/make_release.py dist --live --python python-3.14.11-embed-amd64.zip
python tools/make_release.py dist --no-python
python tools/make_release.py dist --live --no-python
```

To publish a release, push a tag (`git tag v1.2.0-beta && git push origin v1.2.0-beta`); GitHub Actions does the rest.

`--python` takes the official embeddable zip from python.org (copied into `KnowledgeCheckBreaker/python/` unchanged);
`--no-python` builds a `_NoPython` zip without it (users then need their own Python 3.11+; the READMEs in the zip say so).
`--live` builds the Live edition, which only flips `LIVE_EDITION` in the Lua script
(online recording also needs a REFramework build without the online restriction, which is not part of this project).

## Credits

- [REFramework](https://github.com/praydog/REFramework) by praydog
- Game data locations: [rkaganda/SF6_replay_capture](https://github.com/rkaganda/SF6_replay_capture), [shotokan-sf6/mods](https://github.com/shotokan-sf6/mods)
- Hitbox reading: [WistfulHopes/SF6Mods](https://github.com/WistfulHopes/SF6Mods)
- Frame data from the official Street Fighter 6 website. Move names and frame data © CAPCOM.
- Developed with the help of an AI coding assistant (Claude by Anthropic).

## License

All rights reserved — this is not open source. See [LICENSE](LICENSE).
You may use it, read the code and change it for your own use. Redistributing it (changed or not) and publishing modified versions
are not allowed without permission; share a link to the [Nexus Mods page](https://www.nexusmods.com/streetfighter6/mods/4535) instead.
