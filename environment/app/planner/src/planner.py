#!/usr/bin/env python3
import json, sys

def main():
    if len(sys.argv) != 3:
        raise SystemExit("usage: planner INPUT_JSON OUTPUT_JSON")
    with open(sys.argv[1]) as f:
        data=json.load(f)
    with open(sys.argv[2],"w") as f:
        json.dump({"format_version":data.get("format_version"),"error":"restoration policy synthesis not implemented"},f)
        f.write("\n")

if __name__ == "__main__":
    main()
