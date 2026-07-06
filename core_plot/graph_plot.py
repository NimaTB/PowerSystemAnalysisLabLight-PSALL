"""
graph_plot.py

Power network visualizer with two modes:

    plot.show()              — static matplotlib figure
    plot.save("file.pdf")    — static PDF save
    plot.show_interactive()  — opens/updates a persistent browser tab

Interactive mode
----------------
A single HTTP server is started the first time show_interactive() is
called and kept alive for the entire Python session (daemon thread).
Every subsequent call to show_interactive() — even for a different case
or after a new solver run — pushes new data to the same browser tab via
a lightweight polling endpoint.  The browser tab never needs to be
closed or refreshed manually.

Server lifecycle
----------------
- First call  : server starts on a free port, browser opens once
- Later calls : only the data endpoint is updated; browser polls and
                re-renders automatically (no page reload)
- Session end : daemon thread exits with the Python process

Zoom behaviour
--------------
  zoom < 1.5×   bus circle + id only
  1.5–3×        id + type + pg/pd
  > 3×          full bus label + branch labels
"""

import http.server
import json
import os
import socket
import threading
import webbrowser
from datetime import datetime

import matplotlib.patches as mpatches
import matplotlib.pyplot as plt
import networkx as nx
import numpy as np
from matplotlib.patches import Polygon, Wedge


# ============================================================
# COLOUR CONSTANTS
# ============================================================

COL_LOAD      = "#D85A30"
COL_GEN_FILL  = "#1D9E75"
COL_GEN_BG    = "#E1F5EE"
COL_EDGE      = "#444441"
COL_FLOW_LOW  = "#B5D4F4"
COL_FLOW_MID  = "#97C459"
COL_FLOW_HIGH = "#EF9F27"
COL_ARROW     = "#2C2C2A"
COL_LABEL_BG  = "white"


# ============================================================
# MODULE-LEVEL SERVER STATE
# Shared across all GraphPlot instances in a session.
# ============================================================

_server_lock    = threading.Lock()
_server         = None          # HTTPServer instance
_server_port    = None          # int
_current_data   = {}            # dict served at /data endpoint
_browser_opened = False         # open browser only once


# ============================================================
# HTML TEMPLATE
# Polls /data every 800 ms; re-renders only when data changes.
# ============================================================

_HTML_TEMPLATE = """\
<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Power Network — {case_name}</title>
<script src="https://cdnjs.cloudflare.com/ajax/libs/d3/7.8.5/d3.min.js"></script>
<style>
* {{ box-sizing: border-box; margin: 0; padding: 0; }}
body {{ background: #f8f8f6; font-family: system-ui, sans-serif; overflow: hidden; }}
#toolbar {{
  position: fixed; top: 0; left: 0; right: 0; height: 40px;
  background: #fff; border-bottom: 0.5px solid #ccc;
  display: flex; align-items: center; gap: 12px; padding: 0 14px;
  z-index: 100; font-size: 13px; color: #444;
}}
#toolbar b {{ font-weight: 600; }}
#case-name  {{ font-weight: 500; color: #222; }}
#status     {{ font-size: 11px; color: #aaa; margin-left: 4px; }}
#zoom-level {{ font-size: 12px; color: #888; min-width: 60px; }}
#reset-btn  {{
  margin-left: auto; padding: 4px 12px; font-size: 12px;
  border: 0.5px solid #bbb; border-radius: 6px;
  background: #fff; cursor: pointer;
}}
#reset-btn:hover {{ background: #f0f0f0; }}
svg {{ display: block; margin-top: 40px; cursor: grab; }}
svg:active {{ cursor: grabbing; }}
.flash {{ animation: flash 0.4s ease; }}
@keyframes flash {{ 0%,100%{{opacity:1}} 50%{{opacity:0.4}} }}
</style>
</head>
<body>
<div id="toolbar">
  <b>PSA</b>
  <span style="color:#ddd">|</span>
  <span id="case-name">{case_name}</span>
  <span id="status">live</span>
  <span style="color:#ddd">|</span>
  <span style="color:#888;font-size:11px">scroll=zoom · drag canvas=pan · drag node=move</span>
  <span id="zoom-level">1.0×</span>
  <button id="reset-btn">Reset view</button>
</div>
<svg id="main"></svg>

<script>
/* ── initial data baked in at page-load ── */
let DATA     = {data_json};
let lastHash = DATA.hash || "";

const W = window.innerWidth;
const H = window.innerHeight - 40;
const svg = d3.select("#main").attr("width", W).attr("height", H);

/* ── defs ── */
const defs = svg.append("defs");
defs.append("marker")
  .attr("id","arrow").attr("viewBox","0 -4 8 8")
  .attr("refX",7).attr("refY",0)
  .attr("markerWidth",5).attr("markerHeight",5)
  .attr("orient","auto")
  .append("path").attr("d","M0,-4L8,0L0,4").attr("fill","#2C2C2A");

const root  = svg.append("g");
const brG   = root.append("g");   /* branches behind nodes */
const buG   = root.append("g");   /* bus nodes on top      */
const legG  = svg.append("g");    /* legend fixed to SVG   */

const zoom = d3.zoom().scaleExtent([0.1, 30])
  .on("zoom", ev => {{
    root.attr("transform", ev.transform);
    const k = ev.transform.k;
    document.getElementById("zoom-level").textContent = k.toFixed(1) + "×";
    updateLabels(k);
  }});
svg.call(zoom);

document.getElementById("reset-btn").onclick = () =>
  svg.transition().duration(350).call(zoom.transform, d3.zoomIdentity);

/* ── positions (mutable; survive re-renders on poll) ── */
let pos = {{}};

/* ── full render from DATA ── */
function render() {{
  const R   = DATA.node_radius * Math.min(W, H);
  const GAP = R * 0.18;
  const arc = d3.arc().outerRadius(R).innerRadius(0);

  const busMap = {{}};
  DATA.buses.forEach(b => {{ busMap[b.id] = b; }});

  /* preserve manually-dragged positions; init new buses */
  DATA.buses.forEach(b => {{
    if (!pos[b.id]) {{
      pos[b.id] = {{ x: b.x * (W - 100) + 50, y: b.y * (H - 100) + 50 }};
    }}
  }});

  /* ── branch render ── */
  brG.selectAll("*").remove();

  function flowColor(frac) {{
    if (frac > 0.80) return "#EF9F27";
    if (frac > 0.25) return "#97C459";
    return "#B5D4F4";
  }}

  DATA.branches.forEach(br => {{
    const a = pos[br.from], b = pos[br.to];
    if (!a || !b) return;
    const dx=b.x-a.x, dy=b.y-a.y, L=Math.hypot(dx,dy);
    if (L < 1) return;
    const tx=dx/L, ty=dy/L, nx=-ty, ny=tx;

    const g = brG.append("g").attr("class","br").attr("data-id", br.id);

    [-1,1].forEach(s => g.append("line").attr("class","brline")
      .attr("x1",a.x+s*GAP*nx).attr("y1",a.y+s*GAP*ny)
      .attr("x2",b.x+s*GAP*nx).attr("y2",b.y+s*GAP*ny)
      .attr("stroke","#444441").attr("stroke-width",1.0)
      .attr("stroke-linecap","round"));

    const frac=Math.min(Math.abs(br.flow)/(Math.abs(br.flow_max)||1),1);
    const mx=(a.x+b.x)/2, my=(a.y+b.y)/2, hl=frac*L/2;
    const pts=[
      [mx-hl*tx+GAP*nx,my-hl*ty+GAP*ny],[mx+hl*tx+GAP*nx,my+hl*ty+GAP*ny],
      [mx+hl*tx-GAP*nx,my+hl*ty-GAP*ny],[mx-hl*tx-GAP*nx,my-hl*ty-GAP*ny],
    ];
    g.append("polygon").attr("class","brfill")
      .attr("points",pts.map(p=>p.join(",")).join(" "))
      .attr("fill",flowColor(frac)).attr("opacity",0.88);

    const al=Math.min(18,0.25*L), dir=br.flow>=0?1:-1;
    g.append("line").attr("class","brarrow")
      .attr("x1",mx).attr("y1",my)
      .attr("x2",mx+dir*al*tx).attr("y2",my+dir*al*ty)
      .attr("stroke","#2C2C2A").attr("stroke-width",1.8)
      .attr("marker-end","url(#arrow)");

    const lx=mx+14*nx, ly=my+14*ny;
    const lg=g.append("g").attr("class","brlabel").style("opacity",0);
    const bg=lg.append("rect").attr("fill","white")
      .attr("stroke","#aaa").attr("stroke-width",0.4).attr("rx",3);
    const lt=lg.append("text").attr("x",lx).attr("y",ly)
      .attr("text-anchor","middle").attr("dominant-baseline","middle")
      .attr("font-size","9").attr("fill","#333")
      .text("br"+br.id+"  "+br.flow.toFixed(1)+" MW");
    requestAnimationFrame(()=>{{
      try{{
        const bb=lt.node().getBBox();
        bg.attr("x",bb.x-3).attr("y",bb.y-2)
          .attr("width",bb.width+6).attr("height",bb.height+4);
      }}catch(e){{}}
    }});
  }});

  /* ── bus render ── */
  buG.selectAll("*").remove();

  DATA.buses.forEach(bus => {{
    const {{x,y}} = pos[bus.id];
    const pg=bus.pg||0, pd=bus.pd||0, pgm=bus.pg_max||1;
    const g=buG.append("g").attr("class","busnode").attr("data-id",bus.id)
      .style("cursor","grab");

    if (bus.bus_type==="SLACK")
      g.append("circle").attr("cx",x).attr("cy",y).attr("r",R*1.22)
        .attr("fill","none").attr("stroke","#444").attr("stroke-width",1.2);

    g.append("path").attr("class","busarc")
      .attr("transform","translate("+x+","+y+")")
      .attr("d",arc({{startAngle:-Math.PI/2,endAngle:Math.PI/2}}))
      .attr("fill","#E1F5EE").attr("stroke","#444441").attr("stroke-width",0.7);

    if (pg>0) {{
      const f=Math.min(pg/pgm,1);
      g.append("path").attr("class","busarc")
        .attr("transform","translate("+x+","+y+")")
        .attr("d",arc({{startAngle:-Math.PI/2,endAngle:-Math.PI/2+Math.PI*f}}))
        .attr("fill","#1D9E75").attr("stroke","none");
    }}

    g.append("path").attr("class","busarc")
      .attr("transform","translate("+x+","+y+")")
      .attr("d",arc({{startAngle:Math.PI/2,endAngle:3*Math.PI/2}}))
      .attr("fill",pd>0?"#D85A30":"white")
      .attr("stroke","#444441").attr("stroke-width",0.7);

    g.append("text").attr("class","lid")
      .attr("x",x).attr("y",y)
      .attr("text-anchor","middle").attr("dominant-baseline","middle")
      .attr("font-size",Math.max(8,R*0.55))
      .attr("font-weight","500").attr("fill","#111")
      .attr("pointer-events","none")
      .text(bus.id);

    const md=g.append("text").attr("class","lmed")
      .attr("x",x).attr("y",y+R+10)
      .attr("text-anchor","middle")
      .attr("font-size","9").attr("fill","#444")
      .style("opacity",0).attr("pointer-events","none");
    md.append("tspan").attr("x",x).attr("dy",0).text(bus.bus_type);
    md.append("tspan").attr("x",x).attr("dy","1.15em")
      .text("G:"+pg.toFixed(0)+" L:"+pd.toFixed(0)+" MW");

    const fl=g.append("text").attr("class","lfull")
      .attr("x",x).attr("y",y+R+10)
      .attr("text-anchor","middle")
      .attr("font-size","9").attr("fill","#333")
      .style("opacity",0).attr("pointer-events","none");
    fl.append("tspan").attr("x",x).attr("dy",0)
      .text(bus.bus_type+(bus.name?"  "+bus.name:""));
    fl.append("tspan").attr("x",x).attr("dy","1.2em")
      .text("G "+pg.toFixed(1)+" / "+pd.toFixed(1)+" MW");
    fl.append("tspan").attr("x",x).attr("dy","1.2em")
      .text(bus.vm.toFixed(3)+" pu  "+bus.va.toFixed(2)+"°");

    g.call(d3.drag()
      .on("start",function(){{d3.select(this).style("cursor","grabbing");}})
      .on("drag",function(ev){{
        pos[bus.id].x+=ev.dx; pos[bus.id].y+=ev.dy;
        redrawPositions();
      }})
      .on("end",function(){{d3.select(this).style("cursor","grab");}})
    );
  }});

  /* ── legend ── */
  legG.selectAll("*").remove();
  const legData=[
    {{c:"#D85A30",l:"Load"}},
    {{c:"#1D9E75",l:"Generation"}},
    {{c:"#B5D4F4",l:"Flow < 25%"}},
    {{c:"#97C459",l:"Flow 25–80%"}},
    {{c:"#EF9F27",l:"Flow > 80%"}},
  ];
  legG.attr("transform","translate(12,"+(H+20)+")");
  legData.forEach((d,i)=>{{
    const g=legG.append("g").attr("transform","translate("+(i*115)+",0)");
    g.append("rect").attr("width",12).attr("height",12).attr("y",-12)
      .attr("fill",d.c).attr("rx",2);
    g.append("text").attr("x",17).attr("y",-2)
      .attr("font-size","11").attr("fill","#555").text(d.l);
  }});

  /* apply current zoom labels */
  const t = d3.zoomTransform(svg.node());
  updateLabels(t.k);
}}

/* ── redraw branch/node positions after drag ── */
function redrawPositions() {{
  const R   = DATA.node_radius * Math.min(W, H);
  const GAP = R * 0.18;

  DATA.buses.forEach(bus => {{
    const {{x,y}}=pos[bus.id];
    const g=buG.select(".busnode[data-id='"+bus.id+"']");
    g.selectAll(".busarc").attr("transform","translate("+x+","+y+")");
    g.select("circle").attr("cx",x).attr("cy",y);
    g.select(".lid").attr("x",x).attr("y",y);
    g.select(".lmed").attr("x",x).attr("y",y+R+10).selectAll("tspan").attr("x",x);
    g.select(".lfull").attr("x",x).attr("y",y+R+10).selectAll("tspan").attr("x",x);
  }});

  DATA.branches.forEach(br=>{{
    const a=pos[br.from],b=pos[br.to];
    if(!a||!b) return;
    const dx=b.x-a.x,dy=b.y-a.y,L=Math.hypot(dx,dy);
    if(L<1) return;
    const tx=dx/L,ty=dy/L,nx=-ty,ny=tx;
    const g=brG.select(".br[data-id='"+br.id+"']");
    const lines=g.selectAll(".brline").nodes();
    [[-1],[1]].forEach(([s],i)=>d3.select(lines[i])
      .attr("x1",a.x+s*GAP*nx).attr("y1",a.y+s*GAP*ny)
      .attr("x2",b.x+s*GAP*nx).attr("y2",b.y+s*GAP*ny));
    const frac=Math.min(Math.abs(br.flow)/(Math.abs(br.flow_max)||1),1);
    const mx=(a.x+b.x)/2,my=(a.y+b.y)/2,hl=frac*L/2;
    const pts=[
      [mx-hl*tx+GAP*nx,my-hl*ty+GAP*ny],[mx+hl*tx+GAP*nx,my+hl*ty+GAP*ny],
      [mx+hl*tx-GAP*nx,my+hl*ty-GAP*ny],[mx-hl*tx-GAP*nx,my-hl*ty-GAP*ny],
    ];
    g.select(".brfill").attr("points",pts.map(p=>p.join(",")).join(" "));
    const al=Math.min(18,0.25*L),dir=br.flow>=0?1:-1;
    g.select(".brarrow").attr("x1",mx).attr("y1",my)
      .attr("x2",mx+dir*al*tx).attr("y2",my+dir*al*ty);
    const lx=mx+14*nx,ly=my+14*ny;
    const lt=g.select(".brlabel text").attr("x",lx).attr("y",ly);
    requestAnimationFrame(()=>{{
      try{{
        const bb=lt.node().getBBox();
        g.select(".brlabel rect")
          .attr("x",bb.x-3).attr("y",bb.y-2)
          .attr("width",bb.width+6).attr("height",bb.height+4);
      }}catch(e){{}}
    }});
  }});
}}

function updateLabels(k) {{
  const R = DATA.node_radius * Math.min(W, H);
  buG.selectAll(".lid").attr("font-size",Math.max(8,R*0.55));
  buG.selectAll(".lmed").style("opacity",(k>=1.5&&k<3)?1:0);
  buG.selectAll(".lfull").style("opacity",k>=3?1:0);
  brG.selectAll(".brlabel").style("opacity",k>=3?1:0);
}}

/* ── initial render ── */
render();

/* ── polling: fetch /data every 800 ms ── */
async function poll() {{
  try {{
    const r    = await fetch("/data?h="+encodeURIComponent(lastHash));
    const body = await r.json();
    if (body.changed) {{
      DATA     = body.data;
      lastHash = DATA.hash || "";
      document.getElementById("case-name").textContent = DATA.case_name;
      document.title = "Power Network — " + DATA.case_name;
      /* reset positions for new case so layout is correct */
      pos = {{}};
      render();
      document.getElementById("case-name").classList.add("flash");
      setTimeout(()=>document.getElementById("case-name")
                              .classList.remove("flash"), 500);
    }}
    document.getElementById("status").textContent = "live";
  }} catch(e) {{
    document.getElementById("status").textContent = "reconnecting…";
  }}
  setTimeout(poll, 800);
}}
poll();

window.addEventListener("resize",()=>{{
  const W2=window.innerWidth,H2=window.innerHeight-40;
  svg.attr("width",W2).attr("height",H2);
  legG.attr("transform","translate(12,"+(H2-20)+")");
}});
</script>
</body>
</html>"""


# ============================================================
# MODULE-LEVEL SERVER
# ============================================================

def _ensure_server(initial_data: dict) -> int:
    """
    Start the background HTTP server if not already running.
    Returns the port number.
    """
    global _server, _server_port, _current_data, _browser_opened

    with _server_lock:
        _current_data = initial_data

        if _server is not None:
            return _server_port          # already running

        # find a free port
        with socket.socket() as s:
            s.bind(("", 0))
            port = s.getsockname()[1]

        html_bytes = _HTML_TEMPLATE.format(
            case_name=initial_data.get("case_name", ""),
            data_json=json.dumps(initial_data),
        ).encode("utf-8")

        class _Handler(http.server.BaseHTTPRequestHandler):

            def do_GET(self):
                if self.path == "/" or self.path.startswith("/?"):
                    # serve the page (always the latest HTML shell)
                    page = _HTML_TEMPLATE.format(
                        case_name=_current_data.get("case_name", ""),
                        data_json=json.dumps(_current_data),
                    ).encode("utf-8")
                    self._respond(200, "text/html; charset=utf-8", page)

                elif self.path.startswith("/data"):
                    # polling endpoint — return data only if changed
                    from urllib.parse import urlparse, parse_qs
                    qs       = parse_qs(urlparse(self.path).query)
                    cli_hash = qs.get("h", [""])[0]
                    srv_hash = _current_data.get("hash", "")
                    changed  = cli_hash != srv_hash
                    body     = json.dumps({
                        "changed": changed,
                        "data"   : _current_data if changed else {},
                    }).encode("utf-8")
                    self._respond(200, "application/json", body)

                else:
                    self._respond(404, "text/plain", b"not found")

            def _respond(self, code, ctype, body):
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, fmt, *args):
                pass   # silence default request logging

        _server      = http.server.HTTPServer(("localhost", port), _Handler)
        _server_port = port

        t = threading.Thread(target=_server.serve_forever, daemon=True)
        t.start()

        return port


# ============================================================
# GRAPH PLOT CLASS
# ============================================================

class GraphPlot:

    def __init__(self, case, figsize=(14, 9), layout="kamada"):
        self.case    = case
        self.figsize = figsize
        self.layout  = layout

        self.pos         = {}
        self.node_radius = 0.06
        self.edge_gap    = 0.008

    # ---------------------------------------------------------
    # LAYOUT
    # ---------------------------------------------------------

    def _build_graph(self):
        G = nx.Graph()
        for bus in self.case.buses.values():
            G.add_node(bus.bus_id)
        for branch in self.case.branches.values():
            G.add_edge(branch.from_bus, branch.to_bus)
        return G

    def compute_layout(self):
        G = self._build_graph()

        use_embed = all(
            getattr(bus, "embed", None) is not None and len(bus.embed) >= 2
            for bus in self.case.buses.values()
        )

        if use_embed or self.layout == "embed":
            pos = {
                bus.bus_id: (float(bus.embed[0]), float(bus.embed[1]))
                for bus in self.case.buses.values()
            }
        elif self.layout == "circular":
            pos = nx.circular_layout(G)
        elif self.layout == "spring":
            pos = nx.spring_layout(G, seed=42, k=2.0 / max(len(G), 1) ** 0.5)
        else:
            pos = nx.kamada_kawai_layout(G)

        xs = [p[0] for p in pos.values()]
        ys = [p[1] for p in pos.values()]
        xmin, xmax = min(xs), max(xs)
        ymin, ymax = min(ys), max(ys)
        dx = max(xmax - xmin, 1e-6)
        dy = max(ymax - ymin, 1e-6)
        m  = 0.08

        self.pos = {
            k: (
                m + (1 - 2*m) * (x - xmin) / dx,
                m + (1 - 2*m) * (y - ymin) / dy,
            )
            for k, (x, y) in pos.items()
        }

    def compute_node_radius(self):
        n = max(len(self.case.buses), 1)
        self.node_radius = max(0.018, min(0.045, 0.10 / n**0.5))
        self.edge_gap    = self.node_radius * 0.18

    # ---------------------------------------------------------
    # SERIALIZE  (adds a hash so the browser can detect changes)
    # ---------------------------------------------------------

    def _to_data(self) -> dict:
        self.compute_layout()
        self.compute_node_radius()

        buses = []
        for bus in self.case.buses.values():
            x, y = self.pos[bus.bus_id]
            buses.append({
                "id"      : bus.bus_id,
                "name"    : getattr(bus, "name",     str(bus.bus_id)),
                "bus_type": getattr(bus, "bus_type",  "PQ"),
                "x"       : round(x, 6),
                "y"       : round(y, 6),
                "pg"      : round(float(getattr(bus, "pg",     0.0)), 3),
                "pd"      : round(float(getattr(bus, "pd",     0.0)), 3),
                "pg_max"  : round(float(getattr(bus, "pg_max", 0.0)), 3),
                "vm"      : round(float(getattr(bus, "vm",     1.0)), 5),
                "va"      : round(float(getattr(bus, "va",     0.0)), 4),
            })

        branches = []
        for br in self.case.branches.values():
            branches.append({
                "id"      : br.branch_id,
                "from"    : br.from_bus,
                "to"      : br.to_bus,
                "flow"    : round(float(getattr(br, "flow",     0.0)), 3),
                "flow_max": round(float(getattr(br, "flow_max", 9999.0)), 3),
            })

        data = {
            "buses"      : buses,
            "branches"   : branches,
            "node_radius": round(self.node_radius, 4),
            "case_name"  : self.case.name,
        }
        # lightweight hash so the browser knows when data changed
        data["hash"] = str(hash(json.dumps(data, sort_keys=True)))
        return data

    # ---------------------------------------------------------
    # INTERACTIVE  (non-blocking, persistent tab)
    # ---------------------------------------------------------

    def show_interactive(self, port: int = 0):
        """
        Open (or update) the network in the default browser.

        First call  → starts the server, opens the browser tab.
        Later calls → pushes new data; the open tab re-renders
                      automatically within ~1 second. No blocking.

        Parameters
        ----------
        port : int
            Ignored after the first call (server port is fixed).
            Pass 0 to auto-select on first call.
        """
        global _current_data, _browser_opened

        data        = self._to_data()
        server_port = _ensure_server(data)     # starts server if needed

        with _server_lock:
            _current_data = data               # push new data to server

        url = f"http://localhost:{server_port}"

        if not _browser_opened:
            webbrowser.open(url)
            with _server_lock:
                _browser_opened = True
            print(f"\nNetwork viewer: {url}")
            print("The tab updates automatically when you call show_interactive() again.\n")
        else:
            print(f"Network data updated — tab will refresh shortly. ({url})\n")

    # ---------------------------------------------------------
    # STATIC MATPLOTLIB  (unchanged interface)
    # ---------------------------------------------------------

    def _flow_color(self, frac):
        if frac > 0.80: return COL_FLOW_HIGH
        if frac > 0.25: return COL_FLOW_MID
        return COL_FLOW_LOW

    def draw_bus(self, ax, bus, detail_level=2):
        x, y   = self.pos[bus.bus_id]
        r      = self.node_radius
        pg     = getattr(bus, "pg",     0.0)
        pd     = getattr(bus, "pd",     0.0)
        pg_max = getattr(bus, "pg_max", 1.0) or 1.0

        ax.add_patch(Wedge((x, y), r, 90, 270,
            facecolor=COL_LOAD if pd > 0 else COL_LABEL_BG,
            edgecolor=COL_EDGE, linewidth=0.6, zorder=10))
        ax.add_patch(Wedge((x, y), r, -90, 90,
            facecolor=COL_GEN_BG,
            edgecolor=COL_EDGE, linewidth=0.6, zorder=10))
        if pg > 0:
            frac = float(np.clip(pg / pg_max, 0, 1))
            ax.add_patch(Wedge((x, y), r, -90, -90 + 180 * frac,
                facecolor=COL_GEN_FILL, edgecolor=None, zorder=11))
        if getattr(bus, "bus_type", "") == "SLACK":
            ax.add_patch(plt.Circle((x, y), r * 1.22,
                fill=False, edgecolor=COL_EDGE, linewidth=1.2, zorder=9))

        vm = getattr(bus, "vm", 1.0)
        va = getattr(bus, "va", 0.0)
        if detail_level == 0:
            text = str(bus.bus_id)
        elif detail_level == 1:
            text = f"{bus.bus_id}|{bus.bus_type}\n({pg:.0f},{pd:.0f})"
        else:
            text = (f"{bus.bus_id} | {bus.bus_type}\n"
                    f"({pg:.1f}, {pd:.1f})\n"
                    f"{vm:.3f} pu  {va:.2f}°")

        fs = max(5, 8 - max(len(self.case.buses) - 10, 0) * 0.05)
        ax.text(x, y, text, fontsize=fs, ha="center", va="center",
                bbox=dict(facecolor=COL_LABEL_BG, alpha=0.82,
                          boxstyle="round,pad=0.15", linewidth=0),
                zorder=20)

    def draw_branch(self, ax, branch, show_label=True):
        fb, tb = branch.from_bus, branch.to_bus
        if fb not in self.pos or tb not in self.pos:
            return
        x1, y1 = self.pos[fb]
        x2, y2 = self.pos[tb]
        dx, dy  = x2 - x1, y2 - y1
        L = np.hypot(dx, dy)
        if L < 1e-6:
            return
        tx, ty   = dx / L, dy / L
        nx_, ny_ = -ty, tx
        g = self.edge_gap

        for sign in (+1, -1):
            ax.plot([x1 + sign*g*nx_, x2 + sign*g*nx_],
                    [y1 + sign*g*ny_, y2 + sign*g*ny_],
                    color=COL_EDGE, lw=0.8, zorder=3,
                    solid_capstyle="round")

        flow     = getattr(branch, "flow",     0.0)
        flow_max = abs(getattr(branch, "flow_max", 1.0)) or 1.0
        frac     = float(np.clip(abs(flow) / flow_max, 0, 1))
        color    = self._flow_color(frac)
        mx, my   = 0.5*(x1+x2), 0.5*(y1+y2)
        hl = 0.5 * frac * L
        sx, sy = mx - hl*tx, my - hl*ty
        ex, ey = mx + hl*tx, my + hl*ty
        ax.add_patch(Polygon(
            [[sx+g*nx_, sy+g*ny_], [ex+g*nx_, ey+g*ny_],
             [ex-g*nx_, ey-g*ny_], [sx-g*nx_, sy-g*ny_]],
            closed=True, facecolor=color, edgecolor=None,
            alpha=0.88, zorder=4))

        al  = min(0.06, 0.25*L)
        sd  = 1 if flow >= 0 else -1
        ax.annotate("",
            xy=(mx + sd*al*tx, my + sd*al*ty), xytext=(mx, my),
            arrowprops=dict(arrowstyle="->", color=COL_ARROW,
                            lw=1.6, mutation_scale=10),
            zorder=6)

        if show_label:
            fs = max(5, 7 - max(len(self.case.branches) - 20, 0) * 0.04)
            ax.text(mx + 0.03*nx_, my + 0.03*ny_,
                    f"br{branch.branch_id}\n{flow:.1f} MW",
                    fontsize=fs, ha="center", va="center",
                    bbox=dict(facecolor=COL_LABEL_BG, edgecolor=COL_EDGE,
                              alpha=0.92, boxstyle="round,pad=0.2",
                              linewidth=0.4),
                    zorder=7)

    def _draw_legend(self, fig):
        handles = [
            mpatches.Patch(facecolor=COL_LOAD,      label="Load (pd > 0)"),
            mpatches.Patch(facecolor=COL_GEN_FILL,  label="Generation"),
            mpatches.Patch(facecolor=COL_FLOW_LOW,  label="Flow < 25%"),
            mpatches.Patch(facecolor=COL_FLOW_MID,  label="Flow 25–80%"),
            mpatches.Patch(facecolor=COL_FLOW_HIGH, label="Flow > 80%"),
        ]
        fig.legend(handles=handles, loc="lower center", ncol=5,
                   fontsize=8, framealpha=0.9, edgecolor=COL_EDGE,
                   bbox_to_anchor=(0.5, 0.01))

    def _build_figure(self):
        self.compute_layout()
        self.compute_node_radius()
        fig, ax = plt.subplots(figsize=self.figsize)
        for branch in self.case.branches.values():
            self.draw_branch(ax, branch, show_label=True)
        for bus in self.case.buses.values():
            self.draw_bus(ax, bus, detail_level=2)
        self._draw_legend(fig)
        ax.margins(0.12)
        ax.set_xlim(-0.02, 1.02)
        ax.set_ylim(-0.02, 1.02)
        ax.set_aspect("equal")
        ax.axis("off")
        plt.subplots_adjust(left=0.01, right=0.99, top=0.99, bottom=0.08)
        return fig, ax

    def show(self):
        """Static matplotlib window."""
        fig, _ = self._build_figure()
        plt.show()

    def save(self, filename=None, dpi=300):
        """Save static PDF."""
        fig, _ = self._build_figure()
        os.makedirs("gplots", exist_ok=True)
        if filename is None:
            filename = f"power_system_{datetime.now().strftime('%Y%m%d_%H%M%S')}.pdf"
        filepath = os.path.join("gplots", filename)
        fig.savefig(filepath, dpi=dpi, bbox_inches="tight")
        plt.close(fig)
        print(f"Graph saved to: {filepath}")