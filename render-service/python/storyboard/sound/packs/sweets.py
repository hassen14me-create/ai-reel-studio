# Sweets and cafe: a slow 6/8 in a big hall. Santur arpeggios carrying the harmony, a qanun answering and strumming the
# ends, a ney singing the melody in maqam Nahawand on C, a soft bendir with riq shakes, a round bass and slow strings.
# 72 bpm (a beat is a dotted quarter), 6/8 (12 ticks a bar: an eighth is 2 ticks, a beat 6).

# chords, one a bar from the drop: C minor, A flat, F minor, G (every tone in Nahawand on C)
Cm = {"bass": ["C2", "G2", "C3"], "pad": ["C3", "G3", "Eb4"], "arp": ["C4", "Eb4", "G4", "C5"]}
Ab = {"bass": ["Ab1", "Eb2", "Ab2"], "pad": ["Ab2", "Eb3", "C4"], "arp": ["Ab3", "C4", "Eb4", "Ab4"]}
Fm = {"bass": ["F1", "C2", "F2"], "pad": ["F2", "C3", "Ab3"], "arp": ["F3", "Ab3", "C4", "F4"]}
G = {"bass": ["G1", "D2", "G2"], "pad": ["G2", "D3", "B3"], "arp": ["G3", "B3", "D4", "G4"]}

PACK = {
    "name": "sweets", "bpm": 72, "meter": "6/8", "start": 0.0,
    "scale": ["G2", "Ab2", "B2", "C3", "D3", "Eb3", "F3", "G3", "Ab3", "B3", "C4", "D4", "Eb4", "F4", "G4", "Ab4", "B4", "C5", "D5",
              "Eb5", "F5", "G5"],
    "instruments": {"ney": ("ney", {"vib_depth": .008}), "santur": ("santur", {}), "qanun": ("qanun", {"ring": 2.2}),
                    "frame_drum": ("frame_drum", {}), "riq": ("riq", {"decay": .05}), "bass": ("bass", {"tone": "round"}),
                    "pad": ("pad", {"mode": "strings", "cutoff": 1300, "attack": 1.0, "release": 1.2}), "fx": ("fx", {})},
    "chords": [Cm, Ab, Fm, G], "tonic": Cm,
    "drums": {
        "frame_drum": {"intro": "D...........", "main": "D.....D.....", "drop": "D...T.D...T.", "build": "D.....D.D.DD",
                       "end": "D.....D.....", "fill": "TTDT"},
        "riq": {"main": "......S.....", "drop": "..R.R.S.R.R.", "build": "R.R.R.SSSSSS", "end": "......S....."},
    },
    "ghosts": {"frame_drum": {"stroke": "T", "prob": .14, "vel": .22}},
    "bass": {"bass": {
        "main": [(0, 0, 10, .75)],
        "drop": [(0, 0, 5, .85), (6, 1, 5, .65)],
        "end": [(0, 0, 10, .75)],
    }},
    "arps": {
        "santur": {
            "intro": [(0, 0, 6, .45), (6, 2, 6, .4)],
            "main": [(0, 0, 2, .6), (4, 2, 2, .5), (6, 3, 2, .55), (10, 2, 2, .5)],
            "drop": [(0, 0, 2, .7), (2, 1, 2, .55), (4, 2, 2, .6), (6, 3, 2, .7), (8, 2, 2, .55), (10, 1, 2, .55)],
            "end": [(0, 0, 2, .55), (4, 2, 2, .45), (6, 3, 2, .5)],
        },
        "qanun": {"drop": [(5, 3, 1, .35), (11, 4, 1, .35)]},
    },
    "lines": {
        "ney": {
            "intro": [{"bars": 2, "vel": .65, "notes": [(0, "G4", 12, "sl"), (12, "Eb4", 12, "vib")]}],
            "main": [
                {"bars": 2, "notes": [(0, "G4", 6, "sl"), (6, "Ab4", 3), (9, "G4", 3), (12, "F4", 6), (18, "Eb4", 4)]},
                {"bars": 2, "notes": [(0, "Eb4", 3), (3, "F4", 3), (6, "G4", 9, "vib"), (15, "F4", 3, "gr"), (18, "Eb4", 3), (21, "D4", 3)]},
            ],
            "build": [{"bars": 2, "vel": .8, "notes": [(0, "B4", 24, "tr")]}],
            "drop": [
                {"bars": 2, "notes": [(0, "C5", 6, "sl"), (6, "B4", 3), (9, "Ab4", 3), (12, "G4", 9, "vib")]},
                {"bars": 2, "notes": [(0, "Ab4", 3), (3, "G4", 3), (6, "F4", 3), (9, "Eb4", 3), (12, "D4", 6, "tr"), (18, "C4", 5)]},
                {"bars": 2, "notes": [(0, "G4", 6, "sl"), (6, "Ab4", 3), (9, "G4", 3), (12, "F4", 6), (18, "Eb4", 4)]},
                {"bars": 2, "notes": [(0, "Eb4", 3), (3, "F4", 3), (6, "G4", 9, "vib"), (15, "F4", 3, "gr"), (18, "Eb4", 3), (21, "D4", 3)]},
            ],
        },
    },
    "cadence": {"ney": [(-6, "D4", 3), (-3, "B3", 3, "gr"), (0, "C4", 12, "vib")]},
    "sections": {
        "intro": {"drums": {"frame_drum": ("intro", .6)}, "arps": {"santur": "intro"}, "pad": .5},
        "main": {"drums": {"frame_drum": ("main", .75), "riq": ("main", .6)}, "bass": "main", "arps": {"santur": "main"}, "pad": .55},
        "build": {"drums": {"frame_drum": "build", "riq": "build"}, "pad": .6},
        "drop": {"drums": {"frame_drum": "drop", "riq": "drop"}, "bass": "drop", "arps": {"santur": "drop", "qanun": "drop"}, "pad": .65},
        "ending": {"drums": {"frame_drum": ("end", .7), "riq": ("end", .5)}, "bass": "end", "arps": {"santur": "end"}, "pad": .55},
    },
    "ending": {"hit": [("frame_drum", "D", .85), ("riq", "S", .6)], "fx": [("crash", .2)], "pad": .65},
    "fx": {"riser": .3, "impact": .3},
    "fill_every": 4,
    "humanize": {"ms": 10, "vel": .1},
    "mix": {
        "ney": {"gain": -8.3, "pan": .1, "reverb": .45, "delay": .08},
        "santur": {"gain": -2.5, "pan": -.25, "reverb": .5},
        "qanun": {"gain": -1, "pan": .35, "reverb": .5},
        "frame_drum": {"gain": -5, "reverb": .3},
        "riq": {"gain": -5, "pan": .45, "reverb": .4},
        "bass": {"gain": -4.5},
        "pad": {"gain": -5, "reverb": .6, "width": 1.4},
        "fx": {"gain": -4, "reverb": .7},
    },
    "space": {"reverb": {"rt60": 2.6, "predelay": .035, "damp": .45}, "reverb_return": -4,
              "delay": {"beats": 1, "feedback": .3, "repeats": 3, "tone": 2500, "return": -18}},
    "master": {"eq": {"low_cut": 60, "low_shelf": (180, -2.5), "high_shelf": (7000, 3.5)}, "width": 1.25, "build_sweep": 1200},
}
