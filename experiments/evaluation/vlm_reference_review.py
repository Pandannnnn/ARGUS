#!/usr/bin/env python3
"""Build the owner's review page for M2-VLM01 (#93) pair references. Offline, standard library.

    python3 experiments/evaluation/vlm_reference_review.py data/vlm/pairs/dev-review-v1

Reads <dir>/pairs.jsonl (the crop/context pairs) and <dir>/references-draft.jsonl (one drafted
reference per pair) and writes <dir>/review.html. The page shows each pair's crop and context
exactly as the model receives them (from <dir>/images/, so keep the page in that folder) and a
form: is there a person in the crop, what are they on, which landmarks the context shows, which
scene conditions are visible, and a note. The owner checks every pair and exports
references.jsonl, which records ``"checked_by": "owner"``; unchecked pairs are left out.
Screening refuses to run until every pair has an owner-checked reference, so references are
never changed after seeing model replies.
"""

import json
import sys
from pathlib import Path

PERSON = ("yes", "no", "unclear")
SUPPORT = ("roof", "ground", "water", "other", "unclear", "none")
LANDMARKS = ("building", "roof", "tree", "water", "awning", "road", "vehicle", "boat", "debris")
CONDITIONS = ("flooding", "dark", "shadow", "occlusion", "blur")
"""The vocabularies of argus.vlm-description/v1 (a test keeps them equal to argus_vlm's)."""

PAGE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>#93 VLM pair references: owner check</title>
<style>
 body{font:14px system-ui,sans-serif;margin:0;background:#1d1f21;color:#e6e6e6}
 header{position:sticky;top:0;background:#26292c;padding:8px 14px;display:flex;gap:14px;align-items:center;z-index:2;border-bottom:1px solid #444}
 button{font:inherit;padding:5px 10px;border-radius:5px;border:1px solid #666;background:#33373b;color:#eee;cursor:pointer}
 button.primary{background:#2d6cdf;border-color:#2d6cdf}
 main{display:flex;gap:16px;padding:14px} #list{width:250px;flex:none;max-height:calc(100vh - 80px);overflow:auto}
 #list div{padding:4px 8px;border-radius:4px;cursor:pointer;display:flex;justify-content:space-between}
 #list div.sel{background:#2d6cdf} .ok{color:#6c6} .todo{color:#c96}
 .imgs{display:flex;gap:12px} .imgs figure{margin:0} .imgs img{width:448px;height:448px;border:1px solid #555;image-rendering:auto}
 figcaption{color:#aaa;font-size:12px;margin-top:2px}
 fieldset{border:1px solid #444;border-radius:5px;margin:8px 0;padding:6px 10px} legend{color:#aaa}
 label{margin-right:12px;white-space:nowrap} input[type=text]{width:600px;background:#2a2d30;color:#eee;border:1px solid #555;padding:4px}
 .help{color:#aaa;font-size:13px;line-height:1.5} .info{color:#bbb;font-size:13px}
</style></head><body>
<header><b>#93 VLM pair references: owner check</b><span id="progress"></span>
<button class="primary" id="export">Export references.jsonl</button></header>
<main><div id="list"></div><div id="pane">
<div class="info" id="info"></div>
<div class="imgs"><figure><img id="crop"><figcaption>Image 1: crop (as the model sees it)</figcaption></figure>
<figure><img id="context"><figcaption>Image 2: context; yellow square = the crop window</figcaption></figure></div>
<fieldset><legend>Is there a person in Image 1?</legend><span id="person"></span></fieldset>
<fieldset><legend>What is the person on? ("none" if no person)</legend><span id="support"></span></fieldset>
<fieldset><legend>Landmarks visible in Image 2 (all that apply)</legend><span id="landmarks"></span></fieldset>
<fieldset><legend>Scene conditions visible (all that apply)</legend><span id="conditions"></span></fieldset>
<div>Note: <input type="text" id="note"></div>
<p><button id="prev">◀ Prev</button> <button id="next">Next ▶</button>
 <button id="reset">Reset pair to draft</button> <button class="primary" id="done">Pair checked ✓ (Enter)</button></p>
<div class="help">Judge only what the two images show. The draft was made by an agent looking at these images; the
detector's matching to your #87 boxes is shown above as a hint only. Use "unclear" when you cannot tell.
"flooding" means flood water is visible; "dark" means low light; "occlusion" means something hides part of the person.</div>
</div></main>
<script>
const DATA = __DATA__;
const V = __VOCAB__;
const KEY = "argus93-vlm-review-v1";
let state = JSON.parse(localStorage.getItem(KEY) || "null");
if (!state || state.length !== DATA.length) state = DATA.map(d => fresh(d));
function fresh(d){ return {checked:false, person:d.draft.person, support:d.draft.support,
  landmarks:[...d.draft.landmarks], conditions:[...d.draft.conditions], note:d.draft.note||""}; }
let cur = 0;
function save(){ localStorage.setItem(KEY, JSON.stringify(state)); }
function radios(id, values, key){ const el = document.getElementById(id); el.innerHTML = "";
  for (const v of values){ const l = document.createElement("label"); const i = document.createElement("input");
    i.type = "radio"; i.name = id; i.checked = state[cur][key] === v; i.onchange = () => { state[cur][key] = v; save(); };
    l.append(i, " " + v); el.append(l); } }
function boxes(id, values, key){ const el = document.getElementById(id); el.innerHTML = "";
  for (const v of values){ const l = document.createElement("label"); const i = document.createElement("input");
    i.type = "checkbox"; i.checked = state[cur][key].includes(v);
    i.onchange = () => { const s = new Set(state[cur][key]); i.checked ? s.add(v) : s.delete(v);
      state[cur][key] = values.filter(x => s.has(x)); save(); };
    l.append(i, " " + v); el.append(l); } }
function list(){ const el = document.getElementById("list"); el.innerHTML = "";
  DATA.forEach((d, i) => { const r = document.createElement("div"); if (i === cur) r.className = "sel";
    r.innerHTML = `<span>#${i} ${d.hint}</span><span class="${state[i].checked ? "ok" : "todo"}">${state[i].checked ? "✓" : "…"}</span>`;
    r.onclick = () => { cur = i; show(); }; el.append(r); });
  const n = state.filter(s => s.checked).length;
  document.getElementById("progress").textContent = `${n} / ${DATA.length} checked`; }
function show(){ const d = DATA[cur];
  document.getElementById("crop").src = d.crop; document.getElementById("context").src = d.context;
  document.getElementById("info").textContent = `#${cur}  ${d.condition}  ·  ${d.image_id}  ·  hint: ${d.hint}  ·  detector confidence ${d.confidence}`;
  radios("person", V.person, "person"); radios("support", V.support, "support");
  boxes("landmarks", V.landmarks, "landmarks"); boxes("conditions", V.conditions, "conditions");
  const note = document.getElementById("note"); note.value = state[cur].note;
  note.oninput = () => { state[cur].note = note.value; save(); }; list(); }
document.getElementById("prev").onclick = () => { cur = Math.max(0, cur - 1); show(); };
document.getElementById("next").onclick = () => { cur = Math.min(DATA.length - 1, cur + 1); show(); };
document.getElementById("reset").onclick = () => { state[cur] = fresh(DATA[cur]); save(); show(); };
function done(){ state[cur].checked = true; save(); cur = Math.min(DATA.length - 1, cur + 1); show(); }
document.getElementById("done").onclick = done;
document.addEventListener("keydown", e => { if (e.key === "Enter" && e.target.id !== "note") done(); });
document.getElementById("export").onclick = () => {
  const lines = DATA.map((d, i) => [d, state[i]]).filter(([d, s]) => s.checked).map(([d, s]) => JSON.stringify({
    pair_id: d.pair_id, image_id: d.image_id, person: s.person, support: s.support, landmarks: s.landmarks,
    conditions: s.conditions, note: s.note, drafted_by: d.draft.drafted_by || "", checked_by: "owner"}));
  const unchecked = DATA.length - lines.length;
  if (unchecked && !confirm(`${unchecked} pairs are not checked yet and will be left out. Export anyway?`)) return;
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([lines.join("\n") + "\n"], {type: "application/json"}));
  a.download = "references.jsonl"; a.click(); };
show();
</script></body></html>
"""


def build(folder: Path) -> Path:
    folder = Path(folder)
    pairs = [json.loads(x) for x in (folder / "pairs.jsonl").read_text().splitlines() if x.strip()]
    drafts = {}
    for line in (folder / "references-draft.jsonl").read_text().splitlines():
        if line.strip():
            draft = json.loads(line)
            drafts[draft["pair_id"]] = draft
    data = []
    for pair in pairs:
        draft = drafts.get(pair["pair_id"])
        if draft is None:
            raise SystemExit(f"pair {pair['pair_id']} has no drafted reference")
        hint = pair.get("hint") or {}
        condition = pair.get("condition", {})
        data.append(
            {
                "pair_id": pair["pair_id"],
                "image_id": pair["image_id"],
                "crop": pair["crop"]["path"],
                "context": pair["context"]["path"],
                "condition": " ".join(
                    str(condition[k]) for k in ("layout", "variant", "height_m") if k in condition
                ),
                "hint": f"{hint.get('rule', '?')} IoU {hint.get('best_iou', '?')}",
                "confidence": round(pair["detection"]["confidence"], 3),
                "draft": draft,
            }
        )
    vocab = {
        "person": PERSON,
        "support": SUPPORT,
        "landmarks": LANDMARKS,
        "conditions": CONDITIONS,
    }
    page = PAGE.replace("__DATA__", json.dumps(data)).replace("__VOCAB__", json.dumps(vocab))
    out = folder / "review.html"
    out.write_text(page, encoding="utf-8")
    return out


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        print(__doc__)
        return 2
    print(f"wrote {build(Path(args[0]))}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
