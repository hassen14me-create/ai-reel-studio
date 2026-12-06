# The sound library

The music of a version-2 storyboard video is played by a **band**: separate instruments (`instruments/`), reusable effects
(`effects.py`) and a **pack** (`packs/`), a plain-data description of one band's arrangement. The engine (`arrange.py`) knows
no instrument and no pack by name; it reads the pack, builds each instrument from the registry, and plays the pack's
patterns on the video's beat grid. Version-1 storyboards keep the reference's own synthesized music (`../audio.py`).

```
core.py         note names (quarter tones: Eq4), envelopes, panning, FFT filters, the Instrument base class and registry
effects.py      reverb (a generated room), delay, EQ, filter sweep, saturation, stereo width, ducking, loudness meter, limiter
instruments/    one module per instrument (oud, qanun, santur, ney, keyboard, zurna, darbuka, tabl, riq, frame_drum, claps, bass, pad, fx)
packs/          one module per pack: home.py, grill.py, sweets.py
arrange.py      sections, chords, groove, the parts, the mix; render() and band_soundtrack()
```

What the engine does for every pack: the video is cut into **intro** (the hook), **main**, **build** (the bar or two before
the drop: drum roll, riser, a filter opening), **drop** (on the showpiece scene, the full band) and **ending** (the end card:
the last hit on the button, then the chord rings out). The pack's 2-4 chords change once a bar from the drop; the bass plays
the chord's tones; the drums add a **fill on every 4th bar**, ghost notes, accents on the beats, and about ±10 ms of human
timing and ±10 % of loudness (the pack's `humanize`). Melodic lines are **phrases** with rests, long notes and ornaments
(`gr` grace note, `sl` slide up into the note, `vib` vibrato, `tr` trill, `trem` tremolo). The mix is stereo, with a send
reverb (and echo) per pack, then the master: EQ, saturation, a look-ahead true-peak limiter at **-2 dBTP**, **-14 LUFS**.

Listen to a pack alone (12 s: hook, build, drop, ending) and measure it:

```bash
python render_storyboard.py music --pack home --out home.wav        # --classic: the version-1 synthesized music instead
python tests/bench_music.py --make                                  # the three packs, old and new, as tables
```

## Add an instrument

One file in `instruments/`, named after it (files starting with `_` are shared models, not instruments). Subclass
`Instrument`, give it a `name`, a `kind` and `defaults` (every parameter, with its default; a pack can only override
parameters that are listed), implement the method of its kind, and decorate it with `@register`:

| kind | method | the arranger calls it for |
|---|---|---|
| `"pluck"` | `note(f, dur, vel, rng, orn=None)` → mono samples | a line of notes, arpeggios and the bass (one voice a note) |
| `"legato"` | `phrase(notes, rng)` → mono samples; each note `{"t", "f", "dur", "vel", "orn", "to"}` (t from the phrase's start) | a line a breath long (ney, keyboard, zurna) |
| `"drum"` | `hit(stroke, vel, rng)` → mono samples; `strokes` lists its letters | the pack's drum patterns |
| `"chord"` | `chord(freqs, dur, vel, rng)` → stereo samples | the pad under the band |
| `"fx"` | `fx(kind, dur, vel, rng)` → mono samples | the riser, the impact, the crash |

Use only the `rng` you are given (a render is the same every time for a seed) and `core.SR` (44100). Example,
`instruments/kalimba.py`:

```python
import numpy as np

from storyboard.sound.core import SR, Instrument, decay_env, register, t_axis


@register
class Kalimba(Instrument):
    name = "kalimba"
    kind = "pluck"
    defaults = {"tines": 3, "gain": 1.0}

    def note(self, f, dur, vel, rng, orn=None):
        n = int(min(dur + .4, 1.6) * SR)
        t = t_axis(n)
        x = sum(np.sin(2 * np.pi * f * (1 + 2.6 * k) * t) / (1 + 2 * k) for k in range(self.p["tines"]))
        return x * decay_env(n, tau=.35) * vel * self.p["gain"]
```

## Add a pack

One file in `packs/`, named after the pack, with a dict `PACK`. Everything is data; notes are names (`"D4"`, `"Eq4"` a
quarter tone flat), times are **ticks** (16th notes: 16 a bar in 4/4; in 6/8 an eighth is 2 ticks, 12 a bar):

```python
D = {"bass": ["D2", "A2", "D3"], "pad": ["D3", "A3", "F4"], "arp": ["D4", "F4", "A4", "D5"]}      # a chord's tones
C = {"bass": ["C2", "G2", "C3"], "pad": ["C3", "G3", "E4"], "arp": ["C4", "E4", "G4", "C5"]}

PACK = {
    "name": "demo", "bpm": 96, "meter": "4/4", "start": 0.0,         # meter: "4/4" or "6/8"; start: where the grid begins (s)
    "scale": ["C4", "D4", "E4", "F4", "G4", "A4", "B4", "C5"],       # grace notes and slides step along it
    "instruments": {"kal": ("kalimba", {"tines": 2}), "bass": ("bass", {"tone": "round"}), "kick": ("frame_drum", {})},
    "chords": [D, C], "tonic": D,                                    # one chord a bar from the drop; the ending resolves to the tonic
    "drums": {"kick": {"intro": "D.......D.......", "main": "D...T...D...T...", "drop": "D..TT.T.D..TT.T.",
                       "build": "D.D.D.D.DDDDDDDD", "end": "D.......D.......", "fill": "TTDT"}},   # a letter a tick, "." a rest; "fill": the last ticks of every 4th bar
    "ghosts": {"kick": {"stroke": "T", "prob": .15, "vel": .2}},    # quiet extra strokes on the rests
    "bass": {"bass": {"main": [(0, 0, 6, .8)], "drop": [(0, 0, 4, .9), (8, 1, 4, .7)], "end": [(0, 0, 8, .8)]}},
    "arps": {"kal": {"main": [(0, 0, 2, .6), (4, 2, 2, .5)], "drop": [(0, 0, 2, .7), (2, 1, 2, .5), (4, 2, 2, .6), (6, 3, 2, .5)]}},
    "lines": {"kal": {"drop": [{"bars": 1, "notes": [(0, "A4", 4), (4, "G4", 2, "gr"), (8, "F4", 6)]}]}},    # (tick, note, length[, ornament])
    "cadence": {"kal": [(-4, "E4", 2), (0, "D4", 8)]},              # the last notes, to the button
    "sections": {"intro": {"drums": {"kick": ("intro", .6)}}, "main": {"drums": {"kick": "main"}, "bass": "main", "arps": {"kal": "main"}},
                 "build": {"drums": {"kick": "build"}}, "drop": {"drums": {"kick": "drop"}, "bass": "drop", "arps": {"kal": "drop"}},
                 "ending": {"drums": {"kick": ("end", .7)}, "bass": "end"}},   # what plays in each section: a pattern name, or (name, level)
    "ending": {"hit": [("kick", "D", 1.0)]},                         # the button's last hit
    "humanize": {"ms": 10, "vel": .08},
    "mix": {"kal": {"gain": -3, "pan": -.2, "reverb": .3}, "bass": {"gain": -4}, "kick": {"gain": -4, "reverb": .1}},
    "space": {"reverb": {"rt60": 1.2, "predelay": .02, "damp": .5}, "reverb_return": -6},
    "master": {"eq": {"low_cut": 40}, "drive": 1.2},
}
```

A line's notes with `ln` ticks of length; a `lines` phrase that runs `bars` bars repeats in turn through the section; a note whose
start falls past the section's end is cut. Optional keys the three packs use: `pad` (a `"pad"` instrument and a `pad` level in
each section), `fx` (`{"riser": level, "impact": level}` and `ending.fx`), `pump` (a sidechain duck of some layers on a
drum's strokes), `fill_every`, `master.build_sweep` (the filter's start Hz in the build), `space.delay`, per-layer `eq`,
`width` and `delay` in `mix`.

The music alone is ready as soon as the file exists (`render_storyboard.py music --pack demo`). To use the pack in a video, the
picture needs a look of the same name too: `storyboard/styles/food/<name>.json` (copy one of the three; its `music` block is only
for version-1 storyboards) and the name in `packs.known` of `styles/food.json`; the shop's `videoLook.pack` then picks it. The beat
of a video's scenes is the pack's `bpm`.

`tests/test_sound.py` runs the two examples above from this file, so they stay true.
