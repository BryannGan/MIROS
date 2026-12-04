# Troubleshooting

`miros doctor` first. It lists every Python package, finds `OneDSolver`, and shows the downloaded
models.

| You see | It means | Do |
|---|---|---|
| `miros: command not found` | this terminal was open before the install | open a new terminal; the installer put `miros` in `~/.local/bin` |
| `svzerod │ MISSING` or `BROKEN` | the 0D solver is missing or cannot load | run the installer again |
| `miros install all` ends with `FAILED` lines | those pieces did not install; the others did | run the installer again; a dropped download is the usual cause |
| `WARNING OneDSolver not found` | no 1D solver | run the installer again; without it, `simulation.run_1d: false` still gives the 0D results |
| `no prebuilt OneDSolver for …` | this machine has no prebuilt 1D solver | the 0D results still work; for 1D see [Development](development.md#pieces-by-hand) |
| `could not download OneDSolver…` | no network, or a proxy in the way | check the network and run the installer again |
| `the MIROS window needs the GUI extra` | the window's packages are missing | run the installer again |
| `Could not load the Qt platform plugin "xcb"` (Linux) | Qt needs a system library | `sudo apt install libxcb-cursor0` (Fedora: `sudo dnf install xcb-util-cursor`) |
| `model 'aorta_ct' is not downloaded yet` | no weights | `miros models download aorta_ct` |
| `segmentation.seeds is empty` | a case created from an image has no seeds yet | place them on the Segment step, or add `{point, direction, radius}` entries |
| `the SeqSeg config 'global' is missing ADD_RADIUS` | SeqSeg 2.1 ships an incomplete config | leave `config_name` empty, or pick `global_aorta` / `global_coro` |
| `SeqSeg failed (exit -9)` | the system killed SeqSeg, almost always for memory | shorter trace, or `extract_centerline: false`; see `dmesg` on Linux |
| `Surface has no boundary loops` | the surface is closed | open it: cuts under `model.outlets`, the Outlets step, or clip it elsewhere |
| `outlet … is not connected to the inlet inside the vessel` | the segmentation sealed that branch off: its wall touches the parent vessel but the lumens do not join, typical of a vessel only a few voxels wide | untick it on the Outlets step and run again; without the window, set `"use": false` for it in `work/outlets_proposed.json` (or under `model.outlets` once the cuts are saved in `case.yaml`) |
| `flow_split names … are not outlets` | the names in `case.yaml` do not match the caps | `miros show caps DIR` lists them |
| `flow_split is missing outlet(s)` | every outlet needs a share | add them; they must sum to 100 |
| `outlet planes could not be matched` | (old versions) more cuts than caps | update MIROS; caps and cuts are now matched by proximity |
| `the run failed; see the log` (window) | a stage raised | the Run step's log has the traceback; the earlier stages stay fresh |
| `run stopped` | you pressed Stop, or Ctrl-C | Run again resumes at that stage |
| the window is wider than the screen | an old version | update MIROS |
| `QOpenGLWidget is not supported on this platform` | Qt has no GL context, for example over a remote desktop | the 3D view needs a display with OpenGL; the command line does not |

Two limits of the tuner are reported rather than hidden; see [Tuning](tuning.md): the inlet
pulse pressure has a floor set by the waveform and the vessels, and outlet mean pressures are
nearly identical by physics.

A stage that fails leaves the earlier stages fresh: fix the input and `miros run` again, and only
the failed stage and its dependants run. `miros status DIR` shows why each stage is stale.
