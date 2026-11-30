"""Tests for dI/dV, d²I/dV², Savitzky-Golay smoothing and the threshold voltage.

All curves are synthetic with known analytic answers.
"""

import math

import pytest
from fastapi.testclient import TestClient

from app import pipeline
from app.api import app

client = TestClient(app)

STEP = 0.01
VOLTS = [round(k * STEP, 10) for k in range(0, 601)]  # 0 to 6 V


def logistic(v: float, centre: float = 2.6, width: float = 0.1) -> float:
    return 0.1 / (1 + math.exp(-(v - centre) / width))


def logistic_vt(centre: float = 2.6, width: float = 0.1) -> float:
    """Where d²/dV² of a logistic peaks: centre - width * ln(2 + sqrt(3))."""
    return centre - width * math.log(2 + math.sqrt(3))


def csv_bytes(volts: list[float], amps: list[float]) -> bytes:
    rows = ["DataName, V1, I1, R"]
    rows += [f"DataValue, {v}, {i}, 0" for v, i in zip(volts, amps, strict=True)]
    return ("\n".join(rows) + "\n").encode()


# --- derivatives ------------------------------------------------------------------


@pytest.mark.parametrize(("smooth", "tolerance"), [(False, 0.01), (True, 0.03)])
def test_derivatives_of_an_exponential(smooth: bool, tolerance: float):
    k = 20.0  # 1/V, so the step is 0.2 decay lengths
    amps = [1e-12 * math.exp(k * v) for v in VOLTS[:200]]
    result = pipeline.derivatives(VOLTS[:200], amps, smooth=smooth)
    for i in range(2, 198):
        assert result.conductance[i] == pytest.approx(k * amps[i], rel=tolerance)
        assert result.second_derivative[i] == pytest.approx(k * k * amps[i], rel=tolerance)


def test_raw_derivatives_handle_uneven_steps():
    volts = [0, 0.1, 0.15, 0.3, 0.32, 0.5]
    amps = [v**2 for v in volts]  # exact for 3-point formulas on a parabola
    result = pipeline.derivatives(volts, amps, smooth=True)  # uneven: falls back to raw
    assert not result.smoothed
    assert "evenly spaced" in result.note
    for i in range(1, 5):
        assert result.conductance[i] == pytest.approx(2 * volts[i])
        assert result.second_derivative[i] == pytest.approx(2)
    assert result.second_derivative[0] is None
    assert result.second_derivative[-1] is None


@pytest.mark.parametrize(
    "volts",
    [[0, 1, 1, 2], [0, 1, 0.5, 2], [3, 2, 1, 0], [0, 1]],
    ids=["repeat", "back-step", "down-sweep", "too-few"],
)
def test_no_derivatives_without_strictly_increasing_voltage(volts: list[float]):
    result = pipeline.derivatives(volts, [1e-9] * len(volts), smooth=False)
    assert result.conductance == [None] * len(volts)
    assert result.second_derivative == [None] * len(volts)
    assert result.note


# --- threshold voltage -------------------------------------------------------------


@pytest.mark.parametrize("smooth", [False, True])
def test_threshold_is_the_peak_of_the_second_derivative(smooth: bool):
    curve = pipeline.iv_curve("100um.csv", csv_bytes(VOLTS, [logistic(v) for v in VOLTS]), smooth)
    assert curve.threshold_voltage == pytest.approx(logistic_vt(), abs=STEP)
    assert curve.threshold_label == f"V_T = {curve.threshold_voltage:.3f} V"
    assert curve.threshold_warning is None
    index = curve.threshold_index
    assert curve.voltage[index] == curve.threshold_voltage
    assert curve.threshold_current == curve.current[index]


def test_noise_floor_maxima_are_skipped():
    # Alternating ±1 µA noise gives point-to-point maxima of d²I/dV² everywhere,
    # including on the rising edge where they clear the 10% bar. Noise may move
    # V_T by a step or two around the true peak, but not onto the rising edge.
    amps = [logistic(v) + (1e-6 if k % 2 else -1e-6) for k, v in enumerate(VOLTS)]
    curve = pipeline.iv_curve("x.csv", csv_bytes(VOLTS, amps), smooth=False)
    assert curve.threshold_voltage == pytest.approx(logistic_vt(), abs=2 * STEP)


def test_first_qualifying_peak_wins_over_a_larger_later_spike():
    # A turn-on at 2.6 V, then a sharper rise (like a compliance kink) at 4.5 V whose
    # d²I/dV² peak is 4x larger; the first peak still clears 10% of it.
    amps = [logistic(v) + logistic(v, centre=4.5, width=0.05) for v in VOLTS]
    curve = pipeline.iv_curve("x.csv", csv_bytes(VOLTS, amps), smooth=False)
    assert curve.threshold_voltage == pytest.approx(logistic_vt(), abs=STEP)


@pytest.mark.parametrize(("centre", "warned"), [(1.2, True), (4.2, True), (2.6, False)])
def test_warning_outside_the_expected_range(centre: float, warned: bool):
    amps = [logistic(v, centre=centre) for v in VOLTS]
    curve = pipeline.iv_curve("x.csv", csv_bytes(VOLTS, amps), smooth=False)
    if warned:
        assert curve.threshold_warning == (
            "The calculated threshold voltage from the derivative method may not be "
            "accurate due to spikes."
        )
    else:
        assert curve.threshold_warning is None


def test_no_threshold_when_the_second_derivative_never_rises():
    amps = [1e-3 * v for v in VOLTS]  # a resistor: d²I/dV² is zero everywhere
    curve = pipeline.iv_curve("x.csv", csv_bytes(VOLTS, amps), smooth=False)
    assert curve.threshold_voltage is None
    assert curve.threshold_index is None
    assert curve.threshold_label == "V_T not found"


# --- API -------------------------------------------------------------------------------


def upload(content: bytes, smooth: str | None = None):
    data = {} if smooth is None else {"smooth": smooth}
    files = {"file": ("100um.csv", content, "text/csv")}
    return client.post("/api/iv/curve", files=files, data=data)


def test_api_smooths_by_default_and_can_turn_it_off():
    content = csv_bytes(VOLTS, [logistic(v) for v in VOLTS])
    on = upload(content).json()
    off = upload(content, smooth="false").json()
    assert on["smoothed"] is True
    assert off["smoothed"] is False
    assert on["conductance"] != off["conductance"]
    assert on["threshold_label"].startswith("V_T = ")
