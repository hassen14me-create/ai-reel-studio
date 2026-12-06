# Grill and masgouf: a wedding band, dry and loud. A choubi-style dance groove (tabl boom and stick, darbuka chatter,
# a few people clapping), a sub-bass pumping under the tabl, the Arabic keyboard ("org") leading in maqam Bayati on D
# with an echo, a zurna answering and doubling in the drop. 120 bpm, 4/4 (16 ticks a bar: a beat is 4 ticks).
# The low end is kept where a phone's speaker plays it: the tabl's boom at 74 Hz with its body above, the bass with overtones.

# chords, one a bar from the drop: D minor, C (no third: the scale's E is a quarter flat), B flat, C
Dm = {"bass": ["D2", "A2", "D3"], "pad": ["D3", "A3", "F4"], "arp": ["D4", "F4", "A4", "D5"]}
C5 = {"bass": ["C2", "G2", "C3"], "pad": ["C3", "G3", "C4"], "arp": ["C4", "G4", "C5", "G5"]}
Bb = {"bass": ["Bb1", "F2", "Bb2"], "pad": ["Bb2", "F3", "D4"], "arp": ["Bb3", "D4", "F4", "Bb4"]}

PACK = {
    "name": "grill", "bpm": 120, "meter": "4/4", "start": 0.0,
    "scale": ["A2", "Bb2", "C3", "D3", "Eq3", "F3", "G3", "A3", "Bb3", "C4", "D4", "Eq4", "F4", "G4", "A4", "Bb4", "C5", "D5",
              "Eq5", "F5", "G5"],
    "instruments": {"keyboard": ("keyboard", {"cutoff": 4800, "reso": (2100, 6, 1.4)}), "zurna": ("zurna", {}), "tabl": ("tabl", {"boom_hz": 74}), "darbuka": ("darbuka", {"doum_hz": 105}),
                    "claps": ("claps", {"people": 6}), "bass": ("bass", {"tone": "sub", "drive": 2.2, "overtones": (.7, .45, .2)}),
                    "pad": ("pad", {"mode": "organ", "cutoff": 2200, "attack": .02, "release": .15}), "fx": ("fx", {})},
    "chords": [Dm, C5, Bb, C5], "tonic": Dm,
    "drums": {
        "tabl": {"intro": "B.......B.......", "main": "B...B.T.B...B.T.", "drop": "B..TB.T.B..TB.TT",
                 "build": "B...B...B.B.BBBB", "end": "B...B.T.B...B.T.", "fill": "BTFTBBTT"},
        "darbuka": {"main": "..T...T...T...T.", "drop": "..TkT.TkD.TkT.Tk", "build": "TkTkTkTkTkTkTkTk", "end": "..T...T...T...T.",
                    "fill": "TkTkTkTk"},
        "claps": {"main": "....C.......C...", "drop": "....C..c....C.C.", "end": "....C.......C..."},
    },
    "ghosts": {"darbuka": {"stroke": "K", "prob": .3, "vel": .25}},
    "bass": {"bass": {
        "main": [(0, 0, 6, .9), (8, 0, 6, .85)],
        "drop": [(0, 0, 3, 1.0), (3, 0, 1, .6), (6, 0, 2, .8), (8, 0, 3, .95), (11, 1, 1, .6), (14, 2, 2, .8)],
        "end": [(0, 0, 6, .9), (8, 0, 6, .85)],
    }},
    "lines": {
        "keyboard": {
            "main": [
                {"bars": 2, "notes": [(0, "A4", 2), (2, "Bb4", 2), (4, "A4", 2), (6, "G4", 2), (8, "F4", 2), (10, "G4", 2), (12, "A4", 4, "vib"),
                                      (16, "G4", 2), (18, "F4", 2), (20, "Eq4", 2), (22, "D4", 2), (24, "Eq4", 2, "gr"), (26, "F4", 2), (28, "D4", 3)]},
                {"bars": 2, "notes": [(0, "D5", 4, "sl"), (4, "C5", 2), (6, "Bb4", 2), (8, "A4", 2), (10, "Bb4", 1), (11, "A4", 1), (12, "G4", 4, "tr"),
                                      (16, "A4", 2), (18, "G4", 2), (20, "F4", 2), (22, "Eq4", 2), (24, "D4", 5)]},
            ],
            "build": [{"bars": 2, "notes": [(0, "A4", 32, "tr")]}],
            "drop": [
                {"bars": 2, "notes": [(0, "D5", 2), (2, "D5", 2), (4, "Eq5", 2, "gr"), (6, "D5", 2), (8, "C5", 2), (10, "Bb4", 2), (12, "C5", 4, "vib"),
                                      (16, "Bb4", 2), (18, "A4", 2), (20, "G4", 2), (22, "A4", 2), (24, "Bb4", 2), (26, "A4", 2), (28, "G4", 2), (30, "F4", 2)]},
                {"bars": 2, "notes": [(0, "A4", 4, "sl"), (4, "A4", 2), (6, "G4", 2), (8, "A4", 2), (10, "Bb4", 2), (12, "A4", 4),
                                      (16, "G4", 2), (18, "F4", 2), (20, "Eq4", 4, "tr"), (24, "D4", 6)]},
                {"bars": 2, "notes": [(0, "F4", 2), (2, "G4", 2), (4, "A4", 2), (6, "C5", 2), (8, "Bb4", 2), (10, "A4", 2), (12, "Bb4", 2), (14, "C5", 2),
                                      (16, "D5", 6, "vib"), (22, "C5", 2), (24, "Bb4", 2), (26, "A4", 4)]},
                {"bars": 2, "notes": [(0, "D5", 4, "sl"), (4, "C5", 2), (6, "Bb4", 2), (8, "A4", 2), (10, "Bb4", 1), (11, "A4", 1), (12, "G4", 4, "tr"),
                                      (16, "A4", 2), (18, "G4", 2), (20, "F4", 2), (22, "Eq4", 2), (24, "D4", 5)]},
            ],
        },
        "zurna": {
            "intro": [{"bars": 2, "vel": .75, "notes": [(0, "D5", 8, "sl"), (8, "C5", 4), (12, "Bb4", 4), (16, "A4", 12, "vib")]}],
            "drop": [
                {"bars": 2, "vel": .7, "notes": [(16, "A4", 4, "sl"), (20, "G4", 2), (22, "F4", 2), (24, "G4", 6, "vib")]},
                {"bars": 2, "vel": .7, "notes": [(16, "D5", 8, "sl"), (24, "C5", 3), (27, "Bb4", 4)]},
            ],
        },
    },
    "cadence": {"keyboard": [(-8, "G4", 2), (-6, "F4", 2), (-4, "Eq4", 2, "gr"), (-2, "Eq4", 2), (0, "D4", 8, "vib")]},
    "sections": {
        "intro": {"drums": {"tabl": ("intro", .75)}, "pad": .35},
        "main": {"drums": {"tabl": "main", "darbuka": ("main", .8), "claps": ("main", .8)}, "bass": "main", "pad": .4},
        "build": {"drums": {"tabl": "build", "darbuka": "build"}},
        "drop": {"drums": {"tabl": "drop", "darbuka": "drop", "claps": "drop"}, "bass": "drop", "pad": .45},
        "ending": {"drums": {"tabl": ("end", .9), "darbuka": ("end", .7), "claps": ("end", .8)}, "bass": "end", "pad": .4},
    },
    "ending": {"hit": [("tabl", "B", 1.0), ("tabl", "T", .9), ("claps", "C", .9)], "fx": [("impact", .5)], "pad": .5},
    "fx": {"riser": .6, "impact": .8},
    "pump": {"source": "tabl", "strokes": "B", "targets": ["bass", "pad"], "depth": 5},
    "fill_every": 4,
    "humanize": {"ms": 6, "vel": .06},
    "mix": {
        "keyboard": {"gain": -2.8, "pan": .1, "reverb": .12, "delay": .22},
        "zurna": {"gain": -3.5, "pan": -.25, "reverb": .1},
        "tabl": {"gain": -5.5},
        "darbuka": {"gain": -.5, "pan": -.2},
        "claps": {"gain": 7, "reverb": .15, "width": 1.2},
        "bass": {"gain": -5},
        "pad": {"gain": -8.2, "width": 1.2},
        "fx": {"gain": -6},
    },
    "space": {"reverb": {"rt60": .45, "predelay": .008, "damp": .5}, "reverb_return": -9,
              "delay": {"beats": .5, "feedback": .3, "repeats": 4, "tone": 4000, "return": -13}},
    "master": {"eq": {"low_cut": 40, "peaks": ((450, -3, .8),), "high_shelf": (4500, 4)}, "drive": 2.4, "build_sweep": 700},
}
