"""Compare two completed handoff observations, including all historical passage bytes."""
import argparse
import json
from pathlib import Path


def normalized(observation):
    if set(observation) != {"decision", "report", "passages"}:
        raise AssertionError("Expected a decision, report and passages")
    report = observation["report"]
    if set(report) != {"heads", "reviews", "evidence", "unresolved"}:
        raise AssertionError("Unexpected brief report fields")

    def encoded(value):
        # Python equality conflates booleans and integers, even in nested annotations.
        return json.dumps(value, sort_keys=True, separators=(",", ":"))

    def sorted_rows(rows):
        if not isinstance(rows, list):
            raise AssertionError("Expected a row array")
        return sorted(map(encoded, rows))

    return {"decision": encoded(observation["decision"]), "passages": sorted_rows(observation["passages"]),
            **{name: sorted_rows(rows) for name, rows in report.items()}}


def assert_same(observed, reconstructed):
    observed, reconstructed = normalized(observed), normalized(reconstructed)
    for field in observed:
        if observed[field] != reconstructed[field]:
            raise AssertionError(f"Handoff differs at {field}:\nclient: {observed[field]}"
                                 f"\nreader: {reconstructed[field]}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--observed", type=Path, required=True)
    parser.add_argument("--reconstructed", type=Path, required=True)
    args = parser.parse_args()
    assert_same(json.loads(args.observed.read_bytes()), json.loads(args.reconstructed.read_bytes()))
    print("PASS independent handoff comparison")
