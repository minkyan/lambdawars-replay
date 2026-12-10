# lw_replay.py - in-game replay player. Python 3.4, bytecode-compiled by the game; no f-strings.
# Spawns ghost props from a trace file (traces/<name>.jsonl[.gz], written by lw_trace.py) and plays it back.
# Console (listen server):
#   lw_replay [name]        no name: list the newest recordings; with a name (any part of it): load the newest match
#   (everything else is on the replay panel)
# Older console commands, still available:
#   lw_replay_load <name>   load traces/<name>(.jsonl|.jsonl.gz) and start paused at 0
#   lw_replay_play / lw_replay_pause / lw_replay_stop
#   lw_replay_speed <x>     1 = real time
#   lw_replay_seek <secs>   jump to game time (seconds)
#   lw_replay_pov <owner>    follow a player: their camera, selection, order arrows and fog
#                            (0 = free camera / all players, -1 = no fog)
#   lw_replay_fog <0|owner> same as lw_replay_pov (kept for older panels)
#   lw_replay_info
# Test hook: lw_replay_auto.txt in the game folder holds a trace name; it is loaded at game time 20 and
# played at speed 20, with stats in lw_replay.log.
def _lwrp_main():
    import os, json, gzip, math, time, traceback, importlib
    from srcbuiltins import RegisterPerFrameMethod
    cwd = os.getcwd()
    logp = os.path.join(cwd, 'lw_replay.log')
    R = {'samples': [], 'types': [], 'fac': {}, 'name': None, 't': 0.0, 'speed': 1.0, 'playing': False,
         'fog': 0, 'ghosts': {}, 'pairs': {}, 'last': None, 'errs': 0, 'stats': {}, 'models': {},
         'zcache': {}, 'animmode': 0, 'gt0': 0.0, 'pcol': {}, 'gdt': 0.0, 'pinfo': {}, 'tmap': None, 'real': True, 'rpool': {}, 'rused': {}, 'rslots': {}, 'real_ids': set(), 'realfail': set(), 'omap': {}, 'uinfo': {}, 'selstats': None, 'selkind': 0, 'selyaw': 0, 'sel': None, 'selinfo': None, 'gl': [], 'lastclick': None, 'mouse_logged': False, 'astate': {}, 'aents': {}, 'dbg': [], 'dbgn': 0, 'seqcache': {}, 'arate': 1.0, 'fowm': None, 'created': 0, 'nomodel': {}, 'isserver': None,
         'pov': 0, 'povname': None, 'cam': {}, 'ccam': {}, 'camok': {}, 'seltrk': {}, 'selitrk': {}, 'mousetrk': {}, 'evts': [], 'fb_cam': {}, 'shown_ents': [], 'tracepath': None, 'state_active': False,
         'origfac': None, 'origres': None, 'origcaps': None, 'rest': 0.0, 'fired': set(), 'loc': None, 'viewgen': 0, 'qnow': {}, 'qtypes': [], 'qapplied': {},
         'pvwtrk': {}, 'menutrk': {}, 'pvwent': None, 'pvwname': None}

    # state file is written from a background thread: a slow disk/AV scan can never stop the game thread
    SW = {'q': None, 'thread': None, 'errs': 0}
    def state_writer_start():
        try:
            import queue as _queue, threading as _threading
        except Exception:
            return False
        try:
            SW['q'] = _queue.Queue(maxsize=8)
            def run():
                while True:
                    item = SW['q'].get()
                    if item is None:
                        break
                    tmp, final, data = item
                    ok = False
                    for _try in range(20):
                        try:
                            with open(tmp, 'w') as f:
                                f.write(data)
                            os.replace(tmp, final)
                            ok = True
                            break
                        except Exception:
                            try:
                                time.sleep(0.01)
                            except Exception:
                                pass
                    if not ok:
                        SW['errs'] += 1
            th = _threading.Thread(target=run)
            try:
                th.daemon = True
            except Exception:
                pass
            th.start()
            SW['thread'] = th
            return True
        except Exception:
            return False
    state_writer_start()

    def state_write(tmp, final, data):
        if SW['q'] is not None:
            try:
                try:
                    SW['q'].put_nowait((tmp, final, data))
                except Exception:
                    try:
                        SW['q'].get_nowait()
                    except Exception:
                        pass
                    SW['q'].put_nowait((tmp, final, data))
                return
            except Exception:
                pass
        try:
            with open(tmp, 'w') as f:
                f.write(data)
            os.replace(tmp, final)
        except Exception:
            SW['errs'] += 1

    def w(*a):
        try:
            with open(logp, 'a') as f:
                f.write('%.1f ' % time.time() + ' '.join(str(x) for x in a) + '\n')
        except Exception:
            pass

    w('state file writer: %s' % ('background' if SW['q'] is not None else 'synchronous (threading unavailable)'))

    def gglob():
        for mod in ('gamerules', 'srcbuiltins', 'gameinterface', 'builtins'):
            try:
                g = getattr(importlib.import_module(mod), 'gpGlobals', None)
                if g is not None:
                    return g
            except Exception:
                pass
        return None

    def is_server():
        # DispatchSpawn only exists in the server's entities module
        if R['isserver'] is None:
            try:
                from entities import DispatchSpawn
                R['isserver'] = True
            except Exception:
                R['isserver'] = False
            w('is_server', R['isserver'])
        return R['isserver']

    def say(msg):
        w(msg)
        line = '[replay] ' + msg + chr(10)
        try:
            from srcbuiltins import Msg
            Msg(line)
        except Exception:
            try:
                print(line)
            except Exception:
                pass

    def setcvar(name, val):
        try:
            from gameinterface import ConVarRef
            r = ConVarRef(name)
            r.SetValue(val)
            w('cvar', name, '->', r.GetString())
            return True
        except Exception:
            w('cvar set failed', name, traceback.format_exc().splitlines()[-1])
        try:
            from gameinterface import engine
            engine.ServerCommand(name + ' ' + str(val) + chr(10))
        except Exception:
            pass
        return False

    # ------------------------------------------------------------ loading
    def load(name):
        base = os.path.join(cwd, 'traces')
        cands = [name, name + '.jsonl', name + '.jsonl.gz', os.path.join(base, name), os.path.join(base, name + '.jsonl'),
                 os.path.join(base, name + '.jsonl.gz')]
        path = None
        for c in cands:
            if os.path.isfile(c):
                path = c
                break
        if path is None:
            say('trace not found: ' + name)
            return False
        if R.get('pov'):
            restore_local()
        capture_local()
        opener = gzip.open if path.endswith('.gz') else open
        samples, types, fac = [], [], {}
        pinfo, tmap, pcol, gt0v = {}, None, {}, [0.0]
        with opener(path, 'rt', errors='replace') as f:
            for line in f:
                try:
                    d = json.loads(line)
                except Exception:
                    continue
                if 'types' in d:
                    types = list(d['types'])
                fac.update(d.get('fac', {}))
                if d.get('pinfo'):
                    pinfo.update(d['pinfo'])
                if d.get('pcol'):
                    pcol.update(d['pcol'])
                if d.get('gt0') is not None:
                    gt0v[0] = d['gt0']
                if d.get('map'):
                    tmap = d['map']
                if d.get('p') and d.get('e') is not None:
                    d['_types'] = types
                    samples.append(d)
        if len(samples) < 5:
            say('recording is too short or has no usable player units: ' + path)
            say('it was probably a lobby/loading fragment; load an older match instead')
            return False
        try:
            miss = [t for t in types if not model_for(t)]
            say('types %d, without a model: %s' % (len(types), ' '.join(miss)))
            if os.path.exists(os.path.join(cwd, 'lw_replay_diag.txt')):
                diag_models(types)
                diag_seqs(types)
        except Exception:
            w('model coverage failed', traceback.format_exc().splitlines()[-1])
        try:
            xs = [r[3] for d in samples for r in d['e']]
            ys = [r[4] for d in samples for r in d['e']]
            R['bounds'] = [min(xs), min(ys), max(xs), max(ys)]
        except Exception:
            R['bounds'] = None
        clear_ghosts()
        clear_preview()
        real_clear()
        R.update({'gt0': gt0v[0], 'pcol': pcol, 'pinfo': pinfo, 'tmap': tmap, 'fog': 0, 'omap': {}, 'samples': samples, 'types': types, 'fac': fac, 'name': name, 't': samples[0]['t'], 'playing': False,
                  'pairs': {}, 'seen': {}, 'last': None, 'pov': 0, 'povname': None, 'tracepath': path, 'state_active': True,
                  'shown_ents': [], 'fired': set(), 'rest': 0.0, 'stats': dict(R.get('stats') or {}, dirty=True)})
        load_pov_files()
        say('loaded %s: %d samples, %.0f s, factions %s | POV: %s' % (name, len(samples), samples[-1]['t'], json.dumps(fac),
            ', '.join('%s=%d' % (p[0], p[1]) for p in players()) or 'none'))
        setcvar('sv_cheats', 1)
        setcvar('sv_fogofwar', 1)
        R['playing'] = True
        set_rate(min(4.0, max(0.25, R['speed'])))
        write_state(True)
        try:
            import gamerules as _gr
            for nm in dir(_gr.gamerules):
                if 'time' in nm.lower() or 'clock' in nm.lower():
                    try:
                        w('gamerules time attr', nm, repr(getattr(_gr.gamerules, nm))[:80])
                    except Exception:
                        pass
        except Exception:
            pass
        try:
            cur = ''
            try:
                from gameinterface import ConVarRef
                cur = str(ConVarRef('host_map').GetString()).replace(chr(92), '/').split('/')[-1]
                if cur.endswith('.bsp'):
                    cur = cur[:-4]
            except Exception:
                cur = str(getattr(gglob(), 'mapname', '') or '')
            if tmap and cur and tmap != cur:
                say('WARNING: this replay was recorded on %s but the current map is %s. Start it with: map %s, then load it again.' % (tmap, cur, tmap))
        except Exception:
            pass
        gm = gamemode_name().lower()
        if 'sandbox' in gm:
            clear_real()
            R['sweep_until'] = time.time() + 60.0
            R['sweep_next'] = 0.0
        else:
            clear_real()
            R['sweep_until'] = time.time() + 60.0
            R['sweep_next'] = 0.0
        return True

    def gamemode_name():
        try:
            import gamerules as gr
            g = gr.gamerules
            return type(g).__name__ + ' ' + str(getattr(g, 'info', None) and getattr(g.info, 'name', ''))
        except Exception:
            return '?'

    def clear_real():
        """Remove the real units and buildings (everything owned by a player) so only the replay ghosts remain."""
        n = 0
        try:
            from core.units import unitlist
            for owner in list(unitlist.keys()):
                if owner == 0:
                    continue
                for u in list(unitlist[owner]):
                    if is_ours(u):
                        continue
                    try:
                        u.Remove()
                        n += 1
                    except Exception:
                        R['errs'] += 1
        except Exception:
            w('clear_real failed', traceback.format_exc().splitlines()[-1])
        say('removed %d real units/buildings (mode: %s)' % (n, gamemode_name()))
        return n

    # ------------------------------------------------------------ models
    def model_for(tname):
        if tname in R['models']:
            return R['models'][tname]
        m = None
        try:
            import gamemgr
            ui = gamemgr.dblist['units'][tname]
            m = getattr(ui, 'modelname', None) or None
            if not m:
                ml = getattr(ui, 'modellist', None)
                if ml:
                    m = list(ml)[0]
        except Exception:
            pass
        R['models'][tname] = m
        if not m:
            R['nomodel'][tname] = R['nomodel'].get(tname, 0) + 1
        return m

    def ground_z(x, y):
        k = (int(x) // 32, int(y) // 32)
        if k in R['zcache']:
            return R['zcache'][k]
        z = None
        try:
            if R['fowm'] is None:
                from fow import FogOfWarMgr
                R['fowm'] = FogOfWarMgr()
            from vmath import Vector
            zf = float(R['fowm'].GetHeightAtPoint(Vector(float(x), float(y), 0.0)))
        except Exception:
            zf = 0.0
        try:
            import navmesh
            from vmath import Vector
            q = navmesh.NavMeshGetPositionNearestNavArea(Vector(float(x), float(y), zf + 40.0), 400.0, 256.0)
            if q is not None and hasattr(q, 'z') and abs(float(q.x) - x) < 300 and abs(float(q.y) - y) < 300:
                z = float(q.z)
                R['stats']['nav_ok'] = R['stats'].get('nav_ok', 0) + 1
                if R['stats']['nav_ok'] <= 4:
                    w('ground z nav', (int(x), int(y)), 'nav', round(z, 1), 'fog', round(zf, 1))
        except Exception:
            if not R.get('navwarn'):
                R['navwarn'] = True
                w('nav ground failed', traceback.format_exc().splitlines()[-1])
        if z is None:
            z = zf
        R['zcache'][k] = z
        return z

    # ------------------------------------------------------------ ghosts
    def clear_ghosts():
        for lst in R['ghosts'].values():
            for e in lst:
                try:
                    e.Remove()
                except Exception:
                    pass
        R['ghosts'] = {}
        R['aents'] = {}
        R['astate'] = {}

    def new_ghost(model):
        from entities import CreateEntityByName, DispatchSpawn
        from vmath import Vector
        e = CreateEntityByName('prop_dynamic')
        # The model must be handed over before spawning so the engine precaches it as part of the spawn.
        # (SetModel on a model the map never loaded is a fatal engine error.)
        e.KeyValue('model', model)
        e.SetAbsOrigin(Vector(0.0, 0.0, -8000.0))
        DispatchSpawn(e)
        e.Activate()
        R['created'] += 1
        try:
            mi = e.GetModelIndex()
            if mi <= 0:
                R['badmodel'] = R.get('badmodel', 0) + 1
                if R['badmodel'] < 6:
                    w('ghost model index 0 for', model)
        except Exception:
            pass
        return e

    def set_vis(e, show):
        try:
            from srcbase import EF_NODRAW
            if show:
                e.RemoveEffects(EF_NODRAW)
            else:
                e.AddEffects(EF_NODRAW)
        except Exception:
            R['errs'] += 1

    def set_blueprint(e, on):
        """Render an under-construction building as a transparent blueprint."""
        try:
            from srcbase import RenderMode_t
            if on:
                e.SetRenderMode(RenderMode_t.kRenderTransColor)
                e.SetRenderColor(80, 160, 255)
                e.SetRenderAlpha(135)
            else:
                e.SetRenderMode(RenderMode_t.kRenderNormal)
                e.SetRenderColor(255, 255, 255)
                e.SetRenderAlpha(255)
        except Exception:
            pass

    def clear_preview():
        if R.get('pvwent') is not None:
            try:
                R['pvwent'].Remove()
            except Exception:
                pass
        R['pvwent'] = None
        R['pvwname'] = None

    def update_preview():
        o = R['pov']
        data = pvw_at(o, R['t']) if o and o > 0 else None
        if not data:
            clear_preview()
            return
        try:
            model = str(data[0])
            x, y, z = float(data[1]), float(data[2]), float(data[3])
            yaw = float(data[4])
            ok = bool(data[5])
            scale = float(data[6]) if len(data) > 6 else 1.0
        except Exception:
            clear_preview()
            return
        try:
            if R.get('pvwent') is None or R.get('pvwname') != model:
                clear_preview()
                try:
                    if len(data) > 7 and data[7]:
                        from core.units import PrecacheUnit
                        PrecacheUnit(str(data[7]))
                except Exception:
                    pass
                e = new_ghost(model)
                R['pvwent'] = e
                R['pvwname'] = model
                try:
                    if abs(scale - 1.0) > 0.01:
                        e.SetModelScale(scale)
                except Exception:
                    pass
            e = R['pvwent']
            from vmath import Vector, QAngle
            from srcbase import RenderMode_t
            e.SetAbsOrigin(Vector(x, y, z))
            e.SetAbsAngles(QAngle(0.0, yaw, 0.0))
            set_vis(e, True)
            e.SetRenderMode(RenderMode_t.kRenderTransColor)
            if ok:
                e.SetRenderColor(0, 255, 0)
            else:
                e.SetRenderColor(255, 0, 0)
            e.SetRenderAlpha(150)
        except Exception:
            if not R.get('pvwerr'):
                R['pvwerr'] = True
                w('preview failed', traceback.format_exc().splitlines()[-1])

    def anim_state(e, model, state, prog=1.0):
        """state: 'idle' | 'walk' | 'run' | 'build'. Sets the matching sequence once when it changes."""
        try:
            key = e.entindex()
            if state == 'build':
                try:
                    e.SetCycle(max(0.0, min(0.99, prog)))
                except Exception:
                    pass
            if R['astate'].get(key) == state:
                return
            R['astate'][key] = state
            R['aents'][key] = [e, state, R['aents'].get(key, [None, None, 0.0])[2]]
            cache = R['seqcache'].get(model)
            if cache is None:
                cache = {}
                for nm in ('idle', 'walk', 'run', 'build', 'work'):
                    cache[nm] = find_seq(e, nm)
                for nm in ('walk', 'run'):
                    if cache[nm] < 0:
                        cache[nm] = cache['run'] if nm == 'walk' and cache['run'] >= 0 else cache['idle']
                R['seqcache'][model] = cache
            sq = cache.get(state, -1)
            if sq is None or sq < 0:
                sq = cache.get('idle', -1)
            if sq is not None and sq >= 0:
                e.SetSequence(sq)
                e.ResetSequenceInfo()
                e.SetPlaybackRate(R['arate'])
                R['stats']['anim_set'] = R['stats'].get('anim_set', 0) + 1
            if state in ('walk', 'run'):
                for pn, pv in (('move_x', 1.0), ('move_y', 0.0), ('move_yaw', 0.0)):
                    try:
                        e.SetPoseParameter(pn, pv)
                    except Exception:
                        pass
        except Exception:
            R['errs'] += 1
            if R['errs'] < 6:
                w('anim failed', traceback.format_exc().splitlines()[-1])

    def set_rate(rate):
        R['arate'] = rate
        for lst in R['ghosts'].values():
            for e in lst:
                try:
                    e.SetPlaybackRate(rate)
                except Exception:
                    pass

    OWNER_COL = {'combine': (110, 170, 255), 'rebels': (255, 150, 60)}

    # ------------------------------------------------------------ matching between samples
    def match(i):
        if i in R['pairs']:
            return R['pairs'][i]
        a = R['samples'][i]
        b = R['samples'][i + 1]
        ta, tb = a['_types'], b['_types']
        groups = {}
        for r in b['e']:
            if r[1] == 2 or r[0] == 0:
                continue
            groups.setdefault((r[0], r[1], tb[r[2]] if r[2] < len(tb) else '?'), []).append(r)
        pairs = []
        for r in a['e']:
            if r[1] == 2 or r[0] == 0:
                continue
            key = (r[0], r[1], ta[r[2]] if r[2] < len(ta) else '?')
            cand = groups.get(key)
            best, bd = None, 1e18
            if cand:
                for c in cand:
                    d = (c[3] - r[3]) ** 2 + (c[4] - r[4]) ** 2
                    if d < bd:
                        bd, best = d, c
                if best is not None:
                    cand.remove(best)
            pairs.append((key, r, best))
        for key, lst in groups.items():
            for c in lst:
                pairs.append((key, None, c))
        R['pairs'][i] = pairs
        return pairs

    def seen_table(fogo):
        """(owner, type, x//16, y//16) -> first time a building was visible to the fog owner."""
        tb = R.setdefault('seen', {})
        if fogo in tb:
            return tb[fogo]
        out = {}
        for smp in R['samples']:
            vo = smp.get('vo') or []
            if fogo not in vo:
                continue
            bit = vo.index(fogo)
            ty = smp['_types']
            for r in smp['e']:
                if r[1] != 1 or r[0] == fogo or len(r) < 8 or r[7] < 0:
                    continue
                if (r[7] >> bit) & 1:
                    k = (r[0], ty[r[2]] if r[2] < len(ty) else '?', int(r[3]) // 16, int(r[4]) // 16)
                    if k not in out:
                        out[k] = smp['t']
        tb[fogo] = out
        return out

    def lerp(a, b, f):
        return a + (b - a) * f

    def lerp_ang(a, b, f):
        d = ((b - a + 180.0) % 360.0) - 180.0
        return a + d * f

    SEQ_NAMES = {
        'idle': ['idle_all', 'idle01', 'idle_subtle', 'idle', 'idle1', 'Idle01', 'Idle', 'idle_all_01', 'idle_unarmed', 'standing', 'stand', 'idle_angry'],
        'walk': ['walk_all', 'walk', 'Walk', 'walk01', 'walk_all_Moderate', 'Walk_all', 'walk_unarmed', 'fly'],
        'run': ['run_all', 'run', 'Run', 'run01', 'Run_all', 'run_all_charging', 'run_unarmed', 'fly2', 'fly'],
        'build': ['progress', 'progressA', 'construct'],
        'work': ['building', 'welder_loop', 'console_work_loop', 'working'],
    }
    BAD_SEQ = ('ragdoll', 'ref', 'reference', 'Unknown')

    def seqname(e, q):
        try:
            return str(e.GetSequenceName(q))
        except Exception:
            return ''

    def find_seq(e, state):
        """Best sequence index for the state: common names first, then the activity; -1 if none."""
        import srcbase
        for nm in SEQ_NAMES[state]:
            try:
                q = e.LookupSequence(nm)
                if q is not None and q >= 0:
                    return q
            except Exception:
                pass
        act = {'idle': 'ACT_IDLE', 'walk': 'ACT_WALK', 'run': 'ACT_RUN'}.get(state)
        if act:
            try:
                q = e.SelectWeightedSequence(getattr(srcbase, act))
                if q is not None and q >= 0 and seqname(e, q) not in BAD_SEQ:
                    return q
            except Exception:
                pass
        return -1

    def diag_seqs(types):
        for t in types:
            if not any(k in t for k in ('engineer', 'citizen', 'stalker', 'worker', 'builder')):
                continue
            m = model_for(t)
            if not m:
                continue
            try:
                e = new_ghost(m)
                names = []
                for i in range(0, 700):
                    nm = seqname(e, i)
                    if not nm or nm == 'Unknown':
                        break
                    names.append(nm)
                w('SEQS', t, m, len(names), [n for n in names if any(k in n.lower() for k in ('build', 'work', 'hammer', 'weld', 'repair', 'plant', 'construct', 'crouch_idle', 'cower', 'idle'))])
                e.Remove()
            except Exception:
                w('diag_seqs failed', t, traceback.format_exc().splitlines()[-1])

    def diag_models(types):
        """Log which models have no idle/walk/run sequence (they would show a T-pose)."""
        done = set()
        for t in types:
            m = model_for(t)
            if not m or m in done:
                continue
            done.add(m)
            try:
                e = new_ghost(m)
                res = dict((st, find_seq(e, st)) for st in ('idle', 'walk', 'run', 'build'))
                names = []
                for i in range(0, 14):
                    try:
                        names.append(str(e.GetSequenceName(i)))
                    except Exception:
                        break
                if res['idle'] < 0:
                    w('DIAG', t, m, res, 'seqs', names)
                e.Remove()
            except Exception:
                w('diag failed', t, traceback.format_exc().splitlines()[-1])

    def uinfo(tname):
        c = R['uinfo'].get(tname)
        if c is not None:
            return c
        c = {'speed': 200.0, 'hx': 24.0, 'hy': 24.0, 'health': 100, 'dmg': 0, 'range': 0, 'name': tname}
        try:
            import gamemgr
            ui = gamemgr.dblist['units'][tname]
            c['speed'] = float(getattr(ui, 'maxspeed', 200.0) or 200.0)
            mn, mx = getattr(ui, 'mins', None), getattr(ui, 'maxs', None)
            if mn is not None and mx is not None:
                c['hx'] = max(12.0, (float(mx.x) - float(mn.x)) / 2.0)
                c['hy'] = max(12.0, (float(mx.y) - float(mn.y)) / 2.0)
            c['health'] = int(getattr(ui, 'health', 100) or 100)
            dn = str(getattr(ui, 'displayname', '') or '')
            nm = None
            try:
                from vgui import localize
                nm = localize.Find(dn)
            except Exception:
                nm = None
            if not nm:
                t = dn.lstrip('#')
                for suf in ('_Name',):
                    if t.endswith(suf):
                        t = t[:-len(suf)]
                nm = ''.join((' ' + ch) if (ch.isupper() and i > 0 and not t[i - 1].isupper()) else ch for i, ch in enumerate(t)) or tname
            for pre in ('Reb ', 'Comb ', 'Combine '):
                if nm.startswith(pre) and len(nm) > len(pre):
                    nm = nm[len(pre):]
                    break
            c['name'] = nm
            try:
                for at in list(getattr(ui, 'attacks', None) or [])[:1]:
                    c['dmg'] = float(getattr(at, 'damage', 0) or 0)
                    c['range'] = float(getattr(at, 'maxrange', 0) or 0)
            except Exception:
                pass
        except Exception:
            pass
        R['uinfo'][tname] = c
        return c

    # ------------------------------------------------------------ real (frozen, invulnerable) game units
    def game_owner(trace_owner):
        """Map a trace owner to a game owner. The viewed player (POV, else everyone) becomes the local
        player's own owner, so the game's native fog of war, minimap and selection work from its point of view.
        In POV mode every other player gets a distinct owner number, so their fog is not mixed in."""
        if trace_owner in R['omap']:
            return R['omap'][trace_owner]
        loc = None
        for p in local_players():
            try:
                o = p.GetOwnerNumber()
                if o:
                    loc = o
                    break
            except Exception:
                pass
        if loc is None:
            return None
        tos = sorted(set(int(k) for k in R['fac'].keys()))
        if not tos:
            try:
                tos = sorted(set(int(r[0]) for smp in R['samples'] for r in smp['e'] if r[0]))
            except Exception:
                tos = []
        R['omap'] = {}
        view = R['fog']
        if not view or view == -1:
            # all players / no fog: everybody shares the local owner (union of vision, or everything visible)
            for to in tos:
                R['omap'][to] = loc
        else:
            if view not in tos and tos:
                view = tos[0]
            spare = [o for o in (3, 4, 5, 6, 7, 8, 2) if o != loc]
            for to in tos:
                if to == view:
                    R['omap'][to] = loc
                else:
                    R['omap'][to] = spare.pop(0) if spare else loc
        w('owner map', R['omap'], 'local owner', loc, 'view', view)
        return R['omap'].get(trace_owner)

    def apply_color(ent, trace_owner):
        """Give a replayed unit the team colour its player had in the recorded game."""
        col = R['pcol'].get(str(trace_owner))
        if not col:
            return
        try:
            from srcbase import Color
            ent.overrideteamcolor = Color(int(col[0]), int(col[1]), int(col[2]), 255)
            R['stats']['col_ok'] = R['stats'].get('col_ok', 0) + 1
        except Exception:
            R['stats']['col_fail'] = R['stats'].get('col_fail', 0) + 1
            if R['stats']['col_fail'] < 3:
                w('overrideteamcolor failed', traceback.format_exc().splitlines()[-1])

    def teams():
        """trace owner -> team key. Uses the recorded team numbers; older traces fall back to faction (or one team per player)."""
        out = {}
        tos = sorted(set(int(k) for k in R['fac'].keys()))
        multi = len(set(R['fac'].values())) > 1
        for o in tos:
            pi = R['pinfo'].get(str(o)) or {}
            if pi.get('team') is not None:
                out[o] = 't%s' % pi['team']
            else:
                out[o] = ('f' + str(R['fac'].get(str(o)))) if multi else ('p%d' % o)
        return out

    def views():
        """[(label, owner)] for the fog buttons: a player's name when alone on a team, else 'Team N'."""
        tk = teams()
        groups = []
        for o in sorted(tk):
            for g in groups:
                if tk[g[0]] == tk[o]:
                    g.append(o)
                    break
            else:
                groups.append([o])
        out = []
        tnum = 0
        for g in groups:
            if len(g) == 1:
                pi = R['pinfo'].get(str(g[0])) or {}
                out.append((pi.get('name') or ('%s player %d' % (str(R['fac'].get(str(g[0]), '')).capitalize(), g[0])), g[0]))
            else:
                k = tk[g[0]]
                if k.startswith('t'):
                    tnum += 1
                    out.append(('Team %d' % tnum, g[0]))
                else:
                    out.append((str(R['fac'].get(str(g[0]), 'team')).capitalize() + ' team', g[0]))
        return out

    # ------------------------------------------------------------ player point of view (camera / selection / orders)
    def players():
        """[(name, owner)] for the POV buttons. Works for old traces without a player info header."""
        tos = sorted(set(int(k) for k in R['fac'].keys()))
        if not tos:
            try:
                tos = sorted(set(int(r[0]) for r in R['samples'][0]['e'] if r[0]))
            except Exception:
                tos = []
        out = []
        for o in tos:
            if not o:
                continue
            pi = R['pinfo'].get(str(o)) or {}
            fac = str(R['fac'].get(str(o), '')).capitalize()
            nm = pi.get('name') or (('%s player %d' % (fac, o)) if fac else ('Player %d' % o))
            out.append((str(nm), o))
        return out

    def is_cpu(owner):
        try:
            return bool((R['pinfo'].get(str(owner)) or {}).get('cpu'))
        except Exception:
            return False

    def cam_track(owner):
        if is_cpu(owner):
            return fallback_cam(owner)      # AI players have no meaningful camera entity; follow their army
        return R['cam'].get(owner) or fallback_cam(owner)

    def pov_name(owner):
        if owner == -1:
            return 'no fog'
        if not owner:
            return 'all players'
        for nm, o in players():
            if o == owner:
                return nm
        return 'player %s' % owner

    def pov_base(path):
        b = path or ''
        if b.endswith('.gz'):
            b = b[:-3]
        if b.endswith('.jsonl'):
            b = b[:-6]
        return b

    def _trk_idx(lst, t):
        lo, hi = 0, len(lst) - 1
        if hi < 0:
            return -1
        if t <= lst[0][0]:
            return 0
        if t >= lst[-1][0]:
            return hi
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if lst[mid][0] <= t:
                lo = mid
            else:
                hi = mid - 1
        return lo

    def load_pov_files():
        """Load <trace>.cam/.evt (server) and <trace>.ccam (client exact view angles)."""
        R['cam'] = {}
        R['ccam'] = {}
        R['camok'] = {}
        R['seltrk'] = {}
        R['selitrk'] = {}
        R['mousetrk'] = {}
        R['evts'] = []
        R['fb_cam'] = {}
        R['pvwtrk'] = {}
        R['menutrk'] = {}
        base = pov_base(R.get('tracepath'))
        if not base:
            return
        cam = {}
        cc = {}
        for suffix, iscc in (('.cam.jsonl', False), ('.ccam.jsonl', True)):
            path = base + suffix
            if not os.path.isfile(path):
                continue
            try:
                with open(path, 'rt', errors='replace') as f:
                    for line in f:
                        try:
                            d = json.loads(line)
                        except Exception:
                            continue
                        try:
                            t = float(d.get('t', 0.0))
                        except Exception:
                            continue
                        if iscc or d.get('p') is None:
                            o = d.get('o')
                            c = d.get('c')
                            if o is not None and c is not None and len(c) >= 5:
                                cc.setdefault(int(o), []).append((t, float(c[0]), float(c[1]), float(c[2]), float(c[3]), float(c[4])))
                            continue
                        for k, v in (d.get('p') or {}).items():
                            try:
                                o = int(k)
                            except Exception:
                                continue
                            c = v.get('c')
                            if c is not None and len(c) >= 5:
                                cam.setdefault(o, []).append((t, float(c[0]), float(c[1]), float(c[2]), float(c[3]), float(c[4])))
                            if 'i' in v:
                                R['selitrk'].setdefault(o, []).append((t, v.get('i') or []))
                            if 's' in v:
                                R['seltrk'].setdefault(o, []).append((t, v.get('s') or []))
                            m = v.get('m')
                            if m is not None and len(m) >= 2:
                                R['mousetrk'].setdefault(o, []).append((t, (float(m[0]), float(m[1]))))
            except Exception:
                w('POV read failed', path, traceback.format_exc().splitlines()[-1])
        for o, lst in cc.items():
            if lst:
                merged = {}
                for r in cam.get(o, []):
                    merged[round(r[0], 1)] = r
                for r in lst:
                    merged[round(r[0], 1)] = r      # client exact angles win where both exist
                cam[o] = list(merged.values())
                if any(abs(r[4]) > 1.0 or abs(r[5]) > 1.0 for r in lst):
                    R['camok'][o] = True
        for o, lst in cam.items():
            lst.sort(key=lambda r: r[0])
            R['cam'][o] = lst
            if o not in R['camok']:
                R['camok'][o] = any(abs(r[4]) > 1.0 or abs(r[5]) > 1.0 for r in lst)
        for k in ('seltrk', 'selitrk', 'mousetrk'):
            for o, lst in R[k].items():
                lst.sort(key=lambda r: r[0])
        path = base + '.evt.jsonl'
        if os.path.isfile(path):
            try:
                with open(path, 'rt', errors='replace') as f:
                    for line in f:
                        try:
                            d = json.loads(line)
                            d['t'] = float(d.get('t', 0.0))
                            R['evts'].append(d)
                        except Exception:
                            continue
            except Exception:
                w('event read failed', path, traceback.format_exc().splitlines()[-1])
            R['evts'].sort(key=lambda e: e['t'])
        path = base + '.ui.jsonl'
        if os.path.isfile(path):
            try:
                with open(path, 'rt', errors='replace') as f:
                    for line in f:
                        try:
                            d = json.loads(line)
                            t = float(d.get('t', 0.0))
                            o = int(d.get('o', 0))
                        except Exception:
                            continue
                        if not o:
                            continue
                        if 'pvw' in d:
                            R['pvwtrk'].setdefault(o, []).append((t, d.get('pvw')))
                        if 'menu' in d:
                            R['menutrk'].setdefault(o, []).append((t, d.get('menu') or []))
            except Exception:
                w('ui read failed', path, traceback.format_exc().splitlines()[-1])
            for k in ('pvwtrk', 'menutrk'):
                for o, lst in R[k].items():
                    lst.sort(key=lambda r: r[0])
        w('POV loaded: cam owners %s events %d exact %s ui %s/%s' % (sorted(R['cam'].keys()), len(R['evts']),
          sorted(R['camok'].keys()), sorted(R['pvwtrk'].keys()), sorted(R['menutrk'].keys())))

    def fallback_cam(owner):
        """Old traces have no camera file: follow the player's unit centroid at trace sample times."""
        c = R['fb_cam'].get(owner)
        if c is not None:
            return c
        out = []
        for smp in R['samples']:
            xs = ys = 0.0
            n = 0
            for r in smp['e']:
                if r[0] == owner and r[1] != 2:
                    xs += r[3]
                    ys += r[4]
                    n += 1
            if n:
                out.append((smp['t'], xs / n, ys / n, 0.0, 0.0, 0.0))
        R['fb_cam'][owner] = out
        return out

    def sel_at(owner, t):
        lst = R['seltrk'].get(owner)
        if not lst:
            return []
        if lst[0][0] > t + 0.25:
            return []
        return (lst[_trk_idx(lst, t)][1] or [])

    def seli_at(owner, t):
        lst = R['selitrk'].get(owner)
        if not lst:
            return []
        if lst[0][0] > t + 0.25:
            return []
        return (lst[_trk_idx(lst, t)][1] or [])

    def pvw_at(owner, t):
        lst = R['pvwtrk'].get(owner)
        if not lst:
            return None
        if lst[0][0] > t + 0.25:
            return None
        return lst[_trk_idx(lst, t)][1]

    def menu_at(owner, t):
        lst = R['menutrk'].get(owner)
        if not lst:
            return []
        if lst[0][0] > t + 0.25:
            return []
        return lst[_trk_idx(lst, t)][1] or []

    def mouse_at(owner, t):
        lst = R['mousetrk'].get(owner)
        if not lst:
            return None
        if lst[0][0] > t + 0.25:
            return None
        return lst[_trk_idx(lst, t)][1]

    def auto_yaw(owner, x, y, t, lst, i):
        """Best guess when the trace has no real view angles: look at the selection, else where it is going."""
        s = sel_at(owner, t)
        if s:
            cx = sum(p[0] for p in s) / float(len(s))
            cy = sum(p[1] for p in s) / float(len(s))
            d = math.sqrt((cx - x) ** 2 + (cy - y) ** 2)
            if d > 64.0:
                return math.degrees(math.atan2(cy - y, cx - x))
        if i + 1 < len(lst):
            nx, ny = lst[i + 1][1], lst[i + 1][2]
            if math.sqrt((nx - x) ** 2 + (ny - y) ** 2) > 48.0:
                return math.degrees(math.atan2(ny - y, nx - x))
        fb = fallback_cam(owner)
        if fb:
            j = _trk_idx(fb, t)
            fx, fy = fb[j][1], fb[j][2]
            if math.sqrt((fx - x) ** 2 + (fy - y) ** 2) > 80.0:
                return math.degrees(math.atan2(fy - y, fx - x))
        return None

    def cam_at(owner, t):
        lst = cam_track(owner)
        if not lst:
            return None
        i = _trk_idx(lst, t)
        j = min(i + 1, len(lst) - 1)
        a, b = lst[i], lst[j]
        span = max(0.01, b[0] - a[0])
        f = max(0.0, min(1.0, (t - a[0]) / span))
        x = lerp(a[1], b[1], f)
        y = lerp(a[2], b[2], f)
        z = lerp(a[3], b[3], f)
        pitch = lerp(a[4], b[4], f)
        yaw = lerp_ang(a[5], b[5], f)
        if (not R['camok'].get(owner)) or abs(pitch) < 1.0:
            wy = auto_yaw(owner, x, y, t, lst, i)
            if wy is not None:
                yaw = wy
            if abs(pitch) < 1.0:
                pitch = 50.0
        return (x, y, z, pitch, yaw)

    def pov_events(owner, t, speed=1.0):
        """Recent/upcoming order events for the followed player, used by the client to
        play the game's own click particle at the right moment."""
        out = []
        ahead = max(1.0, float(speed or 1.0) * 0.6)
        for ev in R['evts']:
            et = ev.get('t', 0.0)
            if et > t + ahead:
                break
            if et < t - 1.0:
                continue
            if int(ev.get('o', 0)) != owner:
                continue
            x, y = float(ev.get('x', 0.0)), float(ev.get('y', 0.0))
            z = ev.get('z')
            if z is None:
                z = ground_z(x, y)
            out.append([round(et, 2), x, y, z])
            if len(out) >= 40:
                break
        return out

    def cam_window(owner, t, back=2.0, ahead=15.0):
        lst = cam_track(owner)
        if not lst:
            return []
        i = _trk_idx(lst, t - back)
        out = []
        while i < len(lst) and lst[i][0] <= t + ahead and len(out) < 100:
            a = lst[i]
            pitch = a[4]
            yaw = a[5]
            if (not R['camok'].get(owner)) or abs(pitch) < 1.0:
                wy = auto_yaw(owner, a[1], a[2], a[0], lst, i)
                if wy is not None:
                    yaw = wy
                if abs(pitch) < 1.0:
                    pitch = 50.0
            out.append([round(a[0], 2), a[1], a[2], a[3], pitch, yaw])
            i += 1
        return out

    def is_ours(u):
        try:
            return u.entindex() in R['real_ids']
        except Exception:
            return False

    def apply_build_queue(ent, owner, x, y, tname):
        """Show the recorded factory queue on the replayed building's native HUD."""
        try:
            best = None
            bd = 120.0 ** 2
            for e in (R.get('qnow') or {}).get(owner, []):
                try:
                    ty = R.get('qtypes') or []
                    t = ty[int(e[2])] if int(e[2]) < len(ty) else '?'
                    if t != tname:
                        continue
                    d = (float(e[0]) - x) ** 2 + (float(e[1]) - y) ** 2
                    if d < bd:
                        bd, best = d, e
                except Exception:
                    pass
            groups = []
            if best is not None:
                for nm in (best[3] or []):
                    if groups and groups[-1][0] == nm:
                        groups[-1][1] += 1
                    else:
                        groups.append([nm, 1])
            types = [None] * 5
            amounts = [0] * 5
            for i, g in enumerate(groups[:5]):
                types[i] = g[0]
                amounts[i] = g[1]
            try:
                g_ = gglob()
                ent.SetNextThink(float(g_.curtime) + 3600.0)
            except Exception:
                pass
            key = (tuple(types), tuple(amounts))
            idx = ent.entindex()
            if R['qapplied'].get(idx) == key:
                return
            R['qapplied'][idx] = key
            try:
                ent.buildtypes = types
                ent.buildamount = amounts
                ent.building = bool(groups)
                if groups and best is not None:
                    pr = max(0.0, min(1.0, float(best[4])))
                    ent.buildtime = 10.0
                    g_ = gglob()
                    ent.nextcompletiontime = float(g_.curtime) + max(0.1, (1.0 - pr) * 10.0)
            except Exception:
                pass
        except Exception:
            if not R.get('qerr'):
                R['qerr'] = True
                w('build queue apply failed', traceback.format_exc().splitlines()[-1])

    def real_unit(owner, tname, x, y, yaw, show, hp, kind=0, gait='idle'):
        """Place/update a real unit or building. Returns False when real creation isn't possible (caller falls back to a ghost)."""
        from vmath import Vector, QAngle
        key = (owner, tname)
        lst = R['rpool'].setdefault(key, [])
        used = R['rslots'].setdefault(key, set())
        # reuse the pooled unit that was closest to this position last frame, so each replayed unit keeps its own entity
        k, bd = len(lst), 1e18
        for j, rc in enumerate(lst):
            if j in used:
                continue
            px, py = rc[3] if len(rc) > 3 else (x, y)
            dd = (px - x) ** 2 + (py - y) ** 2
            if dd < bd:
                bd, k = dd, j
        if k < len(lst) and bd > 700.0 ** 2 and R.get('seek_frames', 0) <= 0:
            k = len(lst)            # a new unit far from every free one: do not teleport an old unit across the map
        used.add(k)
        if k >= len(lst):
            gown = game_owner(owner)
            if gown is None:
                return False
            try:
                from core.units import CreateUnit
                h = CreateUnit(tname, Vector(float(x), float(y), ground_z(x, y) + 1.0), owner_number=gown, angles=QAngle(0.0, float(yaw), 0.0))
                ent = h.Get() if hasattr(h, 'Get') else h
                if type(ent).__name__ == 'DeadEntity':
                    raise RuntimeError('created entity is already dead (spawn rejected?)')
                try:
                    ent.takedamage = 0
                except Exception:
                    pass
                try:
                    import srcbase
                    ent.SetMoveType(srcbase.MOVETYPE_NONE)       # no gravity/locomotion: the unit must not think it is airborne
                    R['stats']['mt_ok'] = R['stats'].get('mt_ok', 0) + 1
                except Exception:
                    R['stats']['mt_fail'] = R['stats'].get('mt_fail', 0) + 1
                    if R['stats']['mt_fail'] < 3:
                        w('movetype failed', traceback.format_exc().splitlines()[-1])
                if kind == 0:
                    for fn in ('DestroyBehaviors', 'ClearAllOrders'):
                        try:
                            getattr(ent, fn)()
                        except Exception:
                            pass
                elif kind == 1:
                    # Do not let the factory think overwrite the recorded queue fields.
                    try:
                        g_ = gglob()
                        ent.SetNextThink(float(g_.curtime) + 3600.0)
                    except Exception:
                        pass
                idx = -1
                try:
                    idx = ent.entindex()
                    R['real_ids'].add(idx)
                except Exception:
                    pass
                lst.append([ent, idx, time.time(), (float(x), float(y))])
                apply_color(ent, owner)
                R['stats']['real_created'] = R['stats'].get('real_created', 0) + 1
                if R['stats']['real_created'] <= 8:
                    w('real created', tname, 'kind', kind, 'owner', gown, 'idx', idx, 'at', (int(x), int(y)))
            except Exception:
                R['stats']['real_cfail'] = R['stats'].get('real_cfail', 0) + 1
                if R['stats']['real_cfail'] < 4:
                    w('real create failed', tname, traceback.format_exc().replace(chr(10), ' | ')[-300:])
                if R['stats']['real_cfail'] > 30:
                    R['realfail'].add(tname)
                used.discard(k)
                return False
        rec = lst[k]
        ent = rec[0]
        if type(ent).__name__ == 'DeadEntity':
            R['stats']['real_dead'] = R['stats'].get('real_dead', 0) + 1
            dk = R['stats'].setdefault('dead_by_type', {})
            dk[tname] = dk.get(tname, 0) + 1
            if R['stats']['real_dead'] < 8:
                w('real died', tname, 'kind', kind, 'age %.2f s' % (time.time() - rec[2]), 'replay t=%.0f' % R['t'], 'idx', rec[1])
            R['real_ids'].discard(rec[1])
            lst.pop(k)
            used.discard(k)
            R['rslots'][key] = set(j if j < k else j - 1 for j in used)
            if R['stats']['real_dead'] > 60:
                R['realfail'].add(tname)
            return real_unit(owner, tname, x, y, yaw, show, hp, kind, gait) if tname not in R['realfail'] else False
        try:
            if kind == 1:
                ent.SetAbsOrigin(Vector(float(x), float(y), ent.GetAbsOrigin().z))
            else:
                ent.SetAbsOrigin(Vector(float(x), float(y), ground_z(x, y)))
            ent.SetAbsAngles(QAngle(0.0, float(yaw), 0.0))
            try:
                mh = float(getattr(ent, 'maxhealth', 0) or 0)
                if mh > 0:
                    ent.health = max(1, int(mh * hp / 100.0))
            except Exception:
                pass
            set_vis(ent, show)
            if kind == 0:
                # keep the unit grounded and give it the velocity of its move, so the game's own animation runs/walks it
                try:
                    from entities import GetWorldEntity
                    ent.SetGroundEntity(GetWorldEntity())
                except Exception:
                    if not R.get('gewarn'):
                        R['gewarn'] = True
                        w('SetGroundEntity failed', traceback.format_exc().splitlines()[-1])
                try:
                    px, py = rec[3] if len(rec) > 3 else (x, y)
                    dtf = R.get('gdt', 0.0)
                    vx = vy = 0.0
                    if R['playing'] and dtf > 0.001:
                        vx, vy = (x - px) / dtf, (y - py) / dtf
                        cap = float(uinfo(tname).get('speed', 250.0)) * 1.4 + 20.0
                        mag = math.sqrt(vx * vx + vy * vy)
                        if mag > cap:
                            vx, vy = vx * cap / mag, vy * cap / mag
                    if len(rec) > 3:
                        rec[3] = (float(x), float(y))
                    ent.SetAbsVelocity(Vector(vx, vy, 0.0))
                except Exception:
                    if not R.get('vwarn'):
                        R['vwarn'] = True
                        w('SetAbsVelocity failed', traceback.format_exc().splitlines()[-1])
                if R['animmode'] == 1:
                    anim_state(ent, str(ent.GetModelName()), gait)
                if gait != 'idle' and 'stalker' not in tname and R['stats'].get('diag_m', 0) < 14 and time.time() - R['stats'].get('diag_mt', 0) > 0.8:
                    R['stats']['diag_m'] = R['stats'].get('diag_m', 0) + 1
                    R['stats']['diag_mt'] = time.time()
                    try:
                        d = []
                        for nm in ('GetSequence', 'GetCycle', 'GetPlaybackRate', 'GetAbsVelocity', 'GetFlags'):
                            try:
                                d.append('%s=%s' % (nm, getattr(ent, nm)()))
                            except Exception:
                                d.append(nm + '=?')
                        try:
                            d.append('seqname=%s' % ent.GetSequenceName(ent.GetSequence()))
                        except Exception:
                            pass
                        for pn in ('move_x', 'move_y', 'move_yaw', 'body_yaw', 'aim_pitch', 'aim_yaw'):
                            try:
                                d.append('%s=%s' % (pn, ent.GetPoseParameter(pn)))
                            except Exception:
                                pass
                        w('moving diag mode %d' % R['animmode'], tname, 'gait', gait, ' | '.join(d))
                    except Exception:
                        pass
                if R['stats'].get('diag_n', 0) < 6 and time.time() - rec[2] > 4.0:
                    R['stats']['diag_n'] = R['stats'].get('diag_n', 0) + 1
                    try:
                        d = []
                        for nm in ('GetSequence', 'GetActivity', 'GetMoveType', 'GetFlags', 'GetAbsVelocity', 'GetAbsAngles', 'GetAbsOrigin'):
                            try:
                                d.append('%s=%s' % (nm, getattr(ent, nm)()))
                            except Exception:
                                d.append(nm + '=?')
                        try:
                            d.append('seqname=%s' % ent.GetSequenceName(ent.GetSequence()))
                        except Exception:
                            pass
                        d.append('gait=%s model=%s' % (gait, ent.GetModelName()))
                        w('real diag', tname, ' | '.join(d))
                    except Exception:
                        pass
        except Exception:
            R['errs'] += 1
            if R['errs'] < 5:
                w('real update failed', traceback.format_exc().splitlines()[-1])
        if kind == 1:
            apply_build_queue(ent, owner, x, y, tname)
        return True

    def real_trim():
        for key, lst in R['rpool'].items():
            used = R['rslots'].get(key, set())
            keep = []
            for j, rec in enumerate(lst):
                if j in used:
                    keep.append(rec)
                else:
                    R['real_ids'].discard(rec[1])
                    try:
                        rec[0].Remove()
                    except Exception:
                        pass
            if len(keep) != len(lst):
                lst[:] = keep
                R['rslots'][key] = set(range(len(keep)))

    def real_clear():
        for key, lst in R['rpool'].items():
            for rec in lst:
                try:
                    rec[0].Remove()
                except Exception:
                    pass
        R['rpool'] = {}
        R['rused'] = {}
        R['rslots'] = {}
        R['real_ids'] = set()
        R['qapplied'] = {}

    # ------------------------------------------------------------ selection (nearest ghost to the clicked ground point)
    def local_players():
        for modname, fn in (('entities', 'UTIL_GetPlayers'), ('playermgr', 'UTIL_GetPlayers'), ('utils', 'UTIL_GetPlayers')):
            try:
                m = importlib.import_module(modname)
                f = getattr(m, fn, None)
                if f is not None:
                    return list(f())
            except Exception:
                pass
        return []

    def local_player():
        ps = local_players()
        return ps[0] if ps else None

    def local_owner():
        if R.get('loc'):
            return R['loc']
        p = local_player()
        try:
            o = p.GetOwnerNumber()
        except Exception:
            o = None
        if o:
            R['loc'] = o
        return o

    RESOURCES = ('requisition', 'scrap', 'power')
    def set_local_faction(fac):
        if not fac:
            return
        p = local_player()
        if p is None:
            return
        try:
            if p.GetFaction() != fac:
                p.ChangeFaction(fac)
                w('HUD faction ->', fac)
        except Exception:
            w('faction change failed', traceback.format_exc().splitlines()[-1])
        try:
            from playermgr import dbplayers
            o = local_owner()
            if o and dbplayers[o].faction != fac:
                dbplayers[o].faction = fac
        except Exception:
            pass

    def capture_local():
        """Remember the sandbox faction/resources so free view can put them back."""
        p = local_player()
        o = local_owner()
        if p is None or not o:
            return
        try:
            R['origfac'] = p.GetFaction()
        except Exception:
            R['origfac'] = None
        try:
            from core.resources import resources, resourcecaps
            R['origres'] = [int(resources[o][n]) for n in RESOURCES]
            R['origcaps'] = [int(resourcecaps[o][n]) for n in RESOURCES]
        except Exception:
            R['origres'] = None
            R['origcaps'] = None

    def restore_local():
        if R.get('origfac'):
            set_local_faction(R['origfac'])
        o = local_owner()
        if o and R.get('origres'):
            try:
                from core.resources import SetResource, resources, resourcecaps
                for n, v in zip(RESOURCES, R['origres']):
                    if resources[o][n] != v:
                        SetResource(o, n, v)
                if R.get('origcaps'):
                    for n, v in zip(RESOURCES, R['origcaps']):
                        resourcecaps[o][n] = v
            except Exception:
                pass

    def apply_pov_resources(smp):
        """Show the followed player's recorded resource amounts in the native HUD."""
        o = R['pov']
        if not o or o < 0:
            return
        now = time.time()
        if now - R.get('rest', 0.0) < 0.2:
            return
        R['rest'] = now
        try:
            row = (smp.get('p') or {}).get(str(o)) or {}
            res = row.get('res')
            if not res or len(res) < 3:
                return
            loc = local_owner()
            if not loc:
                return
            from core.resources import SetResource, resources, resourcecaps
            caps = row.get('cap')
            for i, (n, v) in enumerate(zip(RESOURCES, res)):
                if v is None:
                    continue
                v = int(round(float(v)))
                if resources[loc][n] != v:
                    SetResource(loc, n, v)
                if caps and len(caps) >= 3 and caps[i] is not None:
                    cv = int(round(float(caps[i])))
                else:
                    cv = 0       # old trace: hide the sandbox cap instead of showing a wrong one
                if resourcecaps[loc][n] != cv:
                    resourcecaps[loc][n] = cv
        except Exception:
            if not R.get('reserr'):
                R['reserr'] = True
                w('pov resources failed', traceback.format_exc().splitlines()[-1])

    def mouse_pos(p, pressed):
        """World position under the player's mouse (x, y) or None. Logs the object once to find the right attribute."""
        try:
            md = p.GetMouseDataLeftPressed() if pressed else p.GetMouseData()
        except Exception:
            try:
                md = p.GetMouseData()
            except Exception:
                return None
        if md is None:
            return None
        for an in ('endpos', 'pos', 'position', 'worldpos', 'hitpos'):
            v = getattr(md, an, None)
            if v is not None:
                try:
                    return (float(v.x), float(v.y))
                except Exception:
                    pass
        if not R['mouse_logged']:
            R['mouse_logged'] = True
            w('mousedata has no known position attribute; dir =', [n for n in dir(md) if not n.startswith('__')][:60])
        return None

    def pick_at(xy):
        best, bd = None, 1e18
        for g in R['gl']:
            d = math.sqrt((g[0] - xy[0]) ** 2 + (g[1] - xy[1]) ** 2)
            if g[4] == 1:
                d -= 70.0
            if any(k in str(g[5]) for k in ('manhack', 'scan', 'observer', 'helicopter', 'dropship', 'gunship', 'drone')):
                d -= 160.0     # flying units appear above their ground position on screen
            if d < bd:
                bd, best = d, g
        if best is None or bd > 140.0:
            R['sel'] = None
            R['selinfo'] = None
            R['selstats'] = None
            say('nothing selected')
            return
        R['sel'] = best[6]
        describe(best)

    def describe(g):
        u = uinfo(g[5])
        fac = R['fac'].get(str(g[3]), 'player %s' % g[3])
        info = '%s %s (%s)  health %d%%' % (fac, u['name'], 'building' if g[4] == 1 else 'unit', g[7])
        if g[4] == 1 and g[8] < 100:
            info += '  built %d%%' % g[8]
        R['selinfo'] = info
        R['selstats'] = {'name': u['name'], 'faction': fac, 'kind': g[4], 'hp': int(u['health'] * g[7] / 100.0), 'hpmax': u['health'],
                         'speed': int(u['speed']) if g[4] == 0 else 0, 'dmg': u['dmg'], 'range': int(u['range']), 'prog': g[8]}
        say('selected: ' + info)
    def describe_quiet(g):
        u = uinfo(g[5])
        fac = R['fac'].get(str(g[3]), 'player %s' % g[3])
        info = '%s %s (%s)  health %d%%' % (fac, u['name'], 'building' if g[4] == 1 else 'unit', g[7])
        if g[4] == 1 and g[8] < 100:
            info += '  built %d%%' % g[8]
        R['selinfo'] = info
        R['selstats'] = {'name': u['name'], 'faction': fac, 'kind': g[4], 'hp': int(u['health'] * g[7] / 100.0), 'hpmax': u['health'],
                         'speed': int(u['speed']) if g[4] == 0 else 0, 'dmg': u['dmg'], 'range': int(u['range']), 'prog': g[8]}

    def draw_ring(x, y, z, tname=None, kind=0, yaw=0.0, owner=None, hpfrac=1.0):
        """Selection marker like the game's: a circle for units, a rectangle for buildings, plus a health bar."""
        try:
            import ndebugoverlay as ndo
            from vmath import Vector, QAngle
            u = uinfo(tname) if tname else {'hx': 24.0, 'hy': 24.0}
            col = OWNER_COL.get(R['fac'].get(str(owner)), (255, 255, 255))
            col = tuple(int(c * 0.55 + 255 * 0.45) for c in col)
            zz = z + 3.0
            if kind == 1:
                hx, hy = u['hx'] * 0.95, u['hy'] * 0.95
                cy, sy = math.cos(math.radians(yaw)), math.sin(math.radians(yaw))
                pts = []
                for dx, dy in ((-hx, -hy), (hx, -hy), (hx, hy), (-hx, hy)):
                    pts.append(Vector(x + dx * cy - dy * sy, y + dx * sy + dy * cy, zz))
                for k in range(4):
                    ndo.Line(pts[k], pts[(k + 1) % 4], col[0], col[1], col[2], True, 0.12)
                bw, bz = hx, 170.0
            else:
                rad = max(16.0, max(u['hx'], u['hy']) * 0.9)
                ndo.Circle(Vector(x, y, zz), QAngle(90.0, 0.0, 0.0), rad, col[0], col[1], col[2], 255, True, 0.12)
                ndo.Circle(Vector(x, y, zz), QAngle(90.0, 0.0, 0.0), rad - 2.0, col[0], col[1], col[2], 160, True, 0.12)
                bw, bz = max(18.0, u['hx']), 92.0
            f = max(0.0, min(1.0, hpfrac))
            a0 = Vector(x - bw, y, z + bz)
            a1 = Vector(x + bw, y, z + bz)
            ndo.Line(a0, a1, 40, 40, 40, True, 0.12)
            if f > 0.01:
                ndo.Line(a0, Vector(x - bw + 2 * bw * f, y, z + bz), int(220 * (1 - f)) + 30, int(210 * f) + 30, 30, True, 0.12)
        except Exception:
            if not R.get('ringerr'):
                R['ringerr'] = True
                w('ring failed', traceback.format_exc().splitlines()[-1])

    def poll_click():
        return      # native selection only (real units); the invented ghost picking is disabled
        for p in local_players():
            xy = mouse_pos(p, True)
            if xy is None:
                continue
            key = (round(xy[0]), round(xy[1]))
            if R['lastclick'] is None:
                R['lastclick'] = key          # ignore the stale value present at start
                continue
            if key != R['lastclick']:
                R['lastclick'] = key
                pick_at(xy)

    # ------------------------------------------------------------ rendering one frame of the replay
    def render():
        S = R['samples']
        t = R['t']
        n = len(S)
        if t >= S[-1]['t']:
            i = n - 2
        else:
            i = 0
            lo, hi = 0, n - 2
            while lo < hi:
                mid = (lo + hi + 1) // 2
                if S[mid]['t'] <= t:
                    lo = mid
                else:
                    hi = mid - 1
            i = lo
        a, b = S[i], S[i + 1]
        span = max(0.01, b['t'] - a['t'])
        f = min(1.0, max(0.0, (t - a['t']) / span))
        if R['pov'] > 0:
            apply_pov_resources(a)
        R['qtypes'] = a.get('_types') or R.get('types') or []
        qnow = {}
        for osk, row in (a.get('p') or {}).items():
            try:
                oo = int(osk)
            except Exception:
                continue
            for e in (row.get('bq') or []):
                qnow.setdefault(oo, []).append(e)
        R['qnow'] = qnow
        pairs = match(i)
        vo = a.get('vo') or []
        fogo = R['fog']
        nofog = (fogo == -1)
        fbits = [vo.index(fogo)] if (fogo and fogo > 0 and fogo in vo) else []
        fogi = fbits[0] if fbits else -1
        used = {}
        pts = []
        gl = []
        R['rused'] = {}
        R['rslots'] = {}
        if R.get('seek_frames', 0) > 0:
            R['seek_frames'] -= 1
        unfinished = []
        for _k, _ra, _rb in pairs:
            _r = _ra if _ra is not None else _rb
            if _k[1] == 1 and len(_r) > 6 and _r[6] < 100:
                unfinished.append((_k[0], _r[3], _r[4]))
        selmark = None
        from vmath import Vector, QAngle
        for key, ra, rb in pairs:
            owner, kind, tname = key
            gait = 'idle'
            moving = False
            if ra is None:
                src = rb
                if f < 0.5:
                    continue
                x, y, yaw = rb[3], rb[4], (rb[8] if len(rb) > 8 else 0)
            elif rb is None:
                if f > 0.5:
                    continue
                src = ra
                x, y, yaw = ra[3], ra[4], (ra[8] if len(ra) > 8 else 0)
            else:
                src = ra
                ya = ra[8] if len(ra) > 8 else 0
                yb = rb[8] if len(rb) > 8 else ya
                dxx, dyy = rb[3] - ra[3], rb[4] - ra[4]
                dist = math.sqrt(dxx * dxx + dyy * dyy)
                ui_ = uinfo(tname) if kind == 0 else None
                if kind == 0 and span > 2.5 and dist > 20.0 and dist <= ui_['speed'] * span * 1.25:
                    spd = ui_['speed']
                    tm = (t - a['t'])
                    mv = min(dist, spd * tm)
                    x, y = ra[3] + dxx / dist * mv, ra[4] + dyy / dist * mv
                    moving = mv < dist
                    yaw = math.degrees(math.atan2(dyy, dxx)) if moving else lerp_ang(math.degrees(math.atan2(dyy, dxx)), yb, 0.5)
                    gait = 'run' if spd >= 130.0 else 'walk'
                else:
                    x, y = lerp(ra[3], rb[3], f), lerp(ra[4], rb[4], f)
                    yaw = lerp_ang(ya, yb, f)
                    moving = False
                    gait = 'idle'
            show = True
            m = src[7] if len(src) > 7 else -1
            if nofog:
                show = True                               # no fog: show the whole map
            elif fogo and fogo > 0:
                show = not vo                              # old traces have no visibility masks
                if m >= 0 and fogi >= 0:
                    show = ((m >> fogi) & 1) != 0         # exactly this player's vision
                if not show and kind == 1:                # buildings stay known once seen
                    st_ = seen_table(fogo).get((owner, tname, int(x) // 16, int(y) // 16))
                    if st_ is not None and st_ <= t:
                        show = True
            elif vo and m >= 0 and kind == 0:
                show = m != 0                             # all players: only what somebody could see
            if show:
                pts.append([int(x), int(y), owner, kind])
                zz = ground_z(x, y)
                srcrow = src
                hp = srcrow[5] if len(srcrow) > 5 else 100
                pg = srcrow[6] if len(srcrow) > 6 else 100
                isreal = R['real'] and tname not in R['realfail'] and (kind == 0 or pg >= 100)
                if not isreal:      # real units are selected with the game's own selection
                    gl.append((x, y, zz, owner, kind, tname, rb if rb is not None else ra, hp, pg))
                    if R['sel'] is not None and (ra is R['sel'] or (rb is not None and rb is R['sel'])):
                        selmark = (x, y, zz, rb, f, tname, kind, yaw, owner, (src[5] if len(src) > 5 else 100) / 100.0)
            if R['real'] and tname not in R['realfail'] and (kind == 0 or (len(src) > 6 and src[6] >= 100)):
                if real_unit(owner, tname, x, y, yaw, True, src[5] if len(src) > 5 else 100, kind, gait if moving else 'idle'):
                    continue
            model = model_for(tname)
            if not model:
                continue
            lst = R['ghosts'].setdefault(model, [])
            k = used.get(model, 0)
            used[model] = k + 1
            if k >= len(lst):
                try:
                    lst.append(new_ghost(model))
                except Exception:
                    R['errs'] += 1
                    if R['errs'] < 5:
                        w('ghost create failed', traceback.format_exc().splitlines()[-1])
                    continue
            e = lst[k]
            try:
                e.SetAbsOrigin(Vector(float(x), float(y), ground_z(x, y)))
                e.SetAbsAngles(QAngle(0.0, float(yaw), 0.0))
                col = OWNER_COL.get(R['fac'].get(str(owner)), (200, 200, 200))
                if kind == 1:
                    col = tuple(int(c * 0.35 + 255 * 0.65) for c in col)
                set_vis(e, show)
                if kind == 0:
                    ust = gait if moving else 'idle'
                    if ust == 'idle' and ('engineer' in tname or 'citizen' in tname):
                        for uo, ux, uy in unfinished:
                            if uo == owner and (ux - x) ** 2 + (uy - y) ** 2 < 300.0 ** 2:
                                ust = 'work'
                                break
                    anim_state(e, model, ust)
                elif kind == 1:
                    pg = src[6] if len(src) > 6 else 100
                    set_blueprint(e, pg < 100)
                    anim_state(e, model, 'build' if pg < 100 else 'idle', pg / 100.0)
            except Exception:
                R['errs'] += 1
                if R['errs'] < 5:
                    w('ghost update failed', traceback.format_exc().splitlines()[-1])
        for model, lst in R['ghosts'].items():
            for j in range(used.get(model, 0), len(lst)):
                set_vis(lst[j], False)
        R['pts'] = pts[:300]
        if R['real']:
            real_trim()
        R['gl'] = gl
        if selmark is not None:
            draw_ring(selmark[0], selmark[1], selmark[2], selmark[5], selmark[6], selmark[7], selmark[8], selmark[9])
            if selmark[3] is not None and selmark[4] >= 0.5:
                R['sel'] = selmark[3]
            for g in gl:
                if g[6] is R['sel']:
                    describe_quiet(g)
                    break
        R['stats']['last_i'] = i
        R['stats']['shown'] = sum(used.values())
        update_preview()

    def write_state(force=False):
        nowr = time.time()
        if not force and not R.get('state_active'):
            return              # no replay: do not touch the disk every 0.2 s during normal games
        if not force and nowr - R.get('state_t', 0) < 0.2:
            return
        R['state_t'] = nowr
        try:
            S = R['samples']
            pov = R['pov']
            d = {'loaded': bool(S), 'name': R['name'], 't': round(R['t'], 1), 'total': round(S[-1]['t'], 1) if S else 0,
                 'start': round(S[0]['t'], 1) if S else 0, 'playing': R['playing'], 'speed': R['speed'], 'fog': R['fog'],
                 'fac': R['fac'], 'vo': (S[0].get('vo') if S else None) or [], 'stamp': nowr,
                 'pts': R.get('pts', []), 'bounds': R.get('bounds'), 'seltext': R.get('selinfo'), 'sel': R.get('selstats'),
                 'views': views() if S else [], 'players': players() if S else [],
                 'pov': pov, 'povname': pov_name(pov) if S else None, 'viewgen': R.get('viewgen', 0),
                 'povsel': (sel_at(pov, R['t']) if (S and pov and pov > 0) else []),
                 'povseli': (seli_at(pov, R['t']) if (S and pov and pov > 0) else []),
                 'povmenu': (menu_at(pov, R['t']) if (S and pov and pov > 0) else []),
                 'povmenuok': bool(S and pov and pov > 0 and pov in R['menutrk']),
                 'povev': (pov_events(pov, R['t'], R['speed']) if (S and pov and pov > 0) else []),
                 'cam': (cam_window(pov, R['t']) if (S and pov and pov > 0) else []),
                 'fogname': pov_name(R['fog'])}
            tmp = os.path.join(cwd, 'lw_replay_state_%d.tmp' % os.getpid())
            final = os.path.join(cwd, 'lw_replay_state_%d.json' % os.getpid())
            state_write(tmp, final, json.dumps(d))
        except Exception:
            R['errs'] += 1

    # ------------------------------------------------------------ scripted self-test (server only; used by me, not by players)
    def st_log(tag):
        nreal = sum(len(v) for v in R['rpool'].values())
        w('ST', tag, 't=%.0f' % R['t'], 'shown', R['stats'].get('shown'), 'gl', len(R['gl']), 'pts', len(R.get('pts', [])),
          'ghosts', sum(len(v) for v in R['ghosts'].values()), 'real', nreal, 'errs', R['errs'], 'fog', R['fog'], 'playing', R['playing'])

    def selftest_step():
        st = R.setdefault('st', {'i': 0, 't0': time.time()})
        i = st['i']
        now = time.time()
        if now - st['t0'] < st.get('wait', 0.0):
            return
        def nxt(wait=0.4):
            st['i'] += 1
            st['t0'] = now
            st['wait'] = wait
        vo = (R['samples'][0].get('vo') or [0, 0]) if R['samples'] else [0, 0]
        if i == 0:
            R['speed'] = 20.0
            R['playing'] = True
            if R['t'] >= 60:
                st_log('played to 60')
                nxt()
        elif i == 1:
            R['playing'] = False
            R['t'] = 250.0
            R['stats']['dirty'] = True
            nxt()
        elif i == 2:
            st_log('seek fwd 250')
            R['t'] = 30.0
            R['stats']['dirty'] = True
            nxt()
        elif i == 3:
            st_log('seek back 30')
            R['fog'] = vo[0]
            R['t'] = 200.0
            R['stats']['dirty'] = True
            nxt()
        elif i == 4:
            st_log('fog owner %s at 200' % vo[0])
            R['fog'] = vo[1] if len(vo) > 1 else 0
            R['stats']['dirty'] = True
            nxt()
        elif i == 5:
            st_log('fog owner %s at 200' % R['fog'])
            R['fog'] = 0
            R['stats']['dirty'] = True
            nxt()
        elif i == 6:
            st_log('fog off at 200')
            R['real'] = True
            R['stats']['dirty'] = True
            nxt(0.6)
        elif i == 7:
            st_log('real on at 200')
            R['t'] = 20.0
            R['stats']['dirty'] = True
            nxt(0.6)
        elif i == 8:
            st_log('real seek back 20')
            R['t'] = 300.0
            R['stats']['dirty'] = True
            nxt(0.6)
        elif i == 9:
            st_log('real seek fwd 300')
            R['fog'] = vo[0]
            R['stats']['dirty'] = True
            nxt(0.6)
        elif i == 10:
            st_log('real + fog owner %s' % vo[0])
            R['fog'] = 0
            R['real'] = False
            real_clear()
            R['stats']['dirty'] = True
            nxt(0.6)
        elif i == 11:
            st_log('real off')
            R['t'] = 100.0
            R['speed'] = 0.5
            R['playing'] = True
            st['t100'] = R['t']
            nxt(1.0)
        elif i == 12:
            st_log('speed 0.5 after 1s (moved %.2f game s)' % (R['t'] - st.get('t100', 0)))
            R['playing'] = False
            nxt(0.2)
        elif i == 13:
            w('SELFTEST DONE')
            R['selftest'] = False

    # ------------------------------------------------------------ per-frame
    def perframe():
        try:
            g = gglob()
            if g is None or not is_server():
                return
            now = g.curtime
            try:
                mapnow = str(getattr(g, 'mapname', '') or '')
            except Exception:
                mapnow = ''
            if R['last'] is not None and (now < R['last'] - 1.0 or (mapnow and R.get('mapname') and mapnow != R['mapname'])):
                # a new map/game started: the old ghost entities are gone, drop everything without touching them
                restore_local()
                clear_preview()
                R['fired'] = set()
                R['loc'] = None
                R['ghosts'] = {}
                R['aents'] = {}
                R['astate'] = {}
                R['pairs'] = {}; R['seen'] = {}
                R['samples'] = []
                R['playing'] = False
                R['sel'] = None
                R['selinfo'] = None
                R['selstats'] = None
                R['name'] = None
                R['gl'] = []
                R['pts'] = []
                R['last'] = None
                R['pov'] = 0
                R['povname'] = None
                R['cam'] = {}
                R['ccam'] = {}
                R['camok'] = {}
                R['seltrk'] = {}
                R['selitrk'] = {}
                R['mousetrk'] = {}
                R['evts'] = []
                R['fb_cam'] = {}
                R['shown_ents'] = []
                R['tracepath'] = None
                R['stats']['dirty'] = True
                w('new map/game detected (%s -> %s): replay unloaded' % (R.get('mapname'), mapnow))
                write_state(True)
                R['state_active'] = False
            if mapnow:
                R['mapname'] = mapnow
            dt = 0.0 if R['last'] is None else max(0.0, min(0.2, now - R['last']))
            R['last'] = now
            R['gdt'] = dt
            if os.path.exists(os.path.join(cwd, 'lw_replay_auto.txt')) and not R.get('auto') and now > 20.0:
                R['auto'] = True
                try:
                    toks = open(os.path.join(cwd, 'lw_replay_auto.txt')).read().split()
                    nm = toks[0]
                    if load(nm):
                        if 'clear' in toks[1:]:
                            clear_real()
                        if 'real' in toks[1:]:
                            R['real'] = True
                        if 'selftest' in toks[1:]:
                            R['selftest'] = True
                        R['speed'] = 20.0
                        R['playing'] = True
                        R['auto_t0'] = time.time()
                except Exception:
                    w('auto failed', traceback.format_exc())
            if not R['samples']:
                return
            if now - R.get('clock_t', -9.0) > 0.2:
                # make the game's own clock show the replay time (clock = curtime - gametime)
                R['clock_t'] = now
                try:
                    import gamerules as _g2
                    _g2.gamerules.gametime = float(now - (R['t'] - R['gt0']))
                    if not R.get('clock_logged'):
                        R['clock_logged'] = True
                        w('hud clock: gamerules.gametime set (replay t=%.1f, gt0 %.1f)' % (R['t'], R['gt0']))
                except Exception:
                    if not R.get('clock_err'):
                        R['clock_err'] = True
                        w('hud clock set failed', traceback.format_exc().splitlines()[-1])
            if R.get('sweep_until') and time.time() < R['sweep_until'] and time.time() >= R.get('sweep_next', 0.0):
                R['sweep_next'] = time.time() + 1.0
                try:
                    from core.units import unitlist
                    n = 0
                    for owner in list(unitlist.keys()):
                        if owner == 0:
                            continue
                        for u in list(unitlist[owner]):
                            if is_ours(u):
                                continue
                            try:
                                if R['stats'].get('sweep_logged', 0) < 8:
                                    R['stats']['sweep_logged'] = R['stats'].get('sweep_logged', 0) + 1
                                    w('sweep removing', u.unitinfo.name, 'idx', u.entindex(), 'owner', owner, 'ours ids', len(R['real_ids']))
                                u.Remove()
                                n += 1
                            except Exception:
                                pass
                    if n:
                        w('sweep removed %d real units' % n)
                except Exception:
                    pass
            poll_click()
            if R.get('selftest'):
                selftest_step()
            if R.get('auto') and not R.get('autosel') and R['t'] > 100 and R['gl']:
                R['autosel'] = True
                g0 = [g for g in R['gl'] if g[4] == 0][:1] or R['gl'][:1]
                pick_at((g0[0][0] + 10, g0[0][1] + 10))
                w('autosel info:', R['selinfo'])
            if R['playing']:
                R['t'] += dt * R['speed']
                end = R['samples'][-1]['t']
                if R['t'] >= end:
                    R['t'] = end
                    R['playing'] = False
                    say('replay finished at %.0f s' % end)
                    if R.get('auto') and not R.get('auto_done'):
                        R['auto_done'] = True
                        try:
                            cyc = []
                            for lst in R['ghosts'].values():
                                for e in lst[:2]:
                                    cyc.append(round(e.GetCycle(), 2))
                            w('cycles', cyc[:12])
                        except Exception:
                            w('getcycle failed')
                        w('final selinfo:', R['selinfo'], 'ringerr', R.get('ringerr'))
                        w('AUTO DONE wall %.1f created %d errs %d badmodel %d anim %s nomodel %s shown %s real %s fail %s' % (time.time() - R['auto_t0'], R['created'], R['errs'],
                          R.get('badmodel', 0), R['stats'].get('anim_set', 0), json.dumps(R['nomodel']), R['stats'].get('shown'), R['stats'].get('real_created', 0), sorted(R['realfail'])))
                        w('real stats: created %s dead %s by type %s' % (R['stats'].get('real_created', 0), R['stats'].get('real_dead', 0), json.dumps(R['stats'].get('dead_by_type', {}))))
                        w('real create failures:', R['stats'].get('real_cfail', 0))
                render()
                ar = R['arate']
                for v in list(R['aents'].values()):
                    try:
                        if v[1] == 'build':
                            continue
                        dur = 0.9 if v[1] == 'run' else (1.1 if v[1] == 'walk' else (1.6 if v[1] == 'work' else 3.0))
                        v[2] = (v[2] + dt * ar / dur) % 1.0
                        v[0].SetCycle(v[2])
                    except Exception:
                        pass
                R['dbgn'] += 1
                if R['dbg'] and R['dbgn'] % 4 == 0 and R['dbgn'] < 40:
                    try:
                        w('run cycles', [round(e.GetCycle(), 2) for e in R['dbg']], 'seq', [e.GetSequence() for e in R['dbg']], 'rate', [round(e.GetPlaybackRate(), 2) for e in R['dbg']])
                    except Exception:
                        w('dbg failed', traceback.format_exc().splitlines()[-1])
            elif R['stats'].get('dirty') or R['sel'] is not None:
                R['stats']['dirty'] = False
                render()
            write_state()
        except Exception:
            R['errs'] += 1
            if R['errs'] < 6:
                w('perframe error', traceback.format_exc())

    # ------------------------------------------------------------ console commands
    try:
        if not is_server():
            w('client side: no commands registered')
            raise RuntimeError('client')
        from gameinterface import concommand

        def arg(args, i, default=''):
            try:
                return args.Arg(i) if args.ArgC() > i else default
            except Exception:
                return default

        def trace_ok(path):
            """Ignore lobby/loading fragments. A usable trace has player-owned units
            and spans more than a few seconds of game time."""
            if path.endswith('.gz'):
                return True
            try:
                with open(path, 'rb') as f:
                    f.seek(0, 2)
                    size = f.tell()
                    f.seek(max(0, size - 262144))
                    tail = f.read().decode('utf-8', 'replace').splitlines()
                    f.seek(0)
                    head = f.read(131072).decode('utf-8', 'replace').splitlines()
                units = False
                lastt = None
                for line in reversed(tail):
                    try:
                        d = json.loads(line)
                    except Exception:
                        continue
                    if not isinstance(d, dict) or ('p' not in d and 'e' not in d):
                        continue
                    if lastt is None:
                        lastt = d.get('t')
                    if d.get('p'):
                        units = True
                    for r in (d.get('e') or []):
                        if r and r[0]:
                            units = True
                if not units:
                    return False
                firstt = None
                for line in head:
                    try:
                        d = json.loads(line)
                    except Exception:
                        continue
                    if isinstance(d, dict) and ('p' in d or 'e' in d):
                        firstt = d.get('t')
                        break
                if lastt is not None and firstt is not None:
                    return (float(lastt) - float(firstt)) >= 10.0
                return True
            except Exception:
                return True

        def trace_files():
            base = os.path.join(cwd, 'traces')
            try:
                fs = [f for f in os.listdir(base) if (f.endswith('.jsonl') or f.endswith('.jsonl.gz'))
                      and not (f.endswith('.cam.jsonl') or f.endswith('.evt.jsonl') or f.endswith('.ccam.jsonl') or f.endswith('.ui.jsonl'))]
            except Exception:
                return []
            fs = [f for f in fs if trace_ok(os.path.join(base, f))]
            fs.sort(key=lambda f: os.path.getmtime(os.path.join(base, f)), reverse=True)
            return fs

        @concommand('lw_replay', 'lw_replay [name]: list recent recordings, or load the newest one matching the name', 0, useweakref=False)
        def c_replay(args):
            if not is_server():
                return
            name = arg(args, 1, '').strip()
            fs = trace_files()
            if not name:
                if not fs:
                    say('no recordings found in traces/ (record with lw_record)')
                for f in fs[:12]:
                    say('  ' + f.replace('.jsonl.gz', '').replace('.jsonl', ''))
                if fs:
                    say('load one with: lw_replay <name or part of the name>')
                return
            hits = [f for f in fs if name.lower() in f.lower()]
            if not hits:
                say('no recording matches "%s"' % name)
                return
            load(hits[0].replace('.jsonl.gz', '').replace('.jsonl', ''))
        R['k1'] = c_replay

        @concommand('lw_replay_last', 'load and play the most recent recording', 0, useweakref=False)
        def c_last(args):
            if not is_server():
                return
            fs = trace_files()
            if not fs:
                say('no recordings found in traces/ (record with lw_record)')
                return
            load(fs[0].replace('.jsonl.gz', '').replace('.jsonl', ''))
        R['k1c'] = c_last

        @concommand('lw_replay_load', 'same as lw_replay <name>', 0, useweakref=False)
        def c_load(args):
            if is_server():
                load(arg(args, 1))
        R['k1b'] = c_load

        @concommand('lw_replay_play', 'start or resume the replay', 0, useweakref=False)
        def c_play(args):
            if is_server() and R['samples']:
                if R['t'] >= R['samples'][-1]['t']:
                    R['t'] = R['samples'][0]['t']
                    R['fired'] = set()
                R['playing'] = True
                set_rate(min(4.0, max(0.25, R['speed'])))
                write_state(True)
        R['k2'] = c_play

        @concommand('lw_replay_pause', 'pause the replay', 0, useweakref=False)
        def c_pause(args):
            R['playing'] = False
            set_rate(0.0)
            write_state(True)
        R['k3'] = c_pause

        @concommand('lw_replay_clear', 'remove all real units and buildings so only the replay shows', 0, useweakref=False)
        def c_clear(args):
            if is_server():
                clear_real()
                R['viewgen'] = R.get('viewgen', 0) + 1
                write_state(True)
        R['k9'] = c_clear

        @concommand('lw_replay_real', 'lw_replay_real <0|1>: use real game units (native selection, panel, minimap) instead of props', 0, useweakref=False)
        def c_real(args):
            if not is_server():
                return
            on = arg(args, 1, '1') not in ('0', 'off', 'false')
            if R['real'] and not on:
                real_clear()
            R['viewgen'] = R.get('viewgen', 0) + 1
            R['real'] = on
            if on:
                R['sweep_until'] = 0
            R['sel'] = None
            R['selinfo'] = None
            R['selstats'] = None
            R['stats']['dirty'] = True
            say('real units: %s' % ('on' if on else 'off'))
        R['k12'] = c_real

        @concommand('lw_replay_anim', 'lw_replay_anim <0|1>: 0 = leave real units animation to the game, 1 = drive sequences from the replay', 0, useweakref=False)
        def c_anim(args):
            if is_server():
                R['animmode'] = 1 if arg(args, 1, '0') == '1' else 0
                R['astate'] = {}
                R['aents'] = {}
                R['stats']['diag_m'] = 0
                say('anim mode %d' % R['animmode'])
        R['k13'] = c_anim

        @concommand('lw_replay_stop', 'stop and remove the ghosts', 0, useweakref=False)
        def c_stop(args):
            if is_server():
                R['playing'] = False
                clear_ghosts()
                clear_preview()
                real_clear()
                restore_local()
                R['pov'] = 0
                R['fog'] = 0
                R['cam'] = {}
                R['seltrk'] = {}
                R['selitrk'] = {}
                R['mousetrk'] = {}
                R['evts'] = []
                R['shown_ents'] = []
                R['fired'] = set()
                write_state(True)
                R['state_active'] = False
        R['k4'] = c_stop

        @concommand('lw_replay_speed', 'lw_replay_speed <multiplier>', 0, useweakref=False)
        def c_speed(args):
            try:
                R['speed'] = max(0.05, min(60.0, float(arg(args, 1, '1'))))
            except Exception:
                pass
            if R['playing']:
                set_rate(min(4.0, max(0.25, R['speed'])))
            write_state(True)
            say('speed %.2f' % R['speed'])
        R['k5'] = c_speed

        @concommand('lw_replay_seek', 'lw_replay_seek <game seconds>', 0, useweakref=False)
        def c_seek(args):
            if is_server() and R['samples']:
                try:
                    t = float(arg(args, 1, '0'))
                except Exception:
                    t = 0.0
                R['t'] = min(R['samples'][-1]['t'], max(R['samples'][0]['t'], t))
                R['seek_frames'] = 3
                R['fired'] = set()
                R['stats']['dirty'] = True
                write_state(True)
                say('time %.0f s' % R['t'])
        R['k6'] = c_seek

        def rebuild_view():
            clear_preview()
            R['viewgen'] = R.get('viewgen', 0) + 1
            R['sel'] = None
            R['selinfo'] = None
            R['selstats'] = None
            R['omap'] = {}
            real_clear()            # re-create units under the new viewpoint's owner
            R['stats']['dirty'] = True
            R['seek_frames'] = 2
            try:
                setcvar('sv_fogofwar', 0 if R['fog'] == -1 else 1)
            except Exception:
                pass

        def set_pov(owner):
            """Follow a player: camera, mirrored selection (native HUD/build menu), faction,
            resources and fog. 0 = free camera + all players fog."""
            if owner > 0 and owner not in [o for _, o in players()]:
                say('unknown player owner %d (use lw_replay_info)' % owner)
                return
            old = R.get('pov') or 0
            R['pov'] = owner if owner > 0 else 0
            R['povname'] = pov_name(owner) if owner > 0 else None
            R['fog'] = owner if owner > 0 else 0
            R['fired'] = set()
            if owner > 0:
                set_local_faction(R['fac'].get(str(owner)))
            elif old:
                restore_local()
            rebuild_view()
            write_state(True)
            say('Player POV: %s' % pov_name(owner))

        def set_fog(owner):
            """Fog only; does not move the camera or change the followed player."""
            R['fog'] = owner if owner > 0 else (0 if owner == 0 else -1)
            R['fired'] = set()
            rebuild_view()
            write_state(True)
            say('fog: %s' % pov_name(R['fog']))

        def c_int(args, i, default=0):
            try:
                return int(arg(args, i, str(default)))
            except Exception:
                return default

        @concommand('lw_replay_fog', 'lw_replay_fog <0 = all players | owner = that player vision | -1 = no fog>', 0, useweakref=False)
        def c_fog(args):
            if is_server():
                set_fog(c_int(args, 1, 0))
        R['k7'] = c_fog

        @concommand('lw_replay_pov', 'lw_replay_pov <owner|name>: follow a player (camera, selection, HUD, fog), 0 = free camera', 0, useweakref=False)
        def c_pov(args):
            if not is_server():
                return
            s = arg(args, 1, '0').strip()
            try:
                set_pov(int(s))
                return
            except Exception:
                pass
            for nm, o in players():
                if s and s.lower() in nm.lower():
                    set_pov(o)
                    return
            say('unknown player: %s (use lw_replay_info for owner numbers)' % s)
        R['k14'] = c_pov

        @concommand('lw_replay_info', 'show replay status', 0, useweakref=False)
        def c_info(args):
            if not R['samples']:
                say('no replay loaded')
                return
            say('%s t=%.0f/%.0f speed %.2f playing %s pov %s fog %s ghosts created %d' % (R['name'], R['t'], R['samples'][-1]['t'], R['speed'],
                R['playing'], R['pov'] or 'free', R['fog'] or 'off', R['created']))
            say('POV owners: ' + ', '.join('%s=%d' % (p[0], p[1]) for p in players()))
        R['k8'] = c_info
        w('commands registered')
    except Exception:
        if is_server():
            w('concommand registration failed', traceback.format_exc())

    if is_server():
        try:
            os.remove(os.path.join(cwd, 'lw_replay_state_%d.json' % os.getpid()))
        except Exception:
            pass
    RegisterPerFrameMethod(perframe)
    w('lw_replay registered')

try:
    _lwrp_main()
except Exception:
    try:
        import traceback as _tb
        open('lw_replay.log', 'a').write('failed ' + _tb.format_exc())
    except Exception:
        pass
