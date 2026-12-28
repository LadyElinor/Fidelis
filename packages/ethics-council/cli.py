from __future__ import annotations

import argparse
from pathlib import Path
from dataclasses import asdict

from efm_council import run_council
from report import to_markdown, save_outputs


def main() -> None:
    parser = argparse.ArgumentParser(description='EFM Council Lite')
    parser.add_argument('decision', nargs='?', help='Decision text to evaluate')
    parser.add_argument('--file', '-f', help='Read decision from file')
    parser.add_argument('--output', '-o', help='Base output path (without extension)')
    parser.add_argument("--review", metavar="PACKET", help="review evidence alone or attach it to the report")
    args = parser.parse_args()
    if args.review is not None:
        import json
        from decision_review import read_review
        try:
            evidence = read_review(args.review)
        except (OSError, ValueError) as exc:
            parser.error(str(exc))
        if not (args.decision or args.file):
            print(json.dumps(evidence, indent=2, sort_keys=True))
            return

    if args.file:
        decision = Path(args.file).read_text(encoding='utf-8').strip()
    elif args.decision:
        decision = args.decision.strip()
    else:
        raise SystemExit('No decision text provided.')

    record = asdict(run_council(decision))
    if args.review is not None:
        record["decision_review"] = evidence
    print(to_markdown(record))

    if args.output:
        save_outputs(record, args.output)


if __name__ == '__main__':
    main()
