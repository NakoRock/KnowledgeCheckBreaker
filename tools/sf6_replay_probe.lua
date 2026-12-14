-- sf6_replay_probe.lua  (REFramework / Street Fighter 6) 調査用・一時的に使うスクリプト  第2版
--
-- リプレイ画面のシークバーでゲームが内部的にどの処理を呼んでいるかを調べ、
-- スクリプトから同じ処理を呼んで該当場面へ飛べるかを試す。
--
-- 置いただけでは何もしない。REFramework メニュー > Script Generated UI > SF6 Replay Probe のボタンを押したときだけ動く。
-- [監視]
--   1. リプレイ再生中に「1. 監視を開始」
--   2. シークバーで 戻る / 進む / 別ラウンドへ / コマ送り・コマ戻し などを一通り操作
--   3. 「2. 記録を保存」 → reframework/data/sf6punish_probe_calls.json（型の情報は sf6punish_probe_types.json）
-- [実験]  スクリプトから直接呼んでみる（結果は画面の表示と sf6punish_probe_tests.json）
-- 調べ終わったら、このファイルは autorun から削除してよい。

local NAME = "SF6 Replay Probe v2"
local TYPES = { "app.BattleReplayDataManager", "app.battle.BattleReplayController", "app.esports.ReplayUICtrl",
    "via.network.BattleReplay", "app.battle.bBattleFlow" }
-- bBattleFlow は巨大なので、名前にこれらを含む処理だけ見る
local FLOW_WORDS = { "replay", "pause", "seek", "skip", "rewind", "back", "snap", "round" }
-- 毎フレーム呼ばれる処理（記録が埋まるので見ない）
local NOISY_PREFIX = { "get_", "set_", "update", "Update", "Is", "TryGet", "GetReplayData", "onUpdate", "roundFinish",
    "doUpdate", "<", ".ctor" }
local PER_METHOD = 40
local MAX_EVENTS = 20000
local MAX_HOOKS = 400

local status = "待機中"
local hooks, hooked = 0, false
local events, counts = {}, {}
local tests = {}
local ctrl = nil          -- app.battle.BattleReplayController（毎フレーム呼ばれる処理から拾う）
local ui = nil            -- app.esports.ReplayUICtrl
local catching = false

local function safe(fn, default)
    local ok, v = pcall(fn)
    if ok and v ~= nil then return v end
    return default
end

local function has_word(s, words)
    s = string.lower(s or "")
    for _, w in ipairs(words) do
        if string.find(s, w, 1, true) then return true end
    end
    return false
end

local function noisy(name)
    for _, p in ipairs(NOISY_PREFIX) do
        if string.sub(name, 1, #p) == p then return true end
    end
    return false
end

local function mgr() return safe(function() return sdk.get_managed_singleton("app.BattleReplayDataManager") end) end

local function state()
    local s = safe(function()
        local gB = sdk.find_type_definition("gBattle")
        local g = gB:get_field("Game"):get_data(nil)
        local r = gB:get_field("Round"):get_data(nil)
        return { st = g.stage_timer, round = r.RoundNo, fight_st = g.fight_st }
    end, {})
    if ctrl then
        s.paused = safe(function() return ctrl:call("get_IsReplayPaused") end)
        s.seek = safe(function() return ctrl:call("get_IsSeek") end)
        s.skip_frame = safe(function() return ctrl:call("GetSkipFrame") end)
    end
    local m = mgr()
    if m then
        s.rewind_now = safe(function() return m:call("get_IsRewindNow") end)
        s.rewind_active = safe(function() return m:call("get_IsActiveRewind") end)
        s.rewind_frame = safe(function() return m:call("get_RewindFrame_") end)
        s.rollfwd_frame = safe(function() return m:call("get_RollforwardFrame_") end)
    end
    return s
end

local function state_text(s)
    return string.format("R%s st=%s fight_st=%s 一時停止=%s シーク中=%s 巻き戻し=%s/%s",
        tostring(s.round), tostring(s.st), tostring(s.fight_st), tostring(s.paused), tostring(s.seek),
        tostring(s.rewind_now), tostring(s.rewind_active))
end

-- 型の一覧（ReplayUICtrl のフィールドの型も辿る＝シークバー部品を見つけるため）
local function collect_types()
    local found, seen = {}, {}
    local function add(td)
        local name = td and safe(function() return td:get_full_name() end)
        if not name or seen[name] then return end
        seen[name] = true
        found[#found + 1] = td
    end
    for _, nm in ipairs(TYPES) do add(sdk.find_type_definition(nm)) end
    local uitd = sdk.find_type_definition("app.esports.ReplayUICtrl")
    for _, f in ipairs(uitd and safe(function() return uitd:get_fields() end, {}) or {}) do
        local ft = safe(function() return f:get_type() end)
        local nm = ft and safe(function() return ft:get_full_name() end)
        if nm and string.sub(nm, 1, 4) == "app." and not string.find(nm, "`", 1, true) then add(ft) end
    end
    return found
end

local function dump_types(found)
    local out = {}
    for _, td in ipairs(found) do
        local t = { name = td:get_full_name(), methods = {}, fields = {} }
        for _, m in ipairs(safe(function() return td:get_methods() end, {})) do
            local params = {}
            for _, pt in ipairs(safe(function() return m:get_param_types() end, {})) do
                params[#params + 1] = safe(function() return pt:get_full_name() end, "?")
            end
            t.methods[#t.methods + 1] = { name = safe(function() return m:get_name() end, "?"), params = params,
                ret = safe(function() return m:get_return_type():get_full_name() end, "?") }
        end
        for _, f in ipairs(safe(function() return td:get_fields() end, {})) do
            t.fields[#t.fields + 1] = { name = safe(function() return f:get_name() end, "?"),
                type = safe(function() return f:get_type():get_full_name() end, "?"),
                static = safe(function() return f:is_static() end, false) }
        end
        out[#out + 1] = t
    end
    json.dump_file("sf6punish_probe_types.json", { types = out })
end

local function arg_values(args, nparams)
    local vals = {}
    for i = 3, math.min(2 + nparams, 8) do
        local a = args[i]
        vals[#vals + 1] = { i64 = safe(function() return sdk.to_int64(a) end), f = safe(function() return sdk.to_float(a) end) }
    end
    return vals
end

local function start_hooks()
    if hooked then return end
    local found = collect_types()
    pcall(dump_types, found)
    for _, td in ipairs(found) do
        local tname = td:get_full_name()
        local is_flow = tname == "app.battle.bBattleFlow"
        for _, m in ipairs(safe(function() return td:get_methods() end, {})) do
            if hooks >= MAX_HOOKS then break end
            local mname = safe(function() return m:get_name() end, "")
            if mname ~= "" and not noisy(mname) and (not is_flow or has_word(mname, FLOW_WORDS)) then
                local key = tname .. "::" .. mname
                local nparams = safe(function() return m:get_num_params() end, 0)
                local ok = pcall(sdk.hook, m, function(args)
                    local c = (counts[key] or 0) + 1
                    counts[key] = c
                    if c <= PER_METHOD and #events < MAX_EVENTS then
                        local e = state()
                        e.t, e.m, e.args = os.clock(), key, arg_values(args, nparams)
                        events[#events + 1] = e
                    end
                end, function(retval) return retval end)
                if ok then hooks = hooks + 1 end
            end
        end
    end
    hooked = true
    status = "監視中（" .. hooks .. " 個の処理）。シークバーを一通り操作してから「2. 記録を保存」"
end

local function save_calls()
    local c = {}
    for k, v in pairs(counts) do c[#c + 1] = { m = k, n = v } end
    table.sort(c, function(a, b) return a.n < b.n end)
    json.dump_file("sf6punish_probe_calls.json", { hooks = hooks, counts = c, events = events })
    status = "記録を保存しました（呼び出し " .. #events .. " 件）"
end

-- 実験用: 毎フレーム呼ばれる処理から、操作対象のオブジェクトを拾う
local function start_catch()
    if catching then return end
    catching = true
    local function catcher(tname, mname, setter)
        local td = sdk.find_type_definition(tname)
        local m = td and td:get_method(mname)
        if m then
            pcall(sdk.hook, m, function(args)
                local obj = safe(function() return sdk.to_managed_object(args[2]) end)
                if obj then setter(obj) end
            end, function(retval) return retval end)
        end
    end
    catcher("app.battle.BattleReplayController", "IsChangeRound", function(o) ctrl = o end)
    catcher("app.esports.ReplayUICtrl", "Update", function(o) ui = o end)
    catcher("app.esports.ReplayUICtrl", "update", function(o) ui = o end)
end

local function run_test(label, fn)
    local before = state()
    local ok, res = pcall(fn)
    local rec = { label = label, ok = ok, result = tostring(res), before = before, t = os.clock() }
    tests[#tests + 1] = rec
    status = label .. ": " .. (ok and "呼び出し成功" or ("エラー " .. tostring(res)))
    pcall(json.dump_file, "sf6punish_probe_tests.json", tests)
end

-- 実験の直後の状態も残す（数フレーム後に処理が終わるため）
re.on_frame(function()
    local last = tests[#tests]
    if last and not last.after and os.clock() - last.t > 0.5 then
        last.after = state()
        pcall(json.dump_file, "sf6punish_probe_tests.json", tests)
    end
end)

local back_n = 120
local round_n = 2

re.on_draw_ui(function()
    if not imgui.tree_node(NAME) then return end
    imgui.text(status)
    imgui.text("[監視]")
    if not hooked and imgui.button("1. 監視を開始") then
        local ok, err = pcall(start_hooks)
        if not ok then status = "エラー: " .. tostring(err) end
    end
    if imgui.button("2. 記録を保存") then pcall(save_calls) end
    imgui.same_line()
    if imgui.button("記録を消去") then events, counts = {}, {}; status = "記録を消去しました" end

    imgui.text("[実験]")
    if not catching then
        if imgui.button("A. 実験の準備") then start_catch(); status = "準備しました（リプレイ再生中に下のボタンを使う）" end
    else
        imgui.text(state_text(state()) .. (ctrl and "" or "  ※操作対象をまだ拾えていません"))
        if imgui.button("一時停止") then run_test("一時停止", function() return ctrl:call("SetPauseReplay", true) end) end
        imgui.same_line()
        if imgui.button("再開") then run_test("再開", function() return ctrl:call("SetPauseReplay", false) end) end
        local ch, v = imgui.slider_int("戻すフレーム数", back_n, 1, 3600)
        if ch then back_n = v end
        if imgui.button("B. 指定フレーム戻す (BackFrame)") then
            run_test("BackFrame " .. back_n, function() return mgr():call("BackFrame", nil, back_n) end)
        end
        if imgui.button("C. 指定フレーム戻す (BackReplay)") then
            run_test("BackReplay " .. back_n, function() return ctrl:call("BackReplay", back_n, false) end)
        end
        if imgui.button("D. 指定フレーム進む (SkipReplay)") then
            run_test("SkipReplay " .. back_n, function() return ctrl:call("SkipReplay", false, false, back_n) end)
        end
        if imgui.button("E. 指定フレーム進む (RollForward)") then
            run_test("RollForward " .. back_n, function() return mgr():call("RollForward", nil, back_n) end)
        end
        local ch2, v2 = imgui.slider_int("ラウンド", round_n, 0, 4)
        if ch2 then round_n = v2 end
        if imgui.button("F. ラウンドへ移動 (ReqChangeRound)") then
            run_test("ReqChangeRound " .. round_n, function() return ctrl:call("ReqChangeRound", round_n) end)
        end
    end
    imgui.tree_pop()
end)
