"""Self-contained HTML graph viewer export.

The viewer is one offline HTML file: graph data is embedded as JSON,
layout is computed deterministically in Python, and all interaction
runs in inline JavaScript with no network access and no dependencies.
Future views (UML, component, sequence, lifecycle) plug into the same
tab shell; see docs/ui-views.md for the roadmap.
"""

import html
import json
from pathlib import Path

from spring_graph.graph import get_edges, get_nodes
from spring_graph.query import graph_stats

# Layer order drives column layout, colors, filters, and the legend.
LAYERS = [
    ("endpoint", "Endpoints", "#2563eb"),
    ("controller", "Controllers", "#0891b2"),
    ("service", "Services", "#059669"),
    ("repository", "Repositories", "#7c3aed"),
    ("derived_query", "Derived queries", "#a855f7"),
    ("entity", "Entities", "#d97706"),
    ("table", "Tables", "#b45309"),
    ("bean", "Beans", "#db2777"),
    ("component", "Components", "#0d9488"),
    ("security_rule", "Security rules", "#dc2626"),
    ("migration", "Migrations", "#65a30d"),
    ("job", "Jobs and listeners", "#ea580c"),
    ("topic", "Kafka topics", "#c2410c"),
    ("config", "Config", "#64748b"),
    ("method", "Methods", "#94a3b8"),
    ("class", "Classes", "#475569"),
    ("other", "Other", "#78716c"),
]
_LAYER_INDEX = {name: i for i, (name, _label, _color) in enumerate(LAYERS)}

_CONTROLLER_ANN = {"RestController", "Controller", "ControllerAdvice",
                   "RestControllerAdvice"}
_SERVICE_ANN = {"Service"}
_COMPONENT_ANN = {"Component", "Configuration", "SpringBootApplication",
                  "EnableWebSecurity", "Aspect", "Repository"}


def node_layer(node: dict) -> str:
    """Return the display layer for a graph node."""
    kind = node.get("kind") or "other"
    if kind == "class":
        annotations = set((node.get("extra") or {}).get("annotations") or [])
        if annotations & _CONTROLLER_ANN:
            return "controller"
        if annotations & _SERVICE_ANN:
            return "service"
        if annotations & _COMPONENT_ANN:
            return "component"
        return "class"
    return kind if kind in _LAYER_INDEX else "other"


def _label(node: dict) -> str:
    extra = node.get("extra") or {}
    if node.get("kind") == "job" and extra.get("description"):
        return f"{node.get('name')} ({extra['description']})"
    if node.get("kind") == "endpoint":
        method = extra.get("http_method") or ""
        path = extra.get("path") or node.get("name") or ""
        return f"{method} {path}".strip()
    return node.get("name") or node.get("qualified_name") or node["id"]


def build_view_data(conn) -> dict:
    """Collect deterministic viewer data from an open graph database."""
    raw_nodes = get_nodes(conn)
    raw_edges = get_edges(conn)
    ids = {node["id"] for node in raw_nodes}
    nodes = []
    for node in raw_nodes:
        nodes.append({
            "id": node["id"],
            "kind": node["kind"],
            "layer": node_layer(node),
            "label": _label(node),
            "name": node["name"],
            "qualified_name": node["qualified_name"],
            "file": node["file"],
            "line": node["line"],
            "extra": node.get("extra") or {},
        })
    nodes.sort(key=lambda n: (_LAYER_INDEX[n["layer"]],
                              n["label"].lower(), n["id"]))
    # Deterministic layered layout: one column per layer present.
    columns: dict[str, list[dict]] = {}
    for node in nodes:
        columns.setdefault(node["layer"], []).append(node)
    present = [name for name, _l, _c in LAYERS if name in columns]
    col_width, row_height = 230, 46
    max_rows = max((len(v) for v in columns.values()), default=0)
    for col, layer in enumerate(present):
        rows = columns[layer]
        offset = (max_rows - len(rows)) * row_height / 2
        for row, node in enumerate(rows):
            node["x"] = 130 + col * col_width
            node["y"] = 70 + offset + row * row_height
    edges = []
    seen = set()
    for edge in raw_edges:
        if edge["src"] not in ids or edge["dst"] not in ids:
            continue
        key = (edge["src"], edge["dst"], edge["kind"])
        if key in seen:
            continue
        seen.add(key)
        edges.append({"src": edge["src"], "dst": edge["dst"],
                      "kind": edge["kind"],
                      "extra": edge.get("extra") or {}})
    edges.sort(key=lambda e: (e["src"], e["dst"], e["kind"]))
    counts = {layer: len(columns[layer]) for layer in present}
    return {
        "nodes": nodes,
        "edges": edges,
        "layers": [{"name": name, "label": label, "color": color,
                    "count": counts[name]}
                   for name, label, color in LAYERS if name in counts],
        "stats": graph_stats(conn),
        "width": 260 + max(0, len(present) - 1) * col_width,
        "height": 140 + max(0, max_rows - 1) * row_height,
    }


def _safe_json(data: dict) -> str:
    """Serialize JSON so it cannot break out of a script element."""
    text = json.dumps(data, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=True)
    return (text.replace("<", "\\u003c").replace(">", "\\u003e")
            .replace("&", "\\u0026").replace("\u2028", "\\u2028")
            .replace("\u2029", "\\u2029"))


def render_html(data: dict, title: str = "spring-graph") -> str:
    """Render the full self-contained viewer HTML for view data."""
    safe_title = html.escape(title, quote=True)
    return (_TEMPLATE.replace("__TITLE__", safe_title)
            .replace("__DATA__", _safe_json(data)))


def export_ui(conn, out_path: Path, title: str = "spring-graph") -> dict:
    """Write the viewer HTML to out_path and return a small report."""
    data = build_view_data(conn)
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(render_html(data, title=title), encoding="utf-8")
    return {"path": str(out_path), "nodes": len(data["nodes"]),
            "edges": len(data["edges"]), "layers": len(data["layers"])}


_TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__ graph</title>
<style>
:root{--bg:#f8fafc;--panel:#fff;--ink:#0f172a;--muted:#64748b;--line:#e2e8f0}
*{box-sizing:border-box}body{margin:0;font:14px/1.45 system-ui,sans-serif;
background:var(--bg);color:var(--ink);height:100vh;display:flex;flex-direction:column}
header{display:flex;gap:16px;align-items:center;padding:10px 16px;background:var(--panel);
border-bottom:1px solid var(--line);flex-wrap:wrap}
header h1{font-size:17px;margin:0}.counts{color:var(--muted);font-size:13px}
.tabs{display:flex;gap:6px;margin-left:auto}
.tabs button{border:1px solid var(--line);background:#fff;border-radius:8px;
padding:6px 12px;cursor:pointer;font:inherit}
.tabs button[aria-selected=true]{background:#0f172a;color:#fff;border-color:#0f172a}
.tabs button:disabled{opacity:.45;cursor:not-allowed}
main{flex:1;display:flex;min-height:0}
aside{width:270px;background:var(--panel);border-right:1px solid var(--line);
padding:14px;overflow:auto}
aside h2{font-size:12px;text-transform:uppercase;letter-spacing:.06em;
color:var(--muted);margin:16px 0 8px}aside h2:first-child{margin-top:0}
input[type=search],select{width:100%;padding:8px;border:1px solid var(--line);
border-radius:8px;font:inherit;margin-bottom:8px}
label.layer{display:flex;gap:8px;align-items:center;padding:3px 0;cursor:pointer}
.dot{width:11px;height:11px;border-radius:50%;flex:none}
label.layer span{margin-left:auto;color:var(--muted)}
button.action{width:100%;padding:8px;border:1px solid var(--line);border-radius:8px;
background:#fff;cursor:pointer;font:inherit;margin-bottom:8px}
#stage{flex:1;position:relative;overflow:hidden}
svg{width:100%;height:100%;display:block;cursor:grab;background:
radial-gradient(circle,#e2e8f0 1px,transparent 1px);background-size:26px 26px}
svg:active{cursor:grabbing}
.edge{stroke:#94a3b8;stroke-width:1.4;fill:none;opacity:.55}
.edge.dim,.node.dim{opacity:.08}
.edge.hot{stroke:#dc2626;stroke-width:2.6;opacity:1}
.node{cursor:pointer}
.node rect{stroke:#fff;stroke-width:2}
.node text{font-size:12px;fill:var(--ink);pointer-events:none}
.node.selected rect{stroke:#0f172a;stroke-width:3}
#details{width:320px;background:var(--panel);border-left:1px solid var(--line);
padding:14px;overflow:auto}
#details h2{font-size:15px;margin:0 0 4px;word-break:break-word}
#details .kind{color:var(--muted);margin-bottom:10px}
#details dt{font-weight:600;margin-top:10px}#details dd{margin:2px 0 0;
word-break:break-word;color:#334155}
#details pre{background:#f1f5f9;border-radius:8px;padding:10px;overflow:auto;
font-size:12px;white-space:pre-wrap;word-break:break-word}
.hint{color:var(--muted);font-size:12px}
@media(max-width:900px){aside{display:none}#details{width:250px}}
</style>
</head>
<body>
<header>
<h1>__TITLE__</h1>
<div class="counts" id="counts"></div>
<nav class="tabs" aria-label="Views">
<button aria-selected="true">Graph</button>
<button disabled title="Planned, see docs/ui-views.md">UML</button>
<button disabled title="Planned, see docs/ui-views.md">Components</button>
<button disabled title="Planned, see docs/ui-views.md">Sequence</button>
<button disabled title="Planned, see docs/ui-views.md">Lifecycle</button>
</nav>
</header>
<main>
<aside>
<h2>Search</h2>
<input type="search" id="search" placeholder="Name, path, table, file">
<h2>Trace endpoint</h2>
<select id="trace"><option value="">Choose an endpoint</option></select>
<button class="action" id="clear">Clear selection and trace</button>
<button class="action" id="fit">Fit graph</button>
<h2>Layers</h2>
<div id="layers"></div>
<p class="hint">Drag background to pan. Scroll to zoom. Drag a node to move it.
Click a node for details.</p>
</aside>
<div id="stage"><svg id="svg" role="img" aria-label="Spring graph">
<g id="viewport"><g id="edges"></g><g id="nodes"></g></g></svg></div>
<section id="details"><h2>Details</h2>
<p class="hint">Click a node to see its file, qualified name, and graph data.
Choose an endpoint on the left to highlight its trace to tables.</p></section>
</main>
<script>
"use strict";
const DATA=__DATA__;
const byId=new Map(DATA.nodes.map(n=>[n.id,n]));
const colors=Object.fromEntries(DATA.layers.map(l=>[l.name,l.color]));
const svg=document.getElementById("svg"),vp=document.getElementById("viewport");
const edgeLayer=document.getElementById("edges"),nodeLayer=document.getElementById("nodes");
const NS="http://www.w3.org/2000/svg";
let view={x:20,y:10,k:1},selected=null,traced=new Set(),tracedEdges=new Set();
const hidden=new Set(["method","config"]);
const manual=new Set();
document.getElementById("counts").textContent=
 DATA.nodes.length+" nodes, "+DATA.edges.length+" edges, "+
 (DATA.stats.endpoints||0)+" endpoints, "+(DATA.stats.tables||0)+" tables";
const layerBox=document.getElementById("layers");
for(const layer of DATA.layers){
 const label=document.createElement("label");label.className="layer";
 const box=document.createElement("input");box.type="checkbox";box.checked=!hidden.has(layer.name);
 box.addEventListener("change",()=>{box.checked?hidden.delete(layer.name):
  hidden.add(layer.name);draw();});
 const dot=document.createElement("i");dot.className="dot";
 dot.style.background=layer.color;
 label.append(box,dot,document.createTextNode(layer.label));
 const count=document.createElement("span");count.textContent=layer.count;
 label.append(count);layerBox.append(label);
}
const traceSelect=document.getElementById("trace");
for(const n of DATA.nodes.filter(n=>n.layer==="endpoint")){
 const opt=document.createElement("option");opt.value=n.id;opt.textContent=n.label;
 traceSelect.append(opt);
}
function visible(n){return !hidden.has(n.layer);}
function applyView(){vp.setAttribute("transform",
 "translate("+view.x+","+view.y+") scale("+view.k+")");}
function fit(){
 const r=svg.getBoundingClientRect();
 view.k=Math.max(.55,Math.min(r.width/DATA.width,r.height/DATA.height,1.15));
 view.x=10;view.y=(r.height-DATA.height*view.k)/2;
 applyView();
}
function shortLabel(n){return n.label.length>26?n.label.slice(0,25)+"\\u2026":n.label;}
function layout(){
 const present=DATA.layers.filter(l=>!hidden.has(l.name));
 const rows={};
 for(const n of DATA.nodes){if(visible(n))(rows[n.layer]=rows[n.layer]||[]).push(n);}
 const maxRows=Math.max(1,...present.map(l=>(rows[l.name]||[]).length));
 present.forEach((layer,col)=>{
  const list=rows[layer.name]||[];
  const offset=(maxRows-list.length)*23;
  list.forEach((n,row)=>{if(!manual.has(n.id)){
   n.x=130+col*230;n.y=90+offset+row*46;}});
 });
 DATA.width=260+Math.max(0,present.length-1)*230;
 DATA.height=170+Math.max(0,maxRows-1)*46;
 return present;
}
function draw(){
 const present=layout();
 edgeLayer.textContent="";nodeLayer.textContent="";
 present.forEach((layer,col)=>{
  const h=document.createElementNS(NS,"text");
  h.setAttribute("x",130+col*230);h.setAttribute("y",42);
  h.setAttribute("text-anchor","middle");
  h.setAttribute("fill",layer.color);
  h.setAttribute("font-weight","700");h.setAttribute("font-size","13");
  h.textContent=layer.label;edgeLayer.append(h);
 });
 for(const e of DATA.edges){
  const a=byId.get(e.src),b=byId.get(e.dst);
  if(!visible(a)||!visible(b))continue;
  const p=document.createElementNS(NS,"path");
  const mx=(a.x+b.x)/2;
  p.setAttribute("d","M"+a.x+","+a.y+" C"+mx+","+a.y+" "+mx+","+b.y+" "+b.x+","+b.y);
  p.setAttribute("class","edge"+(tracedEdges.has(e)?" hot":
   (traced.size?" dim":"")));
  const t=document.createElementNS(NS,"title");t.textContent=e.kind;p.append(t);
  edgeLayer.append(p);
 }
 for(const n of DATA.nodes){
  if(!visible(n))continue;
  const g=document.createElementNS(NS,"g");
  g.setAttribute("class","node"+(selected===n.id?" selected":"")+
   (traced.size&&!traced.has(n.id)?" dim":""));
  g.setAttribute("transform","translate("+n.x+","+n.y+")");
  const rect=document.createElementNS(NS,"rect");
  rect.setAttribute("x",-86);rect.setAttribute("y",-16);
  rect.setAttribute("width",172);rect.setAttribute("height",32);
  rect.setAttribute("rx",9);rect.setAttribute("fill",colors[n.layer]+"22");
  rect.setAttribute("stroke",colors[n.layer]);
  const dot=document.createElementNS(NS,"circle");
  dot.setAttribute("cx",-70);dot.setAttribute("r",6);
  dot.setAttribute("fill",colors[n.layer]);
  const text=document.createElementNS(NS,"text");
  text.setAttribute("x",-58);text.setAttribute("y",4);
  text.textContent=shortLabel(n);
  const title=document.createElementNS(NS,"title");
  title.textContent=n.label+" ("+n.layer+")";
  g.append(rect,dot,text,title);
  g.addEventListener("pointerdown",ev=>startNodeDrag(ev,n));
  g.addEventListener("click",ev=>{ev.stopPropagation();select(n);});
  nodeLayer.append(g);
 }
 applyView();
}
function select(n){
 selected=n.id;
 const box=document.getElementById("details");box.textContent="";
 const h=document.createElement("h2");h.textContent=n.label;
 const kind=document.createElement("div");kind.className="kind";
 kind.textContent=n.layer+" / "+n.kind;
 const dl=document.createElement("dl");
 const rows=[["Qualified name",n.qualified_name],
  ["File",n.file+(n.line?":"+n.line:"")]];
 const out=DATA.edges.filter(e=>e.src===n.id);
 const inc=DATA.edges.filter(e=>e.dst===n.id);
 rows.push(["Outgoing",out.map(e=>e.kind+" to "+
   (byId.get(e.dst)||{}).label).join(", ")||"none"]);
 rows.push(["Incoming",inc.map(e=>e.kind+" from "+
   (byId.get(e.src)||{}).label).join(", ")||"none"]);
 for(const [k,v] of rows){
  const dt=document.createElement("dt");dt.textContent=k;
  const dd=document.createElement("dd");dd.textContent=v||"";
  dl.append(dt,dd);
 }
 const pre=document.createElement("pre");
 pre.textContent=JSON.stringify(n.extra,null,2);
 box.append(h,kind,dl,pre);draw();
}
const TRACE_KINDS=new Set(["handles","calls","queries_table","queries_entity",
 "maps_to","manages","has_derived_query","declared_in","secured_by",
 "injects","defines_bean","member_of","relates_to"]);
function traceFrom(startId){
 traced=new Set([startId]);tracedEdges=new Set();
 const queue=[startId];
 while(queue.length){
  const id=queue.shift();
  for(const e of DATA.edges){
   if(e.src!==id||!TRACE_KINDS.has(e.kind))continue;
   tracedEdges.add(e);
   if(!traced.has(e.dst)){traced.add(e.dst);queue.push(e.dst);}
  }
 }
 draw();
}
traceSelect.addEventListener("change",()=>{
 if(traceSelect.value){traceFrom(traceSelect.value);
  const n=byId.get(traceSelect.value);if(n)select(n);}
 else{traced.clear();tracedEdges.clear();draw();}
});
document.getElementById("clear").addEventListener("click",()=>{
 selected=null;traced.clear();tracedEdges.clear();traceSelect.value="";
 document.getElementById("search").value="";draw();
});
document.getElementById("fit").addEventListener("click",fit);
document.getElementById("search").addEventListener("input",ev=>{
 const q=ev.target.value.trim().toLowerCase();
 if(!q){traced.clear();tracedEdges.clear();draw();return;}
 traced=new Set(DATA.nodes.filter(n=>
  (n.label+" "+n.qualified_name+" "+n.file+" "+n.layer).toLowerCase()
   .includes(q)).map(n=>n.id));
 tracedEdges=new Set(DATA.edges.filter(e=>
  traced.has(e.src)&&traced.has(e.dst)));
 draw();
});
let pan=null;
svg.addEventListener("pointerdown",ev=>{
 if(ev.target===svg){pan={x:ev.clientX-view.x,y:ev.clientY-view.y};
  svg.setPointerCapture(ev.pointerId);}
});
svg.addEventListener("pointermove",ev=>{
 if(pan){view.x=ev.clientX-pan.x;view.y=ev.clientY-pan.y;applyView();}
});
svg.addEventListener("pointerup",()=>{pan=null;});
svg.addEventListener("wheel",ev=>{
 ev.preventDefault();
 const r=svg.getBoundingClientRect(),mx=ev.clientX-r.left,my=ev.clientY-r.top;
 const next=Math.min(3,Math.max(.15,view.k*(ev.deltaY<0?1.12:.89)));
 view.x=mx-(mx-view.x)*next/view.k;view.y=my-(my-view.y)*next/view.k;
 view.k=next;applyView();
},{passive:false});
function startNodeDrag(ev,n){
 ev.stopPropagation();
 const start={x:ev.clientX,y:ev.clientY,nx:n.x,ny:n.y};let moved=false;
 function move(e){
  const dx=(e.clientX-start.x)/view.k,dy=(e.clientY-start.y)/view.k;
  if(Math.abs(dx)+Math.abs(dy)>2)moved=true;
  manual.add(n.id);n.x=start.nx+dx;n.y=start.ny+dy;draw();
 }
 function up(){
  window.removeEventListener("pointermove",move);
  window.removeEventListener("pointerup",up);
 }
 window.addEventListener("pointermove",move);
 window.addEventListener("pointerup",up);
}
draw();fit();
</script>
</body>
</html>
"""
