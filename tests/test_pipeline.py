"""Tests for the stack layout pipeline: thicknesses, labels, order, geometry."""

import pytest
from pydantic import ValidationError

from app import pipeline
from app.models import Film, Stack


def film(material: str = "GaN", thickness: float = 100, unit: str = "nm", **kw: object) -> dict:
    return {"material": material, "thickness": thickness, "unit": unit, **kw}


def stack(*layers: dict) -> Stack:
    substrate = {
        "kind": "substrate",
        "id": "sub",
        "title": "Substrate",
        "film": film("sapphire", 430, "um"),
    }
    return Stack.model_validate({"layers": [substrate, *layers]})


MQW = {
    "kind": "mqw",
    "id": "mqw",
    "title": "MQW",
    "periods": 5,
    "well": film("InGaN", 3, composition=0.15),
    "barrier": film("GaN", 12),
}


# --- thickness arithmetic and unit conversion -------------------------------


def test_epi_thickness_counts_periods_plus_one_barriers():
    # 5 wells x 3 nm + 6 barriers x 12 nm = 87 nm, plus a 2 um film.
    result = pipeline.layout_stack(
        stack({"kind": "film", "id": "n", "film": film(thickness=2, unit="um")}, MQW)
    )
    assert result.epi_thickness_nm == pytest.approx(2087)
    assert result.epi_thickness_label == "2.087 µm"
    assert result.total_thickness_nm == pytest.approx(432_087)
    assert result.total_thickness_label == "432.087 µm"


def test_thin_epi_is_labelled_in_nm():
    result = pipeline.layout_stack(stack(MQW))
    assert result.epi_thickness_label == "87 nm"


@pytest.mark.parametrize(
    ("value", "unit", "expected"),
    [(3, "nm", "3 nm"), (2.5, "nm", "2.5 nm"), (430, "um", "430 µm"), (0.5, "um", "0.5 µm")],
)
def test_layer_labels_keep_the_entered_unit(value: float, unit: str, expected: str):
    result = pipeline.layout_stack(
        stack({"kind": "film", "id": "f", "film": film(thickness=value, unit=unit)})
    )
    assert result.blocks[0].thickness_label == expected


# --- order and geometry ------------------------------------------------------


def test_blocks_run_top_to_bottom_with_substrate_last():
    result = pipeline.layout_stack(
        stack(
            {"kind": "film", "id": "buf", "film": film(thickness=3, unit="um")},
            MQW,
            {"kind": "film", "id": "p", "film": film(doping="p")},
        )
    )
    ids = [b.layer_id for b in result.blocks]
    assert ids[0] == "p"
    assert ids[-1] == "sub"
    assert ids[-2] == "buf"
    roles = [b.role for b in result.blocks if b.layer_id == "mqw"]
    assert roles == ["barrier"] + ["well", "barrier"] * 5


def test_blocks_tile_the_diagram_without_gaps():
    result = pipeline.layout_stack(stack(MQW, {"kind": "film", "id": "p", "film": film()}))
    y = 0.0
    for block in result.blocks:
        assert block.y == pytest.approx(y)
        assert block.height > 0
        y += block.height
    assert result.height == pytest.approx(y)


def test_thicker_films_are_drawn_taller_but_bounded():
    thin = pipeline.block_height(20)
    thick = pipeline.block_height(3000)
    huge = pipeline.block_height(1_000_000)
    assert thin < thick <= huge
    assert huge <= pipeline.MAX_FILM_HEIGHT


def test_mqw_group_spans_its_stripes():
    result = pipeline.layout_stack(stack(MQW))
    (group,) = result.groups
    stripes = [b for b in result.blocks if b.layer_id == "mqw"]
    assert group.y == pytest.approx(stripes[0].y)
    assert group.height == pytest.approx(sum(b.height for b in stripes))
    assert group.thickness_label == "5× (3 nm / 12 nm) = 87 nm"
    assert not any(b.labelled for b in stripes)


# --- labels and colours --------------------------------------------------------


def test_formula_has_composition_subscripts_and_doping_prefix():
    parts = pipeline.formula(Film.model_validate(film("AlGaN", 20, composition=0.2, doping="p")))
    assert [(p.text, p.sub) for p in parts] == [
        ("p-Al", False),
        ("0.20", True),
        ("Ga", False),
        ("0.80", True),
        ("N", False),
    ]


def test_custom_colour_overrides_material_default():
    default = pipeline.layout_stack(stack({"kind": "film", "id": "f", "film": film()}))
    custom = pipeline.layout_stack(
        stack({"kind": "film", "id": "f", "film": film(color="#123456")})
    )
    assert default.blocks[0].fill == pipeline.default_fill(Film.model_validate(film()))
    assert custom.blocks[0].fill == "#123456"
    assert custom.blocks[0].text_color == "#ffffff"


def test_untitled_layer_falls_back_to_its_formula():
    result = pipeline.layout_stack(stack({"kind": "film", "id": "f", "film": film(doping="n")}))
    assert result.blocks[0].title == "n-GaN"


def test_default_stack_is_valid_and_has_an_ebl():
    presets = pipeline.presets()
    titles = [layer.title for layer in presets.default_stack.layers]
    assert "Electron blocking layer" in titles
    pipeline.layout_stack(presets.default_stack)


# --- validation ------------------------------------------------------------------


@pytest.mark.parametrize(
    "layers",
    [
        [{"kind": "film", "id": "f", "film": film()}],  # no substrate
        [{"kind": "substrate", "id": "s", "film": film("ITO")}],  # ITO is no substrate
    ],
)
def test_rejects_bad_substrates(layers: list[dict]):
    with pytest.raises(ValidationError):
        Stack.model_validate({"layers": layers})


@pytest.mark.parametrize(
    "bad_film",
    [
        film(thickness=0),
        film(thickness=-1),
        film("InGaN"),  # missing composition
        film("GaN", composition=0.1),  # binary takes none
        film("InGaN", composition=1.5),
        film("ITO", doping="p"),
        film(thickness=6, unit="mm"),
        film(thickness=6000, unit="um"),
        film(color="red"),
    ],
)
def test_rejects_bad_films(bad_film: dict):
    with pytest.raises(ValidationError):
        stack({"kind": "film", "id": "f", "film": bad_film})


def test_rejects_duplicate_ids_and_second_substrate():
    with pytest.raises(ValidationError):
        stack({"kind": "film", "id": "sub", "film": film()})
    with pytest.raises(ValidationError):
        stack({"kind": "substrate", "id": "s2", "film": film()})
