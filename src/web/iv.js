// I-V Curves tab.
//
// Sends the chosen .csv to POST /api/iv/curve on this app (127.0.0.1) and
// plots what comes back with Plotly (served locally from /vendor/). The
// backend reads and validates the file, finds the LED diameter and gives |I|
// for the log axis; this file only uploads, draws and handles the switch.
"use strict";

(() => {
  const $ = (id) => document.getElementById(id);
  const panel = $("panel-iv");
  const plot = $("iv-plot");
  let curve = null;   // last successful response
  let uploadSeq = 0;

  function scale() {
    return document.querySelector('input[name="iv-scale"]:checked').value;
  }

  function showError(message) {
    curve = null;
    if (window.Plotly) Plotly.purge(plot);   // never leave a stale plot beside an error
    plot.hidden = true;
    $("iv-empty").hidden = true;
    $("iv-error").textContent = message;
    $("iv-error").hidden = false;
  }

  function draw() {
    if (!curve) return;
    if (!window.Plotly) {
      showError("The plotting library did not load; rebuild with 'make build'.");
      return;
    }
    const log = scale() === "log";
    const trace = {
      x: curve.voltage,
      y: log ? curve.abs_current : curve.current,
      type: "scatter",
      mode: "lines+markers",
      marker: { size: 4 },
      line: { width: 1.5 },
      name: curve.filename,
      hovertemplate: "V = %{x:.4g} V<br>I = %{y:.4e} A<extra></extra>",
      connectgaps: false,
    };
    const layout = {
      title: { text: curve.title },
      xaxis: { title: { text: "Voltage (V)" }, type: "linear", zeroline: true },
      yaxis: {
        title: { text: log ? "|Current| (A)" : "Current (A)" },
        type: log ? "log" : "linear",
        exponentformat: "power",
      },
      hovermode: "closest",
      margin: { t: 60, r: 24, b: 60, l: 80 },
      paper_bgcolor: "#ffffff",
      plot_bgcolor: "#ffffff",
    };
    const config = {
      responsive: true,
      displaylogo: false,
      toImageButtonOptions: { filename: curve.filename.replace(/\.csv$/i, "") },
    };
    $("iv-error").hidden = true;
    $("iv-empty").hidden = true;
    plot.hidden = false;
    Plotly.react(plot, [trace], layout, config);
  }

  async function upload(file) {
    const seq = ++uploadSeq;
    $("iv-filename").textContent = file.name;
    const form = new FormData();
    form.append("file", file, file.name);
    try {
      const response = await fetch("/api/iv/curve", { method: "POST", body: form });
      let body = null;
      try { body = await response.json(); } catch { /* not JSON */ }
      if (seq !== uploadSeq) return; // a newer file was chosen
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
    const [file] = event.target.files;
    if (file) upload(file);
  });
  for (const radio of document.querySelectorAll('input[name="iv-scale"]')) {
    radio.addEventListener("change", draw);
  }
  panel.addEventListener("tab:shown", () => {
    if (curve && window.Plotly) Plotly.Plots.resize(plot);
  });
  plot.hidden = true;
})();
