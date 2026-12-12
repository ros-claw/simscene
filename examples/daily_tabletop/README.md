# Tabletop scenes on a CPU

Put a peach to the left of a pear. Keep a muffin and a tomato behind them,
align both rows and leave the rightmost 6 cm clear. Then change the board
and replace three items for breakfast. The two builds share [nine
relations](layout.json). The planner computes all four positions.

| Fruit and muffin | Breakfast |
| --- | --- |
| ![A peach and a pear in front of a muffin and a tomato](../../docs/media/daily-tabletop.jpg) | ![Pretzel and pear with a cereal bowl and mug behind them](../../docs/media/daily-breakfast.jpg) |
| 36 × 30 cm board, 8,929,679 selected bytes | 50 × 38 cm board, 12,028,510 selected bytes |

These are CPU renders of the exported USD scenes. The board and ground
are procedural. The pear appears in both scenes.

## Build and verify

Run from the checkout root in a fresh Python 3.10+ environment on Linux.
Each command needs a new output directory and network access to public
Hugging Face files.

```sh
python -m pip install . 'usd-core==26.5'
python examples/daily_tabletop/build.py ./daily-result
python examples/daily_tabletop/build.py ./breakfast-result --breakfast
```

With a matching client bundle, use its `server/vendor` on `PYTHONPATH` and
install host USD bindings in the calling Python. Each build uses an isolated
home, index and caches. It starts a local stdio MCP server, refreshes a
5,622,587-byte CSV, finds the selected objects by Chinese category, checks
the [locked IDs and revisions](assets.lock.json) and asks durable workers
to prepare only these packages. The transfer caps of 9 and 13 million bytes
apply to the selected packages. The CSV is accounted for separately.

The server creates original-scale visual copies with source physics removed.
The script applies the proposed operations at the planned revision, then
reopens the USD to remeasure the layout, check against the [case](case.json)
and verify texture hashes by object. Both builds run zero simulation steps.
They require no GPU, Isaac, external layout interpreter or model session.

* Open `tabletop-preview.usda` with standard OpenUSD bindings. Keep
  `tabletop.usda` and the relative `assets-prepared-v1/` folder alongside it.
  The preview checks every visible mesh for a bound UsdPreviewSurface and
  deactivates optional MaterialX nodes in a separate layer. The full export
  retains those shaders for readers with MaterialX node definitions.
  For editable `scene.json` and job recovery keep the original paths in place.
* Inspect `plan.json` and `checks.json` for operations, measured bounds, job
  IDs, source notices and transfer sizes. See the [recorded observations](../../docs/validation/daily-tabletop-evidence.json).
* If a wait expires, read the ID from `*-job.json` and use `job_status` with
  `SIMSCENE_HOME` pointing to that output's `state` directory. Starting the
  example in another directory initiates a new build.
* Update the checks alongside a revised brief. For custom placements see
  the [layout API](../../docs/scene-layout.md).

## Choose props from a short brief

Use the same installation as above. The first command is offline. The
second one builds a fresh scene and checks the exported geometry.

```bash
brief='muffin left of fruit, coffee mug behind muffin, mug behind fruit'
simscene catalog tabletop "$brief" --width-m .19 --depth-m .26
python examples/daily_tabletop/build.py ./small-result --brief "$brief" --xy .19 .26
```

On this board the pear would make the front row too wide. The selected
peach leaves sufficient space. The selector compares complete combinations
by declared package bytes and breaks ties by role name. `selection.json`
records each cheaper rejection. `plan.json` is recomputed using real
prepared geometry. In `checks.json` inspect the actual dimensions, spacing,
relation checks and bytes transferred. The default board is 50 × 38 cm,
clearance is 18 mm and `--budget-bytes` defaults to 16 million. Only a
selection containing Daily props needs the CSV refresh.

| Role | Accepted examples | Role | Accepted examples |
| --- | --- | --- | --- |
| pear | 梨, 梨子 | bowl | cereal bowl, 麦片碗, 装麦片的碗 |
| peach | 桃子 | mug | coffee mug, 喝咖啡的杯子 |
| muffin | 玛芬 | pastry | pretzel, 面包, 点心 |
| tomato | 番茄 | block | yoga block, 瑜伽砖 |
| fruit | 水果, pear or peach | snack | 零食, muffin or pastry |

Use one role per item. Separate clauses with commas. Relations are `left of`,
`right of`, `in front of` and `behind` in board coordinates. Use `leave right clear`
for a 6 cm strip. For example, `面包在梨左边，杯子在梨后方，右边留空`.
Unknown clauses are errors. `no_source`, `over_budget` and `infeasible`
return no partial placements. A bounded search that runs out of nodes
reports unknown feasibility. This small grammar has no automatic semantic
inference beyond these terms. See the [recorded trials](../../docs/validation/tabletop-experiments.md).

## Optional preview

Use an isolated Python 3.11 environment. Blender brings its own USD libraries.
The preview script imports the checked scene, applies the board's display color,
adds a ground plane, camera and two lights, then writes `preview.jpg` using Cycles.

```sh
python3.11 -m venv .preview-env
.preview-env/bin/python -m pip install 'bpy==4.5.15'
.preview-env/bin/python examples/daily_tabletop/render_preview.py ./daily-result
.preview-env/bin/python examples/daily_tabletop/render_preview.py ./breakfast-result
```

## Asset credits

[NVIDIA USDCraft Daily](https://huggingface.co/datasets/nvidia/USDCraft-Daily-10K)
supplies the fruit, tomato and muffin under the packages' Apache-2.0 declarations.
The cereal bowl, mug and pretzel come from [Physicl](https://huggingface.co/datasets/physicl/simready-assets).
Asset by Physicl (physicl.ai), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
SimScene localized dependencies, removed source physics from visual copies
and arranged and lit the scene. Preserve both Physicl notices and the source
declarations when sharing derivatives. Model files stay on the build host.
