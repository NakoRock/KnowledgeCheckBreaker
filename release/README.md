# Knowledge Check Breaker v1.4.0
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
- **Reads**: after a move that leaves the opponent minus on block, did they stop, or continue with a special/super cancel or the next hit of a target combo? If they stop you should press; if they continue you should block (and punish if the follow-up is minus). Shows how each of these reads went
- **Reactable moments**: moves you could have stopped with a button after seeing them start (including cancels and follow-ups), and moments where Drive Impact pressed on reaction was guaranteed. Shows how many frames you had to press (the window) and whether a human can react in that time
- **Mashing while minus**: the opposite — the opponent's string ended with them plus, yet you pressed a button. Also summarized per opponent move, so you learn which moves are plus on block
- **Your offense**: moments where you got hit after the opponent blocked your attack — you got punished, your string had a gap, or you pressed while minus. With the damage you took
- **Close-range plus / Okizeme**: when you are 2F+ plus at throw range (after a block, etc.), and every okizeme after a knockdown at any distance — what you did (meaty, delayed strike, throw, wait, …), what they did (block, mash, tech, delayed tech, …), and whether it led to damage, with a success rate per action
- **Getting hit**: moments where the opponent's attack started hitting you (later hits of a combo and throws you teched are not counted), with the cause (thrown, beaten during startup, whiff punished, hit on wake-up, hit in the air, …). When it is the same moment as one of the tables above, what to do is shown too
- **Timeline**: all of the above laid out along each round, one lane per type. Click a marker to play that moment and see the cause and what to do
- **Trends**: across matches — causes of getting hit, the opponent moves that hit you most, and how your missed-punish rate and times hit change
- **Training list**: the moments you missed, grouped per opponent move and sorted by how often you missed them (also saved as JSON for a Training Mode mod)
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
5. Captures, reports and videos pile up with every match. The "Older than 3 / 5 / 7 / 10 days" buttons on the report list delete older captures
   (`sf6punish_*.json` in `reframework/data`), reports and videos after showing how many files and MB will go (this cannot be undone).
   The trends are kept.

### Gaps in the opponent's pressure
The tool measures the **gap**: frames from the end of your blockstun until the opponent's next attack connects.
With a gap of N frames, any move with startup ≤ N that reaches in time would have interrupted.
A follow-up that lands on your first free frame (e.g. Ken's cr.MK → M Jinrai Kick) is not a true blockstring; it is shown as a **0F gap**. No normal button can interrupt it — only moves invincible or armored from frame 1 (e.g. Drive Impact).

- **Could interrupt**: you had an interrupt but blocked
- **Lost the mash**: you pressed a button but were beaten; a faster move would have worked
- **Mashed into trap**: no move was fast enough (frame trap) and you got hit; blocking was correct
- **Interrupted**: the opponent cancelled the blocked move into something else (Drive Rush, special, target combo, Super) and you hit them during it (shown here, not as a punish)

Besides cancel-based strings, re-pressed strings (e.g. jab, jab → crouching MK) are judged for gaps up to 10 frames (marked "(re-press)").
Re-pressed strings where **you** were plus are judged under "Taking your turn" below instead (it was your turn, not theirs).
When the opponent was plus and the gap only exists because **they delayed** the next button (pressed at once, it could not be interrupted), it is marked "**Delayed (a read)**" and listed only under "All pressure gaps" (interrupting is a read, so it is not in what-to-do, the training list or the timeline).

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

### Reads (cancels and target combos)
After a move that leaves them minus on block (a jab, say), the opponent has two choices:

- **Stop** → you are plus. Pressing a button wins
- **Continue** (cancel into a special or super, or the next hit of a target combo) → the gap is too short, so your button gets caught. If the follow-up is minus on block, blocking gets you a punish

Example: jab ×3 → light Jinrai Kick. Press and Jinrai beats you; block and you can punish Jinrai. Target combos work the same way: skip the next hit and they lose to your button, do it and they win.

The "Reads" table in the report lists these moments.

- **They continued**: a gap in their pressure that is too short to interrupt (a frame trap), where the move before it would have left you plus had they stopped.
  Results: **Lost the read (your button got caught)**, **Won the read (blocked)** (when the follow-up is punishable), **Blocked (still their turn)**, **Got hit**.
  The note shows "Blocked, X leaves them −N F (punish with Y)" and "Had they stopped: you +N F"
- **They stopped**: they stopped after a move they (that character) have continued from — in this match or in another recorded match.
  Results: **Won the read (took your turn)**, **Waited (they stopped)**, **Lost the exchange**. These go into the "read" training item instead of "take your turn"
- **Delayed (a read)** moments from the gaps table are listed here too
- Per opponent move: how often they stopped, what they continued into, reads won/lost, and their tendency this match (3+ times; e.g. "Mostly continues → block")
- "Advantage if they stopped" is measured in this match (or official frame data). "Advantage after blocking the follow-up" is the value measured right there, then official frame data, then the same string blocked at a similar distance in this match
- Only choices that actually appear in your captures are used; unseen cancels or follow-ups are never guessed. Follow-ups from specials (e.g. Jinrai Kick's extra inputs) and cancels into command grabs are not included
- Only "pressed and got caught" counts as a lost read (pressing the right read but losing the exchange, or not blocking, don't)

### Reactable moments
Shows **how many frames after the opponent's move started you could still press in time (the window)**.
A gap in a string doesn't mean you can react to it (e.g. cr.MK cancelled into Drive Rush → HP: you can't see the HP start and press a jab in time).
On the other hand, slow moves (e.g. Akuma's f+MP) and cancelled or follow-up specials can sometimes be stopped after you see them.

**How fast can people react?** Roughly 15–20 game frames from the move showing on screen to your button press
(the reaction itself is about 9–15F, plus display and input lag; shorter if you're waiting for it, longer if you don't know what's coming). The window is graded like this:

| Window | Shown as |
|---|---|
| 22F or more | Easy on reaction |
| 18–21F | Reactable |
| 15–17F | Hard (if you're waiting for it) |
| 13–14F | Very hard |
| 12F or less | Not on reaction (not listed) |

For online matches (Live edition captures) each threshold is 2F stricter for network delay. Both can be changed in `punish_config.json` (`reaction_frames`, `reaction_live_extra`).

- **Could stop it with a button on reaction**: your move would hit and reach before the opponent's hitbox comes out (or their projectile appears). Among options in the same grade, normals that need no meter are shown first
- **Drive Impact on reaction was guaranteed**: Drive Impact pressed after seeing the opponent's special (including cancels and follow-ups) would hit, and reach, before they finish the move. Assumptions:
  - Drive Impact hits 26F after you press it and armors up to 2 hits (3+ hits, or getting hit instead of blocking, means it isn't guaranteed)
  - Armored hits include the ones you actually blocked **and the ones that would have hit you if you had pressed it** (the opponent's hitbox reached your hurtbox)
  - Hits absorbed by armor delay it by their hitstop, estimated from the hitstop of your actual block
  - A move that lands on the very first frame your blockstun ends (it looks like a true blockstring, e.g. Ken's cr.MK → M Jinrai Kick) counts too: Drive Impact pressed so it comes out on that frame absorbs it
  - Its reach is learned from the impacts that hit in your matches (2.4 until learned; fix it with `impact_reach`)
  - You need at least 1 Drive bar and must not be in Burnout
  - **Moments where Drive Impact would still lose are not listed** (using the damage and notes in the official frame data):
    - an armored hit has the **armor break** property
    - the damage taken through armor (recoverable / white damage) would KO you (several hits of one move count as that move's damage, i.e. the total of all hits)
    - the opponent's move has **its own armor** when the impact hits (e.g. Gladius, Phalanx; if the notes don't say which frames, armor is assumed until its active frames end)
  - Further cancels to escape are not considered. Airborne opponents (anti-airs) are not covered
  - Moments with a regular punish are left to the punish table
  - If you hit the opponent with something else before they finished the move, it is shown as "**Stopped it another way**" (a success)
- Gap rows also get "On reaction: Reactable (19F window)" or "Not on reaction". A gap you can't react to is one you have to interrupt on a read
- They also appear in the timeline's "Reaction" lane and in the training list as **Stop on reaction** and **Impact on reaction**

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

### Close-range plus / Okizeme
Moments where, on the opponent's first free frame, **you could act 2F or more earlier and were within normal throw range** (after a block, after a blocked jump-in, or other).
**Okizeme after a knockdown is recorded at any distance** (marked "outside throw range").
After a hit that did not knock down, moments where a move would have linked from that advantage (a combo) are not counted.
What you started within 10F (after a forward dash or Drive Rush, within 10F of it ending) and what the opponent did are recorded; it is a **success when your action led to damage** (trades included).

- **What you did**: meaty strike, delayed strike, throw, command throw, block / walk back, backstep, jump
  - **Meaty strike**: lands no later than the opponent's fastest move (4F). At +2 that is moves up to 6F startup (6F trades)
  - **Delayed strike**: lands after that. Catches delayed techs, but can lose to a fast mash (throws included)
  - **Overhead**: your strike hit an opponent who was blocking crouched
  - **Too-early meaty**: on okizeme, your move whiffed before they woke up and you were still recovering, or had less than 2F of advantage left (shown as the advantage that remained; minus while recovering). Getting hit there is counted as "Meaty too early"
- **What the opponent did**: block (standing / crouching), mash, invincible move, throw tech (0F), delayed tech (1F or later, with how late), jump, backstep, Drive Parry
  - **Invincible moves** use the same rule as "Reversal punished" (OD moves, supers and CAs with invincibility or a counter; a non-OD Shoryuken counts as a mash). Whether their invincibility covered your action is shown too (e.g. a throw-invincible-only move against your meaty strike)
- **Matchup**: whether your action beats theirs (for reference; success is decided by actual damage)
- **Hit during your offense**: times you got hit while attacking, by reason (their invincible move, their mash beat your delayed strike, meaty too early, other)

Success rate per action, what the opponent did when it failed, and their action and block-stance breakdown are shown per match and on the trends page.

### Getting hit
Moments where the opponent's attack **started** hitting you (later hits of a combo and hits while knocked down are not counted). Causes:

- **Same moment as a table above**: got punished, string interrupted, pressed while minus, follow-up too slow, hit in a gap of a string, mashed while minus and got beaten, lost while taking your turn.
  Then **what to do** from that table is shown too (the interrupt you had, the move that wins, block, …)
- **Reversal punished**: you took a **Punish Counter** in the recovery of an OD move, a super (SA/CA) or Drive Reversal that is invincible (fully, strike, throw, projectile or anti-air) or a counter move, after it was blocked or whiffed. Specials that use no meter (e.g. a non-OD Shoryuken) are not counted here, even when invincible. Counted here even when it is also the same moment as a table above (got punished, etc.). Invincibility and counters come from the official move notes. When a move can't be matched to the official data by name, a move that spent Drive (one OD) or super meter and had no hurtbox or throw hurtbox until its attack came out is treated as an invincible move (same for the opponent's invincible moves in Close-range plus / Okizeme)
- **Throw tech / Slightly delayed tech / Delayed tech (whiffed)**: a normal throw you pressed right after blocking or waking up (a throw tech) whiffed and you got hit in its recovery. Split by how late you pressed it after you could act (0F = throw tech, 1-4F = slightly delayed tech, 5F or later = delayed tech). A throw pressed after doing something else, or later than 15F, is not treated as a tech. Counted here even when it is also the same moment as a table above
- **Classified from your state when hit**: thrown, Drive Impact, wake-up, in the air, **jump-in (no anti-air; only moves the opponent started in the air, not rising moves like Shoryuken)**, trade, beaten during startup, your move lost, whiff punished,
  hit after your move was blocked, guard broken (mix-up), while parrying, while dashing, projectile, neutral.
  These say what happened, not what you should have done (the right answer depends on the situation)

The situation column also shows counter hits, the corner, Burnout and whether the opponent came in with Drive Rush.

### Timeline
The top of each report shows every moment along the time of each round.

- Switch between **Defense** and **Offense** with the buttons on top (your choice is saved). Defense: Damage, Punish, Interrupt, Your turn, Mashing, Reads, Reaction. Offense: Offense and Close-range plus / Okizeme
- One lane per type. Toggle types with the buttons above (saved).
  Untick "Show successes too" to hide successful punishes, interrupts and turns (✓)
- Gray lines are health (solid: you, dashed: opponent)
- **Moments within 1 second of each other are treated as one group** (e.g. getting hit in a gap = an Interrupt and a Damage moment). A white bar on top marks several moments at the same time;
  markers of the same type that overlap show a count
- Click a marker to **play that moment on video**, with the cause and what to do above the video (without a recording, the details are shown below). Moments of the same group are listed together.
  Next / previous in the player (N / P) walks through the visible moments in time order
- Getting-hit moments play 2 seconds before and after (`video.damage_lead_seconds` / `damage_after_seconds`)

### Excluding moves
In the "Punish options" table of a report, untick "Use" to remove a move from punish/interrupt/turn-taking candidates
(this applies to your own moves; the opponent's moves used for "Mashing while minus" are not affected).
The setting is per character and applies to all reports (only works in reports opened through the watcher).

## Trends and training list
Open it with "Trends →" at the top of the report list or a report (only through `start_watch.bat`). Analyzed matches are stored in
`KnowledgeCheckBreaker/analyzer/match_history.json`; on the first start, earlier captures are added too (about 0.5 s each).

- **Missed-punish rate and times hit over time**: a dot per match and a 5-match average line
- **How you get hit**: count, share and average damage per cause, the opponent moves that hit you most, and per opponent character
- **Reads (by opponent move)**: per opponent character and move, how often they stopped or continued (and into what), and reads won/lost
- **Close-range plus / Okizeme**: success rate per action, what the opponent did when it failed, their action and block-stance breakdown, hits during your offense
- Filter by your character, the opponent and the range (last 10 / 30 / 100 matches or all)
- **Only online matches and replays are counted** (not CPU or Training; change with `trend_sources`)
- **Which side is you**: the side whose name matches `my_names`. Captures without names (live captures etc.) use **the characters you play**
  (characters from matches identified by name, and characters that appear in 25% or more of all matches). Mirror matches can't be decided and are skipped.
  Set `my_characters` to character numbers to decide it yourself (e.g. Ken = `[10]`; the numbers are the keys of `framedata.json`)

### Training list
Missed moments grouped by "opponent character × opponent move" (interrupts: "move → next move"), most-missed first.
Types: **punish, interrupt, take your turn, don't mash (block), read, stop on reaction, impact on reaction**, and **getting hit** the same way by the same move twice or more.

The same list is written as JSON (`kcb_training_list.json`) to the reports folder and SF6 `reframework/data`, so a Training Mode mod can read it with
`json.load_file("kcb_training_list.json")`. Moves also carry the game's internal number (`opp_action_id`) and name (`opp_action_internal`).

```json
{
  "format": "kcb_training_list", "version": 1,
  "items": [{
    "id": "punish-10-2-903", "type": "punish",
    "my_char_id": 10, "opp_char_id": 2, "opp_char": "Luke",
    "opp_action_id": 903, "opp_action_internal": "SPA_...", "opp_move": "Heavy Flash Knuckle",
    "situation": {"advantage": 12, "distance": 1.85},
    "answer": {"move": "Crouching Medium Punch (6F)", "fastest": "Standing Light Punch (4F)"},
    "stats": {"chances": 5, "success": 1, "missed": 4, "last_seen": "2026-12-15 13:41:03"},
    "examples": [{"report": "sf6punish_....html", "capture": "sf6punish_....json", "round": 0, "stage_timer": 1234}]
  }]
}
```

- `type`: `punish` / `interrupt` (with `next_action_id`, `situation.gap_frames`) / `turn` / `block` (`answer.opp_beats_with` = the opponent move that wins) / `read` (below) / `react` (stop on reaction; `answer.move` = the move to press) / `impact` (Drive Impact on reaction; `answer.move` = `"DRIVE_IMPACT"`) / `defense` (`situation.cause`)
- `react` and `impact` come with `situation.reaction_window` (frames after the opponent's move starts that you can still press) and `situation.after_cancel` (whether it was a cancel or follow-up)
- `read` is the stop-or-continue choice after `opp_action_id`: `followups` (what they continued into: `action_id`, `internal`, `move`, `count`, `gap_frames`, `block_advantage` = your advantage after blocking it),
  `followup_moves` (names of moves they have continued into), `opp_choices` (`stopped` / `continued` counts), `kind` (`cancel` / `tc`),
  `situation.advantage` (your advantage if they stop), `answer.if_stopped` (the move that wins if they stop), `answer.if_continued` (`"guard"`), `answer.punish` (punish for the follow-up).
  A Training Mode mod can have the dummy randomly stop after `opp_action_id` or continue into a `followups` move
- `situation.advantage` is your frame advantage; `distance` is center-to-center (2.0 ≈ one Training Mode grid square)
- `examples`: up to 5, newest first (`stage_timer` is the frame number inside the capture)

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
- **Only the moments shown in the report are kept**, with a few seconds around each (rows of the punish, gap, turn, reads, reaction, mashing, offense and getting-hit tables; 2 seconds each side for getting hit; nearby moments are joined).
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
| `reaction_frames` | Reaction windows for "Reactable moments" (default `{"easy": 22, "ok": 18, "hard": 15, "very_hard": 13}`). Windows shorter than `very_hard` are not listed |
| `reaction_live_extra` | Frames added to those for online matches (Live edition; default 2, for network delay) |
| `impact_reach` | Drive Impact reach (center-to-center) used for "Drive Impact on reaction". 0 (default) = learned from impacts that hit in your matches (2.4 until learned) |
| `jump_lead_frames` | How many frames before the scene ▶ jumps to (default 90 = 1.5 s) |
| `server_port` | Report server port (default 8765) |
| `open_browser_after_match` | `true` = also bring the browser to the front after matches recorded while you play (default `false`: the game keeps focus) |
| `video` | Recording (see "Reviewing moments on video"). `enabled` record / `sources` which matches (`replay`, `online`, `offline` = CPU & Training) / `capture` `window` (SF6 window only) or `monitor` (whole monitor) / `window_exe` executable name of the window / `clips` `true` = keep only the moments / `keep` matches to keep / `quality` lower = better (20-32) / `encoder` `auto`, `nvenc`, `amf`, `qsv`, `x264` / `monitor` display number / `offset_ms` display delay correction / `lead_seconds`, `after_seconds` how long before/after the moment 🎬 plays / `damage_lead_seconds`, `damage_after_seconds` the same for getting-hit moments (2 s each) |
| `my_characters` | Your character numbers (e.g. `[10]` = Ken), used to decide your side in captures without names. Empty = guessed from the characters you play |
| `trend_sources` | Matches used for trends and the training list (default `["online", "replay"]`; add `"offline"` for CPU and Training) |

Measured data is stored in `analyzer/learned_moves.json`, excluded moves in `analyzer/excluded_moves.json` and match history in `analyzer/match_history.json`.
Keep these files and `punish_config.json` when updating to carry over your data.

## Frame data
`analyzer/framedata.json` was built from the official frame data on streetfighter.com (as of 2026-12-12, commands retrieved 2026-12-14, damage and the armor break / armor notes retrieved 2026-12-15; English and Japanese move names, startup and commands).
Move names and frame data belong to CAPCOM. See `KnowledgeCheckBreaker/tools/README_tools.md` for updating after balance patches.

## Credits / references
- [Python](https://www.python.org/) (bundled; Python Software Foundation License, see `KnowledgeCheckBreaker/python/LICENSE.txt`)
- [REFramework](https://github.com/praydog/REFramework) by praydog
- Game data locations: [rkaganda/SF6_replay_capture](https://github.com/rkaganda/SF6_replay_capture), [shotokan-sf6/mods](https://github.com/shotokan-sf6/mods) (docs/capture-reference.md, export_moves.lua approach)
- Hitbox reading: [WistfulHopes/SF6Mods](https://github.com/WistfulHopes/SF6Mods) (info_display.lua / disp_hitboxes.lua)

## License
All rights reserved — this is not open source. See `LICENSE.txt`.
You may use it, read the code and change it for your own use. **Redistributing it (changed or not) and publishing modified versions
are not allowed without permission**; share a link to the [Nexus Mods page](https://www.nexusmods.com/streetfighter6/mods/4535) instead.
