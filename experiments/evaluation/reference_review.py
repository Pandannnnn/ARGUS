#!/usr/bin/env python3
"""Build the owner's review page for M2-DET01 (#87) reference labels. Offline, standard library.

    python3 experiments/evaluation/reference_review.py data/detection/reference

Reads <dir>/labels-draft.jsonl (drafted boxes, one object per frame, with the frame PNG path) and
writes <dir>/review.html: a self-contained page (frames embedded) where the owner checks every
frame, deletes or toggles boxes, draws missed people, marks unusable views, and exports
labels.jsonl in detection_score.py's format. The export records that a person checked it
("checked_by": "owner"); unchecked frames are left out of the export.
"""

import base64
import json
import sys
from pathlib import Path

PAGE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>#87 reference labels: owner check</title>
<style>
 body{font:14px system-ui,sans-serif;margin:0;background:#1d1f21;color:#e6e6e6}
 header{position:sticky;top:0;background:#26292c;padding:8px 14px;display:flex;gap:14px;align-items:center;z-index:2;border-bottom:1px solid #444}
 header b{font-size:15px} button{font:inherit;padding:5px 10px;border-radius:5px;border:1px solid #666;background:#33373b;color:#eee;cursor:pointer}
 button.primary{background:#2d6cdf;border-color:#2d6cdf} button:disabled{opacity:.4}
 main{display:flex;gap:16px;padding:14px} #list{width:290px;flex:none;max-height:calc(100vh - 80px);overflow:auto}
 #list div{padding:5px 8px;border-radius:4px;cursor:pointer;display:flex;justify-content:space-between}
 #list div.sel{background:#2d6cdf} #list div .ok{color:#6c6} #list div .todo{color:#c96}
 #pane{flex:1} canvas{cursor:crosshair;border:1px solid #555;image-rendering:pixelated}
 .row{display:flex;gap:10px;align-items:center;margin:8px 0;flex-wrap:wrap} .legend span{padding:2px 6px;border-radius:3px;margin-right:6px}
 table{border-collapse:collapse;margin-top:8px} td,th{border:1px solid #444;padding:3px 6px;font-size:13px} tr.sel td{background:#2d6cdf55}
 input[type=text]{width:420px;background:#2a2d30;color:#eee;border:1px solid #555;padding:4px}
 .help{color:#aaa;font-size:13px;line-height:1.5}
</style></head><body>
<header><b>#87 reference labels: owner check</b><span id="progress"></span>
<button class="primary" id="export">Export labels.jsonl</button><span class="help">Zoom: <select id="zoom"><option selected>2</option><option>3</option><option>4</option></select></span></header>
<main><div id="list"></div><div id="pane">
<div class="row"><b id="title"></b></div>
<div class="row legend"><span style="background:#2ecc40">full</span><span style="background:#ffdc00;color:#000">partial</span><span style="background:#f012be">uncertain (decide)</span><span style="outline:2px solid #fff">selected</span></div>
<canvas id="cv"></canvas>
<div class="row">
 <button id="prev">◀ Prev</button><button id="next">Next ▶</button>
 <button id="del">Delete box (Del)</button><button id="vis">Toggle full/partial (V)</button><button id="cert">Confirm person (C)</button>
 <label><input type="checkbox" id="unusable"> unusable view</label>
 <button id="undo">Undo (Ctrl+Z)</button><button id="reset">Reset frame to draft</button>
 <button class="primary" id="done">Frame checked ✓ (Enter)</button>
</div>
<div class="row">Note: <input type="text" id="note"></div>
<div class="help">Check every box on this frame: <b>delete</b> anything that is not a person, <b>drag</b> on the image to add a missed person, set <b>partial</b> for people hidden by awnings, roof edges or the frame border, and <b>confirm</b> or delete magenta (uncertain) ones. Then press <b>Frame checked</b>. Boxes should hug the visible body.</div>
<table id="boxes"><thead><tr><th>#</th><th>x</th><th>y</th><th>w</th><th>h</th><th>visibility</th><th>note</th></tr></thead><tbody></tbody></table>
</div></main>
<script>
const DATA = __DATA__;
const KEY = "argus87-review-v1";
let state = JSON.parse(localStorage.getItem(KEY) || "null");
if (!state || state.length !== DATA.length) state = DATA.map((d,i) => ({checked:false, view:d.view||"usable", note:d.note||"",
  persons:(d.persons||[]).map(p=>({box:{...p.box}, visibility:p.visibility||"full", uncertain:!!p.uncertain, note:p.note||""}))}));
let cur = 0, sel = -1, drag = null; const cv = document.getElementById("cv"), ctx = cv.getContext("2d");
const imgs = DATA.map(d => { const i = new Image(); i.src = d.png; i.onload = () => { if (DATA[cur] === d) draw(); }; return i; });
const zoom = () => +document.getElementById("zoom").value;
const history = [];
function snapshot(){ history.push({i:cur, s:JSON.stringify(state[cur])}); if (history.length > 200) history.shift(); }
function save(){ localStorage.setItem(KEY, JSON.stringify(state)); list(); }
function draft(i){ const d=DATA[i]; return {checked:false, view:d.view||"usable", note:d.note||"",
  persons:(d.persons||[]).map(p=>({box:{...p.box}, visibility:p.visibility||"full", uncertain:!!p.uncertain, note:p.note||""}))}; }
function undo(){ const h=history.pop(); if(!h) return; state[h.i]=JSON.parse(h.s); cur=h.i; sel=-1; save(); show(); }
function reset(){ if(!confirm(`Reset frame ${cur+1} to the agent's draft? Your changes on this frame are lost (Undo brings them back).`)) return;
  snapshot(); state[cur]=draft(cur); sel=-1; save(); show(); }
function list(){
  const L = document.getElementById("list"); L.innerHTML = "";
  DATA.forEach((d,i)=>{ const e=document.createElement("div"); if(i===cur) e.className="sel";
    e.innerHTML=`<span>${String(i+1).padStart(2,"0")} ${d.condition}</span><span class="${state[i].checked?"ok":"todo"}">${state[i].checked?"✓":"•"} ${state[i].persons.length}</span>`;
    e.onclick=()=>{cur=i;sel=-1;show();}; L.appendChild(e); });
  const n = state.filter(s=>s.checked).length; document.getElementById("progress").textContent = `${n} / ${DATA.length} frames checked`;
}
function show(){
  const d=DATA[cur], s=state[cur];
  document.getElementById("title").textContent = `${cur+1}. ${d.condition}  ·  ${d.image_id}`;
  document.getElementById("unusable").checked = s.view === "unusable";
  document.getElementById("note").value = s.note; list(); draw();
}
function draw(){
  const z=zoom(), im=imgs[cur]; cv.width=640*z; cv.height=480*z; ctx.imageSmoothingEnabled=false;
  if (im.complete) ctx.drawImage(im,0,0,640*z,480*z);
  state[cur].persons.forEach((p,i)=>{ const b=p.box; ctx.lineWidth = i===sel?3:2;
    ctx.strokeStyle = p.uncertain ? "#f012be" : (p.visibility==="partial" ? "#ffdc00" : "#2ecc40");
    ctx.strokeRect(b.x_px*z, b.y_px*z, b.width_px*z, b.height_px*z);
    if (i===sel){ ctx.strokeStyle="#fff"; ctx.lineWidth=1; ctx.strokeRect(b.x_px*z-3,b.y_px*z-3,b.width_px*z+6,b.height_px*z+6); }
    ctx.fillStyle="#fff"; ctx.font="12px sans-serif"; ctx.fillText(String(i+1), b.x_px*z, b.y_px*z-3); });
  if (drag && drag.moved){ ctx.strokeStyle="#0ff"; ctx.lineWidth=2; const r=rect(drag); ctx.strokeRect(r.x*z,r.y*z,r.w*z,r.h*z); }
  const tb=document.querySelector("#boxes tbody"); tb.innerHTML="";
  state[cur].persons.forEach((p,i)=>{ const b=p.box, tr=document.createElement("tr"); if(i===sel) tr.className="sel";
    tr.innerHTML=`<td>${i+1}</td><td>${b.x_px}</td><td>${b.y_px}</td><td>${b.width_px}</td><td>${b.height_px}</td><td>${p.uncertain?"uncertain · ":""}${p.visibility}</td><td>${p.note||""}</td>`;
    tr.onclick=()=>{sel=i;draw();}; tb.appendChild(tr); });
}
function px(e){ const r=cv.getBoundingClientRect(), z=zoom(); return {x:(e.clientX-r.left)/z, y:(e.clientY-r.top)/z}; }
function rect(d){ return {x:Math.round(Math.min(d.x0,d.x1)), y:Math.round(Math.min(d.y0,d.y1)), w:Math.max(1,Math.round(Math.abs(d.x1-d.x0))), h:Math.max(1,Math.round(Math.abs(d.y1-d.y0)))}; }
cv.onmousedown=e=>{ const p=px(e); drag={x0:p.x,y0:p.y,x1:p.x,y1:p.y,moved:false}; };
cv.onmousemove=e=>{ if(!drag) return; const p=px(e); drag.x1=p.x; drag.y1=p.y; drag.moved = Math.abs(drag.x1-drag.x0)>1 || Math.abs(drag.y1-drag.y0)>1; draw(); };
cv.onmouseup=e=>{ if(!drag) return; const p=px(e);
  if(drag.moved){ snapshot(); const r=rect(drag); state[cur].persons.push({box:{x_px:r.x,y_px:r.y,width_px:r.w,height_px:r.h},visibility:"full",uncertain:false,note:"added by owner"}); sel=state[cur].persons.length-1; state[cur].checked=false; save(); }
  else { sel=-1; state[cur].persons.forEach((q,i)=>{const b=q.box; if(p.x>=b.x_px-2&&p.x<=b.x_px+b.width_px+2&&p.y>=b.y_px-2&&p.y<=b.y_px+b.height_px+2) sel=i;}); }
  drag=null; draw(); };
function del(){ if(sel<0) return; snapshot(); state[cur].persons.splice(sel,1); sel=-1; state[cur].checked=false; save(); draw(); }
function vis(){ if(sel<0) return; snapshot(); const p=state[cur].persons[sel]; p.visibility = p.visibility==="full"?"partial":"full"; state[cur].checked=false; save(); draw(); }
function cert(){ if(sel<0) return; snapshot(); state[cur].persons[sel].uncertain=false; state[cur].checked=false; save(); draw(); }
function done(){ if(state[cur].persons.some(p=>p.uncertain)){ alert("Confirm or delete the magenta (uncertain) boxes first."); return; }
  state[cur].checked=true; save(); if(cur<DATA.length-1){cur++; sel=-1;} show(); }
document.getElementById("undo").onclick=undo; document.getElementById("reset").onclick=reset;
document.getElementById("del").onclick=del; document.getElementById("vis").onclick=vis; document.getElementById("cert").onclick=cert; document.getElementById("done").onclick=done;
document.getElementById("prev").onclick=()=>{ if(cur>0){cur--;sel=-1;show();} }; document.getElementById("next").onclick=()=>{ if(cur<DATA.length-1){cur++;sel=-1;show();} };
document.getElementById("zoom").onchange=draw;
document.getElementById("unusable").onchange=e=>{ state[cur].view = e.target.checked?"unusable":"usable"; state[cur].checked=false; save(); };
document.getElementById("note").onchange=e=>{ state[cur].note=e.target.value; save(); };
document.onkeydown=e=>{ if(e.target.tagName==="INPUT") return; if((e.ctrlKey||e.metaKey)&&e.key==="z"){ e.preventDefault(); undo(); return; } if(e.key==="Delete"||e.key==="Backspace") del(); else if(e.key==="v") vis(); else if(e.key==="c") cert(); else if(e.key==="Enter") done();
  else if(e.key==="ArrowRight") document.getElementById("next").click(); else if(e.key==="ArrowLeft") document.getElementById("prev").click(); };
document.getElementById("export").onclick=()=>{
  const out = DATA.map((d,i)=>({d,s:state[i]})).filter(x=>x.s.checked).map(({d,s})=>JSON.stringify({
    image_id:d.image_id, image_sha256:d.image_sha256, condition:d.condition, view:s.view,
    persons:s.view==="unusable"?[]:s.persons.map(p=>({box:p.box, visibility:p.visibility})), note:s.note,
    checked_by:"owner", drafted_by:"agent (visual inspection; no detector, no answer key)"}));
  if (out.length < DATA.length && !confirm(`${DATA.length-out.length} frames are not checked yet and will be left out. Export anyway?`)) return;
  const a=document.createElement("a"); a.href=URL.createObjectURL(new Blob([out.join("\n")+"\n"],{type:"application/jsonl"})); a.download="labels.jsonl"; a.click(); };
show();
</script></body></html>
"""


def main() -> int:
    folder = Path(sys.argv[1] if len(sys.argv) > 1 else "data/detection/reference")
    drafts = [
        json.loads(line)
        for line in (folder / "labels-draft.jsonl").read_text().splitlines()
        if line.strip()
    ]
    data = []
    for d in drafts:
        png = base64.b64encode(Path(d["frame"]).read_bytes()).decode()
        data.append(
            {
                "image_id": d["image_id"],
                "image_sha256": d["image_sha256"],
                "condition": d.get("condition", ""),
                "view": d.get("view", "usable"),
                "note": d.get("note", ""),
                "persons": d.get("persons", []),
                "png": f"data:image/png;base64,{png}",
            }
        )
    out = folder / "review.html"
    out.write_text(PAGE.replace("__DATA__", json.dumps(data)), encoding="utf-8")
    print(f"{out}: {len(data)} frames, {sum(len(d['persons']) for d in data)} drafted boxes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
