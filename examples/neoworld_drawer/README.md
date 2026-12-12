# Native NeoWorld drawer and loose payload

The selected drawer uses its native prismatic joint and collider. A separate
40 g box rests inside and moves with the drawer through contact. The prepared
layer records the neutralized source drive; the trial specifies bounded open
and return commands. The control removes those commands from the same scene.
The repository ships the selected-source hashes, physical case and editable
recipes. Acquisition retrieves only the pinned model package, sidecars and
notices.

The [packaged validation record](../../docs/validation/neoworld-drawer-delivery.json)
pins the checked native source tracks, physics cases and 12-second edit.

## Rebuild and verify

Use the recorded Isaac Sim 6.2.0-rc.14 and OpenUSD 0.25.11 configuration.
Configure a writable `SIMSCENE_HOME`, `SIMSCENE_CACHE`, and
`SIMSCENE_ISAAC_PYTHON`. Follow the [preparation setup](../../docs/asset-catalog.md#configure-the-preparation-runtime-explicitly),
then run these commands from the checkout or the portable bundle root.
For a portable run, point `PYTHONPATH` at the bundle's `server/vendor` and use
`python3 -m simscene.cli` in place of `simscene`.
Set `out` to a new writable absolute directory.

```bash
example=examples/neoworld_drawer
mkdir -p "$out"
simscene asset probe
python3 experiments/acquire_recipe_assets.py "$example/assets.lock.json" \
  --cache "$SIMSCENE_CACHE" --asset-download-bytes 33554432 \
  --catalog-output "$out/bindings.json"
python3 experiments/freeze_recipe_case.py "$example/case.json" \
  --bindings "$out/bindings.json" --asset-lock "$example/assets.lock.json" \
  --output "$out/case.json"

python3 experiments/apply_scene_recipe.py "$example/recipe.json" \
  --scene-id neoworld_drawer --asset-catalog "$out/bindings.json" \
  --asset-lock "$example/assets.lock.json" --save-directory "$out/driven"
python3 experiments/apply_scene_recipe.py "$example/recipe-control.json" \
  --scene-id neoworld_drawer_control --asset-catalog "$out/bindings.json" \
  --asset-lock "$example/assets.lock.json" --save-directory "$out/control"

simscene run --scene neoworld_drawer --steps 540 --seed 42 \
  --case "$out/case.json" --request-id drawer-driven > "$out/driven-job.json"
simscene run --scene neoworld_drawer_control --steps 540 --seed 42 \
  --case "$out/case.json" --request-id drawer-control > "$out/control-job.json"
```

Read each `run_id` from the job JSON and pass the corresponding directories to
the paired checker.

```bash
python3 "$example/check.py" --positive "$SIMSCENE_HOME/runs/DRIVEN_RUN_ID" \
  --control "$SIMSCENE_HOME/runs/CONTROL_RUN_ID" --output "$out/verification.json"
```

The checker requires a sealed pair, native drawer and box displacement, live
drawer contact while moving, and containment in the measured region.
It verifies the same-case no-drive behavior separately. For editable export
from the `overview` camera, follow the [durable video export workflow](../../docs/视频交付.md).

## Export the two camera tracks

The supplied high-angle view uses `presentation.capture.material_loading:
preview_surface`. Isaac renders the asset's authored USD PreviewSurface
graphs and their local textures. The renderer disconnects the alternate
MaterialX surface output in the session layer during capture. The prepared
package retains both original shader branches. The example records 1280×720
at 30 fps, while physics runs at 60 Hz.

```bash
python3 "$example/export.py" --positive "$SIMSCENE_HOME/runs/DRIVEN_RUN_ID" \
  --control "$SIMSCENE_HOME/runs/CONTROL_RUN_ID" \
  --output "$out/drawer-pair.mp4" --request-id drawer-mp4 > "$out/export-job.json"
simscene wait --job VIDEO_EXPORT_JOB_ID --receipt "$out/export-wait.json" --timeout-s 180
```

The export job records the source hashes and physical-to-output frame map in
`drawer-pair.edit.json`. Inspect the exported MP4 and review both labeled tracks
before sharing it.

## Add a nearby obstacle

After preparing the drawer bindings above, run this independent pair with
the same Isaac installation. It uses two new scenes and skips camera capture.

```sh
python examples/neoworld_drawer/plan_obstacle.py \
  --bindings "$out/bindings.json" --output "$out/clearance"
```

A 7 cm static cube starts in the extension path. The planner rejects that
position and places it on a strip outside the loaded drawer's full stroke.
The script runs the original drive and its passive control with the marker
in place. It requires the existing pair checker to pass, at least 35 mm of
separation in every recorded frame and no reported marker contact. See
`clearance.json` and the two saved plans. Repeat with the same directory,
bindings and SimScene home to collect the same jobs.
