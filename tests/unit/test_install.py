"""`miros install`: where each piece comes from, where it lands, and the fallbacks."""
import os
import platform
import stat

import pytest

from miros import install as I


def test_platform_key_and_asset_names():
    assert I.platform_key('Linux', 'x86_64') == 'linux-x86_64'
    assert I.platform_key('Darwin', 'arm64') == 'macos-arm64'
    assert I.platform_key('Darwin', 'x86_64') == 'macos-x86_64'
    assert I.platform_key('Windows', 'AMD64') == 'windows-x86_64'
    assert I.onedsolver_asset('windows-x86_64') == 'OneDSolver-windows-x86_64.exe'
    assert I.onedsolver_asset('macos-arm64') == 'OneDSolver-macos-arm64'
    with pytest.raises(I.InstallError, match='no prebuilt'):
        I.platform_key('Linux', 'riscv64')


def _fake_download(url, target, progress=None):
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text('#!/bin/sh\nexit 0\n')
    return target


def test_onedsolver_comes_from_its_fixed_address_into_miros_home(tmp_path, monkeypatch):
    """No GitHub API call: its 60-an-hour limit per address failed CI runners, and would fail a hospital network."""
    import urllib.error
    monkeypatch.setenv('MIROS_HOME', str(tmp_path))
    monkeypatch.delenv('MIROS_ONEDSOLVER', raising=False)
    key = I.platform_key()
    urls = []

    def fetch(url, target, progress=None):
        urls.append(url); return _fake_download(url, target)
    p = I.install_onedsolver(log=lambda s: None, fetch_file=fetch, verify=False)
    assert urls == ['https://github.com/BryannGan/MIROS/releases/download/solvers/' + I.onedsolver_asset(key)]
    assert 'api.github.com' not in urls[0]
    assert p.parent == tmp_path / 'bin' and p.exists()
    if os.name != 'nt':
        assert p.stat().st_mode & stat.S_IXUSR
    from miros.solvers import find_onedsolver
    assert find_onedsolver() == str(p)

    def missing(url, target, progress=None):
        raise urllib.error.HTTPError(url, 404, 'Not Found', {}, None)
    with pytest.raises(I.InstallError, match='no prebuilt OneDSolver'):
        I.install_onedsolver(log=lambda s: None, fetch_file=missing, verify=False)

    def offline(url, target, progress=None):
        raise urllib.error.URLError('nodename nor servname provided')
    with pytest.raises(I.InstallError, match='check the network'):
        I.install_onedsolver(log=lambda s: None, fetch_file=offline, verify=False)


def test_zerod_comes_from_pypi_then_falls_back_to_source(monkeypatch):
    state = {'installed': False}
    monkeypatch.setattr(I, 'importable', lambda m: state['installed'])
    calls = []

    def run_ok(args):
        calls.append(list(args)); state['installed'] = True; return 0
    assert I.install_zerod(log=lambda s: None, run=run_ok) == 'pypi' and calls == [[I.ZEROD_PYPI]]

    calls.clear(); state['installed'] = False

    def pypi_fails(args):
        calls.append(list(args)); ok = args == [I.ZEROD_GIT]; state['installed'] = ok; return 0 if ok else 1
    assert I.install_zerod(log=lambda s: None, run=pypi_fails) == 'source' and calls == [[I.ZEROD_PYPI], [I.ZEROD_GIT]]

    state['installed'] = False
    with pytest.raises(I.InstallError, match='did not build'):
        I.install_zerod(log=lambda s: None, run=lambda a: 1)
    with pytest.raises(I.InstallError, match='does not import'):          # built, but cannot load (Windows DLLs)
        I.install_zerod(log=lambda s: None, run=lambda a: 0)

    state['installed'] = True
    assert I.install_zerod(log=lambda s: None, run=lambda a: 1) == 'present'


def test_zerod_counts_under_either_module_name(monkeypatch):
    """svZeroDSolver 3.x is `svzerod`; 2.x, and the wheels MIROS used to ship, were `pysvzerod`."""
    for present in ('svzerod', 'pysvzerod'):
        monkeypatch.setattr(I, 'importable', lambda m, present=present: m == present)
        assert I.zerod_importable()
    monkeypatch.setattr(I, 'importable', lambda m: False)
    assert not I.zerod_importable()


def test_import_zerod_tells_absent_from_broken(monkeypatch):
    import importlib
    from miros import solvers
    real = importlib.import_module

    def absent(name, *a):
        if name in solvers.ZEROD_MODULES:
            raise ModuleNotFoundError("No module named %r" % name, name=name)
        return real(name, *a)
    monkeypatch.setattr(importlib, 'import_module', absent)
    with pytest.raises(ModuleNotFoundError, match='not installed'):
        solvers.import_zerod()

    def broken(name, *a):                                              # present, but its extension cannot load
        if name == 'svzerod':
            raise ImportError('DLL load failed while importing svzerod')
        return absent(name, *a)
    monkeypatch.setattr(importlib, 'import_module', broken)
    with pytest.raises(ImportError, match='DLL load failed') as e:
        solvers.import_zerod()
    assert not isinstance(e.value, ModuleNotFoundError)                # so importorskip-style callers do not skip it

    def old_name_only(name, *a):
        if name == 'pysvzerod':
            return 'the 2.x module'
        return absent(name, *a)
    monkeypatch.setattr(importlib, 'import_module', old_name_only)
    assert solvers.import_zerod() == 'the 2.x module'


def test_install_all_keeps_going_when_one_piece_fails():
    ran = []

    def ok(name):
        return lambda: ran.append(name) or 'ok'

    def fails():
        ran.append('onedsolver'); raise I.InstallError('no prebuilt OneDSolver for linux-riscv64')

    def network():
        ran.append('seqseg'); raise OSError('connection reset')
    done = I.install_all(log=lambda s: None, steps={'svzerod': ok('svzerod'), 'onedsolver': fails, 'seqseg': network})
    assert ran == ['svzerod', 'onedsolver', 'seqseg']
    assert done['svzerod'] == 'ok'
    assert done['onedsolver'].startswith('FAILED') and 'riscv64' in done['onedsolver']
    assert done['seqseg'].startswith('FAILED') and 'OSError' in done['seqseg']


def test_seqseg_installs_torch_for_the_gpu_where_cuda_exists():
    calls = []
    I.install_seqseg(gpu=True, models=(), log=lambda s: None, run=lambda a: calls.append(list(a)) or 0)
    if platform.system() in ('Linux', 'Windows'):
        assert calls[0][:2] == ['torch', '--index-url'] and calls[0][2] == I.TORCH_CUDA_INDEX
    else:
        assert all('torch' not in c[0] for c in calls)
    assert calls[-1][0].startswith('seqseg')
    calls.clear()
    I.install_seqseg(gpu=False, models=(), log=lambda s: None, run=lambda a: calls.append(list(a)) or 0)
    assert len(calls) == 1 and calls[0][0].startswith('seqseg')


def test_example_copies_a_runnable_case_and_leaves_an_existing_one_alone(tmp_path):
    from miros.cli import EXAMPLE_FILES, main
    from miros.config import load_config
    d = tmp_path / 'ex'
    assert main(['example', str(d)]) == 0
    assert sorted(p.name for p in d.iterdir()) == sorted(EXAMPLE_FILES)
    cfg = load_config(d / 'case.yaml')
    assert (d / cfg.model.surface).exists() and (d / cfg.inflow.file).exists()   # relative to the case
    (d / 'case.yaml').write_text('name: mine\n', encoding='utf-8')
    assert main(['example', str(d)]) == 0
    assert (d / 'case.yaml').read_text(encoding='utf-8') == 'name: mine\n'
