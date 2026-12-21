"""CLI: python -m swangen spec.yaml [-o out.swn] [--check reference.swn]"""
import argparse
import sys

import yaml

from . import generate, SpecError
from .compare import compare


def main(argv=None):
    ap = argparse.ArgumentParser(prog="swangen")
    ap.add_argument("spec")
    ap.add_argument("-o", "--output")
    ap.add_argument("--check", help="reference .swn to compare against")
    a = ap.parse_args(argv)
    with open(a.spec, encoding="utf-8-sig") as f:
        spec = yaml.safe_load(f)
    try:
        text, warnings = generate(spec)
    except SpecError as e:
        print(f"spec error: {e}", file=sys.stderr)
        return 2
    for w in warnings:
        print(f"warning: {w}", file=sys.stderr)
    if a.output:
        with open(a.output, "w", encoding="utf-8") as f:
            f.write(text)
    elif not a.check:
        sys.stdout.write(text)
    if a.check:
        with open(a.check, encoding="utf-8-sig") as f:
            ref = f.read()
        res = compare(text, ref)
        print(f"{a.spec}: exact={res['exact']} same-except-spacing={res['spacing']} same-commands={res['semantic']}")
        if res["diff"]:
            print(res["diff"])
        return 0 if res["spacing"] and res["semantic"] else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
