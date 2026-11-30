"""Tests for the I-V curve pipeline and upload endpoint.

The fixture is a small synthetic file in the Keysight B1500A export format,
not real measurement data.
"""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import pipeline
from app.api import app

SAMPLE = (Path(__file__).parent / "fixtures" / "b1500_iv_sample.csv").read_bytes()
SAMPLE_NAME = "100um 6Vsweep device-LED 3V IV Sweep-9_29_2026.csv"

client = TestClient(app)


def upload(content: bytes = SAMPLE, filename: str = SAMPLE_NAME, mime: str = "text/csv"):
    return client.post("/api/iv/curve", files={"file": (filename, content, mime)})


# --- parsing --------------------------------------------------------------------


def test_reads_voltage_and_current_and_ignores_resistance():
    curve = pipeline.iv_curve(SAMPLE_NAME, SAMPLE)
    assert curve.voltage == [-1, 0, 1, 2, 2.5, 3]
    assert curve.current == pytest.approx([-2e-10, 0, 4.3e-10, 1.04e-9, 3.2563e-7, 2.98784e-5])
    assert curve.points == 6


def test_log_current_is_absolute_and_drops_zero():
    curve = pipeline.iv_curve(SAMPLE_NAME, SAMPLE)
    assert curve.abs_current[0] == pytest.approx(2e-10)
    assert curve.abs_current[1] is None
    assert curve.abs_current[2:] == pytest.approx(curve.current[2:])


def test_columns_are_found_by_name_not_position():
    swapped = SAMPLE.replace(b"DataName, V1, I1, R", b"DataName, R, I1, V1")
    curve = pipeline.iv_curve(SAMPLE_NAME, swapped)
    assert curve.voltage[0] == 5_000_000_000  # what was R is now read as V1
    assert curve.current[0] == pytest.approx(-2e-10)


def test_windows_line_endings_and_bom_are_accepted():
    curve = pipeline.iv_curve(SAMPLE_NAME, b"\xef\xbb\xbf" + SAMPLE.replace(b"\n", b"\r\n"))
    assert curve.points == 6


# --- diameter in the title --------------------------------------------------------


@pytest.mark.parametrize(
    ("filename", "diameter", "title"),
    [
        ("100um 6Vsweep jacksonDevice-LED.csv", 100, "100 µm diameter LED"),
        ("device_50um_2.csv", 50, "50 µm diameter LED"),
        ("25UM-sweep.csv", 25, "25 µm diameter LED"),
        ("5um.csv", 5, "5 µm diameter LED"),
        ("2.5 um sweep.csv", 2.5, "2.5 µm diameter LED"),
        ("LED 3V IV Sweep.csv", None, "LED (diameter not found)"),
    ],
)
def test_diameter_comes_from_the_filename(filename: str, diameter: float | None, title: str):
    curve = pipeline.iv_curve(filename, SAMPLE)
    assert curve.diameter_um == diameter
    assert curve.title == title


def test_filename_without_diameter_does_not_match_drum_or_sum():
    assert pipeline.iv_curve("drum sum.csv", SAMPLE).diameter_um is None


# --- rejection ----------------------------------------------------------------------


@pytest.mark.parametrize("filename", ["data.xlsx", "data.xls", "plot.png", "data.csv.exe", "data"])
def test_only_csv_filenames_are_accepted(filename: str):
    with pytest.raises(pipeline.IVFileError, match=r"\.csv"):
        pipeline.iv_curve(filename, SAMPLE)


@pytest.mark.parametrize(
    ("content", "message"),
    [
        (b"PK\x03\x04\x00\x00binary zip (an .xlsx)", "text"),
        (b"\xff\xfe\x00\x00", "text"),
        (b"", "empty"),
        (b"DataValue, 1, 2, 3\n", "DataName"),
        (b"DataName, V1, R\nDataValue, 1, 2\n", "I1"),
        (b"DataName, V1, I1, R\n", "no data"),
        (b"DataName, V1, I1, R\nDataValue, 1, abc, 3\n", "line 2"),
        (b"DataName, V1, I1, R\nDataValue, 1, nan, 3\n", "line 2"),
        (b"DataName, V1, I1, R\nDataValue, 1\n", "line 2"),
    ],
)
def test_malformed_files_are_explained(content: bytes, message: str):
    with pytest.raises(pipeline.IVFileError, match=message):
        pipeline.iv_curve("x.csv", content)


# --- API ------------------------------------------------------------------------------


def test_upload_returns_the_curve():
    response = upload()
    assert response.status_code == 200
    body = response.json()
    assert body["title"] == "100 µm diameter LED"
    assert body["voltage"][-1] == 3
    assert body["abs_current"][1] is None


def test_upload_accepts_excel_mime_type_for_a_real_csv():
    # Windows browsers often label .csv files as Excel; the name and content decide.
    assert upload(mime="application/vnd.ms-excel").status_code == 200


def test_upload_rejects_non_csv_with_one_plain_message():
    response = upload(filename="sweep.xlsx", mime="application/octet-stream")
    assert response.status_code == 422
    assert response.json()["detail"] == "Only .csv files are accepted."


def test_upload_rejects_oversized_files():
    big = SAMPLE + b"DataValue, 1, 1, 1\n" * (pipeline.MAX_CSV_BYTES // 19 + 1)
    response = upload(content=big)
    assert response.status_code == 413
    assert "10 MB" in response.json()["detail"]


def test_upload_without_a_file_is_explained():
    response = client.post("/api/iv/curve")
    assert response.status_code == 422
    assert isinstance(response.json()["detail"], str)


def test_plotly_is_served_locally():
    response = client.get("/vendor/plotly-basic.min.js")
    assert response.status_code == 200
    assert "plotly" in response.text[:2000].lower()
