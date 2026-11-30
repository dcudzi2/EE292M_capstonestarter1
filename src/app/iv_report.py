"""Print the I-V results for one CSV file: `make iv FILE=data/local/sweep.csv`.

Runs the same pipeline as the web page, with and without smoothing, so a
measurement can be checked from the command line. Nothing is written.
"""

import sys
from pathlib import Path

from app import pipeline


def report(path: Path) -> str:
    """A short text summary of the curve and threshold voltage in `path`."""
    content = path.read_bytes()
    lines = [f"File:   {path.name}"]
    for smooth in (True, False):
        curve = pipeline.iv_curve(path.name, content, smooth)
        if smooth:
            lines.append(f"Title:  {curve.title}")
            lines.append(f"Points: {curve.points}")
        mode = "Savitzky-Golay" if curve.smoothed else "raw"
        lines.append(
            f"{'Smoothing on ' if smooth else 'Smoothing off'}: {curve.threshold_label}"
            f"  ({mode} derivatives)"
        )
        for extra in (curve.derivative_note, curve.threshold_warning):
            if extra:
                lines.append(f"    {extra}")
        if smooth:
            lines.extend(_peak_table(curve.voltage, curve.second_derivative, curve.conductance))
    return "\n".join(lines)


def _peak_table(voltage: list[float], d2: list[float | None], g: list[float | None]) -> list[str]:
    """Local maxima of d²I/dV² above 1% of the largest, to see which peak V_T used."""
    values = [x for x in d2 if x is not None]
    if not values or max(values) <= 0:
        return []
    top = max(values)
    rows = [
        "    d²I/dV² peaks (>= 1% of largest):  V (V)   d²I/dV² (A/V²)  % of largest  dI/dV (A/V)"
    ]
    for k in range(1, len(d2) - 1):
        here, before, after = d2[k], d2[k - 1], d2[k + 1]
        if None in (here, before, after) or here < 0.01 * top:
            continue
        if here >= before and here > after:
            rows.append(
                f"    {'':34} {voltage[k]:6.3f}  {here:14.4g}  {100 * here / top:11.1f}%"
                f"  {g[k] if g[k] is not None else float('nan'):11.4g}"
            )
    return rows


def main(argv: list[str]) -> int:
    """Entry point; returns a process exit code."""
    if len(argv) != 2:
        print("usage: make iv FILE=path/to/sweep.csv", file=sys.stderr)
        return 2
    path = Path(argv[1])
    if not path.is_file():
        print(f"No such file: {path}", file=sys.stderr)
        return 2
    try:
        print(report(path))
    except pipeline.IVFileError as error:
        print(f"Cannot read {path.name}: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
