# Knowledge Check Breaker v1.2.1
**Pass every knowledge check — no frame data homework required.**
A missed-punish and frame-trap finder for Street Fighter 6 replays.

日本語の説明は [README_JA.md](README_JA.md) にあります。

## Why I made this
Every time a new character drops, you either study their frame data or keep getting robbed by moves you could have punished
and pressure you could have interrupted, until you finally look it up. I got tired of that, so I made this.
Just play your replay: it tells you which moves you could have punished, where the pressure had gaps,
and which "frame traps" you should have simply blocked.

## What it does
Play back a match replay and this tool lists:

- **Missed punishes**: moments where a guaranteed punish was possible but you didn't take it (with the move that would have worked and the distance)
- **Gaps in the opponent's pressure**: moments where you could have interrupted but blocked, and moments where you mashed into a frame trap
- **Taking your turn**: after the opponent's string ended minus (but with no guaranteed punish), whether you pressed a move that reaches and beats their fastest button
- **Mashing while minus**: the opposite — the opponent's string ended with them plus, yet you pressed a button. Also summarized per opponent move, so you learn which moves are plus on block
- **Your offense**: moments where you got hit after the opponent blocked your attack — you got punished, your string had a gap, or you pressed while minus. With the damage you took
- Press **▶** on a row and the replay running in SF6 jumps to just before that moment
- With recording turned on, press **🎬** to watch that moment on video (needs ffmpeg; frame stepping and slow motion)

```
Play a match → replay it from the Battle Log at normal speed
            → at the end of the match the capture script (REFramework) saves the data
            → the analyzer (running in the background) opens a report in your browser
```

> **Testing note**
> The author has only tested this while playing **Ken**. It is designed to work with every character,
> but move-name mapping and reach measurement have not been verified for other characters. Please report anything that looks wrong.

> **Language**: English by default. Japanese is also available (see "Language" below).

---

## Why do I have to watch the replay?
The official REFramework automatically unloads Lua scripts during online matches (an anti-cheat safeguard), so this mod can't record
Ranked or Casual matches live. That's why it records while you watch the replay afterwards.
I know watching every replay is a hassle. If enough people want it, I'll look into ways to skip that step.
Meanwhile, spend the replay time with my other mod, [Salt to Sweat](https://www.nexusmods.com/streetfighter6/mods/4495): it turns your Ranked losses into a workout.
Do your push-ups while the replay plays, then read the report. Perfect.

## Requirements
- Street Fighter 6 (Steam, Windows)
- [REFramework](https://github.com/praydog/REFramework) for SF6
- A web browser
- (For recording) [ffmpeg](https://ffmpeg.org/) 8.0 or later — `setup.bat` can install it with winget

Python is bundled (`KnowledgeCheckBreaker/python`), so you don't need to install it.

## Installation
1. **Install REFramework**: download the SF6 zip from the REFramework releases and put `dinput8.dll` in the SF6 folder (where `StreetFighter6.exe` is).
2. **Extract this mod** into the SF6 folder. You get:
   - `reframework/autorun/sf6_punish_capture.lua` (in-game capture script)
   - `KnowledgeCheckBreaker/` (analyzer)
3. **Double-click `KnowledgeCheckBreaker/setup.bat`** and answer the questions:
   - Language (日本語 / English)
   - Your CFN name (guessed from your captures if there are any; press Enter to accept, `-` to analyze both players)
   - Whether to use recording (it looks for ffmpeg, offers to install it with winget, and tests screen recording)
   - It also checks that REFramework and the capture script are in place.
   - Answer Y to "Start the watcher now?" to start right away.
4. **From then on, double-click `KnowledgeCheckBreaker/start_watch.bat`.** While the console window is open, new captures are analyzed automatically.
   - Report list: http://127.0.0.1:8765/ (it opens in your browser when the watcher starts)
   - Matches recorded while you play (online matches in the Live edition, CPU / Training) don't bring the browser to the front,
     so the game keeps focus. The page already open in the browser switches to the new report by itself
     (if you are looking at it, it shows "New report is ready" instead). Replays still open the report as before.
   - Run `setup.bat` again to change the settings.

<details><summary>Manual setup (punish_config.json)</summary>

Open `KnowledgeCheckBreaker/analyzer/punish_config.json` in Notepad. Keep the double quotes `"` and the brackets `[ ]`.

```json
"my_names": ["Ryu_Main"],
"language": "en",
```
- Several accounts: `"my_names": ["Ryu_Main", "Ken_Sub"],`. Leaving `YourCFNName` analyzes both players.
- If you accidentally break the file (e.g. delete a quote), the console window tells you which line to fix.
- If SF6 is installed somewhere unusual and isn't found, set `sf6_data_dir` to `…\Street Fighter 6\reframework\data`.
</details>

## Language
- **Reports and console**: choose in `setup.bat` (or set `"language"` in `punish_config.json` to `"en"` / `"ja"` and restart `start_watch.bat`).
- **In-game menu**: tick **"日本語 / Japanese"** in the REFramework menu (the choice is remembered).
  Messages shown after pressing ▶ follow the report's language.
- Move names come from the official English and Japanese frame data pages.

## Recommended first step: record your moves' reach in Training Mode
The official frame data has no **reach** values, so the tool measures each move's reach from the in-game hitboxes.
Moves that have not been measured show as "Not measured", and scenes where such a move might have reached
are shown as **"Needs check"** instead of "Missed".

Moves are also measured during matches, but doing this once makes the results accurate right away:

1. In Training Mode, pick the character you play (any opponent/position; the move does not need to hit)
2. From a **neutral standing position**, perform each move you use to punish (2–3 times each is recommended)
   - Specials: Light, Medium, Heavy and OD versions. Super Arts too if you punish with them
   - Not measured: moves done mid-combo / from a cancel, in the air, second hits or follow-ups
3. Press `Insert` to open the REFramework menu → **Script Generated UI → Knowledge Check Breaker → Save now**
4. If the watcher is running, the capture is loaded immediately (check the "Punish options" table in the report)

This also saves the character's move-name table, so move names display correctly.
If moves you never use keep causing "Needs check", untick them (see "Excluding moves" below).

## Usage
1. After a match, play the replay from the Battle Log **at normal speed to the end**.
2. The report opens automatically. Red = missed, green = punished, yellow = needs checking.
3. Press **▶** to jump the SF6 replay to ~1.5 s before that moment.
   - If the replay already ended (results screen), start playback again first.
   - Replays you navigate with ▶ are not auto-saved again.
4. "← Back to report list" (top-left) returns to the report list.

### Gaps in the opponent's pressure
The tool measures the **gap**: frames from the end of your blockstun until the opponent's next attack connects.
With a gap of N frames, any move with startup ≤ N that reaches in time would have interrupted.

- **Could interrupt**: you had an interrupt but blocked
- **Lost the mash**: you pressed a button but were beaten; a faster move would have worked
- **Mashed into trap**: no move was fast enough (frame trap) and you got hit; blocking was correct
- **Interrupted**: the opponent cancelled the blocked move into something else (Drive Rush, special, target combo, Super) and you hit them during it (shown here, not as a punish)

Besides cancel-based strings, re-pressed strings (e.g. jab, jab → crouching MK) are judged for gaps up to 10 frames (marked "(re-press)").
Re-pressed strings where **you** were plus are judged under "Taking your turn" below instead (it was your turn, not theirs).

### Taking your turn
When the opponent's string (normals, or normals cancelled into a special) ends and you are plus but have no guaranteed punish
(for example their last move is −1 to −3 on block), it is your turn. The tool checks whether you pressed a move that hits before
the opponent's fastest normal or throw (usually 4F).
At +a frames against an opponent whose fastest move is o frames, a move with startup ≤ a + o − 1 that reaches wins (a + o trades).

- **Took your turn**: you pressed and it hit or was blocked. If it took too long to connect and would have lost to their fastest button, the note says so
- **Could take turn**: you had a move that wins but didn't press (also when the opponent pressed again while minus and you blocked or got hit)
- **Lost the exchange**: you pressed but got hit first. The note says whether you pressed too late or the move was too slow / too short
- **Whiffed**: you pressed but it didn't connect (the opponent backed off, or it was out of range)
- **No move wins**: you were plus, but no move is fast enough and reaches (walking forward is the answer)

This is not a guarantee like a punish: invincible reversals, parries, backdashes and jumps can still beat you.
The opponent's fastest move comes from the official frame data (normals and throws only; counters and follow-ups are not counted).

### Mashing while minus
The opposite of taking your turn: the opponent's string ended with them plus (or even), so it was their turn, yet you pressed a button
within 6 frames after your blockstun ended. It counts only when one of the opponent's normals or throws, pressed as soon as they could act,
would have hit you first (based on when your move's hitbox appeared, and the opponent's reach).

- **Got beaten**: the opponent's move hit you first (or you traded)
- **Got away with it**: nothing bad happened because the opponent didn't press — but their fastest button would have beaten you

The gaps table only shows moments where the opponent actually attacked again. This one also catches the times you got away with it.
Moments already shown in the gaps table as "Lost the mash" / "Mashed into trap" are counted in the summary but not listed twice.

The report also shows a **summary per opponent move**: how many times each move left you minus and how often you mashed after it.
Moves that are plus on block are exactly the knowledge checks to remember.
Moves you never mashed after are listed too, with 0, under "All moves that left you minus" (collapsed),
so you can confirm you held still after a specific move (e.g. M. Bison's back + HK, Evil Knee, +1 on block).

- Pressing at even (0F) is counted only when your move is slower than the opponent's fastest (a 4F vs 4F trade is not counted)
- Supers are not counted, since many are invincible. Reversals with invincible moves (e.g. OD Shoryuken) can be the right choice; the tool cannot tell invincibility apart

### Your offense
The same moments seen from the attacker's side: after the opponent blocked your attack, **you got hit** because of your own offense.
Listed largest damage first, with a total of the damage you lost this way. Moments where you didn't get hit (the opponent missed the punish, didn't interrupt) are not listed.

- **Got punished**: the move you put on their guard was punishable, and they punished it
- **String interrupted**: you cancelled into the next part of your string (Drive Rush, special, target combo) and got hit in the gap
- **Follow-up too slow**: you were plus or even, but the move you pressed next (within 10F, `link_gap_max_frames`) lost to theirs — there was a gap, or it didn't reach
- **Pressed while minus**: your move left you minus, yet you pressed again within 6F (`mash_max_delay`) and their move hit you first (trades included)

The Frames column is from your side (e.g. "You -3F"). Pressing a Super is not counted. Being interrupted by an invincible reversal counts too, since the tool can't tell invincibility apart.

### Excluding moves
In the "Punish options" table of a report, untick "Use" to remove a move from punish/interrupt/turn-taking candidates
(this applies to your own moves; the opponent's moves used for "Mashing while minus" are not affected).
The setting is per character and applies to all reports (only works in reports opened through the watcher).

## Reviewing moments on video (optional)
Set `enabled` under `video` in `punish_config.json` to `true` and the screen is recorded with **ffmpeg** while a match is being captured
(while a replay plays, and during online matches in the Live edition). Press **🎬** on a report row to play the recording from just before that moment —
SF6 doesn't need to be running.

```json
"video": {
  "enabled": true,
```

- **Needs ffmpeg**: answer yes to recording in `setup.bat` and it can install ffmpeg with winget. Manually: install [ffmpeg](https://ffmpeg.org/) and add it to PATH (e.g. `winget install Gyan.FFmpeg`), put `ffmpeg.exe` in
  `KnowledgeCheckBreaker/tools/`, or set `video.ffmpeg` to the path of `ffmpeg.exe`. **ffmpeg 8.0 or later** is recommended (records only the SF6 window);
  6.0-7.x record the whole monitor.
- Turn it on by answering yes in `setup.bat`, or set `video.enabled` to `true` in `punish_config.json`.
- Recording is done by `start_watch.bat` (the watcher); keep its window open. It prints "Video: recording on (encoder …)" when enabled.
- It uses your graphics card's encoder (tries NVIDIA NVENC → AMD AMF → Intel QSV), so the load on the game is small.
  If none works it falls back to the CPU (x264, 720p), which can be heavier.
- **Only the SF6 window is recorded** (Windows Graphics Capture): windows and notifications on top don't show up, and any monitor works.
  If the SF6 window isn't found or ffmpeg is too old, it falls back to recording the whole monitor (`video.monitor`, main by default).
  If it records black, switch SF6 to borderless/windowed, or set `video.capture` to `"monitor"`.
- No audio is recorded.
- When a match isn't saved (quit midway, reviewed with ▶, replay already saved), its recording is deleted automatically.
- **Only the moments shown in the report are kept**, with a few seconds around each (rows of the punish, gap, turn, mashing and offense tables; nearby moments are joined).
  They are cut without re-encoding, so there's no quality loss and it takes seconds; the full-match recording is then deleted.
  Rows that only appear in "All blocks" get 🎬 only if they fall inside a kept part. Set `video.clips` to `false` to keep whole matches.
- Videos are stored in `KnowledgeCheckBreaker/analyzer/reports/videos/`; only the newest `video.keep` matches (default 30) are kept.
  Usually tens of MB per match, depending on the number of moments (100-200 MB if whole matches are kept).

### Player controls
| Action | Key |
|---|---|
| Play / pause | Space |
| Step back / forward 1 frame | ← / → (pauses) |
| Replay from just before the moment | R |
| Speed 0.25x / 0.5x / 1x | 1 / 2 / 3 |
| Next / previous moment in the same table | N / P |
| Close | Esc |

While playing it shows how far you are from the moment (red line), e.g. "12F before".
If the video is a few frames off, adjust it with Sync −/+ (saved for all reports).

---

## Known limitations

### Move names may be inaccurate
- Move names are guessed by converting the game's internal names (e.g. `ATK_2MK`, `SPA_SYORYU_START`) to official names.
  When an internal name looks like a command (`ATK_4HK`, `SPA_236K_L`) it is matched against the official command list, so moves
  that haven't been measured yet still get their official names. Romanized names (`SPA_HADO`, …) are matched by measured startup.
- Jump attacks are not in the official data, so they are shown as "Jumping Heavy Kick" ("Neutral / Diagonal Jumping …" for characters
  with different moves for each). Drive Impact, Drive Reversal and Drive Rush are named from the internal names (Drive Reversal is a guess).
- Specials that can't be matched to an official move are shown as "Special #2" (the game's internal number) or "8PP" (the command).
- Special-move strength (L/M/H/OD) is inferred from the internal name, the order of move IDs and the measured startup.
  Strengths with identical startup (e.g. Medium and OD Shoryuken-type moves for many characters) cannot be told apart and may
  be shown as "Unidentified" or, rarely, under the wrong strength.
- Names appear once the character has been captured at least once; a character seen for the first time may show move numbers or internal names.
- English names are taken from the official English frame data page and matched to the Japanese page row by row.

### Some moves cannot be measured
The following may not be measured, or may be measured incorrectly, and tend to show as "Not measured" / "Needs check":

- Air moves, moves performed mid-combo or from a cancel, second hits and follow-ups
- Charge moves and moves only available from stances or powered-up states
- Counter/parry-type moves whose hitbox does not appear right away
- Moves with inconsistent startup (e.g. Drive Rush) are ignored as unreliable
- Projectiles are measured from the projectile's hitbox (some projectile behaviors may not be measured correctly)
- Super Art startup is corrected for the super freeze (verified only with Ken's SA1 and SA2)
- Character-specific mechanics (traps, remote attacks, etc.) are not specifically handled

### Judgement
- Play replays at **normal speed**; fast-forwarding drops frames and the report shows a warning.
- Invincibility (e.g. reversals through short gaps) is not considered.
- Only post-block punishes, pressure gaps, taking your turn and mashing while minus after blocking (and, on offense, getting hit after your attack was blocked) are covered. Parry punishes, jump-ins and whiff punishes are not.
- A punish is judged only from the recovery of the move you blocked. If the opponent cancels it (Drive Rush, special, target combo, Super), what they do next is up to them, so it is not counted as a punish opportunity.
- **Jumping to a different round does not work reliably.** When ▶ needs to skip to another round, the replay may not move or may stop partway.
  Jumps within the round currently playing work. Workaround: play (or skip) the replay to that round yourself, then press ▶ again.
- After taking over a replay (player control), ▶ jumping may be unstable.

### Other
- **Use mods at your own risk.** REFramework loads at startup, so it is also active in online matches.
  If that concerns you, disable it (e.g. rename `dinput8.dll`) when playing online.
- Game updates may break the capture until the script or REFramework is updated.

## Settings (`KnowledgeCheckBreaker/analyzer/punish_config.json`)
| Key | Meaning |
|---|---|
| `my_names` | Your CFN name(s), e.g. `["Ryu_Main"]`. Left as `YourCFNName` = analyze both players |
| `language` | `"en"` (default) or `"ja"` — language of reports and console |
| `sf6_data_dir` | SF6 `reframework\data` folder. Empty = auto-detect |
| `include_od` / `include_super` | Include OD moves / SA & CA as punish candidates (only when you have the meter) |
| `advantage_offset` | Frame-advantage correction |
| `link_gap_max_frames` | Max gap treated as a re-pressed string (default 10). Also used for "Follow-up too slow" on offense |
| `turn_min_advantage` | Smallest advantage (frames) shown in the "Taking your turn" table (default 1). Smaller ones stay in the full list |
| `turn_opponent_startup` | Override the opponent's fastest move startup used for taking your turn (default: from frame data, usually 4) |
| `mash_max_delay` | Presses within this many frames after blockstun count as mashing while minus (default 6). Also used for "Pressed while minus" on offense |
| `jump_lead_frames` | How many frames before the scene ▶ jumps to (default 90 = 1.5 s) |
| `server_port` | Report server port (default 8765) |
| `open_browser_after_match` | `true` = also bring the browser to the front after matches recorded while you play (default `false`: the game keeps focus) |
| `video` | Recording (see "Reviewing moments on video"). `enabled` record / `sources` which matches (`replay`, `online`, `offline` = CPU & Training) / `capture` `window` (SF6 window only) or `monitor` (whole monitor) / `window_exe` executable name of the window / `clips` `true` = keep only the moments / `keep` matches to keep / `quality` lower = better (20-32) / `encoder` `auto`, `nvenc`, `amf`, `qsv`, `x264` / `monitor` display number / `offset_ms` display delay correction / `lead_seconds`, `after_seconds` how long before/after the moment 🎬 plays |

Measured data is stored in `analyzer/learned_moves.json` and excluded moves in `analyzer/excluded_moves.json`.
Keep these two files and `punish_config.json` when updating to carry over your data.

## Frame data
`analyzer/framedata.json` was built from the official frame data on streetfighter.com (as of 2026-12-12, commands retrieved 2026-12-14; English and Japanese move names, startup and commands).
Move names and frame data belong to CAPCOM. See `KnowledgeCheckBreaker/tools/README_tools.md` for updating after balance patches.

## Credits / references
- [Python](https://www.python.org/) (bundled; Python Software Foundation License, see `KnowledgeCheckBreaker/python/LICENSE.txt`)
- [REFramework](https://github.com/praydog/REFramework) by praydog
- Game data locations: [rkaganda/SF6_replay_capture](https://github.com/rkaganda/SF6_replay_capture), [shotokan-sf6/mods](https://github.com/shotokan-sf6/mods) (docs/capture-reference.md, export_moves.lua approach)
- Hitbox reading: [WistfulHopes/SF6Mods](https://github.com/WistfulHopes/SF6Mods) (info_display.lua / disp_hitboxes.lua)
