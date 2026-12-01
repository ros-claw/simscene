"""Verify two sealed runs of the pinned NeoWorld drawer and loose payload."""
import argparse
import json
import math
from pathlib import Path

from simscene.verification.articulated_asset_smoke import verify_run
from simscene.verification.drawer_payload_pair import (
    corners_within,
    moving_contact_steps,
    payload_corners_local,
)
from simscene.verification.articulated_asset_two_joint_pair import _normalize


def read(root, name):
    return json.loads((root / name).read_text(encoding="utf8"))


def matched_scenes(positive, control):
    def frozen(root):
        scene = read(root, "spec.json")
        for key in ("scene_id", "revision", "requests"):
            scene.pop(key, None)
        return _normalize(scene, root)

    driven, undriven = frozen(positive), frozen(control)
    commands = driven["objects"]["drawer"].pop("mechanism")["commands"]
    return len(commands) == 2 and driven == undriven


def frames(root):
    result = read(root, "result.json")
    return [result["initial_observation"], *result["samples"]]


def verify_pair(positive, control):
    positive, control = positive.resolve(), control.resolve()
    driven = verify_run(positive)
    undriven = verify_run(control)
    case = read(positive, "acceptance-case.json")
    limits = case["payload_acceptance"]
    left, right = (read(root, "run-lock.json") for root in (positive, control))
    runtime_fields = ("runtime_version", "runtime_python_sha256", "physics_device",
                      "physics_dt_s", "worker_code_sha256", "seed", "requested_physics_steps")
    checks = {
        "distinct_runs": positive != control and left["run_id"] != right["run_id"],
        "matched_case_and_runtime": left["acceptance_case_sha256"] == right["acceptance_case_sha256"]
        and all(left[key] == right[key] for key in runtime_fields)
        and left["physics_device"] == case["physics_device"]
        and left["physics_dt_s"] == case["physics_dt_s"],
        "only_drive_commands_omitted": matched_scenes(positive, control),
        "driven_case_passed": driven["passed"],
        "control_has_valid_input_and_complete_evidence": all(
            undriven[key]["passed"] for key in ("input_integrity", "evidence_integrity")
        ) and undriven["evidence_integrity"]["partial"] is False
        and all(value for key, value in undriven["checks"].items() if key != "all_objects_passed"),
    }
    if not all(checks.values()):
        return {"passed": False, "checks": checks}

    driven_frames, control_frames = frames(positive), frames(control)
    positive_item = case["objects"]["drawer"]
    drawer, joint = positive_item["child_body"], positive_item["joint_path"]
    box, axis = "/World/payload", limits["opening_world_axis"]
    start, end = limits["motion_steps"]
    window = driven_frames[start:end + 1]
    left, right = window[0], window[-1]
    travel = right["native_joint_positions"][joint] - left["native_joint_positions"][joint]
    cargo_travel = sum((b - a) * direction for a, b, direction in
                       zip(left["positions"][box], right["positions"][box], axis))
    contact_steps = moving_contact_steps(driven_frames, box, drawer, joint, [start, end])
    def contained_samples(samples):
        return sum(corners_within(payload_corners_local(
            frame["positions"][box], frame["orientations_wxyz"][box],
            frame["positions"][drawer], frame["orientations_wxyz"][drawer],
            limits["collider_bounds_local"]), limits["support_bounds_local"]) for frame in samples)

    contained = contained_samples(window)
    control_origin = control_frames[0]["native_joint_positions"][joint]
    control_drift = max(abs(frame["native_joint_positions"][joint] - control_origin)
                        for frame in control_frames)
    control_window = control_frames[start:end + 1]
    control_origin_world = control_window[0]["positions"][box]
    control_cargo = max(math.dist(frame["positions"][box], control_origin_world)
                        for frame in control_window)
    sustained = undriven["objects"]["drawer"]["checks"]
    checks.update({
        "drawer_travel": travel >= limits["min_drawer_travel_m"],
        "payload_co_travel": cargo_travel >= travel * limits["min_payload_fraction"],
        "moving_drawer_contact": len(contact_steps) >= limits["min_moving_contact_steps"],
        "inside_measured_region": contained == len(window),
        "control_omits_driven_motion": not undriven["passed"]
        and not sustained["measured_travel"] and not sustained["command_mode_matches"]
        and not control_frames[-1]["mechanisms"]["drawer"]["command_events"],
        "control_has_bounded_drawer_drift": control_drift <= limits["control_max_drawer_drift_m"],
        "control_payload_stays_put": control_cargo <= limits["control_max_payload_travel_m"],
        "control_payload_stays_inside": sustained["specified_contacts"]
        and contained_samples(control_window) == len(control_window),
    })
    return {"passed": all(checks.values()), "checks": checks, "drawer_travel_m": travel,
            "payload_travel_m": cargo_travel, "moving_contact_steps": contact_steps,
            "contained_samples": contained, "observed_samples": len(window),
            "control_drawer_drift_m": control_drift, "control_payload_3d_drift_m": control_cargo}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--positive", type=Path, required=True)
    parser.add_argument("--control", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = verify_pair(args.positive, args.control)
    with args.output.open("x", encoding="utf8") as output:
        json.dump(result, output, indent=2, allow_nan=False)
        output.write("\n")
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
