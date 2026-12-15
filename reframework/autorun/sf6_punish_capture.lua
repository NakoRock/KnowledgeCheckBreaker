-- sf6_punish_capture.lua  (REFramework / Street Fighter 6) — Knowledge Check Breaker
--
-- リプレイ再生中に、確反チェックに必要な値を毎フレーム記録し、
-- 試合終了時に reframework/data/sf6punish_<日時>_<リプレイID>.json へ自動保存する。
-- 解析は同梱の analyzer/sf6_punish.py が行う。
--
-- オンライン対戦（ランクマッチ・カジュアル・ルームなど）は記録しない。
-- Live 版（LIVE_EDITION = true）だけ、メニューで選んだときに記録する。公式の REFramework はオンライン対戦中に
-- Lua を止めるので、Live 版が記録できるのはその制限を外した REFramework を使ったときだけ。
-- 試合中は何も表示しない（記録するだけで、解析は試合が終わってから）。
--
-- 動画: 解析側の watch が ffmpeg で画面を録画する（punish_config.json の video）。このスクリプトは
-- 試合の始まりと終わりを sf6punish_video.json で知らせ、各フレームの時刻（wall_ms）を記録するだけ。
--
-- 参照したゲーム内フィールドの所在は rkaganda/SF6_replay_capture (MIT) と
-- shotokan-sf6/mods の docs/capture-reference.md を参考にした。

local LIVE_EDITION = false  -- 配布用の通常版は false。tools/make_release.py が Live 版の zip だけ true にする
local SCRIPT_NAME = LIVE_EDITION and "Knowledge Check Breaker (Live)" or "Knowledge Check Breaker"
local FORMAT_VERSION = 2

-- 1フレームの列。順番を変えたら analyzer 側も同じ名前で読むので columns を見ればよい。
local FRAME_COLUMNS = { "stage_timer", "round", "round_timer", "fight_st", "wall_ms" }  -- wall_ms: 動画との同期用の時刻
local PLAYER_COLUMNS = {
    "action_id", "action_frame", "end_frame", "margin_frame", "act_st",
    "hitstun", "blockstun", "hitstop", "hp", "posX", "posY",
    "drive", "burnout", "combo_count", "combo_damage", "counter_fw", "counter_dm",
    "super",
    -- 当たり判定（ヒットボックス表示MODと同じ読み方）。X座標はすべてステージ上の位置（posX と同じ単位）
    "facing",   -- 1=右向き -1=左向き
    "atk_x",    -- 打撃の攻撃判定の一番前の端（無ければ欠損）
    "thr_x",    -- 投げの攻撃判定の一番前の端
    "hurt_x",   -- やられ判定（打撃用）の、相手に一番近い端
    "thurt_x",  -- 投げられ判定の、相手に一番近い端
    "shot_x",   -- その人が出した飛び道具（波動拳など）の攻撃判定の一番前の端
}

-- 値が読めなかった列はこの値で埋める（JSON配列に穴を空けないため）。analyzer側で欠損として扱う。
local MISSING = -99999

local recording = true
local autosave = true

-- 表示言語（"en" / "ja"）。メニューで切り替え、reframework/data/sf6punish_settings.json に保存する
local SETTINGS_FILE = "sf6punish_settings.json"
local lang = "en"
local record_online = false  -- オンライン対戦も記録する（Live 版のメニューでだけ変えられる。既定はしない）
local function save_settings()
    pcall(json.dump_file, SETTINGS_FILE, { lang = lang, record_online = record_online })
end
do
    local ok, s = pcall(json.load_file, SETTINGS_FILE)
    if ok and type(s) == "table" then
        if s.lang == "ja" or s.lang == "en" then lang = s.lang end
        record_online = s.record_online == true
    else
        save_settings()  -- 無いと読み込み失敗がログに出るので作っておく
    end
end
local function T(ja, en) if lang == "ja" then return ja end return en end
local data, frames_captured, last_key, saved_this_match, idle_frames
local last_saved, last_error
local last_saved_file = nil   -- 最後に保存した記録ファイル名（動画の録画に知らせる）
local saved_ids = {}          -- このセッションで保存済みのリプレイID（見返し時に重複保存しない）
local was_in_battle = false

local function safe(fn, default)
    local ok, v = pcall(fn)
    if ok and v ~= nil then return v end
    return default
end

local function num(v)
    if v == nil then return nil end
    if type(v) == "boolean" then return v and 1 or 0 end
    if type(v) == "number" then return v end
    return tonumber(tostring(v))
end

local function read_sfix(obj)
    if obj == nil then return nil end
    -- via.sfix は 16.16 固定小数点。環境によって ToString() が固定値を返すため v を優先する。
    local ok, raw = pcall(function() return obj.v end)
    if ok and type(raw) == "number" then
        return raw / 65536.0
    end
    return tonumber(obj:call("ToString()"))
end

local function enum_table(typename)
    local out = {}
    local td = sdk.find_type_definition(typename)
    if not td then return out end
    for _, f in ipairs(td:get_fields()) do
        if f:is_static() then
            local v = safe(function() return f:get_data(nil) end)
            if type(v) == "number" then out[tostring(v)] = f:get_name() end
        end
    end
    return out
end

local function to_list(arr)
    local out = {}
    if arr == nil then return out end
    local elems = safe(function() return arr:get_elements() end)
    if type(elems) == "table" then
        for _, v in ipairs(elems) do out[#out + 1] = v end
        return out
    end
    -- System.Collections.Generic.List（技データの Keys など）は中身の配列 _items と件数 _size を持つ
    local items = safe(function() return arr._items end)
    local size = safe(function() return arr._size end)
    if items ~= nil and size ~= nil then
        for i = 0, size - 1 do out[#out + 1] = safe(function() return items[i] end) end
        return out
    end
    local n = safe(function() return arr:get_size() end) or safe(function() return arr:call("get_Count()") end)
        or safe(function() return arr.Length end)
    if n then
        for i = 0, n - 1 do out[#out + 1] = safe(function() return arr[i] end) end
    end
    return out
end

local function type_name(obj)
    return safe(function() return obj:get_type_definition():get_full_name() end)
end

-- ---------------------------------------------------------------------------
-- 試合の種類（REFramework の SF6Utility.cpp の is_online_match と同じ読み方）
-- ---------------------------------------------------------------------------
local GM_REPLAY = 24
local GM_ONLINE = { [14] = true, [15] = true, [16] = true, [17] = true, [18] = true } -- ランクマ・カジュアル・筐体・ルーム・オンライントレモ

local function rule_mode(rule)
    if rule == nil then return nil end
    return num(safe(function() return rule:get_field("GameMode") end))
end

local function network_game_mode()
    local nm = sdk.get_managed_singleton("app.network.NetworkManager")
    if not nm then return nil end
    return rule_mode(safe(function()
        return nm:get_field("<Session>k__BackingField"):get_field("<FGBattle>k__BackingField"):get_field("<BattleRule>k__BackingField")
    end))
end

local function battle_hud_manager()
    local gui = sdk.get_managed_singleton("app.GuiManager")
    local hud = gui and safe(function() return gui:get_field("<Hud>k__BackingField") end)
    if not hud then return nil end
    for _, h in ipairs(to_list(safe(function() return hud:get_field("mHudManagerList") end))) do
        if type_name(h) == "app.BattleHudManager" then return h end
    end
    return nil
end

local function local_game_mode()
    local bhud = battle_hud_manager()
    local desc = bhud and safe(function() return bhud:get_field("<BattleDesc>k__BackingField") end)
    return rule_mode(desc and safe(function() return desc:get_field("Rule") end))
end

local function in_rewind()
    local mgr = sdk.get_managed_singleton("app.BattleReplayDataManager")
    return mgr ~= nil and safe(function() return mgr:call("get_IsActiveRewind") end, false) == true
end

-- "replay" / "online" / "offline"（トレーニング・CPU戦など）。読めなければ nil
local function detect_match_kind()
    local lm = local_game_mode()
    if lm == GM_REPLAY or in_rewind() then return "replay", lm end
    local nm = network_game_mode()
    if nm and GM_ONLINE[nm] then return "online", nm end
    if lm and GM_ONLINE[lm] then return "online", lm end
    if lm and lm ~= 0 then return "offline", lm end
    return nil, lm or nm
end

local match_kind, match_mode = nil, nil
local kind_wait = 0
local online_skipped = false  -- オンライン対戦なので記録していない

-- ---------------------------------------------------------------------------
-- 時刻（動画との同期用）
--   os.time() は秒単位なので、秒が切り替わったときの os.clock() から「os.clock() が 0 のときの時刻」を求め、
--   ミリ秒まで出す。秒の切り替わりを何回か見て、つじつまが合うと確かめてから使う。
--   os.clock() が実時間で進まない環境では使わず、秒が切り替わったフレーム（info.wall_ticks）だけ残す（解析側が補間する）。
-- ---------------------------------------------------------------------------
local wall = { lo = nil, hi = nil, ok = 0, prev_c = nil, prev_s = nil, fresh = false }
local WALL_MIN_OK = 3          -- 秒の切り替わりがこの回数つじつまが合ったら使う
local WALL_DRIFT = 0.0005      -- 1秒ごとに許す時計のずれ（秒）

local function wall_update()
    local c, s = os.clock(), os.time()
    if wall.prev_s ~= nil and s == wall.prev_s + 1 then
        -- 秒 s は前回と今回の呼び出しの間に始まった → 「clock 0 の時刻」は s - c 〜 s - prev_c
        local lo, hi = s - c, s - wall.prev_c
        local nlo = wall.lo and math.max(wall.lo - WALL_DRIFT, lo)
        local nhi = wall.hi and math.min(wall.hi + WALL_DRIFT, hi)
        if nlo and nlo <= nhi then
            wall.lo, wall.hi, wall.ok = nlo, nhi, wall.ok + 1
        else
            wall.lo, wall.hi, wall.ok = lo, hi, 1
        end
        wall.fresh = true
    end
    wall.prev_c, wall.prev_s = c, s
end

-- いまの時刻（1970年からの秒、小数あり）。まだ確かめられていなければ nil
local function wall_now()
    if wall.ok < WALL_MIN_OK then return nil end
    return (wall.lo + wall.hi) / 2 + os.clock()
end

-- ---------------------------------------------------------------------------
-- 動画の録画（解析側の watch が ffmpeg で録画する）への合図
--   sf6punish_video.json に {session, state = "battle" / "end", kind, saved, at} を書く。
--   試合中は2秒ごとに at を更新する（ゲームが終了したときに録画を止められるように）
-- ---------------------------------------------------------------------------
local VIDEO_FILE = "sf6punish_video.json"
local video_session = nil
local video_beat = 0
local video_seq = 0

local function video_write(state, saved)
    video_seq = video_seq + 1
    pcall(json.dump_file, VIDEO_FILE, { session = video_session, state = state, kind = match_kind or "unknown",
        saved = saved, at = os.time(), seq = video_seq })
end
pcall(json.dump_file, VIDEO_FILE, { state = "idle", at = os.time() })  -- スクリプトを読み直す前の録画を止める

local function video_begin()
    local stamp = safe(function() return os.date("%Y%m%d_%H%M%S") end, tostring(os.time()))
    video_session = stamp .. "_" .. tostring(math.random(1000, 9999))
    video_beat = os.time()
    video_write("battle")
end

local function video_end(saved_file)
    if not video_session then return end
    video_write("end", saved_file)
    video_session = nil
end

local function video_heartbeat()
    if video_session and os.time() - video_beat >= 2 then
        video_beat = os.time()
        video_write("battle")
    end
end

local function clear()
    local cols = {}
    for _, c in ipairs(FRAME_COLUMNS) do cols[#cols + 1] = c end
    for _, side in ipairs({ "p1", "p2" }) do
        for _, c in ipairs(PLAYER_COLUMNS) do cols[#cols + 1] = side .. "." .. c end
    end
    data = {
        format = "sf6punish",
        version = FORMAT_VERSION,
        info = {},
        columns = cols,
        missing_value = MISSING,
        frames = {},
    }
    frames_captured = 0
    last_key = nil
    idle_frames = 0
end
clear()

local ACT_ST_NAMES = safe(function() return enum_table("nBattle.ACT_ST.ID") end, {})

local function bit_on(v, bit)
    return v ~= nil and math.floor(v / bit) % 2 == 1
end

-- 当たり判定の箱を読む。rect の OffsetX/SizeX は中心と半分の幅（WistfulHopes/SF6Mods の info_display.lua と同じ解釈）
local function read_boxes(pl, opp_x, r)
    local px = r.posX
    if px == nil then return end
    local face = safe(function() return bit_on(pl.BitValue, 128) and 1 or -1 end)
    r.facing = face
    local items = safe(function() return pl.mpActParam.Collision.Infos._items end)
    if items == nil or face == nil then return end
    local toward = (opp_x == nil or opp_x >= px) and 1 or -1
    local atk, thr, hurt, thurt
    for _, rect in pairs(items) do
        if rect ~= nil then
            safe(function()
                local cx = rect.OffsetX.v / 6553600.0
                local hx = rect.SizeX.v / 6553600.0
                if hx <= 0 then
                    -- 大きさゼロ＝使われていない判定（座標 0,0 に残っている）。読むとリーチが異常値になる
                elseif rect:get_field("HitPos") ~= nil then
                    local strike = rect.TypeFlag > 0
                    local throw = (rect.TypeFlag == 0 and rect.PoseBit > 0) or rect.CondFlag == 0x2C0
                    local edge = cx + face * hx
                    if strike then
                        if atk == nil or face * (edge - atk) > 0 then atk = edge end
                    elseif throw then
                        if thr == nil or face * (edge - thr) > 0 then thr = edge end
                    end
                elseif rect:get_field("HitNo") ~= nil then
                    -- TypeFlag はビット（1=打撃が当たる 2=飛び道具が当たる）。0 は投げられ判定
                    local edge = cx + toward * hx
                    if bit_on(rect.TypeFlag, 1) then
                        if hurt == nil or toward * (edge - hurt) > 0 then hurt = edge end
                    elseif rect.TypeFlag == 0 then
                        if thurt == nil or toward * (edge - thurt) > 0 then thurt = edge end
                    end
                end
                return true
            end)
        end
    end
    r.atk_x, r.thr_x, r.hurt_x, r.thurt_x = atk, thr, hurt, thurt
end

-- 飛び道具（gBattle.Work.Global_work に入るキャラ以外の物体）の攻撃判定。向きは出した人の向きを使う
local function read_shots(cPlayer, p1, p2)
    local sWork = safe(function() return sdk.find_type_definition("gBattle"):get_field("Work"):get_data(nil) end)
    local cWork = sWork and safe(function() return sWork.Global_work end)
    if cWork == nil then return end
    local skip = {}
    for i = 0, 1 do
        local a = safe(function() return cPlayer[i]:get_address() end)
        if a then skip[a] = true end
    end
    local best = {}
    for _, obj in pairs(cWork) do
        safe(function()
            if obj == nil or skip[obj:get_address()] then return end
            local ap = obj.mpActParam
            if ap == nil or obj:get_IsR0Die() then return end
            local side = obj:get_IsTeam1P() and 1 or (obj:get_IsTeam2P() and 2 or nil)
            local face = side == 1 and p1.facing or (side == 2 and p2.facing or nil)
            if face == nil then return end
            for _, rect in pairs(ap.Collision.Infos._items) do
                if rect ~= nil and rect:get_field("HitPos") ~= nil and rect.TypeFlag > 0 then
                    local hx = rect.SizeX.v / 6553600.0
                    if hx > 0 then
                        local edge = rect.OffsetX.v / 6553600.0 + face * hx
                        if best[side] == nil or face * (edge - best[side]) > 0 then best[side] = edge end
                    end
                end
            end
            return true
        end)
    end
    p1.shot_x, p2.shot_x = best[1], best[2]
end

local function read_player(pl, team, engine)
    local r = {}
    r.action_id    = safe(function() return engine:get_ActionID() end)
    r.action_frame = safe(function() return math.floor(read_sfix(engine:get_ActionFrame())) end)
    r.end_frame    = safe(function() return math.floor(read_sfix(engine:get_ActionFrameNum())) end)
    r.margin_frame = safe(function() return math.floor(read_sfix(engine:get_MarginFrame())) end)
    r.act_st       = safe(function() return pl.act_st end)
    r.hitstun      = safe(function() return pl.damage_time end)
    r.blockstun    = safe(function() return pl.guard_time end)
    r.hitstop      = safe(function() return pl.hit_stop end)
    r.hp           = safe(function() return pl.vital_new end)
    r.posX         = safe(function() return pl.pos.x.v / 6553600.0 end)
    r.posY         = safe(function() return pl.pos.y.v / 6553600.0 end)
    r.drive        = safe(function() return pl.focus_new end)
    r.burnout      = safe(function() return pl.incapacitated end)
    r.combo_count  = safe(function() return team.mComboCount end)
    r.combo_damage = safe(function() return team.mComboDamage end)
    r.counter_fw   = safe(function() return pl.counter_fw_flag end)
    r.counter_dm   = safe(function() return pl.counter_dm_flag end)
    r.super        = safe(function() return team.mSuperGauge end)
    return r
end

-- 技ID → ゲーム内部の技名（例 600 = "ATK_5LP"）。解析側でこれを公式の技名に直す。
-- 読み方は shotokan-sf6/mods の export_moves.lua を参考にした（キャラごとに1回だけ読んでキャッシュ）
local move_name_cache = {}

local function dict_values(dict)
    local out = {}
    for _, entry in ipairs(to_list(safe(function() return dict._entries end))) do
        local v = safe(function() return entry.value end)
        if v ~= nil then out[#out + 1] = v end
    end
    return out
end

-- 同じ名前ばかりの表は読み取り失敗（値が取れないと 0番＝立ちポーズ "BAS_STD_Loop" が返るため）
local function names_look_valid(names, count)
    if count < 10 then return count > 0 end
    local freq, top = {}, 0
    for _, v in pairs(names) do
        freq[v] = (freq[v] or 0) + 1
        if freq[v] > top then top = freq[v] end
    end
    return top * 4 <= count
end

local move_name_debug = {}

local function read_move_names(i)
    local gBattle = sdk.find_type_definition("gBattle")
    local cid = safe(function() return gBattle:get_field("Player"):get_data().mPlayerType[i].mValue end)
    if cid == nil then return nil end
    if move_name_cache[cid] then return move_name_cache[cid] end
    local person = safe(function() return gBattle:get_field("Resource"):get_data().Data[i] end)
    local motion = safe(function() return gBattle:get_field("PBManager"):get_data().Players[i].mpMot end)
    if person == nil or motion == nil then return nil end
    local function motion_name(mtype, mid)
        -- 値が取れないときに呼ぶと 0番のモーションが返ってしまうので呼ばない
        if mtype == nil or mid == nil then return nil end
        return safe(function()
            local info = sdk.create_instance("via.motion.MotionInfo"):add_ref()
            local ok = motion:call("getMotionInfo(System.UInt32, System.UInt32, via.motion.MotionInfo)", mtype, mid, info)
            local n = ok ~= false and info:get_MotionName() or nil
            pcall(function() info:release() end)
            if n == nil or n == "" then return nil end
            return (string.gsub(tostring(n), "^esf%d+_", ""))
        end)
    end
    local function key_name(fab)
        for _, keys in ipairs(to_list(safe(function() return fab.Keys end))) do
            for _, k in ipairs(to_list(keys)) do
                if safe(function() return k:get_type_definition():get_name() end) == "MotionKey" then
                    local mt = safe(function() return k.MotionType end)
                    local mi = safe(function() return k.MotionID end)
                    return motion_name(mt, mi), mt, mi
                end
            end
        end
        return nil
    end
    local fabs = {}
    local styles = safe(function() return person.FAB.StyleDict:call("get_Count()") end, 0)
    for s = 0, styles - 1 do
        local style = safe(function() return person.FAB.StyleDict[s] end)
            or safe(function() return person.FAB.StyleDict:call("get_Item", s) end)
        local list = style and safe(function() return style.ActionList end)
        for _, fab in ipairs(list and dict_values(list) or {}) do fabs[#fabs + 1] = fab end
    end
    -- 1回目: 技そのものの MotionType/MotionID（無ければ技の中の最初のモーション）
    -- 2回目: 1回目が同じ名前ばかりなら、技の中のモーションだけで読む
    local dbg = { cid = cid, fabs = #fabs, samples = {} }
    local result = nil
    for pass = 1, 2 do
        local names, count = {}, 0
        for _, fab in ipairs(fabs) do
            local id = safe(function() return fab.ActionID end)
            local key = id and string.format("%04d", id)
            if key and not names[key] then
                local n, mt, mi = nil, nil, nil
                if pass == 1 then
                    mt = safe(function() return fab.MotionType end)
                    mi = safe(function() return fab.MotionID end)
                    n = motion_name(mt, mi)
                end
                if not n then n, mt, mi = key_name(fab) end
                if #dbg.samples < 12 and pass == 1 then
                    -- 読めなかったときの調査用に、技データと Keys の型も残す
                    local keys = safe(function() return fab.Keys end)
                    local lists = to_list(keys)
                    local first_types = {}
                    for li = 1, math.min(#lists, 4) do
                        local inner = to_list(lists[li])
                        first_types[#first_types + 1] = tostring(type_name(lists[li])) .. " n=" .. #inner
                            .. " first=" .. tostring(inner[1] and type_name(inner[1]))
                    end
                    dbg.samples[#dbg.samples + 1] = { id = id, mtype = tostring(mt), mid = tostring(mi), name = n,
                        fab_type = type_name(fab), keys_type = type_name(keys), keys_n = #lists, lists = first_types }
                end
                if n then
                    names[key] = n
                    count = count + 1
                end
            end
        end
        dbg["pass" .. pass] = count
        if names_look_valid(names, count) then
            result = names
            dbg.used = pass
            break
        end
    end
    move_name_debug["p" .. (i + 1)] = dbg
    if result == nil then return nil end
    move_name_cache[cid] = result
    return result
end

-- 再生中のリプレイの項目。リプレイ一覧（_ReplayList）の先頭が再生中とは限らない
-- （対戦直後の結果画面から再生したときなどは、前に開いたリプレイが残っている）ので、今の番号（_CurrentReplayID）の項目を使う。
-- 名前がこの試合のものかは、解析側がキャラ（rep_chars）で確かめる
local function replay_item(mgr)
    if not mgr then return nil end
    local list = safe(function() return mgr._ReplayList end)
    local cur = safe(function() return mgr._CurrentReplayID end)
    local size = safe(function() return list._size end)
    if list and type(cur) == "number" and type(size) == "number" and cur >= 0 and cur < size then
        local item = safe(function() return list._items[cur] end)
        if item then return item end
    end
    local item = safe(function() return mgr:call("GetReplayData()") end)
    if item then return item end
    return list and safe(function() return list._items[0] end)
end

-- リプレイ一覧に書かれた、その側のキャラ（名前と番号）。解析側で記録したキャラと比べ、名前がこの試合のものか確かめる
local REP_CHAR_FIELDS = { "playing_character_name", "playing_character_tool_name", "playing_character_id",
    "character_name", "character_tool_name", "character_id" }
local function rep_chars_of(pinfo)
    local out = {}
    if not pinfo then return out end
    for _, f in ipairs(REP_CHAR_FIELDS) do
        local v = safe(function() return pinfo[f] end)
        if type(v) == "number" then
            out[#out + 1] = v
        elseif v ~= nil and type(v) ~= "boolean" then
            local sv = safe(function() return tostring(v) end)
            if sv and sv ~= "" and sv ~= "nil" and #sv <= 40 then out[#out + 1] = sv end
        end
    end
    return out
end

-- オンライン対戦の両者（対戦画面の表示データ app.battle.FighterDesc。[1] = P1, [2] = P2）。
--   Profile.FighterName = 名前、Profile.ShortId = ユーザーコード、FighterId = キャラ。
--   自分の側: PadId がこの PC のパッド（0 以上。相手は -2）、SessionMemberIndex が
--   NetworkManager の SelfBattleMemberInfo.MemberIndex と同じ側。両方読めて食い違うときは決めない。
local function str_of(v)
    if v == nil then return nil end
    if type(v) == "string" then return v end
    local s = safe(function() return v:call("ToString()") end)
    if type(s) == "string" then return s end
    return nil
end

local function self_member_index()
    local nm = sdk.get_managed_singleton("app.network.NetworkManager")
    if not nm then return nil end
    return num(safe(function()
        return nm:get_field("<Session>k__BackingField"):get_field("<FGBattle>k__BackingField")
            :get_field("<SelfBattleMemberInfo>k__BackingField"):get_field("MemberIndex")
    end))
end

local function read_online_fighters(info)
    local bhud = battle_hud_manager()
    local core = bhud and safe(function() return bhud:get_field("<BattleCore>k__BackingField") end)
    local descs = to_list(core and safe(function() return core:get_field("_FighterDescs") end))
    if #descs < 2 then return end
    local my_member = self_member_index()
    local names, ids, chars, pads, members = {}, {}, {}, {}, {}
    for i = 1, 2 do
        local d = descs[i]
        local prof = d and safe(function() return d:get_field("Profile") end)
        names[i] = prof and str_of(safe(function() return prof:get_field("FighterName") end))
        ids[i] = prof and num(safe(function() return prof:get_field("ShortId") end))
        chars[i] = d and num(safe(function() return d:get_field("FighterId") end))
        local pad = d and num(safe(function() return d:get_field("PadId") end))
        if pad and pad >= 0 then pads[#pads + 1] = i - 1 end
        local smi = d and num(safe(function() return d:get_field("SessionMemberIndex") end))
        if my_member and my_member >= 0 and smi == my_member then members[#members + 1] = i - 1 end
    end
    if not info.p1_name and not info.p2_name and (names[1] or names[2]) then
        info.p1_name, info.p2_name = names[1], names[2]
        -- 解析側の check_names が、記録したキャラと比べて名前がこの試合のものか確かめる
        info.rep_chars = { p1 = { chars[1] }, p2 = { chars[2] } }
        info.name_source = "battle_hud"
    end
    info.short_ids = { ids[1], ids[2] }
    local by_pad = #pads == 1 and pads[1] or nil
    local by_member = #members == 1 and members[1] or nil
    info.self_side_by = { pad = by_pad, member = by_member }
    if by_pad ~= nil and by_member ~= nil then
        if by_pad == by_member then info.self_side = by_pad end
    else
        info.self_side = by_pad or by_member
    end
end

local function read_replay_info()
    local info = data.info
    info.move_names = { p1 = safe(function() return read_move_names(0) end), p2 = safe(function() return read_move_names(1) end) }
    info.move_name_debug = move_name_debug
    info.source = match_kind or "unknown"
    info.game_mode = match_mode
    -- リプレイの一覧は、リプレイ再生中だけ読む（CPU戦などで前に見たリプレイの名前・IDが付かないように）
    local use_replay = match_kind == "replay" or match_kind == nil
    local mgr = use_replay and sdk.get_managed_singleton("app.BattleReplayDataManager")
    local item = replay_item(mgr)
    if item then
        info.replay_id = safe(function() return tostring(item.ReplayID) end)
        info.p1_name = safe(function() return tostring(item.ReplayInfo.player1_info.player.fighter_id) end)
        info.p2_name = safe(function() return tostring(item.ReplayInfo.player2_info.player.fighter_id) end)
        info.rep_chars = {
            p1 = rep_chars_of(safe(function() return item.ReplayInfo.player1_info end)),
            p2 = rep_chars_of(safe(function() return item.ReplayInfo.player2_info end)),
        }
        info.result_replay = safe(function() return mgr.IsResultReplay end)
        info.battle_type = safe(function() return item.ReplayInfo.replay_battle_type end)
        local rounds = safe(function() return item.ReplayData.ReplayInfo.RoundInfo end)
        if rounds then
            info.round_results = {}
            for i, r in ipairs(to_list(rounds)) do
                info.round_results[#info.round_results + 1] = {
                    round = i,
                    win_player = safe(function() return r.WinPlayerType end),
                    finish_type = safe(function() return r.FinishType end),
                }
            end
        end
    end
    if match_kind == "online" then pcall(read_online_fighters, info) end
    info.act_st_names = ACT_ST_NAMES
    info.video_session = video_session
    info.saved_at = safe(function() return os.date("%Y-%m-%d %H:%M:%S") end)
end

local function current_replay_id()
    local mgr = sdk.get_managed_singleton("app.BattleReplayDataManager")
    local item = replay_item(mgr)
    local id = item and safe(function() return item.ReplayID end)
    if id == nil then return nil end
    return tostring(id)
end

local function save()
    read_replay_info()
    local stamp = safe(function() return os.date("%Y%m%d_%H%M%S") end, tostring(os.time()))
    local id = data.info.replay_id
    if id == nil or id == "" or id == "nil" then id = (match_kind == "online") and "live" or "noid" end
    local filename = "sf6punish_" .. stamp .. "_" .. id .. ".json"
    if json.dump_file(filename, data) then
        if id ~= "noid" then saved_ids[id] = true end
        last_saved_file = filename
        last_saved = filename .. " (" .. frames_captured .. " frames)"
        return true
    end
    last_error = T("保存に失敗: ", "Save failed: ") .. filename
    return false
end

-- 以前の版の早送り（フレーム上限の変更）が途中で止まっていた場合に備えて、元の上限に戻しておく
do
    local saved = safe(function() return json.load_file("sf6punish_fps_restore.json") end)
    if type(saved) == "table" and saved.active and tonumber(saved.fps) then
        pcall(function()
            sdk.call_native_func(sdk.get_native_singleton("via.Application"),
                sdk.find_type_definition("via.Application"), "set_MaxFps", tonumber(saved.fps) + 0.0)
        end)
        pcall(json.dump_file, "sf6punish_fps_restore.json", { active = false })
    end
end

-- ---------------------------------------------------------------------------
-- レポートの「▶」から、リプレイの該当場面へ飛ぶ
--   解析側が sf6punish_jump.json に {id, round, st, replay_id, at} を書く。
--   ゲームのシークバーと同じ処理を使う（速度は変えない）:
--     別ラウンド → uBattleCore.req_change_round(ラウンド番号0始まり)
--     同じラウンド内 → BattleReplayDataManager.RollForward(nil, F) / BackFrame(nil, F)
-- ---------------------------------------------------------------------------
local JUMP_FILE, JUMP_STATUS = "sf6punish_jump.json", "sf6punish_jump_status.json"
local JUMP_TOLERANCE = 15   -- 目標との誤差がこのフレーム数以内なら到着
local JUMP_STEP = 300       -- 1回で動かす最大フレーム数
local JUMP_TIMEOUT = 25     -- 秒
local jump = nil
local last_jump_id = nil
local jump_msg = nil
local jump_lang = nil       -- 場面ジャンプのメッセージはレポートの言語に合わせる（命令の lang）
local function TJ(ja, en) if (jump_lang or lang) == "ja" then return ja end return en end
local poll_count = 0
local review_mode = false   -- ジャンプを使って見返している試合（保存し直さない）

local function jump_status(state, msg)
    jump_msg = msg
    pcall(json.dump_file, JUMP_STATUS, { id = last_jump_id, state = state, message = msg, at = os.time() })
end

do -- 起動前に書かれていた命令は実行しない（ファイルが無いとログに読み込み失敗が出るので作っておく）
    local c = safe(function() return json.load_file(JUMP_FILE) end)
    if type(c) == "table" then
        last_jump_id = c.id and tostring(c.id)
    else
        pcall(json.dump_file, JUMP_FILE, { id = "0" })
    end
end

local function replay_mgr() return sdk.get_managed_singleton("app.BattleReplayDataManager") end

local function valid_id(id) return id ~= nil and id ~= "" and id ~= "nil" and id ~= "noid" end

-- いま対戦しているキャラID（P1, P2）
local function current_chars()
    local sPlayer = safe(function() return sdk.find_type_definition("gBattle"):get_field("Player"):get_data(nil) end)
    if not sPlayer then return nil, nil end
    return num(safe(function() return sPlayer.mPlayerType[0].mValue end)), num(safe(function() return sPlayer.mPlayerType[1].mValue end))
end

local function start_jump(c, sGame, sRound)
    if c.lang == "ja" or c.lang == "en" then jump_lang = c.lang else jump_lang = nil end
    local target_round, target_st = tonumber(c.round), tonumber(c.st)
    if not target_round or not target_st then return jump_status("error", TJ("飛び先の指定が不正です", "Invalid jump target")) end
    local mgr = replay_mgr()
    local core = mgr and safe(function() return mgr:call("get_BattleCore_") end)
    local in_replay = mgr and safe(function() return mgr:call("get_IsActiveRewind") end, false)
    if not core or not in_replay then
        return jump_status("error", TJ("リプレイを再生中に押してください", "Press this while a replay is playing"))
    end
    if sGame.fight_st == 0 or sGame.fight_st == 7 then
        return jump_status("error", TJ("対戦の画面で押してください（結果画面では飛べません。もう一度再生してから押してください）",
            "Press this during the match (not on the results screen; start playback again first)"))
    end
    local cur_id = current_replay_id()
    local want_id = c.replay_id and tostring(c.replay_id)
    if valid_id(cur_id) and valid_id(want_id) and cur_id ~= want_id then
        return jump_status("error", TJ("別のリプレイを再生中です（レポート " .. want_id .. " ／ 再生中 " .. cur_id .. "）",
            "A different replay is playing (report " .. want_id .. " / playing " .. cur_id .. ")"))
    end
    -- オンライン対戦中の記録はリプレイIDが無いので、せめてキャラ（P1・P2）が同じかを確かめる
    local want1, want2 = tonumber(c.p1_char), tonumber(c.p2_char)
    if want1 and want2 then
        local cur1, cur2 = current_chars()
        if cur1 and cur2 and (cur1 ~= want1 or cur2 ~= want2) then
            return jump_status("error", TJ("開いているリプレイのキャラがレポートの試合と違います。対戦履歴からこの試合のリプレイを開いてください",
                "The replay playing has different characters from this report. Open this match's replay from the Battle Log"))
        end
    end
    review_mode = true
    video_end(nil)  -- 見返している再生は保存しないので、録画も捨てる
    jump = { round = target_round, st = target_st, t0 = os.clock(), tries = 0, op = nil }
    if sRound.RoundNo ~= target_round then
        local ok = pcall(function() core:call("req_change_round", target_round) end)
        if not ok then
            jump = nil
            return jump_status("error", TJ("ラウンドの移動に失敗しました", "Could not change round"))
        end
        jump.phase = "round"
        jump_status("running", TJ("ラウンド" .. (target_round + 1) .. "へ移動中…", "Moving to round " .. (target_round + 1) .. "…"))
    else
        jump.phase = "seek"
        jump_status("running", TJ("移動中…", "Seeking…"))
    end
end

local function finish_jump(state, msg)
    jump = nil
    jump_status(state, msg)
end

local function step_jump(sGame, sRound)
    if os.clock() - jump.t0 > JUMP_TIMEOUT then
        return finish_jump("error", TJ("時間内に移動できませんでした", "Timed out while seeking"))
    end
    local cur = sGame.stage_timer
    if jump.phase == "round" then
        if sRound.RoundNo == jump.round and sGame.fight_st == 4 then
            jump.phase = "seek"
        end
        return
    end
    local mgr = replay_mgr()
    if not mgr then return finish_jump("error", TJ("リプレイが終了しました", "The replay has ended")) end
    if safe(function() return mgr:call("get_IsRewindNow") end, false) then return end
    local op = jump.op
    if op then
        -- 直前の操作が終わるのを待つ（予定位置に着いた／40フレーム経った）
        op.frames = op.frames + 1
        if math.abs(cur - op.expect) > JUMP_TOLERANCE and op.frames < 40 then return end
        jump.op = nil
        if math.abs(cur - op.from) < 5 and math.abs(cur - op.expect) > JUMP_TOLERANCE then
            -- 動かなかった＝ラウンドの最初（巻き戻せる限界）など
            return finish_jump("done", TJ("ラウンド" .. (jump.round + 1) .. "の動かせる限界まで移動しました",
                "Moved as far as possible in round " .. (jump.round + 1)))
        end
    end
    local d = jump.st - cur
    if math.abs(d) <= JUMP_TOLERANCE then
        return finish_jump("done", TJ("ラウンド" .. (jump.round + 1) .. "の該当場面へ移動しました",
            "Jumped to the moment in round " .. (jump.round + 1)))
    end
    jump.tries = jump.tries + 1
    if jump.tries > 15 then
        return finish_jump("done", TJ("近くまで移動しました（誤差 " .. d .. "F）", "Jumped close to the moment (off by " .. d .. "F)"))
    end
    local n = math.min(math.abs(d), JUMP_STEP)
    local ok = pcall(function()
        if d > 0 then mgr:call("RollForward", nil, n) else mgr:call("BackFrame", nil, n) end
    end)
    if not ok then return finish_jump("error", TJ("移動の処理に失敗しました", "Seeking failed")) end
    jump.op = { from = cur, expect = cur + (d > 0 and n or -n), frames = 0 }
end

local function poll_jump(sGame, sRound)
    if jump then return step_jump(sGame, sRound) end
    poll_count = poll_count + 1
    if poll_count % 15 ~= 0 then return end
    local c = safe(function() return json.load_file(JUMP_FILE) end)
    if type(c) ~= "table" or c.id == nil then return end
    local id = tostring(c.id)
    if id == last_jump_id then return end
    last_jump_id = id
    if tonumber(c.at) and math.abs(os.time() - tonumber(c.at)) > 60 then return end -- 古い命令
    start_jump(c, sGame, sRound)
end

-- ---------------------------------------------------------------------------
-- 記録
-- ---------------------------------------------------------------------------
local function read_frame()
    -- 試合の種類を調べる（試合の外・始まりは毎フレーム、試合中は30フレームごと）
    kind_wait = kind_wait - 1
    if kind_wait <= 0 or not was_in_battle then
        match_kind, match_mode = detect_match_kind()
        kind_wait = 30
    end
    online_skipped = match_kind == "online" and not (LIVE_EDITION and record_online)
    if online_skipped then
        -- オンライン対戦は記録しない（ゲームの値も読まない）
        if frames_captured > 0 then clear() end
        video_end(nil)
        was_in_battle = false
        return
    end

    local gBattle = sdk.find_type_definition("gBattle")
    if not gBattle then return end
    local sGame = gBattle:get_field("Game"):get_data(nil)
    local sRound = gBattle:get_field("Round"):get_data(nil)
    if not sGame or not sRound then return end
    local fight_st = sGame.fight_st

    local ok, err = true, nil
    if match_kind ~= "online" then ok, err = pcall(poll_jump, sGame, sRound) end
    if not ok then
        jump = nil
        last_error = T("ジャンプ: ", "Jump: ") .. tostring(err)
    end

    if fight_st == 7 then -- 試合終了
        was_in_battle = false
        if autosave and not saved_this_match and frames_captured > 0 then
            local id = (match_kind == "replay" or match_kind == nil) and current_replay_id() or nil
            if review_mode then
                last_saved = T("ジャンプを使って見返した再生なので保存しませんでした", "Not saved: this playback was reviewed with jumps")
                clear()
            elseif id and saved_ids[id] then
                last_saved = T("保存済みのリプレイ(" .. id .. ")なので保存しませんでした", "Not saved: replay " .. id .. " was already saved")
                clear()
            elseif save() then
                video_end(last_saved_file)
                clear()
            end
            saved_this_match = true
        end
        video_end(nil)  -- 保存しなかった試合の録画は捨てる（保存したときは上で知らせ済み）
        return
    end
    if fight_st == 0 then -- 対戦外（メニュー・ロード）
        was_in_battle = false
        idle_frames = idle_frames + 1
        -- 途中で抜けたリプレイは捨てる（次の試合に混ざらないように）
        if idle_frames > 300 then
            review_mode = false
            video_end(nil)
            if frames_captured > 0 and not saved_this_match then
                clear()
                last_saved = T("途中で終了したリプレイを破棄しました", "Discarded a replay that was quit midway")
            end
        end
        return
    end
    if not was_in_battle then
        -- 新しい試合（または再生し直し）の開始
        was_in_battle = true
        if frames_captured > 0 and not saved_this_match then clear() end
        video_end(nil)
        if recording and not review_mode then video_begin() end
    end
    idle_frames = 0
    saved_this_match = false
    video_heartbeat()

    local stage_timer = sGame.stage_timer
    local round_no = sRound.RoundNo
    if stage_timer == nil or round_no == nil then return end
    if not recording then return end

    -- 一時停止中など、ゲーム内時間が進んでいないフレームは記録しない
    local key = tostring(round_no) .. ":" .. tostring(stage_timer)
    if key == last_key then return end
    last_key = key

    local sPlayer = gBattle:get_field("Player"):get_data(nil)
    local cPlayer = sPlayer.mcPlayer
    local cTeam = gBattle:get_field("Team"):get_data(nil).mcTeam
    local latest = gBattle:get_field("Rollback"):get_data():GetLatestEngine()
    local e1 = latest.ActEngines[0]._Parent._Engine
    local e2 = latest.ActEngines[1]._Parent._Engine

    -- キャラIDは試合開始直後だと前の試合の値が残ることがあるので毎フレーム更新
    data.info.p1_char_id = safe(function() return sPlayer.mPlayerType[0].mValue end, data.info.p1_char_id)
    data.info.p2_char_id = safe(function() return sPlayer.mPlayerType[1].mValue end, data.info.p2_char_id)

    local p1 = read_player(cPlayer[0], cTeam[0], e1)
    local p2 = read_player(cPlayer[1], cTeam[1], e2)
    read_boxes(cPlayer[0], p2.posX, p1)
    read_boxes(cPlayer[1], p1.posX, p2)
    pcall(read_shots, cPlayer, p1, p2)
    if p1.hurt_x ~= nil or p2.hurt_x ~= nil then
        data.info.box_frames = (data.info.box_frames or 0) + 1
    end

    local now = wall_now()
    if now and data.info.wall_base == nil then data.info.wall_base = os.time() end
    if wall.fresh then
        -- 秒が切り替わったフレーム（os.clock が使えないときに解析側が補間する）
        data.info.wall_ticks = data.info.wall_ticks or {}
        local t = data.info.wall_ticks
        t[#t + 1] = { frames_captured + 1, wall.prev_s }
    end
    local row = {
        num(stage_timer), num(round_no),
        num(safe(function() return sRound.play_timer end)) or MISSING, num(fight_st),
        (now and data.info.wall_base) and math.floor((now - data.info.wall_base) * 1000) or MISSING,
    }
    for _, p in ipairs({ p1, p2 }) do
        for _, c in ipairs(PLAYER_COLUMNS) do
            local v = num(p[c])
            if v == nil then v = MISSING end
            row[#row + 1] = v
        end
    end
    frames_captured = frames_captured + 1
    data.frames[frames_captured] = row
    if frames_captured == 120 then
        -- 試合の途中で技名の表を読んでおく（試合終了時にキャラが片付けられていても保存できるように）
        pcall(read_move_names, 0)
        pcall(read_move_names, 1)
    end
end

re.on_frame(function()
    pcall(wall_update)
    local ok, err = pcall(read_frame)
    wall.fresh = false
    if not ok then last_error = tostring(err) end
end)

-- REFramework メニュー（Insert キー）> Script Generated UI
re.on_draw_ui(function()
    if not imgui.tree_node(SCRIPT_NAME) then return end
    local changed
    changed, recording = imgui.checkbox(T("記録する", "Record"), recording)
    changed, autosave = imgui.checkbox(T("試合終了時に自動保存", "Auto-save at end of match"), autosave)
    if LIVE_EDITION then
        changed, record_online = imgui.checkbox(T("オンライン対戦も記録する（ランクマッチ・カジュアル・ルーム）", "Record online matches (Ranked / Casual / Room)"), record_online)
        if changed then save_settings() end
        imgui.text(T("  制限を外した REFramework が必要です。自己責任で（アカウント停止のおそれ）。試合中は何も表示しません。",
            "  Needs a REFramework that keeps scripts loaded online. Use at your own risk (ban risk). Nothing is shown during a match."))
    end
    local ja
    changed, ja = imgui.checkbox("日本語 / Japanese", lang == "ja")
    if changed then
        lang = ja and "ja" or "en"
        save_settings()
    end
    local KIND = { replay = T("リプレイ", "Replay"), online = T("オンライン対戦", "Online match"), offline = T("オフライン", "Offline") }
    imgui.text(T("いまの試合: ", "Current match: ") .. (KIND[match_kind or ""] or "-")
        .. (online_skipped and T("（記録しない）", " (not recorded)") or ""))
    imgui.text(T("記録フレーム数: ", "Frames recorded: ") .. tostring(frames_captured))
    if last_saved then imgui.text(T("最後の保存: ", "Last saved: ") .. last_saved) end
    if last_error then imgui.text(T("エラー: ", "Error: ") .. last_error) end
    if jump_msg then imgui.text(T("場面ジャンプ: ", "Jump: ") .. jump_msg) end
    if imgui.button(T("今すぐ保存", "Save now")) then
        if save() then clear() end
    end
    imgui.same_line()
    if imgui.button(T("バッファを消去", "Clear buffer")) then clear() end
    imgui.tree_pop()
end)
