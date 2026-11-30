"""Smoke test: ask the running app for a real layout and check the numbers.

Run inside the app container by `make smoke`; not collected by pytest.
"""

import json
import sys
import time
import urllib.request

BASE = "http://127.0.0.1:8000"


def fetch(path: str, body: dict | None = None) -> dict:
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(
        BASE + path, data=data, headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(request, timeout=5) as response:
        return json.load(response)


def wait_for_app(seconds: float = 30) -> dict:
    deadline = time.monotonic() + seconds
    while True:
        try:
            return fetch("/api/presets")
        except OSError:
            if time.monotonic() > deadline:
                raise
            time.sleep(0.5)


def main() -> int:
    presets = wait_for_app()
    layout = fetch("/api/stack/layout", presets["default_stack"])
    expected = "5.207 µm"
    if layout["epi_thickness_label"] != expected:
        print(f"smoke: FAILED, epi thickness {layout['epi_thickness_label']!r} != {expected!r}")
        return 1
    with urllib.request.urlopen(BASE + "/", timeout=5) as response:
        if b"LED stack" not in response.read():
            print("smoke: FAILED, page not served")
            return 1
    print(f"smoke: OK, {len(layout['blocks'])} blocks, epi thickness {expected}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
