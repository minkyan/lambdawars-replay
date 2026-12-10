# lw_trace.py - per-game tracer for the dashboard replay and the in-game replay player.
# Active if tune.flag exists in cwd (training harness), or after the console command (listen server):
#   lw_record        start recording (a second call stops it). File: traces/<map>_<date>_<time>.jsonl, sampled every second.
#   lw_record_stop   stop recording
# Also records the player point of view next to the trace (same folder, same base name):
#   .cam.jsonl   camera / mouse / selection keyframes for every player (5 Hz)
#   .evt.jsonl   right click move orders, for the replay's arrow effect
#   .ccam.jsonl  exact local view angles, written by the client side of this script
# Samples every 5 game seconds into traces/<label>_<starttime>.jsonl. Python 3.4, all names local.
def _lwtr_main():
    import os, json, time, traceback, importlib
    from srcbuiltins import RegisterPerFrameMethod
    cwd = os.getcwd()
    armed = os.path.exists(os.path.join(cwd, 'tune.flag'))
    autoarm = os.path.exists(os.path.join(cwd, 'lw_record_auto.flag'))
    logp = os.path.join(cwd, 'lw_trace.log')
    dt_ = 5.0
    for fl, v in (('tracefast1.flag', 1.0), ('tracefast2.flag', 2.0)):
        if os.path.exists(os.path.join(cwd, fl)):
            dt_ = v
            break
    try:
        if os.path.getsize(logp) > 2 * 1024 * 1024:
            os.replace(logp, logp + '.1')
    except Exception:
        pass
    S = {'active': armed, 'label': None, 'dt': dt_, 'meta': {}, 'newmeta': {}, 'next': dt_, 'errs': 0, 'types': [], 'tidx': {}, 'f': None, 'path': None, 'bounds': None, 'n': 0,
         'wall': None, 'hitches': 0, 'smax': 0.0, 'savg': 0.0, 'sn': 0, 'perft': 0.0, 'slowlogs': 0, 'manual': False, 'hadunits': False, 'autoarm': autoarm, 'flag_t': 0.0}
    # ---- background file writer: the game thread only formats lines, disk latency never stops the game
    W = {'q': None, 'thread': None, 'files': {}, 'fallback': {}, 'errs': 0}
    def writer_start():
        try:
            import queue as _queue, threading as _threading
        except Exception:
            return False
        try:
            W['q'] = _queue.Queue(maxsize=5000)
            def run():
                while True:
                    item = W['q'].get()
                    if item is None:
                        break
                    path, data, close = item
                    try:
                        if close:
                            f = W['files'].pop(path, None)
                            if f is not None:
                                try:
                                    f.flush()
                                    f.close()
                                except Exception:
                                    pass
                            continue
                        f = W['files'].get(path)
                        if f is None:
                            f = open(path, 'a')
                            W['files'][path] = f
                        f.write(data)
                        f.flush()
                    except Exception:
                        W['errs'] += 1
            th = _threading.Thread(target=run)
            try:
                th.daemon = True
            except Exception:
                pass
            th.start()
            W['thread'] = th
            return True
        except Exception:
            return False
    writer_start()

    def wq(path, data, close=False):
        if not path:
            return
        if W['q'] is not None:
            try:
                W['q'].put_nowait((path, data, close))
                return
            except Exception:
                W['errs'] += 1
                return      # drop instead of ever blocking the game thread on a stalled disk
        try:
            f = W['fallback'].get(path)
            if f is None:
                f = open(path, 'a')
                W['fallback'][path] = f
            f.write(data)
            f.flush()
        except Exception:
            W['errs'] += 1

    def mkfile(path):
        try:
            open(path, 'w').close()
        except Exception:
            pass

    P = {'next': 0.0, 'lastsel': {}, 'pending': [], 'orders': 0, 'errs': 0}
    def pov_paths():
        nm = S.get('name')
        if not nm:
            return None, None
        base = nm
        if base.endswith('.jsonl'):
            base = base[:-6]
        d = os.path.join(cwd, 'traces')
        return os.path.join(d, base + '.cam.jsonl'), os.path.join(d, base + '.evt.jsonl')

    def active_marker(on):
        try:
            with open(os.path.join(cwd, 'lw_trace_active.txt'), 'w') as f:
                f.write(('%s' % S.get('name')) if (on and S.get('name')) else '')
        except Exception:
            pass

    def w(*a):
        try:
            with open(logp, 'a') as f:
                f.write(' '.join(str(x) for x in a) + '\n')
        except Exception:
            pass

    w('trace file writer: %s' % ('background' if W['q'] is not None else 'synchronous (threading unavailable)'))

    def gglob():
        for mod in ('gamerules', 'srcbuiltins', 'gameinterface', 'builtins', 'core.gamerules.base', 'core.gamerules'):
            try:
                g = getattr(importlib.import_module(mod), 'gpGlobals', None)
                if g is not None:
                    return g
            except Exception:
                pass
        return None

    def tid(name):
        i = S['tidx'].get(name)
        if i is None:
            i = len(S['types'])
            S['tidx'][name] = i
            S['types'].append(name)
        return i

    def open_file():
        label = S.get('label')
        if not label:
            try:
                label = open(os.path.join(cwd, 'lw_label.txt')).read().strip()
            except Exception:
                label = 'nolabel'
        d = os.path.join(cwd, 'traces')
        if not os.path.isdir(d):
            os.makedirs(d)
        clean = ''.join(c if c.isalnum() or c in '-_' else '_' for c in label)
        name = ('%s.jsonl' % clean) if S.get('auto') else ('%s_%d.jsonl' % (clean, int(time.time())))
        if os.path.exists(os.path.join(d, name)):
            name = name[:-6] + '_%d.jsonl' % int(time.time())
        S['name'] = name
        S['path'] = os.path.join(d, name)
        mkfile(S['path'])
        P['next'] = 0.0
        P['lastsel'] = {}
        cam, evt = pov_paths()
        if cam:
            mkfile(cam)
        if evt:
            mkfile(evt)
            # orders that happened before the first sample (rare) were queued
            for line in P['pending']:
                wq(evt, line)
            P['pending'] = []
        with open(os.path.join(cwd, 'lw_trace_name.txt'), 'w') as f:
            f.write(name)
        active_marker(True)
        w('recording to', S['path'], '(cam', cam, 'evt', evt, ')')

    def amount(rn, owner):
        from core.resources import GetResourceInfo
        try:
            return round(GetResourceInfo(rn).GetResourceAmount(owner), 1)
        except Exception:
            return None

    def sample(t):
        from core.units import unitlist
        from core.strategicai.info import strategicplayers
        cps = []
        ents = []
        pl = {}
        fowm = None
        vown = []
        try:
            if S.get('fowm') is None:
                from fow import FogOfWarMgr
                S['fowm'] = FogOfWarMgr()
            fowm = S['fowm']
            vown = [o for o in sorted(unitlist.keys()) if o != 0]
        except Exception:
            fowm = None
        for owner in sorted(unitlist.keys()):
            if owner == 0 and not S.get('cpdone'):
                pass
            try:
                lst = list(unitlist[owner])
            except Exception:
                continue
            if owner == 0:
                continue
            p = pl.setdefault(str(owner), {'u': {}, 'b': {}, 'bc': 0, 'q': [], 'bq': [], 'idle': 0, 'pop': 0, 'inprod': 0})
            for u in lst:
                try:
                    ui = u.unitinfo
                    nm = ui.name
                    if 'dummy' in nm or nm.startswith('control_point'):
                        continue
                    hint = ui.sai_hint or ()
                    if nm not in S['meta']:
                        try:
                            cs = [0, 0, 0]
                            for cset in (ui.costs or []):
                                for ent_c in cset:
                                    if ent_c[0] == 'requisition':
                                        cs[0] += ent_c[1]
                                    elif ent_c[0] == 'scrap':
                                        cs[1] += ent_c[1]
                                    elif ent_c[0] == 'power':
                                        cs[2] += ent_c[1]
                            S['meta'][nm] = [cs[0], cs[1], cs[2], sorted(str(h) for h in hint), getattr(ui, 'buildtime', 0)]
                            S['newmeta'][nm] = S['meta'][nm]
                        except Exception:
                            S['meta'][nm] = [0, 0, 0, [], 0]
                            S['newmeta'][nm] = S['meta'][nm]
                    isb = ('sai_building' in hint) or ('sai_controlpoint' in hint) or hasattr(u, 'buildqueue')
                    o = u.GetAbsOrigin()
                    try:
                        hp = getattr(u, 'health', None)
                        if hp is None:
                            hp = u.GetHealth()
                        mhp = getattr(u, 'maxhealth', None) or u.GetMaxHealth()
                        mhp = max(1, mhp)
                    except Exception:
                        hp, mhp = 1, 1
                    kind = 1 if isb else 0
                    prog = 1.0
                    if isb:
                        try:
                            prog = float(u.constructprogress)
                        except Exception:
                            prog = 1.0
                        if prog < 0.999:
                            p['bc'] += 1
                    row = [owner, kind, tid(nm), round(o.x), round(o.y), round(hp * 100.0 / mhp), round(prog * 100)]
                    vm = -1
                    if fowm is not None:
                        try:
                            vm = 0
                            for vi, vo in enumerate(vown):
                                if vo == owner or not fowm.PointInFOW(o, vo):
                                    vm |= (1 << vi)
                        except Exception:
                            vm = -1
                    row.append(vm)
                    try:
                        row.append(int(round(u.GetAbsAngles().y)))
                    except Exception:
                        row.append(0)
                    ents.append(row)
                    if isb:
                        p['b'][nm] = p['b'].get(nm, 0) + 1
                        q = getattr(u, 'buildqueue', None)
                        if q is not None and prog >= 0.999:
                            items = []
                            for bq in list(q):
                                try:
                                    for ab in list(bq.abilities):
                                        items.append(getattr(ab, 'name', None) or str(ab))
                                except Exception:
                                    pass
                            if items:
                                first = list(q)[0]
                                try:
                                    pr = 1.0 - (first.nextcompletiontime - t) / max(0.01, first.buildtime)
                                except Exception:
                                    pr = 0
                                p['q'].append([tid(nm), items, round(pr, 2)])
                                p['bq'].append([round(o.x), round(o.y), tid(nm), items, round(pr, 2)])
                                p['inprod'] += len(items)
                            else:
                                p['idle'] += 1
                    else:
                        p['u'][nm] = p['u'].get(nm, 0) + 1
                        try:
                            p['pop'] += ui.population
                        except Exception:
                            pass
                except Exception:
                    S['errs'] += 1
                    if S['errs'] < 6:
                        w('ent error', traceback.format_exc())
        try:
            from entities import entlist
            ent = None
            n = 0
            while n < 60:
                ent = entlist.FindEntityByClassname(ent, 'control_point')
                if ent is None:
                    break
                n += 1
                try:
                    nm = ent.unitinfo.name
                except Exception:
                    nm = 'control_point'
                if 'dummy' in nm:
                    continue
                o = ent.GetAbsOrigin()
                ow = ent.GetOwnerNumber()
                try:
                    prog = float(ent.constructprogress)
                except Exception:
                    prog = 1.0
                ents.append([ow, 2, tid(nm), round(o.x), round(o.y), 100, round(prog * 100)])
                if ow in (0, None):
                    continue
                p = pl.get(str(ow))
                if p is not None:
                    lvl = '2' if 'lvl2' in nm else ('1' if 'lvl1' in nm else '0')
                    cp = p.setdefault('cp', {})
                    cp[lvl] = cp.get(lvl, 0) + 1
        except Exception:
            S['errs'] += 1
            if S['errs'] < 6:
                w('cp error', traceback.format_exc())
        for owner in list(pl.keys()):
            o = int(owner)
            pl[owner]['res'] = [amount('requisition', o), amount('scrap', o), amount('power', o)]
            try:
                from core.resources import resourcecaps as _rc
                pl[owner]['cap'] = [int(_rc[o]['requisition']), int(_rc[o]['scrap']), int(_rc[o]['power'])]
            except Exception:
                pass
            try:
                ir = strategicplayers[o].incomerates
                pl[owner]['inc'] = [ir.get('requisition', 0), ir.get('scrap', 0), ir.get('power', 0)]
            except Exception:
                pass
        newc = {}
        try:
            pc = S.setdefault('pcol', {})
            if S.get('colread', 0) % 3 == 0:
                try:
                    with open(os.path.join(cwd, 'lw_teamcolors.json')) as fcol:
                        cc = json.load(fcol)
                    live = set(str(o_) for o_ in unitlist.keys())
                    for ko, vo_ in cc.items():
                        # only owners that exist in this game; the newest value wins (a unit starts with a default colour
                        # until its player colour is assigned)
                        if ko in live and pc.get(ko) != vo_:
                            pc[ko] = vo_
                            newc[ko] = vo_
                except Exception:
                    pass
            S['colread'] = S.get('colread', 0) + 1
        except Exception:
            newc = {}
        if pl or any(r[0] for r in ents):
            S['hadunits'] = True
        out = {'t': round(t, 1), 'p': pl, 'e': ents}
        if newc:
            out['pcol'] = newc
        if fowm is not None and vown:
            out['vo'] = vown
        if not S.get('fac'):
            try:
                gr = importlib.import_module('gamerules').gamerules
                f = {}
                for d in list(gr.gameplayers):
                    f[str(d.get('ownernumber'))] = d.get('faction')
                if f:
                    S['fac'] = f
            except Exception:
                pass
        if S.get('fac') and not S.get('facwritten'):
            out['fac'] = S['fac']
            S['facwritten'] = True
            try:
                gr = importlib.import_module('gamerules').gamerules
                pi = {}
                for d in list(gr.gameplayers):
                    pi[str(d.get('ownernumber'))] = {'name': str(d.get('playername') or ''), 'team': d.get('team'),
                                                     'faction': d.get('faction'), 'cpu': bool(d.get('iscpu'))}
                    ex = {}
                    for kk, vv in d.items():
                        if isinstance(vv, (str, int, float, bool)) or (isinstance(vv, (list, tuple)) and len(vv) < 6 and all(isinstance(q, (int, float)) for q in vv)):
                            ex[str(kk)] = vv if not isinstance(vv, tuple) else list(vv)
                    pi[str(d.get('ownernumber'))]['raw'] = ex
                out['pinfo'] = pi
            except Exception:
                pass
            out['map'] = map_name()
            try:
                out['gt0'] = float(importlib.import_module('gamerules').gamerules.gametime)
            except Exception:
                pass
            try:
                gr2 = importlib.import_module('gamerules').gamerules
                for nm in dir(gr2):
                    if 'olor' in nm:
                        v = getattr(gr2, nm)
                        if isinstance(v, (list, tuple)):
                            out['gr_' + nm] = [conv(q) or repr(q)[:40] for q in v][:16]
            except Exception:
                pass
        return out

    # ------------------------------------------------------------ player point of view (camera / mouse / selection)
    def get_players():
        for modname in ('entities', 'playermgr', 'utils'):
            try:
                m = importlib.import_module(modname)
                f = getattr(m, 'UTIL_GetPlayers', None)
                if f is not None:
                    return list(f())
            except Exception:
                pass
        return []

    def ent_pos(e):
        try:
            o = e.GetAbsOrigin()
            return round(float(o.x), 1), round(float(o.y), 1)
        except Exception:
            return None

    def sel_positions(p, cap=120):
        out = []
        try:
            for u in list(p.GetSelection())[:cap]:
                q = ent_pos(u)
                if q is not None:
                    out.append([q[0], q[1]])
        except Exception:
            pass
        return out

    def sel_info(p, cap=120):
        """(server entity indices, positions) for the current selection."""
        ids, pos = [], []
        try:
            for u in list(p.GetSelection())[:cap]:
                try:
                    ids.append(int(u.entindex()))
                except Exception:
                    pass
                q = ent_pos(u)
                if q is not None:
                    pos.append([q[0], q[1]])
        except Exception:
            pass
        return ids, pos

    def pov_sample(t):
        """Write one camera/mouse/selection keyframe. Cheap: a handful of players, no fog queries."""
        cam, evt = pov_paths()
        if not cam:
            return
        ps = get_players()
        if not ps:
            return
        out = {}
        for p in ps:
            try:
                o = int(p.GetOwnerNumber())
            except Exception:
                continue
            if not o:
                continue
            try:
                pos = p.GetAbsOrigin()
            except Exception:
                continue
            pitch = yaw = 0.0
            # The server does not expose pl.v_angle to Python, but some builds return it here.
            for fn in ('EyeAngles', 'LocalEyeAngles', 'GetAbsAngles'):
                try:
                    a = getattr(p, fn)()
                    if a is not None:
                        pitch, yaw = float(a.x), float(a.y)
                        break
                except Exception:
                    pass
            d = {'c': [round(float(pos.x), 1), round(float(pos.y), 1), round(float(pos.z), 1),
                       round(pitch, 1), round(yaw, 1)]}
            # Original entity indices do not exist in the replayed map (units are recreated),
            # so selection positions are the only reliable identity. Keep them current every
            # keyframe while something is selected so moving units can still be matched.
            # An empty selection is written once when it changes to avoid file bloat.
            ids, s = sel_info(p)
            sig = tuple(sorted(ids))
            changed = (sig != P['lastsel'].get(o))
            if changed:
                P['lastsel'][o] = sig
                d['i'] = ids
            if s or changed:
                d['s'] = s
            try:
                md = p.GetMouseData()
                mp = getattr(md, 'endpos', None)
                if mp is not None:
                    d['m'] = [round(float(mp.x), 1), round(float(mp.y), 1)]
            except Exception:
                pass
            out[str(o)] = d
        if not out:
            return
        try:
            wq(cam, json.dumps({'t': round(float(t), 2), 'p': out}) + chr(10))
        except Exception:
            P['errs'] += 1

    def on_order(player=None, **kw):
        """Server side post_orderunits receiver: remember where the player right clicked."""
        try:
            if player is None or not S.get('active'):
                return
            o = int(player.GetOwnerNumber())
            if not o:
                return
            md = player.GetMouseData()
            tp = getattr(md, 'endpos', None)
            if tp is None:
                tp = getattr(md, 'groundendpos', None)
            if tp is None:
                return
            ev = {'t': round(float(gglob().curtime), 2), 'o': o,
                  'x': round(float(tp.x), 1), 'y': round(float(tp.y), 1),
                  'z': round(float(tp.z), 1), 's': sel_positions(player)}
            try:
                te = getattr(md, 'ent', None)
                if te is not None:
                    q = ent_pos(te)
                    if q is not None:
                        ev['e'] = [q[0], q[1]]
            except Exception:
                pass
            line = json.dumps(ev) + chr(10)
            cam, evt = pov_paths()
            if evt:
                wq(evt, line)
            else:
                P['pending'].append(line)
                if len(P['pending']) > 50:
                    P['pending'] = P['pending'][-50:]
            P['orders'] += 1
        except Exception:
            P['errs'] += 1

    def conv(c):
        # Colour objects (0-255) or Vectors (0-1 floats)
        try:
            xs = [float(c.x), float(c.y), float(c.z)]
            if max(xs) <= 1.0:
                xs = [q * 255.0 for q in xs]
            return [int(round(q)) for q in xs]
        except Exception:
            pass
        for get in (lambda: [int(c.r()), int(c.g()), int(c.b())], lambda: [int(c.r), int(c.g), int(c.b)], lambda: [int(c[0]), int(c[1]), int(c[2])]):
            try:
                return get()
            except Exception:
                pass
        return None

    def diag_colors(u, owner):
        # one-off dump of everything that looks like a player/team colour, to find where the game keeps it
        try:
            w('color diag: unit', type(u).__name__, [n for n in dir(u) if 'olor' in n][:30])
            for nm in ('GetTeamColor', 'GetRenderColor', 'GetPlayerColor'):
                try:
                    v = getattr(u, nm)()
                    w('color diag:', nm, '->', type(v).__name__, repr(v)[:120], conv(v))
                except Exception:
                    w('color diag:', nm, 'failed', traceback.format_exc().splitlines()[-1])
            try:
                gr = importlib.import_module('gamerules').gamerules
                for nm in dir(gr):
                    if 'olor' in nm:
                        try:
                            v = getattr(gr, nm)
                            w('color diag: gamerules.%s' % nm, type(v).__name__, repr(v)[:300])
                        except Exception:
                            pass
            except Exception:
                w('color diag: gamerules failed', traceback.format_exc().splitlines()[-1])
            try:
                from gameinterface import ConVarRef
                w('color diag: cl_teamcolor_relationbased', ConVarRef('cl_teamcolor_relationbased').GetString())
            except Exception:
                pass
        except Exception:
            w('color diag failed', traceback.format_exc().splitlines()[-1])

    def map_name():
        try:
            from gameinterface import ConVarRef
            m = str(ConVarRef('host_map').GetString()).replace(chr(92), '/').split('/')[-1]
            if m.endswith('.bsp'):
                m = m[:-4]
            if m:
                return m
        except Exception:
            pass
        try:
            m = str(gglob().mapname)
            if m and 'object' not in m:
                return m
        except Exception:
            pass
        return 'game'

    def mk_label():
        mp = map_name()
        return '%s_%s' % (mp, time.strftime('%Y%m%d_%H%M%S'))

    def reset_file():
        old = S.get('path')
        S['path'] = None
        S['name'] = None
        if old:
            wq(old, '', True)
            cam = old[:-6] + '.cam.jsonl' if old.endswith('.jsonl') else None
            evt = old[:-6] + '.evt.jsonl' if old.endswith('.jsonl') else None
            if cam:
                wq(cam, '', True)
            if evt:
                wq(evt, '', True)
        active_marker(False)
        P['next'] = 0.0
        P['lastsel'] = {}
        P['pending'] = []
        S['newmeta'] = dict(S['meta'])
        S['pcol'] = {}
        S['hadunits'] = False
        S.update({'types': [], 'tidx': {}, 'ntypes': None, 'fac': None, 'facwritten': False, 'n': 0, 'demo': False})

    def perframe():
        try:
            if not is_server():
                return      # the client has its own camera/colour collectors; start_rec lives on the server only
            g = gglob()
            if g is None:
                return
            t = g.curtime
            # The client owns lw_record_auto (it also works in the lobby, where the server
            # Python is not loaded yet). Pick up changes made while a game is running.
            if t - S.get('flag_t', -9.0) > 1.0:
                S['flag_t'] = t
                try:
                    want = os.path.exists(os.path.join(cwd, 'lw_record_auto.flag'))
                except Exception:
                    want = S.get('autoarm', False)
                if want != S.get('autoarm'):
                    S['autoarm'] = want
                    w('auto record flag:', 'on' if want else 'off')
                    if want and not S['active']:
                        try:
                            start_rec(auto=True)
                        except Exception:
                            w('auto record start failed', traceback.format_exc().splitlines()[-1])
                        return
                    if (not want) and S['active'] and not S.get('manual'):
                        try:
                            stop_rec()
                        except Exception:
                            S['active'] = False
                        return
            if not S['active']:
                if S.get('autoarm') and t > 1.0:
                    try:
                        start_rec(auto=True)
                    except Exception:
                        w('auto record start failed', traceback.format_exc().splitlines()[-1])
                return
            now = time.time()
            prev_wall = S.get('wall')
            prev_t = S.get('lastt', 0.0)
            S['wall'] = now
            if prev_wall is not None and now - prev_wall > 0.30 and abs(t - prev_t) < 0.20:
                # the game thread stopped advancing for this long: logs the exact wall time and
                # how many game seconds were lost, so a pause can be matched with a recording session
                S['hitches'] += 1
                if S['hitches'] <= 30:
                    w('HITCH %.0f ms wall=%.1f game_t=%.2f' % ((now - prev_wall) * 1000.0, now, t))
            if t < prev_t - 1.0:
                # a new map/game started in the same session.
                # A manual lw_record of a real match is finished when the map changes (this
                # also catches returning to the lobby); do not leave an empty lobby trace.
                if S.get('manual') and S.get('hadunits'):
                    w('map/game changed: stopping manual recording automatically')
                    try:
                        stop_rec()
                    except Exception:
                        S['active'] = False
                        reset_file()
                    return
                reset_file()
                if S.get('auto'):
                    S['label'] = mk_label()
                S['next'] = t
            S['lastt'] = t
            if S.get('path') is None and t >= S['next']:
                open_file()
            # camera/mouse/selection keyframes (5 Hz) are independent of the 1 Hz trace sample
            if S.get('path') is not None and t >= P['next']:
                P['next'] = t + 0.2
                try:
                    pov_sample(t)
                except Exception:
                    P['errs'] += 1
                    if P['errs'] < 6:
                        w('pov sample failed', traceback.format_exc().splitlines()[-1])
            if t < S['next']:
                return
            S['next'] = t + S.get('dt', 5.0)
            if os.path.exists('lw_demo.txt') and not S.get('demo') and t > 8.0:
                S['demo'] = True
                from gameinterface import engine as _en
                dn = open('lw_demo.txt').read().strip() or 'lwdemo'
                _en.ServerCommand('tv_record ' + dn + '\n')
                w('tv_record sent', dn)
            w0 = time.time()
            s = sample(t)
            sms = (time.time() - w0) * 1000.0
            S['smax'] = max(S.get('smax', 0.0), sms)
            S['savg'] = (S.get('savg', 0.0) * S.get('sn', 0) + sms) / (S.get('sn', 0) + 1)
            S['sn'] = S.get('sn', 0) + 1
            if sms > 30.0 and S.get('slowlogs', 0) < 20:
                S['slowlogs'] = S.get('slowlogs', 0) + 1
                w('SLOW SAMPLE %.1f ms t=%.1f ents=%d' % (sms, t, len(s.get('e') or [])))
            if S.get('ntypes') != len(S['types']):
                S['ntypes'] = len(S['types'])
                s['types'] = list(S['types'])
            if S['newmeta']:
                s['meta'] = S['newmeta']
                S['newmeta'] = {}
            if S.get('path'):
                wq(S['path'], json.dumps(s) + chr(10))
            S['n'] += 1
            if t - S.get('perft', 0.0) > 60.0:
                S['perft'] = t
                w('perf: samples %d avg %.1f ms max %.1f ms | hitches %d | orders %d | pov errs %d | writer errs %d'
                  % (S.get('sn', 0), S.get('savg', 0.0), S.get('smax', 0.0), S.get('hitches', 0), P['orders'], P['errs'], W['errs']))
        except Exception:
            S['errs'] += 1
            if S['errs'] < 6:
                w('perframe error', traceback.format_exc())

    RegisterPerFrameMethod(perframe)
    w('lw_trace registered, active %s' % S['active'])

    IS = {'server': None}
    def is_server():
        if IS['server'] is not None:
            return IS['server']
        try:
            from entities import DispatchSpawn
            IS['server'] = True
        except Exception:
            IS['server'] = False
        return IS['server']

    if not is_server():
        # client side: the team colour of each owner only exists on the client; hand it to the recorder through a file
        try:
            CC = {'last': 0.0, 'cols': {}, 'diag': 0}

            def cperframe():
                try:
                    now = time.time()
                    if now - CC['last'] < 2.0:
                        return
                    CC['last'] = now
                    from core.units import unitlist
                    changed = False
                    for owner in list(unitlist.keys()):
                        if owner == 0:
                            continue
                        for u in list(unitlist[owner])[:3]:
                            try:
                                c = u.GetTeamColor()
                                v = conv(c)
                                if CC['diag'] < 3:
                                    CC['diag'] += 1
                                    w('client teamcolor', owner, type(c).__name__, repr(c)[:80], v)
                                if v:
                                    if CC['cols'].get(str(owner)) != v:
                                        CC['cols'][str(owner)] = v
                                        changed = True
                                    break
                            except Exception:
                                if CC['diag'] < 3:
                                    CC['diag'] += 1
                                    w('client GetTeamColor failed', traceback.format_exc().splitlines()[-1])
                    if changed:
                        with open(os.path.join(cwd, 'lw_teamcolors.json'), 'w') as fcol:
                            json.dump(CC['cols'], fcol)
                except Exception:
                    if CC['diag'] < 6:
                        CC['diag'] += 1
                        w('client colour collector error', traceback.format_exc().splitlines()[-1])
            RegisterPerFrameMethod(cperframe)
            w('client colour collector registered')

            # Exact local camera angles. The server cannot read pl.v_angle from Python, but the
            # client can. Keyed by the trace name the server wrote to lw_trace_active.txt.
            CP = {'last': 0.0, 'chk': 0.0, 'name': None, 'path': None, 'uipath': None, 'uipvw': '__unset__', 'uimenu': '__unset__', 'diag': 0, 'errs': 0}
            def cpovframe():
                try:
                    now = time.time()
                    wl = CP.get('wall')
                    CP['wall'] = now
                    if wl is not None and now - wl > 0.4 and CP.get('active'):
                        w('CLIENT HITCH %.0f ms wall=%.1f' % ((now - wl) * 1000.0, now))
                    if now - CP['last'] < 0.2:
                        return
                    CP['last'] = now
                    if now - CP['chk'] >= 1.0:
                        CP['chk'] = now
                        try:
                            with open(os.path.join(cwd, 'lw_trace_active.txt')) as f:
                                CP['active'] = f.read().strip()
                        except Exception:
                            CP['active'] = ''
                    nm = CP.get('active') or ''
                    if not nm:
                        if CP['path']:
                            wq(CP['path'], '', True)
                            CP['path'] = None
                        if CP['uipath']:
                            wq(CP['uipath'], '', True)
                            CP['uipath'] = None
                        CP['name'] = None
                        return
                    if nm != CP['name']:
                        if CP['path']:
                            wq(CP['path'], '', True)
                        if CP['uipath']:
                            wq(CP['uipath'], '', True)
                        base = nm[:-6] if nm.endswith('.jsonl') else nm
                        CP['path'] = os.path.join(cwd, 'traces', base + '.ccam.jsonl')
                        CP['uipath'] = os.path.join(cwd, 'traces', base + '.ui.jsonl')
                        mkfile(CP['path'])
                        mkfile(CP['uipath'])
                        CP['uipvw'] = '__unset__'
                        CP['uimenu'] = '__unset__'
                        CP['name'] = nm
                        w('client camera recording', nm)
                    p = None
                    for p_ in get_players():
                        try:
                            if p_.IsLocalPlayer():
                                p = p_
                                break
                        except Exception:
                            pass
                        if p is None:
                            p = p_
                    if p is None:
                        return
                    try:
                        o = int(p.GetOwnerNumber())
                    except Exception:
                        return
                    if not o:
                        return
                    # Active placement preview and opened build menu (client-only state).
                    if CP.get('uipath'):
                        rec = {}
                        pvw = None
                        try:
                            ab = p.GetSingleActiveAbility()
                        except Exception:
                            ab = None
                        if ab is not None:
                            try:
                                tp = getattr(ab, 'targetpos', None)
                                model = getattr(ab, 'modelname', None)
                                if not model:
                                    ml = getattr(ab, 'modellist', None)
                                    if ml:
                                        model = list(ml)[0]
                                if tp is not None and model:
                                    ta = getattr(ab, 'targetangle', None)
                                    yw = float(ta.y) if ta is not None else 0.0
                                    try:
                                        ok = 1 if ab.IsValidPosition(tp) else 0
                                    except Exception:
                                        ok = 1
                                    pvw = [str(model), round(float(tp.x), 1), round(float(tp.y), 1), round(float(tp.z), 1),
                                           round(yw, 1), ok, round(float(getattr(ab, 'scale', 1.0)), 2), str(getattr(ab, 'name', ''))]
                            except Exception:
                                pvw = None
                        if pvw != CP.get('uipvw'):
                            CP['uipvw'] = pvw
                            rec['pvw'] = pvw
                        menus = []
                        try:
                            for d in list(getattr(p, 'hudabilitiesmap', []) or []):
                                try:
                                    menus.append([str(k) for k in d.keys()])
                                except Exception:
                                    pass
                        except Exception:
                            pass
                        if menus != CP.get('uimenu'):
                            CP['uimenu'] = menus
                            rec['menu'] = menus
                        if rec:
                            try:
                                rec['t'] = round(float(gglob().curtime), 2)
                                rec['o'] = o
                                wq(CP['uipath'], json.dumps(rec) + chr(10))
                            except Exception:
                                pass
                    from vmath import QAngle
                    va = QAngle(0.0, 0.0, 0.0)
                    got = False
                    try:
                        from gameinterface import engine as _eng
                        _eng.GetViewAngles(va)
                        pitch, yaw = float(va.x), float(va.y)
                        got = abs(pitch) > 0.01 or abs(yaw) > 0.01
                    except Exception:
                        pass
                    if not got:
                        try:
                            a = p.GetAbsAngles()
                            pitch, yaw = float(a.x), float(a.y)
                            got = abs(pitch) > 1.0 or abs(yaw) > 1.0
                        except Exception:
                            pitch, yaw = 0.0, 0.0
                    if not got:
                        if CP['diag'] < 3:
                            CP['diag'] += 1
                            w('client camera: engine view angles unavailable, using server track')
                        return      # leave it to the server track (auto yaw)
                    pos = p.GetAbsOrigin()
                    if CP['diag'] < 3:
                        CP['diag'] += 1
                        w('client camera sample owner', o, 'pos', (round(pos.x, 1), round(pos.y, 1)),
                          'angles', (round(pitch, 1), round(yaw, 1)), 'exact', got)
                    if CP['path']:
                        wq(CP['path'], json.dumps({'t': round(float(gglob().curtime), 2), 'o': o,
                                                   'c': [round(float(pos.x), 1), round(float(pos.y), 1), round(float(pos.z), 1),
                                                         round(pitch, 1), round(yaw, 1)]}) + chr(10))
                except Exception:
                    CP['errs'] += 1
                    if CP['errs'] < 6:
                        w('client camera error', traceback.format_exc().splitlines()[-1])
            RegisterPerFrameMethod(cpovframe)
            w('client camera recorder registered')

            # This must exist on the client: in the lobby there is no server Python yet,
            # so a server-only command would silently not exist when typed there.
            try:
                from gameinterface import concommand as _concommand
                def csay(msg):
                    w(msg)
                    try:
                        from srcbuiltins import Msg
                        Msg('[trace] ' + msg + chr(10))
                    except Exception:
                        pass
                autflag = os.path.join(cwd, 'lw_record_auto.flag')
                @_concommand('lw_record_auto', 'lw_record_auto <1|0>: enable/disable automatic recording; no argument shows state', 0, useweakref=False)
                def c_recauto_client(args):
                    try:
                        val = args.Arg(1).strip().lower() if args.ArgC() > 1 else ''
                    except Exception:
                        val = ''
                    enabled = os.path.exists(autflag)
                    if val in ('1', 'on', 'true', 'yes'):
                        if enabled:
                            csay('automatic recording is already ON')
                            return
                        try:
                            open(autflag, 'w').close()
                        except Exception:
                            csay('could not create lw_record_auto.flag')
                            return
                        csay('automatic recording is ON (persists; starts now or with the next game)')
                    elif val in ('0', 'off', 'false', 'no'):
                        if not enabled:
                            csay('automatic recording is already OFF')
                            return
                        try:
                            os.remove(autflag)
                        except Exception:
                            csay('could not remove lw_record_auto.flag')
                            return
                        csay('automatic recording is OFF')
                    else:
                        csay('automatic recording is %s | usage: lw_record_auto 1 or 0' % ('ON' if enabled else 'OFF'))
                S['kc'] = c_recauto_client
            except Exception:
                w('client auto-record command failed', traceback.format_exc().splitlines()[-1])
        except Exception:
            w('client colour setup failed', traceback.format_exc().splitlines()[-1])

    try:
        if is_server():
            from gameinterface import concommand

            def say(msg):
                w(msg)
                try:
                    from srcbuiltins import Msg
                    Msg('[trace] ' + msg + chr(10))
                except Exception:
                    pass

            def arg(args, i, default=''):
                try:
                    return args.Arg(i) if args.ArgC() > i else default
                except Exception:
                    return default

            def start_rec(auto=False):
                reset_file()
                S['label'] = mk_label()
                S['auto'] = True
                S['dt'] = 1.0
                S['next'] = 0.0
                S['lastt'] = 0.0
                S['wall'] = None
                S['hitches'] = 0
                S['smax'] = 0.0
                S['savg'] = 0.0
                S['sn'] = 0
                S['perft'] = 0.0
                S['slowlogs'] = 0
                S['manual'] = not auto
                S['autoarm'] = auto
                S['hadunits'] = False
                S['active'] = True
                say('recording started: %s (type lw_record_stop to finish)' % S['label'])

            def stop_rec():
                nm = S.get('name') if S.get('path') else None
                S['active'] = False
                say('recording stopped' + (': traces/%s' % nm if nm else '') +
                    ' | samples %d avg %.1f ms max %.1f ms | hitches %d | orders %d'
                    % (S.get('sn', 0), S.get('savg', 0.0), S.get('smax', 0.0), S.get('hitches', 0), P['orders']))
                wasauto = not S.get('manual', True)
                reset_file()
                S['active'] = False
                S['autoarm'] = False
                if wasauto:
                    try:
                        os.remove(os.path.join(cwd, 'lw_record_auto.flag'))
                    except Exception:
                        pass
                    say('automatic recording disabled')

            # Orders are fired after the server applied them; the arrow target is the mouse world position.
            try:
                from core.signals import post_orderunits
                if not getattr(post_orderunits, '_lw_order_connected', False):
                    post_orderunits.connect(on_order, weak=False)
                    post_orderunits._lw_order_connected = True
                    w('order recorder connected')
            except Exception:
                w('order recorder failed', traceback.format_exc().splitlines()[-1])

            @concommand('lw_record', 'start recording this game for replay (call again to stop)', 0, useweakref=False)
            def c_rec(args):
                if S['active']:
                    stop_rec()
                else:
                    start_rec()
            S['k1'] = c_rec

            @concommand('lw_record_stop', 'stop recording', 0, useweakref=False)
            def c_recstop(args):
                stop_rec()
            S['k2'] = c_recstop

            w('trace commands registered')
    except Exception:
        w('command registration failed', traceback.format_exc())

try:
    _lwtr_main()
except Exception:
    import traceback as _tb
    try:
        open('lw_trace.log', 'a').write('failed ' + _tb.format_exc())
    except Exception:
        pass
