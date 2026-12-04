"""The report's model picture: drawn without OpenGL, head up, outlets named, coloured when there are values."""
import base64
import io

import numpy as np
import pytest

pv = pytest.importorskip('pyvista')

from miros.report import _view, wall_picture  # noqa: E402


def _png(uri):
    from PIL import Image
    assert uri.startswith('data:image/png;base64,')
    return Image.open(io.BytesIO(base64.b64decode(uri.split(',', 1)[1])))


@pytest.fixture
def vessel():
    """A tube 12 cm long along z, branching sideways at the top, as an aorta stands in a scan."""
    trunk = pv.Cylinder(center=(0, 0, 6), direction=(0, 0, 1), radius=1.0, height=12, resolution=40,
                        capping=False).triangulate().subdivide(2)
    branch = pv.Cylinder(center=(2.5, 0, 11), direction=(1, 0, 0.3), radius=0.4, height=4, resolution=20,
                         capping=False).triangulate()
    surf = trunk.merge(branch)
    caps = {'cap_1': {'centroid': [0, 0, 0], 'inlet': True}, 'cap_2': {'centroid': [0, 0, 12]},
            'cap_3': {'centroid': [4.4, 0, 11.6]}}
    return surf, caps


def test_the_view_puts_the_long_axis_up_and_head_first(vessel):
    surf, _ = vessel
    right, up, toward = _view(np.asarray(surf.points))
    assert up[2] > 0.95                                     # +z is superior: up on the page
    assert abs(np.dot(right, up)) < 1e-6 and np.allclose(np.cross(right, up), toward)
    _, up2, _ = _view(-np.asarray(surf.points))   # whichever sign the decomposition returns, +z stays up
    assert up2[2] > 0.95


def test_the_picture_is_drawn_plain_and_coloured(vessel):
    surf, caps = vessel
    colors = {'cap_2': '#1f77b4', 'cap_3': '#ff7f0e'}
    plain = _png(wall_picture(surf, caps, colors))
    assert plain.size[0] > 300 and plain.size[1] > 300
    values = np.asarray(surf.points)[:, 2] * -1.0 + 95       # pressure falling along the vessel
    coloured = _png(wall_picture(surf, caps, colors, values, 'mean pressure [mmHg]'))
    a = np.asarray(coloured.convert('RGB'), dtype=float)
    assert (np.abs(a[..., 0] - a[..., 2]) > 60).mean() > 0.02    # the colour map shows, not only grey


def test_a_big_surface_is_thinned_and_keeps_its_values(vessel, monkeypatch):
    import miros.report as R
    surf, caps = vessel
    monkeypatch.setattr(R, 'MAX_FACES', 400)
    values = np.asarray(surf.points)[:, 2]
    assert surf.n_cells > 400
    assert _png(wall_picture(surf, caps, {}, values, 'z')).size[0] > 300


def test_a_small_pressure_difference_does_not_fill_the_colour_scale(vessel):
    surf, caps = vessel
    z = np.asarray(surf.points)[:, 2]
    tiny = _png(wall_picture(surf, caps, {}, 90 + 0.5 * (z - z.min()) / np.ptp(z), 'p', min_span=10))
    full = _png(wall_picture(surf, caps, {}, 90 + 0.5 * (z - z.min()) / np.ptp(z), 'p'))

    def spread(img):                       # how many distinct wall colours: few when they sit mid-scale
        a = np.asarray(img.convert('RGB'))[::4, ::4].reshape(-1, 3) // 16
        return len({tuple(c) for c in a})
    assert spread(tiny) < spread(full)
