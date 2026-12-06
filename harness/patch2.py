import io, os
p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "reel.py")
s = io.open(p, encoding="utf-8").read()
def rep(a, new):
    global s
    assert s.count(a) == 1, (s.count(a), a[:70])
    s = s.replace(a, new)
# the words leave before the dive, so they are never smeared into steps
rep("            self.t_head.draw(c, W / 2, 362 + 240 * (1 - k), alpha=prog(t, T_HEAD, T_HEAD + 0.08))",
    "            vis = 1 - prog(t, T_B - 0.17, T_B - 0.08)\n"
    "            self.t_head.draw(c, W / 2, 362 + 240 * (1 - k), alpha=prog(t, T_HEAD, T_HEAD + 0.08) * vis)")
rep("                                StrokeCap=skia.Paint.kRound_Cap)\n                c.drawLine(W / 2 - 430 * ln, 490, W / 2 + 430 * ln, 490, lp)",
    "                                StrokeCap=skia.Paint.kRound_Cap)\n                lp.setAlphaf(vis)\n                c.drawLine(W / 2 - 430 * ln, 490, W / 2 + 430 * ln, 490, lp)")
rep("            self.t_rice.draw(c, 300, 566, scale=k, rot=-6)",
    "            self.t_rice.draw(c, 300, 566, scale=k, rot=-6, alpha=1 - prog(t, T_B - 0.17, T_B - 0.08))")
# the two close looks only move and zoom (no turn): that keeps them on the fast drawing path, so the whip
# between them can be averaged from many more moments
rep("W / 2 + whip, H / 2, lerp(-2.6, -0.8, p))", "W / 2 + whip, H / 2)")
rep("W / 2 + whip, H / 2, lerp(2.2, 0.4, p))", "W / 2 + whip, H / 2)")
rep("(T_C - 0.15, T_C + 0.2, 16), (T_D - 0.03, T_D + 0.22, 12), (T_E - 0.33, T_E + 0.02, 10),",
    "(T_C - 0.15, T_C + 0.2, 40), (T_D - 0.03, T_D + 0.22, 24), (T_E - 0.33, T_E + 0.02, 20),")
io.open(p, "w", encoding="utf-8", newline="\n").write(s)
print("patched 2")
