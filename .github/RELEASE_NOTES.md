## What's new in 1.4.0 / 1.4.0 の変更点

- **New section "Close-range plus / Okizeme"**: moments where you could act 2F or more before the opponent at throw range
  (after a block, a blocked jump-in, etc.), and every okizeme after a knockdown at any distance. It records what you did
  (meaty, delayed strike, throw, command throw, wait, backstep, jump, or a **too-early meaty** that whiffed before they woke up),
  what they did (guard standing / crouching, mash, invincible move, throw tech, delayed tech, jump, backstep, Drive Parry)
  and whether your action led to damage. Shows the success rate per action, their most common answer, and the hits you took
  during your offense by reason. Dashes, Drive Rush (including normal → rush cancel), backsteps and run follow-ups before
  the action are followed; advantage that would just combo is not counted.
- **Timeline tabs**: switch the timeline between **Defense** and **Offense** (Offense = "Your offense" and the new section).
- **Reversal punished** now only counts meter moves (OD, supers, Drive Reversal); a non-OD Shoryuken is not a reversal here.
  When a move can't be matched to the official data by name, an invincible meter move is detected from the recording
  (Drive / Super gauge spent and no hurtbox until the hitbox comes out).
- **Fixes**: throws you teched are no longer counted as getting hit; the 🎬 video no longer jumps to the pre-match intro
  for moments early in round 1.
- Cross-match trends are rebuilt automatically on the first start.

- **新しい項目「密着有利/起き攻め」**: ガード明けなどで密着して 2F 以上有利な場面と、ダウンさせた後の起き攻め（距離を問わない）です。
  自分の行動（打撃（重ね）・遅らせ打撃・投げ・コマンド投げ・様子見・バックステップ・ジャンプ・相手が起きる前に空振りした **早すぎた重ね**）、
  相手の行動（立ち／しゃがみガード・暴れ・無敵技・投げ抜け・遅らせ投げ抜け・ジャンプ・バックステップ・ドライブパリィ）と、
  自分の行動からダメージにつながったかを記録し、行動ごとの成功率・失敗したときに多かった相手の行動・攻め中の被弾の理由を出します。
  前ダッシュ・ドライブラッシュ（通常技からのラッシュキャンセルを含む）・バックステップ・奮迅脚などの派生の後の行動も見ます。
  コンボがつながる有利は数えません。
- **タイムラインのタブ**: **防御**・**攻撃** で切り替えます（攻撃 = 攻め・密着有利/起き攻め）。
- **パナし行動を狩られた** は、ゲージを使う技（OD 技・SA・CA・ドライブリバーサル）だけを数えます（OD でない昇龍拳などは入りません）。
  技名から公式データの技が分からないときは、記録でゲージが減り、攻撃判定が出るまでやられ判定が無かった技を無敵技とします。
- **修正**: 投げ抜けした投げを被弾に数えないようにしました。第1ラウンド序盤の場面で、🎬 の動画が試合開始前の演出を再生していたのを直しました。
- 試合をまたいだ傾向は、最初の起動のときに自動で作り直します。

## What's new in 1.3.3-beta / 1.3.3-beta の変更点

- **Balance patch of 2026.12.17**: the official frame data is updated for all 32 characters (45 moves changed or added in
  20 characters, e.g. Zangief's normal throws now start on frame 8, Ryu's High Double Strike is +3 on block,
  Ed's Psycho Flicker is now Lv1 / Lv2 / Lv3).
  Measurements from before the patch (startup, total frames, reach, strings) are no longer used: they are moved to
  `learned_moves.before_20261217.json` and measured again from your new matches. Matches recorded before 12:00 on 2026-12-17
  (JST, by the time in the file name) are treated as pre-patch: they can still be analyzed, but are not added to the measurements.
- **New damage cause "Reversal punished"**: a **Punish Counter** taken in the recovery of an invincible move or a counter move
  after it was blocked or whiffed (OD Shoryuken, supers, Drive Reversal, parry-type counters, etc.). Counted separately even when
  it is also "Got punished", so you can tell how much damage your reversals cost you. Which moves are invincible (fully, strike,
  throw, projectile or anti-air) or counters is read from the official move notes for all 32 characters.
  Moves that are only low-invincible (e.g. sobats) and invincibility that only applies on hit are not counted.
- **New damage causes for whiffed throw techs**: a normal throw you pressed right after blocking or waking up (a throw tech)
  whiffed and you got hit. Split by how late you pressed it after you could act:
  0F = **Throw tech**, 1-4F = **Slightly delayed tech**, 5F or later = **Delayed tech**.
  A throw pressed after doing something else, or later than 15F, is not treated as a tech.

- **2026.12.17 のキャラクター調整に対応**: 全 32 キャラの公式フレームデータを更新しました（20 キャラで 45 技が変更・追加。
  ザンギエフの通常投げが発生 8F に、リュウの上段二連撃がガード +3 に、エドのサイコフリッカーが Lv1 / Lv2 / Lv3 に、など）。
  調整前の実測（発生・全体F・リーチ・連携）は使わず、`learned_moves.before_20261217.json` に退避して、これからの試合で測り直します。
  2026-12-17 12:00 より前に保存された記録（ファイル名の日時）は調整前の記録として扱い、解析はできますが実測には取り込みません。
- **新しい被弾の原因「パナし行動を狩られた」**: 無敵技・当て身をガードされた・空振りした硬直に **パニッシュカウンター** を食らった被弾です
  （OD 昇龍拳・SA・ドライブリバーサル・当て身技など）。「確反を取られた」と同じ場面でもこちらに分けて数えるので、
  無敵技を出したことで受けたダメージを切り分けられます。無敵（完全・打撃・投げ・飛び道具・対空）と当て身は、全 32 キャラの公式の備考から読みます。
  足元無敵だけの技（ソバットなど）と、ヒット時のみの無敵は数えません。
- **投げ抜けの空振りを狩られた被弾の原因**: ガード明け・起き上がりに出した通常投げ（投げ抜け）が空振りして被弾したものを、
  動けるようになってから投げを出すまでの遅らせ具合で分けます。
  0F = **投げ抜け**、1〜4F = **微遅らせ投げ抜け**、5F 以上 = **遅らせグラップ**。
  間に別の行動を挟んだ投げや、15F より遅く出した投げは投げ抜けとみなしません。

## What's new in 1.3.2-beta / 1.3.2-beta の変更点

- **0F gaps**: a follow-up that lands on the very first frame you can act (e.g. Ken's crouching MK → M Jinrai Kick) was treated as a true blockstring.
  It is now a **0F gap**: no normal button can interrupt it, but moves invincible or armored from frame 1 (e.g. Drive Impact) can.
  This fixes the gaps table, reads (these now count as "continued") and damage causes (hits there were listed as "Guard broken";
  now "Hit in a gap of a string"). The move after the gap is judged on its own (e.g. a missed punish on M Jinrai Kick).
- **Drive Impact on reaction**: counts Drive Impact pressed on that first frame (cr.MK → M Jinrai Kick: 15F window), and armor hitstop
  from a follow-up the opponent continued into no longer makes the impact count as late.
- **Reaction tiers**: new "Very hard" tier (13F or more; 15F online). Set it with `very_hard` in `reaction_frames`.
- **English reports**: the remaining untranslated move names are now in English.
- **License**: added `LICENSE.txt`. Use and personal changes are fine; redistributing the mod (changed or not) or publishing modified versions is not allowed.

- **隙間 0F**: 自分が動ける最初のフレームに当たる連携（ケンの中足 → 中迅雷脚など）を、連続ガードとして扱っていた問題を直しました。
  これからは **隙間 0F** として出します。通常技では割り込めず、1F 目から無敵・アーマーのある技（インパクトなど）なら割り込めます。
  連携の隙間の表・読み合い（「続けた」に入ります）・被弾の原因（「ガード中に崩された」→「連携の隙間で被弾」）が正しくなります。
  隙間の後の技は別の場面として判定します（中迅雷脚の確反の見逃しなど）。
- **見てからインパクト**: その最初のフレームに押したインパクトも判定するようにしました（中足 → 中迅雷脚は余裕 15F）。
  相手が派生などで続けた技をアーマーで受けた分のヒットストップを、遅れとして数えないようにしました。
- **反応の目安**: 「めちゃくちゃ頑張れば」（13F〜。オンラインは 15F〜）を追加しました。`reaction_frames` の `very_hard` で変えられます。
- **英語のレポート**: 英語になっていなかった技名を英語にしました。
- **ライセンス**: `LICENSE.txt` を追加しました。使用と個人での改変は自由です。再配布（改変の有無を問わず）と改変版の公開は禁止です。

## What's new in 1.3.1-beta / 1.3.1-beta の変更点

- **Delete old files**: the report list has "Older than 3 / 5 / 7 / 10 days" buttons. They show how many captures (`reframework/data`), reports and
  video files would be deleted and their size, then delete them after you confirm. The trends (`match_history.json`) and measured moves are kept.
- **Trends**: an opponent you face very often (e.g. many Ken vs Akuma matches without player names) is no longer taken as your own character,
  so those matches are no longer dropped from the trends as "could not tell which side is you".
- **Online matches (Live edition)**: both player names and the side you controlled are now recorded, so online matches are counted
  as yours by name or side, mirror matches included. Matches recorded before this update still use the character guess.
- **Reactable moments**: a move you have measured is judged with its measured reach only. Before, the official move's rough reach could also be used,
  so a short move (e.g. an anti-air crouching heavy punch) was suggested against a move it could not reach.
  When Drive Impact on reaction is also guaranteed against the same move, the note says so (with its window).
  Two projectiles thrown back to back (e.g. two Hadokens, or Akuma's Gou Hadoken twice) are now separate moves. Before, the second one was
  treated as part of the first, which made Drive Impact windows of 40-60F that only worked because the opponent threw again.
- **Damage causes**: supers that hit and then go into a cinematic (e.g. Ken's Shinryu Reppa) are no longer listed as "Thrown".
  Only throws (normal and command throws, including Shun Goku Satsu) are.

- **古いファイルの削除**: レポート一覧に「3日より前」「5日より前」「7日より前」「10日より前」のボタンを追加しました。古い記録（`reframework/data`）・
  レポート・録画の件数と容量を表示し、確認してから削除します。負け方の傾向・推移の集計（`match_history.json`）と技の実測は残ります。
- **傾向・推移**: よく当たる相手キャラ（名前の無い記録でケン対豪鬼ばかり、など）を自分のキャラと誤って判定し、
  その試合を「どちらが自分か判定できず除外」にしていた問題を直しました。
- **オンライン対戦（Live 版）**: 両者の名前と自分が操作した側を記録するようにしました。ミラー戦も含めて、名前か操作した側で
  自分の試合として集計します。この更新より前に記録した試合は、これまでどおり使用キャラから推定します。
- **見てから反応できた場面**: 実測した技は実測のリーチだけで判定するようにしました。これまでは公式の技の目安のリーチでも判定していたため、
  届かない技（対空のしゃがみ強Pなど）を「見てから間に合う」と出すことがありました。
  同じ相手の技を見てからインパクトでも確定する場面は、備考に「インパクトでも確定（余裕 ○F）」と書き添えます。
  飛び道具を2発続けて撃った場面（波動拳・豪波動拳の2連発など）は、別々の技として扱うようにしました。これまでは2発目を1発目の続きとみなしていたため、
  相手がもう1発撃ったから当たるだけのインパクトを、余裕 40〜60F の「確定」と出していました。
- **被弾の原因**: 打撃が当たってから演出に入る SA・CA（神龍烈破など）を「投げられた」にしないようにしました。
  「投げられた」は投げ（通常投げ・コマンド投げ。瞬獄殺を含む）だけです。

## What's new in 1.3.0-beta / 1.3.0-beta の変更点

- **Timeline and training**: filterable match timelines with damage moments, cross-match trends and a JSON training list.
- **Capture compatibility**: reads frame counters directly from `via.sfix`, avoiding fixed values reported on some setups.
- **Reads**: after a move that leaves the opponent minus on block, did they stop, or continue with a special/super cancel or the next hit of a target combo?
  The new "Reads" table shows how each of these went (reads lost = you pressed and got crushed), with the opponent's tendency per move.
  Delayed strings (the opponent was plus and delayed the next hit) are listed here too. Also in the timeline, trends and the training list.
- **Reactable moments**: for each opponent move (including cancels and follow-ups), how many frames after it started you could still press in time,
  graded by human reaction time (easy ≥ 22F / reactable ≥ 18F / hard ≥ 15F; 2F stricter online). Two tables: moves you could stop with a button on reaction,
  and moments where **Drive Impact on reaction was guaranteed**. Gap rows also say whether the gap can be reacted to. Thresholds: `reaction_frames`, `reaction_live_extra`.
- **Drive Impact on reaction** uses the official damage and notes: moments are not listed when an armored hit has **armor break**, when the recoverable (white)
  damage taken through armor would KO you, or when the opponent's move has **its own armor**. Armored hits include the ones that would have hit you if you had pressed it.
  If you hit the opponent with something else first, the moment is shown as "Stopped it another way".
- **Gaps**: a gap that only exists because the opponent delayed the next move is no longer reported as "interruptible".
- **Move names** are identified more reliably (total frames, gauge use and startup), and the blocked move is shown when the opponent re-presses during blockstun.
- `framedata.json` now has active / recovery / advantage, damage, armor break and armor from the official site; the zips include the files to rebuild it (`tools/`).
- The trends data is rebuilt once on the first start after updating (about 0.5 s per match).

- **タイムライン・練習リスト**: 被弾を含む試合の場面を絞り込めるタイムライン、試合をまたいだ傾向・推移、トレモ用の練習リスト（JSON）を追加しました。
- **記録の互換性**: `via.sfix` からフレーム値を直接取得し、一部の環境で値が固定される問題を回避します。
- **読み合い**: ガードさせて相手が不利になる技から、相手が止めたか、必殺技・SA へのキャンセルやターゲットコンボの次の段で続けたか。
  新しい「読み合い」の表に結果（打ち返して潰された＝読み負け など）と、技ごとの相手の傾向を出します。相手有利で次の技を遅らせた「遅らせ」もここに出します。
  タイムライン・傾向・練習リストにも入ります。
- **見てから反応できた場面**: 相手の技（キャンセル・派生を含む）が始まってから、何F 以内に押せば間に合ったか（余裕F）を、人の反応速度の目安
  （見てから余裕 22F〜／間に合う 18F〜／頑張れば 15F〜。オンラインは 2F 厳しく）で出します。「見てから技で止められた」と「**見てからインパクトが確定した**」の2つの表です。
  連携の隙間の表にも、見てから間に合うかを出します。目安は `reaction_frames`・`reaction_live_extra` で変えられます。
- **見てからインパクト** は公式のダメージ・備考を使います。アーマーで受ける攻撃に **アーマーブレイク** がある・アーマーで受けた白ダメージで体力が無くなる・
  相手の技に **アーマー** がある場面は出しません。アーマーで受ける攻撃には、押していたら当たっていた攻撃も数えます。ほかの技を先に当てていた場面は「ほかの技で止めた」と出します。
- **連携の隙間**: 相手が次の技を遅らせただけで空いた隙間を「割り込めた」と出さなくなりました。
- **技名** の特定を改善しました（全体F・ゲージ使用・発生）。ガード硬直中に相手が技を出し直したときは、ガードした技を表示します。
- `framedata.json` に公式サイトの持続・硬直・硬直差、ダメージ、アーマーブレイク・アーマーを追加しました。作り直すためのファイルも zip の `tools/` に入れています。
- 更新後の最初の起動で、傾向・推移の集計を一度作り直します（1試合 0.5 秒ほど）。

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
