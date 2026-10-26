from __future__ import annotations
import json, random, pathlib, sys
from collections import deque

LOADS={
2:100,3:90,4:120,5:60,6:60,7:200,8:200,9:60,10:60,11:45,12:60,13:60,14:120,15:60,16:60,17:60,18:90,
19:90,20:90,21:90,22:90,23:90,24:420,25:420,26:60,27:60,28:60,29:120,30:200,31:150,32:210,33:60}
BASE_PAIRS=[
(1,2),(2,3),(3,4),(4,5),(5,6),(6,7),(7,8),(8,9),(9,10),(10,11),(11,12),(12,13),(13,14),(14,15),(15,16),(16,17),(17,18),
(2,19),(19,20),(20,21),(21,22),(3,23),(23,24),(24,25),(6,26),(26,27),(27,28),(28,29),(29,30),(30,31),(31,32),(32,33)]
TIES=[(8,21),(9,15),(12,22),(18,33),(25,29)]
SWAPS=[((8,21),(7,8)),((9,15),(14,15)),((12,22),(11,12)),((18,33),(17,18)),((25,29),(28,29))]
UNCERTAIN_PAIRS=[(3,4),(6,7),(7,8),(11,12),(14,15),(17,18),(24,25),(28,29),(31,32)]

def eid(u,v,prefix='L'):
    a,b=sorted((u,v)); return f"{prefix}{a:02d}_{b:02d}"

def tree_ok(edges):
    if len(edges)!=32:return False
    p=list(range(34))
    def find(x):
        while p[x]!=x:
            p[x]=p[p[x]];x=p[x]
        return x
    for u,v in edges:
        a,b=find(u),find(v)
        if a==b:return False
        p[a]=b
    r=find(1)
    return all(find(i)==r for i in range(1,34))

def templates():
    base=set(BASE_PAIRS); out=[]
    def add(name, swaps):
        e=set(base)
        for tie,rem in swaps:
            e.remove(tuple(rem)); e.add(tuple(tie))
        if tree_ok(e):
            out.append({'id':name,'closed_lines':sorted([eid(u,v,'T' if (u,v) in TIES or (v,u) in TIES else 'L') for u,v in e])})
    add('K0',[])
    for i,s in enumerate(SWAPS): add(f'K{i+1}',[s])
    # Two genuine multi-tie operating trees increase switching-order variety.
    return out

def network(seed):
    rng=random.Random(seed)
    lines=[]
    # Use generous but nonuniform thermal capacities. IDs retain standard 33-bus topology.
    for u,v in BASE_PAIRS:
        cap=1800 if u<7 else (1200 if u<19 else 900)
        pair=(u,v)
        rep=3 + (abs(u-v)+u+v+seed)%3
        lines.append({'id':eid(u,v),'u':u,'v':v,'capacity_kw':cap,'site_bus':v,'repair_hours':rep,'normally_closed':True})
    for u,v in TIES:
        lines.append({'id':eid(u,v,'T'),'u':u,'v':v,'capacity_kw':900,'site_bus':v,'repair_hours':4,'normally_closed':False})
    # Shortest-path travel times on the base feeder, converted to integer hours.
    adj={i:[] for i in range(1,34)}
    for u,v in BASE_PAIRS: adj[u].append(v);adj[v].append(u)
    travel={}
    for s in range(1,34):
        d={s:0};q=deque([s])
        while q:
            u=q.popleft()
            for v in adj[u]:
                if v not in d: d[v]=d[u]+1;q.append(v)
        travel[str(s)]={str(v):1+d[v]//5 for v in range(1,34)}
    return {
        'buses':list(range(1,34)),
        'loads_kw':{str(k):v for k,v in LOADS.items()},
        'sources':[{'bus':1,'capacity_kw':2500},{'bus':18,'capacity_kw':450},{'bus':33,'capacity_kw':350}],
        'lines':lines,
    },travel

def make(seed, W=10, T=5, uncertain_n=7, menu=2, package_cap=26):
    rng=random.Random(seed)
    net,travel=network(seed)
    uncpairs=UNCERTAIN_PAIRS[:uncertain_n]
    uncertain=[eid(*p) for p in uncpairs]
    # Distinct scenario damage masks. Avoid all-healthy and all-damaged extremes.
    masks=[]
    while len(masks)<W:
        k=rng.choice([2,2,3,3,4] if uncertain_n>=7 else [1,2,2,3])
        m=tuple(sorted(rng.sample(range(uncertain_n),k)))
        if m not in masks:masks.append(m)
    scenarios=[]
    for w,m in enumerate(masks):
        # Reports deliberately reveal only sparse coarse information. Full history is retained.
        reports=[]
        for t in range(T):
            if t==0:
                reports.append('A'+str(int(0 in m)))
            elif t==2 and uncertain_n>1:
                reports.append('B'+str(int(1 in m)))
            elif t==4 and T>4 and uncertain_n>2:
                reports.append('C'+str(int(2 in m)))
            else:
                reports.append('N')
        scenarios.append({'id':f'w{w:02d}','weight':rng.choice([1,1,2,3]),'damaged_lines':[uncertain[i] for i in m],'reports':reports})
    tpls=templates()
    # Work bundles are crossed with switching templates, then deterministically sampled to a bounded library.
    # This mirrors pre-engineered work/switching packages used by an offline restoration study.
    patterns=[]
    patterns.append(([None,None],None,'idle'))
    for e in uncertain:
        patterns.append(([e,None],None,f'c0_{e}'))
        patterns.append(([None,e],None,f'c1_{e}'))
        patterns.append(([None,None],e,f'ins_{e}'))
    # Pair repairs and repair+inspect patterns create interactions but remain operationally interpretable.
    for a,b in list(zip(uncertain,uncertain[1:]))[:max(3,uncertain_n-2)]:
        patterns.append(([a,b],None,f'pair_{a}_{b}'))
        patterns.append(([a,None],b,f'ri0_{a}_{b}'))
        patterns.append(([None,a],b,f'ri1_{a}_{b}'))
    packages=[]
    for t in range(T):
        stage=[]
        for tpl in tpls:
            for repairs,ins,tag in patterns:
                stage.append({'id':f'A{t}_{tpl["id"]}_{tag}','template':tpl['id'],'repairs':repairs,'inspect':ins,'fixed_cost':0})
        # Keep a broad but finite library of pre-engineered operating packages.  The
        # library is not a Cartesian product: utilities pre-clear selected work/switch
        # combinations, and the optimizer must synthesize a policy from that menu.
        keep=[]
        # One do-nothing work package for every switching tree.
        for tpl in tpls:
            cand=[p for p in stage if p['template']==tpl['id'] and '_idle' in p['id']]
            keep.append(cand[0])
        # Guarantee repair and inspection coverage for every uncertain line, but vary
        # the crew/template pairing so the package library remains nontrivial.
        for j,e in enumerate(uncertain):
            tag=('_c0_' if j%2==0 else '_c1_')+e
            cand=[p for p in stage if tag in p['id']]
            keep.append(cand[(j+t)%len(cand)])
            cand=[p for p in stage if p['inspect']==e and p['repairs']==[None,None]]
            keep.append(cand[(2*j+t)%len(cand)])
        rest=[p for p in stage if p not in keep]
        rng.shuffle(rest)
        keep += rest[:max(0,package_cap-len(keep))]
        # Stable unique order.
        dd={p['id']:p for p in keep}
        packages.append([dd[k] for k in sorted(dd)])
    return {
        'format_version':2,
        'horizon':T,
        'stage_hours':8,
        'inspection_budget':1,
        'inspection_cost':2,
        'switch_operation_cost':1,
        'approved_template_count':menu,
        'initial_template':'K0',
        'network':net,
        'travel_time':travel,
        'crews':[{'id':'C0','start_bus':1},{'id':'C1','start_bus':18}],
        'uncertain_lines':uncertain,
        'templates':tpls,
        'scenarios':scenarios,
        'packages':packages,
        'provenance':{'generator':'authoring/generate_instances.py','seed':seed,'base_network':'IEEE 33-bus feeder topology (Baran-Wu lineage)'}
    }

def main():
    out=pathlib.Path(sys.argv[1]) if len(sys.argv)>1 else pathlib.Path('.')
    out.mkdir(parents=True,exist_ok=True)
    specs={
        'public':dict(seed=3101,W=6,T=4,uncertain_n=5,menu=2,package_cap=24),
        'h_endogenous':dict(seed=4101,W=10,T=4,uncertain_n=7,menu=2,package_cap=22),
        'h_menu':dict(seed=4102,W=10,T=4,uncertain_n=7,menu=1,package_cap=23),
        'h_network':dict(seed=4103,W=11,T=4,uncertain_n=8,menu=2,package_cap=24),
        'h_combo':dict(seed=4104,W=12,T=4,uncertain_n=8,menu=2,package_cap=25),
        'h_horizon':dict(seed=4308,W=9,T=5,uncertain_n=7,menu=2,package_cap=18),
    }
    for name,kw in specs.items():
        (out/f'{name}.json').write_text(json.dumps(make(**kw),sort_keys=True,separators=(',',':'))+'\n')
if __name__=='__main__':main()
