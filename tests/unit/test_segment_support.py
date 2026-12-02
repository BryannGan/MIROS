import json

import numpy as np
import pytest
import pyvista as pv

from miros.config import ConfigError, load_config, write_template
from miros.geometry.outlets import propose_outlet_planes
from miros.models import MODELS, TRAINER, download_url, find_model_folder


def test_model_registry_and_folder_lookup(tmp_path, monkeypatch):
    monkeypatch.setenv('MIROS_MODELS_DIR', str(tmp_path))
    assert find_model_folder('aorta_ct') is None
    trainer = tmp_path / 'aorta' / MODELS['aorta_ct']['dataset'] / TRAINER
    trainer.mkdir(parents=True)
    (trainer / 'plans.json').write_text('{}')
    assert find_model_folder('aorta_ct') == trainer
    assert find_model_folder(str(trainer)) == trainer                  # a path is accepted too
    assert find_model_folder(str(tmp_path / 'aorta')) == trainer       # or a folder containing it
    assert download_url('coronary_ct').startswith('https://zenodo.org/api/records/19547894/files/')


def _tracked_centerline():
    """Two paths sharing a trunk, with radii, as SeqSeg writes them."""
    trunk = np.array([[0, 0, z] for z in np.linspace(0, 10, 21)], float)
    a = np.array([[x, 0, 10 + 0.3 * x] for x in np.linspace(0.5, 8, 16)], float)
    b = np.array([[-x, 0, 10 + 0.3 * x] for x in np.linspace(0.5, 8, 16)], float)
    pts = np.vstack([trunk, a, b])
    n_t, n_a = len(trunk), len(a)
    cid = np.zeros((len(pts), 2), dtype=np.int32)
    cid[:n_t + n_a, 0] = 1                       # path 0: trunk + a
    cid[:n_t, 1] = 1; cid[n_t + n_a:, 1] = 1     # path 1: trunk + b
    cl = pv.PolyData(pts)
    lines = []
    for idx in (list(range(n_t + n_a)), list(range(n_t)) + list(range(n_t + n_a, len(pts)))):
        lines += [len(idx)] + idx
    cl.lines = np.array(lines)
    cl.point_data['CenterlineId'] = cid
    cl.point_data['MaximumInscribedSphereRadius'] = np.where(np.arange(len(pts)) < n_t, 1.0, 0.5)
    return cl


def test_propose_outlet_planes_from_tracked_centerline():
    planes = propose_outlet_planes(_tracked_centerline(), back_off=2.0)
    assert len(planes) == 3
    inlet = [p for p in planes if p['inlet']]
    assert len(inlet) == 1 and inlet[0]['name'] == 'inlet'
    # the inlet plane sits 2 radii up the trunk and its normal points back toward the trunk start
    assert abs(inlet[0]['origin'][2] - 2.0) < 0.6 and inlet[0]['normal'][2] < -0.9
    outs = [p for p in planes if not p['inlet']]
    assert all(p['radius'] == 0.5 for p in outs)
    assert all(abs(abs(p['normal'][0]) - 1 / np.sqrt(1 + 0.09)) < 0.1 for p in outs)   # along the branches, toward the tips


def _paths_from_a_mid_trunk_root():
    """
    The shape SeqSeg 2.2 writes: every path starts at one point mid-trunk, and
    some stop inside the trunk another path runs on through. Trunk along -z
    (radius 1), a branch to +x (radius 0.4) and the same branch traced twice.
    """
    def line(a, b, n):
        return np.linspace(a, b, n)
    paths = [line([0, 0, 0], [0, 0, 6], 25),                        # up to the root: the inlet side
             line([0, 0, 0], [0, 0, -20], 81),                      # the whole trunk down to its end
             line([0, 0, 0], [0, 0.2, -6], 25),                     # stops mid-trunk: not a vessel end
             np.vstack([line([0, 0, 0], [0, 0, -8], 33), line([0.5, 0, -8], [6, 0, -9], 23)]),   # the branch
             np.vstack([line([0, 0, 0], [0, 0, -8], 33), line([0.5, 0, -8], [6, 0, -9.05], 23)])]  # again
    radii = [np.full(25, 1.0), np.full(81, 1.0), np.full(25, 1.0),
             np.r_[np.full(33, 1.0), np.full(23, 0.4)], np.r_[np.full(33, 1.0), np.full(23, 0.4)]]
    pts = np.vstack(paths)
    cl = pv.PolyData(pts)
    lines, start = [], 0
    for p in paths:
        lines += [len(p)] + list(range(start, start + len(p)))
        start += len(p)
    cl.lines = np.array(lines)
    cl.point_data['MaximumInscribedSphereRadius'] = np.concatenate(radii)
    return cl


def test_a_path_that_stops_inside_the_trunk_is_not_cut():
    """Cutting where the tracer stopped mid-trunk would slice the aorta in two (SeqSeg 2.2 on the demo scan)."""
    planes = propose_outlet_planes(_paths_from_a_mid_trunk_root(), back_off=2.0, seed_point=[0, 0, 6])
    used = [p for p in planes if p['use']]
    inlet = [p for p in used if p['inlet']]
    assert len(inlet) == 1 and inlet[0]['origin'][2] > 3               # at the root, by the seed
    assert sorted(round(p['origin'][2]) for p in used if not p['inlet']) == [-18, -9]   # trunk end, branch end
    assert sorted(p['skipped'] for p in planes if not p['use']) == [
        'same vessel end as a cut already proposed',                   # the branch traced twice: cut once
        'the tracing stopped inside a vessel another branch runs through: not a vessel end']


def test_a_vessel_the_scan_cannot_resolve_is_proposed_but_not_cut(tmp_path):
    """Under two voxels across at the coarsest spacing, SeqSeg's lumen may not join its parent's."""
    sitk = pytest.importorskip('SimpleITK')
    from miros.stages.segment import _too_thin_for_the_scan
    img = sitk.Image(8, 8, 8, sitk.sitkInt16)
    img.SetSpacing((0.08, 0.2, 0.08))                         # thick slices: the coarsest spacing is what counts
    f = tmp_path / 'scan.mha'
    sitk.WriteImage(img, str(f))
    planes = [dict(name='inlet', radius=0.15, inlet=True, use=True),       # the inlet is never switched off
              dict(name='cap_1', radius=0.23, inlet=False, use=True),      # 2.3 voxels across: kept
              dict(name='cap_2', radius=0.19, inlet=False, use=True),      # 1.9 voxels across: not cut
              dict(name='cap_3', radius=0.1, inlet=False, use=False, skipped='a stub')]   # already off: its reason stays
    out = {q['name']: q for q in _too_thin_for_the_scan(planes, f)}
    assert out['inlet']['use'] and out['cap_1']['use'] and not out['cap_2']['use']
    assert out['cap_2']['skipped'].startswith('thinner than the scan resolves') and out['cap_3']['skipped'] == 'a stub'


def test_segmentation_config_roundtrip_and_validation(tmp_path):
    p = tmp_path / 'case.yaml'
    write_template(p, surface=None, image='input/scan.nii.gz', image_units='mm', seg_model='aorta_ct',
                   seeds=[{'point': [1, 2, 3], 'direction': [1, 2, 4], 'radius': 1.1}])
    cfg = load_config(p)
    assert cfg.segmentation.image == 'input/scan.nii.gz' and cfg.model.surface is None
    assert cfg.segmentation.seeds[0].radius == 1.1 and cfg.segmentation.seeds[0].direction == [1.0, 2.0, 4.0]
    # a case created from an image has no seeds yet: that loads, and the stage says what is missing
    seedless = tmp_path / 'bad.yaml'
    write_template(seedless, surface=None, image='input/scan.nii.gz')
    assert load_config(seedless).segmentation.seeds == []
    write_template(tmp_path / 'none.yaml', surface=None)                                # neither
    with pytest.raises(ConfigError, match='model.surface or segmentation.image'):
        load_config(tmp_path / 'none.yaml')


def test_segment_stage_refuses_without_seeds(tmp_path):
    """A case created from an image loads without seeds; the stage is what asks for them."""
    from miros.case import Case
    from miros.stages import segment
    (tmp_path / 'input').mkdir()
    img = tmp_path / 'input' / 'scan.nii.gz'
    img.write_bytes(b'not a real volume')
    write_template(tmp_path / 'case.yaml', surface=None, image='input/scan.nii.gz')
    case = Case(tmp_path)
    assert segment.enabled(case)
    with pytest.raises(ConfigError, match='seeds'):
        segment.run(case)


def test_seqseg_config_is_chosen_per_model_and_checked(tmp_path):
    """SeqSeg 2.1 ships a `global` config with no ADD_RADIUS, which dies mid-trace: catch it up front."""
    from miros.case import Case
    from miros.stages.segment import _config_name, _seqseg_configs
    (tmp_path / 'input').mkdir()
    (tmp_path / 'input' / 'scan.nii.gz').write_bytes(b'x')
    p = tmp_path / 'case.yaml'
    write_template(p, surface=None, image='input/scan.nii.gz', seg_model='aorta_ct',
                   seeds=[{'point': [0, 0, 0], 'direction': [0, 0, 1], 'radius': 1.0}])
    available = _seqseg_configs()
    if not available:
        pytest.skip('seqseg is not installed')
    assert _config_name(Case(tmp_path)) == MODELS['aorta_ct']['config']
    from miros.config_edit import set_values
    set_values(p, {'segmentation.config_name': 'no_such_config'})
    with pytest.raises(ConfigError, match='available'):
        _config_name(Case(tmp_path))
    if 'global' in available and 'ADD_RADIUS' not in available['global'].read_text(encoding='utf-8'):
        set_values(p, {'segmentation.config_name': 'global'})
        with pytest.raises(ConfigError, match='ADD_RADIUS'):
            _config_name(Case(tmp_path))


def test_vtk_image_is_converted_for_seqseg(tmp_path):
    """SeqSeg reads what SimpleITK reads, so a .vti volume is converted once, keeping its geometry."""
    sitk = pytest.importorskip('SimpleITK')
    from miros.case import Case
    from miros.stages.segment import _image_for_seqseg
    (tmp_path / 'input').mkdir()
    grid = pv.ImageData(dimensions=(8, 9, 10), spacing=(0.4, 0.5, 0.6), origin=(1.0, -2.0, 3.0))
    grid.point_data['scalars'] = np.arange(grid.n_points, dtype=np.float32)
    src = tmp_path / 'input' / 'scan.vti'
    grid.save(str(src))
    write_template(tmp_path / 'case.yaml', surface=None, image='input/scan.vti',
                   seeds=[{'point': [1, 1, 4], 'direction': [1, 1, 5], 'radius': 0.5}])
    case = Case(tmp_path)
    out = _image_for_seqseg(case, src)
    assert out.suffix == '.mha' and out.exists()
    img = sitk.ReadImage(str(out))
    assert img.GetSize() == (8, 9, 10)
    assert np.allclose(img.GetSpacing(), (0.4, 0.5, 0.6)) and np.allclose(img.GetOrigin(), (1.0, -2.0, 3.0))
    assert np.allclose(sitk.GetArrayFromImage(img).ravel(order='C'), np.arange(720))
    # an ITK-readable file is passed through untouched
    assert _image_for_seqseg(case, tmp_path / 'input' / 'scan.nii.gz') == tmp_path / 'input' / 'scan.nii.gz'


def test_case_can_carry_its_own_tracing_config(tmp_path):
    """The GUI saves edited SeqSeg settings inside the case; the stage passes that file to SeqSeg."""
    import yaml
    from miros.case import Case
    from miros.config_edit import set_values
    from miros.stages.segment import _config_name, _seqseg_configs
    available = _seqseg_configs()
    if not available:
        pytest.skip('seqseg is not installed')
    (tmp_path / 'input').mkdir()
    (tmp_path / 'input' / 'scan.nii.gz').write_bytes(b'x')
    p = tmp_path / 'case.yaml'
    write_template(p, surface=None, image='input/scan.nii.gz', seg_model='aorta_ct',
                   seeds=[{'point': [0, 0, 0], 'direction': [0, 0, 1], 'radius': 1.0}])
    own = tmp_path / 'input' / 'seqseg_config.yaml'
    full = yaml.safe_load(available[MODELS['aorta_ct']['config']].read_text(encoding='utf-8'))
    full['MAGN_RADIUS'] = 1.5
    own.write_text(yaml.safe_dump(full))
    set_values(p, {'segmentation.config_name': 'input/seqseg_config.yaml'})
    assert _config_name(Case(tmp_path)) == str(own.with_suffix(''))     # what SeqSeg's --config-name wants
    # a config missing settings is caught before the run, not an hour in
    thin = yaml.safe_dump({k: v for k, v in list(full.items())[:5]})
    own.write_text(thin)
    with pytest.raises(ConfigError, match='missing'):
        _config_name(Case(tmp_path))
    set_values(p, {'segmentation.config_name': 'input/gone.yaml'})
    with pytest.raises(ConfigError, match='no such file'):
        _config_name(Case(tmp_path))


def test_a_cut_is_a_box_that_takes_one_vessel_end():
    """A cut removes the wall in its box and nothing else: not the model, not a vessel crossing the box."""
    from miros.geometry.caps import boundary_loops
    from miros.geometry.clip import clip_with_planes
    tube = pv.Cylinder(center=(0, 0, 0), direction=(0, 0, 1), radius=0.5, height=6,
                       resolution=60, capping=True).triangulate().clean().subdivide(2)

    def cut(mesh, **extra):
        plane = dict(name='c', origin=[0, 0, 2.5], normal=[0, 0, 1], radius=0.5, inlet=True)
        plane.update(extra)
        return pv.wrap(clip_with_planes(mesh, [plane])), plane

    out, _ = cut(tube)
    loops = boundary_loops(out)
    assert len(loops) == 1 and out.n_points > 0.5 * tube.n_points
    z = np.array([q[2] for q in loops[0]])
    assert z.max() - z.min() < 1e-6                      # the rim is flat, not jagged by one cell

    # pointed the other way, the same cut trims the vessel there instead: one opening either way,
    # and the plane records the direction the cut actually used
    out, plane = cut(tube, normal=[0, 0, -1])
    assert len(boundary_loops(out)) == 1
    assert plane['normal'] in ([0.0, 0.0, -1.0], [-0.0, -0.0, 1.0])

    out, _ = cut(tube, origin=[0, 0, 0])                 # part way along, a cut trims the vessel there
    assert len(boundary_loops(out)) == 1 and 0.4 < out.n_points / tube.n_points < 0.7

    # aimed at the long side of the vessel, the cut takes the short one instead of eating the model
    out, plane = cut(tube, origin=[0, 0, -2.5], box_width=2.0)
    assert out.n_points > 0.6 * tube.n_points and plane['normal'][2] < 0

    # a vessel crossing the box keeps its wall: only the end the cut points at is opened
    side = pv.Cylinder(center=(0.0, 0.9, 2.8), direction=(0, 1, 0), radius=0.2, height=2.0,
                       resolution=40, capping=True).triangulate().clean()
    both = tube.merge(side).triangulate().clean()
    out, _ = cut(both, box_width=1.2)
    assert out.n_points > 0.5 * both.n_points

    # the box bounds the damage: nothing outside it is touched, whatever the cut is asked to do
    out, _ = cut(tube, box_width=0.6, box_length=0.8)
    assert abs(out.bounds[4] - tube.bounds[4]) < 1e-6      # the far end of the vessel is untouched
    assert out.bounds[5] <= 2.5 + 0.4                      # and nothing much survives past the cut


def test_a_line_cell_does_not_derail_a_cut():
    """VTK numbers verts and lines before polygons: a stray line cell must not shift the cell ids."""
    import vtk
    from miros.geometry.clip import clip_with_planes, triangles_only
    from miros.geometry.caps import boundary_loops
    tube = pv.Cylinder(center=(0, 0, 0), direction=(0, 0, 1), radius=0.5, height=6,
                       resolution=60, capping=True).triangulate().clean()
    line = pv.PolyData()
    line.points = np.array([[0.0, 0.0, -2.0], [0.0, 0.0, -1.0]])
    line.lines = np.array([2, 0, 1])
    mixed = tube.merge(line)
    assert mixed.n_lines and mixed.GetCellType(0) == vtk.VTK_LINE      # a line comes first
    assert triangles_only(mixed).n_cells == tube.n_cells
    out = pv.wrap(clip_with_planes(mixed, [dict(name='c', origin=[0, 0, 2.5], normal=[0, 0, 1],
                                                radius=0.5, inlet=True)]))
    assert len(boundary_loops(out)) == 1 and out.n_points > 0.5 * tube.n_points


def test_a_cut_leaves_a_neighbouring_opening_alone():
    """Flattening a fresh rim must not drag a nearby opening onto the same plane."""
    from miros.geometry.clip import clip_with_planes
    from miros.geometry.caps import boundary_loops
    tube = pv.Cylinder(center=(0, 0, 0), direction=(0, 0, 1), radius=0.6, height=3,
                       resolution=60, capping=False).triangulate().clean()      # open at both ends
    out = pv.wrap(clip_with_planes(tube, [dict(name='c', origin=[0, 0, -1.2], normal=[0, 0, -1],
                                               radius=0.6, inlet=True)]))
    loops = boundary_loops(out)
    assert len(loops) == 2, 'the far rim was pulled onto the cut plane'
    z = sorted(float(np.mean([q[2] for q in l])) for l in loops)
    assert abs(z[0] - (-1.2)) < 1e-3 and abs(z[1] - 1.5) < 1e-3


def test_nothing_cut_is_an_error_not_a_closed_surface():
    """A run must not continue with a still-closed surface and a message saying it was clipped."""
    from miros.geometry.clip import clip_with_planes
    tube = pv.Cylinder(center=(0, 0, 0), direction=(0, 0, 1), radius=0.5, height=6,
                       resolution=60, capping=True).triangulate().clean()
    with pytest.raises(ValueError, match='no cut opened'):
        clip_with_planes(tube, [dict(name='far away', origin=[50, 50, 50], normal=[0, 0, 1], radius=0.5)])
