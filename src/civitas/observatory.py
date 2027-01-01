"""Evidence-bound society observatory; aggregate patterns are operational measurements."""
from collections import Counter
import math
import json
from pathlib import Path
import tempfile
from civitas import sdk
from civitas.experiments import atomic_json
from civitas.persistence import checkpoint_load

def network_snapshot(state):
    if state.social is None or state.demography is None:raise ValueError("social checkpoint required")
    nodes=[dict(id=i,region=int(state.demography.regions[int(state.household_of_agent[i])])) for i,d in enumerate(state.demography.death_steps) if d is None]
    ids={n["id"] for n in nodes};adj={i:set() for i in ids}
    for a,b in state.social.edges:
        if a not in ids or b not in ids or a==b or b in adj[a]:raise ValueError("invalid observed edge")
        adj[a].add(b);adj[b].add(a)
    sizes=[];unseen=set(ids)
    while unseen:
        stack=[unseen.pop()];count=0
        while stack:
            a=stack.pop();count+=1
            new=adj[a]&unseen;unseen.difference_update(new);stack.extend(new)
        sizes.append(count)
    wedges=sum(len(v)*(len(v)-1)//2 for v in adj.values())
    closed=sum(len(adj[a]&adj[b]) for a,b in state.social.edges)
    regions={n["id"]:n["region"] for n in nodes}
    return dict(step=state.step,nodes=nodes,edges=state.social.edges,metrics=dict(living=len(nodes),edges=len(state.social.edges),components=len(sizes),largest_component=max(sizes,default=0),isolates=sum(not v for v in adj.values()),transitivity=closed/wedges if wedges else None,cross_region_edge_fraction=sum(regions[a]!=regions[b] for a,b in state.social.edges)/len(state.social.edges) if state.social.edges else None))

def render_network(snapshot,destination):
    from matplotlib.figure import Figure
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.collections import LineCollection
    dest=Path(destination)
    if dest.exists() or dest.suffix.lower() not in (".svg",".png"):raise ValueError("network figure must be new PNG or SVG")
    nodes=snapshot["nodes"]
    if len(nodes)>2000:raise ValueError("network figure limited to 2000 living nodes; JSON retains full network")
    regions=sorted({n["region"] for n in nodes});positions={}
    for i,r in enumerate(regions):
        group=[n["id"] for n in nodes if n["region"]==r]
        for j,k in enumerate(group):
            theta=2*math.pi*j/len(group);positions[k]=(3*i+math.cos(theta),math.sin(theta))
    fig=Figure(figsize=(max(6,min(18,3*len(regions))),5),layout="constrained");FigureCanvasAgg(fig);ax=fig.subplots()
    ax.add_collection(LineCollection([[positions[a],positions[b]] for a,b in snapshot["edges"]],colors="#64748b",linewidths=.6,alpha=.4))
    for i,r in enumerate(regions):
        xy=[positions[n["id"]] for n in nodes if n["region"]==r]
        ax.scatter([p[0] for p in xy],[p[1] for p in xy],s=22,label=f"Region {r}")
    ax.autoscale();ax.set_aspect("equal");ax.axis("off");ax.set_title(f"Recorded living social network — period {snapshot['step']}")
    if nodes:ax.legend()
    fig.supxlabel("Synthetic identities; layout is schematic, edges are recorded.",fontsize=8)
    dest.parent.mkdir(parents=True,exist_ok=True);fig.savefig(dest,dpi=150);return dest

def inspect(directory):
    root=Path(directory);record=sdk.inspect_run(root);manifest=record["manifest"]
    c,opening,_=checkpoint_load(root/"opening.npz");_,closing,_=checkpoint_load(root/"checkpoint.npz")
    macro = c.integrated_macro_version is not None
    if c.demography is None and not macro:raise ValueError("demographic or integrated macroeconomic run required")
    timeline=[]
    streams = ("governance_transactions.jsonl","technology_transactions.jsonl","society_transactions.jsonl","migration_transactions.jsonl","social_transactions.jsonl")
    if macro:
        streams += ("bank_transactions.jsonl", "fiscal_transactions.jsonl", "financial_transactions.jsonl")
    if c.central_bank_enabled:streams+=("central_bank_operations.jsonl",)
    for filename in streams:
        if filename not in manifest["files"]:continue
        with (root/filename).open(encoding="utf-8") as stream:
            for line in stream:
                row=json.loads(line)
                if not manifest["initial_step"]<row["step"]<=manifest["initial_step"]+manifest["completed_steps"]:raise ValueError("timeline outside recorded horizon")
                timeline.append(dict(stream=filename.removesuffix(".jsonl"),event=row))
    timeline.sort(key=lambda x:x["event"]["step"])
    keys=("step","population","demography_children","demography_working_age","demography_older","population_by_region","cohort_skill_mean","cohort_skill_sd","production_units","consumption_units","employment_rate","disposable_income_gini","technology_total_employment_rate","technology_disposable_income_gini","resource_stock","cross_region_trade_cents","social_edges","social_peer_quotes")
    if macro:
        keys += ("macro_chronology", "macro_accounts", "macro_market_turnover_ratio")
        keys += tuple(k for k in record["observations"][0] if k.startswith("macro_") and k.endswith("_cents")) if record["observations"] else ()
    return dict(run_id=manifest["run_id"],runtime=manifest["runtime"],current_runtime_matches=record["current_runtime_matches"],scenario=record["scenario"]["name"],observations=[{k:r[k] for k in keys if k in r} for r in record["observations"]],timeline=timeline,opening_network=network_snapshot(opening) if opening.social is not None else None,closing_network=network_snapshot(closing) if closing.social is not None else None,limitation="Verified artifact integrity and observed aggregates; not empirical validation, consciousness, optimality or causal proof.")

def export(directories,destination,*,figures=True):
    from civitas import visualization as viz
    paths=[Path(p) for p in directories]
    if not paths or len(paths)>16:raise ValueError("choose 1–16 run directories")
    reports=[inspect(p) for p in paths]
    if len({r["run_id"] for r in reports})!=len(reports):raise ValueError("duplicate observatory run")
    dest=Path(destination)
    if dest.exists() or dest.is_symlink():raise ValueError("observatory output must be new")
    dest.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".observatory-",dir=dest.parent) as tmp:
        stage=Path(tmp)/"report";stage.mkdir()
        atomic_json(stage/"observatory.json",dict(schema_version=1,runs=reports))
        metrics=["demography_children","demography_working_age","demography_older","production_units","employment_rate","disposable_income_gini","resource_stock","social_peer_quotes","cross_region_trade_cents"]
        metrics += ["macro_nominal_consumption_cents", "macro_reference_net_output_cents",
                    "macro_base_money_cents", "macro_broad_money_cents", "macro_market_turnover_ratio"]
        for metric in metrics:
            if all(r["observations"] and all(metric in row for row in r["observations"]) for r in reports):
                report=viz.from_runs(paths,metric)
                viz.export_data(report,stage/(metric+".csv"))
                if figures:viz.render(report,stage/(metric+".svg"))
        if figures:
            for i,r in enumerate(reports):
                n=r["closing_network"]
                if n is not None and len(n["nodes"])<=2000:render_network(n,stage/f"network-{i+1}.svg")
        stage.rename(dest)
    return dict(output=str(dest),runs=len(reports),files=sorted(p.name for p in dest.iterdir()),limitation=reports[0]["limitation"])
