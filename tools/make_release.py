"""配布用の zip を作る。  python tools/make_release.py [<出力フォルダ>] [--live] (--python <python-3.x.y-embed-amd64.zip> | --no-python)
--live: オンライン対戦も記録できる Live 版（記録スクリプトの LIVE_EDITION を true にし、README_LIVE.md を入れる）
--python: python.org の Windows 用「埋め込み可能パッケージ」を KnowledgeCheckBreaker/python/ に入れる
          （利用者が Python を入れなくても setup.bat / start_watch.bat が動く）
--no-python: Python を入れない版（zip 名の末尾が _NoPython。README を「Python を自分で入れる」説明に書き換える）
zip の中身（SF6 のフォルダに展開する前提）:
  reframework/autorun/sf6_punish_capture.lua
  KnowledgeCheckBreaker/  README・解析ツール・フレームデータ・更新ツール
自分の設定（CFN名）・実測データ・除外設定・レポートは入れない。"""
from __future__ import annotations

import os
import re
import sys
import zipfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "analyzer"))
from sf6_punish import __version__  # noqa: E402

FILES = [  # (プロジェクト内のパス, zip 内のパス)
    ("reframework/autorun/sf6_punish_capture.lua", "reframework/autorun/sf6_punish_capture.lua"),
    ("LICENSE", "KnowledgeCheckBreaker/LICENSE.txt"),
    ("release/README.md", "KnowledgeCheckBreaker/README.md"),
    ("release/README_JA.md", "KnowledgeCheckBreaker/README_JA.md"),
    ("start_watch.bat", "KnowledgeCheckBreaker/start_watch.bat"),
    ("setup.bat", "KnowledgeCheckBreaker/setup.bat"),
    ("analyzer/sf6_punish.py", "KnowledgeCheckBreaker/analyzer/sf6_punish.py"),
    ("analyzer/kcb_setup.py", "KnowledgeCheckBreaker/analyzer/kcb_setup.py"),
    ("analyzer/no_python.txt", "KnowledgeCheckBreaker/analyzer/no_python.txt"),
    ("analyzer/framedata.json", "KnowledgeCheckBreaker/analyzer/framedata.json"),
    ("release/punish_config.json", "KnowledgeCheckBreaker/analyzer/punish_config.json"),
    ("release/README_tools.md", "KnowledgeCheckBreaker/tools/README_tools.md"),
    ("tools/build_framedata.py", "KnowledgeCheckBreaker/tools/build_framedata.py"),
    ("tools/verify_raw.py", "KnowledgeCheckBreaker/tools/verify_raw.py"),
    ("tools/extract_framedata.js", "KnowledgeCheckBreaker/tools/extract_framedata.js"),
    ("tools/extract_names_en.js", "KnowledgeCheckBreaker/tools/extract_names_en.js"),
    ("tools/extract_commands.js", "KnowledgeCheckBreaker/tools/extract_commands.js"),
    ("tools/extract_frames.js", "KnowledgeCheckBreaker/tools/extract_frames.js"),
    ("tools/extract_props.js", "KnowledgeCheckBreaker/tools/extract_props.js"),
    ("tools/raw_props.txt", "KnowledgeCheckBreaker/tools/raw_props.txt"),
]
# 個人情報が紛れ込んでいないかの確認（見つかったら zip を作らない）
FORBIDDEN = [re.compile(p) for p in (r"[A-Za-z]:[\\/]+Users[\\/]", r"@gmail\.com")]


LUA = "reframework/autorun/sf6_punish_capture.lua"
LIVE_FLAG = "local LIVE_EDITION = false"
LIVE_VERSION = "1.3.2"  # Live 版は通常版（__version__）とは別に番号を付ける


def live_rewrites(version: str) -> dict:
    """Live 版の zip に入れるときだけ書き換える部分（ファイル → [(元, 置き換え)]）。README_LIVE.md の版番号（英・日の2か所）以外は1か所ずつ。"""
    return {
        LUA: [(LIVE_FLAG, "local LIVE_EDITION = true")],
        "analyzer/sf6_punish.py": [(f'__version__ = "{version}"', f'__version__ = "{LIVE_VERSION}"'),
                                   ('APP_NAME = "Knowledge Check Breaker"', 'APP_NAME = "Knowledge Check Breaker (Live)"')],
        "release/README.md": [(f"# Knowledge Check Breaker v{version}\n",
                               f"# Knowledge Check Breaker (Live) v{LIVE_VERSION}\n\nThis is the Live edition. Read README_LIVE.md first.\n")],
        "release/README_JA.md": [(f"# Knowledge Check Breaker（SF6 確反見逃しチェッカー）v{version}\n",
                                  f"# Knowledge Check Breaker（SF6 確反見逃しチェッカー）Live 版 v{LIVE_VERSION}\n\nこれは Live 版です。最初に README_LIVE.md を読んでください。\n")],
        "release/README_LIVE.md": [("v__LIVE_VERSION__", f"v{LIVE_VERSION}")],
    }


NOPY_MIN = "3.11"  # Python 非同梱版で案内する最低バージョン（3.11 と 3.14 で確認済み）


def nopython_rewrites() -> dict:
    """Python 非同梱版の zip に入れるときだけ書き換える部分（ファイル → [(元, 置き換え)]）。"""
    return {
        "release/README.md": [
            ("Python is bundled (`KnowledgeCheckBreaker/python`), so you don't need to install it.",
             f"This is the **no-Python package**: install [Python](https://www.python.org/downloads/windows/) {NOPY_MIN} or later yourself "
             "(check \"Add python.exe to PATH\" in the installer). `setup.bat` / `start_watch.bat` use `python` or `py -3`.\n"
             "If you don't want to install Python, use the package with Python bundled instead."),
            ("- [Python](https://www.python.org/) (bundled; Python Software Foundation License, see `KnowledgeCheckBreaker/python/LICENSE.txt`)",
             "- [Python](https://www.python.org/) (not included in this package; install it yourself)")],
        "release/README_JA.md": [
            ("Python は同梱しているので、入れる必要はありません（`KnowledgeCheckBreaker/python`）。",
             f"これは **Python 非同梱版** です。[Python](https://www.python.org/downloads/windows/) {NOPY_MIN} 以上を自分で入れてください"
             "（インストール時に \"Add python.exe to PATH\" にチェック）。`setup.bat` / `start_watch.bat` は `python` か `py -3` を使います。\n"
             "Python を入れたくない場合は、Python 同梱版を使ってください。"),
            ("- [Python](https://www.python.org/)（同梱。Python Software Foundation License。`KnowledgeCheckBreaker/python/LICENSE.txt`）",
             "- [Python](https://www.python.org/)（この版には入っていません。各自でインストール）")],
        "release/README_tools.md": [
            ("   python\\python.exe tools\\verify_raw.py\n   python\\python.exe tools\\build_framedata.py\n",
             "   python tools\\verify_raw.py\n   python tools\\build_framedata.py\n"),
            ("   (`python\\python.exe` is the bundled Python; `python` also works if you have Python installed.)\n",
             "   (Use `py -3` instead of `python` if `python` is not found.)\n"),
            ("`python\\python.exe tools\\verify_raw.py` → `python\\python.exe tools\\build_framedata.py` を実行（`python\\python.exe` は同梱の Python。Python を入れていれば `python` でも可）",
             "`python tools\\verify_raw.py` → `python tools\\build_framedata.py` を実行（`python` が見つからなければ `py -3`）")],
        "analyzer/no_python.txt": [
            ("配布 zip をもう一度、そのまま SF6 のフォルダに展開してください（KnowledgeCheckBreaker\\python フォルダが入っています）。\nまたは Python 3.9 以上を",
             f"これは Python 非同梱版です。Python {NOPY_MIN} 以上を"),
            ("Extract the release zip into the SF6 folder again (it includes KnowledgeCheckBreaker\\python),\nor install Python 3.9+ from",
             f"This is the no-Python package. Install Python {NOPY_MIN}+ from")],
    }


def embedded_python_files(embed_zip: str) -> list:
    """埋め込み可能パッケージの中身 [(zip 内の名前, データ)]。python.exe と標準ライブラリが入っているか確かめる。"""
    with zipfile.ZipFile(embed_zip) as z:
        names = [n for n in z.namelist() if not n.endswith("/")]
        if "python.exe" not in names or not any(re.fullmatch(r"python3\d+\.zip", n) for n in names):
            sys.exit(f"{embed_zip} は Python の埋め込み可能パッケージ（python-3.x.y-embed-amd64.zip）ではないようです")
        return [(n, z.read(n)) for n in names]


def main(out_dir: str, live: bool = False, embed_python: str | None = None) -> str:
    files = list(FILES)
    if live:
        files.append(("release/README_LIVE.md", "KnowledgeCheckBreaker/README_LIVE.md"))
    for sub in ("raw", "raw_en", "raw_cmd", "raw_frames"):  # 公式データの抜き出し（日本語）・英語の技名・コマンド・動作フレーム
        d = os.path.join(ROOT, "tools", sub)
        files += [(f"tools/{sub}/{n}", f"KnowledgeCheckBreaker/tools/{sub}/{n}") for n in sorted(os.listdir(d)) if n.endswith(".txt")]
    cfg = open(os.path.join(ROOT, "release", "punish_config.json"), encoding="utf-8").read()
    if '"my_names": ["YourCFNName"]' not in cfg:
        sys.exit("release/punish_config.json の my_names が初期値（YourCFNName）ではありません")
    for src, _ in files:
        text = open(os.path.join(ROOT, src), encoding="utf-8", errors="replace").read()
        for pat in FORBIDDEN:
            if pat.search(text):
                sys.exit(f"{src} に個人の環境の情報らしき文字列があります: {pat.pattern}")
    os.makedirs(out_dir, exist_ok=True)
    lua = open(os.path.join(ROOT, LUA), encoding="utf-8").read()
    if lua.count(LIVE_FLAG) != 1:
        sys.exit(f"{LUA} に「{LIVE_FLAG}」が1つだけあるはずです（通常版は false のまま置いておく）")
    rewrites = live_rewrites(__version__) if live else {}
    if not embed_python:
        for src, pairs in nopython_rewrites().items():
            rewrites[src] = rewrites.get(src, []) + pairs
    name = f"KnowledgeCheckBreaker_Live_v{LIVE_VERSION}" if live else f"KnowledgeCheckBreaker_v{__version__}"
    name += ".zip" if embed_python else "_NoPython.zip"
    out = os.path.join(out_dir, name)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for src, dst in files:
            if src in rewrites:
                text = open(os.path.join(ROOT, src), encoding="utf-8").read()
                for a, b in rewrites[src]:
                    want = 2 if a == "v__LIVE_VERSION__" else 1
                    if text.count(a) != want:
                        sys.exit(f"{src}: Live 版の書き換え先「{a.strip()}」が {want} 個あるはずです（{text.count(a)} 個）")
                    text = text.replace(a, b)
                z.writestr(dst, text.encode("utf-8"))
            else:
                z.write(os.path.join(ROOT, src), dst)
        if embed_python:
            for name, data in embedded_python_files(embed_python):
                z.writestr("KnowledgeCheckBreaker/python/" + name, data)
    return out


if __name__ == "__main__":
    argv = sys.argv[1:]
    embed = None
    if "--python" in argv:
        i = argv.index("--python")
        if i + 1 >= len(argv):
            sys.exit("--python のあとに埋め込み可能パッケージの zip を指定してください")
        embed = argv[i + 1]
        del argv[i:i + 2]
    if embed is None and "--no-python" not in argv:
        sys.exit("README は Python 同梱が前提です。--python <python-3.x.y-embed-amd64.zip> を指定してください（同梱しないなら --no-python）")
    args = [a for a in argv if a not in ("--live", "--no-python")]
    print(main(args[0] if args else os.path.join(ROOT, "dist"), live="--live" in argv, embed_python=embed))
