# Online catalog and prepared assets

The original V2 preview added six MCP tools: `catalog_search`, `asset_plan`,
`asset_prepare`, `catalog_discover`, `scene_compile_recipe` and `asset_generate`.
The original 46 tools retain their interfaces. Source availability, static preparation, and successful
physical execution are separate results.
This later development branch also adds the optional `scene_plan_layout` tool;
see [automatic layout](scene-layout.md) for its setup and limits.

## Select a source and search metadata

```bash
simscene catalog sources
simscene catalog validate
simscene catalog refresh abo-glb
simscene catalog search 'notebook' --source abo-glb --limit 8
simscene catalog search 'industrial workbench' --source nvidia-usd-search
```

Experimental sources require explicit selection until their integration gates
are accepted. The first ABO search retrieves its bounded pinned metadata index;
`refresh` explicitly refreshes that index. Neither downloads its model library.
Search returns bounded summaries and links to detailed records. The
NVIDIA adapter requests no inline previews. Opening a preview is a separate
operation. Search service failures are reported as unavailable/partial results.
A cold index that exceeds the interactive search deadline reports `timeout`.
On current source builds, a supported cold source includes a recovery hint
for the `catalog_refresh` MCP tool. Call it with
`{"source_id": "abo-glb"}`, then repeat the search. The CLI equivalent is
`simscene catalog refresh abo-glb`. The completed refresh installs the
pinned metadata index as a single transaction.

Current source builds give explicit refresh a 60-second download and parsing
budget. Interactive searches default to 12 seconds. Host settings can set
`refresh_deadline_seconds` and `search_deadline_seconds` in the V2 JSON
configuration. For example, with the released dev2 build, a slow cold ABO
connection can use `{"search_deadline_seconds": 45}` in the file pointed to
by `SIMSCENE_V2_CONFIG`. The recorded cold worktop run completed that query
within this budget.

Cursor pages retain the original query's cost under
`budgets.metadata_bytes`; use `budgets.request_metadata_bytes` and
`request_preview_bytes` for per-call transfer accounting. Cached cursor pages
make no network requests.

USDCraft is enabled but not selected by default. To find candidates whose
manifest declares one rotational joint, call `catalog_search` with:

```json
{
  "query": "cabinet",
  "filters": {
    "source_ids": ["usdcraft"],
    "required_capabilities": ["declared_single_joint", "declared_rotational_joint"]
  },
  "limit": 8
}
```

Use `declared_translational_joint` to search for a declared prismatic joint.
The rotational filter includes both `revolute` and `continuous`; a continuous
joint does not establish finite limits. All requested capabilities must match.
These filters describe the source's joint-type labels and joint count, not the
number of independent DOFs, an openable object, or a runtime-verified asset.
Unknown types, malformed lists, and conflicting type/count/physics declarations
remain unknown and do not satisfy these requirements, even with
`allow_unknown_constraints`. The pinned manifest itself contains such conflicts.

The linked detailed record retains the original row, declared `part_count`,
`joint_count`, parsed `joint_types` and `has_textures` facts. Search returns
compact summaries; retrieving an asset and discovering its dependency closure
remain separate. An old USDCraft index projection refreshes the pinned manifest
on the next search; it does not download models, and old query cursors may need
to be restarted. Planning against a stale index asks for a search or refresh
first. Restart older SimScene servers sharing that index after upgrading; they
may still present their previous projection. Preparation still inspects the selected native USD and rejects
unsupported graphs or physics.

For selected sources with two actual independent scalar joints, the experimental
`articulated_prop_v2` profile preserves a native three-link tree, its collision
geometry and finite limits. Static source declarations are not enough to prove
independence: the worker also checks the actual PhysX joint-to-DOF mapping, and
the dedicated verifier compares native readings with recorded link frames.
Coupled, geared, mimic and tendon mechanisms, arbitrary link counts, and
unsupported drives remain outside this profile unless the preparation recipe explicitly replaces them with neutral finite drives and records the original values. The reproducible
[two-drawer example](../examples/usdcraft_two_drawer/README.md) demonstrates two
prismatic axes; two-hinge and mixed-axis models need their own runtime tests.

ArtVIP is an explicitly selected, experimental source. The registry lists three
curated object directories at one pinned revision, covering `door002`, the EKET
35 cm cabinet with door, and `microwave_1`.

```bash
simscene catalog search 'door002' --source artvip
simscene catalog search 'eket' --source artvip
simscene catalog search 'microwave' --source artvip
```

The first search reads the three registered Hugging Face object trees at the
fixed revision. It downloads only metadata. Each root USD must have an
unambiguous path and LFS SHA-256. Its size
is known, but the total dependency size is unknown until acquisition. A plan
can be ready to fetch while the physical profile remains unverified. Selected
preparation retrieves and checks the USD dependency closure under the normal
transfer budgets; it does not download the repository. In one cold acquisition
this particular root and its three dependencies totaled 68,676 bytes.

The [pinned ArtVIP dataset card](https://huggingface.co/datasets/X-Humanoid/ArtVIP/blob/d22f2095bc9db29fdd4b60f4a3c4f8177e1f5e9e/README.md)
declares Apache-2.0. The record retains the card URL and its SHA-256; a separate
per-object license notice was not established, and an unreviewed revision does
not inherit this declaration. Preserve attribution and applicable notices. The
chosen door's native USD has one revolute joint and a world fixed joint, but its
rigid links lack explicit masses and its native drive uses acceleration with
unbounded effort. Its seven colliders have source physics-material densities of
700 or 7,900 kg/m³. The original source is therefore not admitted by the
preserving single-joint profile. The opt-in `repair_explicit` recipe for this
particular door adds experimental body masses and neutralizes the unsupported
drive **in a derived package**; its body masses override those original material
density contributions. It lists each affected collider, material and density.
The original source closure remains unchanged in the package. This is an
experiment, not a measurement of the manufactured object or a preservation of
its original drive behavior. See the [door example](../examples/artvip_door/README.md).
The EKET cabinet has its own selected preparation and matched articulated
trial. Its 615,247-byte closure resolved locally, and the repaired native hinge
passed scheduled open and return checks with a stationary no-command control.
The [EKET evidence](validation/artvip-eket-evidence.json) records its exact
source and assumptions. `microwave_1` has a pinned metadata entry only.
Neither dataset membership nor a metadata result establishes a compatible
profile, successful simulation, or physical behavior for other objects.

### NeoWorld USDZ packages

```bash
simscene catalog refresh neoworld-10k
simscene catalog search 'microwave oven' --source neoworld-10k --limit 5
```

The opt-in provider reads the pinned NeoWorld manifest with 1,324 entries.
Resolving a selection reads the two selected articulation and physics sidecars.
Acquisition records their hashes, the selected `object.usdz`, and the source's
license and attribution. Preparation admits a bounded local USDZ closure,
checks its authored asset references and keeps the original archive. The
derived USD references local textures. A source record's joint descriptions
and estimated scale remain declarations until the native graph is inspected
and the resulting mechanism is exercised.

The experimental `repair_explicit` policy can record finite neutral drives
for unsupported native drives. A full-turn native revolute joint may declare a
reduced test interval in `native_physics_repairs.revolute_test_ranges_deg`.
The manifest records both intervals and replays the change from the immutable
archive. Coupled mimic joints are blocked for both articulated profiles.

Three [selected mechanism pairs](validation/neoworld-mechanisms-evidence.json)
passed Isaac Sim checks: a drawer carrying an independent rigid box, a scissors
hinge opening and returning, and a microwave door and selector moving in
separate phases. Each has a matched control. The initial three mechanical trials were camera-free. The
[drawer delivery example](../examples/neoworld_drawer/README.md) adds a native
camera workflow, matched payload checks and a source-mapped export.

An explicit NeoWorld joint filter can first inspect compact metadata for reviewed
objects, then read selected sidecars for up to three more text candidates within
its optional enrichment deadline. A supported declared joint can match a filter
while the preparation profile remains unverified. Warm plain text searches use
the local index. For a proposed box, the fixed drawer example can check its
closed-pose fit and the full slider envelope using the measured geometry.

### MolmoSpaces THOR domestic objects

```bash
simscene catalog search 'side table chair book' --source molmospaces-thor --limit 8
```

The opt-in catalog ships a curated projection of eight Ai2 THOR objects at the
pinned Isaac data revision. Search uses the local projection. The download
estimate covers the compressed source archive: three examples have one object,
and five share a category archive. The host requests the exact byte range from
the pinned Hugging Face shard, requires an HTTP 206 response matching that range,
and checks the archive digest before bounded decompression. Cold acquisition
requires the `zstd` executable. Plans report the cold staging estimate and
indicate when only an existing source cache can fit the configured budget. The selected
USD and local textures are retained with their attribution.

The eight selected objects admit the explicit visual-only profile. The selected
`Side_Table_313_1` also admits a measured `static_fixture_v1` tabletop proxy
with a declared support region. The original USD remains in the prepared package,
including its authored collision and joint data.
The [eight-object evidence](validation/molmo-thor-evidence.json) records visual
bounds, dependencies, and the inspected native colliders. The checked scope
covers these THOR entries. Objaverse models and full scenes remain future work.

### Amara lightweight catalog

Install the optional Parquet reader into the Python environment that runs
SimScene, for example from a source checkout.

```bash
python -m pip install '.[amara]'
simscene catalog refresh amara-spatial-10k
simscene catalog search 'wooden study desk lamp' --source amara-spatial-10k --limit 5
```

Only the two pinned Parquet metadata indexes are transferred. Together they
are 6,038,986 bytes and join on 10,071 unique object IDs. Warm searches read the
local index. Descriptions, categories and generated geometry estimates are
available in the detail record. The provider keeps generated scale out of
measured, metre-based search filters because the source includes extreme
scale estimates. Amara entries report search-only availability. Portable MCP installations use
the same catalog code. Install the Parquet reader into
the MCP launcher's Python if that environment will refresh Amara.

ABO is a community conversion of Amazon Berkeley Objects; preserve its source
identity and CC-BY notices. NVIDIA search indexes upstream libraries with
different terms: an asset's license can remain unknown even when search works.
A blocked plan explains unresolved licensing, access, codec, or budget facts.
Do not treat the registry as a redistribution grant.

## USDCraft Daily and Physicl on a CPU

Both sources are optional on the dev.3 source checkout. The Daily adapter
indexes 8,000 rows at the [pinned manifest](https://huggingface.co/datasets/nvidia/USDCraft-Daily-10K/blob/132c66e15cc7dec16ee327d0db312d591319ec33/manifest.csv).
The [Physicl selection](../src/simscene/catalog/data/physicl.yaml) contains
three local metadata entries. Searches of that projection use no network.

```sh
simscene catalog refresh usdcraft-daily
simscene catalog search '桃子' --source usdcraft-daily
simscene catalog search '麦片碗' --source physicl-simready
echo '{"required_capabilities":["reviewed_visual_prop"]}' > visual.json
simscene catalog search RIGID --source usdcraft-daily --filters visual.json
```

The last query finds the five reviewed Daily packages. A search for a
broader class can include metadata-only entries with `visual_preparation=false`.
Daily supports `declared_single_rigid`, `declared_surface_deformable`,
`declared_volume_deformable` and `declared_rod` as source declarations.
A single rigid selection has one part, one declared rigid body and zero joints.
All simulation verdicts remain separate.

For the eight selected objects only, install `usd-core==26.5` in the server
environment. Supply `visual_prop_v1` with
`{"source_physics_policy":"replace_visual_only","proxy_tolerance_m":0.001}`.
Use the original scale. The host checks the pinned package descriptor,
individual file hashes, byte budget and license metadata. Preparation keeps
the source closure, removes physics from the visual copy and localizes textures.
Keep both Physicl notices and indicate changes when sharing. See
[credits](../OPEN_SOURCE_NOTICES.md) and [two worked layouts](../examples/daily_tabletop/README.md).
The rest of the preparation profiles keep their existing runtime requirements.

## Configure the preparation runtime explicitly

The verified GLB pipeline uses Isaac Sim's asset converter and an isolated
meshopt predecoder. It does not install packages during search or conversion.
The current pinned predecoder requires Node.js `22.23.2` and npm. Its lock and
module hashes are checked, including transitive packages.

```bash
simscene configure --isaac-python /path/to/isaac-sim/python.sh
simscene asset setup-decoder --output "$PWD/.simscene-converter"
export SIMSCENE_GLTF_TRANSFORM_PREFIX="$PWD/.simscene-converter"
simscene asset probe
```

Setup uses `npm ci --ignore-scripts` in a new directory. Failures retain their
logs and partial installation; use another empty directory when retrying.
`asset probe` explicitly starts a queued SDK application, observes its actual
converter/USD versions, and saves a local capability record. It takes no
physics steps. Planning subsequently reads that record without starting Isaac.
Changing the toolchain invalidates old plans. The current converter policy is
verified against Isaac Sim `6.2.0-rc.14`, USD `0.25.11`, and asset converter
`6.1.0`; other installations need their own compatible policy verification.

The simulation host needs USD Python bindings for scene export and dependency
inspection. The client can run remotely and receive images, state, and video;
model files and conversion tools reside on the simulation host.

## Freeze the selection and physical assumptions

Save an exact `ref` returned by search as `selected.json`. Hugging Face
selections require a complete 40-character commit SHA. For example, a rigid
recipe can be saved as `rigid.json`:

```json
{
  "source_physics_policy": "reject_if_physics",
  "scale_mode": "fit_longest",
  "target_longest_extent_m": 0.15,
  "mass_kg": 0.12,
  "mass_note": "Experimental 150 mm prop; not manufacturer mass or dimensions",
  "proxy_tolerance_m": 0.002
}
```

```bash
simscene asset plan --ref selected.json --profile rigid_prop_v1 \
  --parameters rigid.json --budget-bytes 16777216
simscene asset prepare PLAN_ID --request-id first-local-prop
simscene asset status PREPARATION_JOB_ID
simscene wait --job PREPARATION_JOB_ID --receipt prepare-completed.json
```

Planning freezes source metadata, profile parameters, observed target,
converter policy, and separate transfer/unpacking/staging budgets. Unknown
dependency sizes remain unknown. Preparation retrieves only the selected model
and its closure. Missing dependencies cannot qualify as complete. Failed
requests retain their consumed transfer bytes. Repair publishes a new package
while reusing verified files and preserving the old package.

For an explicitly repaired native articulation, the recipe must identify every
missing body mass and any incompatible drive to neutralize. A new body mass
must also explicitly identify each effective source physics-material density it
overrides. Authored descendant mass or density, inherited body density, unsafe
units and unsupported graph structures are rejected instead of silently
overridden. Reports and run readbacks link these assumptions to the prepared
manifest. Scene validation checks the file closure and recorded attribution;
scene export and execution additionally replay the source graph and compare its
collider geometry, transforms, joint attributes and physics materials. This
checks consistency with the pinned package, not the authenticity of a
caller-supplied pin.

Reusing a request ID returns its original job, including a failed job. Use a
new request ID for a deliberate retry. Jobs persist independently of the MCP
process. An uncertain interrupted launch is reported without automatically
launching another process. Cancellation remains pending until a safe checkpoint
or confirmed converter termination.

## Use the prepared package and verify physics

A completed job returns `root`, `manifest_path`, `manifest_sha256`, bounds,
local body mappings, and `runtime_validation.status = not_run`. A cache hit
reuses preparation; it does not reuse a physical acceptance verdict.

Use the returned paths in an ordinary scene object:

```json
{
  "kind": "asset",
  "asset_path": "/simulation-host/package/main.usda",
  "asset_binding": {
    "manifest_path": "/simulation-host/package/manifest.json",
    "manifest_sha256": "COPY_THE_RETURNED_SHA256"
  },
  "dynamic": true,
  "position": [0, 0, 0.25]
}
```

The rigid body is inside the imported instance, commonly
`/World/OBJECT_ID/Asset/Body`. Scene export resolves the actual body, visual,
and collider paths; observations and contacts use those mappings. The wrapper
is not a second rigid body. Bound objects reject overrides that would invalidate
their prepared identity; change the recipe and prepare again instead.

Profiles support passive visual props, measured static fixtures, single convex
rigid props, admitted native single-DOF articulations, explicit open-container
proxies and light-only HDRI packages. Concave shapes can be rejected. Convex hulls
are checked with disclosed surface sampling and absolute/relative error caps;
this is a measured admission test, not proof of exact geometry. Mass, friction,
and restitution are experimental assumptions. Animated, skinned, articulated,
and arbitrary codec inputs are not silently converted into rigid props. Native
articulations use their own preserving profile; containers require an explicit
measured opening and wall/floor proxy. See the [native role guide](../skills/build-scene/references/native-assets.md)
and [selected runtime evidence](validation/catalog-capabilities.md).

For a gravity/contact test, freeze a `simscene.rigid_asset_smoke.v1` case before
starting the simulation. It checks complete observations, the actual body,
specified contacts, full bounds containment, and two seconds of settling.
Optional `required_contact_actors` requires direct contacts with each listed
ramp, baffle, or receiver. Removing a required collider should change the
physical result. `simscene verify --run RUN_DIRECTORY` reads the evidence and
does not control or repair the scene.

Runs snapshot complete prepared packages and pin their manifests and runtime
material dependencies. USD references are relative inside each package.
Source-cache eviction therefore cannot break a frozen prepared snapshot.
Keep source attribution and asset terms with redistributed projects; code
licensing does not transfer to downloaded models.

## Budgets and configuration

V2 settings live in `~/.config/simscene/v2.json`, or the file selected by
`SIMSCENE_V2_CONFIG`. Legacy settings remain compatible. Defaults include:

| Budget | Default |
|---|---:|
| Search summaries | 8 items, maximum 20; 12 KiB page |
| Providers / search deadline | 3 / 12 seconds |
| Metadata index | 32 MiB |
| Selected asset transfer | 1 GiB |
| Scene transfer budget for orchestration | 2 GiB |
| Unpacked / staging | 4 GiB each |
| Prepared cache capacity | 4 GiB |

Cache capacity is independent of network/staging limits. Scene orchestration
must subtract actual bytes from each serial acquisition, including failures;
preparation has no scene ID and does not invent a scene-wide account. Large
file inventories and traces stay in linked manifests and job records.

Catalog records distinguish declared, inspected, and runtime-verified facts.
Neither a dataset name nor the number of research candidates establishes
integration support. Cross-task token or speed gains require comparable real
usage measurements.
