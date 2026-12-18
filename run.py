"""CLI: python run.py data/claims/CLM-001.json [--mode rules|llm] [--trace]"""

import argparse
import json
import sys

from claim_agent import process_claim


def main():
    ap = argparse.ArgumentParser(description="Process an insurance claim")
    ap.add_argument("claim_file")
    ap.add_argument("--mode", choices=["rules", "llm"], default="rules")
    ap.add_argument("--trace", action="store_true", help="show every tool call")
    args = ap.parse_args()

    with open(args.claim_file) as f:
        claim = json.load(f)
    result = process_claim(claim, mode=args.mode)

    if args.trace:
        for i, t in enumerate(result["trace"], 1):
            print(f"[{i}] {t['tool']} -> {json.dumps(t['output'])}")
        print()
    d = result["decision"]
    print(f"{d['claim_id']}: {d['decision']} | payout: {d['payout']}")
    print(f"Reason: {d['reason']}")
    sys.exit(0)


if __name__ == "__main__":
    main()
