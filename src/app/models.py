"""Typed request and response models for the LED stack API.

A stack is an ordered list of layers, bottom (substrate) first. Every input is
validated here, at the API boundary, before the pipeline sees it.
"""

from enum import StrEnum
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

HexColor = Annotated[str, Field(pattern=r"^#[0-9a-fA-F]{6}$")]
LayerId = Annotated[str, Field(min_length=1, max_length=40, pattern=r"^[A-Za-z0-9_-]+$")]
Title = Annotated[str, Field(max_length=60)]
# Element symbols or short names such as Mg, Si, Zn, Ge.
Dopant = Annotated[str, Field(min_length=1, max_length=10, pattern=r"^[A-Za-z][A-Za-z0-9]*$")]
CustomMaterial = Annotated[str, Field(max_length=40)]

MAX_LAYERS = 40
MAX_PERIODS = 20
MAX_THICKNESS_NM = 5_000_000.0  # 5 mm: thicker than any realistic substrate.
MIN_CONCENTRATION_CM3 = 1e14
MAX_CONCENTRATION_CM3 = 1e22


class LengthUnit(StrEnum):
    """Unit a thickness is entered and labelled in."""

    NM = "nm"
    UM = "um"


NM_PER_UNIT: dict[LengthUnit, float] = {LengthUnit.NM: 1.0, LengthUnit.UM: 1000.0}


class Material(StrEnum):
    """Material families a layer can be made of."""

    SAPPHIRE = "sapphire"
    SI = "Si"
    SIC = "SiC"
    GAN = "GaN"
    ALN = "AlN"
    INGAN = "InGaN"
    ALGAN = "AlGaN"
    ITO = "ITO"
    SIO2 = "SiO2"
    OTHER = "other"


class Doping(StrEnum):
    """Doping prefix shown before a semiconductor formula."""

    NONE = "none"
    U = "u"
    N = "n"
    P = "p"


# Ternary alloys need a composition x; the value is the fraction of this element.
COMPOSITION_ELEMENT: dict[Material, str] = {Material.INGAN: "In", Material.ALGAN: "Al"}
DOPABLE: frozenset[Material] = frozenset(
    {
        Material.GAN,
        Material.ALN,
        Material.INGAN,
        Material.ALGAN,
        Material.SI,
        Material.SIC,
        Material.OTHER,  # a custom material may be a doped semiconductor
    }
)
SUBSTRATE_MATERIALS: frozenset[Material] = frozenset(
    {Material.SAPPHIRE, Material.SI, Material.SIC, Material.GAN, Material.ALN}
)


class _Strict(BaseModel):
    """Base model that rejects unknown fields."""

    model_config = ConfigDict(extra="forbid")


class Film(_Strict):
    """One uniform film: material, optional composition and doping, thickness."""

    material: Material
    custom_material: CustomMaterial | None = Field(
        default=None, description="Material name; required for, and only for, material 'other'."
    )
    composition: float | None = Field(
        default=None, ge=0, le=1, description="In fraction for InGaN, Al fraction for AlGaN."
    )
    doping: Doping = Doping.NONE
    dopant: Dopant | None = Field(default=None, description="Dopant species; n- or p-type only.")
    concentration: float | None = Field(
        default=None,
        ge=MIN_CONCENTRATION_CM3,
        le=MAX_CONCENTRATION_CM3,
        description="Dopant concentration in cm⁻³; n- or p-type only.",
    )
    thickness: float = Field(gt=0, description="Thickness in `unit`.")
    unit: LengthUnit = LengthUnit.NM
    color: HexColor | None = Field(
        default=None, description="Custom fill colour; null uses the material default."
    )

    @model_validator(mode="after")
    def _check_consistent(self) -> Self:
        if self.material in COMPOSITION_ELEMENT:
            if self.composition is None:
                element = COMPOSITION_ELEMENT[self.material]
                raise ValueError(f"{self.material} needs a composition (the {element} fraction x)")
        elif self.composition is not None:
            raise ValueError(f"{self.material} takes no composition")
        if self.material is Material.OTHER:
            if not (self.custom_material and self.custom_material.strip()):
                raise ValueError("name the material (material 'other' needs a name)")
        elif self.custom_material is not None:
            raise ValueError("only material 'other' takes a custom name")
        if self.doping is not Doping.NONE and self.material not in DOPABLE:
            raise ValueError(f"{self.material} cannot be doped")
        if self.doping not in (Doping.N, Doping.P) and (
            self.dopant is not None or self.concentration is not None
        ):
            raise ValueError("a dopant and concentration need n- or p-type doping")
        if self.thickness * NM_PER_UNIT[self.unit] > MAX_THICKNESS_NM:
            raise ValueError("thickness must be at most 5 mm")
        return self


class SubstrateLayer(_Strict):
    """The substrate, always the bottom layer."""

    kind: Literal["substrate"]
    id: LayerId
    title: Title = ""
    film: Film

    @model_validator(mode="after")
    def _check_material(self) -> Self:
        if self.film.material not in SUBSTRATE_MATERIALS:
            raise ValueError(f"{self.film.material} is not a substrate material")
        return self


class FilmLayer(_Strict):
    """A single epitaxial or deposited film (buffer, contact, EBL, custom...)."""

    kind: Literal["film"]
    id: LayerId
    title: Title = ""
    film: Film


class QuantumWellLayer(_Strict):
    """A multiple-quantum-well region: `periods` wells separated by barriers.

    There is a barrier between each pair of wells, plus an optional cap barrier
    below the bottom well and above the top well.
    """

    kind: Literal["mqw"]
    id: LayerId
    title: Title = ""
    periods: int = Field(ge=1, le=MAX_PERIODS)
    well: Film
    barrier: Film
    bottom_barrier: bool = Field(default=True, description="Cap barrier below the bottom well.")
    top_barrier: bool = Field(default=True, description="Cap barrier above the top well.")

    @property
    def barrier_count(self) -> int:
        """Number of barriers: one between each pair of wells, plus each cap."""
        return self.periods - 1 + int(self.bottom_barrier) + int(self.top_barrier)


Layer = Annotated[SubstrateLayer | FilmLayer | QuantumWellLayer, Field(discriminator="kind")]


class Stack(_Strict):
    """A full LED stack, listed bottom (substrate) to top."""

    layers: list[Layer] = Field(min_length=1, max_length=MAX_LAYERS)

    @model_validator(mode="after")
    def _check_order(self) -> Self:
        if not isinstance(self.layers[0], SubstrateLayer):
            raise ValueError("the bottom layer must be the substrate")
        if any(isinstance(layer, SubstrateLayer) for layer in self.layers[1:]):
            raise ValueError("a stack has exactly one substrate")
        ids = [layer.id for layer in self.layers]
        if len(set(ids)) != len(ids):
            raise ValueError("layer ids must be unique")
        return self


class TextPart(BaseModel):
    """A run of label text; `sub` marks a subscript (e.g. a composition)."""

    text: str
    sub: bool = False


class Block(BaseModel):
    """One rectangle of the diagram, in diagram units, y measured from the top."""

    layer_id: str
    role: Literal["substrate", "film", "well", "barrier"]
    y: float
    height: float
    fill: str
    text_color: str
    title: str
    formula: list[TextPart]
    thickness_label: str
    doping_label: str = Field(description="Dopant and concentration, e.g. 'Mg: 2×10¹⁹ cm⁻³'.")
    labelled: bool = Field(description="False for the thin stripes inside a quantum-well group.")


class Group(BaseModel):
    """A quantum-well region, labelled as one bracket beside its stripes."""

    layer_id: str
    y: float
    height: float
    title: str
    formula: list[TextPart]
    thickness_label: str
    doping_label: str = Field(description="Dopants of the wells and/or barriers, if any.")


class StackLayout(BaseModel):
    """Everything the page needs to draw a stack. Not to scale."""

    width: float
    height: float
    blocks: list[Block] = Field(description="Top to bottom.")
    groups: list[Group]
    epi_thickness_nm: float = Field(description="Total thickness above the substrate.")
    epi_thickness_label: str
    total_thickness_nm: float
    total_thickness_label: str


class MaterialInfo(BaseModel):
    """What the page needs to offer a material in its menus."""

    value: Material
    label: str
    composition_element: str | None
    dopable: bool
    substrate: bool


class Presets(BaseModel):
    """Menu contents and the stack the page starts with."""

    materials: list[MaterialInfo]
    dopings: list[Doping]
    units: list[LengthUnit]
    max_periods: int
    default_stack: Stack


class LinearFit(BaseModel):
    """A least-squares line I = slope·V + intercept over a chosen voltage region."""

    v_min: float = Field(description="Lower voltage limit of the fit region, in V.")
    v_max: float = Field(description="Upper voltage limit of the fit region, in V.")
    points: int = Field(description="Measured points inside the region (limits included).")
    slope: float = Field(description="In A/V.")
    intercept: float = Field(description="Current at V = 0 of the fitted line, in A.")
    r_squared: float
    threshold_voltage: float = Field(description="V_T: the line's x-intercept, in V.")
    line_voltage: list[float] = Field(description="Fit line to draw: from V_T to v_max, in V.")
    line_current: list[float] = Field(description="Fit line to draw: 0 A, then I at v_max.")


class IVCurve(BaseModel):
    """One I-V sweep read from an uploaded CSV, ready to plot."""

    filename: str
    title: str = Field(description="Plot title, e.g. '100 µm diameter LED'.")
    diameter_um: float | None = Field(description="LED diameter from the filename, in µm.")
    voltage: list[float] = Field(description="V1, in volts.")
    current: list[float] = Field(description="I1, in amps.")
    abs_current: list[float | None] = Field(
        description="|I1| in amps for a log axis; null where the current is exactly zero."
    )
    points: int
    conductance: list[float | None] = Field(
        description="dI/dV (conductance g) in A/V; null where it cannot be computed."
    )
    ideality_factor: list[float | None] = Field(
        description="n(V) = (q/kT)·(d ln I/dV)^-1, unitless; null where I <= 0 (or next to "
        "such a point) and where d ln I/dV <= 0."
    )
    ideality_min_voltage: float = Field(
        description="n is returned only from this voltage up (V); null below it."
    )
    temperature_k: float = Field(description="Temperature used for n, in K (default 295.15).")
    temperature_c: float = Field(description="The same temperature in °C (default 22).")
    smoothed: bool = Field(
        description="True if 5-point Savitzky-Golay derivatives (dI/dV, d ln I/dV) were used."
    )
    derivative_note: str | None = Field(
        description="Why derivatives are missing or unsmoothed, if they are."
    )
    fit: LinearFit | None = Field(description="The linear fit, when a region was given.")
    fit_error: str | None = Field(description="Why the given region gave no V_T, if it did not.")
    threshold_voltage: float | None = Field(
        description="V_T: x-intercept of the linear fit, in V; null without a usable fit."
    )
    threshold_label: str = Field(
        description="'V_T = 2.700 V', 'V_T not found' or 'V_T: set a fit region'."
    )
