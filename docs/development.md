# Development

Users install with the one line in [Install](install.md). To work on the code, clone it and
install it editable in a Python 3.10 to 3.13 environment of your own:

```bash
git clone https://github.com/BryannGan/MIROS.git && cd MIROS
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\Activate.ps1
pip install -e ".[dev]"                                 # MIROS, the 0D solver, the window, pytest
miros install onedsolver                                # the 1D solver, for the integration tests
python -m pytest tests/unit -q                          # a few seconds, no solvers needed
QT_QPA_PLATFORM=offscreen python -m pytest tests -q     # unit and integration, about 2 min with both solvers
```

The extras: `.[gui]` the window, `.[seg]` SeqSeg with nnU-Net and torch (`miros install seqseg`
then adds a CUDA torch where an NVIDIA GPU is found, and the weights), `.[all]` both, `.[dev]`
the window plus pytest. The installers in the repository root (`install.sh`, `install.ps1`)
take `MIROS_SOURCE`, a URL or path to install from, which is how
`.github/workflows/installer.yml` tests a branch.

The integration tests that solve skip without the 0D solver (`svzerod`) or `OneDSolver`; one that is installed
but cannot load is an error, not a skip. `tests/manual/` holds
checks that need a window or a real segmentation and are run by hand; see its README.

## Continuous integration

`.github/workflows/ci.yml` runs on every push to `main` and every pull request: Ubuntu, macOS
and Windows on Python 3.10 and 3.13 (3.11 and 3.12 on Ubuntu), each installing `.[dev]` (which
brings the 0D solver), fetching OneDSolver with `miros install onedsolver`, and running the unit
tests with the window offscreen, the integration tests with real 0D and 1D solves, and the
command line from the example surface to the 0D model. `.github/workflows/installer.yml` runs
the one-line installers themselves on the three operating systems, from the commit under test,
then the example from a fresh shell; it downloads about 3 GB per OS, so it runs only when the
installers, `pyproject.toml`, `miros/install.py` or `miros/models.py` change.

## Validation

`tests/integration/test_centerlines_vs_simvascular.py` gates the centerline backend against
SimVascular's output on the example (`miros/examples/aorta/reference`): the same branches and
junctions, path lengths within 3 %, end-of-branch areas equal to the cap areas, and a 0D model
that reproduces SimVascular's flow splits within one percentage point with identical boundary
conditions (measured: 0.4).

## Pieces by hand

For a machine the installer does not cover. MIROS finds OneDSolver in `~/.miros/bin`, then
`MIROS_ONEDSOLVER`, then `PATH`, then SimVascular's install folders, so either of these works:

- SimVascular's installers on [SimTK](https://simtk.org/frs/?group_id=188), which install under
  `/usr/local/sv/oneDSolver/<date>/bin` or `C:\Program Files\SimVascular\svOneDSolver`.
- A build from source with CMake and a C++ compiler:

  ```bash
  git clone https://github.com/SimVascular/svOneDSolver.git
  cmake -S svOneDSolver -B svOneDSolver/build -DCMAKE_BUILD_TYPE=Release -DENABLE_UNIT_TEST=OFF
  cmake --build svOneDSolver/build --config Release --parallel
  ```

The prebuilt executables come from `.github/workflows/build-solvers.yml`, run by hand from the
Actions tab, which attaches them to the `solvers` release. The 0D solver is `svzerod` on PyPI;
on a Python version PyPI has no wheel for, `miros install svzerod` builds it from source.

| Variable | Meaning |
|---|---|
| `MIROS_HOME` | where `miros install` and `miros models` put things (default `~/.miros`: `bin/`, `models/`) |
| `MIROS_MODELS_DIR` | the SeqSeg weights alone (default `MIROS_HOME/models`) |
| `MIROS_ONEDSOLVER` | path to an OneDSolver executable |
| `QT_QPA_PLATFORM=offscreen` | run the window's tests without a display |

## Layout and conventions

[CLAUDE.md](../CLAUDE.md) is the one-page map of the package and its rules;
[HANDOFF.md](../HANDOFF.md) the long version: every stage, the geometry, the facts about SeqSeg
that were expensive to learn, the known defects, and the backlog. The rules that matter most:

- No SimVascular, vmtk or conda-only dependencies; everything installs with pip on all three
  operating systems, Python 3.10 to 3.13.
- Outlet caps map to 0D vessels only through the 0D JSON, never by name or sort order.
- Units: geometry in cm, flow in mL/s, pressure in dyn/cm² internally and mmHg at every
  user-facing point.
- Every file format has one reader and writer in `miros/io`; every subprocess goes through
  `miros/io/process.py`.
- Text files are read as UTF-8 and written with `\n`.

## Adding a stage

Write `inputs(case)`, `outputs(case)`, `run(case)` and optionally `enabled(case)` in a module
under `miros/stages/`, and register it in `miros/stages/__init__.py` in pipeline order. The
manifest hashes what `inputs` returns, so the stage is re-run exactly when those change.
