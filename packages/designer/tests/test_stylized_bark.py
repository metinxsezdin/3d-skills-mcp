from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
import yaml

SKILL = Path(__file__).parent.parent / "src" / "dcc_mcp_substance3d_designer" / "skills" / "designer-stylized"
SCRIPT = SKILL / "scripts" / "create_stylized_bark.py"


def _load():
    spec = importlib.util.spec_from_file_location("create_stylized_bark", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("groove_width", [0.02, 0.12, 0.35, 0.5])
def test_ridge_profile_is_seam_free_and_increasing(groove_width):
    keys = _load().ridge_profile_keys(groove_width)
    positions = [p for p, _h in keys]
    assert positions[0] == 0.0 and positions[-1] == 1.0
    assert all(b > a for a, b in zip(positions, positions[1:]))
    # t = 0 is the groove on both sides of the triangle wave; t = 1 the ridge top.
    assert keys[0][1] == 0.0 and keys[-1][1] == 1.0
    heights = [h for _p, h in keys]
    assert heights == sorted(heights)


def test_fibre_keys_only_dent_the_groove():
    keys = _load().fibre_keys()
    assert min(v for _p, v in keys) == pytest.approx(0.9)
    assert keys[-1] == (1.0, 1.0)


@pytest.mark.parametrize(
    "args, message",
    [
        ({"palette": [[0.1, 0.1, 0.1]] * 4}, "five RGB"),
        ({"palette": [[0.1, 0.1, 1.5]] * 5}, "five RGB"),
        ({"tone_positions": [0.1, 0.2, 0.2, 0.5, 0.9]}, "increase strictly"),
        ({"resolution": 4096}, "resolution must be one of"),
        ({"light_side": "top"}, "light_side"),
        ({"normal_format": "metal"}, "normal_format"),
    ],
)
def test_invalid_parameters_fail_before_the_designer_sdk(tmp_path, args, message):
    result = _load().main(package_path=str(tmp_path / "b.sbs"), output_dir=str(tmp_path / "maps"), **args)
    assert result["success"] is False
    assert message in result["error"]
    assert not (tmp_path / "maps").exists()


def test_schema_defaults_match_the_script():
    module = _load()
    tool = yaml.safe_load((SKILL / "tools.yaml").read_text(encoding="utf-8"))["tools"][0]
    props = tool["input_schema"]["properties"]
    assert props["palette"]["default"] == [list(c) for c in module.DEFAULT_PALETTE]
    assert props["tone_positions"]["default"] == list(module.DEFAULT_TONE_POSITIONS)
    import inspect

    params = inspect.signature(
        module.main.__wrapped__ if hasattr(module.main, "__wrapped__") else module.main
    ).parameters
    assert set(props) <= set(params)


LEAVES = SKILL / "scripts" / "create_stylized_leaves.py"


def _load_leaves():
    spec = importlib.util.spec_from_file_location("create_stylized_leaves", LEAVES)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_leaf_profile_matches_speedtree_formula():
    import math

    expected = [round(math.sin(math.pi * t) ** 0.8 * (0.7 + 0.6 * t) / 1.1166, 4) for t in (i / 32 for i in range(33))]
    assert _load_leaves().default_profile() == expected


@pytest.mark.parametrize(
    "args, message",
    [
        ({"colors": {}}, "1..8 variant"),
        ({"colors": {"1bad": [0.1, 0.1, 0.1]}}, "invalid variant name"),
        ({"colors": {"light": [0.1, 0.1]}}, "RGB triple"),
        ({"colors": {"light": [0.1, 0.1, 0.1]}, "profile": [0.5, 1.5, 0.2]}, "profile"),
        ({"colors": {"light": [0.1, 0.1, 0.1]}, "width": 300}, "powers of two"),
        ({"colors": {"light": [0.1, 0.1, 0.1]}, "file_prefix": "../x"}, "file_prefix"),
    ],
)
def test_leaf_parameters_fail_before_the_designer_sdk(tmp_path, args, message):
    result = _load_leaves().main(package_path=str(tmp_path / "l.sbs"), output_dir=str(tmp_path / "maps"), **args)
    assert result["success"] is False
    assert message in result["error"]
    assert not (tmp_path / "maps").exists()


def test_leaf_tool_schema_lists_every_parameter():
    import inspect

    tools = yaml.safe_load((SKILL / "tools.yaml").read_text(encoding="utf-8"))["tools"]
    leaf = next(t for t in tools if t["name"] == "create_stylized_leaves")
    main = _load_leaves().main
    params = inspect.signature(getattr(main, "__wrapped__", main)).parameters
    assert set(leaf["input_schema"]["properties"]) <= set(params)


TRUNK = SKILL / "scripts" / "create_trunk_height.py"


def _load_trunk():
    spec = importlib.util.spec_from_file_location("create_trunk_height", TRUNK)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_trunk_lobe_profile_is_raised_cosine_of_u():
    import math

    module = _load_trunk()
    for u in (0.0, 0.05, 0.1, 0.25, 0.4, 0.5):
        p = 1 - (2 * u - 1) ** 2  # what gradient_linear_2 gives
        expected = ((1 - math.cos(2 * math.pi * u)) / 2) ** 0.6
        assert module.lobe_profile(p, 0.6) == pytest.approx(expected, abs=1e-9)
    assert module.lobe_profile(0.0, 0.6) == pytest.approx(0.0)
    assert module.lobe_profile(1.0, 0.6) == pytest.approx(1.0)


def test_trunk_wander_is_periodic_and_peaks_at_one():
    module = _load_trunk()
    samples = [module.wander_curve(i / 512, 0.3) for i in range(513)]
    assert samples[0] == pytest.approx(samples[-1], abs=1e-9)
    assert max(abs(s) for s in samples) == pytest.approx(1.0, abs=1e-3)


@pytest.mark.parametrize(
    ("args", "message"),
    [
        ({"resolution": 300}, "resolution"),
        ({"wander": 0.5}, "wander"),
        ({"ridge_mix": 2}, "ridge_mix"),
        ({"file_name": "../x"}, "file_name"),
        ({"fade": [[0.5, 2]]}, "fade"),
        ({"out_low": 0.8, "out_high": 0.2}, "out_low"),
    ],
)
def test_trunk_parameters_fail_before_the_designer_sdk(tmp_path, args, message):
    result = _load_trunk().main(package_path=str(tmp_path / "t.sbs"), output_dir=str(tmp_path / "maps"), **args)
    assert result["success"] is False
    assert message in result["error"]
    assert not (tmp_path / "maps").exists()


def test_trunk_tool_schema_matches_the_script():
    import inspect

    tools = yaml.safe_load((SKILL / "tools.yaml").read_text(encoding="utf-8"))["tools"]
    tool = next(t for t in tools if t["name"] == "create_trunk_height")
    main = _load_trunk().main
    params = inspect.signature(getattr(main, "__wrapped__", main)).parameters
    props = tool["input_schema"]["properties"]
    assert set(props) <= set(params)
    for name, prop in props.items():
        if "default" in prop:
            assert params[name].default == prop["default"], name


def test_trunk_fade_eases_between_keys():
    fade = _load_trunk().fade_contrast
    keys = [(0.0, 1.0), (0.45, 1.0), (0.7, 0.25), (1.0, 0.25)]
    assert fade(0.2, keys) == pytest.approx(1.0)
    assert fade(0.45, keys) == pytest.approx(1.0)
    assert fade(0.575, keys) == pytest.approx(0.625)
    assert fade(0.7, keys) == pytest.approx(0.25)
    assert fade(0.95, keys) == pytest.approx(0.25)
    assert fade(0.3, []) == 1.0


LOBED = SKILL / "scripts" / "create_lobed_bark.py"


def _load_lobed():
    spec = importlib.util.spec_from_file_location("create_lobed_bark", LOBED)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_lobed_bark_defaults_are_the_sd4_bark():
    module = _load_lobed()
    assert len(module.SD4_PALETTE) == 5
    assert list(module.SD4_TONE_POSITIONS) == sorted(module.SD4_TONE_POSITIONS)
    lum = [0.2126 * r + 0.7152 * g + 0.0722 * b for r, g, b in module.SD4_PALETTE]
    assert lum == sorted(lum)  # monotonic palette (see docs/live-designer-findings.md)


@pytest.mark.parametrize(
    ("args", "message"),
    [
        ({"resolution": 300}, "resolution"),
        ({"palette": [[0.1, 0.1, 0.1]]}, "palette"),
        ({"tone_positions": [0.9, 0.1, 0.2, 0.3, 0.4]}, "tone_positions"),
        ({"crevice_dark": 2}, "crevice_dark"),
        ({"light_side": "up"}, "light_side"),
        ({"file_prefix": "../x"}, "file_prefix"),
    ],
)
def test_lobed_parameters_fail_before_the_designer_sdk(tmp_path, args, message):
    result = _load_lobed().main(package_path=str(tmp_path / "b.sbs"), output_dir=str(tmp_path / "maps"), **args)
    assert result["success"] is False
    assert message in result["error"]
    assert not (tmp_path / "maps").exists()


def test_lobed_tool_schema_matches_the_script():
    import inspect

    tools = yaml.safe_load((SKILL / "tools.yaml").read_text(encoding="utf-8"))["tools"]
    tool = next(t for t in tools if t["name"] == "create_lobed_bark")
    main = _load_lobed().main
    params = inspect.signature(getattr(main, "__wrapped__", main)).parameters
    props = tool["input_schema"]["properties"]
    assert set(props) == set(params) - {"_kwargs"}
    for name, prop in props.items():
        if "default" in prop:
            assert params[name].default == prop["default"], name
