# Plugin packages

## Install the pinned source

Use Git and Python 3.10 or later with venv and pip. The commands below install
the catalog expansion from [one source commit](https://github.com/ros-claw/simscene/commit/2d44f41fa7e560253379e5b94e85ba8840d8deb4)
into a fresh virtual environment and keep its catalog, config, and caches in a
new directory. The `amara` extra supplies the Parquet reader.

```sh
WORK="$(mktemp -d)"
cd "$WORK"
python3 -m venv .venv
. .venv/bin/activate
git clone --filter=blob:none --no-checkout https://github.com/ros-claw/simscene.git simscene-src
git -C simscene-src sparse-checkout init --cone
git -C simscene-src sparse-checkout set src examples/daily_tabletop
git -C simscene-src checkout --detach 2d44f41fa7e560253379e5b94e85ba8840d8deb4
python -m pip install './simscene-src[amara]'

export XDG_CONFIG_HOME="$WORK/config"
export SIMSCENE_HOME="$WORK/state"
export SIMSCENE_CACHE="$WORK/source-cache"
export SIMSCENE_V2_CONFIG="$WORK/v2.json"
export SIMSCENE_CATALOG_DIRECTORY="$WORK/index"

simscene catalog validate
simscene catalog search 'side table chair book' --source molmospaces-thor --limit 4
simscene catalog refresh neoworld-10k
simscene catalog search 'microwave oven' --source neoworld-10k --limit 4
simscene catalog refresh amara-spatial-10k
simscene catalog search 'wooden study desk lamp' --source amara-spatial-10k --limit 5
simscene catalog search 'eket' --source artvip --limit 4
simscene catalog search '咖啡杯' --source physicl-simready
simscene catalog refresh usdcraft-daily
echo '{"required_capabilities":["reviewed_visual_prop"]}' > visual.json
simscene catalog search RIGID --source usdcraft-daily --filters visual.json
```

Physicl searches three packaged records locally. Daily reads an 8,000-row CSV
and the last command selects the five reviewed visual objects. For a selected
CPU build see the [tabletop example](../examples/daily_tabletop/README.md).
The wheel includes eight small rendered JPEGs. The local MCP resource
`simscene://catalog/tabletop/{role}` returns one on request. The portable
build also carries the matched worktop runner, three input locks and the
[loaded drawer clearance trial](../examples/neoworld_drawer/README.md#add-a-nearby-obstacle).
The example scripts ship in the checkout and plugin layouts. A wheel installs
the server and source metadata.

MolmoSpaces THOR searches the packaged eight-object projection. The other
refreshes retrieve public metadata and report 1,324 NeoWorld entries and
10,071 Amara entries at this revision. The ArtVIP query reads the registered
object trees. The Amara results are search-only.
This smoke test requires internet access to install dependencies and refresh
indexes. It runs without Isaac Sim, a GPU, or a model cache.

## Install the published preview

The [v0.2.0-dev.2 preview](https://github.com/ros-claw/simscene/releases/tag/v0.2.0-dev.2) provides
the Python wheel `0.2.0.dev2`, a Linux x86_64/Python 3.10 client bundle,
checksums, and build provenance from
[its tagged source](https://github.com/ros-claw/simscene/tree/v0.2.0-dev.2).
The builder maps the Python development suffix to plugin version `0.2.0-dev.2`.
Use a matching Python for the bundle.
Compatible platforms can install the wheel or build their own bundle.
Models and SDKs are acquired separately.

For an end-to-end install from the download bundle, follow
[the tagged GSO first delivery guide](https://github.com/ros-claw/simscene/blob/v0.2.0-dev.2/examples/first_delivery/README.md).
It uses a fresh cache and a pinned simulation profile documented in the
[dev.2 qualification record](https://github.com/ros-claw/simscene/releases/download/v0.2.0-dev.2/release-qualification.json).
The expanded registry above belongs to the pinned source installation.

To install the dev.2 wheel from the release downloads, use an empty
environment.

```sh
python3 -m venv /absolute/path/to/new-venv
/absolute/path/to/new-venv/bin/python -m pip install /absolute/path/to/downloads/rosclaw_simscene-0.2.0.dev2-py3-none-any.whl
```

The wheel installs base Python dependencies. Install compatible host USD
bindings for USD inspection and export. The base metadata catalog and
package resources are available before configuring optional GLB decoding,
generation, or Isaac Sim.

The [v0.2.0-dev.1 notes](releases/v0.2.0-dev.1.md) describe the earlier
relocation template and two authenticated Codex tasks. That release's
[qualification record](../examples/catalog_benchmark/results/release-qualification.json)
covers native video and physical checks, and real GLB preparation followed by a
separate physical run.

## Build and relocate client packages

The builder preserves three layouts: portable Agent Plugins, Claude Code, and a
DeepSeek Harness overlay. Each includes the wheel's Python code, catalog source
registry, preparation decoder lock metadata, recipe registry, generation templates,
worker entry points, both project skills, and the MCP dependency closure. Third
party distributions retain their license metadata. Isaac Sim, USD (`pxr`), Node
and its optional decoder installation, Sand3D and its separate runtime, models,
asset caches, user settings, and credentials are configured outside the package.
The decoder's small lock files describe the optional toolchain; they do not install it.

Both build paths first build the same local wheel with the active interpreter.
Install the build prerequisites (`setuptools>=61`, `wheel`, `packaging>=23`) and use
a new output directory:

```sh
python3 plugins/build.py --output /absolute/path/to/new-dist
python3 plugins/build.py --output /absolute/path/to/another-dist --use-installed-deps
```

The first command resolves MCP dependencies with pip. The second copies and
validates their already installed dependency closure, then installs the local
SimScene wheel with `--no-deps --no-index`. It makes no dependency downloads;
build prerequisites must already exist. Both refuse an existing destination,
check resources and Pillow in a fresh interpreter, and retain the own-project
wheel under `wheels/`. Each client tree has `server/dependency-lock.json` and
`server/build-info.json` with versions, build mode, and wheel SHA256. These are
platform/Python-specific bundles, not universal offline runtime distributions.
The build record also identifies the full Git commit and whether the checkout
was clean. A clean build verifies its wheel source snapshot against the Git
tree; dirty or non-Git builds explicitly record that state. Query the running
MCP resource `simscene://runtime/identity` for the loaded module, worker and
build record, and compare the wheel digest with the actual wheel. Two builds
with the same version string can contain different code. Isaac, layout and
optional generator environments are distinct runtimes and need their own
identity checks.

To copy portable files and matching skills into a new project installation:

```sh
python3 /absolute/path/to/new-dist/portable/simscene/install.py \
  --destination /absolute/path/to/installed/simscene-v2 \
  --project /absolute/path/to/existing-project
```

Registration is a separate explicit option. A distinct name supports parallel
installation without replacing an existing `simscene` registration:

```sh
python3 /absolute/path/to/new-dist/portable/simscene/install.py \
  --destination /absolute/path/to/another-installed/simscene-v2 \
  --register-codex --mcp-name simscene-v2 \
  --isaac-python /absolute/path/to/isaac-sim/python.sh
```

The installer refuses existing package destinations, project skills, symlinks,
and a registration with the requested name. It copies the skills' matching
`.simscene-plugin-root` marker, invokes the client's `mcp add`, and verifies that
name, executable, arguments, and requested Isaac environment value by readback.
It does not rewrite the whole client configuration. A readback failure is
reported as uncertain registration, while copied package files remain available
for inspection. Omit `--register-codex` for files-only installation; no global
client configuration changes during the ordinary build or files-only install.

Some clients filter server environment variables. Configure the desired
`SIMSCENE_ISAAC_PYTHON`, `SIMSCENE_HOME`, `SIMSCENE_CACHE`, and `SIMSCENE_V2_CONFIG`
in that client's server environment. Runtime data and source/prepared caches
must remain outside the installed package. Generation and GLB decoding require
separately admitted runtime/toolchain configurations; a cached prepared asset
does not reuse a prior physics verdict for a new scene.

If your host needs a proxy, a client may filter its environment before starting
MCP. For Codex, explicitly forward the existing variable names in that server's
configuration; do not copy proxy credentials into a public configuration:

```toml
[mcp_servers.simscene]
env_vars = ["http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY", "all_proxy", "no_proxy"]
```

The evaluator forwards these names to both packages. On the tested host, this
resolved a case where a direct metadata request worked while the MCP request
timed out. Other clients need their corresponding environment-forwarding setup.

The dev2 DeepSeek package includes an overlay generator. Move or
extract the package to its final location, then run these commands with the
local Python version that matches the package.

```sh
cd "/absolute/path/to/deepseek/simscene"
python3 deepseek_patch.py
dsh web --patch "$(pwd)/cordis.patch.yml"
```

The generator uses the package's vendored YAML library and records the selected
local interpreter, launcher and working directory. After another move, use
`python3 deepseek_patch.py --output cordis-local.patch.yml` to write a fresh
overlay at an unused path, then pass that path to `dsh web --patch`. Use
`--python /path/to/python` to select a different interpreter for the server.

Add the package's `skills` directory to the host's existing skill directories,
or install project skills separately. The overlay adds an MCP client; it does
not install a skill or replace a host profile.

| Client | Evidence boundary |
| --- | --- |
| Portable/Codex | The dev2 bundle supports packaged stdio, resources and isolated registration. The fixed GSO first delivery has its own Codex release qualification. Two earlier authenticated tasks are recorded in the dev1 qualification. |
| Claude Code | Packaged stdio is tested. Existing host evidence covers skill/MCP loading; no authenticated Claude model task is claimed. |
| DeepSeek Harness | Packaged stdio is tested with an overlay generated after relocation. Existing host evidence covers overlay loading and ListTools; no authenticated DeepSeek model task is claimed. |

`tests/agent/test_package.py` clears `PYTHONPATH`, changes working directory, and
uses a new virtual environment without host site-packages for resources, cached
catalog search, and explicit missing-optional-runtime behavior. Its host-Python
checks also exercise primitive USD export when USD bindings are installed.
Final candidate builds and acceptance records are kept outside the checkout;
client loading, model tool use, and actual simulation remain separate evidence
levels. Earlier development evidence does not certify a later source snapshot.
