// Builds tools/raw_en/<character>.txt (English move names in the same order as tools/raw/<character>.txt).
// 英語の技名ファイル tools/raw_en/<キャラ>.txt を作る（tools/raw/<キャラ>.txt と同じ並び）。
//
//   1. Open the character's frame data page, e.g. https://www.streetfighter.com/6/en-us/character/<character>/frame
//      （ja-jp でも en-us でもよい。<character> は ryu, chunli, gouki_akuma など tools/raw のファイル名と同じ）
//   2. F12 → Console, paste this file and press Enter (it loads the ja-jp and en-us pages in the background and lines them up)
//   3. Overwrite tools/raw_en/<character>.txt with the copied text
//   4. python tools/build_framedata.py   (English names are used only if the order matches tools/raw — it checks the hash)
(async () => {
  const p = location.pathname.split("/");
  const slug = p[p.length - 2];
  const rows = async (lang) => {
    const f = document.createElement("iframe");
    f.style.cssText = "position:fixed;left:-3000px;width:1200px;height:800px";
    f.src = `/6/${lang}/character/${slug}/frame`;
    document.body.appendChild(f);
    let doc = null;
    for (let i = 0; i < 120; i++) {
      await new Promise((r) => setTimeout(r, 250));
      try { doc = f.contentDocument; if (doc && doc.querySelectorAll("table tr").length > 20 && doc.querySelector("table tr td")) break; } catch (e) {}
    }
    await new Promise((r) => setTimeout(r, 400));
    const t = (e) => (e ? e.innerText.replace(/\s+/g, " ").trim() : "");
    const out = [];
    const table = doc && doc.querySelector("table");
    if (table) for (const row of table.querySelectorAll("tr")) {
      const c = [...row.children];
      if (c.length === 1) { out.push({ hdr: t(c[0]) }); continue; }
      if (c.length < 8 || c[0].tagName === "TH") continue;
      out.push({ name: t(c[0].querySelector("span") || c[0]), st: t(c[1]), rec: t(c[3]) });
    }
    f.remove();
    return out;
  };
  const CAT = { "通常技": "N", "特殊技": "U", "必殺技": "S", "スーパーアーツ": "A", "通常投げ": "T", "共通システム": "C" };
  const ja = await rows("ja-jp"), en = await rows("en-us");
  if (ja.length !== en.length) { console.log(`Row count differs (ja ${ja.length} / en ${en.length}). Try again later.`); return; }
  let cat = "", lines = [], names = [];
  for (let i = 0; i < ja.length; i++) {
    const a = ja[i], b = en[i];
    if (a.hdr !== undefined) {
      if (b.hdr === undefined) { console.log("Section headers do not line up. Try again later."); return; }
      cat = CAT[a.hdr] || "?" + a.hdr; continue;
    }
    if (cat === "C") continue;
    if (!a.st || a.rec.startsWith("着地後") || a.name.startsWith("[")) continue; // extract_framedata.js と同じ除外
    lines.push(cat + "|" + a.name + "|" + a.st);
    names.push(b.name);
  }
  const s = lines.join("\n");
  let h = 0x811c9dc5;
  for (let i = 0; i < s.length; i++) { h ^= s.charCodeAt(i); h = Math.imul(h, 0x01000193) >>> 0; }
  const fileText = `# ${slug}|${names.length}|${h.toString(16)}\n${names.join("\n")}\n`;
  try { copy(fileText); console.log(`Copied: tools/raw_en/${slug}.txt (${names.length} moves)`); } catch (e) { console.log(fileText); }
  return fileText;
})();
