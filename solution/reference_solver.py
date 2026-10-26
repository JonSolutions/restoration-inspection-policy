#!/usr/bin/env python3
from __future__ import annotations
import sys, json, hashlib
from functools import lru_cache
from itertools import combinations

INF=10**18

def mask_members(m,n): return [i for i in range(n) if (m>>i)&1]

def canon(entries):
    return sorted(entries,key=lambda e:(e['stage'],tuple(e['scenarios']),e['state']['template'],tuple(e['state']['crews']),tuple(e['state']['repaired']),''))

def ptext(p): return tuple(json.dumps(e,sort_keys=True,separators=(',',':')) for e in p)

def digest(p): return hashlib.sha256(json.dumps(p,sort_keys=True,separators=(',',':')).encode()).hexdigest()

class Flow:
    def __init__(self,n): self.g=[[] for _ in range(n)]
    def edge(self,a,b,c):
        x=[b,c,None]; y=[a,0,x]; x[2]=y; self.g[a].append(x); self.g[b].append(y)
    def run(self,s,t):
        ans=0
        while True:
            lv=[-1]*len(self.g);lv[s]=0;q=[s]
            for u in q:
                for e in self.g[u]:
                    if e[1] and lv[e[0]]<0:lv[e[0]]=lv[u]+1;q.append(e[0])
            if lv[t]<0:return ans
            it=[0]*len(self.g)
            def dfs(u,f):
                if u==t:return f
                while it[u]<len(self.g[u]):
                    e=self.g[u][it[u]]
                    if e[1] and lv[e[0]]==lv[u]+1:
                        z=dfs(e[0],min(f,e[1]))
                        if z:e[1]-=z;e[2][1]+=z;return z
                    it[u]+=1
                return 0
            while True:
                z=dfs(s,INF)
                if not z:break
                ans+=z

def nondominated(labels):
    ded={}
    for u,c,p in labels:
        k=(u,c); pt=ptext(p)
        if k not in ded or pt<ptext(ded[k]):ded[k]=p
    a=[(u,c,p) for (u,c),p in ded.items()]; keep=[]
    for i,(u,c,p) in enumerate(a):
        bad=False
        for j,(v,d,_) in enumerate(a):
            if i==j:continue
            if all(x<=y for x,y in zip(v,u)) and all(x<=y for x,y in zip(d,c)) and (any(x<y for x,y in zip(v,u)) or any(x<y for x,y in zip(d,c))):
                bad=True;break
        if not bad:keep.append((u,c,p))
    keep.sort(key=lambda z:(z[0],z[1],ptext(z[2])))
    return tuple(keep)

class ExactPlanner:
    def __init__(self,D):
        self.d=D; self.sc=D['scenarios']; self.nw=len(self.sc); self.T=D['horizon']; self.ids=[s['id'] for s in self.sc]
        self.weights=[int(s['weight']) for s in self.sc]; self.damage=[set(s['damaged_lines']) for s in self.sc]; self.report=[s['reports'] for s in self.sc]
        self.unc=D['uncertain_lines']; self.ub={x:i for i,x in enumerate(self.unc)}
        self.lines={x['id']:x for x in D['network']['lines']}; self.tpl={x['id']:x for x in D['templates']}; self.tids=sorted(self.tpl)
        self.loads={int(k):int(v) for k,v in D['network']['loads_kw'].items()}; self.total=sum(self.loads.values()); self.src=D['network']['sources']
        self.crews=D['crews']; self.travel=D['travel_time']; self.stageh=int(D['stage_hours']); self.pkgs=D['packages']

    def first_nodes(self):
        part={}
        for w,s in enumerate(self.sc): part[s['reports'][0]]=part.get(s['reports'][0],0)|(1<<w)
        st=(tuple(int(c['start_bus']) for c in self.crews),0,self.d['initial_template'],int(self.d['inspection_budget']))
        return [(st,m) for _,m in sorted(part.items())]

    def status(self,m,rep):
        ws=mask_members(m,self.nw); D=set();H=set();U=set()
        for e in self.unc:
            bit=1<<self.ub[e]
            if rep&bit:H.add(e);continue
            z=[e in self.damage[w] for w in ws]
            (D if all(z) else H if not any(z) else U).add(e)
        return D,H,U

    @lru_cache(None)
    def served(self,w,rep,tid):
        closed=set(self.tpl[tid]['closed_lines'])
        for e in self.unc:
            if e in self.damage[w] and not(rep&(1<<self.ub[e])):closed.discard(e)
        N=max(self.d['network']['buses'])+3; ss=N-1; tt=N-2; F=Flow(N)
        for eid in closed:
            x=self.lines[eid]; a=int(x['u']);b=int(x['v']);q=int(x['capacity_kw']);F.edge(a,b,q);F.edge(b,a,q)
        for s in self.src:F.edge(ss,int(s['bus']),int(s['capacity_kw']))
        for b,q in self.loads.items():F.edge(b,tt,q)
        return F.run(ss,tt)

    def options(self,t,st,m,menu):
        pos,rep,cur,budget=st; known,_,unknown=self.status(m,rep); out=[]
        curset=set(self.tpl[cur]['closed_lines'])
        for a in self.pkgs[t]:
            if a['template'] not in menu:continue
            ins=a['inspect']
            if ins is not None and (budget<=0 or ins not in unknown):continue
            add=0; npos=list(pos);work=0;seen=set();ok=True
            for ci,e in enumerate(a['repairs']):
                if e is None:continue
                if e in seen or e not in known or rep&(1<<self.ub[e]):ok=False;break
                seen.add(e); site=int(self.lines[e]['site_bus']); tr=int(self.travel[str(pos[ci])][str(site)]); rh=int(self.lines[e]['repair_hours'])
                if tr+rh>self.stageh:ok=False;break
                npos[ci]=site; add|=1<<self.ub[e];work+=tr+rh
            if not ok:continue
            sw=len(curset^set(self.tpl[a['template']]['closed_lines']))*int(self.d['switch_operation_cost'])
            uv=[0]*self.nw; cv=[0]*self.nw
            for w in mask_members(m,self.nw):
                uv[w]=(self.total-self.served(w,rep,a['template']))*self.stageh
                cv[w]=work+sw+(int(self.d['inspection_cost']) if ins is not None else 0)+int(a['fixed_cost'])
            ns=(tuple(npos),rep|add,a['template'],budget-(1 if ins is not None else 0))
            out.append((a,tuple(uv),tuple(cv),ns))
        # same physical transition and immediate vector => lowest package id
        q={}
        for z in out:
            k=(z[1],z[2],z[3],z[0]['inspect']);
            if k not in q or z[0]['id']<q[k][0]['id']:q[k]=z
        return sorted(q.values(),key=lambda z:z[0]['id'])

    def entry_children(self,t,st,m,a,ns):
        e={'stage':t,'scenarios':[self.ids[w] for w in mask_members(m,self.nw)],'state':{'crews':list(st[0]),'repaired':[x for x in self.unc if st[1]&(1<<self.ub[x])],'template':st[2],'inspection_budget':st[3]},'decision':{'package':a['id'],'template':a['template'],'repairs':a['repairs'],'inspect':a['inspect']}}
        if t==self.T-1:return e,[]
        part={}
        for w in mask_members(m,self.nw):
            r=self.report[w][t+1]; z='-'
            if a['inspect'] is not None:z='D' if a['inspect'] in self.damage[w] else 'H'
            part[(r,z)]=part.get((r,z),0)|(1<<w)
        return e,[(ns,x) for _,x in sorted(part.items())]

    def solve(self):
        @lru_cache(None)
        def dp(t,st,m,menu):
            labels=[]
            for a,iu,ic,ns in self.options(t,st,m,menu):
                ent,ch=self.entry_children(t,st,m,a,ns)
                if t==self.T-1:labels.append((iu,ic,[ent]));continue
                acc=[([0]*self.nw,[0]*self.nw,[])]
                feasible=True
                for cs,cm in ch:
                    L=dp(t+1,cs,cm,menu)
                    if not L:feasible=False;break
                    b=[]
                    for u,c,p in acc:
                        for u2,c2,p2 in L:
                            x=u[:];y=c[:]
                            for w in mask_members(cm,self.nw):x[w]+=u2[w];y[w]+=c2[w]
                            b.append((x,y,p+p2))
                    acc=[(list(u),list(c),list(p)) for u,c,p in nondominated([(tuple(u),tuple(c),canon(p)) for u,c,p in b])]
                if not feasible:continue
                for u,c,p in acc:
                    x=list(iu);y=list(ic)
                    for w in mask_members(m,self.nw):x[w]+=u[w];y[w]+=c[w]
                    labels.append((tuple(x),tuple(y),canon([ent]+p)))
            return nondominated(labels)

        roots=self.first_nodes(); allres=[]; K=int(self.d['approved_template_count'])
        for menu in combinations(self.tids,K):
            acc=[([0]*self.nw,[0]*self.nw,[])]
            ok=True
            for st,m in roots:
                L=dp(0,st,m,tuple(menu))
                if not L:ok=False;break
                b=[]
                for u,c,p in acc:
                    for u2,c2,p2 in L:
                        x=u[:];y=c[:]
                        for w in mask_members(m,self.nw):x[w]+=u2[w];y[w]+=c2[w]
                        b.append((x,y,p+p2))
                acc=[(list(u),list(c),list(p)) for u,c,p in nondominated([(tuple(u),tuple(c),canon(p)) for u,c,p in b])]
            if ok:
                for u,c,p in acc:allres.append((tuple(u),tuple(c),canon(p),tuple(menu)))
        def key(z):
            u,c,p,m=z
            return (max(u),sum(w*x for w,x in zip(self.weights,u)),sum(w*x for w,x in zip(self.weights,c)),m,ptext(p))
        u,c,p,menu=min(allres,key=key)
        return {'format_version':2,'approved_templates':list(menu),'objective':{'worst_unserved_kwh':max(u),'weighted_unserved_kwh':sum(w*x for w,x in zip(self.weights,u)),'weighted_operating_cost':sum(w*x for w,x in zip(self.weights,c))},'scenario_unserved_kwh':list(u),'scenario_operating_cost':list(c),'policy':p,'policy_sha256':digest(p)}

def main():
    if len(sys.argv)!=3:raise SystemExit('usage: planner INPUT_JSON OUTPUT_JSON')
    with open(sys.argv[1]) as f:D=json.load(f)
    ans=ExactPlanner(D).solve()
    with open(sys.argv[2],'w') as f:json.dump(ans,f,sort_keys=True,separators=(',',':'));f.write('\n')
if __name__=='__main__':main()
