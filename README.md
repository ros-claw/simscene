# SimScene

**Describe a scene. Find assets online. Build, simulate, and film it.**

SimScene gives AI agents an MCP server and reusable skills for discovering
assets, composing editable USD scenes, running NVIDIA Isaac Sim, and producing
videos from real simulation recordings. Agents can inspect images, measured
motion, and contacts to check and improve a scene.

**Published preview bundle** [v0.2.0-dev.2](https://github.com/ros-claw/simscene/releases/tag/v0.2.0-dev.2)
· [Supported asset sources](#supported-asset-sources)
· [Get started](#get-started)
· [Connect your agent](#connect-your-agent)
· [中文快速开始](docs/快速开始.md)
· [Examples](#examples)

![The multi-source kinetic gallery rendered in Isaac Sim](docs/media/kinetic-asset-gallery-preview.png)

[Kinetic gallery · 66s](docs/media/kinetic-asset-gallery-1080p30.mp4)
· [Whole-home chain reaction · 55s](docs/media/only-one-sugar-public-55s.mp4)
· [Three-arm sorting workshop](docs/media/precision-workshop-1080p30.mp4)

## What you can build

| Capability | What the agent can use |
| --- | --- |
| Find assets online | NVIDIA USD Search, a source-aware metadata catalog, previews, and Hugging Face repository discovery. |
| Acquire selected models | Download a chosen model and its dependencies into a bounded cache on the simulation host. |
| Compose editable scenes | Measured placement, explicit support regions, materials, lights, cameras, and parameterized recipes. |
| Run physical experiments | Isaac Sim jobs, native body/joint observations, contacts, and checks against a case fixed before the run. |
| Deliver simulation videos | Native camera capture, camera plans, editing, and mappings from output frames back to recorded runs. |
| Reuse successful work | Two agent skills, editable examples, persistent preparation jobs, and optional template-based generation. |

**You do not need to download a whole asset library to search it.** Catalog
search reads bounded metadata and keeps preview loading separate. After selection, the simulation
host downloads the required model, materials, and dependencies. A remote client
can receive images and results while those files remain on the GPU host.

## Supported asset sources

This table is generated from the
[source checkout's packaged registry](src/simscene/catalog/data/sources.yaml).
The published preview bundle uses the
[dev.2 registry](https://github.com/ros-claw/simscene/blob/v0.2.0-dev.2/src/simscene/catalog/data/sources.yaml).

<!-- asset-sources:start -->

| Source ID | State | Default | Formats |
| --- | --- | --- | --- |
| [nvidia-usd-search](https://search.simready.omniverse.nvidia.com) | enabled | yes | USD |
| [abo-glb](https://huggingface.co/datasets/codepawl/abo-glb) | enabled | yes | GLB |
| [gso-glb](https://huggingface.co/datasets/codepawl/scanned-objects-glb) | enabled | yes | GLB |
| [usdcraft](https://huggingface.co/datasets/nvidia/USDCraft-10K) | enabled | no | USD |
| [artvip](https://huggingface.co/datasets/X-Humanoid/ArtVIP) | audited | no | USD |
| [neoworld-10k](https://huggingface.co/datasets/Doxi-AI/NeoWorld-10K) | audited | no | USDZ |
| [polyhaven](https://polyhaven.com) | enabled | no | HDRI / material maps (selected IDs) |
| [simready-central](https://nvidia-simready-central.hf.space) | audited | no | USD locators (metadata only) |
| [projectsim-public](https://huggingface.co/datasets/projectsim/simready-assets) | audited | no | USD |
| [amara-spatial-10k](https://huggingface.co/datasets/ZeroOneCreative/amara-spatial-10k) | audited | no | GLB metadata only |
| [molmospaces-thor](https://huggingface.co/datasets/allenai/molmospaces) | audited | no | USD (eight THOR objects) |
| [usdcraft-daily](https://huggingface.co/datasets/nvidia/USDCraft-Daily-10K) | audited | no | USD (bilingual metadata, five visual props) |
| [physicl-simready](https://huggingface.co/datasets/physicl/simready-assets) | audited | no | USD (three visual props) |

<!-- asset-sources:end -->

Default sources participate in a search without a source filter. Select an
optional source explicitly. **Enabled** sources have a finite integration
example. **Audited** sources have a limited admission scope. Search,
preparation, and physical verification have separate evidence for each asset
and configuration.

The generated [full source list](docs/assets/SOURCES.md) documents access,
formats, licensing scope, and the recorded examples. See
[measured capabilities](docs/validation/catalog-capabilities.md) and
[adding a source](docs/assets/ADDING_A_SOURCE.md).

```bash
simscene catalog sources
simscene catalog refresh abo-glb
simscene catalog search 'notebook' --source abo-glb --limit 4
simscene catalog search 'cabinet' --source usdcraft --limit 4
simscene catalog refresh neoworld-10k
simscene catalog search 'microwave oven' --source neoworld-10k --limit 4
```

Use the pinned source installation below for NeoWorld, MolmoSpaces THOR,
Amara, the expanded ArtVIP selection, USDCraft Daily and Physicl.

**Try a visual scene on a CPU.** The [tabletop example](examples/daily_tabletop/README.md)
uses four objects, nine relative placement rules and a 6 cm clear strip.
Switch from fruit to breakfast with `--breakfast`. The script verifies the
exported bounds and textures. Both variants are static.

**Start with a sentence.** Try `simscene catalog tabletop 'muffin left of fruit, mug behind fruit'`.
The offline planner chooses among eight reviewed visual props by role, dimensions
and transfer budget. It returns pinned references, preview resources and a
proposed layout. See [two verified briefs and their renders](docs/validation/tabletop-experiments.md).

For physics, [reserve a loaded drawer's motion](docs/scene-layout.md#motion-envelopes-for-three-pinned-examples)
or [compare three rigid objects on a smaller worktop](docs/validation/worktop-transfer.md#repeat-a-matched-pair-on-a-different-rectangle).
Each experiment uses separate driven or supported runs and matched controls.

[![Cross-source breakfast with a pretzel, pear, cereal bowl and mug](docs/media/daily-breakfast.jpg)](examples/daily_tabletop/README.md)

CPU preview of the exported USD. Asset by Physicl (physicl.ai), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
Pear from NVIDIA USDCraft Daily. Visual copies have localized textures and source
physics removed. See [credits](OPEN_SOURCE_NOTICES.md) and the
[development review in Chinese](docs/validation/scene-modeling-review-20261212.md).

Hugging Face discovery finds **candidate repositories**; it does not automatically
register them or certify their models. NVIDIA USD Search and SimReady Central
are distinct services, not interchangeable names for an asset dataset. Neither
implies that every Hugging Face model is indexed or ready for physics.

### Optional generation

[Sand3D integration](docs/asset-generation.md) runs the shipped
`guide_plate_v1` and `open_receiver_v1` templates in a separately configured
environment. Generated assets enter the same preparation and physical-check
workflow. This is a generation backend, not another downloadable asset library;
it does not execute arbitrary code returned by search.

## Get started

### First delivery from the download bundle

Download the [Linux x86_64 / Python 3.10 dev.2 bundle](https://github.com/ros-claw/simscene/releases/tag/v0.2.0-dev.2) and follow the
[tagged one-object first delivery guide](https://github.com/ros-claw/simscene/blob/v0.2.0-dev.2/examples/first_delivery/README.md). The example
fetches one pinned GSO scan, drops it onto an editable worktop, verifies contact
and settling, and exports a four-second native video. See the
[integration results](docs/validation/integration-release-matrix.md) for the tested scope.

### 1. Install the pinned source and search metadata

Use Git and **Python 3.10+** with venv and pip. Install the source revision that
includes the expanded catalog. Run these commands in a new working directory.

```bash
python3 -m venv .venv
. .venv/bin/activate
git clone --filter=blob:none --no-checkout https://github.com/ros-claw/simscene.git simscene-src
git -C simscene-src sparse-checkout init --cone
git -C simscene-src sparse-checkout set src examples/daily_tabletop
git -C simscene-src checkout --detach 2d44f41fa7e560253379e5b94e85ba8840d8deb4
python -m pip install './simscene-src'

simscene catalog validate
simscene catalog sources
simscene catalog search 'side table chair book' --source molmospaces-thor --limit 4
simscene catalog search 'coffee mug' --source physicl-simready
simscene recipe list
```

MolmoSpaces THOR uses metadata shipped inside the Python package. NeoWorld
and Amara refresh bounded metadata indexes when explicitly selected. Use the
[`amara` extra and clean metadata smoke test](docs/packaging.md#install-the-pinned-source)
to try all three in isolated state. These metadata commands require neither
Isaac Sim nor model downloads.

### Optional CPU build from source

The sparse checkout above includes the server and the example scripts.
Run from the same directory and choose a fresh output path.

```bash
python -m pip install 'usd-core==26.5'
python simscene-src/examples/daily_tabletop/build.py ./breakfast-result --breakfast
```

Open `breakfast-result/tabletop-preview.usda` and read `checks.json` in the same
folder. Keep the full `tabletop.usda` layer and its local assets beside the preview.
The [optional preview](examples/daily_tabletop/README.md#optional-preview)
uses a separate Blender environment. For other roles see the [catalog guide](docs/asset-catalog.md).

For a narrower board, let the planner choose a fruit that fits. The first
command runs locally. The build retrieves the selected models.

```bash
brief='muffin left of fruit, coffee mug behind muffin, mug behind fruit'
simscene catalog tabletop "$brief" --width-m .19 --depth-m .26
python simscene-src/examples/daily_tabletop/build.py ./small-result --brief "$brief" --xy .19 .26
```

Read `small-result/selection.json` for the reason the pear was excluded.
See [supported terms](examples/daily_tabletop/README.md#choose-props-from-a-short-brief).

### 2. Configure the simulation host

| Operation | Additional requirements |
| --- | --- |
| Local USD inspection and scene export | Compatible host USD Python bindings. |
| Physical simulation and native rendering | A compatible NVIDIA Isaac Sim installation and GPU host. |
| Selected ABO/GSO GLB preparation | Configured Isaac asset converter, pinned Node.js decoder, and a successful `simscene asset probe`. |
| Native recording and video editing | Configured capture settings and FFmpeg/ffprobe with H.264 encoding and `zscale` support. |
| Sand3D generation | Its separate reviewed runtime; optional for all other workflows. |

The recorded catalog/preparation runtime is **Isaac Sim 6.2.0-rc.14**, OpenUSD
**0.25.11**, on Linux/RTX A6000. Other versions need their own compatibility
check; configuring a launcher path alone does not establish compatibility.

```bash
python -m pip install usd-core
simscene configure --isaac-python /absolute/path/to/isaac-sim/python.sh
simscene doctor
```

Install host USD bindings in the SimScene environment and verify compatibility
with your target runtime. Follow
[preparation setup](docs/asset-catalog.md#configure-the-preparation-runtime-explicitly)
to configure the decoder and probe the runtime before GLB physics.
`doctor` checks configuration; `asset probe` starts the preparation runtime and
records its capabilities.

The earlier preview also includes the
[cross-catalog gravity cell](examples/catalog_gravity_cell/README.md).
Its reproduction starts with a pinned ABO notebook and an NVIDIA table, then
checks fall, contact, and settling before expanding to several notebook
instances. The table uses a separate legacy acquisition route with an unresolved
individual license and explicit proxy limits; review the example before
acquiring its assets. Other selected-object evidence, including GSO, is listed
in the [capability matrix](docs/validation/catalog-capabilities.md).

For the existing native USD route:

```bash
simscene search 'industrial conveyor'
simscene inspect 'ASSET_URL_FROM_SEARCH'
simscene acquire 'ASSET_URL_FROM_SEARCH'
```

The default endpoint is NVIDIA USD Search; `USD_SEARCH_API_URL` selects another
compatible endpoint. Review the chosen asset's license and dependencies.
This legacy `search` command requests inline previews by default; use catalog
search for the metadata-only route. Downloaded models and textures are not
bundled with SimScene.

## Connect your agent

Run the MCP server from the installed environment:

```bash
simscene mcp
```

For a client that accepts an `mcpServers` configuration:

```json
{
  "mcpServers": {
    "simscene": {
      "command": "/absolute/path/to/simscene/.venv/bin/python",
      "args": ["-m", "simscene.cli", "mcp"]
    }
  }
}
```

| Client | Integration | Recorded public-preview evidence |
| --- | --- | --- |
| Codex | Portable package, matching skills, optional explicit MCP registration | The dev.2 release qualification covers the fixed GSO first delivery. The dev.1 preview recorded two authenticated tasks covering native video/physics and imported GLB preparation/physics. |
| Claude Code | Claude plugin layout and matching skills | Packaged stdio and host skill/MCP loading; no authenticated Claude model task claimed. |
| DeepSeek Harness | MCP overlay plus skill-directory configuration | Packaged stdio, overlay loading, and tool listing; no authenticated DeepSeek model task claimed. |
| Other MCP clients | Stdio configuration | Compatibility depends on the client; complete tasks need their own validation. |

See [packaging and client setup](docs/packaging.md) for the exact installation,
registration, environment-forwarding, and DeepSeek relocation steps, and
[dev.2 release qualification](https://github.com/ros-claw/simscene/releases/download/v0.2.0-dev.2/release-qualification.json)
for its scoped Codex result.

MCP registration and skill installation are separate steps. Install the matching
skills with the portable installer's project option, or use your client's skill
mechanism. Set runtime paths and decoder configuration in the environment that
actually launches the MCP server; an export in another terminal may not reach it.

The two skills divide the work:

- [build-scene](skills/build-scene/SKILL.md): select assets, prepare roles,
  compose a scene, run it, and inspect physical observations.
- [deliver-scene-video](skills/deliver-scene-video/SKILL.md): plan cameras,
  inspect native footage, and export a traceable film.

Start with the installed first-delivery example.

> Run the first_delivery example with the pinned GSO object and editable
> worktop. Check direct contact and settling, review the native video, and
> deliver the editable scene, checks, and video source map.

Then try a composition task:

> Build a small workshop with a conveyor and collection bins. Find suitable
> assets online, check their scale and dependencies, leave the working areas
> clear, and choose a camera that shows the handoff. Run the scene and improve
> it from the physical observations and images.

## Examples

The dev.3 source includes a [native NeoWorld drawer and payload pair](examples/neoworld_drawer/README.md)
and a [measured NeoWorld and MolmoSpaces showroom](examples/neoworld_showroom/README.md).

| Example | What it explores | Recipe and video |
| --- | --- | --- |
| Only one sugar cube | An editable whole-home chain reaction with a separate red-rope control | [Recipe](examples/whole_home_sugar/README.md) · [55s film](docs/media/only-one-sugar-public-55s.mp4) · [20s control](docs/media/red-rope-causal-comparison-20s.mp4) |
| Multi-source kinetic gallery | Several asset roles in one scene; scheduled cabinet motion is identified separately from the passive chain | [Recipe](examples/kinetic_asset_gallery/README.md) · [66s film](docs/media/kinetic-asset-gallery-1080p30.mp4) |
| Cross-catalog gravity cell | Selected asset preparation, physical checks, and reproducible inputs | [Recipe and checks](examples/catalog_gravity_cell/README.md) |
| Three-level chain reaction | A multi-level physical scene | [Recipe](examples/three_level_chain/README.md) · [Film](docs/media/chain-workshop-1080p30.mp4) |
| Precision sorting workshop | Incremental asset and camera layout for an existing compatible three-arm scene | [Incremental recipe](examples/precision_sorting_corner/README.md) · [Film](docs/media/precision-workshop-1080p30.mp4) |
| Maintenance workbench | Industrial asset composition | [Recipe](examples/maintenance_workbench/README.md) · [Film](docs/media/maintenance-workbench-1080p30.mp4) |

Examples retain selected asset references and editable operations. Acquire the
referenced files on your simulation host and check each new run against its
case. A previous example's pass is not reused as a new scene's physical verdict.

## Remote simulation

Run MCP on a GPU workstation and keep assets, USD files, and caches there.
Clients receive images, state, and video data. The experimental HTTP transport
can use an SSH tunnel; see the [remote guide](docs/快速开始.md#远程仿真).
A local tunnel has been tested; deployment between separate machines still
needs validation in the target environment.

## Validation and current limits

- Validation is tied to selected assets, preparation profiles, physical cases,
  and recorded environments. Source admission does not certify a whole dataset.
- The public imported-articulation profile admits a canonical two-link,
  single-DOF hinge/slider. Robot following and collision checks remain experimental.
- A successful worker exit, a prepared asset, and a verified physical result
  are separate outcomes. Native recording checks are also separate from visual review.
- No cross-task token or time advantage has been established. See the
  [measured evaluation and limitations](docs/validation/catalog-efficiency.md).

The [validation guide](docs/validation.md) and
[catalog capability matrix](docs/validation/catalog-capabilities.md) describe
the actual checks and their scope.

## Documentation and contributing

- [中文快速开始](docs/快速开始.md)
- [Catalog and asset preparation](docs/asset-catalog.md)
- [Full source registry](docs/assets/SOURCES.md) · [Add a source](docs/assets/ADDING_A_SOURCE.md)
- [Scene recipes](docs/scene-recipes.md) · [Optional generation](docs/asset-generation.md)
- [Cameras and video delivery](docs/视频交付.md)
- [Plugin packaging and installation](docs/packaging.md)
- [Repository contents and asset distribution](docs/开源发布说明.md)
- [Contributing](CONTRIBUTING.md)

## License

SimScene code is licensed under [Apache-2.0](LICENSE). Third-party assets retain
their own terms and attribution requirements; see [NOTICE](NOTICE),
[source notices](OPEN_SOURCE_NOTICES.md), and the per-source records.
