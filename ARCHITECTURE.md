# Architecture

How this project is put together, and why. For a new project this is the
specification to build from; afterwards it is kept true as the project
changes. The rules that apply to every task are in AGENTS.md.

## Current state

The page "Capstone - GaN LEDs" has a tab bar with one panel per tool: the
**LED material stack visualizer** (tab "LED stack", `#stack`) and the **I-V
curve plotter** (tab "I-V Curves", `#iv`).

- Tabs are plain markup in `index.html` (one `role="tab"` button and one
  `role="tabpanel"` per view), driven by `src/web/tabs.js`, which follows the
  WAI-ARIA tabs pattern and keeps the selected tab in the URL hash. Switching
  only hides panels, so each tool keeps its state. Tabs are interaction
  only, so they have no API. To add a view, add a tab button, its panel, and
  that view's own script. A panel gets a `tab:shown` event when it becomes
  visible (the I-V plot uses it to resize).
- `POST /api/iv/curve` takes one uploaded file (multipart, via
  `python-multipart`) and returns an I-V curve. Entry point:
  `pipeline.iv_curve()`. It accepts only files named `.csv`, up to 10 MB, that
  decode as text. It ignores the browser's reported type, because Windows
  labels CSVs as Excel. It reads V1 (V) and I1 (A) by column name from the
  first `DataName`/`DataValue` block of a Keysight B1500A export, ignoring R
  and the header. It returns |I|, with null where I = 0, for the log axis,
  and the LED diameter matched as `<number>um` in the filename, titled like
  "100 µm diameter LED". Errors reach the page as one plain message (413 for
  oversize, 422 otherwise), and the page clears the plot. The file is read in
  memory and never stored, although Starlette spools uploads over 1 MB to the
  container's temporary storage for the duration of the request.
  The same pipeline computes dI/dV (`conductance()`) and the ideality factor
  n(V) = (q/kT)·(d ln I/dV)⁻¹ (`ideality_factor()`). It uses exact SI q and k.
  T comes from the `temperature_c` or `temperature_k` form field (not both,
  finite, 200–500 K, default 22 °C = 295.15 K). `resolve_temperature_k()`
  converts and checks it, and the response returns both `temperature_k` and
  `temperature_c`, so the page's linked °C/K boxes are filled by the backend
  rather than converted in the browser. Both use one differencing routine
  (`_derivative()`), whose stencils skip missing points. For n, the missing
  points are where I ≤ 0; neighbours of those, and points where d ln I/dV ≤ 0,
  give null. n is also null below the `ideality_min_v` form field (finite
  volts, default 2.0, echoed as `ideality_min_voltage`). The derivative still
  uses every measured point, so the first value shown is as accurate as the
  rest.
  - **Plain differences:** a three-point formula that allows uneven steps,
    written with differences so flat data give exactly 0.
  - **Savitzky–Golay:** with the `smooth` form field (default true), a 5-point
    quadratic derivative where the steps are even. The two end points on each
    side keep their plain values. Uneven steps fall back to plain differences,
    with a note.
  - **Monotonic sweeps only:** dI/dV needs strictly increasing voltage.

  With the optional `fit_min` and `fit_max` form fields (volts, finite, both
  or neither, lower < upper, else 422), `linear_fit()` fits I = m·V + b by
  ordinary least squares to the points inside the region (limits included).
  - **V_T = −b/m**, the x-intercept.
  - **Response:** slope, intercept, R², points used, and the line to draw from
    (V_T, 0) to the upper limit.
  - **Regions that give no V_T** come back as `fit_error` (the plot is kept):
    fewer than 2 points, slope ≤ 0, or an intercept outside the measured sweep
    (e.g. a fit of the noise floor).

  The second-derivative method was tried and removed; it picked spikes near
  compliance on real data. All derivative, fit and V_T work is in the
  backend; the page only shows it.
- The I-V page (`src/web/iv.js`) uploads to this app only, then plots with
  Plotly:
  - linear or log y, linear x, and hover readout of V and I
  - an optional dI/dV trace on its own right-hand axis
  - a second Plotly plot below, `#iv-n-plot`, for the ideality factor. Its
    y-axis opens at 0–15, or at the y min / y max typed in the side panel
    (a display setting, checked and applied in the page). The start voltage
    and temperature are also set there; a refused temperature keeps the plot.
    It shares the voltage axis with the I-V plot: it is always drawn with the
    I-V plot's x range, and `plotly_relayout` on either plot copies an x zoom
    or reset to the other. A reset on the n plot means the I-V plot's full
    sweep.
  - in linear mode, the fit region typed in the From/To boxes, shown as a
    shaded band that is display-only. Dragging on the plot stays Plotly's
    zoom; drag-to-select and draggable band edges were removed because they
    got in the way of zooming. Plotly's `uirevision` (per file, and per
    linear/log for the y-axis) keeps the zoom across redraws.
  - the dashed fit line and a V_T marker on the voltage axis

  In log mode the fit controls are disabled and V_T is a vertical dashed line;
  the V_T box always shows the backend's label. Changing the region or
  smoothing re-sends the file (typed limits after a 0.4 s pause). Plotly's
  modebar adds zoom, pan and PNG download.
- `make iv FILE=… [FIT=lower:upper] [NMIN=volts] [TEMP_C=celsius]` runs the
  same pipeline on one file (`app/iv_report.py`) and prints the maximum
  dI/dV, the minimum n from the start voltage at that temperature and, given
  a region, the fit and V_T. Measurement files for this go in `data/local/`,
  which git ignores.
- `POST /api/stack/layout` takes a stack (layers listed bottom first:
  exactly one substrate, then films and multiple-quantum-well regions) and
  returns the drawing: blocks top to bottom in diagram units, thickness
  labels in each layer's own unit (nm or µm), dopant labels for n/p films
  (concentration in cm⁻³, formatted like 2×10¹⁹ cm⁻³), MQW group brackets,
  total epitaxial and total thicknesses, and fill and text colours (the
  material default unless the layer has a custom colour). Material "other"
  carries a custom name. Entry point: `pipeline.layout_stack()`.
- `GET /api/presets` returns the material menus and the default stack (a blue
  InGaN/GaN LED on sapphire). Entry point: `pipeline.presets()`.
- The page (`src/web/`) edits the stack (titles, materials, compositions,
  doping, thicknesses, colours; add, delete, ▲/▼ reorder), posts it on every
  change and draws the returned layout as SVG. It exports SVG and PNG and
  copies PNG to the clipboard. The "Show layer outlines" switch is drawing
  style only, so it stays on the page. The stack tool uses no frontend
  libraries.
- The diagram is not to scale on purpose. Film height grows with
  log10(thickness), clamped to 40–90 units. The substrate has a fixed height
  and a break mark. MQW wells and barriers are thin fixed stripes:
  `periods` wells, a barrier between each pair, and optional top and bottom
  cap barriers (both on by default).
- Validation lives in `models.py`. Every 422 reaches the page as one plain
  message (for example "Layer 3 from the bottom, film.thickness: …"), and the
  page clears the diagram when it shows one.
- Every response carries a Content-Security-Policy (only `/docs` is exempt,
  because it needs inline scripts). Scripts and connections are limited to
  this app (`script-src 'self'`, `connect-src 'self'`). Styles also allow
  `'unsafe-inline'`, because Plotly injects its own `<style>` elements.
  Everything outside `/api/` is sent with `Cache-Control: no-cache`, so the
  browser revalidates the page and its scripts and an update is never hidden
  by a stale copy.
- The only frontend library is Plotly's basic bundle
  (`plotly.js-basic-dist-min`, line and scatter plots only). It is locked in
  `docker/package-lock.json`, installed by the Dockerfile's frontend stage,
  copied to `/opt/vendor` and served at `/vendor/plotly-basic.min.js`.

Not built yet: the rest of the I-V tools in PROMPT.md (folders of CSVs,
grouping by size and tags).

### Departures from the specification below

- **Windows Make.** The Makefile works under both sh and cmd.exe (GnuWin32
  Make from PowerShell). On Windows it runs the container as UID/GID 1000,
  because `id` is not available and Docker Desktop maps file ownership itself.
- **No cache files in the repository.** `PYTHONDONTWRITEBYTECODE`,
  `RUFF_NO_CACHE` and pytest's `-p no:cacheprovider` keep caches out, so
  `make clean` only has to remove containers and images.

## Stack

- Backend: Python 3.14 (base image pinned to the minor version,
  `python:3.14-slim`, so it takes patch fixes but never a new language
  version; never `latest` or `3`) and FastAPI, with typed request and response models; `/docs` is the
  contract.
- Frontend: static HTML and JavaScript, with no build step for our own code.
  It uses whichever library suits the view (Plotly for plots, D3 for custom
  charts, three.js for 3D); the plan names it and says why.
- Everything runs in one development container, as the host user.

## Layout

```text
docker/              everything that builds the development container, and
  Dockerfile         nothing else; it is the build context
  .dockerignore
  compose.yaml
  pyproject.toml     Python dependencies; name, version,
  uv.lock            requires-python = ">=3.14,<3.15"
  package.json       frontend libraries (Plotly)
  package-lock.json
src/app/             the backend: api.py (routes only), pipeline.py, models.py
src/web/             the page: index.html, tabs.js (tab switching), app.js
                     (the stack tool), iv.js (the I-V tool), styles.css
tests/               pytest; smoke.py is run by `make smoke`, not by pytest;
                     fixtures/ holds synthetic test files, never real data
docs/                decisions worth remembering, one short file each
data/                only when the project has data: raw/ is never modified,
                     processed/ is gitignored
Makefile  README.md  ARCHITECTURE.md  AGENTS.md  CLAUDE.md
.gitignore  .env.example  ruff.toml  pytest.ini
```

## Backend

- One pipeline per API endpoint, each with one entry-point function in
  `pipeline.py`. The API calls it; tests may call any function.
- `api.py` holds routes only. It also serves our page from `src/web/` and the
  frontend libraries under `/vendor/`.
- Errors reach the page as one plain message, and the page clears any earlier
  result when it shows one: a stale plot never sits beside an error.

## The container

- The Dockerfile has four stages. Two tool stages, one with uv and one with
  Node, are where `make lock` runs, so the first lock needs no lock. A third
  installs the frontend libraries from `package-lock.json`. The final image
  holds the Python dependencies from `uv.lock` and the frontend files from
  the third stage.
- The image never copies `src/`. The repository is mounted at `/work`, with
  `PYTHONPATH=/work/src`.
- Frontend libraries are installed at build time from `package-lock.json` and
  copied into the image outside `/work` (the mount would hide them). Never
  installed on the host, never committed, never loaded from a CDN.
- `compose.yaml` publishes on `127.0.0.1` and runs as the host user (its user
  and group IDs passed in by the Makefile), with `HOME` set to a writable
  directory inside the container for the tools' caches.
- The Makefile names the compose project after the repository directory
  (`COMPOSE_PROJECT_NAME`), so two projects never share containers or images.
- `.env` holds plain `KEY=value` lines, without quotes; the Makefile includes
  and exports it, because compose pointed at `docker/` would not find it.

## Makefile

`make help` (the default) lists every target in three groups.

Everyday, the only ones a user needs:

- `build`: build everything the project needs, into the image.
- `up` and `down`: start and stop the app.
- `verify`: check that it all works (lint, test, smoke). Must pass from a
  fresh clone with only Docker, Make and git installed.
- `clean`: return to the state of a fresh clone. This project's containers,
  images and generated files are removed; `data/raw/` and `.env` are kept, and
  so are the base images and build cache Docker shares with other projects.

While developing:

- `test`: run the tests. `lint`: check the code, changing nothing. `fmt`:
  rewrite the code into the standard format.
- `smoke`: start the app, check a real API result (not just a status code),
  stop it again.
- `logs` and `shell`: follow the app's output; open a shell inside the
  container.
- `iv FILE=path.csv [FIT=lower:upper] [NMIN=volts] [TEMP_C=celsius]`: print
  one file's maximum dI/dV, minimum ideality factor and, given a fit region,
  its linear fit and V_T.

Only when dependencies change:

- `lock`: after adding, removing or upgrading a package in
  `docker/pyproject.toml` or `docker/package.json`, record the exact versions
  in `docker/uv.lock` and `docker/package-lock.json`, and commit each manifest
  with its lock. `build` uses only what the locks record, and says so, with
  this instruction, when a manifest and its lock disagree.

Every target runs through compose (`docker compose -f docker/compose.yaml`).
