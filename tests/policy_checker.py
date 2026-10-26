from __future__ import annotations

import hashlib
import json
from collections import deque


def members(mask, n):
    return tuple(i for i in range(n) if (mask >> i) & 1)


def digest(policy):
    raw = json.dumps(policy, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()


def canonical_policy(policy):
    return sorted(
        policy,
        key=lambda e: (
            e["stage"],
            tuple(e["scenarios"]),
            e["state"]["template"],
            tuple(e["state"]["crews"]),
            tuple(e["state"]["repaired"]),
        ),
    )


class Flow:
    def __init__(self, n):
        self.n = n
        self.cap = [[0] * n for _ in range(n)]
        self.adj = [[] for _ in range(n)]

    def add(self, u, v, c):
        if self.cap[u][v] == 0 and self.cap[v][u] == 0:
            self.adj[u].append(v)
            self.adj[v].append(u)
        self.cap[u][v] += c

    def maxflow(self, s, t):
        ans = 0
        while True:
            par = [-1] * self.n
            par[s] = s
            q = deque([s])
            while q and par[t] < 0:
                u = q.popleft()
                for v in self.adj[u]:
                    if par[v] < 0 and self.cap[u][v] > 0:
                        par[v] = u
                        q.append(v)
                        if v == t:
                            break
            if par[t] < 0:
                return ans
            f = 10**18
            v = t
            while v != s:
                u = par[v]
                f = min(f, self.cap[u][v])
                v = u
            v = t
            while v != s:
                u = par[v]
                self.cap[u][v] -= f
                self.cap[v][u] += f
                v = u
            ans += f


class PolicyChecker:
    def __init__(self, inst):
        self.I = inst
        self.W = len(inst["scenarios"])
        self.T = int(inst["horizon"])
        self.ids = [s["id"] for s in inst["scenarios"]]
        self.weights = [int(s["weight"]) for s in inst["scenarios"]]
        self.damage = [set(s["damaged_lines"]) for s in inst["scenarios"]]
        self.reports = [s["reports"] for s in inst["scenarios"]]
        self.unc = list(inst["uncertain_lines"])
        self.ui = {e: i for i, e in enumerate(self.unc)}
        self.lines = {e["id"]: e for e in inst["network"]["lines"]}
        self.templates = {x["id"]: x for x in inst["templates"]}
        self.packages = [{p["id"]: p for p in stage} for stage in inst["packages"]]
        self.loads = {int(k): int(v) for k, v in inst["network"]["loads_kw"].items()}
        self.total = sum(self.loads.values())
        self.sources = inst["network"]["sources"]
        self.crews = inst["crews"]
        self.travel = inst["travel_time"]
        self.stage_hours = int(inst["stage_hours"])
        self.service_cache = {}

    def status(self, mask, repaired):
        ws = members(mask, self.W)
        damaged, healthy, unknown = set(), set(), set()
        for e in self.unc:
            bit = 1 << self.ui[e]
            if repaired & bit:
                healthy.add(e)
                continue
            vals = [e in self.damage[w] for w in ws]
            if all(vals):
                damaged.add(e)
            elif not any(vals):
                healthy.add(e)
            else:
                unknown.add(e)
        return damaged, healthy, unknown

    def served(self, w, repaired, tid):
        key = (w, repaired, tid)
        if key in self.service_cache:
            return self.service_cache[key]
        closed = set(self.templates[tid]["closed_lines"])
        for e in self.unc:
            if e in self.damage[w] and not (repaired & (1 << self.ui[e])):
                closed.discard(e)
        nbus = max(self.I["network"]["buses"])
        s, t = nbus + 1, nbus + 2
        f = Flow(nbus + 3)
        for eid in closed:
            line = self.lines[eid]
            u, v, c = int(line["u"]), int(line["v"]), int(line["capacity_kw"])
            f.add(u, v, c)
            f.add(v, u, c)
        for src in self.sources:
            f.add(s, int(src["bus"]), int(src["capacity_kw"]))
        for b, d in self.loads.items():
            f.add(b, t, d)
        ans = f.maxflow(s, t)
        self.service_cache[key] = ans
        return ans

    def initial_nodes(self):
        groups = {}
        for w in range(self.W):
            groups.setdefault(self.reports[w][0], 0)
            groups[self.reports[w][0]] |= 1 << w
        state = (
            tuple(int(c["start_bus"]) for c in self.crews),
            0,
            self.I["initial_template"],
            int(self.I["inspection_budget"]),
        )
        return [(state, m) for _, m in sorted(groups.items())]

    def entry_key(self, t, state, mask):
        crews, repaired, template, budget = state
        return (
            t,
            tuple(self.ids[w] for w in members(mask, self.W)),
            template,
            tuple(crews),
            tuple(e for e in self.unc if repaired & (1 << self.ui[e])),
            budget,
        )

    def simulate(self, got):
        menu = tuple(got["approved_templates"])
        if len(menu) != int(self.I["approved_template_count"]):
            raise ValueError("wrong approved menu size")
        if tuple(sorted(menu)) != menu or len(set(menu)) != len(menu):
            raise ValueError("approved menu must be sorted and unique")
        if any(t not in self.templates for t in menu):
            raise ValueError("unknown approved template")

        policy = got["policy"]
        if policy != canonical_policy(policy):
            raise ValueError("policy is not canonically sorted")
        index = {}
        for e in policy:
            st = e.get("state", {})
            key = (
                e.get("stage"),
                tuple(e.get("scenarios", [])),
                st.get("template"),
                tuple(st.get("crews", [])),
                tuple(st.get("repaired", [])),
                st.get("inspection_budget"),
            )
            if key in index:
                raise ValueError("duplicate policy node")
            index[key] = e

        U = [0] * self.W
        O = [0] * self.W
        frontier = self.initial_nodes()
        used = set()
        for t in range(self.T):
            next_frontier = []
            for state, mask in frontier:
                key = self.entry_key(t, state, mask)
                entry = index.get(key)
                if entry is None:
                    raise ValueError("missing reachable policy node")
                used.add(key)
                decision = entry.get("decision")
                if not isinstance(decision, dict):
                    raise ValueError("missing decision")
                pid = decision.get("package")
                package = self.packages[t].get(pid)
                if package is None:
                    raise ValueError("unknown package")
                expected_decision = {
                    "package": package["id"],
                    "template": package["template"],
                    "repairs": package["repairs"],
                    "inspect": package["inspect"],
                }
                if decision != expected_decision:
                    raise ValueError("decision does not reproduce package")
                if package["template"] not in menu:
                    raise ValueError("package template is outside approved menu")

                crews, repaired, current, budget = state
                known_damaged, _, unknown = self.status(mask, repaired)
                inspect = package["inspect"]
                if inspect is not None and (budget <= 0 or inspect not in unknown):
                    raise ValueError("illegal inspection")
                npos = list(crews)
                addmask = 0
                work = 0
                seen = set()
                for ci, eid in enumerate(package["repairs"]):
                    if eid is None:
                        continue
                    bit = 1 << self.ui[eid]
                    if eid in seen or eid not in known_damaged or (repaired & bit):
                        raise ValueError("illegal repair")
                    seen.add(eid)
                    site = int(self.lines[eid]["site_bus"])
                    travel = int(self.travel[str(crews[ci])][str(site)])
                    rh = int(self.lines[eid]["repair_hours"])
                    if travel + rh > self.stage_hours:
                        raise ValueError("repair exceeds stage duration")
                    npos[ci] = site
                    addmask |= bit
                    work += travel + rh

                cur_lines = set(self.templates[current]["closed_lines"])
                next_lines = set(self.templates[package["template"]]["closed_lines"])
                switch = len(cur_lines ^ next_lines) * int(self.I["switch_operation_cost"])
                for w in members(mask, self.W):
                    U[w] += (self.total - self.served(w, repaired, package["template"])) * self.stage_hours
                    O[w] += work + switch + (int(self.I["inspection_cost"]) if inspect is not None else 0) + int(package["fixed_cost"])

                nstate = (
                    tuple(npos),
                    repaired | addmask,
                    package["template"],
                    budget - (1 if inspect is not None else 0),
                )
                if t + 1 < self.T:
                    groups = {}
                    for w in members(mask, self.W):
                        obs = "-"
                        if inspect is not None:
                            obs = "D" if inspect in self.damage[w] else "H"
                        k = (self.reports[w][t + 1], obs)
                        groups[k] = groups.get(k, 0) | (1 << w)
                    for _, cmask in sorted(groups.items()):
                        next_frontier.append((nstate, cmask))
            frontier = next_frontier

        if len(used) != len(policy):
            raise ValueError("policy contains unreachable entries")
        obj = {
            "worst_unserved_kwh": max(U),
            "weighted_unserved_kwh": sum(w * x for w, x in zip(self.weights, U)),
            "weighted_operating_cost": sum(w * x for w, x in zip(self.weights, O)),
        }
        return U, O, obj


def verify_semantics(inst, got):
    c = PolicyChecker(inst)
    U, O, obj = c.simulate(got)
    if got["scenario_unserved_kwh"] != U:
        raise ValueError("scenario_unserved_kwh does not match policy simulation")
    if got["scenario_operating_cost"] != O:
        raise ValueError("scenario_operating_cost does not match policy simulation")
    if got["objective"] != obj:
        raise ValueError("objective does not match policy simulation")
    if got["policy_sha256"] != digest(got["policy"]):
        raise ValueError("policy digest mismatch")
    return obj
