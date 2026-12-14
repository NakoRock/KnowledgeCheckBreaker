## Downloads / ダウンロード

| File | What it is |
|---|---|
| `KnowledgeCheckBreaker_v*.zip` | **Standard edition, Python bundled** — for almost everyone. Nothing else to install. |
| `KnowledgeCheckBreaker_v*_NoPython.zip` | Standard edition without Python (small). Needs [Python](https://www.python.org/downloads/windows/) 3.11+ installed ("Add python.exe to PATH"). |
| `KnowledgeCheckBreaker_Live_v*.zip` / `_Live_v*_NoPython.zip` | Live edition (also records online matches). See below. |
| `SHA256SUMS.txt` | Checksums of the zips. |

Pick **one** zip, extract it into the SF6 folder (where `StreetFighter6.exe` is), and double-click `KnowledgeCheckBreaker\setup.bat`.
You also need [REFramework](https://github.com/praydog/REFramework/releases) for SF6. Full guide: `KnowledgeCheckBreaker/README.md` in the zip, or the [Nexus Mods page](https://www.nexusmods.com/streetfighter6/mods/4535).

**Live edition:** recording online matches requires a REFramework build with the online restriction removed. It is **not** included or linked here.
With the official REFramework, the Live edition works exactly like the standard one. Running scripts online may violate CAPCOM's terms of service — use at your own risk.

The "Python bundled" zips contain the unmodified official [Python embeddable package](https://www.python.org/downloads/windows/) (signed by the Python Software Foundation).
Everything else is plain text (Lua / Python / .bat). These zips are built from this repository by GitHub Actions (`.github/workflows/release.yml`).

---

**どれか1つ** を選び、SF6 のフォルダ（`StreetFighter6.exe` がある場所）に展開して、`KnowledgeCheckBreaker\setup.bat` をダブルクリックしてください。SF6 用の REFramework も必要です。

- `KnowledgeCheckBreaker_v*.zip`：通常版・Python 同梱（ほとんどの人はこれ）
- `KnowledgeCheckBreaker_v*_NoPython.zip`：通常版・Python 非同梱（Python 3.11 以上を自分で入れる）
- `KnowledgeCheckBreaker_Live_v*`：Live 版。オンライン対戦の記録には、オンラインの制限を外した REFramework が必要です（ここには含めておらず、入手先も案内していません）。公式の REFramework では通常版と同じ動きです。オンラインでのスクリプト使用は CAPCOM の規約に反する可能性があり、自己責任でお使いください。

詳しい説明は zip 内の `KnowledgeCheckBreaker/README_JA.md` か、[Nexus Mods のページ](https://www.nexusmods.com/streetfighter6/mods/4535) を見てください。
