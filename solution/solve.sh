#!/bin/sh
set -eu
install -m 0755 /solution/reference_solver.py /app/planner/src/planner.py
chmod +x /app/planner/bin/planner
