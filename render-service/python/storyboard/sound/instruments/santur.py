# Santur: a hammered dulcimer with four strings a course: a felt hammer's thump and a bright metallic ring that goes on
# long after the stroke, the courses beating slowly against each other.
from ..core import register
from ._string import StringModel


@register
class Santur(StringModel):
    name = "santur"
    defaults = {**StringModel.defaults, "partials": 16, "inharm": .0004, "ring": 2.6, "hf_damp": .7, "pluck_pos": .09,
                "tilt": .9, "courses": 4, "detune": .0018, "click": .12, "click_hz": 1800, "click_q": .6, "thump": .25,
                "body": ((520, 2, 1.0),), "mute": 0, "soft": 3000}
