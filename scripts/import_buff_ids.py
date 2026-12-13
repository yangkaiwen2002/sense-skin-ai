"""Build the BUFF candidate table from pinned public IDs. Never import prices."""
from collections import Counter
import hashlib
import json
from pathlib import Path
import sys

DATA = Path(__file__).resolve().parents[1] / "backend/data"
SOURCE = "https://raw.githubusercontent.com/TimofeyIvanenko/cs2-marketplace-mapping/3cb00209d07a12101a928f000bb84ef3f2e6c54c/cs2_full_mapping.json"
DIGEST = "aea4c428d19cc826941a916f348cb36422df2e8ffcb415785c26f1b22a38a36d"
# Previously checked individually against BUFF, retained across source upgrades.
MANUAL = {
    "AK-47 | Redline (Field-Tested)": 33960,
    "StatTrak™ AK-47 | Point Disarray (Field-Tested)": 38211,
}


def build(raw, names):
    candidates = {k: v["buff163_goods_id"] for k, v in raw.items()
                  if k == v.get("market_hash_name") and type(v.get("buff163_goods_id")) is int
                  and v["buff163_goods_id"] > 0}
    frequency = Counter(candidates.values())
    return {k: v for k, v in candidates.items()
            if k in names and frequency[v] == 1 and v not in MANUAL.values()} | MANUAL


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(f"Usage: python scripts/import_buff_ids.py FILE\nDownload FILE from {SOURCE}")
    payload = Path(sys.argv[1]).read_bytes()
    if hashlib.sha256(payload).hexdigest() != DIGEST:
        raise SystemExit("Unexpected source digest. Check the pinned revision.")
    names = [json.loads(line)["market_hash_name"]
             for line in (DATA / "market-catalog.jsonl").read_text().splitlines()]
    source = json.loads(payload)
    items = build(source["items"], set(names))
    output = dict(source=SOURCE, sha256=DIGEST, generated_at=source["metadata"]["generated_at"],
                  matched_specs=sum(name in items for name in names), manual=MANUAL,
                  note="Candidate IDs only. Verify the returned market_hash_name on every fetch.",
                  items=dict(sorted(items.items())))
    (DATA / "buff-mappings.json").write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n")
    print(len(items), "market names,", output["matched_specs"], "catalog specs")
