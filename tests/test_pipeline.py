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


# --- barrier caps ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("bottom", "top", "barriers", "total_nm"),
    [(True, True, 6, 87), (False, True, 5, 75), (True, False, 5, 75), (False, False, 4, 63)],
)
def test_barrier_caps_set_the_barrier_count(
    bottom: bool, top: bool, barriers: int, total_nm: float
):
    mqw = {**MQW, "bottom_barrier": bottom, "top_barrier": top}
    result = pipeline.layout_stack(stack(mqw))
    roles = [b.role for b in result.blocks if b.layer_id == "mqw"]
    assert roles.count("well") == 5
    assert roles.count("barrier") == barriers
    assert roles[0] == ("barrier" if top else "well")
    assert roles[-1] == ("barrier" if bottom else "well")
    assert result.epi_thickness_nm == pytest.approx(total_nm)
    assert result.groups[0].thickness_label.endswith(f"= {total_nm} nm")


def test_single_well_without_caps_is_just_the_well():
    mqw = {**MQW, "periods": 1, "bottom_barrier": False, "top_barrier": False}
    result = pipeline.layout_stack(stack(mqw))
    assert [b.role for b in result.blocks if b.layer_id == "mqw"] == ["well"]
    assert result.epi_thickness_nm == pytest.approx(3)


# --- custom material names ----------------------------------------------------------


def test_other_material_uses_its_custom_name():
    result = pipeline.layout_stack(
        stack({"kind": "film", "id": "m", "film": film("other", custom_material="Ni/Au")})
    )
    assert pipeline.plain_text(result.blocks[0].formula) == "Ni/Au"
    assert result.blocks[0].title == "Ni/Au"


@pytest.mark.parametrize(
    "bad_film",
    [film("other"), film("other", custom_material="  "), film("GaN", custom_material="x")],
)
def test_custom_name_only_and_always_for_other(bad_film: dict):
    with pytest.raises(ValidationError):
        stack({"kind": "film", "id": "m", "film": bad_film})


# --- dopants -------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("dopant", "concentration", "expected"),
    [
        ("Mg", 2e19, "Mg: 2×10¹⁹ cm⁻³"),
        ("Si", 5.5e18, "Si: 5.5×10¹⁸ cm⁻³"),
        ("Si", 9.999e17, "Si: 1×10¹⁸ cm⁻³"),
        ("Mg", None, "Mg"),
        (None, 1.25e20, "1.25×10²⁰ cm⁻³"),
        (None, None, ""),
    ],
)
def test_dopant_label(dopant: str | None, concentration: float | None, expected: str):
    f = film(doping="p", dopant=dopant, concentration=concentration)
    result = pipeline.layout_stack(stack({"kind": "film", "id": "p", "film": f}))
    assert result.blocks[0].doping_label == expected


def test_undoped_film_has_no_dopant_label():
    result = pipeline.layout_stack(stack({"kind": "film", "id": "u", "film": film(doping="u")}))
    assert result.blocks[0].doping_label == ""


def test_doped_quantum_wells_are_labelled_on_the_group():
    mqw = {**MQW, "barrier": film("GaN", 12, doping="n", dopant="Si", concentration=5e18)}
    (group,) = pipeline.layout_stack(stack(mqw)).groups
    assert group.doping_label == "barriers: Si: 5×10¹⁸ cm⁻³"


@pytest.mark.parametrize(
    "bad_film",
    [
        film(dopant="Mg"),  # undoped layer
        film(doping="u", dopant="Mg"),
        film(doping="p", concentration=1e10),  # below 1e14
        film(doping="p", concentration=1e23),  # above 1e22
        film(doping="p", dopant="Mg; rm -rf"),
        film(doping="p", dopant="ThisIsTooLong"),
    ],
)
def test_rejects_bad_dopants(bad_film: dict):
    with pytest.raises(ValidationError):
        stack({"kind": "film", "id": "p", "film": bad_film})


def test_default_stack_names_its_dopants():
    layers = {layer.id: layer for layer in pipeline.presets().default_stack.layers}
    assert layers["ncontact"].film.dopant == "Si"
    assert layers["ebl"].film.dopant == "Mg"
    assert layers["pcontact"].film.dopant == "Mg"


def test_other_material_can_be_doped():
    f = film("other", custom_material="AlInN", doping="p", dopant="Mg")
    block = pipeline.layout_stack(stack({"kind": "film", "id": "m", "film": f})).blocks[0]
    assert pipeline.plain_text(block.formula) == "p-AlInN"
    assert block.doping_label == "Mg"
