# lw_replay_panel.py - client-side control panel for lw_replay.py. Python 3.4, no f-strings.
# Reads lw_replay_state.json (written by the server side script) and sends lw_replay_* commands.
# Console: lw_replay_panel   (show / hide the panel). It also opens by itself when a replay is loaded.
def _lwpn_main():
    import os, json, time, traceback
    cwd = os.getcwd()
    logp = os.path.join(cwd, 'lw_replay.log')

    def w(*a):
        try:
            with open(logp, 'a') as f:
                f.write('%.1f panel ' % time.time() + ' '.join(str(x) for x in a) + '\n')
        except Exception:
            pass

    try:
        from vgui import scheme, surface
        from vgui.controls import Frame, Button, Label
        from utils import ScreenWidth
        from vmath import Vector, QAngle
    except Exception:
        return          # server side (no vgui): nothing to do

    try:
        from srcbuiltins import RegisterPerFrameMethod
        from gameinterface import engine, concommand
    except Exception:
        w('imports failed', traceback.format_exc().splitlines()[-1])
        return

    S = {'mm_ok': False, 'mm_logged': 0, 'radar': False, 'panel': None, 'last': 0.0, 'seen': None, 'closed_by_user': False, 'state': {}, 'errs': 0}

    def send(cmd):
        try:
            engine.ServerCommand(cmd + chr(10))
        except Exception:
            w('send failed', cmd, traceback.format_exc().splitlines()[-1])

    def fmt(t):
        t = int(max(0, t))
        return '%d:%02d' % (t // 60, t % 60)

    RS = {'good': None, 'thread': None, 'errs': 0, 'path': os.path.join(cwd, 'lw_replay_state_%d.json' % os.getpid())}
    def state_reader_start():
        try:
            import threading as _threading
        except Exception:
            return False
        try:
            def run():
                while True:
                    try:
                        with open(RS['path']) as f:
                            RS['good'] = json.load(f)
                    except Exception:
                        pass        # file is being replaced: keep the last good state
                    try:
                        time.sleep(0.1)
                    except Exception:
                        return
            th = _threading.Thread(target=run)
            try:
                th.daemon = True
            except Exception:
                pass
            th.start()
            RS['thread'] = th
            return True
        except Exception:
            return False
    state_reader_start()
    w('state file reader: %s' % ('background' if RS['thread'] is not None else 'synchronous'))

    def read_state():
        # the reader thread does the disk I/O; the game thread only looks at the last parsed state
        if RS['thread'] is not None:
            return RS['good']
        try:
            with open(RS['path']) as f:
                RS['good'] = json.load(f)
        except Exception:
            pass
        return RS['good']

    CP = {'p': None, 'last': 0.0, 'errs': 0, 'diag': 0}
    def local_player():
        if CP['p'] is not None:
            return CP['p']
        for modname in ('entities', 'playermgr', 'utils'):
            try:
                m = __import__(modname)
                f = getattr(m, 'UTIL_GetPlayers', None)
                if f is not None:
                    ps = list(f())
                    for p in ps:
                        try:
                            if p.IsLocalPlayer():
                                CP['p'] = p
                                return p
                        except Exception:
                            pass
                    if ps:
                        CP['p'] = ps[0]
                        return ps[0]
            except Exception:
                pass
        return None

    def apply_camera():
        """Lock the camera to the followed player's recorded keyframes. Runs every frame."""
        try:
            st = S.get('state') or {}
            if not st.get('loaded') or not st.get('pov') or st.get('pov') <= 0:
                return
            cam = st.get('cam') or []
            if not cam:
                return
            now = time.time()
            stamp = float(st.get('stamp') or 0.0)
            if now - stamp > 5.0:
                return
            t = float(st.get('t') or 0.0)
            if st.get('playing'):
                t += (now - stamp) * float(st.get('speed') or 1.0)
            try:
                t = max(float(st.get('start') or 0.0), min(float(st.get('total') or t), t))
            except Exception:
                pass
            if t <= float(cam[0][0]):
                a = b = cam[0]
            elif t >= float(cam[-1][0]):
                a = b = cam[-1]
            else:
                a = b = cam[0]
                for i in range(len(cam) - 1):
                    if float(cam[i][0]) <= t <= float(cam[i + 1][0]):
                        a, b = cam[i], cam[i + 1]
                        break
            span = max(0.01, float(b[0]) - float(a[0]))
            f = max(0.0, min(1.0, (t - float(a[0])) / span))
            x = float(a[1]) + (float(b[1]) - float(a[1])) * f
            y = float(a[2]) + (float(b[2]) - float(a[2])) * f
            z = float(a[3]) + (float(b[3]) - float(a[3])) * f
            pitch = float(a[4]) + (float(b[4]) - float(a[4])) * f
            d = ((float(b[5]) - float(a[5]) + 180.0) % 360.0) - 180.0
            yaw = float(a[5]) + d * f
            p = local_player()
            if p is not None:
                try:
                    p.GetOwnerNumber()
                except Exception:
                    CP['p'] = None
                    p = local_player()
            if p is None:
                return
            moved = False
            try:
                p.SetDirectMove(Vector(x, y, z))
                moved = True
            except Exception:
                try:
                    p.SnapCameraTo(Vector(x, y, z))
                    moved = True
                except Exception:
                    pass
            try:
                va = QAngle(pitch, yaw, 0.0)
                engine.SetViewAngles(va)
            except Exception:
                CP['errs'] += 1
                if CP['errs'] < 4:
                    w('set view angles failed', traceback.format_exc().splitlines()[-1])
            if CP['diag'] < 3:
                CP['diag'] += 1
                w('camera follow', (round(x, 1), round(y, 1), round(z, 1)), 'angles',
                  (round(pitch, 1), round(yaw, 1)), 'moved', moved)
        except Exception:
            CP['errs'] += 1
            if CP['errs'] < 6:
                w('camera follow failed', traceback.format_exc().splitlines()[-1])

    FE = {'pov': None, 'fired': set(), 'lastt': None, 'errs': 0}
    def fire_order_effects():
        """Play the game's own click particle when replay time reaches a move order."""
        try:
            st = S.get('state') or {}
            if not st.get('loaded') or not st.get('pov'):
                return
            now = time.time()
            stamp = float(st.get('stamp') or 0.0)
            if now - stamp > 5.0:
                return
            t = float(st.get('t') or 0.0)
            if st.get('playing'):
                t += (now - stamp) * float(st.get('speed') or 1.0)
            pov = int(st.get('pov') or 0)
            if FE['pov'] != pov:
                FE['pov'] = pov
                FE['fired'] = set()
                FE['lastt'] = None
            if FE['lastt'] is not None and t < FE['lastt'] - 1.0:
                FE['fired'] = set()
            FE['lastt'] = t
            for e in (st.get('povev') or []):
                try:
                    et = float(e[0])
                    x, y = float(e[1]), float(e[2])
                    z = float(e[3]) if len(e) > 3 and e[3] is not None else 0.0
                except Exception:
                    continue
                if et > t + 0.10 or t - et > 1.0:
                    continue
                key = (pov, round(et, 2), round(x, 1), round(y, 1))
                if key in FE['fired']:
                    continue
                FE['fired'].add(key)
                try:
                    from particles import DispatchParticleEffect
                    DispatchParticleEffect('clicked_default', Vector(x, y, z), QAngle(0.0, 0.0, 0.0))
                except Exception:
                    FE['errs'] += 1
                    if FE['errs'] < 4:
                        w('order particle failed', traceback.format_exc().splitlines()[-1])
        except Exception:
            FE['errs'] += 1
            if FE['errs'] < 4:
                w('order effects failed', traceback.format_exc().splitlines()[-1])

    MS = {'pov': None, 'ents': None, 'gen': None, 'errs': 0, 'diag': 0}
    MM = {'pov': None, 'errs': 0}
    def mirror_menu(st):
        """Recreate the build/ability submenu the followed local client had open."""
        p = local_player()
        if p is None:
            return
        pov = int((st or {}).get('pov') or 0)
        ok = bool((st or {}).get('povmenuok')) and pov > 0
        if not ok:
            if MM['pov'] is not None:
                try:
                    p.hudabilitiesmap = []
                    from core.abilities import SendAbilityMenuChanged
                    SendAbilityMenuChanged()
                except Exception:
                    pass
                MM['pov'] = None
            return
        menus = (st.get('povmenu') or [])
        try:
            cur = []
            for d in list(getattr(p, 'hudabilitiesmap', []) or []):
                try:
                    cur.append([str(k) for k in d.keys()])
                except Exception:
                    pass
            if cur == menus and MM['pov'] == pov:
                return
            from core.abilities import GetAbilityInfo, SendAbilityMenuChanged
            newmaps = []
            for names in menus:
                d = {}
                for nm in names:
                    try:
                        info = GetAbilityInfo(nm)
                    except Exception:
                        info = None
                    if info is not None:
                        d[nm] = info
                newmaps.append(d)
            p.hudabilitiesmap = newmaps
            SendAbilityMenuChanged()
            MM['pov'] = pov
        except Exception:
            MM['errs'] += 1
            if MM['errs'] < 5:
                w('mirror menu failed', traceback.format_exc().splitlines()[-1])
    def mirror_selection(st):
        """Select the replayed units the followed player has selected, using the game's own
        selection. This draws the native selection circles and makes the native unit panel,
        abilities and build menu show up."""
        p = local_player()
        if p is None:
            return
        if not st or not st.get('loaded') or not st.get('pov'):
            if MS['pov'] is not None:
                try:
                    p.ClearSelection(False)
                    engine.ServerCommand('player_clearselection' + chr(10))
                except Exception:
                    pass
                MS['pov'] = None
                MS['ents'] = None
                MS['gen'] = None
            return
        o = st.get('pov')
        fog = int(st.get('fog') or 0)
        if fog > 0 and fog != o:
            return      # console-only mismatch: units of the POV player are not local owner
        gen = st.get('viewgen')
        if MS['pov'] != o or MS['gen'] != gen:
            MS['pov'] = o
            MS['gen'] = gen
            MS['ents'] = None
            try:
                p.hudabilitiesmap = []      # close any stale build/ability submenu
            except Exception:
                pass
        pos = st.get('povsel') or []
        ids = st.get('povseli') or []
        if not pos and not ids:
            if MS['ents'] != ():
                try:
                    p.ClearSelection(False)
                    engine.ServerCommand('player_clearselection' + chr(10))
                except Exception:
                    pass
                MS['ents'] = ()
            return
        try:
            from core.units import unitlist
            owner = p.GetOwnerNumber()
            units = list(unitlist.get(owner, []))
        except Exception:
            return
        chosen = []
        used = set()
        # Positions are recorded at 5 Hz and are the reliable identity: the original
        # entity indices from the match do not exist in the replayed map.
        if pos:
            for xy in pos:
                best = None
                bd = 140.0 ** 2
                for u in units:
                    try:
                        idx = u.entindex()
                        if idx in used:
                            continue
                        q = u.GetAbsOrigin()
                        d = (q.x - xy[0]) ** 2 + (q.y - xy[1]) ** 2
                        if d < bd:
                            bd, best = d, u
                    except Exception:
                        pass
                if best is not None:
                    used.add(best.entindex())
                    chosen.append(best)
        elif ids:
            # old traces / fallback when no positions were recorded
            byid = {}
            for u in units:
                try:
                    byid[u.entindex()] = u
                except Exception:
                    pass
            for idx in ids:
                u = byid.get(idx)
                if u is not None:
                    chosen.append(u)
                    used.add(idx)
        if not chosen:
            return      # units not replicated yet; don't drop the previous selection
        ents = tuple(sorted(used))
        if ents == MS['ents']:
            return
        MS['ents'] = ents
        try:
            p.ClearSelection(False)
            engine.ServerCommand('player_clearselection' + chr(10))
            p.MakeSelection(chosen)
            if MS['diag'] < 3:
                MS['diag'] += 1
                w('mirrored POV selection', len(chosen), 'units')
        except Exception:
            MS['errs'] += 1
            if MS['errs'] < 5:
                w('mirror selection failed', traceback.format_exc().splitlines()[-1])

    def make_button(parent, name, text, command, x, y, wd, ht):
        b = None
        try:
            b = Button(parent, name, text, parent, command)
        except Exception:
            try:
                b = Button(parent, name, text)
                b.SetCommand(command)
                b.AddActionSignalTarget(parent.GetVPanel())
            except Exception:
                w('button failed', name, traceback.format_exc().splitlines()[-1])
                return None
        try:
            b.SetPos(x, y)
            b.SetSize(wd, ht)
        except Exception:
            pass
        return b

    class ReplayPanel(Frame):
        def __init__(self):
            Frame.__init__(self, None, 'LWReplayPanel')
            self.SetTitle('Replay', True)
            self.SetSizeable(False)
            self.SetMoveable(True)
            self.SetScheme(scheme().LoadSchemeFromFile('resource/SourceScheme.res', 'SourceScheme'))
            self.status = Label(self, 'status', 'No replay loaded')
            self.status.SetPos(14, 34)
            self.status.SetSize(412, 22)
            self.btns = {}
            self.viewbtns = []
            self.viewkey = None
            y = 82
            self.btns['play'] = make_button(self, 'b_play', 'Play / Pause', 'rp_toggle', 14, y, 120, 26)
            self.btns['start'] = make_button(self, 'b_start', 'Restart', 'rp_start', 140, y, 80, 26)
            self.btns['clear'] = make_button(self, 'b_clear', 'Clear units', 'rp_clear', 226, y, 90, 26)
            y += 34
            lbl = Label(self, 'l_speed', 'Speed')
            lbl.SetPos(14, y + 4)
            lbl.SetSize(44, 18)
            x = 60
            for sp in ('0.5', '1', '2', '4', '8', '16'):
                make_button(self, 'b_sp' + sp, sp + 'x', 'rp_speed ' + sp, x, y, 56, 26)
                x += 60
            y += 34
            lbl2 = Label(self, 'l_seek', 'Seek')
            lbl2.SetPos(14, y + 4)
            lbl2.SetSize(44, 18)
            x = 60
            for d in (-60, -10, 10, 60):
                make_button(self, 'b_sk%d' % d, '%+ds' % d, 'rp_seek %d' % d, x, y, 66, 26)
                x += 72
            y += 34
            self.fogy = y + 22
            self.fogx = 14
            self.lbl_pov = Label(self, 'l_pov', 'Player POV')
            self.lbl_pov.SetPos(14, y)
            self.lbl_pov.SetSize(120, 18)
            self.lbl_fog = Label(self, 'l_fog', 'Fog')
            self.lbl_fog.SetPos(14, self.fogy)
            self.lbl_fog.SetSize(120, 18)
            self.radary = y + 160
            self.basey = y + 140
            self.SetSize(440, y + 150)
            self.SetPos(ScreenWidth() // 2 - 220, 40)
            self.SetVisible(True)

        def set_radar(self, on):
            S['radar'] = on
            try:
                self.SetSize(440, self.basey + (214 if on else 0) + 12)
            except Exception:
                pass

        def build_view_buttons(self, st):
            # Player POV is its own area. Fog is kept separate so the camera can follow a
            # player while you still choose All players / No fog / that player's vision.
            pl = st.get('players') or []
            if not pl:
                pl = [(str(v[0]), v[1]) for v in (st.get('views') or [])]
            pov_entries = [('Free camera', 0)]
            for v in pl:
                try:
                    pov_entries.append((str(v[0]), int(v[1])))
                except Exception:
                    pass
            fog_entries = [('POV fog', 'pov'), ('All players', '0'), ('No fog', '-1')]
            pov = int(st.get('pov') or 0)
            fog = int(st.get('fog') or 0)
            key = (tuple(pov_entries), tuple(fog_entries), pov, fog)
            if self.viewkey == key:
                return
            self.viewkey = key
            for b in self.viewbtns:
                try:
                    b.SetVisible(False)
                    b.DeletePanel()
                except Exception:
                    pass
            self.viewbtns = []
            per_row, bw = 3, 132
            def addrow(label, entries, command, active, y):
                for i, (name, o) in enumerate(entries):
                    x = self.fogx + (i % per_row) * (bw + 6)
                    yy = y + (i // per_row) * 32
                    text = name
                    if len(text) > 17:
                        text = text[:16] + '.'
                    if active(o):
                        text = '* ' + text
                    b = make_button(self, 'b_%s%s_%d' % (command, o, i), text, '%s %s' % (command, o), x, yy, bw, 26)
                    if b is not None:
                        self.viewbtns.append(b)
                return y + ((len(entries) + per_row - 1) // per_row) * 32
            y = self.fogy + 22
            if self.lbl_pov:
                self.lbl_pov.SetPos(14, self.fogy)
            y = addrow('pov', pov_entries, 'rp_pov', lambda o: o == pov, y)
            if self.lbl_fog:
                self.lbl_fog.SetPos(14, y)
            y += 22
            y = addrow('fog', fog_entries, 'rp_fog',
                       lambda o: (o == 'pov' and pov > 0 and fog == pov) or
                                 (o == '0' and fog == 0) or (o == '-1' and fog == -1), y)
            self.basey = y
            self.radary = y + 10
            try:
                self.SetSize(440, self.basey + (214 if S['radar'] else 0) + 12)
            except Exception:
                pass

        def OnCommand(self, command):
            try:
                st = S['state'] or {}
                parts = str(command).split()
                if not parts:
                    return Frame.OnCommand(self, command)
                c = parts[0]
                if c == 'rp_toggle':
                    send('lw_replay_pause' if st.get('playing') else 'lw_replay_play')
                elif c == 'rp_start':
                    send('lw_replay_seek ' + str(st.get('start', 0)))
                    send('lw_replay_play')
                elif c == 'rp_real':
                    S['real'] = not S.get('real', False)
                    send('lw_replay_real %d' % (1 if S['real'] else 0))
                elif c == 'rp_radar':
                    self.set_radar(not S['radar'])
                elif c == 'rp_clear':
                    send('lw_replay_clear')
                elif c == 'rp_speed':
                    send('lw_replay_speed ' + parts[1])
                elif c == 'rp_seek':
                    send('lw_replay_seek %d' % int(float(st.get('t', 0)) + float(parts[1])))
                elif c == 'rp_fog':
                    o = parts[1]
                    if o == 'pov':
                        o = str(int(st.get('pov') or 0))
                    send('lw_replay_fog ' + o)
                elif c == 'rp_pov':
                    send('lw_replay_pov ' + parts[1])
                else:
                    Frame.OnCommand(self, command)
            except Exception:
                w('OnCommand failed', command, traceback.format_exc().splitlines()[-1])

        def OnClose(self):
            S['closed_by_user'] = True
            try:
                Frame.OnClose(self)
            except Exception:
                pass

        def update(self, st):
            if not st or not st.get('loaded'):
                self.status.SetText('No replay loaded. Use: lw_replay_load <trace name>')
                for b in self.viewbtns:
                    try:
                        b.SetVisible(False)
                    except Exception:
                        pass
                self.viewkey = None
                return
            fogtxt = str(st.get('fogname') or 'all players')
            pov = str(st.get('povname') or '')
            if pov:
                label = 'POV ' + pov
                if fogtxt != pov:
                    label += ' / fog: ' + fogtxt
            else:
                label = 'view: ' + fogtxt
            self.status.SetText('%s   %s / %s   %sx   %s   %s' % (st.get('name'), fmt(st.get('t', 0)), fmt(st.get('total', 0)),
                                st.get('speed'), 'playing' if st.get('playing') else 'paused', label))
            self.build_view_buttons(st)

        def Paint(self):
            Frame.Paint(self)
            try:
                st = S['state'] or {}
                tot = float(st.get('total', 0)) - float(st.get('start', 0))
                if tot > 0:
                    f = max(0.0, min(1.0, (float(st.get('t', 0)) - float(st.get('start', 0))) / tot))
                    wd, ht = self.GetSize()
                    surface().DrawSetColor(60, 60, 60, 200)
                    surface().DrawFilledRect(14, ht - 22, wd - 14, ht - 14)
                    surface().DrawSetColor(90, 190, 90, 255)
                    surface().DrawFilledRect(14, ht - 22, 14 + int((wd - 28) * f), ht - 14)
            except Exception:
                pass
            try:
                if S['radar']:
                    self.paint_radar()
            except Exception:
                S['errs'] += 1
                if S['errs'] < 4:
                    w('radar failed', traceback.format_exc().splitlines()[-1])

        def paint_radar(self):
            st = S['state'] or {}
            bd = st.get('bounds')
            pts = st.get('pts') or []
            if not bd or not st.get('loaded'):
                return
            size = 200
            x0, y0 = 14, self.radary
            surface().DrawSetColor(20, 22, 24, 230)
            surface().DrawFilledRect(x0, y0, x0 + size, y0 + size)
            minx, miny, maxx, maxy = bd
            span = max(maxx - minx, maxy - miny, 1.0) * 1.08
            cx, cy = (minx + maxx) / 2.0, (miny + maxy) / 2.0
            fac = st.get('fac') or {}
            cols = {'combine': (110, 170, 255), 'rebels': (255, 150, 60)}
            for pt in pts:
                px = x0 + size / 2.0 + (pt[0] - cx) / span * size
                py = y0 + size / 2.0 - (pt[1] - cy) / span * size
                c = cols.get(fac.get(str(pt[2])), (200, 200, 200))
                r = 3 if pt[3] == 1 else 1
                surface().DrawSetColor(c[0], c[1], c[2], 255)
                surface().DrawFilledRect(int(px) - r, int(py) - r, int(px) + r + 1, int(py) + r + 1)

    # ---- draw the replay's units and buildings on the game's own minimap
    def draw_on_minimap(mm):
        st = S['state'] or {}
        pts = st.get('pts') or []
        if not st.get('loaded') or not pts:
            return
        from vmath import Vector
        wd, ht = mm.GetWide(), mm.GetTall()
        fac = st.get('fac') or {}
        cols = {'combine': (110, 170, 255), 'rebels': (255, 150, 60)}
        inside = 0
        for pt in pts:
            v = mm.WorldToMap(Vector(float(pt[0]), float(pt[1]), 0.0))
            try:
                q = mm.MapToPanel(v)
                try:
                    px, py = float(q.x), float(q.y)
                except Exception:
                    px, py = float(q[0]), float(q[1])
            except Exception:
                try:
                    px, py = float(v.x), float(v.y)
                except Exception:
                    px, py = float(v[0]), float(v[1])
                px, py = px * wd / 1024.0, py * ht / 1024.0
            if S['mm_logged'] < 3:
                S['mm_logged'] += 1
                w('minimap conv', pt[:2], 'map', (float(v.x), float(v.y)) if hasattr(v, 'x') else v, '->', (px, py), 'panel', (wd, ht))
            if 0 <= px <= wd and 0 <= py <= ht:
                inside += 1
            c = cols.get(fac.get(str(pt[2])), (200, 200, 200))
            r = 3 if pt[3] == 1 else 2
            surface().DrawSetColor(c[0], c[1], c[2], 255)
            surface().DrawFilledRect(int(px) - r, int(py) - r, int(px) + r + 1, int(py) + r + 1)
        if inside and not S['mm_ok']:
            S['mm_ok'] = True
            w('minimap drawing works (%d of %d points inside)' % (inside, len(pts)))
            try:
                if S['panel'] is not None:
                    S['panel'].set_radar(False)
            except Exception:
                pass

    S['patched'] = []

    def patch_minimap():
        try:
            import core.hud.minimap as mmmod
        except Exception:
            if not S.get('imp_logged'):
                S['imp_logged'] = True
                w('minimap module import failed', traceback.format_exc().splitlines()[-1])
            return
        cands = []
        for nm in dir(mmmod):
            o = getattr(mmmod, nm, None)
            if isinstance(o, type):
                cands.append(o)
        try:
            base = getattr(mmmod, 'BaseHudMinimap', None)
            if base is not None:
                cands.extend(base.__subclasses__())
        except Exception:
            pass
        try:
            import wars_game.hud.minimap as wm
            for nm in dir(wm):
                o = getattr(wm, nm, None)
                if isinstance(o, type):
                    cands.append(o)
        except Exception:
            pass
        seen = set()
        for cls in cands:
            try:
                mro = list(cls.__mro__)
            except Exception:
                continue
            for k in mro:
                if k in seen or k is object:
                    continue
                seen.add(k)
                for meth_name in ('DrawEntityObjects',):
                    meth = k.__dict__.get(meth_name)
                    if meth is None or getattr(meth, '_lwpatched', False):
                        continue

                    def make(orig):
                        def patched(self, *a, **kw):
                            r = orig(self, *a, **kw)
                            try:
                                draw_on_minimap(self)
                            except Exception:
                                S['errs'] += 1
                                if S['errs'] < 4:
                                    w('minimap draw failed', traceback.format_exc().splitlines()[-1])
                            return r
                        patched._lwpatched = True
                        return patched
                    try:
                        setattr(k, meth_name, make(meth))
                        S['patched'].append(k.__name__ + '.' + meth_name)
                        w('minimap patched', k.__module__, k.__name__, meth_name)
                    except Exception:
                        w('patch failed', k.__name__, traceback.format_exc().splitlines()[-1])
        if not S['patched'] and not S.get('nopatch_logged'):
            S['nopatch_logged'] = True
            try:
                info = []
                for cls in cands[:12]:
                    info.append((cls.__name__, [k.__name__ for k in cls.__mro__][:5], [n for n in dir(cls) if 'Draw' in n or n in ('Paint',)][:12]))
                w('no DrawEntityObjects found; classes:', info)
            except Exception:
                pass


    def show(force=False):
        if S['panel'] is None:
            S['panel'] = ReplayPanel()
            w('panel created')
        else:
            S['panel'].SetVisible(True)
        S['closed_by_user'] = False
        try:
            S['panel'].MoveToFront()
        except Exception:
            pass

    @concommand('lw_replay_panel', 'show or hide the replay control panel', 0, useweakref=False)
    def c_panel(args):
        try:
            p = S['panel']
            if p is not None and p.IsVisible():
                p.SetVisible(False)
                S['closed_by_user'] = True
            else:
                show(True)
        except Exception:
            w('toggle failed', traceback.format_exc().splitlines()[-1])
    S['k'] = c_panel

    def perframe():
        try:
            # camera follow and order click effects must run every frame
            apply_camera()
            fire_order_effects()
            now = time.time()
            if now - S['last'] < 0.25:
                return
            S['last'] = now
            st = read_state()
            fresh = bool(st and st.get('loaded') and now - float(st.get('stamp', 0)) < 3.0)
            if not fresh:
                # the server stopped writing (replay stopped or game paused): drop the lock
                if S['state'].get('loaded'):
                    S['state'] = {}
                S['seen'] = None
                if st is not None:
                    st = {}
            S['state'] = st or {}
            if fresh:
                if S['seen'] is None and not S['closed_by_user']:
                    show()
                S['seen'] = st.get('stamp')
            p = S['panel']
            if p is not None and p.IsVisible():
                p.update(st or {})
            mirror_selection(st or {})
            mirror_menu(st or {})
        except Exception:
            S['errs'] += 1
            if S['errs'] < 6:
                w('perframe error', traceback.format_exc())

    RegisterPerFrameMethod(perframe)
    w('lw_replay_panel registered')

try:
    _lwpn_main()
except Exception:
    try:
        import traceback as _tb
        open('lw_replay.log', 'a').write('panel failed ' + _tb.format_exc())
    except Exception:
        pass
