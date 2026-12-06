# Lambda Wars replay system

Record a match from a listen server and replay it in-game with real units, native selection, minimap, fog of war
and the HUD clock. Work in progress; scripts are Python 3.4 for the game's embedded interpreter (no f-strings).

## Files
| File | Role |
|---|---|
| `lambdawars/python/autorun_once/lw_trace.py` | Recorder: samples every unit/building each second into `traces/<map>_<date>_<time>.jsonl`. Also a client-side collector for player team colours (`lw_teamcolors.json`). |
| `lambdawars/python/autorun_once/lw_replay.py` | Player (server side): loads a trace, creates frozen real units, team fog, HUD clock. |
| `lambdawars/python/autorun_once/lw_replay_panel.py` | Client-side control panel (play/pause, speed, seek, view buttons). |
| `lambdawars/traces/cw_A_1796342652.jsonl` | Sample trace (map `hlw_woodland`, Combine vs Rebels, old format: no names, colours or map in header). |
| `install.ps1` | Copies the above into a game install. |

## Install
```powershell
.\install.ps1 "C:\Program Files (x86)\Steam\steamapps\common\Lambda Wars"
```
Or copy the `lambdawars` folder over the game's `lambdawars` folder.

## Use (listen server, `sv_cheats 1`)
```
lw_record            start recording (call again, or lw_record_stop, to stop)
lw_replay            list recent recordings
lw_replay <name>     load the newest recording whose name contains <name>; starts playing
lw_replay_last       load and play the newest recording
```
Start the game on the same map the recording was made on (the console warns if it differs). The panel has
play/pause, restart, speed, seek and view buttons: *All players* (combined vision of everyone) and one per team
("Team N") or per player when alone on a team.

Launch options for a listen server: `-console -insecure +sv_lan 1 +sv_cheats 1 +maxplayers 4 +map <map>`.

## Trace format (`.jsonl`, one sample per line)
`t` (game seconds), `p` (per-owner stats), `e` (entities: `[owner, kind, type_index, x, y, hp%, build%, vis_mask, yaw]`,
kind 0 unit / 1 building / 2 control point), `vo` (owner order for `vis_mask` bits), `types` (type name table, grows),
and in the first samples: `fac` (owner to faction), `pinfo` (name, team, faction per owner), `map`, `gt0` (game clock
offset), `pcol` (owner to team colour, newest wins; 0-255).

## Known issues / not done
- Team colours: applied through the unit's networked `overrideteamcolor` (needs more testing); old traces have none.
- Buildings under construction fall back to plain prop ghosts.
- No unit ids in traces, so identity between samples is matched by nearest position; units can occasionally swap.
- The HUD clock is driven by writing `gamerules.gametime`; behaviour near match end is untested.
- Replay-time animation relies on setting unit velocity and ground entity each frame; units are frozen and invulnerable
  (no combat effects).
- `lw_replay_anim`, `lw_replay_fog`, `_seek`, `_speed`, `_play`, `_pause`, `_clear`, `_stop`, `_info` exist for the panel/debugging.
