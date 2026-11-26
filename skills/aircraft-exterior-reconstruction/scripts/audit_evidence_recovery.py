"""Compare two evidence passes before any model generation."""

from argparse import ArgumentParser
import json
from pathlib import Path

from check_reconstruction_readiness import PHOTO_SOURCES, REFERENCE_SOURCES, evaluate, known


NEEDS = {"fit_observation", "independent_check_observation", "measurement_agreement"}
ROUTE_STATES = {"pending", "completed", "unavailable", "not_worthwhile"}


def deficiencies(result, observations):
    roles = {observations[row["id"]]["role"] for row in result["observations"]
             if row["status"] == "comparable"}
    missing = []
    if "fit" not in roles:
        missing.append("fit_observation")
    if "check" not in roles or ("fit" in roles and not any(p["independent"] for p in result["compared_pairs"])):
        missing.append("independent_check_observation")
    if "comparable_measurement_conflict" in result["blockers"]:
        missing.append("measurement_agreement")
    return missing


def evaluate_recovery(before, after):
    def requirements(manifest):
        return {claim["id"]: (claim["required"], claim["target"], claim["tolerance"],
                              claim.get("require_section_review", False), claim.get("evidence_kind"),
                              claim.get("part_ids"))
                for claim in manifest["claims"]}

    if (before["scope"] != after["scope"] or requirements(before) != requirements(after)
            or before.get("exterior_parts") != after.get("exterior_parts")):
        raise ValueError("Recovery passes must use the same scope, required observations and tolerances.")
    initial, updated = evaluate(before), evaluate(after)
    initial_results = {row["id"]: row for row in initial["claims"]}
    initial_claims = {row["id"]: row for row in before["claims"]}
    updated_claims = {row["id"]: row for row in after["claims"]}
    transitions = {(False, True): "closed", (True, False): "regressed",
                   (True, True): "still_ready", (False, False): "still_open"}

    results = []
    for row in updated["claims"]:
        name = row["id"]
        prior = initial_results[name]
        earlier = {o["id"]: o for o in initial_claims[name]["observations"]}
        current = {o["id"]: o for o in updated_claims[name]["observations"]}
        changes = [{"change": "revised" if o["id"] in earlier else "added",
                    "role": current[o["id"]]["role"], **o}
                   for o in row["observations"] if earlier.get(o["id"]) != current[o["id"]]]
        changes.extend({"change": "removed", "role": earlier[o["id"]]["role"], **o}
                       for o in prior["observations"] if o["id"] not in current)
        results.append({
            "id": name, "required": row["required"], "target": row["target"],
            "transition": transitions[prior["ready"], row["ready"]],
            "missing_before": deficiencies(prior, earlier),
            "missing_after": deficiencies(row, current),
            "observation_changes": changes,
            "independent_comparisons": [p for p in row["compared_pairs"] if p["independent"]],
            "needed_evidence": row["needed_evidence"],
            **({"evidence_kind": updated_claims[name]["evidence_kind"]}
               if "evidence_kind" in updated_claims[name] else {}),
        })

    counts = {state: sum(row["required"] and row["transition"] == state for row in results)
              for state in transitions.values()}
    part_report = {key: updated[key] for key in ("exterior_parts", "excluded_part_claims") if key in updated}
    return {"scope": after["scope"], "status": updated["status"],
            "baseline_status": initial["status"], "required": counts,
            "blocked_required_claims": updated["blocked_required_claims"],
            "candidate_review": after.get("candidate_review", {}),
            "claims": results, **part_report}


def evaluate_search_progress(audit, ledger):
    if ledger["scope"] != audit["scope"]:
        raise ValueError("Search routes must use the same scope as the evidence passes.")

    claims = {row["id"]: row for row in audit["claims"] if row["required"]}
    missing = {(name, need): row["needed_evidence"] for name, row in claims.items()
               for need in row["missing_after"]}

    def target_pairs(item):
        targets = item["targets"]
        if not isinstance(targets, dict) or not targets:
            raise ValueError("Record the required items and missing roles this route covers.")
        pairs = set()
        for name, needs in targets.items():
            if name not in claims or not isinstance(needs, list) or not needs or any(n not in NEEDS for n in needs):
                raise ValueError(f"Invalid search target: {name}")
            pairs.update((name, need) for need in needs)
        return pairs

    routes = {}
    next_routes = []
    photo_routes = []
    pending_pairs = set()
    photo_pending_pairs = set()
    geometry_unready = any(claims[name].get("evidence_kind") != "detail" for name, _ in missing)
    for route in ledger["routes"]:
        name, state = route["id"], route["state"]
        if not known(name) or name in routes or state not in ROUTE_STATES or not known(route.get("detail")):
            raise ValueError("Each search route needs a distinct ID, state and concrete action or outcome.")
        pairs = target_pairs(route)
        source_kind = route.get("source_kind")
        if source_kind is None:
            if any(claims[claim_id].get("evidence_kind") is not None for claim_id, _ in pairs):
                raise ValueError(f"Declare the source kind for search route: {name}")
        elif not isinstance(source_kind, str) or source_kind not in REFERENCE_SOURCES:
            raise ValueError(f"Invalid source kind for search route: {name}")
        is_photo = source_kind in PHOTO_SOURCES
        if is_photo:
            pairs = {pair for pair in pairs if claims[pair[0]].get("evidence_kind") == "detail"}
        routes[name] = (state, pairs)
        relevant = pairs & missing.keys()
        if state == "pending" and relevant:
            pair_queue = photo_pending_pairs if is_photo else pending_pairs
            pair_queue.update(relevant)
            queue = photo_routes if is_photo else next_routes
            queue.append({"id": name, "action": route["detail"], "targets": sorted(relevant)})

    stopped_pairs = {}
    for decision in ledger.get("stop_reviews", []):
        pairs = target_pairs(decision)
        references = decision["routes"]
        if (not isinstance(references, list) or not references
                or any(name not in routes or routes[name][0] == "pending" for name in references)
                or not known(decision.get("reason")) or not known(decision.get("resume_if"))):
            raise ValueError("A stop review needs evaluated routes, a reason and a condition for resuming.")
        coverage = set().union(*(routes[name][1] for name in references))
        if not pairs <= coverage or pairs & stopped_pairs.keys():
            raise ValueError("Stop reviews must be unique and supported by evaluated routes for each target.")
        stopped_pairs.update((pair, decision) for pair in pairs)

    unresolved = []
    for (name, need), evidence in missing.items():
        item = {"id": name, "need": need, "target": claims[name]["target"], "needed_evidence": evidence}
        if (name, need) in pending_pairs:
            item["state"] = "route_pending"
        elif (name, need) in photo_pending_pairs:
            item["state"] = "deferred_until_geometry" if geometry_unready else "route_pending"
        elif (name, need) in stopped_pairs:
            decision = stopped_pairs[(name, need)]
            item.update(state="stopped", reason=decision["reason"], resume_if=decision["resume_if"],
                        routes=decision["routes"])
        else:
            item["state"] = "needs_route_review"
        unresolved.append(item)

    if audit["status"] == "ready":
        status = "ready"
    elif unresolved and all(item["state"] in {"stopped", "deferred_until_geometry"} for item in unresolved):
        status = "exhausted"
    else:
        status = "continue"
    progress = {"status": status, "next_routes": next_routes, "unresolved": unresolved, "routes": ledger["routes"]}
    if geometry_unready and photo_routes:
        progress["deferred_photo_routes"] = photo_routes
    else:
        next_routes.extend(photo_routes)
    return progress


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--before", type=Path, required=True)
    parser.add_argument("--after", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--routes", type=Path, help="Search route ledger for deciding whether to continue")
    args = parser.parse_args()
    before = json.loads(args.before.read_text(encoding="utf-8-sig"))
    after = json.loads(args.after.read_text(encoding="utf-8-sig"))
    audit = evaluate_recovery(before, after)
    summary = {"status": audit["status"], "required": audit["required"]}
    exit_code = 0 if audit["status"] == "ready" else 3
    if args.routes:
        ledger = json.loads(args.routes.read_text(encoding="utf-8-sig"))
        progress = audit["search_progress"] = evaluate_search_progress(audit, ledger)
        summary["search_status"] = progress["status"]
        summary["next_routes"] = [row["id"] for row in progress["next_routes"]]
        exit_code = {"ready": 0, "continue": 3, "exhausted": 4}[progress["status"]]
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(audit, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    print(json.dumps(summary))
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
