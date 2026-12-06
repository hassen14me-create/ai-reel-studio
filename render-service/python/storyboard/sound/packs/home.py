# Home cooking: a takht in a warm room. Maqsum on the darbuka with riq, an oud carrying the melody in maqam Hijaz on D,
# a qanun answering in tremolos and broken chords, a ney line over the drop, a round plucked bass and soft strings under.
# 100 bpm, 4/4 (16 ticks a bar: a beat is 4 ticks).

# chords, one a bar from the drop: D, C minor, G minor, D over A (every tone in Hijaz on D)
D = {"bass": ["D2", "A2", "D3"], "pad": ["D3", "A3", "F#4"], "arp": ["D4", "F#4", "A4", "D5"]}
Cm = {"bass": ["C2", "G2", "C3"], "pad": ["C3", "G3", "Eb4"], "arp": ["C4", "Eb4", "G4", "C5"]}
Gm = {"bass": ["G1", "D2", "G2"], "pad": ["G2", "D3", "Bb3"], "arp": ["G3", "Bb3", "D4", "G4"]}
DA = {"bass": ["A1", "D2", "A2"], "pad": ["A2", "D3", "F#3"], "arp": ["A3", "D4", "F#4", "A4"]}

PACK = {
    "name": "home", "bpm": 100, "meter": "4/4", "start": .25,
    "scale": ["A2", "Bb2", "C3", "D3", "Eb3", "F#3", "G3", "A3", "Bb3", "C4", "D4", "Eb4", "F#4", "G4", "A4", "Bb4", "C5", "D5",
              "Eb5", "F#5", "G5", "A5"],
    "instruments": {"oud": ("oud", {}), "qanun": ("qanun", {}), "ney": ("ney", {}), "darbuka": ("darbuka", {}),
                    "riq": ("riq", {}), "bass": ("bass", {"tone": "pluck"}), "pad": ("pad", {"mode": "strings", "cutoff": 1400, "attack": .7}),
                    "fx": ("fx", {})},
    "chords": [D, Cm, Gm, DA], "tonic": D,
    "drums": {
        "darbuka": {"intro": "D.......D.....k.", "main": "D.T...T.D...T...", "drop": "D.TkK.T.D.kKT.kK",
                    "build": "D.T.T.T.TkTkTkTk", "end": "D.T...T.D...T.k.", "fill": "TkTkTkTT"},
        "riq": {"main": "..R...R...R...R.", "drop": "S.R.R.R.D.R.RSR.", "build": "R.R.R.R.RRRRSSSS", "end": "..R...R...R...R."},
    },
    "ghosts": {"darbuka": {"stroke": "K", "prob": .16, "vel": .22}},
    "bass": {"bass": {
        "main": [(0, 0, 6, .9), (6, 1, 2, .55), (8, 0, 4, .8), (12, 1, 4, .6)],
        "drop": [(0, 0, 4, 1.0), (4, 2, 2, .55), (6, 1, 2, .7), (8, 0, 4, .9), (12, 1, 2, .7), (14, 2, 2, .6)],
        "end": [(0, 0, 8, .85), (8, 1, 8, .7)],
    }},
    "arps": {"qanun": {
        "drop": [(2, 0, 2, .55), (3, 1, 1, .45), (6, 2, 2, .55), (10, 1, 2, .5), (11, 2, 1, .45), (14, 3, 2, .6)],
        "main": [(6, 2, 2, .45), (14, 3, 2, .5)],
    }},
    "lines": {
        "oud": {
            "main": [
                {"bars": 2, "notes": [(0, "A4", 4), (4, "Bb4", 2, "gr"), (6, "A4", 2), (8, "G4", 4), (12, "F#4", 4),
                                      (16, "G4", 2), (18, "F#4", 2), (20, "Eb4", 2), (22, "D4", 6)]},
                {"bars": 2, "notes": [(0, "D4", 2), (2, "Eb4", 2), (4, "F#4", 4), (8, "G4", 2), (10, "A4", 2, "gr"), (12, "Bb4", 4),
                                      (16, "A4", 6, "trem"), (22, "G4", 2), (24, "F#4", 4)]},
            ],
            "drop": [
                {"bars": 2, "notes": [(0, "D5", 3), (3, "C5", 1), (4, "Bb4", 2), (6, "A4", 2), (8, "Bb4", 2), (10, "C5", 2), (12, "D5", 4, "trem"),
                                      (16, "Eb5", 2, "gr"), (18, "D5", 2), (20, "C5", 2), (22, "Bb4", 2), (24, "A4", 6, "trem")]},
                {"bars": 2, "notes": [(0, "G4", 2), (2, "A4", 2), (4, "Bb4", 4), (8, "A4", 2), (10, "G4", 2), (12, "F#4", 4),
                                      (16, "G4", 4), (20, "F#4", 2), (22, "Eb4", 2), (24, "D4", 6)]},
                {"bars": 2, "notes": [(0, "A4", 4), (4, "Bb4", 2, "gr"), (6, "A4", 2), (8, "G4", 4), (12, "F#4", 4),
                                      (16, "G4", 2), (18, "F#4", 2), (20, "Eb4", 2), (22, "D4", 6)]},
                {"bars": 2, "notes": [(0, "F#4", 2), (2, "G4", 2), (4, "A4", 2), (6, "C5", 2), (8, "Bb4", 4, "trem"), (12, "A4", 4),
                                      (16, "G4", 2), (18, "A4", 2), (20, "G4", 2), (22, "F#4", 2), (24, "Eb4", 2, "gr"), (26, "D4", 4)]},
            ],
        },
        "ney": {
            "intro": [{"bars": 2, "vel": .7, "notes": [(0, "A4", 10, "sl"), (10, "G4", 2), (12, "F#4", 4), (16, "G4", 12, "vib")]}],
            "build": [{"bars": 2, "vel": .8, "notes": [(0, "A4", 32, "tr")]}],
            "drop": [
                {"bars": 2, "vel": .7, "notes": [(18, "D5", 4, "sl"), (22, "C5", 4), (26, "Bb4", 6, "vib")]},
                {"bars": 2, "vel": .7, "notes": [(18, "A4", 8, "vib"), (26, "G4", 6)]},
            ],
        },
    },
    "cadence": {"oud": [(-12, "A4", 2), (-10, "G4", 2), (-8, "F#4", 2), (-6, "Eb4", 2, "gr"), (-4, "Eb4", 4), (0, "D4", 12, "trem")]},
    "sections": {
        "intro": {"drums": {"darbuka": ("intro", .7)}, "pad": .55},
        "main": {"drums": {"darbuka": "main", "riq": ("main", .7)}, "bass": "main", "arps": {"qanun": "main"}, "pad": .6},
        "build": {"drums": {"darbuka": "build", "riq": "build"}, "pad": .65},
        "drop": {"drums": {"darbuka": "drop", "riq": "drop"}, "bass": "drop", "arps": {"qanun": "drop"}, "pad": .7},
        "ending": {"drums": {"darbuka": ("end", .8), "riq": ("end", .6)}, "bass": "end", "pad": .6},
    },
    "ending": {"hit": [("darbuka", "D", 1.0), ("riq", "S", .8)], "fx": [("crash", .35)], "pad": .7},
    "fx": {"riser": .45, "impact": .55},
    "fill_every": 4,
    "humanize": {"ms": 9, "vel": .08},
    "mix": {
        "oud": {"gain": -4.5, "pan": -.2, "reverb": .25},
        "qanun": {"gain": -2, "pan": .35, "reverb": .3},
        "ney": {"gain": -8.5, "pan": .15, "reverb": .45, "delay": .12},
        "darbuka": {"gain": 0.5, "reverb": .14},
        "riq": {"gain": -4, "pan": .4, "reverb": .2},
        "bass": {"gain": 0.5},
        "pad": {"gain": -7.5, "reverb": .5, "width": 1.3},
        "fx": {"gain": -5, "reverb": .5},
    },
    "space": {"reverb": {"rt60": 1.1, "predelay": .02, "damp": .65}, "reverb_return": -6,
              "delay": {"beats": .75, "feedback": .25, "repeats": 3, "tone": 3000, "return": -16}},
    "master": {"eq": {"low_cut": 35, "low_shelf": (220, 1.5), "high_shelf": (5000, -3.5)}, "drive": 1.1, "build_sweep": 900},
}
