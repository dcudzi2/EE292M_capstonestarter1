"""Tests for dI/dV (with Savitzky-Golay smoothing) and V_T from a linear fit.

All curves are synthetic with known answers.
"""

import math

import pytest
from fastapi.testclient import TestClient

from app import pipeline
from app.api import app

client = TestClient(app)

STEP = 0.012
VOLTS = [round(k * STEP, 6) for k in range(0, 501)]  # 0 to 6 V, like the B1500A sweeps
TURN_ON = 2.7
SLOPE = 0.05  # A/V


def led(v: float) -> float:
    """Noise floor, then a straight line from V = 2.7 V, clamped at 0.1 A compliance."""
    return min(0.1, max(4.3e-10, SLOPE * (v - TURN_ON)))


def csv_bytes(volts: list[float], amps: list[float]) -> bytes:
    rows = ["DataName, V1, I1, R"]
    rows += [f"DataValue, {v}, {i}, 0" for v, i in zip(volts, amps, strict=True)]
    return ("\n".join(rows) + "\n").encode()


LED_CSV = csv_bytes(VOLTS, [led(v) for v in VOLTS])


# --- dI/dV --------------------------------------------------------------------------


@pytest.mark.parametrize(("smooth", "tolerance"), [(False, 0.01), (True, 0.03)])
def test_conductance_of_an_exponential(smooth: bool, tolerance: float):
    k = 20.0  # 1/V
    volts = [round(j * 0.01, 6) for j in range(200)]
    amps = [1e-12 * math.exp(k * v) for v in volts]
    result = pipeline.conductance(volts, amps, smooth=smooth)
    assert result.smoothed is smooth
    for i in range(2, 198):
        assert result.values[i] == pytest.approx(k * amps[i], rel=tolerance)


def test_raw_conductance_handles_uneven_steps():
    volts = [0, 0.1, 0.15, 0.3, 0.32, 0.5]
    amps = [v**2 for v in volts]  # the three-point formula is exact for a parabola
    result = pipeline.conductance(volts, amps, smooth=True)  # uneven: falls back to raw
    assert not result.smoothed
    assert "evenly spaced" in result.note
    for i in range(1, 5):
        assert result.values[i] == pytest.approx(2 * volts[i])


@pytest.mark.parametrize(
    "volts",
    [[0, 1, 1, 2], [0, 1, 0.5, 2], [3, 2, 1, 0], [0, 1]],
    ids=["repeat", "back-step", "down-sweep", "too-few"],
)
def test_no_conductance_without_strictly_increasing_voltage(volts: list[float]):
    result = pipeline.conductance(volts, [1e-9] * len(volts), smooth=False)
    assert result.values == [None] * len(volts)
    assert result.note


def test_second_derivative_is_gone():
    curve = pipeline.iv_curve("x.csv", LED_CSV)
    assert not hasattr(curve, "second_derivative")
    assert "second_derivative" not in curve.model_dump()


# --- linear fit and V_T ------------------------------------------------------------------


def test_fit_of_the_linear_region_gives_the_x_intercept():
    curve = pipeline.iv_curve("x.csv", LED_CSV, fit_range=(3.0, 3.8))
    fit = curve.fit
    assert fit.slope == pytest.approx(SLOPE)
    assert fit.intercept == pytest.approx(-SLOPE * TURN_ON)
    assert fit.r_squared == pytest.approx(1.0)
    assert fit.threshold_voltage == pytest.approx(TURN_ON)
    assert curve.threshold_voltage == pytest.approx(TURN_ON)
    assert curve.threshold_label == "V_T = 2.700 V"
    assert curve.fit_error is None


def test_fit_uses_only_points_inside_the_region_inclusive():
    fit = pipeline.linear_fit(VOLTS, [led(v) for v in VOLTS], 3.0, 3.6)
    assert fit.points == sum(1 for v in VOLTS if 3.0 <= v <= 3.6)
    assert fit.v_min == 3.0
    assert fit.v_max == 3.6


def test_fit_line_runs_from_v_t_on_the_axis_to_the_upper_limit():
    fit = pipeline.linear_fit(VOLTS, [led(v) for v in VOLTS], 3.0, 3.8)
    assert fit.line_voltage == pytest.approx([TURN_ON, 3.8])
    assert fit.line_current == pytest.approx([0.0, SLOPE * (3.8 - TURN_ON)])


def test_noisy_line_still_gives_v_t_close_to_the_truth():
    amps = [led(v) + (1e-4 if k % 2 else -1e-4) for k, v in enumerate(VOLTS)]
    fit = pipeline.linear_fit(VOLTS, amps, 3.0, 3.8)
    assert fit.threshold_voltage == pytest.approx(TURN_ON, abs=0.005)
    assert 0.99 < fit.r_squared < 1.0


def test_a_region_reaching_into_compliance_bends_the_fit():
    # Including the clamped points lowers the slope and moves V_T: the region matters.
    good = pipeline.linear_fit(VOLTS, [led(v) for v in VOLTS], 3.0, 4.6)
    bad = pipeline.linear_fit(VOLTS, [led(v) for v in VOLTS], 3.0, 6.0)
    assert good.threshold_voltage == pytest.approx(TURN_ON)
    assert bad.slope < good.slope
    assert bad.threshold_voltage != pytest.approx(TURN_ON, abs=0.05)


@pytest.mark.parametrize(
    ("fit_range", "message"),
    [
        ((3.0, 3.005), "at least 2 measured points"),  # only one point inside
        ((7.0, 8.0), "at least 2 measured points"),  # outside the sweep
        ((0.5, 1.5), "slope"),  # flat noise floor: no turn-on
        ((5.2, 6.0), "slope"),  # flat compliance
    ],
)
def test_unusable_regions_are_explained(fit_range: tuple[float, float], message: str):
    curve = pipeline.iv_curve("x.csv", LED_CSV, fit_range=fit_range)
    assert message in curve.fit_error
    assert curve.threshold_voltage is None
    assert curve.threshold_label == "V_T not found"


def test_no_region_means_no_fit_yet():
    curve = pipeline.iv_curve("x.csv", LED_CSV)
    assert curve.fit is None
    assert curve.fit_error is None
    assert curve.threshold_voltage is None
    assert curve.threshold_label == "V_T: set a fit region"


def test_there_is_no_range_warning_any_more():
    curve = pipeline.iv_curve("x.csv", LED_CSV, fit_range=(3.0, 3.8))
    assert "threshold_warning" not in curve.model_dump()


# --- API -------------------------------------------------------------------------------


def upload(data: dict | None = None):
    files = {"file": ("100um.csv", LED_CSV, "text/csv")}
    return client.post("/api/iv/curve", files=files, data=data or {})


def test_api_fits_the_requested_region():
    body = upload({"fit_min": "3.0", "fit_max": "3.8"}).json()
    assert body["threshold_label"] == "V_T = 2.700 V"
    assert body["fit"]["points"] > 0


def test_api_smooths_by_default_and_can_turn_it_off():
    on = upload().json()
    off = upload({"smooth": "false"}).json()
    assert on["smoothed"] is True
    assert off["smoothed"] is False


@pytest.mark.parametrize(
    ("data", "message"),
    [
        ({"fit_min": "3.0"}, "both"),
        ({"fit_max": "3.0"}, "both"),
        ({"fit_min": "3.5", "fit_max": "3.0"}, "lower"),
        ({"fit_min": "3.0", "fit_max": "3.0"}, "lower"),
        ({"fit_min": "abc", "fit_max": "3.0"}, "fit_min"),
        ({"fit_min": "nan", "fit_max": "3.0"}, "fit_min"),
    ],
)
def test_api_rejects_bad_regions_with_one_plain_message(data: dict, message: str):
    response = upload(data)
    assert response.status_code == 422
    assert message in response.json()["detail"]


def test_an_intercept_outside_the_measured_sweep_is_refused():
    # A nearly flat noise floor with a tiny upward drift crosses zero far below 0 V.
    amps = [4.3e-10 + 1e-11 * v for v in VOLTS]
    curve = pipeline.iv_curve("x.csv", csv_bytes(VOLTS, amps), fit_range=(0.5, 1.5))
    assert curve.threshold_voltage is None
    assert "outside the measured sweep" in curve.fit_error
