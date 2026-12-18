"""Reconstruct independent observations and a routing decision using only retained events."""
import argparse
from pathlib import Path
import tempfile

from event_pages import capture, expected, page, request, traverse
from history_reads import deliver
from native_cases import finish
from store_exchange import canonical, coordinate, fixture, init, packet, response, revision
from wire_fixtures import Client


def event(number, kind, text, *, actor="observer", parent=None, verb="cites", data=None, **roles):
    template = fixture("D1")
    pins = {name: coordinate(body) for name, body in roles.items()}
    return {**template, "kind": "example/" + kind, "text": text,
            "object": {**template["object"], "object_ulid": f"{number:026d}"},
            "origin": {"type": "agent", "actor_id": actor},
            "parents": [revision(parent)] if parent else [],
            "edges": [{"verb": verb, "to": pin} for pin in pins.values()],
            "annotations": {"example/roles": pins, "example/data": data or {}}}


def records():
    n1 = event(1, "notice", "East")
    n2 = event(1, "notice", "West", parent=n1)
    forecast = event(2, "forecast", "Dry")
    result = dict(N1=n1, N2=n2, F=forecast)
    for i, who in enumerate("ABC"):
        first = event(3+i, "plan", "East", actor=who, notice=n1)
        later = n2 if who == "A" else n1
        reason = {"reason": "Await confirmation of the west notice"} if who == "C" else {}
        result[who+"0"] = first
        result[who] = event(3+i, "plan", later["text"], actor=who, parent=first,
                            notice=later, forecast=forecast, data=reason)
        received = {"original": n1, "forecast": forecast}
        if who != "B":
            received["correction"] = n2
        result["to"+who] = event(6+i, "delivery", "Complete delivery list",
                                 data={"recipient": who}, **received)

    # The later rule would send everyone east. Replaying the old choice
    # needs the exact earlier rule, even after the application has moved on.
    rule = event(9, "rule", "Use the notice unless east is closed",
                 data={"open": "notice", "closed": "West"})
    result["rule"] = rule
    result["later"] = event(9, "rule", "Always east", parent=rule,
                            data={"open": "East", "closed": "East"})
    opened = event(10, "state", "East open", data={"east": "open", "environment": 1})
    closed = event(11, "state", "East closed", data={"east": "closed", "environment": 1})
    plan = result["A"]
    result.update(open=opened, closed=closed)
    result["run"] = event(12, "execution", "West", data={"operation": "route"},
                          baseline=opened, rule=rule, supplied=n2, output=plan)
    report = event(13, "report", "East was closed")
    first = event(14, "hypothesis", "Notice changed", actor="reviewer-1", plan=plan, cause=n2)
    result.update(report=report, first=first)
    result["other"] = event(15, "hypothesis", "East closed", actor="reviewer-2", plan=plan, cause=report)
    result["support"] = event(16, "review", "Supported", actor="reviewer-3", verb="verifies", about=first)
    result["objection"] = event(17, "review", "Disputed", actor="reviewer-4", verb="contradicts", about=first)
    result["revised"] = event(14, "hypothesis", "Under the recorded rule with east open",
                              actor="reviewer-1", parent=first, plan=plan, cause=n2)
    for i, (state, supplied, answer) in enumerate(((opened, n2, "West"), (opened, n1, "East"),
                                                  (closed, n2, "West"), (closed, n1, "West"))):
        result[f"trial{i}"] = event(18+i, "simulation", answer,
                                    data={"intervention": "supplied notice"},
                                    baseline=state, rule=rule, supplied=supplied)
    return result


def roles(body):
    return body["annotations"]["example/roles"]


def data(body):
    return body["annotations"]["example/data"]


def rerun(state, rule, notice):
    # Only the pinned inputs reach the routing rule. A recorded result
    # cannot substitute for a missing input.
    if state is None or rule is None or notice is None:
        return None
    assert data(state)["environment"] == 1
    action = data(rule)[data(state)["east"]]
    return notice["text"] if action == "notice" else action


def reconstruct(rows):
    # The reader never receives the omitted bodies or a generator-side label map.
    index = {canonical(coordinate(row["body"])): row["body"] for row in rows}
    plans, delivered, runs, trials = {}, {}, [], []
    for row in rows:
        body = row["body"]
        assert sorted(canonical(pin) for pin in roles(body).values()) == sorted(
            canonical(edge["to"]) for edge in body["edges"])
        if body["kind"] != "example/review":
            assert all(edge["verb"] == "cites" for edge in body["edges"])
        if not row["current"]:
            continue
        if body["kind"] == "example/plan":
            plans[body["origin"]["actor_id"]] = body
        if body["kind"] == "example/delivery":
            delivered[data(body)["recipient"]] = roles(body)
        if body["kind"] in ("example/execution", "example/simulation"):
            inputs = [index.get(canonical(roles(body)[key])) for key in ("baseline", "rule", "supplied")]
            results = runs if body["kind"] == "example/execution" else trials
            results.append((body, rerun(*inputs)))
    return plans, delivered, runs, trials


def at(client, cut, query="all"):
    return traverse(client, request(cut, query, limit=32, max_bytes=65536))


def incoming(client, cut, r):
    def sources(name):
        return at(client, cut, {"incoming": coordinate(r[name])})

    hypotheses = [row for row in sources("A") if row["body"]["kind"] == "example/hypothesis"]
    assert len(hypotheses) == 3
    for row in hypotheses:
        cause = "report" if row["revision_id"] == revision(r["other"]) else "N2"
        assert roles(row["body"]) == {"plan": coordinate(r["A"]), "cause": coordinate(r[cause])}
    assert {row["revision_id"] for row in hypotheses if row["current"]} == {
        revision(r["revised"]), revision(r["other"])}
    assert {row["revision_id"] for row in hypotheses if not row["current"]} == {revision(r["first"])}
    reviews = sources("first")
    assert len(reviews) == 2 and not sources("revised")
    assert {row["body"]["edges"][0]["verb"] for row in reviews} == {"verifies", "contradicts"}
    assert {row["revision_id"] for row in reviews} == {revision(r["support"]), revision(r["objection"])}


def observe(client, cut, r, missing):
    rows = at(client, cut)
    plans, delivered, runs, trials = reconstruct(rows)
    assert canonical(rows) == canonical(expected([body for name, body in r.items() if name not in missing]))

    def pin(name):
        return coordinate(r[name])

    assert {who for who, body in plans.items() if roles(body)["notice"] == pin("N1")} == {"B", "C"}
    for who in "ABC":
        assert roles(plans[who]) == {"notice": pin("N2" if who == "A" else "N1"), "forecast": pin("F")}
    assert data(plans["C"])["reason"] == "Await confirmation of the west notice"
    assert {who: body["text"] for who, body in plans.items()} == {"A": "West", "B": "East", "C": "East"}
    earlier = [row["body"] for row in rows if not row["current"] and row["body"]["kind"] == "example/plan"]
    assert {revision(body) for body in earlier} == {revision(r[who+"0"]) for who in "ABC"}
    assert all(roles(body) == {"notice": pin("N1")} for body in earlier)
    receipt = {who: (pin("N2") in delivered[who].values() if who in delivered else None) for who in "ABC"}
    assert receipt == {"A": True, "B": False, "C": None if "toC" in missing else True}
    for who, contents in delivered.items():
        inputs = {"original": pin("N1"), "forecast": pin("F")}
        if who in "AC":
            inputs["correction"] = pin("N2")
        assert contents == inputs

    if "run" in missing:
        assert not runs and not at(client, cut, {"exact": pin("run")})
    else:
        (record, outcome), = runs
        assert roles(record) == {"supplied": pin("N2"), "rule": pin("rule"),
                                 "baseline": pin("open"), "output": pin("A")}
        assert data(record)["operation"] == "route" and record["text"] == "West"
        assert outcome == (None if "rule" in missing else "West")
    assert len(trials) == 4
    matrix = {}
    for body, choice in trials:
        refs = roles(body)
        assert refs["rule"] == pin("rule") and data(body)["intervention"] == "supplied notice"
        matrix[canonical(refs["baseline"]), canonical(refs["supplied"])] = body["text"]
        assert choice == (None if "rule" in missing else body["text"])
    assert matrix == {(canonical(pin(state)), canonical(pin(supplied))): answer
                      for state, supplied, answer in (("open", "N2", "West"), ("open", "N1", "East"),
                                                      ("closed", "N2", "West"), ("closed", "N1", "West"))}
    incoming(client, cut, r)
    if "rule" in missing:
        assert not at(client, cut, {"object": r["rule"]["object"]})
        assert len(at(client, cut, {"incoming": pin("rule")})) == 5


def replay(binary, root):
    r = records()
    # Hold state and notice fixed. Report the wrong answer for each rule
    # in memory so the reader must use the supplied rule revision.
    for key, reported, predicted in (("rule", "East", "West"), ("later", "West", "East")):
        disputed = event(12, "execution", reported, data={"operation": "route"},
                         baseline=r["open"], rule=r[key], supplied=r["N2"], output=r["A"])
        alternate = [disputed if name == "run" else body for name, body in r.items()]
        _, _, runs, _ = reconstruct(expected(alternate))
        assert runs == [(disputed, predicted)]

    sender = init(binary, root / "publisher")
    # The original plans precede the correction, which precedes the forecast.
    first = [r[name] for name in ("N1", "A0", "B0", "C0")]
    deliver(sender, first, 4)
    original = capture(sender, 4)
    deliver(sender, [r["N2"]], 1)
    corrected = capture(sender, 5)
    deliver(sender, list(r.values()), len(r) - 5)
    assert at(sender, original) == expected(first)
    assert at(sender, corrected) == expected(first, [r["N2"]])
    exported = response(sender, "event", "export")
    assert canonical(exported) == canonical(packet(*sorted(r.values(), key=revision)))
    observed = []
    for name, missing in (("all", set()), ("no-rule", {"rule", "later"}), ("no-run", {"run"}),
                          ("unknown-delivery", {"toC"})):
        reader = init(binary, root / name)
        withheld = {revision(r[key]) for key in missing}
        allowed = [item["body"] for item in exported["events"] if item["revision_id"] not in withheld]
        # Each recipient makes one capture, independent of the sender's boundaries.
        deliver(reader, allowed[::-1], len(allowed))
        cut = capture(reader, len(allowed))
        observe(reader, cut, r, missing)
        reader.run("store", "rebuild")
        observe(reader, cut, r, missing)
        deliver(reader, allowed, 0)
        reader.run("store", "rebuild")
        observe(reader, cut, r, missing)
        assert capture(reader, len(allowed)) == cut
        observed.append(name)
    assert observed == ["all", "no-rule", "no-run", "unknown-delivery"], observed
    assert canonical(response(sender, "event", "export")) == canonical(exported)
    return "replay"


def calendars(binary, root):
    client = init(binary, root / "time")
    start = event(1, "route", "Open", data={"calendar": "river"})
    other = event(2, "route", "Closed", data={"calendar": "port", "effective": "Wednesday"})
    report = event(1, "route", "Closed", parent=start, baseline=start, data={
        "calendar": "river", "effective": "Tuesday", "observed": "Wednesday", "authored": "Thursday"})
    corrected = event(1, "route", "Closed", parent=report, baseline=start,
                      data={**data(report), "effective": "Thursday"})

    def wednesday(reader, cut):
        rows = at(reader, cut)
        index = {canonical(coordinate(row["body"])): row["body"] for row in rows}
        answer = {}
        days = ("Tuesday", "Wednesday", "Thursday")
        for row in rows:
            if row["current"]:
                record = row["body"]
                info = data(record)
                effective = info.get("effective")
                active = effective is None or days.index(effective) <= days.index("Wednesday")
                source = record if active else index[canonical(roles(record)["baseline"])]
                answer[info["calendar"]] = source["text"]
        return answer

    # 6, 7 and 8 are application batch labels. They are independent
    # of the store's opaque tokens and each report's dates.
    cuts = {}
    count = 0
    for label, batch, state in ((6, [start, other], "Open"), (7, [report], "Closed"),
                                (8, [corrected], "Open")):
        deliver(client, batch, len(batch))
        count += len(batch)
        cuts[label] = capture(client, count)
        assert wednesday(client, cuts[label]) == {"river": state, "port": "Closed"}
        if label == 6:
            client.run("store", "backup", root / "gap")
    client.run("store", "rebuild")
    for label, report_at_cut in ((7, report), (8, corrected)):
        row, = at(client, cuts[label], {"exact": coordinate(report_at_cut)})
        info = data(row["body"])
        assert info["observed"] == "Wednesday" and info["authored"] == "Thursday"
    assert wednesday(client, cuts[7]) == {"river": "Closed", "port": "Closed"}
    assert wednesday(client, cuts[8]) == {"river": "Open", "port": "Closed"}

    # This copy keeps 6, then imports the complete final packet at once.
    # Same authority and same export still cannot restore the missing 7.
    gap = Client(binary, root / "gap")
    full = client.run("event", "export")
    gap.run("event", "import", "-", data=full)
    assert gap.run("event", "export") == full
    assert wednesday(gap, cuts[6]) == wednesday(gap, capture(gap, 4)) == {"river": "Open", "port": "Closed"}
    page(gap, request(cuts[7]), "cut_unavailable")
    return "calendars"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bin", type=Path, required=True)
    args = parser.parse_args()
    if not __debug__:
        raise SystemExit("Python assertions are required")
    with tempfile.TemporaryDirectory(prefix="trail-reconstruction-") as directory:
        binary = args.bin.resolve(strict=True)
        completed = []
        for exercise in (calendars, replay):
            completed.append(exercise(binary, Path(directory)))
    finish("reconstruction", completed, ("calendars", "replay"))
    print("PASS reconstructed deliveries, time domains, pinned reviews and routing comparisons")
