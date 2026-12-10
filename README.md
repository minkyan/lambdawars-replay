## Other Lambda Wars Repos

- [Lambda Wars replay system](https://github.com/minkyan/lambdawars-replay) (current)
- [Lambda Wars post-game report](https://github.com/minkyan/lw-postmatch)

## Lambda Wars replay system

Record a match from a listen server and replay it in-game with real units, native selection,
team colours, minimap, fog of war, player POV and the HUD clock. Work in progress; scripts are
Python 3.4 for the game's embedded interpreter (no f-strings).

## Files
| File | Role |
|---|---|
| `lambdawars/python/autorun_once/lw_trace.py` | Recorder: samples every unit/building each second into `traces/<map>_<date>_<time>.jsonl`. Also writes the POV files and the client-side team colours (`lw_teamcolors.json`). |
| `lambdawars/python/autorun_once/lw_replay.py` | Player (server side): loads a trace, creates frozen real units, POV selection/faction/resources, team fog, HUD clock. |
| `lambdawars/python/autorun_once/lw_replay_panel.py` | Client-side control panel (play/pause, speed, seek, Player POV, Fog). Also mirrors the followed player's selection onto the native HUD. |
| `lambdawars/traces/cw_A_1796342652.jsonl` | Sample trace (map `hlw_woodland`, Combine vs Rebels, old format: no names, colours or map in header). |
| `install.ps1` | Copies the above into a game install. |

## Install
```powershell
.\install.ps1 "C:\Program Files (x86)\Steam\steamapps\common\Lambda Wars"
```
Or copy the `lambdawars` folder over the game's `lambdawars` folder.

## Use (listen server)
```
lw_record            start recording (call again, or lw_record_stop, to stop)
lw_record_auto 1     enable automatic recording of every game (works in the lobby too)
lw_record_auto 0     disable it; without an argument it prints the current state
                     (persists in lw_record_auto.flag and survives restarts)
lw_replay            list recent recordings
lw_replay <name>     load the newest recording whose name contains <name>; starts playing
lw_replay_last       load and play the newest recording
```

Start the game on the same map the recording was made on (the console warns if it differs).

The panel has play/pause, restart, speed and seek buttons, plus:

* **Player POV** — `Free camera`, then one button per player. Selecting a player follows their
  camera, mirrors their selection, switches the HUD faction and shows their resource amounts.
  The mirrored selection uses the game's native selection, so selection circles, the unit panel
  and the ability/build menu appear normally (no debug overlay lines).
* **Fog** — `POV fog` (exactly what the followed player sees), `All players`, or `No fog`.

POV also shows the followed player's factory queues on the native building panel, renders
under-construction buildings as translucent blueprints, and (for the recording client) mirrors
the placement preview and the opened build/ability menu onto the replay HUD.

Console equivalents:

```
lw_replay_pov <owner|name>    0 = free camera
lw_replay_fog <0|owner|-1>    fog only: all players / player / no fog
lw_replay_info                prints player names and owner numbers
```

Recording with `lw_record` / `lw_record_auto` does not require cheats.

Loading a replay automatically sets `sv_cheats 1` on the server because the replay toggles
cheat-flagged cvars such as `sv_fogofwar`. You do not need to enable cheats yourself or launch
with `+sv_cheats 1`.

Launch options for a listen server: `-console -insecure +sv_lan 1 +maxplayers 4 +map <map>`.

## Trace format (`.jsonl`, one sample per line)
`t` (game seconds), `p` (per-owner stats), `e` (entities: `[owner, kind, type_index, x, y, hp%, build%, vis_mask, yaw]`,
kind 0 unit / 1 building / 2 control point), `vo` (owner order for `vis_mask` bits), `types` (type name table, grows),
and in the first samples: `fac` (owner to faction), `pinfo` (name, team, faction per owner), `map`, `gt0` (game clock
offset), `pcol` (owner to team colour, newest wins; 0-255).

### POV sidecar files
Next to `<trace>.jsonl`:

* `<trace>.cam.jsonl` — `{t, p:{owner:{c:[x,y,z,pitch,yaw], s:[[x,y],...], i:[entity indices], m:[x,y]}}}`
  camera/mouse/selection keyframes at 5 Hz.
* `<trace>.evt.jsonl` — `{t, o, x, y, s:[[x,y],...]}` right-click move orders.
* `<trace>.ccam.jsonl` — `{t, o, c:[x,y,z,pitch,yaw]}` exact view angles from the recording client.
* `<trace>.ui.jsonl` — `{t, o, pvw:[model,x,y,z,yaw,valid,scale,name], menu:[[ability,...],...]}`
  placement preview and opened build/ability menu from the recording client.

## Known issues / not done
- Exact camera rotation is only recorded for the recording client. Other human clients get camera
  position/follow, selection and orders from the server, and the replay auto-aims their camera at
  their selection/army.
- POV selection positions are recorded at 5 Hz. Older traces only stored positions when the
  selection changed, so their POV selection can be less accurate after units move.
- Factory queues (`bq`) and placement preview/build-menu data (`ui`) are new trace fields; older
  traces do not have them. Queue progress is approximated because the trace stores progress, not
  the original build duration.
- Placement preview and opened build menus are client-only state. They are recorded for the
  recording client; other players' POVs fall back to the normal root ability menu.
- Tech/research state is not in the trace; the build menu uses the local replay owner's tech state
  (normally all available in sandbox).
- Building production queues are not recorded, so selecting a factory shows an empty queue.
- Team colours: applied through the unit's networked `overrideteamcolor`; old traces have none.
- Buildings under construction fall back to plain prop ghosts.
- No unit ids in traces, so identity between samples is matched by nearest position; units can
  occasionally swap.
- The HUD clock is driven by writing `gamerules.gametime`; behaviour near match end is untested.
- Replay-time animation relies on setting unit velocity and ground entity each frame; units are
  frozen and invulnerable (no combat effects).
- `lw_replay_anim`, `_seek`, `_speed`, `_play`, `_pause`, `_clear`, `_stop`, `_info` exist for
  the panel/debugging.
- A manual `lw_record` stops automatically when the map changes (including returning to the lobby
  after a match). Traces with no player units or under ~10 seconds of usable match time are ignored
  by `lw_replay`/`lw_replay_last`, so short lobby/loading fragments do not hide the real match.
- `lw_record_auto` is a client command so it can be enabled in the lobby; the server watches the
  `lw_record_auto.flag` file and starts/stops recording automatically.
- Recording/state/panel disk I/O is done in background threads; `lw_trace.log` reports
  `HITCH`, `CLIENT HITCH` and `SLOW SAMPLE` lines to tell whether a pause came from the sampler.
