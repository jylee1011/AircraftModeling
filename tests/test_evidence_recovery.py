import copy
from pathlib import Path
import sys
import unittest


sys.path.insert(0, str(Path(__file__).parents[1] / "skills/aircraft-exterior-reconstruction/scripts"))
from audit_evidence_recovery import evaluate_recovery, evaluate_search_progress


def claim(name, observations):
    return {
        "id": name, "required": True, "tolerance": .1, "needed_evidence": "Registered independent width",
        "target": {"variant": "test fixture", "pose": "fixed", "feature": "test envelope",
                   "observable": "section width", "location": name, "frame": "bench", "unit": "mm"},
        "observations": observations,
    }


def observation(name, role, location, root=None, value=4):
    return {"id": name, "role": role, "source": name, "roots": [root or name], "value": value,
            "uncertainty": .01, "context": claim(location, [])["target"],
            "registration": {"state": "verified", "record": "calibrated fixture"}}


class RecoveryAuditTest(unittest.TestCase):
    def setUp(self):
        self.fit = observation("fit", "fit", "A")
        self.check = observation("check", "check", "A")
        self.baseline = {"scope": "specimen", "claims": [claim("A", [self.fit]), claim("B", [])]}

    def test_candidate_is_not_a_measurement(self):
        survey = {"new drawing": "acquired; registration unverified"}
        result = evaluate_recovery(self.baseline, {**self.baseline, "candidate_review": survey})
        self.assertEqual(result["required"]["still_open"], 2)
        self.assertEqual(result["candidate_review"], survey)
        self.assertEqual(result["claims"][0]["missing_after"], ["independent_check_observation"])
        self.assertEqual(result["claims"][1]["missing_after"], ["fit_observation", "independent_check_observation"])

    def test_partial_closure_followed_by_full_closure(self):
        part = {"scope": "specimen", "claims": [claim("A", [self.fit, self.check]), claim("B", [])]}
        diff = evaluate_recovery(self.baseline, part)
        self.assertEqual((diff["status"], diff["required"]["closed"]), ("blocked", 1))
        self.assertEqual(diff["claims"][0]["observation_changes"][0]["role"], "check")
        self.assertTrue(diff["claims"][0]["independent_comparisons"][0]["independent"])
        complete = copy.deepcopy(part)
        complete["claims"][1]["observations"] = [observation("b1", "fit", "B"),
                                                 observation("b2", "check", "B")]
        diff = evaluate_recovery(part, complete)
        self.assertEqual((diff["status"], diff["required"]["closed"], diff["required"]["still_ready"]),
                         ("ready", 1, 1))

    def test_a_copy_and_a_different_projection_do_not_fill_the_gap(self):
        copy_observation = observation("reprint", "check", "A", root="fit")
        off_scope = observation("other-view", "check", "A")
        off_scope["context"]["observable"] = "projection"
        update = {"scope": "specimen", "claims": [claim("A", [self.fit, copy_observation, off_scope]), claim("B", [])]}
        row = evaluate_recovery(self.baseline, update)["claims"][0]
        self.assertEqual(row["transition"], "still_open")
        self.assertEqual(row["missing_after"], ["independent_check_observation"])
        self.assertEqual(row["observation_changes"][1]["status"], "different_observable")

    def test_new_conflict_regresses_a_previously_ready_item(self):
        previous = {"scope": "specimen", "claims": [claim("A", [self.fit, self.check])]}
        updated = copy.deepcopy(previous)
        updated["claims"][0]["observations"].append(observation("conflict", "check", "A", value=5))
        row = evaluate_recovery(previous, updated)["claims"][0]
        self.assertEqual(row["transition"], "regressed")
        self.assertEqual(row["missing_after"], ["measurement_agreement"])

    def test_requirements_cannot_change_between_passes(self):
        updated = copy.deepcopy(self.baseline)
        updated["claims"][1]["tolerance"] = 3
        with self.assertRaises(ValueError):
            evaluate_recovery(self.baseline, updated)

    def test_section_review_cannot_be_disabled_during_recovery(self):
        self.baseline['claims'][0]['require_section_review'] = True
        updated = copy.deepcopy(self.baseline)
        del updated['claims'][0]['require_section_review']
        with self.assertRaises(ValueError):
            evaluate_recovery(self.baseline, updated)


class EvidenceSearchProgressTest(unittest.TestCase):
    def setUp(self):
        self.before = {"scope": "specimen", "claims": [claim("A", []), claim("B", [])]}
        self.fit_a = observation("bench-data", "fit", "A")
        self.check_a = observation("second-survey", "check", "A")
        self.a_needs = {"A": ["fit_observation", "independent_check_observation"]}
        self.b_needs = {"B": ["fit_observation", "independent_check_observation"]}

    def test_continue_after_no_progress_and_after_partial_closure(self):
        first_route = {"id": "archive-a", "state": "pending", "targets": self.a_needs,
                       "detail": "Open the catalogued original and compare stations."}
        b_route = {"id": "survey-b", "state": "pending", "targets": self.b_needs,
                   "detail": "Read the survey and independently authored plate for B."}
        ledger = {"scope": "specimen", "routes": [first_route, b_route]}
        no_progress = evaluate_recovery(self.before, {**self.before, "candidate_review": {"mesh": "downloaded"}})
        result = evaluate_search_progress(no_progress, ledger)
        self.assertEqual(result["status"], "continue")
        self.assertEqual([r["id"] for r in result["next_routes"]], ["archive-a", "survey-b"])

        part = {"scope": "specimen", "claims": [claim("A", [self.fit_a, self.check_a]), claim("B", [])]}
        result = evaluate_search_progress(evaluate_recovery(self.before, part), ledger)
        self.assertEqual(result["status"], "continue")
        self.assertEqual([r["id"] for r in result["next_routes"]], ["survey-b"])
        self.assertEqual({r["id"] for r in result["unresolved"]}, {"B"})

        complete = copy.deepcopy(part)
        complete["claims"][1]["observations"] = [observation("b-fit", "fit", "B"), observation("b-check", "check", "B")]
        result = evaluate_search_progress(evaluate_recovery(part, complete), ledger)
        self.assertEqual(result, {"status": "ready", "next_routes": [], "unresolved": [], "routes": ledger["routes"]})

    def test_documented_stop_covers_each_missing_role_and_can_be_reopened(self):
        audit = evaluate_recovery(self.before, self.before)
        scan = {"id": "scan", "state": "unavailable", "targets": {**self.a_needs, **self.b_needs},
                "detail": "Archive lists photographs only; no measured geometry payload was provided."}
        decision = {"targets": self.a_needs, "routes": ["scan"], "reason": "Survey data is inaccessible.",
                    "resume_if": "Archive supplies a calibrated section and an independent check for A."}
        ledger = {"scope": "specimen", "routes": [scan], "stop_reviews": [decision]}
        result = evaluate_search_progress(audit, ledger)
        self.assertEqual(result["status"], "continue")
        self.assertEqual({r["id"] for r in result["unresolved"] if r["state"] == "needs_route_review"}, {"B"})

        ledger["stop_reviews"].append({**decision, "targets": self.b_needs,
                                       "resume_if": "Archive supplies two independent registered sections for B."})
        result = evaluate_search_progress(audit, ledger)
        self.assertEqual(result["status"], "exhausted")
        self.assertTrue(all(r["resume_if"] for r in result["unresolved"]))

        ledger["routes"].append({"id": "new-b", "state": "pending", "targets": self.b_needs,
                                 "detail": "Inspect the newly available two survey releases."})
        self.assertEqual(evaluate_search_progress(audit, ledger)["status"], "continue")

    def test_stop_review_requires_relevant_completed_work(self):
        audit = evaluate_recovery(self.before, self.before)
        route = {"id": "a", "state": "not_worthwhile", "targets": self.a_needs,
                 "detail": "The listed substitute is a reduced-scale kit."}
        decision = {"targets": self.b_needs, "routes": ["a"], "reason": "No alternatives for B.",
                    "resume_if": "A B survey is available."}
        ledger = {"scope": "specimen", "routes": [route], "stop_reviews": [decision]}
        with self.assertRaises(ValueError):
            evaluate_search_progress(audit, ledger)
        route["state"] = "pending"
        decision["targets"] = self.a_needs
        with self.assertRaises(ValueError):
            evaluate_search_progress(audit, ledger)

    def test_a_new_conflict_reopens_a_previously_ready_requirement(self):
        part = {"scope": "specimen", "claims": [claim("A", [self.fit_a, self.check_a])]}
        conflict = copy.deepcopy(part)
        conflict["claims"][0]["observations"].append(observation("third-survey", "check", "A", value=8))
        audit = evaluate_recovery(part, conflict)
        result = evaluate_search_progress(audit, {"scope": "specimen", "routes": []})
        self.assertEqual(result["status"], "continue")
        self.assertEqual(result["unresolved"][0]["need"], "measurement_agreement")
        self.assertEqual(result["unresolved"][0]["state"], "needs_route_review")

    def test_drawing_and_mesh_precede_photos_which_only_target_details(self):
        for item, kind in zip(self.before["claims"], ("geometry", "detail")):
            item["evidence_kind"] = kind
        photo = {"id": "pictures", "source_kind": "photo", "state": "pending",
                 "targets": {**self.a_needs, **self.b_needs}, "detail": "Read targeted exterior details."}
        drawing = {"id": "plate", "source_kind": "drawing", "state": "pending",
                   "targets": self.a_needs, "detail": "Retrieve measured section plate."}
        mesh = {**drawing, "id": "survey", "source_kind": "mesh", "detail": "Inspect measured exterior scan."}
        audit = evaluate_recovery(self.before, self.before)
        result = evaluate_search_progress(audit, {"scope": "specimen", "routes": [photo, drawing, mesh]})
        self.assertEqual([r["id"] for r in result["next_routes"]], ["plate", "survey"])
        self.assertEqual({p[0] for p in result["deferred_photo_routes"][0]["targets"]}, {"B"})

        result = evaluate_search_progress(audit, {"scope": "specimen", "routes": [photo]})
        self.assertEqual(result["status"], "continue")
        self.assertTrue(all(r["state"] == "needs_route_review" for r in result["unresolved"] if r["id"] == "A"))

        finished_geometry = copy.deepcopy(self.before)
        finished_geometry["claims"][0]["observations"] = [dict(self.fit_a, source_kind="drawing"),
                                                          dict(self.check_a, source_kind="mesh")]
        result = evaluate_search_progress(evaluate_recovery(self.before, finished_geometry),
                                          {"scope": "specimen", "routes": [photo, drawing, mesh]})
        self.assertEqual([r["id"] for r in result["next_routes"]], ["pictures"])
        self.assertEqual({p[0] for p in result["next_routes"][0]["targets"]}, {"B"})

    def test_exhausted_geometry_does_not_trigger_photo_fallback(self):
        for item, kind in zip(self.before["claims"], ("geometry", "detail")):
            item["evidence_kind"] = kind
        drawing = {"id": "plate", "source_kind": "drawing", "state": "unavailable",
                   "targets": self.a_needs, "detail": "The archive has an index entry without the plate."}
        photo = {"id": "pictures", "source_kind": "photo", "state": "pending",
                 "targets": self.b_needs, "detail": "Read visible panel markings."}
        stop = {"targets": self.a_needs, "routes": ["plate"], "reason": "Other catalogues list the same plate.",
                "resume_if": "The catalogue provides the calibrated plate."}
        result = evaluate_search_progress(evaluate_recovery(self.before, self.before),
                                          {"scope": "specimen", "routes": [drawing, photo], "stop_reviews": [stop]})
        self.assertEqual(result["status"], "exhausted")
        self.assertEqual(result["next_routes"], [])
        self.assertEqual([r["id"] for r in result["deferred_photo_routes"]], ["pictures"])

    def test_photo_review_cannot_close_the_search_for_geometric_evidence(self):
        self.before["claims"][0]["evidence_kind"] = "geometry"
        photo = {"id": "pictures", "source_kind": "photo", "state": "completed",
                 "targets": self.a_needs, "detail": "Read two views."}
        stop = {"targets": self.a_needs, "routes": ["pictures"], "reason": "Photos exhausted.",
                "resume_if": "New photos."}
        with self.assertRaises(ValueError):
            evaluate_search_progress(evaluate_recovery(self.before, self.before),
                                     {"scope": "specimen", "routes": [photo], "stop_reviews": [stop]})

    def test_required_geometry_cannot_be_changed_to_detail_during_recovery(self):
        self.before["claims"][0]["evidence_kind"] = "geometry"
        changed = copy.deepcopy(self.before)
        changed["claims"][0]["evidence_kind"] = "detail"
        with self.assertRaises(ValueError):
            evaluate_recovery(self.before, changed)


if __name__ == "__main__":
    unittest.main()
