# pytest set-up for the Python suite (the tests themselves are unittest classes and need no change).
#  - every worker gets its own STUDIO_CACHE_DIR: the only state the tests shared was the real data/vision-cache, data/director-cache and
#    data/cutout-cache folders (a test that sets its own still wins, it patches the variable for its own run);
#  - markers: `engine` for the classes that draw frames or build videos (ENGINE below), `fast` for the rest, `reference` for test_reference.py;
#  - the slowest tests are started first, so no worker is left with a five-minute test at the end.
# No test needs to run alone: every other file or folder a test writes is in its own temporary directory. If one ever does, mark it
# `serial`, give it `@pytest.mark.xdist_group("serial")` and run with `--dist loadgroup`.
import os
import tempfile

# One thread per worker for numpy/BLAS/OpenMP: with 8 workers on 4 cores, their own thread pools only fight for the cores.
for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import pytest

# "file::Class" of the classes that draw frames or build videos (each takes more than 25 s in the suite): the slow part.
ENGINE = {
    "test_multishot.py::DirectorMulti", "test_multishot.py::SingleRegression", "test_multishot.py::Engine",
    "test_cutout.py::DirectorLook", "test_cutout.py::EngineV4", "test_cutout.py::StageTests",
    "test_menu.py::Frames", "test_packs.py::Frames", "test_storyboard.py::Frames",
    "test_catalogue.py::Picks", "test_catalogue.py::Slots",
    "test_sound.py::Rendered", "test_track.py::Tracker",
    "test_director.py::LLMTests", "test_director.py::BaselineTests", "test_director.py::CLITests", "test_director.py::ArabicTests",
    "test_repair.py::RepairFuzz", "test_repair.py::RepairWithGroq", "test_repair.py::RepairSteps",
    "test_geometry_refusal.py::GeometryDecides", "test_geometry_refusal.py::ViewWidths",
    "test_font_fallback.py::EverySlot", "test_undrawable.py::Library",
    "test_opening.py::OpeningClip", "test_service.py::CutoutTests", "test_service.py::Jobs", "test_service.py::RenderWithClip",
    "test_fx.py::RenderV8", "test_fx.py::DirectorDressesAPlan", "test_fx.py::Backdrops",
    "test_depth.py::RenderDepth", "test_depth.py::DirectorDepth",
}
# Started first (names as pytest prints them, the longest first); everything else keeps its order.
SLOWEST = (
    "test_service.py::RenderWithClip::test_a_real_video_with_the_clip_as_its_opening",
    "test_multishot.py::DirectorMulti::test_the_validator_passes_at_12_20_and_40_s_in_every_pack_and_mode",
    "test_menu.py::Frames::test_the_nine_examples_stay_inside_the_safe_zone",
    "test_packs.py::Frames::test_frames_and_audio_for_each_pack",
    "test_cutout.py::DirectorLook::test_the_engine_accepts_12_20_and_40_seconds_in_every_pack",
    "test_repair.py::RepairFuzz::test_scrambled_plans_in_every_length_and_pack",
    "test_multishot.py::DirectorMulti::test_the_new_shortest_valid_length",
    "test_packs.py::Frames::test_every_look_stays_inside_the_safe_zone",
    "test_multishot.py::SingleRegression::test_the_pixels_of_the_single_photo_path_are_unchanged",
    "test_cutout.py::DirectorLook::test_the_text_rule_holds_for_every_cutout_storyboard",
    "test_sound.py::Rendered::test_stereo_loudness_and_peak",
    "test_font_fallback.py::EverySlot::test_every_slot_in_every_pack_passes_the_engines_own_checks_and_stays_verbatim",
    "test_director.py::BaselineTests::test_valid_at_8_20_and_40_s_in_every_pack",
    "test_catalogue.py::Slots::test_every_pack_and_end_card_holds_the_longest_lines_inside_the_safe_zone",
)


# Classes that plan with the playbook exactly as shipped (few, long shots: shots_total, shot_min_s, hero_in_hook). Every other test plans with the older pacing, so that a test of
# the quick pace, a caller's transition, a short length or the hero shot says what it always said (tests/pacing.py makes that copy of the playbook; pytest only).
SHIPPED_PLAYBOOK = {"test_playbook.py::PlaybookFile", "test_playbook.py::Pacing", "test_fx.py::DirectorFx", "test_depth.py::DirectorDepth"}


@pytest.fixture(autouse=True)
def _older_pacing(request, monkeypatch):
    if "%s::%s" % (os.path.basename(str(request.node.fspath)), request.node.cls.__name__ if request.node.cls else "") not in SHIPPED_PLAYBOOK:
        from pacing import legacy_playbook
        from studio.director import playbook as PB
        monkeypatch.setattr(PB, "DEFAULT_PATH", legacy_playbook())
    yield


@pytest.fixture(scope="session", autouse=True)
def _own_cache_dir():
    saved = os.environ.get("STUDIO_CACHE_DIR")
    tmp = tempfile.TemporaryDirectory(prefix="studio-cache-")
    os.environ["STUDIO_CACHE_DIR"] = tmp.name
    yield
    if saved is None:
        os.environ.pop("STUDIO_CACHE_DIR", None)
    else:
        os.environ["STUDIO_CACHE_DIR"] = saved
    tmp.cleanup()


def _name(item):
    return "%s::%s" % (os.path.basename(str(item.fspath)), item.cls.__name__ if item.cls else "")


def pytest_collection_modifyitems(config, items):
    for item in items:
        if os.path.basename(str(item.fspath)) == "test_reference.py":
            item.add_marker(pytest.mark.reference)
        else:
            item.add_marker(pytest.mark.engine if _name(item) in ENGINE else pytest.mark.fast)
    rank = {n: i for i, n in enumerate(SLOWEST)}
    items.sort(key=lambda it: rank.get("%s::%s" % (_name(it), it.name), len(rank)))          # a stable sort: the rest keeps its order
