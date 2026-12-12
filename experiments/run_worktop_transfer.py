"""Compare a prepared worktop body with and without tabletop collision."""
import argparse
import json
from pathlib import Path

from simscene.recipes.worktop_transfer import run_pair


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bindings', type=Path, required=True, help='bindings.json containing the box role')
    parser.add_argument('--output', type=Path, required=True, help='same directory to resume this pair')
    parser.add_argument('--xy', type=float, nargs=2, default=[.48, .40])
    parser.add_argument('--edge', type=float, default=.02)
    args = parser.parse_args()
    report = run_pair(json.loads(args.bindings.read_text())['box'], args.output, args.xy, args.edge)
    print(json.dumps(report, indent=2))
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
