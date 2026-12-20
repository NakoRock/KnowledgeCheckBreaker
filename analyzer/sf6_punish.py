"""Knowledge Check Breaker — SF6 確反見逃しチェッカー（解析側）

sf6_punish_capture.lua が保存した sf6punish_*.json を読み、
「ガード後に確定反撃を入れられたのに入れていない場面」を一覧にした HTML を作る。

使い方:
  python sf6_punish.py watch            # SF6のフォルダを監視し、新しいリプレイが保存されるたびに自動解析
  python sf6_punish.py analyze FILE     # 1ファイルだけ解析
標準ライブラリのみで動く（Python 3.9+）。
"""
from __future__ import annotations

import argparse
import bisect
import glob
import html
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from dataclasses import dataclass, field, replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

__version__ = "1.3.3"
APP_NAME = "Knowledge Check Breaker"
HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_CONFIG = os.path.join(HERE, "punish_config.json")
DEFAULT_FRAMEDATA = os.path.join(HERE, "framedata.json")
DEFAULT_REPORT_DIR = os.path.join(HERE, "reports")
DEFAULT_LEARNED = os.path.join(HERE, "learned_moves.json")
DEFAULT_EXCLUDED = os.path.join(HERE, "excluded_moves.json")  # レポート画面で「反撃に使わない」にした技

LIVE_FIGHT_ST = 4  # 実際に操作できる状態

# キャラID → 名前（punish_config.json の characters のキーに使う）
CHAR_NAMES = {
    1: "Ryu", 2: "Luke", 3: "Kimberly", 4: "Chun-Li", 5: "Manon", 6: "Zangief", 7: "JP",
    8: "Dhalsim", 9: "Cammy", 10: "Ken", 11: "Dee Jay", 12: "Lily", 13: "AKI", 14: "Rashid",
    15: "Blanka", 16: "Juri", 17: "Marisa", 18: "Guile", 19: "Ed", 20: "E Honda", 21: "Jamie",
    22: "Akuma", 25: "Sagat", 26: "M Bison", 27: "Terry", 28: "Mai", 29: "Elena",
    30: "C.Viper", 31: "Alex", 32: "Ingrid", 33: "Yasmine", 34: "Arjun",
}

# 表示言語。punish_config.json の "language"（"en" / "ja"、既定 "en"）を main() で反映する
LANG = "en"


def L(ja: str, en: str) -> str:
    """表示文字列を今の言語で選ぶ。"""
    return ja if LANG == "ja" else en


def set_language(cfg: dict | None) -> str:
    global LANG
    LANG = "ja" if str((cfg or {}).get("language") or "en").lower().startswith("ja") else "en"
    return LANG


# act_st のうち「技を出している最中（行動不能）」とみなすもの
BUSY_ACT_ST = {"ATCK", "SPECIAL"}

ACT_ST_JA = {
    "FOOTWORK": "立ち",
    "WALK": "歩き",
    "DASH": "ダッシュ",
    "JUMP": "ジャンプ",
    "JUMP_NORM": "ジャンプ",
    "JUMP_LAND": "着地",
    "SIT": "しゃがみ",
    "SITD": "しゃがみ",
    "ATCK": "攻撃",
    "SPECIAL": "必殺技",
    "DEF": "ガード",
    "PARRY": "パリィ",
    "CATCH": "投げ",
    "HOLD": "投げ",
    "DAMAGE": "被弾",
}
ACT_ST_EN = {
    "FOOTWORK": "Stand", "WALK": "Walk", "DASH": "Dash", "JUMP": "Jump", "JUMP_NORM": "Jump",
    "JUMP_LAND": "Land", "SIT": "Crouch", "SITD": "Crouch", "ATCK": "Attack", "SPECIAL": "Special",
    "DEF": "Block", "PARRY": "Parry", "CATCH": "Throw", "HOLD": "Throw", "DAMAGE": "Hit",
}

# 技名の英語表示。公式の技名（日本語、内部のキー）→ 英語版公式サイトの技名。framedata.json の name_en から作る
_EN_MOVES: dict = {}
_STRENGTH_EN = {"弱": "L", "中": "M", "強": "H", "OD": "OD"}
_STRENGTH_WORD = {"弱": "Light", "中": "Medium", "強": "Heavy"}
_POS_EN = {"立ち": "Standing", "しゃがみ": "Crouching", "ジャンプ": "Jumping",
           "垂直ジャンプ": "Neutral Jumping", "斜めジャンプ": "Diagonal Jumping"}


def register_en_names(framedata: dict | None) -> None:
    for c in (framedata or {}).values():
        for m in c.get("moves", []):
            if m.get("name_en"):
                _EN_MOVES.setdefault(m["name"], m["name_en"])


def _base_en(base: str) -> str:
    """強さの付かない必殺技名（昇龍拳）の英語名（Shoryuken）。
    溜め段階・段目の付く技（弱 豪波動拳(Lv1)、弱 金剛灼火（1段目））は、それも外して比べる。"""
    if base in _EN_MOVES:
        return _EN_MOVES[base]
    for strip_lv in (False, True):
        for ja, en in _EN_MOVES.items():
            j = re.sub(r"^(弱|中|強|OD)\s*", "", ja)
            e = re.sub(r"^(L|M|H|OD)\s+", "", en)
            if strip_lv:
                j, e = re.sub(r"\s*(\(Lv\d\)|（\d段目）)$", "", j), re.sub(r"\s*\((Lv)?\d\)$", "", e)
            if j == base:
                return e
    return base


def move_label(name):
    """技名を表示用に（英語表示なら英語名に）する。内部では日本語の公式名をキーに使う。"""
    if name and re.search(r"_CTA_(DASH|RUSH)$", name):
        return L("ドライブラッシュ", "Drive Rush")  # キャンセルドライブラッシュ（ゲーム内部の名前のまま出さない）
    if not name or LANG == "ja":
        return name
    if name in _EN_MOVES:
        return _EN_MOVES[name]
    if name in STATE_EN:
        return STATE_EN[name]
    m = re.match(r"^必殺技#(\d+)(?:（(弱|中|強|OD)）)?$", name)
    if m:
        return f"Special #{m.group(1)}" + (f" ({_STRENGTH_EN[m.group(2)]})" if m.group(2) else "")
    m = re.match(r"^(.*) のどれか$", name)
    if m:
        body = m.group(1)
        ell = body.endswith("…")
        body = body[:-1] if ell else body
        return "one of " + " / ".join(move_label(x) for x in body.split("／")) + ("…" if ell else "")
    m = re.match(r"^技#(\d+)$", name)
    if m:
        return f"Move #{m.group(1)}"
    m = re.match(r"^(弱|中|強)([PK])（([A-Za-z]+)）$", name)
    if m:
        return f"{_STRENGTH_EN[m.group(1)]}{m.group(2)} ({m.group(3)})"
    m = re.match(r"^(.+)（(\d)段目）$", name)
    if m:
        return f"{move_label(m.group(1))} (hit {m.group(2)})"
    m = re.match(r"^(立ち|しゃがみ|垂直ジャンプ|斜めジャンプ|ジャンプ)(弱|中|強)([PK])$", name)
    if m:
        return f"{_POS_EN[m.group(1)]} {_STRENGTH_WORD[m.group(2)]} {'Punch' if m.group(3) == 'P' else 'Kick'}"
    m = re.match(r"^(\d)(弱|中|強)([PK])$", name)
    if m:
        return f"{m.group(1)}{_STRENGTH_EN[m.group(2)]}{m.group(3)}"
    if name in ("前投げ", "後ろ投げ"):
        return "Forward Throw" if name == "前投げ" else "Back Throw"
    m = re.match(r"^(.+)（(弱|中|強|OD)）$", name)
    if m:
        return f"{_base_en(m.group(1))} ({_STRENGTH_EN[m.group(2)]})"
    m = re.match(r"^(.+)（([A-Za-z0-9_]+)）$", name)  # 公式名＋内部名（しゃがみ強K（ATK_2HK_G））
    if m:
        return f"{move_label(m.group(1))} ({m.group(2)})"
    return _base_en(name)  # 強さを特定できなかった必殺技（迅雷脚・豪波動拳）


def opt_label(o) -> str:
    """反撃候補の表示「技名（発生F）」。"""
    return L(f"{move_label(o.name)}（{o.startup}F）", f"{move_label(o.name)} ({o.startup}F)")


# ---------------------------------------------------------------------------
# データ読み込み
# ---------------------------------------------------------------------------

@dataclass
class Frame:
    stage_timer: int
    round: int
    round_timer: int | None
    fight_st: int
    p: tuple  # (p1 dict, p2 dict)
    wall: float | None = None  # このフレームの時刻（1970年からの秒）。動画との同期に使う


@dataclass
class Replay:
    path: str
    info: dict
    frames: list  # list[Frame]
    act_st_names: dict  # int -> name

    def char_id(self, side: int):
        return self.info.get(f"p{side + 1}_char_id")

    def name(self, side: int):
        return self.info.get(f"p{side + 1}_name") or f"P{side + 1}"


BOX_COLS = ("atk_x", "thr_x", "hurt_x", "thurt_x", "shot_x")


def load_replay(path: str) -> Replay:
    with open(path, encoding="utf-8") as f:
        raw = json.load(f)
    if raw.get("format") != "sf6punish":
        raise ValueError(L(f"{path}: sf6_punish_capture.lua の出力ではありません", f"{path}: not a sf6_punish_capture.lua capture"))
    missing = raw.get("missing_value", -99999)
    cols = raw["columns"]
    idx = {c: i for i, c in enumerate(cols)}
    pcols = [c[3:] for c in cols if c.startswith("p1.")]

    def val(row, name):
        v = row[idx[name]] if idx.get(name) is not None and idx[name] < len(row) else None
        if v is None or v == missing:
            return None
        return v

    box_cols = [c for c in BOX_COLS if c in pcols]
    info = raw.get("info") or {}
    wall_base = info.get("wall_base")
    if isinstance(wall_base, bool) or not isinstance(wall_base, (int, float)):
        wall_base = None
    frames = []
    for row in raw.get("frames") or []:  # 空の配列は null で保存されることがある
        players = []
        for side in ("p1", "p2"):
            p = {c: val(row, f"{side}.{c}") for c in pcols}
            for c in box_cols:
                # 大きさゼロの「空の判定」は座標がちょうど 0.0 になる（古い記録スクリプトが読んでいた）。判定なしとして扱う
                if p[c] == 0:
                    p[c] = None
            players.append(p)
        frames.append(Frame(
            stage_timer=int(val(row, "stage_timer") or 0),
            round=int(val(row, "round") or 0),
            round_timer=val(row, "round_timer"),
            fight_st=int(val(row, "fight_st") or 0),
            p=(players[0], players[1]),
        ))
        wall_ms = val(row, "wall_ms")
        if wall_base is not None and isinstance(wall_ms, (int, float)):
            frames[-1].wall = wall_base + wall_ms / 1000.0
    fill_walls(frames, info.get("wall_ticks"))
    check_names(info)
    names = {}
    for k, v in (raw.get("info", {}).get("act_st_names") or {}).items():
        try:
            names[int(k)] = v
        except ValueError:
            pass
    return Replay(path=path, info=info, frames=frames, act_st_names=names)


def valid_replay_id(rid) -> bool:
    """記録スクリプトが読めたリプレイID（"nil" や空は、再生中のリプレイを特定できなかったもの）。"""
    return isinstance(rid, str) and rid.strip() not in ("", "nil", "noid", "live")


def _norm_char(s) -> str:
    return re.sub(r"[^0-9a-z]", "", str(s).lower())


def _rep_char_match(vals, char_id):
    """リプレイ一覧に書かれた側のキャラ（rep_chars の値）が、記録したキャラ char_id と同じか。
    True = 同じ / False = 違う / None = 判断できない（数字だけで食い違うときは、番号の体系が違うかもしれないので判断しない）。"""
    if char_id is None or not isinstance(vals, (list, tuple)) or not vals:
        return None
    try:
        cid = int(char_id)
    except (TypeError, ValueError):
        return None
    cname = _norm_char(CHAR_NAMES.get(cid, ""))
    said = None
    for v in vals:
        if isinstance(v, bool) or v is None:
            continue
        if isinstance(v, (int, float)) or (isinstance(v, str) and v.strip().isdigit()):
            if int(v) == cid:
                return True
            continue
        n = _norm_char(v)
        if not n or not cname:
            continue
        if n == cname or (len(n) >= 3 and (n in cname or cname in n)):
            return True
        said = False
    return said


def check_names(info: dict) -> None:
    """プレイヤー名が、記録した試合のものか確かめる。
    記録スクリプトはリプレイ一覧から名前を読むが、対戦直後の結果画面から再生したときなどはリプレイIDが無く、
    前に開いたリプレイの名前が残っていることがある。リプレイ一覧のキャラ（rep_chars）と記録したキャラを比べ、
    逆なら入れ替え、違う試合なら名前を捨てる。比べられず、リプレイIDも読めなかった（"nil"）ときは名前を信用しない。"""
    if not (info.get("p1_name") or info.get("p2_name")):
        return
    rc = info.get("rep_chars") if isinstance(info.get("rep_chars"), dict) else {}
    c1, c2 = info.get("p1_char_id"), info.get("p2_char_id")
    straight = (_rep_char_match(rc.get("p1"), c1), _rep_char_match(rc.get("p2"), c2))
    crossed = (_rep_char_match(rc.get("p1"), c2), _rep_char_match(rc.get("p2"), c1))

    def ok(pair):
        return True in pair and False not in pair

    if ok(straight):
        return
    if ok(crossed):
        info["p1_name"], info["p2_name"] = info.get("p2_name"), info.get("p1_name")
        info["names_swapped"] = True
        return
    if False in straight or ("replay_id" in info and not valid_replay_id(info.get("replay_id"))):
        info["names_dropped"] = [info.pop("p1_name", None), info.pop("p2_name", None)]


def fill_walls(frames: list, ticks) -> None:
    """時刻の無いフレームを補う。ticks は記録スクリプトの info.wall_ticks（[記録の何フレーム目(1始まり), その秒]）。
    時刻のあるフレームと秒の切り替わりを目印にして、間を比例で埋める（端は 60F = 1秒で延ばす）。"""
    if all(f.wall is not None for f in frames):
        return
    anchors = {}
    for t in ticks or []:
        if isinstance(t, (list, tuple)) and len(t) == 2 and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in t):
            i = int(t[0]) - 1
            if 0 <= i < len(frames):
                anchors.setdefault(i, float(t[1]))
    for i, f in enumerate(frames):
        if f.wall is not None:
            anchors[i] = f.wall
    if not anchors:
        return
    idx = sorted(anchors)
    for i, f in enumerate(frames):
        if f.wall is not None:
            continue
        k = bisect.bisect_left(idx, i)
        a = idx[k - 1] if k > 0 else None
        b = idx[k] if k < len(idx) else None
        if a is not None and b is not None and b > a:
            f.wall = anchors[a] + (i - a) * (anchors[b] - anchors[a]) / (b - a)
        elif a is not None:
            f.wall = anchors[a] + (i - a) / 60.0
        elif b is not None:
            f.wall = anchors[b] - (b - i) / 60.0


def split_rounds(rep: Replay) -> dict:
    """ラウンドごとに、操作可能状態のフレームを stage_timer 順に並べる。"""
    rounds: dict[int, list] = {}
    for fr in rep.frames:
        if fr.fight_st != LIVE_FIGHT_ST:
            continue
        rounds.setdefault(fr.round, []).append(fr)
    for k, lst in rounds.items():
        lst.sort(key=lambda f: f.stage_timer)
        dedup = []
        for f in lst:
            if dedup and dedup[-1].stage_timer == f.stage_timer:
                dedup[-1] = f
            else:
                dedup.append(f)
        rounds[k] = dedup
    return rounds


def frame_gap_ratio(frames: list) -> float:
    if len(frames) < 2:
        return 0.0
    gaps = sum(1 for a, b in zip(frames, frames[1:]) if b.stage_timer - a.stage_timer > 1)
    return gaps / (len(frames) - 1)


# ---------------------------------------------------------------------------
# 技名（任意）
# ---------------------------------------------------------------------------

def load_move_names(moves_dir: str | None, char_id) -> dict:
    """shotokan-sf6/mods の data/sf6_moves/<id>_<Name>.json があれば action_id → 技名 を返す。"""
    if not moves_dir or char_id is None:
        return {}
    for path in glob.glob(os.path.join(moves_dir, f"{int(char_id):02d}_*.json")):
        try:
            with open(path, encoding="utf-8") as f:
                d = json.load(f)
            return {int(k): v.get("name", "") for k, v in d.get("moves", {}).items()}
        except (OSError, ValueError):
            pass
    return {}


def load_char_names(moves_dir: str | None) -> dict:
    names = dict(CHAR_NAMES)
    if not moves_dir:
        return names
    path = os.path.join(moves_dir, "char_names.json")
    try:
        with open(path, encoding="utf-8") as f:
            names.update({int(k): v for k, v in json.load(f).items()})
    except (OSError, ValueError):
        pass
    return names


# ---------------------------------------------------------------------------
# 解析本体
# ---------------------------------------------------------------------------

@dataclass
class PunishOption:
    name: str
    startup: int
    max_distance: float
    resource: str | None = None   # None / "OD" / "DI" / "SA1" / "SA2" / "SA3" / "CA"
    category: str = ""
    kind: str = "strike"          # "strike"（打撃）/ "throw"（投げ）
    learned: bool = False         # True = 当たり判定から実測した技（max_distance は実測リーチ）
    official_names: tuple = ()    # 実測した技に対応しそうな公式データの技名
    samples: int = 0
    reach_profile: tuple = ()     # 実測した技: 発生から 0,1,2…F 後の攻撃判定の先端（前進する技は伸びていく）


# ゲージ条件（ドライブ 10000 = 1本、SA 10000 = 1本）
SUPER_COST = {"SA1": 10000, "SA2": 20000, "SA3": 30000, "CA": 30000, "SA": 10000}
OD_COST = 20000
CA_HP_LIMIT = 2500  # 体力25%以下（体力10000のキャラ基準）


def load_framedata(path: str | None = DEFAULT_FRAMEDATA) -> dict:
    if not path or not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as f:
        return json.load(f).get("characters", {})


@dataclass
class BlockEvent:
    defender: int            # 0 = P1, 1 = P2
    round: int               # 0始まり
    round_timer: int | None  # 画面のラウンドタイマー（ガード開始時）
    stage_timer: int         # ガード開始時
    attacker_action: int | None
    attacker_action_frame: int | None
    distance: float | None
    advantage: int | None    # ガードした側から見た有利フレーム（+なら反撃の猶予がある）
    advantage_source: str    # "observed" / "estimated"
    outcome: str             # "pending" / "missed" / "punished" / "not_punishable" / "pressure" / "unknown"
    best_option: str | None = None
    attacker_move_name: str | None = None
    punish_damage: int | None = None
    punish_counter: bool = False
    defender_did: str = ""
    note: str = ""
    defender_burnout: bool = False
    defender_drive: int | None = None
    defender_super: int | None = None
    defender_hp: int | None = None
    distances: list = field(default_factory=list)  # ガードが解けてからの各フレームの距離（技が当たる時点の距離で判定する）
    gaps: list = field(default_factory=list)   # 自分の位置から相手のやられ判定までの距離（ガードが解けたフレームから順に）
    tgaps: list = field(default_factory=list)  # 同じく相手の投げられ判定まで
    fastest_option: str | None = None
    option_count: int = 0
    # 連携の隙間（相手が攻撃を続けたまま、ガード硬直が明けてから次の攻撃が当たるまで）
    gap_frames: int | None = None     # 隙間のF数（発生がこれ以下の技なら割り込める）
    gap_delay: int | None = None      # 出し直し: 相手が動けるようになってから次の技を出すまでのF数（遅らせた分）
    gap_hit: bool = False             # 次の攻撃を被弾した（ガードではなく）
    gap_pressed: bool = False         # 隙間で自分が技を出していた
    gap_pressed_any: bool = False     # 隙間で自分が技・投げ・SA のどれかを出していた（読み合いの判定用）
    gap_thrown: bool = False          # 隙間の後の攻撃が投げ（コマンド投げ）だった
    gap_contact_st: int | None = None # 隙間の後の攻撃が当たった（ガードした）stage_timer
    gap_react: object = None          # 隙間の後の攻撃を見てから止められたか（ReactEvent。余裕F・段階）
    gap_outcome: str | None = None    # interruptible / crushed / trap / trap_crushed / unverified / interrupted
    next_action: int | None = None    # 隙間の後に当たった相手の技
    next_move_name: str | None = None
    gap_link: bool = False            # 相手が一度動ける状態に戻ってから技を出し直した隙間（キャンセルではない）
    gap_zero: bool = False            # ガード硬直が明けた最初のフレームに次の攻撃が当たった（隙間 0F。連続ガードではない）
    via_actions: list = field(default_factory=list)  # 割り込み: キャンセルしてから当てられるまでに相手が出した行動（next_action の前）
    via_move_names: list = field(default_factory=list)
    # 打ち返し（相手の連携が不利で終わったあと、自分の番で技を出して攻めを取り返せたか）
    turn_scanned: bool = False        # 連携が終わったあとの自分の行動を追った
    turn_press_delay: int | None = None   # ガード硬直が明けてから自分が技を出すまでのF数（出さなければ None）
    turn_press_action: int | None = None
    turn_press_name: str | None = None
    turn_result: str | None = None    # hit / guarded / trade / got_hit / blocked / None（何も起きなかった）
    turn_opp_action: int | None = None    # 自分が被弾・ガードした相手の次の技
    turn_opp_move_name: str | None = None
    turn_did: str = ""
    turn_contact: int | None = None   # ガード硬直が明けてから自分の技が当たる（ガードさせる）までのF数
    turn_window: int | None = None    # 発生がこれ以下で届く技なら、相手の最速技より先に当たる
    turn_opp_startup: int | None = None
    turn_best: str | None = None
    turn_option_count: int = 0
    turn_outcome: str | None = None   # taken / missed / lost / whiff / none / unverified
    turn_note: str = ""
    turn_press_state: str | None = None   # 出した技の行動状態（ATCK / SPECIAL / SUPER / CATCH）
    # 不利なのに暴れた（相手の連携が相手有利で終わったのに技を出した）
    rev_gaps: list = field(default_factory=list)       # 相手が動けるようになったフレームから、相手の位置 → 自分のやられ判定まで
    rev_tgaps: list = field(default_factory=list)      # 同じく自分の投げられ判定まで
    rev_distances: list = field(default_factory=list)  # 同じく中心間の距離
    mash_outcome: str | None = None   # crushed（潰された）/ lucky（結果オーライ）
    mash_beater: str | None = None    # 先に当たっていた相手の技
    mash_window: int | None = None    # 相手の技は発生がこれ以下なら先に当たる
    mash_note: str = ""
    blocked_action: int | None = None  # 最後にガードした相手の技（不利で終わった場面では、硬直明けの時点で相手は次の行動に移っている）
    blocked_move_name: str | None = None
    last_block_st: int | None = None   # 最後の技をガードしたフレームの stage_timer（連続ガードの最後）
    punisher_action: int | None = None  # 確反・割り込みで当てた技（ガードした側の技）
    punisher_move_name: str | None = None
    turn_damage: int | None = None     # 打ち返しで当たったコンボのダメージ
    turn_counter: bool = False         # 打ち返しがパニッシュカウンター
    # 攻めていた側の行動（打ち返しの場面で、相手（攻めていた側）が技を出したか）
    atk_press_delay: int | None = None   # 攻めていた側が動けるようになってから技を出すまでのF数
    atk_press_action: int | None = None
    atk_press_state: str | None = None
    atk_press_name: str | None = None
    # 攻めの反省（攻めていた側から見て、自分が被弾した場面）
    atk_outcome: str | None = None     # punished（確反を取られた）/ interrupted（連携に割り込まれた）/ minus_press（不利で技を振った）/ slow_followup（出し直しが遅れた）
    atk_damage: int | None = None
    atk_counter: bool = False
    # 読み合い（相手が「止める」か「キャンセル・ターゲットコンボで続ける」かを選べた場面。find_reads() で決める）
    read_kind: str | None = None      # cancel（必殺技・SAへのキャンセル）/ tc（ターゲットコンボの次の段）/ delay（遅らせ）
    read_outcome: str | None = None   # crushed / blocked / hit / took / traded / waited / delayed（READ_OUTCOME_JA）
    read_result: str | None = None    # won / lost / even
    read_to_names: list = field(default_factory=list)  # 相手が続けた技（止めた場面では、この試合で続けたことのある技）
    read_stop_adv: int | None = None  # 相手が止めたときの自分の有利F
    read_cont_adv: int | None = None  # 続けた技をガードしたときの自分の有利F
    read_reward: str | None = None    # 続けた技をガードしたときの確反
    read_after: str | None = None     # 続けた技をガードしたあと: punished / missed / safe / continued
    read_note: str = ""


def _act_name(rep: Replay, p: dict):
    st = p.get("act_st")
    if st is None:
        return None
    return rep.act_st_names.get(int(st))


def _is_busy(rep: Replay, p: dict) -> bool | None:
    """技の最中か。act_st の名前が取れないときは None。"""
    name = _act_name(rep, p)
    if name is None:
        return None
    return name in BUSY_ACT_ST


def _gt0(v) -> bool:
    return v is not None and v > 0


HIT_ACT_ST = {"DAMAGE", "HOLD"}  # 被弾・投げられ中


def _got_hit(rep: Replay, prev: dict, cur: dict) -> bool:
    """このフレームで攻撃を受けたか。ダウンする攻撃は「のけぞり時間」が 0 のまま被弾状態になるので、状態の変化でも見る。"""
    if _gt0(cur.get("hitstun")) and not _gt0(prev.get("hitstun")):
        return True
    return _act_name(rep, cur) in HIT_ACT_ST and _act_name(rep, prev) not in HIT_ACT_ST


def _hit_at(rep: Replay, frames: list, k: int, side: int) -> bool:
    """frames[k] で side が攻撃を受けたか。掴まれたが投げ抜けした（HOLD → UKEMI）ものは被弾に数えない。"""
    return _got_hit(rep, frames[k - 1].p[side], frames[k].p[side]) and _teched_at(rep, frames, k, side) is None


def _hit_landed(prev_def: dict, cur_def: dict, prev_atk: dict, cur_atk: dict) -> bool:
    """防御側が攻撃側に攻撃を当てたか。"""
    if _gt0(cur_atk.get("hitstun")) and not _gt0(prev_atk.get("hitstun")):
        return True
    pc, cc = prev_def.get("combo_count") or 0, cur_def.get("combo_count") or 0
    if cc > pc:
        return True
    ph, ch = prev_atk.get("hp"), cur_atk.get("hp")
    if ph is not None and ch is not None and ch < ph and not _gt0(cur_atk.get("blockstun")):
        return True
    return False


def _estimate_remaining(p: dict) -> int | None:
    """攻撃側の残り硬直の推定（margin_frame が使えればそれ、なければ end_frame）。"""
    af = p.get("action_frame")
    if af is None:
        return None
    mf, ef = p.get("margin_frame"), p.get("end_frame")
    if mf is not None and mf > 0 and mf >= af:
        return int(mf - af)
    if ef is not None and ef >= af:
        return int(ef - af)
    return None


def _summarize_actions(rep: Replay, frames: list, side: int) -> str:
    seq = []
    for fr in frames:
        n = _act_name(rep, fr.p[side])
        label = (ACT_ST_JA if LANG == "ja" else ACT_ST_EN).get(n, n) if n else None
        if label and (not seq or seq[-1] != label):
            seq.append(label)
    if not seq:
        return ""
    return "→".join(seq[:5]) + ("…" if len(seq) > 5 else "")


def _measure_positions(frames: list, ev: "BlockEvent", def_free: int, end: int, defender: int) -> None:
    """ガードが解けたフレームから end まで、相手との距離と、相手のやられ判定までの距離を記録する。"""
    atk = 1 - defender
    ev.distances = [
        abs(f.p[atk]["posX"] - f.p[defender]["posX"])
        for f in frames[def_free:end + 1]
        if f.p[atk].get("posX") is not None and f.p[defender].get("posX") is not None
    ]
    x0 = frames[def_free].p[defender].get("posX")
    ax0 = frames[def_free].p[atk].get("posX")
    if x0 is not None and ax0 is not None:
        toward = 1 if ax0 >= x0 else -1
        for f in frames[def_free:end + 1]:
            h, th = f.p[atk].get("hurt_x"), f.p[atk].get("thurt_x")
            ev.gaps.append(None if h is None else toward * (h - x0))
            ev.tgaps.append(None if th is None else toward * (th - x0))


def _measure_gap(rep: Replay, frames: list, ev: "BlockEvent", def_free: int, press_at: int, defender: int) -> None:
    """連携の隙間: ガード硬直が明けてから、相手の次の攻撃が当たる（硬直が始まる）までのF数。
    実データでは攻撃判定が出たのと同じフレームに硬直が始まるので、そのフレームを「当たった瞬間」とする。"""
    atk = 1 - defender
    ev.gap_frames = frames[press_at].stage_timer - frames[def_free].stage_timer
    ev.gap_hit = _hit_at(rep, frames, press_at, defender)
    ev.gap_pressed = any(_is_busy(rep, f.p[defender]) for f in frames[def_free:press_at + 1])
    ev.gap_pressed_any = ev.gap_pressed or any(_act_name(rep, f.p[defender]) in PRESS_ACT_ST for f in frames[def_free:press_at + 1])
    ev.gap_thrown = any(_act_name(rep, f.p[defender]) == "HOLD" for f in frames[press_at:press_at + 3])  # 投げ抜けしたものも含む
    ev.next_action = frames[press_at].p[atk].get("action_id")
    ev.gap_contact_st = frames[press_at].stage_timer
    _measure_positions(frames, ev, def_free, press_at, defender)


LINK_GAP_MAX = 10  # 技の出し直しを「連携」とみなす最大の隙間F（punish_config.json の link_gap_max_frames で変更可）


def _find_link_contact(rep: Replay, frames: list, def_free: int, defender: int, cap: int) -> int | None:
    """ガード硬直が明けてから cap F 以内に、相手の次の攻撃が当たった（ガード/被弾）フレーム。
    先に自分の攻撃が当たった場合や、何も来なかった場合は None。"""
    if cap <= 0:
        return None
    atk = 1 - defender
    t0 = frames[def_free].stage_timer
    for k in range(def_free + 1, len(frames)):
        if frames[k].stage_timer - t0 > cap:
            break
        if _got_hit(rep, frames[k - 1].p[atk], frames[k].p[atk]):
            return None
        pd, cd = frames[k - 1].p[defender], frames[k].p[defender]
        if (_gt0(cd.get("blockstun")) and not _gt0(pd.get("blockstun"))) or _got_hit(rep, pd, cd):
            return k
    return None


PRESS_ACT_ST = {"ATCK", "SPECIAL", "SUPER", "CATCH"}  # 打ち返し: 自分が技（投げを含む）を出した
TURN_SCAN_FRAMES = 20  # 相手が動けるようになってから何F先まで、自分の打ち返しを追うか


def _restarted(prev: dict, cur: dict) -> bool:
    """同じ action_id のまま、技を最後（硬直の終わり）まで出し終えて、もう一度はじめから出した。
    action_id が変わらないので、フレーム番号が硬直の終わりから先頭に戻ったことで見分ける（途中で戻るループ動作は含めない）。"""
    paf, caf = prev.get("action_frame"), cur.get("action_frame")
    mf, ef = prev.get("margin_frame"), prev.get("end_frame")
    lim = mf if mf is not None and mf > 0 else ef
    return paf is not None and caf is not None and caf < paf and bool(lim) and paf >= lim - 1


def _shot_source(frames: list, blocked_at: int, atk: int) -> str | None:
    """frames[blocked_at] のガードを何でさせたか。
    "body" = 本体の攻撃判定 / "own" = いま出している技の飛び道具 / "foreign" = 前に出した飛び道具・設置技
    （弾を出した技とは別の動作中、または出し直したあとに当たった。舞の跳ね返った扇・設置技・弾の連射など）/
    None = 当たり判定の記録がない。"""
    window = range(max(0, blocked_at - 1), blocked_at + 1)
    if any(frames[k].p[atk].get("atk_x") is not None for k in window):
        return "body"
    hits = [k for k in window if frames[k].p[atk].get("shot_x") is not None]
    if not hits:
        return None
    s0 = hits[-1]
    while s0 > 0 and frames[s0 - 1].p[atk].get("shot_x") is not None:
        s0 -= 1
    act = frames[s0].p[atk].get("action_id")
    for k in range(s0 + 1, blocked_at + 1):
        prev, cur = frames[k - 1].p[atk], frames[k].p[atk]
        if cur.get("action_id") != act or _restarted(prev, cur):
            return "foreign"
    return "own"


def _combo_damage(frames: list, k: int, dealer: int, victim: int) -> int | None:
    """frames[k] で dealer の攻撃が victim に当たってから、そのコンボが終わるまでのダメージ（dealer の combo_damage の最大）。"""
    dmg = 0
    for fr in frames[k:min(len(frames), k + 300)]:
        dmg = max(dmg, fr.p[dealer].get("combo_damage") or 0)
        if fr is not frames[k] and not _gt0(fr.p[victim].get("hitstun")) and (fr.p[dealer].get("combo_count") or 0) == 0:
            break
    return dmg or None


def _measure_turn(rep: Replay, frames: list, ev: "BlockEvent", def_free: int, atk_free: int, defender: int) -> None:
    """相手の連携が終わったあと（ガード硬直が明けてから）、自分が技を出したか・先に当たったのはどちらかを記録する。
    最初に起きたこと（自分の技が当たった/ガードさせた、相打ち、相手の技を被弾/ガードした）で止める。"""
    if not rep.act_st_names:
        return  # 行動状態の名前が無い古い記録では、技を出したか分からない
    atk = 1 - defender
    t0 = frames[def_free].stage_timer
    end_t = frames[atk_free].stage_timer + TURN_SCAN_FRAMES
    ev.turn_scanned = True
    last = def_free
    t_atk = frames[atk_free].stage_timer
    for k in range(def_free, len(frames)):
        f = frames[k]
        if f.stage_timer > end_t:
            break
        last = k
        if k >= atk_free and ev.atk_press_delay is None and _act_name(rep, f.p[atk]) in PRESS_ACT_ST:
            # 攻めていた側が、動けるようになってから技を出した（出し直し・暴れ）
            ev.atk_press_delay = f.stage_timer - t_atk
            ev.atk_press_action = f.p[atk].get("action_id")
            ev.atk_press_state = _act_name(rep, f.p[atk])
        if k > def_free:
            pd, cd, pa, ca = frames[k - 1].p[defender], f.p[defender], frames[k - 1].p[atk], f.p[atk]
            me_hit = _hit_at(rep, frames, k, defender)
            pressed = ev.turn_press_delay is not None
            my_hit = pressed and _hit_landed(pd, cd, pa, ca)
            if me_hit or my_hit:
                ev.turn_result = "trade" if me_hit and my_hit else ("got_hit" if me_hit else "hit")
                if me_hit:
                    ev.turn_opp_action = ca.get("action_id")
                if my_hit:
                    ev.turn_contact = f.stage_timer - t0
                    ev.turn_damage = _combo_damage(frames, k, defender, atk)
                    ev.turn_counter = any(_gt0(fr.p[atk].get("counter_fw")) for fr in frames[k:k + 3])
                break
            if pressed and _gt0(ca.get("blockstun")) and not _gt0(pa.get("blockstun")):
                ev.turn_result = "guarded"
                ev.turn_contact = f.stage_timer - t0
                break
            if _gt0(cd.get("blockstun")) and not _gt0(pd.get("blockstun")):
                ev.turn_result = "blocked"
                ev.turn_opp_action = ca.get("action_id")
                break
        if ev.turn_press_delay is None and _act_name(rep, f.p[defender]) in PRESS_ACT_ST:
            ev.turn_press_delay = f.stage_timer - t0
            ev.turn_press_action = f.p[defender].get("action_id")
            ev.turn_press_state = _act_name(rep, f.p[defender])
    ev.turn_did = _summarize_actions(rep, frames[def_free:last + 1], defender)


REV_POS_FRAMES = 40  # 不利なのに暴れた: 相手が動けるようになってから何F分、相手から見た位置を記録するか


def _measure_rev_positions(frames: list, ev: "BlockEvent", atk_free: int, defender: int) -> None:
    """相手が動けるようになったフレームから、相手の位置 → 自分のやられ判定・投げられ判定までの距離（_measure_positions の攻守逆）。"""
    atk = 1 - defender
    x0 = frames[atk_free].p[atk].get("posX")
    me0 = frames[atk_free].p[defender].get("posX")
    seg = frames[atk_free:atk_free + REV_POS_FRAMES]
    ev.rev_distances = [abs(f.p[atk]["posX"] - f.p[defender]["posX"]) for f in seg
                        if f.p[atk].get("posX") is not None and f.p[defender].get("posX") is not None]
    if x0 is not None and me0 is not None:
        toward = 1 if me0 >= x0 else -1
        for f in seg:
            h, th = f.p[defender].get("hurt_x"), f.p[defender].get("thurt_x")
            ev.rev_gaps.append(None if h is None else toward * (h - x0))
            ev.rev_tgaps.append(None if th is None else toward * (th - x0))


CANCEL_ACT_ST = {"ATCK", "SPECIAL", "SUPER"}  # キャンセルで出す行動（通常技・必殺技・ドライブラッシュ・SA）


def _move_names(rep: Replay, side: int) -> dict:
    """action_id → ゲーム内部の技名。技名の表が読めていない古い記録では空。"""
    cache = rep.__dict__.setdefault("_move_names", {})
    if side not in cache:
        names = (rep.info.get("move_names") or {}).get(f"p{side + 1}")
        out = {}
        if valid_name_table(names):
            for k, v in names.items():
                try:
                    out[int(k)] = v
                except ValueError:
                    pass
        cache[side] = out
    return cache[side]


# 技名のこの部分が新しく付いた切り替わりは、相手の入力ではなく技の続き（昇龍拳の START → END、空中技の着地、
# ガードされたときの分岐 _Guard、ヒット時の分岐 _HIT、押しっぱなしの _Loop）
_PHASE_TOKENS = {"END", "LAND", "LANDING", "GUARD", "HIT", "LOOP"}
# 強さだけが変わる切り替わり（溜め段階・OD版への切り替わりなど）も同じ技の続き
_STRENGTH_TOKENS = {"L", "M", "H", "MH", "OD", "EX", "MAX", "NORMAL", "START"}


def _same_move_phase(prev_name: str, cur_name: str) -> bool:
    """技名から、prev → cur が同じ技の続き（相手の入力によるキャンセルではない）か。"""
    pt, ct = prev_name.upper().split("_"), cur_name.upper().split("_")
    if any(t in _PHASE_TOKENS for t in ct):
        return True
    def base(ts):
        return [t for t in ts if t not in _STRENGTH_TOKENS]
    return base(pt) == base(ct)


def _cancel_after(rep: Replay, frames: list, a: int, b: int, atk: int) -> int | None:
    """frames[a+1:b] の間で、相手がガードさせた技からキャンセルして新しい行動（技・必殺技・ドライブラッシュ・SA）を
    出したフレーム。キャンセルした時点で、その後どうするかは相手しだいなので確定反撃の場面ではなくなる。
    技の続き（昇龍拳の START → END、着地、ガード時の分岐など）は別の action_id に切り替わっても技名で見分けて
    キャンセルとはみなさない。技名の表が読めていない古い記録では見分けられないので、キャンセルは無いものとして扱う。"""
    names = _move_names(rep, atk)
    if not names:
        return None
    for k in range(a + 1, b):
        prev, cur = frames[k - 1].p[atk], frames[k].p[atk]
        aid, paid = cur.get("action_id"), prev.get("action_id")
        if aid is None or aid == paid:
            continue
        af = cur.get("action_frame")
        if af is None or af > 1:  # 前の動作からフレームが続いている = 技の後半への切り替わり
            continue
        st, pst = _act_name(rep, cur), _act_name(rep, prev)
        if (st is not None and st not in CANCEL_ACT_ST) or (pst is not None and pst not in CANCEL_ACT_ST):
            continue  # 動けるようになった・食らった・着地した など
        pn, cn = names.get(paid), names.get(aid)
        if not pn or not cn or _same_move_phase(pn, cn):
            continue  # 同じ技の続き（名前が分からない動作も、キャンセルとは決めつけない）
        return k
    return None


def _cancel_chain(frames: list, c: int, end: int, atk: int) -> list:
    """キャンセルしてから end までに相手が出した行動の action_id（順に）。"""
    out = []
    for f in frames[c:end]:
        aid = f.p[atk].get("action_id")
        if aid is not None and (not out or out[-1] != aid):
            out.append(aid)
    return out


def find_block_events(rep: Replay, frames: list, defender: int, cfg: dict) -> list:
    atk = 1 - defender
    max_window = int(cfg.get("max_window_frames", 90))
    offset = int(cfg.get("advantage_offset", 0))
    events = []
    n = len(frames)
    i = 1
    while i < n:
        d_prev, d_cur = frames[i - 1].p[defender], frames[i].p[defender]
        if not (_gt0(d_cur.get("blockstun")) and (not _gt0(d_prev.get("blockstun")) or _zero_gap_block(frames, i, defender))):
            i += 1
            continue
        start = i
        # ガード硬直が切れるまで進める（連続ガードは1つのイベントとしてまとめる）
        # 途中で食らったら、そこで区切る（食らったときのヒットストップまでガードに含めると、
        # 被弾中の時間を「相手の隙」と数えてしまう）
        j = i
        blocked_action = frames[start].p[atk].get("action_id")  # 最後にガードさせられた技
        blocked_at = start
        hit_in_string = False
        zero_gap = False
        while j < n and (_gt0(frames[j].p[defender].get("blockstun")) or _gt0(frames[j].p[defender].get("hitstop"))):
            if j > start:
                pd, cd = frames[j - 1].p[defender], frames[j].p[defender]
                if _got_hit(rep, pd, cd):
                    hit_in_string = True
                    break
                if _zero_gap_block(frames, j, defender):
                    # ガード硬直が明けた最初のフレームに次の攻撃をガードした（隙間 0F）: 連続ガードではないので、ここで区切る
                    zero_gap = True
                    break
                if (cd.get("blockstun") or 0) > (pd.get("blockstun") or 0):
                    blocked_action = frames[j].p[atk].get("action_id")
                    blocked_at = j
            j += 1
        if j >= n:
            break
        def_free = j
        ev = BlockEvent(
            defender=defender,
            round=frames[start].round,
            round_timer=frames[start].round_timer,
            stage_timer=frames[start].stage_timer,
            attacker_action=frames[def_free - 1].p[atk].get("action_id"),
            attacker_action_frame=frames[def_free - 1].p[atk].get("action_frame"),
            distance=None,
            advantage=None,
            advantage_source="observed",
            outcome="unknown",
            defender_burnout=bool(frames[def_free].p[defender].get("burnout")),
            defender_drive=frames[def_free].p[defender].get("drive"),
            defender_super=frames[def_free].p[defender].get("super"),
            defender_hp=frames[def_free].p[defender].get("hp"),
        )
        ev.blocked_action = blocked_action
        ev.last_block_st = frames[blocked_at].stage_timer
        a_at_free, d_at_free = frames[def_free].p[atk], frames[def_free].p[defender]
        if a_at_free.get("posX") is not None and d_at_free.get("posX") is not None:
            ev.distance = abs(a_at_free["posX"] - d_at_free["posX"])

        if hit_in_string:
            # ガード硬直が切れたのと同じフレームに次の攻撃を食らった（隙間 0F。確反の場面ではない）
            ev.outcome = "pressure"
            ev.note = L("相手の連携が継続（確反ではない）", "Opponent continued pressure (not a punish)")
            ev.defender_did = _summarize_actions(rep, frames[def_free:def_free + 1], defender)
            _measure_gap(rep, frames, ev, def_free, def_free, defender)
            if _first_free_frame(frames, def_free, defender):
                ev.gap_zero = True
                ev.attacker_action = blocked_action
                # 硬直が明けたそのフレームに技を出して潰された（カウンターを受けた）。記録ではもう被弾しているので、カウンターで見分ける
                ev.gap_pressed = ev.gap_pressed or any(_gt0(fr.p[defender].get("counter_fw")) for fr in frames[def_free:def_free + 3])
                ev.gap_pressed_any = ev.gap_pressed_any or ev.gap_pressed
            events.append(ev)
            i = def_free
            continue

        if zero_gap:
            ev.outcome = "pressure"
            ev.gap_zero = True
            ev.note = L("相手の連携が継続（確反ではない）", "Opponent continued pressure (not a punish)")
            ev.attacker_action = blocked_action
            ev.defender_did = _summarize_actions(rep, frames[def_free:def_free + 1], defender)
            _measure_gap(rep, frames, ev, def_free, def_free, defender)
            events.append(ev)
            i = def_free   # このフレームからのガードは、次のイベントとして調べる
            continue

        # 攻撃側が空中なら対象外（めくり・飛び込みなど）
        if (a_at_free.get("posY") or 0) > 0.05:
            ev.outcome = "not_punishable"
            ev.note = L("相手が空中", "Opponent airborne")
            events.append(ev)
            i = def_free
            continue

        # 攻撃側が動けるようになるフレーム（atk_free）と、防御側の攻撃が当たったフレーム（hit_at）を探す
        atk_free = None
        hit_at = None
        pressured = False
        press_at = None
        cur_action = frames[start].p[atk].get("action_id")
        names_known = _is_busy(rep, frames[start].p[atk]) is not None
        limit = min(n, def_free + max_window)
        for k in range(start + 1, limit):
            prev, cur = frames[k - 1], frames[k]
            a_prev, a_cur = prev.p[atk], cur.p[atk]
            if k >= def_free:
                if hit_at is None and _hit_landed(prev.p[defender], cur.p[defender], a_prev, a_cur):
                    hit_at = k
                    break
                # 防御側が再びガード/被弾 → 相手の連携が続いている
                if k > def_free and (
                    (_gt0(cur.p[defender].get("blockstun")) and not _gt0(prev.p[defender].get("blockstun")))
                    or _got_hit(rep, prev.p[defender], cur.p[defender])
                ):
                    pressured = True
                    press_at = k
                    break
            busy = _is_busy(rep, a_cur)
            if names_known and busy is False:
                atk_free = k
                break
            new_action = a_cur.get("action_id")
            if new_action == cur_action and _restarted(a_prev, a_cur):
                # 同じ技を出し終えてから、もう一度出した（立ち中P → 立ち中P、波動拳の連射など）。
                # 防御側がまだ固まっている間でも、出し直せた時点で攻撃側は動けている
                atk_free = k
                break
            if new_action != cur_action:
                is_cancel = False
                mf, af = a_prev.get("margin_frame"), a_prev.get("action_frame")
                if mf is not None and mf > 0 and af is not None:
                    is_cancel = af < mf - 1
                elif k < def_free:
                    is_cancel = True  # 防御側がまだ固まっている間の技変化はキャンセル扱い
                if is_cancel:
                    cur_action = new_action
                    continue
                atk_free = k
                break
            if not names_known and k >= def_free and _gt0(a_cur.get("end_frame")) \
                    and a_cur.get("action_frame") is not None and a_cur["action_frame"] >= a_cur["end_frame"]:
                atk_free = k
                break

        if atk_free is not None and atk_free < def_free:
            # 防御側がまだ固まっている間に相手が動けるようになり、次の技を出していた:
            # 表に出す「相手の技」は、次の技（def_free 直前の動作）ではなく、硬直が明けた技にする
            ev.attacker_action = frames[atk_free - 1].p[atk].get("action_id")
            ev.attacker_action_frame = frames[atk_free - 1].p[atk].get("action_frame")

        if pressured:
            window_frames = frames[def_free:press_at + 1]
        else:
            window_frames = frames[def_free:(atk_free if atk_free else (hit_at or limit)) + 1]
        ev.defender_did = _summarize_actions(rep, window_frames, defender)

        if hit_at is not None and (atk_free is None or hit_at <= atk_free + 1):
            ev.punish_counter = any(_gt0(fr.p[atk].get("counter_fw")) for fr in frames[hit_at:hit_at + 3])
            ev.punish_damage = _combo_damage(frames, hit_at, defender, atk)
            ev.punisher_action = frames[hit_at].p[defender].get("action_id")
            c = _cancel_after(rep, frames, blocked_at, hit_at, atk) if atk_free is None else None
            if c is not None:
                # 相手がガードさせた技からキャンセルして出した行動に当てた = 連携への割り込み（確反ではない）
                ev.outcome = "pressure"
                ev.gap_outcome = "interrupted"
                ev.gap_pressed = True
                ev.attacker_action = blocked_action
                chain = _cancel_chain(frames, c, hit_at, atk)
                ev.next_action = chain[-1] if chain else None
                ev.via_actions = chain[:-1]
                _measure_positions(frames, ev, def_free, hit_at, defender)
            else:
                ev.outcome = "punished"
                rem = _estimate_remaining(a_at_free)
                if rem is not None:
                    ev.advantage = rem + offset
                    ev.advantage_source = "estimated"
            events.append(ev)
            i = def_free
            continue

        if pressured:
            ev.outcome = "pressure"
            ev.note = L("相手の連携が継続（確反ではない）", "Opponent continued pressure (not a punish)")
            if blocked_action is not None and atk_free is None:
                # 相手は動けるようにならないまま次の技へつないだ（チェーン・キャンセル）: 「相手の技」はガードした技
                ev.attacker_action = blocked_action
            _measure_gap(rep, frames, ev, def_free, press_at, defender)
            events.append(ev)
            i = def_free
            continue

        if _shot_source(frames, blocked_at, atk) == "foreign":
            # 弾を出した技とは別の動作中に、飛び道具・設置技をガードした: 相手の硬直はその弾と関係ないので、
            # 確反・打ち返し・暴れの判定はしない
            ev.outcome = "not_punishable"
            ev.note = L("飛び道具・設置技をガード（出した技とは別の動作中。判定の対象外）",
                        "Blocked a projectile/trap thrown earlier (not judged)")
            events.append(ev)
            i = def_free
            continue

        if atk_free is None:
            ev.outcome = "unknown"
            ev.note = L("相手の硬直終了を検出できず", "Could not detect end of opponent's recovery")
            events.append(ev)
            i = def_free
            continue

        if _cancel_after(rep, frames, blocked_at, atk_free, atk) is not None:
            # ガードさせた技からキャンセルして連携を続けた（ドライブラッシュ・必殺技など）: その後どうするかは
            # 相手しだいなので、確定反撃の場面としては数えない
            ev.outcome = "pressure"
            ev.note = L("相手がキャンセルして連携を継続（確反ではない）", "Opponent cancelled to continue (not a punish)")
            events.append(ev)
            i = def_free
            continue

        ev.advantage = frames[atk_free].stage_timer - frames[def_free].stage_timer + offset
        link_at = _find_link_contact(rep, frames, def_free, defender, int(cfg.get("link_gap_max_frames", LINK_GAP_MAX)))
        if link_at is not None:
            # 技の出し直し（小P刻み→中足など）: ガード硬直が明けてから次の技が当たるまでを隙間として測る
            ev.gap_link = True
            _measure_gap(rep, frames, ev, def_free, link_at, defender)  # 位置は link_at まで記録（atk_free までを含む）
            for k in range(atk_free, link_at + 1):
                a_k = frames[k].p[atk]
                if (_act_name(rep, a_k) or "") in LEARN_BUSY and \
                        (k == atk_free or frames[k - 1].p[atk].get("action_id") != a_k.get("action_id")):
                    ev.gap_delay = k - atk_free  # 相手が動けるようになってから次の技を出すまで
                    break
            if atk_free <= def_free:
                # 防御側が固まっている間に相手が出し直した: 自分の行動は次の技が当たるまでで見る
                ev.defender_did = _summarize_actions(rep, frames[def_free:link_at + 1], defender)
        else:
            _measure_positions(frames, ev, def_free, atk_free, defender)
        # 連携が終わったあとの自分の行動: 有利なら judge_turn()（打ち返し）、不利・五分なら judge_mash()（暴れ）で判定する
        _measure_turn(rep, frames, ev, def_free, atk_free, defender)
        if ev.advantage <= 0:
            _measure_rev_positions(frames, ev, atk_free, defender)
        ev.outcome = "pending"  # judge() で missed / not_punishable を決める
        events.append(ev)
        i = def_free
    return events


# ---------------------------------------------------------------------------
# 当たり判定からの技の実測（発生・リーチ）
# ---------------------------------------------------------------------------
# 自分が何もしていない（またはガード・被弾中の）状態から攻撃を始めた場面を拾い、
# 「最初に攻撃判定が出たフレーム」＝発生、「攻撃判定の一番前の端 − 技を出した位置」＝リーチ として記録する。
# 連携の2段目や派生技は、直前も攻撃中なので拾わない。

LEARN_BUSY = {"ATCK", "SPECIAL", "SUPER"}
LEARN_MAX_FRAMES = 120
# これを超えるリーチは計測ミスとみなして捨てる（投げは最長のコマンド投げでも 2 前後）
LEARN_MAX_REACH = {"strike": 8.0, "throw": 2.5}
LEARN_MAX_SHOT_REACH = 20.0  # 飛び道具は画面端まで届くので別枠
LEARN_PROFILE_FRAMES = 15  # 発生から何フレーム分、先端の位置を記録するか
# 今の公式データが対応しているキャラクター調整（YYYYMMDD）と、その調整が配信された時刻（記録のファイル名の日時と同じ形）。
# これより前に保存された記録は調整前のものとして、実測（LearnedDB）に混ぜない。調整前の実測は退避して使わない
GAME_PATCH = ("20261217", "20261217_120000")
LEARNED_DB_VERSION = 5  # 計測方法を直したら上げる（古い実測データは捨てて、残っている記録から作り直す）。5: 全体F（totals）を追加


SUPER_FREEZE_MIN = 20  # これ以上続けて相手が完全に止まっていたら SA の暗転とみなす


def _freeze_frames(frames: list, i: int, k: int, other: int) -> int:
    """frames[i..k] の間で、相手（other）が完全に止まっていた（暗転中の）フレーム数。"""
    total = run = 0
    keys = ("action_id", "action_frame", "posX", "hitstun", "blockstun")
    for m in range(i + 1, k + 1):
        a, b = frames[m - 1].p[other], frames[m].p[other]
        if all(a.get(c) == b.get(c) for c in keys) and not (a.get("hitstop") or b.get("hitstop")):
            run += 1
            continue
        if run >= SUPER_FREEZE_MIN:
            total += run
        run = 0
    return total + (run if run >= SUPER_FREEZE_MIN else 0)


def _learn_samples(rep: Replay) -> list:
    """(キャラID, 技ID, 種類, 発生, 最大リーチ, ゲージ種別, 消費量, 発生から1Fごとのリーチ) のリスト。"""
    out = []
    if not rep.act_st_names:
        return out
    rounds = split_rounds(rep)

    def busy(p):
        st = p.get("act_st")
        return st is not None and rep.act_st_names.get(int(st), "") in LEARN_BUSY

    for side in (0, 1):
        cid = rep.char_id(side)
        if cid is None:
            continue
        for frames in rounds.values():
            n = len(frames)
            for i in range(1, n):
                prev, cur = frames[i - 1].p[side], frames[i].p[side]
                if not busy(cur) or busy(prev):
                    continue
                if (cur.get("posY") or 0) > 0.05 or cur.get("posX") is None or cur.get("action_id") is None:
                    continue
                face = cur.get("facing")
                if face not in (1, -1):
                    ox = frames[i].p[1 - side].get("posX")
                    if ox is None:
                        continue
                    face = 1 if ox >= cur["posX"] else -1
                x0, t0 = cur["posX"], frames[i].stage_timer
                aid0 = cur["action_id"]
                # 技を出した時点で既に飛んでいる飛び道具は、この技のものではないので使わない
                shot_ok = prev.get("shot_x") is None and cur.get("shot_x") is None
                shot_used = False

                def front(p, col):
                    """その列の攻撃判定の先端（打撃なら自分の飛び道具も含め、一番前のもの）。"""
                    nonlocal shot_used
                    v = p.get(col)
                    if col == "atk_x" and shot_ok and p.get("shot_x") is not None:
                        sv = p["shot_x"]
                        if v is None or face * (sv - v) > 0:
                            shot_used = True
                            return sv
                    return v

                found = None
                for k in range(i, min(n, i + LEARN_MAX_FRAMES)):
                    pk = frames[k].p[side]
                    if not busy(pk) or (pk.get("hitstun") or 0) > 0:
                        break
                    for kind, col in (("strike", "atk_x"), ("throw", "thr_x")):
                        if front(pk, col) is not None:
                            found = (k, kind, col)
                            break
                    if found:
                        break
                if not found:
                    continue
                k, kind, col = found
                reach = None
                prof = []
                for m in range(k, min(n, k + 30)):
                    v = front(frames[m].p[side], col)
                    if v is None:
                        break
                    r = face * (v - x0)
                    reach = r if reach is None else max(reach, r)
                    if len(prof) < LEARN_PROFILE_FRAMES:
                        prof.append(round(r, 3))
                # 発生は技自身のフレーム数で数える（SA の暗転中は stage_timer だけ進むため）
                pk = frames[k].p[side]
                if pk.get("action_id") == aid0 and pk.get("action_frame") is not None:
                    startup = int(pk["action_frame"]) + 1
                else:
                    startup = frames[k].stage_timer - t0 + 1
                if rep.act_st_names.get(int(cur["act_st"]), "") == "SUPER":
                    # SA の暗転中は技のフレームも進むので、相手が完全に止まっていたフレーム数を引く
                    startup -= _freeze_frames(frames, i, k, 1 - side)
                cap = LEARN_MAX_SHOT_REACH if shot_used else LEARN_MAX_REACH[kind]
                if reach is None or startup < 1 or startup > 90 or not -1.0 < reach <= cap:
                    continue
                res, cost = None, 0
                win = [f.p[side] for f in frames[i:min(n, i + 6)]]
                d0, s0 = prev.get("drive"), prev.get("super")
                if d0 is not None:
                    drop = d0 - min((p.get("drive") if p.get("drive") is not None else d0) for p in win)
                    if drop >= 5000:
                        res, cost = "drive", int(round(drop / 10000.0)) * 10000
                if s0 is not None:
                    drop = s0 - min((p.get("super") if p.get("super") is not None else s0) for p in win)
                    if drop >= 5000:
                        res, cost = "super", int(round(drop / 10000.0)) * 10000
                out.append((str(cid), str(int(cur["action_id"])), kind, int(startup), round(float(reach), 3), res, cost,
                            tuple(prof)))
    return out


def _gauge_spent(frames: list, i: int, side: int) -> str:
    """frames[i] で出した技が使ったゲージ（"OD" / "DI" / "SA1"〜"SA3" / ""）。出す直前から6F以内（その技を続けている間）の減り方で見る。
    （中波動拳が1F後に OD 波動拳に変わったときなど、次の技が使ったゲージを数えない）"""
    prev = frames[i - 1].p[side]
    aid = frames[i].p[side].get("action_id")
    win = []
    for f in frames[i:i + 6]:
        if f.p[side].get("action_id") != aid:
            break
        win.append(f.p[side])
    for col, kind in (("super", "super"), ("drive", "drive")):
        v0 = prev.get(col)
        if v0 is None:
            continue
        drop = v0 - min((p.get(col) if p.get(col) is not None else v0) for p in win)
        if drop >= 5000:
            return _learned_resource({"resource": kind, "cost": int(round(drop / 10000.0)) * 10000}) or ""
    return ""


def _action_startup(frames: list, i: int, side: int) -> int | None:
    """frames[i] で始まった技の発生F（その技自身のフレーム数で、攻撃判定・投げ判定・新しい飛び道具が最初に出たフレーム）。
    別の技から続けて出した技でも、その技の始まりから数える。判定が出る前に別の動作に変わったら None。"""
    p0 = frames[i].p[side]
    aid = p0.get("action_id")
    shot0 = frames[i - 1].p[side].get("shot_x") is not None
    for f in frames[i:i + 90]:
        p = f.p[side]
        if p.get("action_id") != aid or p.get("action_frame") is None:
            return None
        if p.get("atk_x") is not None or p.get("thr_x") is not None or (not shot0 and p.get("shot_x") is not None):
            return int(p["action_frame"]) + 1
        if p.get("shot_x") is None:
            shot0 = False  # 前の飛び道具が消えた（ここから出た弾はこの技のもの）
    return None


def _start_samples(rep: Replay) -> list:
    """(キャラID, 技ID, 全体F, ゲージ消費, 発生F) のリスト。技を出すたびに1つ（派生・連携の途中で出した技も含む）。
    全体F = 技を出した瞬間（action_frame 0）の margin_frame。ため・入力待ちで伸びることはあっても、
    技を出した時点の値は公式の「持続の終わり＋硬直」と同じになる。
    ゲージ消費は、使っていれば必ず記録し、「使っていない」は何もしていない状態から出したときだけ記録する
    （OD 昇龍拳の着地のように、ゲージを使う技の後半の動作は、それ自体ではゲージを使わないため）。"""
    out = []
    names = rep.act_st_names or {}

    def busy(p):
        st = p.get("act_st")
        return st is None or names.get(int(st), "") in LEARN_BUSY
    for side in (0, 1):
        cid = rep.char_id(side)
        if cid is None:
            continue
        for frames in split_rounds(rep).values():
            for i in range(1, len(frames)):
                prev, cur = frames[i - 1].p[side], frames[i].p[side]
                aid, mf = cur.get("action_id"), cur.get("margin_frame")
                if aid is None or aid == prev.get("action_id") or cur.get("action_frame") != 0 or not mf or mf <= 0:
                    continue
                res = _gauge_spent(frames, i, side)
                if not res and (not names or busy(prev)):
                    res = None
                out.append((str(cid), str(int(aid)), int(mf), res, _action_startup(frames, i, side)))
    return out


def _mode(counts: dict):
    return max(counts.items(), key=lambda kv: (kv[1], kv[0]))[0] if counts else None


def valid_name_table(names) -> bool:
    """技名の表が正しく読めているか。同じ名前ばかり（例: 全部 "BAS_STD_Loop"）なら読み取り失敗とみなす。"""
    if not isinstance(names, dict) or not names:
        return False
    counts: dict = {}
    for v in names.values():
        counts[v] = counts.get(v, 0) + 1
    return len(names) < 10 or max(counts.values()) * 4 <= len(names)


class LearnedDB:
    """実測した技のデータベース。path を渡すとファイルに保存して、試合をまたいで蓄積する。"""

    def __init__(self, path: str | None = None):
        self.path = path
        self.files: list = []
        self.chars: dict = {}
        self.names: dict = {}   # キャラID → {技ID: ゲーム内部の技名}（記録スクリプトが保存したもの）
        # キャラID → {技ID: {"t": {全体F: 回数}, "r": {ゲージ消費: 回数}, "s": {発生F: 回数}}}（技を出すたびに記録。派生・連携の途中で出た技も含む）
        # 全体F = 技を出した瞬間の margin_frame（公式の「持続の終わり＋硬直」と同じ）
        self.starts: dict = {}
        # キャラID → {技ID X: {技ID Y: {"n": 回数, "k": "cancel"/"tc"}}}（X をガードさせてから Y に続けて打ち返しを潰せた連携。読み合いの判定用）
        self.reads: dict = {}
        self.read_files: list = []
        self.patch = ""   # この実測が対応しているキャラクター調整（GAME_PATCH[0]）
        if path and os.path.exists(path):
            try:
                with open(path, encoding="utf-8") as f:
                    raw = json.load(f)
                if raw.get("version") == LEARNED_DB_VERSION:
                    self.files = list(raw.get("files", []))
                    self.chars = raw.get("chars", {})
                    # 読み取りに失敗した表（全部 BAS_STD_Loop など）は捨てる
                    self.names = {c: t for c, t in (raw.get("names") or {}).items() if valid_name_table(t)}
                    self.starts = raw.get("starts") or {}
                    self.reads = raw.get("reads") or {}
                    self.read_files = list(raw.get("read_files") or [])
                    self.patch = raw.get("patch") or ""
            except (OSError, ValueError):
                pass
        self._roll_patch()

    def add_replay(self, rep: Replay) -> int:
        key = os.path.basename(rep.path)
        self.add_names(rep)
        if key in self.files:
            return 0
        samples = _learn_samples(rep)
        for cid, aid, kind, startup, reach, res, cost, prof in samples:
            mv = self.chars.setdefault(cid, {}).setdefault(aid, {"n": 0, "kind": {}, "startup": {}, "res": {}, "reach": [], "prof": []})
            mv["n"] += 1
            mv["kind"][kind] = mv["kind"].get(kind, 0) + 1
            mv["startup"][str(startup)] = mv["startup"].get(str(startup), 0) + 1
            rk = f"{res}:{cost}" if res else "none"
            mv["res"][rk] = mv["res"].get(rk, 0) + 1
            mv["reach"] = (mv["reach"] + [reach])[-40:]
            mv["prof"] = (mv.get("prof", []) + [list(prof)])[-40:]
        for cid, aid, total, res, startup in _start_samples(rep):
            st = self.starts.setdefault(cid, {}).setdefault(aid, {"t": {}, "r": {}, "s": {}})
            st["t"][str(total)] = st["t"].get(str(total), 0) + 1
            if res is not None:
                st["r"][res] = st["r"].get(res, 0) + 1
            if startup is not None:
                st.setdefault("s", {})[str(startup)] = st.setdefault("s", {}).get(str(startup), 0) + 1
        self.files.append(key)
        return len(samples)

    def _roll_patch(self) -> None:
        """実測が今のキャラクター調整より前のものなら、ファイルを退避して実測（発生・全体F・リーチ・連携）を空にする。
        技名の表と、取り込み済みの記録の一覧は残す（調整前の記録を、これからの実測に取り込まないように）。"""
        if self.patch == GAME_PATCH[0]:
            return
        if self.chars or self.starts or self.reads:
            if self.path and os.path.exists(self.path):
                base, ext = os.path.splitext(self.path)
                try:
                    shutil.copyfile(self.path, f"{base}.before_{GAME_PATCH[0]}{ext}")
                except OSError:
                    pass
            self.chars, self.starts, self.reads = {}, {}, {}
        self.patch = GAME_PATCH[0]

    @staticmethod
    def captured_at(rep: Replay) -> str | None:
        """記録を保存した日時（YYYYMMDD_HHMMSS）。ファイル名から、無ければ記録の saved_at から。"""
        m = re.search(r"sf6punish_(\d{8}_\d{6})", os.path.basename(rep.path or ""))
        if m:
            return m.group(1)
        sa = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2}) (\d{2}):(\d{2}):(\d{2})", str(rep.info.get("saved_at") or ""))
        return "".join(sa.groups()[:3]) + "_" + "".join(sa.groups()[3:]) if sa else None

    def is_before_patch(self, rep: Replay) -> bool:
        """今のキャラクター調整より前に保存された記録か（日時が分からなければ調整後として扱う）。"""
        at = self.captured_at(rep)
        return at is not None and at < GAME_PATCH[1]

    def scratch(self) -> "LearnedDB":
        """保存しない複製（調整前の記録を解析するとき、その試合の実測をこれからの実測に混ぜないため）。"""
        import copy
        db = LearnedDB(None)
        db.files, db.chars, db.names, db.starts = list(self.files), copy.deepcopy(self.chars), copy.deepcopy(self.names), copy.deepcopy(self.starts)
        db.reads, db.read_files, db.patch = copy.deepcopy(self.reads), list(self.read_files), self.patch
        return db

    def add_names(self, rep: Replay) -> None:
        for side, tag in ((0, "p1"), (1, "p2")):
            names = (rep.info.get("move_names") or {}).get(tag)
            cid = rep.char_id(side)
            if isinstance(names, dict) and valid_name_table(names) and cid is not None:
                self.names.setdefault(str(cid), {}).update({str(int(k)): str(v) for k, v in names.items()})

    def add_reads(self, key: str, char_id, pairs) -> None:
        """読み合いの連携（X → Y）を記録する。同じ記録（key）は1回だけ数える。"""
        if not self.path or key in self.read_files or char_id is None:
            return
        tbl = self.reads.setdefault(str(char_id), {})
        for x, y, kind in pairs:
            if x is None or y is None:
                continue
            row = tbl.setdefault(str(x), {}).setdefault(str(y), {"n": 0, "k": kind})
            row["n"] += 1
        self.read_files.append(key)

    def read_conts(self, char_id) -> dict:
        """X(int) → {Y(int): (回数, 種類)}。"""
        return {int(x): {int(y): (r["n"], r.get("k") or "cancel") for y, r in ys.items()}
                for x, ys in (self.reads.get(str(char_id)) or {}).items()}

    def startups(self, char_id) -> dict:
        """技ID(int) → 実測した発生F（毎回同じ発生のものだけ）。"""
        out = {}
        for aid, mv in (self.chars.get(str(char_id)) or {}).items():
            counts = mv.get("startup") or {}
            if counts and max(counts.values()) * 2 >= sum(counts.values()):
                out[int(aid)] = int(_mode(counts))
        return out

    def move_totals(self, char_id, key: str = "t") -> dict:
        """技ID(int) → 記録した全体F（key="s" なら、その技自身のフレーム数で数えた発生F）。毎回同じ値のものだけ。"""
        out = {}
        for aid, st in (self.starts.get(str(char_id)) or {}).items():
            counts = st.get(key) or {}
            if counts and max(counts.values()) * 2 >= sum(counts.values()):
                out[int(aid)] = int(_mode(counts))
        return out

    def move_resources(self, char_id) -> dict:
        """技ID(int) → 実測したゲージ消費（"OD" / "DI" / "SA1"〜"SA3" / ""＝消費なし）。記録の無い技は含めない。
        技を出すたびの記録（starts）を使い、毎回同じでなければ含めない。無ければ発生を実測したときの記録（chars）。"""
        out = {}
        for aid, st in (self.starts.get(str(char_id)) or {}).items():
            counts = st.get("r") or {}
            if counts and max(counts.values()) * 2 > sum(counts.values()):
                out[int(aid)] = _mode(counts)
        for aid, mv in (self.chars.get(str(char_id)) or {}).items():
            if int(aid) in out:
                continue
            res = _mode(mv.get("res") or {})
            if res is None:
                continue
            r, _, c = res.partition(":")
            out[int(aid)] = "" if r == "none" else (_learned_resource({"resource": r, "cost": int(c or 0)}) or "")
        return out

    def namer(self, char_id, framedata: dict | None) -> "MoveNamer":
        internal = {int(k): v for k, v in (self.names.get(str(char_id)) or {}).items()}
        return MoveNamer(internal, (framedata or {}).get(str(char_id)), self.startups(char_id), KNOWN_MOVES.get(str(char_id)),
                         self.move_totals(char_id), self.move_resources(char_id), self.move_totals(char_id, "s"))

    def moves(self, char_id) -> dict:
        """技ID → {kind, startup, reach, profile, resource, cost, n}"""
        out = {}
        for aid, mv in (self.chars.get(str(char_id)) or {}).items():
            if not mv.get("reach") or not mv.get("startup"):
                continue   # 発生をまだ測っていない（キャラクター調整の後、測り直し待ち）
            reaches = sorted(mv["reach"])
            profs = [p for p in mv.get("prof", []) if p]
            profile = []
            for j in range(LEARN_PROFILE_FRAMES):  # フレームごとの中央値（半分以上の記録にあるフレームまで）
                vals = sorted(p[j] for p in profs if len(p) > j)
                if not vals or len(vals) * 2 < len(profs):
                    break
                profile.append(vals[len(vals) // 2])
            res = _mode(mv["res"]) or "none"
            r, _, c = res.partition(":")
            out[aid] = {
                "kind": _mode(mv["kind"]) or "strike",
                "startup": int(_mode(mv["startup"])),
                "reach": reaches[len(reaches) // 2],
                "profile": tuple(profile),
                "resource": None if r == "none" else r,
                "cost": int(c or 0),
                "n": mv["n"],
            }
        return out

    def save(self):
        if not self.path:
            return
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"version": LEARNED_DB_VERSION, "files": self.files[-2000:], "chars": self.chars, "names": self.names,
                       "starts": self.starts, "reads": self.reads, "read_files": self.read_files[-2000:],
                       "patch": self.patch}, f, ensure_ascii=False)
        os.replace(tmp, self.path)


# 内部名と発生Fだけでは公式の技名が決まらない技の、確認済みの対応（キャラID → {技ID: (内部名, 公式の技名)}）。
# 内部名が一致したときだけ使う（アップデートで技IDがずれても、別の技に名前を付けないように）。
KNOWN_MOVES = {
    "2": {956: ("SPA_SYORYU_START", "中 ライジングアッパー")},
    "5": {1001: ("SPA_02_LOW", "弱 デガジェ")},
    "7": {957: ("SPA_SP1", "弱 トルバラン"), 958: ("SPA_SP1", "弱 トルバラン")},
    "10": {958: ("SPA_SYORYU_START_FUNJIN", "OD 昇龍拳")},
    "11": {974: ("SPA_3_M_RollingSobat", "クイックローリングソバット")},
    "14": {957: ("SPA_SPINING_MIXER_H", "強 スピニング・ミキサー"), 666: ("ATK_3HK", "クレセントキック")},
    "34": {986: ("SPA_03", "弱 神気の巨巌")},  # 弱・中・強とも発生25F（どれでも判定は同じ）
}


STRENGTH_JA = {"L": "弱", "M": "中", "H": "強"}
_STRENGTH_PREFIX = re.compile(r"^(弱|中|強|OD)\s*")


def _nospace(s: str) -> str:
    return re.sub(r"\s+", "", s or "")


_ATK_RE = re.compile(r"^ATK_(J)?(79|\d)?([LMH])([PK])(?=_|$)")
_JUMP_DIRS = {"7", "8", "9", "79"}
_CMD_FAM_RE = re.compile(r"^(\d+)([LMH]?[PK]|PP|KK)$")  # SPA_236K → 236 + K（コマンドの形の内部名）

# 技以外の動作（歩き・ガード・被弾など）の内部名 → 表示名。前から順に最初に当てはまったもの
_STATE_RULES = [
    (r"^BAS_FORWARD", "前歩き"), (r"^BAS_BACKWARD", "後ろ歩き"),
    (r"^BAS_DASH_F", "前ステップ"), (r"^BAS_DASH_B", "バックステップ"),
    (r"^BAS_JUMP_N", "垂直ジャンプ"), (r"^BAS_JUMP_F", "前ジャンプ"), (r"^BAS_JUMP_B", "後ろジャンプ"),
    (r"^BAS_TRN", "振り向き"), (r"^BAS_DN", "ダウン"), (r"^BAS_TECH", "受け身"),
    (r"^BAS_(STD_)?CRH(?!_STD)", "しゃがみ"), (r"^BAS_(CRH_)?STD", "立ち"),
    (r"^(GRD|DRD)_", "ガード"), (r"^DPA_", "ドライブパリィ"), (r"^DMG_", "被弾"), (r"^DEM_", "演出"),
]
STATE_EN = {
    "前歩き": "Walk Forward", "後ろ歩き": "Walk Back", "前ステップ": "Forward Dash", "バックステップ": "Back Dash",
    "垂直ジャンプ": "Neutral Jump", "前ジャンプ": "Forward Jump", "後ろジャンプ": "Back Jump",
    "振り向き": "Turn Around", "ダウン": "Knockdown", "受け身": "Recovery Roll", "しゃがみ": "Crouch", "立ち": "Stand",
    "ガード": "Block", "ドライブパリィ": "Drive Parry", "被弾": "Hit", "演出": "Cinematic",
    "ドライブインパクト": "Drive Impact", "ドライブリバーサル": "Drive Reversal", "ドライブラッシュ": "Drive Rush",
}


def state_label(name: str) -> str | None:
    """技ではない動作の内部名（BAS_FORWARD_START, 5000_GRD_STD_START …）を読める名前に。分からなければ None。"""
    up = re.sub(r"^\d+_", "", (name or "").upper())
    for pat, ja in _STATE_RULES:
        if re.match(pat, up):
            return ja
    return None


def _cmd_parts(cmd: str):
    """公式のコマンド「236+LP>6+P」の最初の入力を（方向, ボタン）に。溜めの [4] は 4 として扱う。"""
    seg = (cmd or "").split(">")[0].split("/")[0]
    if "+" not in seg:
        return None, seg
    d, b = seg.split("+", 1)
    return d.replace("[", "").replace("]", ""), b
_BUTTON_TOKENS = {"LP", "MP", "HP", "LK", "MK", "HK"}
_VARIANT_WORDS = {"DELAY", "WALK", "DRINK", "MISS", "LOOP", "HOLD"}
_STAGE_RE = re.compile(r"^(.*?)\s*（(\d)段目）$")


def _atk_parts(up: str):
    """ATK_5LP_DRK_TC1 → (("", "5", "L", "P"), 1, ["DRK", "TC1"])。2つ目の値は「何発目の派生か」（0 = 元の技）。
    ターゲットコンボ（_TC1, _TC_TC）、ボタンの追加（_MK_HK）、2段目（_2ND）を数え、_DRK・_P・_G などの変化形は数えない。"""
    m = _ATK_RE.match(up)
    if not m:
        return None, 0, []
    toks = [t for t in up[m.end():].split("_") if t]
    n = 0
    for t in toks:
        tc = re.fullmatch(r"TC(\d)", t)
        if tc:
            n = max(n, int(tc.group(1)))
        elif t == "TC" or t in _BUTTON_TOKENS:
            n += 1
        elif t == "2ND":
            n = max(n, 1)
    return m.groups(), n, toks


class MoveNamer:
    """ゲーム内部の技名（ATK_5LP, SPA_SYORYU_START …）を公式の技名に直す。
    通常技・投げ・SA は名前の規則で、必殺技は「強さ（L/M/H/EX か技IDの並び）＋実測した発生F」で公式データと照合する。"""

    def __init__(self, internal: dict, fd_char: dict | None, startups: dict, known: dict | None = None,
                 totals: dict | None = None, resources: dict | None = None, action_startups: dict | None = None):
        self.internal = internal
        self.known = known or {}
        self.totals = totals or {}        # 技ID → 記録した全体F
        self.resources = resources or {}  # 技ID → 実測したゲージ消費（"OD" など。"" = 消費なし）
        self.action_startups = action_startups or {}  # 技ID → その技自身のフレーム数で数えた発生F（派生で出した技も含む）
        self.moves = (fd_char or {}).get("moves", [])
        self.startups = startups
        self._cache: dict = {}
        self._special = self._resolve_specials()
        self._supers = self._resolve_supers()
        self._chains = self._resolve_chains()

    def _official_startup(self, name):
        return next((m.get("startup") for m in self.moves if m["name"] == name), None)

    def _resolve_chains(self) -> dict:
        """ターゲットコンボや2段目の技（ATK_5LP_DRK_TC1 など）を、公式の「〇〇（2段目）」の技の組に対応させる。
        元の技（ATK_5LP）ごとに何段まであるかを数え、段数・1段目の発生F・実測した発生F が合う組を選ぶ。
        確かに決まったものから順に組を割り当てる（同じ組を2つの連携に使わない）。"""
        chains: dict = {}
        for aid, name in self.internal.items():
            parts, n, _ = _atk_parts(name.upper())
            if parts:
                c = chains.setdefault(parts, {"len": 1, "follow": {}})
                c["len"] = max(c["len"], n + 1)
                if n:
                    c["follow"].setdefault(n, []).append(aid)
        fams: dict = {}
        for m in self.moves:
            sm = _STAGE_RE.match(m["name"])
            if sm and m["cat"] in ("N", "U"):
                fams.setdefault(_nospace(sm.group(1)), {})[int(sm.group(2))] = m
        scored = []
        for parts, c in chains.items():
            if not c["follow"]:
                continue
            base_st = self._base_startup(parts)
            for fam, stages in fams.items():
                if not all(k + 1 in stages for k in c["follow"]):
                    continue
                first = stages.get(1, {}).get("startup")
                if first is not None and base_st is not None and abs(first - base_st) > 1:
                    continue  # 1段目の発生Fが元の技と合わない
                score = 3 if max(stages) == c["len"] else 0
                score += 1 if first is not None and first == base_st else 0
                for k, ids in c["follow"].items():
                    st = stages[k + 1].get("startup")
                    if st is not None and any(self.startups.get(a) == st for a in ids):
                        score += 2
                if score >= 3:
                    scored.append((score, parts, fam))
        out: dict = {}
        used_parts, used_fams = set(), set()
        scored.sort(key=lambda x: -x[0])
        for score, parts, fam in scored:
            if parts in used_parts or fam in used_fams:
                continue
            # 同じ点数で別の候補がまだ残っているなら決めない
            rivals = [x for x in scored if x[0] == score and (x[1] == parts) != (x[2] == fam)
                      and x[1] not in used_parts and x[2] not in used_fams]
            if rivals:
                continue
            used_parts.add(parts)
            used_fams.add(fam)
            out[parts] = fam
        return {"map": out, "fams": fams}

    def _base_startup(self, parts):
        """連携の元の技（立ち弱P など）の公式の発生F。"""
        j, d, st, btn = parts
        if j:
            return None
        if d in (None, "5", "2"):
            off = self._official_by_prefix(("N",), ("しゃがみ" if d == "2" else "立ち") + STRENGTH_JA[st] + btn)
            return self._official_startup(off) if off else None
        base = f"ATK_{d}{st}{btn}"
        aid = next((a for a, nm in self.internal.items() if nm.upper() == base), None)
        if aid is None:
            return None
        off = self._resolve_normal(aid, parts)[0]
        return self._official_startup(off) if off else None

    def _by_command(self, aid: int, cmd: str, cats=("U",)):
        """公式のコマンドが cmd と同じ技（例: "4+HK" → アウトローキック）。(公式名, 表示名) か None。
        1つに絞れないときは実測の発生F、次に「〇段目」でない技で絞る。実測の発生Fが公式と2F以上違えば表示名だけ使う。"""
        cands = [m for m in self.moves if m["cat"] in cats and _nospace(m.get("cmd")) == cmd]
        st = self.startups.get(aid)
        if len(cands) > 1 and st is not None:
            cands = [m for m in cands if m.get("startup") == st] or cands
        if len(cands) > 1:
            cands = [m for m in cands if not _STAGE_RE.match(m["name"])] or cands
        if len(cands) != 1:
            return None
        m = cands[0]
        ok = st is None or m.get("startup") is None or abs(m["startup"] - st) <= 1
        return (m["name"] if ok else None), m["name"]

    def _jump_label(self, d, st: str, btn: str) -> str:
        """ジャンプ攻撃の名前。垂直ジャンプと斜めジャンプで別の技がある（ATK_8HK と ATK_79HK）ボタンだけ区別する。"""
        if d in ("7", "9", "79"):
            return "斜めジャンプ"
        if d == "8" and any(re.match(rf"^ATK_(7|9|79){st}{btn}(_|$)", n.upper()) for n in self.internal.values()):
            return "垂直ジャンプ"
        return "ジャンプ"

    def _resolve_normal(self, aid: int, parts):
        """派生ではない通常技・特殊技（ATK_5LP, ATK_6HP）とジャンプ攻撃（ATK_8HK, ATK_79HK）。"""
        j, d, st, btn = parts
        key = STRENGTH_JA[st] + btn
        if d in (None, "5", "2") and not j:
            pre = ("しゃがみ" if d == "2" else "立ち") + key
            off = self._official_by_prefix(("N",), pre)
            return off, off or pre
        if d and not j:
            hit = self._by_command(aid, f"{d}+{st}{btn}")
            if hit:
                return hit
        if j or d in _JUMP_DIRS:
            return None, self._jump_label(None if j else d, st, btn) + key  # 公式データにジャンプ攻撃は無い
        cands = [x["name"] for x in self.moves if x["cat"] == "U" and x.get("startup") == self.startups.get(aid)]
        off = cands[0] if len(cands) == 1 and self.startups.get(aid) is not None else None
        return off, off or f"{d}{key}"

    def _resolve_supers(self) -> dict:
        """SA の内部名 → "SA1"〜"SA3" / "CA"。番号が名前に無い（SAA_RYUBI など）ときは技IDの並び順で決める。"""
        groups: dict = {}
        for aid, name in self.internal.items():
            toks = name.upper().split("_")
            sm = re.fullmatch(r"(SAA|SAD|SA)(\d?)", toks[0])  # SAA_RYUBI / SAA1_BREAKIN / SAD3_xxx / SA3_HIT
            if toks[0] in ("CAA", "CAD", "CA") or (sm and "CA" in toks[1:]):
                groups.setdefault("CA", []).append(aid)
            elif sm and sm.group(2):
                groups.setdefault(sm.group(2), []).append(aid)
            elif sm and sm.group(1) != "SA" and len(toks) > 1:
                groups.setdefault(toks[1], []).append(aid)
        # SAA_GETUGASAIHOU_START は SAA3_GETUGASAIHOU と同じ技 → 番号の付いた方にまとめる
        word_num = {}
        for aid, name in self.internal.items():
            toks = name.upper().split("_")
            sm = re.fullmatch(r"(SAA|SAD)(\d)", toks[0])
            if sm and len(toks) > 1 and sm.group(2) in groups:
                word_num.setdefault(toks[1], sm.group(2))
        for word, num in word_num.items():
            if word in groups and word != num:
                groups[num].extend(groups.pop(word))
        named = {g: f"SA{g}" for g in groups if g in ("1", "2", "3")}
        free = [n for n in ("SA1", "SA2", "SA3") if n not in named.values()]
        rest = sorted((g for g in groups if g not in named and g != "CA"), key=lambda g: min(groups[g]))
        if len(rest) <= len(free):
            # 番号付きの SA の間に入る位置で決める（例: SAA_RYUBI(1200) < SAA_2(1210) < SAA_SHINRYUREPPA(1215) → 1,2,3）
            order = sorted(list(named) + rest, key=lambda g: min(groups[g]))
            if len(order) == 3:
                named.update({g: f"SA{i + 1}" for i, g in enumerate(order) if g not in named})
            else:
                named.update(dict(zip(rest, free)))
        out = {}
        for g, ids in groups.items():
            pre = "CA" if g == "CA" else named.get(g)
            for aid in ids:
                if pre:
                    out[aid] = pre
        return out

    def _official_by_prefix(self, cats, prefix: str):
        for m in self.moves:
            if m["cat"] in cats and _nospace(m["name"]).startswith(_nospace(prefix)):
                return m["name"]
        return None

    @staticmethod
    def _special_family(up: str):
        """必殺技の内部名 → (系統, 強さを表す部分)。SPA_SYORYU_START → ("SYORYU", [START])、
        SPA_236K_L → ("236K", [L])、ジェイミーのような番号付き SPA2_P_K / SPA_4_L_Start → ("#2", [P, K]) / ("#4", [L, START])。"""
        m = re.match(r"^SPA(\d*)(?:_(.*))?$", up)
        if not m:
            return None, []
        toks = [t for t in (m.group(2) or "").split("_") if t]
        if m.group(1):
            return "#" + m.group(1), toks
        if toks and toks[0].isdigit():
            return "#" + toks[0], toks[1:]
        if toks:
            return toks[0], toks[1:]
        return None, []

    def _resolve_specials(self) -> dict:
        fams: dict = {}
        same: dict = {}
        for aid, name in self.internal.items():
            up = name.upper()
            fam, toks = self._special_family(up)
            if not fam:
                continue
            strength = "OD" if ("EX" in toks or "OD" in toks) else next((STRENGTH_JA[t] for t in toks if t in STRENGTH_JA), None)
            fams.setdefault(fam, []).append([aid, strength])
            same.setdefault(up, (fam, toks, []))[2].append(aid)
        # 強さの付かない同名の技が3〜4個並んでいたら、技IDの順に 弱・中・強(・OD)
        for up, (fam, toks, ids) in same.items():
            if 3 <= len(ids) <= 4 and not any(t in STRENGTH_JA or t in ("EX", "OD") for t in toks):
                order = dict(zip(sorted(ids), ["弱", "中", "強", "OD"]))
                for mem in fams[fam]:
                    if mem[0] in order and mem[1] is None:
                        mem[1] = order[mem[0]]
        # 公式の必殺技を「基本の名前」ごとに: 昇龍拳 → {弱: 5, 中: 6, 強: 7, OD: 6}
        bases: dict = {}
        base_cmds: dict = {}  # 基本の名前 → コマンドの（方向, ボタンの種類 P/K）の集まり
        for m in self.moves:
            if m["cat"] == "S" and m.get("startup") is not None:
                pm = _STRENGTH_PREFIX.match(m["name"])
                base = _STRENGTH_PREFIX.sub("", m["name"])
                bases.setdefault(base, {})[pm.group(1) if pm else None] = (m["startup"], m["name"])
                d, b = _cmd_parts(_nospace(m.get("cmd")))
                if d and b:
                    base_cmds.setdefault(base, set()).add((d, b[-1]))
        out = {}
        used = set()
        scored = []
        for fam, members in fams.items():
            # 内部名がコマンドの形（SPA_236K）なら、公式のコマンドが同じ必殺技だけを候補にする
            cm = _CMD_FAM_RE.match(fam)
            by_cmd = {b for b, cs in base_cmds.items() if cm and (cm.group(1), cm.group(2)[-1]) in cs}
            for base, variants in bases.items():
                if by_cmd and base not in by_cmd:
                    continue
                # コマンドが一致したら発生Fが測れていなくても決める。（ホールド）などの付かない基本の技を少し優先
                score = (5 + (0 if "（" in base or re.search(r"Lv[2-9]", base) else 0.5)) if by_cmd else 0
                for aid, strength in members:
                    st = self.startups.get(aid)
                    if st is None:
                        continue
                    if strength is not None:
                        v = variants.get(strength)
                        score += 2 if v and v[0] == st else (-1 if v else 0)
                    elif any(v[0] == st for v in variants.values()):
                        score += 1
                if score > 0:
                    scored.append((score, fam, base))
        chosen = {}
        for score, fam, base in sorted(scored, reverse=True):
            if fam not in chosen and base not in used:
                chosen[fam] = base
                used.add(base)
        for fam, members in fams.items():
            base = chosen.get(fam)
            for aid, strength in members:
                if base and strength is None and self.startups.get(aid) is not None:
                    # 強さが名前から分からない技は、実測の発生Fが1つの強さにだけ一致すればそれとみなす
                    hit = [k for k, v in bases[base].items() if v[0] == self.startups[aid]]
                    if len(hit) == 1:
                        strength = hit[0]
                if base:
                    v = bases[base].get(strength) or (bases[base].get(None) if len(bases[base]) == 1 else None)
                    out[aid] = (v[1] if v else None, v[1] if v else (f"{base}（{strength}）" if strength else base))
                else:
                    if fam.startswith("#"):
                        shown = "必殺技" + fam  # 必殺技#2（ゲーム内部の番号）
                    elif _CMD_FAM_RE.match(fam):
                        shown = fam  # 8PP
                    else:
                        shown = fam.capitalize()
                    out[aid] = (None, shown + (f"（{strength}）" if strength else ""))
        return out

    def _resolve(self, aid: int):
        name = self.internal.get(aid)
        if not name or name.startswith("_"):
            return None, None
        k = self.known.get(aid)
        if k and k[0].upper() == name.upper():
            return k[1], k[1]
        off, label = self._resolve_by_name(aid, name)
        if off:
            mv = next((m for m in self.moves if m["name"] == off), None)
            if mv is None or not self._contradicts(aid, mv):
                return off, label
            # 名前から決めた技と、記録した全体F・ゲージ消費が合わない: その名前は使わない
            label = self._base_of(off) if mv["cat"] == "S" else re.sub(r"\s*（[^）]*）$", "", off) + f"（{name}）"
        if aid in self._special:
            hit = self._by_frames(aid)
            if hit:
                return hit, hit
        return None, label

    @staticmethod
    def _base_of(official: str) -> str:
        """「OD 竜巻旋風脚」「【奮迅脚】 竜巻旋風脚」「OD 強 トリグラフ」→ 強さ・状況を外した名前"""
        s = re.sub(r"^【[^】]*】\s*", "", official)
        while _STRENGTH_PREFIX.match(s):
            s = _STRENGTH_PREFIX.sub("", s, count=1)
        return s

    def _contradicts(self, aid: int, mv: dict) -> bool:
        """記録した全体F・ゲージ消費が、公式の技 mv と合わない。
        投げ・SA（演出で全体Fが変わる）、ホールド・溜めの版（溜めた分だけ変わる）は見ない。
        全体F は、実測の発生Fが公式と合っているときは見ない（発生と内部名が合っていれば、その名前を信じる）。
        ゲージ消費は、内部名に強さ（L/M/H/EX/OD）が書かれていれば見ない（名前のほうを信じる）。"""
        if mv["cat"] in ("T", "A") or re.search(r"ホールド|溜め|Lv\d", mv["name"]):
            return False
        t, st = self.totals.get(aid), self._startup_of(aid)
        if st is not None and mv.get("startup") is not None and abs(st - mv["startup"]) > 1:
            return True
        if t is not None and mv.get("total") is not None and not mv.get("landing") and abs(t - mv["total"]) > 1 \
                and (st is None or st != mv.get("startup")):
            return True
        r = self.resources.get(aid)
        toks = {x.upper() for x in (self.internal.get(aid) or "").split("_")}
        if mv["cat"] == "S" and r in ("", "OD") and not toks & {"L", "M", "H", "EX", "OD"} \
                and (r == "OD") != (mv.get("resource") == "OD"):
            return True
        return False

    def _startup_of(self, aid: int) -> int | None:
        """何もしていない状態から出して実測した発生F。無ければ、技を出すたびに数えた発生F。"""
        st = self.startups.get(aid)
        return st if st is not None else self.action_startups.get(aid)

    def _by_frames(self, aid: int) -> str | None:
        """必殺技の系統（昇龍拳など）は分かったが強さが決まらない技を、実測した発生F・記録した全体F・ゲージ消費で1つに絞る。
        同じ系統の公式の技（【奮迅脚】などの状況版も含む）のうち、分かっている値がすべて合うものが1つだけなら、その技。"""
        fam_label = self._special[aid][1] or ""
        base = self._base_of(re.sub(r"（[^）]*）$", "", fam_label))
        st, t, r = self._startup_of(aid), self.totals.get(aid), self.resources.get(aid)
        if st is None:
            return None  # 発生Fを実測していなければ決めない（全体Fだけだと、派生技などが偶然同じ値になる）
        cands = []
        for m in self.moves:
            if m["cat"] != "S" or self._base_of(m["name"]) != base:
                continue
            if st is not None and m.get("startup") != st:
                continue
            if t is not None and m.get("total") is not None and not m.get("landing") and abs(t - m["total"]) > 1:
                continue
            if r in ("", "OD") and (r == "OD") != (m.get("resource") == "OD"):
                continue
            cands.append(m["name"])
        return cands[0] if len(cands) == 1 else None

    def _resolve_by_name(self, aid: int, name: str):
        up = name.upper()
        drive = self._resolve_drive(up)
        if drive:
            return drive
        parts, n, toks = _atk_parts(up)
        if parts:
            btns = [t for t in toks if t in _BUTTON_TOKENS]
            if n and len(btns) == n and not parts[0]:
                # ATK_6MK_MK → 公式コマンド「6+MK>MK」の技（円月脚（2段目））
                j, d, st, btn = parts
                head = f"{st}{btn}" if d in (None, "5") else f"{d}+{st}{btn}"
                hit = self._by_command(aid, ">".join([head] + btns), ("U", "N"))
                if hit:
                    return hit
            if n:
                fam = self._chains["map"].get(parts)
                if fam:
                    off = self._chains["fams"][fam][n + 1]["name"]
                    return off, off
                base = re.sub(r"\s*（[^）]*）$", "", self._resolve_normal(aid, parts)[1])  # 「立ち中P （顎撥）」→「立ち中P」
                return None, f"{base}（{n + 1}段目）"
            if parts[1] is None and any(re.fullmatch(r"[A-Z]{4,}", t) and t not in _VARIANT_WORDS for t in toks):
                # ATK_HK_SHIDEN など、名前の付いた特殊技。実測した発生Fで公式の特殊技と照合する
                st = self.startups.get(aid)
                cands = [x["name"] for x in self.moves if x["cat"] == "U" and st is not None and x.get("startup") == st]
                if len(cands) == 1:
                    return cands[0], cands[0]
                word = next(t for t in toks if re.fullmatch(r"[A-Z]{4,}", t) and t not in _VARIANT_WORDS)
                return None, f"{STRENGTH_JA[parts[2]]}{parts[3]}（{word.capitalize()}）"  # 強K（Shiden）
            return self._resolve_normal(aid, parts)
        if up.startswith("NG"):
            back = "_4" in up
            throws = [x["name"] for x in self.moves if x["cat"] == "T"]
            off = throws[1 if back and len(throws) > 1 else 0] if throws else None
            return off, off or ("後ろ投げ" if back else "前投げ")
        if aid in self._supers:
            pre = self._supers[aid]
            off = self._official_by_prefix(("A",), pre)
            return off, off or pre
        if aid in self._special:
            return self._special[aid]
        m = re.match(r"^ATK_(\d{2,})([LMH]?[PK]{1,2})(?=_|$)", up)
        if m:
            # ATK_22P（ジェイミーの飲み）など、方向が2桁以上の技。公式のコマンドが同じ技があればその名前
            hit = self._by_command(aid, f"{m.group(1)}+{m.group(2)}", ("U", "S"))
            return hit or (None, m.group(1) + m.group(2))
        return None, state_label(name) or name

    def _resolve_drive(self, up: str):
        """ドライブの技（ATK_CTA = ドライブインパクト、ATK_CTA_4 = ドライブリバーサル、*_CTA_DASH = ドライブラッシュ）。
        公式のフレームデータに無いので名前だけ付ける。ATK_CTA_4_DDT のように公式の技名（DDT）が付いていればそれにする。"""
        if re.search(r"_CTA_(DASH|RUSH)$", up):
            return None, "ドライブラッシュ"
        m = re.match(r"^ATK_CTA(_4)?(?:_(.+))?$", up)
        if not m:
            return None
        for t in (m.group(2) or "").split("_"):
            named = next((x["name"] for x in self.moves if t and _nospace(x["name"]).upper() == t), None)
            if named:
                return named, named
        return None, "ドライブリバーサル" if m.group(1) else "ドライブインパクト"

    def official(self, aid) -> str | None:
        """公式フレームデータの技名（対応が取れたときだけ）。"""
        aid = int(aid)
        if aid not in self._cache:
            self._cache[aid] = self._resolve(aid)
        return self._cache[aid][0]

    def label(self, aid) -> str | None:
        """表示用の名前（公式名か、読みやすくした内部名）。"""
        aid = int(aid)
        if aid not in self._cache:
            self._cache[aid] = self._resolve(aid)
        return self._cache[aid][1]


def _learned_resource(mv: dict) -> str | None:
    if mv["resource"] == "drive":
        return "OD" if mv["cost"] >= 15000 else "DI"
    if mv["resource"] == "super":
        return {10000: "SA1", 20000: "SA2"}.get(mv["cost"], "SA3")
    return None


def learned_options(db: LearnedDB, char_id, cfg: dict, framedata: dict | None, move_names: dict,
                    namer: "MoveNamer | None" = None) -> list:
    """実測した技を反撃候補にする。名前は公式データの「同じ発生・同じゲージ消費」の技から付ける。"""
    if db is None or char_id is None:
        return []
    fd = (framedata or {}).get(str(char_id)) or {}
    include_od = cfg.get("include_od", True)
    include_super = cfg.get("include_super", False)
    out = []
    raw = (db.chars.get(str(char_id)) or {})
    for aid, mv in db.moves(char_id).items():
        counts = (raw.get(aid) or {}).get("startup") or {}
        if mv["n"] >= 3 and max(counts.values(), default=0) * 2 < mv["n"]:
            continue  # 発生が毎回ばらばら＝技の途中から測っている等、信用できない（ドライブラッシュなど）
        res = _learned_resource(mv)
        if res in ("OD", "DI") and not include_od:
            continue
        if res and res.startswith("SA") and not include_super:
            continue
        cands = []
        for m in fd.get("moves", []):
            if m.get("startup") != mv["startup"]:
                continue
            if (m["cat"] == "T") != (mv["kind"] == "throw"):
                continue
            if not m.get("punish"):
                continue
            off_res = m.get("resource")
            if (off_res == "OD") != (res == "OD") or ((off_res or "").startswith(("SA", "CA")) != (res or "").startswith("SA")):
                continue
            cands.append(m)
        exact = namer.official(aid) if namer else None
        if exact:
            cands = [m for m in fd.get("moves", []) if m["name"] == exact] or cands
        names = (exact,) if exact else tuple(m["name"] for m in cands)
        cat = cands[0]["cat"] if len({m["cat"] for m in cands}) == 1 and cands else ""
        if exact:
            label = exact
        elif namer and namer.label(aid):
            label = namer.label(aid)
        elif move_names.get(int(aid)):
            label = move_names[int(aid)]
        elif len(names) == 1:
            label = names[0]
        elif names:
            label = "／".join(names[:3]) + ("…" if len(names) > 3 else "") + " のどれか"
        else:
            label = f"技#{aid}"
        out.append(PunishOption(label, mv["startup"], mv["reach"], res, cat, mv["kind"], True, names, mv["n"],
                                mv.get("profile") or ()))
    return out


def _judge_by_hitbox(ev: "BlockEvent", learned: list, official: list) -> None:
    """実測した発生・リーチと、相手のやられ判定の位置で判定する。"""
    adv = ev.advantage

    def gap(o, k=0):
        """硬直が明けてすぐ技を出したとき、発生 k F後の相手のやられ判定までの距離。"""
        lst = ev.tgaps if o.kind == "throw" else ev.gaps
        if not lst:
            return None
        return lst[min(o.startup - 1 + k, len(lst) - 1)]

    def reaches(o):
        # 相手が動けるようになる前（発生 + k <= 有利F）に当たるフレームだけ見る。
        # 前進しながら判定が伸びる技（昇龍拳など）は、間に合うフレームでの先端の位置で比べる
        prof = o.reach_profile or (o.max_distance,)
        for k, r in enumerate(prof):
            if o.startup + k > adv:
                break
            g = gap(o, k)
            if g is not None and r >= g:
                return True
        return False

    fast = [o for o in learned if adv is not None and o.startup <= adv]
    reach_ok = [o for o in fast if reaches(o)]
    usable = [o for o in reach_ok if _resource_ok(o, ev)]
    ev.option_count = len(usable)
    if usable:
        prio = {"N": 0, "T": 1, "U": 2, "S": 3, "A": 4, "": 2}
        plain = [o for o in usable if o.resource is None] or usable
        top = min(prio.get(o.category, 2) for o in plain)
        best = max((o for o in plain if prio.get(o.category, 2) == top), key=lambda o: (o.startup, o.max_distance))
        fastest = min(usable, key=lambda o: (o.startup, -o.max_distance))
        ev.best_option = opt_label(best)
        ev.fastest_option = opt_label(fastest)
    if ev.outcome == "punished":
        return
    if usable:
        ev.outcome = "missed"
        g = gap(min(usable, key=lambda o: o.startup))
        ev.note = L(f"当たり判定で確認済み（相手のやられ判定まで {g:.2f}）", f"Confirmed by hitboxes (hurtbox at {g:.2f})") if g is not None else ""
        return
    # 実測していない技なら届いたかもしれない → 見逃し扱いにせず「要確認」
    covered = {n for o in learned for n in o.official_names}
    unknown = [o for o in official if adv is not None and o.startup <= adv and _resource_ok(o, ev) and o.name not in covered]
    if unknown:
        ev.outcome = "unverified"
        names = L("、", ", ").join(opt_label(o) for o in sorted(unknown, key=lambda o: o.startup)[:3])
        ev.note = L(f"まだ実測していない技なら届く可能性: {names}", f"An unmeasured move might reach: {names}")
        return
    ev.outcome = "not_punishable"
    if reach_ok:
        ev.note = L("ゲージが足りれば反撃可能", "Punishable with enough meter")
    elif fast:
        g = gap(max(fast, key=lambda o: o.max_distance))
        ev.note = L(f"間に合う技はあるが届かない（当たり判定で確認・相手まで {g:.2f}）", f"Fast enough moves don't reach (hitboxes, opponent at {g:.2f})") \
            if g is not None else L("間に合う技はあるが届かない", "Fast enough moves don't reach")


def options_for(cfg: dict, char_name: str | None, char_id, framedata: dict | None = None) -> list:
    """自分のキャラの反撃手段。
    1. punish_config.json の characters に手書きの指定があればそれ
    2. なければ公式フレームデータ（framedata.json）から自動生成
    3. どちらも無ければ characters.default"""
    chars = cfg.get("characters", {})
    fd = (framedata or {}).get(str(char_id)) if char_id is not None else None
    keys = [char_name, str(char_id) if char_id is not None else None]
    if fd:
        keys += [fd.get("en"), fd.get("name")]
    for key in keys:
        if key and key in chars and key != "default":
            return [PunishOption(o["name"], int(o["startup"]), float(o.get("max_distance", 99)),
                                 o.get("resource"), o.get("cat", "")) for o in chars[key]]
    if fd:
        include_od = cfg.get("include_od", True)
        include_super = cfg.get("include_super", False)
        overrides = {}
        for key in (fd.get("en"), fd.get("name"), str(char_id)):
            overrides.update((cfg.get("reach_overrides") or {}).get(key, {}))
        cat_reach = cfg.get("default_reach") or {}
        out = []
        for m in fd.get("moves", []):
            if not m.get("punish"):
                continue
            res = m.get("resource")
            if res == "OD" and not include_od:
                continue
            if res and res != "OD" and not include_super:
                continue
            reach = overrides.get(m["name"])
            if reach is None:  # 英語の技名でも指定できる
                reach = overrides.get(m.get("name_en") or "")
            if reach is None:
                reach = cat_reach.get(m["cat"], m.get("reach", 2.0))
            out.append(PunishOption(m["name"], int(m["startup"]), float(reach), res, m["cat"]))
        return out
    return [PunishOption(o["name"], int(o["startup"]), float(o.get("max_distance", 99))) for o in chars.get("default", [])]


def _resource_ok(o: PunishOption, ev: "BlockEvent") -> bool:
    if o.resource is None:
        return True
    if o.resource == "OD":
        return not ev.defender_burnout and (ev.defender_drive or 0) >= OD_COST
    if ev.defender_super is None:
        return False  # SAゲージが記録されていない古いデータでは使えない扱い
    if ev.defender_super < SUPER_COST.get(o.resource, 10000):
        return False
    if o.resource == "CA":
        return ev.defender_hp is not None and ev.defender_hp <= CA_HP_LIMIT
    return True


def judge(ev: BlockEvent, options: list) -> None:
    """有利フレーム・距離・ゲージから、確反を入れられたか判定して outcome を決める。"""
    if ev.outcome not in ("pending", "punished"):
        return
    learned = [o for o in options if o.learned]
    if learned and any(g is not None for g in ev.gaps):
        _judge_by_hitbox(ev, learned, [o for o in options if not o.learned])
        return
    options = [o for o in options if not o.learned]
    fast_enough = [o for o in options if ev.advantage is not None and o.startup <= ev.advantage]

    def dist_at_hit(o):
        # 発生フレーム目（＝攻撃判定が出る瞬間）の距離。押し戻しで離れていく分を反映する
        if ev.distances:
            return ev.distances[min(o.startup - 1, len(ev.distances) - 1)]
        return ev.distance

    in_range = [o for o in fast_enough if dist_at_hit(o) is None or dist_at_hit(o) <= o.max_distance]
    usable = [o for o in in_range if _resource_ok(o, ev)]
    ev.option_count = len(usable)
    if usable:
        # 表示用: ゲージ不要の技を優先し、その中で一番発生の遅い（＝だいたい一番強い）技
        # 通常技 > 投げ > 特殊技 > 必殺技 > SA の順に優先（派生技などの誤表示を避ける）
        prio = {"N": 0, "T": 1, "U": 2, "S": 3, "A": 4, "": 0}
        plain = [o for o in usable if o.resource is None] or usable
        top = min(prio.get(o.category, 0) for o in plain)
        best = max((o for o in plain if prio.get(o.category, 0) == top), key=lambda o: (o.startup, o.max_distance))
        fastest = min(usable, key=lambda o: (o.startup, -o.max_distance))
        ev.best_option = opt_label(best)
        ev.fastest_option = opt_label(fastest)
    if ev.outcome == "punished":
        return
    if ev.outcome == "pending":
        ev.outcome = "missed" if usable else "not_punishable"
        if not usable:
            if in_range:
                ev.note = L("ゲージが足りれば反撃可能", "Punishable with enough meter")
            elif fast_enough:
                ev.note = L("フレーム的には反撃可能だが距離が遠い", "Punishable on frames but too far")


def _options_in_window(ev: BlockEvent, options: list, window: int):
    """硬直が明けてから window F 以内に当たって届く技。(間に合う技, 届く技, ゲージも足りる技)"""
    learned = [o for o in options if o.learned]
    if learned and any(g is not None for g in ev.gaps):
        def gap(o, k=0):
            lst = ev.tgaps if o.kind == "throw" else ev.gaps
            return lst[min(o.startup - 1 + k, len(lst) - 1)] if lst else None

        def reaches(o):
            for k, r in enumerate(o.reach_profile or (o.max_distance,)):
                if o.startup + k > window:
                    break
                g = gap(o, k)
                if g is not None and r >= g:
                    return True
            return False
        fast = [o for o in learned if o.startup <= window]
        reach_ok = [o for o in fast if reaches(o)]
    else:
        official = [o for o in options if not o.learned]
        fast = [o for o in official if o.startup <= window]

        def dist_at_hit(o):
            return ev.distances[min(o.startup - 1, len(ev.distances) - 1)] if ev.distances else ev.distance
        reach_ok = [o for o in fast if dist_at_hit(o) is None or dist_at_hit(o) <= o.max_distance]
    return fast, reach_ok, [o for o in reach_ok if _resource_ok(o, ev)]


GAP_EN = {
    "interruptible": "Could interrupt",
    "crushed": "Lost the mash",
    "trap": "Frame trap",
    "trap_crushed": "Mashed into trap",
    "unverified": "Needs check",
    "interrupted": "Interrupted",
    "delayed": "Delayed (a read)",
}
GAP_JA = {
    "interruptible": "割り込めた",
    "crushed": "暴れ負け",
    "trap": "フレームトラップ",
    "trap_crushed": "暴れて潰された",
    "unverified": "要確認",
    "interrupted": "割り込み成功",
    "delayed": "遅らせ（読み合い）",
}


def judge_gap(ev: BlockEvent, options: list) -> None:
    """相手の連携の隙間に割り込めたか。隙間 c F に対し、発生 s の技は s + k <= c のフレームで当たれば先に当たる。"""
    if (not ev.gap_frames and not ev.gap_zero) or not (ev.outcome == "pressure" or ev.gap_link):
        return
    if ev.gap_link and ev.outcome in ("missed", "unverified", "punished"):
        return  # 確反の見逃し・要確認として既に出しているので、隙間としては重ねて出さない
    if ev.gap_link and ev.advantage is not None and ev.advantage > 0:
        return  # 自分が有利なのに相手が出し直してきた場面は「打ち返し」で判定する（相手の番ではない）
    c = ev.gap_frames
    fast, reach_ok, usable = _options_in_window(ev, options, c)
    ev.option_count = len(usable)
    ev.best_option = ev.fastest_option = None
    if usable and ev.gap_link and ev.gap_delay and ev.advantage is not None and ev.advantage <= 0 \
            and not (ev.gap_pressed and ev.gap_hit):
        fastest_gap = c - ev.gap_delay
        if fastest_gap <= 0 or not _options_in_window(ev, options, fastest_gap)[2]:
            # 相手が有利で、遅らせて出したから隙間が空いただけ（最速で出されたら割り込めない）: 割り込むかは読み合い
            plain = [o for o in usable if o.resource is None] or usable
            ev.best_option = ev.fastest_option = opt_label(min(plain, key=lambda o: (o.startup, -o.max_distance)))
            ev.gap_outcome = "delayed"
            ev.note = L(f"相手 {-ev.advantage:+d}F。最速で出されたら割り込めない（相手が {ev.gap_delay}F 遅らせたので隙間 {c}F）",
                        f"Opponent was {-ev.advantage:+d}F; pressed at once it can't be interrupted (they delayed {ev.gap_delay}F, leaving a {c}F gap)")
            return
    if usable:
        plain = [o for o in usable if o.resource is None] or usable
        prio = {"N": 0, "T": 1, "U": 2, "S": 3, "A": 4, "": 2}  # 同じ発生なら通常技を優先して表示
        fastest = min(plain, key=lambda o: (o.startup, prio.get(o.category, 2), -o.max_distance))
        ev.best_option = opt_label(fastest)
        ev.fastest_option = ev.best_option
        ev.gap_outcome = "crushed" if ev.gap_pressed and ev.gap_hit else "interruptible"
        ev.note = L("暴れたが、もっと速い技なら割り込めた", "You pressed a button; a faster move would have won") \
            if ev.gap_outcome == "crushed" else (L("隙間で被弾", "Got hit in the gap") if ev.gap_hit else "")
        return
    learned = [o for o in options if o.learned]
    covered = {n for o in learned for n in o.official_names}
    unknown = [o for o in options if not o.learned and o.startup <= c and _resource_ok(o, ev) and o.name not in covered] \
        if learned and any(g is not None for g in ev.gaps) else []
    if unknown:
        ev.gap_outcome = "unverified"
        names = L("、", ", ").join(opt_label(o) for o in sorted(unknown, key=lambda o: o.startup)[:3])
        ev.note = L(f"まだ実測していない技なら割り込める可能性: {names}", f"An unmeasured move might interrupt: {names}")
        return
    ev.gap_outcome = "trap_crushed" if ev.gap_pressed and ev.gap_hit else "trap"
    if reach_ok:
        ev.note = L("ゲージが足りれば割り込めた", "Could interrupt with enough meter")
    elif fast:
        ev.note = L("間に合う技はあるが届かない", "Fast enough moves don't reach")
    elif ev.gap_zero:
        ev.note = L("隙間 0F（硬直が明けた最初のフレームに当たる）。割り込めるのは 1F 目から無敵・アーマーのある技（インパクトなど）だけ",
                    "0F gap (lands on your first free frame). Only moves invincible or armored from frame 1 (e.g. Drive Impact) can interrupt")
        if ev.gap_outcome == "trap_crushed":
            ev.note += L("。通常技は潰される", ". A normal button gets caught")
    else:
        ev.note = L("間に合う技なし（ガードが正解）", "No move is fast enough (blocking is correct)") if ev.gap_outcome == "trap" \
            else L("間に合う技なし（暴れずにガードが正解）", "No move is fast enough (should have blocked)")


TURN_EN = {
    "taken": "Took your turn",
    "missed": "Could take turn",
    "lost": "Lost the exchange",
    "whiff": "Whiffed",
    "none": "No move wins",
    "unverified": "Needs check",
}
TURN_JA = {
    "taken": "打ち返し成功",
    "missed": "打ち返せた",
    "lost": "打ち返し負け",
    "whiff": "空振り",
    "none": "勝てる技なし",
    "unverified": "要確認",
}
TURN_FOCUS = ("missed", "lost", "whiff", "unverified")  # レポートの打ち返しの表に出す結果
TURN_MIN_ADVANTAGE = 1   # 打ち返しの表に出す最小の有利F（punish_config.json の turn_min_advantage で変更可）
DEFAULT_OPP_STARTUP = 4  # 相手の最速技の発生（フレームデータが無いとき）


def _turn_min_advantage(cfg: dict) -> int:
    v = cfg.get("turn_min_advantage", TURN_MIN_ADVANTAGE)
    return int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else TURN_MIN_ADVANTAGE


def turn_focus(events, min_adv: int) -> list:
    """打ち返しの表に出す場面（打ち返せた・負け・空振り・要確認で、有利が min_adv F 以上）。"""
    return [e for e in events if e.turn_outcome in TURN_FOCUS and (e.advantage or 0) >= min_adv]


def opponent_fastest_startup(cfg: dict, framedata: dict | None, opp_cid) -> int:
    """相手キャラがニュートラルから出せる一番速い通常技・投げ（ゲージ不要）の発生。打ち返しの基準にする。
    当て身・派生などの必殺技は「普通に押せるボタン」ではないので含めない。"""
    v = cfg.get("turn_opponent_startup")
    if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0:
        return int(v)
    fd = (framedata or {}).get(str(opp_cid)) if opp_cid is not None else None
    starts = [int(m["startup"]) for m in (fd or {}).get("moves", [])
              if m.get("punish") and not m.get("resource") and m.get("cat") in ("N", "T") and m.get("startup")]
    return min(starts) if starts else DEFAULT_OPP_STARTUP


def judge_turn(ev: BlockEvent, options: list, opp_startup: int) -> None:
    """打ち返し: 相手の連携が終わって自分が有利（ただし確反は無い）なとき、相手の最速技より先に当たって届く技を出せたか。
    有利 a F・相手の最速発生 o F なら、硬直が明けてすぐ出した発生 s の技は s < a + o で先に当たる（s = a + o は相打ち）。"""
    if not ev.turn_scanned or ev.outcome != "not_punishable" or ev.advantage is None or ev.advantage <= 0:
        return
    w = ev.advantage + opp_startup - 1
    ev.turn_window, ev.turn_opp_startup = w, opp_startup
    fast, reach_ok, usable = _options_in_window(ev, options, w)
    ev.turn_option_count = len(usable)
    best = None
    if usable:
        plain = [o for o in usable if o.resource is None] or usable
        prio = {"N": 0, "T": 1, "U": 2, "S": 3, "A": 4, "": 2}
        best = min(plain, key=lambda o: (o.startup, prio.get(o.category, 2), -o.max_distance))
        ev.turn_best = opt_label(best)
    d, r = ev.turn_press_delay, ev.turn_result
    if d is not None and r in ("hit", "guarded"):
        ev.turn_outcome = "taken"
        ev.turn_note = L("ヒット", "Hit") if r == "hit" else L("ガードさせた（攻めを取り返した）", "Blocked (you took your turn)")
        c = ev.turn_contact
        if c is not None and c >= w:  # 攻撃判定が出たフレーム = c。c <= w - 1 なら相手の最速技より先に当たる
            ev.turn_note += L(f"。ただし当たるまで {c}F かかり、相手が最速技（{opp_startup}F）を出していたら負けていた",
                              f", but it took {c}F to connect: it would have lost to the opponent's fastest move ({opp_startup}F)")
        return
    if d is not None and r in ("got_hit", "trade"):
        ev.turn_outcome = "lost"
        trade = L("相打ち。", "Traded. ") if r == "trade" else ""
        if best is None:
            ev.turn_note = trade + L("先に当たる技なし（相手の無敵技・パリィなどに負けた可能性）",
                                     "No move would win (maybe an invincible move or parry)")
        elif d > w - best.startup:
            late = w - best.startup
            ev.turn_note = trade + L(f"出すのが遅れた（{d}F後。{late}F後までに出せば {ev.turn_best} が先に当たる）",
                                     f"Pressed late ({d}F after blockstun; {ev.turn_best} wins if pressed within {late}F)")
        else:
            ev.turn_note = trade + L(f"出した技では間に合わない・届かない（{ev.turn_best} なら先に当たる）",
                                     f"The move you used was too slow or short ({ev.turn_best} would win)")
        return
    if d is not None:
        ev.turn_outcome = "whiff"
        ev.turn_note = L("技が当たらなかった（相手が下がった・届かない技を出した）",
                         "Your move didn't connect (the opponent backed off, or it was out of range)")
        return
    if usable:
        ev.turn_outcome = "missed"
        ev.turn_note = L("技を出さずに相手に番を返した", "You didn't press, so the turn went back to the opponent")
        if r == "got_hit":
            ev.turn_note = L("相手が不利なのに出した技を被弾", "Got hit by a move the opponent pressed while minus")
        elif r == "blocked":
            ev.turn_note = L("相手が不利なのに出した技をガード", "Blocked a move the opponent pressed while minus")
        return
    learned = [o for o in options if o.learned]
    covered = {n for o in learned for n in o.official_names}
    unknown = [o for o in options if not o.learned and o.startup <= w and _resource_ok(o, ev) and o.name not in covered] \
        if learned and any(g is not None for g in ev.gaps) else []
    if unknown:
        ev.turn_outcome = "unverified"
        names = L("、", ", ").join(opt_label(o) for o in sorted(unknown, key=lambda o: o.startup)[:3])
        ev.turn_note = L(f"まだ実測していない技なら先に当たる可能性: {names}", f"An unmeasured move might win: {names}")
        return
    ev.turn_outcome = "none"
    if reach_ok:
        ev.turn_note = L("ゲージが足りれば打ち返せた", "Could take your turn with enough meter")
    elif fast:
        ev.turn_note = L("間に合う技はあるが届かない（前に歩くのが正解）", "Fast enough moves don't reach (walk forward instead)")
    else:
        ev.turn_note = L("間に合う技なし", "No move is fast enough")


MASH_EN = {"crushed": "Got beaten", "lucky": "Got away with it"}
MASH_JA = {"crushed": "潰された", "lucky": "結果オーライ"}
MASH_MAX_DELAY = 6  # ガード硬直が明けてから何F以内に出した技を「暴れ」とみなすか（punish_config.json の mash_max_delay で変更可）


def _mash_max_delay(cfg: dict) -> int:
    v = cfg.get("mash_max_delay", MASH_MAX_DELAY)
    return int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and v >= 0 else MASH_MAX_DELAY


def opponent_buttons(opts: list, learned: list, fastest: int) -> list:
    """不利なのに暴れた: 相手が普通に押せる技（ゲージ不要の通常技・投げ）。実測した技は実測リーチ、それ以外は公式データの目安。
    実測した技は、公式データの最速技より速いもの（当て身・派生などの測り間違い）を除く。"""
    ok_cat = ("N", "T", "")
    lo = [o for o in learned if o.resource is None and o.category in ok_cat and o.startup >= fastest]
    covered = {n for o in lo for n in o.official_names}
    return lo + [o for o in opts if o.resource is None and o.category in ok_cat and o.name not in covered]


def _rev_reaching(ev: "BlockEvent", opts: list, window: int) -> list:
    """相手が動けるようになってすぐ出したとき、発生 + k <= window のフレームで自分に届く相手の技。"""
    out = []
    for o in opts:
        if o.startup > window:
            continue
        if o.learned:
            lst = ev.rev_tgaps if o.kind == "throw" else ev.rev_gaps
            if not lst or all(g is None for g in lst):
                continue
            for k, r in enumerate(o.reach_profile or (o.max_distance,)):
                if o.startup + k > window:
                    break
                g = lst[min(o.startup - 1 + k, len(lst) - 1)]
                if g is not None and r >= g:
                    out.append(o)
                    break
        else:
            d = ev.rev_distances[min(o.startup - 1, len(ev.rev_distances) - 1)] if ev.rev_distances else ev.distance
            if d is None or d <= o.max_distance:
                out.append(o)
    return out


def judge_mash(ev: BlockEvent, opp_opts: list, opp_startup: int, my_startups: dict, max_delay: int) -> None:
    """不利なのに暴れた: 相手の連携が相手有利（または五分）で終わったのに、ガード硬直が明けてすぐ技を出した場面。
    自分の技の攻撃判定が出るのはガード硬直が明けてから m F 後（当たったフレーム、なければ 出したF + 発生 − 1）。
    自分が a F 有利（不利ならマイナス）なら、発生 m − a F 以下で届く相手の技が先に当たる。
    潰されたら crushed、相手が何もしなかった等で無事でも、そうした相手の技があれば lucky（結果オーライ）。"""
    d = ev.turn_press_delay
    if not ev.turn_scanned or ev.outcome != "not_punishable" or ev.advantage is None or ev.advantage > 0 \
            or d is None or d > max_delay:
        return
    if ev.turn_press_state == "SUPER":
        return  # SA は無敵のものが多く、切り返しとして正しい場合があるので数えない
    got = ev.turn_result in ("got_hit", "trade")
    if ev.turn_contact is not None:
        mine = ev.turn_contact
    else:
        s = my_startups.get(ev.turn_press_action) if ev.turn_press_action is not None else None
        mine = d + (s or opp_startup) - 1   # 発生が分からない技は、相手の最速技と同じ速さとみなす
    window = mine - ev.advantage
    beaters = _rev_reaching(ev, opp_opts, window)
    if not beaters and not got:
        return  # 相手の技が間に合わない・届かない（暴れても問題なかった）
    ev.mash_window = window
    if beaters:
        prio = {"N": 0, "T": 1, "": 0}
        b = min(beaters, key=lambda o: (o.startup, prio.get(o.category, 0), -o.max_distance))
        ev.mash_beater = opt_label(b)
    if got:
        ev.mash_outcome = "crushed"
        ev.mash_note = L("相打ち", "Traded") if ev.turn_result == "trade" else L("相手の技に潰された", "The opponent's move beat yours")
        return
    ev.mash_outcome = "lucky"
    if ev.turn_result in ("hit", "guarded"):
        ev.mash_note = L(f"当たったが、相手が {ev.mash_beater} を出していたら負けていた",
                         f"It connected, but {ev.mash_beater} would have beaten it")
    else:
        ev.mash_note = L(f"相手が技を出さなかったので無事だった（{ev.mash_beater} なら先に当たっていた）",
                         f"The opponent didn't press, so you got away with it ({ev.mash_beater} would have beaten you)")


ATTACK_JA = {"punished": "確反を取られた", "interrupted": "連携に割り込まれた", "minus_press": "不利で技を振った",
             "slow_followup": "出し直しが間に合わなかった"}
ATTACK_EN = {"punished": "Got punished", "interrupted": "String interrupted", "minus_press": "Pressed while minus",
             "slow_followup": "Follow-up too slow"}
ATTACK_ORDER = ("punished", "interrupted", "slow_followup", "minus_press")


def review_attack(ev: BlockEvent, minus_max: int, link_max: int) -> None:
    """攻めの反省: 相手（ev.defender）にガードさせた自分の攻めのあと、自分が被弾した場面を分類する。
    punished = ガードされた技に確定反撃を入れられた / interrupted = キャンセルで続けた連携に割り込まれた /
    minus_press = 自分が不利（相手有利）なのに minus_max F 以内に技を出して、相手の技を被弾した /
    slow_followup = 自分が有利・五分なのに、出し直した技（link_max F 以内）が相手の技に負けた。
    被弾しなかった場面（相手が反撃を見逃した、割り込まれなかった など）は数えない。"""
    if ev.outcome == "punished":
        ev.atk_outcome, ev.atk_damage, ev.atk_counter = "punished", ev.punish_damage, ev.punish_counter
        return
    if ev.gap_outcome == "interrupted":
        ev.atk_outcome, ev.atk_damage, ev.atk_counter = "interrupted", ev.punish_damage, ev.punish_counter
        return
    d = ev.atk_press_delay
    if ev.turn_result not in ("hit", "trade") or d is None or ev.advantage is None:
        return
    if ev.atk_press_state == "SUPER":
        return  # SA は無敵のものが多く、切り返しとして正しい場合があるので数えない
    if ev.advantage > 0 and d <= minus_max:
        ev.atk_outcome = "minus_press"
    elif ev.advantage <= 0 and d <= link_max:
        ev.atk_outcome = "slow_followup"
    else:
        return
    ev.atk_damage, ev.atk_counter = ev.turn_damage, ev.turn_counter


def attack_summary(events) -> dict:
    """攻めの反省の集計（種類ごとの件数と、失った体力の合計）。"""
    out = {k: 0 for k in ATTACK_ORDER}
    for e in events:
        out[e.atk_outcome] = out.get(e.atk_outcome, 0) + 1
    out["damage"] = sum(e.atk_damage or 0 for e in events)
    out["total"] = len(events)
    return out


def mash_summary(events, include_zero: bool = False) -> list:
    """不利なのに暴れた: 相手の技ごとに、その技で相手有利のまま連携が終わった回数と、そこで暴れた回数。暴れた回数の多い順。
    include_zero = True なら、暴れなかった技も含める（「この技の後に暴れていない」ことを確かめる用）。"""
    groups: dict = {}
    for e in events:
        if not e.turn_scanned or e.outcome != "not_punishable" or e.advantage is None or e.advantage > 0:
            continue
        g = groups.setdefault(e.blocked_action, {"action": e.blocked_action, "name": e.blocked_move_name, "advs": [],
                                                   "n": 0, "crushed": 0, "lucky": 0})
        g["n"] += 1
        g["advs"].append(e.advantage)
        if e.mash_outcome:
            g[e.mash_outcome] += 1
    rows = [g for g in groups.values() if include_zero or g["crushed"] + g["lucky"]]
    return sorted(rows, key=lambda g: (-(g["crushed"] + g["lucky"]), -g["n"]))


# ---------------------------------------------------------------------------
# 読み合い: ガードされると相手が不利な技 X から、相手は「止める」か「続ける」を選べる。
#   止める → 自分の番（打ち返せば勝つ）／ 続ける（必殺技へのキャンセル・ターゲットコンボの次の段）→ 打ち返しは潰される
#   （続けた技がガードされて不利なら、ガードしていれば確反）。
# 続けた場面は「隙間はあるが間に合う技がない（フレームトラップ）」として測れているので、その手前の技 X が
# 止めれば自分の有利になる技なら読み合いの場面とする。止めた場面は、同じ試合で相手が X から続けたことのある技に限る
# （記録に出た相手の選択だけを使い、出していない派生・キャンセルを推測はしない）。
# ---------------------------------------------------------------------------

READ_KIND_JA = {"cancel": "キャンセル", "tc": "ターゲットコンボ", "delay": "遅らせ"}
READ_KIND_EN = {"cancel": "Cancel", "tc": "Target combo", "delay": "Delay"}
READ_OUTCOME_JA = {
    "crushed": "読み負け（打ち返しを狩られた）",
    "blocked": "読み勝ち（ガード）",
    "blocked_safe": "ガード（相手の番が続く）",
    "hit": "被弾",
    "took": "読み勝ち（打ち返し成功）",
    "traded": "打ち返し負け",
    "waited": "様子見（相手は止めた）",
    "delayed": "遅らせ（読み合い）",
}
READ_OUTCOME_EN = {
    "crushed": "Lost the read (your button got caught)",
    "blocked": "Won the read (blocked)",
    "blocked_safe": "Blocked (still their turn)",
    "hit": "Got hit",
    "took": "Won the read (took your turn)",
    "traded": "Lost the exchange",
    "waited": "Waited (they stopped)",
    "delayed": "Delayed (a read)",
}
# read_result: won = 読み勝ち（止めた相手に打ち返した・続けた技をガードして確反のチャンス）/ lost = 読み負け（打ち返して潰された）/
#              even = どちらでもない（続けた技がガードで相手有利・様子見・ガードしていなかった・打ち返す読みは合っていたが技で負けた）
READ_ROLE = {"crushed": "continued", "blocked": "continued", "blocked_safe": "continued", "hit": "continued",
             "took": "stopped", "traded": "stopped", "waited": "stopped", "delayed": "delayed"}
READ_NEAR_DISTANCE = 0.6   # 続けた技の有利Fを別の場面から借りるとき、距離の差がこれ以内の場面だけ使う
_SPECIAL_PREFIX = ("SPA", "SPB", "SPC", "SAA", "CAA", "SA_", "CA_", "SA1", "SA2", "SA3")
_TC_RE = re.compile(r"_(TC\d*|2ND|3RD)(?=_|$)", re.I)


def read_outcome_label(code: str | None, ev=None) -> str:
    if code == "blocked" and ev is not None and ev.read_result != "won":
        code = "blocked_safe"
    return (READ_OUTCOME_JA if LANG == "ja" else READ_OUTCOME_EN).get(code, code or "-")


def _fd_block_adv(m: dict | None) -> int | None:
    """公式フレームデータのガード時の硬直差（数字だけのとき）。"""
    if not m:
        return None
    s = str(m.get("block") or "").replace("※", "").replace("+", "").strip()
    return int(s) if re.fullmatch(r"-?\d+", s) else None


def _read_kind(x_aid, y_aid, internal: dict, fd_of) -> str | None:
    """X → Y（相手が止めずに続けた）が、必殺技・SA へのキャンセルか、ターゲットコンボの次の段か。
    通常技（特殊技・ターゲットコンボの途中の段を含む）から続けたものだけ。必殺技からの派生は扱わない。"""
    xi, yi = (internal.get(x_aid) or "").upper(), (internal.get(y_aid) or "").upper()
    xm, ym = fd_of(x_aid), fd_of(y_aid)
    x_normal = (xi.startswith("ATK_") and not xi.startswith("ATK_CTA")) or (xm is not None and xm.get("cat") in ("N", "U"))
    if not x_normal or (xm is not None and xm.get("cat") in ("S", "A", "T")):
        return None
    if _TC_RE.search(yi) or (ym is not None and ">" in (ym.get("cmd") or "") and ym.get("cat") in ("N", "U")):
        return "tc"
    if yi.startswith(_SPECIAL_PREFIX) or (ym is not None and ym.get("cat") in ("S", "A")):
        return "cancel"
    return None


def _fastest_plain(options: list, window: int):
    """発生が window F 以下の、ゲージ不要の技で一番速いもの（距離は見ない）。"""
    fast = [o for o in options if o.startup <= window and o.resource is None and o.kind != "throw"]
    if not fast:
        return None
    prio = {"N": 0, "T": 1, "U": 2, "S": 3, "A": 4, "": 2}
    return min(fast, key=lambda o: (o.startup, prio.get(o.category, 2), -o.max_distance))


def find_reads(events: list, internal: dict, fd_of, options: list, known: dict | None = None, name=None) -> list:
    """events（1人分・試合全体、時間順）に読み合いの場面を書き込む。
    internal = 相手の action_id → 内部の技名、fd_of(aid) = 相手の技の公式フレームデータ（無ければ None）、
    known = 過去の試合で相手キャラが続けた連携（LearnedDB.read_conts）、name(aid) = 相手の技の表示名。
    戻り値は、この試合で相手が続けた連携 [(X, Y, 種類)]（LearnedDB.add_reads 用）。"""
    # 止めた場面の有利F（実際にこの試合で測れたもの）
    stop_advs: dict = {}
    for e in events:
        if e.outcome in ("not_punishable", "missed", "punished", "unverified") and e.advantage is not None \
                and e.blocked_action is not None and e.turn_scanned:
            stop_advs.setdefault(e.blocked_action, []).append(e.advantage)

    def stop_adv(aid):
        vals = sorted(stop_advs.get(aid) or [])
        if vals:
            return vals[len(vals) // 2]
        b = _fd_block_adv(fd_of(aid))
        return None if b is None else -b

    def name_of(e, aid):
        return e.next_move_name if aid == e.next_action and e.next_move_name else (f"#{aid}" if aid is not None else "?")

    conts: dict = {}   # X → [(Y, Yの名前, 種類)]
    cands = []
    for i, e in enumerate(events):
        if e.gap_outcome == "delayed":
            e.read_kind, e.read_outcome, e.read_result = "delay", "delayed", "even"
            e.read_to_names = [name_of(e, e.next_action)]
            e.read_note = e.note
            continue
        if e.outcome != "pressure" or e.gap_link or (not e.gap_frames and not e.gap_zero) or e.gap_outcome not in ("trap", "trap_crushed") \
                or e.blocked_action is None or e.next_action is None or e.gap_thrown:
            continue  # コマンド投げへのキャンセルは、打ち返しかガードかの読み合いではない（ジャンプ・バックステップで避けるもの）
        kind = _read_kind(e.blocked_action, e.next_action, internal, fd_of)
        sa = stop_adv(e.blocked_action) if kind else None
        if sa is None or sa <= 0:
            continue
        e.read_kind, e.read_stop_adv = kind, sa
        y = e.next_action
        e.read_to_names = [name_of(e, y)]
        conts.setdefault(e.blocked_action, []).append((y, e.read_to_names[0], kind))
        # 続けた技をガードしたときの有利F: 次のガード（続けた技そのもの）で測れていればそれ
        nxt = events[i + 1] if i + 1 < len(events) and events[i + 1].round == e.round else None
        own = nxt if nxt is not None and not e.gap_hit and y in (nxt.blocked_action, nxt.attacker_action) else None
        if own is not None and own.outcome in ("missed", "punished", "not_punishable", "unverified") and own.advantage is not None:
            e.read_cont_adv = own.advantage
            e.read_after = own.outcome if own.outcome in ("missed", "punished") else ("safe" if own.outcome == "not_punishable" else None)
            if own.best_option and own.outcome in ("missed", "punished"):
                e.read_reward = own.best_option
        elif own is not None and own.outcome == "pressure":
            e.read_after = "continued"
        cands.append(e)
    # 測れなかった場面（打ち返して潰されたなど）は、公式データか、この試合で同じ X → Y をガードした近い距離の場面から
    measured: dict = {}
    for e in cands:
        if e.read_cont_adv is not None:
            measured.setdefault((e.blocked_action, e.next_action), []).append((e.read_cont_adv, e.distance))
    for e in cands:
        y = e.next_action
        if e.read_cont_adv is None:
            b = _fd_block_adv(fd_of(y))
            if b is not None:
                e.read_cont_adv = -b
            else:
                near = sorted(a for a, d in measured.get((e.blocked_action, y)) or []
                              if d is None or e.distance is None or abs(d - e.distance) <= READ_NEAR_DISTANCE)
                e.read_cont_adv = near[len(near) // 2] if near else None
        if e.read_reward is None and e.read_cont_adv is not None and e.read_cont_adv > 0:
            o = _fastest_plain(options, e.read_cont_adv)
            if o is not None:
                e.read_reward = opt_label(o)
        punishable = e.read_reward is not None and (e.read_cont_adv or 0) > 0
        if e.gap_pressed_any and e.gap_hit:
            e.read_outcome, e.read_result = "crushed", "lost"
        elif e.gap_hit:
            e.read_outcome, e.read_result = "hit", "even"   # ガードしていなかった（読み合いの勝ち負けではない）
        else:
            e.read_outcome, e.read_result = "blocked", ("won" if punishable else "even")
        xname = e.blocked_move_name or f"#{e.blocked_action}"
        how = L("にキャンセル", " cancelled into ") if e.read_kind == "cancel" else L("につないだ（ターゲットコンボ）", " → target combo ")
        if LANG == "ja":
            note = f"相手は {xname} を {e.read_to_names[0]} {how}（隙間 {e.gap_frames}F。打ち返しは潰される）"
        else:
            note = f"They{how}{e.read_to_names[0]} from {xname} ({e.gap_frames}F gap; a button gets caught)"
        if e.read_cont_adv is not None:
            note += L(f"。ガードすれば {e.read_to_names[0]} は相手 {-e.read_cont_adv:+d}F",
                      f". Blocked, {e.read_to_names[0]} leaves them {-e.read_cont_adv:+d}F")
            if punishable:
                note += L(f"（{e.read_reward} で確反）", f" (punish with {e.read_reward})")
        if e.read_after == "punished":
            note += L("。確反成功", ". You punished it")
        elif e.read_after == "missed":
            note += L("。確反を見逃した", ". You missed the punish")
        elif e.read_after == "continued":
            note += L("。ガードしたあと相手はさらに続けた", ". They kept going after you blocked it")
        note += L(f"。止めていたら あなた {e.read_stop_adv:+d}F", f". Had they stopped: you {e.read_stop_adv:+d}F")
        e.read_note = note
    # 止めた場面（この試合か過去の試合で相手キャラが続けたことのある技 X のあと、相手が止めた）
    for e in events:
        if e.read_kind or e.blocked_action is None or not e.turn_outcome or e.advantage is None or e.advantage <= 0:
            continue
        here = conts.get(e.blocked_action) or []
        past = (known or {}).get(e.blocked_action) or {}
        if here:
            e.read_kind = here[0][2]
            e.read_to_names = list(dict.fromkeys(n for _, n, _ in here))
            seen = L(f"この試合で {len(here)} 回", f"{len(here)} times this match")
        elif past:
            ys = sorted(past, key=lambda y: -past[y][0])
            e.read_kind = past[ys[0]][1]
            e.read_to_names = list(dict.fromkeys((name(y) if name else None) or f"#{y}" for y in ys))
            seen = L(f"ほかの試合で {sum(n for n, _ in past.values())} 回", f"{sum(n for n, _ in past.values())} times in other matches")
        else:
            continue
        e.read_stop_adv = e.advantage
        if e.turn_outcome == "taken":
            e.read_outcome, e.read_result = "took", "won"
        elif e.turn_press_delay is not None:
            e.read_outcome, e.read_result = "traded", "even"   # 打ち返す読みは合っていた（出した技で負けた）
        else:
            e.read_outcome, e.read_result = "waited", "even"
        ys = L("・", ", ").join(e.read_to_names)
        xname = e.blocked_move_name or f"#{e.blocked_action}"
        note = L(f"相手は {xname} で止めた（あなた {e.advantage:+d}F）", f"They stopped after {xname} (you {e.advantage:+d}F)")
        if e.turn_best and e.read_outcome != "took":
            note += L(f"。打ち返せば {e.turn_best} が先に当たる", f". Pressing {e.turn_best} would have hit first")
        note += L(f"。ただし {ys} に続けられると打ち返しは潰される（{seen}）",
                  f". But if they continue into {ys}, a button gets caught ({seen})")
        e.read_note = note
    return [(x, y, k) for x, lst in conts.items() for y, _, k in lst]


def read_summary(events) -> list:
    """読み合いの場面を相手の技 X ごとに: 止めた回数・続けた技と回数・自分の結果。"""
    groups: dict = {}
    for e in events:
        if not e.read_kind or e.read_kind == "delay":
            continue
        g = groups.setdefault(e.blocked_action, {"action": e.blocked_action, "name": e.blocked_move_name, "stop": 0, "cont": {},
                                                 "won": 0, "lost": 0, "even": 0, "stop_adv": e.read_stop_adv,
                                                 "cont_adv": {}, "reward": {}, "kind": e.read_kind})
        if READ_ROLE.get(e.read_outcome) == "stopped":
            g["stop"] += 1
        else:
            y = e.read_to_names[0] if e.read_to_names else "?"
            g["cont"][y] = g["cont"].get(y, 0) + 1
            if e.read_cont_adv is not None:
                g["cont_adv"][y] = e.read_cont_adv
            if e.read_reward:
                g["reward"][y] = e.read_reward
        g[e.read_result] += 1
    return sorted(groups.values(), key=lambda g: (-g["lost"], -(g["stop"] + sum(g["cont"].values()))))


def read_tendency(g: dict) -> str:
    """この試合での相手の選択の偏り（3回以上のときだけ）。"""
    nc = sum(g["cont"].values())
    n = g["stop"] + nc
    if n < 3:
        return ""
    if nc * 3 >= n * 2:
        punish = [g["reward"][y] for y in g["cont"] if g["reward"].get(y)]
        return L(f"続けるほうが多い（{nc}/{n}）→ ガード" + (f"して確反（{punish[0]}）" if punish else ""),
                 f"Mostly continues ({nc}/{n}) → block" + (f" and punish ({punish[0]})" if punish else ""))
    if g["stop"] * 3 >= n * 2:
        return L(f"止めるほうが多い（{g['stop']}/{n}）→ 打ち返す", f"Mostly stops ({g['stop']}/{n}) → take your turn")
    return L(f"半々（止め {g['stop']}・続け {nc}）", f"Mixed (stop {g['stop']}, continue {nc})")


# ---------------------------------------------------------------------------
# 見てから反応できた場面
#   相手の技（またはキャンセル・派生）が始まったのを見てからボタンを押して、間に合った場面。
#   余裕F = 「この F までに押せば間に合う」最後のフレーム − 相手の技が始まったフレーム。人の反応（ゲーム内のフレームで数えて
#   15〜20F 前後。画面の遅れ・入力の遅れを含む）がこれ以下なら見てから間に合う。境目は punish_config.json の reaction_frames。
#   - strike: 相手の技の発生より先に、自分の技（届くもの）を当てられた
#   - impact: 相手の必殺技（キャンセル・派生を含む）を見てからドライブインパクトを押して、確定した
# ---------------------------------------------------------------------------

REACTION_FRAMES = {"easy": 22, "ok": 18, "hard": 15, "very_hard": 13}   # 余裕F がこれ以上なら 見てから余裕 / 見てから間に合う / 頑張れば / めちゃくちゃ頑張れば
REACTION_LIVE_EXTRA = 2       # オンライン対戦中の記録は、通信の遅れの分だけ境目を厳しくする
IMPACT_STARTUP = 26           # ドライブインパクトの発生（自分のフレームで数えて。アーマーで受けたヒットストップの分は遅れる）
IMPACT_ARMOR_HITS = 2         # アーマーで受けられる攻撃の数
IMPACT_REACH = 2.4            # インパクトのリーチ（実測が無いとき。実測は多くのキャラで 2.2〜2.5）
IMPACT_COST = 10000
REACT_SCAN_FRAMES = 60        # 相手の技が始まってから何F先まで、インパクトを押すフレームを探すか
FREE_ACT_ST = {"FOOTWORK", "SIT", "SITD", "STAND", "STAND_TURN", "SIT_TURN", "WALK", "DUCK_WALK", "DEF", "NONE"}
REACT_TIER_JA = {"easy": "見てから余裕", "ok": "見てから間に合う", "hard": "頑張れば（待っていれば）",
                 "very_hard": "めちゃくちゃ頑張れば", "none": "見てからは無理"}
REACT_TIER_EN = {"easy": "Easy on reaction", "ok": "Reactable", "hard": "Hard (if you're waiting for it)",
                 "very_hard": "Very hard", "none": "Not on reaction"}


@dataclass
class ReactEvent:
    kind: str                 # strike / impact
    side: int                 # 反応する側（自分）
    round: int
    stage_timer: int          # 相手の技が始まったフレーム
    round_timer: int | None
    opp_action: int | None
    opp_move_name: str | None = None
    opp_cancel: bool = False  # 相手は別の技からキャンセル・派生して出した
    budget: int | None = None # 余裕F（相手の技が始まってから、この F 数以内に押せば間に合う）
    tier: str = "none"
    best: str | None = None   # 間に合う技（strike）
    best_startup: int | None = None
    outcome: str = "missed"   # taken（見てから止めた・インパクトを当てた）/ handled（ほかの技を当てて止めた）/ missed
    contact_st: int | None = None  # strike: 相手の技が当たった（ガードした）フレーム / impact: インパクトが当たるフレーム
    my_did: str = ""
    hits_absorbed: int = 0    # impact: インパクトのアーマーで受ける相手の攻撃の数
    note: str = ""


def reaction_tiers(cfg: dict, live: bool = False) -> dict:
    v = cfg.get("reaction_frames") if isinstance(cfg.get("reaction_frames"), dict) else {}
    extra = cfg.get("reaction_live_extra", REACTION_LIVE_EXTRA) if live else 0
    extra = int(extra) if isinstance(extra, (int, float)) and not isinstance(extra, bool) else 0
    out = {}
    for k, d in REACTION_FRAMES.items():
        x = v.get(k, d)
        out[k] = (int(x) if isinstance(x, (int, float)) and not isinstance(x, bool) else d) + extra
    return out


def reaction_tier(budget: int | None, tiers: dict) -> str:
    if budget is None:
        return "none"
    for k in ("easy", "ok", "hard", "very_hard"):
        if budget >= tiers[k]:
            return k
    return "none"


def react_tier_label(t: str) -> str:
    return (REACT_TIER_JA if LANG == "ja" else REACT_TIER_EN).get(t, t)


def _free(rep: Replay, p: dict) -> bool:
    """技を出せる状態か（ガード・被弾の硬直中、ヒットストップ中、自分の技・ジャンプ・ダッシュ中ではない）。"""
    if _gt0(p.get("hitstun")) or _gt0(p.get("blockstun")) or _gt0(p.get("hitstop")):
        return False
    if (p.get("posY") or 0) > 0.05:
        return False
    st = _act_name(rep, p)
    return st is None or st in FREE_ACT_ST


def _zero_gap_block(frames: list, k: int, side: int) -> bool:
    """frames[k] で、ガード硬直が明けた最初のフレームに次の攻撃をガードした（ガード硬直の残り 1 → 新しいガード硬直）。"""
    return _first_free_frame(frames, k, side) and \
        (frames[k].p[side].get("blockstun") or 0) > (frames[k - 1].p[side].get("blockstun") or 0)


def _first_free_frame(frames: list, k: int, side: int) -> bool:
    """frames[k] が side のガード硬直が切れる最初のフレームか（1つ前のフレームでガード硬直の残りが 1）。
    記録はフレームの終わりの状態なので、このフレームに相手の次の攻撃が当たると、ガード硬直がそのまま続いているように見える
    （連続ガードに見えて、実際は 0F の隙間。1F 目からアーマー・無敵のある技なら、このフレームに出せば割り込める）。"""
    if k < 1:
        return False
    p = frames[k - 1].p[side]
    return (p.get("blockstun") or 0) == 1 and not _gt0(p.get("hitstop")) and (p.get("posY") or 0) <= 0.05


def _contact(rep: Replay, prev: dict, cur: dict) -> str | None:
    """自分（prev → cur）が相手の攻撃をガードした（"block"）・食らった（"hit"）。"""
    if _got_hit(rep, prev, cur):
        return "hit"
    if _gt0(cur.get("blockstun")) and not _gt0(prev.get("blockstun")):
        return "block"
    return None


def _move_starts(rep: Replay, frames: list, side: int, states: set) -> list:
    """side の技の始まり（frames の添字, キャンセル・派生か）。同じ技の続き（START → END など）は含めない。"""
    names = _move_names(rep, side)
    out = []
    if not names:
        return out   # 技名の表が無い古い記録では、ドライブインパクト・ラッシュや技の続きを見分けられない
    for i in range(1, len(frames)):
        prev, cur = frames[i - 1].p[side], frames[i].p[side]
        aid, paid = cur.get("action_id"), prev.get("action_id")
        again = aid == paid and _restarted(prev, cur)   # 同じ技を出し終えてから、もう一度出した（波動拳を2発続けて撃つ など）
        if aid is None or (aid == paid and not again):
            continue
        st = _act_name(rep, cur)
        if st not in states or (cur.get("action_frame") or 0) > 1 or (cur.get("posY") or 0) > 0.05:
            continue
        inter = (names.get(aid) or "").upper()
        if inter.startswith("ATK_CTA"):
            continue  # ドライブインパクト・ドライブラッシュ・リバーサル
        pst = _act_name(rep, prev)
        in_move = pst in ("ATCK", "SPECIAL", "SUPER")
        if in_move and not again and names.get(paid) and names.get(aid) and _same_move_phase(names[paid], names[aid]):
            continue
        # 前の技を最後まで出し終えてから出した技は、キャンセル・派生ではない（豪波動拳を2発続けて撃つ など）
        out.append((i, in_move and not _finished(prev)))
    return out


def _finished(p: dict) -> bool:
    """その動作を最後のフレームまで出し終えた（硬直が終わって動ける）か。"""
    mf, af = p.get("margin_frame"), p.get("action_frame")
    return mf is not None and af is not None and mf > 0 and af >= mf - 1


def _new_move_at(rep: Replay, frames: list, j: int, side: int) -> bool:
    """frames[j] で side が、前の技を出し終えてから別の技を新しく出したか（同じ連携の続きではない）。"""
    prev, cur = frames[j - 1].p[side], frames[j].p[side]
    if cur.get("action_id") == prev.get("action_id"):
        return _restarted(prev, cur)   # 同じ技をもう一度はじめから出した
    if (cur.get("action_frame") or 0) > 1 or not _finished(prev):
        return False
    names = _move_names(rep, side)
    pn, cn = names.get(prev.get("action_id")), names.get(cur.get("action_id"))
    return not (pn and cn and _same_move_phase(pn, cn))


def _move_end(rep: Replay, frames: list, k: int, side: int) -> int:
    """frames[k] で side が出している技を、そのまま続けたときに動けるようになる stage_timer。
    途中でキャンセル・派生した・攻撃を食らった場合は、その時点の残りフレーム（margin_frame − action_frame）から見積もる。"""
    names = _move_names(rep, side)
    p0 = frames[k].p[side]
    aid = p0.get("action_id")
    for j in range(k + 1, min(len(frames), k + 200)):
        prev, cur = frames[j - 1].p[side], frames[j].p[side]
        if _gt0(cur.get("hitstun")) or _act_name(rep, cur) in HIT_ACT_ST:
            # 技の途中で攻撃を食らった（止められた）→ そのまま出し終えていたら動けるようになったフレームを見積もる
            mf, af = prev.get("margin_frame"), prev.get("action_frame")
            if mf is not None and af is not None and mf > 0 and af < mf - 1:
                return frames[j].stage_timer + int(mf - 1 - af)
            return frames[j].stage_timer
        if _act_name(rep, cur) not in ("ATCK", "SPECIAL", "SUPER", None):
            return frames[j].stage_timer
        if cur.get("action_id") == prev.get("action_id"):
            if _restarted(prev, cur):
                return frames[j].stage_timer   # 出し終えて、同じ技をもう一度出した（そこで一度動けるようになっている）
            continue
        pn, cn = names.get(prev.get("action_id")), names.get(cur.get("action_id"))
        if pn and cn and _same_move_phase(pn, cn):
            continue  # 同じ技の続き
        mf, af = prev.get("margin_frame"), prev.get("action_frame")
        if mf is not None and af is not None and mf > 0 and af < mf - 1:
            return frames[j].stage_timer + int(mf - 1 - af)   # 硬直が終わる前にキャンセル・派生した
        return frames[j].stage_timer
    return frames[min(len(frames) - 1, k + 199)].stage_timer


def _toward(frames: list, k: int, me: int) -> int:
    x, ox = frames[k].p[me].get("posX"), frames[k].p[1 - me].get("posX")
    if x is None or ox is None:
        return 0
    return 1 if ox >= x else -1


def _reaches(o: "PunishOption", frames: list, press: int, hit: int, me: int) -> bool:
    """press で出した技 o が hit のフレームで相手に届くか（実測した技は当たり判定、公式の技は中心間の距離）。"""
    opp = 1 - me
    x0 = frames[press].p[me].get("posX")
    if x0 is None:
        return False
    tw = _toward(frames, press, me)
    if o.learned:
        col = "thurt_x" if o.kind == "throw" else "hurt_x"
        h = frames[hit].p[opp].get(col)
        if h is None or not tw:
            return False
        reach = (o.reach_profile[0] if o.reach_profile else o.max_distance)
        return reach >= tw * (h - x0)
    ox = frames[hit].p[opp].get("posX")
    return ox is not None and abs(ox - x0) <= o.max_distance


def _option_ready(o: "PunishOption", p: dict) -> bool:
    if o.resource is None:
        return True
    if o.resource in ("OD", "DI"):
        return not p.get("burnout") and (p.get("drive") or 0) >= (OD_COST if o.resource == "OD" else IMPACT_COST)
    sup = p.get("super")
    if sup is None or sup < SUPER_COST.get(o.resource, 10000):
        return False
    return o.resource != "CA" or (p.get("hp") is not None and p["hp"] <= CA_HP_LIMIT)


def find_strike_reactions(rep: Replay, frames: list, me: int, options: list, tiers: dict, startup_of=None) -> list:
    """相手の技の始まりを見てから自分の技を押して、相手の技より先に当てられた場面（余裕F が tiers["very_hard"] 未満のものも返す）。
    startup_of(aid) = 相手の技の発生（相手の技が出る前に自分が当てて、実際の発生が分からないとき用）。"""
    opp = 1 - me
    opts = [o for o in options if o.startup and o.startup > 0 and o.resource not in ("DI",)]
    # 実測した技があれば、それに対応する公式の技（リーチは種類ごとの目安）は使わない（確反・割り込みの判定と同じ）。
    # 目安のリーチだと、届かない技（例: しゃがみ強Pの対空技）を「見てから間に合う」と出してしまう。
    covered = {nm for o in opts if o.learned for nm in o.official_names}
    opts = [o for o in opts if o.learned or o.name not in covered]
    if not opts or not rep.act_st_names:
        return []
    out = []
    n = len(frames)
    onames = _move_names(rep, opp)
    for s_idx, cancel in _move_starts(rep, frames, opp, {"ATCK", "SPECIAL"}):
        aid = frames[s_idx].p[opp].get("action_id")
        s_st = frames[s_idx].stage_timer
        hit_idx, contact, taken, active = None, None, False, None
        cur_aid = aid
        shot0 = frames[s_idx - 1].p[opp].get("shot_x") is not None
        for k in range(s_idx + 1, min(n, s_idx + 90)):
            po, co = frames[k - 1].p[opp], frames[k].p[opp]
            if co.get("action_id") == cur_aid and _restarted(po, co):
                break   # 出し終えて、同じ技をもう一度出した（2発目は別の場面）
            if co.get("action_id") != cur_aid:
                pn, cn = onames.get(cur_aid), onames.get(co.get("action_id"))
                if not (pn and cn and _same_move_phase(pn, cn)):
                    break   # 技が終わった・別の技に移った（この技は当たらなかった）
                cur_aid = co.get("action_id")
            if po.get("shot_x") is None:
                shot0 = False
            if active is None and (co.get("atk_x") is not None or co.get("thr_x") is not None
                                   or (not shot0 and co.get("shot_x") is not None)):
                active = k   # 相手の攻撃判定が出た（飛び道具ならここで弾が出る。これより前に当てないと止められない）
            c = _contact(rep, frames[k - 1].p[me], frames[k].p[me])
            if c:
                hit_idx, contact = k, c
                break
            if _hit_landed(frames[k - 1].p[me], frames[k].p[me], po, co):
                st = startup_of(aid) if startup_of else None
                if st and frames[k].stage_timer <= s_st + st - 2:   # 相手の技の発生より前に当てた
                    taken = True
                    target = s_st + st - 1
                    hit_idx = next((j for j in range(k, n) if frames[j].stage_timer >= target), None)
                break
        if hit_idx is None:
            continue
        if (frames[hit_idx].p[opp].get("posY") or 0) > 0.05:
            continue  # 空中の技（対空は別の話）
        contact_idx = hit_idx
        if not taken and active is not None and active < hit_idx:
            hit_idx = active
        h_st = frames[hit_idx].stage_timer if not taken else s_st + (startup_of(aid) or 0) - 1
        found = []   # (技, 余裕F)
        for o in opts:
            latest = h_st - o.startup   # この stage_timer までに押せば、相手の技の発生より前に当たる
            for k in range(hit_idx, s_idx - 1, -1):
                if frames[k].stage_timer > latest:
                    continue
                pk = frames[k].p[me]
                if not _free(rep, pk):
                    continue
                if not _option_ready(o, pk):
                    break
                hit_at = next((j for j in range(k, min(n, hit_idx + 1)) if frames[j].stage_timer >= frames[k].stage_timer + o.startup - 1), hit_idx)
                if not _reaches(o, frames, k, hit_at, me):
                    break
                found.append((o, frames[k].stage_timer - s_st))
                break
        best, best_budget = None, None
        if found:
            # 同じ段階（見てから余裕・間に合う…）の中では、ゲージ不要の通常技を優先して表示する
            rank = {"easy": 0, "ok": 1, "hard": 2, "very_hard": 3, "none": 4}
            prio = {"N": 0, "T": 1, "U": 2, "S": 3, "A": 4, "": 2}
            best, best_budget = min(found, key=lambda ob: (rank[reaction_tier(ob[1], tiers)], ob[0].resource is not None,
                                                           prio.get(ob[0].category, 2), -ob[1]))
        if best is None and taken:
            continue
        ev = ReactEvent("strike", me, frames[s_idx].round, s_st, frames[s_idx].round_timer, aid, opp_cancel=cancel,
                        budget=best_budget, tier=reaction_tier(best_budget, tiers), best=opt_label(best) if best else None,
                        best_startup=best.startup if best else None,
                        outcome="taken" if taken else "missed", contact_st=None if taken else frames[contact_idx].stage_timer)
        ev.my_did = _summarize_actions(rep, frames[s_idx:contact_idx + 1], me)
        if not taken:
            word = L("ガード", "block") if contact == "block" else L("被弾", "hit")
            if not ev.my_did.endswith(word):
                ev.my_did += ("→" if ev.my_did else "") + word if LANG == "ja" else (" → " if ev.my_did else "") + word
        out.append(ev)
    return out


def impact_reach(db: "LearnedDB | None", cid, cfg: dict) -> float:
    v = cfg.get("impact_reach")
    if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0:
        return float(v)
    if db is not None and cid is not None:
        names = db.names.get(str(cid)) or {}
        for aid, mv in db.moves(cid).items():
            if (names.get(str(aid)) or "").upper() == "ATK_CTA" and mv.get("n", 0) >= 2:
                return float(mv["reach"])
    return IMPACT_REACH


def _armor_active(m: dict | None, frame_no: int) -> bool:
    """公式データで、相手の技 m が frame_no F 目（1始まり）にアーマーを持っているか。
    有効なFが書かれていなければ、攻撃判定が終わるまで（持続の終わり。不明なら最後まで）持っているとみなす。"""
    if not m or not m.get("armor"):
        return False
    a = m["armor"]
    if a.get("from") is not None:
        return a["from"] <= frame_no <= a["to"]
    nums = [int(x) for x in re.findall(r"\d+", str(m.get("active") or ""))]
    return frame_no <= max(nums) if nums else True


def _box_reaches_me(frames: list, j: int, me: int, tw: int, front: float = 0.0) -> bool:
    """frames[j] で相手の攻撃判定が自分のやられ判定まで届いているか。やられ判定が無いフレーム（無敵技の途中など）は、
    自分の位置から front だけ前にあるとみなす（インパクトを押していたら、普段のやられ判定があるはずなので）。"""
    opp = 1 - me
    ax = frames[j].p[opp].get("atk_x")
    mx = frames[j].p[me].get("hurt_x")
    if mx is None and frames[j].p[me].get("posX") is not None:
        mx = frames[j].p[me]["posX"] + tw * front
    if ax is None or mx is None or not tw:
        return False
    return tw * (mx - ax) >= 0


def _hurt_front(frames: list, i: int, me: int) -> float:
    """frames[i] の少し前までの、自分のやられ判定の前端が自分の位置からどれだけ前にあるか（中央値）。"""
    vals = []
    for f in frames[max(0, i - 30):i + 1]:
        p, o = f.p[me], f.p[1 - me]
        if p.get("hurt_x") is not None and p.get("posX") is not None and o.get("posX") is not None:
            tw = 1 if o["posX"] >= p["posX"] else -1
            vals.append(tw * (p["hurt_x"] - p["posX"]))
    vals.sort()
    return vals[len(vals) // 2] if vals else 0.0


def find_impact_reactions(rep: Replay, frames: list, me: int, reach: float, tiers: dict, fd_of=None) -> list:
    """相手の必殺技（キャンセル・派生を含む）が始まったのを見てからドライブインパクトを押して、確定した場面。
    インパクトは押してから自分のフレームで IMPACT_STARTUP F 目に当たる（その間に自分が受けたヒットストップの分は遅れる。
    実際の記録で自分がガードしていたときのヒットストップを、アーマーで受けたときのものとして使う）。
    アーマーで受ける攻撃は、実際にガードした攻撃に加えて、押していたら当たっていた攻撃（相手の攻撃判定が自分のやられ判定まで
    届いているフレーム）も数える（その分のヒットストップは相手も止まるので、どちらの動きも遅れない）。
    ガード硬直が切れる最初のフレームに相手の攻撃が当たった場面（_first_free_frame）も、そのフレームにインパクトを出せたとする
    （その攻撃はアーマーで受ける）。
    確定 = 当たるフレームで相手がまだ技を出し終えていない（その技をそのまま出し終えた場合でも）・空中でない・届く・
    受ける攻撃がアーマーで受けられる数以内で、どれもガード（被弾ではない）。さらに fd_of(aid)（相手の技の公式データ）があれば、
    受ける攻撃にアーマーブレイク属性が無い・受けたダメージ（白ダメージ）で体力が無くならない・当たるときに相手の技にアーマーが無い。
    相手の技が終わる前に、自分がほかの技を相手に当てていたら（その技にはもう対応できていた）outcome = "handled"。"""
    opp = 1 - me
    if not rep.act_st_names:
        return []
    names = _move_names(rep, me)
    onames = _move_names(rep, opp)
    fd = fd_of or (lambda aid: None)
    out = []
    n = len(frames)
    busy_until = -1

    def continued_at(j):   # 相手が frames[j] で、それまでの技の続きではない技（派生・キャンセル・次の技）を出したか
        prev, cur = frames[j - 1].p[opp], frames[j].p[opp]
        if _act_name(rep, cur) not in ("ATCK", "SPECIAL", "SUPER"):
            return False   # 技を出し終えた・食らった（続けたのではない）
        if cur.get("action_id") == prev.get("action_id"):
            return _restarted(prev, cur)
        a, b = onames.get(prev.get("action_id")), onames.get(cur.get("action_id"))
        if a and b and _same_move_phase(a, b):
            return False
        mf, af, cm = prev.get("margin_frame"), prev.get("action_frame"), cur.get("margin_frame")
        if mf and af is not None and cm and cm <= mf - af + 2:
            return False   # 前の技の残りの長さのまま切り替わった（豪波動拳の Full → Half のような、同じ技の続き）
        return True
    for s_idx, cancel in _move_starts(rep, frames, opp, {"SPECIAL"}):
        s_st = frames[s_idx].stage_timer
        if s_st <= busy_until:
            continue   # 同じ連携の中の派生（最初に確定した技の場面にまとめる）
        feasible = []
        front = _hurt_front(frames, s_idx, me)
        for k in range(s_idx, min(n, s_idx + REACT_SCAN_FRAMES)):
            pk = frames[k].p[me]
            if frames[k].stage_timer - s_st > REACT_SCAN_FRAMES:
                break
            if _act_name(rep, frames[k].p[opp]) not in ("SPECIAL", "ATCK", "SUPER"):
                break   # 相手の連携が終わった（このあとの技は別の場面）
            if k > s_idx and _new_move_at(rep, frames, k, opp):
                break   # 相手は技を出し終えてから次の技を出した（続けて撃った2発目の飛び道具などは別の場面）
            first = not _free(rep, pk) and _first_free_frame(frames, k, me)
            if not (first or _free(rep, pk)):
                continue
            pr = frames[k - 1].p[me] if first else pk
            if pr.get("burnout") or (pr.get("drive") or 0) < IMPACT_COST:
                continue
            tw = _toward(frames, k, me)
            # インパクトが当たるフレーム（自分がヒットストップ中のフレームは進まない）
            left, a_idx, bad = IMPACT_STARTUP - 1, None, False
            absorbed = []        # アーマーで受ける相手の攻撃（その時の相手の action_id）
            touching = False     # 1つ前のフレームで相手の攻撃判定が届いていたか
            if first and _gt0(pk.get("hitstop")) and not _gt0(pr.get("hitstop")):
                absorbed.append(frames[k].p[opp].get("action_id"))   # 硬直が切れた最初のフレームに当たった攻撃
                touching = True
            lag = 0              # 相手が続けた技（派生など）をアーマーで受けた分のヒットストップ（止めていたら無い遅れ。相手も止まっている）
            cont = False         # 相手は技 k のあと、別の技を続けた
            for j in range(k + 1, n):
                cont = cont or continued_at(j)
                c = _contact(rep, frames[j - 1].p[me], frames[j].p[me])
                if c == "hit":
                    bad = True
                    break
                reach_now = _box_reaches_me(frames, j, me, tw, front)
                if c == "block" or (reach_now and not touching):
                    absorbed.append(frames[j].p[opp].get("action_id"))
                touching = reach_now or c == "block"
                if not _gt0(frames[j].p[me].get("hitstop")):
                    left -= 1
                elif cont and _gt0(frames[j].p[opp].get("hitstop")):
                    lag += 1   # 続けた技が直接当たって両者が止まった分（飛び道具は撃った側が止まらないので、本当の遅れ）
                if left <= 0:
                    a_idx = j
                    break
            if bad or a_idx is None or len(absorbed) > IMPACT_ARMOR_HITS:
                continue
            po = frames[a_idx].p[opp]
            if (po.get("posY") or 0) > 0.05:
                continue
            # 相手がその技で止めていたら: 続けた技を受けた分の遅れが無く、その技の硬直中に当たるか
            if frames[a_idx].stage_timer - lag >= _move_end(rep, frames, k, opp):
                continue   # 相手はインパクトが当たる前に動ける（ガードできる）
            # 実際に続けた場合: インパクトが当たるときも、相手は続けた技を出している（動けない）か
            if lag and _act_name(rep, po) not in ("SPECIAL", "ATCK", "SUPER"):
                continue
            if _act_name(rep, frames[k].p[opp]) not in ("SPECIAL", "ATCK", "SUPER"):
                continue
            h, x0 = po.get("hurt_x"), pk.get("posX")
            if h is None or x0 is None or not tw or tw * (h - x0) > reach:
                continue
            ms = {a: fd(a) for a in absorbed}   # 同じ技の2段目は、技のダメージ（全段の合計）に含まれるので1回だけ数える
            if any(m and m.get("armor_break") for m in ms.values()):
                continue   # アーマーを割られる
            dmg = sum((m or {}).get("damage") or 0 for m in ms.values())
            if dmg and pk.get("hp") is not None and dmg >= pk["hp"]:
                continue   # アーマーで受けた（白）ダメージで体力が無くなる
            if _armor_active(fd(po.get("action_id")), int(po.get("action_frame") or 0) + 1):
                continue   # 相手の技のアーマーでインパクトを受けられる
            feasible.append((k, a_idx, len(absorbed), first and bool(absorbed)))
        if not feasible:
            continue
        k, a_idx, hits, first_hit = max(feasible, key=lambda t: frames[t[0]].stage_timer)
        aimed = first_hit or any(frames[j].p[opp].get("shot_x") is not None or _contact(rep, frames[j - 1].p[me], frames[j].p[me])
                                 for j in range(s_idx + 1, a_idx + 1))
        if not aimed:
            continue   # 当たらなかった必殺技（空振りへの差し返しは別の話）
        budget = frames[k].stage_timer - s_st
        busy_until = frames[a_idx].stage_timer
        taken = any((names.get(f.p[me].get("action_id")) or "").upper() == "ATK_CTA" for f in frames[s_idx:k + 1])
        # 相手がその技を出し終えるまでに、自分がほかの技を当てていた
        end = _move_end(rep, frames, k, opp)
        hit_at = next((j for j in range(s_idx + 1, n) if frames[j].stage_timer <= end
                       and _hit_landed(frames[j - 1].p[me], frames[j].p[me], frames[j - 1].p[opp], frames[j].p[opp])), None) \
            if not taken else None
        handled = hit_at is not None
        ev = ReactEvent("impact", me, frames[s_idx].round, s_st, frames[s_idx].round_timer, frames[s_idx].p[opp].get("action_id"),
                        opp_cancel=cancel, budget=budget, tier=reaction_tier(budget, tiers),
                        outcome="taken" if taken else ("handled" if handled else "missed"),
                        hits_absorbed=hits, contact_st=frames[a_idx].stage_timer)
        ev.my_did = _summarize_actions(rep, frames[s_idx:hit_at + 1] if handled else frames[s_idx:k + 1], me)
        out.append(ev)
    return out


def react_note(ev: ReactEvent) -> str:
    move = ev.opp_move_name or (f"#{ev.opp_action}" if ev.opp_action is not None else "?")
    how = L("（キャンセル・派生）", " (cancel/follow-up)") if ev.opp_cancel else ""
    if ev.kind == "impact":
        t = L(f"{move}{how} が始まってから {ev.budget}F 以内にインパクトを押せば確定", f"Drive Impact pressed within {ev.budget}F of {move}{how} starting is guaranteed")
        if ev.hits_absorbed:
            t += L(f"（{ev.hits_absorbed} 発はアーマーで受ける）", f" ({ev.hits_absorbed} hit(s) absorbed by armor)")
        return t
    return L(f"{move}{how} が始まってから {ev.budget}F 以内に {ev.best} を押せば先に当たる",
             f"{ev.best} pressed within {ev.budget}F of {move}{how} starting hits first")


def add_impact_notes(reactions: list) -> None:
    """技で止められた場面のうち、同じ相手の技を見てからインパクトでも確定した（インパクトの表に出る）ものは、備考に書き添える。"""
    impacts = {(r.round, r.stage_timer): r for r in reactions if r.kind == "impact" and r.tier != "none"}
    for r in reactions:
        imp = impacts.get((r.round, r.stage_timer)) if r.kind == "strike" and r.tier != "none" else None
        if imp is None:
            continue
        r.note += L(f"。インパクトでも確定（余裕 {imp.budget}F・{react_tier_label(imp.tier)}）",
                    f". Drive Impact is also guaranteed (window {imp.budget}F, {react_tier_label(imp.tier)})")


# ---------------------------------------------------------------------------
# 被弾（相手の攻撃を食らい始めた場面。コンボの2発目以降は数えない）
# ---------------------------------------------------------------------------

@dataclass
class DamageEvent:
    victim: int                 # 被弾した側（0 = P1, 1 = P2）
    round: int
    stage_timer: int            # 被弾した瞬間
    round_timer: int | None
    attacker_action: int | None
    attacker_move_name: str | None = None
    attacker_internal: str | None = None
    damage: int | None = None   # そのコンボで受けたダメージ
    counter: bool = False       # パニッシュカウンター（記録の counter_fw。技の硬直中に食らった）
    reversal_move: str | None = None  # パナし: 硬直を狩られた無敵技・当て身（公式データの技名）
    tech_from: str | None = None      # 投げ抜けの空振り: guard（ガード明け）/ wakeup（起き上がり）
    tech_delay: int | None = None     # 動けるようになってから投げを出すまで遅らせた F（0 = リバーサル）
    state: str = ""             # 被弾する直前の自分の行動状態（act_st）
    my_action: int | None = None
    my_move_name: str | None = None
    my_phase: str | None = None  # 技を出していたとき: startup（発生前）/ active（攻撃判定が出ている）/ recovery（硬直）/ none（攻撃判定の無い行動）
    my_whiffed: bool = False    # 出していた技が当たりもガードもされていなかった
    trade: bool = False         # 相打ち
    after_block: bool = False   # ガードが明けて間もない
    wakeup: bool = False        # 起き上がって間もない
    air: bool = False
    jump_in: bool = False       # 相手がジャンプ（空中で出した技）で攻めてきた
    projectile: bool = False
    drive_rush: bool = False    # 相手がドライブラッシュから攻めてきた
    corner: bool = False        # 自分が画面端を背負っていた
    burnout: bool = False
    hp_before: int | None = None
    cause: str = ""             # DAMAGE_CAUSE_JA のキー
    base_cause: str = ""        # 被弾したときの状態から分けた原因（既存の判定に結び付けても残す）
    linked: object = None       # 同じ場面の既存の判定（BlockEvent）
    linked_kind: str | None = None  # attack / gap / mash / turn


DAMAGE_CAUSE_JA = {
    # 既存の判定と同じ場面
    "punished": "確反を取られた", "interrupted": "連携に割り込まれた", "minus_press": "不利で技を振った",
    "slow_followup": "出し直しが間に合わなかった", "gap_crushed": "連携の隙間で暴れて潰された", "gap_hit": "連携の隙間で被弾",
    "mash_crushed": "不利で暴れて潰された", "turn_lost": "打ち返しで負けた",
    "reversal_punished": "パナし行動を狩られた",
    # 投げ抜け（ガード明け・起き上がりの投げ）を空振りして狩られた。遅らせた F で分ける
    "tech": "投げ抜け", "tech_slight_delay": "微遅らせ投げ抜け", "tech_delay": "遅らせグラップ",
    # 被弾したときの状態から分けたもの
    "throw": "投げられた", "di": "ドライブインパクトを食らった", "wakeup": "起き攻めを食らった", "air": "空中で落とされた",
    "jump_in": "ジャンプ攻撃を食らった（対空できず）",
    "trade": "相打ち", "beaten": "技の出始めを潰された", "out_ranged": "技を出したが負けた",
    "whiff_punished": "空振りを差し返された", "after_blocked": "ガードされた技の硬直に被弾", "busy": "行動中に被弾",
    "guard_broken": "ガード中に崩された", "parry": "パリィ中に被弾", "dash": "ダッシュ中に被弾",
    "projectile": "飛び道具に被弾", "neutral": "差し合いで被弾",
}
DAMAGE_CAUSE_EN = {
    "punished": "Got punished", "interrupted": "String interrupted", "minus_press": "Pressed while minus",
    "slow_followup": "Follow-up too slow", "gap_crushed": "Mashed in a gap and got beaten", "gap_hit": "Hit in a gap of a string",
    "mash_crushed": "Mashed while minus and got beaten", "turn_lost": "Lost while taking your turn",
    "reversal_punished": "Reversal punished",
    "tech": "Throw tech (whiffed)", "tech_slight_delay": "Slightly delayed tech (whiffed)", "tech_delay": "Delayed tech (whiffed)",
    "throw": "Thrown", "di": "Hit by Drive Impact", "wakeup": "Hit on wake-up", "air": "Hit in the air",
    "jump_in": "Hit by a jump-in (no anti-air)",
    "trade": "Trade", "beaten": "Beaten during startup", "out_ranged": "Your move lost",
    "whiff_punished": "Whiff punished", "after_blocked": "Hit after your move was blocked", "busy": "Hit while acting",
    "guard_broken": "Guard broken (mix-up)", "parry": "Hit while parrying", "dash": "Hit while dashing",
    "projectile": "Hit by a projectile", "neutral": "Hit in neutral",
}
DAMAGE_LINKED = {"punished", "interrupted", "minus_press", "slow_followup", "gap_crushed", "gap_hit", "mash_crushed", "turn_lost"}
_AIR_ACT_ST = {"JUMP", "JUMP_NORM", "SJUMP", "SJUMP_NORM", "WJUMP", "WSJUMP", "TJUMP", "FALL", "FLYING", "JDEF"}
_WAKEUP_ACT_ST = {"SLEEP", "GETUP", "UKEMI"}
_NEUTRAL_JA = {"WALK": "歩き中", "DUCK_WALK": "しゃがみ歩き中", "STAND": "立ち", "FOOTWORK": "立ち", "SIT": "しゃがみ",
               "SITD": "しゃがみ", "STAND_TURN": "振り向き中", "SIT_TURN": "振り向き中", "NIJI": "立ち", "JUMP_LAND": "着地",
               "ATCK_LAND": "着地"}
_NEUTRAL_EN = {"WALK": "walking", "DUCK_WALK": "crouch-walking", "STAND": "standing", "FOOTWORK": "standing", "SIT": "crouching",
               "SITD": "crouching", "STAND_TURN": "turning", "SIT_TURN": "turning", "NIJI": "standing", "JUMP_LAND": "landing",
               "ATCK_LAND": "landing"}
DAMAGE_LINK_WINDOW = 150  # 既存の判定の最後のガードから、この F 数以内の最初の被弾を同じ場面とみなす


def damage_cause_label(cause: str) -> str:
    return (DAMAGE_CAUSE_JA if LANG == "ja" else DAMAGE_CAUSE_EN).get(cause, cause)


def _my_action_phase(frames: list, k: int, side: int, chain_start: int | None = None):
    """frames[k] の直前に side が出していた技の段階（startup / active / recovery / none）と、空振りだったか。
    chain_start: 同じ技の続き（昇龍拳の上昇 → 着地 など、別の動作として記録される）の始まり。そこから見るので、
    着地の動作だけを見て「攻撃判定がまだ出ていない＝出始め」としない。"""
    prev = frames[k - 1].p[side]
    aid = prev.get("action_id")
    opp = 1 - side
    start = k - 1
    while start > 0 and frames[start - 1].p[side].get("action_id") == aid and \
            (frames[start - 1].p[side].get("action_frame") or 0) <= (frames[start].p[side].get("action_frame") or 0):
        start -= 1
    if chain_start is not None and 0 <= chain_start < start:
        start = chain_start
    seen = False
    contact = False
    for j in range(start, k):
        me = frames[j].p[side]
        if me.get("atk_x") is not None or me.get("thr_x") is not None:
            seen = True
        if j > start:
            o_prev, o_cur = frames[j - 1].p[opp], frames[j].p[opp]
            if (_gt0(o_cur.get("blockstun")) and not _gt0(o_prev.get("blockstun"))) or \
                    (_gt0(o_cur.get("hitstun")) and not _gt0(o_prev.get("hitstun"))):
                contact = True
    now = prev.get("atk_x") is not None or prev.get("thr_x") is not None
    if not seen:
        return "none" if start < k - 30 else "startup", False
    return ("active" if now else "recovery"), (not contact)


def _move_chain(rep: Replay, frames: list, k: int, side: int, limit: int = 180) -> tuple:
    """frames[k - 1] で side が出していた技の action_id を、新しい順に（同じ技の続き: 昇龍拳の START → END・着地 などをさかのぼる）。
    キャンセルで出した別の技・動ける状態・同じ技の出し直しまで来たら止める。(action_id の一覧, 技を出し始めたフレームの番号)"""
    names = _move_names(rep, side)
    j = k - 1
    cur = frames[j].p[side].get("action_id")
    out = [cur]
    while j > 0 and k - 1 - j < limit:
        prev, now = frames[j - 1].p[side], frames[j].p[side]
        pa = prev.get("action_id")
        if pa == cur:
            if _restarted(prev, now):
                break
            j -= 1
            continue
        if (_act_name(rep, prev) or "") not in LEARN_BUSY:
            break
        a, b = names.get(pa), names.get(cur)
        if not (a and b and _same_move_phase(a, b)):
            break
        cur = pa
        out.append(cur)
        j -= 1
    return out, j


def _move_family(internal: str) -> str:
    """内部名の系統（先頭の2つ。SPA_SYORYU_START・SPA_SYORYU_H_START・SPA_SYORYU_END → SPA_SYORYU）。"""
    return "_".join(str(internal or "").upper().split("_")[:2])


_METER_RESOURCES = {"OD", "SA1", "SA2", "SA3", "CA"}


def _is_meter_move(m: dict) -> bool:
    """ゲージを使う技か: SA・CA（公式の分類 A。真波掌撃（Lv2）のように表にゲージが書かれていない段階も含む）か OD 技。"""
    return m.get("cat") == "A" or m.get("resource") in _METER_RESOURCES or bool(re.search(r"(^|\s)OD\s", m.get("name") or ""))


def _is_reversal_move(m: dict | None) -> bool:
    """パナす技か: OD 技・SA・CA のうち、当て身か、足元無敵（low）・種類不明（other）以外の無敵（完全・対空・打撃・投げ・飛び道具）
    がある技。ゲージを使わない必殺技（昇龍拳など）は無敵があっても除く（ドライブリバーサルは呼び出し側で別に扱う）。"""
    if not m or not _is_meter_move(m):
        return False
    return bool(m.get("counter")) or any(k not in ("low", "other") for k in (m.get("invuln") or []))


def _invuln_families(internal: dict, namer, fd_moves: dict) -> dict:
    """系統 → 技名（強さを除く）。公式データの技名が分かった技（同じ技の続きは除く）が、どれも無敵・当て身の系統だけ。
    技名を特定できなかった動作（記録によって技の対応が取れないことがある）を、系統で補うのに使う。"""
    seen: dict = {}
    for aid, nm in internal.items():
        if not nm or any(t in _PHASE_TOKENS for t in str(nm).upper().split("_")):
            continue
        try:
            m = fd_moves.get(namer.official(aid) or "")
        except (TypeError, ValueError):
            m = None
        if not m:
            continue
        fam = _move_family(nm)
        inv = _is_reversal_move(m)
        base = re.sub(r"^(弱|中|強|OD)\s*", "", m["name"])
        ok, name = seen.get(fam, (True, base))
        seen[fam] = (ok and inv, name)
    return {f: name for f, (ok, name) in seen.items() if ok}


TECH_MAX_DELAY = 15        # ガード明け・起き上がりからこれより遅く出した投げは、投げ抜けではなく普通の投げとみなす
TECH_SLIGHT_DELAY = 5      # 1F 以上これ未満は「微遅らせ投げ抜け」、これ以上は「遅らせグラップ」
_TECH_IDLE_ACT_ST = {"STAND", "SIT", "SITD", "WALK", "DUCK_WALK", "FOOTWORK", "NIJI", "STAND_TURN", "SIT_TURN", "DEF"}
TECH_CAUSES = {0: "tech", 1: "tech_slight_delay", 2: "tech_delay"}
KEEP_CAUSES = {"reversal_punished", "tech", "tech_slight_delay", "tech_delay"}   # 既存の判定と同じ場面でも分けて数える


def _throw_tech_attempt(rep: Replay, frames: list, k: int, side: int, names: dict):
    """frames[k - 1] で side が出していた通常投げ（NGS）が投げ抜け（ガード明け・起き上がりの投げ）か。
    (ガード明け guard / 起き上がり wakeup, 動けるようになってから遅らせた F) か None。
    記録はフレームの終わりの状態なので、ガード硬直・起き上がりの最後のフレームの次から投げが始まれば 0F（リバーサル）。"""
    aid = frames[k - 1].p[side].get("action_id")
    if str(names.get(aid, "")).upper() != "NGS":
        return None
    s0 = k - 1
    while s0 > 0 and frames[s0 - 1].p[side].get("action_id") == aid and not _restarted(frames[s0 - 1].p[side], frames[s0].p[side]):
        s0 -= 1
    for j in range(s0 - 1, max(-1, s0 - TECH_MAX_DELAY - 2), -1):
        p = frames[j].p[side]
        if _gt0(p.get("blockstun")):
            return "guard", s0 - j - 1
        st = _act_name(rep, p) or ""
        if st in _WAKEUP_ACT_ST:
            return "wakeup", s0 - j - 1
        if st not in _TECH_IDLE_ACT_ST:
            return None   # 間に別の行動（技・ダッシュ・被弾など）を挟んだ
    return None


def find_damage_events(rep: Replay, frames: list, victim: int, reversal_of=None, name_of=None) -> list:
    """victim が相手の攻撃を食らい始めた場面（コンボの始まり・投げ）。コンボ中の2発目以降・ダウン中の追い打ちは数えない。
    reversal_of(action_id の一覧) = 無敵技・当て身ならその技名（無ければ None）。渡すと、その技の硬直に
    パニッシュカウンターを食らった被弾を「パナし行動を狩られた」（reversal_punished）にする。
    技名から分からなくても、記録でゲージ（OD・SA）を使い、攻撃判定が出るまでやられ判定・投げられ判定が無かった技も同じに扱う
    （name_of(action_id) = その技の表示名）。
    ガード明け・起き上がりに出した投げ（投げ抜け）が空振りした後の被弾は、遅らせた F で
    投げ抜け（0F）・微遅らせ投げ抜け（1〜4F）・遅らせグラップ（5F〜）にする。"""
    atk = 1 - victim
    out = []
    names = _move_names(rep, atk)
    my_names = _move_names(rep, victim)
    edge = max((abs(f.p[s].get("posX") or 0) for f in frames for s in (0, 1)), default=0.0)
    for k in range(1, len(frames)):
        pv, cu = frames[k - 1].p, frames[k].p
        if not _hit_at(rep, frames, k, victim):   # 投げ抜けした投げは被弾ではない
            continue
        if (pv[atk].get("combo_count") or 0) > 0 or _gt0(pv[victim].get("hitstun")):
            continue
        state = _act_name(rep, pv[victim]) or ""
        if state in ("DAMAGE", "HOLD", "SLEEP"):
            continue
        fr = frames[k]
        aid = cu[atk].get("action_id")
        j = k
        while j > max(0, k - 30) and (_act_name(rep, frames[j].p[atk]) or "") in HIT_ACT_ST:  # 相打ちでは相手も被弾中なので、その前に出していた技
            j -= 1
            aid = frames[j].p[atk].get("action_id")
        ev = DamageEvent(victim=victim, round=fr.round, stage_timer=fr.stage_timer, round_timer=fr.round_timer,
                         attacker_action=None if aid is None else int(aid), state=state)
        ev.attacker_internal = names.get(ev.attacker_action) if ev.attacker_action is not None else None
        ev.damage = _combo_damage(frames, k, atk, victim)
        hp0 = pv[victim].get("hp")
        if hp0 is not None:  # 投げなどコンボのダメージに数えられないものは、体力の減り（コンボが終わるまで）で補う
            low = hp0
            for f in frames[k:min(len(frames), k + 400)]:
                me = f.p[victim]
                if me.get("hp") is not None:
                    low = min(low, me["hp"])
                if f is not frames[k] and not _gt0(me.get("hitstun")) and (_act_name(rep, me) or "") not in ("DAMAGE", "HOLD", "SLEEP") \
                        and (f.p[atk].get("combo_count") or 0) == 0:
                    break
            if hp0 - low > (ev.damage or 0):
                ev.damage = hp0 - low
        ev.counter = any(_gt0(f.p[victim].get("counter_fw")) for f in frames[k:k + 3])
        ev.hp_before = pv[victim].get("hp")
        ev.burnout = _gt0(pv[victim].get("burnout"))
        x = pv[victim].get("posX")
        ev.corner = bool(x is not None and edge > 3 and abs(x) >= edge - 0.4 and
                         (pv[atk].get("posX") is None or abs(pv[atk]["posX"]) < abs(x)))
        ev.after_block = any(_gt0(f.p[victim].get("blockstun")) for f in frames[max(0, k - 12):k])
        ev.wakeup = any((_act_name(rep, f.p[victim]) or "") in _WAKEUP_ACT_ST for f in frames[max(0, k - 30):k])
        ev.air = state in _AIR_ACT_ST or (pv[victim].get("posY") or 0) > 0.05
        ev.projectile = all(f.p[atk].get("atk_x") is None and f.p[atk].get("thr_x") is None for f in frames[max(0, k - 1):k + 1]) \
            and any(f.p[atk].get("shot_x") is not None for f in frames[max(0, k - 2):k + 1])
        # ジャンプ攻撃: 当たった瞬間に相手が空中にいて、その技を空中で出し始めていた（昇龍拳など地上から飛び上がる技は除く）
        a_aid = frames[j].p[atk].get("action_id")
        b = j
        while b > max(0, j - 120) and frames[b - 1].p[atk].get("action_id") == a_aid:
            b -= 1
        started_air = (frames[b].p[atk].get("posY") or 0) > 0.05 or \
            (b > 0 and (_act_name(rep, frames[b - 1].p[atk]) or "") in _AIR_ACT_ST)
        ev.jump_in = started_air and any((f.p[atk].get("posY") or 0) > 0.05 for f in frames[max(0, k - 1):k + 1])
        ev.drive_rush = any(re.search(r"_CTA_(DASH|RUSH)$", str(names.get(f.p[atk].get("action_id"), "")).upper())
                            for f in frames[max(0, k - 40):k])
        ev.trade = any(_got_hit(rep, frames[j - 1].p[atk], frames[j].p[atk]) for j in range(max(1, k - 2), min(len(frames), k + 3)))
        up = str(ev.attacker_internal or "").upper()
        # 投げ: 掴まれた状態（HOLD）になった。ただし打撃が当たってから演出に入る SA・CA（神龍烈破など）でも HOLD になるので、
        # 技名が投げ（NGA = 投げ。通常投げ・コマンド投げ）か、投げ判定が出ていたときだけ。技名が分からない古い記録は HOLD だけで決める
        thrown = _act_name(rep, cu[victim]) == "HOLD" and (
            not up or bool(re.search(r"(^|_)NGA(_|$)|THROW", up))
            or any(f.p[atk].get("thr_x") is not None for f in frames[max(0, k - 4):k + 1]))
        if state in LEARN_BUSY:
            ev.my_action = pv[victim].get("action_id")
            ev.my_phase, ev.my_whiffed = _my_action_phase(frames, k, victim, _move_chain(rep, frames, k, victim)[1])
        if thrown:
            ev.cause = "throw"
        elif re.match(r"^ATK_CTA(?!_4)", up):
            ev.cause = "di"
        elif ev.wakeup:
            ev.cause = "wakeup"
        elif ev.air:
            ev.cause = "air"
        elif ev.jump_in and not ev.trade and not ev.projectile:
            ev.cause = "jump_in"
        elif state in LEARN_BUSY:
            if ev.trade:
                ev.cause = "trade"
            elif ev.my_phase == "startup":
                ev.cause = "beaten"
            elif ev.my_phase == "active":
                ev.cause = "out_ranged"
            elif ev.my_phase == "recovery":
                ev.cause = "whiff_punished" if ev.my_whiffed else "after_blocked"
            else:
                ev.cause = "busy"
        elif state in ("DEF", "JDEF") or _gt0(pv[victim].get("blockstun")):
            ev.cause = "guard_broken"
        elif state == "PARRY":
            ev.cause = "parry"
        elif state in ("DASH", "KDASH"):
            ev.cause = "dash"
        elif ev.projectile:
            ev.cause = "projectile"
        else:
            ev.cause = "neutral"
        ev.base_cause = ev.cause
        tech = _throw_tech_attempt(rep, frames, k, victim, my_names) if ev.cause != "trade" else None
        if tech and ev.my_phase in ("active", "recovery") and ev.my_whiffed:
            # 投げ抜けの投げが空振りして（投げ判定が出たが掴めなかった）、その間・硬直に食らった
            ev.tech_from, ev.tech_delay = tech
            ev.cause = TECH_CAUSES[0 if ev.tech_delay == 0 else 1 if ev.tech_delay < TECH_SLIGHT_DELAY else 2]
        elif reversal_of is not None and ev.counter and ev.cause != "trade":   # 相打ちは技が当たっている（狩られたのではない）
            # 無敵技・当て身をガードされた・空振りした硬直に、パニッシュカウンターを食らった（パナしを狩られた）
            chain, s0 = _move_chain(rep, frames, k, victim)
            rv = reversal_of(chain)
            if not rv:
                # 技名から公式データが引けない・ゲージ技と分からない: 記録のゲージの減りとやられ判定で判定
                meter, seen = _observed_reversal(frames, s0, victim)
                if meter and seen:
                    nm0 = name_of(chain[-1]) if name_of else None
                    rv = (nm0 or L("ゲージ技", "Meter move")) + L("（ゲージ消費・無敵は記録から判定）", " (meter use and invincibility read from the recording)")
            if rv:
                ev.reversal_move = rv
                ev.cause = "reversal_punished"
                if ev.my_action is None:
                    ev.my_action = chain[0]
                # その技が相手に当たった・ガードされたか（どちらも無ければ空振り）
                ev.my_whiffed = not any(
                    (_gt0(frames[i].p[atk].get("blockstun")) and not _gt0(frames[i - 1].p[atk].get("blockstun")))
                    or _got_hit(rep, frames[i - 1].p[atk], frames[i].p[atk]) for i in range(max(1, s0 + 1), k))
        out.append(ev)
    return out


def _hit_link_kind(ev) -> str | None:
    """既存の判定のうち、自分が被弾した場面の種類（DAMAGE_CAUSE のキー）。被弾していなければ None。"""
    if ev.atk_outcome:
        return ev.atk_outcome
    if ev.gap_outcome and ev.gap_hit:
        return "gap_crushed" if ev.gap_outcome in ("crushed", "trap_crushed") else "gap_hit"
    if ev.mash_outcome == "crushed" and ev.turn_result in ("got_hit", "trade"):
        return "mash_crushed"
    if ev.turn_outcome == "lost" and ev.turn_result in ("got_hit", "trade"):
        return "turn_lost"
    return None


def link_damage_events(damage: list, events: list, attack_events: list) -> None:
    """被弾を、同じ場面の既存の判定（確反を取られた・割り込まれた・暴れて潰された など）に結び付ける。
    既存の判定の最後のガードから DAMAGE_LINK_WINDOW F 以内の最初の被弾を、その判定の被弾とする。"""
    cands = []
    for ev, kind_of in [(e, "attack") for e in attack_events] + [(e, None) for e in events]:
        cause = _hit_link_kind(ev)
        if not cause:
            continue
        anchor = ev.last_block_st if ev.last_block_st is not None else ev.stage_timer
        cands.append((anchor, ev, cause, kind_of or ("gap" if cause.startswith("gap") else "mash" if cause == "mash_crushed" else "turn")))
    for anchor, ev, cause, kind in sorted(cands, key=lambda c: -c[0]):  # 被弾に近い（新しい）判定を優先
        for d in damage:
            if d.round == ev.round and d.linked is None and 0 <= d.stage_timer - anchor <= DAMAGE_LINK_WINDOW:
                d.linked, d.linked_kind = ev, kind
                if d.cause not in KEEP_CAUSES:   # パナし・投げ抜けを狩られた被弾は、確反を取られた等と同じ場面でも分けて数える
                    d.cause = cause
                break


def damage_detail(d: DamageEvent) -> str:
    """被弾の状況（原因の補足）。"""
    ja = LANG == "ja"
    bits = []
    if d.cause == "reversal_punished":
        how = ("空振り" if ja else "whiffed") if d.my_whiffed else ("ガードされた" if ja else "blocked")
        bits.append(f"{d.reversal_move}（{how}）" if ja else f"{d.reversal_move} ({how})")
    elif d.cause in TECH_CAUSES.values():
        frm = ("ガード明け" if ja else "after blocking") if d.tech_from == "guard" else ("起き上がり" if ja else "on wake-up")
        if not d.tech_delay:
            bits.append(f"{frm}にリバーサルで投げ（空振り）" if ja else f"reversal throw {frm} (whiffed)")
        else:
            bits.append(f"{frm}から {d.tech_delay}F 遅らせて投げ（空振り）" if ja else f"throw {d.tech_delay}F late {frm} (whiffed)")
    elif d.linked is not None and d.base_cause and d.base_cause not in ("busy", "trade", "beaten", "out_ranged", "after_blocked", "neutral"):
        bits.append(damage_cause_label(d.base_cause))
    if d.cause == "throw":
        if d.wakeup:
            bits.append("起き上がりに" if ja else "on wake-up")
        elif d.after_block:
            bits.append("ガード直後に" if ja else "right after blocking")
        elif d.state in LEARN_BUSY:
            bits.append("技を出しているところを" if ja else "while you were attacking")
        elif d.state in ("WALK", "DUCK_WALK", "DASH", "KDASH"):
            bits.append("歩き・ダッシュ中に" if ja else "while moving")
    elif d.cause == "neutral":
        s = (_NEUTRAL_JA if ja else _NEUTRAL_EN).get(d.state)
        if s:
            bits.append(s + ("に被弾" if ja else ""))
    elif d.cause in ("beaten", "out_ranged", "whiff_punished", "after_blocked", "trade", "busy", "jump_in") and d.my_move_name:
        bits.append((f"あなたの {d.my_move_name}" if ja else f"your {d.my_move_name}"))
    elif d.cause == "jump_in":
        if d.state == "DEF" or d.after_block:
            bits.append("ガードしていた（めくり・着地下段など）" if ja else "you were blocking (cross-up, landing low, etc.)")
        else:
            s = (_NEUTRAL_JA if ja else _NEUTRAL_EN).get(d.state) or ({"DASH": "ダッシュ中", "KDASH": "ダッシュ中", "PARRY": "パリィ中"} if ja else
                                                                    {"DASH": "dashing", "KDASH": "dashing", "PARRY": "parrying"}).get(d.state)
            if s:
                bits.append(s)
    if d.jump_in and d.cause in ("wakeup", "trade", "throw"):
        bits.append("ジャンプ攻撃で" if ja else "by a jump-in")
    if d.drive_rush:
        bits.append("相手はドライブラッシュから" if ja else "opponent came in with Drive Rush")
    if d.counter and d.cause != "trade":
        bits.append("カウンター" if ja else "counter hit")
    if d.corner:
        bits.append("画面端" if ja else "in the corner")
    if d.burnout:
        bits.append("バーンアウト中" if ja else "in Burnout")
    return ("・" if ja else ", ").join(bits)


def damage_advice(d: DamageEvent) -> str:
    """取るべき行動。既存の判定と同じ場面のときだけ（その判定が計算した反撃・割り込み・打ち返しの技）。
    状態から分けただけの被弾は、何をすべきだったかまでは断定しない。"""
    ev = d.linked
    ja = LANG == "ja"
    c = d.cause
    if c == "reversal_punished":
        mv = d.reversal_move or d.my_move_name or ""
        return f"{mv} はガード・空振りされると反撃を受ける。パナす場面と回数を選ぶ" if ja else \
            f"{mv} gets punished when blocked or whiffed. Pick when and how often to use it"
    if c in TECH_CAUSES.values():
        return "投げ抜けを読まれた（シミー・様子見など）。ガードを続ける・遅らせる F を変える・投げ抜けを減らす" if ja else \
            "Your throw tech was read (shimmy, wait, etc.). Keep blocking, vary the delay, or tech less often"
    if ev is None:
        return ""
    if c == "punished":
        adv = f"{-ev.advantage:+d}F" if ev.advantage is not None else "?"
        mv = ev.blocked_move_name or (f"#{ev.blocked_action}" if ev.blocked_action is not None else "")
        return f"{mv} はガードされると {adv}（確反あり）。使う場面・間合いを選ぶ" if ja else \
            f"{mv} is {adv} on block (punishable). Choose when and where to use it"
    if c == "interrupted":
        return "キャンセルで続けた連携に隙間がある。続けずに止めるか、隙間の無い連携にする" if ja else \
            "Your cancelled string has a gap. Stop earlier or use a gapless string"
    if c == "minus_press":
        adv = f"{-ev.advantage:+d}F" if ev.advantage is not None else ""
        return f"自分 {adv}。ガードが正解" if ja else f"You were {adv}. Block instead"
    if c == "slow_followup":
        return "出し直しが遅い・届かない。間合いと出すタイミングを見直す" if ja else "Your follow-up was late or out of range"
    if c in ("gap_crushed", "gap_hit"):
        if getattr(ev, "gap_zero", False):
            return "隙間 0F（硬直が明けた最初のフレームに当たる）。ガードし続けるか、インパクトなど 1F 目から無敵・アーマーのある技で割り込む" if ja \
                else "0F gap (lands on your first free frame). Keep blocking, or interrupt with a move invincible/armored from frame 1 (e.g. Drive Impact)"
        if c == "gap_hit" and ev.gap_outcome in ("trap", "delayed"):
            return ""  # 暴れずに崩された（投げ・中段など）。ガードしていても防げない
        if ev.gap_outcome in ("trap", "trap_crushed"):
            return "フレームトラップ（間に合う技は無い）。ガードが正解" if ja else "Frame trap (nothing is fast enough). Block"
        if ev.best_option:
            return f"{ev.best_option} で割り込めた（隙間 {ev.gap_frames}F）" if ja else \
                f"{ev.best_option} would have interrupted ({ev.gap_frames}F gap)"
        return ""
    if c == "mash_crushed":
        beat = f"（相手の {ev.mash_beater} が先に当たる）" if ja and ev.mash_beater else \
            (f" (the opponent's {ev.mash_beater} wins)" if ev.mash_beater else "")
        return ("相手有利。ガードが正解" + beat) if ja else ("The opponent was plus. Block" + beat)
    if c == "turn_lost":
        if ev.turn_best:
            return f"{ev.turn_best} なら先に当たった" if ja else f"{ev.turn_best} would have hit first"
        return ""
    return ""


def damage_summary(damage: list) -> dict:
    out: dict = {"count": len(damage), "total": sum(d.damage or 0 for d in damage), "causes": {}}
    for d in damage:
        c = out["causes"].setdefault(d.cause, {"n": 0, "damage": 0})
        c["n"] += 1
        c["damage"] += d.damage or 0
    return out


# ---------------------------------------------------------------------------
# 密着有利/起き攻め（ガード明け・ジャンプ攻撃ガード後などで投げが届く距離 + ダウン後の起き攻めは距離を問わない）
# 相手が動けるようになった最初のフレームに、自分が 2F 以上前から動けて、通常投げが届く距離にいる場面。
# 自分の行動（打撃・遅らせ打撃・投げ・コマンド投げ・ガード／後ろ下がり・バックステップ・ジャンプ）と
# 相手の行動（ガード・暴れ・無敵技・投げ抜け・遅らせ投げ抜け・ジャンプ・バックステップ・ドライブパリィ）を記録し、
# 自分の行動からダメージにつながったら成功とする（相性は参考。実際にダメージが出たかで決める）。
# ---------------------------------------------------------------------------

OKI_MIN_ADV = 2            # 自分がこれ以上先に動ける場面
OKI_FASTEST = 4            # このゲームの最速技の発生（どのキャラも 4F）。有利 a F なら発生 a + 4 F の技まで重ねられる（同じなら相打ち）
OKI_ACTION_WINDOW = 10     # 相手が動けるようになってから何 F 以内に始めた行動を、攻めの行動とみなすか
OKI_OPP_WINDOW = 20        # 相手の行動を見る長さ（相手が動けるようになってから）
OKI_RESULT_FRAMES = 45     # 攻めの結果（ダメージ）を見る長さ（次の場面・相手がガードした時点が先に来たらそこまで）
THROW_REACH = 0.8          # 通常投げの投げ判定の先端（キャラの中心から。全キャラ共通。記録に投げがあればそれを使う）
THROW_HURT = 0.33          # 投げられ判定の前端（キャラの中心から。記録に無いとき）
OKI_CLOSE_SLACK = 0.05
OKI_RUSH_ACT = 18          # 技をキャンセルしたドライブラッシュから行動できる最初のフレーム（ラッシュの何 F 目か。記録から実測）

OKI_START_JA = {"guard": "ガード明け", "wakeup": "起き攻め", "jump": "ジャンプ攻撃ガード後", "other": "その他"}
OKI_START_EN = {"guard": "After block", "wakeup": "Okizeme", "jump": "After blocked jump-in", "other": "Other"}
OKI_MY_JA = {"strike": "打撃（重ね）", "delay_strike": "遅らせ打撃", "throw": "投げ", "cmd_throw": "コマンド投げ",
             "wait": "ガード・後ろ下がり", "backstep": "バックステップ", "jump": "ジャンプ", "other": "その他",
             "early": "早すぎた重ね（相手が起きる前に空振り）"}
OKI_MY_EN = {"strike": "Meaty strike", "delay_strike": "Delayed strike", "throw": "Throw", "cmd_throw": "Command throw",
             "wait": "Block / walk back", "backstep": "Backstep", "jump": "Jump", "other": "Other",
             "early": "Too-early meaty (whiffed before they woke up)"}
OKI_OPP_JA = {"guard": "ガード", "mash": "暴れ", "reversal": "無敵技", "tech": "投げ抜け", "delay_tech": "遅らせ投げ抜け",
              "jump": "ジャンプ", "backstep": "バックステップ", "parry": "ドライブパリィ", "other": "その他"}
OKI_OPP_EN = {"guard": "Block", "mash": "Mash", "reversal": "Invincible move", "tech": "Throw tech", "delay_tech": "Delayed tech",
              "jump": "Jump", "backstep": "Backstep", "parry": "Drive Parry", "other": "Other"}
OKI_HIT_JA = {"reversal": "相手の無敵技", "delay_mashed": "遅らせ打撃に暴れが勝った", "early": "重ねが早すぎた", "other": "その他"}
OKI_HIT_EN = {"reversal": "Opponent's invincible move", "delay_mashed": "Their mash beat your delayed strike",
              "early": "Meaty too early", "other": "Other"}
OKI_MY_ORDER = ("strike", "delay_strike", "throw", "cmd_throw", "wait", "backstep", "jump", "early", "other")
OKI_OPP_ORDER = ("guard", "mash", "reversal", "tech", "delay_tech", "jump", "backstep", "parry", "other")
# 参考: 自分の行動が勝てる相手の行動（中段の打撃はしゃがみガードにも勝つ）
OKI_BEATS = {"strike": {"mash", "jump", "backstep"}, "delay_strike": {"backstep", "delay_tech"},
             "throw": {"guard", "parry", "mash"}, "cmd_throw": {"guard", "parry", "mash", "tech", "delay_tech"},
             "wait": {"reversal", "tech", "delay_tech", "parry"}, "backstep": {"tech", "delay_tech"}, "jump": {"tech"}}
_OKI_MOVE_RE = re.compile(r"^(BAS_DASH_F|ATK_CTA_(RUSH|DASH))")   # 前ダッシュ・ドライブラッシュ（移動。その後の行動を見る）
_OKI_STEP_RE = re.compile(r"^(BAS_DASH_[FB]|ATK_CTA_(RUSH|DASH))")   # 動けるようになったフレームをさかのぼるときに通り抜ける移動（バックステップも）
_OKI_STEP_ST = ("DASH", "KDASH", "NOKI")
_CROUCH_GUARD_RE = re.compile(r"(_CRH(_|$)|(^|_)[DG]RD_[CD])")   # DRD_C* / DRD_D* = しゃがみガード、DRD_H*/M*/L*/STD_* = 立ちガード
_CROUCH_ST = {"SIT", "SITD", "SIT_TURN", "DUCK_WALK"}
_STAND_ST = {"STAND", "FOOTWORK", "STAND_TURN", "WALK", "NIJI"}
_OKI_STUN_ST = {"DAMAGE", "HOLD", "SLEEP", "GETUP"}


@dataclass
class OkiEvent:
    round: int
    stage_timer: int              # 相手が動けるようになった最初のフレーム
    round_timer: int | None
    start: str                    # guard / wakeup / jump / other（OKI_START_JA のキー）
    advantage: int | None         # 自分が何 F 先に動けたか（早すぎた重ねはマイナス = 相手が先に動けた）
    jump_st: int                  # ▶ で移動する場面（自分が動けるようになったフレーム）
    distance: float | None = None
    close: bool = True            # 通常投げが届く距離だったか（起き攻めは届かなくても記録する）
    my_action: str = "wait"       # OKI_MY_JA のキー
    my_move: object = None        # action_id
    my_move_name: str | None = None
    my_delay: int | None = None   # 行動を始めた F（相手が動ける最初のフレームを 0 として。負 = それより前）
    arrival: int | None = None    # 打撃が届いた F（同じ基準。相手の最速技は +OKI_FASTEST-1 F に当たる）
    opp_action: str = "guard"     # OKI_OPP_JA のキー
    opp_move: object = None
    opp_move_name: str | None = None
    opp_delay: int | None = None  # 相手が行動を始めた F（同じ基準）
    posture: str | None = None    # stand / crouch（相手の構え。ガードしていればガードの姿勢）
    invuln_ok: bool | None = None # 相手の無敵技の無敵が、自分の行動に効く種類だったか
    overhead: bool = False        # しゃがみガードしていた相手に打撃が通った（中段）
    opp_observed: bool = False    # 相手の無敵技を、技名ではなく記録（ゲージの減り・やられ判定）から判定した
    result: str = "fail"          # success / fail / hit（攻め中に自分が被弾した）
    damage: int | None = None     # 与えた（hit なら受けた）ダメージ
    trade: bool = False
    hit_reason: str | None = None # OKI_HIT_JA のキー
    hit_move: object = None
    hit_move_name: str | None = None


def oki_label(table: str, key) -> str:
    t = {"start": (OKI_START_JA, OKI_START_EN), "my": (OKI_MY_JA, OKI_MY_EN), "opp": (OKI_OPP_JA, OKI_OPP_EN),
         "hit": (OKI_HIT_JA, OKI_HIT_EN)}[table]
    return (t[0] if LANG == "ja" else t[1]).get(key, str(key))


def _airborne(rep: Replay, p: dict) -> bool:
    return (p.get("posY") or 0) > 0.05 or (_act_name(rep, p) or "") in _AIR_ACT_ST


def _invuln_kinds(m: dict | None) -> set:
    """技の無敵の種類（足元無敵・種類不明を除く）。当て身は counter。"""
    if not m:
        return set()
    out = {k for k in (m.get("invuln") or []) if k not in ("low", "other")}
    return out | ({"counter"} if m.get("counter") else set())


def _invuln_beats(kinds: set, my_action: str, shot: bool) -> bool | None:
    """相手の無敵技の無敵が、自分の行動に効くか（ガード・バックステップなど攻撃していない行動は None）。"""
    if my_action in ("strike", "delay_strike"):
        need = {"full", "projectile"} if shot else {"full", "strike", "counter"}
    elif my_action == "jump":
        need = {"full", "strike", "anti_air", "counter"}
    elif my_action in ("throw", "cmd_throw"):
        need = {"full", "throw"}
    else:
        return None
    return bool(kinds & need)


def throw_reach_of(rep: Replay, side: int) -> float:
    """この記録で side が出した通常投げの、投げ判定の先端（キャラの中心から）。投げていなければ全キャラ共通の値。"""
    names = _move_names(rep, side)
    best = None
    for f in rep.frames:
        p, o = f.p[side], f.p[1 - side]
        if p.get("thr_x") is None or str(names.get(p.get("action_id"), "")).upper() != "NGS":
            continue
        x, ox = p.get("posX"), o.get("posX")
        if x is None or ox is None:
            continue
        r = (1 if ox >= x else -1) * (p["thr_x"] - x)
        if 0 < r < 2.0:
            best = r if best is None else max(best, r)
    return best if best is not None else THROW_REACH


def _oki_start(rep: Replay, frames: list, k: int, opp: int, me: int) -> str | None:
    """frames[k] が、相手がガード硬直・被弾・起き上がりから動けるようになった最初のフレームならその種類。"""
    pp, cp = frames[k - 1].p[opp], frames[k].p[opp]
    pst, cst = _act_name(rep, pp) or "", _act_name(rep, cp) or ""
    if pst in ("GETUP", "SLEEP") and cst not in ("GETUP", "SLEEP"):
        return "wakeup"
    if _gt0(pp.get("hitstop")) or (pp.get("posY") or 0) > 0.05:
        return None
    if (pp.get("blockstun") or 0) == 1:
        j = k - 1   # このガード硬直を始めた攻撃（ジャンプ攻撃か）
        while j > 0 and (frames[j - 1].p[opp].get("blockstun") or 0) >= (frames[j].p[opp].get("blockstun") or 0) > 0:
            j -= 1
        return "jump" if (frames[j].p[me].get("posY") or 0) > 0.05 else "guard"
    if (pp.get("hitstun") or 0) == 1 and not _gt0(cp.get("hitstun")) and cst not in _OKI_STUN_ST and (cp.get("posY") or 0) <= 0.05:
        return "other"
    return None


def _oki_ready(rep: Replay, frames: list, k: int, side: int, why: dict | None = None) -> int | None:
    """frames[k] より前に side が自由に動けるようになった最初のフレーム（その後に出した技・ダッシュ・ジャンプの前）。
    技の硬直・ガード硬直・被弾中から（キャンセルで）続けていたら None。
    さかのぼった技・ジャンプが相手に当たった・ガードされた（この場面を作った攻撃）なら、その後に動けるようになったのではないので None。"""
    names = _move_names(rep, side)
    opp = 1 - side

    def touched(a: int) -> bool:   # frames[a:k] の間に、相手がガード・被弾し始めたか
        return any(_contact(rep, frames[t - 1].p[opp], frames[t].p[opp]) for t in range(max(1, a), k))

    def dealt(a: int) -> bool:   # frames[a:k] の間に相手の体力が減った・コンボ数が増えた（コンボ中の追撃も含む）
        hp0 = frames[a - 1].p[opp].get("hp") if a > 0 else None
        c0 = frames[a - 1].p[side].get("combo_count") or 0 if a > 0 else 0
        for t in range(max(1, a), k):
            hp = frames[t].p[opp].get("hp")
            if hp0 is not None and hp is not None and hp < hp0:
                return True
            if (frames[t].p[side].get("combo_count") or 0) > c0:
                return True
        return touched(a)

    def spent(a: int) -> bool:   # frames[a:k] の技の攻撃（投げ）判定が、相手が動ける前に出て消えた（起き上がりの前に空振りした）
        box = lambda t: frames[t].p[side].get("atk_x") is not None or frames[t].p[side].get("thr_x") is not None
        if not any(box(t) for t in range(a, k)) or (k < len(frames) and box(k)):
            return False
        aid = frames[k - 1].p[side].get("action_id")
        for t in range(k + 1, min(len(frames), k + 90)):   # 同じ技の攻撃判定がまた出る（多段・相手の SA の暗転で止まっていた）なら出し終えていない
            if frames[t].p[side].get("action_id") != aid or _got_hit(rep, frames[t - 1].p[side], frames[t].p[side]):
                break
            if box(t):
                return False
        return True
    why = why if why is not None else {}
    j = k - 1
    nxt = None   # さかのぼった1つ後の行動を始めたフレーム
    for _ in range(8):
        if j < 0:
            return None
        first = j == k - 1   # 相手が動ける直前に出していた技・ジャンプ
        p = frames[j].p[side]
        if _free(rep, p):
            first_free = nxt is None   # さかのぼり始めて最初の「動ける」区間
            while j > 0 and _free(rep, frames[j - 1].p[side]):
                j -= 1
            q = frames[j - 1].p[side] if j > 0 else None
            qs = (_act_name(rep, q) or "") if q else ""
            if first_free and q is not None and qs in LEARN_BUSY and k - j < OKI_MIN_ADV:
                # 相手が起きる直前まで技を出していて、その攻撃判定は起きる前に消えた（重ねが早すぎて有利を使い切った）
                _, s0 = _move_chain(rep, frames, j, side)
                if s0 > 0 and spent(s0) and not dealt(s0):
                    why["early"] = s0
                    return None
            if q is None or not (qs in _OKI_STEP_ST or _OKI_STEP_RE.match(str(names.get(q.get("action_id"), "")).upper())):
                return j
            j -= 1   # その前に前ダッシュ・ドライブラッシュ・バックステップで動いていた: それを始める前から動けた
            continue
        st = _act_name(rep, p) or ""
        nm = str(names.get(p.get("action_id"), "")).upper()
        if _airborne(rep, p) or st in ("JUMP_LAND", "NIJI"):
            while j > 0 and (_airborne(rep, frames[j - 1].p[side]) or (_act_name(rep, frames[j - 1].p[side]) or "") in ("JUMP_LAND", "NIJI")):
                j -= 1
            if touched(j) or spent(j):
                if first and not dealt(j):
                    why["early"] = j   # 相手が起きる前に空振りして、まだ着地していない
                return None
            j -= 1
            continue
        if st in _OKI_STEP_ST or st == "PARRY" or _OKI_STEP_RE.match(nm) or st in LEARN_BUSY or st == "CATCH":
            _, s0 = _move_chain(rep, frames, j + 1, side)
            if s0 <= 0 or touched(s0) or spent(s0):
                if first and s0 > 0 and st in LEARN_BUSY and not dealt(s0):
                    why["early"] = s0   # 相手が起きる前に攻撃を出し終えて、まだ硬直中（重ねが早すぎた）
                return None
            j = s0 - 1
            q = frames[j].p[side]
            qn = str(names.get(q.get("action_id"), "")).upper()
            if ((_act_name(rep, q) or "") in LEARN_BUSY or _act_name(rep, q) == "CATCH") and not _OKI_STEP_RE.match(qn):
                # 前の技の硬直の最後のフレームの次に出した（動けるようになった最初のフレームに押した）なら、そこから動けた
                # （昇龍拳でダウンさせて、着地の硬直が切れた瞬間に前ダッシュ、なども同じ）
                if _finished(q):
                    return s0
                if re.match(r"^ATK_CTA_(RUSH|DASH)", nm):
                    # 技をキャンセルしたドライブラッシュ: ラッシュから行動できる最初のフレームから動けた（その前に次の行動を出していればそこ）
                    # 相手のガード硬直が切れてもまだラッシュ中なら、その後に出した技は遅らせ打撃・投げなどとして記録する
                    r = s0 + OKI_RUSH_ACT
                    return min(r, nxt - 1) if nxt is not None else r
                # 終わる前に出した = キャンセル。前の技も続けて調べる（相手に当たって・ガードされていればコンボ・連携の途中なので None）
            nxt = s0
            continue
        return None
    return None


def _oki_close(frames: list, k: int, me: int, reach: float) -> tuple:
    """(通常投げが届くか, 中心間の距離)。"""
    p, o = frames[k].p[me], frames[k].p[1 - me]
    x, ox = p.get("posX"), o.get("posX")
    if x is None or ox is None:
        return False, None
    tw = 1 if ox >= x else -1
    th = o.get("thurt_x")
    d = tw * (th - x) if th is not None else abs(ox - x) - THROW_HURT
    return d <= reach + OKI_CLOSE_SLACK, abs(ox - x)


def _oki_my_action(rep: Replay, frames: list, ready: int, k: int, me: int) -> tuple:
    """自分の攻めの行動 (種類, 始めたフレーム, action_id)。前ダッシュ・ドライブラッシュはその後の行動を見る。"""
    names = _move_names(rep, me)
    mov = None
    other = None
    limit = k + OKI_ACTION_WINDOW   # 前ダッシュ・ドライブラッシュ中は、その終わりから OKI_ACTION_WINDOW F まで延ばす
    i = ready
    while i < min(len(frames) - 1, limit, k + OKI_RESULT_FRAMES):
        i += 1
        p, pp = frames[i].p[me], frames[i - 1].p[me]
        if _contact(rep, pp, p):
            break   # 何かする前に攻撃を受けた・ガードした
        if _free(rep, p):
            continue
        aid = p.get("action_id")
        st = _act_name(rep, p) or ""
        nm = str(names.get(aid, "")).upper()
        if mov is not None and aid == mov:
            limit = max(limit, i + OKI_ACTION_WINDOW)
            continue
        if _airborne(rep, p):
            return "jump", i, aid
        if nm.startswith("BAS_DASH_B"):
            return "backstep", i, aid
        if st in ("DASH", "KDASH") or _OKI_MOVE_RE.match(nm):
            mov = aid
            limit = max(limit, i + OKI_ACTION_WINDOW)
            continue
        if st == "PARRY":
            other = other or ("other", i, aid)
            mov = aid
            continue
        if st in LEARN_BUSY or st == "CATCH":
            if nm == "NGS":
                return "throw", i, aid
            if not nm.startswith("ATK_CTA"):   # インパクトは打撃
                lead = False   # 攻撃判定を出さずに別の技へ移った（奮迅脚 → 派生 など: 移動として、派生の技を見る）
                for j in range(i, min(len(frames), i + 60)):
                    q = frames[j].p[me]
                    qa = q.get("action_id")
                    if qa != aid and not (names.get(qa) and names.get(aid) and _same_move_phase(names[aid], names[qa])):
                        lead = (_act_name(rep, q) or "") in LEARN_BUSY or _act_name(rep, q) == "CATCH"
                        break   # 別の技に移った（その技の投げ判定ではない）
                    if q.get("atk_x") is not None or q.get("shot_x") is not None and frames[j - 1].p[me].get("shot_x") is None:
                        break
                    if q.get("thr_x") is not None:
                        return "cmd_throw", i, aid
                    if j > i and _got_hit(rep, frames[j - 1].p[me], q):
                        break
                if lead:
                    mov = aid
                    limit = max(limit, i + OKI_ACTION_WINDOW)
                    continue
            return "strike", i, aid
        other = other or ("other", i, aid)
    return other or ("wait", None, None)


def _oki_arrival(rep: Replay, frames: list, i: int, k: int, me: int, est: int | None) -> tuple:
    """打撃が届いたフレーム（k からの F）と、飛び道具だったか。攻撃判定が出なかったら発生 est から見積もる。"""
    opp = 1 - me
    shot0 = frames[i - 1].p[me].get("shot_x") is not None
    first_atk = first_shot = contact = None
    for j in range(i, min(len(frames), i + 60)):
        p = frames[j].p[me]
        if first_atk is None and p.get("atk_x") is not None:
            first_atk = j
            break
        if first_shot is None and p.get("shot_x") is not None and not shot0:
            first_shot = j
        if contact is None and first_shot is not None and _contact(rep, frames[j - 1].p[opp], frames[j].p[opp]):
            contact = j
            break
        if _got_hit(rep, frames[j - 1].p[me], p):
            break
    if first_atk is not None:
        return first_atk - k, False
    if contact is not None:
        return contact - k, True
    if first_shot is not None:
        return first_shot - k, True
    return ((i + est - 1 - k) if est else None), False


def _guard_posture(rep: Replay, p: dict, names: dict) -> str | None:
    st = _act_name(rep, p) or ""
    if st == "DEF":
        return "crouch" if _CROUCH_GUARD_RE.search(str(names.get(p.get("action_id"), "")).upper()) else "stand"
    if st in _CROUCH_ST:
        return "crouch"
    if st in _STAND_ST:
        return "stand"
    return None


def _observed_reversal(frames: list, j: int, side: int) -> tuple:
    """frames[j] で出した技の (ゲージを使ったか, 無敵の種類)。記録のドライブ・SA ゲージの減りと、攻撃判定が出るまでのやられ判定の有無から。
    技名から公式データが引けないときに使う。やられ判定を記録していない記録では無敵は分からない（空）。"""
    meter = False
    for t in range(max(1, j), min(len(frames), j + 3)):
        a, b = frames[t - 1].p[side], frames[t].p[side]
        if a.get("drive") is not None and b.get("drive") is not None and a["drive"] - b["drive"] >= OD_COST * 0.9:
            meter = True
        if a.get("super") is not None and b.get("super") is not None and a["super"] - b["super"] >= 9000:
            meter = True
    if not any(f.p[side].get("hurt_x") is not None for f in frames[max(0, j - 120):j + 60]):
        return meter, set()
    first = next((t for t in range(j, min(len(frames), j + 30))
                  if frames[t].p[side].get("atk_x") is not None or frames[t].p[side].get("shot_x") is not None), None)
    if first is None or first <= j:
        return meter, set()
    win = range(j, first)
    strike = all(frames[t].p[side].get("hurt_x") is None for t in win)
    throw = all(frames[t].p[side].get("thurt_x") is None for t in win)
    return meter, ({"full"} if strike and throw else {"strike"} if strike else {"throw"} if throw else set())


def _oki_opp_action(rep: Replay, frames: list, k: int, opp: int, end: int, fd_of) -> tuple:
    """相手の行動 (種類, 始めたフレーム, action_id, 無敵の種類)。何もせずにガード（または攻撃を受けた）なら guard。"""
    names = _move_names(rep, opp)
    for j in range(k, min(len(frames), end, k + OKI_OPP_WINDOW)):
        p, pp = frames[j].p[opp], frames[j - 1].p[opp]
        if (_act_name(rep, p) or "") == "PARRY" and (_act_name(rep, pp) or "") != "PARRY":
            return "parry", j, p.get("action_id"), set()   # 起き上がりにドライブパリィ（受け止めた瞬間もガード扱いにしない）
        if _contact(rep, pp, p) or (_act_name(rep, p) or "") == "HOLD":
            break
        aid = p.get("action_id")
        if j > k and aid == pp.get("action_id") and not _restarted(pp, p):
            continue
        st = _act_name(rep, p) or ""
        nm = str(names.get(aid, "")).upper()
        if _free(rep, p) or st == "DEF" or st in _OKI_STUN_ST:
            continue
        if _airborne(rep, p):
            return "jump", j, aid, set()
        if nm.startswith("BAS_DASH_B"):
            return "backstep", j, aid, set()
        if st == "PARRY" or "PARRY" in nm:
            return "parry", j, aid, set()
        if nm == "NGS":
            return ("tech" if j == k else "delay_tech"), j, aid, set()
        if st in LEARN_BUSY or st == "CATCH":
            if nm.startswith("ATK_CTA_4"):
                return "reversal", j, aid, {"full"}   # ドライブリバーサル
            if _OKI_MOVE_RE.match(nm):
                return "other", j, aid, set()
            m = fd_of(aid) if fd_of else None
            # 無敵技はパナしと同じ条件（無敵・当て身のある OD 技・SA・CA）。ゲージを使わない必殺技（昇龍拳など）は暴れ
            kinds = _invuln_kinds(m) if _is_reversal_move(m) else set()
            if not kinds and not (m and _is_meter_move(m)):
                # 技名から公式データが引けない・ゲージ技と分からない: 記録のゲージの減りとやられ判定で判定
                meter, seen = _observed_reversal(frames, j, opp)
                if meter and seen:
                    return "reversal", j, aid, seen | {"observed"}
            return ("reversal" if kinds else "mash"), j, aid, kinds
        return "other", j, aid, set()
    return "guard", None, None, set()


def _teched_at(rep: Replay, frames: list, t: int, side: int) -> int | None:
    """frames[t] で side が投げられた（HOLD）あと、投げ抜け（UKEMI）になったらそのフレーム。投げが決まったら None。"""
    for u in range(t, min(len(frames), t + 20)):
        st = _act_name(rep, frames[u].p[side]) or ""
        if st == "UKEMI":
            return u
        if st != "HOLD":
            return None
    return None


def _combo_possible(frames: list, ready: int, adv: int, me: int, options: list) -> bool:
    """相手ののけぞりが切れる前に（有利 adv F 以内の発生で）届く、ゲージを使わない打撃を持っていたか（コンボがつながる有利）。"""
    for o in options or ():
        if o.kind == "throw" or o.resource is not None or not 0 < o.startup <= adv:
            continue
        if _reaches(o, frames, ready, min(len(frames) - 1, ready + o.startup - 1), me):
            return True
    return False


def _dealt_damage(rep: Replay, frames: list, t: int, dealer: int, victim: int) -> int | None:
    """frames[t] で始まった被弾（コンボ・投げ）のダメージ。体力の減り（コンボが終わるまで）と combo_damage の大きい方。"""
    hp0 = frames[t - 1].p[victim].get("hp")
    low = hp0
    for f in frames[t:min(len(frames), t + 300)]:
        v = f.p[victim]
        if v.get("hp") is not None and low is not None:
            low = min(low, v["hp"])
        if f is not frames[t] and not _gt0(v.get("hitstun")) and (_act_name(rep, v) or "") not in ("DAMAGE", "HOLD", "SLEEP") \
                and (f.p[dealer].get("combo_count") or 0) == 0:
            break
    hp_d = (hp0 - low) if hp0 is not None and low is not None else 0
    return max(hp_d, _combo_damage(frames, t, dealer, victim) or 0) or None


def find_oki_events(rep: Replay, frames: list, me: int, fd_of=None, startup_of=None, reach: float = THROW_REACH,
                    options: list | None = None) -> list:
    """密着有利/起き攻めの場面（OkiEvent）。fd_of(相手の action_id) = 相手の技の公式データ（無敵の種類を読む）。
    startup_of(自分の action_id) = 自分の技の発生（攻撃判定が出る前に潰されたときの見積もり用）。
    options = 自分の技（PunishOption）。攻撃を当てた後（ダウンなし）で、その有利で届く技があった（コンボがつながる）場面は数えない。"""
    opp = 1 - me
    opp_names = _move_names(rep, opp)
    scenes = []
    for k in range(1, len(frames)):
        start = _oki_start(rep, frames, k, opp, me)
        if not start:
            continue
        why = {}
        ready = _oki_ready(rep, frames, k, me, why)
        if ready is None and start == "wakeup" and why.get("early") is not None:
            # 起き攻めで、相手が起きる前に技を出し終えてまだ硬直中だった（重ねが早すぎた）
            close, dist = _oki_close(frames, k, me, reach)
            scenes.append((k, start, why["early"], dist, close, True))
            continue
        if ready is None or k - ready < OKI_MIN_ADV:
            continue
        close, dist = _oki_close(frames, k, me, reach)
        if not close and start != "wakeup":
            continue   # ダウン後の起き攻め（追撃）は投げが届かない距離でも記録する
        if start == "other" and k - ready >= OKI_FASTEST and _combo_possible(frames, ready, k - ready, me, options):
            continue   # コンボがつながる有利（読み合いではない）
        scenes.append((k, start, ready, dist, close, False))
    out = []
    for n, (k, start, ready, dist, close, early) in enumerate(scenes):
        end = min(len(frames), k + OKI_RESULT_FRAMES, scenes[n + 1][0] if n + 1 < len(scenes) else len(frames))
        f = frames[k]
        ev = OkiEvent(round=f.round, stage_timer=f.stage_timer, round_timer=f.round_timer, start=start,
                      advantage=k - ready, jump_st=frames[ready].stage_timer, distance=dist, close=close)
        if early:   # ready = 早すぎた技を出したフレーム。有利は硬直が切れたフレームから（マイナス）
            q = frames[k].p[me]
            mf, af = q.get("margin_frame"), q.get("action_frame")
            if mf is not None and af is not None and mf > af and not _free(rep, q):
                ev.advantage = -(mf - af)   # 技の残りの硬直（途中で反撃されても分かる）
            else:   # 技の硬直が切れたフレームから（相手が起きる直前に切れていればプラス）
                free_at = next((t for t in range(ready + 1, min(len(frames), k + 90)) if _free(rep, frames[t].p[me])), None)
                ev.advantage = (k - free_at) if free_at is not None else None
            kind, i, aid = "early", ready, frames[ready].p[me].get("action_id")
        else:
            kind, i, aid = _oki_my_action(rep, frames, ready, k, me)
        ev.my_action, ev.my_move = kind, aid
        ev.my_delay = (i - k) if i is not None else None
        shot = False
        if kind == "strike":
            est = startup_of(aid) if startup_of and aid is not None else None
            ev.arrival, shot = _oki_arrival(rep, frames, i, k, me, est)
            if ev.arrival is not None and ev.arrival > OKI_FASTEST - 1:
                ev.my_action = "delay_strike"
        okind, j, oaid, kinds = _oki_opp_action(rep, frames, k, opp, end, fd_of)
        ev.opp_action, ev.opp_move = okind, oaid
        ev.opp_delay = (j - k) if j is not None else None
        if okind == "reversal":
            ev.opp_observed = "observed" in kinds
            ev.invuln_ok = _invuln_beats(kinds - {"observed"}, ev.my_action, shot)
        # 結果: どちらが先にダメージを受けたか
        s = min(k, i) if i is not None else k
        hit_at = look_block = None
        for t in range(max(1, s), end):
            oh = _got_hit(rep, frames[t - 1].p[opp], frames[t].p[opp])
            mh = _got_hit(rep, frames[t - 1].p[me], frames[t].p[me])
            if not oh and not mh and t >= k and _gt0(frames[t].p[opp].get("blockstun")) and not _gt0(frames[t - 1].p[opp].get("blockstun")):
                look_block = t
                break   # 攻めをガードされた: この場面の攻めはここで終わり（その後は別の場面）
            if oh and not mh and (u := _teched_at(rep, frames, t, opp)) is not None:
                # 投げを掴んだが投げ抜けされた: ダメージなし。抜けの入力は UKEMI の約 3F 前（投げボタンが見えていればそちら）
                if ev.opp_action not in ("tech", "delay_tech"):
                    d = max(0, u - 3 - k)
                    ev.opp_action, ev.opp_move, ev.opp_delay = ("tech" if d == 0 else "delay_tech"), None, d
                hit_at = t
                break
            if mh and not oh and _teched_at(rep, frames, t, me) is not None:
                hit_at = t   # 相手の投げを投げ抜けした: どちらもダメージなし
                break
            if oh:
                ev.result, ev.trade, hit_at = "success", mh, t
                ev.damage = _dealt_damage(rep, frames, t, me, opp)
                break
            if mh:
                ev.result, hit_at = "hit", t
                ev.damage = _dealt_damage(rep, frames, t, opp, me)
                ev.hit_move = frames[t].p[opp].get("action_id")
                if okind == "reversal":
                    ev.hit_reason = "reversal"
                elif ev.my_action == "early":
                    ev.hit_reason = "early"
                elif ev.my_action == "delay_strike" and okind in ("mash", "tech", "delay_tech"):
                    ev.hit_reason = "delay_mashed"
                else:
                    ev.hit_reason = "other"
                break
        # 相手の構え: 攻撃が届いた（ダメージ・ガードの）直前。無ければ相手が動けるようになってから少し後
        look = (hit_at if hit_at is not None else look_block if look_block is not None else
                (k + ev.arrival if ev.arrival is not None and 0 <= ev.arrival < end - k else min(end, len(frames)) - 1))
        for t in range(min(look, len(frames) - 1), k - 1, -1):
            pst = _guard_posture(rep, frames[t].p[opp], opp_names)
            if pst:
                ev.posture = pst
                break
        if ev.result == "success" and ev.my_action in ("strike", "delay_strike") and okind == "guard":
            for t in range(min(hit_at, len(frames) - 1), k - 1, -1):
                p = frames[t].p[opp]
                if (_act_name(rep, p) or "") == "DEF" and t < hit_at:
                    ev.overhead = _guard_posture(rep, p, opp_names) == "crouch"
                    break
        out.append(ev)
    return out


def oki_summary(events: list) -> dict:
    """自分の行動ごとの成功数・失敗したときの相手の行動、相手の行動・構えの内訳、攻め中の被弾。"""
    by_my: dict = {}
    opp: dict = {}
    posture = {"stand": 0, "crouch": 0}
    hits: dict = {}
    for e in events:
        g = by_my.setdefault(e.my_action, {"n": 0, "ok": 0, "hit": 0, "fail_opp": {}, "opp": {}})
        g["n"] += 1
        g["opp"][e.opp_action] = g["opp"].get(e.opp_action, 0) + 1
        if e.result == "success":
            g["ok"] += 1
        else:
            g["fail_opp"][e.opp_action] = g["fail_opp"].get(e.opp_action, 0) + 1
            if e.result == "hit":
                g["hit"] += 1
        opp[e.opp_action] = opp.get(e.opp_action, 0) + 1
        if e.opp_action == "guard" and e.posture in posture:
            posture[e.posture] += 1
        if e.result == "hit":
            h = hits.setdefault(e.hit_reason or "other", {"n": 0, "damage": 0})
            h["n"] += 1
            h["damage"] += e.damage or 0
    return {"count": len(events), "ok": sum(e.result == "success" for e in events), "by_my": by_my, "opp": opp,
            "posture": posture, "hits": hits, "dealt": sum(e.damage or 0 for e in events if e.result == "success")}


def load_excluded(path: str | None) -> dict:
    """キャラID(str) → 反撃に使わない技名の集合。"""
    try:
        with open(path or DEFAULT_EXCLUDED, encoding="utf-8") as f:
            raw = json.load(f)
    except (OSError, ValueError):
        return {}
    return {str(c): {str(n) for n in v} for c, v in (raw.get("chars") or {}).items() if isinstance(v, list)}


def set_excluded(path: str | None, char_id, name: str, exclude: bool) -> dict:
    path = path or DEFAULT_EXCLUDED
    ex = load_excluded(path)
    names = ex.setdefault(str(char_id), set())
    if exclude:
        names.add(name)
    else:
        names.discard(name)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"chars": {c: sorted(v) for c, v in sorted(ex.items()) if v}}, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)
    return ex


def apply_excluded(options: list, learned: list, excluded: set) -> tuple[list, list]:
    """除外した技を反撃候補から外す。実測技は、対応しそうな公式技が全部除外されていれば外す。"""
    opts = [o for o in options if o.name not in excluded]
    lout = []
    for lo in learned:
        if lo.name in excluded:
            continue
        if lo.official_names:
            keep = tuple(n for n in lo.official_names if n not in excluded)
            if not keep:
                continue
            if keep != lo.official_names:
                lo = replace(lo, official_names=keep)
        lout.append(lo)
    return opts, lout


@dataclass
class SideReport:
    side: int
    name: str
    char: str
    events: list = field(default_factory=list)
    hit_table: dict = field(default_factory=dict)
    options: list = field(default_factory=list)   # 表示用（除外した技も含む）
    learned: list = field(default_factory=list)
    char_id: object = None
    excluded: set = field(default_factory=set)
    opp_startup: int = DEFAULT_OPP_STARTUP  # 打ち返しの基準にした相手の最速技の発生
    attack_events: list = field(default_factory=list)  # 攻めの反省（自分の攻めのあと被弾した場面）
    damage_events: list = field(default_factory=list)  # 被弾（相手の攻撃を食らい始めた場面）
    reactions: list = field(default_factory=list)      # 見てから反応できた場面（ReactEvent。余裕F が足りない場面も含む）
    oki_events: list = field(default_factory=list)     # 密着有利/起き攻め（OkiEvent）


def collect_hit_table(rep: Replay, rounds: dict, side: int, move_names: dict) -> dict:
    """自分の技が当たった/ガードされたときの距離と、発生フレームの目安を集計する（距離調整用）。"""
    table: dict = {}
    opp = 1 - side
    for frames in rounds.values():
        for prev, cur in zip(frames, frames[1:]):
            o_prev, o_cur = prev.p[opp], cur.p[opp]
            started = _got_hit(rep, o_prev, o_cur) or \
                      (_gt0(o_cur.get("blockstun")) and not _gt0(o_prev.get("blockstun")))
            if not started:
                continue
            me = cur.p[side]
            if (me.get("posY") or 0) > 0.05 or (o_cur.get("posY") or 0) > 0.05:
                continue
            aid = me.get("action_id")
            if aid is None or me.get("posX") is None or o_cur.get("posX") is None:
                continue
            dist = abs(me["posX"] - o_cur["posX"])
            row = table.setdefault(aid, {"name": move_names.get(int(aid), ""), "count": 0,
                                         "max_distance": 0.0, "min_action_frame": None})
            row["count"] += 1
            row["max_distance"] = max(row["max_distance"], dist)
            af = me.get("action_frame")
            if af is not None and (row["min_action_frame"] is None or af < row["min_action_frame"]):
                row["min_action_frame"] = af
    return table


# 配布版の punish_config.json に入れてある初期値（書き換えていなければ未設定とみなす）
MY_NAME_PLACEHOLDERS = {"yourcfnname", "あなたのcfn名"}


def my_names_of(cfg: dict) -> list:
    """設定の my_names。文字列1つで書かれていても受け付け、初期値のままのものは除く。"""
    raw = cfg.get("my_names") or []
    if isinstance(raw, str):
        raw = [raw]
    if not isinstance(raw, (list, tuple)):
        return []
    return [str(n).strip() for n in raw
            if isinstance(n, (str, int)) and str(n).strip() and str(n).strip().lower() not in MY_NAME_PLACEHOLDERS]


def analyze(path: str, cfg: dict, moves_dir: str | None = None, framedata: dict | None = None,
            learned: LearnedDB | None = None, excluded: dict | None = None) -> dict:
    """learned を渡すとその DB に今回の試合の技を追加して使う（渡さなければ今回の試合だけで実測）。"""
    if framedata is None:
        framedata = load_framedata(cfg.get("framedata") or DEFAULT_FRAMEDATA)
    register_en_names(framedata)
    rep = load_replay(path)
    if excluded is None:
        excluded = load_excluded(cfg.get("excluded_moves_file"))
    db = learned if learned is not None else LearnedDB(None)
    if db.is_before_patch(rep):
        db = db.scratch()   # キャラクター調整より前の記録: この試合の実測は、これからの実測に混ぜない
    db.add_replay(rep)
    has_boxes = any(f.p[s].get("hurt_x") is not None for f in rep.frames[:: max(1, len(rep.frames) // 200)] for s in (0, 1))
    rounds = split_rounds(rep)
    char_names = load_char_names(moves_dir)
    my_names = {n.lower() for n in my_names_of(cfg)}
    sides = [s for s in (0, 1) if rep.name(s).lower() in my_names] or [0, 1]

    all_frames = [f for lst in rounds.values() for f in lst]
    gap = max((frame_gap_ratio(lst) for lst in rounds.values()), default=0.0)

    reports = []
    for side in sides:
        cid = rep.char_id(side)
        cname = char_names.get(int(cid)) if cid is not None and int(cid) in char_names else (f"char_{cid}" if cid is not None else "?")
        opp_moves = load_move_names(moves_dir, rep.char_id(1 - side))
        my_moves = load_move_names(moves_dir, cid)
        my_namer = db.namer(cid, framedata)
        opp_namer = db.namer(rep.char_id(1 - side), framedata)

        def opp_name(aid):
            if aid is None:
                return None
            return move_label(opp_namer.label(aid) or opp_moves.get(int(aid)))
        options = options_for(cfg, cname, cid, framedata)
        lopts = learned_options(db, cid, cfg, framedata, my_moves, my_namer) if has_boxes else []
        fd = framedata.get(str(cid)) if cid is not None else None
        sr = SideReport(side=side, name=rep.name(side), char=(L(f"{fd['name']} / {fd['en']}", fd['en']) if fd else cname))
        sr.options = options
        sr.learned = lopts
        sr.char_id = cid
        sr.excluded = set(excluded.get(str(cid), ())) if cid is not None else set()
        use_opts, use_learned = apply_excluded(options, lopts, sr.excluded)
        options = use_opts + use_learned
        opp_startup = opponent_fastest_startup(cfg, framedata, rep.char_id(1 - side))
        sr.opp_startup = opp_startup
        opp_cid = rep.char_id(1 - side)
        opp_cname = char_names.get(int(opp_cid)) if opp_cid is not None and int(opp_cid) in char_names else None
        opp_opts = opponent_buttons(
            options_for(cfg, opp_cname, opp_cid, framedata),
            learned_options(db, opp_cid, cfg, framedata, opp_moves, opp_namer) if has_boxes else [], opp_startup)
        my_startups = db.startups(cid) if cid is not None else {}
        max_delay = _mash_max_delay(cfg)
        link_max = int(cfg.get("link_gap_max_frames", LINK_GAP_MAX))

        def my_name(aid):
            if aid is None:
                return None
            return move_label(my_namer.label(aid) or my_moves.get(int(aid)))
        tiers = reaction_tiers(cfg, is_live_capture(rep.info))
        di_reach = impact_reach(db, cid, cfg)
        opp_learned_startups = db.startups(opp_cid) if opp_cid is not None else {}
        fd_opp_moves = {m["name"]: m for m in (framedata.get(str(opp_cid)) or {}).get("moves", [])} if opp_cid is not None else {}

        fd_my_moves = {m["name"]: m for m in (framedata.get(str(cid)) or {}).get("moves", [])} if cid is not None else {}
        my_internal = _move_names(rep, side)

        inv_family = _invuln_families(my_internal, my_namer, fd_my_moves)

        def reversal_of(aids):   # 自分の技（同じ技の続きを含む）のうち、無敵・当て身のある OD 技・SA・ドライブリバーサルの名前
            for aid in aids:
                if aid is None:
                    continue
                if re.match(r"^ATK_CTA_4", str(my_internal.get(int(aid), "")).upper()):
                    return L("ドライブリバーサル", "Drive Reversal")   # 公式の表には無いが完全無敵
                m = fd_my_moves.get(my_namer.official(aid) or "")
                if _is_reversal_move(m):
                    return move_label(m["name"])
            for aid in aids:   # 技名を特定できなかった: 同じ系統の技（内部名の先頭が同じ）がどれも無敵なら、その技として扱う
                fam = inv_family.get(_move_family(my_internal.get(int(aid), ""))) if aid is not None else None
                if fam:
                    return move_label(fam)
            return None

        def fd_of(aid):   # 相手の技の公式フレームデータ（技名が分からなければ None）
            off = opp_namer.official(aid) if aid is not None else None
            return fd_opp_moves.get(off) if off else None

        def my_startup_of(aid):   # 自分の技の発生（実測 → 公式）
            if aid is None:
                return None
            if int(aid) in my_startups:
                return my_startups[int(aid)]
            m = fd_my_moves.get(my_namer.official(aid) or "")
            return m.get("startup") if m else None
        throw_reach = throw_reach_of(rep, side)

        def opp_startup_of(aid):
            if aid is None:
                return None
            if int(aid) in opp_learned_startups:
                return opp_learned_startups[int(aid)]
            m = fd_opp_moves.get(opp_namer.official(aid) or "")
            return m.get("startup") if m else None
        for rno, frames in sorted(rounds.items()):
            for ev in find_block_events(rep, frames, side, cfg):
                judge(ev, options)
                judge_gap(ev, options)
                judge_turn(ev, options, opp_startup)
                judge_mash(ev, opp_opts, opp_startup, my_startups, max_delay)
                ev.attacker_move_name = opp_name(ev.attacker_action)
                ev.next_move_name = opp_name(ev.next_action)
                ev.via_move_names = [opp_name(a) or f"#{a}" for a in ev.via_actions]
                ev.turn_opp_move_name = opp_name(ev.turn_opp_action)
                ev.blocked_move_name = opp_name(ev.blocked_action)
                ev.turn_press_name = my_name(ev.turn_press_action)
                sr.events.append(ev)
            # 攻めの反省: 相手をガードした側として見て、自分（攻めていた側）が被弾した場面を拾う
            for ev in find_block_events(rep, frames, 1 - side, cfg):
                review_attack(ev, max_delay, link_max)
                if not ev.atk_outcome:
                    continue
                ev.attacker_move_name = my_name(ev.attacker_action)
                ev.blocked_move_name = my_name(ev.blocked_action)
                ev.next_move_name = my_name(ev.next_action)
                ev.via_move_names = [my_name(a) or f"#{a}" for a in ev.via_actions]
                ev.atk_press_name = my_name(ev.atk_press_action)
                ev.punisher_move_name = opp_name(ev.punisher_action)
                ev.turn_press_name = opp_name(ev.turn_press_action)
                sr.attack_events.append(ev)
            for d in find_damage_events(rep, frames, side, reversal_of, my_name):
                d.attacker_move_name = opp_name(d.attacker_action)
                d.my_move_name = my_name(d.my_action)
                sr.damage_events.append(d)
            for o in find_oki_events(rep, frames, side, fd_of, my_startup_of, throw_reach, options):
                o.my_move_name = my_name(o.my_move)
                o.opp_move_name = opp_name(o.opp_move)
                o.hit_move_name = opp_name(o.hit_move)
                sr.oki_events.append(o)
            reacts = find_strike_reactions(rep, frames, side, options, tiers, opp_startup_of) + \
                find_impact_reactions(rep, frames, side, di_reach, tiers, fd_of)
            for r in reacts:
                r.opp_move_name = opp_name(r.opp_action)
                r.note = react_note(r)
            sr.reactions.extend(sorted(reacts, key=lambda r: r.stage_timer))
        pairs = find_reads(sr.events, _move_names(rep, 1 - side), fd_of, options, db.read_conts(opp_cid), opp_name)
        db.add_reads(f"{os.path.basename(rep.path)}:{side}", opp_cid, pairs)
        # 普通に確反がある場面（ガードした必殺技に確反の見逃し・成功・要確認がある）は、インパクトの場面としては出さない
        punish_at = [(e.round, e.stage_timer) for e in sr.events if e.outcome in ("missed", "punished", "unverified")]
        sr.reactions = [r for r in sr.reactions if r.kind != "impact" or not any(
            rr == r.round and r.stage_timer <= st <= (r.contact_st or r.stage_timer) for rr, st in punish_at)]
        add_impact_notes(sr.reactions)
        by_contact ={(r.round, r.contact_st): r for r in sr.reactions if r.kind == "strike" and r.contact_st is not None}
        for e in sr.events:
            if e.gap_contact_st is not None:
                e.gap_react = by_contact.get((e.round, e.gap_contact_st))
        link_damage_events(sr.damage_events, sr.events, sr.attack_events)
        sr.hit_table = collect_hit_table(rep, rounds, side, {**my_moves, **{a: move_label(my_namer.label(a)) for a in my_namer.internal}})
        reports.append(sr)
    return {
        "replay": rep,
        "sides": reports,
        "frame_count": len(all_frames),
        "gap_ratio": gap,
        "act_st_known": bool(rep.act_st_names),
        "has_boxes": has_boxes,
        "turn_min_advantage": _turn_min_advantage(cfg),
        "names_unknown": bool(rep.info.get("names_dropped")) and bool(my_names),
        "round_meta": round_meta(rounds),
        "reaction_tiers": reaction_tiers(cfg, is_live_capture(rep.info)),
    }


# ---------------------------------------------------------------------------
# HTML 出力
# ---------------------------------------------------------------------------

OUTCOME_EN = {
    "missed": "Missed",
    "punished": "Punished",
    "not_punishable": "Not punishable",
    "pressure": "Pressure",
    "unknown": "Unknown",
    "unverified": "Needs check",
}
OUTCOME_JA = {
    "missed": "見逃し",
    "punished": "反撃成功",
    "not_punishable": "確反なし",
    "pressure": "連携",
    "unknown": "判定不能",
    "unverified": "要確認",
}

CSS = """
body{font-family:'Segoe UI','Yu Gothic UI','Meiryo',sans-serif;background:#15171c;color:#e6e6e6;margin:24px;}
h1{font-size:20px;margin:0 0 4px} h2{font-size:17px;margin:28px 0 8px;border-bottom:1px solid #333;padding-bottom:4px}
.meta{color:#999;font-size:13px}
.cards{display:flex;flex-wrap:wrap;gap:12px;margin:12px 0}
.card{background:#1f232b;border-radius:8px;padding:10px 16px;min-width:110px}
.card b{display:block;font-size:26px}
.missed b{color:#ff6b6b} .punished b{color:#5ad17a}
table{border-collapse:collapse;width:100%;font-size:13px;margin-top:6px}
th,td{padding:5px 8px;border-bottom:1px solid #2a2e37;text-align:left}
th{color:#aaa;font-weight:normal}
tr.missed td{background:#3a1f22} tr.punished td{background:#1d3324} tr.unverified td{background:#33301d}
tr.interruptible td,tr.crushed td{background:#2a2140} tr.interrupted td{background:#1d3324} tr.trap_crushed td{background:#22262e}
.interruptible b{color:#b48cff} h3{font-size:15px;margin:18px 0 4px;color:#cbd}
.unverified b{color:#e0c060}
tr.t_missed td,tr.t_lost td{background:#1b2a3f} tr.t_taken td{background:#1d3324} tr.t_unverified td{background:#33301d}
tr.t_whiff td{background:#22262e} .turn b{color:#6cb6ff}
tr.m_crushed td{background:#3a2a1d} tr.m_lucky td{background:#33301d} .mash b{color:#ffa94d}
tr.a_punished td{background:#3a1f22} tr.a_interrupted td,tr.a_slow_followup td{background:#2a2140} tr.a_minus_press td{background:#3a2a1d}
.attack b{color:#ff8f8f}
tr.ok_s td{background:#1d3324} tr.ok_h td{background:#3a1f22} .ok b{color:#7ee2a0}
.twocol{display:grid;grid-template-columns:repeat(auto-fit,minmax(320px,1fr));gap:12px} td.num{font-variant-numeric:tabular-nums;text-align:right;white-space:nowrap}
tr.x_missed td{background:#3a2420} tr.x_taken td,tr.x_handled td{background:#1d3324} h4{font-size:14px;margin:12px 0 4px;color:#aab}
tr.r_won td{background:#1d3324} tr.r_lost td{background:#3a1f22} tr.r_even td{background:#22262e} .read b{color:#b3a6f5}
td:first-child,th{white-space:nowrap} .nw{white-space:nowrap}
.adv{font-weight:bold} .warn{background:#4a3b12;padding:8px 12px;border-radius:6px;margin:8px 0}
details{margin-top:10px} summary{cursor:pointer;color:#9ab}
button.jump{background:#2b4a6b;color:#fff;border:0;border-radius:4px;padding:2px 8px;cursor:pointer}
button.jump:hover{background:#3a6491}
#toast{position:fixed;left:50%;bottom:20px;transform:translateX(-50%);background:#262b35;border:1px solid #445;
  padding:10px 18px;border-radius:8px;display:none;font-size:14px;max-width:80%}
#toast.error{border-color:#a44} #toast.done{border-color:#4a6}
tr.off td{opacity:.45} input.use{cursor:pointer;transform:scale(1.2)}
a.back{display:inline-block;margin-bottom:10px;color:#9cf;text-decoration:none;background:#1f232b;padding:4px 12px;border-radius:6px}
a.back:hover{background:#2b3240}
"""

# レポートの ▶ ボタン: watch のサーバー経由で、ゲーム側スクリプトに「この場面へ飛べ」と伝える
JUMP_JS = """
<div id=toast></div>
<script>
(function(){
  const M = __MSG__;
  const toast = document.getElementById('toast');
  let timer = null;
  function show(msg, cls){ toast.textContent = msg; toast.className = cls || ''; toast.style.display = 'block'; }
  async function poll(id, until){
    try {
      const r = await fetch('/api/jump_status?id=' + encodeURIComponent(id), {cache:'no-store'});
      const s = await r.json();
      if (s && s.id === id && s.state !== 'pending'){
        show(s.message || s.state, s.state);
        if (s.state !== 'running') { timer = setTimeout(() => toast.style.display = 'none', 6000); return; }
      }
    } catch (e) {}
    if (Date.now() > until) { show(M.noreply, 'error'); return; }
    timer = setTimeout(() => poll(id, until), 400);
  }
  if (location.protocol === 'file:') { const a = document.querySelector('a.back'); if (a) a.style.display = 'none'; }
  // 反撃候補の「使う」チェック: 保存して、このレポートを解析し直す
  const KEEP = 'sf6punish_open_opts';
  if (sessionStorage.getItem(KEEP)) {
    sessionStorage.removeItem(KEEP);
    document.querySelectorAll('details.opts').forEach(d => d.open = true);
  }
  document.addEventListener('change', async ev => {
    const c = ev.target.closest('input.use');
    if (!c) return;
    clearTimeout(timer);
    if (location.protocol === 'file:') { c.checked = !c.checked; show(M.exfile, 'error'); return; }
    show(M.saving);
    try {
      const r = await fetch('/api/exclude', {method:'POST', headers:{'Content-Type':'application/json'},
        body: JSON.stringify({char: c.dataset.char, name: c.dataset.name, exclude: !c.checked,
                              report: decodeURIComponent(location.pathname.split('/').pop())})});
      const s = await r.json();
      if (!s.ok) { c.checked = !c.checked; show(s.message || M.savefail, 'error'); return; }
      if (s.reanalyzed) { show(s.message, 'done'); sessionStorage.setItem(KEEP, '1'); setTimeout(() => location.reload(), 500); }
      else { show(s.message, 'done'); c.closest('tr').classList.toggle('off', !c.checked); }
    } catch (e) { c.checked = !c.checked; show(M.savefail2, 'error'); }
  });
  document.addEventListener('click', async ev => {
    const b = ev.target.closest('button.jump');
    if (!b) return;
    clearTimeout(timer);
    if (location.protocol === 'file:') { show(M.jumpfile, 'error'); return; }
    show(M.sending);
    try {
      const r = await fetch('/api/jump', {method:'POST', headers:{'Content-Type':'application/json'},
        body: JSON.stringify({round: +b.dataset.r, st: +b.dataset.st, replay_id: document.body.dataset.replay || '',
                              chars: document.body.dataset.chars || ''})});
      const s = await r.json();
      if (!s.ok) { show(s.message || M.sendfail, 'error'); return; }
      show(M.waiting);
      poll(s.id, Date.now() + 30000);
    } catch (e) { show(M.sendfail2, 'error'); }
  });
})();
</script>
"""

JS_MSG = {
    "noreply": ("ゲームから応答がありません。SF6でリプレイを再生中か、REFrameworkのスクリプトが動いているか確認してください",
                "No response from the game. Check that a replay is playing in SF6 and the REFramework script is running."),
    "exfile": ("除外の設定は「python sf6_punish.py watch」で開いたレポートでだけ使えます",
               "Excluding moves only works in reports opened through the watcher (start_watch.bat)."),
    "saving": ("保存しています…", "Saving…"),
    "savefail": ("保存に失敗しました", "Could not save."),
    "savefail2": ("保存に失敗しました（watch が終了していませんか？）", "Could not save (is the watcher still running?)."),
    "jumpfile": ("場面ジャンプは「python sf6_punish.py watch」で開いたレポートでだけ使えます",
                 "Jumping only works in reports opened through the watcher (start_watch.bat)."),
    "sending": ("ゲームに送信中…", "Sending to the game…"),
    "sendfail": ("送信に失敗しました", "Could not send."),
    "waiting": ("ゲームの応答を待っています…", "Waiting for the game…"),
    "sendfail2": ("送信に失敗しました（watch が終了していませんか？）", "Could not send (is the watcher still running?)."),
}


# 新しいレポートができたことを、ブラウザで開いているページに知らせる（ゲームからフォーカスを奪わないため）。
# ページは /api/latest を数秒ごとに見て、増えていたら: 一覧なら読み込み直し、レポートなら
# ブラウザを操作していないとき（ゲームをしている間）はそのまま新しいレポートへ移動、
# ブラウザを操作している最中は読んでいるページを変えないよう右上に知らせを出す。
_LATEST = {"seq": 0, "report": "", "boot": str(time.time_ns())}


def note_new_report(name: str) -> None:
    _LATEST.update(seq=_LATEST["seq"] + 1, report=name)


NEWREPORT_JS = """
<div id=newrep style='display:none;position:fixed;top:10px;right:10px;z-index:60;background:#1f3b2a;border:1px solid #4a6;
  padding:8px 14px;border-radius:8px;font-size:14px'></div>
<script>
(function(){
  if (!/^https?:$/.test(location.protocol)) return;
  const M = __NMSG__, ON_INDEX = __NINDEX__;
  let seen = null, boot = null;
  async function tick(){
    try {
      const s = await (await fetch('/api/latest', {cache:'no-store'})).json();
      if (boot !== s.boot) { seen = boot === null ? s.seq : 0; boot = s.boot; }  // watch を起動し直したら数え直し
      if (s.seq > seen && s.report) {
        seen = s.seq;
        const url = '/reports/' + encodeURIComponent(s.report);
        if (ON_INDEX) { location.reload(); return; }
        if (document.hidden || !document.hasFocus()) { location.href = url; return; }
        const box = document.getElementById('newrep'), a = document.createElement('a');
        a.href = url; a.textContent = M.open; a.style.color = '#9cf';
        box.replaceChildren(M.new + ' ', a); box.style.display = 'block';
      }
    } catch (e) {}
    setTimeout(tick, 2000);
  }
  tick();
})();
</script>
"""


def _newreport_js(on_index: bool) -> str:
    msg = {"new": L("新しいレポートがあります", "New report is ready"), "open": L("開く", "Open")}
    return (NEWREPORT_JS.replace("__NMSG__", json.dumps(msg, ensure_ascii=False).replace("</", "<\\/"))
            .replace("__NINDEX__", "true" if on_index else "false"))


def opens_browser_after(info: dict, cfg: dict) -> bool:
    """解析が終わったときにブラウザを前に出してよいか。対戦しながら記録したもの（Live 版のオンライン対戦・オフライン対戦）は、
    ゲームの画面からフォーカスを奪わないように開かない（開いているページが自動で新しいレポートに切り替わる）。"""
    if info.get("source") in ("online", "offline"):
        return bool(cfg.get("open_browser_after_match", False))
    return True


def _jump_js() -> str:
    msg = {k: L(ja, en) for k, (ja, en) in JS_MSG.items()}
    return JUMP_JS.replace("__MSG__", json.dumps(msg, ensure_ascii=False).replace("</", "<\\/"))


_LIVE_REPORT = False  # 描画中のレポートがオンライン対戦中の記録（▶ はその試合のリプレイを開いてから）


def _jump_cell(ev, st: int | None = None) -> str:
    """▶ と 🎬。st を渡すとその stage_timer の場面（渡さなければ ev のガード開始）。"""
    title = L("対戦履歴でこの試合のリプレイを開いてから押してください", "Open this match's replay from the Battle Log first") if _LIVE_REPORT else _jump_title()
    st = ev.stage_timer if st is None else st
    return f"<td class=nw><button class=jump title='{title}' data-r={ev.round} data-st={st}>▶</button>{_video_button(ev, st)}</td>"


def attack_st(ev) -> int:
    """攻めの反省の場面: 最後にガードさせた自分の技（連続ガードの最初ではなく、被弾の直前）。"""
    return ev.last_block_st if ev.last_block_st is not None else ev.stage_timer


def is_live_capture(info: dict) -> bool:
    """オンライン対戦中に記録したデータ（Live 版）。"""
    return info.get("source") == "online"


def _jump_title() -> str:
    return L("SF6のリプレイをこの場面へ移動", "Jump the SF6 replay to this moment")


def _fmt_move(ev) -> str:
    name = getattr(ev, "attacker_move_name", None)
    if name:
        return f"{html.escape(name)} <span class=meta>#{ev.attacker_action}</span>"
    return f"#{ev.attacker_action}" if ev.attacker_action is not None else "-"


def _fmt_adv(ev) -> str:
    if ev.advantage is None:
        return "-"
    s = L(f"相手 {-ev.advantage:+d}F", f"Opp {-ev.advantage:+d}F")
    if ev.advantage_source == "estimated":
        s += L("<span class=meta>（推定）</span>", " <span class=meta>(est.)</span>")
    return s


def _fmt_damage(ev) -> str:
    return L(f"{ev.punish_damage or '?'}ダメージ", f"{ev.punish_damage or '?'} damage") + \
        (L("（パニッシュカウンター）", " (Punish Counter)") if ev.punish_counter else "")


def _event_rows(events, show_note=True) -> str:
    rows = []
    for ev in events:
        timer = ev.round_timer if ev.round_timer is not None else "-"
        dmg = _fmt_damage(ev) if ev.outcome == "punished" else ""
        rows.append(
            f"<tr class={ev.outcome}>{_jump_cell(ev)}"
            f"<td>R{ev.round + 1}</td><td>{timer}</td>"
            f"<td>{_fmt_move(ev)}</td><td class=adv>{_fmt_adv(ev)}</td>"
            f"<td>{'-' if ev.distance is None else f'{ev.distance:.2f}'}</td>"
            f"<td>{(OUTCOME_JA if LANG == 'ja' else OUTCOME_EN).get(ev.outcome, ev.outcome)}</td>"
            f"<td title='{html.escape(L('最速: ', 'Fastest: ') + (ev.fastest_option or '-') + L(f' ／ 候補 {ev.option_count} 技', f' / {ev.option_count} options'), quote=True)}'>{html.escape(ev.best_option or '-')}</td>"
            f"<td>{html.escape(ev.defender_did or '-')}</td>"
            f"<td>{html.escape(dmg or (ev.note if show_note else ''))}{L(' 〔バーンアウト中〕', ' [Burnout]') if ev.defender_burnout else ''}</td></tr>"
        )
    head = L("<tr><th></th><th>R</th><th>タイマー</th><th>相手の技</th><th>フレーム</th><th>距離</th>"
             "<th>結果</th><th>入れられた技</th><th>あなたの行動</th><th>備考</th></tr>",
             "<tr><th></th><th>R</th><th>Timer</th><th>Opponent's move</th><th>Frames</th><th>Distance</th>"
             "<th>Result</th><th>Punish you had</th><th>What you did</th><th>Notes</th></tr>")
    return f"<table>{head}{''.join(rows)}</table>"


def _fmt_reach(o) -> str:
    """発生した瞬間のリーチ（前進して伸びる技は → 最大 も付ける）。"""
    prof = o.reach_profile
    if not prof:
        return f"{o.max_distance:.2f}"
    if o.max_distance - prof[0] >= 0.05:
        return f"{prof[0]:.2f} → {L('最大', 'max')} {o.max_distance:.2f}"
    return f"{prof[0]:.2f}"


def _jump_replay_id(info: dict) -> str:
    rid = str(info.get("replay_id") or "")
    return "" if rid in ("nil", "noid") else rid


RESOURCE_JA = {None: "", "OD": "ドライブ2本", "DI": "ドライブ1本", "SA1": "SA1本", "SA2": "SA2本", "SA3": "SA3本",
               "CA": "SA3本＋体力25%以下", "SA": "SA"}
RESOURCE_EN = {None: "", "OD": "2 Drive bars", "DI": "1 Drive bar", "SA1": "1 SA bar", "SA2": "2 SA bars", "SA3": "3 SA bars",
               "CA": "3 SA bars + HP ≤ 25%", "SA": "SA"}


def _res(r) -> str:
    return (RESOURCE_JA if LANG == "ja" else RESOURCE_EN).get(r, r or "")


def _options_table(sr) -> str:
    """反撃候補（公式フレームデータ）と実測した技を1つの表に。実測済みの技は実測リーチ、未実測は「未実測」。"""
    exact = {}       # 公式の技名 → 実測した技（対応が1つに決まるもの）
    shared = {}      # 公式の技名 → 同じ発生の実測技（技名が分からず、どれが本当にこの技か特定できない）
    for lo in sr.learned:
        for n in lo.official_names:
            if len(lo.official_names) == 1:
                exact.setdefault(n, lo)
            else:
                shared.setdefault(n, []).append(lo)
    rows, used = [], set()
    cid = html.escape(str(sr.char_id if sr.char_id is not None else ""), quote=True)

    def use_cell(name):
        on = name not in sr.excluded
        return (f"<td><input type=checkbox class=use data-char='{cid}' data-name='{html.escape(name, quote=True)}'"
                f"{' checked' if on else ''} title='{L('反撃候補に使う', 'Use as a punish option')}'></td>"), ("" if on else " class=off")

    for o in sorted(sr.options, key=lambda o: (o.startup, o.name)):
        lo = exact.get(o.name)
        if lo:
            used.add(id(lo))
            reach, n = _fmt_reach(lo), L(f"{lo.samples}回", f"{lo.samples}×")
        elif o.name in shared:
            for lo in shared[o.name]:
                used.add(id(lo))
            rs = [(lo.reach_profile or (lo.max_distance,))[0] for lo in shared[o.name]]
            rng = f"{min(rs):.2f}" if max(rs) - min(rs) < 0.01 else f"{min(rs):.2f}〜{max(rs):.2f}"
            reach, n = L(f"<span class=meta>未特定（発生{o.startup}Fの技: {rng}）</span>",
                         f"<span class=meta>Unidentified ({o.startup}F moves: {rng})</span>"), ""
        else:
            reach, n = L("<span class=meta>未実測</span>", "<span class=meta>Not measured</span>"), ""
        cell, cls = use_cell(o.name)
        rows.append(f"<tr{cls}>{cell}<td>{o.startup}F</td><td>{html.escape(move_label(o.name))}</td><td class=nw>{L('投げ', 'Throw') if o.category == 'T' else L('打撃', 'Strike')}</td>"
                    f"<td class=nw>{_res(o.resource)}</td><td>{reach}</td><td class=nw>{n}</td></tr>")
    for lo in sorted(sr.learned, key=lambda o: (o.startup, o.name)):
        if id(lo) in used or lo.name in exact or lo.name in {o.name for o in sr.options} or lo.official_names:
            continue
        cell, cls = use_cell(lo.name)
        rows.append(f"<tr{cls}>{cell}<td>{lo.startup}F</td><td>{html.escape(move_label(lo.name))} <span class=meta>{L('（公式の反撃候補外）', '(not in official candidates)')}</span></td>"
                    f"<td>{L('投げ', 'Throw') if lo.kind == 'throw' else L('打撃', 'Strike')}</td><td>{_res(lo.resource)}</td>"
                    f"<td>{_fmt_reach(lo)}</td><td>{L(f'{lo.samples}回', f'{lo.samples}×')}</td></tr>")
    measured = sum(1 for o in sr.options if o.name in exact)
    n_off = sum(1 for o in sr.options if o.name in sr.excluded)
    if LANG != "ja":
        off_txt = f", {n_off} excluded" if n_off else ""
        return (f"<details class=opts><summary>Punish options ({len(sr.options)} moves, reach measured for {measured}{off_txt})</summary>"
                "<p class=meta>Untick \"Use\" to remove a move from punish candidates; it is then not used for missed / needs-check / "
                "interrupt / turn-taking judgements either (applies to all reports for this character).</p>"
                "<table><tr><th>Use</th><th>Startup</th><th>Move</th><th>Type</th><th>Meter</th><th>Measured reach</th><th>Samples</th></tr>"
                f"{''.join(rows)}</table><p class=meta>Startup = official frame data. Measured reach = distance from where the move was "
                "performed to the front of its hitbox on the first active frame (moves that travel forward also show the max). It is compared "
                "with the distance to the opponent's hurtbox (the report's Distance column is center-to-center, about 0.4 larger). "
                "Unidentified = a move with that startup was measured but its name is unknown, so it can't be matched to this move. "
                "To measure a move, perform it in Training Mode and press \"Save now\" in the REFramework menu.</p></details>")
    off_txt = f"・除外 {n_off}技" if n_off else ""
    return (f"<details class=opts><summary>反撃候補の技（{len(sr.options)}技・うちリーチ実測済み {measured}技{off_txt}）</summary>"
            "<p class=meta>「使う」のチェックを外した技は反撃候補から外れ、見逃し・要確認・割り込み・打ち返しの判定にも使いません（このキャラの全レポートに反映）。</p>"
            "<table><tr><th>使う</th><th>発生</th><th>技</th><th>種類</th><th>ゲージ</th><th>実測リーチ</th><th>実測回数</th></tr>"
            f"{''.join(rows)}</table><p class=meta>発生 = 公式フレームデータ。実測リーチ = 技を出した位置から、発生した瞬間の攻撃判定の先端まで"
            "（前進して伸びる技は最大値も表示）。判定は相手のやられ判定までの距離と比べます（レポートの「距離」列は両者の中心間なので、"
            "相手のやられ判定の幅 約0.4 だけ大きくなります）。未特定 = 同じ発生の技を実測したが、技名が分からずどれがこの技か決められないもの"
            "（記録スクリプトが技名を保存するようになったので、次の対戦から順に特定されます）。未実測の技は、トレーニングモードで出して REFramework メニューの"
            "「今すぐ保存」を押すと実測できます。</p></details>")


def _gap_rows(events) -> str:
    rows = []
    for ev in events:
        timer = ev.round_timer if ev.round_timer is not None else "-"
        nxt = f"{html.escape(ev.next_move_name)} <span class=meta>#{ev.next_action}</span>" if ev.next_move_name else \
            (f"#{ev.next_action}" if ev.next_action is not None else "-")
        nxt = "".join(f"{html.escape(v)} → " for v in ev.via_move_names) + nxt
        rows.append(
            f"<tr class={ev.gap_outcome}>{_jump_cell(ev)}"
            f"<td>R{ev.round + 1}</td><td>{timer}</td>"
            f"<td>{_fmt_move(ev)} → {nxt}{L(' <span class=meta>（出し直し）</span>', ' <span class=meta>(re-press)</span>') if ev.gap_link else ''}</td><td class=adv>{'-' if ev.gap_frames is None else f'{ev.gap_frames}F'}</td>"
            f"<td>{'-' if ev.distance is None else f'{ev.distance:.2f}'}</td>"
            f"<td>{(GAP_JA if LANG == 'ja' else GAP_EN).get(ev.gap_outcome, ev.gap_outcome or '-')}</td>"
            f"<td>{html.escape(ev.best_option or '-')}</td>"
            f"<td>{html.escape(ev.defender_did or '-')}{L('（被弾）', ' (hit)') if ev.gap_hit else ''}</td>"
            f"<td>{html.escape(_fmt_damage(ev) if ev.gap_outcome == 'interrupted' else (ev.note or ''))}{_read_hint(ev)}{_react_hint(ev)}</td></tr>"
        )
    head = L("<tr><th></th><th>R</th><th>タイマー</th><th>相手の連携</th><th>隙間</th><th>距離</th>"
             "<th>結果</th><th>割り込めた技</th><th>あなたの行動</th><th>備考</th></tr>",
             "<tr><th></th><th>R</th><th>Timer</th><th>Opponent's string</th><th>Gap</th><th>Distance</th>"
             "<th>Result</th><th>Interrupt you had</th><th>What you did</th><th>Notes</th></tr>")
    return f"<table>{head}{''.join(rows)}</table>"


def _read_hint(ev) -> str:
    """連携の隙間・打ち返しの表の備考に足す、読み合いのひとこと。"""
    if not ev.read_kind or ev.read_kind == "delay":
        return ""
    ys = L("・", ", ").join(ev.read_to_names)
    if READ_ROLE.get(ev.read_outcome) == "stopped":
        t = L(f"読み合い: {ys} に続けられると打ち返しは潰される", f"A read: {ys} would catch your button")
    elif ev.read_reward and (ev.read_cont_adv or 0) > 0:
        t = L(f"読み合い: 相手が止めていたら打ち返し（あなた {ev.read_stop_adv:+d}F）。ガードすれば {ys} に確反（{ev.read_reward}）",
              f"A read: had they stopped you were {ev.read_stop_adv:+d}F; blocking {ys} gives a punish ({ev.read_reward})")
    else:
        t = L(f"読み合い: 相手が止めていたら打ち返し（あなた {ev.read_stop_adv:+d}F）", f"A read: had they stopped you were {ev.read_stop_adv:+d}F")
    return f" <span class=meta>（{html.escape(t)}）</span>" if LANG == "ja" else f" <span class=meta>({html.escape(t)})</span>"


def _turn_rows(events) -> str:
    rows = []
    for ev in events:
        timer = ev.round_timer if ev.round_timer is not None else "-"
        if ev.turn_press_delay is not None:
            mine = ev.turn_press_name or (f"#{ev.turn_press_action}" if ev.turn_press_action is not None else L("技", "Attack"))
            did = html.escape(mine) + L(f"（{ev.turn_press_delay}F後）", f" ({ev.turn_press_delay}F after)")
        else:
            did = html.escape(ev.turn_did or "-")
        opp = "-"
        if ev.turn_result in ("got_hit", "trade", "blocked") and (ev.turn_opp_move_name or ev.turn_opp_action is not None):
            name = html.escape(ev.turn_opp_move_name) if ev.turn_opp_move_name else f"#{ev.turn_opp_action}"
            opp = name + (L("（ガード）", " (blocked)") if ev.turn_result == "blocked" else L("（被弾）", " (hit you)"))
        tip = L(f"発生 {ev.turn_window}F 以下で届く技なら、相手の最速技（{ev.turn_opp_startup}F）より先に当たる ／ 候補 {ev.turn_option_count} 技",
                f"A move with startup ≤ {ev.turn_window}F that reaches beats the opponent's fastest move ({ev.turn_opp_startup}F) / {ev.turn_option_count} options")
        rows.append(
            f"<tr class=t_{ev.turn_outcome}>{_jump_cell(ev)}"
            f"<td>R{ev.round + 1}</td><td>{timer}</td>"
            f"<td>{_fmt_move(ev)}{L(' <span class=meta>（出し直し）</span>', ' <span class=meta>(re-press)</span>') if ev.gap_link else ''}</td>"
            f"<td class=adv>{_fmt_adv(ev)}</td>"
            f"<td>{'-' if ev.distance is None else f'{ev.distance:.2f}'}</td>"
            f"<td>{(TURN_JA if LANG == 'ja' else TURN_EN).get(ev.turn_outcome, ev.turn_outcome)}</td>"
            f"<td title='{html.escape(tip, quote=True)}'>{html.escape(ev.turn_best or '-')}</td>"
            f"<td>{did}</td><td>{opp}</td><td>{html.escape(ev.turn_note or '')}{_read_hint(ev)}</td></tr>"
        )
    head = L("<tr><th></th><th>R</th><th>タイマー</th><th>相手の技</th><th>フレーム</th><th>距離</th>"
             "<th>結果</th><th>先に当たる技</th><th>あなたの行動</th><th>相手の次の技</th><th>備考</th></tr>",
             "<tr><th></th><th>R</th><th>Timer</th><th>Opponent's move</th><th>Frames</th><th>Distance</th>"
             "<th>Result</th><th>Move that wins</th><th>What you did</th><th>Opponent's next move</th><th>Notes</th></tr>")
    return f"<table>{head}{''.join(rows)}</table>"


def _fmt_blocked(ev) -> str:
    if ev.blocked_move_name:
        return f"{html.escape(ev.blocked_move_name)} <span class=meta>#{ev.blocked_action}</span>"
    return f"#{ev.blocked_action}" if ev.blocked_action is not None else "-"


def mash_rows_of(events) -> list:
    """不利なのに暴れた場面の一覧に出すもの。潰された場面のうち、連携の隙間の表に「暴れ負け・暴れて潰された」として出ているものは重ねない。"""
    return [e for e in events if e.mash_outcome == "lucky"
            or (e.mash_outcome == "crushed" and e.gap_outcome not in ("crushed", "trap_crushed"))]


def _mash_rows(events) -> str:
    rows = []
    for ev in events:
        timer = ev.round_timer if ev.round_timer is not None else "-"
        mine = ev.turn_press_name or (f"#{ev.turn_press_action}" if ev.turn_press_action is not None else L("技", "Attack"))
        did = html.escape(mine) + L(f"（{ev.turn_press_delay}F後）", f" ({ev.turn_press_delay}F after)")
        opp = "-"
        if ev.turn_result in ("got_hit", "trade") and (ev.turn_opp_move_name or ev.turn_opp_action is not None):
            opp = (html.escape(ev.turn_opp_move_name) if ev.turn_opp_move_name else f"#{ev.turn_opp_action}") + L("（被弾）", " (hit you)")
        tip = L(f"相手が動けるようになってすぐ出せば、発生 {ev.mash_window}F 以下で届く技があなたの技より先に当たる",
                f"If the opponent pressed as soon as they could act, a move with startup ≤ {ev.mash_window}F that reaches beats yours")
        rows.append(
            f"<tr class=m_{ev.mash_outcome}>{_jump_cell(ev)}"
            f"<td>R{ev.round + 1}</td><td>{timer}</td>"
            f"<td>{_fmt_blocked(ev)}</td><td class=adv>{_fmt_adv(ev)}</td>"
            f"<td>{'-' if ev.distance is None else f'{ev.distance:.2f}'}</td>"
            f"<td>{(MASH_JA if LANG == 'ja' else MASH_EN).get(ev.mash_outcome, ev.mash_outcome)}</td>"
            f"<td title='{html.escape(tip, quote=True)}'>{html.escape(ev.mash_beater or '-')}</td>"
            f"<td>{did}</td><td>{opp}</td><td>{html.escape(ev.mash_note or '')}</td></tr>"
        )
    head = L("<tr><th></th><th>R</th><th>タイマー</th><th>最後にガードした技</th><th>フレーム</th><th>距離</th>"
             "<th>結果</th><th>先に当たる相手の技</th><th>あなたの行動</th><th>相手の次の技</th><th>備考</th></tr>",
             "<tr><th></th><th>R</th><th>Timer</th><th>Last move you blocked</th><th>Frames</th><th>Distance</th>"
             "<th>Result</th><th>Opponent's move that wins</th><th>What you did</th><th>Opponent's next move</th><th>Notes</th></tr>")
    return f"<table>{head}{''.join(rows)}</table>"


def _name_id(name, aid) -> str:
    if name:
        return f"{html.escape(name)} <span class=meta>#{aid}</span>"
    return f"#{aid}" if aid is not None else "-"


def _attack_rows(events) -> str:
    rows = []
    for ev in events:
        timer = ev.round_timer if ev.round_timer is not None else "-"
        mine = _name_id(ev.blocked_move_name, ev.blocked_action)
        if ev.atk_outcome == "interrupted":
            nxt = _name_id(ev.next_move_name, ev.next_action)
            mine += " → " + "".join(f"{html.escape(v)} → " for v in ev.via_move_names) + nxt
            opp, frames = _name_id(ev.punisher_move_name, ev.punisher_action), "-"
            note = L("キャンセルで続けた連携の途中で割り込まれた", "Interrupted during your cancelled string")
        elif ev.atk_outcome == "punished":
            opp = _name_id(ev.punisher_move_name, ev.punisher_action)
            frames = L(f"自分 {-ev.advantage:+d}F", f"You {-ev.advantage:+d}F") if ev.advantage is not None else "-"
            if ev.advantage_source == "estimated" and ev.advantage is not None:
                frames += L("<span class=meta>（推定）</span>", " <span class=meta>(est.)</span>")
            note = L("ガードされると確反がある技", "Punishable on block")
        else:
            press = _name_id(ev.atk_press_name, ev.atk_press_action)
            mine += f" → {press}" + L(f" <span class=meta>（{ev.atk_press_delay}F後）</span>", f" <span class=meta>({ev.atk_press_delay}F after)</span>")
            opp = _name_id(ev.turn_press_name, ev.turn_press_action)
            frames = L(f"自分 {-ev.advantage:+d}F", f"You {-ev.advantage:+d}F")
            if ev.atk_outcome == "minus_press":
                note = L("不利なのに技を出して、相手の技に負けた", "You pressed while minus and the opponent's move won")
            else:
                note = L("有利（五分）でも、出し直した技が相手の技に負けた（隙間が空いた・届かなかった）",
                         "Even though you weren't minus, your follow-up lost to the opponent's move (gap, or it didn't reach)")
            if ev.turn_result == "trade":
                note += L("（相打ち）", " (trade)")
        dmg = L(f"{ev.atk_damage or '?'}", f"{ev.atk_damage or '?'}") + \
            (L("（パニッシュカウンター）", " (Punish Counter)") if ev.atk_counter else "")
        rows.append(
            f"<tr class=a_{ev.atk_outcome}>{_jump_cell(ev, attack_st(ev))}"
            f"<td>R{ev.round + 1}</td><td>{timer}</td>"
            f"<td>{(ATTACK_JA if LANG == 'ja' else ATTACK_EN).get(ev.atk_outcome, ev.atk_outcome)}</td>"
            f"<td>{mine}</td><td class=adv>{frames}</td>"
            f"<td>{'-' if ev.distance is None else f'{ev.distance:.2f}'}</td>"
            f"<td>{opp}</td><td class=adv>{html.escape(dmg)}</td><td>{html.escape(note)}</td></tr>"
        )
    head = L("<tr><th></th><th>R</th><th>タイマー</th><th>種類</th><th>あなたの技</th><th>フレーム</th><th>距離</th>"
             "<th>被弾した相手の技</th><th>ダメージ</th><th>備考</th></tr>",
             "<tr><th></th><th>R</th><th>Timer</th><th>Type</th><th>Your moves</th><th>Frames</th><th>Distance</th>"
             "<th>Opponent's move that hit you</th><th>Damage</th><th>Notes</th></tr>")
    return f"<table>{head}{''.join(rows)}</table>"


def _attack_section(sr) -> str:
    evs = sr.attack_events
    sm = attack_summary(evs)
    out = [L(f"<h2>{html.escape(sr.name)}（{html.escape(sr.char)}）の攻め</h2>",
             f"<h2>{html.escape(sr.name)} ({html.escape(sr.char)}) on offense</h2>"),
           "<div class=cards>"
           f"<div class='card attack'><b>{sm['total']}</b>{L('攻めで被弾', 'Got hit on offense')}</div>"
           f"<div class='card attack'><b>{sm['damage']}</b>{L('失った体力', 'Damage taken')}</div>"
           f"<div class=card><b>{sm['punished']}</b>{L('確反を取られた', 'Got punished')}</div>"
           f"<div class=card><b>{sm['interrupted'] + sm['slow_followup']}</b>{L('甘い連携', 'Loose strings')}</div>"
           f"<div class=card><b>{sm['minus_press']}</b>{L('不利で技を振った', 'Pressed while minus')}</div></div>"]
    if evs:
        out.append(L("<p class=meta>自分の技をガードさせたあと、自分が被弾した場面です（ダメージの大きい順）。</p>",
                     "<p class=meta>Moments where you got hit after the opponent blocked your attack (largest damage first).</p>"))
        out.append(_attack_rows(sorted(evs, key=lambda e: (-(e.atk_damage or 0), e.round, e.stage_timer))))
    else:
        out.append(L("<p class=meta>攻めのあとに被弾した場面はありませんでした。</p>",
                     "<p class=meta>You didn't get hit after your attacks were blocked.</p>"))
    return "".join(out)


def _read_rows(events) -> str:
    rows = []
    kinds = READ_KIND_JA if LANG == "ja" else READ_KIND_EN
    for ev in events:
        timer = ev.round_timer if ev.round_timer is not None else "-"
        role = READ_ROLE.get(ev.read_outcome)
        ys = L("・", ", ").join(html.escape(n) for n in ev.read_to_names)
        if role == "stopped":
            opp = L(f"止めた（あなた {ev.advantage:+d}F）", f"Stopped (you {ev.advantage:+d}F)")
        else:
            opp = L("続けた → ", "Continued → ") + ys + L(f"（隙間 {ev.gap_frames}F）", f" ({ev.gap_frames}F gap)")
        if role == "stopped":
            mine = html.escape((ev.turn_press_name or L("技", "a move")) + L(f"（{ev.turn_press_delay}F後）", f" ({ev.turn_press_delay}F after)")) \
                if ev.turn_press_delay is not None else html.escape(ev.turn_did or "-")
        else:
            mine = html.escape(ev.defender_did or "-") + (L("（被弾）", " (hit)") if ev.gap_hit else "")
        rows.append(
            f"<tr class=r_{ev.read_result}>{_jump_cell(ev)}<td>R{ev.round + 1}</td><td>{timer}</td>"
            f"<td>{kinds.get(ev.read_kind, ev.read_kind)}</td><td>{_fmt_blocked(ev)}</td><td>{opp}</td><td>{mine}</td>"
            f"<td>{html.escape(read_outcome_label(ev.read_outcome, ev))}</td><td>{html.escape(ev.read_note or '')}</td></tr>")
    head = L("<tr><th></th><th>R</th><th>タイマー</th><th>種類</th><th>相手の技</th><th>相手の選択</th><th>あなたの行動</th>"
             "<th>結果</th><th>読み合いの中身</th></tr>",
             "<tr><th></th><th>R</th><th>Timer</th><th>Kind</th><th>Opponent's move</th><th>Their choice</th><th>What you did</th>"
             "<th>Result</th><th>The read</th></tr>")
    return f"<table>{head}{''.join(rows)}</table>"


def _read_summary_table(groups) -> str:
    rows = []
    for g in groups:
        conts = L("・", ", ").join(
            html.escape(y) + f" {n}" + L("回", "×")
            + (L(f"（ガードで相手 {-g['cont_adv'][y]:+d}F", f" (blocked: them {-g['cont_adv'][y]:+d}F") if y in g["cont_adv"] else "")
            + ((L(f"・確反 {g['reward'][y]}", f", punish {g['reward'][y]}") if g["reward"].get(y) else "") + L("）", ")") if y in g["cont_adv"] else "")
            for y, n in g["cont"].items()) or "-"
        name = html.escape(g["name"]) if g["name"] else f"#{g['action']}"
        adv = L(f"（あなた {g['stop_adv']:+d}F）", f" (you {g['stop_adv']:+d}F)") if g["stop_adv"] is not None else ""
        rows.append(f"<tr><td>{name}</td><td class=num>{g['stop']}{adv}</td><td>{conts}</td>"
                    f"<td class=num>{g['won']}</td><td class=num>{g['lost']}</td><td>{html.escape(read_tendency(g) or '-')}</td></tr>")
    head = L("<tr><th>相手の技</th><th>止めた</th><th>続けた技</th><th>読み勝ち</th><th>読み負け</th><th>この試合の傾向</th></tr>",
             "<tr><th>Opponent's move</th><th>Stopped</th><th>Continued into</th><th>Won</th><th>Lost</th><th>This match</th></tr>")
    return f"<table>{head}{''.join(rows)}</table>"


def _read_section(sr) -> str:
    reads = [e for e in sr.events if e.read_kind]
    out = [L("<h3>読み合い（キャンセル・ターゲットコンボ・遅らせ）</h3>", "<h3>Reads (cancels, target combos, delays)</h3>")]
    if not reads:
        out.append(L("<p class=meta>読み合いの場面はありませんでした。</p>", "<p class=meta>No read situations found.</p>"))
        return "".join(out)
    won = sum(e.read_result == "won" for e in reads)
    lost = sum(e.read_result == "lost" for e in reads)
    out.append(L(f"<p class=meta>ガードさせて相手が不利になる技から、相手は「止める」か「必殺技へのキャンセル・ターゲットコンボの次の段で続ける」かを選べます。"
                 f"止めたら打ち返せば勝ち、続けたら打ち返しは潰されます（続けた技がガードで不利なら、ガードして確反）。"
                 f"遅らせ = 相手有利から次の技を遅らせて出した隙間。読み勝ち {won}・読み負け {lost}。</p>",
                 f"<p class=meta>After a move that leaves them minus on block, the opponent can stop, or continue with a special/super cancel or the next "
                 f"hit of a target combo. If they stop, pressing wins; if they continue, your button gets caught (and if the follow-up is minus on block, "
                 f"blocking gets you a punish). Delay = a delayed next move from a plus situation. Won {won}, lost {lost}.</p>"))
    groups = read_summary(reads)
    if groups:
        out.append(_read_summary_table(groups))
    out.append(_read_rows(sorted(reads, key=lambda e: (e.round, e.stage_timer))))
    return "".join(out)


def reactions_shown(sr) -> list:
    """「見てから反応できた場面」に出すもの（余裕F が「頑張れば」以上）。"""
    return [r for r in getattr(sr, "reactions", ()) if r.tier != "none"]


def _react_rows(rows, impact: bool) -> str:
    out = []
    for r in rows:
        timer = r.round_timer if r.round_timer is not None else "-"
        move = html.escape(r.opp_move_name) if r.opp_move_name else (f"#{r.opp_action}" if r.opp_action is not None else "-")
        if r.opp_cancel:
            move += L(" <span class=meta>（キャンセル・派生）</span>", " <span class=meta>(cancel/follow-up)</span>")
        res = L("ほかの技で止めた", "Stopped it another way") if r.outcome == "handled" else \
            (L("インパクトを当てた", "Landed the impact") if impact else L("見てから止めた", "Stopped it")) if r.outcome == "taken" \
            else L("見逃し", "Missed")
        what = L("ドライブインパクト", "Drive Impact") if impact else html.escape(r.best or "-")
        out.append(f"<tr class=x_{r.outcome}>{_jump_cell(r)}<td>R{r.round + 1}</td><td>{timer}</td><td>{move}</td>"
                   f"<td class=adv>{r.budget}F</td><td>{html.escape(react_tier_label(r.tier))}</td><td>{what}</td>"
                   f"<td>{html.escape(r.my_did or '-')}</td><td>{res}</td><td>{html.escape(r.note)}</td></tr>")
    head = L("<tr><th></th><th>R</th><th>タイマー</th><th>相手の技</th><th>余裕</th><th>反応</th><th>押す技</th><th>あなたの行動</th><th>結果</th><th>備考</th></tr>",
             "<tr><th></th><th>R</th><th>Timer</th><th>Opponent's move</th><th>Window</th><th>Reaction</th><th>Press</th><th>What you did</th><th>Result</th><th>Notes</th></tr>")
    return f"<table>{head}{''.join(out)}</table>"


def _react_section(sr, tiers: dict, live: bool = False) -> str:
    rows = reactions_shown(sr)
    out = [L("<h3>見てから反応できた場面</h3>", "<h3>Reactable moments</h3>"),
           L(f"<p class=meta>相手の技（キャンセル・派生を含む）が始まってから、何F 以内にボタンを押せば間に合ったか（余裕F）。"
             f"人の反応はゲーム内のフレームで数えて 15〜20F 前後です（画面・入力の遅れを含む）。"
             f"余裕 {tiers['easy']}F 以上 = 見てから余裕、{tiers['ok']}F 以上 = 見てから間に合う、{tiers['hard']}F 以上 = 頑張れば（待っていれば）、{tiers['very_hard']}F 以上 = めちゃくちゃ頑張れば。"
             f"それより短い場面は出しません（punish_config.json の reaction_frames で変更）。"
             + (f"オンライン対戦の記録なので、通信の遅れの分を足しています（reaction_live_extra）。" if live else "") +
             f"インパクトは発生 {IMPACT_STARTUP}F・アーマーで {IMPACT_ARMOR_HITS} 発まで受けられるとして、相手がその技を出し終える前に当たり、届く場面です"
             f"（アーマーで受けたときのヒットストップは、実際にガードしたときのものを使った見積もりです。相手がさらにキャンセルして逃げる場合や、アーマーを割る技は考えていません）。"
             f"ガード硬直が切れる最初のフレームに相手の技が当たる場面（連続ガードに見えて 0F の隙間がある）も、そのフレームに出したインパクトで受け止められるとして数えます。"
             f"確反がある場面は、インパクトの表には出しません。</p>",
             f"<p class=meta>How many frames after the opponent's move (including cancels and follow-ups) started you could still press a button in time (the window). "
             f"Human reaction is roughly 15–20 game frames (including display and input lag). "
             f"Window ≥ {tiers['easy']}F = easy on reaction, ≥ {tiers['ok']}F = reactable, ≥ {tiers['hard']}F = hard (if you're waiting for it), ≥ {tiers['very_hard']}F = very hard. "
             f"Shorter windows are not listed (change with reaction_frames in punish_config.json). "
             + ("Online match: frames for network delay are added (reaction_live_extra). " if live else "") +
             f"Drive Impact assumes {IMPACT_STARTUP}F startup and armor for up to {IMPACT_ARMOR_HITS} hits; listed when it would hit before the opponent finishes the move and reaches "
             f"(armor hitstop is estimated from the hitstop of your actual block; further cancels to escape and armor-breaking moves are not considered). "
             f"A move that lands on the very first frame your blockstun ends (it looks like a true blockstring but has a 0F gap) counts too: Drive Impact on that frame absorbs it. "
             f"Moments with a regular punish are not listed for Drive Impact.</p>")]
    strikes = [r for r in rows if r.kind == "strike"]
    impacts = [r for r in rows if r.kind == "impact"]
    out.append(L("<h4>見てから技で止められた</h4>", "<h4>Could stop it with a button on reaction</h4>"))
    out.append(_react_rows(strikes, False) if strikes else L("<p class=meta>ありませんでした。</p>", "<p class=meta>None.</p>"))
    out.append(L("<h4>見てからインパクトが確定した</h4>", "<h4>Drive Impact on reaction was guaranteed</h4>"))
    out.append(_react_rows(impacts, True) if impacts else L("<p class=meta>ありませんでした。</p>", "<p class=meta>None.</p>"))
    return "".join(out)


def _react_hint(ev) -> str:
    """連携の隙間の表の備考に足す、見てから間に合うかのひとこと。"""
    r = getattr(ev, "gap_react", None)
    if r is None or ev.gap_outcome not in ("interruptible", "crushed"):
        return ""
    if r.budget is None:
        t = L("見てからは無理", "Not on reaction")
    else:
        t = L(f"見てから: {react_tier_label(r.tier)}（余裕 {r.budget}F）", f"On reaction: {react_tier_label(r.tier)} ({r.budget}F window)")
    return f" <span class=meta>（{html.escape(t)}）</span>" if LANG == "ja" else f" <span class=meta>({html.escape(t)})</span>"


def _mash_summary_table(groups) -> str:
    rows = []
    for g in groups:
        name = f"{html.escape(g['name'])} <span class=meta>#{g['action']}</span>" if g["name"] else \
            (f"#{g['action']}" if g["action"] is not None else "-")
        lo, hi = -max(g["advs"]), -min(g["advs"])   # 相手から見た有利F
        adv = L(f"相手 {lo:+d}F", f"Opp {lo:+d}F") if lo == hi else L(f"相手 {lo:+d}〜{hi:+d}F", f"Opp {lo:+d} to {hi:+d}F")
        cls = " class=m_lucky" if g["crushed"] + g["lucky"] else ""
        rows.append(f"<tr{cls}><td>{name}</td><td class=adv>{adv}</td><td>{g['n']}</td>"
                    f"<td><b>{g['crushed'] + g['lucky']}</b></td><td>{g['crushed']}</td><td>{g['lucky']}</td></tr>")
    head = L("<tr><th>相手の技</th><th>ガード後</th><th>不利で終わった回数</th><th>暴れた</th><th>うち潰された</th><th>うち結果オーライ</th></tr>",
             "<tr><th>Opponent's move</th><th>After block</th><th>Times it left you minus</th><th>You mashed</th><th>Got beaten</th><th>Got away with it</th></tr>")
    return f"<table>{head}{''.join(rows)}</table>"


# ---- 密着有利/起き攻めの表 ----

def oki_beats(e) -> bool:
    """参考: 自分の行動が相手の行動に勝てる組み合わせか（中段の打撃はしゃがみガードにも勝つ）。"""
    if e.overhead:
        return True
    return e.opp_action in OKI_BEATS.get(e.my_action, ())


def _oki_my_text(e) -> str:
    s = oki_label("my", e.my_action)
    if e.my_move_name:
        s += f"：{e.my_move_name}" if LANG == "ja" else f": {e.my_move_name}"
    if e.arrival is not None and e.my_action in ("strike", "delay_strike"):
        s += L(f"（相手が動ける {e.arrival + 1}F 目に届く）", f" (lands on their frame {e.arrival + 1})")
    if e.overhead:
        s += L("・中段", ", overhead")
    return s


def _oki_opp_text(e) -> str:
    s = oki_label("opp", e.opp_action)
    if e.opp_action == "guard" and e.posture:
        s = L("立ちガード" if e.posture == "stand" else "しゃがみガード", "Standing block" if e.posture == "stand" else "Crouching block")
    if e.opp_action in ("tech", "delay_tech") and e.opp_delay:
        s += L(f"（{e.opp_delay}F 遅らせ）", f" ({e.opp_delay}F late)")
    if e.opp_action in ("mash", "reversal", "other") and e.opp_move_name:
        s += f"：{e.opp_move_name}" if LANG == "ja" else f": {e.opp_move_name}"
    if e.opp_action == "reversal" and getattr(e, "opp_observed", False):
        s += L("（ゲージ消費・無敵は記録から判定）", " (meter use and invincibility read from the recording)")
    if e.opp_action == "reversal" and e.invuln_ok is not None:
        s += L("（無敵が効く攻め）" if e.invuln_ok else "（無敵が効かない攻め）",
               " (its invincibility covers your attack)" if e.invuln_ok else " (its invincibility doesn't cover your attack)")
    return s


def _oki_result_text(e) -> str:
    if e.result == "success":
        return L(f"成功 {e.damage or '?'}ダメージ", f"Success, {e.damage or '?'} damage") + (L("（相打ち）", " (trade)") if e.trade else "")
    if e.result == "hit":
        return L(f"被弾 {e.damage or '?'}ダメージ（{oki_label('hit', e.hit_reason)}）",
                 f"Got hit, {e.damage or '?'} damage ({oki_label('hit', e.hit_reason)})")
    return L("失敗（ダメージなし）", "Failed (no damage)")


def _oki_adv_text(e) -> str:
    return f"{e.advantage:+d}F" if e.advantage is not None else "?"


def _oki_start_text(e) -> str:
    t = oki_label("start", e.start)
    if getattr(e, "close", True):
        return t
    return t + L("（投げ間合いの外）", " (outside throw range)")


def _oki_rows(events) -> str:
    rows = []
    for e in events:
        timer = e.round_timer if e.round_timer is not None else "-"
        cls = {"success": "ok_s", "hit": "ok_h"}.get(e.result, "ok_f")
        rows.append(f"<tr class={cls}>{_jump_cell(e, e.jump_st)}<td>R{e.round + 1}</td><td>{timer}</td>"
                    f"<td>{html.escape(_oki_start_text(e))}</td><td class=adv>{_oki_adv_text(e)}</td>"
                    f"<td>{html.escape(_oki_my_text(e))}</td><td>{html.escape(_oki_opp_text(e))}</td>"
                    f"<td><b>{html.escape(_oki_result_text(e))}</b></td>"
                    f"<td class=nw>{'◯' if oki_beats(e) else '—'}</td></tr>")
    head = L("<tr><th></th><th>R</th><th>タイマー</th><th>場面</th><th>有利</th><th>あなたの行動</th><th>相手の行動</th><th>結果</th><th>相性</th></tr>",
             "<tr><th></th><th>R</th><th>Timer</th><th>Situation</th><th>Advantage</th><th>What you did</th><th>What they did</th><th>Result</th><th>Matchup</th></tr>")
    return f"<table>{head}{''.join(rows)}</table>"


def _top_counts(d: dict, table: str, n: int = 3) -> str:
    items = sorted(d.items(), key=lambda kv: -kv[1])[:n]
    return L("・", ", ").join(f"{oki_label(table, k)} {v}" for k, v in items) if items else "-"


def _oki_counter_hint(sm: dict) -> str:
    """相手が多く取った行動と、それに勝てる自分の行動（参考）。"""
    opp = {k: v for k, v in sm["opp"].items() if k not in ("other",)}
    if not opp or sm["count"] < 3:
        return ""
    top, n = max(opp.items(), key=lambda kv: kv[1])
    ans = [k for k in OKI_MY_ORDER if top in OKI_BEATS.get(k, ())]
    if not ans:
        return ""
    return L(f"相手は {oki_label('opp', top)}（{n} / {sm['count']} 回）が多いです。参考: {'・'.join(oki_label('my', a) for a in ans)} が勝てる行動です。",
             f"The opponent chose {oki_label('opp', top)} most ({n} of {sm['count']}). For reference, {', '.join(oki_label('my', a) for a in ans)} beat that.")


def _oki_section(sr) -> str:
    evs = sorted(getattr(sr, "oki_events", []) or [], key=lambda e: (e.round, e.stage_timer))
    sm = oki_summary(evs)
    out = [L("<h3>密着有利/起き攻め</h3>", "<h3>Close-range plus / Okizeme</h3>"),
           L("<p class=meta>投げが届く距離で 2F 以上有利な場面（ガード明け・ジャンプ攻撃ガード後 など）と、ダウンさせた後の起き攻め（距離を問わない）。</p>",
             "<p class=meta>Moments 2F+ plus within throw range (after a block, a blocked jump-in, etc.), plus every okizeme after a knockdown (any distance).</p>")]
    if not evs:
        out.append(L("<p class=meta>該当する場面はありませんでした。</p>", "<p class=meta>No such moments.</p>"))
        return "".join(out)
    nhit = sum(v["n"] for v in sm["hits"].values())
    out.append("<div class=cards>"
               f"<div class=card><b>{sm['count']}</b>{L('場面', 'Moments')}</div>"
               f"<div class='card ok'><b>{round(sm['ok'] / sm['count'] * 100)}%</b>{L('成功率（ダメージにつながった）', 'Success rate (led to damage)')}</div>"
               f"<div class=card><b>{sm['dealt']}</b>{L('与えたダメージ', 'Damage dealt')}</div>"
               f"<div class='card attack'><b>{nhit}</b>{L('攻め中の被弾', 'Hit during your offense')}</div></div>")
    out.append(L("<p class=meta>相手が動ける最初のフレームに、あなたが 2F 以上先に動けて、通常投げが届く距離にいた場面です。"
                 f"あなたが {OKI_ACTION_WINDOW}F 以内に始めた行動と、相手の行動・結果を記録します。成功 = あなたの行動からダメージにつながった（相打ちを含む）。"
                 f"打撃（重ね） = 相手の最速技（{OKI_FASTEST}F）より先か同時に届く打撃、遅らせ打撃 = それより後に届く打撃（遅らせ投げ抜けを狩る。最速の暴れには負けることがあります）。"
                 "相性は参考です（実際にダメージが出たかで成功・失敗を決めます）。</p>",
                 "<p class=meta>Moments where, on the opponent's first free frame, you could act 2F or more earlier and were within normal throw range. "
                 f"Records what you started within {OKI_ACTION_WINDOW}F, what the opponent did, and the result. Success = your action led to damage (trades included). "
                 f"Meaty strike = lands no later than their fastest move ({OKI_FASTEST}F); delayed strike = lands after that (catches delayed techs, can lose to a fast mash). "
                 "Matchup is for reference; success is decided by whether damage actually happened.</p>"))
    hint = _oki_counter_hint(sm)
    if hint:
        out.append(f"<p>{html.escape(hint)}</p>")
    rows = []
    for k in OKI_MY_ORDER:
        g = sm["by_my"].get(k)
        if not g:
            continue
        rows.append(f"<tr><td>{html.escape(oki_label('my', k))}</td><td class=num>{g['n']}</td><td class=num>{g['ok']}</td>"
                    f"<td class=num>{round(g['ok'] / g['n'] * 100)}%</td><td class=num>{g['hit']}</td>"
                    f"<td>{html.escape(_top_counts(g['fail_opp'], 'opp'))}</td></tr>")
    out.append(L("<table><tr><th>あなたの行動</th><th>回数</th><th>成功</th><th>成功率</th><th>うち被弾</th><th>失敗したときの相手の行動</th></tr>",
                 "<table><tr><th>What you did</th><th>Times</th><th>Success</th><th>Rate</th><th>Got hit</th><th>What they did when it failed</th></tr>")
               + "".join(rows) + "</table>")
    tot = sm["count"]
    opp_cells = "".join(f"<tr><td>{html.escape(oki_label('opp', k))}</td><td class=num>{sm['opp'][k]}</td><td class=num>{round(sm['opp'][k] / tot * 100)}%</td></tr>"
                        for k in OKI_OPP_ORDER if sm["opp"].get(k))
    pos = sm["posture"]
    pos_txt = L(f"ガードの姿勢: 立ち {pos['stand']}・しゃがみ {pos['crouch']}", f"Block stance: standing {pos['stand']}, crouching {pos['crouch']}")
    out.append(L("<div class=twocol><div><h4>相手の行動</h4><table><tr><th>行動</th><th>回数</th><th>割合</th></tr>",
                 "<div class=twocol><div><h4>What the opponent did</h4><table><tr><th>Action</th><th>Times</th><th>Share</th></tr>")
               + opp_cells + f"</table><p class=meta>{html.escape(pos_txt)}</p></div>")
    if sm["hits"]:
        hrows = "".join(f"<tr><td>{html.escape(oki_label('hit', k))}</td><td class=num>{v['n']}</td><td class=num>{v['damage']}</td></tr>"
                        for k, v in sorted(sm["hits"].items(), key=lambda kv: -kv[1]["n"]))
        out.append(L("<div><h4>攻め中の被弾</h4><table><tr><th>理由</th><th>回数</th><th>ダメージ</th></tr>",
                     "<div><h4>Hit during your offense</h4><table><tr><th>Reason</th><th>Times</th><th>Damage</th></tr>") + hrows + "</table></div>")
    out.append("</div>")
    out.append(_oki_rows(evs))
    return "".join(out)


# ---- 被弾の表 ----

def _damage_video(d, note: str = "") -> str:
    title = f"R{d.round + 1} " + L(f"タイマー {d.round_timer}", f"timer {d.round_timer}") + " · " + damage_cause_label(d.cause) + \
        (f" · {d.attacker_move_name}" if d.attacker_move_name else "")
    return _video_button(d, None, lead=_VIDEO_DAMAGE[0] if _VIDEO else None, after=_VIDEO_DAMAGE[1] if _VIDEO else None,
                         title=title, note=note)


def _damage_rows(damage) -> str:
    rows = []
    title = L("対戦履歴でこの試合のリプレイを開いてから押してください", "Open this match's replay from the Battle Log first") if _LIVE_REPORT else _jump_title()
    for d in damage:
        timer = d.round_timer if d.round_timer is not None else "-"
        detail = damage_detail(d)
        advice = damage_advice(d)
        note = " · ".join(x for x in (detail, (L("取るべき行動: ", "What to do: ") + advice) if advice else "") if x)
        cls = "dl" if d.linked is not None else "dn"
        rows.append(
            f"<tr class={cls}><td class=nw><button class=jump title='{title}' data-r={d.round} data-st={d.stage_timer}>▶</button>"
            f"{_damage_video(d, note)}</td>"
            f"<td>R{d.round + 1}</td><td>{timer}</td>"
            f"<td><b>{html.escape(damage_cause_label(d.cause))}</b></td>"
            f"<td>{html.escape(detail or '-')}</td>"
            f"<td>{_name_id(d.attacker_move_name, d.attacker_action)}</td>"
            f"<td class=adv>{d.damage if d.damage is not None else '?'}</td>"
            f"<td>{html.escape(advice or '-')}</td></tr>")
    head = L("<tr><th></th><th>R</th><th>タイマー</th><th>原因</th><th>状況</th><th>被弾した相手の技</th><th>ダメージ</th><th>取るべき行動</th></tr>",
             "<tr><th></th><th>R</th><th>Timer</th><th>Cause</th><th>Situation</th><th>Opponent's move</th><th>Damage</th><th>What to do</th></tr>")
    return f"<table>{head}{''.join(rows)}</table>"


def _damage_section(sr) -> str:
    dmg = sr.damage_events
    sm = damage_summary(dmg)
    out = [L(f"<h2>{html.escape(sr.name)}（{html.escape(sr.char)}）の被弾</h2>",
             f"<h2>{html.escape(sr.name)} ({html.escape(sr.char)}) getting hit</h2>"),
           "<div class=cards>"
           f"<div class='card attack'><b>{sm['count']}</b>{L('被弾（コンボの始まり）', 'Times hit (combo starts)')}</div>"
           f"<div class='card attack'><b>{sm['total']}</b>{L('受けたダメージ', 'Damage taken')}</div>"]
    for c, v in sorted(sm["causes"].items(), key=lambda kv: (-kv[1]["n"], -kv[1]["damage"]))[:4]:
        out.append(f"<div class=card><b>{v['n']}</b>{html.escape(damage_cause_label(c))}</div>")
    out.append("</div>")
    if not dmg:
        out.append(L("<p class=meta>被弾はありませんでした。</p>", "<p class=meta>You didn't get hit.</p>"))
        return "".join(out)
    out.append(L("<p class=meta>相手の攻撃を食らい始めた場面です（コンボの2発目以降は数えません）。取るべき行動は、確反・割り込み・打ち返し・攻めの表と同じ場面のときだけ出します。"
                 "それ以外は被弾したときの状態から分けた原因です。</p>",
                 "<p class=meta>Moments where the opponent's attack started hitting you (later hits of a combo are not counted). "
                 "\"What to do\" is shown only when the moment is also in the punish / gap / turn / offense tables; "
                 "other causes are classified from your state when you got hit.</p>"))
    out.append(_damage_rows(sorted(dmg, key=lambda d: (d.round, d.stage_timer))))
    return "".join(out)


# ---- タイムライン ----
# 試合の流れの中に、レポートの各場面（被弾・確反・割り込み・打ち返し・暴れ・攻め）を並べる。
# 種類ごとに段を分け（色だけに頼らない）、1秒以内に続いた場面はまとめて1つの「場面のまとまり」として扱う。

TL_CATS = (("damage", "被ダメ", "Damage", "#338ced"), ("punish", "確定反撃", "Punish", "#e76624"),
           ("gap", "割り込み", "Interrupt", "#00a888"), ("turn", "打ち返し", "Your turn", "#d28e05"),
           ("mash", "暴れ", "Mashing", "#e24d8b"), ("attack", "攻め", "Offense", "#0aac23"),
           ("read", "読み合い", "Reads", "#9887ef"), ("react", "見てから", "Reaction", "#eb6263"),
           ("oki", "密着有利/起き攻め", "Close-range plus / Okizeme", "#2ab3c9"))
TL_ATTACK_CATS = {"attack", "oki"}   # タイムラインの「攻撃」タブに出す種類（それ以外は「防御」タブ）
TL_TABS = (("def", "防御", "Defense"), ("atk", "攻撃", "Offense"))
TL_GROUP_SECONDS = 1.0   # この秒数以内に続いた場面は同じまとまり（同じ瞬間の複数の判定）
HP_SAMPLE_FRAMES = 20


def round_meta(rounds: dict) -> dict:
    """ラウンドごとの始まりの stage_timer・長さ（秒）・体力の推移（[秒, P1, P2]）。"""
    out = {}
    for rno, frames in rounds.items():
        if not frames:
            continue
        st0 = frames[0].stage_timer
        hp = []
        last = None
        for i, f in enumerate(frames):
            if i % HP_SAMPLE_FRAMES and i != len(frames) - 1:
                continue
            a, b = f.p[0].get("hp"), f.p[1].get("hp")
            if a is None or b is None:
                continue
            row = [round((f.stage_timer - st0) / 60.0, 2), int(a), int(b)]
            if last is None or row[1:] != last[1:] or i == len(frames) - 1:
                hp.append(row)
            last = row
        mx = [max([r[1] for r in hp] or [0]), max([r[2] for r in hp] or [0])]
        out[rno] = {"st0": st0, "dur": round((frames[-1].stage_timer - st0) / 60.0, 2), "hp": hp, "hpmax": mx}
    return out


def _tl_item(cat: str, ev, st: int, ok: bool, title: str, lines: list, advice: str, video: str, jump: str, size: float = 0) -> dict:
    return {"c": cat, "ok": ok, "r": ev.round, "st": st, "title": title, "lines": [x for x in lines if x], "advice": advice or "",
            "video": video, "jump": jump, "size": size, "timer": ev.round_timer}


def _plain_move(name, aid) -> str:
    return name or (f"#{aid}" if aid is not None else "?")


def timeline_items(sr, result: dict) -> list:
    """タイムラインに並べる場面。"""
    items = []
    ja = LANG == "ja"
    min_adv = result.get("turn_min_advantage", TURN_MIN_ADVANTAGE)

    def jump(ev, st):
        title = L("対戦履歴でこの試合のリプレイを開いてから押してください", "Open this match's replay from the Battle Log first") if _LIVE_REPORT else _jump_title()
        return f"<button class=jump title='{title}' data-r={ev.round} data-st={st}>▶</button>"

    def vid(ev, st, title, note, dmg=False):
        if not _VIDEO:
            return ""
        lead, after = (_VIDEO_DAMAGE if dmg else (None, None))
        return _video_button(ev, st, lead=lead, after=after, title=title, note=note)

    def add(cat, ev, st, ok, title, lines, advice, dmg=False, size=0):
        head = f"R{ev.round + 1} " + L(f"タイマー {ev.round_timer}", f"timer {ev.round_timer}") + " · " + title
        note = " · ".join(lines + ([L("取るべき行動: ", "What to do: ") + advice] if advice else []))
        items.append(_tl_item(cat, ev, st, ok, title, lines, advice, vid(ev, st, head, note, dmg), jump(ev, st), size))

    for d in sr.damage_events:
        detail = damage_detail(d)
        lines = [L("相手の技: ", "Opponent's move: ") + _plain_move(d.attacker_move_name, d.attacker_action)]
        if detail:
            lines.append(L("状況: ", "Situation: ") + detail)
        add("damage", d, d.stage_timer, False,
            damage_cause_label(d.cause) + (L(f"（{d.damage}ダメージ）", f" ({d.damage} damage)") if d.damage else ""),
            lines, damage_advice(d), dmg=True, size=d.damage or 0)
    outcome = OUTCOME_JA if ja else OUTCOME_EN
    for e in sr.events:
        if e.outcome in ("missed", "punished", "unverified"):
            lines = [L("相手の技: ", "Opponent's move: ") + _plain_move(e.attacker_move_name, e.attacker_action)
                     + (L(f"（相手 {-e.advantage:+d}F）", f" (opp {-e.advantage:+d}F)") if e.advantage is not None else "")]
            if e.defender_did:
                lines.append(L("あなたの行動: ", "What you did: ") + e.defender_did)
            if e.outcome == "punished":
                lines.append(_fmt_damage(e))
            adv = "" if e.outcome == "punished" or not e.best_option else L(f"{e.best_option} で反撃できた", f"{e.best_option} would have punished")
            add("punish", e, e.stage_timer, e.outcome == "punished", outcome.get(e.outcome, e.outcome), lines, adv)
        if e.gap_outcome in ("interruptible", "crushed", "trap_crushed", "unverified", "interrupted"):
            nxt = " → ".join([_plain_move(e.attacker_move_name, e.attacker_action)] + list(e.via_move_names)
                             + [_plain_move(e.next_move_name, e.next_action)])
            lines = [L("相手の連携: ", "Opponent's string: ") + nxt + (L(f"（隙間 {e.gap_frames}F）", f" ({e.gap_frames}F gap)") if e.gap_frames is not None else "")]
            if e.defender_did:
                lines.append(L("あなたの行動: ", "What you did: ") + e.defender_did + (L("（被弾）", " (hit)") if e.gap_hit else ""))
            if e.gap_outcome == "trap_crushed" and e.read_reward and (e.read_cont_adv or 0) > 0:
                adv = L(f"打ち返しは潰される。ガードして {e.read_to_names[0]} に確反（{e.read_reward}）",
                        f"Your button gets caught. Block, then punish {e.read_to_names[0]} ({e.read_reward})")
            elif e.gap_outcome == "trap_crushed":
                adv = L("フレームトラップ（間に合う技は無い）。ガードが正解", "Frame trap (nothing is fast enough). Block")
            elif e.gap_outcome == "interrupted" or not e.best_option:
                adv = ""
            else:
                adv = L(f"{e.best_option} で割り込めた", f"{e.best_option} would have interrupted")
            add("gap", e, e.stage_timer, e.gap_outcome == "interrupted", (GAP_JA if ja else GAP_EN).get(e.gap_outcome, e.gap_outcome), lines, adv)
    for e in turn_focus([e for e in sr.events if e.turn_outcome], min_adv) + [e for e in sr.events if e.turn_outcome == "taken"]:
        lines = [L("相手の技: ", "Opponent's move: ") + _plain_move(e.attacker_move_name, e.attacker_action)
                 + (L(f"（あなた {e.advantage:+d}F）", f" (you {e.advantage:+d}F)") if e.advantage is not None else "")]
        if e.turn_press_delay is not None:
            lines.append(L("あなたの行動: ", "What you did: ") + _plain_move(e.turn_press_name, e.turn_press_action)
                         + L(f"（{e.turn_press_delay}F後）", f" ({e.turn_press_delay}F after)"))
        elif e.turn_did:
            lines.append(L("あなたの行動: ", "What you did: ") + e.turn_did)
        adv = "" if e.turn_outcome == "taken" or not e.turn_best else L(f"{e.turn_best} なら先に当たった", f"{e.turn_best} would have hit first")
        add("turn", e, e.stage_timer, e.turn_outcome == "taken", (TURN_JA if ja else TURN_EN).get(e.turn_outcome, e.turn_outcome), lines, adv)
    for e in mash_rows_of([e for e in sr.events if e.mash_outcome]):
        lines = [L("最後にガードした技: ", "Last move you blocked: ") + _plain_move(e.blocked_move_name, e.blocked_action)
                 + (L(f"（相手 {-e.advantage:+d}F）", f" (opp {-e.advantage:+d}F)") if e.advantage is not None else ""),
                 L("あなたの行動: ", "What you did: ") + _plain_move(e.turn_press_name, e.turn_press_action)
                 + L(f"（{e.turn_press_delay}F後）", f" ({e.turn_press_delay}F after)")]
        adv = L("相手有利。ガードが正解", "The opponent was plus. Block") + \
            (L(f"（相手の {e.mash_beater} が先に当たる）", f" (the opponent's {e.mash_beater} wins)") if e.mash_beater else "")
        add("mash", e, e.stage_timer, False, (MASH_JA if ja else MASH_EN).get(e.mash_outcome, e.mash_outcome), lines, adv)
    kinds = READ_KIND_JA if ja else READ_KIND_EN
    for e in sr.events:
        if not e.read_kind:
            continue
        lines = [L("相手の技: ", "Opponent's move: ") + _plain_move(e.blocked_move_name, e.blocked_action) + f"（{kinds.get(e.read_kind, e.read_kind)}）"]
        if READ_ROLE.get(e.read_outcome) == "stopped":
            lines.append(L(f"相手の選択: 止めた（あなた {e.advantage:+d}F）", f"Their choice: stopped (you {e.advantage:+d}F)"))
            if e.turn_press_delay is not None:
                lines.append(L("あなたの行動: ", "What you did: ") + _plain_move(e.turn_press_name, e.turn_press_action)
                             + L(f"（{e.turn_press_delay}F後）", f" ({e.turn_press_delay}F after)"))
            elif e.turn_did:
                lines.append(L("あなたの行動: ", "What you did: ") + e.turn_did)
        else:
            lines.append(L("相手の選択: 続けた → ", "Their choice: continued → ") + L("・", ", ").join(e.read_to_names)
                         + L(f"（隙間 {e.gap_frames}F）", f" ({e.gap_frames}F gap)"))
            if e.defender_did:
                lines.append(L("あなたの行動: ", "What you did: ") + e.defender_did + (L("（被弾）", " (hit)") if e.gap_hit else ""))
        lines.append(e.read_note)
        add("read", e, e.stage_timer, e.read_result == "won" or e.read_outcome == "blocked", read_outcome_label(e.read_outcome, e), lines, "")
    for r in reactions_shown(sr):
        move = _plain_move(r.opp_move_name, r.opp_action) + (L("（キャンセル・派生）", " (cancel/follow-up)") if r.opp_cancel else "")
        lines = [L("相手の技: ", "Opponent's move: ") + move,
                 L(f"余裕 {r.budget}F（{react_tier_label(r.tier)}）", f"{r.budget}F window ({react_tier_label(r.tier)})")]
        if r.my_did:
            lines.append(L("あなたの行動: ", "What you did: ") + r.my_did)
        if r.kind == "impact":
            title = L("見てからインパクト確定", "Drive Impact on reaction") if r.outcome == "missed" else \
                L("ほかの技で止めた", "Stopped it another way") if r.outcome == "handled" else L("インパクトを当てた", "Landed the impact")
        else:
            title = L("見てから止められた", "Could stop it on reaction") if r.outcome == "missed" else L("見てから止めた", "Stopped it on reaction")
        if r.note:
            lines.append(r.note)
        advice = None if r.outcome != "missed" else (L("見てからドライブインパクト", "Drive Impact on reaction") if r.kind == "impact"
                                                    else L(f"見てから {r.best}", f"{r.best} on reaction"))
        add("react", r, r.stage_timer, r.outcome != "missed", title, lines, advice)
    for e in sr.attack_events:
        lines = [L("あなたの技: ", "Your move: ") + _plain_move(e.blocked_move_name, e.blocked_action)]
        opp = e.punisher_move_name or e.turn_press_name
        opp_aid = e.punisher_action if e.punisher_move_name or e.punisher_action is not None else e.turn_press_action
        if opp or opp_aid is not None:
            lines.append(L("被弾した相手の技: ", "Opponent's move that hit you: ") + _plain_move(opp, opp_aid))
        d = _DamageLike(e)
        add("attack", e, attack_st(e), False,
            (ATTACK_JA if ja else ATTACK_EN).get(e.atk_outcome, e.atk_outcome) + (L(f"（{e.atk_damage}ダメージ）", f" ({e.atk_damage} damage)") if e.atk_damage else ""),
            lines, damage_advice(d))
    for e in getattr(sr, "oki_events", []) or []:
        lines = [L(f"場面: {_oki_start_text(e)}（あなた {_oki_adv_text(e)}）", f"Situation: {_oki_start_text(e)} (you {_oki_adv_text(e)})"),
                 L("あなたの行動: ", "What you did: ") + _oki_my_text(e),
                 L("相手の行動: ", "What they did: ") + _oki_opp_text(e)]
        advice = ""
        if e.result != "success" and not oki_beats(e):
            ans = [oki_label("my", k) for k in OKI_MY_ORDER if e.opp_action in OKI_BEATS.get(k, ())]
            if ans:
                advice = L(f"参考: 相手の{oki_label('opp', e.opp_action)}に勝てるのは {'・'.join(ans)}",
                           f"For reference, {', '.join(ans)} beat their {oki_label('opp', e.opp_action)}")
        add("oki", e, e.jump_st, e.result == "success", f"{oki_label('my', e.my_action)} → {_oki_result_text(e)}", lines, advice,
            size=e.damage or 0 if e.result == "hit" else 0)
    return items


class _DamageLike:
    """攻めの反省の場面を damage_advice に渡すための入れ物。"""

    def __init__(self, ev):
        self.linked, self.cause = ev, ev.atk_outcome


TL_CSS = """
.tl{background:#1b1e25;border-radius:8px;padding:10px 12px;margin:8px 0 4px}
.tlf{display:flex;flex-wrap:wrap;gap:6px;align-items:center;font-size:13px;margin-bottom:8px}
.tlf button.chip{background:#262b35;color:#ddd;border:1px solid #445;border-radius:14px;padding:2px 10px;cursor:pointer;display:inline-flex;gap:6px;align-items:center}
.tlf button.chip.off{opacity:.4;text-decoration:line-through}
.tlf button.chip i{width:10px;height:10px;border-radius:50%;display:inline-block}
.tlf .sp{flex:1}
.tltabs{display:flex;width:100%;gap:0;margin-bottom:2px;border-bottom:1px solid #334}
.tltabs button{background:none;color:#9c9c9c;border:0;border-bottom:2px solid transparent;padding:4px 14px;cursor:pointer;font-size:14px;margin-bottom:-1px}
.tltabs button.on{color:#efefef;border-bottom-color:#efefef;font-weight:bold}
.tltabs button:hover{color:#efefef}
.tlround{display:flex;gap:8px;margin:6px 0 10px}
.tlrn{width:28px;color:#9c9c9c;font-size:13px;padding-top:2px}
.tlbody{flex:1;min-width:0}
.tllane{display:flex;align-items:center;height:18px}
.tlln{width:104px;flex:none;font-size:11px;color:#9c9c9c;text-align:right;padding-right:6px;white-space:nowrap;overflow:hidden}
.tltrack{position:relative;flex:1;height:18px;border-bottom:1px solid #2a2e37}
.tlhp{position:absolute;left:110px;right:0;top:0;bottom:0;pointer-events:none}
.tlwrap{position:relative}
.tlm{position:absolute;top:3px;width:12px;height:12px;margin-left:-6px;border-radius:50%;cursor:pointer;border:2px solid #1b1e25;
  box-sizing:content-box;font-size:9px;line-height:12px;text-align:center;color:#fff;font-weight:bold}
.tlm:hover,.tlm.sel{outline:2px solid #efefef;outline-offset:1px}
.tlm.ok::after{content:'✓'}
.tlm .n{position:absolute;top:-7px;right:-9px;background:#efefef;color:#111;border-radius:7px;font-size:9px;line-height:11px;padding:0 3px}
.tlband{position:absolute;top:0;bottom:0;background:rgba(239,239,239,.10);border-left:1px solid rgba(239,239,239,.35);border-right:1px solid rgba(239,239,239,.35);pointer-events:none;display:none}
.tlg{position:absolute;top:-1px;height:4px;background:#efefef;border-radius:2px;pointer-events:none;opacity:.55}
.tlaxis{position:relative;height:14px;margin-left:146px;font-size:10px;color:#9c9c9c}
.tlaxis span{position:absolute;transform:translateX(-50%)}
.tllegend{font-size:11px;color:#9c9c9c;margin-left:146px}
.tlpanel{margin-top:8px}
.tlc{background:#20242d;border-left:4px solid #555;border-radius:6px;padding:6px 10px;margin:6px 0;font-size:13px}
.tlc .h{display:flex;gap:8px;align-items:center;flex-wrap:wrap}
.tlc .tag{font-size:11px;border-radius:10px;padding:0 8px;color:#fff}
.tlc .d{color:#c9ccd3;margin-top:3px}
.tlc .a{margin-top:3px;color:#efefef} .tlc .a b{color:#53c556}
.tlc.ok .h b::before{content:'✓ ';color:#53c556}
.tlhint{color:#9c9c9c;font-size:12px}
"""

TL_JS = """
<script>
(function(){
  const M = __TLMSG__, GROUP = __TLGROUP__;
  const HIDE = 'kcb_tl_hide', OKK = 'kcb_tl_ok', TAB = 'kcb_tl_tab';
  let hidden = new Set(JSON.parse(localStorage.getItem(HIDE) || '[]'));
  let tab = localStorage.getItem(TAB) || 'def';   // 防御（def）・攻撃（atk）
  let showOk = localStorage.getItem(OKK) !== '0';
  const all = [];
  function esc(s){ return String(s).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c])); }
  function init(root){
    const D = JSON.parse(root.querySelector('script.tldata').textContent);
    const st = {root, D, sel: null};
    all.push(st);
    D.items.forEach((it, i) => { it.id = root.id + '-' + i; });
    const cat = {}; D.cats.forEach((c, i) => { c.i = i; cat[c.k] = c; });
    st.cat = cat;
    const f = root.querySelector('.tlf');
    if (!D.tabs.some(t => t.k === tab)) tab = D.tabs[0].k;
    f.insertAdjacentHTML('beforeend', '<div class=tltabs>' + D.tabs.map(t => {
      const n = D.items.filter(it => cat[it.c] && cat[it.c].tab === t.k).length;
      return '<button class=tab data-tab=' + t.k + '>' + esc(t.label) + ' ' + n + '</button>';
    }).join('') + '</div>');
    D.cats.forEach(c => {
      const n = D.items.filter(it => it.c === c.k).length;
      const b = document.createElement('button');
      b.className = 'chip'; b.dataset.k = c.k; b.dataset.tab = c.tab;
      b.innerHTML = '<i style="background:' + c.color + '"></i>' + esc(c.label) + ' ' + n;
      b.title = M.toggle;
      f.appendChild(b);
    });
    f.insertAdjacentHTML('beforeend', '<span class=sp></span><label><input type=checkbox class=tlok> ' + esc(M.ok) + '</label>');
    f.addEventListener('click', ev => {
      const t = ev.target.closest('button.tab');
      if (t) { tab = t.dataset.tab; localStorage.setItem(TAB, tab); all.forEach(draw); return; }
      const b = ev.target.closest('button.chip'); if (!b) return;
      hidden.has(b.dataset.k) ? hidden.delete(b.dataset.k) : hidden.add(b.dataset.k);
      localStorage.setItem(HIDE, JSON.stringify([...hidden]));
      all.forEach(draw);
    });
    f.addEventListener('change', ev => {
      if (!ev.target.classList.contains('tlok')) return;
      showOk = ev.target.checked; localStorage.setItem(OKK, showOk ? '1' : '0');
      all.forEach(draw);
    });
    root.addEventListener('click', ev => {
      const m = ev.target.closest('.tlm'); if (!m) return;
      select(st, +m.dataset.r, +m.dataset.g, true, m.dataset.c);
    });
    draw(st);
  }
  function visible(st){
    return st.D.items.filter(it => st.cat[it.c].tab === tab && !hidden.has(it.c) && (showOk || !it.ok));
  }
  function groups(st){
    // ラウンドごとに、時間の近い場面（GROUP 秒以内に続くもの）を1つのまとまりにする
    const out = {};
    const vis = visible(st).slice().sort((a, b) => a.r - b.r || a.t - b.t || st.cat[a.c].i - st.cat[b.c].i);
    vis.forEach(it => {
      const gs = out[it.r] = out[it.r] || [];
      const g = gs[gs.length - 1];
      if (g && it.t - g.last <= GROUP) { g.items.push(it); g.last = it.t; }
      else gs.push({items: [it], first: it.t, last: it.t});
    });
    return out;
  }
  function draw(st){
    const {root, D} = st;
    root.querySelectorAll('.tlf button.chip').forEach(b => { b.classList.toggle('off', hidden.has(b.dataset.k)); b.style.display = b.dataset.tab === tab ? '' : 'none'; });
    root.querySelectorAll('.tltabs button').forEach(b => b.classList.toggle('on', b.dataset.tab === tab));
    root.querySelector('.tlok').checked = showOk;
    const cats = D.cats.filter(c => c.tab === tab && !hidden.has(c.k));
    const G = groups(st); st.G = G;
    const dur = Math.max(1, ...D.rounds.map(r => r.dur));
    const pct = t => Math.min(100, Math.max(0, t / dur * 100));
    let h = '';
    D.rounds.forEach(r => {
      const gs = G[r.r] || [];
      h += '<div class=tlround><div class=tlrn>R' + (r.r + 1) + '</div><div class=tlbody><div class=tlwrap>';
      // 体力の推移（自分 = 実線・相手 = 点線）
      const W = 1000, H = 100;
      const line = (k, mx) => r.hp.map(p => (p[0] / dur * W).toFixed(1) + ',' + (H - p[k] / Math.max(1, mx) * (H - 4) - 2).toFixed(1)).join(' ');
      const me = D.me, op = 1 - D.me;
      h += '<svg class=tlhp viewBox="0 0 ' + W + ' ' + H + '" preserveAspectRatio=none>'
        + '<polyline fill=none stroke="#9c9c9c" stroke-opacity=.55 stroke-width=1.5 vector-effect=non-scaling-stroke points="' + line(me + 1, r.hpmax[me]) + '"/>'
        + '<polyline fill=none stroke="#9c9c9c" stroke-opacity=.45 stroke-width=1.5 stroke-dasharray="4 3" vector-effect=non-scaling-stroke points="' + line(op + 1, r.hpmax[op]) + '"/></svg>';
      cats.forEach((c, ci) => {
        h += '<div class=tllane><div class=tlln>' + esc(c.label) + '</div><div class=tltrack>';
        if (ci === 0) {
          gs.forEach((g, gi) => {
            if (g.items.length > 1) h += '<span class=tlg style="left:' + pct(g.first) + '%;width:max(4px,' + (pct(g.last) - pct(g.first)) + '%)" title="' + esc(M.together.replace('{n}', g.items.length)) + '"></span>';
            h += '<span class=tlband data-g=' + gi + ' style="left:calc(' + pct(g.first) + '% - 7px);width:calc(' + (pct(g.last) - pct(g.first)) + '% + 14px)"></span>';
          });
        } else {
          gs.forEach((g, gi) => { h += '<span class=tlband data-g=' + gi + ' style="left:calc(' + pct(g.first) + '% - 7px);width:calc(' + (pct(g.last) - pct(g.first)) + '% + 14px)"></span>'; });
        }
        gs.forEach((g, gi) => {
          const its = g.items.filter(it => it.c === c.k);
          if (!its.length) return;
          const t = its.reduce((s, it) => s + it.t, 0) / its.length;
          const ok = its.every(it => it.ok);
          const tip = its.map(it => 'R' + (r.r + 1) + ' ' + M.timer + ' ' + it.timer + ' · ' + it.title).join('\\n')
            + (g.items.length > its.length ? '\\n' + M.others.replace('{n}', g.items.length - its.length) : '');
          h += '<span class="tlm' + (ok ? ' ok' : '') + '" data-r=' + r.r + ' data-g=' + gi + ' data-c=' + c.k + ' style="left:' + pct(t) + '%;background:' + c.color + '" title="' + esc(tip) + '">'
            + (its.length > 1 ? '<span class=n>' + its.length + '</span>' : '') + '</span>';
        });
        h += '</div></div>';
      });
      if (!cats.length) h += '<div class=tlhint>' + esc(M.nocat) + '</div>';
      h += '</div></div></div>';
    });
    let ax = '';
    for (let s = 0; s <= dur; s += 10) ax += '<span style="left:' + pct(s) + '%">' + s + M.sec + '</span>';
    root.querySelector('.tlrows').innerHTML = h;
    root.querySelector('.tlaxis').innerHTML = ax;
    if (st.sel) {  // 選んでいたまとまりが、絞り込みのあとも残っていれば選び直す
      const keep = st.sel.ids;
      let found = null;
      Object.entries(G).forEach(([r, gs]) => gs.forEach((g, gi) => { if (!found && g.items.some(it => keep.includes(it.id))) found = [+r, gi]; }));
      if (found) select(st, found[0], found[1], false); else { st.sel = null; panel(st, null); }
    } else panel(st, null);
  }
  function panel(st, g){
    const p = st.root.querySelector('.tlpanel');
    if (!g) { p.innerHTML = '<div class=tlhint>' + esc(M.hint) + '</div>'; return; }
    p.innerHTML = g.items.map(it => {
      const c = st.cat[it.c];
      return '<div class="tlc' + (it.ok ? ' ok' : '') + '" style="border-left-color:' + c.color + '"><div class=h>'
        + it.jump + it.video.replace('<button class=vid', '<button class=vid data-tl="' + it.id + '"')
        + '<span class=tag style="background:' + c.color + '">' + esc(c.label) + '</span><b>' + esc(it.title) + '</b>'
        + '<span class=meta>R' + (it.r + 1) + ' ' + esc(M.timer) + ' ' + esc(it.timer) + '</span></div>'
        + (it.lines.length ? '<div class=d>' + it.lines.map(esc).join('<br>') + '</div>' : '')
        + (it.advice ? '<div class=a><b>' + esc(M.advice) + '</b> ' + esc(it.advice) + '</div>' : '')
        + '</div>';
    }).join('') + (g.items.length > 1 ? '<div class=tlhint>' + esc(M.together.replace('{n}', g.items.length)) + '</div>' : '');
  }
  function select(st, r, gi, play, cat){
    const g = (st.G[r] || [])[gi];
    if (!g) return;
    st.sel = {r, gi, ids: g.items.map(it => it.id)};
    st.root.querySelectorAll('.tlm').forEach(m => m.classList.toggle('sel', +m.dataset.r === r && +m.dataset.g === gi));
    st.root.querySelectorAll('.tlround').forEach((row, ri) => row.querySelectorAll('.tlband').forEach(b => {
      b.style.display = (st.D.rounds[ri].r === r && +b.dataset.g === gi) ? 'block' : 'none'; }));
    panel(st, g);
    if (play) {
      // 押した印の種類の場面から再生する
      const first = g.items.find(it => it.c === cat && it.video) || g.items.find(it => it.video);
      const b = first && st.root.querySelector('.tlpanel button.vid[data-tl="' + first.id + '"]');
      if (b) b.click(); else st.root.querySelector('.tlpanel').scrollIntoView({block: 'nearest'});
    }
  }
  // 動画の「次の場面・前の場面」: 絞り込みで見えている場面を時間順にたどる
  window.kcbTlStep = function(btn, d){
    const st = all.find(s => s.root.contains(btn)); if (!st) return null;
    const order = []; Object.keys(st.G).sort((a, b) => a - b).forEach(r => st.G[r].forEach((g, gi) => g.items.forEach(it => order.push([+r, gi, it]))));
    let i = order.findIndex(o => o[2].id === btn.dataset.tl);
    for (i += d; i >= 0 && i < order.length; i += d) {
      const [r, gi, it] = order[i];
      if (!it.video) continue;
      select(st, r, gi, false);
      return st.root.querySelector('.tlpanel button.vid[data-tl="' + it.id + '"]');
    }
    return null;
  };
  document.querySelectorAll('.tl').forEach(init);
})();
</script>
"""

TL_MSG = {
    "toggle": ("押すと表示・非表示を切り替え", "Click to show / hide"),
    "ok": ("成功した場面も表示", "Show successes too"),
    "timer": ("タイマー", "timer"),
    "sec": ("秒", "s"),
    "others": ("同じ時間に他の場面 {n} 件", "{n} more at the same time"),
    "together": ("この時間に {n} 件の場面があります", "{n} moments at this time"),
    "hint": ("印を押すと、その場面の動画を再生して原因と取るべき行動を表示します（同じ時間の場面はまとめて表示）。",
             "Click a marker to play that moment and see the cause and what to do (moments at the same time are shown together)."),
    "advice": ("取るべき行動:", "What to do:"),
    "nocat": ("表示する種類がありません（上のボタンで選んでください）", "No categories selected (use the buttons above)"),
}


def _timeline_html(sr, result: dict, idx: int) -> str:
    meta = result.get("round_meta") or {}
    items = timeline_items(sr, result)
    rounds = []
    for rno in sorted(meta):
        m = meta[rno]
        rounds.append({"r": rno, "dur": m["dur"], "hp": m["hp"], "hpmax": m["hpmax"]})
    for it in items:
        m = meta.get(it["r"])
        it["t"] = round((it.pop("st") - m["st0"]) / 60.0, 2) if m else 0.0
    data = {"me": sr.side, "rounds": rounds, "items": items,
            "cats": [{"k": k, "label": L(ja, en), "color": col, "tab": "atk" if k in TL_ATTACK_CATS else "def"} for k, ja, en, col in TL_CATS],
            "tabs": [{"k": k, "label": L(ja, en)} for k, ja, en in TL_TABS]}
    js = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    return (L(f"<h2>{html.escape(sr.name)}（{html.escape(sr.char)}）のタイムライン</h2>",
              f"<h2>{html.escape(sr.name)} ({html.escape(sr.char)}) timeline</h2>")
            + f"<div class=tl id=tl{idx}><div class=tlf></div><div class=tlrows></div><div class=tlaxis></div>"
            + "<div class=tllegend>" + L("灰色の線 = 体力（実線: 自分・点線: 相手）。上の白い線 = 同じ時間に複数の場面。",
                                         "Gray lines = health (solid: you, dashed: opponent). White bar on top = several moments at the same time.") + "</div>"
            + f"<div class=tlpanel></div><script type=application/json class=tldata>{js}</script></div>")


def _timeline_js() -> str:
    msg = {k: L(ja, en) for k, (ja, en) in TL_MSG.items()}
    return (f"<style>{TL_CSS}</style>" + TL_JS.replace("__TLMSG__", json.dumps(msg, ensure_ascii=False).replace("</", "<\\/"))
            .replace("__TLGROUP__", json.dumps(TL_GROUP_SECONDS)))


def render_html(result: dict) -> str:
    global _LIVE_REPORT, _VIDEO, _VIDEO_DAMAGE
    rep: Replay = result["replay"]
    info = rep.info
    live = is_live_capture(info)
    _LIVE_REPORT = live
    _VIDEO = result.get("video")
    if _VIDEO and _VIDEO.get("damage"):
        _VIDEO_DAMAGE = tuple(_VIDEO["damage"])
    chars = ",".join(str(int(c)) for c in (rep.char_id(0), rep.char_id(1)) if c is not None) if live or not _jump_replay_id(info) else ""
    rid = html.escape(str(info.get('replay_id') or ''))
    parts = [f"<!doctype html><html lang={LANG}><meta charset=utf-8><title>{APP_NAME} {rid}</title><style>{CSS}</style>"
             f"<body data-replay='{html.escape(_jump_replay_id(info), quote=True)}' data-chars='{chars}'"
             f" data-video='{html.escape(_VIDEO['src'], quote=True) if _VIDEO else ''}'>"
             f"<a class=back href='/'>{L('← レポート一覧に戻る', '← Back to report list')}</a> "
             f"<a class=back href='/trends'>{L('負け方の傾向・推移 →', 'Trends →')}</a>"]
    sep = L(" ／ ", " / ")
    parts.append(f"<h1>{APP_NAME}{L(' <span class=meta>確反見逃しチェック</span>', '')}</h1><div class=meta>{html.escape(rep.name(0))} vs {html.escape(rep.name(1))}"
                 f"{sep}{L('オンライン対戦中に記録', 'Recorded live (online match)') if live else L('リプレイID', 'Replay ID') + ' ' + html.escape(str(info.get('replay_id') or '-'))}{sep}{L('保存', 'Saved')} {html.escape(str(info.get('saved_at') or '-'))}"
                 f"{sep}{result['frame_count']} {L('フレーム', 'frames')}</div>")
    if live:
        parts.append("<div class=warn>" + L(
            "オンライン対戦中に記録したデータです。▶（場面へ移動）は、対戦履歴でこの試合のリプレイを開いてから押してください"
            "（キャラが違うリプレイでは移動しません。同じキャラ同士の別の試合は見分けられないので注意してください）。"
            "対戦中は両プレイヤーの名前が取れないため、両方を解析しています。"
            "通信の巻き戻し（ロールバック）で数フレームずれることがあり、リプレイで記録したときと結果が少し変わる場合があります。",
            "Recorded live during an online match. To use ▶ (jump to the moment), open this match's replay from the Battle Log first "
            "(it won't jump if the characters differ, but it can't tell apart another match with the same characters). "
            "Player names aren't available during the match, so both players are analyzed. "
            "Rollback can shift a few frames, so results may differ slightly from a replay recording.") + "</div>")
    if result.get("names_unknown"):
        parts.append("<div class=warn>" + L(
            "このリプレイでは、どちらがどのプレイヤーか確認できなかったため（対戦直後の結果画面から再生したときなど）、両プレイヤーを解析しています。"
            "バトルログからリプレイを開いて再生すると、自分の側だけを解析します。",
            "Couldn't confirm which player is which in this replay (e.g. played from the post-match result screen), so both players are analyzed. "
            "Play the replay from the Battle Log to analyze only your side.") + "</div>")
    if result["gap_ratio"] > 0.02 and live:
        parts.append("<div class=warn>⚠ " + L(f"フレームの取りこぼしが {result['gap_ratio']:.0%} あります（通信の遅れや処理落ち）。正確に見たい試合は、リプレイを再生して記録し直してください。",
                                              f"{result['gap_ratio']:.0%} of frames were dropped (lag or slowdown). For an exact result, play the replay and record it again.") + "</div>")
    elif result["gap_ratio"] > 0.02:
        parts.append("<div class=warn>⚠ " + L(f"フレームの取りこぼしが {result['gap_ratio']:.0%} あります。リプレイは等速で再生してください（早送りだと精度が落ちます）。",
                                              f"{result['gap_ratio']:.0%} of frames were dropped. Play replays at normal speed (fast-forward lowers accuracy).") + "</div>")
    if not result.get("has_boxes"):
        parts.append("<div class=warn>⚠ " + L("当たり判定のデータが無いため、距離は技の種類ごとの目安で判定しています（古いスクリプトで記録したデータか、読み取りに失敗しています）。"
                                              "「見逃し」の中に実際は届かない場面が含まれることがあります。",
                                              "No hitbox data, so distances are judged with rough per-move-type estimates (captured with an old script, or reading failed). "
                                              "Some \"Missed\" rows may not actually have reached.") + "</div>")
    if not result["act_st_known"]:
        parts.append("<div class=warn>⚠ " + L("行動状態の名前（act_st）が取得できなかったため、硬直の判定精度が落ちています。",
                                              "Action state names (act_st) were not captured, so recovery detection is less accurate.") + "</div>")

    for i, sr in enumerate(result["sides"]):
        parts.append(_timeline_html(sr, result, i))
    for sr in result["sides"]:
        evs = sr.events
        missed = [e for e in evs if e.outcome == "missed"]
        punished = [e for e in evs if e.outcome == "punished"]
        unverified = [e for e in evs if e.outcome == "unverified"]
        gap_evs = [e for e in evs if e.gap_outcome]
        gap_focus = [e for e in gap_evs if e.gap_outcome in ("interruptible", "crushed", "trap_crushed", "unverified", "interrupted")]
        interruptible = [e for e in gap_evs if e.gap_outcome in ("interruptible", "crushed", "interrupted")]
        min_adv = result.get("turn_min_advantage", TURN_MIN_ADVANTAGE)
        turn_evs = [e for e in evs if e.turn_outcome]
        turn_shown = turn_focus(turn_evs, min_adv)
        turn_could = [e for e in turn_shown if e.turn_outcome in ("missed", "lost")]
        turn_taken = [e for e in turn_evs if e.turn_outcome == "taken"]
        mashed = [e for e in evs if e.mash_outcome]
        chances = len(missed) + len(punished)
        parts.append(L(f"<h2>{html.escape(sr.name)}（{html.escape(sr.char)}）のガード後</h2>",
                       f"<h2>{html.escape(sr.name)} ({html.escape(sr.char)}) after blocking</h2>"))
        rate = f"{len(punished) / chances:.0%}" if chances else "-"
        parts.append("<div class=cards>"
                     f"<div class='card missed'><b>{len(missed)}</b>{L('見逃し', 'Missed')}</div>"
                     f"<div class='card punished'><b>{len(punished)}</b>{L('反撃成功', 'Punished')}</div>"
                     + (f"<div class='card unverified'><b>{len(unverified)}</b>{L('要確認', 'Needs check')}</div>" if unverified else "") +
                     f"<div class=card><b>{rate}</b>{L('確反成功率', 'Punish rate')}</div>"
                     f"<div class='card interruptible'><b>{len(interruptible)}</b>{L('割り込めた連携', 'Interruptible gaps')}</div>"
                     f"<div class='card turn'><b>{len(turn_could)}</b>{L('打ち返せた', 'Could take turn')}</div>"
                     f"<div class=card><b>{len(turn_taken)}</b>{L('打ち返し成功', 'Took your turn')}</div>"
                     f"<div class='card mash'><b>{len(mashed)}</b>{L('不利で暴れた', 'Mashed while minus')}</div>"
                     + (f"<div class='card read'><b>{sum(e.read_result == 'lost' for e in evs)}</b>{L('読み負け', 'Lost reads')}</div>" if any(e.read_kind for e in evs) else "")
                     + (f"<div class=card><b>{sum(r.outcome == 'missed' for r in reactions_shown(sr))}</b>{L('見てから間に合った', 'Reactable, missed')}</div>" if reactions_shown(sr) else "") +
                     f"<div class=card><b>{len(evs)}</b>{L('ガード回数', 'Blocks')}</div></div>")
        focus = sorted(missed + punished + unverified, key=lambda e: (e.round, e.stage_timer))
        if focus:
            parts.append(_event_rows(focus))
        else:
            parts.append(L("<p class=meta>確反ポイントは見つかりませんでした。</p>", "<p class=meta>No punish opportunities found.</p>"))
        parts.append(L("<h3>相手の連携の隙間</h3>", "<h3>Gaps in the opponent's pressure</h3>"))
        if gap_focus:
            parts.append(_gap_rows(sorted(gap_focus, key=lambda e: (e.round, e.stage_timer))))
        else:
            parts.append(L("<p class=meta>割り込めた隙間・暴れて潰された場面はありませんでした。</p>",
                           "<p class=meta>No interruptible gaps or mashed-into-trap moments.</p>"))
        if gap_evs:
            parts.append(L(f"<details><summary>連携の隙間すべて（{len(gap_evs)}件・フレームトラップを含む）</summary>",
                           f"<details><summary>All pressure gaps ({len(gap_evs)}, including frame traps)</summary>")
                         + f"{_gap_rows(sorted(gap_evs, key=lambda e: (e.round, e.stage_timer)))}</details>")
        parts.append(L(f"<h3>打ち返し（相手の連携が不利で終わったあと）</h3>",
                       f"<h3>Taking your turn (after the opponent's string ends minus)</h3>"))
        if turn_shown:
            parts.append(_turn_rows(sorted(turn_shown, key=lambda e: (e.round, e.stage_timer))))
        else:
            parts.append(L("<p class=meta>打ち返せたのに打ち返さなかった場面・打ち返して負けた場面はありませんでした。</p>",
                           "<p class=meta>No missed or lost chances to take your turn.</p>"))
        if turn_evs:
            parts.append(L(f"<details><summary>打ち返しの場面すべて（{len(turn_evs)}件・成功を含む）</summary>",
                           f"<details><summary>All turn-taking moments ({len(turn_evs)}, including successes)</summary>")
                         + f"{_turn_rows(sorted(turn_evs, key=lambda e: (e.round, e.stage_timer)))}</details>")
        parts.append(_read_section(sr))
        parts.append(_react_section(sr, result.get("reaction_tiers") or REACTION_FRAMES, live))
        parts.append(L("<h3>不利なのに暴れた（相手の番で技を出した）</h3>", "<h3>Mashing while minus (pressing on the opponent's turn)</h3>"))
        groups = mash_summary(evs)
        if groups:
            parts.append(L("<p class=meta>相手の技ごとの集計（ガードされても相手が有利な技です。覚えておくと暴れずに済みます）</p>",
                           "<p class=meta>By opponent move (these moves leave the opponent plus even when blocked; remember them and stop mashing)</p>")
                         + _mash_summary_table(groups))
            mrows = mash_rows_of(mashed)
            if mrows:
                parts.append(_mash_rows(sorted(mrows, key=lambda e: (e.round, e.stage_timer))))
        else:
            parts.append(L("<p class=meta>不利なのに暴れた場面はありませんでした。</p>", "<p class=meta>No mashing while minus.</p>"))
        all_groups = mash_summary(evs, include_zero=True)
        if all_groups:
            parts.append(L(f"<details><summary>相手有利で終わった技すべて（{len(all_groups)}技・暴れなかった技も含む）</summary>",
                           f"<details><summary>All moves that left you minus ({len(all_groups)}, including ones you didn't mash after)</summary>")
                         + _mash_summary_table(all_groups) + "</details>")
        parts.append(L(f"<details><summary>すべてのガード（{len(evs)}件・判定確認用）</summary>",
                       f"<details><summary>All blocks ({len(evs)}, for checking)</summary>") + f"{_event_rows(evs)}</details>")
        if sr.options or sr.learned:
            parts.append(_options_table(sr))
        if sr.hit_table:
            rows = "".join(
                f"<tr><td>#{aid}</td><td>{html.escape(r['name'] or '')}</td><td>{r['count']}</td>"
                f"<td>{r['max_distance']:.2f}</td><td>{'-' if r['min_action_frame'] is None else r['min_action_frame']}</td></tr>"
                for aid, r in sorted(sr.hit_table.items(), key=lambda kv: -kv[1]["count"])
            )
            parts.append(L("<details><summary>あなたの技が当たった距離（punish_config.json の reach_overrides 調整用）</summary>"
                           "<table><tr><th>ID</th><th>技名</th><th>回数</th><th>最大距離</th><th>接触時の最小フレーム(発生の目安)</th></tr>",
                           "<details><summary>Distances your moves connected at (for reach_overrides in punish_config.json)</summary>"
                           "<table><tr><th>ID</th><th>Move</th><th>Count</th><th>Max distance</th><th>Min frame at contact (≈startup)</th></tr>")
                         + f"{rows}</table></details>")
        parts.append(_attack_section(sr))
        parts.append(_oki_section(sr))
        parts.append(_damage_section(sr))
    parts.append(L("<p class=meta>フレーム = ガードを解いた瞬間に相手があと何F動けないか。距離は両者の中心間（2.0 ≒ トレモの1マス）。"
                 "要確認 = 実測済みの技では届かないが、まだ実測していない技なら届いたかもしれない場面。"
                 "隙間 = 相手が攻撃を続けたまま、ガード硬直が明けてから次の攻撃が当たるまでのF数（このリプレイで実際に出たタイミング）。"
                 "発生がこれ以下で届く技なら割り込めます。出し直し = キャンセルではなく、相手が一度動ける状態に戻ってから次の技を出した連携（小P刻み→中足など。隙間10Fまで）。"
                 "フレームトラップ = 隙間はあるが間に合う技がない（ガードが正解）。"
                 "打ち返し = 相手の連携が終わって自分が有利（確反は無い）なとき、相手の最速の通常技より先に当たって届く技を出せたか。"
                 "有利 a F・相手の最速技 o F なら、発生 a + o − 1 F 以下の技が先に当たります（相手の無敵技・パリィ・バックステップには負けることがあります）。"
                 "自分が有利なのに相手が技を出し直してきた場面も、隙間ではなく打ち返しの表に出します。"
                 "不利なのに暴れた = 相手の連携が相手有利（または五分）で終わったのに、ガード硬直が明けてから 6F（既定）以内に技を出した場面。"
                 "相手が動けるようになってすぐ最速の技を出していたら先に当たっていたものを数えます（届かない距離・五分での相打ちは数えません）。"
                 "潰された場面のうち連携の隙間の表に出ているものは、一覧には重ねず集計にだけ含めます。"
                 "SA は無敵のものが多いので数えません。昇龍拳などの無敵技での切り返しは正しい選択の場合があります。"
                 "攻め = 自分の技をガードさせたあとに被弾した場面。確反を取られた（ガードされると確反がある技）・"
                 "連携に割り込まれた（キャンセルで続けた連携の隙間）・出し直しが間に合わなかった（有利・五分から 10F（既定）以内に出し直した技が負けた）・"
                 "不利で技を振った（自分が不利なのに 6F（既定）以内に技を出して負けた）。フレームは自分から見た有利F、ダメージはそのコンボで受けたダメージです。"
                 "被弾しなかった場面は出しません。相手の無敵技で割り込まれた場面も含みます。"
                 "▶ を押すと、再生中のSF6のリプレイがその場面の少し手前へ移動します（watch で開いたときだけ）。</p>",
                 "<p class=meta>Frames = how many frames the opponent still can't act when your blockstun ends. Distance is center-to-center "
                 "(2.0 ≈ one Training Mode grid square). Needs check = your measured moves don't reach, but a move you haven't measured yet might have. "
                 "Gap = frames from the end of your blockstun until the opponent's next attack connects (as it happened in this replay); a move with "
                 "startup up to that which reaches would have interrupted. Re-press = the opponent recovered and pressed the next move instead of "
                 "cancelling (e.g. jab, jab → crouching MK; gaps up to 10F). Frame trap = there is a gap but no move is fast enough (blocking is correct). "
                 "Taking your turn = after the opponent's string ends and you are plus (but have no punish), whether you pressed a move that reaches and "
                 "beats the opponent's fastest normal. At +a with the opponent's fastest move at o F, moves with startup ≤ a + o − 1 win "
                 "(invincible moves, parries and backdashes can still beat them). Re-pressed strings while you are plus appear here instead of in the gaps table. "
                 "Mashing while minus = the opponent's string ended with them plus (or even) and you pressed within 6F (default) after blockstun. Counted only when "
                 "the opponent's fastest move, pressed as soon as they could act, would have hit first (out of range and trades at even are not counted). "
                 "Moments already shown in the gaps table are counted in the summary but not listed again. Supers are not counted (many are invincible); "
                 "reversals with invincible moves such as Shoryuken can be the right choice. "
                 "Offense = moments where you got hit after the opponent blocked your attack: Got punished (the move is punishable on block), "
                 "String interrupted (a gap in a cancelled string), Follow-up too slow (you were plus or even and re-pressed within 10F (default), but lost), "
                 "Pressed while minus (you were minus and pressed within 6F (default), and lost). Frames are from your side; damage is the combo you took. "
                 "Moments where you didn't get hit are not listed. Interrupts with invincible moves are included. "
                 "Press ▶ to jump the replay running in SF6 to just before that moment (only in reports opened through the watcher).</p>")
                 + f"<p class=meta>{APP_NAME} v{__version__}</p>")
    parts.append(_jump_js())
    parts.append(_timeline_js())
    parts.append(_newreport_js(False))
    if _VIDEO:
        parts.append(_video_player_html(_VIDEO))
    parts.append("</body></html>")
    return "".join(parts)


# ---------------------------------------------------------------------------
# 動画（watch が ffmpeg で画面を録画し、レポートの 🎬 で場面を再生する）
#   記録スクリプトが sf6punish_video.json に試合の始まり・終わりを書く → ここで ffmpeg を起動・停止する。
#   ffmpeg が出す「録画の最初のフレームの時刻」と、記録の各フレームの時刻（wall_ms）を突き合わせて、
#   レポートの各場面が動画の何秒目かを決める。
# ---------------------------------------------------------------------------

VIDEO_STATE_FILE = "sf6punish_video.json"
VIDEO_SESSION = re.compile(r"^[0-9A-Za-z_]{1,48}$")
VIDEO_FILE_NAME = re.compile(r"^[0-9A-Za-z_]{1,48}\.mp4$")
VIDEO_DEFAULTS = {
    "enabled": False,          # 録画する
    "ffmpeg": "",              # ffmpeg.exe の場所（空なら tools/ffmpeg.exe → PATH の順に探す）
    "capture": "window",       # window = SF6 のウィンドウだけ（ffmpeg 8 以降。使えなければモニター全体）/ monitor = モニター全体
    "window_exe": "StreetFighter6",  # 録画するウィンドウの実行ファイル名（先頭一致・大文字小文字を区別しない）
    "monitor": 0,              # モニター全体を録画するときのモニターの番号（0 = メイン）
    "clips": True,             # true = 解析した場面の前後だけ残す（試合全体の動画は消す）/ false = 試合全体を残す
    "fps": 60,
    "quality": 28,             # 小さいほど高画質・大きいファイル（目安 20〜32）
    "encoder": "auto",         # auto / nvenc / amf / qsv / x264
    "sources": ["replay", "online"],  # 録画する試合（replay = リプレイ再生, online = オンライン対戦（Live 版）, offline = CPU戦・トレモなど）
    "keep": 30,                # 残す動画の数（古いものから消す。0 = 消さない）
    "max_minutes": 15,         # 1試合の録画の上限（分）
    "offset_ms": 50,           # 画面に出るまでの遅れの補正（ミリ秒）
    "lead_seconds": 1.5,       # 🎬 で場面の何秒前から再生するか
    "after_seconds": 2.5,      # 場面の何秒後まで再生するか
    "damage_lead_seconds": 2.0,   # 被弾の場面は何秒前から
    "damage_after_seconds": 2.0,  # 被弾の場面は何秒後まで
}


def video_config(cfg: dict) -> dict:
    v = dict(VIDEO_DEFAULTS)
    user = cfg.get("video")
    if isinstance(user, dict):
        v.update({k: val for k, val in user.items() if not k.startswith("_")})
    return v


def video_dir_of(report_dir: str) -> str:
    return os.path.join(report_dir, "videos")


def load_video_meta(video_dir: str, session) -> dict | None:
    if not isinstance(session, str) or not VIDEO_SESSION.match(session):
        return None
    try:
        with open(os.path.join(video_dir, session + ".json"), encoding="utf-8") as f:
            meta = json.load(f)
    except (OSError, ValueError):
        return None
    start = meta.get("start") if isinstance(meta, dict) else None
    if isinstance(start, bool) or not isinstance(start, (int, float)) or not VIDEO_FILE_NAME.match(str(meta.get("file") or "")):
        return None
    return meta


def _valid_clips(meta: dict) -> list | None:
    clips = meta.get("clips")
    if not isinstance(clips, list):
        return None
    out = []
    for c in clips:
        if (isinstance(c, dict) and VIDEO_FILE_NAME.match(str(c.get("file") or ""))
                and all(isinstance(c.get(k), (int, float)) and not isinstance(c.get(k), bool) for k in ("start", "end"))):
            out.append({"file": c["file"], "start": float(c["start"]), "end": float(c["end"])})
    return out


def video_times(rep: Replay, meta: dict, vcfg: dict) -> dict:
    """各フレーム（ラウンド, stage_timer）が、試合全体の録画の何秒目か。"""
    shift = float(vcfg.get("offset_ms") or 0) / 1000.0 - float(meta["start"])
    times = {}
    # 試合開始前の演出の途中で stage_timer が 0 に戻ることがあり、同じ（ラウンド, stage_timer）が2回出てくる。
    # 場面はすべて操作可能なフレーム（split_rounds）から取っているので、そちらの時刻を優先する
    for live in (True, False):
        for f in rep.frames:
            if f.wall is not None and (f.fight_st == LIVE_FIGHT_ST) == live:
                times.setdefault((f.round, f.stage_timer), f.wall + shift)
    return times


def video_for_report(rep: Replay, video_dir: str, cfg: dict) -> dict | None:
    """このレポートの試合の動画と、各フレームが動画の何秒目か。動画が無ければ None。
    場面だけ切り出してあれば clips（試合全体の録画での開始・終了の秒）から、その場面を含むものを使う。"""
    meta = load_video_meta(video_dir, rep.info.get("video_session"))
    if meta is None:
        return None
    vcfg = video_config(cfg)
    times = video_times(rep, meta, vcfg)
    clips = _valid_clips(meta)
    full = meta["file"] if os.path.isfile(os.path.join(video_dir, meta["file"])) or clips is None else None
    if not times or (not clips and not full):
        return None
    return {"src": "videos/" + meta["file"], "full": full, "clips": clips or [], "times": times,
            "lead": float(vcfg.get("lead_seconds", 1.5)), "after": float(vcfg.get("after_seconds", 2.5)),
            "damage": (float(vcfg.get("damage_lead_seconds", 2.0)), float(vcfg.get("damage_after_seconds", 2.0))),
            "fps": int(vcfg.get("fps") or 60)}


def video_target(video: dict, t: float):
    """試合全体の録画の t 秒目を再生するファイルと、そのファイルでの秒。無ければ None。"""
    best = None
    for c in video["clips"]:
        if c["start"] <= t <= c["end"]:
            room = min(t - c["start"], c["end"] - t)
            if best is None or room > best[0]:
                best = (room, c)
    if best:
        return "videos/" + best[1]["file"], t - best[1]["start"]
    if video.get("full"):
        return "videos/" + video["full"], t
    return None


def video_focus_keys(result: dict) -> set:
    """動画を残す場面（レポートの表に出る場面。「すべてのガード」だけに出る場面は含めない）。"""
    keys = set()
    for sr in result["sides"]:
        for e in sr.events:
            if e.outcome in ("missed", "punished", "unverified") or e.gap_outcome or e.turn_outcome or e.mash_outcome:
                keys.add((e.round, e.stage_timer))
        for e in getattr(sr, "attack_events", ()):
            keys.add((e.round, attack_st(e)))
        for r in reactions_shown(sr):
            keys.add((r.round, r.stage_timer))
        for o in getattr(sr, "oki_events", ()):
            keys.add((o.round, o.jump_st))
    return keys


def damage_focus_keys(result: dict) -> set:
    """被弾の場面（前後 damage_lead_seconds / damage_after_seconds 秒を残す）。"""
    return {(d.round, d.stage_timer) for sr in result["sides"] for d in getattr(sr, "damage_events", ())}


def clip_ranges(times: list, lead: float, after: float) -> list:
    """場面の時刻（秒）から、残す範囲 [(始め, 終わり)] を作る。キーフレーム（0.5秒ごと）の分だけ余裕を持たせ、近いものはつなげる。
    times の要素は秒か、(秒, その場面の lead, after)。"""
    norm = [t if isinstance(t, tuple) else (t, lead, after) for t in times]
    spans = sorted((max(0.0, t - a - 0.7), t + b + 0.6) for t, a, b in norm if t >= 0)
    merged = []
    for a, b in spans:
        if merged and a - merged[-1][1] < 1.5:
            merged[-1] = (merged[-1][0], max(merged[-1][1], b))
        else:
            merged.append((a, b))
    return merged


def cut_clips(ffmpeg: str, video_dir: str, session: str, ranges: list) -> list | None:
    """試合全体の録画（session.mp4）から ranges の部分だけを、再エンコードせずに切り出す。
    ffmpeg の segment で範囲の境目ごとに分割し（キーフレームで切れる。実際の境目は一覧ファイルに出る）、範囲内の部分だけ残す。"""
    full = os.path.join(video_dir, session + ".mp4")
    if not ranges or not os.path.isfile(full):
        return [] if os.path.isfile(full) else None
    cuts = sorted({round(x, 3) for a, b in ranges for x in (a, b) if x > 0.05})
    listing = os.path.join(video_dir, session + "_parts.csv")
    pattern = os.path.join(video_dir, session + "_p%03d.mp4")
    cmd = [ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", full, "-map", "0", "-c", "copy",
           "-f", "segment", "-segment_times", ",".join(f"{x:.3f}" for x in cuts), "-reset_timestamps", "1",
           "-segment_format", "mp4", "-segment_format_options", "movflags=+faststart",
           "-segment_list", listing, "-segment_list_type", "csv", pattern]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=300, creationflags=_popen_flags())
        lines = open(listing, encoding="utf-8").read().splitlines() if r.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired):
        lines = None
    parts = []
    for line in lines or []:
        bits = line.rsplit(",", 2)
        if len(bits) == 3:
            try:
                parts.append((os.path.basename(bits[0]), float(bits[1]), float(bits[2])))
            except ValueError:
                pass
    clips = []
    for name, a, b in parts:
        path = os.path.join(video_dir, name)
        mid = (a + b) / 2
        if lines is not None and any(ra <= mid <= rb for ra, rb in ranges):
            new = f"{session}_c{len(clips) + 1:02d}.mp4"
            os.replace(path, os.path.join(video_dir, new))
            clips.append({"file": new, "start": a, "end": b})
        else:
            try:
                os.remove(path)
            except OSError:
                pass
    try:
        os.remove(listing)
    except OSError:
        pass
    return clips if lines is not None else None


def prepare_video(result: dict, video_dir: str, cfg: dict) -> dict | None:
    """レポートを作るときに呼ぶ。録画が仕上がっていて、まだ切り出していなければ場面の前後だけ残す。"""
    rep: Replay = result["replay"]
    session = rep.info.get("video_session")
    meta = load_video_meta(video_dir, session)
    vcfg = video_config(cfg)
    if meta and vcfg.get("clips") and meta.get("status") == "ready" and meta.get("clips") is None:
        ffmpeg = find_ffmpeg(vcfg)
        times = video_times(rep, meta, vcfg)
        wanted = [times[k] for k in video_focus_keys(result) if k in times]
        dl, da = float(vcfg.get("damage_lead_seconds", 2.0)), float(vcfg.get("damage_after_seconds", 2.0))
        wanted += [(times[k], dl, da) for k in damage_focus_keys(result) if k in times]
        ranges = clip_ranges(wanted, float(vcfg.get("lead_seconds", 1.5)), float(vcfg.get("after_seconds", 2.5)))
        clips = cut_clips(ffmpeg, video_dir, session, ranges) if ffmpeg else None
        if clips is not None:
            meta["clips"] = clips
            path = os.path.join(video_dir, session + ".json")
            with open(path + ".tmp", "w", encoding="utf-8") as f:
                json.dump(meta, f, ensure_ascii=False)
            os.replace(path + ".tmp", path)
            try:
                os.remove(os.path.join(video_dir, meta["file"]))  # 試合全体の録画は消す
            except OSError:
                pass
    return video_for_report(rep, video_dir, cfg)


VIDEO_SESSION_IN_CAPTURE = re.compile(r'"video_session"\s*:\s*"([0-9A-Za-z_]{1,48})"')


def wait_video_ready(video_dir: str, capture_path: str, timeout: float = 60.0) -> None:
    """記録に対応する録画が仕上がる（mp4 への変換が終わる）まで待つ。録画が無ければすぐ戻る。"""
    try:
        with open(capture_path, encoding="utf-8", errors="replace") as f:
            m = VIDEO_SESSION_IN_CAPTURE.search(f.read())
    except OSError:
        return
    if not m:
        return
    end = time.time() + timeout
    while time.time() < end:
        try:
            with open(os.path.join(video_dir, m.group(1) + ".json"), encoding="utf-8") as f:
                status = json.load(f).get("status")
        except (OSError, ValueError, AttributeError):
            return
        if status not in ("recording", "processing"):
            return
        time.sleep(0.5)


_VIDEO: dict | None = None  # 描画中のレポートの動画（video_for_report の戻り値）


_VIDEO_DAMAGE = (2.0, 2.0)  # 被弾の場面は前後何秒を再生するか（video.damage_lead_seconds / damage_after_seconds）


def _video_button(ev, st: int | None = None, lead: float | None = None, after: float | None = None,
                  title: str | None = None, note: str | None = None) -> str:
    """🎬。lead / after を渡すと、その場面だけ再生する範囲を変える。title / note は動画の上に出す説明。"""
    if not _VIDEO:
        return ""
    t = _VIDEO["times"].get((ev.round, ev.stage_timer if st is None else st))
    target = video_target(_VIDEO, t) if t is not None and t >= 0 else None
    if target is None:
        return ""
    src, local = target
    extra = ""
    if lead is not None:
        extra += f" data-lead={float(lead):.2f}"
    if after is not None:
        extra += f" data-after={float(after):.2f}"
    if title:
        extra += f" data-title='{html.escape(title, quote=True)}'"
    if note:
        extra += f" data-note='{html.escape(note, quote=True)}'"
    return (f"<button class=vid title='{L('録画でこの場面を再生', 'Play this moment from the recording')}' "
            f"data-src='{html.escape(src, quote=True)}' data-vt={local:.3f}{extra}>🎬</button>")


VIDEO_CSS = """
button.vid{background:#4a2b5e;color:#fff;border:0;border-radius:4px;padding:2px 6px;cursor:pointer;margin-left:4px}
button.vid:hover{background:#6a3d86}
#vmodal{position:fixed;inset:0;background:rgba(0,0,0,.78);display:none;align-items:center;justify-content:center;z-index:50}
#vmodal.open{display:flex}
#vmodal .vbox{background:#171a21;border:1px solid #334;border-radius:10px;padding:12px;width:min(1280px,96vw)}
#vmodal .vhead{display:flex;justify-content:space-between;gap:12px;margin-bottom:8px;font-size:14px}
#vmodal video{width:100%;max-height:72vh;background:#000;border-radius:6px;display:block}
#vmodal .vbar{position:relative;height:8px;background:#2a2f3a;border-radius:4px;margin:8px 0;cursor:pointer}
#vmodal .vbar i{position:absolute;top:0;bottom:0;left:0;background:#3a6491;border-radius:4px}
#vmodal .vbar b{position:absolute;top:-4px;bottom:-4px;width:3px;background:#ff5c5c}
#vmodal .vctl{display:flex;flex-wrap:wrap;gap:6px;align-items:center;font-size:13px}
#vmodal .vctl button,#vmodal .vctl select{background:#262b35;color:#ddd;border:1px solid #445;border-radius:4px;padding:3px 8px;cursor:pointer}
#vmodal .vctl button:hover{background:#323846}
#vmodal #vpos{font-family:monospace;min-width:9em;display:inline-block;text-align:center;padding:2px 6px;border-radius:4px;background:#222}
#vmodal #vpos.at{background:#7a2020;color:#fff}
#vmodal .vhelp{color:#89a;font-size:12px;margin-top:6px}
#vmodal .verr{color:#ff9a9a;margin:6px 0;display:none}
#vmodal .vnote{color:#dfe3ea;background:#222733;border-radius:6px;padding:6px 10px;margin:0 0 8px;font-size:13px;display:none}
"""

VIDEO_JS = """
<script>
(function(){
  const M = __VMSG__, CFG = __VCFG__;
  if (!document.body.dataset.video) return;
  const modal = document.getElementById('vmodal'), v = document.getElementById('vplayer');
  const pos = document.getElementById('vpos'), title = document.getElementById('vtitle'), err = document.getElementById('verr');
  const note = document.getElementById('vnote');
  const bar = document.getElementById('vbar'), fill = bar.querySelector('i'), mark = bar.querySelector('b');
  const ofsEl = document.getElementById('vofs'), speed = document.getElementById('vspeed'), loop = document.getElementById('vloop');
  const FPS = CFG.fps, KEY = 'kcb_video_offset';
  let ofs = parseInt(localStorage.getItem(KEY) || '0', 10) || 0;   // ずれ補正（フレーム）
  let cur = null, a = 0, b = 0, raf = 0;
  const at = () => +cur.dataset.vt + ofs / FPS;
  function showOfs(){ ofsEl.textContent = (ofs > 0 ? '+' : '') + ofs + 'F'; }
  function rowText(btn){
    if (btn.dataset.title) return btn.dataset.title;
    const tr = btn.closest('tr');
    return tr ? [...tr.cells].slice(1, 6).map(c => c.textContent.trim()).filter(Boolean).join('  ·  ') : '';
  }
  function draw(){
    if (!cur) return;
    const t = v.currentTime, f = Math.round((t - at()) * FPS);
    pos.textContent = f === 0 ? M.now : (f < 0 ? M.before.replace('{n}', -f) : M.after.replace('{n}', f));
    pos.classList.toggle('at', Math.abs(f) <= 2);
    const span = Math.max(0.001, b - a);
    fill.style.width = Math.min(100, Math.max(0, (t - a) / span * 100)) + '%';
    mark.style.left = Math.min(100, Math.max(0, (at() - a) / span * 100)) + '%';
    if (!v.paused && t >= b) {
      if (loop.checked) v.currentTime = a; else v.pause();
    }
    raf = requestAnimationFrame(draw);
  }
  function clip(play){
    const lead = cur.dataset.lead ? +cur.dataset.lead : CFG.lead, after = cur.dataset.after ? +cur.dataset.after : CFG.after;
    a = Math.max(0, at() - lead); b = at() + after;
    if (v.duration) b = Math.min(b, v.duration - 0.02);
    v.currentTime = a;
    if (play) v.play().catch(() => {});
  }
  function open(btn){
    cur = btn; err.style.display = 'none';
    title.textContent = rowText(btn);
    note.textContent = btn.dataset.note || ''; note.style.display = btn.dataset.note ? 'block' : 'none';
    modal.classList.add('open');
    if (v.getAttribute('src') !== btn.dataset.src) {  // 場面ごとに切り出したファイル
      v.setAttribute('src', btn.dataset.src);
      v.addEventListener('loadedmetadata', () => { v.playbackRate = +speed.value; clip(true); }, {once: true});
    } else {
      v.playbackRate = +speed.value;
      if (v.readyState >= 1) clip(true); else v.addEventListener('loadedmetadata', () => clip(true), {once: true});
    }
    cancelAnimationFrame(raf); raf = requestAnimationFrame(draw);
  }
  function close(){ v.pause(); modal.classList.remove('open'); cancelAnimationFrame(raf); cur = null; }
  function step(n){ v.pause(); v.currentTime = Math.max(0, v.currentTime + n / FPS); }
  function sibling(d){
    if (cur.dataset.tl && window.kcbTlStep) { const nb = window.kcbTlStep(cur, d); if (nb) open(nb); return; }
    const list = [...(cur.closest('table') || document).querySelectorAll('button.vid')];
    const i = list.indexOf(cur) + d;
    if (i >= 0 && i < list.length) open(list[i]);
  }
  v.addEventListener('error', () => { err.textContent = M.notready; err.style.display = 'block'; });
  document.addEventListener('click', ev => {
    const btn = ev.target.closest('button.vid');
    if (btn) return open(btn);
    if (!cur) return;
    if (ev.target === modal) return close();
    const act = ev.target.closest('[data-va]');
    if (!act) return;
    const k = act.dataset.va;
    if (k === 'close') close();
    else if (k === 'replay') clip(true);
    else if (k === 'play') v.paused ? v.play() : v.pause();
    else if (k === 'back') step(-1);
    else if (k === 'fwd') step(1);
    else if (k === 'prev') sibling(-1);
    else if (k === 'next') sibling(1);
    else if (k === 'retry') { err.style.display = 'none'; v.load(); v.addEventListener('loadedmetadata', () => clip(true), {once: true}); }
    else if (k === 'ofs-' || k === 'ofs+') { ofs += k === 'ofs+' ? 1 : -1; localStorage.setItem(KEY, ofs); showOfs(); }
  });
  bar.addEventListener('click', ev => {
    const r = bar.getBoundingClientRect();
    v.currentTime = a + (b - a) * (ev.clientX - r.left) / r.width;
  });
  speed.addEventListener('change', () => { v.playbackRate = +speed.value; });
  document.addEventListener('keydown', ev => {
    if (!cur || ev.target.tagName === 'SELECT') return;
    const k = ev.key;
    if (k === 'Escape') close();
    else if (k === ' ') { ev.preventDefault(); v.paused ? v.play() : v.pause(); }
    else if (k === 'ArrowLeft' || k === ',') { ev.preventDefault(); step(-1); }
    else if (k === 'ArrowRight' || k === '.') { ev.preventDefault(); step(1); }
    else if (k === 'r' || k === 'R') clip(true);
    else if (k === 'n' || k === 'N') sibling(1);
    else if (k === 'p' || k === 'P') sibling(-1);
    else if (k === '1' || k === '2' || k === '3') { speed.value = {'1': '0.25', '2': '0.5', '3': '1'}[k]; v.playbackRate = +speed.value; }
    else return;
  });
  showOfs();
})();
</script>
"""

VIDEO_MSG = {
    "now": ("▶ この場面", "▶ this moment"),
    "before": ("場面の {n}F 前", "{n}F before"),
    "after": ("場面の {n}F 後", "{n}F after"),
    "notready": ("動画を読み込めません。録画の仕上げ中かもしれません（試合の直後は数秒かかります）。少し待ってから「読み込み直す」を押してください。"
                 "動画を消した場合（punish_config.json の video.keep）は再生できません。",
                 "Could not load the video. It may still be finishing (takes a few seconds right after the match); wait and press Reload. "
                 "Videos deleted by video.keep in punish_config.json can't be played."),
}


def _video_player_html(video: dict) -> str:
    msg = {k: L(ja, en) for k, (ja, en) in VIDEO_MSG.items()}
    cfg = {"fps": video["fps"], "lead": video["lead"], "after": video["after"]}
    js = (VIDEO_JS.replace("__VMSG__", json.dumps(msg, ensure_ascii=False).replace("</", "<\\/"))
          .replace("__VCFG__", json.dumps(cfg)))
    keys = L("Space 再生/停止 ・ ← → 1F送り ・ R もう一度 ・ 1 / 2 / 3 速度 0.25 / 0.5 / 1 ・ N / P 次・前の場面 ・ Esc 閉じる",
             "Space play/pause · ← → step 1F · R replay · 1 / 2 / 3 speed 0.25 / 0.5 / 1 · N / P next / previous · Esc close")
    speeds = "".join(f"<option value={x}{' selected' if x == '1' else ''}>{x}x</option>" for x in ("0.25", "0.5", "1"))
    return (f"<style>{VIDEO_CSS}</style><div id=vmodal><div class=vbox>"
            f"<div class=vhead><span id=vtitle></span><button data-va=close style='background:none;border:0;color:#ccc;font-size:18px;cursor:pointer'>✕</button></div>"
            f"<div id=vnote class=vnote></div>"
            f"<video id=vplayer preload=metadata playsinline></video>"
            f"<div id=verr class=verr></div>"
            f"<div id=vbar class=vbar title='{L('クリックで移動（赤線が場面）', 'Click to seek (red line = the moment)')}'><i></i><b></b></div>"
            f"<div class=vctl>"
            f"<button data-va=replay>⟲ {L('もう一度', 'Replay')}</button>"
            f"<button data-va=play>⏯</button>"
            f"<button data-va=back>◀ 1F</button><button data-va=fwd>1F ▶</button>"
            f"<span id=vpos></span>"
            f"{L('速度', 'Speed')} <select id=vspeed>{speeds}</select>"
            f"<label><input type=checkbox id=vloop checked> {L('繰り返す', 'Loop')}</label>"
            f"<span title='{L('動画が場面とずれているときに調整（全レポート共通で保存）', 'Adjust if the video is out of sync with the moment (saved for all reports)')}'>"
            f"{L('ずれ補正', 'Sync')} <button data-va=ofs->−</button> <span id=vofs>0F</span> <button data-va=ofs+>+</button></span>"
            f"<button data-va=prev>← {L('前の場面', 'Previous')}</button><button data-va=next>{L('次の場面', 'Next')} →</button>"
            f"<button data-va=retry>{L('読み込み直す', 'Reload')}</button>"
            f"</div><div class=vhelp>{keys}</div>"
            f"</div></div>{js}")


# ---- 録画（watch） ----

def find_ffmpeg(vcfg: dict) -> str | None:
    cands = []
    if vcfg.get("ffmpeg"):
        cands.append(str(vcfg["ffmpeg"]))
    cands += [os.path.join(HERE, "..", "tools", "ffmpeg.exe"), os.path.join(HERE, "ffmpeg.exe")]
    for c in cands:
        if os.path.isfile(c):
            return os.path.abspath(c)
    return shutil.which("ffmpeg")


COLOR_TAGS = "setparams=colorspace=bt709:color_primaries=bt709:color_trc=bt709:range=tv"


def capture_sources(vcfg: dict) -> list:
    """[(名前, 録画元のフィルタ)]。前から順に試す。window は SF6 のウィンドウだけ（Windows Graphics Capture。ffmpeg 8 以降）、
    monitor はモニター全体（Desktop Duplication。ffmpeg 6 以降）。"""
    fps = int(vcfg.get("fps") or 60)
    monitor = ("monitor", f"ddagrab=output_idx={int(vcfg.get('monitor') or 0)}:framerate={fps}")
    exe = str(vcfg.get("window_exe") or "")
    if str(vcfg.get("capture") or "window").lower() == "window" and re.fullmatch(r"[0-9A-Za-z_ -]{1,64}", exe):
        return [("window", f"gfxcapture=window_exe=(?i)^{exe}:capture_cursor=0:max_framerate={fps}"), monitor]
    return [monitor]


def video_encoders(vcfg: dict) -> list:
    """[(名前, 録画元のあとに付けるフィルタ, エンコードの引数)]。GPU のエンコーダーを先に試す。"""
    fps = int(vcfg.get("fps") or 60)
    q, g = str(int(vcfg.get("quality") or 28)), str(max(1, fps // 2))  # キーフレームは0.5秒ごと（シーク・切り出しを細かく）
    return [
        ("nvenc", f",{COLOR_TAGS}", ["-c:v", "h264_nvenc", "-preset", "p4", "-rc", "vbr", "-cq", q, "-b:v", "0", "-g", g]),
        ("amf", f",{COLOR_TAGS}", ["-c:v", "h264_amf", "-rc", "cqp", "-qp_i", q, "-qp_p", q, "-g", g]),
        ("qsv", f",{COLOR_TAGS},hwmap=derive_device=qsv,format=qsv", ["-c:v", "h264_qsv", "-global_quality", q, "-g", g]),
        ("x264", ",hwdownload,format=bgra,scale=-2:720:out_color_matrix=bt709:out_range=tv,format=yuv420p",
         ["-c:v", "libx264", "-preset", "veryfast", "-crf", q, "-g", g,
          "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv"]),
    ]


def _popen_flags() -> int:
    if os.name != "nt":
        return 0
    return getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)


def detect_encoder(ffmpeg: str, vcfg: dict):
    """使えるエンコーダーを短く試して選ぶ（SF6 が起動していなくても試せるようにモニター全体で）。
    (名前, フィルタ, 引数) か、使えなければ (None, 理由)。"""
    want = str(vcfg.get("encoder") or "auto").lower()
    errors = []
    test_src = capture_sources({**vcfg, "capture": "monitor"})[0][1]
    for name, vf, enc in video_encoders(vcfg):
        if want != "auto" and name != want:
            continue
        cmd = [ffmpeg, "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", test_src + vf, "-frames:v", "3"] + enc + ["-f", "null", "-"]
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=30, creationflags=_popen_flags())
        except (OSError, subprocess.TimeoutExpired) as e:
            errors.append(f"{name}: {e}")
            continue
        if r.returncode == 0:
            return name, vf, enc
        errors.append(f"{name}: {(r.stderr or '').strip().splitlines()[-1:] or r.returncode}")
    return None, "; ".join(errors) or want


class _KillOnClose:
    """watch が終了（黒い画面を閉じた場合も）したら ffmpeg も終わらせる（Windows のジョブオブジェクト）。"""

    def __init__(self):
        self.job = None
        if os.name != "nt":
            return
        try:
            import ctypes
            from ctypes import wintypes
            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            k32.CreateJobObjectW.restype = wintypes.HANDLE
            k32.OpenProcess.restype = wintypes.HANDLE

            class LIMIT(ctypes.Structure):
                _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                            ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                            ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                            ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD), ("SchedulingClass", wintypes.DWORD)]

            class IO(ctypes.Structure):
                _fields_ = [(n, ctypes.c_uint64) for n in ("r", "w", "o", "rb", "wb", "ob")]

            class EXT(ctypes.Structure):
                _fields_ = [("Basic", LIMIT), ("Io", IO), ("ProcessMemoryLimit", ctypes.c_size_t),
                            ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
                            ("PeakJobMemoryUsed", ctypes.c_size_t)]

            job = k32.CreateJobObjectW(None, None)
            info = EXT()
            info.Basic.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            if job and k32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)):
                self.job, self.k32 = job, k32
        except Exception:
            self.job = None

    def add(self, proc) -> None:
        if not self.job:
            return
        try:
            h = self.k32.OpenProcess(0x0101, False, proc.pid)  # PROCESS_SET_QUOTA | PROCESS_TERMINATE
            if h:
                self.k32.AssignProcessToJobObject(self.job, h)
                self.k32.CloseHandle(h)
        except Exception:
            pass


START_LINE = re.compile(r"start: (\d{9,}\.\d+)")


class VideoRecorder:
    """記録スクリプトの合図（sf6punish_video.json）を見て ffmpeg で録画する。"""

    def __init__(self, data_dir: str, video_dir: str, vcfg: dict, ffmpeg: str, encoder: tuple, log=print):
        self.data_dir, self.video_dir, self.vcfg, self.ffmpeg, self.log = data_dir, video_dir, vcfg, ffmpeg, log
        self.enc_name, self.vf, self.enc_args = encoder
        self.capture = capture_sources(vcfg)   # 録画元。前から順に試す
        self.capture_idx = 0
        self.sources = set(vcfg.get("sources") or [])
        self.proc = None
        self.session = None
        self.kind = None
        self.started = 0.0
        self.done = set()       # 終わったセッション（同じ合図で録り直さない）
        self.stderr_tail = []
        self.killer = _KillOnClose()
        self.lock = threading.Lock()
        os.makedirs(video_dir, exist_ok=True)
        self._cleanup_leftovers()

    # ファイル
    def _path(self, session: str, ext: str) -> str:
        return os.path.join(self.video_dir, session + ext)

    def _write_meta(self, sid: str, **kw) -> None:
        path = self._path(sid, ".json")
        try:
            with open(path, encoding="utf-8") as f:
                meta = json.load(f)
        except (OSError, ValueError):
            meta = {}
        meta.update(kw)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(meta, f, ensure_ascii=False)
        os.replace(tmp, path)

    def _remove(self, session: str) -> None:
        paths = [self._path(session, ext) for ext in (".mkv", ".mp4", ".json", "_parts.csv")]
        paths += glob.glob(os.path.join(self.video_dir, session + "_[cp][0-9]*.mp4"))  # 切り出した場面
        for path in paths:
            try:
                os.remove(path)
            except OSError:
                pass

    def _cleanup_leftovers(self) -> None:
        """前回 watch が途中で終わったときの録画途中のファイルを消す。"""
        for mkv in glob.glob(os.path.join(self.video_dir, "*.mkv")):
            self._remove(os.path.splitext(os.path.basename(mkv))[0])

    def _prune(self) -> None:
        """新しい試合から keep 試合分だけ残す（場面ごとのファイルもまとめて消す）。"""
        keep = int(self.vcfg.get("keep") or 0)
        if keep <= 0:
            return
        metas = [m for m in glob.glob(os.path.join(self.video_dir, "*.json"))
                 if VIDEO_SESSION.match(os.path.splitext(os.path.basename(m))[0])]
        for old in sorted(metas, key=os.path.getmtime, reverse=True)[keep:]:
            self._remove(os.path.splitext(os.path.basename(old))[0])

    # 合図
    def read_state(self) -> dict | None:
        try:
            with open(os.path.join(self.data_dir, VIDEO_STATE_FILE), encoding="utf-8") as f:
                s = json.load(f)
        except (OSError, ValueError):
            return None
        return s if isinstance(s, dict) else None

    def poll(self, now: float | None = None) -> None:
        now = time.time() if now is None else now
        s = self.read_state() or {}
        state, session = s.get("state"), s.get("session")
        at = s.get("at") if isinstance(s.get("at"), (int, float)) else 0
        fresh = abs(now - at) <= 10
        if self.session and self.proc is not None and self.proc.poll() is not None and now - self.started < 10 \
                and self.capture_idx + 1 < len(self.capture):
            # すぐ終わった＝ウィンドウが見つからない・この ffmpeg ではウィンドウを録画できない。次の録画元で録り直す
            self.capture_idx += 1
            exe = self.vcfg.get("window_exe")
            if any("Failed to find capture source" in x for x in self.stderr_tail):
                self.log(L(f"録画: {exe} のウィンドウが見つからないので、モニター全体を録画します",
                           f"Recording: no {exe} window found, recording the whole monitor"))
            else:  # ffmpeg が古い（gfxcapture が無い）など
                detail = (self.stderr_tail or [""])[-1]
                self.log(L(f"録画: ウィンドウだけの録画ができないので、モニター全体を録画します（{detail}）",
                           f"Recording: window capture is not available, recording the whole monitor ({detail})"))
            self.begin(self.session, self.kind, keep_source=True)
        if self.session:
            if state == "idle" or (session != self.session) or state == "end":
                saved = s.get("saved") if state == "end" and session == self.session else None
                self.finish(saved)
            elif now - at > 30:  # 合図が途絶えた（ゲームが終了した・スクリプトが止まった）
                self.log(L("録画: ゲームからの合図が途絶えたので録画を止めました", "Recording: lost contact with the game, stopped recording"))
                self.finish(None)
        if (not self.session and state == "battle" and isinstance(session, str) and VIDEO_SESSION.match(session)
                and session not in self.done and fresh):
            self.done.add(session)
            if s.get("kind") in self.sources:
                self.begin(session, str(s.get("kind")))

    # 録画
    def begin(self, session: str, kind: str, keep_source: bool = False) -> None:
        if not keep_source:
            self.capture_idx = 0
        mkv = self._path(session, ".mkv")
        limit = str(int(float(self.vcfg.get("max_minutes") or 15) * 60))
        source_name, source = self.capture[self.capture_idx]
        cmd = [self.ffmpeg, "-hide_banner", "-nostats", "-y", "-use_wallclock_as_timestamps", "1",
               "-f", "lavfi", "-i", source + self.vf, "-t", limit] + self.enc_args + [mkv]
        spawn = time.time()
        try:
            proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                                    creationflags=_popen_flags())
        except OSError as e:
            self.log(L(f"録画を始められませんでした: {e}", f"Could not start recording: {e}"))
            return
        self.killer.add(proc)
        self.proc, self.session, self.kind, self.started = proc, session, kind, spawn
        self.stderr_tail = []
        try:  # ffmpeg が最初のフレームの時刻を出すまでは、起動した時刻を仮に入れておく
            with self.lock:
                self._write_meta(session, session=session, kind=kind, file=session + ".mp4", start=spawn,
                                 start_source="spawn", status="recording", encoder=self.enc_name, capture=source_name)
        except OSError as e:
            self.log(L(f"録画の情報を保存できませんでした: {e}", f"Could not write the recording info: {e}"))
        threading.Thread(target=self._read_stderr, args=(proc, session), daemon=True).start()
        where = L("ウィンドウ", "window") if source_name == "window" else L("モニター全体", "whole monitor")
        self.log(L(f"[{time.strftime('%H:%M:%S')}] 録画開始（{kind}・{where}）", f"[{time.strftime('%H:%M:%S')}] Recording started ({kind}, {where})"))

    def _read_stderr(self, proc, session: str) -> None:
        found = False
        for raw in iter(proc.stderr.readline, b""):
            line = raw.decode("utf-8", "replace").rstrip()
            self.stderr_tail = (self.stderr_tail + [line])[-20:]
            m = None if found else START_LINE.search(line)
            if m:
                found = True
                start = float(m.group(1))
                if abs(start - time.time()) < 120:  # 念のため（時計がおかしいときは起動した時刻のまま）
                    with self.lock:
                        self._write_meta(session, start=start, start_source="ffmpeg")

    def _stop_proc(self, proc) -> int | None:
        try:
            proc.stdin.write(b"q")
            proc.stdin.flush()
        except OSError:
            pass
        try:
            return proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            proc.kill()
            return proc.wait(timeout=5)

    def finish(self, saved) -> None:
        proc, session = self.proc, self.session
        self.proc = self.session = None
        if proc is None or session is None:
            return
        code = self._stop_proc(proc)
        if not saved:
            self._remove(session)
            self.log(L(f"[{time.strftime('%H:%M:%S')}] 録画を破棄しました（記録が保存されなかった試合）",
                       f"[{time.strftime('%H:%M:%S')}] Discarded the recording (the match was not saved)"))
            return
        mkv, mp4 = self._path(session, ".mkv"), self._path(session, ".mp4")
        if not os.path.isfile(mkv) or os.path.getsize(mkv) == 0:
            self.log(L(f"録画に失敗しました（ffmpeg 終了コード {code}）: ", f"Recording failed (ffmpeg exit code {code}): ")
                     + " / ".join(self.stderr_tail[-3:]))
            self._remove(session)
            return
        with self.lock:
            self._write_meta(session, status="processing", capture_file=str(saved))
        # 仕上げ（mkv → mp4。ブラウザで再生・シークできる形に詰め直すだけなので数秒）
        cmd = [self.ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", mkv, "-c", "copy", "-movflags", "+faststart", mp4]
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=300, creationflags=_popen_flags())
            ok = r.returncode == 0 and os.path.isfile(mp4)
        except (OSError, subprocess.TimeoutExpired):
            ok = False
        if ok:
            os.remove(mkv)
            with self.lock:
                self._write_meta(session, status="ready")
            self.log(L(f"[{time.strftime('%H:%M:%S')}] 録画を保存しました: {os.path.basename(mp4)}",
                       f"[{time.strftime('%H:%M:%S')}] Saved the recording: {os.path.basename(mp4)}"))
            self._prune()
        else:
            self.log(L("録画の仕上げ（mp4 への変換）に失敗しました", "Could not finish the recording (mp4 conversion failed)"))

    def run_forever(self, interval: float = 0.25) -> None:
        while True:
            try:
                self.poll()
            except Exception as e:  # 録画の失敗で監視を止めない
                self.log(L(f"録画エラー: {e}", f"Recording error: {e}"))
            time.sleep(interval)

    def stop(self) -> None:
        if self.proc is not None:
            self.finish(None)


def start_video_recorder(data_dir: str, report_dir: str, cfg: dict, log=print):
    """punish_config.json の video.enabled が true なら録画を始める。録画しないときは None。"""
    vcfg = video_config(cfg)
    if not vcfg.get("enabled"):
        return None
    ffmpeg = find_ffmpeg(vcfg)
    if not ffmpeg:
        log(L("動画: ffmpeg が見つからないので録画しません。ffmpeg を入れるか、punish_config.json の video.ffmpeg に ffmpeg.exe の場所を書いてください。",
              "Video: ffmpeg was not found, so nothing is recorded. Install ffmpeg or set video.ffmpeg in punish_config.json to the path of ffmpeg.exe."))
        return None
    enc = detect_encoder(ffmpeg, vcfg)
    if enc[0] is None:
        log(L(f"動画: 画面を録画できませんでした（{enc[1]}）", f"Video: screen recording does not work here ({enc[1]})"))
        return None
    rec = VideoRecorder(data_dir, video_dir_of(report_dir), vcfg, ffmpeg, enc, log)
    where = (L(f"{vcfg.get('window_exe')} のウィンドウ", f"{vcfg.get('window_exe')} window") if rec.capture[0][0] == "window"
             else L(f"モニター {vcfg.get('monitor', 0)}", f"monitor {vcfg.get('monitor', 0)}"))
    keep = L("場面の前後だけ保存", "keeping only the moments") if vcfg.get("clips") else L("試合全体を保存", "keeping whole matches")
    log(L(f"動画: 録画します（{where}、エンコーダー {enc[0]}、対象 {', '.join(sorted(rec.sources))}、{keep}）",
          f"Video: recording on ({where}, encoder {enc[0]}, for {', '.join(sorted(rec.sources))}, {keep})"))
    threading.Thread(target=rec.run_forever, daemon=True).start()
    return rec


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def load_config(path: str) -> dict:
    with open(path, encoding="utf-8-sig") as f:  # メモ帳が先頭に BOM を付けて保存しても読めるように
        return json.load(f)


_FD_CACHE: dict = {}


def framedata_for(cfg: dict) -> dict:
    path = cfg.get("framedata") or DEFAULT_FRAMEDATA
    if path not in _FD_CACHE:
        _FD_CACHE[path] = load_framedata(path)
    return _FD_CACHE[path]


def report_name_of(capture: str) -> str:
    return os.path.splitext(os.path.basename(capture))[0] + ".html"


def write_report(path: str, cfg: dict, out_dir: str, moves_dir: str | None,
                 db: LearnedDB | None = None, history: "MatchHistory | None" = None,
                 data_dir: str | None = None) -> tuple[str, dict]:
    """history を渡すと、この試合を試合をまたいだ集計に加えて、トレモ練習リスト（レポートのフォルダと data_dir）を書き直す。"""
    result = analyze(path, cfg, moves_dir, learned=db)
    if db is not None:
        db.save()
    result["video"] = prepare_video(result, video_dir_of(out_dir), cfg)
    os.makedirs(out_dir, exist_ok=True)
    out = os.path.join(out_dir, report_name_of(path))
    with open(out, "w", encoding="utf-8") as f:
        f.write(render_html(result))
    if history is not None:
        history.add(result, path, report_name_of(path))
        history.save()
        write_training_list(history, cfg, framedata_for(cfg), [out_dir, data_dir])
    return out, result


def backfill_history(history: "MatchHistory", captures: list, cfg: dict, moves_dir: str | None,
                     db: LearnedDB | None, log=print) -> int:
    """まだ集計していない過去の記録を解析して、試合をまたいだ集計に加える（レポートは作り直さない）。"""
    todo = history.missing(captures)
    if not todo:
        return 0
    log(L(f"過去の記録 {len(todo)} 件を傾向の集計に加えています（1件 0.5 秒ほど）…",
          f"Adding {len(todo)} earlier captures to the trends (about 0.5 s each)…"))
    done = 0
    for i, p in enumerate(todo):
        try:
            history.add(analyze(p, cfg, moves_dir, learned=db), p, report_name_of(p))
            done += 1
        except Exception:
            continue
        if (i + 1) % 25 == 0:
            history.save()
            log(f"  {i + 1} / {len(todo)}")
    history.save()
    return done


def summary_line(result: dict) -> str:
    parts = []
    for sr in result["sides"]:
        m = sum(1 for e in sr.events if e.outcome == "missed")
        p = sum(1 for e in sr.events if e.outcome == "punished")
        t = len([e for e in turn_focus(sr.events, result.get("turn_min_advantage", TURN_MIN_ADVANTAGE)) if e.turn_outcome in ("missed", "lost")])
        b = sum(1 for e in sr.events if e.mash_outcome)
        a = attack_summary(sr.attack_events)
        parts.append(L(f"{sr.name}: 見逃し {m} / 反撃成功 {p} / 打ち返せた {t} / 不利で暴れた {b} / 攻めで被弾 {a['total']}（{a['damage']}ダメージ）",
                       f"{sr.name}: missed {m} / punished {p} / could take turn {t} / mashed while minus {b} / hit on offense {a['total']} ({a['damage']} damage)"))
    return " | ".join(parts)


def _steam_libraries() -> list:
    libs = []
    for steam in (r"C:\Program Files (x86)\Steam", r"C:\Program Files\Steam"):
        vdf = os.path.join(steam, "steamapps", "libraryfolders.vdf")
        try:
            with open(vdf, encoding="utf-8", errors="replace") as f:
                for line in f:
                    m = re.search(r'"path"\s+"(.+?)"', line)
                    if m:
                        libs.append(m.group(1).replace("\\\\", "\\"))
        except OSError:
            pass
        libs.append(steam)
    for drive in "CDEFGH":
        libs.append(f"{drive}:\\SteamLibrary")
    seen, out = set(), []
    for lib in libs:
        key = os.path.normcase(os.path.normpath(lib))
        if key not in seen:
            seen.add(key)
            out.append(lib)
    return out


def guess_data_dir() -> str | None:
    """ゲーム本体（StreetFighter6.exe）があるSF6フォルダの reframework/data を探す。
    配布zipをSF6フォルダに展開した場合（SF6/KnowledgeCheckBreaker/analyzer）は、そのSF6フォルダを最優先で使う。"""
    games = [os.path.abspath(os.path.join(HERE, "..", ".."))]
    games += [os.path.join(lib, "steamapps", "common", "Street Fighter 6") for lib in _steam_libraries()]
    for game in games:
        if os.path.isfile(os.path.join(game, "StreetFighter6.exe")):
            data = os.path.join(game, "reframework", "data")
            try:
                os.makedirs(data, exist_ok=True)  # まだ一度も記録していなければ作っておく
            except OSError:
                continue
            return data
    return None


# ---------------------------------------------------------------------------
# 古いファイルの削除（レポート一覧のボタンから）
#   N 日より前の 記録（reframework/data の sf6punish_*.json）・レポート（*.html）・録画（reports/videos）を消す。
#   試合をまたいだ集計（match_history.json）と実測（learned_moves.json）は残すので、傾向の画面はそのまま見られる。
# ---------------------------------------------------------------------------

CLEANUP_DAYS = (3, 5, 7, 10)
CLEANUP_KINDS = ("capture", "report", "video")


def cleanup_targets(report_dir: str, data_dir: str | None, days: int) -> list:
    """days 日より前に更新されたファイル。(種類, パス) のリスト。録画途中の .mkv は対象にしない。"""
    cutoff = time.time() - days * 86400

    def old(p):
        try:
            return os.path.getmtime(p) < cutoff
        except OSError:
            return False

    out = []
    if data_dir and os.path.isdir(data_dir):
        out += [("capture", p) for p in capture_files(data_dir) if old(p)]
    out += [("report", p) for p in glob.glob(os.path.join(report_dir, "*.html"))
            if REPORT_NAME.match(os.path.basename(p)) and old(p)]
    vdir = video_dir_of(report_dir)
    picked = set()
    for meta in glob.glob(os.path.join(vdir, "*.json")):
        session = os.path.splitext(os.path.basename(meta))[0]
        if not VIDEO_SESSION.match(session) or not old(meta):
            continue
        paths = [os.path.join(vdir, session + ext) for ext in (".mp4", ".json", "_parts.csv")]
        paths += glob.glob(os.path.join(vdir, session + "_[cp][0-9]*.mp4"))
        picked.update(p for p in paths if os.path.isfile(p))
    picked.update(p for p in glob.glob(os.path.join(vdir, "*.mp4"))  # 説明ファイルの無い古い動画
                  if VIDEO_FILE_NAME.match(os.path.basename(p)) and old(p))
    out += [("video", p) for p in sorted(picked)]
    return out


def cleanup_old_files(report_dir: str, data_dir: str | None, days: int, delete: bool) -> dict:
    """delete=False なら数えるだけ。{"counts": {種類: 件数}, "bytes": 合計, "failed": 消せなかった数}。"""
    counts = {k: 0 for k in CLEANUP_KINDS}
    total = failed = 0
    for kind, path in cleanup_targets(report_dir, data_dir, days):
        try:
            size = os.path.getsize(path)
            if delete:
                os.remove(path)
        except OSError:
            failed += 1
            continue
        counts[kind] += 1
        total += size
    return {"days": days, "counts": counts, "bytes": total, "failed": failed}


def cleanup_summary(r: dict) -> str:
    c, mb = r["counts"], r["bytes"] / (1024 * 1024)
    return L(f"記録 {c['capture']} 件・レポート {c['report']} 件・録画ファイル {c['video']} 件（{mb:.1f} MB）",
             f"{c['capture']} captures, {c['report']} reports, {c['video']} video files ({mb:.1f} MB)")


def _cleanup_html() -> str:
    buttons = "".join(f"<button class=jump data-days={d}>{L(f'{d}日より前', f'Older than {d} days')}</button> "
                      for d in CLEANUP_DAYS)
    return (f"<p class=meta style='margin:6px 0 10px'>{L('古いファイルを削除（記録・レポート・録画）', 'Delete old files (captures, reports, videos)')}: "
            f"{buttons}<span id=cleanmsg></span></p>"
            "<script>"
            "document.querySelectorAll('button[data-days]').forEach(b => b.addEventListener('click', async () => {"
            "  const days = Number(b.dataset.days), msg = document.getElementById('cleanmsg');"
            "  try {"
            "    const p = await (await fetch('/api/cleanup?days=' + days, {cache:'no-store'})).json();"
            "    if (!p.ok || !p.total) { msg.textContent = p.message; return; }"
            "    if (!confirm(p.message)) return;"
            "    const r = await (await fetch('/api/cleanup', {method:'POST', headers:{'Content-Type':'application/json'},"
            "                                                body: JSON.stringify({days})})).json();"
            "    msg.textContent = r.message;"
            "    if (r.ok) setTimeout(() => location.reload(), 1500);"
            "  } catch (e) { msg.textContent = String(e); }"
            "}));"
            "</script>")


def render_index(report_dir: str) -> str:
    files = sorted(glob.glob(os.path.join(report_dir, "*.html")), key=os.path.getmtime, reverse=True)
    rows = "".join(
        f"<tr><td>{time.strftime('%m/%d %H:%M', time.localtime(os.path.getmtime(f)))}</td>"
        f"<td><a style='color:#9cf' href='/reports/{html.escape(os.path.basename(f))}'>{html.escape(os.path.basename(f))}</a></td></tr>"
        for f in files[:200]
    )
    return (f"<!doctype html><html lang={LANG}><meta charset=utf-8><title>{APP_NAME} {L('レポート一覧', 'reports')}</title><style>{CSS}</style><body>"
            f"<h1>{APP_NAME} — {L('レポート一覧', 'reports')}</h1>"
            f"<a class=back href='/trends'>{L('負け方の傾向・推移・トレモ練習リスト →', 'Trends and training list →')}</a>"
            f"{_cleanup_html()}"
            f"<table><tr><th>{L('日時', 'Date')}</th><th>{L('レポート', 'Report')}</th></tr>{rows}</table>{_newreport_js(True)}</body></html>")


# ---------------------------------------------------------------------------
# 試合をまたいだ集計（負け方の傾向・推移・トレモ練習リスト）
#   解析した試合ごとに要約を match_history.json に貯める。どちらが自分かは集計するときに決める
#   （名前が一致する側。名前の無い記録は、自分が使っているキャラから推定する）。
# ---------------------------------------------------------------------------

DEFAULT_HISTORY = os.path.join(HERE, "match_history.json")
HISTORY_VERSION = 14  # 14: 投げ抜けした投げを被弾にしない・有利を使い切った早すぎた重ね / 13: パナし行動を狩られた（名前の分からない無敵技を記録から判定） / 12: 起き攻め（ラッシュ中の有利・名前の分からない無敵技を記録から判定） / 11: 起き攻め（奮迅脚などの派生・ラッシュキャンセル・1F 早い重ね）を修正 / 10: 起き攻めに「早すぎた重ね」を追加 / 9: 起き攻め（起きる前のバックステップ）を修正 / 8: 起き攻め（ダウンさせた技の直後のダッシュ・投げの後・起き上がりパリィ）を修正 / 7: 密着有利/起き攻め（ダウン後は距離を問わない） / 6: 密着有利の攻め（投げ抜け・コンボになる有利・しゃがみガードの判定を修正） / 5: 密着有利の攻めを追加 / 2: 被弾の原因に「ジャンプ攻撃を食らった」を追加 / 3: 読み合い（キャンセル・ターゲットコンボ）を追加 /
                     # 4: パナしを OD 技・SA に限定、別の動作に切り替わる技（空振りした中足・昇龍拳の着地など）の硬直の被弾を「出始め」としない
TRAINING_FILE = "kcb_training_list.json"   # トレモ練習リスト（reframework/data とレポートのフォルダに書く）
TRAINING_FORMAT_VERSION = 1
MAIN_CHAR_SHARE = 0.25   # 名前の分からない試合: 全試合のこの割合以上に出てくるキャラを自分のキャラとみなす
MAIN_CHAR_MIN = 3


def _r2(v):
    return None if v is None else round(float(v), 2)


def side_summary(rep: Replay, sr, min_adv: int) -> dict:
    """1試合・1人分の要約（集計と練習リスト用）。"""
    opp = 1 - sr.side
    opp_int = _move_names(rep, opp)
    evs = sr.events

    def internal(aid):
        return opp_int.get(int(aid)) if aid is not None else None

    train = []
    for e in evs:
        base = {"r": e.round, "st": e.stage_timer, "opp_action": e.attacker_action, "opp_internal": internal(e.attacker_action),
                "opp_move": e.attacker_move_name, "dist": _r2(e.distance)}
        if e.outcome in ("missed", "punished"):
            train.append({**base, "type": "punish", "adv": e.advantage, "answer": e.best_option, "fastest": e.fastest_option,
                          "ok": e.outcome == "punished"})
        if e.gap_outcome in ("interruptible", "crushed", "interrupted"):
            train.append({**base, "type": "interrupt", "next_action": e.next_action, "next_internal": internal(e.next_action),
                          "next_move": e.next_move_name, "gap": e.gap_frames, "answer": e.best_option,
                          "ok": e.gap_outcome == "interrupted"})
        stopped_read = bool(e.read_kind) and READ_ROLE.get(e.read_outcome) == "stopped"
        if e.turn_outcome in ("missed", "lost", "taken") and e.advantage is not None and e.advantage >= min_adv and not stopped_read:
            train.append({**base, "type": "turn", "adv": e.advantage, "answer": e.turn_best, "ok": e.turn_outcome == "taken"})
        if e.read_kind and e.read_kind != "delay":
            cont = READ_ROLE.get(e.read_outcome) == "continued"
            train.append({**base, "type": "read", "opp_action": e.blocked_action, "opp_internal": internal(e.blocked_action),
                          "opp_move": e.blocked_move_name, "kind": e.read_kind, "role": "continued" if cont else "stopped",
                          "outcome": e.read_outcome, "adv": e.read_stop_adv,
                          "next_action": e.next_action if cont else None, "next_internal": internal(e.next_action) if cont else None,
                          "next_move": e.read_to_names[0] if cont and e.read_to_names else None, "followups": list(e.read_to_names),
                          "gap": e.gap_frames if cont else None, "cont_adv": e.read_cont_adv if cont else None,
                          "answer": e.read_reward if cont else e.turn_best, "ok": e.read_result != "lost"})
        if e.turn_scanned and e.outcome == "not_punishable" and e.advantage is not None and e.advantage <= 0:
            train.append({"r": e.round, "st": e.stage_timer, "type": "block", "opp_action": e.blocked_action,
                          "opp_internal": internal(e.blocked_action), "opp_move": e.blocked_move_name, "dist": _r2(e.distance),
                          "adv": e.advantage, "answer": e.mash_beater, "ok": not e.mash_outcome})
    for r in reactions_shown(sr):
        train.append({"r": r.round, "st": r.stage_timer, "type": "react" if r.kind == "strike" else "impact",
                      "opp_action": r.opp_action, "opp_internal": internal(r.opp_action), "opp_move": r.opp_move_name,
                      "cancel": r.opp_cancel, "window": r.budget, "tier": r.tier,
                      "answer": r.best if r.kind == "strike" else "DRIVE_IMPACT", "ok": r.outcome != "missed"})
    for d in sr.damage_events:
        if d.linked is None:
            train.append({"r": d.round, "st": d.stage_timer, "type": "defense", "cause": d.cause, "opp_action": d.attacker_action,
                          "opp_internal": d.attacker_internal, "opp_move": d.attacker_move_name, "damage": d.damage, "ok": False})
    gap_ch = [e for e in evs if e.gap_outcome in ("interruptible", "crushed", "interrupted")]
    turn_ch = [e for e in turn_focus([e for e in evs if e.turn_outcome], min_adv) if e.turn_outcome in ("missed", "lost")]
    att = attack_summary(sr.attack_events)
    return {
        "side": sr.side, "char_id": sr.char_id, "opp_char_id": rep.char_id(opp),
        "punish": {"missed": sum(e.outcome == "missed" for e in evs), "punished": sum(e.outcome == "punished" for e in evs),
                   "unverified": sum(e.outcome == "unverified" for e in evs)},
        "gap": {"chances": len(gap_ch), "taken": sum(e.gap_outcome == "interrupted" for e in gap_ch)},
        "turn": {"missed": len(turn_ch), "taken": sum(e.turn_outcome == "taken" for e in evs)},
        "mash": sum(1 for e in evs if e.mash_outcome),
        "attack": {"count": att["total"], "damage": att["damage"]},
        "damage": {"count": len(sr.damage_events), "total": sum(d.damage or 0 for d in sr.damage_events)},
        "read": {"won": sum(e.read_result == "won" for e in evs if e.read_kind != "delay"),
                 "lost": sum(e.read_result == "lost" for e in evs if e.read_kind != "delay")},
        "reads": [[e.blocked_move_name or (f"#{e.blocked_action}" if e.blocked_action is not None else "?"),
                   READ_ROLE.get(e.read_outcome), e.read_result, e.read_to_names[0] if e.read_to_names else None, e.read_kind]
                  for e in evs if e.read_kind and e.read_kind != "delay"],
        "hits": [{"cause": d.cause, "base": d.base_cause, "opp_action": d.attacker_action, "opp_internal": d.attacker_internal,
                  "opp_move": d.attacker_move_name, "damage": d.damage, "r": d.round, "st": d.stage_timer} for d in sr.damage_events],
        # 密着有利/起き攻め: [場面, 自分の行動, 相手の行動, 結果, 相手の構え, 被弾の理由, ダメージ, 中段, 無敵が効く攻めか, 相手が遅らせた F]
        "oki": [[e.start, e.my_action, e.opp_action, e.result, e.posture, e.hit_reason, e.damage or 0, int(e.overhead),
                 e.invuln_ok, e.opp_delay] for e in getattr(sr, "oki_events", []) or []],
        "train": train,
    }


def history_entry(result: dict, capture: str, report: str) -> dict:
    rep: Replay = result["replay"]
    info = rep.info
    names = [info.get("p1_name"), info.get("p2_name")]
    min_adv = result.get("turn_min_advantage", TURN_MIN_ADVANTAGE)
    return {"v": HISTORY_VERSION, "capture": os.path.basename(capture), "report": report,
            "saved_at": str(info.get("saved_at") or ""), "source": str(info.get("source") or ""),
            "chars": [rep.char_id(0), rep.char_id(1)], "names": [n if isinstance(n, str) else None for n in names],
            # オンライン対戦で記録スクリプトが読んだ、この PC で操作していた側（0 = P1, 1 = P2）
            "self_side": info.get("self_side") if info.get("self_side") in (0, 1) else None,
            "sides": [side_summary(rep, sr, min_adv) for sr in result["sides"]]}


class MatchHistory:
    def __init__(self, path: str | None = None):
        self.path = path
        self.matches: dict = {}
        if path and os.path.isfile(path):
            try:
                with open(path, encoding="utf-8") as f:
                    raw = json.load(f)
                if isinstance(raw, dict) and isinstance(raw.get("matches"), dict):
                    self.matches = {k: v for k, v in raw["matches"].items() if isinstance(v, dict)}
            except (OSError, ValueError):
                self.matches = {}

    def add(self, result: dict, capture: str, report: str) -> None:
        self.matches[os.path.basename(capture)] = history_entry(result, capture, report)

    def missing(self, captures: list) -> list:
        """まだ集計していない（または古い形式で集計した）記録ファイル。"""
        return [p for p in captures if (self.matches.get(os.path.basename(p)) or {}).get("v") != HISTORY_VERSION]

    def save(self) -> None:
        if not self.path:
            return
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"v": HISTORY_VERSION, "matches": self.matches}, f, ensure_ascii=False, separators=(",", ":"))
        os.replace(tmp, self.path)


TREND_SOURCES = ("online", "replay")  # 集計に使う試合（offline = CPU戦・トレモは既定では使わない）


def trend_sources(cfg: dict) -> set:
    v = cfg.get("trend_sources")
    if isinstance(v, str):
        v = [v]
    if not isinstance(v, (list, tuple)) or not v:
        return set(TREND_SOURCES)
    return {str(x) for x in v}


def _my_char_ids(cfg: dict) -> set:
    out = set()
    for v in cfg.get("my_characters") or []:
        if isinstance(v, int) and not isinstance(v, bool):
            out.add(v)
        elif isinstance(v, str) and v.strip().isdigit():
            out.add(int(v.strip()))
    return out


def my_sides(history: MatchHistory, cfg: dict) -> tuple[list, dict]:
    """集計に使う（試合, 自分の側の要約, 推定か）の一覧（古い順）と、内訳。
    オンライン対戦で自分の側（self_side）が記録されていればその側、それ以外は名前が my_names と一致する側を自分とする。名前の分からない記録（オンライン対戦中・CPU戦など）は、
    my_characters か、よく使っているキャラ（名前の分かる試合で使ったキャラ・全試合の MAIN_CHAR_SHARE 以上に出てくるキャラ）
    が片方の側だけにいれば、その側を自分とみなす（ミラー戦は決められないので外す）。"""
    names = {n.lower() for n in my_names_of(cfg)}
    sources = trend_sources(cfg)
    entries = sorted((e for e in history.matches.values() if (e.get("source") or "replay") in sources),
                     key=lambda e: (e.get("saved_at") or "", e.get("capture") or ""))
    by_name, unknown = [], []
    for e in entries:
        sides = {s.get("side"): s for s in e.get("sides") or [] if isinstance(s, dict)}
        if e.get("self_side") in sides and e.get("self_side") in (0, 1):
            by_name.append((e, sides[e["self_side"]], False))
            continue
        hit = [i for i, n in enumerate(e.get("names") or []) if isinstance(n, str) and n.lower() in names and i in sides]
        has_names = any(isinstance(n, str) and n for n in (e.get("names") or []))
        if len(hit) == 1:
            by_name.append((e, sides[hit[0]], False))
        elif not has_names or not names:  # 名前の無い記録（または my_names 未設定）は、キャラから推定する
            unknown.append((e, sides))
        # 名前があって一致しない（他の人のリプレイ）・両方一致する記録は使わない
    mains = _my_char_ids(cfg)
    if not mains:
        mains = {s.get("char_id") for _, s, _ in by_name}
        mains.discard(None)
        counts: dict = {}
        for e in entries:
            for c in set(e.get("chars") or []):
                counts[c] = counts.get(c, 0) + 1
        # よく出てくるキャラでも、自分のキャラがいる試合にしか出てこないなら、それはよく当たる相手（例: ケン対豪鬼ばかり）。
        # 自分のキャラのいない試合に MAIN_CHAR_MIN 回以上出てくるキャラだけを、自分のキャラに加える（多い順に決める）。
        for c, n in sorted(counts.items(), key=lambda kv: -kv[1]):
            if c is None or n < MAIN_CHAR_MIN or n < MAIN_CHAR_SHARE * len(entries):
                continue
            alone = sum(1 for e in entries if c in (e.get("chars") or []) and not mains & set(e.get("chars") or []))
            if not mains or alone >= MAIN_CHAR_MIN:
                mains.add(c)
    mains.discard(None)
    out = list(by_name)
    skipped = 0
    for e, sides in unknown:
        cands = [s for s in sides.values() if s.get("char_id") in mains]
        if len(cands) == 1 and len({s.get("char_id") for s in sides.values()}) == len(sides):
            out.append((e, cands[0], True))
        else:
            skipped += 1
    out.sort(key=lambda t: (t[0].get("saved_at") or "", t[0].get("capture") or ""))
    return out, {"named": len(by_name), "guessed": len(out) - len(by_name), "skipped": skipped, "mains": sorted(mains)}


def _char_label(framedata: dict | None, cid) -> str:
    fd = (framedata or {}).get(str(cid)) if cid is not None else None
    if fd:
        return fd["name"] if LANG == "ja" else fd["en"]
    return f"#{cid}" if cid is not None else "?"


def _mode_of(vals):
    vals = [v for v in vals if v is not None]
    if not vals:
        return None
    counts: dict = {}
    for v in vals:
        counts[v] = counts.get(v, 0) + 1
    return max(counts.items(), key=lambda kv: (kv[1], -vals[::-1].index(kv[0])))[0]


def _median(vals):
    vals = sorted(v for v in vals if v is not None)
    if not vals:
        return None
    m = len(vals) // 2
    return vals[m] if len(vals) % 2 else round((vals[m - 1] + vals[m]) / 2, 2)


TRAINING_TYPES = ("punish", "interrupt", "turn", "block", "read", "react", "impact", "defense")


def build_training_list(history: MatchHistory, cfg: dict, framedata: dict | None, limit: int = 200) -> dict:
    """トレモ練習リスト。同じ相手キャラの同じ技（割り込みは同じ連携）の場面をまとめ、取れなかった回数の多い順に並べる。
    トレモ用の拡張MODが読めるように、技は action_id とゲーム内部の技名でも持つ。"""
    picked, stats = my_sides(history, cfg)
    groups: dict = {}
    for e, s, guessed in picked:
        for t in s.get("train") or []:
            typ = t.get("type")
            if typ not in TRAINING_TYPES or t.get("opp_action") is None:
                continue
            key = (typ, s.get("char_id"), s.get("opp_char_id"), t.get("opp_action"),
                   t.get("next_action") if typ == "interrupt" else (t.get("cause") if typ == "defense" else None))
            g = groups.setdefault(key, {"rows": [], "ok": 0})
            g["rows"].append((e, t))
            g["ok"] += 1 if t.get("ok") else 0
    items = []
    for (typ, mine, opp, aid, extra), g in groups.items():
        rows = g["rows"]
        missed = len(rows) - g["ok"]
        if missed <= 0:
            continue
        if typ == "defense" and len(rows) < 2:  # 1回だけの被弾は練習リストに入れない（たまたまの可能性が高い）
            continue
        ts = [t for _, t in rows]
        bad = [t for t in ts if not t.get("ok")]
        last = max((e.get("saved_at") or "") for e, _ in rows)
        item = {
            "id": f"{typ}-{mine}-{opp}-{aid}" + (f"-{extra}" if extra is not None else ""),
            "type": typ,
            "my_char_id": mine, "my_char": _char_label(framedata, mine),
            "opp_char_id": opp, "opp_char": _char_label(framedata, opp),
            "opp_action_id": aid, "opp_action_internal": _mode_of([t.get("opp_internal") for t in ts]),
            "opp_move": _mode_of([t.get("opp_move") for t in ts]),
            "situation": {"advantage": _mode_of([t.get("adv") for t in ts]), "distance": _median([t.get("dist") for t in ts])},
            "answer": {"move": _mode_of([t.get("answer") for t in bad]) if typ != "defense" else None},
            "stats": {"chances": len(rows), "success": g["ok"], "missed": missed, "last_seen": last},
            "examples": [{"report": e.get("report"), "capture": e.get("capture"), "round": t.get("r"), "stage_timer": t.get("st")}
                         for e, t in sorted(rows, key=lambda et: et[0].get("saved_at") or "", reverse=True)[:5]],
        }
        if typ == "interrupt":
            item["next_action_id"] = extra
            item["next_action_internal"] = _mode_of([t.get("next_internal") for t in ts])
            item["next_move"] = _mode_of([t.get("next_move") for t in ts])
            item["situation"]["gap_frames"] = _mode_of([t.get("gap") for t in ts])
        if typ == "punish":
            item["answer"]["fastest"] = _mode_of([t.get("fastest") for t in bad])
        if typ == "block":
            item["answer"]["note"] = "guard"
            item["answer"]["opp_beats_with"] = item["answer"].pop("move")
        if typ == "defense":
            item["situation"]["cause"] = extra
            item["situation"]["damage_total"] = sum(t.get("damage") or 0 for t in ts)
        if typ in ("react", "impact"):
            item["situation"]["reaction_window"] = _mode_of([t.get("window") for t in ts])
            item["situation"]["after_cancel"] = any(t.get("cancel") for t in ts)
            if typ == "impact":
                item["answer"] = {"move": "DRIVE_IMPACT"}
        if typ == "read":
            stops = [t for t in ts if t.get("role") == "stopped"]
            conts = [t for t in ts if t.get("role") == "continued"]
            fol: dict = {}
            for t in conts:
                f = fol.setdefault(t.get("next_action"), {"action_id": t.get("next_action"), "internal": t.get("next_internal"),
                                                          "move": t.get("next_move"), "count": 0, "gap_frames": [], "block_advantage": []})
                f["count"] += 1
                f["gap_frames"].append(t.get("gap"))
                f["block_advantage"].append(t.get("cont_adv"))
            item["kind"] = _mode_of([t.get("kind") for t in ts])
            item["followups"] = [{**f, "gap_frames": _mode_of(f["gap_frames"]), "block_advantage": _mode_of(f["block_advantage"])}
                                 for f in sorted(fol.values(), key=lambda f: -f["count"])]
            item["followup_moves"] = list(dict.fromkeys(n for t in ts for n in (t.get("followups") or []) if n))
            item["opp_choices"] = {"stopped": len(stops), "continued": len(conts)}
            item["situation"]["advantage"] = _mode_of([t.get("adv") for t in ts])
            item["answer"] = {"if_stopped": _mode_of([t.get("answer") for t in stops]), "if_continued": "guard",
                              "punish": _mode_of([t.get("answer") for t in conts])}
        items.append(item)
    # 取るべき行動が決まっている練習（確反・割り込み・打ち返し・暴れない）を先に、同じ被弾の繰り返しは後に
    items.sort(key=lambda it: it["stats"]["last_seen"], reverse=True)
    items.sort(key=lambda it: (it["type"] == "defense", -it["stats"]["missed"], -(it["stats"]["missed"] / it["stats"]["chances"])))
    return {"format": "kcb_training_list", "version": TRAINING_FORMAT_VERSION, "app": f"{APP_NAME} {__version__}",
            "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"), "language": LANG,
            "my_characters": stats["mains"], "matches": len(picked),
            "types": {"punish": "missed punish after blocking opp_action (situation.advantage = your frame advantage)",
                      "interrupt": "gap between opp_action and next_action you could interrupt (situation.gap_frames)",
                      "turn": "you were plus after opp_action but didn't take your turn",
                      "block": "you were minus after opp_action and mashed (answer: block)",
                      "react": "opp_action is slow enough to stop on reaction with answer.move (situation.reaction_window = frames after it starts you can still press)",
                      "impact": "Drive Impact pressed on reaction to opp_action (a special, cancel or follow-up) is guaranteed (situation.reaction_window)",
                      "read": "after opp_action the opponent can stop (you are plus: answer.if_stopped) or continue into followups "
                              "(a cancel or the next target-combo hit that beats your button: block, then answer.punish)",
                      "defense": "you got hit by opp_action in the same way repeatedly (situation.cause)"},
            "items": items[:limit]}


def write_training_list(history: MatchHistory, cfg: dict, framedata: dict | None, dirs: list) -> None:
    data = build_training_list(history, cfg, framedata)
    for d in dirs:
        if not d or not os.path.isdir(d):
            continue
        path = os.path.join(d, TRAINING_FILE)
        try:
            with open(path + ".tmp", "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=1)
            os.replace(path + ".tmp", path)
        except OSError:
            pass


# ---- 傾向・推移のページ（/trends） ----

TRENDS_CSS = """
.tf{display:flex;flex-wrap:wrap;gap:10px;align-items:center;font-size:13px;margin:10px 0}
.tf select{background:#262b35;color:#ddd;border:1px solid #445;border-radius:4px;padding:3px 8px}
.chart{background:#1b1e25;border-radius:8px;padding:10px 12px;margin:8px 0}
.chart h3{margin:0 0 2px} .chart .meta{margin-bottom:4px}
.chart svg{width:100%;height:190px;display:block;overflow:visible}
.chart svg text{fill:#9c9c9c;font-size:11px}
.chart svg .grid{stroke:#303030;stroke-width:1}
.chart svg .base{stroke:#474747;stroke-width:1}
.chart svg .dot{fill:#338ced;fill-opacity:.45;stroke:#15171c;stroke-width:2}
.chart svg .dot:hover{fill-opacity:1}
.chart svg .avg{fill:none;stroke:#338ced;stroke-width:2;stroke-linejoin:round}
.chart svg .hit{fill:transparent;cursor:default}
.bars{display:grid;grid-template-columns:max-content 1fr max-content;gap:4px 10px;align-items:center;font-size:13px}
.bars .bar{height:12px;background:#338ced;border-radius:0 4px 4px 0;min-width:2px}
.bars .v{color:#c9ccd3;font-variant-numeric:tabular-nums;white-space:nowrap}
td.num{font-variant-numeric:tabular-nums;text-align:right;white-space:nowrap}
#train td:nth-child(4),#train td:nth-child(7){white-space:nowrap}
.twocol{display:grid;grid-template-columns:repeat(auto-fit,minmax(380px,1fr));gap:12px}
"""

TRENDS_JS = """
<script>
(function(){
  const D = JSON.parse(document.getElementById('trdata').textContent), M = D.msg;
  const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const cn = id => D.chars[id] || ('#' + id);
  const selMy = document.getElementById('fmy'), selOpp = document.getElementById('fopp'), selN = document.getElementById('fn');
  const KEY = 'kcb_trends_filter';
  const myIds = [...new Set(D.matches.map(m => m.my))], oppIds = [...new Set(D.matches.map(m => m.opp))];
  selMy.innerHTML = '<option value="">' + esc(M.all) + '</option>' + myIds.map(i => '<option value=' + i + '>' + esc(cn(i)) + '</option>').join('');
  selOpp.innerHTML = '<option value="">' + esc(M.all) + '</option>' + oppIds.sort((a, b) => cn(a).localeCompare(cn(b))).map(i => '<option value=' + i + '>' + esc(cn(i)) + '</option>').join('');
  try { const f = JSON.parse(localStorage.getItem(KEY) || '{}'); if (f.my) selMy.value = f.my; if (f.opp) selOpp.value = f.opp; if (f.n) selN.value = f.n; } catch (e) {}
  [selMy, selOpp, selN].forEach(s => s.addEventListener('change', () => {
    localStorage.setItem(KEY, JSON.stringify({my: selMy.value, opp: selOpp.value, n: selN.value})); draw(); }));
  const pct = (a, b) => b ? Math.round(a / b * 100) + '%' : '-';
  function chart(el, pts, opt){
    // pts: [{x(試合番号), y(値 or null), tip}]。5試合の移動平均を線で、各試合を点で
    const W = el.clientWidth || 600, H = 190, L = 40, R = 10, T = 10, B = 26;
    const n = pts.length, xs = i => L + (n <= 1 ? (W - L - R) / 2 : i / (n - 1) * (W - L - R));
    const ymax = opt.max != null ? opt.max : Math.max(1, ...pts.map(p => p.y || 0));
    const step = opt.step || Math.max(1, Math.ceil(ymax / 4));
    const top = opt.max != null ? opt.max : Math.ceil(ymax / step) * step;
    const ys = v => T + (1 - v / top) * (H - T - B);
    let s = '';
    for (let v = 0; v <= top + 1e-9; v += step) s += '<line class=' + (v === 0 ? 'base' : 'grid') + ' x1=' + L + ' x2=' + (W - R) + ' y1=' + ys(v) + ' y2=' + ys(v) + '></line>'
      + '<text x=' + (L - 6) + ' y=' + (ys(v) + 4) + ' text-anchor=end>' + v + (opt.unit || '') + '</text>';
    if (n) {
      s += '<text x=' + xs(0) + ' y=' + (H - 6) + ' text-anchor=start>' + esc(pts[0].d) + '</text>';
      if (n > 1) s += '<text x=' + xs(n - 1) + ' y=' + (H - 6) + ' text-anchor=end>' + esc(pts[n - 1].d) + '</text>';
    }
    const avg = [];
    pts.forEach((p, i) => { const w = pts.slice(Math.max(0, i - 4), i + 1); const v = opt.avg(w); if (v != null) avg.push(xs(i).toFixed(1) + ',' + ys(v).toFixed(1)); });
    if (avg.length > 1) s += '<polyline class=avg points="' + avg.join(' ') + '"></polyline>';
    pts.forEach((p, i) => { if (p.y == null) return;
      s += '<circle class=dot r=4 cx=' + xs(i).toFixed(1) + ' cy=' + ys(p.y).toFixed(1) + '><title>' + esc(p.tip) + '</title></circle>'; });
    el.innerHTML = '<svg viewBox="0 0 ' + W + ' ' + H + '" preserveAspectRatio=none>' + s + '</svg>';
  }
  function draw(){
    let ms = D.matches.filter(m => (!selMy.value || m.my == selMy.value) && (!selOpp.value || m.opp == selOpp.value));
    if (+selN.value) ms = ms.slice(-selN.value);
    const n = ms.length, sum = k => ms.reduce((s, m) => s + (m[k] || 0), 0);
    document.getElementById('cards').innerHTML = [
      [n, M.matches], [pct(sum('pp'), sum('pp') + sum('pm')), M.prate], [n ? (sum('dc') / n).toFixed(1) : '-', M.hitsper],
      [n ? Math.round(sum('dt') / n) : '-', M.dmgper], [pct(sum('gt'), sum('gc')), M.irate], [sum('mash'), M.mash],
      [pct(ms.reduce((s, m) => s + (m.ok || []).filter(x => x[3] === 'success').length, 0), ms.reduce((s, m) => s + (m.ok || []).length, 0)), M.okrate2]
    ].map(([v, l]) => '<div class=card><b>' + v + '</b>' + esc(l) + '</div>').join('');
    document.getElementById('nodata').style.display = n ? 'none' : 'block';
    chart(document.getElementById('c1'), ms.map((m, i) => {
      const ch = m.pm + m.pp;
      return {y: ch ? Math.round(m.pm / ch * 100) : null, d: m.d.slice(5, 16),
              tip: m.d + ' ' + cn(m.my) + ' vs ' + cn(m.opp) + '\\n' + M.missedtip.replace('{m}', m.pm).replace('{c}', ch)};
    }), {max: 100, step: 25, unit: '%', avg: w => { const a = w.filter(p => p.y != null); return a.length ? a.reduce((s, p) => s + p.y, 0) / a.length : null; }});
    chart(document.getElementById('c2'), ms.map(m => ({y: m.dc, d: m.d.slice(5, 16),
      tip: m.d + ' ' + cn(m.my) + ' vs ' + cn(m.opp) + '\\n' + M.hitstip.replace('{n}', m.dc).replace('{d}', m.dt)})),
      {avg: w => w.length ? w.reduce((s, p) => s + p.y, 0) / w.length : null});
    // 被弾の原因
    const causes = {};
    ms.forEach(m => m.hits.forEach(h => { const c = causes[h[0]] = causes[h[0]] || {n: 0, d: 0}; c.n++; c.d += h[2] || 0; }));
    const total = Object.values(causes).reduce((s, c) => s + c.n, 0);
    const rows = Object.entries(causes).sort((a, b) => b[1].n - a[1].n);
    const mx = Math.max(1, ...rows.map(r => r[1].n));
    document.getElementById('causes').innerHTML = rows.length ? rows.map(([k, c]) =>
      '<span>' + esc(D.causes[k] || k) + '</span><div class=bar style="width:' + (c.n / mx * 100) + '%" title="' + esc(M.causetip.replace('{n}', c.n).replace('{d}', Math.round(c.d / c.n))) + '"></div>'
      + '<span class=v>' + c.n + ' (' + pct(c.n, total) + ') · ' + esc(M.avgdmg) + ' ' + Math.round(c.d / c.n) + '</span>').join('') : '<span class=meta>' + esc(M.none) + '</span>';
    // よく食らう相手の技
    const moves = {};
    ms.forEach(m => m.hits.forEach(h => { const k = m.opp + '|' + (h[1] || '?');
      const v = moves[k] = moves[k] || {opp: m.opp, mv: h[1] || '?', n: 0, d: 0, c: {}}; v.n++; v.d += h[2] || 0; v.c[h[0]] = (v.c[h[0]] || 0) + 1; }));
    const mv = Object.values(moves).sort((a, b) => b.n - a.n || b.d - a.d).slice(0, 15);
    document.getElementById('moves').innerHTML = '<tr><th>' + esc(M.oppchar) + '</th><th>' + esc(M.move) + '</th><th>' + esc(M.times) + '</th><th>' + esc(M.damage) + '</th><th>' + esc(M.maincause) + '</th></tr>'
      + mv.map(v => { const top = Object.entries(v.c).sort((a, b) => b[1] - a[1])[0];
        return '<tr><td>' + esc(cn(v.opp)) + '</td><td>' + esc(v.mv) + '</td><td class=num>' + v.n + '</td><td class=num>' + v.d + '</td><td>' + esc(D.causes[top[0]] || top[0]) + '</td></tr>'; }).join('');
    // 読み合い（相手キャラ・相手の技ごと）
    const rd = {};
    ms.forEach(m => (m.rd || []).forEach(x => { const k = m.opp + '|' + x[0];
      const v = rd[k] = rd[k] || {opp: m.opp, mv: x[0], stop: 0, cont: 0, won: 0, lost: 0, into: {}};
      if (x[1] === 'stopped') v.stop++; else { v.cont++; if (x[3]) v.into[x[3]] = (v.into[x[3]] || 0) + 1; }
      if (x[2] === 'won') v.won++; if (x[2] === 'lost') v.lost++; }));
    const rv = Object.values(rd).sort((a, b) => b.lost - a.lost || (b.stop + b.cont) - (a.stop + a.cont)).slice(0, 15);
    document.getElementById('reads').innerHTML = '<tr><th>' + esc(M.oppchar) + '</th><th>' + esc(M.move) + '</th><th>' + esc(M.rstop) + '</th><th>' + esc(M.rcont) + '</th><th>' + esc(M.rwon) + '</th><th>' + esc(M.rlost) + '</th></tr>'
      + (rv.length ? rv.map(v => '<tr><td>' + esc(cn(v.opp)) + '</td><td>' + esc(v.mv) + '</td><td class=num>' + v.stop + '</td><td>' + v.cont
        + (v.cont ? ' <span class=meta>(' + esc(Object.entries(v.into).map(([k, n]) => k + ' ' + n).join(', ')) + ')</span>' : '') + '</td><td class=num>' + v.won + '</td><td class=num>' + v.lost + '</td></tr>').join('')
        : '<tr><td colspan=6 class=meta>' + esc(M.none) + '</td></tr>');
    // 密着有利/起き攻め
    const okm = {}, oko = {}, okh = {}, okpos = {stand: 0, crouch: 0}; let okn = 0, oks = 0;
    ms.forEach(m => (m.ok || []).forEach(x => { okn++;
      const g = okm[x[1]] = okm[x[1]] || {n: 0, s: 0, h: 0, f: {}}; g.n++;
      if (x[3] === 'success') { g.s++; oks++; } else { g.f[x[2]] = (g.f[x[2]] || 0) + 1; if (x[3] === 'hit') g.h++; }
      oko[x[2]] = (oko[x[2]] || 0) + 1;
      if (x[2] === 'guard' && x[4] in okpos) okpos[x[4]]++;
      if (x[3] === 'hit') { const h = okh[x[5] || 'other'] = okh[x[5] || 'other'] || {n: 0, d: 0}; h.n++; h.d += x[6] || 0; } }));
    const okl = Object.fromEntries(D.okopp);
    document.getElementById('okmy').innerHTML = '<tr><th>' + esc(M.okact) + '</th><th>' + esc(M.times) + '</th><th>' + esc(M.oksucc) + '</th><th>' + esc(M.okrate) + '</th><th>' + esc(M.okgothit) + '</th><th>' + esc(M.okfail) + '</th></tr>'
      + (okn ? D.okmy.filter(([k]) => okm[k]).map(([k, lab]) => { const g = okm[k];
        const f = Object.entries(g.f).sort((a, b) => b[1] - a[1]).slice(0, 3).map(([o, c]) => (okl[o] || o) + ' ' + c).join(M.sep);
        return '<tr><td>' + esc(lab) + '</td><td class=num>' + g.n + '</td><td class=num>' + g.s + '</td><td class=num>' + pct(g.s, g.n) + '</td><td class=num>' + g.h + '</td><td>' + esc(f || '-') + '</td></tr>'; }).join('')
        : '<tr><td colspan=6 class=meta>' + esc(M.none) + '</td></tr>');
    document.getElementById('okopp').innerHTML = '<tr><th>' + esc(M.okact) + '</th><th>' + esc(M.times) + '</th><th>' + esc(M.okshare) + '</th></tr>'
      + (okn ? D.okopp.filter(([k]) => oko[k]).map(([k, lab]) => '<tr><td>' + esc(lab) + '</td><td class=num>' + oko[k] + '</td><td class=num>' + pct(oko[k], okn) + '</td></tr>').join('')
        : '<tr><td colspan=3 class=meta>' + esc(M.none) + '</td></tr>');
    document.getElementById('okpos').textContent = okn ? M.okpos.replace('{s}', okpos.stand).replace('{c}', okpos.crouch) : '';
    const hk = Object.entries(okh).sort((a, b) => b[1].n - a[1].n);
    document.getElementById('okhit').innerHTML = '<tr><th>' + esc(M.okreason) + '</th><th>' + esc(M.times) + '</th><th>' + esc(M.damage) + '</th></tr>'
      + (hk.length ? hk.map(([k, h]) => '<tr><td>' + esc(D.okhit[k] || k) + '</td><td class=num>' + h.n + '</td><td class=num>' + h.d + '</td></tr>').join('')
        : '<tr><td colspan=3 class=meta>' + esc(M.none) + '</td></tr>');
    // 相手キャラ別
    const opp = {};
    ms.forEach(m => { const o = opp[m.opp] = opp[m.opp] || {n: 0, pm: 0, pp: 0, dc: 0, dt: 0}; o.n++; o.pm += m.pm; o.pp += m.pp; o.dc += m.dc; o.dt += m.dt; });
    document.getElementById('opps').innerHTML = '<tr><th>' + esc(M.oppchar) + '</th><th>' + esc(M.matches) + '</th><th>' + esc(M.prate) + '</th><th>' + esc(M.hitsper) + '</th><th>' + esc(M.dmgper) + '</th></tr>'
      + Object.entries(opp).sort((a, b) => b[1].n - a[1].n).map(([k, o]) => '<tr><td>' + esc(cn(k)) + '</td><td class=num>' + o.n + '</td><td class=num>' + pct(o.pp, o.pp + o.pm)
        + '</td><td class=num>' + (o.dc / o.n).toFixed(1) + '</td><td class=num>' + Math.round(o.dt / o.n) + '</td></tr>').join('');
    // トレモ練習リスト（期間の絞り込みは効かない）
    const tl = D.training.filter(t => (!selMy.value || t.my_char_id == selMy.value) && (!selOpp.value || t.opp_char_id == selOpp.value)).slice(0, 40);
    document.getElementById('train').innerHTML = '<tr><th>' + esc(M.type) + '</th><th>' + esc(M.oppchar) + '</th><th>' + esc(M.move) + '</th><th>' + esc(M.situation) + '</th><th>' + esc(M.answer) + '</th><th>' + esc(M.missedcol) + '</th><th></th></tr>'
      + (tl.length ? tl.map(t => {
        const ex = t.examples[0];
        const link = ex && ex.report ? '<a style="color:#9cf" href="/reports/' + encodeURIComponent(ex.report) + '">' + esc(M.latest) + '</a>' : '';
        return '<tr><td>' + esc(D.types[t.type] || t.type) + '</td><td>' + esc(t.opp_char) + '</td><td>' + esc(t.mv) + '</td><td>' + esc(t.sit) + '</td><td>' + esc(t.ans) + '</td>'
          + '<td class=num>' + t.stats.missed + ' / ' + t.stats.chances + '</td><td>' + link + '</td></tr>'; }).join('')
        : '<tr><td colspan=7 class=meta>' + esc(M.none) + '</td></tr>');
  }
  draw();
  let rt = 0; window.addEventListener('resize', () => { clearTimeout(rt); rt = setTimeout(draw, 150); });
})();
</script>
"""

TRENDS_MSG = {
    "all": ("すべて", "All"), "matches": ("試合", "Matches"), "prate": ("確反成功率", "Punish rate"),
    "hitsper": ("被弾/試合", "Hits / match"), "dmgper": ("被ダメ/試合", "Damage / match"), "irate": ("割り込み成功率", "Interrupt rate"),
    "mash": ("不利で暴れた", "Mashed while minus"), "missedtip": ("確反見逃し {m} / 機会 {c}", "Missed {m} of {c} punishes"),
    "hitstip": ("被弾 {n} 回・{d} ダメージ", "Hit {n} times, {d} damage"), "causetip": ("{n} 回・平均 {d} ダメージ", "{n} times, avg {d} damage"),
    "avgdmg": ("平均", "avg"), "none": ("データがありません", "No data"), "oppchar": ("相手キャラ", "Opponent"), "move": ("相手の技", "Opponent's move"),
    "times": ("回数", "Times"), "damage": ("ダメージ計", "Total damage"), "maincause": ("主な原因", "Main cause"),
    "type": ("種類", "Type"), "situation": ("状況", "Situation"), "answer": ("取るべき行動", "What to do"),
    "missedcol": ("取れなかった / 機会", "Missed / chances"), "latest": ("最新の場面", "Latest"),
    "rstop": ("止めた", "Stopped"), "rcont": ("続けた", "Continued"), "rwon": ("読み勝ち", "Won"), "rlost": ("読み負け", "Lost"),
    "okact": ("行動", "Action"), "oksucc": ("成功", "Success"), "okrate": ("成功率", "Rate"), "okgothit": ("うち被弾", "Got hit"),
    "okfail": ("失敗したときの相手の行動", "What they did when it failed"), "okshare": ("割合", "Share"),
    "okpos": ("ガードの姿勢: 立ち {s}・しゃがみ {c}", "Block stance: standing {s}, crouching {c}"), "okreason": ("理由", "Reason"),
    "okrate2": ("密着有利/起き攻めの成功率", "Close-range plus / Okizeme success"), "sep": ("・", ", "),
}
TRAINING_TYPE_JA = {"punish": "確定反撃", "interrupt": "割り込み", "turn": "打ち返し", "block": "暴れない", "read": "読み合い",
                    "react": "見てから止める", "impact": "見てからインパクト", "defense": "被弾"}
TRAINING_TYPE_EN = {"punish": "Punish", "interrupt": "Interrupt", "turn": "Take your turn", "block": "Don't mash", "read": "Read",
                    "react": "Stop on reaction", "impact": "Impact on reaction", "defense": "Getting hit"}


def _training_view(it: dict) -> dict:
    """練習リストの1件を、表示用の文（技・状況・取るべき行動）に。"""
    ja = LANG == "ja"
    s, a = it["situation"], it["answer"]
    mv = it.get("opp_move") or f"#{it['opp_action_id']}"
    sit = []
    if it["type"] == "interrupt":
        mv += " → " + (it.get("next_move") or f"#{it.get('next_action_id')}")
        if s.get("gap_frames") is not None:
            sit.append(f"隙間 {s['gap_frames']}F" if ja else f"{s['gap_frames']}F gap")
    if s.get("advantage") is not None:
        sit.append((f"自分 {s['advantage']:+d}F" if ja else f"you {s['advantage']:+d}F"))
    if s.get("distance") is not None:
        sit.append((f"距離 {s['distance']:.2f}" if ja else f"distance {s['distance']:.2f}"))
    if it["type"] == "defense":
        sit.append(damage_cause_label(s.get("cause") or ""))
    if it["type"] == "read":
        fm = it.get("followup_moves") or []
        if fm:
            mv += " → " + " / ".join(fm)
        ch = it.get("opp_choices") or {}
        sit.insert(0, (f"止め {ch.get('stopped', 0)}・続け {ch.get('continued', 0)}" if ja
                       else f"stopped {ch.get('stopped', 0)}, continued {ch.get('continued', 0)}"))
    if s.get("reaction_window") is not None:
        sit.insert(0, f"余裕 {s['reaction_window']}F" if ja else f"{s['reaction_window']}F window")
    if it["type"] == "impact":
        ans = "ドライブインパクト" if ja else "Drive Impact"
    elif it["type"] == "read":
        stop = a.get("if_stopped") or ("打ち返し" if ja else "press")
        ans = (f"止めたら {stop}／続けたらガード" if ja else f"If they stop: {stop} / if they continue: block") + \
            ((f"→ 確反 {a['punish']}" if ja else f" → punish {a['punish']}") if a.get("punish") else "")
    elif it["type"] == "block":
        ans = "ガード" if ja else "Block"
        if a.get("opp_beats_with"):
            ans += (f"（相手の {a['opp_beats_with']} が先に当たる）" if ja else f" (their {a['opp_beats_with']} wins)")
    elif it["type"] == "defense":
        ans = "-"
    else:
        ans = a.get("move") or "-"
    return {**it, "mv": mv, "sit": " · ".join(sit), "ans": ans}


def render_trends(history: MatchHistory, cfg: dict, framedata: dict | None) -> str:
    picked, stats = my_sides(history, cfg)
    matches = []
    for e, s, guessed in picked:
        matches.append({"d": e.get("saved_at") or "", "my": s.get("char_id"), "opp": s.get("opp_char_id"), "g": guessed,
                        "pm": s["punish"]["missed"], "pp": s["punish"]["punished"],
                        "gc": s["gap"]["chances"], "gt": s["gap"]["taken"], "mash": s.get("mash", 0),
                        "dc": s["damage"]["count"], "dt": s["damage"]["total"],
                        "hits": [[h.get("cause"), h.get("opp_move"), h.get("damage") or 0] for h in s.get("hits") or []],
                        "rd": s.get("reads") or [], "ok": s.get("oki") or []})
    chars = {str(c): _char_label(framedata, c) for m in matches for c in (m["my"], m["opp"])}
    training = [_training_view(it) for it in build_training_list(history, cfg, framedata)["items"]]
    data = {"matches": matches, "chars": chars, "training": training,
            "causes": {k: damage_cause_label(k) for k in DAMAGE_CAUSE_JA},
            "okmy": [[k, oki_label("my", k)] for k in OKI_MY_ORDER], "okopp": [[k, oki_label("opp", k)] for k in OKI_OPP_ORDER],
            "okhit": {k: oki_label("hit", k) for k in OKI_HIT_JA},
            "types": TRAINING_TYPE_JA if LANG == "ja" else TRAINING_TYPE_EN,
            "msg": {k: L(ja, en) for k, (ja, en) in TRENDS_MSG.items()}}
    js = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    src_ja = {"online": "オンライン対戦", "replay": "リプレイ", "offline": "CPU戦・トレモ"}
    src_en = {"online": "online matches", "replay": "replays", "offline": "CPU / Training"}
    used = sorted(trend_sources(cfg))
    note = L("集計: " + "・".join(src_ja.get(x, x) for x in used) + "（punish_config.json の trend_sources で変更）。",
             "Counting " + ", ".join(src_en.get(x, x) for x in used) + " (change with trend_sources in punish_config.json). ")
    note += L(f"自分の側: 名前・操作した側で判定 {stats['named']} 試合・使用キャラから推定 {stats['guessed']} 試合"
             + (f"・判定できず除外 {stats['skipped']} 試合（ミラー戦など）" if stats["skipped"] else "") + "。",
             f"Your side: by name or controlled side in {stats['named']} matches, guessed from your characters in {stats['guessed']}"
             + (f", {stats['skipped']} skipped (mirror matches etc.)" if stats["skipped"] else "") + ".")
    if stats["mains"]:
        note += L(" 自分のキャラ: ", " Your characters: ") + "、".join(_char_label(framedata, c) for c in stats["mains"]) + \
            L("（punish_config.json の my_characters で指定できます）", " (set my_characters in punish_config.json to override)")
    opts_n = "".join(f"<option value={v}{' selected' if v == 30 else ''}>{L(f'直近 {v} 試合', f'Last {v}') if v else L('すべての試合', 'All matches')}</option>"
                     for v in (10, 30, 100, 0))
    return (f"<!doctype html><html lang={LANG}><meta charset=utf-8><title>{APP_NAME} {L('傾向・推移', 'trends')}</title>"
            f"<style>{CSS}{TRENDS_CSS}</style><body>"
            f"<a class=back href='/'>{L('← レポート一覧に戻る', '← Back to report list')}</a>"
            f"<h1>{APP_NAME} — {L('負け方の傾向・推移', 'Trends')}</h1><div class=meta>{html.escape(note)}</div>"
            f"<div class=tf>{L('自分のキャラ', 'Your character')} <select id=fmy></select> {L('相手キャラ', 'Opponent')} <select id=fopp></select>"
            f" {L('期間', 'Range')} <select id=fn>{opts_n}</select></div>"
            f"<div id=nodata class=warn style='display:none'>{L('条件に合う試合がありません。', 'No matches for this filter.')}</div>"
            f"<div class=cards id=cards></div>"
            f"<div class=twocol><div class=chart><h3>{L('確反の見逃し率', 'Missed punish rate')}</h3>"
            f"<div class=meta>{L('点 = 1試合（確反の機会があった試合だけ）・線 = 直近5試合の平均。下がるほど良い', 'Dot = one match (with punish chances), line = 5-match average. Lower is better')}</div><div id=c1></div></div>"
            f"<div class=chart><h3>{L('被弾数（コンボの始まり）', 'Times hit (combo starts)')}</h3>"
            f"<div class=meta>{L('点 = 1試合・線 = 直近5試合の平均。下がるほど良い', 'Dot = one match, line = 5-match average. Lower is better')}</div><div id=c2></div></div></div>"
            f"<h2>{L('負け方の傾向（被弾の原因）', 'How you get hit (causes)')}</h2><div class=chart><div class=bars id=causes></div></div>"
            f"<div class=twocol><div><h3>{L('よく食らう相手の技', 'Moves that hit you most')}</h3><table id=moves></table></div>"
            f"<div><h3>{L('相手キャラ別', 'By opponent')}</h3><table id=opps></table></div></div>"
            f"<h3>{L('読み合い（相手の技ごと）', 'Reads (by opponent move)')}</h3>"
            f"<p class=meta>{L('ガードさせて相手が不利になる技から、相手が止めたか・キャンセルやターゲットコンボで続けたか。読み負けの多い順', 'After moves that leave them minus, whether the opponent stopped or continued with a cancel or target combo. Most lost first')}</p>"
            f"<table id=reads></table>"
            f"<h2>{L('密着有利/起き攻め', 'Close-range plus / Okizeme')}</h2>"
            f"<p class=meta>{L('投げが届く距離で 2F 以上有利な場面と、ダウン後の起き攻め（距離を問わない）で、あなたの行動ごとの成功率（ダメージにつながったか）と、相手が取った行動。', 'When you were 2F+ plus at throw range, and every okizeme after a knockdown (any distance): success rate per action (led to damage or not) and what the opponent did.')}</p>"
            f"<div class=twocol><div><h3>{L('あなたの行動', 'What you did')}</h3><table id=okmy></table></div>"
            f"<div><h3>{L('相手の行動', 'What the opponent did')}</h3><table id=okopp></table><p class=meta id=okpos></p></div></div>"
            f"<h3>{L('攻め中の被弾', 'Hit during your offense')}</h3><table id=okhit></table>"
            f"<h2>{L('トレモ練習リスト', 'Training list')}</h2>"
            f"<p class=meta>{L('取れなかった回数の多い順（期間の絞り込みは効きません）。同じ内容を JSON でも保存しています: ', 'Most-missed first (the range filter does not apply). Also saved as JSON: ')}"
            f"<a style='color:#9cf' href='/{TRAINING_FILE}'>{TRAINING_FILE}</a>"
            f"{L('（SF6 の reframework/data にも書き出します。トレモ用MODから読めます）', ' (also written to SF6 reframework/data for a Training Mode mod)')}</p>"
            f"<table id=train></table>"
            f"<script type=application/json id=trdata>{js}</script>{TRENDS_JS}{_newreport_js(True)}</body></html>")


JUMP_FILE = "sf6punish_jump.json"
JUMP_STATUS_FILE = "sf6punish_jump_status.json"


def build_jump_command(body: dict, cfg: dict, now: float | None = None) -> dict:
    """レポートの ▶ から来た要求を、ゲーム側スクリプトへの命令にする。飛び先は場面の少し手前。"""
    rnd, st = body.get("round"), body.get("st")
    if isinstance(rnd, bool) or isinstance(st, bool) or not isinstance(rnd, (int, float)) or not isinstance(st, (int, float)):
        raise ValueError(L("round / st が数値ではありません", "round / st must be numbers"))
    rnd, st = int(rnd), int(st)
    if not 0 <= rnd <= 9 or st < 0:
        raise ValueError(L("round / st の範囲が不正です", "round / st out of range"))
    lead = int(cfg.get("jump_lead_frames", 90))
    now = time.time() if now is None else now
    rid = str(body.get("replay_id") or "")[:32]
    cmd = {"id": str(time.time_ns()), "round": rnd, "st": max(0, st - lead), "replay_id": rid, "at": int(now), "lang": LANG}
    m = re.fullmatch(r"(\d{1,4}),(\d{1,4})", str(body.get("chars") or ""))
    if m:  # オンライン対戦中の記録: 開いているリプレイのキャラが同じときだけ移動する
        cmd["p1_char"], cmd["p2_char"] = int(m.group(1)), int(m.group(2))
    return cmd


def write_jump_command(data_dir: str, cmd: dict) -> None:
    path = os.path.join(data_dir, JUMP_FILE)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cmd, f)
    os.replace(tmp, path)  # ゲーム側が書きかけを読まないように


def read_jump_status(data_dir: str, want_id: str) -> dict:
    try:
        with open(os.path.join(data_dir, JUMP_STATUS_FILE), encoding="utf-8") as f:
            s = json.load(f)
    except (OSError, ValueError):
        s = None
    if not isinstance(s, dict) or str(s.get("id")) != want_id:
        return {"id": want_id, "state": "pending"}
    return {"id": want_id, "state": s.get("state"), "message": s.get("message")}


REPORT_NAME = re.compile(r"^sf6punish_\d{8}_\d{6}_[^/\\]+\.html$")


def capture_for_report(data_dir: str, report_name: str) -> str | None:
    """レポート名（sf6punish_….html）に対応する記録ファイル。無ければ None。"""
    name = os.path.basename(report_name or "")
    if not REPORT_NAME.match(name):
        return None
    path = os.path.join(data_dir, name[:-5] + ".json")
    return path if os.path.isfile(path) else None


def handle_exclude(body: dict, cfg: dict) -> tuple[object, str, bool]:
    """POST /api/exclude の中身を確認して保存する。(キャラID, 技名, 除外するか) を返す。"""
    cid = str(body.get("char", "")).strip()
    name = body.get("name")
    if not cid.isdigit() or not isinstance(name, str) or not 0 < len(name) <= 120:
        raise ValueError(L("キャラか技名が不正です", "invalid character or move name"))
    exclude = bool(body.get("exclude"))
    set_excluded(cfg.get("excluded_moves_file"), cid, name, exclude)
    return cid, name, exclude


def make_handler(report_dir: str, data_dir: str, cfg: dict, reanalyze=None):
    """reanalyze(記録ファイルのパス) を渡すと、除外設定を変えたときにレポートを作り直す。"""
    excluded_path = cfg.get("excluded_moves_file") or DEFAULT_EXCLUDED
    history_path = cfg.get("history_file") or DEFAULT_HISTORY

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):  # コンソールを汚さない
            pass

        def _send(self, code: int, body: str, ctype="text/html; charset=utf-8"):
            data = body.encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def _json(self, code: int, obj: dict):
            return self._send(code, json.dumps(obj, ensure_ascii=False), "application/json; charset=utf-8")

        def do_POST(self):
            route = self.path.split("?", 1)[0]
            if route not in ("/api/jump", "/api/exclude", "/api/cleanup"):
                return self._send(404, "not found", "text/plain; charset=utf-8")
            # Content-Type を JSON に限ることで、他のサイトから勝手に送られるのを防ぐ（ブラウザが事前確認を挟む）
            if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                return self._json(415, {"ok": False, "message": L("Content-Type が不正です", "invalid Content-Type")})
            if route == "/api/exclude":
                return self._exclude()
            if route == "/api/cleanup":
                try:
                    n = min(int(self.headers.get("Content-Length") or 0), 4096)
                    body = json.loads(self.rfile.read(n) or b"{}")
                except (ValueError, OSError):
                    body = {}
                return self._cleanup(body.get("days") if isinstance(body, dict) else None, True)
            try:
                n = min(int(self.headers.get("Content-Length") or 0), 4096)
                cmd = build_jump_command(json.loads(self.rfile.read(n) or b"{}"), cfg)
                write_jump_command(data_dir, cmd)
            except (ValueError, OSError) as e:
                return self._json(400, {"ok": False, "message": L(f"送信できませんでした: {e}", f"Could not send: {e}")})
            return self._json(200, {"ok": True, "id": cmd["id"]})

        def _exclude(self):
            try:
                n = min(int(self.headers.get("Content-Length") or 0), 4096)
                body = json.loads(self.rfile.read(n) or b"{}")
                _, name, exclude = handle_exclude(body, cfg)
            except (ValueError, OSError, AttributeError) as e:
                return self._json(400, {"ok": False, "message": L(f"保存できませんでした: {e}", f"Could not save: {e}")})
            if LANG == "ja":
                msg = f"「{name}」を反撃候補から{'外しました' if exclude else '戻しました'}"
            else:
                msg = f"{'Removed' if exclude else 'Restored'} \"{move_label(name)}\" {'from' if exclude else 'to'} punish options"
            capture = capture_for_report(data_dir, body.get("report", ""))
            if reanalyze and capture:
                try:
                    reanalyze(capture)
                    return self._json(200, {"ok": True, "reanalyzed": True, "message": msg + L("。解析し直しています…", ". Re-analyzing…")})
                except Exception as e:  # 保存はできているので ok のまま知らせる
                    return self._json(200, {"ok": True, "reanalyzed": False, "message": msg + L(f"（解析し直せませんでした: {e}）", f" (re-analysis failed: {e})")})
            return self._json(200, {"ok": True, "reanalyzed": False, "message": msg + L("（次に解析したときに反映されます）", " (applies the next time it is analyzed)")})

        def _cleanup(self, days, delete: bool):
            """GET /api/cleanup?days=N は数えるだけ、POST /api/cleanup {"days": N} で消す。"""
            if isinstance(days, str) and days.isdigit():
                days = int(days)
            if isinstance(days, bool) or days not in CLEANUP_DAYS:
                return self._json(400, {"ok": False, "total": 0,
                                        "message": L("日数が不正です", "invalid number of days")})
            r = cleanup_old_files(report_dir, data_dir, days, delete)
            r["ok"], r["total"] = True, sum(r["counts"].values())
            if not delete:
                r["message"] = (L(f"{days}日より前のファイルはありません", f"No files older than {days} days")
                                if not r["total"] else
                                L(f"{days}日より前の {cleanup_summary(r)} を削除します。元に戻せません。\n"
                                  "傾向の集計（match_history.json）は残ります。",
                                  f"Delete {cleanup_summary(r)} older than {days} days? This cannot be undone.\n"
                                  "The trends (match_history.json) are kept."))
            else:
                r["message"] = L(f"{cleanup_summary(r)} を削除しました", f"Deleted {cleanup_summary(r)}") + \
                    (L(f"（{r['failed']} 件は消せませんでした）", f" ({r['failed']} could not be deleted)") if r["failed"] else "")
            return self._json(200, r)

        def _send_video(self, name: str):
            """録画の mp4。ブラウザがシークできるように Range（一部だけの取得）に応える。"""
            full = os.path.join(video_dir_of(report_dir), name)
            if not VIDEO_FILE_NAME.match(name) or not os.path.isfile(full):
                return self._send(404, "not found", "text/plain; charset=utf-8")
            size = os.path.getsize(full)
            start, end = 0, size - 1
            m = re.fullmatch(r"bytes=(\d*)-(\d*)", (self.headers.get("Range") or "").strip())
            partial = bool(m and (m.group(1) or m.group(2)))
            if partial:
                if m.group(1):
                    start = int(m.group(1))
                    if m.group(2):
                        end = min(int(m.group(2)), size - 1)
                else:  # 末尾の n バイト
                    start = max(0, size - int(m.group(2)))
                if start >= size or start > end:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{size}")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
            length = end - start + 1
            self.send_response(206 if partial else 200)
            self.send_header("Content-Type", "video/mp4")
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(length))
            if partial:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            try:
                with open(full, "rb") as f:
                    f.seek(start)
                    left = length
                    while left > 0:
                        chunk = f.read(min(1 << 20, left))
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                        left -= len(chunk)
            except OSError:  # ブラウザがシークで読み込みを打ち切ったときなど
                pass

        def do_GET(self):
            path, _, query = self.path.partition("?")
            if path.startswith("/reports/videos/"):
                return self._send_video(os.path.basename(path))
            if path == "/api/latest":
                return self._json(200, dict(_LATEST))
            if path == "/api/cleanup":
                from urllib.parse import parse_qs
                return self._cleanup((parse_qs(query).get("days") or [""])[0], False)
            if path == "/api/jump_status":
                from urllib.parse import parse_qs
                want = (parse_qs(query).get("id") or [""])[0]
                return self._json(200, read_jump_status(data_dir, want))
            if path in ("/", "/index.html"):
                return self._send(200, render_index(report_dir))
            if path == "/trends":
                return self._send(200, render_trends(MatchHistory(history_path), cfg, framedata_for(cfg)))
            if path == "/" + TRAINING_FILE:
                try:
                    with open(os.path.join(report_dir, TRAINING_FILE), encoding="utf-8") as f:
                        return self._send(200, f.read(), "application/json; charset=utf-8")
                except OSError:
                    return self._send(200, json.dumps(build_training_list(MatchHistory(history_path), cfg, framedata_for(cfg)),
                                                      ensure_ascii=False, indent=1), "application/json; charset=utf-8")
            if path.startswith("/reports/"):
                name = os.path.basename(path[len("/reports/"):])
                full = os.path.join(report_dir, name)
                capture = capture_for_report(data_dir, name) if reanalyze else None
                if capture and os.path.isfile(full) and os.path.isfile(excluded_path) and \
                        os.path.getmtime(excluded_path) > os.path.getmtime(full):
                    try:  # 除外設定がレポートより新しければ、開いたときに作り直す
                        reanalyze(capture)
                    except Exception:
                        pass
                if name.endswith(".html") and os.path.isfile(full):
                    with open(full, encoding="utf-8") as f:
                        return self._send(200, f.read())
            self._send(404, "not found", "text/plain; charset=utf-8")

    return Handler


def start_server(report_dir: str, data_dir: str, cfg: dict, port: int, reanalyze=None) -> ThreadingHTTPServer:
    os.makedirs(report_dir, exist_ok=True)
    srv = ThreadingHTTPServer(("127.0.0.1", port), make_handler(report_dir, data_dir, cfg, reanalyze))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def cmd_watch(args, cfg):
    data_dir = args.data_dir or cfg.get("sf6_data_dir") or guess_data_dir()
    if not data_dir or not os.path.isdir(data_dir):
        sys.exit(L("SF6 の reframework/data フォルダが見つかりません。--data-dir か punish_config.json の sf6_data_dir で指定してください。",
                   "Could not find SF6's reframework/data folder. Set it with --data-dir or sf6_data_dir in punish_config.json."))
    port = int(args.port or cfg.get("server_port", 8765))
    db = LearnedDB(cfg.get("learned_moves_file") or DEFAULT_LEARNED)
    moves_dir = args.moves_dir or cfg.get("moves_dir")
    lock = threading.Lock()  # 監視ループとレポート画面からの解析し直しが同時に DB を触らないように
    history = MatchHistory(cfg.get("history_file") or DEFAULT_HISTORY)

    def reanalyze(path):
        with lock:
            write_report(path, cfg, args.out, moves_dir, db, history, data_dir)

    try:
        start_server(args.out, data_dir, cfg, port, reanalyze)
    except OSError as e:
        sys.exit(L(f"ポート {port} を使えません（{e}）。punish_config.json の server_port を変えてください。",
                   f"Port {port} is not available ({e}). Change server_port in punish_config.json."))
    base = f"http://127.0.0.1:{port}"
    recorder = start_video_recorder(data_dir, args.out, cfg)
    try:
        _watch_loop(args, cfg, data_dir, db, moves_dir, lock, base, recorder is not None, history)
    finally:
        if recorder:
            recorder.stop()


def _watch_loop(args, cfg, data_dir, db, moves_dir, lock, base, recording=False, history=None):
    print(L(f"監視中: {data_dir}\nレポート一覧: {base}/\nリプレイを最後まで再生すると自動で解析します（Ctrl+C で終了）",
            f"Watching: {data_dir}\nReports: {base}/\nPlay a replay to the end and it is analyzed automatically (Ctrl+C to quit)"))
    if not my_names_of(cfg):
        print(L("※ 自分のCFN名が設定されていないため、両方のプレイヤーを解析します（setup.bat で設定できます）。",
                "Note: my_names in punish_config.json is not set to your CFN name, so both players are analyzed (run setup.bat to set it)."))
    if not args.no_open:
        # 対戦しながら記録した試合はブラウザを前に出さず、開いているページに表示するので、最初に一覧を開いておく
        webbrowser.open(f"{base}/")
    existing = capture_files(data_dir)
    learned_now = 0
    with lock:
        for path in existing:  # 過去の記録からも技を実測しておく
            try:
                learned_now += db.add_replay(load_replay(path))
            except Exception:
                pass
        db.save()
    if learned_now:
        print(L(f"過去の記録から技を {learned_now} 回分実測しました", f"Measured {learned_now} move samples from earlier captures"))
    if history is not None:
        with lock:
            if backfill_history(history, existing, cfg, moves_dir, db):
                db.save()
            write_training_list(history, cfg, framedata_for(cfg), [args.out, data_dir])
    seen = set(existing)
    if args.all:
        seen = set()
    sizes: dict = {}
    while True:
        for path in capture_files(data_dir):
            if path in seen:
                continue
            size = os.path.getsize(path)
            if sizes.get(path) != size:  # 書き込み中かもしれないので、サイズが落ち着くまで待つ
                sizes[path] = size
                continue
            seen.add(path)
            try:
                if recording:  # 録画の仕上げを待ってからレポートを作る（🎬 を付け、場面を切り出すため）
                    wait_video_ready(video_dir_of(args.out), path)
                with lock:
                    out, result = write_report(path, cfg, args.out, moves_dir, db, history, data_dir)
                print(f"[{time.strftime('%H:%M:%S')}] {os.path.basename(path)} → {summary_line(result)}")
                note_new_report(os.path.basename(out))
                if args.no_open:
                    pass
                elif opens_browser_after(result["replay"].info, cfg):
                    webbrowser.open(f"{base}/reports/{os.path.basename(out)}")
                else:
                    print(L("  → ブラウザで開いているページに表示します（ゲームの画面はそのまま）",
                            "  → Shown in the page already open in your browser (the game keeps focus)"))
            except Exception as e:  # 1ファイルの失敗で監視を止めない
                print(L(f"解析エラー: {path}: {e}", f"Analysis error: {path}: {e}"))
        time.sleep(1.0)


CAPTURE_NAME = re.compile(r"^sf6punish_\d{8}_\d{6}_.+\.json$")


def capture_files(data_dir: str) -> list:
    """記録ファイル（sf6punish_<日付>_<時刻>_<ID>.json）だけ。ジャンプ命令や調査用のファイルは除く。"""
    return sorted(p for p in glob.glob(os.path.join(data_dir, "sf6punish_*.json"))
                  if CAPTURE_NAME.match(os.path.basename(p)))


def cmd_analyze(args, cfg):
    db = LearnedDB(cfg.get("learned_moves_file") or DEFAULT_LEARNED)
    history = MatchHistory(cfg.get("history_file") or DEFAULT_HISTORY)
    out, result = write_report(args.file, cfg, args.out, args.moves_dir or cfg.get("moves_dir"), db, history)
    print(summary_line(result))
    print(L(f"レポート: {out}", f"Report: {out}"))
    if args.open:
        webbrowser.open("file:///" + out.replace("\\", "/"))


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")  # CFN名の絵文字などで落ちないように
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(description=APP_NAME)
    ap.add_argument("--config", default=DEFAULT_CONFIG)
    ap.add_argument("--out", default=DEFAULT_REPORT_DIR, help="output folder for HTML reports")
    ap.add_argument("--moves-dir", help="folder with sf6_moves name files (optional)")
    ap.add_argument("--lang", choices=("en", "ja"), help="display language (overrides \"language\" in punish_config.json)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    w = sub.add_parser("watch", help="watch the SF6 folder and analyze new captures")
    w.add_argument("--data-dir", help="SF6 reframework/data folder")
    w.add_argument("--no-open", action="store_true", help="don't open the browser automatically")
    w.add_argument("--all", action="store_true", help="also analyze existing captures")
    w.add_argument("--port", type=int, help="report server port (default 8765)")
    a = sub.add_parser("analyze", help="analyze one capture file")
    a.add_argument("file")
    a.add_argument("--open", action="store_true")
    args = ap.parse_args(argv)
    try:
        cfg = load_config(args.config)
    except json.JSONDecodeError as e:
        # 書き換えでダブルクォートやカンマを消してしまったとき。言語設定も読めないので両方で出す
        sys.exit(f"punish_config.json の {e.lineno} 行目 {e.colno} 文字目あたりの書き方が正しくありません"
                 f"（ダブルクォート \" やカンマ , が消えていないか確認してください）。\n"
                 f"punish_config.json is not valid JSON near line {e.lineno}, column {e.colno} "
                 f"(check that no double quote \" or comma , was removed).\n({e.msg})")
    set_language({"language": args.lang} if args.lang else cfg)
    if args.cmd == "watch":
        cmd_watch(args, cfg)
    else:
        cmd_analyze(args, cfg)


if __name__ == "__main__":
    main()
