from __future__ import annotations

"""Independent exact ground-truth oracle.

This implementation intentionally does not import the submitted reference solver.
It differs in three material ways:
  * it enumerates every raw package (no transition/action deduplication),
  * it builds the complete reachable state DAG for each approved-menu choice first
    and then performs a bottom-up set-valued dynamic program, and
  * it uses Edmonds-Karp rather than Dinic for the network-flow calculation.

The implementation is authoring-only.  Hidden expected files are generated from
this oracle and then cross-checked by solution/reference_solver.py.
"""

import hashlib
import json
from collections import deque, defaultdict
from itertools import combinations, product
from pathlib import Path
from typing import Dict, Iterable, List, Tuple


def members(mask: int, n: int) -> Tuple[int, ...]:
    return tuple(i for i in range(n) if (mask >> i) & 1)


def canonical_policy(entries):
    return sorted(
        entries,
        key=lambda e: (
            e["stage"],
            tuple(e["scenarios"]),
            e["state"]["template"],
            tuple(e["state"]["crews"]),
            tuple(e["state"]["repaired"]),
        ),
    )


def policy_text(entries) -> str:
    return json.dumps(entries, sort_keys=True, separators=(",", ":"))


def policy_digest(entries) -> str:
    return hashlib.sha256(policy_text(entries).encode()).hexdigest()


def frontier(labels):
    """Exact nondominated set, with canonical policy tie-breaking."""
    by_cost = {}
    for u, o, p in labels:
        key = (tuple(u), tuple(o))
        txt = policy_text(p)
        cur = by_cost.get(key)
        if cur is None or txt < cur[0]:
            by_cost[key] = (txt, p)
    items = [(u, o, p) for (u, o), (_, p) in by_cost.items()]
    keep = []
    for i, (u, o, p) in enumerate(items):
        dominated = False
        for j, (v, q, _) in enumerate(items):
            if i == j:
                continue
            if all(a <= b for a, b in zip(v, u)) and all(a <= b for a, b in zip(q, o)):
                if any(a < b for a, b in zip(v, u)) or any(a < b for a, b in zip(q, o)):
                    dominated = True
                    break
        if not dominated:
            keep.append((tuple(u), tuple(o), canonical_policy(p)))
    keep.sort(key=lambda z: (z[0], z[1], policy_text(z[2])))
    return tuple(keep)


class EKFlow:
    """Small independent Edmonds-Karp implementation for served-load certificates."""

    def __init__(self, n: int):
        self.n = n
        self.cap = [[0] * n for _ in range(n)]
        self.adj = [[] for _ in range(n)]

    def add(self, u: int, v: int, c: int):
        if self.cap[u][v] == 0 and self.cap[v][u] == 0:
            self.adj[u].append(v)
            self.adj[v].append(u)
        self.cap[u][v] += c

    def run(self, s: int, t: int) -> int:
        total = 0
        while True:
            parent = [-1] * self.n
            parent[s] = s
            q = deque([s])
            while q and parent[t] < 0:
                u = q.popleft()
                for v in self.adj[u]:
                    if parent[v] < 0 and self.cap[u][v] > 0:
                        parent[v] = u
                        q.append(v)
                        if v == t:
                            break
            if parent[t] < 0:
                return total
            aug = 10**18
            v = t
            while v != s:
                u = parent[v]
                aug = min(aug, self.cap[u][v])
                v = u
            v = t
            while v != s:
                u = parent[v]
                self.cap[u][v] -= aug
                self.cap[v][u] += aug
                v = u
            total += aug


class Oracle:
    def __init__(self, inst):
        self.I = inst
        self.W = len(inst["scenarios"])
        self.T = int(inst["horizon"])
        self.scids = [s["id"] for s in inst["scenarios"]]
        self.weights = [int(s["weight"]) for s in inst["scenarios"]]
        self.damage = [set(s["damaged_lines"]) for s in inst["scenarios"]]
        self.reports = [s["reports"] for s in inst["scenarios"]]
        self.unc = list(inst["uncertain_lines"])
        self.ui = {e: i for i, e in enumerate(self.unc)}
        self.lines = {e["id"]: e for e in inst["network"]["lines"]}
        self.templates = {x["id"]: x for x in inst["templates"]}
        self.tids = sorted(self.templates)
        self.packages = inst["packages"]
        self.loads = {int(k): int(v) for k, v in inst["network"]["loads_kw"].items()}
        self.total_load = sum(self.loads.values())
        self.sources = inst["network"]["sources"]
        self.crews = inst["crews"]
        self.travel = inst["travel_time"]
        self.stage_hours = int(inst["stage_hours"])
        self.service_cache = {}
        self.stats = {"menus": 0, "dag_nodes": 0, "raw_actions": 0, "max_frontier": 0, "flow_evals": 0}

    def initial_nodes(self):
        groups = {}
        for w, s in enumerate(self.I["scenarios"]):
            groups.setdefault(s["reports"][0], 0)
            groups[s["reports"][0]] |= 1 << w
        state = (
            tuple(int(c["start_bus"]) for c in self.crews),
            0,
            self.I["initial_template"],
            int(self.I["inspection_budget"]),
        )
        return tuple((state, m) for _, m in sorted(groups.items()))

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
        self.stats["flow_evals"] += 1
        closed = set(self.templates[tid]["closed_lines"])
        for e in self.unc:
            if e in self.damage[w] and not (repaired & (1 << self.ui[e])):
                closed.discard(e)
        nbus = max(self.I["network"]["buses"])
        S, T = nbus + 1, nbus + 2
        F = EKFlow(nbus + 3)
        for eid in closed:
            line = self.lines[eid]
            u, v, c = int(line["u"]), int(line["v"]), int(line["capacity_kw"])
            F.add(u, v, c)
            F.add(v, u, c)
        for src in self.sources:
            F.add(S, int(src["bus"]), int(src["capacity_kw"]))
        for b, d in self.loads.items():
            F.add(b, T, d)
        ans = F.run(S, T)
        self.service_cache[key] = ans
        return ans

    def switch_cost(self, a, b):
        A = set(self.templates[a]["closed_lines"])
        B = set(self.templates[b]["closed_lines"])
        return len(A ^ B) * int(self.I["switch_operation_cost"])

    def raw_actions(self, t, state, mask, menu):
        crews, repaired, cur, budget = state
        known_damaged, _, unknown = self.status(mask, repaired)
        actions = []
        for p in self.packages[t]:
            if p["template"] not in menu:
                continue
            inspect = p["inspect"]
            if inspect is not None and (budget <= 0 or inspect not in unknown):
                continue
            npos = list(crews)
            addmask = 0
            work = 0
            seen = set()
            legal = True
            for ci, eid in enumerate(p["repairs"]):
                if eid is None:
                    continue
                bit = 1 << self.ui[eid]
                if eid in seen or eid not in known_damaged or repaired & bit:
                    legal = False
                    break
                seen.add(eid)
                site = int(self.lines[eid]["site_bus"])
                travel = int(self.travel[str(crews[ci])][str(site)])
                repair = int(self.lines[eid]["repair_hours"])
                if travel + repair > self.stage_hours:
                    legal = False
                    break
                npos[ci] = site
                addmask |= bit
                work += travel + repair
            if not legal:
                continue
            immediate_u = [0] * self.W
            immediate_o = [0] * self.W
            sw = self.switch_cost(cur, p["template"])
            for w in members(mask, self.W):
                immediate_u[w] = (self.total_load - self.served(w, repaired, p["template"])) * self.stage_hours
                immediate_o[w] = work + sw + (int(self.I["inspection_cost"]) if inspect is not None else 0) + int(p["fixed_cost"])
            next_state = (
                tuple(npos),
                repaired | addmask,
                p["template"],
                budget - (1 if inspect is not None else 0),
            )
            entry = {
                "stage": t,
                "scenarios": [self.scids[w] for w in members(mask, self.W)],
                "state": {
                    "crews": list(crews),
                    "repaired": [e for e in self.unc if repaired & (1 << self.ui[e])],
                    "template": cur,
                    "inspection_budget": budget,
                },
                "decision": {
                    "package": p["id"],
                    "template": p["template"],
                    "repairs": p["repairs"],
                    "inspect": p["inspect"],
                },
            }
            children = []
            if t + 1 < self.T:
                groups = {}
                for w in members(mask, self.W):
                    report = self.reports[w][t + 1]
                    obs = "-"
                    if inspect is not None:
                        obs = "D" if inspect in self.damage[w] else "H"
                    groups[(report, obs)] = groups.get((report, obs), 0) | (1 << w)
                for _, cmask in sorted(groups.items(), key=lambda kv: (kv[0], members(kv[1], self.W))):
                    children.append((next_state, cmask))
            actions.append((p["id"], tuple(immediate_u), tuple(immediate_o), entry, tuple(children)))
        self.stats["raw_actions"] += len(actions)
        actions.sort(key=lambda a: a[0])
        return tuple(actions)

    def build_dag(self, menu):
        roots = [(0, state, mask) for state, mask in self.initial_nodes()]
        q = deque(roots)
        seen = set(roots)
        arcs = {}
        while q:
            key = q.popleft()
            t, state, mask = key
            acts = self.raw_actions(t, state, mask, menu)
            arcs[key] = acts
            if t + 1 < self.T:
                for _, _, _, _, children in acts:
                    for child_state, child_mask in children:
                        ck = (t + 1, child_state, child_mask)
                        if ck not in seen:
                            seen.add(ck)
                            q.append(ck)
        self.stats["dag_nodes"] += len(seen)
        return roots, arcs, seen

    def menu_labels(self, menu):
        roots, arcs, nodes = self.build_dag(menu)
        labels = {}
        by_stage = defaultdict(list)
        for node in nodes:
            by_stage[node[0]].append(node)
        for t in range(self.T - 1, -1, -1):
            for node in sorted(by_stage[t], key=repr):
                _, _, mask = node
                cands = []
                for _, iu, io, entry, children in arcs.get(node, ()):  # every raw package survives to this point
                    if t == self.T - 1:
                        cands.append((iu, io, [entry]))
                        continue
                    if any((t + 1, cs, cm) not in labels or not labels[(t + 1, cs, cm)] for cs, cm in children):
                        continue
                    accum = [(tuple([0] * self.W), tuple([0] * self.W), [])]
                    for cs, cm in children:
                        childset = labels[(t + 1, cs, cm)]
                        nxt = []
                        for au, ao, ap in accum:
                            for cu, co, cp in childset:
                                nu = list(au)
                                no = list(ao)
                                for w in members(cm, self.W):
                                    nu[w] += cu[w]
                                    no[w] += co[w]
                                nxt.append((tuple(nu), tuple(no), canonical_policy(ap + list(cp))))
                        accum = frontier(nxt)
                    for cu, co, cp in accum:
                        nu, no = list(iu), list(io)
                        for w in members(mask, self.W):
                            nu[w] += cu[w]
                            no[w] += co[w]
                        cands.append((tuple(nu), tuple(no), canonical_policy([entry] + list(cp))))
                labels[node] = frontier(cands)
                self.stats["max_frontier"] = max(self.stats["max_frontier"], len(labels[node]))
        # Combine the independent stage-0 report nodes for this fixed menu.
        acc = [(tuple([0] * self.W), tuple([0] * self.W), [])]
        for root in sorted(roots, key=repr):
            nxt = []
            for au, ao, ap in acc:
                for cu, co, cp in labels[root]:
                    nu, no = list(au), list(ao)
                    for w in members(root[2], self.W):
                        nu[w] += cu[w]
                        no[w] += co[w]
                    nxt.append((tuple(nu), tuple(no), canonical_policy(ap + list(cp))))
            acc = frontier(nxt)
        return acc

    def solve(self):
        results = []
        k = int(self.I["approved_template_count"])
        for menu in combinations(self.tids, k):
            self.stats["menus"] += 1
            for u, o, p in self.menu_labels(tuple(menu)):
                results.append((u, o, p, tuple(menu)))
        if not results:
            raise RuntimeError("no feasible policy")

        def key(z):
            u, o, p, menu = z
            return (
                max(u),
                sum(w * x for w, x in zip(self.weights, u)),
                sum(w * x for w, x in zip(self.weights, o)),
                menu,
                policy_text(p),
            )

        u, o, p, menu = min(results, key=key)
        answer = {
            "format_version": 2,
            "approved_templates": list(menu),
            "objective": {
                "worst_unserved_kwh": max(u),
                "weighted_unserved_kwh": sum(w * x for w, x in zip(self.weights, u)),
                "weighted_operating_cost": sum(w * x for w, x in zip(self.weights, o)),
            },
            "scenario_unserved_kwh": list(u),
            "scenario_operating_cost": list(o),
            "policy": p,
            "policy_sha256": policy_digest(p),
        }
        return answer, self.stats


def solve(inst):
    return Oracle(inst).solve()


def main():
    import sys

    if len(sys.argv) != 3:
        raise SystemExit("usage: independent_oracle.py INPUT_JSON OUTPUT_JSON")
    inst = json.loads(Path(sys.argv[1]).read_text())
    ans, stats = solve(inst)
    Path(sys.argv[2]).write_text(json.dumps(ans, sort_keys=True, separators=(",", ":")) + "\n")
    print(json.dumps(stats, sort_keys=True))


if __name__ == "__main__":
    main()
