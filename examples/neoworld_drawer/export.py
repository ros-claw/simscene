"""Start a durable MP4 edit of two verified native drawer camera tracks."""
import argparse
import json
from pathlib import Path

from simscene.video_export_jobs import start

from check import read, verify_pair


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--positive", type=Path, required=True)
    parser.add_argument("--control", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--request-id", required=True)
    args = parser.parse_args()
    if not verify_pair(args.positive, args.control)["passed"]:
        raise SystemExit("The drawer pair did not pass its physical acceptance case.")
    segments = []
    resolutions = []
    for root, end, label in (
        (args.positive, 8.8, "Scheduled drawer drive"),
        (args.control, 5.2, "Independent no-drive trial"),
    ):
        track = read(root, "result.json")["videos"]["overview"]
        resolutions.append([track["width"], track["height"]])
        segments.append({
            "run_directory": str(root.resolve()), "camera": "overview",
            "start_sim_time_s": 1., "end_sim_time_s": end,
            "title": label,
        })
    if resolutions[0] != resolutions[1]:
        raise SystemExit("The matched camera tracks need the same native resolution.")
    result = start(segments, str(args.output.resolve()), args.request_id,
                   output_resolution=resolutions[0])
    print(json.dumps(result))


if __name__ == "__main__":
    main()
