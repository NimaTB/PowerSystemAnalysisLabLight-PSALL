# ==========================================================
# dynamic_plot.py
# ==========================================================

import http.server
import json
import math
import os
import socket
import threading
import webbrowser
from datetime import datetime

import numpy as np

# matplotlib is imported lazily inside each static plot_*() method.
# show_interactive() never touches matplotlib at all — this avoids
# matplotlib auto-selecting a GUI backend (which can pop up a blocking
# window or interfere with the browser-based interactive view) just
# because DynamicPlot was imported.


# ============================================================
# MODULE-LEVEL SERVER STATE  (same pattern as graph_plot.py)
# One server per session, shared across all DynamicPlot instances.
# ============================================================

_dp_lock           = threading.Lock()
_dp_server         = None
_dp_server_port    = None
_dp_current_data   = {}
_dp_browser_opened = False


# ============================================================
# HTML TEMPLATE — D3 interactive multi-panel plot
# ============================================================

_HTML = """\
<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Dynamic Plot — {title}</title>
<script src="https://cdnjs.cloudflare.com/ajax/libs/d3/7.8.5/d3.min.js"></script>
<style>
:root {{
  --bg:     #0f1117;
  --panel:  #1a1d27;
  --border: #2a2d3a;
  --text:   #e2e6f0;
  --muted:  #6b7089;
  --mono:   "JetBrains Mono","Consolas",monospace;
}}
* {{ box-sizing: border-box; margin: 0; padding: 0; }}
body {{ background: var(--bg); color: var(--text);
        font-family: system-ui, sans-serif; font-size: 13px;
        overflow: hidden; display: flex; flex-direction: column;
        height: 100vh; }}
#toolbar {{
  height: 44px; background: var(--panel);
  border-bottom: 1px solid var(--border);
  display: flex; align-items: center; gap: 12px;
  padding: 0 16px; flex-shrink: 0; font-size: 12px;
}}
#toolbar b {{ font-family: var(--mono); color: #4f8ef7; font-size: 13px; }}
#toolbar .sep {{ color: var(--border); }}
#case-title {{ color: var(--muted); }}
#status {{ font-size: 10px; color: #6b7089; }}
#tab-bar {{
  height: 34px; background: var(--panel);
  border-bottom: 1px solid var(--border);
  display: flex; align-items: flex-end;
  padding: 0 12px; gap: 2px; flex-shrink: 0;
}}
.tab {{
  padding: 5px 13px; font-size: 11px; font-weight: 500;
  color: var(--muted); border-radius: 4px 4px 0 0; cursor: pointer;
  border: 1px solid transparent; border-bottom: none; margin-bottom: -1px;
  transition: color .1s;
}}
.tab:hover {{ color: var(--text); }}
.tab.active {{ background: var(--bg); border-color: var(--border); color: #4f8ef7; }}
#panels {{ flex: 1; overflow: hidden; position: relative; }}
.panel {{
  position: absolute; inset: 0;
  display: none; overflow: hidden;
}}
.panel.active {{ display: flex; flex-direction: column; }}
.chart-area {{
  flex: 1; overflow: hidden; position: relative;
  background: var(--bg);
}}
svg {{ display: block; }}
.axis line, .axis path {{ stroke: var(--border); }}
.axis text {{ fill: var(--muted); font-size: 10px; font-family: var(--mono); }}
.axis-label {{ fill: var(--muted); font-size: 10px; }}
.grid line {{ stroke: var(--border); stroke-opacity: 0.5; stroke-dasharray: 3,3; }}
.grid path {{ stroke: none; }}
#legend {{
  flex-shrink: 0; background: var(--panel);
  border-top: 1px solid var(--border);
  padding: 6px 14px; display: flex; flex-wrap: wrap; gap: 12px;
}}
.leg-item {{ display: flex; align-items: center; gap: 5px;
             font-size: 10px; color: var(--muted); font-family: var(--mono); }}
.leg-swatch {{ width: 20px; height: 2.5px; border-radius: 2px; }}
#tooltip {{
  position: fixed; pointer-events: none; opacity: 0;
  background: var(--panel); border: 1px solid var(--border);
  border-radius: 6px; padding: 8px 12px;
  font-family: var(--mono); font-size: 11px; color: var(--text);
  line-height: 1.6; z-index: 500;
  transition: opacity .1s;
}}
</style>
</head>
<body>
<div id="toolbar">
  <b>PSA Dynamic</b>
  <span class="sep">|</span>
  <span id="case-title">{title}</span>
  <span class="sep">|</span>
  <span id="status">live</span>
</div>
<div id="tab-bar" id="tabs"></div>
<div id="panels"></div>
<div id="tooltip"></div>

<script>
let DATA     = {data_json};
let lastHash = DATA.hash || "";

const PAL = d3.schemeTableau10;

/* Semantic colours for eigenvalue stability classification.
   Falls back to the generic palette for any series whose label
   doesn't match one of these (e.g. ordinary time-series plots). */
const STABILITY_COLOR = {{
  "Stable"          : "#38c89a",   // green
  "COI (zero mode)" : "#f7a04f",   // orange
  "Unstable"        : "#f74f4f",   // red
}};
function colorFor(label, si) {{
  return STABILITY_COLOR[label] || PAL[si % PAL.length];
}}

/* ── build tabs + panels from DATA.plots ── */
function build() {{
  const tabBar = document.getElementById("tab-bar");
  const panels = document.getElementById("panels");
  tabBar.innerHTML = "";
  panels.innerHTML = "";

  document.getElementById("case-title").textContent = DATA.title;
  document.title = "Dynamic Plot — " + DATA.title;

  DATA.plots.forEach((plot, idx) => {{
    /* tab */
    const tab = document.createElement("div");
    tab.className = "tab" + (idx === 0 ? " active" : "");
    tab.textContent = plot.tab;
    tab.onclick = () => switchTab(idx);
    tabBar.appendChild(tab);

    /* panel */
    const panel = document.createElement("div");
    panel.className = "panel" + (idx === 0 ? " active" : "");
    panel.id = "panel-" + idx;

    const chartArea = document.createElement("div");
    chartArea.className = "chart-area";
    chartArea.id = "chart-" + idx;
    panel.appendChild(chartArea);

    const legend = document.createElement("div");
    legend.id = "legend-" + idx;
    legend.id = "legend-" + idx;
    panel.appendChild(legend);

    panels.appendChild(panel);
  }});

  /* render all panels; only first is visible */
  DATA.plots.forEach((plot, idx) => renderPanel(plot, idx));
}}

function switchTab(idx) {{
  document.querySelectorAll(".tab").forEach((t,i) =>
    t.classList.toggle("active", i === idx));
  document.querySelectorAll(".panel").forEach((p,i) =>
    p.classList.toggle("active", i === idx));
}}

/* ── participation factor heatmap ─────────────────────────────────────── */
function renderHeatmap(plot, area, legendEl, W, H) {{
  const rows = plot.row_labels;
  const cols = plot.col_labels;
  const M    = plot.matrix;          // M[row][col], normalised 0..1
  const nR   = rows.length;
  const nC   = cols.length;

  const labelW = 110;   // space reserved for row labels
  const labelH = 70;    // space reserved for column labels (rotated)

  const cellW = Math.max(16, Math.min(34, Math.floor((W - labelW - 20) / nC)));
  const cellH = Math.max(13, Math.min(24, Math.floor((H - labelH - 20) / nR)));

  const svgW = labelW + nC * cellW + 20;
  const svgH = labelH + nR * cellH + 20;

  const wrap = document.createElement("div");
  wrap.style.cssText = "width:100%;height:100%;overflow:auto;";
  area.appendChild(wrap);

  const svg = d3.select(wrap).append("svg")
    .attr("width", Math.max(svgW, W))
    .attr("height", Math.max(svgH, H));

  const color = d3.scaleSequential(d3.interpolateBlues).domain([0, 1]);
  const tip   = document.getElementById("tooltip");

  /* cells */
  for (let r = 0; r < nR; r++) {{
    for (let c = 0; c < nC; c++) {{
      const v = M[r][c];
      svg.append("rect")
        .attr("x", labelW + c * cellW)
        .attr("y", labelH + r * cellH)
        .attr("width",  cellW - 1)
        .attr("height", cellH - 1)
        .attr("fill", color(v))
        .attr("rx", 1)
        .style("cursor", "pointer")
        .on("mousemove", ev => {{
          tip.innerHTML =
            `${{rows[r]}} × ${{cols[c]}}<br>` +
            `Participation = <b>${{v.toFixed(3)}}</b><br>` +
            `λ${{c+1}} = ${{plot.eig_real[c].toFixed(4)}} ` +
            `${{plot.eig_imag[c] >= 0 ? "+" : ""}}${{plot.eig_imag[c].toFixed(4)}}j`;
          tip.style.opacity = 1;
          tip.style.left = (ev.clientX + 14) + "px";
          tip.style.top  = (ev.clientY - 8)  + "px";
        }})
        .on("mouseleave", () => {{ tip.style.opacity = 0; }});
    }}
  }}

  /* row labels (state names) */
  for (let r = 0; r < nR; r++) {{
    svg.append("text")
      .attr("x", labelW - 8)
      .attr("y", labelH + r * cellH + cellH * 0.65)
      .attr("text-anchor", "end")
      .attr("font-size", "10px")
      .attr("fill", "var(--muted)")
      .attr("font-family", "var(--mono)")
      .text(rows[r]);
  }}

  /* column labels (mode names), rotated */
  for (let c = 0; c < nC; c++) {{
    svg.append("text")
      .attr("transform",
        `translate(${{labelW + c*cellW + cellW*0.5}},${{labelH-6}}) rotate(-40)`)
      .attr("text-anchor", "start")
      .attr("font-size", "10px")
      .attr("fill", "var(--muted)")
      .attr("font-family", "var(--mono)")
      .text(cols[c]);
  }}

  /* legend: colour scale bar */
  legendEl.style.cssText =
    "flex-shrink:0;background:var(--panel);border-top:1px solid var(--border);" +
    "padding:8px 14px;display:flex;align-items:center;gap:8px;";
  const grad = "linear-gradient(to right, " +
    d3.range(0, 1.01, 0.1).map(t => color(t)).join(",") + ")";
  legendEl.innerHTML =
    `<span style="font-size:10px;color:var(--muted)">0</span>
     <div style="width:160px;height:10px;border-radius:3px;background:${{grad}}"></div>
     <span style="font-size:10px;color:var(--muted)">1 (normalised participation)</span>`;
}}

/* ── render a single panel ── */
function renderPanel(plot, idx) {{
  const area = document.getElementById("chart-" + idx);
  area.innerHTML = "";

  const legendEl = document.getElementById("legend-" + idx);
  legendEl.className = ""; /* clear */
  legendEl.id = "legend-" + idx;

  const W = area.clientWidth  || window.innerWidth;
  const H = area.clientHeight || (window.innerHeight - 78 - 34 - 42);

  if (plot.heatmap) {{
    renderHeatmap(plot, area, legendEl, W, H);
    return;
  }}

  const m = {{ t: 20, r: 20, b: 44, l: 58 }};
  const iW = W - m.l - m.r;
  const iH = H - m.t - m.b;

  const svg = d3.select(area).append("svg")
    .attr("width", W).attr("height", H);
  const g = svg.append("g").attr("transform", `translate(${{m.l}},${{m.t}})`);

  const allX = plot.series.flatMap(s => s.x);
  const allY = plot.series.flatMap(s => s.y);

  const xSc = d3.scaleLinear()
    .domain(d3.extent(allX)).nice()
    .range([0, iW]);

  const yExt = d3.extent(allY);
  const yPad = (yExt[1] - yExt[0]) * 0.08 || 0.01;
  const ySc = d3.scaleLinear()
    .domain([yExt[0] - yPad, yExt[1] + yPad])
    .range([iH, 0]);

  /* grid */
  g.append("g").attr("class","grid")
    .call(d3.axisLeft(ySc).tickSize(-iW).tickFormat(""));
  g.append("g").attr("class","grid")
    .attr("transform",`translate(0,${{iH}})`)
    .call(d3.axisBottom(xSc).tickSize(-iH).tickFormat(""));

  /* axes */
  g.append("g").attr("class","axis")
    .attr("transform",`translate(0,${{iH}})`)
    .call(d3.axisBottom(xSc).ticks(8));
  g.append("g").attr("class","axis")
    .call(d3.axisLeft(ySc).ticks(6));

  /* axis labels */
  g.append("text").attr("class","axis-label")
    .attr("x", iW/2).attr("y", iH + 36)
    .attr("text-anchor","middle").text(plot.xlabel || "Time (s)");
  g.append("text").attr("class","axis-label")
    .attr("transform","rotate(-90)")
    .attr("x", -iH/2).attr("y", -44)
    .attr("text-anchor","middle").text(plot.ylabel || "");

  /* clip path */
  svg.append("defs").append("clipPath").attr("id","clip-"+idx)
    .append("rect").attr("width",iW).attr("height",iH);

  const lineG = g.append("g").attr("clip-path",`url(#clip-${{idx}})`);

  let xScZoomed = xSc, yScZoomed = ySc;

  if (plot.scatter) {{
    /* ── SCATTER (e.g. eigenvalues): points, not connected lines ── */

    /* reference axes through origin */
    lineG.append("line")
      .attr("x1",0).attr("x2",iW).attr("y1",ySc(0)).attr("y2",ySc(0))
      .attr("stroke","var(--border)").attr("stroke-width",1);
    lineG.append("line")
      .attr("x1",xSc(0)).attr("x2",xSc(0)).attr("y1",0).attr("y2",iH)
      .attr("stroke","var(--border)").attr("stroke-width",1);

    /* flatten all series into one array of {{x,y,label,color}} points */
    const points = [];
    plot.series.forEach((s, si) => {{
      const col = colorFor(s.label, si);
      for (let i = 0; i < s.x.length; i++) {{
        points.push({{ x: s.x[i], y: s.y[i], label: s.label, color: col }});
      }}
    }});

    const dotsG = lineG.append("g").attr("class","dots");
    points.forEach(p => {{
      dotsG.append("circle")
        .attr("cx", xSc(p.x)).attr("cy", ySc(p.y))
        .attr("r", 5.5)
        .attr("fill", p.color)
        .attr("stroke", "#0f1117")
        .attr("stroke-width", 1)
        .attr("opacity", 0.9);
    }});

    /* zoom + pan: reposition points, not paths */
    const zoom = d3.zoom().scaleExtent([0.2, 80])
      .on("zoom", ev => {{
        const t  = ev.transform;
        const xz = t.rescaleX(xSc);
        const yz = t.rescaleY(ySc);
        g.select(".axis:first-of-type").call(d3.axisBottom(xz).ticks(8));
        g.select(".axis:last-of-type") .call(d3.axisLeft(yz).ticks(6));
        g.select(".grid:first-of-type").call(
          d3.axisLeft(yz).tickSize(-iW).tickFormat(""));
        g.select(".grid:last-of-type").call(
          d3.axisBottom(xz).tickSize(-iH).tickFormat(""));
        dotsG.selectAll("circle")
          .attr("cx", (_, i) => xz(points[i].x))
          .attr("cy", (_, i) => yz(points[i].y));
        xScZoomed = xz; yScZoomed = yz;
      }});

    svg.call(zoom).style("cursor","crosshair");

    /* hover: nearest point (Euclidean in screen space) */
    const tip = document.getElementById("tooltip");
    svg.on("mousemove", ev => {{
      const [mx, my] = d3.pointer(ev, g.node());
      let best = null, bestD = Infinity;
      points.forEach(p => {{
        const px = xScZoomed(p.x), py = yScZoomed(p.y);
        const d  = (px-mx)**2 + (py-my)**2;
        if (d < bestD) {{ bestD = d; best = p; }}
      }});
      if (best && bestD < 400) {{ /* within ~20px */
        tip.innerHTML =
          `<span style="color:${{best.color}}">■</span> ${{best.label}}<br>` +
          `σ = ${{best.x.toFixed(4)}}<br>jω = ${{best.y.toFixed(4)}}`;
        tip.style.opacity = 1;
        tip.style.left = (ev.clientX + 14) + "px";
        tip.style.top  = (ev.clientY - 8)  + "px";
      }} else {{
        tip.style.opacity = 0;
      }}
    }}).on("mouseleave", () => {{ tip.style.opacity = 0; }});

  }} else {{
    /* ── LINE (time-series): connected paths ── */

    plot.series.forEach((s, si) => {{
      const col = PAL[si % PAL.length];
      const lineFn = d3.line()
        .x((_,i) => xSc(s.x[i]))
        .y(v => ySc(v));

      lineG.append("path")
        .datum(s.y)
        .attr("d", lineFn)
        .attr("fill","none")
        .attr("stroke", col)
        .attr("stroke-width", 1.6)
        .attr("opacity", 0.88);
    }});

    /* zoom + pan */
    const zoom = d3.zoom().scaleExtent([0.5, 50])
      .on("zoom", ev => {{
        const t  = ev.transform;
        const xz = t.rescaleX(xSc);
        const yz = t.rescaleY(ySc);
        g.select(".axis:first-of-type").call(d3.axisBottom(xz).ticks(8));
        g.select(".axis:last-of-type") .call(d3.axisLeft(yz).ticks(6));
        g.select(".grid:first-of-type").call(
          d3.axisLeft(yz).tickSize(-iW).tickFormat(""));
        g.select(".grid:last-of-type").call(
          d3.axisBottom(xz).tickSize(-iH).tickFormat(""));
        lineG.selectAll("path").each(function(d, si) {{
          const s = plot.series[si];
          const lf = d3.line().x((_,i) => xz(s.x[i])).y(v => yz(v));
          d3.select(this).attr("d", lf(s.y));
        }});
        xScZoomed = xz; yScZoomed = yz;
      }});

    svg.call(zoom).style("cursor","crosshair");

    /* tooltip crosshair (bisect by time — valid for time-series only) */
    const tip    = document.getElementById("tooltip");
    const vline  = lineG.append("line").attr("y1",0).attr("y2",iH)
      .attr("stroke","#fff").attr("stroke-width",0.5)
      .attr("opacity",0).attr("pointer-events","none");

    svg.on("mousemove", ev => {{
      const [mx] = d3.pointer(ev, g.node());
      const t0   = xScZoomed.invert(mx);
      vline.attr("x1",mx).attr("x2",mx).attr("opacity",0.4);
      const rows = plot.series.map((s,si) => {{
        const i   = d3.bisectLeft(s.x, t0);
        const val = s.y[Math.min(i, s.y.length-1)];
        const col = PAL[si % PAL.length];
        return `<span style="color:${{col}}">■</span> ${{s.label}}: <b>${{val.toFixed(4)}}</b>`;
      }}).join("<br>");
      tip.innerHTML = `t = ${{t0.toFixed(3)}} s<br>${{rows}}`;
      tip.style.opacity = 1;
      tip.style.left = (ev.clientX + 14) + "px";
      tip.style.top  = (ev.clientY - 8)  + "px";
    }}).on("mouseleave", () => {{
      vline.attr("opacity",0);
      tip.style.opacity = 0;
    }});
  }}

  /* legend */
  legendEl.className = "";
  legendEl.setAttribute("id","legend-"+idx);
  legendEl.style.cssText =
    "flex-shrink:0;background:var(--panel);border-top:1px solid var(--border);" +
    "padding:6px 14px;display:flex;flex-wrap:wrap;gap:12px;";
  legendEl.innerHTML = plot.series.map((s,si) => {{
    const col = colorFor(s.label, si);
    return `<div class="leg-item">
      <div class="leg-swatch" style="background:${{col}}"></div>
      ${{s.label}}
    </div>`;
  }}).join("");
}}

/* ── build once ── */
build();

/* ── polling ── */
async function poll() {{
  try {{
    const r    = await fetch("/dp_data?h="+encodeURIComponent(lastHash));
    const body = await r.json();
    if (body.changed) {{
      DATA     = body.data;
      lastHash = DATA.hash || "";
      build();
    }}
    document.getElementById("status").textContent = "live";
  }} catch(e) {{
    document.getElementById("status").textContent = "reconnecting…";
  }}
  setTimeout(poll, 1000);
}}
poll();

window.addEventListener("resize", () => {{
  DATA.plots.forEach((plot, idx) => renderPanel(plot, idx));
}});
</script>
</body>
</html>"""


# ============================================================
# SERVER
# ============================================================

def _ensure_dp_server(initial_data: dict) -> int:
    global _dp_server, _dp_server_port, _dp_current_data, _dp_browser_opened

    with _dp_lock:
        _dp_current_data = initial_data

        if _dp_server is not None:
            return _dp_server_port

        with socket.socket() as s:
            s.bind(("", 0))
            port = s.getsockname()[1]

        def _make_html():
            return _HTML.format(
                title     = _dp_current_data.get("title", ""),
                data_json = json.dumps(_dp_current_data),
            ).encode("utf-8")

        class _Handler(http.server.BaseHTTPRequestHandler):

            def do_GET(self):
                if self.path == "/" or self.path.startswith("/?"):
                    body = _make_html()
                    self._send(200, "text/html; charset=utf-8", body)

                elif self.path.startswith("/dp_data"):
                    from urllib.parse import urlparse, parse_qs
                    qs       = parse_qs(urlparse(self.path).query)
                    cli_hash = qs.get("h", [""])[0]
                    srv_hash = _dp_current_data.get("hash", "")
                    changed  = cli_hash != srv_hash
                    body     = json.dumps({
                        "changed": changed,
                        "data"   : _dp_current_data if changed else {},
                    }).encode("utf-8")
                    self._send(200, "application/json", body)

                else:
                    self._send(404, "text/plain", b"not found")

            def _send(self, code, ctype, body):
                self.send_response(code)
                self.send_header("Content-Type",   ctype)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control",  "no-store")
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_):
                pass

        _dp_server      = http.server.HTTPServer(("localhost", port), _Handler)
        _dp_server_port = port

        t = threading.Thread(target=_dp_server.serve_forever, daemon=True)
        t.start()

        return port


# ============================================================
# DATA BUILDERS
# ============================================================

def _to_js_list(arr) -> list:
    """Convert numpy array to plain Python list of floats."""
    return [float(v) for v in arr]


def _build_payload(title: str, plots: list) -> dict:
    """
    plots : list of dicts, each:
        {
          "tab"   : "Rotor Angles",
          "xlabel": "Time (s)",
          "ylabel": "Angle (deg)",
          "series": [
              {"label": "Gen 1", "x": [...], "y": [...]},
              ...
          ]
        }
    """
    data = {"title": title, "plots": plots}
    data["hash"] = str(hash(json.dumps(data, sort_keys=True)))
    return data


# ============================================================
# DYNAMIC PLOT CLASS
# ============================================================

class DynamicPlot:
    """
    Visualization for power system dynamic simulations.

    Static plots  : plot_states(), plot_angles(), plot_frequencies(),
                    plot_eigenvalues(), plot_modes(), plot_voltage_profile()
    Interactive   : show_interactive()   — D3 browser view with zoom/pan
    """

    def __init__(self, case, dynamics, ssm=None, figsize=(12, 8)):
        """
        Parameters
        ----------
        case : PowerSystemCase
        dynamics : NetworkDynamics or ClassicalMachineModel
            Holds t_history / x_history after simulation.
        ssm : SmallSignalModel, optional
            If provided, enables the Participation Factors heatmap tab
            in show_interactive(). Pass the same SmallSignalModel whose
            .A was used to build `dynamics` (e.g. via set_linear_model).
        figsize : tuple
            Default size for static matplotlib figures.
        """
        self.case     = case
        self.dynamics = dynamics
        self.ssm      = ssm
        self.figsize  = figsize

        self._bus_order = [
            self.case.buses[bus_id]
            for bus_id in self.case.bus_order()
        ]

    # ======================================================
    # INTERNAL HELPERS
    # ======================================================

    @property
    def _n_buses(self) -> int:
        return self.case.n

    def _is_classical(self) -> bool:
        return type(self.dynamics).__name__ == "ClassicalMachineModel" or \
               getattr(self.dynamics, "is_classical", False)

    def _generator_buses(self) -> list:
        return list(self.case.generator_buses())

    def _ng(self) -> int:
        return len(self._generator_buses())

    def _is_swing_model(self) -> bool:
        self._require_simulation()
        return self.dynamics.x_history.shape[1] == 2 * self._ng()

    def _angle_col(self, i: int) -> int:
        return 2 * i if self._is_classical() else i

    def _omega_col(self, i: int) -> int:
        return 2 * i + 1 if self._is_classical() else self._ng() + i

    def _swing_labels(self) -> list:
        gen_buses = self._generator_buses()
        ng        = len(gen_buses)
        labels    = [""] * (2 * ng)
        for i, bus in enumerate(gen_buses):
            tag = bus.name or f"Gen{i+1}"
            labels[self._angle_col(i)] = f"δ {tag}"
            labels[self._omega_col(i)] = f"ω {tag}"
        return labels

    def _bus_label(self, idx: int) -> str:
        if idx < len(self._bus_order):
            b = self._bus_order[idx]
            return b.name or f"Bus {b.bus_id}"
        return f"Bus {idx+1}"

    def _get_output_path(self, filename) -> str:
        os.makedirs("gplots", exist_ok=True)
        if filename is None:
            filename = f"dynamic_{datetime.now().strftime('%Y%m%d_%H%M%S')}.pdf"
        return os.path.join("gplots", filename)

    def _require_simulation(self):
        if not hasattr(self.dynamics, "t_history") or \
               self.dynamics.t_history is None:
            raise ValueError(
                "No simulation results. Run simulate_linear() or simulate() first."
            )

    def _save_fig(self, fig, save, filename):
        if save:
            path = self._get_output_path(filename)
            fig.savefig(path, bbox_inches="tight", dpi=300)
            print(f"Saved: {path}")

    # ======================================================
    # INTERACTIVE — D3 BROWSER VIEW
    # ======================================================

    def show_interactive(self, block: bool = False):
        """
        Open (or update) an interactive browser plot with:
          - Zoom / pan via scroll + drag on every chart
          - Hover crosshair showing all series values at cursor time
          - Tabs:  Angles (deg) | Frequencies (pu) | All States
          - Live polling — call again after a new simulation to update

        Parameters
        ----------
        block : bool
            If True, keep the process alive until Ctrl-C.
            Use block=True when calling from a script as the last line.
            Leave False (default) in Jupyter or when chaining calls.
        """
        global _dp_current_data, _dp_browser_opened

        self._require_simulation()

        T         = _to_js_list(self.dynamics.t_history)
        X         = self.dynamics.x_history
        gen_buses = self._generator_buses()
        ng        = self._ng()
        title     = self.case.name

        plots = []

        # ── Rotor Angles tab ──────────────────────────────────────────
        if self._is_swing_model():
            angle_series = []
            for i, bus in enumerate(gen_buses):
                col  = self._angle_col(i)
                vals = [math.degrees(float(v)) for v in X[:, col]]
                angle_series.append({
                    "label": f"δ {bus.name or 'Gen'+str(i+1)}",
                    "x"    : T,
                    "y"    : vals,
                })
            plots.append({
                "tab"   : "Rotor Angles",
                "xlabel": "Time (s)",
                "ylabel": "Rotor Angle (deg)",
                "series": angle_series,
            })

            # ── Frequencies tab ───────────────────────────────────────
            freq_series = []
            for i, bus in enumerate(gen_buses):
                col  = self._omega_col(i)
                vals = [float(v) for v in X[:, col]]
                freq_series.append({
                    "label": f"ω {bus.name or 'Gen'+str(i+1)}",
                    "x"    : T,
                    "y"    : vals,
                })
            plots.append({
                "tab"   : "Frequencies",
                "xlabel": "Time (s)",
                "ylabel": "Speed Deviation (pu)",
                "series": freq_series,
            })

        # ── All States tab ────────────────────────────────────────────
        n_states = X.shape[1]
        if self._is_swing_model():
            labels = self._swing_labels()
        elif n_states == self._n_buses:
            labels = [self._bus_label(i) for i in range(n_states)]
        else:
            labels = [f"x{i+1}" for i in range(n_states)]

        all_series = [
            {"label": labels[i], "x": T, "y": [float(v) for v in X[:, i]]}
            for i in range(n_states)
        ]
        plots.append({
            "tab"   : "All States",
            "xlabel": "Time (s)",
            "ylabel": "State",
            "series": all_series,
        })

        # ── Eigenvalues tab (scatter, special handling) ───────────────
        if hasattr(self.dynamics, "A") and self.dynamics.A is not None:
            eigvals  = np.linalg.eigvals(self.dynamics.A)
            zero_tol = 1e-4   # matches SmallSignalModel._zero_tol convention

            # Three-way split:
            #   |λ| < zero_tol        → COI / zero mode (rigid-body, not a
            #                            physical instability)
            #   σ < 0 (and not COI)   → stable
            #   σ >= 0 (and not COI)  → genuinely unstable
            stable_re,   stable_im   = [], []
            coi_re,      coi_im      = [], []
            unstable_re, unstable_im = [], []

            for e in eigvals:
                sigma = float(np.real(e))
                if abs(e) < zero_tol:
                    coi_re.append(sigma); coi_im.append(float(np.imag(e)))
                elif sigma < 0:
                    stable_re.append(sigma); stable_im.append(float(np.imag(e)))
                else:
                    unstable_re.append(sigma); unstable_im.append(float(np.imag(e)))

            eig_series = []
            if stable_re:
                eig_series.append({
                    "label": "Stable",
                    "x"    : stable_re,
                    "y"    : stable_im,
                })
            if coi_re:
                eig_series.append({
                    "label": "COI (zero mode)",
                    "x"    : coi_re,
                    "y"    : coi_im,
                })
            if unstable_re:
                eig_series.append({
                    "label": "Unstable",
                    "x"    : unstable_re,
                    "y"    : unstable_im,
                })
            if eig_series:
                plots.append({
                    "tab"      : "Eigenvalues",
                    "xlabel"   : "Real part  σ",
                    "ylabel"   : "Imaginary  jω",
                    "series"   : eig_series,
                    "scatter"  : True,
                })

        # ── Participation Factors tab (heatmap) ───────────────────────
        # Requires the SmallSignalModel passed in at construction time,
        # since participation_factors() lives there, not on dynamics.
        if self.ssm is None:
            print(
                "  Note: Participation tab skipped — no SmallSignalModel "
                "supplied. Pass ssm=<your SmallSignalModel> to DynamicPlot() "
                "to enable it."
            )
        else:
            try:
                if self.ssm.eigvals is None:
                    self.ssm.eigen_analysis()

                P  = self.ssm.participation_factors()   # (2ng, 2ng)
                ev = self.ssm.eigvals

                # Normalise each column (mode) to [0,1] so the heatmap
                # always fills its colour range regardless of magnitude.
                P_abs  = np.abs(P)
                col_mx = P_abs.max(axis=0)
                col_mx[col_mx < 1e-12] = 1.0
                P_norm = P_abs / col_mx

                state_labels = self._swing_labels() if self._is_swing_model() \
                    else [f"x{i+1}" for i in range(P.shape[0])]
                mode_labels  = [f"M{i+1}" for i in range(len(ev))]

                plots.append({
                    "tab"          : "Participation",
                    "heatmap"      : True,
                    "matrix"       : P_norm.tolist(),
                    "row_labels"   : state_labels,
                    "col_labels"   : mode_labels,
                    "eig_real"     : [float(np.real(e)) for e in ev],
                    "eig_imag"     : [float(np.imag(e)) for e in ev],
                })
            except Exception as e:
                print(f"  Participation factors unavailable: {e}")

        payload     = _build_payload(title, plots)
        server_port = _ensure_dp_server(payload)

        with _dp_lock:
            _dp_current_data = payload

        url = f"http://localhost:{server_port}"

        if not _dp_browser_opened:
            print(f"\n{'='*60}")
            print(f"  Dynamic plot viewer")
            print(f"  {url}")
            print(f"{'='*60}")

            opened = False
            try:
                opened = webbrowser.open(url)
            except Exception as e:
                print(f"  webbrowser.open() raised: {e}")

            if not opened:
                print(
                    "  Could not auto-open a browser.\n"
                    f"  Copy/paste this URL manually:  {url}\n"
                )
            else:
                print("  Browser tab opened.\n")

            with _dp_lock:
                globals()["_dp_browser_opened"] = True

            print("Call show_interactive() again after a new simulation to update.\n")
        else:
            print(f"Dynamic plot updated — tab refreshes shortly. ({url})\n")

        if block:
            print("  Press Ctrl-C to quit.\n")
            try:
                import time
                while True:
                    time.sleep(1)
            except KeyboardInterrupt:
                print("\n  Stopped.")

    # ======================================================
    # STATIC MATPLOTLIB PLOTS (unchanged)
    # ======================================================

    def plot_states(self, state_names=None, save=False, filename=None):
        import matplotlib.pyplot as plt
        self._require_simulation()
        T        = self.dynamics.t_history
        X        = self.dynamics.x_history
        n_states = X.shape[1]

        if self._is_swing_model():
            gen_buses = self._generator_buses()
            fig, (ax_d, ax_w) = plt.subplots(2, 1, figsize=(10, 8), sharex=True)
            for i, bus in enumerate(gen_buses):
                tag = bus.name or f"Gen{i+1}"
                ax_d.plot(T, np.degrees(X[:, self._angle_col(i)]),
                          label=f"δ {tag}")
                ax_w.plot(T, X[:, self._omega_col(i)],
                          label=f"ω {tag}")
            ax_d.set_ylabel("Rotor Angle (deg)");  ax_d.grid(True)
            ax_d.legend(ncol=2, fontsize=8)
            ax_d.set_title(f"State Trajectories — {self.case.name}")
            ax_w.set_ylabel("Speed Deviation (pu)"); ax_w.grid(True)
            ax_w.set_xlabel("Time (s)"); ax_w.legend(ncol=2, fontsize=8)
            fig.tight_layout()
            self._save_fig(fig, save, filename)
            plt.show()
            return

        labels = state_names or (
            [self._bus_label(i) for i in range(n_states)]
            if n_states == self._n_buses
            else [f"x{i+1}" for i in range(n_states)]
        )
        fig, ax = plt.subplots(figsize=(10, 6))
        for i in range(n_states):
            ax.plot(T, X[:, i], label=labels[i] if i < len(labels) else f"x{i+1}")
        ax.set_xlabel("Time (s)"); ax.set_ylabel("State")
        ax.set_title(f"State Trajectories — {self.case.name}")
        ax.grid(True); ax.legend(ncol=2, fontsize=8)
        fig.tight_layout()
        self._save_fig(fig, save, filename)
        plt.show()

    def plot_angles(self, save=False, filename=None):
        import matplotlib.pyplot as plt
        self._require_simulation()
        if not self._is_swing_model():
            raise ValueError("plot_angles() requires a swing-equation model.")
        T = self.dynamics.t_history
        X = self.dynamics.x_history
        fig, ax = plt.subplots(figsize=(10, 5))
        for i, bus in enumerate(self._generator_buses()):
            ax.plot(T, np.degrees(X[:, self._angle_col(i)]),
                    label=f"δ {bus.name or 'Gen'+str(i+1)}")
        ax.set_xlabel("Time (s)"); ax.set_ylabel("Rotor Angle (deg)")
        ax.set_title(f"Rotor Angles — {self.case.name}")
        ax.grid(True); ax.legend(ncol=2, fontsize=8)
        fig.tight_layout()
        self._save_fig(fig, save, filename)
        plt.show()

    def plot_frequencies(self, save=False, filename=None):
        import matplotlib.pyplot as plt
        self._require_simulation()
        if not self._is_swing_model():
            raise ValueError("plot_frequencies() requires a swing-equation model.")
        T  = self.dynamics.t_history
        X  = self.dynamics.x_history
        ng = self._ng()
        fig, ax = plt.subplots(figsize=(10, 5))
        for i, bus in enumerate(self._generator_buses()):
            ax.plot(T, X[:, self._omega_col(i)],
                    label=f"ω {bus.name or 'Gen'+str(i+1)}")
        ax.set_xlabel("Time (s)"); ax.set_ylabel("Speed Deviation (pu)")
        ax.set_title(f"Rotor Frequencies — {self.case.name}")
        ax.grid(True); ax.legend(ncol=2, fontsize=8)
        fig.tight_layout()
        self._save_fig(fig, save, filename)
        plt.show()

    def plot_inputs(self, save=False, filename=None):
        import matplotlib.pyplot as plt
        if not hasattr(self.dynamics, "input_history") or \
               self.dynamics.input_history is None:
            print("No input_history available."); return
        T = np.asarray(self.dynamics.t_history)
        U = np.asarray(self.dynamics.input_history)
        fig, ax = plt.subplots(figsize=self.figsize)
        for k in range(U.shape[1]):
            ax.plot(T, U[:, k], label=f"u{k+1}")
        ax.set_xlabel("Time (s)"); ax.set_ylabel("Input")
        ax.set_title("Inputs"); ax.grid(True); ax.legend()
        fig.tight_layout()
        self._save_fig(fig, save, filename)
        plt.show()

    def plot_outputs(self, save=False, filename=None):
        import matplotlib.pyplot as plt
        if not hasattr(self.dynamics, "output_history") or \
               self.dynamics.output_history is None:
            print("No output_history available."); return
        T = np.asarray(self.dynamics.t_history)
        Y = np.asarray(self.dynamics.output_history)
        fig, ax = plt.subplots(figsize=self.figsize)
        for k in range(Y.shape[1]):
            ax.plot(T, Y[:, k], label=f"y{k+1}")
        ax.set_xlabel("Time (s)"); ax.set_ylabel("Output")
        ax.set_title("Outputs"); ax.grid(True); ax.legend()
        fig.tight_layout()
        self._save_fig(fig, save, filename)
        plt.show()

    def plot_eigenvalues(self, save=False, filename=None):
        import matplotlib.pyplot as plt
        if self.dynamics.A is None:
            raise ValueError("State matrix A not set.")
        eigvals = np.linalg.eigvals(self.dynamics.A)
        fig, ax = plt.subplots(figsize=(7, 7))
        ax.scatter(eigvals.real, eigvals.imag, s=80, zorder=3)
        ax.axhline(0, color="black", linewidth=0.8)
        ax.axvline(0, color="black", linewidth=0.8)
        xlim = ax.get_xlim()
        ax.axvspan(xlim[0], 0, alpha=0.05, color="green", label="Stable")
        ax.set_xlim(xlim)
        ax.set_xlabel("Real"); ax.set_ylabel("Imaginary")
        ax.set_title(f"Eigenvalues — {self.case.name}")
        ax.legend(fontsize=8); ax.grid(True)
        fig.tight_layout()
        self._save_fig(fig, save, filename)
        plt.show()

    def plot_modes(self, num_modes=4, save=False, filename=None):
        import matplotlib.pyplot as plt
        eigvals, eigvecs = self.dynamics.spectral_decomposition()
        n_states  = eigvecs.shape[0]
        gen_buses = self._generator_buses()
        ng        = len(gen_buses)
        if n_states == 2 * ng:
            tick_labels = self._swing_labels()
        elif n_states == self._n_buses:
            tick_labels = [self._bus_label(i) for i in range(n_states)]
        else:
            tick_labels = [f"x{i+1}" for i in range(n_states)]

        fig, axs = plt.subplots(num_modes, 1, figsize=(10, 2.5*num_modes))
        if num_modes == 1:
            axs = [axs]
        for k in range(num_modes):
            lam     = eigvals[k]
            im_str  = f" ± {abs(lam.imag):.4f}j" if abs(lam.imag) > 1e-8 else ""
            axs[k].bar(np.arange(n_states)+1, np.real(eigvecs[:, k]))
            axs[k].set_title(f"Mode {k+1}   λ = {lam.real:.4f}{im_str}", fontsize=9)
            axs[k].set_xticks(np.arange(n_states)+1)
            axs[k].set_xticklabels(tick_labels, rotation=45,
                                   ha="right", fontsize=7)
            axs[k].grid(True)
        fig.suptitle(f"Mode Shapes — {self.case.name}", y=1.01)
        fig.tight_layout()
        self._save_fig(fig, save, filename)
        plt.show()

    def plot_voltage_profile(self, save=False, filename=None):
        import matplotlib.pyplot as plt
        bus_names = [bus.name for bus in self._bus_order]
        vm        = [bus.vm   for bus in self._bus_order]
        vmin      = [bus.vmin for bus in self._bus_order]
        vmax      = [bus.vmax for bus in self._bus_order]
        x         = np.arange(len(bus_names))
        fig, ax   = plt.subplots(figsize=(max(8, len(bus_names)), 5))
        ax.bar(x, vm, width=0.5, label="Vm (pu)", zorder=3)
        ax.step(np.append(x-0.25, x[-1]+0.25), np.append(vmin, vmin[-1]),
                color="red",   linestyle="--", linewidth=1.2,
                label="Vmin",  where="post")
        ax.step(np.append(x-0.25, x[-1]+0.25), np.append(vmax, vmax[-1]),
                color="green", linestyle="--", linewidth=1.2,
                label="Vmax",  where="post")
        ax.set_xticks(x)
        ax.set_xticklabels(bus_names, rotation=45, ha="right")
        ax.set_ylabel("Voltage Magnitude (pu)")
        ax.set_title(f"Voltage Profile — {self.case.name}")
        ax.legend(); ax.grid(True, axis="y")
        fig.tight_layout()
        self._save_fig(fig, save, filename)
        plt.show()