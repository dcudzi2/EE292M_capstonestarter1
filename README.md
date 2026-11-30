# Capstone - GaN LEDs

A small web app for semiconductor researchers working on GaN LEDs. Its tools
sit in **tabs** along the top of the page:

- **LED stack**: the material stack visualizer (below).
- **I-V Curves**: plot a measured I-V sweep from a CSV file (below).

The selected tab is part of the address (`#stack` or `#iv`), so reloading or
bookmarking keeps it, and switching tabs never loses what you entered.

The first tool draws an LED **material stack** (substrate, buffer, quantum wells,
electron blocking layer, contacts, any custom layers) as a clean diagram you
can drop straight into a presentation, instead of aligning rectangles by hand
in PowerPoint.

Everything runs inside a Docker container. Nothing is installed on your
computer except Docker, Make and git.

## What you need

- [Docker Desktop](https://www.docker.com/products/docker-desktop/) (running)
- GNU Make (`make --version` should print something)
- git

## Open the web app on your computer

1. Open a terminal (PowerShell on Windows, Terminal on macOS) in this folder.
2. Build the app (the first time takes a minute or two while Docker downloads
   Python):

   ```
   make build
   ```

3. Start it:

   ```
   make up
   ```

4. Open **<http://127.0.0.1:8000>** in your web browser (Chrome, Edge,
   Firefox or Safari). It is only reachable from your own computer.
5. When you are done, stop it:

   ```
   make down
   ```

To use a different port, copy `.env.example` to `.env` and change `APP_PORT`;
then open `http://127.0.0.1:<that port>`.

## Using the stack tool

- The **left panel** lists the layers top to bottom, as they are drawn. The
  substrate is always at the bottom.
- For each layer pick the **material**, the **composition** (In fraction x for
  InGaN, Al fraction x for AlGaN), the **doping** and the **thickness** in nm
  or µm. Type any **title** you like in the box at the top of each layer.
- Choose **Other** as the material to type your own material name (for
  example Ni/Au or AlInN).
- For **n-type** or **p-type** layers, a **Dopant** box (for example Si or Mg)
  and a **Concentration** box in cm⁻³ (type `2e19` for 2×10¹⁹) appear. Both
  are optional; whatever you fill in is shown under the layer's thickness on
  the diagram.
- **+ Add layer** adds a film on top; **+ Add quantum wells** adds a
  multiple-quantum-well region: set the number of wells, the well and
  barrier materials and thicknesses, and whether there is a **top** and/or
  **bottom barrier cap** (barriers between wells are always there).
- **▲ / ▼** move a layer up or down; **✕** deletes it.
- Colours follow the material automatically; pick any **colour** to override
  it, and **Auto** to go back to the default.
- The diagram updates as you type. It is **not to scale**: thicker layers are
  drawn somewhat taller, and every thickness is labelled beside the stack. The
  total thickness is shown below.
- Untick **Show layer outlines** to draw the boxes without black borders.
- **Download SVG** (editable in PowerPoint/Illustrator/Inkscape), **Download
  PNG** (high resolution) or **Copy to clipboard** and paste into your slides.
  Exports look exactly like the diagram on screen.

If an input is invalid (for example a thickness of 0) the diagram is cleared
and a message says which layer and what is wrong.

## Using the I-V Curves tool

- Click **Choose a .csv file** and pick a Keysight B1500A I/V sweep export.
  Only `.csv` files are accepted (up to 10 MB); Excel, images and anything
  else are refused with a message.
- The app plots **current I1 (A)** against **voltage V1 (V)**. The resistance
  column R and the header are ignored.
- The plot title comes from the file name: `100um` (or `50um`, `25um`,
  `5um`, ...) becomes "100 µm diameter LED". Without one, the title says
  "LED (diameter not found)".
- Switch the current axis between **Linear** and **Log |I|**. The log plot
  shows the magnitude of the current, so reverse-bias points appear too;
  points with exactly zero current are left out.
- **Hover** over the curve to read V and I at each point. Plotly's toolbar
  (top right of the plot) zooms, pans, resets and downloads a PNG.
- **Threshold voltage from a linear fit.** With the current axis on
  **Linear**, type the voltage limits of the first linear rise of the curve in
  **From … V to … V** on the right. The region appears on the plot as a
  shaded band. Dragging on the plot zooms as usual (double-click to reset the
  view), so you can zoom in to pick the limits. The zoom is kept while you
  type limits or change options, until you load another file.

  The app fits a straight line I = m·V + b to the measured points in the band
  and reports its x-intercept as **V_T = −b/m** in the box to the right. On the
  plot:
  - the fit line is drawn dashed
  - V_T is marked with a red diamond on the voltage axis

  The slope, R² and number of points used appear under the box. A region that
  can't give a threshold is explained instead: fewer than 2 points, a slope
  that isn't rising, or a line that crosses zero outside the sweep.
- In **Log |I|** mode the fit can't be changed: the boxes are disabled and
  the band is hidden. The V_T box still shows the value, and V_T is drawn as a vertical
  dashed line. **Clear fit** removes the region, and loading a new file starts
  without one.
- Tick **dI/dV (conductance g)** to overlay the conductance on its own axis on
  the right.
- The **ideality factor** n(V) = (q/kT) · (d ln I / dV)⁻¹ has its own plot
  below the I-V curve.
  - **Axes:** its y-axis opens at 0–15; change this with **y min** and
    **y max** in the "Ideality factor" box. It shares the voltage axis with
    the I-V plot: zooming either plot zooms both, and double-clicking either
    resets both.
  - **Temperature:** **T = … °C = … K**, 22 °C (295.15 K) by default, between
    200 K and 500 K. Edit either box and the other updates, with the value
    returned by the app. An entry outside the range is explained, and leaving
    the box puts back the last accepted temperature.
  - **Start voltage:** n is plotted from **Start at … V** in the "Ideality
    factor" box on the right, 2 V by default. Below threshold, noise and
    leakage make n meaningless, as the note under the box warns.
  - **Blank points:** n is also left blank where I ≤ 0 (forward bias only),
    next to such points, and where ln I does not rise, for example at
    compliance.
- **Savitzky–Golay smoothing (5-point)** smooths dI/dV and d ln I/dV and is
  on by default.
  It needs evenly spaced voltages; otherwise plain three-point differences
  are used and a note says so. Untick it to use plain differences anyway.

To check one file from the command line, put it in `data/local/` (ignored by
git, never committed) and run, for example:

```
make iv FILE=data/local/sweep.csv FIT=4.0:4.3
```

This prints the maximum dI/dV, the minimum ideality factor from 2 V up (or
from `NMIN=…` volts) at 22 °C (or `TEMP_C=…` °C) and, with `FIT=lower:upper`
(volts), the fit's slope, R² and V_T.

**Your data stays on your computer.** The file goes only from your browser to
the app at `127.0.0.1`. It is read in memory and not saved, and the page loads
nothing from the internet.

## Commands

`make help` lists every target. The everyday ones:

| Command        | What it does                                         |
|----------------|------------------------------------------------------|
| `make build`   | Build the container image with everything installed  |
| `make up`      | Start the app at <http://127.0.0.1:8000>             |
| `make down`    | Stop the app                                         |
| `make verify`  | Lint, run the tests and a smoke test: the quality gate |
| `make clean`   | Remove this project's containers and images          |

While developing: `make test`, `make lint`, `make fmt`, `make smoke`,
`make logs`, `make shell`. After changing dependencies in
`docker/pyproject.toml` (Python) or `docker/package.json` (frontend, for
example Plotly): `make lock`, then commit each manifest with its lock.

The API contract is at <http://127.0.0.1:8000/docs> while the app is running.
How the project is built is described in [ARCHITECTURE.md](ARCHITECTURE.md).

## Planned

The I-V curve analysis tools described in [PROMPT.md](PROMPT.md) are not built
yet.

## Capstone plan

Why this is worth doing:
I-V curve analysis is crucial for determining LED characteristics. This data extraction could be done manually but is cumbersome and time consuming for me. It must be done faster so that I can gain insights on my devices sooner.

Milestones (I-V curve handler):
1) Button that allows a dialog to appear for someone to submit a folder to the backend
2) Visualizer (linear and log scale) that immediately extracts and graphs I-V curves for all CSVs contained in said folder. Legend only reads bare file names.
3) File identification algorithm for identifying which files belong to LEDs of different sizes, while still separating multiple LEDs of the same size (e.g. 100um_1 is different from 100um_2 is different from 100um_15, representing the first, second, and fifteenth measured devices).
4) Toggles near the I-V graphs that allow the user to select LEDs of which size to be graphed (e.g. only graph 100um LEDs, only graph 5um and 10um LEDs on the same graph, etc.).
5) Toggles that allow the user to select just one I-V curve to graph out of the full CSV list, organized by LED size
6) Elaborate on steps 3, 4, and 5, but with other repeat tags in the file names (e.g. SiO2passivated)
7) Ideality factor extraction for each LED in the backend
8) Visualization of ideality factor vs. voltage for each LED
9) Threshold voltage extraction for each LED in the backend
10) Highlighting of threshold voltage on the I-V curves (linear and logarithmic) using a dedicated, additional point on the graph.

Top risks:
Automatic identification of tags in .csv filenames may be problematic, especially if a filename contains extra information unique to just one device (defective, unique/unseen behavior, other marker). Consider a separate dialog where I can look at all the filenames in one place and then manually specify my own file tags.

Frontend vs. backend:
Backend should handle all ideality factor extraction and threshold voltage extraction. Frontend handles visualization and feeds the input file folder to the backend. Frontend is where the user submits the folder location for all the CSV files, and the backend 