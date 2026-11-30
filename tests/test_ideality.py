"""Tests for the ideality factor n(V) = (q/kT) · (d ln I / dV)^-1.

All curves are synthetic ideal diodes with a known n.
"""

import math

import pytest
from fastapi.testclient import TestClient

from app import pipeline
from app.api import app

client = TestClient(app)

Q = 1.602176634e-19  # C, exact (SI 2019)
K_B = 1.380649e-23  # J/K, exact (SI 2019)
T_22C = 295.15  # K
VOLTS = [round(k * 0.012, 6) for k in range(0, 251)]  # 0 to 3 V


def diode(v: float, n: float, temperature_k: float = T_22C, i0: float = 1e-20) -> float:
    return i0 * math.exp(v * Q / (n * K_B * temperature_k))


def csv_bytes(volts: list[float], amps: list[float]) -> bytes:
    rows = ["DataName, V1, I1, R"]
    rows += [f"DataValue, {v}, {i}, 0" for v, i in zip(volts, amps, strict=True)]
    return ("\n".join(rows) + "\n").encode()


def test_room_temperature_is_22_celsius():
    assert pytest.approx(T_22C) == pipeline.IDEALITY_TEMPERATURE_K


@pytest.mark.parametrize("smooth", [False, True])
@pytest.mark.parametrize("n", [1.0, 1.5, 2.0])
def test_ideal_diode_gives_back_its_ideality_factor(n: float, smooth: bool):
    amps = [diode(v, n) for v in VOLTS]
    values = pipeline.ideality_factor(VOLTS, amps, smooth=smooth)
    assert len(values) == len(VOLTS)
    assert all(x == pytest.approx(n, rel=1e-6) for x in values)


def test_temperature_enters_as_q_over_kt():
    amps = [diode(v, 1.0, temperature_k=350.0) for v in VOLTS]
    # Measured at 350 K but evaluated at 295.15 K: n appears scaled by 350 / 295.15.
    values = pipeline.ideality_factor(VOLTS, amps, smooth=False)
    assert values[100] == pytest.approx(350.0 / T_22C, rel=1e-6)
    assert pipeline.ideality_factor(VOLTS, amps, smooth=False, temperature_k=350.0)[
        100
    ] == pytest.approx(1.0, rel=1e-6)


def test_zero_and_negative_currents_and_their_neighbours_are_blank():
    amps = [diode(v, 1.5) for v in VOLTS]
    amps[50] = 0.0
    amps[120] = -1e-9
    values = pipeline.ideality_factor(VOLTS, amps, smooth=False)
    for k in (49, 50, 51, 119, 120, 121):
        assert values[k] is None
    assert values[48] == pytest.approx(1.5, rel=1e-6)
    assert values[122] == pytest.approx(1.5, rel=1e-6)


def test_smoothing_needs_a_whole_positive_window_and_falls_back_to_raw():
    amps = [diode(v, 1.5) for v in VOLTS]
    amps[50] = 0.0
    values = pipeline.ideality_factor(VOLTS, amps, smooth=True)
    # Points 48 and 52 have a 5-point window touching index 50 but a clean 3-point one.
    assert values[48] == pytest.approx(1.5, rel=1e-6)
    assert values[52] == pytest.approx(1.5, rel=1e-6)
    assert values[50] is None


@pytest.mark.parametrize(
    "amps",
    [[4.3e-10] * len(VOLTS), [1e-3 - 1e-6 * k for k in range(len(VOLTS))]],
    ids=["flat noise floor", "falling current"],
)
def test_no_ideality_factor_where_ln_i_does_not_rise(amps: list[float]):
    assert pipeline.ideality_factor(VOLTS, amps, smooth=False) == [None] * len(VOLTS)


def test_non_monotonic_voltage_gives_no_ideality_factor():
    volts = [0, 0.1, 0.05, 0.2]
    assert pipeline.ideality_factor(volts, [1e-9, 2e-9, 3e-9, 4e-9], smooth=False) == [None] * 4


def test_curve_and_api_carry_the_ideality_factor():
    content = csv_bytes(VOLTS, [diode(v, 1.8) for v in VOLTS])
    curve = pipeline.iv_curve("x.csv", content)
    assert curve.temperature_k == pytest.approx(T_22C)
    assert curve.ideality_factor[200] == pytest.approx(1.8, rel=1e-6)
    body = client.post("/api/iv/curve", files={"file": ("x.csv", content, "text/csv")}).json()
    assert body["ideality_factor"][200] == pytest.approx(1.8, rel=1e-6)
    assert body["temperature_k"] == pytest.approx(T_22C)


def test_conductance_is_unchanged_by_the_refactor():
    k = 20.0
    volts = [round(j * 0.01, 6) for j in range(200)]
    amps = [1e-12 * math.exp(k * v) for v in volts]
    g = pipeline.conductance(volts, amps, smooth=False).values
    assert g[0] == pytest.approx((amps[1] - amps[0]) / 0.01)  # one-sided at the ends
    assert g[100] == pytest.approx(k * amps[100], rel=0.01)


# --- start voltage ----------------------------------------------------------------------

N_CSV = csv_bytes(VOLTS, [diode(v, 1.8) for v in VOLTS])


def upload(data: dict | None = None):
    return client.post(
        "/api/iv/curve", files={"file": ("x.csv", N_CSV, "text/csv")}, data=data or {}
    )


def test_ideality_factor_starts_at_2_volts_by_default():
    curve = pipeline.iv_curve("x.csv", N_CSV)
    assert curve.ideality_min_voltage == 2.0
    for v, n in zip(curve.voltage, curve.ideality_factor, strict=True):
        if v < 2.0:
            assert n is None
        else:
            assert n == pytest.approx(1.8, rel=1e-6)


def test_first_included_point_uses_its_measured_neighbours():
    # 2.004 V is the first point >= 2 V; its stencil reaches 1.992 V, which is excluded
    # from the plot but still measured, so n there is as accurate as anywhere else.
    curve = pipeline.iv_curve("x.csv", N_CSV)
    first = next(k for k, v in enumerate(curve.voltage) if v >= 2.0)
    assert curve.ideality_factor[first] == pytest.approx(1.8, rel=1e-6)
    assert curve.ideality_factor[first - 1] is None


@pytest.mark.parametrize("start", [0.5, 2.5, 10.0])
def test_custom_start_voltage(start: float):
    curve = pipeline.iv_curve("x.csv", N_CSV, ideality_min_v=start)
    assert curve.ideality_min_voltage == start
    shown = [v for v, n in zip(curve.voltage, curve.ideality_factor, strict=True) if n is not None]
    assert all(v >= start for v in shown)
    assert (min(shown) if shown else None) == (min((v for v in VOLTS if v >= start), default=None))


def test_api_takes_the_start_voltage():
    body = upload({"ideality_min_v": "2.5"}).json()
    assert body["ideality_min_voltage"] == 2.5
    assert body["ideality_factor"][round(2.4 / 0.012)] is None
    assert body["ideality_factor"][round(2.604 / 0.012)] == pytest.approx(1.8, rel=1e-6)
    assert upload().json()["ideality_min_voltage"] == 2.0


@pytest.mark.parametrize("value", ["abc", "nan", "inf", "-inf"])
def test_api_rejects_a_bad_start_voltage(value: str):
    response = upload({"ideality_min_v": value})
    assert response.status_code == 422
    assert "ideality_min_v" in response.json()["detail"]


# --- temperature ------------------------------------------------------------------------

HOT_K = 350.0
HOT_CSV = csv_bytes(VOLTS, [diode(v, 1.8, temperature_k=HOT_K) for v in VOLTS])
INDEX_2_4V = round(2.4 / 0.012)


def upload_hot(data: dict):
    return client.post("/api/iv/curve", files={"file": ("x.csv", HOT_CSV, "text/csv")}, data=data)


def test_default_temperature_is_reported_in_both_units():
    curve = pipeline.iv_curve("x.csv", N_CSV)
    assert curve.temperature_k == pytest.approx(295.15)
    assert curve.temperature_c == pytest.approx(22.0)


@pytest.mark.parametrize(
    ("celsius", "kelvin"), [(-73.15, 200.0), (0.0, 273.15), (22.0, 295.15), (226.85, 500.0)]
)
def test_celsius_and_kelvin_convert(celsius: float, kelvin: float):
    assert pipeline.resolve_temperature_k(celsius=celsius) == pytest.approx(kelvin)
    assert pipeline.resolve_temperature_k(kelvin=kelvin) == pytest.approx(kelvin)


def test_chosen_temperature_gives_back_the_true_n():
    curve = pipeline.iv_curve("x.csv", HOT_CSV, temperature_k=HOT_K)
    assert curve.ideality_factor[INDEX_2_4V] == pytest.approx(1.8, rel=1e-6)
    assert curve.temperature_c == pytest.approx(HOT_K - 273.15)


@pytest.mark.parametrize(
    "data", [{"temperature_k": str(HOT_K)}, {"temperature_c": str(HOT_K - 273.15)}]
)
def test_api_takes_temperature_in_either_unit(data: dict):
    body = upload_hot(data).json()
    assert body["ideality_factor"][INDEX_2_4V] == pytest.approx(1.8, rel=1e-6)
    assert body["temperature_k"] == pytest.approx(HOT_K)
    assert body["temperature_c"] == pytest.approx(HOT_K - 273.15)


@pytest.mark.parametrize(
    ("data", "message"),
    [
        ({"temperature_k": "350", "temperature_c": "76.85"}, "not both"),
        ({"temperature_k": "199.9"}, "between 200 K and 500 K"),
        ({"temperature_k": "500.1"}, "between 200 K and 500 K"),
        ({"temperature_c": "-80"}, "between 200 K and 500 K"),
        ({"temperature_c": "300"}, "between 200 K and 500 K"),
        ({"temperature_k": "nan"}, "temperature_k"),
        ({"temperature_c": "abc"}, "temperature_c"),
    ],
)
def test_api_rejects_bad_temperatures(data: dict, message: str):
    response = upload_hot(data)
    assert response.status_code == 422
    assert message in response.json()["detail"]
