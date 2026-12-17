"""tools/raw/*.txt（公式フレームデータから抜き出した 分類|技名|発生）から analyzer/framedata.json を作る。
tools/raw_en/*.txt（同じ並びの英語の技名）があれば、各技に name_en を付ける。
tools/raw_cmd/*.txt（同じ並びのコマンド。extract_commands.js で作る）があれば、各技に cmd を付ける。
tools/raw_frames/*.txt（同じ並びの 持続|硬直|ヒット|ガード|持続の内訳。extract_frames.js で作る）があれば、
各技に active / recovery / hit / block と、全体F（total。持続の終わり＋硬直＋着地後）を付ける。
tools/raw_props.txt（キャラごとに1行。extract_props.js で作る）があれば、各技に damage（ダメージ）と、
備考から armor_break（アーマーブレイク属性）・armor（その技自身のアーマー: hits 回数、from-to 有効なF）を付ける。
tools/raw_notes.txt（全キャラの備考。extract_notes.js で作る）があれば、備考から invuln（無敵の種類: full / strike / throw /
projectile / anti_air / low）と counter（当て身）を付ける。

  python tools/build_framedata.py
  python tools/build_framedata.py --patch 20261217   （キャラクター調整の後。前の framedata.json と比べて、
      フレームが変わった技・新しい技に patched を付ける。解析ツールはその技の調整前の実測を捨てて測り直す）

各技について「確反に使える候補か」「ゲージが要るか」「リーチの目安」を付ける。
判定ルールはこのファイルの classify() にまとめてある。
"""
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from verify_raw import check  # noqa: E402

RAW_DIR = os.path.join(HERE, "raw")
RAW_EN_DIR = os.path.join(HERE, "raw_en")  # 英語版ページの技名（raw と同じ並び。1行目にrawのハッシュ）
RAW_CMD_DIR = os.path.join(HERE, "raw_cmd")  # コマンド（raw と同じ並び。1行目にrawのハッシュ）
RAW_FRAMES_DIR = os.path.join(HERE, "raw_frames")  # 持続・硬直・硬直差（raw と同じ並び。1行目にrawのハッシュ）
RAW_PROPS = os.path.join(HERE, "raw_props.txt")  # ダメージ・アーマーブレイク・アーマー（キャラごとに「slug|技数|raw のハッシュ:技,技,…」）
RAW_NOTES = os.path.join(HERE, "raw_notes.txt")  # 備考（キャラごとに「# slug|技数|raw のハッシュ」の行のあと1行1技）
OUT = os.path.join(HERE, "..", "analyzer", "framedata.json")
SOURCE = "https://www.streetfighter.com/6/ja-jp/character/<slug>/frame"

# 公式サイトのURL名 → ゲーム内キャラID / 英語名
SLUGS = {
    "ryu": (1, "Ryu"), "luke": (2, "Luke"), "kimberly": (3, "Kimberly"), "chunli": (4, "Chun-Li"),
    "manon": (5, "Manon"), "zangief": (6, "Zangief"), "jp": (7, "JP"), "dhalsim": (8, "Dhalsim"),
    "cammy": (9, "Cammy"), "ken": (10, "Ken"), "deejay": (11, "Dee Jay"), "lily": (12, "Lily"),
    "aki": (13, "AKI"), "rashid": (14, "Rashid"), "blanka": (15, "Blanka"), "juri": (16, "Juri"),
    "marisa": (17, "Marisa"), "guile": (18, "Guile"), "ed": (19, "Ed"), "ehonda": (20, "E Honda"),
    "jamie": (21, "Jamie"), "gouki_akuma": (22, "Akuma"), "sagat": (25, "Sagat"),
    "vega_mbison": (26, "M Bison"), "terry": (27, "Terry"), "mai": (28, "Mai"), "elena": (29, "Elena"),
    "cviper": (30, "C.Viper"), "alex": (31, "Alex"), "ingrid": (32, "Ingrid"), "yasmine": (33, "Yasmine"),
    "arjun": (34, "Arjun"),
}

# 確反の始動に使えない技（連携の途中、条件付き、溜め版など）
EXCLUDE = [
    (re.compile(r"[2-9２-９]段目"), "連携の2段目以降"),
    (re.compile(r"派生|追撃"), "派生技"),
    (re.compile(r"ホールド|Lv[23]|（Lv[23]）|\(Lv[23]\)"), "溜め・強化版"),
    (re.compile(r"ジャスト|失敗版|当身|射出"), "条件付き"),
    (re.compile(r"^【"), "状態限定"),
    (re.compile(r"中に|後に|時に"), "状態限定"),
]

# リーチの目安（両者の中心間距離、2.0 ≒ トレモ1マス）。公式データに無いので種類ごとの概算値。
REACH = {
    "N_弱": 1.6, "N_中": 2.1, "N_強": 2.5,
    "U": 2.2,
    "S_fast": 1.8,   # 発生9F以下の必殺技（昇龍系・投げ系が多い）
    "S": 2.6,
    "T": 1.2,        # 通常投げ
    "A": 3.0,
}


def parse_startup(s: str):
    m = re.match(r"^(\d+)", s)
    if not m or "※" in s:
        return None
    return int(m.group(1))


def parse_total(active: str, recovery: str):
    """全体F（技を出してから動けるようになるまで）と着地後の硬直。読めない・※付き（条件で変わる）は (None, None)。
    「全体 49」→ 49。「6-15」「28+着地後12」→ 15 + 28 + 12 = 55（着地後 12）。"""
    rec = recovery.strip().lstrip("※").strip()
    act = active.strip()
    if "※" in rec or "※" in act:
        return None, None
    m = re.fullmatch(r"全体\s*(\d+)", rec)
    if m:
        return int(m.group(1)), None
    m = re.fullmatch(r"(\d+)(?:\+着地後(\d+))?", rec)
    a = re.fullmatch(r"(\d+)(?:\s*-\s*(\d+))?", act)
    if not m or not a:
        return None, None
    land = int(m.group(2)) if m.group(2) else None
    return int(a.group(2) or a.group(1)) + int(m.group(1)) + (land or 0), land


def resource_of(cat: str, name: str):
    if cat == "A":
        m = re.match(r"^(SA[123]|CA)", name)
        return m.group(1) if m else "SA"
    if name.startswith("OD"):
        return "OD"
    return None


def default_reach(cat: str, name: str, startup: int) -> float:
    if cat == "N":
        for k in ("弱", "中", "強"):
            if k in name[:6]:
                return REACH["N_" + k]
        return REACH["N_中"]
    if cat == "S":
        return REACH["S_fast"] if startup <= 9 else REACH["S"]
    return REACH.get(cat, 2.0)


def classify(cat: str, name: str, startup):
    if startup is None:
        return False, "発生フレーム不明"
    for rx, why in EXCLUDE:
        if rx.search(name):
            return False, why
    return True, ""


def _load_aligned(folder: str, slug: str, raw_head: str, n: int, what: str):
    """<folder>/<slug>.txt（raw と同じ並びで1行1技）を読む。件数・ハッシュが raw と違えば None。"""
    path = os.path.join(folder, slug + ".txt")
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        head, _, body = f.read().partition("\n")
    _, cnt, h = head.lstrip("# ").split("|")
    if body.endswith("\n"):
        body = body[:-1]
    rows = body.split("\n")  # 空行（読めない技）もそのまま1技として数える
    raw_hash = raw_head.lstrip("# ").split("|")[3]
    if int(cnt) != n or len(rows) != n or h != raw_hash:
        print(f"{what}の並びが raw と一致しないため使いません: {slug}")
        return None
    return [r.strip() for r in rows]


def load_en_names(slug: str, raw_head: str, n: int):
    return _load_aligned(RAW_EN_DIR, slug, raw_head, n, "英語名")


def load_commands(slug: str, raw_head: str, n: int):
    return _load_aligned(RAW_CMD_DIR, slug, raw_head, n, "コマンド")


def load_frames(slug: str, raw_head: str, n: int):
    return _load_aligned(RAW_FRAMES_DIR, slug, raw_head, n, "動作フレーム")


_PROPS = None


def load_props(slug: str, raw_head: str, n: int):
    """raw_props.txt の slug の行。各技 = ダメージ（* = 条件つき）＋ B（アーマーブレイク）＋ A回数[@開始-終了]（その技のアーマー）。"""
    global _PROPS
    if _PROPS is None:
        _PROPS = {}
        if os.path.exists(RAW_PROPS):
            with open(RAW_PROPS, encoding="utf-8") as f:
                for line in f:
                    if ":" in line:
                        head, body = line.strip().split(":", 1)
                        _PROPS[head.split("|")[0]] = (head, body.split(","))
    if slug not in _PROPS:
        return None
    head, items = _PROPS[slug]
    _, cnt, h = head.split("|")
    if int(cnt) != n or len(items) != n or h != raw_head.lstrip("# ").split("|")[3]:
        print(f"ダメージ・アーマーの並びが raw と一致しないため使いません: {slug}")
        return None
    out = []
    for it in items:
        m = re.fullmatch(r"\*?(\d+)?[^AB]*(B)?(?:A(\d+)(?:@(\d+)-(\d+))?)?", it)
        p = {}
        if m and m.group(1):
            p["damage"] = int(m.group(1))
        if m and m.group(2):
            p["armor_break"] = True
        if m and m.group(3):
            p["armor"] = {"hits": int(m.group(3))}
            if m.group(4):
                p["armor"].update({"from": int(m.group(4)), "to": int(m.group(5))})
        out.append(p)
    return out


_NOTES = None


def load_notes(slug: str, raw_head: str, n: int):
    """raw_notes.txt の slug の備考（raw と同じ並びで1行1技）。件数・ハッシュが raw と違えば None。"""
    global _NOTES
    if _NOTES is None:
        _NOTES = {}
        if os.path.exists(RAW_NOTES):
            head, rows = None, []
            with open(RAW_NOTES, encoding="utf-8") as f:
                for line in f.read().split("\n"):
                    if line.startswith("# "):
                        if head:
                            _NOTES[head.split("|")[0]] = (head, rows)
                        head, rows = line[2:].strip(), []
                    elif head is not None:
                        rows.append(line.strip())
            if head:
                _NOTES[head.split("|")[0]] = (head, rows)
    if slug not in _NOTES:
        return None
    head, rows = _NOTES[slug]
    _, cnt, h = head.split("|")
    while len(rows) > int(cnt) and rows and rows[-1] == "":
        rows = rows[:-1]   # ファイル末尾の空行
    if int(cnt) != n or len(rows) != n or h != raw_head.lstrip("# ").split("|")[3]:
        print(f"備考の並びが raw と一致しないため使いません: {slug}")
        return None
    return rows


# 備考の「〜無敵」の種類。前から順に調べて、最初に当てはまったもの
_INVULN_KINDS = [
    ("full", re.compile(r"完全")),
    ("low", re.compile(r"足元")),                 # 「足元無敵」（ソバットなど。パナす技ではない）
    ("anti_air", re.compile(r"空中判定の打撃")),   # 「空中判定の打撃・空弾属性に対して無敵」（昇龍拳の出始め）
    ("strike_throw", re.compile(r"打撃[・、/]?投げ")),
    ("strike", re.compile(r"打撃")),
    ("throw", re.compile(r"投げ")),
    ("projectile", re.compile(r"飛び道具|弾")),
]
_COUNTER = re.compile(r"当て?身")


def parse_notes(notes: str, name: str = "") -> dict:
    """公式の備考から、その技自身の無敵（invuln: 種類の一覧）と当て身（counter）を読む。
    「1-10F 完全無敵」「1-9F 打撃・投げに対して無敵」「5-11F 飛び道具無敵」などの「無敵」ごとに、その直前の文言で種類を決める。
    「無敵にならない」、技の後（硬直終了から〜）の無敵、相手を無敵にするもの、「ヒット時のみ」の無敵は数えない。
    「足元無敵」は low、読めない種類は other。"""
    out: dict = {}
    kinds = []
    for m in re.finditer(r"無敵", notes or ""):
        after = notes[m.end():m.end() + 6]
        if after.startswith("にならない") or after.startswith("ではない"):
            continue
        # 直前の文言: 一つ前のフレーム表記（1-10F など）か区切りまで
        before = notes[max(0, m.start() - 30):m.start()]
        cut = max(before.rfind(" "), before.rfind("。"), before.rfind("※"))
        ctx = before[cut + 1:] if cut >= 0 else before
        if "無敵" in ctx:   # 「足元無敵、投げ無敵」: 前の無敵の後ろから
            ctx = ctx[ctx.rfind("無敵") + 2:]
        if re.search(r"終了から|相手を|相手が", ctx):
            continue
        # 「ヒット時のみ20-40F 完全無敵」: 当たったときだけの無敵（パナす技の無敵ではない）
        if cut >= 0 and re.search(r"ヒット時のみ[\d\-～~F]*$", before[:cut]):
            continue
        for kind, rx in _INVULN_KINDS:
            if rx.search(ctx):
                if kind == "strike_throw":
                    kinds += ["strike", "throw"]
                else:
                    kinds.append(kind)
                break
        else:
            kinds.append("full" if not ctx.strip() or re.fullmatch(r"[\d\-,F ]*", ctx) else "other")
    if kinds:
        out["invuln"] = sorted(set(kinds))
    if _COUNTER.search(notes or "") or _COUNTER.search(name or ""):
        out["counter"] = True
    return out


PATCH_KEYS = ("startup", "active", "recovery", "hit", "block", "total")


def mark_patched(chars: dict, prev: dict, patch: str | None) -> int:
    """前の framedata（prev の characters）と比べて、フレーム（PATCH_KEYS）が変わった技・新しい技に patched = patch を付ける。
    変わっていない技は前の patched を引き継ぐ（前の調整で変わった印を残す）。同名の技は何番目かで対応させる。"""
    n = 0
    for cid, c in chars.items():
        old = {}
        seen: dict = {}
        for m in (prev.get(cid) or {}).get("moves", []):
            k = (m["name"], seen.get(m["name"], 0)); seen[m["name"]] = k[1] + 1
            old[k] = m
        seen = {}
        for m in c["moves"]:
            k = (m["name"], seen.get(m["name"], 0)); seen[m["name"]] = k[1] + 1
            o = old.get(k)
            if patch and (o is None or any(o.get(x) != m.get(x) for x in PATCH_KEYS)):
                m["patched"] = patch
                n += 1
            elif o and o.get("patched"):
                m["patched"] = o["patched"]
    return n


def build(patch: str | None = None):
    prev = {}
    if os.path.exists(OUT):
        with open(OUT, encoding="utf-8") as f:
            prev = json.load(f).get("characters", {})
    chars = {}
    for slug, (cid, en) in SLUGS.items():
        path = os.path.join(RAW_DIR, slug + ".txt")
        if not os.path.exists(path):
            print(f"未取得: {slug}")
            continue
        if not check(path):
            sys.exit(f"チェックサム不一致: {path}")
        with open(path, encoding="utf-8") as f:
            head, _, body = f.read().partition("\n")
        _, jname, _, _ = head.lstrip("# ").split("|")
        lines = [l.split("|") for l in body.strip().split("\n")]
        name_count = {}
        for _, name, _ in lines:
            name_count[name] = name_count.get(name, 0) + 1
        en_names = load_en_names(slug, head, len(lines))
        cmds = load_commands(slug, head, len(lines))
        frames = load_frames(slug, head, len(lines))
        props = load_props(slug, head, len(lines))
        notes = load_notes(slug, head, len(lines))
        moves = []
        for i, (cat, name, st) in enumerate(lines):
            startup = parse_startup(st)
            ok, why = classify(cat, name, startup)
            if ok and name_count[name] > 1:
                # 同名の技が複数ある＝出す状況で性能が変わる派生技など（例: ケンの火砕蹴）
                ok, why = False, "同名の技が複数（状況限定）"
            mv = {"cat": cat, "name": name, "startup_text": st, "startup": startup, "punish": ok}
            if en_names:
                mv["name_en"] = en_names[i]
            if cmds and cmds[i]:
                mv["cmd"] = cmds[i]
            if frames and frames[i]:
                active, recovery, hit, block, *rest = (frames[i].split("|") + [""] * 5)[:5]
                mv.update({"active": active, "recovery": recovery, "hit": hit, "block": block})
                total, land = parse_total(active, recovery)
                if total is not None:
                    mv["total"] = total
                if land is not None:
                    mv["landing"] = land
            if props:
                mv.update(props[i])
            if notes:
                mv.update(parse_notes(notes[i], name))
            if ok:
                mv["resource"] = resource_of(cat, name)
                mv["reach"] = default_reach(cat, name, startup)
            else:
                mv["excluded"] = why
            moves.append(mv)
        chars[str(cid)] = {"slug": slug, "name": jname, "en": en, "moves": moves}
    n_patched = mark_patched(chars, prev, patch)
    out = {
        "source": SOURCE,
        "note": "発生・持続・硬直・硬直差はCAPCOM公式サイトのフレームデータ（クラシック操作）。total = 持続の終わり＋硬直（＋着地後）。"
                "reach は公式データに無いため種類ごとの概算値。"
                "damage・armor_break・armor は公式のダメージと備考（アーマーブレイク属性・アーマー判定）から。"
                "invuln（無敵の種類）・counter（当て身）は公式の備考から。"
                "patched = その日付（YYYYMMDD）のキャラクター調整でフレームが変わった・追加された技。",
        "built_from": sorted(os.listdir(RAW_DIR)),
        "characters": chars,
    }
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    n_moves = sum(len(c["moves"]) for c in chars.values())
    n_punish = sum(1 for c in chars.values() for m in c["moves"] if m["punish"])
    print(f"{len(chars)} キャラ / {n_moves} 技（うち反撃候補 {n_punish}） → {os.path.relpath(OUT)}")
    if patch:
        print(f"{patch} の調整でフレームが変わった・追加された技: {n_patched}")
    inv = [(c["slug"], m["name"], m.get("invuln"), m.get("counter")) for c in chars.values() for m in c["moves"]
           if m.get("invuln") or m.get("counter")]
    if inv:
        print(f"無敵・当て身の技: {len(inv)}（種類が読めなかった「other」と当て身は下に出すので確認してください）")
        for slug, name, kinds, counter in inv:
            if counter or "other" in (kinds or []):
                print(f"  {slug}: {name} {kinds or ''}{' 当て身' if counter else ''}")


if __name__ == "__main__":
    args = sys.argv[1:]
    build(args[args.index("--patch") + 1] if "--patch" in args else None)
