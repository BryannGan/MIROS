"""Locate external solvers on any OS."""
import glob
import os
import shutil
import sys
from pathlib import Path
from typing import List, Optional

# svZeroDSolver's Python module: `pysvzerod` up to 3.1 (and in the wheels of this repository's
# `solvers` release), `svzerod` from 3.2 on. Same Solver API under both names.
ZEROD_MODULES = ('pysvzerod', 'svzerod')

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


def import_zerod():
    """svZeroDSolver's Python module under whichever name is installed; ImportError if neither."""
    import importlib
    for name in ZEROD_MODULES:
        try:
            return importlib.import_module(name)
        except ImportError:
            continue
    raise ImportError("svZeroDSolver is not installed (neither %s imports); run: miros install pysvzerod"
                      % ' nor '.join(ZEROD_MODULES))
