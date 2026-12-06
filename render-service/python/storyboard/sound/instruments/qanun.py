# Qanun: a plucked zither with three strings a course, plucked with finger picks near the bridge: bright, a long ring,
# a sharp nail click. Long notes are played as a tremolo (the arranger's "trem" ornament).
from ..core import register
from ._string import StringModel


@register
class Qanun(StringModel):
    name = "qanun"
    defaults = {**StringModel.defaults, "partials": 16, "inharm": .0003, "ring": 1.8, "hf_damp": .9, "pluck_pos": .11,
                "tilt": .95, "courses": 3, "detune": .0012, "click": .3, "click_hz": 4200, "body": ((300, 2, 1.5), (1800, 2, 1.2)),
                "mute": 0, "soft": 3500}
