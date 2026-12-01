# NeoWorld and MolmoSpaces showroom

Three pinned NeoWorld mechanisms share a measured showroom layout. The drawer
slides with a separate 40 g box. Scissors open and return on a raised shelf.
The microwave door and selector follow separate phases. The MolmoSpaces
armchair and side table use visual-only preparations and carry no task loads.

The [catalog receipt](catalog-selection.json) records the natural-language brief
and the exact five MCP search selections. Search used declared joint types and
previous case evidence. The drawer, scissors, microwave, box and shelf poses
come from measured earlier trials with fixed translations. The furniture
positions and overview camera were chosen for the composition and checked
against the measured scene.

## Rebuild and verify

Use the recorded Isaac Sim 6.2.0-rc.14 and OpenUSD 0.25.11 configuration with
the [preparation setup](../../docs/asset-catalog.md#configure-the-preparation-runtime-explicitly).
Set `out` to a new writable absolute directory. Run from the checkout or
portable bundle root.

```bash
example=examples/neoworld_showroom
mkdir -p "$out"
python3 experiments/acquire_recipe_assets.py "$example/assets.lock.json" \
  --cache "$SIMSCENE_CACHE" --download-bytes 67108864 \
  --asset-download-bytes 33554432 --catalog-output "$out/bindings.json"
python3 experiments/freeze_recipe_case.py "$example/case.json" \
  --bindings "$out/bindings.json" --asset-lock "$example/assets.lock.json" \
  --output "$out/case.json"
python3 experiments/apply_scene_recipe.py "$example/recipe.json" \
  --scene-id neoworld_showroom --asset-catalog "$out/bindings.json" \
  --asset-lock "$example/assets.lock.json" --save-directory "$out/scene"
SIMSCENE_PHYSICS_DEVICE=cpu simscene run --scene neoworld_showroom \
  --steps 540 --seed 42 --case "$out/case.json" \
  --request-id neoworld-showroom-physics > "$out/job.json"
```

Once the job completes, read `run_id` from the job JSON and check the sealed
timeline. The checker reuses the component joint evaluators and checks the
selected native paths, scoped payload contact and containment, and separation
between stations.

```bash
python3 "$example/check.py" --run "$SIMSCENE_HOME/runs/RUN_ID" \
  --output "$out/verification.json"
```

Use `recipe-overview.json` with a distinct scene and request ID to record the
native overview. That variant places the two noncolliding furniture pieces
upright and uses native `preview_surface` capture. All task poses and schedules
are identical. The [evidence](evidence.json) includes the camera-free run,
geometry-only diagnostic and preferred native overview. The wide camera
shows the motions in context. The sealed physics report resolves the small
drawer payload and microwave selector in more detail.
