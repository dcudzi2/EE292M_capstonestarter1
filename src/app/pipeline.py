"""Pipelines: LED stack layout and I-V curve reading.

Entry points (one per endpoint):
    presets()      -> GET  /api/presets
    layout_stack() -> POST /api/stack/layout
    iv_curve()     -> POST /api/iv/curve

The stack diagram is deliberately not to scale. Film heights grow with the
logarithm of thickness so a 3 nm layer and a 3 um layer are both readable; the
substrate has a fixed height and is drawn with a break mark by the page.
"""

import csv
import io
import itertools
import math
import re
from dataclasses import dataclass
from pathlib import PurePosixPath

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
    IVCurve,
    LengthUnit,
    LinearFit,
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


# --- I-V curves -----------------------------------------------------------------

MAX_CSV_BYTES = 10 * 1024 * 1024
VOLTAGE_COLUMN = "V1"
CURRENT_COLUMN = "I1"
# A number followed by "um", e.g. "100um", "2.5 um", "25UM"; not preceded by a digit or dot.
DIAMETER_PATTERN = re.compile(r"(?<![\d.])(\d+(?:\.\d+)?)\s*um", re.IGNORECASE)


class IVFileError(ValueError):
    """An uploaded file that is not a readable I-V CSV; the message is shown to the user."""

    def __init__(self, message: str, status_code: int = 422) -> None:
        """Store the user-facing message and the HTTP status to report it with."""
        super().__init__(message)
        self.status_code = status_code


def led_diameter_um(filename: str) -> float | None:
    """The LED diameter written in a filename as '<number>um', in µm, or None."""
    match = DIAMETER_PATTERN.search(filename)
    return float(match.group(1)) if match else None


def _decode(content: bytes) -> str:
    if b"\x00" in content:
        raise IVFileError("The file is not a text CSV.")
    try:
        return content.decode("utf-8-sig")
    except UnicodeDecodeError:
        pass
    try:
        return content.decode("cp1252")  # instrument PCs often save Windows-1252 text
    except UnicodeDecodeError as error:
        raise IVFileError("The file is not a text CSV.") from error


def _read_columns(text: str) -> tuple[list[float], list[float]]:
    """V1 and I1 from the first DataName/DataValue block of a Keysight B1500A export."""
    reader = csv.reader(io.StringIO(text))
    columns: dict[str, int] | None = None
    voltage: list[float] = []
    current: list[float] = []
    for row in reader:
        if not row:
            continue
        tag = row[0].strip()
        if tag == "DataName":
            if columns is not None:
                break  # only the first sweep in the file is plotted
            names = [cell.strip() for cell in row[1:]]
            for wanted in (VOLTAGE_COLUMN, CURRENT_COLUMN):
                if wanted not in names:
                    raise IVFileError(f"The DataName row has no {wanted} column.")
            columns = {name: index + 1 for index, name in enumerate(names)}
        elif tag == "DataValue" and columns is not None:
            try:
                v = float(row[columns[VOLTAGE_COLUMN]])
                i = float(row[columns[CURRENT_COLUMN]])
            except IndexError, ValueError:
                v = i = math.nan
            if not (math.isfinite(v) and math.isfinite(i)):
                raise IVFileError(f"Could not read V1 and I1 on line {reader.line_num}.")
            voltage.append(v)
            current.append(i)
    if columns is None:
        raise IVFileError("No DataName row found: expected a Keysight B1500A I/V export.")
    if not voltage:
        raise IVFileError("The file has no data rows (no DataValue lines).")
    return voltage, current


# Savitzky-Golay, 5-point window, quadratic fit: first-derivative weights for evenly
# spaced data (divide by 10 h).
SG_FIRST = (-2.0, -1.0, 0.0, 1.0, 2.0)
SG_HALF_WINDOW = 2
EVEN_STEP_TOLERANCE = 1e-6  # relative
# Exact SI (2019) constants and the measurement temperature for the ideality factor.
ELEMENTARY_CHARGE_C = 1.602176634e-19
BOLTZMANN_J_PER_K = 1.380649e-23
ZERO_CELSIUS_K = 273.15
IDEALITY_TEMPERATURE_K = ZERO_CELSIUS_K + 22.0  # default: measurements at 22 °C
TEMPERATURE_RANGE_K = (200.0, 500.0)  # the temperatures this tool is used at
# Below threshold, n is dominated by noise and leakage; by default start at 2 V.
IDEALITY_MIN_VOLTAGE_DEFAULT = 2.0


@dataclass(frozen=True)
class Conductance:
    """dI/dV of a sweep; None where it cannot be computed."""

    values: list[float | None]
    smoothed: bool
    note: str | None


class FitError(ValueError):
    """A fit region that cannot give a threshold voltage; the message is shown to the user."""


@dataclass(frozen=True)
class _Plan:
    """How a sweep can be differentiated: whether at all, with smoothing, and why not."""

    usable: bool
    smoothed: bool
    step: float  # mean voltage step, used by Savitzky-Golay
    note: str | None


def _plan(voltage: list[float], smooth: bool) -> _Plan:
    n = len(voltage)
    if n < 3:
        return _Plan(False, False, 0.0, "Derivatives need at least 3 points.")
    steps = [b - a for a, b in itertools.pairwise(voltage)]
    if min(steps) <= 0:
        return _Plan(False, False, 0.0, "Derivatives need strictly increasing voltage.")
    h = sum(steps) / len(steps)
    if not smooth:
        return _Plan(True, False, h, None)
    if any(abs(s - h) > EVEN_STEP_TOLERANCE * h for s in steps):
        return _Plan(True, False, h, "Smoothing needs evenly spaced voltages.")
    if n < 2 * SG_HALF_WINDOW + 1:
        return _Plan(True, False, h, "Smoothing needs at least 5 points.")
    return _Plan(True, True, h, None)


def _derivative(v: list[float], y: list[float | None], plan: _Plan) -> list[float | None]:
    """dy/dV wherever every point the stencil needs is present (not None).

    Three-point differences that allow uneven steps (exact for parabolas): central
    in the interior, one-sided at the two ends. With smoothing, the 5-point
    Savitzky-Golay derivative replaces them wherever its whole window is present.
    """
    n = len(v)
    out: list[float | None] = [None] * n
    if not plan.usable:
        return out
    for k in range(1, n - 1):
        a, b, c = y[k - 1], y[k], y[k + 1]
        if a is None or b is None or c is None:
            continue
        h1, h2 = v[k] - v[k - 1], v[k + 1] - v[k]
        # Written with differences so a flat curve gives exactly 0, not rounding noise.
        out[k] = (h1 * h1 * (c - b) + h2 * h2 * (b - a)) / (h1 * h2 * (h1 + h2))
    if y[0] is not None and y[1] is not None:
        out[0] = (y[1] - y[0]) / (v[1] - v[0])
    if y[-1] is not None and y[-2] is not None:
        out[-1] = (y[-1] - y[-2]) / (v[-1] - v[-2])
    if plan.smoothed:
        for k in range(SG_HALF_WINDOW, n - SG_HALF_WINDOW):
            window = y[k - SG_HALF_WINDOW : k + SG_HALF_WINDOW + 1]
            if any(x is None for x in window):
                continue
            out[k] = sum(w * x for w, x in zip(SG_FIRST, window, strict=True)) / (10 * plan.step)
    return out


def conductance(voltage: list[float], current: list[float], smooth: bool) -> Conductance:
    """dI/dV (conductance g, in A/V) of an I-V sweep.

    Args:
        voltage: Volts, which must be strictly increasing.
        current: Amps, one per voltage.
        smooth: Use the 5-point Savitzky-Golay (quadratic) derivative where the steps
            are even and there are enough points; the two points at each end, which
            the window cannot cover, keep their unsmoothed values.

    Returns:
        dI/dV, whether smoothing was applied, and a note when it was not possible or
        no derivative could be computed.
    """
    plan = _plan(voltage, smooth)
    values: list[float | None] = list(current)
    return Conductance(_derivative(voltage, values, plan), plan.smoothed, plan.note)


def ideality_factor(
    voltage: list[float],
    current: list[float],
    smooth: bool,
    temperature_k: float = IDEALITY_TEMPERATURE_K,
) -> list[float | None]:
    """Ideality factor n(V) = (q/kT) · (d ln I / dV)^-1 of a forward-bias sweep.

    d ln I / dV is differentiated like dI/dV (same smoothing rules). n is None where
    I <= 0 (ln I does not exist), next to such points (the derivative needs them),
    and where d ln I / dV <= 0 (n would be negative or infinite).
    """
    ln_current = [math.log(i) if i > 0 else None for i in current]
    slopes = _derivative(voltage, ln_current, _plan(voltage, smooth))
    thermal_voltage = BOLTZMANN_J_PER_K * temperature_k / ELEMENTARY_CHARGE_C  # kT/q, V
    return [1 / (thermal_voltage * s) if s is not None and s > 0 else None for s in slopes]


def resolve_temperature_k(celsius: float | None = None, kelvin: float | None = None) -> float:
    """The measurement temperature in kelvin, from °C or K (22 °C when neither is given).

    Raises:
        IVFileError: Both units were given, or the temperature is outside 200-500 K.
    """
    if celsius is not None and kelvin is not None:
        raise IVFileError("Give the temperature in °C or in K, not both.")
    if celsius is None and kelvin is None:
        return IDEALITY_TEMPERATURE_K
    temperature_k = kelvin if kelvin is not None else celsius + ZERO_CELSIUS_K
    low, high = TEMPERATURE_RANGE_K
    # The tolerance accepts the limits typed in °C (e.g. -73.15 + 273.15 = 199.99999999999997).
    if not low - 1e-9 <= temperature_k <= high + 1e-9:
        raise IVFileError(
            f"Temperature must be between {low:g} K and {high:g} K "
            f"({low - ZERO_CELSIUS_K:g} °C to {high - ZERO_CELSIUS_K:g} °C)."
        )
    return temperature_k


def linear_fit(voltage: list[float], current: list[float], v_min: float, v_max: float) -> LinearFit:
    """Least-squares line I = m·V + b through the points with v_min <= V <= v_max.

    V_T is the line's x-intercept, -b/m. The fit line to draw runs from (V_T, 0)
    to (v_max, m·v_max + b).

    Raises:
        FitError: Fewer than 2 points in the region, a slope <= 0 (no turn-on), or
            an x-intercept outside the measured sweep (e.g. a fit of the noise floor).
    """
    xs = [v for v in voltage if v_min <= v <= v_max]
    ys = [i for v, i in zip(voltage, current, strict=True) if v_min <= v <= v_max]
    n = len(xs)
    if n < 2:
        raise FitError("The fit region needs at least 2 measured points.")
    x_mean = sum(xs) / n
    y_mean = sum(ys) / n
    sxx = sum((x - x_mean) ** 2 for x in xs)
    sxy = sum((x - x_mean) * (y - y_mean) for x, y in zip(xs, ys, strict=True))
    syy = sum((y - y_mean) ** 2 for y in ys)
    if sxx == 0:
        raise FitError("The fit region needs at least 2 measured points.")
    slope = sxy / sxx
    if slope <= 0 or syy == 0:
        raise FitError(
            "The fitted slope is not positive, so the line never crosses I = 0 on a "
            "rising curve: choose the first linear rise of the curve."
        )
    intercept = y_mean - slope * x_mean
    r_squared = sxy * sxy / (sxx * syy)
    vt = -intercept / slope
    if not voltage[0] <= vt <= voltage[-1]:
        raise FitError(
            f"The fitted line crosses I = 0 at {vt:.3g} V, outside the measured sweep: "
            "choose the first linear rise of the curve."
        )
    return LinearFit(
        v_min=v_min,
        v_max=v_max,
        points=n,
        slope=slope,
        intercept=intercept,
        r_squared=r_squared,
        threshold_voltage=vt,
        line_voltage=[vt, v_max],
        line_current=[0.0, slope * v_max + intercept],
    )


def iv_curve(
    filename: str,
    content: bytes,
    smooth: bool = True,
    fit_range: tuple[float, float] | None = None,
    ideality_min_v: float = IDEALITY_MIN_VOLTAGE_DEFAULT,
    temperature_k: float = IDEALITY_TEMPERATURE_K,
) -> IVCurve:
    """Read one I-V sweep (V1 in volts, I1 in amps) from an uploaded CSV.

    Only the V1 and I1 columns are used; R and the header are ignored. The LED
    diameter is taken from the filename. Nothing is stored. dI/dV is computed
    across the sweep. When a fit region is given, a straight line is fitted to the
    points inside it and V_T is the line's x-intercept.

    Args:
        filename: The uploaded file's name; it must end in .csv.
        content: The file's bytes, at most MAX_CSV_BYTES.
        smooth: Use the 5-point Savitzky-Golay derivative when possible.
        fit_range: (lower, upper) voltage limits of the linear fit, or None.
        ideality_min_v: The ideality factor is returned only from this voltage up;
            below it, n is null (the derivative still uses all measured points).
        temperature_k: Measurement temperature for n, in K (see resolve_temperature_k).

    Returns:
        The curve, with |I| (null where I is zero) for a log axis, dI/dV, and the
        fit and V_T when a region was given (or why the region gave no V_T).

    Raises:
        IVFileError: The file is not a .csv, too large, not text, or not an I/V export.
    """
    name = PurePosixPath(filename.replace("\\", "/")).name
    if not name.lower().endswith(".csv"):
        raise IVFileError("Only .csv files are accepted.")
    if len(content) > MAX_CSV_BYTES:
        raise IVFileError("The file is larger than 10 MB.", status_code=413)
    if not content.strip():
        raise IVFileError("The file is empty.")
    voltage, current = _read_columns(_decode(content))
    diameter = led_diameter_um(name)
    title = (
        f"{_number(diameter, 3)} µm diameter LED"
        if diameter is not None
        else "LED (diameter not found)"
    )
    g = conductance(voltage, current, smooth)
    fit: LinearFit | None = None
    fit_error: str | None = None
    if fit_range is not None:
        try:
            fit = linear_fit(voltage, current, *fit_range)
        except FitError as error:
            fit_error = str(error)
    if fit is not None:
        label = f"V_T = {fit.threshold_voltage:.3f} V"
    elif fit_error is not None:
        label = "V_T not found"
    else:
        label = "V_T: set a fit region"
    return IVCurve(
        filename=name,
        title=title,
        diameter_um=diameter,
        voltage=voltage,
        current=current,
        abs_current=[abs(i) if i != 0 else None for i in current],
        points=len(voltage),
        conductance=g.values,
        ideality_factor=[
            n if v >= ideality_min_v else None
            for v, n in zip(
                voltage, ideality_factor(voltage, current, smooth, temperature_k), strict=True
            )
        ],
        ideality_min_voltage=ideality_min_v,
        temperature_k=temperature_k,
        temperature_c=temperature_k - ZERO_CELSIUS_K,
        smoothed=g.smoothed,
        derivative_note=g.note,
        fit=fit,
        fit_error=fit_error,
        threshold_voltage=fit.threshold_voltage if fit is not None else None,
        threshold_label=label,
    )
