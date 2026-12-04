"""
The demo scan: a real MR angiogram with everything a run needs already in the
case (seed, inflow, targets), so anyone can go from image to results without
a scan of their own.

    miros example DIR --scan, then miros run DIR     or the "Run the demo scan" button in the window

The scan is the SeqSeg tutorial's abdominal aorta MR (from the SimVascular demo
project), downloaded from a pinned commit of the SeqSeg repository (Apache-2.0)
and checked against its SHA-256, then kept in ~/.miros/demo so a second demo
case needs no network. Nothing of it is shipped with MIROS.

The inflow is an illustration, not a measurement: a typical resting
abdominal-aortic waveform shape (a systolic peak, brief backflow, low diastolic
flow) at 70 beats/min, scaled to 1.2 L/min, about what the vessels the demo
model keeps open (one leg, one gut artery) carry at rest. The flow is shared
between the outlets by their area, and the outlet resistances and compliances
are tuned to 120/80 mmHg at the inlet.
"""
import hashlib
import shutil
from pathlib import Path

import numpy as np

from .paths import home_dir

SCAN = dict(
    file='0110_0001.mha',
    url='https://raw.githubusercontent.com/numisveinsson/SeqSeg/0088055621e68c5b95960a21366baedcd074575d/'
        'seqseg/tutorial/data/Images/0110_0001.mha',
    sha256='c6dde850834de9a42048023dfac21df7db0f178c514dcf303f58eb06c3fcb62e',
    size=13552406,
    units='cm',
    model='aorta_mr',
    # the seed the SeqSeg tutorial gives for this scan: the start, a point further along, the radius
    seeds=[dict(point=[-2.07367, -2.1973, 13.4288], direction=[-1.17086, -1.33526, 12.2407], radius=1.1)],
    max_steps=80,          # the aorta, one leg and a gut artery: a few minutes on a GPU
    source='SeqSeg tutorial scan (abdominal aorta MR, SimVascular demo project), github.com/numisveinsson/SeqSeg',
)
INFLOW = dict(mean_mL_s=20.0, heart_rate_bpm=70.0, samples=1200)
# the waveform's shape: (fraction of the cycle, flow relative to the peak)
SHAPE = [(0.00, 0.00), (0.05, 0.25), (0.10, 0.80), (0.13, 1.00), (0.18, 0.85), (0.25, 0.40),
         (0.30, 0.05), (0.35, -0.12), (0.40, -0.08), (0.45, 0.02), (0.55, 0.08), (0.70, 0.05),
         (0.85, 0.02), (1.00, 0.00)]
CASE_NAME = 'mr_aorta_demo'


def resting_inflow(mean_mL_s=INFLOW['mean_mL_s'], heart_rate_bpm=INFLOW['heart_rate_bpm'], samples=INFLOW['samples']):
    """One cycle of the demo inflow: time [s] and flow [mL/s] with the given mean."""
    from scipy.interpolate import PchipInterpolator          # no overshoot between the knots
    T = 60.0 / heart_rate_bpm
    x, y = np.array(SHAPE).T
    t = np.linspace(0.0, T, samples)
    q = PchipInterpolator(x * T, y)(t)
    tz = getattr(np, 'trapezoid', None) or np.trapz
    return t, q * mean_mL_s / (tz(q, t) / T)


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def _cached() -> Path:
    return home_dir() / 'demo' / SCAN['file']


def scan_cached() -> bool:
    return _cached().exists() and _sha256(_cached()) == SCAN['sha256']


def fetch_scan(progress=None, download=None) -> Path:
    """The scan in ~/.miros/demo, downloaded and checked the first time."""
    if download is None:
        from .install import download
    target = _cached()
    if scan_cached():
        return target
    download(SCAN['url'], target, progress)
    if _sha256(target) != SCAN['sha256']:
        target.unlink()
        raise RuntimeError('the demo scan downloaded from %s is not the expected file; try again later' % SCAN['url'])
    return target


def weights_ready() -> bool:
    from .models import find_model_folder
    return find_model_folder(SCAN['model']) is not None


def fetch_weights(progress=None) -> Path:
    """The SeqSeg weights the demo segments with (the installer's aorta download holds them)."""
    from .models import download
    return download(SCAN['model'], progress=progress)


def create_demo_case(d, progress=None, download=None) -> Path:
    """A case in `d` holding the scan, its seed, an inflow and targets: ready to run. An existing case is left alone."""
    from .config import write_template
    from .config_edit import set_values
    from .io.inflow import write_inflow
    d = Path(d).expanduser().resolve()
    if (d / 'case.yaml').exists():
        return d
    scan = fetch_scan(progress, download)
    (d / 'input').mkdir(parents=True, exist_ok=True)
    shutil.copy2(scan, d / 'input' / SCAN['file'])
    t, q = resting_inflow()
    write_inflow(t, q, d / 'input' / 'inflow.flow')
    write_template(d / 'case.yaml', name=d.name, surface=None, units=SCAN['units'], inlet=None,
                   inflow_file='input/inflow.flow', inflow_source='file', outlet_names=None,
                   image='input/' + SCAN['file'], image_units=SCAN['units'], seg_model=SCAN['model'],
                   seeds=SCAN['seeds'])
    set_values(d / 'case.yaml', {'segmentation.max_steps': SCAN['max_steps'],
                                 'boundary_conditions.split_by_area': True})
    return d
