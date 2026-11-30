"""Print the I-V results for one CSV file.

    make iv FILE=data/local/sweep.csv
    make iv FILE=data/local/sweep.csv FIT=3.6:4.1 NMIN=2.5 TEMP_C=25

Runs the same pipeline as the web page. With FIT=lower:upper (volts) it fits a
line over that region and prints V_T, the line's x-intercept. NMIN (volts,
default 2) is where the ideality factor starts, and TEMP_C (°C, default 22) the
temperature it uses. Nothing is written.
"""

import math
import sys
from pathlib import Path

from app import pipeline


def parse_fit(text: str) -> tuple[float, float]:
    """'3.6:4.1' -> (3.6, 4.1); raises ValueError for anything else."""
    lower, sep, upper = text.partition(":")
    if not sep:
        raise ValueError("FIT must look like 3.6:4.1 (lower:upper, in volts)")
    bounds = (float(lower), float(upper))
    if not all(math.isfinite(b) for b in bounds) or bounds[0] >= bounds[1]:
        raise ValueError("FIT needs finite limits with lower < upper")
    return bounds


def parse_volts(text: str, name: str = "NMIN") -> float:
    """'2.5' -> 2.5; raises ValueError (naming `name`) for anything not a finite number."""
    value = float(text)
    if not math.isfinite(value):
        raise ValueError(f"{name} must be a finite number")
    return value


def report(
    path: Path, fit_range: tuple[float, float] | None, n_min_v: float, temperature_k: float
) -> str:
    """A short text summary of the curve, dI/dV, ideality factor and (given a region) V_T."""
    content = path.read_bytes()
    curve = pipeline.iv_curve(path.name, content, True, fit_range, n_min_v, temperature_k)
    lines = [
        f"File:   {path.name}",
        f"Title:  {curve.title}",
        f"Points: {curve.points}  ({curve.voltage[0]:g} V to {curve.voltage[-1]:g} V)",
    ]
    g = [(x, v) for x, v in zip(curve.conductance, curve.voltage, strict=True) if x is not None]
    if g:
        g_max, v_at = max(g)
        mode = "Savitzky-Golay" if curve.smoothed else "raw"
        lines.append(f"Max dI/dV: {g_max:.4g} A/V at {v_at:.3f} V ({mode})")
    n = [(x, v) for x, v in zip(curve.ideality_factor, curve.voltage, strict=True) if x is not None]
    if n:
        n_min, v_n = min(n)
        lines.append(
            f"Min ideality factor from {curve.ideality_min_voltage:g} V: n = {n_min:.3f} "
            f"at {v_n:.3f} V (T = {curve.temperature_k:g} K)"
        )
    else:
        lines.append(f"No ideality factor from {curve.ideality_min_voltage:g} V up")
    if curve.derivative_note:
        lines.append(f"    {curve.derivative_note}")
    if curve.fit is not None:
        fit = curve.fit
        lines.append(
            f"Fit {fit.v_min:g}-{fit.v_max:g} V: {fit.points} points, "
            f"slope {fit.slope:.4g} A/V, R² {fit.r_squared:.5f}"
        )
    if curve.fit_error:
        lines.append(f"    {curve.fit_error}")
    lines.append(curve.threshold_label)
    return "\n".join(lines)


def main(argv: list[str]) -> int:
    """Entry point; returns a process exit code."""
    if len(argv) not in (2, 3, 4, 5):
        print(
            "usage: make iv FILE=path/to/sweep.csv [FIT=lower:upper] [NMIN=volts] [TEMP_C=celsius]",
            file=sys.stderr,
        )
        return 2
    path = Path(argv[1])
    if not path.is_file():
        print(f"No such file: {path}", file=sys.stderr)
        return 2
    fit_text = argv[2] if len(argv) > 2 else ""
    nmin_text = argv[3] if len(argv) > 3 else ""
    temp_text = argv[4] if len(argv) > 4 else ""
    try:
        fit_range = parse_fit(fit_text) if fit_text else None
        n_min_v = parse_volts(nmin_text) if nmin_text else pipeline.IDEALITY_MIN_VOLTAGE_DEFAULT
        celsius = parse_volts(temp_text, "TEMP_C") if temp_text else None
        temperature_k = pipeline.resolve_temperature_k(celsius=celsius)
        print(report(path, fit_range, n_min_v, temperature_k))
    except ValueError as error:  # includes IVFileError
        print(f"Cannot report on {path.name}: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
