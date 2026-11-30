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
  const nPlot = $("iv-n-plot");
  const COLORS = {
    current: "#2f6db5", g: "#e07b00", n: "#7b3fb5", fit: "#c62828", band: "rgba(198, 40, 40, 0.10)",
  };
  const FIT_DELAY_MS = 400;
  const N_AXIS_DEFAULT = [0, 15]; // the ideality plot opens at 0–15 unless changed

  let curve = null;      // last successful response
  let file = null;       // last chosen file, re-sent when an option changes
  let fitRange = null;   // [lower, upper] in volts, or null
  let nRange = [...N_AXIS_DEFAULT]; // last valid y-limits of the ideality plot
  // The temperature box the user edited last; it is sent as typed, and the backend's
  // response fills the other box (the page itself does no unit conversion).
  let temperature = null; // { field: "temperature_c" | "temperature_k", value: string } or null
  let requestSeq = 0;
  let typingTimer = null;
  let nTypingTimer = null;
  let tempTypingTimer = null;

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
    const nStart = $("iv-n-min").value;
    if (nStart !== "") form.append("ideality_min_v", nStart); // empty: the backend's 2 V
    if (temperature) form.append(temperature.field, temperature.value);
    try {
      const response = await fetch("/api/iv/curve", { method: "POST", body: form });
      let body = null;
      try { body = await response.json(); } catch { /* not JSON */ }
      if (seq !== requestSeq) return; // a newer request is on its way
      if (!response.ok) {
        const message = body && typeof body.detail === "string" ? body.detail : `HTTP ${response.status}`;
        // A rejected option keeps the current plot; any other failure clears it.
        const sameFile = curve && response.status === 422 && curve.filename === file.name;
        if (sameFile && temperature && /temperature/i.test(message)) {
          $("iv-temp-error").textContent = message;
          show("iv-temp-error", true);
        } else if (sameFile && fitRange) {
          showFitProblem(message);
        } else {
          showError(message);
        }
        return;
      }
      curve = body;
      show("iv-temp-error", false);
      fillTemperature();
      draw();
    } catch (error) {
      if (seq === requestSeq) showError(error.message);
    }
  }

  // --- side panel -----------------------------------------------------------------

  function formatVolts(v) {
    return Number(v.toFixed(3)).toString();
  }

  // Show the temperature the backend used in both boxes; while typing, the box being
  // typed in is left alone unless `all` is set.
  function fillTemperature(all = false) {
    const boxes = { "iv-temp-c": curve.temperature_c, "iv-temp-k": curve.temperature_k };
    for (const [id, value] of Object.entries(boxes)) {
      if (all || document.activeElement !== $(id)) {
        $(id).value = Number(value.toFixed(2)).toString();
      }
    }
  }

  // The y-limits are a display setting: invalid input keeps the last valid range.
  function readNRange() {
    const low = $("iv-n-ymin").value;
    const high = $("iv-n-ymax").value;
    const lower = Number(low);
    const upper = Number(high);
    let problem = null;
    if (low === "" || high === "" || !Number.isFinite(lower) || !Number.isFinite(upper)) {
      problem = "Enter numbers for both y-limits.";
    } else if (lower >= upper) {
      problem = "y min must be below y max.";
    } else {
      nRange = [lower, upper];
    }
    $("iv-n-ylim-error").textContent = problem ?? "";
    show("iv-n-ylim-error", Boolean(problem));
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
    $("iv-n-controls").disabled = false; // in both linear and log mode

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
    $("iv-n-controls").disabled = true;
    $("iv-fit-min").value = "";
    $("iv-fit-max").value = "";
  }

  function showError(message) {
    curve = null;
    if (window.Plotly) {
      // Never leave a stale plot beside an error.
      Plotly.purge(plot);
      Plotly.purge(nPlot);
    }
    zoomListening = false;
    plot.hidden = true;
    nPlot.hidden = true;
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

    // dI/dV on its own right-hand axis (the ideality factor has its own plot below).
    if ($("iv-show-g").checked) {
      layout.yaxis2 = {
        title: { text: "dI/dV (A/V)", font: { color: COLORS.g } },
        tickfont: { color: COLORS.g },
        overlaying: "y", side: "right", anchor: "x",
        showgrid: false, zeroline: false, exponentformat: "power",
      };
      layout.margin.r = 100;
      traces.push({
        x: curve.voltage, y: curve.conductance, yaxis: "y2", name: "dI/dV",
        type: "scatter", mode: "lines", line: { width: 1.5, color: COLORS.g },
        hovertemplate: "V = %{x:.4g} V<br>dI/dV = %{y:.4e} A/V<extra></extra>",
      });
    }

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
    nPlot.hidden = false;
    updateSide();
    const config = {
      responsive: true,
      displaylogo: false,
      toImageButtonOptions: { filename: curve.filename.replace(/\.csv$/i, "") },
    };
    // The ideality plot always takes the I-V plot's voltage range, so it is drawn after it.
    Plotly.react(plot, traces, layout, config).then(drawIdeality);
  }

  function drawIdeality() {
    if (!curve) return;
    const layout = {
      title: { text: `Ideality factor n (T = ${Number(curve.temperature_c.toFixed(2))} °C)` },
      uirevision: curve.filename,
      // Shared voltage axis: always the I-V plot's current range (see syncVoltage).
      xaxis: {
        title: { text: "Voltage (V)" }, type: "linear", zeroline: true,
        range: [...plot._fullLayout.xaxis.range], autorange: false,
      },
      yaxis: { title: { text: "n" }, type: "linear", range: [...nRange] },
      hovermode: "closest",
      dragmode: "zoom",
      showlegend: false,
      margin: { t: 50, r: plot._fullLayout.margin.r, b: 60, l: 80 },
      paper_bgcolor: "#ffffff",
      plot_bgcolor: "#ffffff",
    };
    const trace = {
      x: curve.voltage, y: curve.ideality_factor, name: "n",
      type: "scatter", mode: "lines+markers", connectgaps: false,
      marker: { size: 3, color: COLORS.n }, line: { width: 1.5, color: COLORS.n },
      hovertemplate: "V = %{x:.4g} V<br>n = %{y:.3f}<extra></extra>",
    };
    Plotly.react(nPlot, [trace], layout, {
      responsive: true,
      displaylogo: false,
      toImageButtonOptions: { filename: `${curve.filename.replace(/\.csv$/i, "")}_ideality` },
    }).then(listenForZoom);
  }

  // --- the shared voltage axis ----------------------------------------------------

  let syncing = false;
  let zoomListening = false;

  function xChanged(event) {
    return event && Object.keys(event).some((key) => key.startsWith("xaxis.range") || key === "xaxis.autorange");
  }

  async function syncVoltage(source, event) {
    if (syncing || !curve || !xChanged(event)) return;
    syncing = true;
    try {
      if (source === nPlot) {
        // Zoomed or reset on the ideality plot: apply it to the I-V plot first. A reset
        // there means "the full sweep", which the I-V plot's autorange gives.
        await Plotly.relayout(plot, event["xaxis.autorange"]
          ? { "xaxis.autorange": true }
          : { "xaxis.range": [...nPlot._fullLayout.xaxis.range] });
      }
      await Plotly.relayout(nPlot, { "xaxis.range": [...plot._fullLayout.xaxis.range] });
    } finally {
      syncing = false;
    }
  }

  function listenForZoom() {
    if (zoomListening) return;
    zoomListening = true;
    plot.on("plotly_relayout", (event) => syncVoltage(plot, event));
    nPlot.on("plotly_relayout", (event) => syncVoltage(nPlot, event));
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
  $("iv-smooth").addEventListener("change", request); // the backend recomputes derivatives
  $("iv-fit-min").addEventListener("input", onTypedLimits);
  $("iv-fit-max").addEventListener("input", onTypedLimits);
  $("iv-n-min").addEventListener("input", () => {
    clearTimeout(nTypingTimer);
    nTypingTimer = setTimeout(request, FIT_DELAY_MS);
  });
  for (const id of ["iv-n-ymin", "iv-n-ymax"]) {
    // Display only: redraw the ideality plot, no request needed.
    $(id).addEventListener("input", () => {
      readNRange();
      if (curve && window.Plotly) drawIdeality();
    });
  }
  for (const [id, field] of [["iv-temp-c", "temperature_c"], ["iv-temp-k", "temperature_k"]]) {
    $(id).addEventListener("input", (event) => {
      clearTimeout(tempTypingTimer);
      const value = event.target.value;
      if (value === "") return; // wait for a number
      temperature = { field, value };
      tempTypingTimer = setTimeout(request, FIT_DELAY_MS);
    });
    // Leaving a box after a rejected entry goes back to the last accepted temperature,
    // so both boxes agree and later requests are not refused again.
    $(id).addEventListener("blur", () => {
      setTimeout(() => {
        if (!curve || $("iv-temp-error").hidden) return;
        clearTimeout(tempTypingTimer);
        temperature = { field: "temperature_k", value: String(curve.temperature_k) };
        show("iv-temp-error", false);
        fillTemperature(true);
      }, 0);
    });
  }
  $("iv-fit-clear").addEventListener("click", () => {
    fitRange = null;
    request();
  });
  panel.addEventListener("tab:shown", () => {
    if (curve && window.Plotly) {
      Plotly.Plots.resize(plot);
      Plotly.Plots.resize(nPlot);
    }
  });
  plot.hidden = true;
  nPlot.hidden = true;
})();
