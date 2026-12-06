# lw_trace.py - per-game tracer for the dashboard replay and the in-game replay player.
# Active if tune.flag exists in cwd (training harness), or after the console command (listen server):
#   lw_record        start recording (a second call stops it). File: traces/<map>_<date>_<time>.jsonl, sampled every second.
#   lw_record_stop   stop recording
# Samples every 5 game seconds into traces/<label>_<starttime>.jsonl. Python 3.4, all names local.
def _lwtr_main():
    import os, json, time, traceback, importlib
    from srcbuiltins import RegisterPerFrameMethod
    cwd = os.getcwd()
    armed = os.path.exists(os.path.join(cwd, 'tune.flag'))
    logp = os.path.join(cwd, 'lw_trace.log')
    dt_ = 5.0
    for fl, v in (('tracefast1.flag', 1.0), ('tracefast2.flag', 2.0)):
        if os.path.exists(os.path.join(cwd, fl)):
            dt_ = v
            break
    open(logp, 'w').close()
    S = {'active': armed, 'label': None, 'dt': dt_, 'meta': {}, 'newmeta': {}, 'next': dt_, 'errs': 0, 'types': [], 'tidx': {}, 'f': None, 'bounds': None, 'n': 0}

    def w(*a):
        try:
            with open(logp, 'a') as f:
                f.write(' '.join(str(x) for x in a) + '\n')
        except Exception:
            pass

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
        S['f'] = open(os.path.join(d, name), 'w')
        with open(os.path.join(cwd, 'lw_trace_name.txt'), 'w') as f:
            f.write(name)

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
            p = pl.setdefault(str(owner), {'u': {}, 'b': {}, 'bc': 0, 'q': [], 'idle': 0, 'pop': 0, 'inprod': 0})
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
        try:
            if S['f'] is not None:
                S['f'].close()
        except Exception:
            pass
        S['f'] = None
        S['newmeta'] = dict(S['meta'])
        S['pcol'] = {}
        S.update({'types': [], 'tidx': {}, 'ntypes': None, 'fac': None, 'facwritten': False, 'n': 0, 'demo': False})

    def perframe():
        try:
            g = gglob()
            if g is None:
                return
            if not S['active']:
                return
            t = g.curtime
            if t < S.get('lastt', 0.0) - 1.0:
                # a new map/game started in the same session: begin a new trace file
                reset_file()
                if S.get('auto'):
                    S['label'] = mk_label()
                S['next'] = t
            S['lastt'] = t
            if t < S['next']:
                return
            S['next'] = t + S.get('dt', 5.0)
            if S['f'] is None:
                open_file()
            if os.path.exists('lw_demo.txt') and not S.get('demo') and t > 8.0:
                S['demo'] = True
                from gameinterface import engine as _en
                dn = open('lw_demo.txt').read().strip() or 'lwdemo'
                _en.ServerCommand('tv_record ' + dn + '\n')
                w('tv_record sent', dn)
            s = sample(t)
            if S.get('ntypes') != len(S['types']):
                S['ntypes'] = len(S['types'])
                s['types'] = list(S['types'])
            if S['newmeta']:
                s['meta'] = S['newmeta']
                S['newmeta'] = {}
            S['f'].write(json.dumps(s) + '\n')
            S['f'].flush()
            S['n'] += 1
        except Exception:
            S['errs'] += 1
            if S['errs'] < 6:
                w('perframe error', traceback.format_exc())

    RegisterPerFrameMethod(perframe)
    w('lw_trace registered, active %s' % S['active'])

    def is_server():
        try:
            from entities import DispatchSpawn
            return True
        except Exception:
            return False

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

            def start_rec():
                reset_file()
                S['label'] = mk_label()
                S['auto'] = True
                S['dt'] = 1.0
                S['next'] = 0.0
                S['lastt'] = 0.0
                S['active'] = True
                say('recording started: %s (type lw_record_stop to finish)' % S['label'])

            def stop_rec():
                nm = S.get('name') if S['f'] is not None else None
                reset_file()
                S['active'] = False
                say('recording stopped' + (': traces/%s' % nm if nm else ''))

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
