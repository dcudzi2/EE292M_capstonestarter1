// GaN LED stack visualizer page.
//
// The page holds the stack being edited (layers bottom first, exactly the
// API's request body), sends it to POST /api/stack/layout on every change, and
// draws the layout that comes back. All geometry, labels, unit conversions,
// totals and default colours come from the backend; this file only edits the
// stack and draws.
"use strict";

const SVG_NS = "http://www.w3.org/2000/svg";
const FONT = "Arial, Helvetica, sans-serif";
const MARGIN = 20;          // around the stack, in diagram units
const LABEL_SPACE = 250;   // room for thickness labels right of the stack
const PNG_SCALE = 3;        // export resolution multiplier
const LAYOUT_DELAY_MS = 200;

const state = {
  presets: null,   // GET /api/presets
  layers: [],      // bottom (substrate) first
  layout: null,    // last successful layout
  outlines: true,  // draw a black outline around each box
  requestSeq: 0,
  nextId: 1,
};

const $ = (id) => document.getElementById(id);

// --- small DOM helpers --------------------------------------------------------

function el(tag, attrs = {}, children = []) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (key === "text") node.textContent = value;
    else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else if (value !== false && value !== null && value !== undefined) node.setAttribute(key, value);
  }
  for (const child of children) node.append(child);
  return node;
}

function svgEl(tag, attrs = {}) {
  const node = document.createElementNS(SVG_NS, tag);
  for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, String(value));
  return node;
}

function materialInfo(value) {
  return state.presets.materials.find((m) => m.value === value);
}

function newId(prefix) {
  const taken = new Set(state.layers.map((l) => l.id));
  let id;
  do { id = `${prefix}-${state.nextId++}`; } while (taken.has(id));
  return id;
}

// --- talking to the backend ----------------------------------------------------

async function fetchJson(url, options) {
  const response = await fetch(url, options);
  let body = null;
  try { body = await response.json(); } catch { /* not JSON */ }
  if (!response.ok) {
    const detail = body && typeof body.detail === "string" ? body.detail : `HTTP ${response.status}`;
    throw new Error(detail);
  }
  return body;
}

let layoutTimer = null;
function scheduleLayout() {
  clearTimeout(layoutTimer);
  layoutTimer = setTimeout(requestLayout, LAYOUT_DELAY_MS);
}

async function requestLayout() {
  const seq = ++state.requestSeq;
  try {
    const layout = await fetchJson("/api/stack/layout", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ layers: state.layers }),
    });
    if (seq !== state.requestSeq) return; // a newer request is on its way
    showLayout(layout);
  } catch (error) {
    if (seq !== state.requestSeq) return;
    showError(error.message);
  }
}

function showLayout(layout) {
  state.layout = layout;
  $("error").hidden = true;
  drawDiagram(layout);
  syncColorPickers(layout);
  $("totals").textContent =
    `Epitaxial stack: ${layout.epi_thickness_label} · including substrate: ${layout.total_thickness_label}`;
  setExportEnabled(true);
}

// An error never sits beside a stale diagram: clear the drawing first.
function showError(message) {
  state.layout = null;
  $("diagram").replaceChildren();
  $("diagram").removeAttribute("viewBox");
  $("totals").textContent = "";
  $("error").textContent = message;
  $("error").hidden = false;
  setExportEnabled(false);
}

function setExportEnabled(enabled) {
  for (const id of ["download-svg", "download-png", "copy-png"]) $(id).disabled = !enabled;
}

function setStatus(message) {
  $("status").textContent = message;
}

// --- drawing ------------------------------------------------------------------------

function appendFormula(textNode, parts, size) {
  for (const part of parts) {
    if (part.sub) {
      const sub = svgEl("tspan", { dy: size * 0.3, "font-size": size * 0.72 });
      sub.textContent = part.text;
      textNode.append(sub);
      const back = svgEl("tspan", { dy: -size * 0.3 });
      back.textContent = "​"; // restores the baseline for the next run
      textNode.append(back);
    } else {
      const run = svgEl("tspan");
      run.textContent = part.text;
      textNode.append(run);
    }
  }
}

function plainText(parts) {
  return parts.map((p) => p.text).join("");
}

function drawSubstrateBreak(svg, x, y, w, h) {
  // Two parallel waves across the substrate mark it as cut short (not to scale).
  const mid = y + h * 0.55;
  const amp = 4;
  const gap = 7;
  const steps = 16;
  const wave = (offset, reverse) => {
    const points = [];
    for (let i = 0; i <= steps; i++) {
      const t = reverse ? steps - i : i;
      const px = x + (w * t) / steps;
      const py = mid + offset + (t % 2 === 0 ? -amp : amp);
      points.push(`${px.toFixed(1)},${py.toFixed(1)}`);
    }
    return points;
  };
  const top = wave(-gap / 2, false);
  const bottom = wave(gap / 2, true);
  // The white band always marks the break; its outline follows "Show layer outlines".
  const outline = state.outlines ? { stroke: "#333333", "stroke-width": 0.8 } : { stroke: "none" };
  svg.append(svgEl("polygon", { points: [...top, ...bottom].join(" "), fill: "#ffffff", ...outline }));
}

function drawDiagram(layout) {
  const svg = $("diagram");
  svg.replaceChildren();
  const x = MARGIN;
  const width = layout.width + MARGIN * 2 + LABEL_SPACE;
  const height = layout.height + MARGIN * 2;
  svg.setAttribute("viewBox", `0 0 ${width} ${height}`);
  svg.setAttribute("width", width);
  svg.setAttribute("height", height);
  svg.setAttribute("font-family", FONT);
  svg.append(svgEl("rect", { x: 0, y: 0, width, height, fill: "#ffffff" }));

  const right = x + layout.width;
  for (const block of layout.blocks) {
    const y = MARGIN + block.y;
    const outline = state.outlines
      ? { stroke: "#333333", "stroke-width": block.labelled ? 1 : 0.5 }
      : { stroke: "none" };
    svg.append(svgEl("rect", { x, y, width: layout.width, height: block.height, fill: block.fill, ...outline }));
    if (block.role === "substrate") drawSubstrateBreak(svg, x, y, layout.width, block.height);
    if (!block.labelled) continue;

    const cy = block.role === "substrate" ? y + block.height * 0.28 : y + block.height / 2;
    const formula = plainText(block.formula);
    const twoLines = formula && formula !== block.title;
    const title = svgEl("text", {
      x: x + layout.width / 2, y: twoLines ? cy - 7 : cy, "text-anchor": "middle",
      "dominant-baseline": "middle", "font-size": 13, "font-weight": "bold", fill: block.text_color,
    });
    title.textContent = block.title;
    svg.append(title);
    if (twoLines) {
      const chem = svgEl("text", {
        x: x + layout.width / 2, y: cy + 9, "text-anchor": "middle",
        "dominant-baseline": "middle", "font-size": 12, fill: block.text_color,
      });
      appendFormula(chem, block.formula, 12);
      svg.append(chem);
    }

    svg.append(svgEl("line", {
      x1: right, y1: cy, x2: right + 12, y2: cy, stroke: "#333333", "stroke-width": 1,
    }));
    const doped = Boolean(block.doping_label);
    const label = svgEl("text", {
      x: right + 16, y: doped ? cy - 7 : cy, "dominant-baseline": "middle", "font-size": 13,
      fill: "#111111",
    });
    label.textContent = block.thickness_label;
    svg.append(label);
    if (doped) {
      const dopant = svgEl("text", {
        x: right + 16, y: cy + 8, "dominant-baseline": "middle", "font-size": 12, fill: "#444444",
      });
      dopant.textContent = block.doping_label;
      svg.append(dopant);
    }
  }

  for (const group of layout.groups) {
    const y0 = MARGIN + group.y;
    const y1 = y0 + group.height;
    const bx = right + 8;
    svg.append(svgEl("path", {
      d: `M ${right + 2} ${y0} H ${bx} V ${y1} H ${right + 2} M ${bx} ${(y0 + y1) / 2} H ${bx + 6}`,
      fill: "none", stroke: "#333333", "stroke-width": 1,
    }));
    const doped = Boolean(group.doping_label);
    const cy = (y0 + y1) / 2 - (doped ? 7 : 0);
    const title = svgEl("text", {
      x: bx + 10, y: cy - 8, "dominant-baseline": "middle", "font-size": 13, fill: "#111111",
    });
    const name = svgEl("tspan", { "font-weight": "bold" });
    name.textContent = `${group.title}: `;
    title.append(name);
    appendFormula(title, group.formula, 13);
    svg.append(title);
    const thickness = svgEl("text", {
      x: bx + 10, y: cy + 9, "dominant-baseline": "middle", "font-size": 12, fill: "#111111",
    });
    thickness.textContent = group.thickness_label;
    svg.append(thickness);
    if (doped) {
      const dopant = svgEl("text", {
        x: bx + 10, y: cy + 24, "dominant-baseline": "middle", "font-size": 12, fill: "#444444",
      });
      dopant.textContent = group.doping_label;
      svg.append(dopant);
    }
  }
}

// --- export -------------------------------------------------------------------------

function svgString() {
  const clone = $("diagram").cloneNode(true);
  clone.setAttribute("xmlns", SVG_NS);
  return '<?xml version="1.0" encoding="UTF-8"?>\n' + new XMLSerializer().serializeToString(clone);
}

function download(blob, filename) {
  const url = URL.createObjectURL(blob);
  const link = el("a", { href: url, download: filename });
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function pngBlob() {
  return new Promise((resolve, reject) => {
    const svg = $("diagram");
    const width = Number(svg.getAttribute("width"));
    const height = Number(svg.getAttribute("height"));
    const url = URL.createObjectURL(new Blob([svgString()], { type: "image/svg+xml" }));
    const image = new Image();
    image.onload = () => {
      const canvas = document.createElement("canvas");
      canvas.width = width * PNG_SCALE;
      canvas.height = height * PNG_SCALE;
      const ctx = canvas.getContext("2d");
      ctx.drawImage(image, 0, 0, canvas.width, canvas.height);
      URL.revokeObjectURL(url);
      canvas.toBlob((blob) => (blob ? resolve(blob) : reject(new Error("PNG export failed"))), "image/png");
    };
    image.onerror = () => {
      URL.revokeObjectURL(url);
      reject(new Error("Could not render the diagram to PNG"));
    };
    image.src = url;
  });
}

async function copyPng() {
  if (!navigator.clipboard || typeof ClipboardItem === "undefined") {
    setStatus("This browser cannot copy images; use Download PNG instead.");
    return;
  }
  try {
    await navigator.clipboard.write([new ClipboardItem({ "image/png": pngBlob() })]);
    setStatus("Diagram copied. Paste it into your slides.");
  } catch (error) {
    setStatus(`Copy failed (${error.message}); use Download PNG instead.`);
  }
}

// --- editing the stack ----------------------------------------------------------

function defaultFilm(material = "GaN", thickness = 100) {
  return {
    material, custom_material: null, composition: null, doping: "none",
    dopant: null, concentration: null, thickness, unit: "nm", color: null,
  };
}

function addFilm() {
  state.layers.push({ kind: "film", id: newId("layer"), title: "New layer", film: defaultFilm() });
  changed(true);
}

function addMqw() {
  state.layers.push({
    kind: "mqw", id: newId("mqw"), title: "Quantum wells", periods: 3,
    well: { ...defaultFilm("InGaN", 3), composition: 0.15 },
    barrier: defaultFilm("GaN", 12),
  });
  changed(true);
}

function moveLayer(index, delta) {
  const target = index + delta;
  if (target < 1 || target >= state.layers.length) return; // substrate stays at the bottom
  [state.layers[index], state.layers[target]] = [state.layers[target], state.layers[index]];
  changed(true);
}

function deleteLayer(index) {
  state.layers.splice(index, 1);
  changed(true);
}

function resetStack() {
  state.layers = structuredClone(state.presets.default_stack.layers);
  changed(true);
}

// Structural changes re-render the form; value edits only re-request the layout.
function changed(structural) {
  if (structural) renderEditor();
  scheduleLayout();
}

function numberOrNull(value) {
  return value === "" ? null : Number(value);
}

// A dopant and concentration only belong to n- or p-type films.
function setDoping(film, doping) {
  film.doping = doping;
  if (doping !== "n" && doping !== "p") {
    film.dopant = null;
    film.concentration = null;
  }
}

function filmEditor(film, { substrate, layerId, role }) {
  const info = materialInfo(film.material);
  const materials = state.presets.materials.filter((m) => !substrate || m.substrate);

  const material = el("select", {
    "aria-label": "Material",
    onchange: (e) => {
      film.material = e.target.value;
      const next = materialInfo(film.material);
      film.composition = next.composition_element ? (film.composition ?? 0.15) : null;
      film.custom_material = film.material === "other" ? (film.custom_material ?? "") : null;
      if (!next.dopable) setDoping(film, "none");
      changed(true);
    },
  }, materials.map((m) => el("option", { value: m.value, text: m.label, selected: m.value === film.material })));

  const fields = [el("label", { class: "field" }, ["Material", material])];

  if (film.material === "other") {
    fields.push(el("label", { class: "field" }, [
      "Material name",
      el("input", {
        type: "text", maxlength: 40, value: film.custom_material ?? "", placeholder: "e.g. Ni/Au",
        oninput: (e) => { film.custom_material = e.target.value; changed(false); },
      }),
    ]));
  }

  if (info.composition_element) {
    fields.push(el("label", { class: "field" }, [
      `${info.composition_element} fraction x`,
      el("input", {
        type: "number", min: 0, max: 1, step: 0.01, value: film.composition ?? "",
        oninput: (e) => { film.composition = numberOrNull(e.target.value); changed(false); },
      }),
    ]));
  }

  if (info.dopable) {
    fields.push(el("label", { class: "field" }, [
      "Doping",
      el("select", {
        onchange: (e) => { setDoping(film, e.target.value); changed(true); },
      }, state.presets.dopings.map((d) => el("option", {
        value: d, text: d === "none" ? "none" : `${d}-type`.replace("u-type", "unintentional (u)"),
        selected: d === film.doping,
      }))),
    ]));
  }

  if (film.doping === "n" || film.doping === "p") {
    fields.push(el("label", { class: "field" }, [
      "Dopant",
      el("input", {
        type: "text", maxlength: 10, value: film.dopant ?? "",
        placeholder: film.doping === "p" ? "e.g. Mg" : "e.g. Si",
        oninput: (e) => { film.dopant = e.target.value.trim() || null; changed(false); },
      }),
    ]));
    fields.push(el("label", { class: "field" }, [
      "Concentration (cm⁻³)",
      el("input", {
        type: "number", min: 1e14, max: 1e22, step: "any",
        // Show what was typed in e-notation (2e19), not 20000000000000000000.
        value: film.concentration == null ? "" : film.concentration.toExponential().replace("e+", "e"),
        placeholder: "e.g. 2e19",
        oninput: (e) => { film.concentration = numberOrNull(e.target.value); changed(false); },
      }),
    ]));
  }

  fields.push(el("label", { class: "field" }, [
    "Thickness",
    el("div", { class: "thickness-row" }, [
      el("input", {
        type: "number", min: 0, step: "any", value: film.thickness ?? "", "aria-label": "Thickness",
        oninput: (e) => { film.thickness = numberOrNull(e.target.value); changed(false); },
      }),
      el("select", {
        "aria-label": "Unit",
        onchange: (e) => { film.unit = e.target.value; changed(false); },
      }, state.presets.units.map((u) => el("option", {
        value: u, text: u === "um" ? "µm" : u, selected: u === film.unit,
      }))),
    ]),
  ]));

  // The picker shows whatever colour the backend drew; it is synced after each layout.
  const picker = el("input", {
    type: "color", "aria-label": "Fill colour", "data-layer-id": layerId, "data-role": role,
    oninput: (e) => { film.color = e.target.value; changed(false); },
  });
  const auto = el("button", {
    type: "button", class: "secondary", text: "Auto", title: "Use the material's default colour",
    onclick: () => { film.color = null; changed(false); },
  });
  fields.push(el("label", { class: "field" }, ["Colour", el("div", { class: "color-row" }, [picker, auto])]));

  return el("div", { class: "film-editor" }, fields);
}

function layerCard(layer, index) {
  const isSubstrate = layer.kind === "substrate";
  const count = state.layers.length;
  const badge = { substrate: "substrate", film: "layer", mqw: "quantum wells" }[layer.kind];

  const head = el("div", { class: "layer-head" }, [
    el("input", {
      class: "title-input", type: "text", maxlength: 60, value: layer.title,
      placeholder: "Layer title", "aria-label": "Layer title",
      oninput: (e) => { layer.title = e.target.value; changed(false); },
    }),
    el("span", { class: "badge", text: badge }),
  ]);
  if (!isSubstrate) {
    head.append(el("div", { class: "layer-actions" }, [
      el("button", {
        type: "button", text: "▲", title: "Move up", "aria-label": "Move layer up",
        disabled: index === count - 1, onclick: () => moveLayer(index, 1),
      }),
      el("button", {
        type: "button", text: "▼", title: "Move down", "aria-label": "Move layer down",
        disabled: index === 1, onclick: () => moveLayer(index, -1),
      }),
      el("button", {
        type: "button", class: "delete", text: "✕", title: "Delete layer", "aria-label": "Delete layer",
        onclick: () => deleteLayer(index),
      }),
    ]));
  }

  const body = [head];
  if (layer.kind === "mqw") {
    body.push(el("label", { class: "field inline" }, [
      "Number of quantum wells",
      el("input", {
        type: "number", min: 1, max: state.presets.max_periods, step: 1, value: layer.periods,
        oninput: (e) => { layer.periods = numberOrNull(e.target.value); changed(false); },
      }),
    ]));
    body.push(el("div", { class: "sub-heading", text: "Well" }));
    body.push(filmEditor(layer.well, { substrate: false, layerId: layer.id, role: "well" }));
    body.push(el("div", { class: "sub-heading", text: "Barrier (between wells, and caps)" }));
    body.push(filmEditor(layer.barrier, { substrate: false, layerId: layer.id, role: "barrier" }));
    const capBox = (key, text) => el("label", { class: "field inline" }, [
      el("input", {
        type: "checkbox", checked: layer[key] !== false,
        onchange: (e) => { layer[key] = e.target.checked; changed(false); },
      }),
      text,
    ]);
    body.push(el("div", { class: "cap-row" }, [
      capBox("top_barrier", "Top barrier cap"),
      capBox("bottom_barrier", "Bottom barrier cap"),
    ]));
  } else {
    body.push(filmEditor(layer.film, { substrate: isSubstrate, layerId: layer.id, role: layer.kind }));
  }
  return el("li", { class: `layer-card kind-${layer.kind}`, "data-layer-id": layer.id }, body);
}

function renderEditor() {
  // Shown top to bottom, like the diagram; state is bottom first.
  const cards = state.layers.map(layerCard).reverse();
  $("layer-list").replaceChildren(...cards);
  if (state.layout) syncColorPickers(state.layout);
}

function syncColorPickers(layout) {
  for (const picker of document.querySelectorAll('input[type="color"]')) {
    const block = layout.blocks.find(
      (b) => b.layer_id === picker.dataset.layerId && b.role === picker.dataset.role,
    );
    if (block) picker.value = block.fill;
  }
  for (const card of document.querySelectorAll(".layer-card")) {
    const block = layout.blocks.find((b) => b.layer_id === card.dataset.layerId && b.role !== "barrier");
    if (block) card.style.borderLeftColor = block.fill;
  }
}

// --- start-up ---------------------------------------------------------------------

async function init() {
  $("add-film").addEventListener("click", addFilm);
  $("add-mqw").addEventListener("click", addMqw);
  $("reset-stack").addEventListener("click", resetStack);
  $("download-svg").addEventListener("click", () =>
    download(new Blob([svgString()], { type: "image/svg+xml" }), "led-stack.svg"));
  $("download-png").addEventListener("click", async () => {
    try { download(await pngBlob(), "led-stack.png"); } catch (error) { setStatus(error.message); }
  });
  $("copy-png").addEventListener("click", copyPng);
  $("show-outlines").addEventListener("change", (e) => {
    state.outlines = e.target.checked;
    if (state.layout) drawDiagram(state.layout);
  });

  try {
    state.presets = await fetchJson("/api/presets");
  } catch (error) {
    showError(`Could not load presets: ${error.message}`);
    return;
  }
  resetStack();
}

init();
