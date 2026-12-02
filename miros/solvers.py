"""Locate external solvers on any OS."""
import glob
import importlib
import os
import shutil
import sys
from pathlib import Path
from typing import List, Optional

# svZeroDSolver's Python module: `svzerod` from 3.0 on (on PyPI, a dependency of MIROS), `pysvzerod`
# before that (built from git, or the wheels this repository used to attach to its `solvers` release)
ZEROD_MODULES = ('svzerod', 'pysvzerod')


def import_zerod():
    """
    The 0D solver module under whichever name is installed. Raises
    ModuleNotFoundError when neither is, so `pytest.importorskip`-style
    callers can skip; any other ImportError (a module that is present but
    cannot load, such as a missing DLL) propagates, because that is a broken
    install and must not read as an absent one.
    """
    for name in ZEROD_MODULES:
        try:
            return importlib.import_module(name)
        except ModuleNotFoundError as e:
            if e.name != name:               # the module is there but one of its own imports is not
                raise
    raise ModuleNotFoundError("the 0D solver svZeroDSolver is not installed; run the MIROS installer again "
                              "(docs/install.md), or: miros install svzerod", name=ZEROD_MODULES[0])


_CANDIDATES = ['OneDSolver', 'svOneDSolver', 'OneDSolver.exe', 'svOneDSolver.exe']

_KNOWN_DIRS = {
    'linux': ['/usr/local/sv/oneDSolver/*/bin', '/usr/local/sv/svOneDSolver/*/bin', '/usr/local/sv/svOneDSolver/*',
              '/opt/sv/oneDSolver/*/bin', '~/sv/oneDSolver/*/bin'],
    'darwin': ['/usr/local/sv/oneDSolver/*/bin', '/Applications/SimVascular/svOneDSolver/*', '/usr/local/sv/svOneDSolver/*'],
    'win32': ['C:/Program Files/SimVascular/svOneDSolver/*', 'C:/Program Files/SimVascular/oneDSolver/*/bin'],
}


def find_onedsolver(configured: Optional[str] = None) -> Optional[str]:
    """
    Order: explicit path from case.yaml -> MIROS_ONEDSOLVER -> what
    `miros install onedsolver` fetched (~/.miros/bin) -> PATH -> known
    install directories for this OS. Returns a path or None.
    """
    from .paths import bin_dir
    for p in (configured, os.environ.get('MIROS_ONEDSOLVER')):
        if p:
            p = os.path.expanduser(p)
            if Path(p).is_file():
                return p
    for name in _CANDIDATES:
        p = bin_dir() / name
        if p.is_file():
            return str(p)
    for name in _CANDIDATES:
        w = shutil.which(name)
        if w:
            return w
    key = 'win32' if sys.platform.startswith('win') else ('darwin' if sys.platform == 'darwin' else 'linux')
    found: List[str] = []
    for d in _KNOWN_DIRS[key]:
        for name in _CANDIDATES:
            found += glob.glob(os.path.join(os.path.expanduser(d), name))
    found = [f for f in found if os.path.isfile(f) and os.access(f, os.X_OK)]
    return sorted(found)[-1] if found else None      # newest version directory sorts last
