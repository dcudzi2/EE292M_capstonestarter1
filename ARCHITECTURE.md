# Architecture

How this project is put together, and why. For a new project this is the
specification to build from; afterwards it is kept true as the project
changes. The rules that apply to every task are in AGENTS.md.

## Current state

The page "Capstone - GaN LEDs" has a tab bar with one panel per tool. The
first tool is built: the **LED material stack visualizer** (tab "LED stack").
The second tab, "Test", is a placeholder that shows only the word "Test".

- Tabs are plain markup in `index.html` (one `role="tab"` button and one
  `role="tabpanel"` per view), driven by `src/web/tabs.js`, which follows the
  WAI-ARIA tabs pattern and keeps the selected tab in the URL hash. Switching
  only hides panels, so each tool keeps its state. Tabs are interaction
  only, so they have no API. To add a view, add a tab button, its panel, and
  that view's own script.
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
  style only, so it stays on the page. It uses no frontend libraries.
- The diagram is not to scale on purpose. Film height grows with
  log10(thickness), clamped to 40–90 units. The substrate has a fixed height
  and a break mark. MQW wells and barriers are thin fixed stripes:
  `periods` wells, a barrier between each pair, and optional top and bottom
  cap barriers (both on by default).
- Validation lives in `models.py`. Every 422 reaches the page as one plain
  message (for example "Layer 3 from the bottom, film.thickness: …"), and the
  page clears the diagram when it shows one.
- Every response carries a strict Content-Security-Policy (only `/docs` is
  exempt, because it needs inline scripts).

Not built yet: the I-V curve tools described in PROMPT.md.

### Departures from the specification below

- **Two Dockerfile stages, not four.** The page uses no frontend libraries,
  so there is no Node tool stage, no frontend install stage, no
  `package.json` and no `/vendor/` route. Add them, as specified, when the
  first library (for example Plotly for I-V curves) is needed.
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
  package.json       frontend libraries (not yet: none are used)
  package-lock.json
src/app/             the backend: api.py (routes only), pipeline.py, models.py
src/web/             the page: index.html, tabs.js (tab switching), app.js
                     (the stack tool), styles.css
tests/               pytest; smoke.py is run by `make smoke`, not by pytest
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

Only when dependencies change:

- `lock`: after adding, removing or upgrading a package in
  `docker/pyproject.toml` or `docker/package.json`, record the exact versions
  in `docker/uv.lock` and `docker/package-lock.json`, and commit each manifest
  with its lock. `build` uses only what the locks record, and says so, with
  this instruction, when a manifest and its lock disagree.

Every target runs through compose (`docker compose -f docker/compose.yaml`).
