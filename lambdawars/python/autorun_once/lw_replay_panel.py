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
        from utils import ScreenWidth, ScreenHeight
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

    def read_state():
        try:
            with open(os.path.join(cwd, 'lw_replay_state_%d.json' % os.getpid())) as f:
                S['good'] = json.load(f)
        except Exception:
            pass        # file is being replaced: keep showing the last good state
        return S.get('good')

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
            self.fogbtns = []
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
            self.fogy = y
            self.fogx = 14
            self.fogowners = None
            self.radary = y + 36
            self.basey = y + 72
            self.SetSize(440, self.fogy + 44)
            self.SetPos(ScreenWidth() // 2 - 220, 40)
            self.SetVisible(True)

        def set_radar(self, on):
            S['radar'] = on
            try:
                self.SetSize(440, self.basey + (214 if on else 0))
            except Exception:
                pass

        def build_fog_buttons(self, st):
            views = [(str(v[0]), v[1]) for v in (st.get('views') or [])]
            if self.fogowners == views:
                return
            self.fogowners = views
            for b in self.fogbtns:
                try:
                    b.SetVisible(False)
                    b.DeletePanel()
                except Exception:
                    pass
            self.fogbtns = []
            entries = [('All players', 0)] + views
            per_row, bw = 3, 132
            for i, (name, o) in enumerate(entries):
                x = self.fogx + (i % per_row) * (bw + 6)
                yy = self.fogy + (i // per_row) * 32
                b = make_button(self, 'b_fogo%s_%d' % (o, i), name, 'rp_fog %s' % o, x, yy, bw, 26)
                if b is not None:
                    self.fogbtns.append(b)
            rows = (len(entries) + per_row - 1) // per_row
            try:
                self.SetSize(440, self.fogy + rows * 32 + 12)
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
                    send('lw_replay_fog ' + parts[1])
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
                return
            fogtxt = str(st.get('fogname') or 'all players')
            self.status.SetText('%s   %s / %s   %sx   %s   view: %s' % (st.get('name'), fmt(st.get('t', 0)), fmt(st.get('total', 0)),
                                st.get('speed'), 'playing' if st.get('playing') else 'paused', fogtxt))
            self.build_fog_buttons(st)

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


    class SelPanel(object):
        """Orange info box at the bottom, like the game's unit panel (drawn with plain vgui labels)."""
        def __init__(self):
            from vgui.controls import Panel
            self.Panel = Panel
            self.panel = None
            self.labels = {}

        def ensure(self):
            if self.panel is not None:
                return
            from vgui import GetClientMode
            Panel = self.Panel

            class _P(Panel):
                def Paint(pself):
                    wd, ht = pself.GetSize()
                    surface().DrawSetColor(205, 135, 25, 255)
                    surface().DrawFilledRect(0, 0, wd, ht)
                    surface().DrawSetColor(70, 40, 10, 255)
                    surface().DrawFilledRect(0, 0, wd, 4)
                    surface().DrawFilledRect(0, 0, 4, ht)
                    surface().DrawFilledRect(wd - 4, 0, wd, ht)
                    st = (S['state'] or {}).get('sel')
                    if st and st.get('hpmax'):
                        f = max(0.0, min(1.0, float(st.get('hp', 0)) / float(st['hpmax'])))
                        surface().DrawSetColor(40, 40, 40, 255)
                        surface().DrawFilledRect(14, ht - 30, wd - 14, ht - 14)
                        surface().DrawSetColor(int(220 * (1 - f)) + 30, int(200 * f) + 30, 30, 255)
                        surface().DrawFilledRect(14, ht - 30, 14 + int((wd - 28) * f), ht - 14)
            self.panel = _P(GetClientMode().GetViewport(), 'LWSelPanel')
            self.panel.SetKeyBoardInputEnabled(False)
            self.panel.SetMouseInputEnabled(False)
            sw, sh = ScreenWidth(), ScreenHeight()
            x0, y0 = int(sw * 0.43), int(sh * 0.815)
            self.panel.SetPos(x0, y0)
            self.panel.SetSize(int(sw * 0.395), sh - y0)
            self.panel.SetZPos(200)
            for i, k in enumerate(('name', 'l1', 'l2', 'l3')):
                lb = Label(self.panel, 'sel_' + k, '')
                try:
                    lb.SetPaintBackgroundEnabled(False)
                    from srcbase import Color
                    lb.SetFgColor(Color(255, 255, 255, 255))
                    lb.SetBgColor(Color(0, 0, 0, 0))
                except Exception:
                    w('label style failed', traceback.format_exc().splitlines()[-1])
                lb.SetPos(18, 10 + i * 24)
                lb.SetSize(int(sw * 0.37), 22)
                self.labels[k] = lb

        def update(self, st):
            sel = (st or {}).get('sel')
            if not sel:
                if self.panel is not None:
                    self.panel.SetVisible(False)
                return
            self.ensure()
            self.panel.SetVisible(True)
            lbl = self.labels
            lbl['name'].SetText(str(sel.get('name', '')))
            if sel.get('kind') == 1:
                lbl['l1'].SetText('%s building' % str(sel.get('faction', '')).capitalize())
                lbl['l2'].SetText('built: %d%%' % sel.get('prog', 100))
            else:
                lbl['l1'].SetText('%s unit, speed: %d' % (str(sel.get('faction', '')).capitalize(), sel.get('speed', 0)))
                lbl['l2'].SetText('dmg: %d, range: %d' % (sel.get('dmg', 0), sel.get('range', 0)) if sel.get('dmg') else 'no attack')
            lbl['l3'].SetText('%d / %d' % (sel.get('hp', 0), sel.get('hpmax', 0)))

    S['selpanel'] = None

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
            now = time.time()
            if now - S['last'] < 0.25:
                return
            S['last'] = now
            st = read_state()
            S['state'] = st or {}
            if st and st.get('loaded') and now - float(st.get('stamp', 0)) < 3.0:
                if S['seen'] is None and not S['closed_by_user']:
                    show()
                S['seen'] = st.get('stamp')
            p = S['panel']
            if p is not None and p.IsVisible():
                p.update(st)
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
