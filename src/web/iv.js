// I-V Curves tab.
//
// Sends the chosen .csv to POST /api/iv/curve on this app (127.0.0.1) and
// plots what comes back with Plotly (served locally from /vendor/). The
// backend reads and validates the file, finds the LED diameter, gives |I| for
// the log axis, computes dI/dV and d²I/dV² (optionally Savitzky-Golay
// smoothed) and finds V_T. This file only uploads, draws and handles controls.
"use strict";

(() => {
  const $ = (id) => document.getElementById(id);
  const panel = $("panel-iv");
  const plot = $("iv-plot");
  const COLORS = { current: "#2f6db5", g: "#e07b00", d2: "#2a9d55", vt: "#c62828" };
  let curve = null;     // last successful response
  let file = null;      // last chosen file, re-sent when smoothing is toggled
  let uploadSeq = 0;

  const scale = () => document.querySelector('input[name="iv-scale"]:checked').value;

  function clearSide() {
    $("iv-vt").textContent = "—";
    $("iv-vt-warning").hidden = true;
    $("iv-note").hidden = true;
  }

  function showError(message) {
    curve = null;
    if (window.Plotly) Plotly.purge(plot);   // never leave a stale plot beside an error
    plot.hidden = true;
    $("iv-empty").hidden = true;
    clearSide();
    $("iv-error").textContent = message;
    $("iv-error").hidden = false;
  }

  function showSide() {
    $("iv-vt").textContent = curve.threshold_label;
    $("iv-vt-warning").textContent = curve.threshold_warning ?? "";
    $("iv-vt-warning").hidden = !curve.threshold_warning;
    $("iv-note").textContent = curve.derivative_note ?? "";
    $("iv-note").hidden = !curve.derivative_note;
  }

  function derivativeTraces(layout) {
    const shown = [
      $("iv-show-g").checked && {
        key: "g", y: curve.conductance, name: "dI/dV", unit: "A/V", title: "dI/dV (A/V)",
      },
      $("iv-show-d2").checked && {
        key: "d2", y: curve.second_derivative, name: "d²I/dV²", unit: "A/V²", title: "d²I/dV² (A/V²)",
      },
    ].filter(Boolean);
    return shown.map((d, index) => {
      // The first derivative shown sits on the plot's right edge; a second one is shifted out.
      const axis = index === 0 ? "y2" : "y3";
      layout[index === 0 ? "yaxis2" : "yaxis3"] = {
        title: { text: d.title, font: { color: COLORS[d.key] } },
        tickfont: { color: COLORS[d.key] },
        overlaying: "y",
        side: "right",
        showgrid: false,
        zeroline: false,
        exponentformat: "power",
        ...(index === 0 ? { anchor: "x" } : { anchor: "free", position: 1, autoshift: true }),
      };
      return {
        x: curve.voltage, y: d.y, yaxis: axis, name: d.name, type: "scatter", mode: "lines",
        line: { width: 1.5, color: COLORS[d.key] },
        hovertemplate: `V = %{x:.4g} V<br>${d.name} = %{y:.4e} ${d.unit}<extra></extra>`,
      };
    });
  }

  function draw() {
    if (!curve) return;
    if (!window.Plotly) {
      showError("The plotting library did not load; rebuild with 'make build'.");
      return;
    }
    const log = scale() === "log";
    const layout = {
      title: { text: curve.title },
      xaxis: { title: { text: "Voltage (V)" }, type: "linear", zeroline: true },
      yaxis: {
        title: { text: log ? "|Current| (A)" : "Current (A)" },
        type: log ? "log" : "linear",
        exponentformat: "power",
      },
      hovermode: "closest",
      legend: { orientation: "h", x: 0, y: -0.18 },
      margin: { t: 60, r: 30, b: 80, l: 80 },
      paper_bgcolor: "#ffffff",
      plot_bgcolor: "#ffffff",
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
    traces.push(...derivativeTraces(layout));
    layout.margin.r = 30 + 70 * (traces.length - 1);

    const k = curve.threshold_index;
    const markerY = k === null ? null : (log ? curve.abs_current[k] : curve.current[k]);
    if (markerY !== null) {
      traces.push({
        x: [curve.threshold_voltage], y: [markerY], type: "scatter", mode: "markers+text",
        name: "V_T", text: ["V_T"], textposition: "top left",
        textfont: { color: COLORS.vt },
        marker: { symbol: "diamond", size: 12, color: COLORS.vt, line: { color: "#ffffff", width: 1 } },
        hovertemplate: "V_T = %{x:.3f} V<br>I = %{y:.4e} A<extra></extra>",
      });
    }
    layout.showlegend = traces.length > 1;

    $("iv-error").hidden = true;
    $("iv-empty").hidden = true;
    plot.hidden = false;
    showSide();
    Plotly.react(plot, traces, layout, {
      responsive: true,
      displaylogo: false,
      toImageButtonOptions: { filename: curve.filename.replace(/\.csv$/i, "") },
    });
  }

  async function upload() {
    if (!file) return;
    const seq = ++uploadSeq;
    const form = new FormData();
    form.append("file", file, file.name);
    form.append("smooth", $("iv-smooth").checked ? "true" : "false");
    try {
      const response = await fetch("/api/iv/curve", { method: "POST", body: form });
      let body = null;
      try { body = await response.json(); } catch { /* not JSON */ }
      if (seq !== uploadSeq) return; // a newer request is on its way
      if (!response.ok) {
        throw new Error(body && typeof body.detail === "string" ? body.detail : `HTTP ${response.status}`);
      }
      curve = body;
      draw();
    } catch (error) {
      if (seq === uploadSeq) showError(error.message);
    }
  }

  $("iv-file").addEventListener("change", (event) => {
    const [chosen] = event.target.files;
    if (!chosen) return;
    file = chosen;
    $("iv-filename").textContent = chosen.name;
    upload();
  });
  for (const radio of document.querySelectorAll('input[name="iv-scale"]')) {
    radio.addEventListener("change", draw);
  }
  $("iv-show-g").addEventListener("change", draw);
  $("iv-show-d2").addEventListener("change", draw);
  $("iv-smooth").addEventListener("change", upload); // the backend recomputes derivatives
  panel.addEventListener("tab:shown", () => {
    if (curve && window.Plotly) Plotly.Plots.resize(plot);
  });
  plot.hidden = true;
})();
