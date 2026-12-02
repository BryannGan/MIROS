"""The demo scan: fetched once, checked, and turned into a case that is ready to segment."""
import hashlib
import os

import numpy as np
import pytest

sitk = pytest.importorskip('SimpleITK')

from miros import demo  # noqa: E402
from miros.config import load_config  # noqa: E402


@pytest.fixture
def fake_scan(tmp_path, monkeypatch):
    """A small volume standing in for the 14 MB download; the test's own checksum is the expected one."""
    monkeypatch.setenv('MIROS_HOME', str(tmp_path / 'home'))
    src = tmp_path / 'scan.mha'
    img = sitk.GetImageFromArray(np.zeros((10, 8, 12), dtype=np.int16))
    img.SetSpacing((0.078125, 0.2, 0.078125))
    sitk.WriteImage(img, str(src))
    monkeypatch.setitem(demo.SCAN, 'sha256', hashlib.sha256(src.read_bytes()).hexdigest())
    calls = []

    def download(url, target, progress=None):
        calls.append(url)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(src.read_bytes())
        return target
    return download, calls


def test_the_demo_case_holds_the_scan_its_seed_and_the_mr_model(tmp_path, fake_scan):
    download, calls = fake_scan
    d = demo.create_demo_case(tmp_path / 'demo', download=download)
    cfg = load_config(d / 'case.yaml')
    sg = cfg.segmentation
    assert sg.image == 'input/0110_0001.mha' and (d / sg.image).exists()
    assert sg.units == 'cm' and sg.model == 'aorta_mr' and sg.max_steps == 80
    assert len(sg.seeds) == 1 and np.allclose(sg.seeds[0].point, [-2.07367, -2.1973, 13.4288], atol=1e-4)
    assert calls == [demo.SCAN['url']] and 'numisveinsson/SeqSeg/0088055' in calls[0]     # a pinned commit

    demo.create_demo_case(tmp_path / 'second', download=download)
    assert len(calls) == 1                                    # the scan is kept in ~/.miros/demo


def test_a_download_that_is_not_the_scan_is_thrown_away(tmp_path, fake_scan, monkeypatch):
    download, _ = fake_scan
    monkeypatch.setitem(demo.SCAN, 'sha256', '0' * 64)
    with pytest.raises(RuntimeError, match='not the expected file'):
        demo.create_demo_case(tmp_path / 'demo', download=download)
    assert not (tmp_path / 'home' / 'demo' / demo.SCAN['file']).exists()
    assert not (tmp_path / 'demo' / 'case.yaml').exists()


def test_miros_example_scan(tmp_path, fake_scan, monkeypatch):
    download, _ = fake_scan
    import miros.install
    monkeypatch.setattr(miros.install, 'download', download)
    from miros.cli import main
    assert main(['example', str(tmp_path / 'd'), '--scan']) == 0
    assert load_config(tmp_path / 'd' / 'case.yaml').segmentation.model == 'aorta_mr'


def test_the_window_button_opens_the_demo_case_with_its_seed(tmp_path, fake_scan):
    pytest.importorskip('qtpy')
    pytest.importorskip('pyvistaqt')
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    from qtpy import QtWidgets
    QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    from miros.ui.app import MainWindow
    download, _ = fake_scan
    w = MainWindow(offscreen=True)
    errors = []
    w.error = errors.append
    w.segment.try_demo(tmp_path / 'demo', wait=True, download=download)
    assert not errors
    assert w.case is not None and w.case.dir == (tmp_path / 'demo').resolve()
    assert len(w.segment.seeds) == 1 and w.segment.image is not None
    assert w.tabs.currentIndex() == w.TAB_SEGMENT and 'Press "Segment' in w.segment.message.text()
