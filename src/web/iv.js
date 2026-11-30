// I-V Curves tab.
//
// Sends the chosen .csv (plus the smoothing choice and the fit region) to
// POST /api/iv/curve on this app (127.0.0.1) and plots what comes back with
// Plotly (served locally from /vendor/). The backend reads and validates the
// file, finds the LED diameter, gives |I| for the log axis, computes dI/dV,
// fits the line over the chosen region and finds V_T. This file only uploads,
// draws and handles the controls.
"use strict";

(() => {
  const $ = (id) => document.getElementById(id);
  const panel = $("panel-iv");
  const plot = $("iv-plot");
  const COLORS = { current: "#2f6db5", g: "#e07b00", fit: "#c62828", band: "rgba(198, 40, 40, 0.10)" };
  COLORS.n = "#7b3fb5";
  const FIT_DELAY_MS = 400;
  const N_AXIS_RANGE = [0, 10];

  let curve = null;      // last successful response
  let file = null;       // last chosen file, re-sent when an option changes
  let fitRange = null;   // [lower, upper] in volts, or null
  let requestSeq = 0;
  let typingTimer = null;

  const isLog = () => document.querySelector('input[name="iv-scale"]:checked').value === "log";
  const show = (id, visible) => { $(id).hidden = !visible; };

  // --- talking to the backend ---------------------------------------------------

  async function request() {
    if (!file) return;
    const seq = ++requestSeq;
    const form = new FormData();
    form.append("file", file, file.name);
    form.append("smooth", $("iv-smooth").checked ? "true" : "false");
    if (fitRange) {
      form.append("fit_min", String(fitRange[0]));
      form.append("fit_max", String(fitRange[1]));
    }
    try {
      const response = await fetch("/api/iv/curve", { method: "POST", body: form });
      let body = null;
      try { body = await response.json(); } catch { /* not JSON */ }
      if (seq !== requestSeq) return; // a newer request is on its way
      if (!response.ok) {
        const message = body && typeof body.detail === "string" ? body.detail : `HTTP ${response.status}`;
        // A rejected fit region keeps the plot; any other failure clears it.
        if (curve && fitRange && response.status === 422 && curve.filename === file.name) {
          showFitProblem(message);
        } else {
          showError(message);
        }
        return;
      }
      curve = body;
      draw();
    } catch (error) {
      if (seq === requestSeq) showError(error.message);
    }
  }

  // --- side panel -----------------------------------------------------------------

  function formatVolts(v) {
    return Number(v.toFixed(3)).toString();
  }

  function showFitProblem(message) {
    $("iv-vt").textContent = "V_T not found";
    $("iv-fit-error").textContent = message;
    show("iv-fit-error", true);
    show("iv-fit-stats", false);
  }

  function updateSide() {
    $("iv-vt").textContent = curve.threshold_label;
    $("iv-fit-error").textContent = curve.fit_error ?? "";
    show("iv-fit-error", Boolean(curve.fit_error));
    const fit = curve.fit;
    if (fit) {
      $("iv-fit-stats").textContent =
        `Fit ${formatVolts(fit.v_min)}–${formatVolts(fit.v_max)} V · ${fit.points} points · ` +
        `slope ${fit.slope.toExponential(3)} A/V · R² ${fit.r_squared.toFixed(4)}`;
    }
    show("iv-fit-stats", Boolean(fit));
    $("iv-note").textContent = curve.derivative_note ?? "";
    show("iv-note", Boolean(curve.derivative_note));

    // The fit can be changed only in linear mode; V_T stays visible either way.
    const log = isLog();
    $("iv-fit-controls").disabled = log;
    $("iv-fit-hint").textContent = log
      ? "Switch the current axis to Linear to set or adjust the fit."
      : "Type the voltage limits of the first linear rise.";
    if (document.activeElement !== $("iv-fit-min")) {
      $("iv-fit-min").value = fitRange ? formatVolts(fitRange[0]) : "";
    }
    if (document.activeElement !== $("iv-fit-max")) {
      $("iv-fit-max").value = fitRange ? formatVolts(fitRange[1]) : "";
    }
  }

  function clearSide() {
    $("iv-vt").textContent = "—";
    for (const id of ["iv-fit-error", "iv-fit-stats", "iv-note"]) show(id, false);
    $("iv-fit-controls").disabled = true;
    $("iv-fit-min").value = "";
    $("iv-fit-max").value = "";
  }

  function showError(message) {
    curve = null;
    if (window.Plotly) Plotly.purge(plot);   // never leave a stale plot beside an error
    plot.hidden = true;
    show("iv-empty", false);
    clearSide();
    $("iv-error").textContent = message;
    show("iv-error", true);
  }

  // --- drawing ----------------------------------------------------------------------

  function draw() {
    if (!curve) return;
    if (!window.Plotly) {
      showError("The plotting library did not load; rebuild with 'make build'.");
      return;
    }
    const log = isLog();
    const fit = curve.fit;
    const layout = {
      title: { text: curve.title },
      // Keep the user's zoom across redraws (e.g. while typing fit limits) until a
      // new file is loaded; the y-axis also resets when switching linear/log.
      uirevision: curve.filename,
      xaxis: { title: { text: "Voltage (V)" }, type: "linear", zeroline: true },
      yaxis: {
        title: { text: log ? "|Current| (A)" : "Current (A)" },
        type: log ? "log" : "linear",
        exponentformat: "power",
        uirevision: `${curve.filename}:${log ? "log" : "linear"}`,
      },
      hovermode: "closest",
      dragmode: "zoom", // dragging zooms; the fit region is typed in the side panel
      legend: { orientation: "h", x: 0, y: -0.18 },
      margin: { t: 60, r: 30, b: 80, l: 80 },
      paper_bgcolor: "#ffffff",
      plot_bgcolor: "#ffffff",
      shapes: [],
    };
    const traces = [{
      x: curve.voltage,
      y: log ? curve.abs_current : curve.current,
      type: "scatter",
      mode: "lines+markers",
      marker: { size: 4, color: COLORS.current },
      line: { width: 1.5, color: COLORS.current },
      name: "I",
      hovertemplate: "V = %{x:.4g} V<br>I = %{y:.4e} A<extra></extra>",
      connectgaps: false,
    }];

    // Right-hand axes: dI/dV on y2, the ideality factor on y3. The first one shown sits
    // on the plot's edge; a second is shifted outward.
    const showG = $("iv-show-g").checked;
    const showN = $("iv-show-n").checked;
    if (showG) {
      layout.yaxis2 = {
        title: { text: "dI/dV (A/V)", font: { color: COLORS.g } },
        tickfont: { color: COLORS.g },
        overlaying: "y", side: "right", anchor: "x",
        showgrid: false, zeroline: false, exponentformat: "power",
      };
      traces.push({
        x: curve.voltage, y: curve.conductance, yaxis: "y2", name: "dI/dV",
        type: "scatter", mode: "lines", line: { width: 1.5, color: COLORS.g },
        hovertemplate: "V = %{x:.4g} V<br>dI/dV = %{y:.4e} A/V<extra></extra>",
      });
    }
    if (showN) {
      layout.yaxis3 = {
        title: { text: "Ideality factor n", font: { color: COLORS.n } },
        tickfont: { color: COLORS.n },
        overlaying: "y", side: "right",
        ...(showG ? { anchor: "free", position: 1, autoshift: true } : { anchor: "x" }),
        range: N_AXIS_RANGE, // opens at 0–10; zoom to see more
        showgrid: false, zeroline: false,
      };
      traces.push({
        x: curve.voltage, y: curve.ideality_factor, yaxis: "y3", name: "n",
        type: "scatter", mode: "lines", line: { width: 1.5, color: COLORS.n },
        connectgaps: false,
        hovertemplate: "V = %{x:.4g} V<br>n = %{y:.3f}<extra></extra>",
      });
    }
    layout.margin.r = 30 + 70 * (Number(showG) + Number(showN));

    if (!log && fitRange) {
      // The fit region, shown as a shaded band (display only; set it with the boxes).
      layout.shapes.push({
        type: "rect", xref: "x", yref: "paper", x0: fitRange[0], x1: fitRange[1], y0: 0, y1: 1,
        fillcolor: COLORS.band, line: { color: COLORS.fit, width: 1, dash: "dot" },
        layer: "below", editable: false,
      });
    }
    if (fit && !log) {
      traces.push({
        x: fit.line_voltage, y: fit.line_current, name: "Linear fit", type: "scatter",
        mode: "lines", line: { color: COLORS.fit, width: 2, dash: "dash" }, hoverinfo: "skip",
      });
      traces.push({
        x: [fit.threshold_voltage], y: [0], name: "V_T", type: "scatter", mode: "markers+text",
        text: ["V_T"], textposition: "top left", textfont: { color: COLORS.fit },
        marker: { symbol: "diamond", size: 12, color: COLORS.fit, line: { color: "#ffffff", width: 1 } },
        hovertemplate: "V_T = %{x:.3f} V<extra></extra>",
      });
    }
    if (fit && log) {
      // On a log axis the fit line is meaningless; mark V_T with a vertical dashed line.
      layout.shapes.push({
        type: "line", xref: "x", yref: "paper", x0: fit.threshold_voltage, x1: fit.threshold_voltage,
        y0: 0, y1: 1, line: { color: COLORS.fit, width: 2, dash: "dash" },
      });
      layout.annotations = [{
        x: fit.threshold_voltage, xref: "x", y: 1, yref: "paper", yanchor: "bottom",
        text: `V_T = ${fit.threshold_voltage.toFixed(3)} V`, showarrow: false,
        font: { color: COLORS.fit },
      }];
    }
    layout.showlegend = traces.length > 1;

    show("iv-error", false);
    show("iv-empty", false);
    plot.hidden = false;
    updateSide();
    Plotly.react(plot, traces, layout, {
      responsive: true,
      displaylogo: false,
      toImageButtonOptions: { filename: curve.filename.replace(/\.csv$/i, "") },
    });
  }

  // --- choosing the fit region: typed in the side panel only ----------------------

  function onTypedLimits() {
    clearTimeout(typingTimer);
    typingTimer = setTimeout(() => {
      const lower = $("iv-fit-min").value;
      const upper = $("iv-fit-max").value;
      if (lower === "" || upper === "") return; // wait for both
      fitRange = [Number(lower), Number(upper)];
      request(); // the backend checks the limits and explains any problem
    }, FIT_DELAY_MS);
  }

  // --- wiring -----------------------------------------------------------------------

  $("iv-file").addEventListener("change", (event) => {
    const [chosen] = event.target.files;
    if (!chosen) return;
    file = chosen;
    fitRange = null; // a new file starts without a fit
    $("iv-filename").textContent = chosen.name;
    request();
  });
  for (const radio of document.querySelectorAll('input[name="iv-scale"]')) {
    radio.addEventListener("change", draw);
  }
  $("iv-show-g").addEventListener("change", draw);
  $("iv-show-n").addEventListener("change", draw);
  $("iv-smooth").addEventListener("change", request); // the backend recomputes dI/dV
  $("iv-fit-min").addEventListener("input", onTypedLimits);
  $("iv-fit-max").addEventListener("input", onTypedLimits);
  $("iv-fit-clear").addEventListener("click", () => {
    fitRange = null;
    request();
  });
  panel.addEventListener("tab:shown", () => {
    if (curve && window.Plotly) Plotly.Plots.resize(plot);
  });
  plot.hidden = true;
})();
