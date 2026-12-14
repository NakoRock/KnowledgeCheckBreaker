// 公式フレームデータページから tools/raw/<キャラ>.txt の中身を作る（アップデートでフレームが変わったとき用）。
//
//   1. ブラウザで https://www.streetfighter.com/6/ja-jp/character/<キャラ>/frame を開く
//      （<キャラ> は ryu, chunli, gouki_akuma, vega_mbison など。tools/raw のファイル名と同じ）
//   2. F12 → Console にこのファイルの中身を貼り付けて Enter
//   3. クリップボードにコピーされた内容で tools/raw/<キャラ>.txt を上書き保存
//   4. python tools/verify_raw.py   （OK と出れば貼り付けミスなし）
//   5. python tools/build_framedata.py   （analyzer/framedata.json を作り直す）
(async () => {
  for (let i = 0; i < 40 && !document.querySelector("table tr td"); i++) await new Promise((r) => setTimeout(r, 250));
  const CAT = { "通常技": "N", "特殊技": "U", "必殺技": "S", "スーパーアーツ": "A", "通常投げ": "T", "共通システム": "C" };
  const txt = (el) => (el ? el.innerText.replace(/\s+/g, " ").trim() : "");
  let cat = "";
  const out = [];
  for (const row of document.querySelector("table").querySelectorAll("tr")) {
    const c = [...row.children];
    if (c.length === 1) { cat = CAT[txt(c[0])] || "?" + txt(c[0]); continue; }
    if (c.length < 8 || c[0].tagName === "TH") continue;
    if (cat === "C") continue;
    const name = txt(c[0].querySelector("span") || c[0]);
    const st = txt(c[1]);
    const rec = txt(c[3]);
    if (!st || rec.startsWith("着地後") || name.startsWith("[")) continue; // 発生なし・空中技・状態限定を除く
    out.push(cat + "|" + name + "|" + st);
  }
  const s = out.join("\n");
  let h = 0x811c9dc5;
  for (let i = 0; i < s.length; i++) { h ^= s.charCodeAt(i); h = Math.imul(h, 0x01000193) >>> 0; }
  const p = location.pathname.split("/");
  const slug = p[p.length - 2];
  const fileText = `# ${slug}|${document.title.split(/\s/)[0]}|${out.length}|${h.toString(16)}\n${s}\n`;
  try { copy(fileText); console.log(`コピーしました: tools/raw/${slug}.txt（${out.length}技）`); } catch (e) { console.log(fileText); }
  return fileText;
})();
