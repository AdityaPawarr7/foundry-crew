"""Build a self-contained dashboard.html from runs/*/trace.json (+ patches)."""
from __future__ import annotations

import json
from pathlib import Path


def build(runs_dir: Path, out: Path) -> Path:
    runs = []
    for d in sorted(runs_dir.glob("*/trace.json")):
        t = json.loads(d.read_text())
        patches = {}
        for p in (d.parent / "patches").glob("*.diff"):
            patches[p.stem.replace("__", "/")] = p.read_text()[:20000]
        t["patches"] = patches
        runs.append(t)
    data = json.dumps(runs).replace("</", "<\\/")
    out.write_text(TEMPLATE.replace("/*__DATA__*/null", data))
    return out


TEMPLATE = r"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Foundry Crew Dashboard</title>
<style>
:root{--bg:#f7f7f5;--card:#fff;--ink:#1d1d1b;--mute:#6b6b66;--line:#e4e3de;
--a1:#2f6fde;--a2:#d9822b;--a3:#2a9d6f;--a4:#8a5cd6;--a5:#c94a5a;--a6:#5b6b7a;
--ok:#2a9d6f;--bad:#c94a5a;--warn:#d9a12b;--code:#f1f0ec}
@media (prefers-color-scheme:dark){:root:not([data-theme=light]){--bg:#141413;--card:#1e1e1c;--ink:#ecebe6;
--mute:#9a9992;--line:#33322f;--code:#262624}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);
font:14px/1.45 ui-sans-serif,system-ui,-apple-system,"Segoe UI",sans-serif}
header{padding:22px 24px 8px;max-width:1280px;margin:auto}
h1{font-size:22px;margin:0}h2{font-size:15px;margin:0 0 12px}
.sub{color:var(--mute)}main{max-width:1280px;margin:auto;padding:8px 24px 48px;display:grid;gap:16px}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:16px}
.grid{display:grid;gap:16px}.g2{grid-template-columns:1fr 1fr}@media(max-width:860px){.g2{grid-template-columns:1fr}}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(140px,1fr));gap:12px}
.kpi{border:1px solid var(--line);border-radius:10px;padding:10px 12px}
.kpi b{display:block;font-size:22px}.kpi span{color:var(--mute);font-size:12px}
.delta{font-size:12px;margin-left:4px}
.tabs{display:flex;gap:6px;flex-wrap:wrap}.tab{border:1px solid var(--line);background:var(--card);color:var(--ink);
border-radius:999px;padding:5px 12px;cursor:pointer;font:inherit}.tab.on{background:var(--ink);color:var(--bg)}
table{width:100%;border-collapse:collapse;font-size:13px}th,td{text-align:left;padding:7px 8px;border-bottom:1px solid var(--line);vertical-align:top}
th{color:var(--mute);font-weight:600;font-size:12px}tr.click{cursor:pointer}tr.click:hover{background:var(--code)}
.pill{display:inline-block;padding:1px 8px;border-radius:999px;font-size:12px;font-weight:600;color:#fff}
.dot{display:inline-block;width:9px;height:9px;border-radius:50%;margin-right:2px}
pre{background:var(--code);border-radius:8px;padding:10px;overflow:auto;max-height:420px;font-size:12px;margin:0}
.add{color:var(--ok)}.del{color:var(--bad)}.muted{color:var(--mute)}
.pipe{display:flex;align-items:center;gap:6px;flex-wrap:wrap}
.node{border:2px solid;border-radius:10px;padding:8px 10px;min-width:110px}.node b{display:block}.node small{color:var(--mute)}
.arrow{color:var(--mute)}svg text{fill:var(--mute);font-size:11px}
.legend{display:flex;gap:12px;flex-wrap:wrap;font-size:12px;color:var(--mute);margin-top:6px}
.wrap{overflow-x:auto}
</style></head><body>
<header><h1>Foundry Crew</h1>
<div class="sub">A multi-agent pipeline that makes open-source projects Concentrate-compatible, with every agent run traced.</div></header>
<main>
<section class="card"><h2>Pipeline</h2><div class="pipe" id="pipe"></div></section>
<section class="card"><h2>Iterations: how each spec version performed</h2>
<div class="kpis" id="itkpis"></div><div class="grid g2" style="margin-top:14px">
<div><div class="muted" style="font-size:12px;margin-bottom:4px">Outcome rates by version</div><div id="itchart" class="wrap"></div></div>
<div><div class="muted" style="font-size:12px;margin-bottom:4px">Mean independent judge score (0–10) by version</div><div id="jchart" class="wrap"></div></div>
</div></section>
<section class="card"><div style="display:flex;justify-content:space-between;gap:12px;flex-wrap:wrap;align-items:center">
<h2 style="margin:0">Run detail</h2><div class="tabs" id="runtabs"></div></div>
<div class="sub" id="runnote" style="margin:8px 0 12px"></div>
<div class="kpis" id="runkpis"></div></section>
<section class="grid g2">
<div class="card"><h2>Repos in this run</h2><div class="wrap"><table id="repotable"></table></div></div>
<div class="card"><h2>Tokens by agent</h2><div id="tokchart"></div><h2 style="margin-top:16px">Scout decisions</h2><div class="wrap"><table id="scouttable"></table></div></div>
</section>
<section class="card"><h2>Timeline (agent activity per repo)</h2><div id="timeline" class="wrap"></div><div class="legend" id="tlegend"></div></section>
<section class="card" id="detail"><h2>Select a repo above</h2></section>
<section class="card"><h2>Event log</h2><div class="wrap" style="max-height:360px;overflow:auto"><table id="events"></table></div></section>
</main>
<script>
const RUNS=/*__DATA__*/null||[];
const AG=["scout","recon","adapter","verifier","reviewer","judge","orchestrator"];
const COL={scout:"var(--a6)",recon:"var(--a1)",adapter:"var(--a2)",verifier:"var(--a3)",reviewer:"var(--a4)",judge:"var(--a5)",orchestrator:"var(--mute)"};
const ROLE={scout:"ranks candidate repos",recon:"maps stack + provider seams",adapter:"writes the patch",verifier:"applies + checks (tools)",reviewer:"approves or sends back",judge:"independent grade"};
const ST={approved:"var(--ok)",rejected:"var(--warn)",verify_failed:"var(--bad)",error:"var(--bad)",no_targets:"var(--mute)",skipped_by_scout:"var(--mute)",running:"var(--a1)"};
const $=id=>document.getElementById(id);const esc=s=>String(s??"").replace(/[&<>]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;"}[c]));
const fmt=(n,d=0)=>n==null||isNaN(n)?"–":Number(n).toFixed(d);
function stats(r){const rs=Object.values(r.repos).filter(x=>x.status&&x.status!=="skipped_by_scout");const n=rs.length||1;
 const ev=r.events.filter(e=>e.input_tokens!=null);const tok=ev.reduce((a,e)=>a+e.input_tokens+e.output_tokens,0);
 const js=rs.map(x=>x.judge_score).filter(x=>x!=null);
 const first=rs.filter(x=>x.rounds_log&&x.rounds_log[0]&&x.rounds_log[0].verifier_passed).length;
 return {n:rs.length,approved:rs.filter(x=>x.status==="approved").length/n,verify:rs.filter(x=>x.checks&&x.checks.every(c=>c.ok)).length/n,
 first:first/n,judge:js.length?js.reduce((a,b)=>a+b,0)/js.length:null,rounds:rs.reduce((a,x)=>a+(x.rounds||0),0)/n,
 tokens:tok,calls:ev.length,elapsed:r.meta.elapsed_s,halluc:rs.reduce((a,x)=>a+((x.hallucinated_files||[]).length),0),
 badjson:r.events.filter(e=>e.kind==="bad_json").length}}
// pipeline
$("pipe").innerHTML=["scout","recon","adapter","verifier","reviewer","judge"].map((a,i)=>
 (i?`<span class="arrow">${a==="verifier"?"⇄":"→"}</span>`:"")+`<div class="node" style="border-color:${COL[a]}"><b>${a[0].toUpperCase()+a.slice(1)}</b><small>${ROLE[a]}</small></div>`).join("")+
 `<div class="muted" style="font-size:12px;width:100%;margin-top:6px">Adapter → Verifier → Reviewer repeats up to <i>max_rounds</i>, feeding the failures back. The Judge sits outside the loop: it uses a fixed rubric and a different model family, and is the same across all versions.</div>`;
// iterations
const byV={};RUNS.forEach(r=>{(byV[r.meta.spec_version]=byV[r.meta.spec_version]||[]).push(r)});
const VS=Object.keys(byV).sort();const latestOf=v=>byV[v][byV[v].length-1];
const VST=VS.map(v=>({v,s:stats(latestOf(v)),notes:latestOf(v).meta.spec_notes}));
function kpi(lbl,val,prev,fmtf,better="up"){let d="";if(prev!=null&&val!=null){const df=val-prev;if(Math.abs(df)>1e-9){const good=(df>0)===(better==="up");
 d=`<span class="delta" style="color:${good?"var(--ok)":"var(--bad)"}">${df>0?"▲":"▼"} ${fmtf(Math.abs(df))}</span>`}}
 return `<div class="kpi"><span>${lbl}</span><b>${fmtf(val)}${d}</b></div>`}
const pct=x=>x==null?"–":Math.round(x*100)+"%";
if(VST.length){const a=VST[VST.length-1],p=VST.length>1?VST[VST.length-2]:null;
 $("itkpis").innerHTML=`<div class="kpi"><span>Versions run</span><b>${VS.join(" → ")}</b></div>`+
 kpi("Approved ("+a.v+")",a.s.approved,p&&p.s.approved,pct)+kpi("Verified on 1st try",a.s.first,p&&p.s.first,pct)+
 kpi("Judge score",a.s.judge,p&&p.s.judge,x=>fmt(x,1))+kpi("Avg rounds",a.s.rounds,p&&p.s.rounds,x=>fmt(x,1),"down")+
 kpi("Tokens",a.s.tokens,p&&p.s.tokens,x=>x>=1000?fmt(x/1000,1)+"k":fmt(x),"down");}
function bars(el,groups,series,max,fmtf){const W=Math.max(360,groups.length*150),H=210,pad=30,bw=Math.min(28,(W/groups.length-30)/series.length);
 let s=`<svg width="${W}" height="${H}" viewBox="0 0 ${W} ${H}">`;
 for(let i=0;i<=4;i++){const y=H-pad-(H-pad-14)*i/4;s+=`<line x1="30" x2="${W}" y1="${y}" y2="${y}" stroke="var(--line)"/><text x="0" y="${y+4}">${fmtf(max*i/4)}</text>`}
 groups.forEach((g,gi)=>{const gx=40+gi*(W-40)/groups.length;series.forEach((se,si)=>{const v=se.vals[gi]??0;const h=(H-pad-14)*v/max;
 const x=gx+si*(bw+4);s+=`<rect x="${x}" y="${H-pad-h}" width="${bw}" height="${h}" rx="3" fill="${se.c}"><title>${se.n} ${g}: ${fmtf(v)}</title></rect>`;
 s+=`<text x="${x+bw/2}" y="${H-pad-h-4}" text-anchor="middle">${fmtf(v)}</text>`});
 s+=`<text x="${gx+series.length*(bw+4)/2}" y="${H-10}" text-anchor="middle" style="fill:var(--ink);font-weight:600">${g}</text>`});
 el.innerHTML=s+"</svg>"+`<div class="legend">${series.map(se=>`<span><i class="dot" style="background:${se.c}"></i>${se.n}</span>`).join("")}</div>`}
bars($("itchart"),VS,[{n:"approved",c:"var(--a3)",vals:VST.map(x=>x.s.approved)},{n:"verified on 1st try",c:"var(--a1)",vals:VST.map(x=>x.s.first)},
 {n:"verified (final)",c:"var(--a4)",vals:VST.map(x=>x.s.verify)}],1,pct);
bars($("jchart"),VS,[{n:"judge score",c:"var(--a2)",vals:VST.map(x=>x.s.judge||0)}],10,x=>fmt(x,1));
// run tabs
let cur=RUNS.length-1;
function drawTabs(){$("runtabs").innerHTML=RUNS.map((r,i)=>`<button class="tab ${i===cur?"on":""}" onclick="sel(${i})">${esc(r.meta.spec_version)} · ${esc(r.meta.run_id.slice(9,15).replace(/(..)(..)(..)/,"$1:$2"))}</button>`).join("")}
window.sel=i=>{cur=i;drawTabs();drawRun()};
function drawRun(){const r=RUNS[cur];if(!r)return;const s=stats(r);
 $("runnote").innerHTML=`<b>${esc(r.meta.spec_version)}</b>: ${esc(r.meta.spec_notes)}. Models: ${Object.entries(r.meta.config.models).map(([a,m])=>a+"="+m).join(", ")}, max_rounds=${r.meta.config.max_rounds}`;
 $("runkpis").innerHTML=kpi("Repos attempted",s.n,null,fmt)+kpi("Approved",s.approved,null,pct)+kpi("Judge score",s.judge,null,x=>fmt(x,1))+
 kpi("LLM calls",s.calls,null,fmt)+kpi("Tokens",s.tokens,null,x=>fmt(x/1000,1)+"k")+kpi("Wall time",s.elapsed,null,x=>fmt(x/60,1)+" min")+
 kpi("Hallucinated paths",s.halluc,null,fmt)+kpi("Bad-JSON re-asks",s.badjson,null,fmt);
 const rows=Object.entries(r.repos).filter(([,v])=>v.status!=="skipped_by_scout");
 $("repotable").innerHTML=`<tr><th>Repo</th><th>Status</th><th>Strategy</th><th>Rounds</th><th>Checks</th><th>Review</th><th>Judge</th><th>Diff</th></tr>`+
 rows.map(([k,v])=>`<tr class="click" onclick="detail('${k}')"><td><b>${esc(k)}</b><div class="muted" style="font-size:11px">${esc(v.stack||"")}</div></td>
 <td><span class="pill" style="background:${ST[v.status]||"var(--mute)"}">${esc(v.status)}</span></td><td>${esc(v.strategy||"–")}</td><td>${v.rounds??"–"}</td>
 <td>${(v.checks||[]).map(c=>`<i class="dot" title="${esc(c.name)}" style="background:${c.ok?"var(--ok)":"var(--bad)"}"></i>`).join("")}</td>
 <td>${v.review_score??"–"}</td><td><b>${v.judge_score!=null?fmt(v.judge_score,1):"–"}</b></td><td>${v.diff_lines??"–"}</td></tr>`).join("");
 const sc=r.meta.scout||[];$("scouttable").innerHTML=`<tr><th>Repo</th><th>Score</th><th>Go</th><th>Reason</th></tr>`+
 sc.map(x=>`<tr><td>${esc(x.repo)}</td><td>${esc(x.score)}</td><td>${x.go?"✔":"✗"}</td><td class="muted">${esc(x.reason)}</td></tr>`).join("");
 // tokens by agent
 const tk={};r.events.filter(e=>e.input_tokens!=null).forEach(e=>{tk[e.agent]=tk[e.agent]||{i:0,o:0};tk[e.agent].i+=e.input_tokens;tk[e.agent].o+=e.output_tokens});
 const mx=Math.max(1,...Object.values(tk).map(x=>x.i+x.o));
 $("tokchart").innerHTML=Object.entries(tk).sort((a,b)=>AG.indexOf(a[0])-AG.indexOf(b[0])).map(([a,x])=>`<div style="display:flex;align-items:center;gap:8px;margin:5px 0">
 <div style="width:72px">${a}</div><div style="flex:1;display:flex;height:16px;background:var(--code);border-radius:4px;overflow:hidden">
 <div style="width:${100*x.i/mx}%;background:${COL[a]};opacity:.55" title="input ${x.i}"></div><div style="width:${100*x.o/mx}%;background:${COL[a]}" title="output ${x.o}"></div></div>
 <div class="muted" style="width:90px;text-align:right">${fmt((x.i+x.o)/1000,1)}k</div></div>`).join("")+`<div class="legend"><span>faded = input tokens, solid = output tokens</span></div>`;
 // timeline
 const repos=rows.map(([k])=>k),T=Math.max(1,r.meta.elapsed_s||1),W=1100,lh=26,top=20;
 let svg=`<svg width="${W}" height="${top+lh*(repos.length+1)+20}">`;
 for(let i=0;i<=5;i++){const x=150+(W-160)*i/5;svg+=`<line x1="${x}" x2="${x}" y1="${top-6}" y2="${top+lh*(repos.length+1)}" stroke="var(--line)"/><text x="${x}" y="12" text-anchor="middle">${fmt(T*i/5,T<20?1:0)}s</text>`}
 const lanes=["(run)",...repos];lanes.forEach((l,i)=>svg+=`<text x="0" y="${top+lh*i+15}" style="fill:var(--ink)">${esc(l.split("/").pop())}</text>`);
 r.events.forEach(e=>{const li=e.repo?lanes.indexOf(e.repo):0;if(li<0)return;const end=e.t,st=e.latency_s?Math.max(0,end-e.latency_s):end;
 const x=150+(W-160)*st/T,w=Math.max(3,(W-160)*(end-st)/T);
 svg+=`<rect x="${x}" y="${top+lh*li+4}" width="${w}" height="${lh-10}" rx="3" fill="${COL[e.agent]||"var(--mute)"}" opacity="${e.kind==="llm_call"||e.kind==="result"?1:.5}"><title>${esc(e.agent)} ${esc(e.kind)} @${e.t}s ${e.round?"r"+e.round:""}\n${esc(e.summary)}</title></rect>`});
 $("timeline").innerHTML=svg+"</svg>";
 $("tlegend").innerHTML=AG.map(a=>`<span><i class="dot" style="background:${COL[a]}"></i>${a}</span>`).join("")+"<span>hover a block for details</span>";
 $("events").innerHTML=`<tr><th>t</th><th>Agent</th><th>Repo</th><th>Rd</th><th>Event</th><th>Summary</th><th>Tokens</th></tr>`+
 r.events.map(e=>`<tr><td>${fmt(e.t,1)}</td><td><i class="dot" style="background:${COL[e.agent]}"></i>${e.agent}</td><td>${esc((e.repo||"").split("/").pop())}</td><td>${e.round||""}</td>
 <td>${e.kind}</td><td>${esc(e.summary)}</td><td class="muted">${e.input_tokens!=null?e.input_tokens+"/"+e.output_tokens:""}</td></tr>`).join("");
 const first=rows.find(([,v])=>v.status==="approved")||rows[0];if(first)detail(first[0]);}
window.detail=k=>{const r=RUNS[cur],v=r.repos[k];if(!v)return;const diff=r.patches[k]||"";
 const dh=diff.split("\n").map(l=>`<span class="${l.startsWith("+")&&!l.startsWith("+++")?"add":l.startsWith("-")&&!l.startsWith("---")?"del":""}">${esc(l)}</span>`).join("\n");
 const jb=v.judge&&v.judge.breakdown?Object.entries(v.judge.breakdown).map(([a,b])=>`<span class="kpi" style="display:inline-block;margin:0 6px 6px 0"><span>${a}</span><b style="font-size:16px">${b}</b></span>`).join(""):"";
 $("detail").innerHTML=`<h2>${esc(k)} <span class="pill" style="background:${ST[v.status]}">${esc(v.status)}</span></h2>
 <div class="grid g2"><div>
 <p><b>Strategy:</b> ${esc(v.strategy)} · <b>Targets:</b> ${(v.target_files||[]).map(esc).join(", ")}${(v.hallucinated_files||[]).length?` · <span style="color:var(--bad)">hallucinated: ${v.hallucinated_files.map(esc).join(", ")}</span>`:""}</p>
 <p><b>Rounds:</b></p><table><tr><th>#</th><th>Verifier</th><th>Failed checks</th><th>Review</th></tr>${(v.rounds_log||[]).map(x=>`<tr><td>${x.round}</td><td>${x.verifier_passed?"✔":"✗"}</td><td>${esc((x.failed_checks||[]).join(", "))}</td><td>${esc(x.review_verdict||"–")} ${x.review_score??""}</td></tr>`).join("")}</table>
 <p><b>Verifier checks:</b></p><table>${(v.checks||[]).map(c=>`<tr><td><i class="dot" style="background:${c.ok?"var(--ok)":"var(--bad)"}"></i>${esc(c.name)}</td><td class="muted">${esc(c.detail)}</td></tr>`).join("")}</table>
 <p><b>Independent judge:</b> ${v.judge_score!=null?fmt(v.judge_score,1)+"/10":"–"}</p>${jb}<p class="muted">${esc(v.judge&&v.judge.comment)}</p>
 <p><b>How to enable (Adapter notes):</b> <span class="muted">${esc(v.notes||v.error||"")}</span></p></div>
 <div><p><b>Patch</b> (${v.diff_lines??0} changed lines)</p><pre>${dh||"(no diff)"}</pre></div></div>`};
if(RUNS.length){drawTabs();drawRun()}else{document.querySelector("main").insertAdjacentHTML("afterbegin",'<div class="card">No runs yet. Run <code>python3 -m crew run</code>.</div>')}
</script></body></html>
"""
