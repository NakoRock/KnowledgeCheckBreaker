// Builds every official-data file at once (for balance patches): tools/raw, raw_frames, raw_cmd, raw_en, raw_props.txt, raw_notes.txt.
// 公式フレームデータの元ファイルを全キャラ・全項目まとめて作る（キャラクター調整のアップデート用）。
// extract_framedata / frames / commands / names_en / props / notes .js を全キャラ分まとめて実行するのと同じ内容。
//
//   1. ブラウザで https://www.streetfighter.com/6/ja-jp/character/ryu/frame を開く（どのキャラでもよい）
//   2. F12 → Console にこのファイルの中身を貼り付けて Enter（全キャラの日本語・英語ページを読み込む。1〜2分かかる）
//   3. 「コピーしました」と出たら、コピーされた内容を tools/bundle.txt に保存して
//      python tools/apply_bundle.py tools/bundle.txt   （各ファイルに振り分けて、チェックサムを確認する）
//   4. python tools/build_framedata.py
//
// 出力: 「@@ <ファイル名>」の行のあとにそのファイルの中身。
(async () => {
  const SLUGS = ["aki", "alex", "arjun", "blanka", "cammy", "chunli", "cviper", "deejay", "dhalsim", "ed", "ehonda", "elena",
    "gouki_akuma", "guile", "ingrid", "jamie", "jp", "juri", "ken", "kimberly", "lily", "luke", "mai", "manon", "marisa",
    "rashid", "ryu", "sagat", "terry", "vega_mbison", "yasmine", "zangief"];
  const CAT = { "通常技": "N", "特殊技": "U", "必殺技": "S", "スーパーアーツ": "A", "通常投げ": "T", "共通システム": "C" };
  const ICON = {
    "key-u": "8", "key-ur": "9", "key-r": "6", "key-dr": "3", "key-d": "2", "key-dl": "1", "key-l": "4", "key-ul": "7",
    "key-nutral": "5", "key-neutral": "5", "key-lc": "[4]", "key-dc": "[2]", "key-circle": "360",
    "key-plus": "+", "key-or": "/", "arrow_3": ">",
    "icon_punch_l": "LP", "icon_punch_m": "MP", "icon_punch_h": "HP", "icon_punch": "P",
    "icon_kick_l": "LK", "icon_kick_m": "MK", "icon_kick_h": "HK", "icon_kick": "K",
  };
  const norm = (s) => (s || "").replace(/\s+/g, " ").trim();
  const txt = (el) => (el ? norm(el.textContent) : "");
  const EX = '[class*="frame_ex"]';
  const visible = (el) => { const k = el.cloneNode(true); k.querySelectorAll(EX).forEach((e) => e.remove()); return norm(k.textContent).replace(/\|/g, "/"); };
  const detail = (el) => norm([...el.querySelectorAll(EX)].map((e) => e.textContent).join(" ")).replace(/\|/g, "/");
  const words = (el) => {
    if (!el) return "";
    const w = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
    const parts = [];
    while (w.nextNode()) parts.push(w.currentNode.nodeValue);
    return norm(parts.join(" ")).replace(/\|/g, "/");
  };
  const armor = (notes) => {
    const m = notes.match(/アーマー判定\s*(?:[（(]\s*(\d+)\s*回\s*[)）])?\s*[、,]?\s*(?:(\d+)\s*[-～~]\s*(\d+)\s*F)?/);
    if (!m) return "";
    return "A" + (m[1] || "1") + (m[2] ? "@" + m[2] + "-" + m[3] : "");
  };
  const hash = (s) => {
    let h = 0x811c9dc5;
    for (let i = 0; i < s.length; i++) { h ^= s.charCodeAt(i); h = Math.imul(h, 0x01000193) >>> 0; }
    return h.toString(16);
  };
  const page = async (lang, slug) => {
    const html = await fetch(`/6/${lang}/character/${slug}/frame`).then((r) => r.text());
    return new DOMParser().parseFromString(html, "text/html");
  };
  // 表の行（見出し行は {hdr}、技の行は列の一覧）
  const rows = (doc) => {
    const out = [];
    const table = doc.querySelector("table");
    if (table) for (const row of table.querySelectorAll("tr")) {
      const c = [...row.children];
      if (c.length === 1) { out.push({ hdr: txt(c[0]) }); continue; }
      if (c.length < 8 || c[0].tagName === "TH") continue;
      out.push({ c });
    }
    return out;
  };
  const files = {}, notesOut = [], propsOut = [], problems = [];
  for (const slug of SLUGS) {
    const ja = await page("ja-jp", slug), en = await page("en-us", slug);
    const jr = rows(ja), er = rows(en);
    const enOk = jr.length === er.length && jr.every((r, i) => (r.hdr === undefined) === (er[i].hdr === undefined));
    if (!enOk) problems.push(`${slug}: 英語ページの行が日本語ページと揃わないので英語名は更新しません`);
    let cat = "";
    const lines = [], frames = [], cmds = [], names = [], props = [], notes = [];
    jr.forEach((r, i) => {
      if (r.hdr !== undefined) { cat = CAT[r.hdr] || "?" + r.hdr; return; }
      if (cat === "C") return;
      const c = r.c;
      const name = txt(c[0].querySelector("span") || c[0]);
      const st = txt(c[1]);
      const rec = txt(c[3]);
      if (!st || rec.startsWith("着地後") || name.startsWith("[")) return; // 発生なし・空中技・状態限定を除く
      lines.push(cat + "|" + name + "|" + st);
      frames.push([visible(c[2]), visible(c[3]), visible(c[4]), visible(c[5]), detail(c[2])].join("|"));
      cmds.push([...c[0].querySelectorAll("img")].map((im) => {
        const f = (im.getAttribute("src") || "").split("/").pop().replace(/\.\w+$/, "");
        return f in ICON ? ICON[f] : "?" + f;
      }).join(""));
      if (enOk) { const e = er[i].c; names.push(txt(e[0].querySelector("span") || e[0])); }
      const n = txt(c[14]);
      props.push(visible(c[7]).replace(/※/g, "*") + (/アーマーブレイク/.test(n) ? "B" : "") + armor(n));
      notes.push(words(c[14]));
    });
    if (!lines.length) { problems.push(`${slug}: 表が読めませんでした`); continue; }
    const h = hash(lines.join("\n"));
    const jname = (ja.title || "").split(/\s/)[0];
    files[`raw/${slug}.txt`] = `# ${slug}|${jname}|${lines.length}|${h}\n${lines.join("\n")}\n`;
    files[`raw_frames/${slug}.txt`] = `# ${slug}|${frames.length}|${h}\n${frames.join("\n")}\n`;
    files[`raw_cmd/${slug}.txt`] = `# ${slug}|${cmds.length}|${h}\n${cmds.join("\n")}\n`;
    if (enOk) files[`raw_en/${slug}.txt`] = `# ${slug}|${names.length}|${h}\n${names.join("\n")}\n`;
    propsOut.push(`${slug}|${props.length}|${h}:${props.join(",")}`);
    notesOut.push(`# ${slug}|${notes.length}|${h}`, ...notes);
    console.log(`${slug}: ${lines.length}技`);
  }
  files["raw_props.txt"] = propsOut.join("\n") + "\n";
  files["raw_notes.txt"] = notesOut.join("\n") + "\n";
  const text = Object.entries(files).map(([k, v]) => `@@ ${k}\n${v}`).join("");
  problems.forEach((p) => console.warn(p));
  try { copy(text); console.log(`コピーしました（${Object.keys(files).length} ファイル）`); } catch (e) { console.log(text); }
  return text;
})();
