# Updating the official frame data (after balance patches) / 公式フレームデータの更新（バランス調整後）

1. Open the character's official frame data page (`https://www.streetfighter.com/6/ja-jp/character/<character>/frame`) in your browser
   (`<character>` is the file name in `raw/`: ryu, chunli, gouki_akuma, vega_mbison, …)
2. Press F12 → Console, paste the contents of `extract_framedata.js` and run it; overwrite `raw/<character>.txt` with the copied text
3. Still on the page, paste and run `extract_names_en.js`; overwrite `raw_en/<character>.txt` with the copied text (English move names)
4. Still on the page, paste and run `extract_commands.js`; overwrite `raw_cmd/<character>.txt` with the copied text (move commands such as `236+LP`,
   used to name moves the mod hasn't measured yet)
5. Still on the page, paste and run `extract_frames.js`; overwrite `raw_frames/<character>.txt` with the copied text (active / recovery / frame advantage)
6. Paste and run `extract_props.js` (on any character's page; it reads every character); overwrite `raw_props.txt` with the copied text
   (damage, and the armor break / armor notes, used for "Drive Impact on reaction")
7. In the `KnowledgeCheckBreaker` folder run:
   ```
   python\python.exe tools\verify_raw.py
   python\python.exe tools\build_framedata.py
   ```
   (`python\python.exe` is the bundled Python; `python` also works if you have Python installed.)
   `verify_raw.py` checks the checksum of each `raw` file. `build_framedata.py` uses the English names, commands, frames and damage/armor only when their order
   matches `raw` (otherwise it prints a message; that character's moves are then shown with Japanese names, or named from measured startup only).

The official site does not allow automated downloads, so the data is extracted from the page open in your browser.
For a new character, add its ID to `SLUGS` in `build_framedata.py`.

---

1. 変わったキャラの公式フレームデータページ（`https://www.streetfighter.com/6/ja-jp/character/<キャラ>/frame`）をブラウザで開く
2. F12 → Console に `extract_framedata.js` の中身を貼り付けて実行 → コピーされた内容で `raw/<キャラ>.txt` を上書き
3. 同じページで `extract_names_en.js` を貼り付けて実行 → コピーされた内容で `raw_en/<キャラ>.txt`（英語の技名）を上書き
4. 同じページで `extract_commands.js` を貼り付けて実行 → コピーされた内容で `raw_cmd/<キャラ>.txt`（`236+LP` のようなコマンド。まだ実測していない技の名前付けに使う）を上書き
5. 同じページで `extract_frames.js` を貼り付けて実行 → コピーされた内容で `raw_frames/<キャラ>.txt`（持続・硬直・硬直差）を上書き
6. `extract_props.js` を貼り付けて実行（どのキャラのページでもよい。全キャラ分をまとめて読みます）→ コピーされた内容で `raw_props.txt`（ダメージと、備考のアーマーブレイク属性・アーマー判定。見てからインパクトの判定に使う）を上書き
7. `KnowledgeCheckBreaker` フォルダで `python\python.exe tools\verify_raw.py` → `python\python.exe tools\build_framedata.py` を実行（`python\python.exe` は同梱の Python。Python を入れていれば `python` でも可）

`build_framedata.py` は、英語名・コマンド・動作フレーム・ダメージとアーマーの並びが `raw` と一致したときだけそれらを使います（一致しなければメッセージを出し、そのキャラは日本語名で表示されるか、実測の発生Fだけで技名を付けます）。
公式サイトはスクリプトからの自動取得を受け付けていないため、ブラウザで開いて取り出す手順にしています。
新キャラが追加された場合は `build_framedata.py` の `SLUGS` にキャラIDを足してください。
