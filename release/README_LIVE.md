# Knowledge Check Breaker — Live edition v__LIVE_VERSION__

日本語は下にあります。

This edition can also record **online matches** (Ranked, Casual, Battle Hub/Custom Room) while you play,
so you don't have to watch the replay afterwards. Everything else is the same as the standard edition (see README.md).

## Read this first
- **The official REFramework unloads Lua scripts during online matches** ("Online match detected. Scripts will not be loaded.").
  With the official REFramework this edition behaves exactly like the standard one: online matches are not recorded.
  Recording online needs a REFramework build without that restriction. This mod does not include or link one.
- **Use at your own risk.** Running scripts in online matches may break CAPCOM's terms of service and could get your account banned.
  The REFramework restriction exists for that reason.
- **Nothing is shown during a match.** The script only records frame data. The report is made after the match ends.
  It does not change gameplay or give any in-match information.

## Turning it on
1. Install it the same way as the standard edition (README.md).
2. In game, press **Insert** → Script Generated UI → **Knowledge Check Breaker (Live)**.
3. Tick **"Record online matches (Ranked / Casual / Room)"**. It is off by default and the choice is remembered.
   "Current match" in the same menu shows Replay / Online match / Offline, and "(not recorded)" when an online match is skipped.

## Differences in live reports
- **The game keeps focus**: after an online match the browser is not brought to the front. Keep the report list
  (it opens when `start_watch.bat` starts) open in your browser; it switches to the new report by itself.
- **▶ jump needs the replay**: open this match's replay from the Battle Log first, then press ▶.
  It won't jump if the characters differ from the report, but it can't tell apart another match with the same characters
  (live recordings have no replay ID).
- **Both players are analyzed**: player names aren't available during the match, so `my_names` can't pick your side.
- **Rollback**: a few frames can differ from the replay. For an exact result, play the replay and record it again
  (that creates a separate report).

---

# Knowledge Check Breaker — Live 版 v__LIVE_VERSION__

**オンライン対戦（ランクマッチ・カジュアル・バトルハブ／カスタムルーム）を、対戦しながら記録できる版**です。
試合後にリプレイを再生しなくてもレポートが作られます。それ以外は通常版と同じです（README_JA.md を参照）。

## 最初に読んでください
- **公式の REFramework は、オンライン対戦中に Lua スクリプトを止めます**（「Online match detected. Scripts will not be loaded.」）。
  公式の REFramework で使う限り、この版も通常版と同じで、オンライン対戦は記録されません。
  オンライン対戦を記録するには、この制限を外した REFramework が必要です。このMODには含まれておらず、入手先も案内していません。
- **自己責任で使ってください。** オンライン対戦中にスクリプトを動かすことは、カプコンの利用規約に反し、アカウント停止の対象になるおそれがあります。
  REFramework の制限はそのためにあります。
- **試合中は何も表示しません。** 記録するだけで、レポートは試合が終わってから作られます。ゲームの動きを変えたり、試合中に情報を出したりはしません。

## 有効にする
1. 通常版と同じように導入します（README_JA.md）。
2. ゲーム内で **Insert** キー → Script Generated UI → **Knowledge Check Breaker (Live)** を開きます。
3. **「オンライン対戦も記録する（ランクマッチ・カジュアル・ルーム）」** にチェックします。既定はオフで、選んだ設定は次回以降も残ります。
   同じメニューの「いまの試合」に リプレイ／オンライン対戦／オフライン が表示され、記録しなかったオンライン対戦には「（記録しない）」と出ます。

## オンライン対戦のレポートの違い
- **ゲームの画面のまま**: オンライン対戦のあとはブラウザを前に出しません。`start_watch.bat` を起動したときに開くレポート一覧を、
  ブラウザで開いたままにしておいてください。新しいレポートに自動で切り替わります。
- **▶ はリプレイを開いてから**: 対戦履歴からこの試合のリプレイを開いてから ▶ を押してください。
  キャラがレポートの試合と違うときは移動しません。ただ、同じキャラ同士の別の試合は見分けられません（オンライン対戦中の記録にはリプレイIDが無いため）。
- **両プレイヤーを解析します**: 対戦中はプレイヤー名が取れないため、`my_names` で自分の側を選べません。
- **ロールバック**: 通信の巻き戻しで数フレームずれることがあります。正確に見たい試合は、リプレイを再生して記録し直してください（別のレポートになります）。
