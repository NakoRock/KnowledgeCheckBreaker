// Builds tools/raw_notes.txt (the "notes" column of every move, in the same order as tools/raw/<character>.txt).
// 技の備考のファイル tools/raw_notes.txt を作る（全キャラ分。並びは tools/raw/<キャラ>.txt と同じ）。
// 無敵（完全・打撃・投げ・飛び道具・対空）と当て身の技を見分けるのに使う（被弾の原因「パナし行動を狩られた」）。
//
//   1. ブラウザで https://www.streetfighter.com/6/ja-jp/character/<キャラ>/frame を開く（どのキャラでもよい）
//   2. F12 → Console にこのファイルの中身を貼り付けて Enter（全キャラのページを読み込んで、まとめて作る）
//   3. コピーされた内容で tools/raw_notes.txt を上書き保存
//   4. python tools/build_framedata.py   （raw と並び・ハッシュが一致したキャラだけ使う）
//
// キャラごとに「# slug|技数|raw のハッシュ」の行のあと、1行1技で備考（公式の表の文字のまま。空欄は空行）。
(async () => {
  const SLUGS = ["aki", "alex", "arjun", "blanka", "cammy", "chunli", "cviper", "deejay", "dhalsim", "ed", "ehonda", "elena",
    "gouki_akuma", "guile", "ingrid", "jamie", "jp", "juri", "ken", "kimberly", "lily", "luke", "mai", "manon", "marisa",
    "rashid", "ryu", "sagat", "terry", "vega_mbison", "yasmine", "zangief"];
  const CAT = { "通常技": "N", "特殊技": "U", "必殺技": "S", "スーパーアーツ": "A", "通常投げ": "T", "共通システム": "C" };
  const norm = (s) => (s || "").replace(/\s+/g, " ").trim();
  const txt = (el) => (el ? norm(el.textContent) : "");
  // 備考は箇条ごとに要素が分かれているので、文字の切れ目に空白を入れてつなぐ
  const words = (el) => {
    if (!el) return "";
    const w = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
    const parts = [];
    while (w.nextNode()) parts.push(w.currentNode.nodeValue);
    return norm(parts.join(" ")).replace(/\|/g, "/");
  };
  const out = [];
  for (const slug of SLUGS) {
    const html = await fetch(`/6/ja-jp/character/${slug}/frame`).then((r) => r.text());
    const doc = new DOMParser().parseFromString(html, "text/html");
    let cat = "";
    const lines = [], notes = [];
    for (const row of doc.querySelector("table").querySelectorAll("tr")) {
      const c = [...row.children];
      if (c.length === 1) { cat = CAT[txt(c[0])] || "?" + txt(c[0]); continue; }
      if (c.length < 8 || c[0].tagName === "TH") continue;
      if (cat === "C") continue;
      const name = txt(c[0].querySelector("span") || c[0]);
      const st = txt(c[1]);
      const rec = txt(c[3]);
      if (!st || rec.startsWith("着地後") || name.startsWith("[")) continue; // extract_framedata.js と同じ除外
      lines.push(cat + "|" + name + "|" + st);
      notes.push(words(c[14]));
    }
    const s = lines.join("\n");
    let h = 0x811c9dc5;
    for (let i = 0; i < s.length; i++) { h ^= s.charCodeAt(i); h = Math.imul(h, 0x01000193) >>> 0; }
    out.push(`# ${slug}|${notes.length}|${h.toString(16)}`, ...notes);
  }
  const text = out.join("\n") + "\n";
  try { copy(text); console.log("コピーしました"); } catch (e) { console.log(text); }
  return text;
})();
