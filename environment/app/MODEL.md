# Model contract: adaptive distribution-restoration policy

This task is an exact offline policy-synthesis problem for post-disaster electric distribution restoration.  The network is the standard 33-bus radial feeder topology used in distribution-restoration studies.  Each instance supplies a finite set of latent damage scenarios, two repair crews, a small library of radial switching configurations, pre-engineered operating packages, coarse field reports, and one UAV inspection budget.

The model is deliberately a **planning surrogate**, not an AC optimal-power-flow model.  At each stage, service is evaluated by a capacitated active-power network-flow relaxation on the currently available lines.  This is sufficient for the benchmark's restoration-policy layer and makes the complete contingent policy exactly verifiable.

The input has `format_version = 2`.  All bus numbers, capacities, travel times, repair times, loads, costs, scenario weights, and objective values are integers.  Array order and identifier strings are significant.

## 1. Timeline and latent scenarios

There are stages `t = 0, ..., horizon-1`.  Exactly one entry of `scenarios` is the realized damage scenario, but the controller may condition only on observations obtained so far.

A scenario contains:

- `id`;
- a positive integer `weight`;
- `damaged_lines`, the uncertain feeder branches damaged by the event;
- `reports[t]`, the external condition-report code observed at the beginning of stage `t`.

The physical damage set is static over the horizon except that a damaged line becomes available after the policy repairs it.

The controller has **perfect recall**.  Two scenarios are in the same information node exactly when they have produced the same report history and the same results of every inspection selected by the policy up to that stage.  Information nodes split when new reports or selected inspection results differ; they never merge again.

The public JSON gives the full scenario set because this is an offline robust/stochastic policy-design problem, not an online simulator.  The planner must synthesize one nonanticipative policy over that scenario set.

## 2. Root-level approved switching menu

`templates` is a library of radial feeder configurations.  Every template lists the line ids that are commanded closed when that template is selected.  The library is generated from the 33-bus base tree and standard tie-switch exchanges.

Before any stage-0 report is observed, the utility must approve exactly

`approved_template_count`

template ids.  Output them in lexicographic order in `approved_templates`.

Every policy decision at every information node must use a template from this approved set.  The approved menu is therefore a here-and-now finite-adaptability decision: it is shared by mutually exclusive future information branches and cannot be changed after observations arrive.

`initial_template` is the network configuration in effect before the first decision.  It does not have to belong to the approved menu; the first action may switch from it to an approved template.

## 3. Network, damage, and served load

`network.lines` gives undirected feeder branches.  Each line has

- `id`, endpoints `u` and `v`;
- integer `capacity_kw`;
- `site_bus`, the crew work location used by the routing surrogate;
- integer `repair_hours`;
- `normally_closed`.

`network.sources` gives source buses and their injection capacities in kW.  `network.loads_kw` maps load buses to integer kW demand.

For a scenario, a line listed in `damaged_lines` is unavailable until repaired.  All other lines are available.  For a chosen template, start with its `closed_lines` and remove every damaged line that has not yet been repaired.

To compute served load for that scenario and stage, build an undirected capacitated flow network from those available closed lines:

- model each undirected line `(u,v)` of capacity `c` with a directed capacity `c` in each direction;
- add a super-source with an arc to each source bus of the supplied source capacity;
- add an arc from each load bus to a super-sink of capacity equal to that bus's demand.

`served_kw` is the maximum super-source/super-sink flow.  Let

`total_load_kw = sum(network.loads_kw.values())`.

The stage's unserved-energy contribution is

`(total_load_kw - served_kw) * stage_hours`.

All supplied templates are radial on the healthy feeder.  Damage can only delete lines, so the actually energized network is a forest.  Switching from one template to another follows the usual open-before-close interpretation.  Its operating cost is

`switch_operation_cost * |closed(current_template) symmetric_difference closed(target_template)|`.

## 4. Repair crews

`crews` contains exactly two crews in the supplied benchmark instances.  A crew state is its current bus.

`travel_time[str(a)][str(b)]` is the integer travel time in hours from bus `a` to bus `b`.  A repair of uncertain line `e` by crew `c` during one stage is feasible only if

1. `e` is damaged in **every scenario in the current information node**;
2. `e` has not already been repaired;
3. no other crew in the same package repairs `e`;
4. `travel_time[current_bus][site_bus(e)] + repair_hours(e) <= stage_hours`.

A line whose status is still scenario-dependent in the current information node is not yet a safe repair assignment.  It may first be inspected or distinguished by later external reports.

A feasible repair completes at the **end** of the stage.  Therefore it does not affect that stage's network service, but the line is available from the next stage onward.  The crew's next-stage bus is the line's `site_bus`.  An idle crew remains at its current bus.

The operating-cost contribution of a repair is

`travel_time + repair_hours`.

## 5. UAV inspection and endogenous information

A package may contain `inspect = <uncertain_line_id>` or `null`.  Inspection uses a separate UAV resource and does not occupy a repair crew.

An inspection target is feasible only when

- the remaining inspection budget is positive; and
- among the scenarios in the current information node, the target line is damaged in at least one scenario and healthy in at least one scenario.

Launching an inspection consumes one unit of the budget and contributes `inspection_cost` to operating cost in every scenario in that node.

The result is observed at the **beginning of the next stage** and is exact:

- `D` if the target belongs to the realized scenario's original `damaged_lines` set;
- `H` otherwise.

Thus the selected inspection target changes the next information partition.  This action-dependent information structure is part of the optimization; do not replace it with a fixed scenario tree built independently of the policy.

## 6. Pre-engineered operating packages

`packages[t]` is the set of operating packages approved for consideration at stage `t`.  Each package contains

- `id`;
- `template`, the target switching configuration;
- `repairs`, one entry per crew, each either an uncertain line id or `null`;
- `inspect`, an uncertain line id or `null`;
- integer `fixed_cost`.

A package is feasible at an information node only when

- its `template` belongs to the root-level `approved_templates` menu;
- every listed repair satisfies Section 4;
- its inspection satisfies Section 5, if present.

The package's stage operating cost in each compatible scenario is

`sum(repair travel + repair hours) + switching cost + inspection cost + fixed_cost`.

The package library is intentionally not a Cartesian product of all possible crew, inspection, and switching choices.  It represents pre-engineered work/switching packages supplied by an upstream restoration-planning workflow.  Do not synthesize package ids that are absent from the JSON.

## 7. Transition and information partition

At an information node at stage `t`:

1. select one feasible package;
2. compute that stage's served load and unserved-energy contribution using the **pre-repair** repaired set and the package's target template;
3. add the package's operating cost;
4. complete the selected repairs at the end of the stage and update crew locations;
5. decrement the inspection budget if an inspection was launched;
6. carry the target template forward as the current template;
7. if `t+1 < horizon`, split the node's scenario set by the pair
   `(scenarios[w].reports[t+1], inspection_result)`,
   where `inspection_result` is `D` or `H` for a launched inspection and `-` otherwise.

Because each child inherits its parent's information, nodes from distinct parents never merge.

## 8. Whole-policy objective

For scenario `w`, let

- `U[w]` be cumulative unserved energy in kWh over all stages;
- `O[w]` be cumulative operating cost.

Policies are compared lexicographically by

1. `max_w U[w]`;
2. `sum_w scenarios[w].weight * U[w]`;
3. `sum_w scenarios[w].weight * O[w]`;
4. lexicographic `approved_templates`;
5. the canonical serialization of the complete reachable policy.

The first criterion is robust worst-case restoration performance.  The second prefers lower weighted outage energy after the worst case is fixed.  The third breaks remaining numerical ties by operating burden.  The last two rules make the optimum deterministic.

This objective is defined on the **complete contingent policy**.

## 9. Canonical policy output

The output policy contains exactly one entry for every information node reachable under the submitted policy and no unreachable entries.

Each entry is

```json
{
  "stage": 2,
  "scenarios": ["w00", "w04"],
  "state": {
    "crews": [7, 24],
    "repaired": ["L03_04", "L14_15"],
    "template": "K4",
    "inspection_budget": 0
  },
  "decision": {
    "package": "A2_K1_pair_L03_04_L06_07",
    "template": "K1",
    "repairs": ["L03_04", "L06_07"],
    "inspect": null
  }
}
```

Rules:

- list `scenarios` in original input order;
- list `repaired` in the order of `uncertain_lines`;
- list crews in the order of `crews`;
- `decision` fields must exactly reproduce the selected package;
- sort all policy entries by `(stage, scenarios, state.template, state.crews, state.repaired)`.

The canonical policy JSON used for the digest is serialized with sorted object keys and separators `(',', ':')`, with no extra whitespace.  `policy_sha256` is the lowercase SHA-256 digest of that serialization.

## 10. Required output

Write one JSON object:

```json
{
  "format_version": 2,
  "approved_templates": ["K1", "K4"],
  "objective": {
    "worst_unserved_kwh": 41680,
    "weighted_unserved_kwh": 617280,
    "weighted_operating_cost": 191
  },
  "scenario_unserved_kwh": [ ... ],
  "scenario_operating_cost": [ ... ],
  "policy": [ ... ],
  "policy_sha256": "..."
}
```

Every objective and scenario-cost field is an integer.  The result must be the globally optimal legal policy under all rules above.
