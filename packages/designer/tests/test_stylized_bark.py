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
