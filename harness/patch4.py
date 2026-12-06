import io
import os

p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "reel.py")
s = io.open(p, encoding="utf-8").read()


def rep(a, new):
    global s
    assert s.count(a) == 1, (s.count(a), a[:70])
    s = s.replace(a, new)


# ---- the cards sit in the middle of the screen
rep('''        dict(ph="side", box=(44, 170, 1036, 1000), t=T_D + 0.04,''', '''        dict(ph="side", box=(44, 220, 1036, 1050), t=T_D + 0.04,''')
rep('''        dict(ph="top", box=(44, 1030, 526, 1640), t=T_D + 0.30,''', '''        dict(ph="top", box=(44, 1080, 526, 1690), t=T_D + 0.30,''')
rep('''        dict(ph="scene", box=(554, 1030, 1036, 1640), t=T_D + 0.60,''', '''        dict(ph="scene", box=(554, 1080, 1036, 1690), t=T_D + 0.60,''')

# ---- one word of welcome over the three views: hungry? -> the dish -> help yourself -> the name
rep('''        self.t_name = Sprite([("مطعم الواحة", CREAM)], "Ruqaa", 205)''',
    '''        self.t_please = Sprite([("تفضّل", INK)], "Lalezar", 250)
        self.t_name = Sprite([("مطعم الواحة", CREAM)], "Ruqaa", 205)''')
rep('''            self.photo(c, self.top, self.cam_e(self.top, t))
            self.tray(c, self.cam_e(self.top, t), self.spin_e(t))
''', '''            self.photo(c, self.top, self.cam_e(self.top, t))
            self.tray(c, self.cam_e(self.top, t), self.spin_e(t))
        k = e_back(prog(t, T_E + 0.03, T_E + 0.33), 2.2)
        go = e_in2(prog(t, T_E3 + 0.2, T_E3 + 0.45))
        if k > 0 and go < 1:
            self.t_please.draw(c, W / 2, 338 - 120 * go, scale=lerp(0.6, 1.0, k), alpha=prog(t, T_E + 0.03, T_E + 0.1) * (1 - go))
''')
io.open(p, "w", encoding="utf-8", newline="\n").write(s)
print("patched 4")
