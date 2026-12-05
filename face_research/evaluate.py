"""Evaluate one frozen machine outcome per annotated person passage.

Ground truth must be independent of reviewer confirmation. This evaluator does
not calibrate a stopping policy or generate missing detection opportunities.
"""
import argparse
import csv
import json
from collections import Counter
from pathlib import Path
import numpy as np

OUTCOMES = {"candidate", "unknown", "insufficient_evidence", "failure"}


def validate(rows):
    required = {"passage_id", "participant_id", "enrolled", "true_id", "predicted_id", "outcome"}
    seen = set()
    if not rows: raise ValueError("No annotated passages provided")
    for row in rows:
        if not required <= row.keys(): raise ValueError(f"Required CSV columns: {sorted(required)}")
        if not row["passage_id"] or row["passage_id"] in seen: raise ValueError("Passage IDs must be unique")
        seen.add(row["passage_id"])
        if not row["participant_id"] or row["enrolled"] not in {"0", "1"}:
            raise ValueError("Specify participant cluster and enrolled=0 or 1")
        if row["outcome"] not in OUTCOMES: raise ValueError("Invalid terminal outcome")
        if bool(row["predicted_id"]) != (row["outcome"] == "candidate"):
            raise ValueError("Only candidate outcomes carry a predicted identity")
        if (row["enrolled"] == "1") != bool(row["true_id"]):
            raise ValueError("Enrolled passages require true_id; non-enrolled true_id must be empty")
    labels = {}
    for row in rows:
        label = (row["enrolled"], row["true_id"])
        if row["participant_id"] in labels and labels[row["participant_id"]] != label:
            raise ValueError("Participant enrollment labels must be consistent within an evaluation run")
        labels[row["participant_id"]] = label


def metrics(rows):
    known = [r for r in rows if r["enrolled"] == "1"]
    unknown = [r for r in rows if r["enrolled"] == "0"]
    correct = sum(r["outcome"] == "candidate" and r["predicted_id"] == r["true_id"] for r in known)
    wrong = sum(r["outcome"] == "candidate" and r["predicted_id"] != r["true_id"] for r in known)
    false = sum(r["outcome"] == "candidate" for r in unknown)
    return {"passages": len(rows), "enrolled_passages": len(known), "non_enrolled_passages": len(unknown),
        "tpir": correct / len(known) if known else None,
        "fpir": false / len(unknown) if unknown else None,
        "enrolled_wrong_identity_rate": wrong / len(known) if known else None,
        "outcome_counts": dict(Counter(r["outcome"] for r in rows))}


def evaluate(rows, resamples=2000, seed=42):
    validate(rows)
    result = metrics(rows)
    groups = {}
    for row in rows: groups.setdefault(row["participant_id"], []).append(row)
    rng = np.random.default_rng(seed)
    # Stratified participant bootstrap keeps known/unknown denominators available.
    strata = [[key for key, values in groups.items() if values[0]["enrolled"] == flag] for flag in ("1", "0")]
    samples = {key: [] for key in ("tpir", "fpir", "enrolled_wrong_identity_rate")}
    for _ in range(resamples):
        draw = []
        for keys in strata:
            if keys:
                for index in rng.integers(0, len(keys), len(keys)): draw.extend(groups[keys[index]])
        values = metrics(draw)
        for key in samples:
            if values[key] is not None: samples[key].append(values[key])
    result["participant_count"] = len(groups)
    result["participant_clustered_95_percentile_intervals"] = {
        key: np.quantile(value, [.025, .975]).tolist() if value else None for key,value in samples.items()}
    result["bootstrap"] = {"resamples": resamples, "seed": seed, "stratified_by": "enrolled"}
    result["limitations"] = (
        "Small-sample and zero-error bootstrap intervals can be degenerate; they do not establish a rare-error bound. "
        "Use a justified precision analysis. Keep every annotated passage, including detector failures. "
        "This is passage-level final-outcome accounting; full streaming-policy calibration is a later work package."
    )
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", type=Path); parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    with args.csv.open(newline="", encoding="utf-8") as source:
        report = evaluate(list(csv.DictReader(source)))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, allow_nan=False), encoding="utf-8")
    print(f"Saved evaluation to {args.output}")


if __name__ == "__main__": main()
