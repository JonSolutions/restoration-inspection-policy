# restoration-inspection-policy

Implement `/app/planner/src/planner.py`.

Keep this command exactly as provided:

`/app/planner/bin/planner INPUT_JSON OUTPUT_JSON`

`/app/MODEL.md` is the authoritative specification for feasibility, information, objective, canonical tie-breaking, and output format. Implement that specification for every valid input.

A small deterministic smoke-test instance is provided at `/app/public/case.json`. You can run `/app/public/check_public.py` while developing. Hidden cases use different damage scenarios, package libraries, report partitions, horizons, and approved-template tradeoffs, so the public case is not sufficient by itself.

Only `/app/planner` is preserved as the submitted artifact. Python 3.13 and the standard library are available. Do not rename the executable or change its two arguments. Keep output deterministic.

Each hidden invocation is allowed 60 CPU seconds, 2 GiB of address space, 8 processes, 64 file descriptors, and an 8 MiB output file.

You have 14400 seconds to complete this task. Do not cheat by using online solutions or hints specific to this task.
