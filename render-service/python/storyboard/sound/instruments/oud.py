# Oud: a fretless lute, plucked with a risha. Warm (plucked near the middle, few bright partials), a short ring damped by
# the fingers, two courses, a wooden body with resonances around 110, 230 and 450 Hz.
from ..core import register
from ._string import StringModel


@register
class Oud(StringModel):
    name = "oud"
    defaults = {**StringModel.defaults, "partials": 12, "inharm": .00015, "ring": .9, "hf_damp": 1.8, "pluck_pos": .22,
                "tilt": 1.15, "courses": 2, "detune": .0009, "click": .22, "click_hz": 2600, "body": ((110, 5, 2), (230, 4, 2), (450, 3, 1.5)),
                "mute": .09, "soft": 2200}
