"""Stack layout pipeline: turn a validated stack into a drawable, labelled layout.

Entry points (one per endpoint):
    presets()      -> GET  /api/presets
    layout_stack() -> POST /api/stack/layout

The diagram is deliberately not to scale. Film heights grow with the logarithm
of thickness so a 3 nm layer and a 3 um layer are both readable; the substrate
has a fixed height and is drawn with a break mark by the page.
"""

import math

from app.models import (
    COMPOSITION_ELEMENT,
    DOPABLE,
    MAX_PERIODS,
    NM_PER_UNIT,
    SUBSTRATE_MATERIALS,
    Block,
    Doping,
    Film,
    FilmLayer,
    Group,
    LengthUnit,
    Material,
    MaterialInfo,
    Presets,
    QuantumWellLayer,
    Stack,
    StackLayout,
    SubstrateLayer,
    TextPart,
)

DIAGRAM_WIDTH = 320.0
SUBSTRATE_HEIGHT = 100.0
MIN_FILM_HEIGHT = 40.0
MAX_FILM_HEIGHT = 90.0
FILM_HEIGHT_PER_DECADE = 12.0
WELL_HEIGHT = 8.0
BARRIER_HEIGHT = 12.0

UNIT_SYMBOL: dict[LengthUnit, str] = {LengthUnit.NM: "nm", LengthUnit.UM: "µm"}

MATERIAL_LABEL: dict[Material, str] = {
    Material.SAPPHIRE: "Sapphire",
    Material.SI: "Si",
    Material.SIC: "SiC",
    Material.GAN: "GaN",
    Material.ALN: "AlN",
    Material.INGAN: "InGaN",
    Material.ALGAN: "AlGaN",
    Material.ITO: "ITO",
    Material.SIO2: "SiO₂",
    Material.OTHER: "Other",
}

# Default fills by material; GaN is shaded by doping so n/p regions stand apart.
MATERIAL_FILL: dict[Material, str] = {
    Material.SAPPHIRE: "#d6e6f5",
    Material.SI: "#9aa1ab",
    Material.SIC: "#7f8c6a",
    Material.GAN: "#a9c4dc",
    Material.ALN: "#f2d58a",
    Material.INGAN: "#8e6fc1",
    Material.ALGAN: "#f0b060",
    Material.ITO: "#c9c9c9",
    Material.SIO2: "#ececec",
    Material.OTHER: "#bdbdbd",
}
GAN_FILL_BY_DOPING: dict[Doping, str] = {Doping.N: "#6f9fcb", Doping.P: "#e3a7a0"}


def to_nm(value: float, unit: LengthUnit) -> float:
    """Convert a thickness to nanometres."""
    return value * NM_PER_UNIT[unit]


def _number(value: float, decimals: int) -> str:
    """Format a number with at most `decimals` decimals, without trailing zeros."""
    text = f"{value:.{decimals}f}".rstrip("0").rstrip(".")
    return text or "0"


def format_length(nm: float, unit: LengthUnit | None = None) -> str:
    """Label a thickness given in nm, in `unit`, or in nm/µm by size when `unit` is None."""
    if unit is None:
        unit = LengthUnit.UM if nm >= 1000 else LengthUnit.NM
    value = nm / NM_PER_UNIT[unit]
    return f"{_number(value, 3)} {UNIT_SYMBOL[unit]}"


def film_thickness_nm(film: Film) -> float:
    """Thickness of one film in nm."""
    return to_nm(film.thickness, film.unit)


def layer_thickness_nm(layer: SubstrateLayer | FilmLayer | QuantumWellLayer) -> float:
    """Thickness of a layer in nm, counting every well and barrier of a quantum-well region."""
    if isinstance(layer, QuantumWellLayer):
        return layer.periods * film_thickness_nm(
            layer.well
        ) + layer.barrier_count * film_thickness_nm(layer.barrier)
    return film_thickness_nm(layer.film)


_SUPERSCRIPT = str.maketrans("0123456789-", "⁰¹²³⁴⁵⁶⁷⁸⁹⁻")


def format_concentration(per_cm3: float) -> str:
    """Label a concentration in scientific notation, e.g. 2e19 -> '2×10¹⁹ cm⁻³'."""
    mantissa, exponent = f"{per_cm3:.2e}".split("e")  # rounding may carry: 9.999e17 -> 1.00e18
    return f"{_number(float(mantissa), 2)}×10{str(int(exponent)).translate(_SUPERSCRIPT)} cm⁻³"


def doping_label(film: Film) -> str:
    """Dopant and concentration of an n- or p-type film, e.g. 'Mg: 2×10¹⁹ cm⁻³'; else ''."""
    if film.doping not in (Doping.N, Doping.P):
        return ""
    parts = []
    if film.dopant:
        parts.append(film.dopant)
    if film.concentration is not None:
        parts.append(format_concentration(film.concentration))
    return ": ".join(parts)


def formula(film: Film) -> list[TextPart]:
    """Chemical label for a film, with compositions as subscripts, e.g. p-Al₀.₂₀Ga₀.₈₀N."""
    prefix = f"{film.doping}-" if film.doping is not Doping.NONE else ""
    if film.material in COMPOSITION_ELEMENT and film.composition is not None:
        x = film.composition
        element = COMPOSITION_ELEMENT[film.material]
        return [
            TextPart(text=f"{prefix}{element}"),
            TextPart(text=f"{x:.2f}", sub=True),
            TextPart(text="Ga"),
            TextPart(text=f"{1 - x:.2f}", sub=True),
            TextPart(text="N"),
        ]
    if film.material is Material.SIO2:
        return [TextPart(text=f"{prefix}SiO"), TextPart(text="2", sub=True)]
    if film.material is Material.OTHER:
        name = (film.custom_material or "").strip()
        return [TextPart(text=f"{prefix}{name}")] if name else []
    return [TextPart(text=f"{prefix}{MATERIAL_LABEL[film.material]}")]


def plain_text(parts: list[TextPart]) -> str:
    """Join label parts into plain text, ignoring subscripts' formatting."""
    return "".join(part.text for part in parts)


def default_fill(film: Film) -> str:
    """Default fill colour for a film, from its material (and doping, for GaN)."""
    if film.material is Material.GAN and film.doping in GAN_FILL_BY_DOPING:
        return GAN_FILL_BY_DOPING[film.doping]
    return MATERIAL_FILL[film.material]


def fill(film: Film) -> str:
    """The film's custom colour if it has one, else its material default."""
    return film.color.lower() if film.color else default_fill(film)


def text_color(fill_hex: str) -> str:
    """Black or white, whichever reads better on `fill_hex` (WCAG relative luminance)."""

    def channel(hex_pair: str) -> float:
        c = int(hex_pair, 16) / 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = (channel(fill_hex[i : i + 2]) for i in (1, 3, 5))
    luminance = 0.2126 * r + 0.7152 * g + 0.0722 * b
    # Contrast against black beats contrast against white above ~0.179.
    return "#111111" if luminance > 0.179 else "#ffffff"


def block_height(thickness_nm: float) -> float:
    """Drawn height of a film: logarithmic in thickness, clamped to a readable range."""
    raw = MIN_FILM_HEIGHT + FILM_HEIGHT_PER_DECADE * math.log10(max(thickness_nm, 1.0) / 10)
    return min(max(raw, MIN_FILM_HEIGHT), MAX_FILM_HEIGHT)


def _film_block(layer: SubstrateLayer | FilmLayer, y: float, height: float, role: str) -> Block:
    parts = formula(layer.film)
    colour = fill(layer.film)
    return Block(
        layer_id=layer.id,
        role=role,
        y=y,
        height=height,
        fill=colour,
        text_color=text_color(colour),
        title=layer.title.strip() or plain_text(parts) or "Layer",
        formula=parts,
        thickness_label=format_length(film_thickness_nm(layer.film), layer.film.unit),
        doping_label=doping_label(layer.film),
        labelled=True,
    )


def _mqw_blocks(layer: QuantumWellLayer, y: float) -> tuple[list[Block], Group]:
    """Stripes for a quantum-well region, top to bottom, and its bracket label."""
    blocks: list[Block] = []
    top = y
    # Top to bottom: optional top cap, wells separated by barriers, optional bottom cap.
    sequence: list[tuple[str, Film]] = [("barrier", layer.barrier)] if layer.top_barrier else []
    for index in range(layer.periods):
        if index:
            sequence.append(("barrier", layer.barrier))
        sequence.append(("well", layer.well))
    if layer.bottom_barrier:
        sequence.append(("barrier", layer.barrier))
    for role, film in sequence:
        height = WELL_HEIGHT if role == "well" else BARRIER_HEIGHT
        colour = fill(film)
        blocks.append(
            Block(
                layer_id=layer.id,
                role=role,
                y=y,
                height=height,
                fill=colour,
                text_color=text_color(colour),
                title="",
                formula=formula(film),
                thickness_label=format_length(film_thickness_nm(film), film.unit),
                doping_label=doping_label(film),
                labelled=False,
            )
        )
        y += height
    well = format_length(film_thickness_nm(layer.well), layer.well.unit)
    barrier = format_length(film_thickness_nm(layer.barrier), layer.barrier.unit)
    total = format_length(layer_thickness_nm(layer))
    well_parts = formula(layer.well)
    group = Group(
        layer_id=layer.id,
        y=top,
        height=y - top,
        title=layer.title.strip() or f"{layer.periods}× MQW",
        formula=[*well_parts, TextPart(text=" / "), *formula(layer.barrier)],
        thickness_label=f"{layer.periods}× ({well} / {barrier}) = {total}",
        doping_label="; ".join(
            f"{name}: {label}"
            for name, label in (
                ("wells", doping_label(layer.well)),
                ("barriers", doping_label(layer.barrier) if layer.barrier_count else ""),
            )
            if label
        ),
    )
    return blocks, group


def layout_stack(stack: Stack) -> StackLayout:
    """Lay out a stack for drawing: blocks top to bottom, labels and total thicknesses.

    Args:
        stack: A validated stack, listed bottom (substrate) first.

    Returns:
        The diagram geometry in diagram units, with every label the page shows.
    """
    blocks: list[Block] = []
    groups: list[Group] = []
    y = 0.0
    for layer in reversed(stack.layers):
        if isinstance(layer, QuantumWellLayer):
            stripes, group = _mqw_blocks(layer, y)
            blocks.extend(stripes)
            groups.append(group)
            y += group.height
        elif isinstance(layer, SubstrateLayer):
            blocks.append(_film_block(layer, y, SUBSTRATE_HEIGHT, "substrate"))
            y += SUBSTRATE_HEIGHT
        else:
            height = block_height(film_thickness_nm(layer.film))
            blocks.append(_film_block(layer, y, height, "film"))
            y += height

    substrate_nm = layer_thickness_nm(stack.layers[0])
    epi_nm = sum(layer_thickness_nm(layer) for layer in stack.layers[1:])
    return StackLayout(
        width=DIAGRAM_WIDTH,
        height=y,
        blocks=blocks,
        groups=groups,
        epi_thickness_nm=epi_nm,
        epi_thickness_label=format_length(epi_nm),
        total_thickness_nm=epi_nm + substrate_nm,
        total_thickness_label=format_length(epi_nm + substrate_nm),
    )


def _f(
    material: Material,
    thickness: float,
    unit: LengthUnit = LengthUnit.NM,
    composition: float | None = None,
    doping: Doping = Doping.NONE,
    dopant: str | None = None,
) -> Film:
    return Film(
        material=material,
        thickness=thickness,
        unit=unit,
        composition=composition,
        doping=doping,
        dopant=dopant,
    )


def default_stack() -> Stack:
    """A typical blue InGaN/GaN LED on sapphire, as a starting point."""
    um = LengthUnit.UM
    return Stack(
        layers=[
            SubstrateLayer(
                kind="substrate",
                id="substrate",
                title="Substrate",
                film=_f(Material.SAPPHIRE, 430, um),
            ),
            FilmLayer(
                kind="film",
                id="buffer",
                title="Buffer",
                film=_f(Material.GAN, 3, um, doping=Doping.U),
            ),
            FilmLayer(
                kind="film",
                id="ncontact",
                title="n-contact",
                film=_f(Material.GAN, 2, um, doping=Doping.N, dopant="Si"),
            ),
            QuantumWellLayer(
                kind="mqw",
                id="mqw",
                title="Active region",
                periods=5,
                well=_f(Material.INGAN, 3, composition=0.15),
                barrier=_f(Material.GAN, 12),
            ),
            FilmLayer(
                kind="film",
                id="ebl",
                title="Electron blocking layer",
                film=_f(Material.ALGAN, 20, composition=0.2, doping=Doping.P, dopant="Mg"),
            ),
            FilmLayer(
                kind="film",
                id="pcontact",
                title="p-contact",
                film=_f(Material.GAN, 100, doping=Doping.P, dopant="Mg"),
            ),
        ]
    )


def presets() -> Presets:
    """Menu contents for the page and the stack it starts with."""
    return Presets(
        materials=[
            MaterialInfo(
                value=m,
                label=MATERIAL_LABEL[m],
                composition_element=COMPOSITION_ELEMENT.get(m),
                dopable=m in DOPABLE,
                substrate=m in SUBSTRATE_MATERIALS,
            )
            for m in Material
        ],
        dopings=list(Doping),
        units=list(LengthUnit),
        max_periods=MAX_PERIODS,
        default_stack=default_stack(),
    )
