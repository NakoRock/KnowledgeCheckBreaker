## What's new in 1.2.1-beta / 1.2.1-beta の変更点

- **Projectiles and traps**: a fireball thrown again while you were still blocking the first one is no longer counted as a huge minus
  (it was reported as a missed punish). A projectile or trap released during an earlier action (Mai's bouncing fan, set-ups,
  overlapping fireballs) is now marked "not judged" instead of being judged from the attacker's current move.
- **The game keeps focus**: after matches recorded while you play (online in the Live edition, CPU / Training), the browser is no longer
  brought to the front. The report list opens when `start_watch.bat` starts; keep it open and it switches to the new report by itself
  while you are in the game. Replays still open the report as before. `open_browser_after_match: true` restores the old behavior.

- **弾・設置技**: 1発目をガードしている間に撃たれた2発目の波動拳の硬直を、1発目の隙と数えていた問題を直しました（確反の見逃しと誤って出ていました）。
  前の動作で出した弾・設置技（舞の跳ね返った扇、設置技、2発同時の弾など）をガードした場面は、「判定の対象外」として表示します。
- **ゲームの画面のまま**: 対戦しながら記録した試合（Live 版のオンライン対戦・CPU戦・トレモ）のあと、ブラウザを前に出さなくなりました。
  `start_watch.bat` を起動するとレポート一覧が開きます。開いたままにしておけば、ゲーム中に新しいレポートへ自動で切り替わります。
  リプレイはこれまでどおりレポートを開きます。前の動作に戻すには `open_browser_after_match` を `true` にしてください。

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
