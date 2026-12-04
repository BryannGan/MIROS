"""
miros — command line.

    miros doctor                     check solvers, Python dependencies and downloaded models
    miros install all|svzerod|onedsolver|seqseg     fetch the solvers and SeqSeg
    miros models list|download NAME  pre-trained SeqSeg models (aorta_ct, aorta_mr, coronary_ct)
    miros example [DIR] [--scan]     the example aortic arch (or, --scan, a demo MR scan) in a case
    miros init DIR [--surface ...]   write a case.yaml (with detected caps)
    miros run DIR [--from S] [--until S] [--force]
    miros status DIR
    miros gui [DIR]                  the whole workflow in one window: model, inflow, targets, run, results
    miros setup DIR                  the same window opened on the Targets step
    miros show caps DIR              labelled caps in a 3D window (read-only)
    miros inflow edit DIR            draw the inflow waveform
"""
import argparse
import importlib
import importlib.util
import os
import sys
from pathlib import Path

from . import __version__
from .ui import console


def cmd_doctor(args):
    from .solvers import find_onedsolver
    console.section("miros %s doctor" % __version__)
    console.info("python %s (%s)" % (sys.version.split()[0], sys.executable))
    console.info("checking packages (the first time after an install, macOS may take a minute to vet the new libraries)")
    rows = []
    for mod, note in [('numpy', ''), ('scipy', ''), ('pandas', ''), ('vtk', ''), ('pyvista', ''), ('matplotlib', ''),
                      ('yaml', 'PyYAML'), ('pwlf', 'ROM builder'), ('pyacvd', 'remesh'), ('tetgen', 'volume mesh'),
                      ('rich', 'optional, console'), ('ruamel.yaml', 'case.yaml editing'),
                      ('pyvistaqt', 'optional, `miros gui` window'), ('qtpy', 'optional, Qt binding')]:
        try:
            m = importlib.import_module(mod)
            rows.append((mod, 'ok', getattr(m, '__version__', ''), note))
        except Exception:
            rows.append((mod, 'MISSING', '', note))
    from .solvers import import_zerod
    try:
        zerod = import_zerod()
        rows.append((zerod.__name__, 'ok', _dist_version(zerod.__name__), '0D solver'))
    except Exception as e:                       # noqa: BLE001 - absent, or present but unloadable
        rows.append(('svzerod', 'MISSING' if isinstance(e, ModuleNotFoundError) else 'BROKEN', '',
                     '0D solver' + ('' if isinstance(e, ModuleNotFoundError) else ': %s' % e)))
    # SeqSeg runs as a subprocess; importing it here would load torch for nothing, so ask its metadata
    has_seqseg = importlib.util.find_spec('seqseg') is not None
    rows.append(('seqseg', 'ok' if has_seqseg else 'MISSING', _dist_version('seqseg') if has_seqseg else '',
                 'segmentation from images'))
    console.table(['package', 'status', 'version', 'note'], rows)
    missing = {r[0] for r in rows if r[1] != 'ok'}
    exe = find_onedsolver()
    if exe:
        console.ok("OneDSolver: %s" % exe)
    else:
        console.warn("OneDSolver not found; 1D simulation is unavailable until it is. "
                     "Get it with: miros install onedsolver (or set MIROS_ONEDSOLVER / solvers.onedsolver)")
    from .models import MODELS, models_dir, status as model_status
    st = model_status()
    console.info("SeqSeg models in %s:" % models_dir())
    for k, m in MODELS.items():
        console.info("  %-12s %-8s %s" % (k, 'ready' if st[k] else 'absent', m['description']))
    display = bool(os.environ.get('DISPLAY') or os.environ.get('WAYLAND_DISPLAY')) or not sys.platform.startswith('linux')
    console.info("display for interactive editors: %s" % ('yes' if display else 'no'))
    todo = []
    if 'svzerod' in missing:
        todo.append("the 0D solver (tuning and sim_0d need it)")
    if not exe:
        todo.append("the 1D solver (or set simulation.run_1d: false)")
    if 'seqseg' in missing:
        todo.append("SeqSeg, for segmentation from images")
    elif not any(st.values()):
        todo.append("the SeqSeg weights")
    if {'pyvistaqt', 'qtpy'} & missing:
        todo.append("the window")
    if todo:
        console.section("missing")
        for t in todo:
            console.info(t)
        console.info("to put them in place, run the MIROS installer again: "
                     "https://github.com/BryannGan/MIROS/blob/main/docs/install.md")
    else:
        console.ok("everything is in place; try: miros example miros-example && miros run miros-example")
    return 0


def _dist_version(module: str) -> str:
    """The installed distribution's version, without importing the module."""
    from importlib.metadata import PackageNotFoundError, version
    try:
        return version(module)
    except PackageNotFoundError:
        return ''


def cmd_install(args):
    from .install import InstallError, install_all, install_onedsolver, install_seqseg, install_zerod
    from .models import cli_progress
    gpu = True if args.gpu else (False if args.cpu else None)
    models = () if args.no_models else ('aorta_ct',)
    try:
        if args.what in ('svzerod', 'pysvzerod'):        # pysvzerod: the module's name before svZeroDSolver 3.0
            how = install_zerod(log=console.info)
            console.ok("svzerod: %s" % {'present': 'already installed', 'pypi': 'installed from PyPI',
                                        'source': 'built from source'}[how])
        elif args.what == 'onedsolver':
            console.ok("OneDSolver: %s" % install_onedsolver(log=console.info, progress=cli_progress))
        elif args.what == 'seqseg':
            install_seqseg(gpu=gpu, models=models, log=console.info, progress=cli_progress)
            console.ok("SeqSeg installed%s" % ('' if not models else ' with the %s weights' % ', '.join(models)))
        else:
            done = install_all(gpu=gpu, models=models, log=console.info, progress=cli_progress)
            console.section("installed")
            for k, v in done.items():
                (console.error if v.startswith('FAILED') else console.info)("%-12s %s" % (k, v))
            if any(v.startswith('FAILED') for v in done.values()):
                console.info("the rest is in place; docs/install.md has every step by hand")
                return 1
    except InstallError as e:
        console.error(str(e))
        return 1
    console.info("check with: miros doctor")
    return 0


def _case_relative(path: Path, case_dir: Path) -> str:
    """Path as written into case.yaml: relative when inside/near the case, absolute otherwise."""
    try:
        rel = os.path.relpath(path, case_dir)
    except ValueError:                       # Windows: different drives have no relative path
        return str(path)
    rel = rel.replace(os.sep, '/')           # forward slashes work on every OS, so the case moves between them
    return rel if rel.count('..') <= 2 else str(path)


EXAMPLE = Path(__file__).resolve().parent / 'examples' / 'aorta'
EXAMPLE_FILES = ('case.yaml', 'clipped_seqseg_results.vtp', 'inflow.flow')


def cmd_example(args):
    """Copy the bundled aortic arch into a case directory of its own, ready to run or open;
    with --scan, a case from the demo MR scan with its seed, inflow and targets, ready to run."""
    import shutil
    if args.scan:
        from . import demo
        from .models import MODELS, cli_progress
        d = Path(args.dir if args.dir != 'miros-example' else 'miros-demo-scan').expanduser().resolve()
        existed = (d / 'case.yaml').exists()
        if not existed and not demo.scan_cached():
            console.info("downloading the demo scan (%.0f MB, once): %s" % (demo.SCAN['size'] / 1e6, demo.SCAN['source']))
        demo.create_demo_case(d, progress=cli_progress)
        if not demo.weights_ready():
            console.info("downloading the SeqSeg weights (%.0f MB, once)" % (MODELS[demo.SCAN['model']]['size'] / 1e6))
            demo.fetch_weights(progress=cli_progress)
        console.ok("%s %s" % ("a case is already in" if existed else "the demo scan case is in", d))
        console.info("run it:   miros run %s   (scan to report: minutes with a GPU, longer without)" % d)
        console.info("open it:  miros gui %s" % d)
        return 0
    d = Path(args.dir).expanduser().resolve()
    if (d / 'case.yaml').exists():
        console.info("%s already holds a case; leaving it as it is" % d)
    else:
        d.mkdir(parents=True, exist_ok=True)
        for f in EXAMPLE_FILES:
            shutil.copy2(EXAMPLE / f, d / f)
        console.ok("the example aortic arch is in %s" % d)
    console.info("run it:   miros run %s" % d)
    console.info("open it:  miros gui %s" % d)
    return 0


def cmd_init(args):
    from .config import write_template
    from .geometry import caps as C
    d = Path(args.dir).resolve()
    d.mkdir(parents=True, exist_ok=True)
    yaml_path = d / 'case.yaml'
    if yaml_path.exists() and not args.force:
        console.error("%s exists (use --force to overwrite)" % yaml_path)
        return 1
    outlet_names = inlet = None
    surface = args.surface
    if surface:
        surface = _case_relative(Path(surface).resolve(), d)
        caps = C.make_caps(C.read_polydata(d / surface), inlet=args.inlet)
        ordered = [C.inlet_cap(caps)] + C.outlet_caps(caps)
        console.table(['cap', 'area', 'radius', 'role'],
                      [(c.name, '%.4f' % c.area, '%.3f' % c.radius, 'inlet' if c.is_inlet else 'outlet') for c in ordered])
        inlet = C.inlet_cap(caps).name
        outlet_names = [c.name for c in C.outlet_caps(caps)]
    inflow = _case_relative(Path(args.inflow).resolve(), d) if args.inflow else None
    write_template(yaml_path, name=args.name or d.name, surface=surface or 'input/surface.vtp', units=args.units,
                   inlet=inlet, inflow_file=inflow or 'input/inflow.flow',
                   inflow_source='file' if inflow else args.inflow_source, outlet_names=outlet_names,
                   onedsolver=args.onedsolver)
    console.ok("wrote %s" % yaml_path)
    steps = []
    if not inflow:
        steps.append("miros inflow edit %s      (draw one cardiac cycle)" % d)
    steps.append("miros setup %s            (3D view: name caps, choose the inlet, flow splits, pressure target)" % d)
    steps.append("    or edit %s by hand" % yaml_path)
    steps.append("miros run %s" % d)
    console.info("next:")
    for k, s in enumerate(steps, 1):
        console.info("  %d. %s" % (k, s))
    return 0


def cmd_run(args):
    from .case import Case, RunCancelled, StageError
    from .config import ConfigError
    try:
        case = Case(args.dir)
        ran = case.run(from_stage=getattr(args, 'from'), until=args.until, force=args.force)
    except (StageError, ConfigError) as e:
        console.error(str(e))
        return 1
    except RunCancelled as e:
        console.warn("run stopped (%s); `miros run` again resumes there" % e)
        return 130
    except KeyboardInterrupt:
        console.progress(None)
        console.warn("interrupted; `miros run` again resumes where it stopped")
        return 130
    console.section("done")
    console.info("stages run: %s" % (', '.join(ran) if ran else 'none (everything up to date)'))
    console.info("results: %s" % case.results)
    return 0


def cmd_status(args):
    from .case import Case
    case = Case(args.dir)
    console.table(['stage', 'state', 'detail'], case.status(), title=str(case.dir))
    return 0


def cmd_show(args):
    from .case import Case
    from .geometry import caps as C
    import pyvista as pv
    case = Case(args.dir)
    m = case.config.model
    surf = C.read_polydata(case.surface_work if case.surface_work.exists() else case.resolve(m.surface))
    caps = C.make_caps(surf, inlet=m.inlet, names=m.cap_names)
    pl = pv.Plotter(title='MIROS caps: %s' % case.config.name)
    pl.add_mesh(pv.wrap(surf), color='lightgray', opacity=0.5)
    for c in caps:
        pl.add_mesh(pv.wrap(c.polydata), color='crimson' if c.is_inlet else 'steelblue', opacity=0.9)
        pl.add_point_labels([c.centroid + 1.5 * c.radius * c.normal],
                            ['%s%s\n%.3f cm²' % (c.name, ' (inlet)' if c.is_inlet else '', c.area)],
                            font_size=12, point_size=0, shape_opacity=0.6)
    pl.show()
    return 0


def cmd_models(args):
    from .models import MODELS, cli_progress, download, models_dir, status
    if args.what == 'list':
        st = status()
        console.table(['model', 'status', 'modality', 'trained in', 'description', 'source'],
                      [(k, 'ready' if st[k] else 'absent', m['modality'], m['unit'], m['description'], 'doi:' + m['doi'])
                       for k, m in MODELS.items()], title=str(models_dir()))
        return 0
    if not args.name:
        console.error("give a model name: %s" % ', '.join(MODELS))
        return 1
    if args.name not in MODELS:
        console.error("unknown model %r; known: %s" % (args.name, ', '.join(MODELS)))
        return 1
    m = MODELS[args.name]
    console.info("%s: %s (%.0f MB from Zenodo, %s)" % (args.name, m['description'], m['size'] / 1e6, m['doi']))
    folder = download(args.name, progress=cli_progress)
    console.ok("ready: %s" % folder)
    return 0


def cmd_gui(args):
    from .ui.app import run_app
    try:
        return run_app(args.dir)
    except RuntimeError as e:
        console.error(str(e))
        return 1


def cmd_setup(args):
    from .ui.setup_window import run_setup
    try:
        return run_setup(args.dir)
    except RuntimeError as e:
        console.error(str(e))
        return 1


def cmd_inflow(args):
    from .case import Case
    from .io.inflow import read_inflow, write_inflow
    from .ui.waveform_editor import edit_waveform
    case = Case(args.dir)
    i = case.config.inflow
    initial = None
    target = case.resolve(i.file) if i.file else case.dir / 'input' / 'inflow.flow'
    if target.exists():
        initial = read_inflow(target)
    t, q = edit_waveform(i.heart_rate_bpm, i.points_per_cycle, i.peak_flow_mL_s, initial=initial)
    target.parent.mkdir(parents=True, exist_ok=True)
    write_inflow(t, q, target)
    tz = getattr(__import__('numpy'), 'trapezoid', None) or __import__('numpy').trapz
    console.ok("wrote %s (%d points, cycle %.3f s, mean %.1f mL/s, peak %.1f mL/s)" % (
        target, len(t), t[-1], tz(q, t) / (t[-1] - t[0]), q.max()))
    console.info("`miros run %s` will use it (the inflow stage is now stale)" % case.dir)
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog='miros', description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--version', action='version', version='miros ' + __version__)
    sub = ap.add_subparsers(dest='cmd', required=True)

    sub.add_parser('doctor', help='check solvers and dependencies').set_defaults(fn=cmd_doctor)

    p = sub.add_parser('install', help='fetch what MIROS drives: svzerod (0D), onedsolver (1D), seqseg, or all')
    p.add_argument('what', choices=['all', 'svzerod', 'onedsolver', 'seqseg', 'pysvzerod'])
    p.add_argument('--gpu', action='store_true', help='seqseg: torch with CUDA (default: when nvidia-smi is found)')
    p.add_argument('--cpu', action='store_true', help='seqseg: torch for the CPU')
    p.add_argument('--no-models', action='store_true', help='seqseg: do not download the aorta_ct weights')
    p.set_defaults(fn=cmd_install)

    p = sub.add_parser('example', help='copy the example aortic arch into a case directory')
    p.add_argument('dir', nargs='?', default='miros-example', help='where to put it (default: ./miros-example)')
    p.add_argument('--scan', action='store_true',
                   help='instead: a case from a demo MR scan with its seed, inflow and targets, ready for '
                        '`miros run` from image to results (downloads 14 MB, and the SeqSeg weights if missing; '
                        'default folder ./miros-demo-scan)')
    p.set_defaults(fn=cmd_example)

    p = sub.add_parser('init', help='create a case directory with a case.yaml')
    p.add_argument('dir')
    p.add_argument('--surface', help='open (clipped) surface .vtp/.stl')
    p.add_argument('--inflow', help='inflow .flow file (one cycle)')
    p.add_argument('--inflow-source', default='file', choices=['file', 'gui'])
    p.add_argument('--units', default='cm', choices=['cm', 'mm'])
    p.add_argument('--inlet', help='cap name to use as inlet (default: largest)')
    p.add_argument('--name')
    p.add_argument('--onedsolver', help='path to the OneDSolver executable')
    p.add_argument('--force', action='store_true')
    p.set_defaults(fn=cmd_init)

    p = sub.add_parser('run', help='run stale stages')
    p.add_argument('dir')
    p.add_argument('--from', dest='from', help='rerun from this stage onward')
    p.add_argument('--until', help='stop after this stage')
    p.add_argument('--force', action='store_true', help='rerun every stage')
    p.set_defaults(fn=cmd_run)

    p = sub.add_parser('status', help='which stages are up to date')
    p.add_argument('dir')
    p.set_defaults(fn=cmd_status)

    p = sub.add_parser('models', help='pre-trained SeqSeg models: list / download NAME')
    p.add_argument('what', choices=['list', 'download'])
    p.add_argument('name', nargs='?', default=None, help='aorta_ct | aorta_mr | coronary_ct')
    p.set_defaults(fn=cmd_models)

    p = sub.add_parser('gui', help='the whole workflow in one window (3D view + steps)')
    p.add_argument('dir', nargs='?', default=None, help='case folder to open (optional)')
    p.set_defaults(fn=cmd_gui)

    p = sub.add_parser('setup', help='the window opened on the Targets step: caps, inlet, flow splits, pressure')
    p.add_argument('dir')
    p.set_defaults(fn=cmd_setup)

    p = sub.add_parser('show', help='3D view')
    p.add_argument('what', choices=['caps'])
    p.add_argument('dir')
    p.set_defaults(fn=cmd_show)

    p = sub.add_parser('inflow', help='inflow waveform tools')
    p.add_argument('what', choices=['edit'])
    p.add_argument('dir')
    p.set_defaults(fn=cmd_inflow)

    args = ap.parse_args(argv)
    try:
        return args.fn(args)
    except KeyboardInterrupt:
        return 130


if __name__ == '__main__':
    sys.exit(main())
