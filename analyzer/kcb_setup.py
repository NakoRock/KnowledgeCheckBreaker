"""Knowledge Check Breaker — 初回セットアップ（setup.bat から起動）

言語・CFN名・録画（ffmpeg）を対話形式で決めて punish_config.json に保存し、導入できているかも確かめる。
何度実行してもよい（今の設定が既定値として出る）。
"""
from __future__ import annotations

import collections
import glob
import json
import os
import re
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)  # 同梱の Python（埋め込み用）はスクリプトのフォルダを import 先に入れないため
import sf6_punish as sp  # noqa: E402

TOOL_DIR = os.path.abspath(os.path.join(HERE, ".."))        # KnowledgeCheckBreaker
GAME_DIR = os.path.abspath(os.path.join(TOOL_DIR, ".."))    # SF6 のフォルダ（zip をそこに展開した場合）
REFRAMEWORK_URL = "https://github.com/praydog/REFramework/releases"
FFMPEG_WINGET_ID = "Gyan.FFmpeg"


def T(ja: str, en: str) -> str:
    return sp.L(ja, en)


# ---------------------------------------------------------------------------
# 調べる
# ---------------------------------------------------------------------------

def check_install(game_dir: str) -> dict:
    """SF6 のフォルダに必要なものがそろっているか。"""
    return {
        "game": os.path.isfile(os.path.join(game_dir, "StreetFighter6.exe")),
        "reframework": os.path.isfile(os.path.join(game_dir, "dinput8.dll")),
        "script": os.path.isfile(os.path.join(game_dir, "reframework", "autorun", "sf6_punish_capture.lua")),
    }


NAME_FIELD = re.compile(r'"p[12]_name"\s*:\s*("(?:[^"\\]|\\.)*")')
REPLAY_ID_FIELD = re.compile(r'"replay_id"\s*:\s*("(?:[^"\\]|\\.)*")')


def guess_my_names(data_dir: str | None, limit: int = 20) -> list:
    """最近の記録に何度も出てくる名前＝自分のCFN名とみなす（リプレイの記録だけ。対戦相手は毎回変わる）。"""
    if not data_dir or not os.path.isdir(data_dir):
        return []
    files = sorted(sp.capture_files(data_dir), key=os.path.getmtime, reverse=True)[:limit]
    counts: collections.Counter = collections.Counter()
    seen_files = 0
    for path in files:
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                text = f.read()
        except OSError:
            continue
        rid = REPLAY_ID_FIELD.search(text)
        try:
            rid = json.loads(rid.group(1)) if rid else None
        except ValueError:
            rid = None
        if not sp.valid_replay_id(rid):
            continue  # リプレイIDの無い記録の名前は、前に開いたリプレイのものが残っていることがある
        names = set()
        for m in NAME_FIELD.finditer(text):
            try:
                n = json.loads(m.group(1)).strip()
            except ValueError:
                continue
            if n and n.lower() not in sp.MY_NAME_PLACEHOLDERS:
                names.add(n)
        if names:
            seen_files += 1
            counts.update(names)
    if seen_files < 2:
        return []
    need = max(2, (seen_files * 6 + 9) // 10)  # 6割以上の記録に出ている名前
    return [n for n, c in counts.most_common() if c >= need]


def parse_ffmpeg_version(text: str):
    """「ffmpeg version 8.1.1-…」→ (8, 1)。開発版（N-…）は新しいものとして (99, 0)。読めなければ None。"""
    m = re.search(r"ffmpeg version (?:n)?(\d+)\.(\d+)", text or "")
    if m:
        return int(m.group(1)), int(m.group(2))
    if re.search(r"ffmpeg version N-", text or ""):
        return 99, 0
    return None


def ffmpeg_version(path: str):
    try:
        r = subprocess.run([path, "-hide_banner", "-version"], capture_output=True, text=True, timeout=20,
                           creationflags=sp._popen_flags())
    except (OSError, subprocess.TimeoutExpired):
        return None
    return parse_ffmpeg_version(r.stdout)


def winget_ffmpeg() -> str | None:
    """winget で入れた ffmpeg（PATH はこの画面を開き直すまで反映されないので、直接探す）。"""
    base = os.environ.get("LOCALAPPDATA")
    if not base:
        return None
    link = os.path.join(base, "Microsoft", "WinGet", "Links", "ffmpeg.exe")
    if os.path.isfile(link):
        return link
    hits = glob.glob(os.path.join(base, "Microsoft", "WinGet", "Packages", FFMPEG_WINGET_ID + "*", "*", "bin", "ffmpeg.exe"))
    return sorted(hits)[-1] if hits else None


# ---------------------------------------------------------------------------
# 設定を書く
# ---------------------------------------------------------------------------

def apply_settings(cfg: dict, lang: str, names: list, video: bool, ffmpeg_path: str | None = None) -> dict:
    """punish_config.json の中身に、セットアップで決めた値を入れる（ほかの項目はそのまま）。"""
    cfg["language"] = lang
    cfg["my_names"] = list(names) if names else ["YourCFNName"]
    v = cfg.get("video") if isinstance(cfg.get("video"), dict) else {}
    v["enabled"] = bool(video)
    if ffmpeg_path is not None:
        v["ffmpeg"] = ffmpeg_path
    cfg["video"] = v
    return cfg


def save_config(path: str, cfg: dict) -> None:
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(tmp, path)


# ---------------------------------------------------------------------------
# 対話
# ---------------------------------------------------------------------------

def ask(prompt: str, default: str = "") -> str:
    try:
        s = input(f"{prompt}{f' [{default}]' if default else ''}: ").strip()
    except EOFError:
        s = ""
    return s or default


def ask_yes(prompt: str, default: bool = True) -> bool:
    mark = "Y/n" if default else "y/N"
    while True:
        try:
            s = input(f"{prompt} [{mark}]: ").strip().lower()
        except EOFError:
            return default
        if not s:
            return default
        if s in ("y", "yes", "はい"):
            return True
        if s in ("n", "no", "いいえ"):
            return False


def step(title: str) -> None:
    print()
    print("―" * 40)
    print(title)


def setup_ffmpeg(vcfg: dict):
    """録画に使う ffmpeg を用意する。(使う ffmpeg のパス, 設定に書く値) を返す。使えなければ (None, None)。"""
    path = sp.find_ffmpeg(vcfg) or winget_ffmpeg()
    if not path:
        print(T("ffmpeg が見つかりません。", "ffmpeg was not found."))
        if shutil.which("winget") and ask_yes(T("winget で ffmpeg を入れますか？（数分かかります）", "Install ffmpeg with winget? (takes a few minutes)")):
            print(T("winget を実行します。同意を求められたら Y を押してください。", "Running winget. Press Y if it asks you to agree."))
            try:
                subprocess.call(["winget", "install", "--id", FFMPEG_WINGET_ID, "-e"])
            except OSError as e:
                print(T(f"winget を実行できませんでした: {e}", f"Could not run winget: {e}"))
            path = shutil.which("ffmpeg") or winget_ffmpeg()
        if not path:
            print(T("ffmpeg を https://ffmpeg.org/download.html から入れるか、ffmpeg.exe を KnowledgeCheckBreaker\\tools に置いてから、"
                    "もう一度 setup.bat を実行してください。録画はオフにしておきます。",
                    "Get ffmpeg from https://ffmpeg.org/download.html, or put ffmpeg.exe in KnowledgeCheckBreaker\\tools, "
                    "then run setup.bat again. Recording is turned off for now."))
            return None, None
    ver = ffmpeg_version(path)
    print(T(f"ffmpeg: {path}（版 {'.'.join(map(str, ver)) if ver else '不明'}）",
            f"ffmpeg: {path} (version {'.'.join(map(str, ver)) if ver else 'unknown'})"))
    if ver and ver < (6, 0):
        print(T("この ffmpeg は古すぎて画面を録画できません（6.0 以降が必要。8.0 以降をおすすめします）。録画はオフにしておきます。",
                "This ffmpeg is too old to record the screen (6.0+ required, 8.0+ recommended). Recording is turned off for now."))
        return None, None
    if ver and ver < (8, 0):
        print(T("※ 8.0 より前の ffmpeg では、SF6 のウィンドウだけでなくモニター全体を録画します（8.0 以降をおすすめします）。",
                "Note: ffmpeg before 8.0 records the whole monitor, not just the SF6 window (8.0+ recommended)."))
    print(T("録画できるか試しています…", "Testing screen recording…"))
    enc = sp.detect_encoder(path, vcfg)
    if enc[0] is None:
        print(T(f"画面を録画できませんでした（{enc[1]}）。録画はオフにしておきます。",
                f"Screen recording does not work here ({enc[1]}). Recording is turned off for now."))
        return None, None
    note = T("グラフィックボードで録画します", "uses your graphics card") if enc[0] != "x264" else T("CPU で録画します（少し重くなります）", "uses the CPU (a bit heavier)")
    print(T(f"OK: エンコーダー {enc[0]}（{note}）", f"OK: encoder {enc[0]} ({note})"))
    # PATH から見つかるなら設定には書かない（ffmpeg を入れ直しても動くように）
    on_path = shutil.which("ffmpeg")
    keep = "" if on_path and os.path.normcase(os.path.abspath(on_path)) == os.path.normcase(os.path.abspath(path)) else path
    return path, keep


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass
    cfg_path = sp.DEFAULT_CONFIG
    try:
        cfg = sp.load_config(cfg_path)
    except FileNotFoundError:
        print("punish_config.json が見つかりません。zip を展開し直してください。 / punish_config.json is missing. Extract the zip again.")
        return 1
    except json.JSONDecodeError as e:
        print(f"punish_config.json の {e.lineno} 行目が壊れています。zip から punish_config.json を取り出し直してから、もう一度実行してください。\n"
              f"punish_config.json is broken near line {e.lineno}. Restore it from the zip and run this again.")
        return 1

    print(f"{sp.APP_NAME} v{sp.__version__} — setup")
    cur_lang = cfg.get("language") if cfg.get("language") in ("ja", "en") else "en"
    s = ask("Language / 言語: 1 = 日本語, 2 = English", "1" if cur_lang == "ja" else "2")
    lang = "ja" if s.strip() in ("1", "ja", "日本語") else "en"
    sp.set_language({"language": lang})

    # 1. 導入の確認
    step(T("1/3 導入の確認", "1/3 Checking the installation"))
    st = check_install(GAME_DIR)
    ok = lambda b: "OK " if b else "NG "  # noqa: E731
    print(ok(st["game"]) + T(f"SF6 のフォルダ: {GAME_DIR}", f"SF6 folder: {GAME_DIR}"))
    if not st["game"]:
        print(T("    KnowledgeCheckBreaker フォルダは、SF6 のフォルダ（StreetFighter6.exe がある場所）に置いてください。"
                "zip の中身をそのまま SF6 のフォルダに展開すれば、この配置になります。",
                "    Put the KnowledgeCheckBreaker folder in the SF6 folder (where StreetFighter6.exe is). "
                "Extracting the zip into the SF6 folder as is does this."))
    else:
        print(ok(st["reframework"]) + "REFramework (dinput8.dll)")
        if not st["reframework"]:
            print(T(f"    REFramework を入れてください: {REFRAMEWORK_URL} から SF6 用の zip を取得し、中の dinput8.dll を SF6 のフォルダに置く。",
                    f"    Install REFramework: get the SF6 zip from {REFRAMEWORK_URL} and put dinput8.dll in the SF6 folder."))
        print(ok(st["script"]) + T("記録スクリプト (reframework/autorun/sf6_punish_capture.lua)", "Capture script (reframework/autorun/sf6_punish_capture.lua)"))
        if not st["script"]:
            print(T("    zip の中身をそのまま SF6 のフォルダに展開し直してください（reframework フォルダも含めて）。",
                    "    Extract the whole zip into the SF6 folder again (including the reframework folder)."))

    # 2. CFN名
    step(T("2/3 あなたの CFN 名", "2/3 Your CFN name"))
    data_dir = cfg.get("sf6_data_dir") or sp.guess_data_dir()
    current = sp.my_names_of(cfg)
    guessed = guess_my_names(data_dir) if not current else []
    if guessed:
        print(T(f"これまでの記録から推測しました: {', '.join(guessed)}", f"Guessed from your captures: {', '.join(guessed)}"))
    print(T("自分の側だけを解析するために使います。複数あるときは , で区切ります。- を入力すると両方のプレイヤーを解析します。",
            "Used to analyze only your side. Separate several names with , . Enter - to analyze both players."))
    s = ask(T("CFN 名", "CFN name"), ", ".join(current or guessed))
    names = [] if s.strip() == "-" else [n.strip() for n in re.split(r"[,、，]", s) if n.strip()]
    if not names:
        print(T("→ 両方のプレイヤーを解析します。", "→ Both players will be analyzed."))

    # 3. 録画
    step(T("3/3 録画（レポートの 🎬 で場面を動画で見返す）", "3/3 Recording (watch moments on video with 🎬 in the report)"))
    vcfg = sp.video_config(cfg)
    video, ff_setting = False, None
    if ask_yes(T("録画を使いますか？（ffmpeg を使います）", "Use recording? (uses ffmpeg)"), default=True):
        path, ff_setting = setup_ffmpeg(vcfg)
        video = path is not None

    apply_settings(cfg, lang, names, video, ff_setting)
    save_config(cfg_path, cfg)
    step(T("設定を保存しました", "Settings saved"))
    print(T(f"  言語: 日本語 / CFN名: {', '.join(names) or '（両方を解析）'} / 録画: {'オン' if video else 'オフ'}",
            f"  Language: English / CFN name: {', '.join(names) or '(analyze both)'} / Recording: {'on' if video else 'off'}"))
    if lang == "ja":
        print("  ゲーム内のメニューも日本語にするには、REFramework のメニュー（Insert キー）→ Script Generated UI → "
              "Knowledge Check Breaker で「日本語 / Japanese」にチェックしてください。")
    print(T("  あとは start_watch.bat を起動したまま、SF6 でリプレイを等速で最後まで再生すると、レポートが開きます。",
            "  Now keep start_watch.bat running and play a replay to the end at normal speed in SF6; the report opens automatically."))
    print(T("  設定を変えたいときは、もう一度 setup.bat を実行してください。", "  Run setup.bat again to change these settings."))
    if st["game"] and ask_yes(T("今すぐ監視（start_watch）を始めますか？", "Start the watcher (start_watch) now?")):
        print()
        return sp.main(["watch"]) or 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
