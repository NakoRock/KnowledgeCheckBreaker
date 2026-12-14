// Builds tools/raw_cmd/<character>.txt (move commands in the same order as tools/raw/<character>.txt).
// コマンドのファイル tools/raw_cmd/<キャラ>.txt を作る（tools/raw/<キャラ>.txt と同じ並び）。
// 技名の照合に使う（例: ゲーム内部の ATK_4HK → コマンド「4+HK」の特殊技、SPA_236K_L → 「236+LK」の必殺技）。
//
//   1. ブラウザで https://www.streetfighter.com/6/ja-jp/character/<キャラ>/frame を開く
//   2. F12 → Console にこのファイルの中身を貼り付けて Enter
//   3. コピーされた内容で tools/raw_cmd/<キャラ>.txt を上書き保存
//   4. python tools/build_framedata.py   （raw と並びが一致したときだけ使う。1行目に raw と同じハッシュ）
//
// コマンドの書き方: テンキー表記の方向（5 = ニュートラル）、+ = 同時、> = 続けて入力、/ = または、
// [4] / [2] = 溜め、360 = 一回転。LP/MP/HP/LK/MK/HK = 各ボタン、P/K = 強さ不問（OD は PP / KK）。読めないアイコンは ?<ファイル名>。
(async () => {
  for (let i = 0; i < 40 && !document.querySelector("table tr td"); i++) await new Promise((r) => setTimeout(r, 250));
  const CAT = { "通常技": "N", "特殊技": "U", "必殺技": "S", "スーパーアーツ": "A", "通常投げ": "T", "共通システム": "C" };
  const ICON = {
    "key-u": "8", "key-ur": "9", "key-r": "6", "key-dr": "3", "key-d": "2", "key-dl": "1", "key-l": "4", "key-ul": "7",
    "key-nutral": "5", "key-neutral": "5", "key-lc": "[4]", "key-dc": "[2]", "key-circle": "360",
    "key-plus": "+", "key-or": "/", "arrow_3": ">",
    "icon_punch_l": "LP", "icon_punch_m": "MP", "icon_punch_h": "HP", "icon_punch": "P",
    "icon_kick_l": "LK", "icon_kick_m": "MK", "icon_kick_h": "HK", "icon_kick": "K",
  };
  const txt = (el) => (el ? el.innerText.replace(/\s+/g, " ").trim() : "");
  let cat = "";
  const lines = [], cmds = [];
  for (const row of document.querySelector("table").querySelectorAll("tr")) {
    const c = [...row.children];
    if (c.length === 1) { cat = CAT[txt(c[0])] || "?" + txt(c[0]); continue; }
    if (c.length < 8 || c[0].tagName === "TH") continue;
    if (cat === "C") continue;
    const name = txt(c[0].querySelector("span") || c[0]);
    const st = txt(c[1]);
    const rec = txt(c[3]);
    if (!st || rec.startsWith("着地後") || name.startsWith("[")) continue; // extract_framedata.js と同じ除外
    lines.push(cat + "|" + name + "|" + st);
    const cmd = [...c[0].querySelectorAll("img")].map((im) => {
      const f = (im.getAttribute("src") || "").split("/").pop().replace(/\.\w+$/, "");
      return f in ICON ? ICON[f] : "?" + f;
    }).join("");
    cmds.push(cmd);
  }
  const s = lines.join("\n");
  let h = 0x811c9dc5;
  for (let i = 0; i < s.length; i++) { h ^= s.charCodeAt(i); h = Math.imul(h, 0x01000193) >>> 0; }
  const p = location.pathname.split("/");
  const slug = p[p.length - 2];
  const fileText = `# ${slug}|${cmds.length}|${h.toString(16)}\n${cmds.join("\n")}\n`;
  try { copy(fileText); console.log(`コピーしました: tools/raw_cmd/${slug}.txt（${cmds.length}技）`); } catch (e) { console.log(fileText); }
  return fileText;
})();
