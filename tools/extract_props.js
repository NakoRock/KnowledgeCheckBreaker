// Builds tools/raw_props.txt (damage / armor break / the move's own armor, in the same order as tools/raw/<character>.txt).
// 技の性質のファイル tools/raw_props.txt を作る（キャラごとに1行。並びは tools/raw/<キャラ>.txt と同じ）。
// 見てからインパクトの判定に使う（アーマーで受けたときのダメージ・アーマーブレイク属性・相手の技のアーマー）。
//
//   1. ブラウザで https://www.streetfighter.com/6/ja-jp/character/<キャラ>/frame を開く（どのキャラでもよい）
//   2. F12 → Console にこのファイルの中身を貼り付けて Enter（全キャラのページを読み込んで、まとめて作る）
//   3. コピーされた内容で tools/raw_props.txt を上書き保存
//   4. python tools/build_framedata.py   （raw と並び・ハッシュが一致したキャラだけ使う）
//
// 各行: slug|技数|raw のハッシュ:技,技,…
// 各技: ダメージ（* = 公式の ※ 付き）＋ B（備考に「アーマーブレイク」）＋ A回数[@開始-終了]（備考の「アーマー判定」）
(async () => {
  const SLUGS = ["aki", "alex", "arjun", "blanka", "cammy", "chunli", "cviper", "deejay", "dhalsim", "ed", "ehonda", "elena",
    "gouki_akuma", "guile", "ingrid", "jamie", "jp", "juri", "ken", "kimberly", "lily", "luke", "mai", "manon", "marisa",
    "rashid", "ryu", "sagat", "terry", "vega_mbison", "yasmine", "zangief"];
  const CAT = { "通常技": "N", "特殊技": "U", "必殺技": "S", "スーパーアーツ": "A", "通常投げ": "T", "共通システム": "C" };
  const norm = (s) => (s || "").replace(/\s+/g, " ").trim();
  const txt = (el) => (el ? norm(el.textContent) : "");
  const EX = '[class*="frame_ex"]';
  const visible = (el) => { const k = el.cloneNode(true); k.querySelectorAll(EX).forEach((e) => e.remove()); return norm(k.textContent).replace(/\|/g, "/"); };
  const armor = (notes) => {
    const m = notes.match(/アーマー判定\s*(?:[（(]\s*(\d+)\s*回\s*[)）])?\s*[、,]?\s*(?:(\d+)\s*[-～~]\s*(\d+)\s*F)?/);
    if (!m) return "";
    return "A" + (m[1] || "1") + (m[2] ? "@" + m[2] + "-" + m[3] : "");
  };
  const out = [];
  for (const slug of SLUGS) {
    const html = await fetch(`/6/ja-jp/character/${slug}/frame`).then((r) => r.text());
    const doc = new DOMParser().parseFromString(html, "text/html");
    let cat = "";
    const lines = [], props = [];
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
      const notes = txt(c[14]);
      props.push(visible(c[7]).replace(/※/g, "*") + (/アーマーブレイク/.test(notes) ? "B" : "") + armor(notes));
    }
    const s = lines.join("\n");
    let h = 0x811c9dc5;
    for (let i = 0; i < s.length; i++) { h ^= s.charCodeAt(i); h = Math.imul(h, 0x01000193) >>> 0; }
    out.push(`${slug}|${props.length}|${h.toString(16)}:${props.join(",")}`);
  }
  const text = out.join("\n") + "\n";
  try { copy(text); console.log("コピーしました"); } catch (e) { console.log(text); }
  return text;
})();
