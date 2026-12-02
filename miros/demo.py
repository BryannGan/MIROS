"""
The demo scan: a real MR angiogram with its seed already placed, so anyone can
try image -> results without a scan of their own.

    miros example DIR --scan          or the "Try the demo scan" button on the Segment step

The scan is the SeqSeg tutorial's abdominal aorta MR (from the SimVascular demo
project), downloaded from a pinned commit of the SeqSeg repository (Apache-2.0)
and checked against its SHA-256, then kept in ~/.miros/demo so a second demo
case needs no network. Nothing of it is shipped with MIROS.
"""
import hashlib
import shutil
from pathlib import Path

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
    max_steps=80,          # the aorta and its main branches, about a minute on a GPU
    source='SeqSeg tutorial scan (abdominal aorta MR, SimVascular demo project), github.com/numisveinsson/SeqSeg',
)
CASE_NAME = 'mr_aorta_demo'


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


def create_demo_case(d, progress=None, download=None) -> Path:
    """A case in `d` holding the scan, its seed and the MR model: ready for Segment. An existing case is left alone."""
    from .config import write_template
    from .config_edit import set_values
    d = Path(d).expanduser().resolve()
    if (d / 'case.yaml').exists():
        return d
    scan = fetch_scan(progress, download)
    (d / 'input').mkdir(parents=True, exist_ok=True)
    shutil.copy2(scan, d / 'input' / SCAN['file'])
    write_template(d / 'case.yaml', name=d.name, surface=None, units=SCAN['units'], inlet=None,
                   inflow_file='input/inflow.flow', inflow_source='gui', outlet_names=None,
                   image='input/' + SCAN['file'], image_units=SCAN['units'], seg_model=SCAN['model'],
                   seeds=SCAN['seeds'])
    set_values(d / 'case.yaml', {'segmentation.max_steps': SCAN['max_steps']})
    return d
