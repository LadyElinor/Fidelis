"""Record a reviewed component commit. Run before moving the branch to the receipts."""
import csv
import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path

from provenance_utils import MANIFEST_COLUMNS, canonical_json_bytes, manifest_rows, sha256_hex_bytes


def git(*args):
    return subprocess.check_output(["git", *args], text=True).strip()


def record(revision, only=None):
    if git("rev-parse", revision + "^{tree}") != git("rev-parse", "HEAD^{tree}"):
        raise ValueError("reviewed revision must match the checked out component tree")
    manifest = Path("provenance/imported-sources.tsv")
    pins = json.loads(Path("profiles/governance.lock.json").read_text())
    rows = manifest_rows(manifest)
    if only is not None and (only not in pins or only not in {r["name"] for r in rows}):
        raise ValueError("unknown component: " + only)
    created = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    changes = {}
    for row in rows:
        name, prefix = row["name"], row["prefix"]
        if name not in pins:
            if git("rev-parse", revision + ":" + prefix) != row["tree"]:
                raise ValueError("unregistered component change: " + name)
            continue
        pin = pins[name]
        if git("rev-parse", pin["commit"] + "^{tree}") != pin["tree"]:
            raise ValueError("upstream tree mismatch: " + name)
        live = git("rev-parse", revision + ":" + prefix)
        local = git("diff-tree", "-r", "--no-renames", "--raw", "--no-abbrev",
                    pin["tree"], live).splitlines()
        path = Path("provenance/import-receipts") / (prefix.replace("/", "--") + ".json")
        prior = json.loads(path.read_text())
        previous = prior.pop("receipt_digest")
        if sha256_hex_bytes(canonical_json_bytes(prior)) != previous:
            raise ValueError("invalid predecessor: " + name)
        if only is not None and name != only:
            if (row["commit"] != pin["commit"] or row["tree"] != pin["tree"]
                    or prior["reconciled_tree"] != live or prior["local_delta"] != local
                    or prior["manifest_row_digest"] != sha256_hex_bytes(canonical_json_bytes(row))):
                raise ValueError("unreviewed component drift: " + name)
            continue
        row.update(commit=pin["commit"], tree=pin["tree"], imported_at_utc=created)
        payload = dict(schema_version="1.1", receipt_type="component-import", mode="reconcile",
                       name=name, component=prefix.split("/")[1], prefix=prefix,
                       upstream_url=row["url"], upstream_branch=row["branch"],
                       upstream_commit=row["commit"], imported_tree=row["tree"],
                       manifest_row_digest=sha256_hex_bytes(canonical_json_bytes(row)),
                       fidelis_commit=revision, imported_at_utc=created, previous_receipt_digest=previous,
                       reconciled_tree=live, local_delta=local)
        payload["receipt_digest"] = sha256_hex_bytes(canonical_json_bytes(payload))
        changes[path] = json.dumps(payload, indent=2) + "\n"
    for path, data in changes.items():
        path.write_text(data, encoding="utf-8")
    with manifest.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, MANIFEST_COLUMNS, delimiter="\t", lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("revision")
    parser.add_argument("--only", help="preserve unchanged receipts outside this component")
    args = parser.parse_args()
    record(args.revision, args.only)
