"""
`miros install`: the pieces MIROS drives, each fetched with one command.

    miros install svzerod            the 0D solver (a dependency of MIROS, so normally already there)
    miros install onedsolver         the 1D solver executable, prebuilt, into ~/.miros/bin
    miros install seqseg [--gpu]     SeqSeg with a torch for this machine, then the aorta weights
    miros install all                the three of them; one failing does not stop the others

svZeroDSolver publishes wheels on PyPI as `svzerod` (3.x; the module was
`pysvzerod` before), for Python 3.10 to 3.14 on every platform MIROS runs
on, so it is an ordinary dependency and this command only repairs an
environment that lacks it, falling back to a source build. OneDSolver
publishes no binaries: .github/workflows/build-solvers.yml compiles it from
SimVascular's sources on GitHub's Linux, macOS and Windows runners and
attaches it to this repository's release tagged `solvers`; where nothing
there fits this machine it is left to the install guide.
"""
import json
import os
import platform
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence

from .paths import bin_dir
from .solvers import ZEROD_MODULES

REPO = 'BryannGan/MIROS'
RELEASE_TAG = 'solvers'
ZEROD_PYPI = 'svzerod>=3.2'
ZEROD_GIT = 'git+https://github.com/simvascular/svZeroDSolver.git'
TORCH_CUDA_INDEX = 'https://download.pytorch.org/whl/cu128'
INSTALL_GUIDE = 'https://github.com/BryannGan/MIROS/blob/main/docs/install.md'


class InstallError(RuntimeError):
    pass


# ---- naming ----------------------------------------------------------------

def platform_key(system: Optional[str] = None, machine: Optional[str] = None) -> str:
    """'linux-x86_64', 'macos-arm64', 'macos-x86_64' or 'windows-x86_64': how the release names its assets."""
    system = system or platform.system()
    machine = (machine or platform.machine()).lower()
    os_name = {'Linux': 'linux', 'Darwin': 'macos', 'Windows': 'windows'}.get(system)
    arch = {'x86_64': 'x86_64', 'amd64': 'x86_64', 'arm64': 'arm64', 'aarch64': 'arm64'}.get(machine)
    if os_name is None or arch is None:
        raise InstallError('no prebuilt solvers for %s on %s; see %s' % (system, machine, INSTALL_GUIDE))
    return '%s-%s' % (os_name, arch)


def onedsolver_asset(key: str) -> str:
    return 'OneDSolver-%s%s' % (key, '.exe' if key.startswith('windows') else '')


def onedsolver_target(key: str) -> Path:
    return bin_dir() / ('OneDSolver.exe' if key.startswith('windows') else 'OneDSolver')


# ---- the release -----------------------------------------------------------

def _get(url: str) -> bytes:
    req = urllib.request.Request(url, headers={'User-Agent': 'miros', 'Accept': 'application/vnd.github+json'})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read()


def release_assets(tag: str = RELEASE_TAG, fetch: Callable[[str], bytes] = _get) -> List[Dict]:
    """[{name, url, size}] attached to the release; raises InstallError when it cannot be reached."""
    url = 'https://api.github.com/repos/%s/releases/tags/%s' % (REPO, tag)
    try:
        data = json.loads(fetch(url))
    except Exception as e:                       # noqa: BLE001 - offline, no such release, rate limit
        raise InstallError('cannot list the prebuilt solvers at %s (%s)' % (url, e))
    return [{'name': a['name'], 'url': a['browser_download_url'], 'size': a.get('size', 0)}
            for a in data.get('assets', [])]


def download(url: str, target: Path, progress=None) -> Path:
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_name(target.name + '.part')

    def hook(count, block, total):
        if progress:
            progress(min(count * block, total), total)
    urllib.request.urlretrieve(url, str(part), reporthook=hook)
    part.replace(target)
    return target


# ---- the pieces ------------------------------------------------------------

def _pip(args: Sequence[str]) -> int:
    return subprocess.call([sys.executable, '-m', 'pip', 'install'] + list(args))


def importable(module: str) -> bool:
    """In a fresh interpreter, so a package installed a moment ago counts."""
    return subprocess.call([sys.executable, '-c', 'import ' + module],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) == 0


def zerod_importable() -> bool:
    """The 0D solver loads, under either of its module names."""
    return any(importable(m) for m in ZEROD_MODULES)


def install_zerod(log=print, run=_pip) -> str:
    """svZeroDSolver: 'present', 'pypi' (a wheel from PyPI) or 'source'."""
    if zerod_importable():
        log('the 0D solver (svzerod) is already installed')
        return 'present'
    log('svzerod from PyPI')
    if run([ZEROD_PYPI]) == 0 and zerod_importable():
        return 'pypi'
    log('no svzerod wheel for Python %d.%d on %s; building from source. This needs a C++ compiler '
        '(build-essential, the Xcode command line tools, or Visual Studio Build Tools with "Desktop development '
        'with C++"); CMake and Ninja are fetched by pip. A few minutes.' % (*sys.version_info[:2], platform.platform()))
    if run([ZEROD_GIT]) != 0:
        raise InstallError('svzerod did not build; the compiler is the usual reason. See %s, step 3' % INSTALL_GUIDE)
    if not zerod_importable():
        raise InstallError('svzerod built but does not import here (on Windows, a source build cannot find its DLL); '
                           'use Python 3.10 to 3.14, for which PyPI has a wheel. See %s' % INSTALL_GUIDE)
    return 'source'


def install_onedsolver(log=print, fetch=_get, fetch_file=download, progress=None, verify: bool = True) -> Path:
    key = platform_key()
    want = onedsolver_asset(key)
    hit = next((a for a in release_assets(fetch=fetch) if a['name'] == want), None)
    if hit is None:
        raise InstallError('no prebuilt OneDSolver for %s in the `%s` release. Install SimVascular\'s package '
                           'or build it: %s, step 4' % (key, RELEASE_TAG, INSTALL_GUIDE))
    target = onedsolver_target(key)
    log('%s (%.1f MB) -> %s' % (want, hit['size'] / 1e6, target))
    fetch_file(hit['url'], target, progress)
    if os.name != 'nt':
        target.chmod(0o755)
    if verify:
        try:                                     # no arguments: it prints its usage and exits; running is the test
            subprocess.run([str(target)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60)
        except OSError as e:
            raise InstallError('%s was downloaded but does not run here (%s)' % (target, e))
    return target


def has_nvidia_gpu() -> bool:
    return shutil.which('nvidia-smi') is not None


def install_seqseg(gpu: Optional[bool] = None, models: Sequence[str] = ('aorta_ct',), log=print, run=_pip,
                   progress=None) -> None:
    system = platform.system()
    if gpu is None and system == 'Darwin':
        gpu = False                              # nothing to choose: one torch, MPS on Apple silicon
        log('macOS: the default torch, which runs SeqSeg on Apple silicon through MPS'
            if platform.machine() == 'arm64' else 'macOS on Intel: the default torch, on the CPU')
    elif gpu is None:
        gpu = has_nvidia_gpu()
        log('NVIDIA GPU %s' % ('found (nvidia-smi)' if gpu else 'not found; torch for the CPU'))
    if gpu and system in ('Linux', 'Windows'):
        log('torch with CUDA 12.8 from %s' % TORCH_CUDA_INDEX)
        if run(['torch', '--index-url', TORCH_CUDA_INDEX]) != 0:
            raise InstallError('torch did not install from %s' % TORCH_CUDA_INDEX)
    elif gpu and system == 'Darwin':
        log('macOS: torch uses Apple silicon through MPS; there is no CUDA build')
    log('SeqSeg, nnU-Net and SimpleITK')
    if run(['seqseg>=2.1', 'SimpleITK']) != 0:
        raise InstallError('seqseg did not install')
    if models:
        from .models import download as download_model
        for name in models:
            log('weights: %s' % name)
            download_model(name, progress=progress)


def install_all(gpu: Optional[bool] = None, models: Sequence[str] = ('aorta_ct',), log=print, progress=None,
                steps: Optional[Dict[str, Callable[[], str]]] = None) -> Dict[str, str]:
    """
    Every piece, each tried whatever happened to the one before: a machine
    without a prebuilt OneDSolver still gets SeqSeg. Returns {piece: outcome};
    an outcome starting with 'FAILED' is one that did not install.
    """
    if steps is None:
        steps = {
            'svzerod': lambda: install_zerod(log=log),
            'onedsolver': lambda: str(install_onedsolver(log=log, progress=progress)),
            'seqseg': lambda: install_seqseg(gpu=gpu, models=models, log=log, progress=progress) or 'ok',
        }
    done = {}
    for name, step in steps.items():
        try:
            done[name] = step()
        except Exception as e:                   # noqa: BLE001 - a download error is as final as an InstallError
            msg = str(e) if isinstance(e, InstallError) else '%s: %s' % (type(e).__name__, e)
            log(msg)
            done[name] = 'FAILED: %s' % msg
    return done
