// Builds tools/raw_frames/<character>.txt (active / recovery / hit / block columns in the same order as tools/raw/<character>.txt).
// 動作フレームのファイル tools/raw_frames/<キャラ>.txt を作る（tools/raw/<キャラ>.txt と同じ並び）。
// 技名の照合に使う（発生Fが同じ技を、全体F＝持続の終わり＋硬直 で見分ける）。
//
//   1. ブラウザで https://www.streetfighter.com/6/ja-jp/character/<キャラ>/frame を開く
//   2. F12 → Console にこのファイルの中身を貼り付けて Enter
//   3. コピーされた内容で tools/raw_frames/<キャラ>.txt を上書き保存
//   4. python tools/build_framedata.py   （raw と並びが一致したときだけ使う。1行目に raw と同じハッシュ）
//
// 各行: 持続|硬直|ヒット時の硬直差|ガード時の硬直差|持続の内訳（公式の表の文字のまま。空欄は空）
// 持続の欄には、クリックで開く内訳（多段技の「6-8,9-15」など）が隠れているので、表示される値と分けて保存する。
(async () => {
  for (let i = 0; i < 40 && !document.querySelector("table tr td"); i++) await new Promise((r) => setTimeout(r, 250));
  const CAT = { "通常技": "N", "特殊技": "U", "必殺技": "S", "スーパーアーツ": "A", "通常投げ": "T", "共通システム": "C" };
  const norm = (s) => (s || "").replace(/\s+/g, " ").trim();
  const txt = (el) => (el ? norm(el.innerText) : "");
  const EX = '[class*="frame_ex"]';
  const visible = (el) => { const k = el.cloneNode(true); k.querySelectorAll(EX).forEach((e) => e.remove()); return norm(k.textContent).replace(/\|/g, "/"); };
  const detail = (el) => norm([...el.querySelectorAll(EX)].map((e) => e.textContent).join(" ")).replace(/\|/g, "/");
  let cat = "";
  const lines = [], frames = [];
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
    frames.push([visible(c[2]), visible(c[3]), visible(c[4]), visible(c[5]), detail(c[2])].join("|"));
  }
  const s = lines.join("\n");
  let h = 0x811c9dc5;
  for (let i = 0; i < s.length; i++) { h ^= s.charCodeAt(i); h = Math.imul(h, 0x01000193) >>> 0; }
  const p = location.pathname.split("/");
  const slug = p[p.length - 2];
  const fileText = `# ${slug}|${frames.length}|${h.toString(16)}\n${frames.join("\n")}\n`;
  try { copy(fileText); console.log(`コピーしました: tools/raw_frames/${slug}.txt（${frames.length}技）`); } catch (e) { console.log(fileText); }
  return fileText;
})();
