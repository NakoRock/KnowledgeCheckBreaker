"""合成データで解析ロジックを確認するテスト。  python -m unittest discover tests"""
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "analyzer"))
import sf6_punish as sp  # noqa: E402

# 実際の除外設定（excluded_moves.json）がテストに影響しないように、存在しない場所を指しておく
sp.LANG = "ja"  # テストは日本語表示の文言で確認する
sp.DEFAULT_EXCLUDED = os.path.join(tempfile.mkdtemp(), "excluded_moves.json")

sp.GAME_PATCH = ("20000101", "20000101_000000")   # テストの記録（2026-12-01 など）を調整後として扱う
ACT = {"FOOTWORK": 0, "ATCK": 1, "DEF": 2, "DAMAGE": 3, "WALK": 4, "SUPER": 5, "SPECIAL": 6, "HOLD": 7}
PCOLS = ["action_id", "action_frame", "end_frame", "margin_frame", "act_st", "hitstun", "blockstun",
         "hitstop", "hp", "posX", "posY", "drive", "burnout", "combo_count", "combo_damage", "counter_fw", "counter_dm",
         "super", "facing", "atk_x", "thr_x", "hurt_x", "thurt_x", "shot_x"]


def idle(x):
    return {"action_id": 1, "action_frame": 0, "end_frame": 60, "margin_frame": 0, "act_st": ACT["FOOTWORK"],
            "hitstun": 0, "blockstun": 0, "hitstop": 0, "hp": 10000, "posX": x, "posY": 0.0, "drive": 60000,
            "burnout": 0, "combo_count": 0, "combo_damage": 0, "counter_fw": 0, "counter_dm": 0, "super": 0,
            "facing": None, "atk_x": None, "thr_x": None, "hurt_x": None, "thurt_x": None, "shot_x": None}


class Sim:
    """P2 が技を出し、P1 がガードする場面を1フレームずつ組み立てる。"""

    def __init__(self, dist=1.5):
        self.t = 0
        self.rows = []
        self.p = [idle(-dist / 2), idle(dist / 2)]
        self.p2_names = None  # P2 の action_id → ゲーム内部の技名（記録スクリプトの move_names）

    def step(self, n=1):
        for _ in range(n):
            self.t += 1
            row = [self.t, 0, 99, 4]
            for pl in self.p:
                row += [pl[c] for c in PCOLS]
            self.rows.append(row)
            for pl in self.p:  # 毎フレームの自然な変化
                if pl["act_st"] in (ACT["ATCK"], ACT["SPECIAL"]):
                    pl["action_frame"] += 1
                if pl["hitstop"] > 0:
                    pl["hitstop"] -= 1
                elif pl["blockstun"] > 0:
                    pl["blockstun"] -= 1
                    if pl["blockstun"] == 0:
                        pl.update(act_st=ACT["FOOTWORK"], action_id=1)
                elif pl["hitstun"] > 0:
                    pl["hitstun"] -= 1

    def blocked_move(self, recovery_after_block, defender_action=None, cancel_into_pressure=False):
        """P2 の技を P1 がガード。recovery_after_block = P1 が動けるようになってから P2 が動けるまでのF数。"""
        atk, d = self.p[1], self.p[0]
        atk.update(action_id=600, action_frame=0, end_frame=40, act_st=ACT["ATCK"])
        self.step(5)                                   # 発生
        d.update(blockstun=15, hitstop=10, act_st=ACT["DEF"], action_id=50)
        atk["hitstop"] = 10
        if cancel_into_pressure:
            self.step(20)
            atk.update(action_id=601, action_frame=0)  # P1 がガード硬直中にキャンセル
            self.step(8)                                # P1 は動けるようになるが…
            d.update(blockstun=12, hitstop=8, act_st=ACT["DEF"])  # 2段目をまたガード
            self.step(25)
            atk.update(act_st=ACT["FOOTWORK"], action_id=1)
            self.step(10)
            return
        self.step(25)                                  # ヒットストップ10 + ガード硬直15 → P1 が動ける
        if defender_action == "punish":
            d.update(act_st=ACT["ATCK"], action_id=300, action_frame=0)
            self.step(3)
            atk.update(hitstun=30, act_st=ACT["DAMAGE"], hp=8800, counter_fw=1)
            d.update(combo_count=1, combo_damage=1200)
            self.step(3)
            atk["counter_fw"] = 0
            self.step(30)
            d.update(combo_count=0, act_st=ACT["FOOTWORK"], action_id=1)
            atk.update(act_st=ACT["FOOTWORK"], action_id=1)
            self.step(10)
            return
        self.step(recovery_after_block)
        atk.update(act_st=ACT["FOOTWORK"], action_id=1)
        self.step(20)

    def save(self, path):
        cols = ["stage_timer", "round", "round_timer", "fight_st"] + \
            [f"{s}.{c}" for s in ("p1", "p2") for c in PCOLS]
        data = {"format": "sf6punish", "version": 1, "missing_value": -99999, "columns": cols,
                "info": {"p1_name": "me", "p2_name": "opp", "p1_char_id": 1, "p2_char_id": 10,
                         "act_st_names": {str(v): k for k, v in ACT.items()},
                         **({"move_names": {"p2": {f"{k:04d}": v for k, v in self.p2_names.items()}}} if self.p2_names else {})},
                "frames": self.rows}
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f)


CFG = {"my_names": ["me"], "advantage_offset": 0, "max_window_frames": 90,
       "characters": {"default": [{"name": "4F", "startup": 4, "max_distance": 1.7},
                                  {"name": "6F", "startup": 6, "max_distance": 2.3}]}}


def run(sim, framedata=None, cfg=CFG):
    with tempfile.TemporaryDirectory() as td:
        path = os.path.join(td, "sf6punish_test.json")
        sim.save(path)
        res = sp.analyze(path, cfg, framedata={} if framedata is None else framedata)
        html = sp.render_html(res)
    assert "確反見逃しチェック" in html
    [side] = res["sides"]
    return side.events


class AnalyzerTest(unittest.TestCase):
    def test_missed_punish(self):
        s = Sim()
        s.step(10)
        s.blocked_move(6)
        [ev] = run(s)
        self.assertEqual(ev.outcome, "missed")
        self.assertEqual(ev.advantage, 6)
        self.assertTrue(ev.best_option.startswith("6F"), ev.best_option)
        self.assertEqual(ev.attacker_action, 600)

    def test_minus_3_is_safe(self):
        s = Sim()
        s.step(10)
        s.blocked_move(3)
        [ev] = run(s)
        self.assertEqual(ev.outcome, "not_punishable")

    def test_attacker_plus(self):
        s = Sim()
        s.step(10)
        atk = s.p[1]
        atk.update(action_id=600, action_frame=0, end_frame=40, act_st=ACT["ATCK"])
        s.step(5)
        s.p[0].update(blockstun=15, hitstop=10, act_st=ACT["DEF"])
        atk["hitstop"] = 10
        s.step(23)
        atk.update(act_st=ACT["FOOTWORK"], action_id=1)   # P1 より2F早く動ける
        s.step(20)
        [ev] = run(s)
        self.assertEqual(ev.advantage, -2)
        self.assertEqual(ev.outcome, "not_punishable")

    def test_punished(self):
        s = Sim()
        s.step(10)
        s.blocked_move(6, defender_action="punish")
        [ev] = run(s)
        self.assertEqual(ev.outcome, "punished")
        self.assertEqual(ev.punish_damage, 1200)
        self.assertTrue(ev.punish_counter)

    def test_too_far(self):
        s = Sim(dist=3.5)
        s.step(10)
        s.blocked_move(6)
        [ev] = run(s)
        self.assertEqual(ev.outcome, "not_punishable")
        self.assertIn("距離", ev.note)

    def test_far_but_4f_range_only_6f_in_range(self):
        s = Sim(dist=2.0)   # 4F は届かないが 6F は届く距離で -5 → 確反なし
        s.step(10)
        s.blocked_move(5)
        [ev] = run(s)
        self.assertEqual(ev.outcome, "not_punishable")

    def test_blockstring_is_pressure_or_safe(self):
        s = Sim()
        s.step(10)
        s.blocked_move(0, cancel_into_pressure=True)
        evs = run(s)
        self.assertFalse(any(e.outcome == "missed" for e in evs[:1]), [(e.outcome, e.advantage) for e in evs])

    def test_two_events_in_one_round(self):
        s = Sim()
        s.step(10)
        s.blocked_move(6)
        s.step(30)
        s.blocked_move(6, defender_action="punish")
        evs = run(s)
        self.assertEqual([e.outcome for e in evs], ["missed", "punished"])


FD = sp.load_framedata()


class FrameDataTest(unittest.TestCase):
    def test_all_characters_present(self):
        self.assertEqual(len(FD), 32)
        for cid, c in FD.items():
            self.assertTrue(any(m["punish"] and m["startup"] == 5 and m["cat"] == "T" for m in c["moves"]), c["en"])

    def test_raw_checksums(self):
        sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
        import glob
        from verify_raw import check
        paths = glob.glob(os.path.join(os.path.dirname(__file__), "..", "tools", "raw", "*.txt"))
        self.assertEqual(len(paths), 32)
        self.assertTrue(all(check(p) for p in paths))

    def test_ryu_options(self):
        opts = sp.options_for({}, "Ryu", 1, FD)
        names = {o.name: o for o in opts}
        self.assertEqual(names["しゃがみ弱P（ジャブ）"].startup, 4)
        self.assertEqual(names["OD 昇龍拳"].resource, "OD")
        self.assertNotIn("不破三連撃（2段目）", names)      # 連携の途中は除外
        self.assertNotIn("SA3 真・昇龍拳", names)           # SAは既定で除外
        self.assertIn("SA3 真・昇龍拳", {o.name for o in sp.options_for({"include_super": True}, "Ryu", 1, FD)})

    def test_manual_override_wins(self):
        cfg = {"characters": {"Ryu": [{"name": "x", "startup": 9, "max_distance": 1}]}}
        self.assertEqual([o.name for o in sp.options_for(cfg, "Ryu", 1, FD)], ["x"])

    def test_reach_override(self):
        cfg = {"reach_overrides": {"リュウ": {"しゃがみ中K（くるぶしキック）": 3.3}}}
        o = {o.name: o for o in sp.options_for(cfg, "Ryu", 1, FD)}["しゃがみ中K（くるぶしキック）"]
        self.assertEqual(o.max_distance, 3.3)

    def test_ryu_missed_with_official_data(self):
        s = Sim()
        s.step(10)
        s.blocked_move(6)
        [ev] = run(s, framedata=FD, cfg={"my_names": ["me"]})
        self.assertEqual(ev.outcome, "missed")
        self.assertTrue(ev.best_option.startswith("立ち中P"), ev.best_option)
        self.assertTrue(ev.fastest_option.endswith("（4F）"), ev.fastest_option)

    def test_od_needs_drive(self):
        opts = [sp.PunishOption("OD 技", 5, 2.0, "OD", "S")]
        def ev(drive, burnout=False):
            e = sp.BlockEvent(defender=0, round=0, round_timer=99, stage_timer=0, attacker_action=1,
                              attacker_action_frame=0, distance=1.0, advantage=5, advantage_source="observed",
                              outcome="pending", defender_burnout=burnout, defender_drive=drive)
            sp.judge(e, opts)
            return e
        self.assertEqual(ev(30000).outcome, "missed")
        low = ev(10000)
        self.assertEqual(low.outcome, "not_punishable")
        self.assertIn("ゲージ", low.note)
        self.assertEqual(ev(60000, burnout=True).outcome, "not_punishable")

    def test_super_needs_gauge(self):
        opts = [sp.PunishOption("SA3 技", 5, 3.0, "SA3", "A")]
        e = sp.BlockEvent(defender=0, round=0, round_timer=99, stage_timer=0, attacker_action=1,
                          attacker_action_frame=0, distance=1.0, advantage=6, advantage_source="observed",
                          outcome="pending", defender_super=20000)
        sp.judge(e, opts)
        self.assertEqual(e.outcome, "not_punishable")
        e.outcome, e.defender_super = "pending", 30000
        sp.judge(e, opts)
        self.assertEqual(e.outcome, "missed")


class HitboxTest(unittest.TestCase):
    """当たり判定のデータがある場合: 技の発生・リーチを実測し、相手のやられ判定までの距離で判定する。"""

    def make(self, reach):
        s = Sim(dist=2.0)                        # P1 x=-1.0 / P2 x=+1.0
        me, opp = s.p
        me.update(facing=1, hurt_x=-0.6, thurt_x=-0.8)
        opp.update(facing=-1, hurt_x=0.6, thurt_x=0.8)   # P1 から相手のやられ判定まで 1.6
        s.step(10)
        # P1 がニュートラルから技#300 を出す（6F目に攻撃判定）→ 発生6F・リーチ reach として実測される
        me.update(act_st=ACT["ATCK"], action_id=300, action_frame=0)
        s.step(5)
        me["atk_x"] = -1.0 + reach
        s.step(3)
        me["atk_x"] = None
        s.step(10)
        me.update(act_st=ACT["FOOTWORK"], action_id=1)
        s.step(10)
        s.blocked_move(6)                        # 相手 -6F
        return s

    def test_learn_samples(self):
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "sf6punish_a.json")
            self.make(1.8).save(path)
            db = sp.LearnedDB(os.path.join(td, "learned.json"))
            self.assertGreater(db.add_replay(sp.load_replay(path)), 0)
            self.assertEqual(db.add_replay(sp.load_replay(path)), 0)  # 同じファイルは二重に数えない
            db.save()
            mv = sp.LearnedDB(os.path.join(td, "learned.json")).moves(1)["300"]
            self.assertEqual(mv["startup"], 6)
            self.assertAlmostEqual(mv["reach"], 1.8, places=3)
            self.assertIsNone(mv["resource"])

    def test_reaches_is_missed(self):
        [ev] = run(self.make(1.8))
        self.assertEqual(ev.outcome, "missed")
        self.assertIn("技#300（6F）", ev.best_option)

    def test_too_short_is_not_punishable(self):
        cfg = dict(CFG, characters={"default": []})
        [ev] = run(self.make(1.4), cfg=cfg)
        self.assertEqual(ev.outcome, "not_punishable")
        self.assertIn("届かない", ev.note)

    def test_unmeasured_move_is_unverified(self):
        [ev] = run(self.make(1.4))               # 実測した技は届かないが、未実測の「4F」「6F」がある
        self.assertEqual(ev.outcome, "unverified")
        self.assertIn("4F", ev.note)

    def test_official_name_for_learned_move(self):
        fd = {"1": {"name": "リュウ", "en": "Ryu", "moves": [
            {"cat": "N", "name": "しゃがみ中P", "startup": 6, "punish": True, "resource": None, "reach": 2.1},
            {"cat": "N", "name": "立ち弱P", "startup": 4, "punish": True, "resource": None, "reach": 1.6}]}}
        [ev] = run(self.make(1.8), framedata=fd)
        self.assertEqual(ev.outcome, "missed")
        self.assertEqual(ev.best_option, "しゃがみ中P（6F）")


class ReachProfileTest(unittest.TestCase):
    """前進しながら判定が伸びる技（昇龍拳など）は、相手の硬直中に当たるフレームのリーチで判定する。"""

    def make(self, recovery):
        s = Sim(dist=2.0)                        # 相手のやられ判定まで 1.6
        me, opp = s.p
        me.update(facing=1, hurt_x=-0.6, thurt_x=-0.8)
        opp.update(facing=-1, hurt_x=0.6, thurt_x=0.8)
        s.step(10)
        me.update(act_st=ACT["ATCK"], action_id=300, action_frame=0)
        s.step(5)
        me["atk_x"] = -1.0 + 1.4                 # 発生6F: リーチ 1.4
        s.step(1)
        me["atk_x"] = -1.0 + 1.8                 # 1F後にはリーチ 1.8 まで伸びる
        s.step(3)
        me["atk_x"] = None
        s.step(10)
        me.update(act_st=ACT["FOOTWORK"], action_id=1)
        s.step(10)
        s.blocked_move(recovery)
        return s

    def test_profile_is_learned(self):
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "sf6punish_a.json")
            self.make(6).save(path)
            db = sp.LearnedDB()
            db.add_replay(sp.load_replay(path))
            mv = db.moves(1)["300"]
        self.assertEqual(mv["startup"], 6)
        self.assertAlmostEqual(mv["reach"], 1.8, places=3)
        self.assertAlmostEqual(mv["profile"][0], 1.4, places=3)
        self.assertAlmostEqual(mv["profile"][1], 1.8, places=3)

    def test_extended_part_too_late(self):
        cfg = dict(CFG, characters={"default": []})
        [ev] = run(self.make(6), cfg=cfg)        # 相手 -6F: 6F目（リーチ1.4）しか間に合わない → 届かない
        self.assertEqual(ev.outcome, "not_punishable")

    def test_extended_part_in_time(self):
        cfg = dict(CFG, characters={"default": []})
        [ev] = run(self.make(7), cfg=cfg)        # 相手 -7F: 7F目（リーチ1.8）も間に合う → 見逃し
        self.assertEqual(ev.outcome, "missed")


def gap_string(gap, press=False, hit=False, sim=None, knockdown=False):
    """P2 が攻撃を続けたまま、P1 のガード硬直が明けてから gap F 後に次の攻撃を当てる連携。"""
    s = sim or Sim()
    atk, d = s.p[1], s.p[0]
    s.step(10)
    atk.update(action_id=600, action_frame=0, end_frame=200, act_st=ACT["ATCK"])
    s.step(5)
    d.update(blockstun=15, hitstop=10, act_st=ACT["DEF"], action_id=50)
    atk["hitstop"] = 10
    s.step(25)                                   # 次のフレームで P1 のガード硬直が明ける
    if press:
        d.update(act_st=ACT["ATCK"], action_id=300, action_frame=0)
    s.step(gap)
    if knockdown:   # ダウンする攻撃: のけぞり時間は 0 のまま被弾状態になる
        d.update(hitstop=8, act_st=ACT["DAMAGE"], action_id=280)
    elif hit:
        d.update(hitstun=20, hitstop=8, act_st=ACT["DAMAGE"], action_id=60)
    else:
        d.update(blockstun=12, hitstop=8, act_st=ACT["DEF"], action_id=50)
    s.step(25)
    atk.update(act_st=ACT["FOOTWORK"], action_id=1)
    d.update(act_st=ACT["FOOTWORK"], action_id=1)
    s.step(20)
    return s


class GapTest(unittest.TestCase):
    """相手の連携の隙間（ぼったくり）に割り込めたか。"""

    def test_interruptible(self):
        ev = run(gap_string(5))[0]
        self.assertEqual((ev.outcome, ev.gap_frames, ev.gap_outcome), ("pressure", 5, "interruptible"))
        self.assertTrue(ev.best_option.startswith("4F"), ev.best_option)

    def test_frame_trap(self):
        ev = run(gap_string(3))[0]
        self.assertEqual((ev.gap_frames, ev.gap_outcome), (3, "trap"))
        self.assertIn("ガード", ev.note)

    def test_pressed_into_frame_trap(self):
        ev = run(gap_string(3, press=True, hit=True))[0]
        self.assertEqual(ev.gap_outcome, "trap_crushed")
        self.assertTrue(ev.gap_hit and ev.gap_pressed)

    def test_pressed_but_could_have_interrupted(self):
        ev = run(gap_string(5, press=True, hit=True))[0]
        self.assertEqual(ev.gap_outcome, "crushed")

    def test_knockdown_hit_in_gap(self):
        # 以前は被弾を見落とし、相手の必殺技が終わるまでを硬直とみなして「相手 -65F の見逃し」になっていた
        evs = run(gap_string(5, press=True, knockdown=True))
        self.assertEqual((evs[0].outcome, evs[0].gap_outcome, evs[0].gap_hit), ("pressure", "crushed", True))
        self.assertFalse(any(e.outcome == "missed" for e in evs))

    def test_inconsistent_learned_move_is_not_an_option(self):
        db = sp.LearnedDB()
        db.chars = {"1": {"500": {"n": 4, "kind": {"strike": 4}, "startup": {"23": 1, "29": 1, "40": 1, "41": 1},
                                  "res": {"none": 4}, "reach": [3.0, 3.1, 3.2, 3.3], "prof": []},
                          "600": {"n": 4, "kind": {"strike": 4}, "startup": {"4": 4},
                                  "res": {"none": 4}, "reach": [1.0] * 4, "prof": []}}}
        names = [o.name for o in sp.learned_options(db, 1, {}, {}, {})]
        self.assertEqual(names, ["技#600"])

    def test_report_section(self):
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "sf6punish_test.json")
            gap_string(5).save(path)
            html = sp.render_html(sp.analyze(path, CFG, framedata={}))
        self.assertIn("割り込めた連携", html)
        self.assertIn("<td class=adv>5F</td>", html)

    def test_hitbox_reach_for_gap(self):
        cfg = dict(CFG, characters={"default": []})
        for gap, want in ((6, "interruptible"), (5, "trap")):
            s = HitboxTest().make(1.8)           # 技#300（発生6F・リーチ1.8）を実測させる
            s.p[1].update(facing=-1, hurt_x=0.6, thurt_x=0.8)
            evs = [e for e in run(gap_string(gap, sim=s), cfg=cfg) if e.gap_outcome]
            self.assertEqual(evs[-1].gap_outcome, want, gap)


CANCEL_NAMES = {600: "ATK_5MP", 601: "ATK_5MP_HP", 501: "ATK_CTA_DASH", 602: "SPA_X_End",
                700: "SPA_SYORYU_START", 701: "SPA_SYORYU_END", 1: "BAS_STD_Loop"}


def cancel_string(steps, hit=True, first=600):
    """P2 の技#600 を P1 がガード → steps の順に P2 が行動を変える → hit なら P1 の SA が当たる。
    steps: [(ガード硬直が明ける何F前か, action_id, act_st, フレームを続けるか)]。
    フレームを続ける = 技の後半への切り替わり（キャンセルではない）。"""
    s = Sim()
    s.p2_names = CANCEL_NAMES
    atk, d = s.p[1], s.p[0]
    s.step(10)
    atk.update(action_id=first, action_frame=0, end_frame=40, act_st=ACT["ATCK"])
    s.step(5)
    d.update(blockstun=15, hitstop=10, act_st=ACT["DEF"], action_id=50)
    atk["hitstop"] = 10
    left = 25                                            # P1 のガード硬直が明けるまで
    for before, aid, st, cont in steps:
        s.step(left - before)
        left = before
        atk.update(action_id=aid, act_st=ACT[st])
        if not cont:
            atk["action_frame"] = 0
    s.step(left)
    if hit:
        d.update(act_st=ACT["SUPER"], action_id=1200, action_frame=0)
        s.step(1)
        atk.update(hitstun=30, act_st=ACT["DAMAGE"], hp=8000, action_id=280)
        d.update(combo_count=1, combo_damage=2000)
        s.step(33)
        d.update(combo_count=0, act_st=ACT["FOOTWORK"], action_id=1)
    else:
        s.step(10)
    atk.update(act_st=ACT["FOOTWORK"], action_id=1)
    s.step(10)
    return s


def run_with_html(sim):
    with tempfile.TemporaryDirectory() as td:
        path = os.path.join(td, "sf6punish_test.json")
        sim.save(path)
        res = sp.analyze(path, CFG, framedata={})
        return res["sides"][0].events, sp.render_html(res)


class InterruptTest(unittest.TestCase):
    """確定反撃は、ガードさせた技そのものの硬直だけで決まる。相手がキャンセルして次の行動を出したら、
    その後どうするかは相手しだいなので確反の場面ではなく、そこに当てたら「割り込み」。"""

    def test_hit_right_after_blockstun_is_not_a_punish(self):
        # ガード硬直が明けたフレームに次の攻撃を食らった。以前は被弾のヒットストップまでガードに含めてしまい、
        # 被弾中の時間を「相手の隙」と数えて「相手 -11F の見逃し」になっていた
        evs = run(gap_string(0, hit=True))
        self.assertFalse(any(e.outcome in ("missed", "punished") for e in evs), [(e.outcome, e.advantage) for e in evs])
        self.assertEqual((evs[0].outcome, evs[0].gap_frames, evs[0].gap_hit), ("pressure", 0, True))

    def test_hit_after_cancel_is_interrupt(self):
        evs, html = run_with_html(cancel_string([(1, 601, "ATCK", False)]))
        ev = [e for e in evs if e.gap_outcome == "interrupted"][0]
        self.assertEqual((ev.outcome, ev.attacker_action, ev.next_action, ev.punish_damage), ("pressure", 600, 601, 2000))
        self.assertIsNone(ev.advantage)
        self.assertFalse(any(e.outcome == "punished" for e in evs))
        self.assertIn("割り込み成功", html)
        self.assertIn("2000ダメージ", html)

    def test_rush_then_same_move_is_interrupt(self):
        # 立ち強P → ドライブラッシュ → 立ち強P（同じ技番号）の2発目に当てた。以前は「相手 -26F の反撃成功」になっていた
        evs = run(cancel_string([(12, 501, "SPECIAL", False), (3, 600, "ATCK", False)]))
        ev = [e for e in evs if e.gap_outcome == "interrupted"][0]
        self.assertEqual((ev.attacker_action, ev.via_actions, ev.next_action), (600, [501], 600))
        self.assertEqual(sp.move_label("ATK_CTA_DASH"), "ドライブラッシュ")
        self.assertFalse(any(e.outcome == "punished" for e in evs))

    def test_cancel_without_contact_is_not_a_punish_chance(self):
        # キャンセル（ドライブラッシュなど）の後、相手が何もしなかった: 確反の見逃しには数えない
        evs = run(cancel_string([(12, 501, "SPECIAL", False)], hit=False))
        self.assertFalse(any(e.outcome in ("missed", "punished", "unverified") for e in evs), [(e.outcome, e.advantage) for e in evs])

    def test_recovery_phase_is_still_a_punish(self):
        # 技の後半が、フレーム数の続いた別の action_id に切り替わる必殺技（実データで確認）: そこに当てたのは確反
        evs = run(cancel_string([(8, 602, "SPECIAL", True)]))
        self.assertEqual([e.outcome for e in evs if e.outcome in ("punished", "pressure")], ["punished"])

    def test_shoryu_end_is_still_a_punish(self):
        # 昇龍拳は START → END が 0F目から切り替わる（実データ）。技名で「技の続き」と見分けて確反のままにする
        evs = run(cancel_string([(8, 701, "SPECIAL", False)], first=700))
        self.assertEqual([e.outcome for e in evs if e.outcome in ("punished", "pressure")], ["punished"])

    def test_phase_names(self):
        for pn, cn, phase in (("SPA_SYORYU_START", "SPA_SYORYU_END", True), ("SPA_236K_OD", "SPA_236K_OD_Guard", True),
                              ("SPA_Burning_Air", "SPA_Burning_Air_Landing", True), ("SPA_4_L_Start", "SPA_4_H_Start", True),
                              ("ATK_5MP", "ATK_5MP_HP", False), ("ATK_2LP", "ATK_2LP_B", False),
                              ("SPA_JINRAI_1", "SPA_JINRAI_H", False), ("ATK_5HP", "ATK_CTA_DASH", False),
                              ("SPA2_P", "SPA2_P_K", False)):
            self.assertEqual(sp._same_move_phase(pn, cn), phase, (pn, cn))

    def test_old_capture_without_names_keeps_old_judgement(self):
        # 技名の表が無い古い記録ではキャンセルを見分けられないので、従来どおり確反として扱う
        sim = cancel_string([(1, 601, "ATCK", False)])
        sim.p2_names = None
        self.assertEqual([e.outcome for e in run(sim) if e.outcome in ("punished", "pressure")], ["punished"])


class MoveNameTest(unittest.TestCase):
    """ゲーム内部の技名（ATK_5LP など）を公式の技名に直す。"""
    FD = {"moves": [
        {"cat": "N", "name": "立ち弱P （ジャブ）", "startup": 4},
        {"cat": "N", "name": "しゃがみ中K （くるぶしキック）", "startup": 7},
        {"cat": "T", "name": "掴み膝蹴り", "startup": 5}, {"cat": "T", "name": "地獄車", "startup": 5},
        {"cat": "S", "name": "弱 昇龍拳", "startup": 5}, {"cat": "S", "name": "中 昇龍拳", "startup": 6},
        {"cat": "S", "name": "強 昇龍拳", "startup": 7}, {"cat": "S", "name": "OD 昇龍拳", "startup": 6},
        {"cat": "S", "name": "弱 波動拳", "startup": 16}, {"cat": "S", "name": "中 波動拳", "startup": 14},
        {"cat": "S", "name": "強 波動拳", "startup": 12}, {"cat": "S", "name": "OD 波動拳", "startup": 12},
        {"cat": "A", "name": "SA2 疾風迅雷脚", "startup": 9}]}
    INTERNAL = {600: "ATK_5LP", 634: "ATK_2MK", 715: "NGS", 724: "NGA_4",
                955: "SPA_SYORYU_START", 956: "SPA_SYORYU_START", 957: "SPA_SYORYU_START",
                900: "SPA_HADO", 902: "SPA_HADO", 904: "SPA_HADO", 906: "SPA_HADO",
                980: "SPA_RYUBIKYAKU", 1210: "SAA_2_SippuJinrai", 909: "_0909"}

    def test_names(self):
        n = sp.MoveNamer(self.INTERNAL, self.FD, {957: 7, 904: 12})
        want = {600: "立ち弱P （ジャブ）", 634: "しゃがみ中K （くるぶしキック）", 715: "掴み膝蹴り", 724: "地獄車",
                957: "強 昇龍拳", 955: "弱 昇龍拳", 904: "強 波動拳", 906: "OD 波動拳", 1210: "SA2 疾風迅雷脚"}
        for aid, name in want.items():
            self.assertEqual(n.official(aid), name, aid)
        self.assertIsNone(n.official(980))
        self.assertEqual(n.label(980), "Ryubikyaku")      # 照合できない必殺技は内部名を読みやすく
        self.assertIsNone(n.label(909))
        self.assertIsNone(n.label(12345))

    def test_without_startups_specials_are_romaji(self):
        n = sp.MoveNamer(self.INTERNAL, self.FD, {})
        self.assertEqual(n.label(957), "Syoryu（強）")
        self.assertEqual(n.official(600), "立ち弱P （ジャブ）")   # 通常技は発生が無くても名前の規則で分かる

    def test_report_uses_names_from_capture(self):
        s = Sim()
        s.step(10)
        s.blocked_move(6)
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "sf6punish_test.json")
            s.save(path)
            with open(path, encoding="utf-8") as f:
                d = json.load(f)
            d["info"]["move_names"] = {"p1": {"0300": "ATK_5LP"}, "p2": {"0600": "ATK_5HP"}}
            with open(path, "w", encoding="utf-8") as f:
                json.dump(d, f)
            db = sp.LearnedDB()
            res = sp.analyze(path, CFG, framedata={}, learned=db)
        [ev] = res["sides"][0].events
        self.assertEqual(ev.attacker_move_name, "立ち強P")
        self.assertEqual(db.names["10"]["600"], "ATK_5HP")


class FrameNamingTest(unittest.TestCase):
    """記録した全体F・ゲージ消費・その技自身の発生Fで、名前だけでは決まらない技を見分ける（P2 = ケン）。"""

    def ken_sim(self):
        s = Sim(dist=1.5)
        atk = s.p[1]
        s.step(10)
        # 奮迅脚（680）から【奮迅脚】竜巻旋風脚（1003）: ゲージは使わない。1003 は自身の12F目に攻撃判定（発生13F）
        atk.update(action_id=680, action_frame=0, end_frame=30, margin_frame=30, act_st=ACT["ATCK"])
        s.step(8)
        atk.update(action_id=1003, action_frame=0, end_frame=146, margin_frame=78, act_st=ACT["SPECIAL"])
        s.step(12)
        atk["atk_x"] = atk["posX"] - 0.8
        s.step(3)
        atk.update(atk_x=None)
        s.step(70)
        atk.update(act_st=ACT["FOOTWORK"], action_id=1)
        s.step(10)
        # 中波動拳（902）を出したが、1F後に OD 波動拳（906）に変わった: ゲージを使ったのは 906
        atk.update(action_id=902, action_frame=0, end_frame=110, margin_frame=49, act_st=ACT["SPECIAL"])
        s.step(1)
        atk.update(action_id=906, action_frame=0, end_frame=106, margin_frame=40, drive=40000)
        s.step(50)
        atk.update(act_st=ACT["FOOTWORK"], action_id=1)
        s.step(10)
        return s

    def test_start_samples(self):
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "sf6punish_test.json")
            self.ken_sim().save(path)
            rep = sp.load_replay(path)
            got = {(a, t, r, st) for c, a, t, r, st in sp._start_samples(rep) if c == "10"}
            db = sp.LearnedDB(os.path.join(td, "learned.json"))
            db.add_replay(rep)
            db.save()
            again = sp.LearnedDB(os.path.join(td, "learned.json"))
        self.assertIn(("1003", 78, None, 13), got)   # 奮迅脚から出した: 「ゲージを使っていない」は記録しない
        self.assertIn(("902", 49, "", None), got)    # 何もしていない状態から出し、ゲージは使っていない
        self.assertIn(("906", 40, "OD", None), got)
        self.assertEqual(again.move_totals(10)[1003], 78)
        self.assertEqual(again.move_totals(10, "s")[1003], 13)
        self.assertEqual(again.move_resources(10), {680: "", 902: "", 906: "OD"})

    def test_names_from_frames(self):
        tatsu = {a: "SPA_TATSUMAKI_START" for a in (1000, 1001, 1002, 1003)}
        st = {1000: 4, 1001: 14, 1002: 16}
        # 名前の並びだけなら4つ目は OD（これまでの付け方）
        self.assertEqual(sp.MoveNamer(tatsu, FD["10"], st).official(1003), "OD 竜巻旋風脚")
        # 全体F 78・発生13F（OD は 9F）→ 【奮迅脚】竜巻旋風脚
        n = sp.MoveNamer(tatsu, FD["10"], st, None, {1003: 78}, {}, {1003: 13})
        self.assertEqual(n.official(1003), "【奮迅脚】 竜巻旋風脚")
        self.assertEqual(n.official(1002), "強 竜巻旋風脚")
        # 内部名に OD の印が無い昇龍拳: 発生6F（中・OD）＋ ドライブ2本 → OD 昇龍拳
        dp = {955: "SPA_SYORYU_START", 956: "SPA_SYORYU_START", 957: "SPA_SYORYU_START",
              958: "SPA_SYORYU_START_FUNJIN", 959: "SPA_SYORYU_START_FUNJIN"}
        n = sp.MoveNamer(dp, FD["10"], {955: 5, 956: 7, 957: 7, 958: 6}, None, {}, {958: "OD"}, {959: 8})
        self.assertEqual(n.official(958), "OD 昇龍拳")
        self.assertEqual(n.official(959), "【奮迅脚】 昇龍拳")
        # 全体Fが公式と合わない（ため版など）技には、その名前を付けない
        alex = sp.MoveNamer({608: "ATK_5HP_MAX"}, FD["31"], {608: 23}, None, {608: 22})
        self.assertIsNone(alex.official(608))
        self.assertTrue(alex.label(608).endswith("（ATK_5HP_MAX）"))
        # 内部名に強さが書かれていれば、ゲージ消費だけでは名前を変えない
        named = {955: "SPA_SYORYU_L", 956: "SPA_SYORYU_M", 957: "SPA_SYORYU_H"}
        self.assertEqual(sp.MoveNamer(named, FD["10"], {956: 6}).official(955), "弱 昇龍拳")
        lp = sp.MoveNamer(named, FD["10"], {956: 6}, None, {}, {955: "OD"})
        self.assertEqual(lp.official(955), "弱 昇龍拳")


class EmptyBoxTest(unittest.TestCase):
    """大きさゼロの判定（座標 0.0）を拾うと、投げのリーチが 7 などの異常値になっていた。"""

    def test_zero_box_is_ignored(self):
        s = Sim(dist=10.0)                       # P1 x=-5.0（画面端寄り）
        me = s.p[0]
        me.update(facing=1)
        s.step(10)
        me.update(act_st=ACT["ATCK"], action_id=300, action_frame=0)
        s.step(4)
        me["thr_x"] = -4.2                       # 本物の投げ判定（リーチ 0.8）
        s.step(3)
        me["thr_x"] = 0.0                        # 判定が消えた後に残る空の判定
        s.step(10)
        me.update(act_st=ACT["FOOTWORK"], action_id=1, thr_x=None)
        s.step(10)
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "sf6punish_test.json")
            s.save(path)
            [sample] = [x for x in sp._learn_samples(sp.load_replay(path)) if x[1] == "300"]
        self.assertEqual(sample[2], "throw")
        self.assertAlmostEqual(sample[4], 0.8, places=3)

    def test_old_db_is_rebuilt(self):
        with tempfile.TemporaryDirectory() as td:
            db_path = os.path.join(td, "learned.json")
            with open(db_path, "w", encoding="utf-8") as f:
                json.dump({"version": 1, "files": ["x.json"], "chars": {"10": {"717": {"n": 1, "reach": [7.09]}}}}, f)
            db = sp.LearnedDB(db_path)
            self.assertEqual((db.files, db.chars), ([], {}))   # 古い版の実測データは捨てて、記録から作り直す


class JumpTest(unittest.TestCase):
    def test_command_starts_before_the_scene(self):
        cmd = sp.build_jump_command({"round": 1, "st": 500, "replay_id": "ABC"}, {}, now=1000)
        self.assertEqual((cmd["round"], cmd["st"], cmd["replay_id"], cmd["at"]), (1, 410, "ABC", 1000))
        self.assertEqual(sp.build_jump_command({"round": 0, "st": 30}, {"jump_lead_frames": 60})["st"], 0)

    def test_bad_command_is_rejected(self):
        for body in ({"round": "1", "st": 5}, {"round": 0}, {"round": -1, "st": 5}, {"round": True, "st": 5}):
            with self.assertRaises(ValueError):
                sp.build_jump_command(body, {})

    def test_row_has_jump_button(self):
        s = Sim()
        s.step(10)
        s.blocked_move(6)
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "sf6punish_test.json")
            s.save(path)
            html = sp.render_html(sp.analyze(path, CFG, framedata={}))
        self.assertIn("class=jump", html)
        self.assertIn("data-r=0", html)
        self.assertIn("/api/jump", html)

    def test_status_and_file_filter(self):
        with tempfile.TemporaryDirectory() as td:
            cmd = sp.build_jump_command({"round": 0, "st": 200}, {})
            sp.write_jump_command(td, cmd)
            with open(os.path.join(td, sp.JUMP_FILE), encoding="utf-8") as f:
                self.assertEqual(json.load(f)["id"], cmd["id"])
            self.assertEqual(sp.read_jump_status(td, cmd["id"])["state"], "pending")
            with open(os.path.join(td, sp.JUMP_STATUS_FILE), "w", encoding="utf-8") as f:
                json.dump({"id": cmd["id"], "state": "done", "message": "ok"}, f)
            self.assertEqual(sp.read_jump_status(td, cmd["id"])["state"], "done")
            for name in ("sf6punish_20261212_150717_noid.json", "sf6punish_probe_calls.json", "sf6punish_seek_status.json"):
                open(os.path.join(td, name), "w").close()
            self.assertEqual([os.path.basename(p) for p in sp.capture_files(td)], ["sf6punish_20261212_150717_noid.json"])

    def test_server_round_trip(self):
        import urllib.request
        with tempfile.TemporaryDirectory() as td:
            srv = sp.start_server(os.path.join(td, "reports"), td, {}, 0)
            try:
                base = f"http://127.0.0.1:{srv.server_address[1]}"
                req = urllib.request.Request(base + "/api/jump", data=json.dumps({"round": 2, "st": 1000}).encode(),
                                             headers={"Content-Type": "application/json"}, method="POST")
                res = json.load(urllib.request.urlopen(req))
                self.assertTrue(res["ok"])
                with open(os.path.join(td, sp.JUMP_FILE), encoding="utf-8") as f:
                    self.assertEqual(json.load(f)["st"], 910)
                st = json.load(urllib.request.urlopen(base + "/api/jump_status?id=" + res["id"]))
                self.assertEqual(st["state"], "pending")
                bad = urllib.request.Request(base + "/api/jump", data=b"round=1", method="POST",
                                             headers={"Content-Type": "application/x-www-form-urlencoded"})
                with self.assertRaises(urllib.error.HTTPError):
                    urllib.request.urlopen(bad)
            finally:
                srv.shutdown()
                srv.server_close()



class NameTableValidityTest(unittest.TestCase):
    """読み取りに失敗した技名の表（全部 BAS_STD_Loop）は使わない。"""

    def test_dominated_table_rejected(self):
        bad = {str(600 + i): "BAS_STD_Loop" for i in range(300)}
        self.assertFalse(sp.valid_name_table(bad))
        good = {str(600 + i): f"ATK_{i}" for i in range(300)}
        good["0999"] = "BAS_STD_Loop"
        self.assertTrue(sp.valid_name_table(good))
        self.assertTrue(sp.valid_name_table({"600": "ATK_5LP"}))
        self.assertFalse(sp.valid_name_table({}))

    def test_bad_stored_names_dropped_on_load(self):
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "learned.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump({"version": sp.LEARNED_DB_VERSION, "files": [], "chars": {},
                           "names": {"10": {str(600 + i): "BAS_STD_Loop" for i in range(50)},
                                     "1": {"600": "ATK_5LP", "634": "ATK_2MK"}}}, f)
            db = sp.LearnedDB(path)
            self.assertNotIn("10", db.names)
            self.assertIn("1", db.names)


class ShotAndFreezeTest(unittest.TestCase):
    """飛び道具のリーチと、SA の暗転をまたぐ発生の実測。"""

    def learn(self, s):
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "sf6punish_a.json")
            s.save(path)
            db = sp.LearnedDB()
            db.add_replay(sp.load_replay(path))
            return db.moves(1)

    def test_projectile_reach_is_learned(self):
        s = Sim(dist=3.0)
        me = s.p[0]
        me.update(facing=1)
        s.step(10)
        x0 = me["posX"]
        me.update(act_st=ACT["ATCK"], action_id=900, action_frame=0)
        s.step(11)
        for f in range(30):                      # 発生12F。出た後は1Fに0.3ずつ進む
            me["shot_x"] = x0 + 1.0 + 0.3 * f
            if f == 15:
                me.update(act_st=ACT["FOOTWORK"], action_id=1)  # 本人は先に動けるようになる
            s.step(1)
        me["shot_x"] = None
        s.step(10)
        mv = self.learn(s)["900"]
        self.assertEqual(mv["startup"], 12)
        self.assertAlmostEqual(mv["profile"][0], 1.0, places=3)
        self.assertAlmostEqual(mv["profile"][2], 1.6, places=3)
        self.assertGreater(mv["reach"], 8.0)     # 打撃の上限 8.0 を超えても飛び道具なら捨てない

    def test_old_projectile_is_not_counted(self):
        s = Sim(dist=3.0)
        me = s.p[0]
        me.update(facing=1, shot_x=me["posX"] + 2.0)  # 前に撃った弾がまだ飛んでいる
        s.step(10)
        me.update(act_st=ACT["ATCK"], action_id=600, action_frame=0)
        s.step(3)
        me["atk_x"] = me["posX"] + 0.9
        s.step(3)
        me.update(atk_x=None, act_st=ACT["FOOTWORK"], action_id=1)
        s.step(10)
        mv = self.learn(s)["600"]
        self.assertEqual(mv["startup"], 4)
        self.assertAlmostEqual(mv["reach"], 0.9, places=3)

    def test_startup_ignores_super_freeze(self):
        s = Sim(dist=2.0)
        me, opp = s.p
        me.update(facing=1)
        for f in range(10):
            opp["action_frame"] = f              # 相手は普段は動いている
            s.step(1)
        me.update(act_st=ACT["SUPER"], action_id=1210, action_frame=0)
        for f in range(65):                      # 暗転60F: 自分の技のフレームは進むが、相手は完全に止まる
            me["action_frame"] = f
            if f < 3 or f >= 63:
                opp["action_frame"] += 1
            s.step(1)
        me.update(action_frame=65, atk_x=me["posX"] + 1.2)   # 66F目に判定 − 暗転60F = 発生6F
        s.step(3)
        me.update(atk_x=None, act_st=ACT["FOOTWORK"], action_id=1)
        s.step(10)
        self.assertEqual(self.learn(s)["1210"]["startup"], 6)


class ProjectileBlockTest(unittest.TestCase):
    """飛び道具・設置技をガードしたときの有利不利（P2 が撃ち、P1 がガード）。"""

    def throw(self, s, action_id=904, margin=49, end=111):
        atk = s.p[1]
        atk.update(action_id=action_id, action_frame=0, end_frame=end, margin_frame=margin, act_st=ACT["SPECIAL"])
        s.step(11)                                    # 11F目に弾が出る

    def fly_and_block(self, s, frames_to_block, bs=19, hs=8, on_frame=None):
        """弾が飛んで、frames_to_block F後に P1 がガードする（毎フレーム on_frame(i) を呼ぶ）。"""
        atk, d = s.p[1], s.p[0]
        for i in range(frames_to_block):
            atk["shot_x"] = atk["posX"] - 0.3 - 0.08 * i
            if on_frame:
                on_frame(i)
            s.step(1)
        d.update(blockstun=bs, hitstop=hs, act_st=ACT["DEF"], action_id=50)
        s.step(1)
        atk["shot_x"] = None

    def test_rethrown_projectile_is_not_counted_as_recovery(self):
        # 波動拳の連射: 1発目をガードさせている間に出し終えて2発目を撃った。2発目の硬直を1発目の隙と数えない
        s = Sim(dist=1.5)
        s.step(10)
        self.throw(s)
        self.fly_and_block(s, 18)                     # 29F目にガード
        atk = s.p[1]
        for _ in range(26):                           # ガード硬直中に 49F目まで進んで…
            if atk["action_frame"] >= 49:
                atk["action_frame"] = -1              # 2発目（同じ action_id のまま先頭へ）
            s.step(1)
        s.step(60)
        atk.update(act_st=ACT["FOOTWORK"], action_id=1)
        s.step(20)
        ev = [e for e in run(s) if e.stage_timer == 40][0]
        self.assertLess(ev.advantage, 0)              # 撃った側が有利
        self.assertNotEqual(ev.outcome, "missed")

    def test_projectile_from_an_earlier_action_is_not_judged(self):
        # 撃ったあと別の技（硬直の長い技）を出している最中に、前の弾（跳ね返った扇・設置技）が当たった
        s = Sim(dist=1.5)
        s.step(10)
        self.throw(s, action_id=900, margin=30, end=40)
        atk = s.p[1]

        def recover_then_attack(i):
            if i == 5:
                atk.update(act_st=ACT["FOOTWORK"], action_id=1)
            if i == 10:
                atk.update(act_st=ACT["ATCK"], action_id=650, action_frame=0, end_frame=70, margin_frame=60)
        self.fly_and_block(s, 20, on_frame=recover_then_attack)
        s.step(80)
        atk.update(act_st=ACT["FOOTWORK"], action_id=1)
        s.step(20)
        [ev] = run(s)
        self.assertEqual(ev.outcome, "not_punishable")
        self.assertIn("飛び道具・設置技", ev.note)

    def test_close_projectile_is_still_punishable(self):
        # 近距離の弾をガード: 撃った技の硬直が P1 のガード硬直より長ければ、これまでどおり確反
        s = Sim(dist=1.5)
        s.step(10)
        self.throw(s, action_id=904, margin=60, end=60)
        self.fly_and_block(s, 2, bs=15, hs=8)         # 13F目にガード → 37F目に P1 が動ける
        s.step(40)                                    # P2 は 60F目まで硬直
        s.p[1].update(act_st=ACT["FOOTWORK"], action_id=1)
        s.step(20)
        [ev] = run(s)
        self.assertGreater(ev.advantage, 0)
        self.assertEqual(ev.outcome, "missed")


class KeepGameFocusTest(unittest.TestCase):
    """対戦しながら記録した試合（Live 版のオンライン対戦・オフライン対戦）は、ブラウザを前に出さずに開いているページへ知らせる。"""

    def test_which_captures_open_the_browser(self):
        self.assertFalse(sp.opens_browser_after({"source": "online"}, {}))
        self.assertFalse(sp.opens_browser_after({"source": "offline"}, {}))
        self.assertTrue(sp.opens_browser_after({"source": "replay"}, {}))
        self.assertTrue(sp.opens_browser_after({}, {}))
        self.assertTrue(sp.opens_browser_after({"source": "online"}, {"open_browser_after_match": True}))

    def watch_once(self, source):
        """監視ループを2周だけ回して、ブラウザで開いた URL を返す。"""
        import argparse
        from unittest import mock
        with tempfile.TemporaryDirectory() as td:
            s = Sim()
            s.step(10)
            s.blocked_move(6)
            path = os.path.join(td, "sf6punish_20261214_120000_live.json")
            s.save(path)
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            data["info"]["source"] = source
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f)
            args = argparse.Namespace(all=True, no_open=False, out=os.path.join(td, "reports"))
            opened, sleeps = [], []

            def fake_sleep(_):
                sleeps.append(1)
                if len(sleeps) >= 2:
                    raise KeyboardInterrupt
            before = sp._LATEST["seq"]
            import contextlib
            import io
            with mock.patch.object(sp.webbrowser, "open", opened.append), mock.patch.object(sp.time, "sleep", fake_sleep), \
                    contextlib.redirect_stdout(io.StringIO()):  # 英語版 Windows の CI では日本語を出力できないので捨てる
                with self.assertRaises(KeyboardInterrupt):
                    sp._watch_loop(args, CFG, td, sp.LearnedDB(os.path.join(td, "learned.json")), None,
                                   threading.Lock(), "http://127.0.0.1:1")
            self.assertEqual(sp._LATEST["seq"], before + 1)
            self.assertEqual(sp._LATEST["report"], "sf6punish_20261214_120000_live.html")
            return opened

    def test_live_match_does_not_bring_the_browser_forward(self):
        # 起動時に一覧を開くだけで、試合後は開かない（開いているページが自分で切り替わる）
        self.assertEqual(self.watch_once("online"), ["http://127.0.0.1:1/"])

    def test_replay_still_opens_the_report(self):
        self.assertEqual(self.watch_once("replay"),
                         ["http://127.0.0.1:1/", "http://127.0.0.1:1/reports/sf6punish_20261214_120000_live.html"])

    def test_pages_poll_for_new_reports(self):
        with tempfile.TemporaryDirectory() as td:
            srv = sp.start_server(os.path.join(td, "reports"), td, {}, 0)
            try:
                base = f"http://127.0.0.1:{srv.server_address[1]}"
                sp.note_new_report("sf6punish_x.html")
                st = json.load(urllib.request.urlopen(base + "/api/latest"))
                self.assertEqual((st["seq"], st["report"]), (sp._LATEST["seq"], "sf6punish_x.html"))
                self.assertTrue(st["boot"])
                index = urllib.request.urlopen(base + "/").read().decode("utf-8")
                self.assertIn("/api/latest", index)
                self.assertIn("ON_INDEX = true", index)
            finally:
                srv.shutdown()
        s = Sim()
        s.step(10)
        s.blocked_move(6)
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "sf6punish_test.json")
            s.save(path)
            page = sp.render_html(sp.analyze(path, CFG, framedata={}))
        self.assertIn("ON_INDEX = false", page)


class SuperAndStrengthNameTest(unittest.TestCase):
    FD = {"moves": [
        {"cat": "S", "name": "弱 迅雷脚", "startup": 12}, {"cat": "S", "name": "中 迅雷脚", "startup": 16},
        {"cat": "S", "name": "強 迅雷脚", "startup": 25}, {"cat": "S", "name": "OD 迅雷脚", "startup": 13},
        {"cat": "A", "name": "SA1 龍尾脚", "startup": 7}, {"cat": "A", "name": "SA2 疾風迅雷脚", "startup": 6},
        {"cat": "A", "name": "SA3 神龍裂破", "startup": 7}, {"cat": "A", "name": "CA 神龍裂破", "startup": 7}]}
    INTERNAL = {920: "SPA_JINRAI_1", 921: "SPA_JINRAI_1", 922: "SPA_JINRAI_1", 928: "SPA_JINRAI_1",
                929: "SPA_JINRAI_1", 1200: "SAA_RYUBI_START", 1201: "SAA_RYUBI_HIT", 1210: "SAA_2_SippuJinrai",
                1215: "SAA_SHINRYUREPPA_START", 1222: "CAA_SHINRYUREPPA"}

    def test_names(self):
        n = sp.MoveNamer(self.INTERNAL, self.FD, {920: 12, 921: 16, 922: 25, 928: 13})
        self.assertEqual(n.official(920), "弱 迅雷脚")
        self.assertEqual(n.official(921), "中 迅雷脚")
        self.assertEqual(n.official(922), "強 迅雷脚")
        self.assertEqual(n.official(928), "OD 迅雷脚")
        self.assertIsNone(n.official(929))       # 発生が分からないものは決めない
        self.assertEqual(n.official(1200), "SA1 龍尾脚")
        self.assertEqual(n.official(1201), "SA1 龍尾脚")
        self.assertEqual(n.official(1210), "SA2 疾風迅雷脚")
        self.assertEqual(n.official(1215), "SA3 神龍裂破")
        self.assertEqual(n.official(1222), "CA 神龍裂破")


class ExcludeTest(unittest.TestCase):
    """レポート画面で「反撃に使わない」にした技は、候補にも判定にも使わない。"""

    def analyze(self, excluded):
        s = Sim()
        s.step(10)
        s.blocked_move(6)
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "sf6punish_test.json")
            s.save(path)
            res = sp.analyze(path, CFG, framedata={}, excluded=excluded)
            return res, sp.render_html(res)

    def test_excluded_move_is_not_used(self):
        res, page = self.analyze({"1": {"6F"}})
        [ev] = res["sides"][0].events
        self.assertEqual(ev.outcome, "missed")
        self.assertTrue(ev.best_option.startswith("4F"), ev.best_option)
        self.assertIn("data-name='6F'", page)
        self.assertNotIn("data-name='6F' checked", page)       # 表には残るがチェックが外れている
        self.assertIn("data-name='4F' checked", page)
        self.assertIn("除外 1技", page)

    def test_all_excluded(self):
        res, _ = self.analyze({"1": {"4F", "6F"}})
        [ev] = res["sides"][0].events
        self.assertNotEqual(ev.outcome, "missed")

    def test_other_char_unaffected(self):
        res, _ = self.analyze({"10": {"4F", "6F"}})
        self.assertEqual(res["sides"][0].events[0].outcome, "missed")

    def test_learned_option_filter(self):
        a = sp.PunishOption("A／B のどれか", 6, 1.5, learned=True, official_names=("A", "B"))
        b = sp.PunishOption("C", 6, 1.5, learned=True, official_names=("C",))
        opts, learned = sp.apply_excluded([sp.PunishOption("A", 6, 2.0)], [a, b], {"A", "C"})
        self.assertEqual(opts, [])
        self.assertEqual([lo.official_names for lo in learned], [("B",)])

    def test_save_and_toggle(self):
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "ex.json")
            sp.set_excluded(path, 10, "OD 波動拳", True)
            sp.set_excluded(path, 10, "強 波動拳", True)
            sp.set_excluded(path, 10, "強 波動拳", False)
            self.assertEqual(sp.load_excluded(path), {"10": {"OD 波動拳"}})
            self.assertEqual(sp.load_excluded(os.path.join(td, "none.json")), {})

    def test_report_has_back_link(self):
        _, page = self.analyze({})
        self.assertIn("href='/'", page)

    def test_server_exclude_and_reanalyze(self):
        import urllib.error
        import urllib.request
        with tempfile.TemporaryDirectory() as td:
            capture = os.path.join(td, "sf6punish_20261212_120000_ABC.json")
            with open(capture, "w") as f:
                f.write("{}")
            calls = []
            cfg = {"excluded_moves_file": os.path.join(td, "ex.json")}
            srv = sp.start_server(os.path.join(td, "reports"), td, cfg, 0, reanalyze=calls.append)
            try:
                base = f"http://127.0.0.1:{srv.server_address[1]}"

                def post(body, ctype="application/json"):
                    req = urllib.request.Request(base + "/api/exclude", data=json.dumps(body).encode(), method="POST",
                                                 headers={"Content-Type": ctype})
                    return json.load(urllib.request.urlopen(req))

                res = post({"char": "10", "name": "OD 波動拳", "exclude": True,
                            "report": "sf6punish_20261212_120000_ABC.html"})
                self.assertTrue(res["ok"] and res["reanalyzed"])
                self.assertEqual(calls, [capture])
                self.assertEqual(sp.load_excluded(cfg["excluded_moves_file"]), {"10": {"OD 波動拳"}})
                res = post({"char": "10", "name": "OD 波動拳", "exclude": False, "report": "../../etc/passwd"})
                self.assertTrue(res["ok"])
                self.assertFalse(res["reanalyzed"])                # 記録ファイルが無い／名前が不正なら解析しない
                self.assertEqual(sp.load_excluded(cfg["excluded_moves_file"]), {})
                for body, ctype in (({"char": "x", "name": "a"}, "application/json"),
                                    ({"char": "10", "name": "a"}, "text/plain")):
                    with self.assertRaises(urllib.error.HTTPError):
                        post(body, ctype)
            finally:
                srv.shutdown()


def link_string(gap, plus=2, press=False, hit=False, delay=None):
    """P2 の小P（ガードさせて plus F 有利）の後、P2 が一度動ける状態に戻ってから次の技を出し直す。
    P1 のガード硬直が明けてから gap F 後に次の技が当たる。delay = P2 が動けるようになってから次の技を出すまでのF数
    （既定は plus = P1 が動けるようになった瞬間に出す）。"""
    delay = plus if delay is None else delay
    s = Sim()
    atk, d = s.p[1], s.p[0]
    s.step(10)
    atk.update(action_id=600, action_frame=0, end_frame=20, act_st=ACT["ATCK"])
    s.step(5)
    d.update(blockstun=15, hitstop=10, act_st=ACT["DEF"], action_id=50)
    atk["hitstop"] = 10
    s.step(25 - plus)
    atk.update(act_st=ACT["FOOTWORK"], action_id=1)   # P2 は P1 より plus F 早く動ける
    s.step(delay)
    atk.update(action_id=634, action_frame=0, end_frame=30, act_st=ACT["ATCK"])  # 中足を出し直す
    s.step(plus - delay)                               # 次のフレームで P1 のガード硬直が明ける
    if press:
        d.update(act_st=ACT["ATCK"], action_id=300, action_frame=0)
    s.step(gap)
    if hit:
        d.update(hitstun=20, hitstop=8, act_st=ACT["DAMAGE"], action_id=60)
    else:
        d.update(blockstun=12, hitstop=8, act_st=ACT["DEF"], action_id=50)
    s.step(25)
    atk.update(act_st=ACT["FOOTWORK"], action_id=1)
    d.update(act_st=ACT["FOOTWORK"], action_id=1)
    s.step(20)
    return s


class LinkGapTest(unittest.TestCase):
    """キャンセルではなく、技を出し直す連携（小P刻み→中足など）の隙間。"""

    def test_interruptible(self):
        ev = run(link_string(6, delay=1))[0]                # 1F 遅れたが、最速で出し直しても隙間 5F
        self.assertEqual(ev.outcome, "not_punishable")     # 小P自体は相手有利
        self.assertTrue(ev.gap_link)
        self.assertEqual((ev.gap_frames, ev.gap_delay, ev.gap_outcome), (6, 1, "interruptible"))
        self.assertTrue(ev.best_option.startswith("4F"), ev.best_option)
        self.assertEqual(ev.next_action, 634)

    def test_delayed_repress_is_a_read(self):
        # 相手 +2F で、2F 遅らせて出したから隙間 5F になった（最速なら 3F で 4F の技は間に合わない）
        ev = run(link_string(5, delay=2))[0]
        self.assertEqual((ev.gap_frames, ev.gap_delay, ev.gap_outcome), (5, 2, "delayed"))
        self.assertIn("2F 遅らせた", ev.note)
        res, page = analyze_sim(link_string(5, delay=2))
        sr = res["sides"][0]
        self.assertIn("遅らせ（読み合い）", page)
        self.assertEqual([it for it in sp.timeline_items(sr, res) if it["c"] == "gap"], [])   # タイムライン・練習リストには出さない
        self.assertEqual([t for t in sp.side_summary(res["replay"], sr, 1)["train"] if t["type"] == "interrupt"], [])

    def test_chain_shows_blocked_move(self):
        # 動けるようにならないまま次の技へつないだ連携: 「相手の技」はガードした技（つないだ先の技ではない）
        s = Sim()
        atk, d = s.p[1], s.p[0]
        s.step(10)
        atk.update(action_id=635, action_frame=0, end_frame=40, act_st=ACT["ATCK"])
        s.step(5)
        d.update(blockstun=10, hitstop=8, act_st=ACT["DEF"], action_id=50)
        atk["hitstop"] = 8
        s.step(16)
        atk.update(action_id=623, action_frame=0)          # P1 がまだ固まっている間につなぐ
        s.step(4)
        d.update(blockstun=10, hitstop=8, act_st=ACT["DEF"], action_id=50)
        s.step(25)
        atk.update(act_st=ACT["FOOTWORK"], action_id=1)
        d.update(act_st=ACT["FOOTWORK"], action_id=1)
        s.step(20)
        ev = run(s)[0]
        self.assertEqual(ev.outcome, "pressure")
        self.assertEqual((ev.attacker_action, ev.next_action), (635, 623))

    def test_repress_during_blockstun_keeps_blocked_move(self):
        # P2 の技（必殺技）が P1 のガード硬直より先に終わり、P1 がまだ固まっている間に小Pを出した。
        # 表の「相手の技」は、ガードさせた技にする（出し直した小Pではない）
        s = Sim()
        atk, d = s.p[1], s.p[0]
        s.step(10)
        atk.update(action_id=902, action_frame=0, end_frame=20, margin_frame=20, act_st=ACT["SPECIAL"])
        s.step(5)
        d.update(blockstun=15, hitstop=10, act_st=ACT["DEF"], action_id=50)
        s.step(15)                                         # 902 を最後（19F目）まで出し終えた（P1 はあと 10F 固まっている）
        atk.update(action_id=626, action_frame=0, end_frame=16, margin_frame=16, act_st=ACT["ATCK"])
        s.step(10 + 3)                                     # P1 が動けるようになって 3F 後に当たる
        d.update(blockstun=12, hitstop=8, act_st=ACT["DEF"], action_id=50)
        s.step(25)
        atk.update(act_st=ACT["FOOTWORK"], action_id=1)
        d.update(act_st=ACT["FOOTWORK"], action_id=1)
        s.step(20)
        ev = run(s)[0]
        self.assertTrue(ev.gap_link)
        self.assertEqual((ev.attacker_action, ev.next_action), (902, 626))
        self.assertLess(ev.advantage, 0)

    def test_frame_trap(self):
        ev = run(link_string(3))[0]
        self.assertEqual((ev.gap_frames, ev.gap_outcome), (3, "trap"))

    def test_crushed(self):
        ev = run(link_string(5, press=True, hit=True))[0]
        self.assertEqual(ev.gap_outcome, "crushed")

    def test_over_cap_is_ignored(self):
        ev = run(link_string(11))[0]
        self.assertIsNone(ev.gap_frames)
        self.assertFalse(ev.gap_link)

    def test_cap_is_configurable(self):
        ev = run(link_string(7), cfg=dict(CFG, link_gap_max_frames=6))[0]
        self.assertIsNone(ev.gap_frames)
        ev = run(link_string(7), cfg=dict(CFG, link_gap_max_frames=8))[0]
        self.assertEqual((ev.gap_frames, ev.gap_outcome), (7, "interruptible"))
        self.assertEqual(ev.option_count, 2)                # 4F と 6F の両方が間に合う

    def test_shown_in_report(self):
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "sf6punish_test.json")
            link_string(5).save(path)
            page = sp.render_html(sp.analyze(path, CFG, framedata={}))
        self.assertIn("（出し直し）", page)


def turn_string(adv, press=None, contact=None, result="hit", opp_hit=None, opp_block=None, dist=1.5, press_state="ATCK",
                atk_press=None, atk_press_state="ATCK"):
    """P2 の技を P1 がガードし、P1 から見て adv F 有利で P2 の連携が終わる。オフセットは P1 のガード硬直が明けたフレームから数える。
    press = P1 が技を出すフレーム、contact = その技が当たる（result: hit / guarded）フレーム、
    opp_hit / opp_block = P2 が出し直した技を P1 が被弾 / ガードするフレーム。"""
    s = Sim(dist)
    atk, d = s.p[1], s.p[0]
    s.step(10)
    atk.update(action_id=600, action_frame=0, end_frame=60, act_st=ACT["ATCK"])
    s.step(5)
    d.update(blockstun=15, hitstop=10, act_st=ACT["DEF"], action_id=50)
    atk["hitstop"] = 10
    if adv <= 0:                                 # P2 が P1 より先（または同時）に動けるようになる
        s.step(25 + adv)
        atk.update(act_st=ACT["FOOTWORK"], action_id=1)
        s.step(-adv)
    else:
        s.step(25)                               # 次のフレーム（オフセット 0）で P1 のガード硬直が明ける
    opp_at = opp_hit if opp_hit is not None else opp_block
    for o in range(40):
        if o == adv and adv > 0:
            atk.update(act_st=ACT["FOOTWORK"], action_id=1)
        if opp_at is not None and o == opp_at - 3:
            atk.update(action_id=634, action_frame=0, end_frame=30, act_st=ACT["ATCK"])   # P2 が技を出し直す
        if o == atk_press:
            atk.update(action_id=635, action_frame=0, end_frame=30, act_st=ACT[atk_press_state])  # P2 が技を出す（当たらない）
        if o == press:
            d.update(act_st=ACT[press_state], action_id=300, action_frame=0)
        if o == contact:
            if result == "hit":
                atk.update(hitstun=20, hitstop=8, act_st=ACT["DAMAGE"], action_id=60, hp=9000)
                d.update(combo_count=1, combo_damage=1000)
            else:
                atk.update(blockstun=12, hitstop=8, act_st=ACT["DEF"], action_id=50)
        if o == opp_hit:
            d.update(hitstun=20, hitstop=8, act_st=ACT["DAMAGE"], action_id=60)
        if o == opp_block:
            d.update(blockstun=12, hitstop=8, act_st=ACT["DEF"], action_id=50)
        s.step(1)
    for pl in s.p:
        pl.update(act_st=ACT["FOOTWORK"], action_id=1, combo_count=0, hitstun=0, blockstun=0)
    s.step(20)
    return s


class TurnTest(unittest.TestCase):
    """打ち返し: 相手の連携が不利で終わった（確反は無い）とき、相手の最速技より先に当たる技を出せたか。
    CFG の技は 4F（リーチ1.7）と 6F（2.3）。相手の最速技は既定の 4F なので、有利 3F なら発生 6F 以下が先に当たる。"""

    def first(self, sim, cfg=CFG):
        return run(sim, cfg=cfg)[0]

    def test_could_take_turn(self):
        ev = self.first(turn_string(3))
        self.assertEqual((ev.outcome, ev.advantage), ("not_punishable", 3))
        self.assertEqual((ev.turn_outcome, ev.turn_window, ev.turn_option_count), ("missed", 6, 2))
        self.assertTrue(ev.turn_best.startswith("4F"), ev.turn_best)
        self.assertIsNone(ev.gap_outcome)

    def test_taken_hit(self):
        # 相手が動けるようになったフレームの次（オフセット 4）までに当たったものは、既存の判定どおり確反成功として扱う
        ev = self.first(turn_string(3, press=0, contact=5))
        self.assertEqual((ev.turn_outcome, ev.turn_result, ev.turn_press_delay, ev.turn_contact), ("taken", "hit", 0, 5))
        self.assertNotIn("負けていた", ev.turn_note)

    def test_taken_guarded(self):
        ev = self.first(turn_string(3, press=1, contact=5, result="guarded"))
        self.assertEqual((ev.turn_outcome, ev.turn_result), ("taken", "guarded"))

    def test_taken_but_too_slow(self):
        # 当たるまで 8F（発生9F相当）: 相手が何もしなかったので当たったが、最速技を出されていたら負け
        ev = self.first(turn_string(3, press=0, contact=8))
        self.assertEqual(ev.turn_outcome, "taken")
        self.assertIn("負けていた", ev.turn_note)

    def test_lost_pressed_late(self):
        ev = self.first(turn_string(3, press=4, opp_hit=7))
        self.assertEqual((ev.turn_outcome, ev.turn_result), ("lost", "got_hit"))
        self.assertIn("遅れた", ev.turn_note)
        self.assertEqual(ev.turn_opp_action, 634)

    def test_lost_with_slow_move(self):
        ev = self.first(turn_string(3, press=0, opp_hit=7))
        self.assertEqual(ev.turn_outcome, "lost")
        self.assertIn("間に合わない", ev.turn_note)

    def test_whiff(self):
        ev = self.first(turn_string(3, press=0))
        self.assertEqual(ev.turn_outcome, "whiff")

    def test_too_far(self):
        ev = self.first(turn_string(3, dist=3.5))
        self.assertEqual(ev.turn_outcome, "none")
        self.assertIn("届かない", ev.turn_note)

    def test_punishable_is_not_turn(self):
        s = Sim()
        s.step(10)
        s.blocked_move(6)
        [ev] = run(s)
        self.assertEqual((ev.outcome, ev.turn_outcome), ("missed", None))

    def test_minus_is_not_turn(self):
        ev = run(link_string(6, delay=1))[0]           # 相手 +2F → 相手の番（割り込みで判定）
        self.assertIsNone(ev.turn_outcome)
        self.assertEqual(ev.gap_outcome, "interruptible")

    def test_repress_while_minus_goes_to_turn(self):
        # 自分が有利なのに相手が技を出し直した（隙間 7F）: 割り込みではなく打ち返しの表に出す
        ev = self.first(turn_string(3, opp_block=7))
        self.assertTrue(ev.gap_link)
        self.assertIsNone(ev.gap_outcome)
        self.assertEqual((ev.turn_outcome, ev.turn_result), ("missed", "blocked"))
        self.assertIn("ガード", ev.turn_note)

    def test_opponent_fastest_startup(self):
        luke = next(cid for cid, c in FD.items() if c["en"] == "Luke")
        self.assertEqual(sp.opponent_fastest_startup({}, FD, luke), 4)   # DDT（1F の派生）は数えない
        self.assertEqual(sp.opponent_fastest_startup({"turn_opponent_startup": 5}, FD, luke), 5)
        self.assertEqual(sp.opponent_fastest_startup({}, {}, None), 4)
        ev = self.first(turn_string(3), cfg=dict(CFG, turn_opponent_startup=2))   # 3 + 2 - 1 = 4F まで
        self.assertEqual((ev.turn_window, ev.turn_option_count), (4, 1))

    def test_report(self):
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "sf6punish_test.json")
            turn_string(3).save(path)
            res = sp.analyze(path, CFG, framedata={})
            page = sp.render_html(res)
            self.assertIn("打ち返し（相手の連携が不利で終わったあと）", page)
            self.assertIn("<tr class=t_missed>", page)
            self.assertIn("打ち返せた 1", sp.summary_line(res))
            hidden = sp.render_html(sp.analyze(path, dict(CFG, turn_min_advantage=4), framedata={}))
        self.assertIn("打ち返せたのに打ち返さなかった場面", hidden)       # 有利 3F は表に出さない
        self.assertIn("打ち返しの場面すべて（1件", hidden)                 # 一覧には残る

    def test_english_report(self):
        sp.set_language({"language": "en"})
        try:
            with tempfile.TemporaryDirectory() as td:
                path = os.path.join(td, "sf6punish_test.json")
                turn_string(3, press=0, opp_hit=7).save(path)
                page = sp.render_html(sp.analyze(path, CFG, framedata={}))
        finally:
            sp.LANG = "ja"
        self.assertIn("Taking your turn", page)
        self.assertIn("Lost the exchange", page)
        self.assertNotRegex(page.split("<p class=meta>Frames =")[0].split("<h3>Taking")[1], "[ぁ-んァ-ン]")


class AttackReviewTest(unittest.TestCase):
    """攻めの反省: 自分（P2 = "opp"）の技を P1 にガードさせたあと、自分が被弾した場面。"""
    CFG_ME_ATTACKER = {**CFG, "my_names": ["opp"]}

    def run_attack(self, sim):
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "sf6punish_test.json")
            sim.save(path)
            res = sp.analyze(path, self.CFG_ME_ATTACKER, framedata={})
            page = sp.render_html(res)
        [side] = res["sides"]
        self.assertEqual(side.side, 1)
        return side.attack_events, page, res

    def test_punished(self):
        s = Sim()
        s.step(10)
        s.blocked_move(6, defender_action="punish")
        [ev], page, res = self.run_attack(s)
        self.assertEqual((ev.atk_outcome, ev.atk_damage, ev.atk_counter), ("punished", 1200, True))
        self.assertEqual(ev.punisher_action, 300)
        self.assertIn("確反を取られた", page)
        self.assertIn("攻めで被弾 1（1200ダメージ）", sp.summary_line(res))
        self.assertIn((ev.round, sp.attack_st(ev)), sp.video_focus_keys(res))

    def test_missed_punish_is_not_listed(self):
        s = Sim()
        s.step(10)
        s.blocked_move(6)                       # 相手は確反を見逃した（被弾していない）
        evs, page, _ = self.run_attack(s)
        self.assertEqual(evs, [])
        self.assertIn("攻めのあとに被弾した場面はありませんでした", page)

    def test_pressed_while_minus(self):
        # 自分 -3F で、動けるようになってすぐ技を出し、相手の技（3F後に出して5F目に当たる）に負けた
        evs, page, _ = self.run_attack(turn_string(3, press=0, contact=5, atk_press=3))
        [ev] = evs
        self.assertEqual((ev.atk_outcome, ev.atk_press_delay, ev.advantage, ev.atk_damage), ("minus_press", 0, 3, 1000))
        self.assertEqual((ev.atk_press_action, ev.turn_press_action), (635, 300))
        self.assertIn("不利で技を振った", page)
        self.assertIn("自分 -3F", page)

    def test_minus_but_did_not_press(self):
        evs, _, _ = self.run_attack(turn_string(3, press=0, contact=5))   # 自分は何もせず被弾 → 技を振っていない
        self.assertEqual(evs, [])

    def test_minus_press_too_late(self):
        evs, _, _ = self.run_attack(turn_string(3, press=8, contact=12, atk_press=10))  # 動けてから 7F 後（既定は 6F まで）
        self.assertEqual(evs, [])

    def test_super_is_not_counted(self):
        evs, _, _ = self.run_attack(turn_string(3, press=0, contact=5, atk_press=3, atk_press_state="SUPER"))
        self.assertEqual(evs, [])

    def test_slow_followup_while_plus(self):
        # 自分 +2F（相手 -2F）なのに、出し直した技（動けてから 3F 後）が相手の技に負けた
        [ev], page, _ = self.run_attack(turn_string(-2, press=0, contact=3, atk_press=1))
        self.assertEqual((ev.atk_outcome, ev.atk_press_delay, ev.advantage), ("slow_followup", 3, -2))
        self.assertIn("出し直しが間に合わなかった", page)
        self.assertIn("自分 +2F", page)

    def test_trade_is_noted(self):
        [ev], page, _ = self.run_attack(turn_string(3, press=0, contact=5, atk_press=3, opp_hit=5))
        self.assertEqual((ev.atk_outcome, ev.turn_result), ("minus_press", "trade"))
        self.assertIn("相打ち", page)

    def test_same_move_pressed_again(self):
        # 同じ技（action_id が同じ）を出し終えてからもう一度出した → 確反ではなく「不利で技を振った」
        s = Sim()
        atk, d = s.p[1], s.p[0]
        s.step(10)
        atk.update(action_id=600, action_frame=0, end_frame=32, margin_frame=0, act_st=ACT["ATCK"])
        s.step(5)
        d.update(blockstun=15, hitstop=10, act_st=ACT["DEF"], action_id=50)
        atk["hitstop"] = 10
        s.step(25)                                       # P1 のガード硬直が明ける（P2 は action_frame 30）
        d.update(act_st=ACT["ATCK"], action_id=300, action_frame=0)
        s.step(2)                                        # P2 の action_frame 32 = 硬直の終わり
        atk.update(action_frame=0)                       # 同じ技をもう一度
        s.step(3)
        atk.update(hitstun=20, hitstop=8, act_st=ACT["DAMAGE"], action_id=60, hp=9000)
        d.update(combo_count=1, combo_damage=800)
        s.step(25)
        for pl in s.p:
            pl.update(act_st=ACT["FOOTWORK"], action_id=1, combo_count=0, hitstun=0)
        s.step(20)
        [ev], _, _ = self.run_attack(s)
        self.assertEqual((ev.atk_outcome, ev.atk_press_delay, ev.atk_press_action, ev.atk_damage), ("minus_press", 0, 600, 800))
        self.assertNotEqual(ev.outcome, "punished")


class MashTest(unittest.TestCase):
    """不利なのに暴れた: 相手の連携が相手有利（または五分）で終わったのに、ガード硬直が明けてすぐ技を出した。
    相手の技は CFG の 4F（リーチ1.7）と 6F（2.3）、相手の最速技は既定の 4F。"""

    def first(self, sim, cfg=CFG):
        return run(sim, cfg=cfg)[0]

    def test_lucky_no_contact(self):
        ev = self.first(turn_string(-2, press=0))      # 相手 +2F で技を出したが、相手は何もしなかった
        self.assertEqual((ev.outcome, ev.advantage), ("not_punishable", -2))
        self.assertEqual(ev.mash_outcome, "lucky")
        self.assertTrue(ev.mash_beater.startswith("4F"), ev.mash_beater)
        self.assertEqual(ev.mash_window, 5)             # 自分の技は 3F 後（発生不明 = 4F とみなす）に出る → 3 - (-2)
        self.assertIsNone(ev.turn_outcome)

    def test_lucky_connected(self):
        ev = self.first(turn_string(-2, press=0, contact=5))
        self.assertEqual((ev.mash_outcome, ev.turn_result), ("lucky", "hit"))
        self.assertIn("負けていた", ev.mash_note)

    def test_crushed_in_gap_table_is_counted_but_not_listed(self):
        ev = self.first(turn_string(-2, press=0, opp_hit=4))     # 相手の出し直しに潰された（隙間の表に出る）
        self.assertEqual((ev.mash_outcome, ev.gap_outcome), ("crushed", "crushed"))
        self.assertEqual(sp.mash_rows_of([ev]), [])
        [g] = sp.mash_summary([ev])
        self.assertEqual((g["n"], g["crushed"], g["lucky"]), (1, 1, 0))

    def test_crushed_outside_gap_table_is_listed(self):
        ev = self.first(turn_string(-2, press=0, opp_hit=14))    # 出し直しの上限（10F）より後に潰された
        self.assertEqual((ev.mash_outcome, ev.gap_outcome), ("crushed", None))
        self.assertEqual(sp.mash_rows_of([ev]), [ev])

    def test_no_press_is_not_mash(self):
        ev = self.first(turn_string(-2))
        self.assertIsNone(ev.mash_outcome)
        self.assertEqual(sp.mash_summary([ev]), [])

    def test_even_trade_is_not_mash(self):
        ev = self.first(turn_string(0, press=0, contact=3))    # 五分で 4F 技: 相手の 4F とは相打ちなので数えない
        self.assertIsNone(ev.mash_outcome)
        ev = self.first(turn_string(0, press=0, contact=6))    # 五分で 7F 技: 相手の 4F が先に当たる
        self.assertEqual(ev.mash_outcome, "lucky")

    def test_late_press_is_not_mash(self):
        self.assertIsNone(self.first(turn_string(-2, press=7)).mash_outcome)
        self.assertEqual(self.first(turn_string(-2, press=7), cfg=dict(CFG, mash_max_delay=8)).mash_outcome, "lucky")

    def test_out_of_range_is_not_mash(self):
        self.assertIsNone(self.first(turn_string(-2, press=0, dist=3.5)).mash_outcome)

    def test_super_is_not_mash(self):
        self.assertIsNone(self.first(turn_string(-2, press=0, press_state="SUPER")).mash_outcome)

    def test_summary_uses_blocked_move(self):
        # 不利で終わった場面では、硬直明けの時点で相手は次の行動（ここでは立ち状態）に移っている。集計は最後にガードした技で数える
        ev = self.first(turn_string(-2, press=0))
        self.assertEqual(ev.blocked_action, 600)
        self.assertEqual(sp.mash_summary([ev])[0]["action"], 600)

    def test_no_mash_move_is_listed_with_zero(self):
        # 相手有利の技をガードして毎回我慢できた: 暴れた技の表には出ないが、全部の一覧には「暴れた 0」で出る
        ev = self.first(turn_string(-1))
        self.assertEqual(sp.mash_summary([ev]), [])
        [g] = sp.mash_summary([ev], include_zero=True)
        self.assertEqual((g["action"], g["n"], g["crushed"], g["lucky"], g["advs"]), (600, 1, 0, 0, [-1]))
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "sf6punish_test.json")
            turn_string(-1).save(path)
            page = sp.render_html(sp.analyze(path, CFG, framedata={}))
        self.assertIn("不利なのに暴れた場面はありませんでした", page)
        self.assertIn("相手有利で終わった技すべて（1技・暴れなかった技も含む）", page)
        self.assertIn("<tr><td>#600</td><td class=adv>相手 +1F</td><td>1</td><td><b>0</b></td>", page)

    def test_reach_with_measured_hitboxes(self):
        ev = sp.BlockEvent(defender=0, round=0, round_timer=None, stage_timer=0, attacker_action=None, attacker_action_frame=None,
                           distance=None, advantage=-2, advantage_source="observed", outcome="not_punishable")
        ev.rev_gaps, ev.rev_tgaps = [1.0] * 10, [0.5] * 10    # 相手から自分のやられ判定まで 1.0、投げられ判定まで 0.5

        def lo(reach, prof=(), kind="strike", startup=4):
            return sp.PunishOption("x", startup, reach, None, "N", kind, True, (), 3, prof)
        self.assertEqual(len(sp._rev_reaching(ev, [lo(1.2)], 6)), 1)
        self.assertEqual(sp._rev_reaching(ev, [lo(0.8)], 6), [])
        grow = lo(1.1, (0.8, 0.9, 1.1))                     # 前進して伸びる技: 3F目（発生+2）で届く
        self.assertEqual(len(sp._rev_reaching(ev, [grow], 6)), 1)
        self.assertEqual(sp._rev_reaching(ev, [grow], 5), [])
        self.assertEqual(len(sp._rev_reaching(ev, [lo(0.6, kind="throw", startup=5)], 6)), 1)   # 投げは投げられ判定まで
        self.assertEqual(sp._rev_reaching(ev, [lo(1.2, startup=7)], 6), [])                    # 間に合わない

    def test_opponent_buttons(self):
        official = [sp.PunishOption("jab", 4, 1.6, None, "N"), sp.PunishOption("DP", 5, 1.8, None, "S"),
                    sp.PunishOption("OD", 4, 1.8, "OD", "S"), sp.PunishOption("mk", 7, 2.4, None, "N")]
        learned = [sp.PunishOption("jab*", 4, 1.3, None, "N", "strike", True, ("jab",), 5),
                   sp.PunishOption("counter", 3, 1.0, None, "N", "strike", True, (), 5)]   # 最速の通常技より速い = 測り間違い
        names = [o.name for o in sp.opponent_buttons(official, learned, 4)]
        self.assertEqual(names, ["jab*", "mk"])             # 実測した小P、未実測の中K（必殺技・OD・速すぎる実測は除く）

    def test_report(self):
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "sf6punish_test.json")
            turn_string(-2, press=0).save(path)
            res = sp.analyze(path, CFG, framedata={})
            page = sp.render_html(res)
            self.assertIn("不利なのに暴れた（相手の番で技を出した）", page)
            self.assertIn("<tr class=m_lucky>", page)
            self.assertIn("相手 +2F", page)
            self.assertIn("不利で暴れた 1", sp.summary_line(res))
            turn_string(-2).save(path)
            page = sp.render_html(sp.analyze(path, CFG, framedata={}))
        self.assertIn("不利なのに暴れた場面はありませんでした", page)

    def test_english_report(self):
        sp.set_language({"language": "en"})
        try:
            with tempfile.TemporaryDirectory() as td:
                path = os.path.join(td, "sf6punish_test.json")
                turn_string(-2, press=0, opp_hit=14).save(path)
                page = sp.render_html(sp.analyze(path, CFG, framedata={}))
        finally:
            sp.LANG = "ja"
        self.assertIn("Mashing while minus", page)
        self.assertIn("Got beaten", page)
        section = page.split("<h3>Mashing while minus")[1].split("<details>")[0]
        self.assertNotRegex(section, "[ぁ-んァ-ン]")


class EnglishTest(unittest.TestCase):
    """英語表示（配布版の既定）。技名は内部では日本語の公式名のまま、表示だけ英語にする。"""

    def setUp(self):
        sp.set_language({"language": "en"})
        sp.register_en_names(FD)

    def tearDown(self):
        sp.LANG = "ja"

    def test_language_setting(self):
        self.assertEqual(sp.set_language({}), "en")                 # 既定は英語
        self.assertEqual(sp.set_language({"language": "ja"}), "ja")
        self.assertEqual(sp.set_language({"language": "EN"}), "en")

    def test_every_move_has_english_name(self):
        for c in FD.values():
            for m in c["moves"]:
                self.assertTrue(m.get("name_en"), (c["en"], m["name"]))
                self.assertNotRegex(m["name_en"], r"[぀-ヿ一-鿿]")

    def test_move_labels(self):
        ml = sp.move_label
        self.assertEqual(ml("中 昇龍拳"), "M Shoryuken")
        self.assertEqual(ml("しゃがみ中K（くるぶしキック）"), "Crouching Medium Kick")
        self.assertEqual(ml("昇龍拳（OD）"), "Shoryuken (OD)")            # 強さが公式データに無いときの表示
        self.assertEqual(ml("中 昇龍拳／OD 昇龍拳 のどれか"), "one of M Shoryuken / OD Shoryuken")
        self.assertEqual(ml("技#123"), "Move #123")
        self.assertEqual(ml("しゃがみ中K"), "Crouching Medium Kick")
        self.assertEqual(ml("6中P"), "6MP")
        self.assertEqual(ml("後ろ投げ"), "Back Throw")
        self.assertEqual(ml("BAS_STD_Loop"), "BAS_STD_Loop")
        self.assertEqual(ml("迅雷脚"), "Jinrai Kick")                 # 強さを特定できなかった必殺技
        self.assertEqual(ml("豪波動拳"), "Gou Hadoken")               # 公式名は「弱 豪波動拳(Lv1)」
        self.assertEqual(ml("金剛灼火"), "Adamant Flame")             # 公式名は「弱 金剛灼火（1段目）」
        self.assertEqual(ml("しゃがみ強K（ATK_2HK_G）"), "Crouching Heavy Kick (ATK_2HK_G)")
        sp.LANG = "ja"
        self.assertEqual(ml("中 昇龍拳"), "中 昇龍拳")

    def test_report_in_english(self):
        import re
        s = Sim()
        s.step(10)
        s.blocked_move(6)
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "sf6punish_test.json")
            s.save(path)
            res = sp.analyze(path, {"my_names": ["me"]}, framedata=FD)
            page = sp.render_html(res)
        [ev] = res["sides"][0].events
        self.assertEqual(ev.outcome, "missed")
        self.assertTrue(ev.best_option.startswith("Standing Medium Punch ("), ev.best_option)
        self.assertIn("<html lang=en>", page)
        self.assertIn("← Back to report list", page)
        self.assertIn("Missed", page)
        self.assertIn('"saving": "Saving…"', page)
        self.assertIn("data-name='立ち中P（鉤突き）'", page)   # 除外の設定は日本語の公式名で保存する
        visible = re.sub(r"data-name='[^']*'|<script>.*?</script>", "", page, flags=re.S)  # スクリプト内のコメントは除く
        self.assertNotRegex(visible, r"[぀-ヿ一-鿿]")

    def test_reach_override_by_english_name(self):
        cfg = {"reach_overrides": {"Ryu": {"Crouching Medium Kick": 3.3}}}
        o = {o.name: o for o in sp.options_for(cfg, "Ryu", 1, FD)}["しゃがみ中K（くるぶしキック）"]
        self.assertEqual(o.max_distance, 3.3)

    def test_jump_command_carries_language(self):
        self.assertEqual(sp.build_jump_command({"round": 0, "st": 200}, {})["lang"], "en")
        sp.LANG = "ja"
        self.assertEqual(sp.build_jump_command({"round": 0, "st": 200}, {})["lang"], "ja")

    def test_server_message_in_english(self):
        import urllib.request
        with tempfile.TemporaryDirectory() as td:
            cfg = {"excluded_moves_file": os.path.join(td, "ex.json")}
            srv = sp.start_server(os.path.join(td, "reports"), td, cfg, 0)
            try:
                req = urllib.request.Request(f"http://127.0.0.1:{srv.server_address[1]}/api/exclude",
                                             data=json.dumps({"char": "10", "name": "OD 波動拳", "exclude": True}).encode(),
                                             method="POST", headers={"Content-Type": "application/json"})
                res = json.load(urllib.request.urlopen(req))
            finally:
                srv.shutdown()
        self.assertTrue(res["ok"])
        self.assertIn('Removed "OD Hadoken"', res["message"])



class MyNamesTest(unittest.TestCase):
    """配布版の設定ファイルは my_names に初期値 "YourCFNName" が入っている。"""

    def test_placeholder_and_mistakes(self):
        self.assertEqual(sp.my_names_of({"my_names": ["YourCFNName"]}), [])        # 書き換えていない
        self.assertEqual(sp.my_names_of({"my_names": "Me"}), ["Me"])                # 配列にし忘れた
        self.assertEqual(sp.my_names_of({"my_names": ["Me", " ", "yourcfnname", "Alt"]}), ["Me", "Alt"])
        self.assertEqual(sp.my_names_of({}), [])

    def test_placeholder_analyzes_both_players(self):
        s = Sim()
        s.step(10)
        s.blocked_move(6)
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "sf6punish_test.json")
            s.save(path)
            both = sp.analyze(path, {"my_names": ["YourCFNName"]}, framedata={})
            mine = sp.analyze(path, {"my_names": "me"}, framedata={})
        self.assertEqual(len(both["sides"]), 2)
        self.assertEqual([sr.name for sr in mine["sides"]], ["me"])

    def test_release_template(self):
        path = os.path.join(os.path.dirname(__file__), "..", "release", "punish_config.json")
        cfg = sp.load_config(path)
        self.assertEqual(cfg["my_names"], ["YourCFNName"])
        self.assertEqual(cfg["language"], "en")

    def test_broken_config_message(self):
        with tempfile.TemporaryDirectory() as td:
            bad = os.path.join(td, "punish_config.json")
            with open(bad, "w", encoding="utf-8") as f:
                f.write('{\n  "my_names": [Me],\n  "language": "en"\n}\n')   # ダブルクォートを消してしまった
            with self.assertRaises(SystemExit) as cm:
                sp.main(["--config", bad, "analyze", os.path.join(td, "x.json")])
        self.assertIn("line 2", str(cm.exception.code))
        self.assertIn("2 行目", str(cm.exception.code))

    def test_config_with_bom(self):
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "punish_config.json")
            with open(path, "w", encoding="utf-8-sig") as f:
                f.write('{"my_names": ["Me"]}')
            self.assertEqual(sp.load_config(path)["my_names"], ["Me"])


class FollowUpNameTest(unittest.TestCase):
    """ターゲットコンボ・2段目の技（ATK_5LP_DRK_TC1 など）を元の技（立ち弱P）と取り違えない。"""

    JAMIE = {603: "ATK_5LP_DRK", 604: "ATK_5LP_DRK_TC1", 605: "ATK_5LP_DRK_TC2", 622: "ATK_2LP",
             675: "ATK_4HP_HP", 676: "ATK_4HP_HP_HK", 641: "ATK_2HK_HK", 642: "ATK_2HK_HK_P",
             661: "ATK_6MK_MK_Y3", 682: "ATK_6HK_2ND"}  # 実際の名前表と同じく2段の技が3つ

    def tearDown(self):
        sp.LANG = "ja"

    def test_jamie_bitter_strikes(self):
        n = sp.MoveNamer(self.JAMIE, FD["21"], {})
        self.assertEqual(n.label(603), "立ち弱P（杯打）")
        self.assertEqual(n.label(604), "鋭鍾打（2段目）")
        self.assertEqual(n.label(605), "鋭鍾打（3段目）")
        self.assertEqual(n.label(622), "しゃがみ弱P（杯打）")
        self.assertEqual(n.label(675), "酩酊襲（2段目）")   # 鋭鍾打は 5LP の連携に使われたので、残る3段の組
        self.assertEqual(n.label(676), "酩酊襲（3段目）")
        self.assertEqual(n.label(642), "幻酔舞（2段目）")  # 公式コマンド「2+HK>HK」と同じ
        # コマンドの無いフレームデータでは、決めきれないときは「元の技（2段目）」
        old = sp.MoveNamer(self.JAMIE, _without_cmd(FD["21"]), {})
        self.assertEqual(old.label(642), "しゃがみ強K（2段目）")
        sp.set_language({"language": "en"})
        sp.register_en_names(FD)
        self.assertEqual(sp.move_label(n.label(604)), "Bitter Strikes(2)")
        self.assertEqual(sp.move_label(old.label(642)), "Crouching Heavy Kick (hit 2)")

    def test_known_moves(self):
        # 確認済みの対応表: 内部名が同じときだけ使う（ケンの OD 昇龍拳は内部名に OD の印がない）
        internal = {955: "SPA_SYORYU_START", 956: "SPA_SYORYU_START", 957: "SPA_SYORYU_START",
                    958: "SPA_SYORYU_START_FUNJIN", 959: "SPA_SYORYU_START_FUNJIN"}
        known = sp.KNOWN_MOVES["10"]
        ken = sp.MoveNamer(internal, FD["10"], {958: 6}, known)
        self.assertEqual((ken.official(958), ken.label(958)), ("OD 昇龍拳", "OD 昇龍拳"))
        self.assertNotEqual(sp.MoveNamer(internal, FD["10"], {958: 6}).official(958), "OD 昇龍拳")   # 表がなければ決められない
        moved = sp.MoveNamer({958: "SPA_TATSUMAKI_START"}, FD["10"], {}, known)       # 技IDがずれた
        self.assertNotEqual(moved.official(958), "OD 昇龍拳")

    def test_ken_mai_luke(self):
        ken = sp.MoveNamer({670: "ATK_5MK_MK", 671: "ATK_5MK_MK_HK", 677: "ATK_5MP_HP", 682: "ATK_HK_SHIDEN"}, FD["10"], {})
        self.assertEqual(_nospace(ken.label(671)), "閃光連脚（3段目）")
        self.assertEqual(ken.label(677), "顎撥二連")  # 公式コマンド「MP>HP」と同じ
        self.assertEqual(sp.MoveNamer({677: "ATK_5MP_HP"}, _without_cmd(FD["10"]), {}).label(677), "立ち中P（2段目）")
        self.assertEqual(ken.label(682), "強K（Shiden）")              # 立ち強K ではない
        self.assertEqual(sp.MoveNamer({682: "ATK_HK_SHIDEN"}, FD["10"], {682: 18}).label(682), "紫電カカト落とし")
        mai = sp.MoveNamer({607: "ATK_5LK_TC", 608: "ATK_5LK_TC_TC", 644: "ATK_4HK_TC", 648: "ATK_4HK_TC_G"}, FD["28"], {})
        self.assertEqual([mai.label(a) for a in (607, 608, 644, 648)],
                         ["飛燕連脚（2段目）", "飛燕連脚（3段目）", "星孔雀（2段目）", "星孔雀（2段目）"])
        luke = sp.MoveNamer({677: "ATK_5MP_TC1", 679: "ATK_5MP_TC3", 667: "ATK_6HP_2nd"}, FD["2"], {})
        self.assertEqual([luke.label(a) for a in (677, 679, 667)],
                         ["スナップバックコンボ（2段目）", "スナップバックコンボ（4段目）", "ダブルインパクト（2段目）"])


class CommandNameTest(unittest.TestCase):
    """公式コマンド（framedata.json の cmd）と内部名の規則で技名を付ける。"""

    def tearDown(self):
        sp.LANG = "ja"

    def test_framedata_has_commands(self):
        ken = {m["name"]: m.get("cmd") for m in FD["10"]["moves"]}
        self.assertEqual(ken["弱 昇龍拳"], "623+LP")
        self.assertEqual(ken["閃光連脚 （3段目）"], "MK>MK>HK")
        guile = {m["name"]: m.get("cmd") for m in FD["18"]["moves"]}
        self.assertTrue(any(c and c.startswith("[4]6+") for c in guile.values()))  # 溜め

    def test_unique_attacks_by_command(self):
        luke = sp.MoveNamer({669: "ATK_4HK", 671: "ATK_4HK_G", 665: "ATK_6HP"}, FD["2"], {})
        self.assertEqual(luke.official(669), "アウトローキック")
        self.assertEqual(luke.label(671), "アウトローキック")
        self.assertEqual(luke.label(665), "ダブルインパクト（1段目）")
        # 実測の発生Fが公式と大きく違うときは、名前だけ付けて公式の技とはみなさない
        far = sp.MoveNamer({669: "ATK_4HK"}, FD["2"], {669: 30})
        self.assertIsNone(far.official(669))
        self.assertEqual(far.label(669), "アウトローキック")
        jamie = sp.MoveNamer({659: "ATK_6MK", 661: "ATK_6MK_MK_Y3", 673: "ATK_4HP"}, FD["21"], {})
        self.assertEqual(jamie.label(659), "落星脚")          # 「〇段目」でない方
        self.assertEqual(jamie.label(661), "円月脚（2段目）")  # 6+MK>MK
        self.assertEqual(jamie.label(673), "仙姑肘")

    def test_specials_by_command(self):
        mai = sp.MoveNamer({1012: "SPA_236K_L", 1013: "SPA_236K_M", 1014: "SPA_236K_H", 1015: "SPA_236K_OD",
                            1050: "SPA_623K_OD_Start", 1051: "SPA_623K_OD_Start", 1060: "SPA_623K_OD_Start",
                            1061: "SPA_623K_OD_Start", 1024: "SPA_214P_L", 1063: "SPA_8PP_START"}, FD["28"], {})
        self.assertEqual([mai.label(a) for a in (1012, 1013, 1014, 1015)],
                         ["弱 必殺忍蜂", "中 必殺忍蜂", "強 必殺忍蜂", "OD 必殺忍蜂"])
        self.assertEqual({mai.label(a) for a in (1050, 1051, 1060, 1061)}, {"OD 飛翔龍炎陣"})  # OD は ID の並びで分けない
        self.assertEqual(mai.official(1024), "弱 龍炎舞")
        self.assertEqual(mai.label(1063), "8PP")  # 公式に同じコマンドの技が無い

    def test_numbered_specials_and_multi_digit(self):
        jamie = sp.MoveNamer({900: "SPA2_P", 904: "SPA2_P", 908: "SPA2_P", 912: "SPA2_P", 999: "SPA6_L",
                              1002: "SPA6_EX", 1010: "ATK_22P", 1011: "ATK_22P_Loop"}, FD["21"], {})
        self.assertEqual([jamie.label(a) for a in (900, 904, 908, 912)],
                         ["必殺技#2（弱）", "必殺技#2（中）", "必殺技#2（強）", "必殺技#2（OD）"])
        self.assertEqual(jamie.label(1002), "必殺技#6（OD）")
        self.assertEqual(jamie.label(1010), "22P")
        self.assertEqual(jamie.label(1011), "22P")
        sp.set_language({"language": "en"})
        self.assertEqual(sp.move_label(jamie.label(999)), "Special #6 (L)")

    def test_jumps(self):
        ken = sp.MoveNamer({650: "ATK_8LP", 656: "ATK_8HK", 655: "ATK_79HK"}, FD["10"], {})
        self.assertEqual(ken.label(650), "ジャンプ弱P")      # 垂直・斜めで同じ技
        self.assertEqual(ken.label(656), "垂直ジャンプ強K")  # 斜めジャンプ強K が別にある
        self.assertEqual(ken.label(655), "斜めジャンプ強K")
        self.assertEqual(sp.MoveNamer({655: "ATK_8HK"}, FD["2"], {}).label(655), "ジャンプ強K")
        sp.set_language({"language": "en"})
        self.assertEqual(sp.move_label(ken.label(656)), "Neutral Jumping Heavy Kick")
        self.assertEqual(sp.move_label(ken.label(650)), "Jumping Light Punch")

    def test_drive_moves(self):
        luke = sp.MoveNamer({855: "ATK_CTA", 850: "ATK_CTA_4", 739: "ATK_CTA_DASH", 936: "ATK_CTA_4_DDT"}, FD["2"], {})
        self.assertEqual([luke.label(a) for a in (855, 850, 739, 936)],
                         ["ドライブインパクト", "ドライブリバーサル", "ドライブラッシュ", "DDT"])
        self.assertEqual(luke.official(936), "DDT")
        self.assertIsNone(luke.official(855))
        sp.set_language({"language": "en"})
        self.assertEqual(sp.move_label(luke.label(855)), "Drive Impact")
        self.assertEqual(sp.move_label(luke.label(850)), "Drive Reversal")

    def test_super_prefixes(self):
        jamie = sp.MoveNamer({1200: "SAA1_BREAKIN_Y2", 1205: "SAA2_ZESHO_MASIN", 1210: "SAA_GETUGASAIHOU_START",
                              1212: "SAA3_GETUGASAIHOU", 1213: "SAD3_GETUGASAIHOU", 1220: "CAA_GETUGASAIHOU"}, FD["21"], {})
        self.assertEqual(jamie.label(1200), "SA1 武麗禽")
        self.assertEqual(jamie.label(1205), "SA2")  # 公式データに無い
        self.assertEqual({jamie.label(a) for a in (1210, 1212, 1213)}, {"SA3 月牙叉炮"})
        self.assertEqual(jamie.label(1220), "CA 月牙叉炮")
        mai = sp.MoveNamer({1200: "SAA_1_NORMAL", 1235: "SA3_HIT", 1239: "CA_HIT"}, FD["28"], {})
        self.assertTrue(mai.label(1235).startswith("SA3 "))
        self.assertTrue(mai.label(1239).startswith("CA "))
        ken = sp.MoveNamer({1200: "SAA_RYUBI_START", 1210: "SAA_2_SippuJinrai", 1215: "SAA_SHINRYUREPPA",
                            1218: "SAD_SHINRYUREPPA"}, FD["10"], {})
        self.assertEqual(ken.label(1218), "SA3 神龍烈破")

    def test_states(self):
        n = sp.MoveNamer({1: "BAS_FORWARD_START", 2: "BAS_BACKWARD_Loop_tired", 3: "BAS_CRH_STD", 4: "BAS_STD_CRH",
                          5: "5000_GRD_STD_START", 6: "DPA_STD_START", 7: "DMG_HH", 8: "BAS_DASH_B",
                          9: "BAS_JUMP_F_START", 10: "KK_LK_FUNJIN"}, FD["10"], {})
        self.assertEqual([n.label(a) for a in range(1, 11)],
                         ["前歩き", "後ろ歩き", "立ち", "しゃがみ", "ガード", "ドライブパリィ", "被弾", "バックステップ",
                          "前ジャンプ", "KK_LK_FUNJIN"])
        self.assertIsNone(n.official(1))
        sp.set_language({"language": "en"})
        self.assertEqual(sp.move_label(n.label(1)), "Walk Forward")
        self.assertEqual(sp.move_label(n.label(5)), "Block")


def _without_cmd(fd_char):
    """コマンド（cmd）を取り除いたフレームデータ（raw_cmd が無いときの動き）。"""
    return {**fd_char, "moves": [{k: v for k, v in m.items() if k != "cmd"} for m in fd_char["moves"]]}


def _nospace(s):
    return "".join(s.split())


class LiveCaptureTest(unittest.TestCase):
    """Live 版がオンライン対戦中に記録したデータ（source = "online"、名前もリプレイIDも無い）。"""

    def _render(self, source, replay_id=None):
        s = Sim()
        s.blocked_move(recovery_after_block=8)
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "sf6punish_20261213_120000_live.json")
            s.save(path)
            with open(path, encoding="utf-8") as f:
                d = json.load(f)
            d["info"] = {k: v for k, v in d["info"].items() if not k.endswith("_name")}
            if source:
                d["info"].update(source=source, game_mode=14)
            if replay_id:
                d["info"]["replay_id"] = replay_id
            with open(path, "w", encoding="utf-8") as f:
                json.dump(d, f)
            self.assertIn(path, sp.capture_files(td))           # watch が拾うファイル名
            res = sp.analyze(path, CFG, framedata={})
            return res, sp.render_html(res)

    def test_live_report(self):
        res, page = self._render("online")
        self.assertEqual(len(res["sides"]), 2)                  # 名前が無いので両方を解析
        self.assertIn("<button class=jump", page)               # リプレイを開いてから使う ▶
        self.assertIn("この試合のリプレイを開いてから", page)
        self.assertIn("data-chars='1,10'", page)               # ゲーム側でキャラを照合する
        self.assertIn("ロールバック", page)

    def test_replay_report(self):
        res, page = self._render(None, "GKWAYBDS3")
        self.assertIn("<button class=jump", page)
        self.assertIn("data-chars=''", page)                   # リプレイの記録はリプレイIDで照合する
        self.assertIn("data-chars='1,10'", self._render(None)[1])  # IDが読めなかった記録はキャラで照合する
        self.assertNotIn("オンライン対戦中に記録", page)
        sp.render_html(self._render("online")[0])             # 次の描画にオンライン用の表示が残らない
        self.assertNotIn("この試合のリプレイを開いてから", sp.render_html(res))

    def test_jump_command_chars(self):
        cmd = sp.build_jump_command({"round": 1, "st": 500, "replay_id": "", "chars": "10,21"}, {"jump_lead_frames": 90})
        self.assertEqual((cmd["p1_char"], cmd["p2_char"], cmd["st"]), (10, 21, 410))
        for bad in ("", "10", "a,b", "10,21,3", "1" * 9 + ",2"):
            self.assertNotIn("p1_char", sp.build_jump_command({"round": 1, "st": 500, "chars": bad}, {}))


class LuaEditionTest(unittest.TestCase):
    """記録スクリプトの版。配布用の通常版はオンライン対戦を記録しない。"""

    LUA = os.path.join(os.path.dirname(__file__), "..", "reframework", "autorun", "sf6_punish_capture.lua")

    def test_standard_edition_default(self):
        src = open(self.LUA, encoding="utf-8").read()
        self.assertEqual(src.count("local LIVE_EDITION = false"), 1)
        self.assertIn('online_skipped = match_kind == "online" and not (LIVE_EDITION and record_online)', src)
        self.assertIn("local record_online = false", src)

    def test_video_signals(self):
        src = open(self.LUA, encoding="utf-8").read()
        self.assertIn('"wall_ms"', src)
        self.assertIn('local VIDEO_FILE = "sf6punish_video.json"', src)
        self.assertEqual(src.count("video_end(last_saved_file)"), 1)
        self.assertIn("if recording and not review_mode then video_begin() end", src)


class NameCheckTest(unittest.TestCase):
    """プレイヤー名が記録した試合のものか（前に開いたリプレイの名前が残っていないか）の確認。"""

    def info(self, rid="nil", c1=10, c2=17, rep=None):
        i = {"replay_id": rid, "p1_name": "A", "p2_name": "B", "p1_char_id": c1, "p2_char_id": c2}
        if rep is not None:
            i["rep_chars"] = rep
        sp.check_names(i)
        return i

    def test_valid_id_without_rep_chars_keeps_names(self):
        i = self.info(rid="GKWAYBDS3")
        self.assertEqual((i["p1_name"], i["p2_name"]), ("A", "B"))

    def test_nil_id_without_rep_chars_drops_names(self):
        i = self.info()
        self.assertNotIn("p1_name", i)
        self.assertEqual(i["names_dropped"], ["A", "B"])

    def test_matching_rep_chars(self):
        i = self.info(rep={"p1": ["Ken", "ken", 10], "p2": ["Marisa", 17]})
        self.assertEqual((i["p1_name"], i["p2_name"]), ("A", "B"))
        i = self.info(c1=20, c2=26, rep={"p1": ["E.Honda"], "p2": ["M. Bison"]})
        self.assertEqual(i.get("p1_name"), "A")
        i = self.info(c1=30, c2=20, rep={"p1": ["viper"], "p2": ["honda"]})  # 短い呼び名（tool_name）
        self.assertEqual(i.get("p1_name"), "A")

    def test_crossed_rep_chars_swap_names(self):
        i = self.info(rep={"p1": ["Marisa"], "p2": ["Ken"]})
        self.assertEqual((i["p1_name"], i["p2_name"]), ("B", "A"))
        self.assertTrue(i["names_swapped"])

    def test_other_match_drops_names_even_with_id(self):
        i = self.info(rid="GKWAYBDS3", rep={"p1": ["Alex"], "p2": ["Ken"]})
        self.assertNotIn("p1_name", i)

    def test_unknown_number_scheme_falls_back_to_id(self):
        i = self.info(rid="GKWAYBDS3", rep={"p1": [3], "p2": [4]})  # 番号だけ食い違う → 判断しない
        self.assertEqual(i.get("p1_name"), "A")
        i = self.info(rep={"p1": [3], "p2": [4]})
        self.assertNotIn("p1_name", i)

    def test_load_replay_and_report(self):
        d = tempfile.mkdtemp()
        path = os.path.join(d, "sf6punish_20261214_152601_noid.json")
        cols = ["stage_timer", "round", "round_timer", "fight_st", "p1.action_id", "p2.action_id"]
        json.dump({"format": "sf6punish", "columns": cols, "frames": [[i, 1, 99, 4, 1, 1] for i in range(1, 30)],
                   "info": {"replay_id": "nil", "p1_name": "OtherPlayer", "p2_name": "MyName",
                            "p1_char_id": 10, "p2_char_id": 17}}, open(path, "w", encoding="utf-8"), ensure_ascii=False)
        rep = sp.load_replay(path)
        self.assertEqual((rep.name(0), rep.name(1)), ("P1", "P2"))
        old = sp.LANG
        try:
            sp.set_language({"language": "ja"})
            result = sp.analyze(path, {"my_names": ["MyName"]}, None, learned=sp.LearnedDB(None))
            self.assertTrue(result["names_unknown"])
            html_text = sp.render_html(result)
            self.assertIn("どちらがどのプレイヤーか確認できなかった", html_text)
            self.assertIn("data-chars='10,17'", html_text)  # リプレイIDが無いので ▶ はキャラで確かめる
        finally:
            sp.LANG = old


class VideoTest(unittest.TestCase):
    """動画: 各フレームの時刻、動画の何秒目か、🎬 ボタン、動画の配信、録画の合図。"""

    def _frames(self, n):
        return [sp.Frame(stage_timer=100 + i, round=0, round_timer=99, fight_st=4, p=({}, {})) for i in range(n)]

    def test_fill_walls_from_ticks(self):
        fr = self._frames(181)
        sp.fill_walls(fr, [[1, 1000], [61, 1001], [121, 1002]])
        self.assertAlmostEqual(fr[0].wall, 1000.0)
        self.assertAlmostEqual(fr[30].wall, 1000.5)
        self.assertAlmostEqual(fr[180].wall, 1003.0)  # 最後の目印から 60F = 1秒で延ばす

    def test_fill_walls_keeps_measured(self):
        fr = self._frames(4)
        fr[2].wall = 50.0
        sp.fill_walls(fr, None)
        self.assertEqual([round(f.wall, 4) for f in fr], [round(50 - 2 / 60, 4), round(50 - 1 / 60, 4), 50.0, round(50 + 1 / 60, 4)])

    def test_load_replay_reads_wall_ms(self):
        d = tempfile.mkdtemp()
        path = os.path.join(d, "c.json")
        cols = ["stage_timer", "round", "round_timer", "fight_st", "wall_ms"]
        json.dump({"format": "sf6punish", "version": 2, "columns": cols, "missing_value": -99999,
                   "info": {"wall_base": 1000}, "frames": [[1, 0, 99, 4, 250], [2, 0, 99, 4, -99999]]}, open(path, "w"))
        rep = sp.load_replay(path)
        self.assertAlmostEqual(rep.frames[0].wall, 1000.25)
        self.assertAlmostEqual(rep.frames[1].wall, 1000.25 + 1 / 60)

    def test_video_times_prefers_live_frames(self):
        # 試合開始前の演出の途中で stage_timer が 0 に戻り、同じ stage_timer が2回ある: 操作できるフレームの時刻を使う
        pre = [sp.Frame(stage_timer=5, round=0, round_timer=99, fight_st=2, p=({}, {}), wall=1000.0)]
        live = [sp.Frame(stage_timer=5, round=0, round_timer=99, fight_st=4, p=({}, {}), wall=1004.0)]
        rep = sp.Replay(path="x", info={}, frames=pre + live, act_st_names={})
        self.assertEqual(sp.video_times(rep, {"start": 1000.0}, {})[(0, 5)], 4.0)

    def test_video_for_report_and_button(self):
        d = tempfile.mkdtemp()
        json.dump({"file": "s1.mp4", "start": 990.0}, open(os.path.join(d, "s1.json"), "w"))
        fr = self._frames(3)
        for i, f in enumerate(fr):
            f.wall = 1000.0 + i / 60
        rep = sp.Replay(path="x", info={"video_session": "s1"}, frames=fr, act_st_names={})
        v = sp.video_for_report(rep, d, {"video": {"offset_ms": 0}})
        self.assertEqual(v["src"], "videos/s1.mp4")
        self.assertAlmostEqual(v["times"][(0, 101)], 10.0 + 1 / 60)
        sp._VIDEO = v
        try:
            ev = type("E", (), {"round": 0, "stage_timer": 101})()
            self.assertIn("data-vt=10.017", sp._video_button(ev))
            ev.stage_timer = 999
            self.assertEqual(sp._video_button(ev), "")
        finally:
            sp._VIDEO = None
        # セッション名がおかしい・動画情報が無い
        self.assertIsNone(sp.video_for_report(sp.Replay("x", {"video_session": "../s1"}, fr, {}), d, {}))
        self.assertIsNone(sp.video_for_report(sp.Replay("x", {}, fr, {}), d, {}))

    def test_video_served_with_range(self):
        import http.client
        rdir = tempfile.mkdtemp()
        os.makedirs(os.path.join(rdir, "videos"))
        body = bytes(range(256)) * 10
        open(os.path.join(rdir, "videos", "s1.mp4"), "wb").write(body)
        srv = sp.start_server(rdir, tempfile.mkdtemp(), {}, 0)
        try:
            port = srv.server_address[1]
            c = http.client.HTTPConnection("127.0.0.1", port)
            c.request("GET", "/reports/videos/s1.mp4", headers={"Range": "bytes=10-19"})
            r = c.getresponse()
            self.assertEqual(r.status, 206)
            self.assertEqual(r.getheader("Content-Range"), f"bytes 10-19/{len(body)}")
            self.assertEqual(r.read(), body[10:20])
            c = http.client.HTTPConnection("127.0.0.1", port)
            c.request("GET", "/reports/videos/s1.mp4")
            r = c.getresponse()
            self.assertEqual((r.status, len(r.read())), (200, len(body)))
            c = http.client.HTTPConnection("127.0.0.1", port)
            c.request("GET", "/reports/videos/..%5Cx.mp4")
            self.assertEqual(c.getresponse().status, 404)
        finally:
            srv.shutdown()

    def test_recorder_follows_game_signals(self):
        data, vids = tempfile.mkdtemp(), tempfile.mkdtemp()
        rec = sp.VideoRecorder(data, vids, sp.video_config({}), "ffmpeg", ("x264", "", []), log=lambda *a: None)
        calls = []
        rec.begin = lambda s, k: (calls.append(("begin", s, k)), setattr(rec, "session", s))
        rec.finish = lambda saved: (calls.append(("finish", saved)), setattr(rec, "session", None))

        def state(**kw):
            json.dump(kw, open(os.path.join(data, sp.VIDEO_STATE_FILE), "w"))
        now = 5000
        state(state="battle", session="a1", kind="offline", at=now)
        rec.poll(now)
        self.assertEqual(calls, [])  # 既定ではトレモ・CPU戦は録画しない
        state(state="battle", session="b2", kind="replay", at=now)
        rec.poll(now)
        rec.poll(now + 1)
        state(state="end", session="b2", kind="replay", saved="cap.json", at=now + 2)
        rec.poll(now + 2)
        state(state="battle", session="c3", kind="replay", at=now - 100)  # 古い合図（watch を起動する前）
        rec.poll(now + 3)
        self.assertEqual(calls, [("begin", "b2", "replay"), ("finish", "cap.json")])
        state(state="battle", session="d4", kind="online", at=now + 10)
        rec.poll(now + 10)
        rec.poll(now + 50)  # 合図が途絶えた
        self.assertEqual(calls[-2:], [("begin", "d4", "online"), ("finish", None)])


class VideoClipTest(unittest.TestCase):
    """動画: ウィンドウ録画の録画元、場面の前後だけ残す切り出し。"""

    def test_capture_sources(self):
        src = sp.capture_sources(sp.video_config({}))
        self.assertEqual([n for n, _ in src], ["window", "monitor"])
        self.assertIn("gfxcapture=window_exe=(?i)^StreetFighter6:", src[0][1])
        self.assertEqual([n for n, _ in sp.capture_sources({"capture": "monitor", "monitor": 1})], ["monitor"])
        # フィルタを壊す文字を含む名前はウィンドウ録画にしない
        self.assertEqual([n for n, _ in sp.capture_sources(sp.video_config({"video": {"window_exe": "a:b,c"}}))], ["monitor"])

    def test_clip_ranges_merge(self):
        r = sp.clip_ranges([10.0, 11.0, 30.0, -1.0], 1.5, 2.5)
        self.assertEqual(len(r), 2)
        self.assertAlmostEqual(r[0][0], 10 - 1.5 - 0.7)
        self.assertAlmostEqual(r[0][1], 11 + 2.5 + 0.6)
        self.assertAlmostEqual(r[1][0], 30 - 1.5 - 0.7)
        self.assertEqual(sp.clip_ranges([0.5], 1.5, 2.5)[0][0], 0.0)

    def test_video_target_prefers_clip_with_room(self):
        v = {"clips": [{"file": "s_c01.mp4", "start": 5.0, "end": 12.0}, {"file": "s_c02.mp4", "start": 11.0, "end": 20.0}],
             "full": None}
        self.assertEqual(sp.video_target(v, 7.0), ("videos/s_c01.mp4", 2.0))
        self.assertEqual(sp.video_target(v, 11.8)[0], "videos/s_c02.mp4")
        self.assertIsNone(sp.video_target(v, 30.0))
        v["full"] = "s.mp4"
        self.assertEqual(sp.video_target(v, 30.0), ("videos/s.mp4", 30.0))

    def test_cut_clips_with_ffmpeg(self):
        ffmpeg = sp.find_ffmpeg({})
        if not ffmpeg:
            self.skipTest("ffmpeg がありません")
        d = tempfile.mkdtemp()
        full = os.path.join(d, "s1.mp4")
        import subprocess
        subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=160x90:rate=60",
                        "-t", "20", "-c:v", "libx264", "-g", "30", full], check=True)
        clips = sp.cut_clips(ffmpeg, d, "s1", [(2.0, 6.0), (12.0, 15.0)])
        self.assertEqual([c["file"] for c in clips], ["s1_c01.mp4", "s1_c02.mp4"])
        self.assertLessEqual(clips[0]["start"], 2.5)
        self.assertGreaterEqual(clips[0]["end"], 6.0)
        self.assertLessEqual(clips[1]["start"], 12.5)
        self.assertEqual(sorted(os.listdir(d)), ["s1.mp4", "s1_c01.mp4", "s1_c02.mp4"])  # 範囲外の部分・一覧は消える

    def test_recorder_falls_back_to_monitor(self):
        data, vids = tempfile.mkdtemp(), tempfile.mkdtemp()
        rec = sp.VideoRecorder(data, vids, sp.video_config({}), "ffmpeg", ("x264", "", []), log=lambda *a: None)
        begun = []
        rec.begin = lambda s, k, keep_source=False: begun.append((s, rec.capture[rec.capture_idx][0]))
        rec.session, rec.kind, rec.started = "s1", "replay", 1000.0
        rec.proc = type("P", (), {"poll": lambda self: 1})()
        json.dump({"state": "battle", "session": "s1", "kind": "replay", "at": 1001}, open(os.path.join(data, sp.VIDEO_STATE_FILE), "w"))
        rec.poll(1001.0)
        self.assertEqual(begun, [("s1", "monitor")])


class SetupTest(unittest.TestCase):
    """setup.bat（kcb_setup.py）と、Python を同梱した配布 zip。"""

    @classmethod
    def setUpClass(cls):
        import kcb_setup
        cls.ks = kcb_setup

    def _capture(self, d, name, p1, p2, rid=None):
        path = os.path.join(d, f"sf6punish_20261201_1200{name}_ID{name}.json")
        json.dump({"format": "sf6punish", "frames": [[1, 2]],
                   "info": {"p1_name": p1, "p2_name": p2, "replay_id": f"ID{name}" if rid is None else rid}},
                  open(path, "w", encoding="utf-8"), ensure_ascii=False)

    def test_guess_my_names(self):
        d = tempfile.mkdtemp()
        self.assertEqual(self.ks.guess_my_names(d), [])
        self._capture(d, "01", "リュウ使い", "相手A")
        self.assertEqual(self.ks.guess_my_names(d), [])  # 1試合だけでは決めない
        self._capture(d, "02", "相手B", "リュウ使い")
        self._capture(d, "03", 'Q"uote', "リュウ使い")
        self.assertEqual(self.ks.guess_my_names(d), ["リュウ使い"])
        self.assertEqual(self.ks.guess_my_names(None), [])
        # リプレイIDの無い記録（前のリプレイの名前が残っていることがある）は数えない
        for n in ("04", "05", "06", "07"):
            self._capture(d, n, "残った名前", "残った相手", rid="nil")
        self.assertEqual(self.ks.guess_my_names(d), ["リュウ使い"])

    def test_parse_ffmpeg_version(self):
        self.assertEqual(self.ks.parse_ffmpeg_version("ffmpeg version 8.1.1-full_build-www.gyan.dev Copyright"), (8, 1))
        self.assertEqual(self.ks.parse_ffmpeg_version("ffmpeg version n6.0 Copyright"), (6, 0))
        self.assertEqual(self.ks.parse_ffmpeg_version("ffmpeg version N-118000-gabc Copyright"), (99, 0))
        self.assertIsNone(self.ks.parse_ffmpeg_version("something else"))

    def test_apply_and_save_settings(self):
        cfg = {"_my_names": "説明", "my_names": ["YourCFNName"], "language": "en", "video": {"enabled": False, "keep": 5}}
        self.ks.apply_settings(cfg, "ja", ["リュウ使い", "ケン使い"], True, "")
        self.assertEqual(cfg["my_names"], ["リュウ使い", "ケン使い"])
        self.assertEqual(cfg["video"], {"enabled": True, "keep": 5, "ffmpeg": ""})
        self.ks.apply_settings(cfg, "en", [], False)
        self.assertEqual(cfg["my_names"], ["YourCFNName"])
        self.assertEqual(cfg["video"]["ffmpeg"], "")  # 渡さなければそのまま
        path = os.path.join(tempfile.mkdtemp(), "punish_config.json")
        self.ks.save_config(path, cfg)
        self.assertEqual(sp.load_config(path), cfg)

    def test_check_install(self):
        d = tempfile.mkdtemp()
        self.assertEqual(self.ks.check_install(d), {"game": False, "reframework": False, "script": False})
        os.makedirs(os.path.join(d, "reframework", "autorun"))
        for f in ("StreetFighter6.exe", "dinput8.dll", os.path.join("reframework", "autorun", "sf6_punish_capture.lua")):
            open(os.path.join(d, f), "w").close()
        self.assertEqual(self.ks.check_install(d), {"game": True, "reframework": True, "script": True})

    def test_release_bundles_python(self):
        import zipfile
        sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
        import make_release
        d = tempfile.mkdtemp()
        embed = os.path.join(d, "python-3.0.0-embed-amd64.zip")
        with zipfile.ZipFile(embed, "w") as z:
            for n in ("python.exe", "python313.dll", "python313.zip", "python313._pth"):
                z.writestr(n, b"x")
        out = make_release.main(os.path.join(d, "dist"), embed_python=embed)
        names = zipfile.ZipFile(out).namelist()
        for n in ("KnowledgeCheckBreaker/python/python.exe", "KnowledgeCheckBreaker/python/python313._pth",
                  "KnowledgeCheckBreaker/setup.bat", "KnowledgeCheckBreaker/analyzer/kcb_setup.py"):
            self.assertIn(n, names)
        bad = os.path.join(d, "bad.zip")
        zipfile.ZipFile(bad, "w").writestr("readme.txt", b"x")
        with self.assertRaises(SystemExit):
            make_release.main(os.path.join(d, "dist2"), embed_python=bad)

    def test_batch_files_avoid_paren_blocks(self):
        # SF6 は "Program Files (x86)" の下にあることが多い。%~dp0 を ( ) ブロックの中で使うと壊れる
        root = os.path.join(os.path.dirname(__file__), "..")
        for name in ("start_watch.bat", "setup.bat"):
            raw = open(os.path.join(root, name), "rb").read()
            self.assertIn(b"\r\n", raw)
            raw.decode("ascii")  # chcp 65001 のあと、マルチバイト文字があると cmd が行の位置を読み違える
            for line in raw.decode("utf-8").splitlines():
                if "%~dp0" in line:
                    self.assertNotIn("(", line.replace("%~dp0", "").replace("（", "").split("rem")[0])


def hit_me(s, state="FOOTWORK", counter=False, combo_from=0):
    """P2 の攻撃が P1 に当たる（P1 は state の状態から被弾）。"""
    atk, me = s.p[1], s.p[0]
    atk.update(action_id=610, action_frame=0, end_frame=40, act_st=ACT["ATCK"], combo_count=combo_from)
    s.step(4)
    atk.update(combo_count=combo_from + 1, combo_damage=900 * (combo_from + 1))
    me.update(hitstun=20, hitstop=8, act_st=ACT["DAMAGE"], action_id=60, hp=me["hp"] - 900, counter_fw=1 if counter else 0)
    s.step(2)
    me["counter_fw"] = 0
    s.step(26)


def recover(s):
    atk, me = s.p[1], s.p[0]
    atk.update(act_st=ACT["FOOTWORK"], action_id=1, combo_count=0, combo_damage=0, atk_x=None)
    me.update(act_st=ACT["FOOTWORK"], action_id=1, atk_x=None)
    s.step(20)


def analyze_sim(s, cfg=CFG):
    with tempfile.TemporaryDirectory() as td:
        path = os.path.join(td, "sf6punish_20261201_120000_test.json")
        s.save(path)
        res = sp.analyze(path, cfg, framedata={})
        page = sp.render_html(res)
    return res, page


class DamageTest(unittest.TestCase):
    """被弾（コンボの始まり）の検出と原因の分類。"""

    def test_neutral_hit_and_combo_hits(self):
        s = Sim()
        s.step(30)
        hit_me(s)
        hit_me(s, combo_from=1)   # コンボの2発目は数えない
        recover(s)
        res, page = analyze_sim(s)
        [d] = res["sides"][0].damage_events
        self.assertEqual(d.cause, "neutral")
        self.assertEqual(d.damage, 1800)
        self.assertEqual(d.attacker_action, 610)
        self.assertIn("の被弾</h2>", page)
        self.assertIn("差し合いで被弾", page)

    def test_thrown_or_held_by_super(self):
        """掴まれた状態（HOLD）になっても、打撃から演出に入る SA・CA（神龍烈破など）は「投げられた」にしない。"""
        names = {800: "NGA_6", 801: "CAA_SHINRYUREPPA", 802: "CAA2_SYUNGOKUSATU_HIT"}
        for aid, thr, want in ((800, False, "throw"), (801, False, "neutral"), (802, True, "throw")):
            s = Sim()
            s.p2_names = names
            s.step(30)
            atk, me = s.p[1], s.p[0]
            atk.update(action_id=aid, action_frame=0, end_frame=60, act_st=ACT["SUPER" if aid != 800 else "ATCK"])
            s.step(5)
            if thr:
                atk["thr_x"] = me["posX"]   # 投げ判定（瞬獄殺は投げ）
            s.step(1)
            atk["thr_x"] = None
            me.update(act_st=ACT["HOLD"], action_id=70, hp=me["hp"] - 1200)
            s.step(40)
            recover(s)
            res, _ = analyze_sim(s)
            [d] = res["sides"][0].damage_events
            self.assertEqual(d.cause, want, names[aid])

    def test_teched_throw_is_not_damage(self):
        """掴まれた（HOLD）が投げ抜けした（UKEMI）: 被弾に数えない。"""
        s = Sim()
        s.p2_names = {800: "NGA_6"}
        s.step(30)
        atk, me = s.p[1], s.p[0]
        atk.update(action_id=800, action_frame=0, end_frame=60, act_st=ACT["ATCK"])
        s.step(6)
        me.update(act_st=ACT["HOLD"], action_id=70)
        s.step(4)
        me.update(act_st=UKEMI_ST, action_id=71)
        atk.update(act_st=UKEMI_ST, action_id=801)
        s.step(30)
        recover(s)
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "sf6punish_20261201_120000_test.json")
            s.save(path)
            rep = sp.load_replay(path)
        rep.act_st_names[UKEMI_ST] = "UKEMI"
        frames = next(iter(sp.split_rounds(rep).values()))
        self.assertEqual(sp.find_damage_events(rep, frames, 0), [])
        rep.act_st_names[UKEMI_ST] = "FOOTWORK"   # 抜けていなければ「投げられた」
        [d] = sp.find_damage_events(rep, frames, 0)
        self.assertEqual(d.cause, "throw")

    def test_beaten_during_startup(self):
        s = Sim()
        s.step(30)
        s.p[0].update(act_st=ACT["ATCK"], action_id=300, action_frame=0)
        s.step(3)
        hit_me(s, counter=True)
        recover(s)
        res, _ = analyze_sim(s)
        [d] = res["sides"][0].damage_events
        self.assertEqual(d.cause, "beaten")
        self.assertTrue(d.counter)
        self.assertEqual(d.my_phase, "startup")

    def test_whiff_punished(self):
        s = Sim()
        s.step(30)
        me = s.p[0]
        me.update(act_st=ACT["ATCK"], action_id=300, action_frame=0)
        s.step(5)
        me["atk_x"] = me["posX"] + 1.0   # 攻撃判定が出たが、相手は当たりもガードもしていない
        s.step(3)
        me["atk_x"] = None
        s.step(6)
        hit_me(s, counter=True)
        recover(s)
        res, _ = analyze_sim(s)
        [d] = res["sides"][0].damage_events
        self.assertEqual(d.cause, "whiff_punished")
        self.assertTrue(d.my_whiffed)

    def test_jump_in(self):
        s = Sim()
        s.step(30)
        s.p[1].update(posY=1.2, action_id=20, act_st=ACT["WALK"])   # ジャンプ中（空中にいる）
        s.step(10)
        s.p[1].update(action_id=620, action_frame=0, act_st=ACT["ATCK"], posY=0.8)  # 空中で技を出す
        s.step(3)
        atk, me = s.p[1], s.p[0]
        atk.update(combo_count=1, combo_damage=900)
        me.update(hitstun=20, hitstop=8, act_st=ACT["DAMAGE"], action_id=60, hp=9100)
        s.step(20)
        recover(s)
        res, page = analyze_sim(s)
        [d] = res["sides"][0].damage_events
        self.assertTrue(d.jump_in)
        self.assertEqual(d.cause, "jump_in")
        self.assertIn("ジャンプ攻撃を食らった（対空できず）", page)

    def test_rising_move_is_not_jump_in(self):
        """昇龍拳のように地上で出して飛び上がる技は、ジャンプ攻撃ではない。"""
        s = Sim()
        s.step(30)
        s.p[1].update(action_id=630, action_frame=0, act_st=ACT["SPECIAL"])
        s.step(2)
        s.p[1]["posY"] = 0.6
        s.step(1)
        atk, me = s.p[1], s.p[0]
        atk.update(combo_count=1, combo_damage=900)
        me.update(hitstun=20, hitstop=8, act_st=ACT["DAMAGE"], action_id=60, hp=9100)
        s.step(20)
        s.p[1]["posY"] = 0.0
        recover(s)
        res, _ = analyze_sim(s)
        [d] = res["sides"][0].damage_events
        self.assertFalse(d.jump_in)
        self.assertEqual(d.cause, "neutral")

    def test_gap_hit_is_linked_with_advice(self):
        s = gap_string(5, hit=True)
        res, page = analyze_sim(s)
        sr = res["sides"][0]
        [d] = sr.damage_events
        self.assertIs(d.linked, next(e for e in sr.events if e.gap_hit))
        self.assertEqual(d.cause, "gap_hit")
        self.assertEqual(sp.damage_advice(d), "4F（4F） で割り込めた（隙間 5F）")
        self.assertIn("で割り込めた（隙間 5F）", page)
        self.assertEqual(sp.damage_detail(d), "")

    def test_timeline_data(self):
        s = gap_string(5, hit=True)
        res, page = analyze_sim(s)
        self.assertIn("のタイムライン</h2>", page)
        self.assertIn("class=tl id=tl0", page)
        raw = page.split("<script type=application/json class=tldata>", 1)[1].split("</script>", 1)[0]
        data = json.loads(raw)
        cats = sorted(it["c"] for it in data["items"])
        self.assertEqual(cats, ["damage", "gap"])   # 同じ場面の被弾と割り込み
        self.assertEqual(data["me"], 0)
        self.assertEqual([r["r"] for r in data["rounds"]], [0])
        self.assertTrue(all(it["t"] >= 0 for it in data["items"]))
        self.assertIn("window.kcbTlStep", page)
        # 防御・攻撃のタブ: 攻め・密着有利/起き攻めは攻撃、それ以外は防御
        self.assertEqual([t["k"] for t in data["tabs"]], ["def", "atk"])
        tabs = {c["k"]: c["tab"] for c in data["cats"]}
        self.assertEqual({k for k, t in tabs.items() if t == "atk"}, {"attack", "oki"})
        self.assertEqual(tabs["damage"], "def")

    def test_damage_clip_range_is_wider(self):
        r = sp.clip_ranges([(10.0, 2.0, 2.0), 30.0], 1.5, 2.5)
        self.assertAlmostEqual(r[0][0], 10 - 2.0 - 0.7)
        self.assertAlmostEqual(r[0][1], 10 + 2.0 + 0.6)
        self.assertAlmostEqual(r[1][0], 30 - 1.5 - 0.7)


def missed_punish_capture(path, p1="me", p2="opp", chars=(1, 10), source=None, saved_at="2026-12-01 12:00:00"):
    s = Sim()
    s.step(10)
    s.blocked_move(12)
    s.save(path)
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    data["info"].update(p1_name=p1, p2_name=p2, p1_char_id=chars[0], p2_char_id=chars[1], saved_at=saved_at)
    if source:
        data["info"]["source"] = source
    if p1 is None:
        del data["info"]["p1_name"], data["info"]["p2_name"]
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f)


class HistoryTest(unittest.TestCase):
    """試合をまたいだ集計・トレモ練習リスト・傾向のページ。"""

    def test_history_training_list_and_trends(self):
        with tempfile.TemporaryDirectory() as td:
            out = os.path.join(td, "reports")
            data_dir = os.path.join(td, "data")
            os.makedirs(data_dir)
            h = sp.MatchHistory(os.path.join(td, "match_history.json"))
            for i in range(2):
                path = os.path.join(td, f"sf6punish_2026120{i + 1}_120000_test.json")
                missed_punish_capture(path, saved_at=f"2026-12-0{i + 1} 12:00:00")
                sp.write_report(path, dict(CFG, framedata=os.path.join(td, "none.json")), out, None, sp.LearnedDB(None), h, data_dir)
            h2 = sp.MatchHistory(h.path)   # 保存したものを読み直せる
            self.assertEqual(len(h2.matches), 2)
            picked, st = sp.my_sides(h2, CFG)
            self.assertEqual((st["named"], st["guessed"]), (2, 0))
            with open(os.path.join(data_dir, sp.TRAINING_FILE), encoding="utf-8") as f:
                tl = json.load(f)
            self.assertEqual(tl["format"], "kcb_training_list")
            [item] = [it for it in tl["items"] if it["type"] == "punish"]
            self.assertEqual(item["opp_action_id"], 600)
            self.assertEqual((item["stats"]["chances"], item["stats"]["missed"]), (2, 2))
            self.assertEqual(item["answer"]["move"], res_best := item["answer"]["move"])
            self.assertIn(res_best, ("4F（4F）", "6F（6F）"))
            self.assertEqual(item["situation"]["advantage"], 12)
            self.assertEqual(len(item["examples"]), 2)
            self.assertTrue(os.path.isfile(os.path.join(out, sp.TRAINING_FILE)))
            page = sp.render_trends(h2, CFG, {})
            self.assertIn("<script type=application/json id=trdata>", page)
            raw = page.split("id=trdata>", 1)[1].split("</script>", 1)[0]
            self.assertEqual(len(json.loads(raw)["matches"]), 2)
            self.assertEqual(h2.missing([os.path.join(td, "sf6punish_20261201_120000_test.json"), "x/sf6punish_new.json"]),
                             ["x/sf6punish_new.json"])

    def test_side_guessed_from_main_character(self):
        h = sp.MatchHistory(None)

        def entry(name, chars, names=(None, None), source="online"):
            h.matches[name] = {"v": sp.HISTORY_VERSION, "capture": name, "saved_at": name, "source": source, "chars": list(chars),
                               "names": list(names),
                               "sides": [{"side": i, "char_id": c, "opp_char_id": chars[1 - i]} for i, c in enumerate(chars)]}
        entry("a", (1, 10))
        entry("b", (7, 1))
        entry("c", (1, 5))
        entry("d", (1, 1))                       # ミラー戦は決められない
        entry("e", (3, 1), ("me", "x"))          # 名前で決まる（P1 = 自分）
        entry("f", (1, 2), ("x", "y"))           # 他の人のリプレイは使わない
        entry("g", (1, 9), source="offline")     # CPU戦・トレモは既定では使わない
        picked, st = sp.my_sides(h, CFG)
        self.assertEqual([(e["capture"], s["char_id"], g) for e, s, g in picked],
                         [("a", 1, True), ("b", 1, True), ("c", 1, True), ("e", 3, False)])
        self.assertEqual(st["skipped"], 1)
        picked, _ = sp.my_sides(h, dict(CFG, my_characters=[7]))   # 指定すればそのキャラ
        self.assertEqual([e["capture"] for e, _, _ in picked], ["b", "e"])
        picked, _ = sp.my_sides(h, dict(CFG, trend_sources=["online", "replay", "offline"]))
        self.assertIn("g", [e["capture"] for e, _, _ in picked])

    def test_online_self_side(self):
        """オンライン対戦: 記録スクリプトが読んだ自分の側（self_side）で決める。ミラー戦・名前が my_names と違っても使える。"""
        with tempfile.TemporaryDirectory() as td:
            out = os.path.join(td, "reports")
            data_dir = os.path.join(td, "data")
            os.makedirs(data_dir)
            h = sp.MatchHistory(os.path.join(td, "match_history.json"))
            for i, (side, chars) in enumerate(((1, (10, 10)), (0, (10, 22)), (None, (10, 10)))):
                path = os.path.join(td, f"sf6punish_2026120{i + 1}_120000_live.json")
                missed_punish_capture(path, p1="a", p2="b", chars=chars, source="online", saved_at=f"2026-12-0{i + 1} 12:00:00")
                with open(path, encoding="utf-8") as f:
                    data = json.load(f)
                data["info"].update(rep_chars={"p1": [chars[0]], "p2": [chars[1]]}, name_source="battle_hud")
                if side is not None:
                    data["info"]["self_side"] = side
                with open(path, "w", encoding="utf-8") as f:
                    json.dump(data, f)
                sp.write_report(path, dict(CFG, my_names=["renamed"], framedata=os.path.join(td, "none.json")),
                                out, None, sp.LearnedDB(None), h, data_dir)
            h2 = sp.MatchHistory(h.path)
            self.assertEqual(sorted(e.get("self_side") for e in h2.matches.values() if e.get("self_side") is not None), [0, 1])
            self.assertEqual([e["names"] for e in h2.matches.values()], [["a", "b"]] * 3)   # 名前も残る
            picked, st = sp.my_sides(h2, dict(CFG, my_names=["renamed"]))
            self.assertEqual([(e["capture"][:18], s["side"], g) for e, s, g in picked],
                             [("sf6punish_20261201", 1, False), ("sf6punish_20261202", 0, False)])
            self.assertEqual((st["named"], st["skipped"]), (2, 0))   # 3試合目は名前が違うので使わない

    def test_frequent_opponent_is_not_my_character(self):
        """よく当たる相手キャラ（自分のキャラがいる試合にしか出てこない）は、自分のキャラとみなさない。"""
        h = sp.MatchHistory(None)

        def entry(name, chars, names=(None, None)):
            h.matches[name] = {"v": sp.HISTORY_VERSION, "capture": name, "saved_at": name, "source": "online",
                               "chars": list(chars), "names": list(names),
                               "sides": [{"side": i, "char_id": c, "opp_char_id": chars[1 - i]} for i, c in enumerate(chars)]}
        for i in range(6):
            entry(f"a{i}", (10, 22) if i % 2 else (22, 10))   # ケン対豪鬼ばかり（名前なし）
        entry("b", (10, 2), ("me", "x"))
        entry("c", (10, 5))
        picked, st = sp.my_sides(h, CFG)
        self.assertEqual(st["mains"], [10])
        self.assertEqual(len(picked), 8)
        self.assertTrue(all(s["char_id"] == 10 for _, s, _ in picked))
        for i in range(3):
            entry(f"d{i}", (22, 7 + i))   # 豪鬼も自分で使っている（ケンのいない試合に出てくる）
        _, st = sp.my_sides(h, CFG)
        self.assertEqual(st["mains"], [10, 22])


READ_NAMES = {640: "ATK_2LP", 641: "ATK_2LP_TC", 700: "SPA_JINRAI_L", 710: "SPA_JINRAI_1"}


def read_exchange(s, first=640, cont=None, press=False, stop_plus=1, cont_minus=6, gap=2):
    """P2 の技 first（しゃがみ弱P）を P1 がガード。cont=None なら P2 は止める（P1 が stop_plus F 有利）。
    cont=action_id なら P1 のガード硬直中にその技へ続け（キャンセル・ターゲットコンボ）、硬直が明けて gap F 後に当てる。
    press = P1 が硬直明けに技を出して、続けた技を食らう。ガードした場合、続けた技は P1 が cont_minus F 有利。"""
    s.p2_names = READ_NAMES
    atk, d = s.p[1], s.p[0]
    s.step(10)
    atk.update(action_id=first, action_frame=0, end_frame=40, act_st=ACT["ATCK"])
    s.step(5)
    d.update(blockstun=15, hitstop=10, act_st=ACT["DEF"], action_id=50)
    atk["hitstop"] = 10
    if cont is None:
        s.step(25 + stop_plus)
        atk.update(act_st=ACT["FOOTWORK"], action_id=1)
        s.step(30)
        return s
    s.step(20)
    atk.update(action_id=cont, action_frame=0, act_st=ACT["ATCK" if READ_NAMES.get(cont, "").startswith("ATK") else "SPECIAL"])
    s.step(5)                                    # 次のフレームで P1 のガード硬直が明ける
    if press:
        d.update(act_st=ACT["ATCK"], action_id=300, action_frame=0)
    s.step(gap)
    if press:
        d.update(hitstun=20, hitstop=8, act_st=ACT["DAMAGE"], action_id=60)
        s.step(25)
        d.update(act_st=ACT["FOOTWORK"], action_id=1)
        atk.update(act_st=ACT["FOOTWORK"], action_id=1)
    else:
        d.update(blockstun=12, hitstop=8, act_st=ACT["DEF"], action_id=50)
        s.step(20 + cont_minus)
        atk.update(act_st=ACT["FOOTWORK"], action_id=1)
    s.step(30)
    return s


class ReadTest(unittest.TestCase):
    """読み合い: 相手不利の技から、止める（打ち返せば勝ち）か、キャンセル・ターゲットコンボで続ける（打ち返しは潰される）か。"""

    def test_cancel_read(self):
        s = Sim()
        read_exchange(s)                          # 止めた（P1 +1F）
        read_exchange(s, cont=700)                # 迅雷脚にキャンセル → ガード → 確反のチャンス
        read_exchange(s, cont=700, press=True)    # 迅雷脚にキャンセル → 打ち返して潰された
        res, page = analyze_sim(s)
        sr = res["sides"][0]
        reads = [e for e in sr.events if e.read_kind]
        self.assertEqual([(e.read_kind, e.read_outcome, e.read_result) for e in reads],
                         [("cancel", "waited", "even"), ("cancel", "blocked", "won"), ("cancel", "crushed", "lost")])
        waited, blocked, crushed = reads
        self.assertEqual((waited.read_stop_adv, waited.read_to_names), (1, ["Jinrai（弱）"]))
        self.assertIn("この試合で 2 回", waited.read_note)
        self.assertEqual((blocked.read_stop_adv, blocked.read_cont_adv, blocked.read_after), (1, 6, "missed"))
        self.assertTrue(blocked.read_reward.startswith("6F"), blocked.read_reward)
        self.assertIn("確反を見逃した", blocked.read_note)
        self.assertEqual(crushed.read_cont_adv, 6)                   # 同じ試合でガードした迅雷脚の有利F
        self.assertTrue(crushed.read_reward.startswith("4F"), crushed.read_reward)
        self.assertIn("読み負け（打ち返しを狩られた）", page)
        self.assertIn("読み合い（キャンセル・ターゲットコンボ・遅らせ）", page)
        [g] = sp.read_summary(sr.events)
        self.assertEqual((g["stop"], g["cont"], g["won"], g["lost"]), (1, {"Jinrai（弱）": 2}, 1, 1))
        self.assertIn("続けるほうが多い（2/3）", sp.read_tendency(g))
        items = [it for it in sp.timeline_items(sr, res) if it["c"] == "read"]
        self.assertEqual([it["ok"] for it in items], [False, True, False])   # 様子見・読み勝ち・読み負け
        gap_adv = [it["advice"] for it in sp.timeline_items(sr, res) if it["c"] == "gap"]
        self.assertTrue(any("ガードして Jinrai（弱） に確反" in a for a in gap_adv), gap_adv)
        summ = sp.side_summary(res["replay"], sr, 1)
        self.assertEqual([t["role"] for t in summ["train"] if t["type"] == "read"], ["stopped", "continued", "continued"])
        self.assertEqual([t for t in summ["train"] if t["type"] == "turn"], [])   # 止めた場面は「打ち返し」ではなく読み合いとして
        self.assertEqual(summ["read"], {"won": 1, "lost": 1})

    def test_target_combo_read(self):
        s = Sim()
        read_exchange(s, cont=641, press=True)
        read_exchange(s)
        res, _ = analyze_sim(s)
        reads = [e for e in res["sides"][0].events if e.read_kind]
        self.assertEqual([(e.read_kind, e.read_outcome) for e in reads], [("tc", "crushed"), ("tc", "waited")])
        self.assertIn("ターゲットコンボ", reads[0].read_note)

    def test_not_a_read(self):
        s = Sim()
        read_exchange(s, stop_plus=-2)            # 止めても相手有利の技: 続けてもただのフレームトラップ
        read_exchange(s, cont=700)
        evs = run(s)
        self.assertEqual([e for e in evs if e.read_kind], [])
        s = Sim()
        read_exchange(s, first=710)               # 必殺技からの派生は扱わない
        read_exchange(s, first=710, cont=700)
        self.assertEqual([e for e in run(s) if e.read_kind], [])

    def test_known_from_past_matches(self):
        with tempfile.TemporaryDirectory() as td:
            db = sp.LearnedDB(os.path.join(td, "learned.json"))
            p1 = os.path.join(td, "sf6punish_20261201_120000_a.json")
            read_exchange(read_exchange(Sim()), cont=700, press=True).save(p1)
            sp.analyze(p1, CFG, framedata={}, learned=db)
            sp.analyze(p1, CFG, framedata={}, learned=db)          # 同じ記録は2回数えない
            db.save()
            db = sp.LearnedDB(os.path.join(td, "learned.json"))
            self.assertEqual(db.read_conts(10), {640: {700: (1, "cancel")}})
            p2 = os.path.join(td, "sf6punish_20261201_121000_b.json")
            read_exchange(Sim()).save(p2)
            res = sp.analyze(p2, CFG, framedata={}, learned=db)
        [e] = [e for e in res["sides"][0].events if e.read_kind]
        self.assertEqual(e.read_outcome, "waited")
        self.assertIn("ほかの試合で 1 回", e.read_note)

    def test_training_list_read_item(self):
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "sf6punish_20261201_120000_test.json")
            s = Sim()
            read_exchange(s)
            read_exchange(s, cont=700, press=True)
            s.save(path)
            res = sp.analyze(path, CFG, framedata={})
            h = sp.MatchHistory(None)
            h.add(res, path, "r.html")
            data = sp.build_training_list(h, CFG, {})
            [it] = [it for it in data["items"] if it["type"] == "read"]
            self.assertEqual(it["opp_action_id"], 640)
            self.assertEqual(it["opp_choices"], {"stopped": 1, "continued": 1})
            self.assertEqual([f["action_id"] for f in it["followups"]], [700])
            self.assertEqual(it["answer"]["if_continued"], "guard")
            self.assertEqual(it["stats"]["missed"], 1)
            view = sp._training_view(it)
            self.assertIn("止めたら", view["ans"])
            self.assertIn("読み合い", sp.render_trends(h, CFG, {}))


REACT_NAMES = {650: "ATK_6MP", 651: "ATK_5LP", 700: "SPA_TEST_H"}


def slow_strike(s, aid=650, startup=26, blocked=False):
    """P2 が発生 startup F の技を出し、P1 は何もせずに食らう（ガードする）。"""
    s.p2_names = REACT_NAMES
    atk, me = s.p[1], s.p[0]
    s.step(10)
    atk.update(action_id=aid, action_frame=0, end_frame=40, act_st=ACT["ATCK"])
    s.step(startup - 1)
    atk["atk_x"] = 0.0
    if blocked:
        me.update(blockstun=15, hitstop=10, act_st=ACT["DEF"], action_id=50)
    else:
        me.update(hitstun=20, hitstop=8, act_st=ACT["DAMAGE"], action_id=60, hp=me["hp"] - 900)
    atk["hitstop"] = 10
    s.step(30)
    recover(s)


def blocked_special(s, length=70, hitstop=10, blockstun=15):
    """P2 の必殺技（length F）を P1 が 10F 目でガード。"""
    s.p2_names = REACT_NAMES
    atk, me = s.p[1], s.p[0]
    atk["hurt_x"] = atk["posX"] - 0.3
    s.step(10)
    atk.update(action_id=700, action_frame=0, end_frame=length, margin_frame=length, act_st=ACT["SPECIAL"])
    s.step(10)
    me.update(blockstun=blockstun, hitstop=hitstop, act_st=ACT["DEF"], action_id=50)
    atk["hitstop"] = hitstop
    s.step(length - 10)
    atk.update(act_st=ACT["FOOTWORK"], action_id=1)
    s.step(30)


class ReactionTest(unittest.TestCase):
    """見てから反応できた場面: 相手の技を見てから押しても間に合う技・確定するインパクト。"""

    def test_tiers(self):
        t = sp.reaction_tiers({})
        self.assertEqual(t, {"easy": 22, "ok": 18, "hard": 15, "very_hard": 13})
        self.assertEqual(sp.reaction_tiers({"reaction_frames": {"ok": 19}}, live=True),
                         {"easy": 24, "ok": 21, "hard": 17, "very_hard": 15})
        self.assertEqual([sp.reaction_tier(b, t) for b in (None, 12, 13, 14, 15, 18, 22)],
                         ["none", "none", "very_hard", "very_hard", "hard", "ok", "easy"])

    def test_strike_on_reaction(self):
        s = Sim()
        slow_strike(s, startup=26)                 # 発生 26F → 4F の技を 22F 以内に押せば先に当たる
        slow_strike(s, aid=651, startup=10)        # 発生 10F → 見てからは無理
        res, page = analyze_sim(s)
        sr = res["sides"][0]
        strikes = [r for r in sr.reactions if r.kind == "strike"]
        # 発生 26F の技は 26F 目に当たる → 4F の技は 21F 後までに押せば、その前に当たる
        self.assertEqual([(r.opp_action, r.budget, r.tier, r.best_startup, r.outcome) for r in strikes],
                         [(650, 21, "ok", 4, "missed"), (651, 5, "none", 4, "missed")])
        self.assertEqual(sp.reactions_shown(sr), [strikes[0]])
        self.assertIn("見てから反応できた場面", page)
        self.assertIn("21F 以内に", strikes[0].note)
        self.assertTrue(strikes[0].my_did.endswith("被弾"), strikes[0].my_did)
        items = [it for it in sp.timeline_items(sr, res) if it["c"] == "react"]
        self.assertEqual(len(items), 1)
        summ = sp.side_summary(res["replay"], sr, 1)
        [t] = [t for t in summ["train"] if t["type"] == "react"]
        self.assertEqual((t["opp_action"], t["window"], t["tier"], t["ok"]), (650, 21, "ok", False))

    def test_strike_uses_measured_reach(self):
        """実測した技があれば、対応する公式の技（目安のリーチ）では「見てから間に合う」と判定しない。"""
        s = Sim(dist=1.5)
        slow_strike(s, startup=26)
        res, _ = analyze_sim(s)
        rep = res["replay"]
        frames = rep.frames
        tiers = sp.reaction_tiers({})
        official = sp.PunishOption("しゃがみ強P", 4, 2.5, category="N")
        measured = sp.PunishOption("しゃがみ強P（実測）", 4, 0.5, category="N", learned=True,
                                   official_names=("しゃがみ強P",), reach_profile=(0.5,))
        for f in frames:   # 相手のやられ判定は中心から 0.3 前（自分の技は 0.5 しか届かない）
            if f.p[1].get("posX") is not None:
                f.p[1]["hurt_x"] = f.p[1]["posX"] - 0.3
        [r] = sp.find_strike_reactions(rep, frames, 0, [official], tiers)
        self.assertEqual((r.budget, r.best_startup), (21, 4))          # 目安のリーチ 2.5 なら届く
        [r] = sp.find_strike_reactions(rep, frames, 0, [official, measured], tiers)
        self.assertEqual((r.best, r.tier), (None, "none"))             # 実測では届かない
        other = sp.PunishOption("立ち弱P", 4, 2.5, category="N")       # 実測していない技は目安のまま使う
        [r] = sp.find_strike_reactions(rep, frames, 0, [official, measured, other], tiers)
        self.assertIn("立ち弱P", r.best)

    def test_strike_note_mentions_impact(self):
        """同じ相手の技を見てからインパクトでも確定するなら、技で止める場面の備考に書き添える。"""
        def ev(kind, st, budget, tier):
            r = sp.ReactEvent(kind, 0, 0, st, 90, 900, opp_move_name="花蝶扇", budget=budget, tier=tier,
                              best="立ち中K（8F）" if kind == "strike" else None)
            r.note = sp.react_note(r)
            return r
        strike, impact = ev("strike", 538, 23, "easy"), ev("impact", 538, 30, "easy")
        other, far = ev("strike", 700, 20, "ok"), ev("impact", 700, 10, "none")   # インパクトは見てからは無理
        sp.add_impact_notes([strike, impact, other, far])
        self.assertTrue(strike.note.endswith("。インパクトでも確定（余裕 30F・見てから余裕）"), strike.note)
        self.assertNotIn("インパクト", other.note)
        self.assertNotIn("でも確定", impact.note)

    def test_impact_two_fireballs_in_a_row(self):
        """飛び道具を2発続けて撃った場面: 2発目を1発目の続きとみなして、余裕Fを長く数えない。
        同じ action_id のまま撃ち直した（波動拳）ときと、別の action_id から始まる（豪波動拳の Full → Half → Full）ときの両方。"""
        names = {**REACT_NAMES, 701: "SPA_TEST_Full", 702: "SPA_TEST_Half"}

        def fireball(s, phases):
            atk = s.p[1]
            atk["hurt_x"] = atk["posX"] - 0.3
            for i, (aid, length, margin) in enumerate(phases):
                # margin = その動作の硬直が終わるF（豪波動拳の Full は技全体の長さを持ったまま、途中で Half に切り替わる）
                atk.update(action_id=aid, action_frame=0, end_frame=margin, margin_frame=margin, act_st=ACT["SPECIAL"])
                if i < len(phases) - 1:
                    s.step(length)
                    continue
                s.step(length - 28)
                atk["shot_x"] = atk["posX"] - 0.5   # 弾は出るが、自分までは届かない
                s.step(28)
                atk["shot_x"] = None

        for phases in ([(700, 40, 40)], [(701, 8, 40), (702, 32, 32)]):
            s = Sim(dist=2.0)
            s.p2_names = names
            s.step(10)
            fireball(s, phases)
            fireball(s, phases)                    # 出し終えてすぐ、もう1発
            s.p[1].update(act_st=ACT["FOOTWORK"], action_id=1)
            s.step(30)
            res, _ = analyze_sim(s)
            rep = res["replay"]
            evs = sp.find_impact_reactions(rep, rep.frames, 0, 2.4, sp.reaction_tiers({}))
            # 1発 40F の技に、発生 26F のインパクトが間に合うのは始まってから 14F まで（2発目の分を足して 50F 以上にはならない）
            self.assertEqual([r.budget for r in evs], [14, 14], phases)
            self.assertEqual([r.opp_cancel for r in evs], [False, False])

    def test_impact_on_reaction(self):
        s = Sim(dist=2.5)                          # 通常技は届かない（確反なし）がインパクトは届く距離
        blocked_special(s, length=70)              # ガードしたあと、まだ 40F 以上動けない → インパクト確定
        blocked_special(s, length=40)              # 硬直が短い → インパクトは間に合わない
        res, page = analyze_sim(s)
        sr = res["sides"][0]
        impacts = [r for r in sr.reactions if r.kind == "impact"]
        # 2 回目は、ガードする前（始まって 4F 以内）に押せばアーマーで受けて間に合うが、見てからは無理
        self.assertEqual([(r.hits_absorbed, r.tier) for r in impacts[1:]], [(1, "none")])
        [r] = [r for r in sp.reactions_shown(sr) if r.kind == "impact"]
        self.assertEqual((r.opp_action, r.tier, r.outcome, r.hits_absorbed), (700, "easy", "missed", 0))
        self.assertGreaterEqual(r.budget, 40)
        self.assertLess(r.contact_st, impacts[0].stage_timer + 70)
        self.assertIn("見てからインパクトが確定した", page)
        self.assertIn("インパクトを押せば確定", r.note)

    def test_impact_through_armor(self):
        s = Sim()
        # ガード後は相手が 2F 不利なだけ（確反なし）。ガードする前に押せば 1 発アーマーで受けて間に合う
        blocked_special(s, length=42, hitstop=5, blockstun=25)
        res, _ = analyze_sim(s)
        impacts = [r for r in res["sides"][0].reactions if r.kind == "impact"]
        self.assertEqual([(r.hits_absorbed, r.budget, r.tier) for r in impacts], [(1, 9, "none")])
        self.assertEqual([e.outcome for e in res["sides"][0].events if e.outcome in ("missed", "punished")], [])

    def test_impact_on_first_free_frame(self):
        """2中K → 中迅雷脚: キャンセルした必殺技が、ガード硬直の切れる最初のフレームに当たる（連続ガードに見えて 0F の隙間）。
        記録上は一度も動ける状態にならないが、そのフレームに出したインパクトは必殺技をアーマーで受けて、相手の硬直中に当たる。"""
        scene = zero_gap_scene
        s, budget = scene(length=70)
        evs = impacts_of(s)
        self.assertEqual([(r.budget, r.hits_absorbed, r.tier) for r in evs], [(budget, 1, sp.reaction_tier(budget, sp.reaction_tiers({})))])
        self.assertEqual(budget, 15)
        self.assertEqual(sp.reaction_tier(budget, sp.reaction_tiers({}, live=True)), "very_hard")   # オンラインでも出す
        s, _ = scene(length=30)                     # 相手の硬直が短い → 当たる前に動ける（確定しない）
        self.assertEqual(impacts_of(s), [])

    def test_impact_out_of_reach(self):
        s = Sim(dist=4.0)
        blocked_special(s, length=70)
        res, _ = analyze_sim(s)
        self.assertEqual([r for r in res["sides"][0].reactions if r.kind == "impact"], [])


def zero_gap_scene(length=70, lead=0, hit=False):
    """2中K（600）をガード → 中迅雷脚のような必殺技（700）にキャンセルして、ガード硬直が切れる最初のフレームに当てる
    （lead=1 なら 1F 早く当てる本当の連続ガード。hit=True ならそのフレームに P1 が食らう）。(Sim, キャンセルから当たるまでのF数)"""
    s = Sim(dist=1.5)
    s.p2_names = {**REACT_NAMES, 600: "ATK_2MK"}
    atk, me = s.p[1], s.p[0]
    atk["hurt_x"] = atk["posX"] - 0.3
    s.step(10)
    atk.update(action_id=600, action_frame=0, end_frame=28, margin_frame=28, act_st=ACT["ATCK"])
    s.step(6)
    me.update(blockstun=16, hitstop=9, act_st=ACT["DEF"], action_id=50)
    atk["hitstop"] = 9
    s.step(10)                              # ガード硬直が動き出したところでキャンセル（キャンセルから 15F 目に当たる）
    atk.update(action_id=700, action_frame=0, end_frame=length, margin_frame=length, act_st=ACT["SPECIAL"])
    while not (me["hitstop"] == 0 and me["blockstun"] == 1 + lead):
        s.step()
    start = s.t - (atk["action_frame"] - 1)
    s.step()                                # このフレームでガード硬直の残りが 1 → 次のフレームから動ける
    if hit:
        me.update(blockstun=0, hitstun=20, hitstop=10, act_st=ACT["DAMAGE"], hp=9000, action_id=60)
    else:
        me.update(blockstun=20, hitstop=10, act_st=ACT["DEF"], action_id=50)   # …その最初のフレームに必殺技が当たる
    atk.update(hitstop=10, atk_x=atk["posX"] - 1.0)
    hit_t = s.t + 1
    s.step(3)
    atk["atk_x"] = None
    s.step(length - atk["action_frame"])
    recover(s)
    return s, hit_t - start


def impacts_of(s, fd_of=None):
    """記録を保存して読み直し、P1 から見たインパクトの場面を返す（fd_of = 相手の技の公式データ）。"""
    with tempfile.TemporaryDirectory() as td:
        path = os.path.join(td, "sf6punish_20261201_120000_test.json")
        s.save(path)
        rep = sp.load_replay(path)
    out = []
    for _, frames in sorted(sp.split_rounds(rep).items()):
        out += sp.find_impact_reactions(rep, frames, 0, sp.IMPACT_REACH, sp.reaction_tiers({}), fd_of)
    return out


def boxed_special(s, length=40, box=(16, 22), box_x=-1.0):
    """P2 の必殺技。box の間だけ攻撃判定が P1 のやられ判定まで届くが、P1 は（当たらない位置で）食らわない。
    30F 目の2段目は P1 がガードする（ヒットストップ 5F・ガード硬直 3F）。"""
    s.p2_names = REACT_NAMES
    atk, me = s.p[1], s.p[0]
    atk["hurt_x"] = atk["posX"] - 0.3
    me["hurt_x"] = me["posX"] + 0.4
    s.step(10)
    atk.update(action_id=700, action_frame=0, end_frame=length, margin_frame=length, act_st=ACT["SPECIAL"])
    s.step(box[0])
    atk["atk_x"] = box_x
    s.step(box[1] - box[0])
    atk["atk_x"] = None
    s.step(30 - box[1])
    me.update(blockstun=3, hitstop=5, act_st=ACT["DEF"], action_id=50)
    atk["hitstop"] = 5
    s.step(length - 30)
    atk.update(act_st=ACT["FOOTWORK"], action_id=1)
    s.step(30)


class ZeroGapTest(unittest.TestCase):
    """ガード硬直が切れる最初のフレームに次の攻撃が当たる連携（隙間 0F）は、連続ガードとしてまとめずに区切る。"""

    def test_zero_gap_is_split(self):
        s, _ = zero_gap_scene(length=70)
        res, page = analyze_sim(s)
        evs = res["sides"][0].events
        z = [e for e in evs if e.gap_zero]
        self.assertEqual(len(z), 1)
        e = z[0]
        self.assertEqual((e.outcome, e.gap_frames, e.gap_outcome, e.blocked_action, e.next_action, e.gap_hit),
                         ("pressure", 0, "trap", 600, 700, False))
        self.assertIn("0F", e.note)
        later = [x for x in evs if x.stage_timer > e.stage_timer]
        self.assertEqual(len(later), 1)                     # 必殺技のガードは別の場面として、確反などを調べる
        self.assertEqual(later[0].stage_timer, e.gap_contact_st)
        self.assertEqual(later[0].blocked_action, 700)
        self.assertNotEqual(later[0].outcome, "pressure")

    def test_true_blockstring_still_merged(self):
        s, _ = zero_gap_scene(length=70, lead=1)            # 1F 早い = 本当の連続ガード
        res, _ = analyze_sim(s)
        evs = res["sides"][0].events
        self.assertEqual([e.gap_zero for e in evs], [False])
        self.assertEqual(evs[0].blocked_action, 700)

    def test_hit_in_zero_gap(self):
        s, _ = zero_gap_scene(length=70, hit=True)
        res, _ = analyze_sim(s)
        sr = res["sides"][0]
        z = [e for e in sr.events if e.gap_zero]
        self.assertEqual(len(z), 1)
        self.assertEqual((z[0].gap_frames, z[0].gap_hit, z[0].gap_outcome), (0, True, "trap"))
        d = [d for d in sr.damage_events if d.linked is z[0]]
        self.assertEqual([x.cause for x in d], ["gap_hit"])   # 「ガード中に崩された」ではない
        self.assertIn("0F", sp.damage_advice(d[0]))


class ImpactArmorTest(unittest.TestCase):
    """見てからインパクト: アーマーで受ける攻撃（押していたら当たっていた攻撃も）、アーマーブレイク、相手のアーマー、白ダメージ。"""

    def test_counts_hits_that_would_reach(self):
        s = Sim(dist=2.5)
        boxed_special(s)                           # 1段目は実際には当たっていないが、押していたらアーマーで受けていた
        [r] = impacts_of(s)
        self.assertEqual(r.hits_absorbed, 2)

    def test_armor_break(self):
        s = Sim(dist=2.5)
        boxed_special(s)
        self.assertEqual(impacts_of(s, lambda aid: {"armor_break": True}), [])
        self.assertEqual(len(impacts_of(s, lambda aid: {"damage": 1000})), 1)

    def test_white_damage_kills(self):
        s = Sim(dist=2.5)
        s.p[0]["hp"] = 900
        boxed_special(s)
        self.assertEqual(impacts_of(s, lambda aid: {"damage": 1000}), [])   # 受けた白ダメージで体力が無くなる
        self.assertEqual(len(impacts_of(s, lambda aid: {"damage": 800})), 1)

    def test_opponent_armor(self):
        s = Sim(dist=2.5)
        blocked_special(s, length=70)              # インパクトは相手の技の 60F 目過ぎに当たる
        self.assertEqual(len(impacts_of(s, lambda aid: {"armor": {"hits": 1}, "active": "10-40"})), 1)   # もうアーマーが無い
        self.assertEqual(impacts_of(s, lambda aid: {"armor": {"hits": 1}, "active": "10-75"}), [])
        # アーマーが 50F から → ガードする前に押して（1 発受けて）50F より前に当てる場合だけ（見てからは無理）
        [r] = impacts_of(s, lambda aid: {"armor": {"hits": 1, "from": 50, "to": 70}})
        self.assertEqual((r.hits_absorbed, r.tier), (1, "none"))
        self.assertLess(r.contact_st - r.stage_timer, 50)
        self.assertEqual(impacts_of(s, lambda aid: {"armor": {"hits": 1}}), [])   # 有効なFが分からなければ最後まであるとみなす

    def test_handled_with_another_move(self):
        s = Sim(dist=2.5)
        s.p2_names = REACT_NAMES
        atk, me = s.p[1], s.p[0]
        atk["hurt_x"] = atk["posX"] - 0.3
        s.step(10)
        atk.update(action_id=700, action_frame=0, end_frame=70, margin_frame=70, act_st=ACT["SPECIAL"])
        s.step(10)
        me.update(blockstun=15, hitstop=10, act_st=ACT["DEF"], action_id=50)
        atk["hitstop"] = 10
        s.step(35)                                 # 硬直が明けてから 10F 後に…
        me.update(act_st=ACT["ATCK"], action_id=300, action_frame=0)
        s.step(5)
        atk.update(hitstun=30, act_st=ACT["DAMAGE"], action_id=60, hp=atk["hp"] - 1000)   # 自分の技が当たって止めた
        me.update(combo_count=1)
        s.step(40)
        [r] = impacts_of(s)
        self.assertEqual(r.outcome, "handled")



class CleanupTest(unittest.TestCase):
    """レポート一覧の「N日より前」ボタン: 古い記録・レポート・録画だけを消す。"""

    def test_deletes_only_old_files(self):
        import time
        root = tempfile.mkdtemp()
        rdir, data = os.path.join(root, "reports"), os.path.join(root, "data")
        vdir = os.path.join(rdir, "videos")
        for d in (rdir, data, vdir):
            os.makedirs(d)
        now = time.time()

        def mk(path, days):
            with open(path, "wb") as f:
                f.write(b"x" * 100)
            os.utime(path, (now - days * 86400, now - days * 86400))
            return os.path.basename(path)

        old = {mk(os.path.join(data, "sf6punish_20261201_100000_A.json"), 8),
               mk(os.path.join(rdir, "sf6punish_20261201_100000_A.html"), 8),
               mk(os.path.join(vdir, "20261201_100000_1.json"), 8),
               mk(os.path.join(vdir, "20261201_100000_1_c01.mp4"), 8)}
        keep = {mk(os.path.join(data, "sf6punish_20261215_100000_B.json"), 1),
                mk(os.path.join(data, "sf6punish_settings.json"), 30),
                mk(os.path.join(rdir, sp.TRAINING_FILE), 30),
                mk(os.path.join(vdir, "20261201_090000_9.mkv"), 8)}
        srv = sp.start_server(rdir, data, {}, 0)
        try:
            base = f"http://127.0.0.1:{srv.server_address[1]}"
            self.assertIn("data-days=7", urllib.request.urlopen(base + "/").read().decode("utf-8"))
            preview = json.loads(urllib.request.urlopen(base + "/api/cleanup?days=7").read())
            self.assertEqual(preview["counts"], {"capture": 1, "report": 1, "video": 2})
            self.assertEqual(len(os.listdir(vdir)), 3)  # 数えるだけでは消さない
            req = urllib.request.Request(base + "/api/cleanup", data=json.dumps({"days": 4}).encode(),
                                         headers={"Content-Type": "application/json"}, method="POST")
            with self.assertRaises(urllib.error.HTTPError):
                urllib.request.urlopen(req)
            req = urllib.request.Request(base + "/api/cleanup", data=json.dumps({"days": 7}).encode(),
                                         headers={"Content-Type": "application/json"}, method="POST")
            self.assertEqual(json.loads(urllib.request.urlopen(req).read())["total"], 4)
        finally:
            srv.shutdown()
            srv.server_close()
        left = set(os.listdir(data)) | set(os.listdir(rdir)) | set(os.listdir(vdir))
        self.assertFalse(old & left)
        self.assertTrue(keep <= left)


def reversal_scene(blocked=True, pc=True, observed=None):
    """P1 が無敵技（800）を出し、P2 がガード（blocked=False なら空振り）。P1 の硬直に P2 の技が当たる（pc = パニッシュカウンター）。
    observed = (ドライブの減り, 無敵か): 技名からは分からない技として、記録のゲージ・やられ判定だけを用意する。"""
    s = Sim(dist=1.0)
    me, opp = s.p[0], s.p[1]
    if observed:
        me.update(drive=60000, hurt_x=-0.2, thurt_x=-0.3)
    s.step(5)
    me.update(action_id=800, action_frame=0, end_frame=60, margin_frame=60, act_st=ACT["SPECIAL"])
    if observed and observed[1]:
        me.update(hurt_x=None, thurt_x=None)
    s.step(1)
    if observed:
        me["drive"] -= observed[0]
    s.step(4)
    if observed:
        me.update(atk_x=0.4, hurt_x=-0.2, thurt_x=-0.3)
    s.step(1)
    me["atk_x"] = None
    if blocked:
        opp.update(blockstun=20, hitstop=10, act_st=ACT["DEF"], action_id=50)
        me["hitstop"] = 10
    s.step(32)
    opp.update(act_st=ACT["ATCK"], action_id=601, action_frame=0, blockstun=0)
    s.step(3)
    me.update(hitstun=20, act_st=ACT["DAMAGE"], counter_fw=1 if pc else 0, hp=8000)
    opp.update(combo_count=1, combo_damage=2000)
    s.step(3)
    me["counter_fw"] = 0
    s.step(25)
    recover(s)
    with tempfile.TemporaryDirectory() as td:
        path = os.path.join(td, "sf6punish_20261201_120000_test.json")
        s.save(path)
        rep = sp.load_replay(path)
    frames = next(iter(sp.split_rounds(rep).values()))
    if observed:
        return sp.find_damage_events(rep, frames, 0, lambda aids: None, lambda aid: "必殺技#3")
    return sp.find_damage_events(rep, frames, 0, lambda aids: "OD 昇龍拳" if 800 in aids else None)


class ReversalPunishedTest(unittest.TestCase):
    """無敵技・当て身の硬直にパニッシュカウンターを食らった被弾は「パナし行動を狩られた」。"""

    def test_blocked_reversal(self):
        d = reversal_scene()
        self.assertEqual([(x.cause, x.reversal_move, x.my_whiffed) for x in d], [("reversal_punished", "OD 昇龍拳", False)])
        self.assertIn("OD 昇龍拳", sp.damage_advice(d[0]))   # 既存の判定に結び付かなくても、取るべき行動を出す

    def test_observed_reversal(self):
        # 技名から分からなくても、OD 分のドライブが減って攻撃判定まで無敵なら「パナし行動を狩られた」
        [d] = reversal_scene(observed=(20000, True))
        self.assertEqual(d.cause, "reversal_punished")
        self.assertIn("必殺技#3", d.reversal_move)
        self.assertIn("記録から判定", d.reversal_move)
        self.assertNotEqual(reversal_scene(observed=(0, True))[0].cause, "reversal_punished")       # ゲージを使っていない
        self.assertNotEqual(reversal_scene(observed=(20000, False))[0].cause, "reversal_punished")  # 無敵が無い OD 技

    def test_whiffed_reversal(self):
        d = reversal_scene(blocked=False)
        self.assertEqual([(x.cause, x.my_whiffed) for x in d], [("reversal_punished", True)])

    def test_needs_punish_counter(self):
        d = reversal_scene(pc=False)
        self.assertEqual(len(d), 1)
        self.assertNotEqual(d[0].cause, "reversal_punished")

    def test_kept_when_linked(self):
        d = reversal_scene()[0]
        ev = sp.BlockEvent(defender=1, round=d.round, round_timer=None, stage_timer=d.stage_timer - 30,
                           attacker_action=800, attacker_action_frame=0, distance=None, advantage=-30,
                           advantage_source="observed", outcome="punished")
        ev.atk_outcome = "punished"
        sp.link_damage_events([d], [], [ev])
        self.assertIs(d.linked, ev)                 # 確反を取られた場面と同じ場面として結び付けるが、
        self.assertEqual(d.cause, "reversal_punished")   # 原因は分けて数える

    def test_families(self):
        class Namer:
            def official(self, aid):
                return {1: "弱 昇龍拳", 2: "OD 昇龍拳", 3: "弱 竜巻旋風脚", 4: "OD 竜巻旋風脚", 7: "SA2 真波掌撃（Lv1）", 8: "SA2 真波掌撃（Lv2）"}.get(aid)
        internal = {1: "SPA_SYORYU_L", 2: "SPA_SYORYU_OD", 3: "SPA_TATSUMAKI_L", 4: "SPA_TATSUMAKI_OD", 5: "SPA_SYORYU_END", 6: "SPA_SYORYU_START",
                    7: "SA2_HASHO_LV1", 8: "SA2_HASHO_LV2"}
        fd = {"弱 昇龍拳": {"name": "弱 昇龍拳", "cat": "S", "invuln": ["anti_air"]},
              "OD 昇龍拳": {"name": "OD 昇龍拳", "cat": "S", "resource": "OD", "invuln": ["full"]},
              "弱 竜巻旋風脚": {"name": "弱 竜巻旋風脚", "cat": "S"},
              "OD 竜巻旋風脚": {"name": "OD 竜巻旋風脚", "cat": "S", "resource": "OD", "invuln": ["full"]},
              "SA2 真波掌撃（Lv1）": {"name": "SA2 真波掌撃（Lv1）", "cat": "A", "resource": "SA2", "invuln": ["full"]},
              "SA2 真波掌撃（Lv2）": {"name": "SA2 真波掌撃（Lv2）", "cat": "A", "invuln": ["full"]}}
        fam = sp._invuln_families(internal, Namer(), fd)
        # 昇龍拳・竜巻はゲージを使わない（パナしでない）強さがあるので系統では補わない
        self.assertEqual(fam, {"SA2_HASHO": "SA2 真波掌撃（Lv1）"})

    def test_parse_notes(self):
        sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
        from build_framedata import parse_notes
        self.assertEqual(parse_notes("1-10F 完全無敵 9-24F,33-74F 空中判定"), {"invuln": ["full"]})
        self.assertEqual(parse_notes("1-9F 空中判定の打撃・空弾属性に対して無敵 5-11F 飛び道具無敵 9-51F 空中判定"),
                         {"invuln": ["anti_air", "projectile"]})
        self.assertEqual(parse_notes("1-9F 打撃・投げに対して無敵 最低保障ダメージ30％"), {"invuln": ["strike", "throw"]})
        self.assertEqual(parse_notes("1-18F完全無敵"), {"invuln": ["full"]})
        self.assertEqual(parse_notes("（パリィを継続した場合は無敵にならない）"), {})
        self.assertEqual(parse_notes("動作中常に被パニッシュカウンター判定"), {})
        self.assertEqual(parse_notes("", "スクトゥム(当身派生版)"), {"counter": True})
        self.assertEqual(parse_notes("1-8F 打撃/投げに対して無敵"), {"invuln": ["strike", "throw"]})
        self.assertEqual(parse_notes("11-24F 足元無敵、投げ無敵 9-21F 空中判定"), {"invuln": ["low", "throw"]})
        self.assertEqual(parse_notes("8-15F足元無敵"), {"invuln": ["low"]})
        self.assertEqual(parse_notes("ヒット時のみ20-40F 完全無敵"), {})   # 当たったときだけの無敵

    def test_phase_across_move_parts(self):
        # 空振りした技が途中で別の動作に切り替わる（しゃがみ中P の空振り・昇龍拳の着地など）: 技の始まりから見て「空振りの硬直」
        def fr(i, aid, af, atk=False):
            return sp.Frame(stage_timer=i, round=0, round_timer=99, fight_st=0,
                            p=({"action_id": aid, "action_frame": af, "atk_x": 1.0 if atk else None}, {"action_id": 1, "action_frame": i}))
        frames = [fr(i, 623, i, atk=5 <= i <= 7) for i in range(10)] + [fr(i, 624, i) for i in range(10, 17)] + [fr(17, 253, 0)]
        self.assertEqual(sp._my_action_phase(frames, 17, 0), ("startup", False))          # 切り替わった後だけを見ると出始めに見える
        self.assertEqual(sp._my_action_phase(frames, 17, 0, 0), ("recovery", True))

    def test_reversal_move_kinds(self):
        self.assertTrue(sp._is_reversal_move({"name": "OD スクリューパイル", "cat": "S", "resource": "OD", "invuln": ["throw"]}))
        self.assertTrue(sp._is_reversal_move({"name": "OD スクトゥム(当身派生版)", "cat": "S", "counter": True}))
        self.assertTrue(sp._is_reversal_move({"name": "【気流強化】 OD イーグル・スパイク", "cat": "S", "invuln": ["projectile"]}))
        self.assertTrue(sp._is_reversal_move({"name": "SA3 真・昇龍拳", "cat": "A", "resource": "SA3", "invuln": ["full"]}))
        self.assertTrue(sp._is_reversal_move({"name": "SA2 真波掌撃（Lv2）", "cat": "A", "invuln": ["full"]}))   # 表にゲージが無い段階
        self.assertFalse(sp._is_reversal_move({"name": "OD 旋風脚", "cat": "S", "resource": "OD", "invuln": ["low"]}))   # 足元無敵はパナす技ではない
        # ゲージを使わない技は、無敵・当て身があってもパナしにしない
        self.assertFalse(sp._is_reversal_move({"name": "強 昇龍拳", "cat": "S", "invuln": ["anti_air", "projectile"]}))
        self.assertFalse(sp._is_reversal_move({"name": "スクトゥム(当身派生版)", "cat": "S", "counter": True}))
        self.assertFalse(sp._is_reversal_move({"name": "リバーススピンキック", "cat": "U", "invuln": ["low", "throw"]}))
        self.assertFalse(sp._is_reversal_move({"name": "ODなし", "cat": "S", "invuln": ["full"]}))
        self.assertFalse(sp._is_reversal_move({}))


GETUP_ST = 40   # 起き上がり（テスト用の act_st 番号）


def tech_scene(delay=0, wake=False, whiff=True, other_move=False):
    """P1 がガード（wake=True なら起き上がり）の後、delay F 遅らせて通常投げ（NGS）を出す。投げが空振りして、硬直に P2 の技が当たる。"""
    s = Sim(dist=1.0)
    me, opp = s.p[0], s.p[1]
    s.step(5)
    if wake:
        me.update(act_st=GETUP_ST, action_id=70, action_frame=0)
        s.step(20)
    else:
        me.update(blockstun=12, hitstop=0, act_st=ACT["DEF"], action_id=50)
        opp.update(act_st=ACT["ATCK"], action_id=600, action_frame=0, atk_x=0.5)
        s.step(12)
        me["blockstun"] = 1
        s.step(1)
        opp.update(atk_x=None)
    me.update(blockstun=0, act_st=ACT["FOOTWORK"], action_id=1, action_frame=0)
    if other_move:
        me.update(act_st=ACT["ATCK"], action_id=610, action_frame=0)
        s.step(2)
        me.update(act_st=ACT["FOOTWORK"], action_id=1, action_frame=0)
    if delay:
        s.step(delay)
    me.update(act_st=ACT["ATCK"], action_id=900, action_frame=0)
    s.step(4)
    me["thr_x"] = 0.8
    s.step(3)
    me["thr_x"] = None
    s.step(6 if whiff else 0)
    opp.update(act_st=ACT["ATCK"], action_id=601, action_frame=0)
    s.step(2)
    me.update(hitstun=20, act_st=ACT["DAMAGE"], counter_fw=1, hp=8000)
    opp.update(combo_count=1, combo_damage=2000)
    s.step(3)
    me["counter_fw"] = 0
    s.step(25)
    recover(s)
    with tempfile.TemporaryDirectory() as td:
        path = os.path.join(td, "sf6punish_20261201_120000_test.json")
        s.save(path)
        rep = sp.load_replay(path)
    rep.act_st_names[GETUP_ST] = "GETUP"
    rep.info["move_names"] = {"p1": {"0900": "NGS", "0610": "NMA_5LP"}}
    frames = next(iter(sp.split_rounds(rep).values()))
    return sp.find_damage_events(rep, frames, 0)


DASH_ST, JUMP_ST, UKEMI_ST, CATCH_ST, PARRY_ST, NOKI_ST = 41, 42, 43, 44, 45, 46   # テスト用の act_st 番号


def oki_scene(adv=2, my=None, my_at=0, startup=5, opp=None, opp_at=0, hit=None, hit_at=None, wake=False, dist=1.0,
              crouch_guard=False, blocked_at=None, cancel=False, fd=None, after_hit=False, options=None, knockdown_dash=False, rush=False):
    """P1（自分）が P2 にガードさせて adv F 有利（wake=True なら P2 の起き上がり）。t = 0 が P2 の動ける最初のフレーム。
    my = None / "strike" / "throw" / "backstep" を my_at に出す（打撃は発生 startup）。
    opp = None / "mash" / "tech"（通常投げ）/ "reversal" / "jump" を opp_at に出す。
    hit = "opp"（P2 が被弾）/ "me"（P1 が被弾）/ "grab_tech"（P2 を掴んだが投げ抜けされた）を hit_at に。
    blocked_at = P2 が P1 の打撃をガードしたフレーム。after_hit = ガードではなく攻撃を当てて有利（ダウンなし）。"""
    s = Sim(dist=dist)
    me, op = s.p
    s.step(5)
    if wake and knockdown_dash:   # 技を当ててダウンさせ、技の硬直が切れた瞬間に前ダッシュ → 少し動ける状態 → 相手が起きる
        me.update(act_st=ACT["ATCK"], action_id=610, action_frame=0, margin_frame=10, atk_x=0.3)
        op.update(hitstun=5, act_st=ACT["DAMAGE"], action_id=55)
        s.step(1)
        me["atk_x"] = None
        s.step(4)
        op.update(act_st=GETUP_ST, action_id=70, hitstun=0)
        s.step(5)
        me.update(act_st=DASH_ST, action_id=31)
        s.step(15)
        me.update(act_st=ACT["FOOTWORK"], action_id=1)
        if knockdown_dash == "backstep":   # ダッシュの後、相手が起きる前にバックステップ
            s.step(1)
            me.update(act_st=NOKI_ST, action_id=30)
            s.step(14)
        else:
            s.step(15)
    elif wake:
        op.update(act_st=GETUP_ST, action_id=70)
        s.step(40)
    else:
        me.update(act_st=ACT["ATCK"], action_id=610, action_frame=0, margin_frame=30 if cancel else 12 - adv, atk_x=0.3)   # cancel: 硬直が残っているうちに次の技
        if after_hit:
            op.update(hitstun=12, act_st=ACT["DAMAGE"], action_id=55)
        else:
            op.update(blockstun=12, act_st=ACT["DEF"], action_id=50)
        s.step(1)
        me["atk_x"] = None
        s.step(11 - adv)
        if cancel:
            me.update(act_st=ACT["SPECIAL"], action_id=620, action_frame=0)   # 硬直からキャンセルで続けた
        else:
            me.update(act_st=ACT["FOOTWORK"], action_id=1)
    for t in range(-adv, 45):
        if (wake or after_hit) and t == 0:
            op.update(act_st=ACT["FOOTWORK"], action_id=1)
        if crouch_guard and t >= 0 and hit != "opp" or (crouch_guard and hit_at is not None and 0 <= t < hit_at):
            op.update(act_st=ACT["DEF"], action_id=51)
        if my == "strike" and t == my_at:
            me.update(act_st=ACT["ATCK"], action_id=611, action_frame=0)
        if my == "strike" and t == my_at + startup - 1:
            me["atk_x"] = 0.3
        if my == "strike" and t == my_at + startup:
            me["atk_x"] = None
        if my == "throw" and t == my_at:
            me.update(act_st=ACT["ATCK"], action_id=900, action_frame=0)
        if my == "throw" and my_at + 4 <= t <= my_at + 6:
            me["thr_x"] = 0.3
        if my == "throw" and t == my_at + 7:
            me["thr_x"] = None
        if my == "dash_strike" and t == my_at:   # 前ダッシュ 15F で近づいてから打撃
            me.update(act_st=DASH_ST, action_id=31)
        if my == "dash_strike" and t == my_at + 15:
            me.update(act_st=ACT["ATCK"], action_id=611, action_frame=0)
        if my == "dash_strike" and t == my_at + 15 + startup - 1:
            me["atk_x"] = 0.3
        if my == "dash_strike" and t == my_at + 15 + startup:
            me["atk_x"] = None
        if my == "backstep" and t == my_at:
            me.update(act_st=DASH_ST, action_id=30)
        if opp and t == opp_at:
            aid = {"mash": 700, "tech": 901, "reversal": 702, "jump": 703, "parry": 704}[opp]
            op.update(act_st={"jump": JUMP_ST, "parry": PARRY_ST}.get(opp, ACT["ATCK"]), action_id=aid, action_frame=0,
                      posY=1.0 if opp == "jump" else 0.0)
            if opp == "parry":
                op["blockstun"] = 17   # 重ねた打撃をパリィで受け止めた
        if blocked_at is not None and t == blocked_at:
            op.update(blockstun=10, act_st=ACT["DEF"], action_id=50)
        if hit == "opp" and t == hit_at:
            op.update(hitstun=20, act_st=ACT["DAMAGE"], hp=8500, posY=0.0)
            me.update(combo_count=1, combo_damage=1500)
        if hit == "grab_tech" and t == hit_at:
            me.update(act_st=CATCH_ST, action_id=910, thr_x=None)
            op.update(act_st=ACT["HOLD"], action_id=60)
        if hit == "grab_tech" and t == hit_at + 5:
            me.update(act_st=UKEMI_ST, action_id=911)
            op.update(act_st=UKEMI_ST, action_id=61)
        if hit == "grab_tech" and t == hit_at + 25:
            me.update(act_st=ACT["FOOTWORK"], action_id=1)
            op.update(act_st=ACT["FOOTWORK"], action_id=1)
        if hit == "me" and t == hit_at:
            me.update(hitstun=20, act_st=ACT["DAMAGE"], hp=8200, atk_x=None)
            op.update(combo_count=1, combo_damage=1800)
        if my == "strike" and t == my_at + startup + 10 and hit != "me":
            me.update(act_st=ACT["FOOTWORK"], action_id=1)
        s.step(1)
    recover(s)
    with tempfile.TemporaryDirectory() as td:
        path = os.path.join(td, "sf6punish_20261201_120000_test.json")
        s.save(path)
        rep = sp.load_replay(path)
    rep.act_st_names.update({GETUP_ST: "GETUP", DASH_ST: "DASH", JUMP_ST: "JUMP", UKEMI_ST: "UKEMI", CATCH_ST: "CATCH", PARRY_ST: "PARRY", NOKI_ST: "NOKI"})
    rep.info["move_names"] = {"p1": {"0900": "NGS", "0610": "ATK_5MP", "0611": "ATK_2MK", "0620": "ATK_CTA_DASH" if rush else "SPA_TEST", "0030": "BAS_DASH_B", "0031": "BAS_DASH_F"},
                              "p2": {"0901": "NGS", "0700": "ATK_5LP", "0702": "SPA_SYORYU", "0703": "BAS_JUMP",
                                     "0704": "DPA_M", "0050": "5030_DRD_STD_M_START", "0051": "5090_DRD_CRH_H_START"}}
    frames = next(iter(sp.split_rounds(rep).values()))
    fd_of = (lambda aid: fd if aid == 702 else None) if fd else None
    return sp.find_oki_events(rep, frames, 0, fd_of=fd_of, startup_of=lambda aid: startup, options=options)


class OkiTest(unittest.TestCase):
    """密着有利の攻め: 場面・自分の行動・相手の行動・結果。"""

    def test_meaty_vs_delayed_strike(self):
        [e] = oki_scene(adv=2, my="strike", my_at=-2, startup=5, hit="opp", hit_at=2)   # 5F 技を有利 2F で: 3F 目に届く
        self.assertEqual((e.start, e.advantage, e.my_action, e.arrival, e.result), ("guard", 2, "strike", 2, "success"))
        self.assertEqual(e.damage, 1500)
        [e] = oki_scene(adv=2, my="strike", my_at=-2, startup=6, hit="opp", hit_at=3)   # 6F 技: 相手の 4F と同時（重ね）
        self.assertEqual(e.my_action, "strike")
        [e] = oki_scene(adv=2, my="strike", my_at=1, startup=5, hit="opp", hit_at=5)    # 遅らせて出した: 5F 目に届く
        self.assertEqual((e.my_action, e.arrival), ("delay_strike", 5))

    def test_needs_advantage_and_range(self):
        self.assertEqual(oki_scene(adv=1, my="strike", my_at=-1, hit="opp", hit_at=3), [])
        self.assertEqual(oki_scene(adv=3, my="strike", my_at=0, dist=2.5), [])

    def test_dash_after_knockdown(self):
        # ダウンさせた技の硬直が切れた瞬間に前ダッシュ → 少し動ける状態で相手が起きた: 有利はダッシュを始める前から数える
        [e] = oki_scene(wake=True, knockdown_dash=True)
        self.assertEqual((e.start, e.advantage), ("wakeup", 32))
        # ダッシュ → バックステップ中に相手が起きた: バックステップも通り抜けて数える
        [e] = oki_scene(wake=True, knockdown_dash="backstep")
        self.assertEqual((e.start, e.advantage, e.my_action), ("wakeup", 32, "backstep"))

    def test_too_early_meaty(self):
        # 相手が起きる前に打撃を出し終えて、起きたときまだ硬直中: 「早すぎた重ね」（有利はマイナス）
        [e] = oki_scene(wake=True, adv=14, my="strike", my_at=-12, startup=4)
        self.assertEqual((e.start, e.my_action, e.advantage, e.result), ("wakeup", "early", -2, "fail"))
        self.assertIn("-2F", sp._oki_adv_text(e))
        [e] = oki_scene(wake=True, adv=14, my="strike", my_at=-12, startup=4, opp="mash", opp_at=0, hit="me", hit_at=1)
        self.assertEqual((e.my_action, e.opp_action, e.result, e.hit_reason), ("early", "mash", "hit", "early"))
        # 起き攻めでなければ数えない（ガード明けの空振りは有利ではない）
        self.assertEqual([x for x in oki_scene(adv=2, cancel=False) if x.my_action == "early"], [])

    def test_rush_cancel_then_throw(self):
        # ガードさせた技をドライブラッシュでキャンセル → 投げ: ラッシュを終えて投げを押したところから動けた（有利 3F）
        [e] = oki_scene(adv=4, cancel=True, rush=True, my="throw", my_at=-2)
        self.assertEqual((e.start, e.my_action, e.advantage), ("guard", "throw", 3))
        # ラッシュではない技でキャンセルしたまま（連携の途中）は数えない
        self.assertEqual(oki_scene(adv=4, cancel=True, my="throw", my_at=-2), [])

    def test_meaty_ending_just_before_wakeup_is_early(self):
        # 攻撃判定が相手の動ける 1F 前で消えた（起き上がりの動作中に空振り）: 早すぎた重ね
        [e] = oki_scene(wake=True, adv=6, my="strike", my_at=-4, startup=4)
        self.assertEqual(e.my_action, "early")
        [e] = oki_scene(wake=True, adv=6, my="strike", my_at=-3, startup=4)   # 動ける最初のフレームに判定がある: 重ね
        self.assertEqual(e.my_action, "strike")
        # 起きる前に空振りした技の硬直が、相手の動ける 1F 前に切れた（有利を使い切った）: 早すぎた重ね（+1F）
        [e] = oki_scene(wake=True, adv=20, my="strike", my_at=-15, startup=4)
        self.assertEqual((e.my_action, e.advantage), ("early", 1))
        [e] = oki_scene(wake=True, adv=20, my="strike", my_at=-16, startup=4)   # 2F 残っていれば、そこからの攻め
        self.assertEqual((e.my_action, e.advantage), ("wait", 2))

    def test_observed_reversal(self):
        # 技名から公式データが引けなくても、ドライブゲージが OD 分減って攻撃判定が出るまでやられ判定が無ければ無敵技
        from types import SimpleNamespace as NS
        def fr(drive, hurt, thurt, atk=None):
            return NS(p=[{"drive": drive, "super": 0, "hurt_x": hurt, "thurt_x": thurt, "atk_x": atk, "shot_x": None}, {}])
        frames = [fr(45000, 0.3, 0.3)] * 5 + [fr(45000, None, None), fr(25000, None, None), fr(25000, None, None),
                                              fr(25000, None, None, atk=0.5), fr(25000, 0.3, 0.3, atk=0.5)]
        self.assertEqual(sp._observed_reversal(frames, 5, 0), (True, {"full"}))
        frames2 = [fr(45000, 0.3, 0.3)] * 5 + [fr(45000, None, 0.3), fr(45000, None, 0.3), fr(45000, None, 0.3, atk=0.5)]
        self.assertEqual(sp._observed_reversal(frames2, 5, 0), (False, {"strike"}))   # ゲージを使わない（暴れ）
        frames3 = [fr(45000, None, None)] * 5 + [fr(45000, None, None), fr(25000, None, None), fr(25000, None, None, atk=0.5)]
        self.assertEqual(sp._observed_reversal(frames3, 5, 0), (True, set()))   # やられ判定を記録していない: 無敵は分からない

    def test_wakeup_parry(self):
        e = oki_scene(wake=True, my="strike", my_at=-2, startup=3, opp="parry", opp_at=0)[0]
        self.assertEqual((e.my_action, e.opp_action), ("strike", "parry"))

    def test_okizeme_outside_throw_range(self):
        # ダウン後の起き攻めは、投げが届かない距離でも記録する（ダッシュで近づいてからの打撃も見る）
        [e] = oki_scene(wake=True, dist=2.5)
        self.assertEqual((e.start, e.close, e.my_action), ("wakeup", False, "wait"))
        self.assertIn("投げ間合いの外", sp._oki_start_text(e))
        [e] = oki_scene(wake=True, dist=2.5, my="dash_strike", my_at=0, startup=5, hit="opp", hit_at=19)
        self.assertEqual((e.my_action, e.my_delay, e.result), ("delay_strike", 15, "success"))   # 10F を過ぎてもダッシュの後の行動を見る
        [e] = oki_scene(wake=True, dist=1.0)
        self.assertTrue(e.close)
        self.assertEqual(sp._oki_start_text(e), "起き攻め")
        self.assertEqual(oki_scene(adv=3, cancel=True), [])   # キャンセルで続けた連携の途中は場面にしない

    def test_tech_kinds(self):
        [e] = oki_scene(adv=3, opp="tech", opp_at=0)
        self.assertEqual((e.my_action, e.opp_action, e.result), ("wait", "tech", "fail"))
        [e] = oki_scene(adv=3, opp="tech", opp_at=3)
        self.assertEqual((e.opp_action, e.opp_delay), ("delay_tech", 3))

    def test_teched_after_grab_is_not_success(self):
        # 掴んだ（相手が HOLD）が投げ抜けされた: ダメージなし。相手の行動は投げ抜け（抜けの入力が遅ければ遅らせ投げ抜け）
        [e] = oki_scene(wake=True, my="throw", my_at=-2, hit="grab_tech", hit_at=5)
        self.assertEqual((e.my_action, e.opp_action, e.result, e.damage), ("throw", "delay_tech", "fail", None))
        [e] = oki_scene(wake=True, my="throw", my_at=-2, opp="tech", opp_at=0, hit="grab_tech", hit_at=5)
        self.assertEqual((e.opp_action, e.opp_delay, e.result), ("tech", 0, "fail"))

    def test_combo_advantage_is_not_oki(self):
        # 攻撃を当てて +8F（ダウンなし）: 8F 以内の発生で届く技があればコンボがつながる有利なので数えない
        jab = sp.PunishOption("立ち弱P", 4, 2.0)
        self.assertEqual(oki_scene(adv=8, after_hit=True, options=[jab]), [])
        [e] = oki_scene(adv=8, after_hit=True, options=[sp.PunishOption("遠い技", 4, 0.5), sp.PunishOption("遅い技", 9, 2.0)])
        self.assertEqual((e.start, e.advantage), ("other", 8))
        [e] = oki_scene(adv=3, after_hit=True, options=[jab])   # 3F 有利では 4F 技もつながらない
        self.assertEqual(e.advantage, 3)
        [e] = oki_scene(adv=8, options=[jab])   # ガードさせた有利は数える
        self.assertEqual(e.start, "guard")

    def test_crouch_guard_names(self):
        for n in ("5090_DRD_CRH_H_START", "DRD_CL_ST", "DRD_CM", "DRD_DM", "GRD_DL_ST", "GRD_CRH_ZUSA"):
            self.assertTrue(sp._CROUCH_GUARD_RE.search(n), n)
        for n in ("5030_DRD_STD_M_START", "DRD_MM", "DRD_HL_ST", "DRD_LM", "GRD_HH"):
            self.assertFalse(sp._CROUCH_GUARD_RE.search(n), n)

    def test_shimmy_success(self):
        [e] = oki_scene(adv=3, opp="tech", opp_at=3, hit="opp", hit_at=14)   # 下がって、遅らせ投げ抜けの空振りに反撃
        self.assertEqual((e.my_action, e.opp_action, e.result), ("wait", "delay_tech", "success"))
        self.assertTrue(sp.oki_beats(e))

    def test_reversal_invuln_not_covering(self):
        # 投げ無敵だけの OD 技に地上の打撃を重ねた: 無敵が効かない攻め（それでも負けたら「相手の無敵技」で被弾）
        [e] = oki_scene(adv=3, my="strike", my_at=-3, startup=6, opp="reversal", opp_at=0, hit="me", hit_at=3,
                        fd={"name": "OD テスト", "cat": "S", "resource": "OD", "invuln": ["throw"]})
        self.assertEqual((e.opp_action, e.invuln_ok, e.result, e.hit_reason), ("reversal", False, "hit", "reversal"))
        [e] = oki_scene(adv=3, my="strike", my_at=-3, startup=6, opp="reversal", opp_at=0, hit="me", hit_at=3,
                        fd={"name": "OD 昇龍拳", "cat": "S", "resource": "OD", "invuln": ["full"]})
        self.assertTrue(e.invuln_ok)
        # ゲージを使わない昇龍拳は、無敵があってもパナしと同じく無敵技にしない（暴れ）
        [e] = oki_scene(adv=3, my="strike", my_at=-3, startup=6, opp="reversal", opp_at=0, hit="me", hit_at=3,
                        fd={"name": "強 昇龍拳", "cat": "S", "invuln": ["anti_air", "projectile"]})
        self.assertEqual((e.opp_action, e.invuln_ok, e.hit_reason), ("mash", None, "other"))

    def test_delayed_strike_beaten_by_mash(self):
        [e] = oki_scene(adv=2, my="strike", my_at=2, startup=5, opp="mash", opp_at=0, hit="me", hit_at=3)
        self.assertEqual((e.my_action, e.opp_action, e.result, e.hit_reason), ("delay_strike", "mash", "hit", "delay_mashed"))
        self.assertEqual(e.damage, 1800)

    def test_wakeup_and_throw(self):
        [e] = oki_scene(wake=True, my="throw", my_at=0, hit="opp", hit_at=5)
        self.assertEqual((e.start, e.my_action, e.opp_action, e.result), ("wakeup", "throw", "guard", "success"))

    def test_overhead_on_crouch_guard(self):
        [e] = oki_scene(adv=3, my="strike", my_at=0, startup=5, hit="opp", hit_at=4, crouch_guard=True)
        self.assertEqual((e.opp_action, e.posture, e.overhead), ("guard", "crouch", True))
        self.assertTrue(sp.oki_beats(e))

    def test_blocked_meaty_ends_offense(self):
        # 重ねた打撃をガードされた後の被弾は、この場面の攻めの被弾にしない
        [e] = oki_scene(adv=3, my="strike", my_at=-2, startup=5, blocked_at=2, hit="me", hit_at=20)
        self.assertEqual((e.my_action, e.result, e.posture), ("strike", "fail", "stand"))

    def test_summary_and_section(self):
        evs = oki_scene(adv=3, opp="tech", opp_at=3, hit="opp", hit_at=14) + \
            oki_scene(adv=2, my="strike", my_at=2, startup=5, opp="mash", opp_at=0, hit="me", hit_at=3)
        sm = sp.oki_summary(evs)
        self.assertEqual((sm["count"], sm["ok"], sm["by_my"]["wait"]["ok"], sm["hits"]["delay_mashed"]["n"]), (2, 1, 1, 1))
        old = sp.LANG
        sp.set_language({"language": "ja"})
        try:
            sr = sp.SideReport(side=0, name="me", char="X")
            sr.oki_events = evs
            out = sp._oki_section(sr)
            self.assertIn("遅らせ投げ抜け（3F 遅らせ）", out)
            self.assertIn("遅らせ打撃に暴れが勝った", out)
            items = sp.timeline_items(sr, {})   # タイムラインにも出す（成功・被弾。外れたら勝てる行動を参考に）
            self.assertEqual([(it["c"], it["ok"], it["st"]) for it in items], [("oki", True, evs[0].jump_st), ("oki", False, evs[1].jump_st)])
            self.assertIn("暴れに勝てるのは", items[1]["advice"])
        finally:
            sp.set_language({"language": old})


class ThrowTechWhiffTest(unittest.TestCase):
    """ガード明け・起き上がりに出した投げ（投げ抜け）が空振りして狩られた被弾は、遅らせた F で要因を分ける。"""

    def test_delay_kinds(self):
        for delay, wake, cause in [(0, False, "tech"), (3, False, "tech_slight_delay"), (5, False, "tech_delay"),
                                   (0, True, "tech"), (4, True, "tech_slight_delay"), (9, True, "tech_delay")]:
            d = tech_scene(delay, wake)
            self.assertEqual([(x.cause, x.tech_from, x.tech_delay) for x in d],
                             [(cause, "wakeup" if wake else "guard", delay)], (delay, wake))

    def test_too_late_is_not_tech(self):
        d = tech_scene(sp.TECH_MAX_DELAY + 3)
        self.assertFalse(d[0].cause.startswith("tech"))

    def test_other_action_between(self):
        d = tech_scene(2, other_move=True)   # ガード明けに別の技を出してから投げた: 投げ抜けではない
        self.assertFalse(d[0].cause.startswith("tech"))

    def test_detail_and_advice(self):
        old = sp.LANG
        sp.set_language({"language": "ja"})
        try:
            self.assertIn("リバーサルで投げ", sp.damage_detail(tech_scene(0)[0]))
            self.assertIn("5F 遅らせて", sp.damage_detail(tech_scene(5)[0]))
            self.assertIn("投げ抜け", sp.damage_advice(tech_scene(0)[0]))
            self.assertEqual(sp.damage_cause_label("tech_delay"), "遅らせグラップ")
        finally:
            sp.LANG = old


class PatchTest(unittest.TestCase):
    """キャラクター調整: フレームが変わった技に patched を付け、その技の調整前の実測（発生・全体F）を捨てる。"""

    def test_mark_patched(self):
        sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
        from build_framedata import mark_patched
        prev = {"1": {"moves": [{"name": "A", "startup": 5, "block": "-2"}, {"name": "B", "startup": 7, "patched": "20260101"},
                                {"name": "C", "startup": 9}, {"name": "C", "startup": 9, "recovery": "20"}]}}
        new = {"1": {"moves": [{"name": "A", "startup": 5, "block": "-1"}, {"name": "B", "startup": 7},
                               {"name": "C", "startup": 9}, {"name": "C", "startup": 9, "recovery": "20"}, {"name": "D", "startup": 4}]}}
        self.assertEqual(mark_patched(new, prev, "20261217"), 2)
        self.assertEqual([m.get("patched") for m in new["1"]["moves"]], ["20261217", "20260101", None, None, "20261217"])

    def test_roll_patch(self):
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "learned.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump({"version": sp.LEARNED_DB_VERSION, "files": ["sf6punish_20261216_100000_x.json"],
                           "chars": {"1": {"600": {"n": 3, "kind": {"strike": 3}, "startup": {"4": 3}, "res": {"none": 3},
                                                   "reach": [1.0], "prof": []}}},
                           "names": {"1": {"600": "ATK_5LP"}}, "starts": {"1": {"600": {"t": {"14": 3}}}},
                           "reads": {"1": {"600": {"601": {"n": 1, "k": "cancel"}}}}}, f)
            old = sp.GAME_PATCH
            sp.GAME_PATCH = ("20261217", "20261217_120000")
            try:
                db = sp.LearnedDB(path)
                self.assertEqual((db.chars, db.starts, db.reads), ({}, {}, {}))   # 調整前の実測は使わない
                self.assertEqual(db.names, {"1": {"600": "ATK_5LP"}})              # 技名の表は残す
                self.assertEqual(db.files, ["sf6punish_20261216_100000_x.json"])
                self.assertTrue(os.path.exists(os.path.join(td, "learned.before_20261217.json")))   # 退避
                db.save()
                again = sp.LearnedDB(path)
                self.assertEqual(again.patch, "20261217")
            finally:
                sp.GAME_PATCH = old

    def test_before_patch_capture_is_not_learned(self):
        old = sp.GAME_PATCH
        sp.GAME_PATCH = ("20261217", "20261217_120000")
        try:
            with tempfile.TemporaryDirectory() as td:
                db = sp.LearnedDB(os.path.join(td, "learned.json"))
                for name, learned in (("sf6punish_20261217_115959_a.json", False), ("sf6punish_20261217_120000_b.json", True)):
                    path = os.path.join(td, name)
                    read_exchange(read_exchange(Sim()), cont=700, press=True).save(path)
                    sp.analyze(path, CFG, framedata={}, learned=db)
                    self.assertEqual(name in db.files, learned, name)   # 12:00 より前の記録は実測に取り込まない
                    self.assertEqual(db.read_conts(10), {640: {700: (1, "cancel")}} if learned else {})
        finally:
            sp.GAME_PATCH = old


if __name__ == "__main__":
    unittest.main()
