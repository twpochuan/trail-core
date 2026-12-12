"""Compare two completed handoff observations, including all historical passage bytes."""
import argparse
import json
from pathlib import Path


def load_observation(path):
    # Observation metadata can include nanosecond times outside the wire integer range.
    def unique_fields(pairs):
        fields = dict(pairs)
        if len(fields) != len(pairs):
            raise ValueError("Duplicate JSON member in observation")
        return fields

    return json.loads(path.read_bytes(), object_pairs_hook=unique_fields)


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
            # A failed comparison may reach logs outside the approved handoff.
            raise AssertionError(f"Handoff differs at {field}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--observed", type=Path, required=True)
    parser.add_argument("--reconstructed", type=Path, required=True)
    args = parser.parse_args()
    assert_same(load_observation(args.observed), load_observation(args.reconstructed))
    print("PASS independent handoff comparison")
