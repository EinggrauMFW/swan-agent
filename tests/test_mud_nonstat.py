"""Mud (Ng 2000) in time-varying runs: the Demak nest went NaN when a node flooded on the rising
tide under an uncapped mud layer (Dec 2026)."""
import numpy as np
import pytest

from swanagent import providers as PV


def _island_grid():
    """Elevation grid at 0.55x the computational spacing, 2 m deep, with one dry pixel (+0.5 m)
    that sits between the points the old neighbour sampling looked at (Demak, node 59,46)."""
    lon = np.round(np.arange(0.0, 0.0201, 0.00055), 6)
    lat = np.round(np.arange(0.0, 0.0201, 0.00055), 6)
    elev = np.full((lat.size, lon.size), -2.0)
    elev[18, 18] = 0.5                       # pixel at (0.0099, 0.0099), next to node (0.01, 0.01)
    return PV.ElevationGrid(lon, lat, elev)


def test_min_depth_around_sees_one_pixel_island():
    b = _island_grid()
    assert b.depth_at([0.01], [0.01])[0] == pytest.approx(2.0)      # nearest/upper pixel misses it
    assert b.min_depth_around([0.01], [0.01])[0] == pytest.approx(-0.5)
    assert b.min_depth_around([0.005], [0.005])[0] == pytest.approx(2.0)


def test_mud_cap_zero_on_node_next_to_dry_pixel():
    from swanagent import request as R
    b = _island_grid()
    g = PV.Grid(0.0, 0.0, 0.02, 0.02, 20, 20)
    arr, n = R._cap_mud(np.full((21, 21), 0.3), g, b, -0.4, 0.5)
    assert arr[10, 10] == 0.0                # node (0.01, 0.01) can be dry: no mud at all
    assert arr[2, 2] == pytest.approx(0.3)   # far from the island the layer is untouched
    assert 1 <= int((arr == 0).sum()) <= 16   # only nodes next to the dry pixel lose their mud


def test_ng_wave_number_negative_when_mud_much_thicker_than_water():
    """Ng (2000) as coded in SWAN 41.51 (KSCIP2/NG): 0.3 m of mud under 5 cm of water gives k < 0
    (what blew up the Demak nest); at the cap (mud <= 0.5 x depth) k stays positive."""
    def k_ng(sig, h, dm, rhom=1300.0, vm=0.0076, rhow=1025.0, vw=1.3e-6):
        k = sig ** 2 / 9.81
        for _ in range(100):
            k = sig ** 2 / (9.81 * np.tanh(k * h))
        zeta, gam = np.sqrt(vm / vw), rhow / rhom
        d = np.sqrt(2 * vm / sig)
        D = dm / d
        ch, sh, c, s = np.cosh(D), np.sinh(D), np.cos(D), np.sin(D)
        b1 = (gam * (-2 * gam ** 2 + 2 * gam - 1 - zeta ** 2) * sh * ch - gam ** 2 * zeta * (ch ** 2 + sh ** 2)
              - (gam - 1) ** 2 * zeta * (ch ** 2 * c ** 2 + sh ** 2 * s ** 2)
              - 2 * gam * (1 - gam) * (zeta * ch + gam * sh) * c)
        b2 = (gam * (-2 * gam ** 2 + 2 * gam - 1 + zeta ** 2) * s * c
              - 2 * gam * (1 - gam) * (zeta * sh + gam * ch) * s)
        b3 = (zeta * ch + gam * sh) ** 2 * c ** 2 + (zeta * sh + gam * ch) ** 2 * s ** 2
        br = k * d * (b1 - b2) / (2 * b3) + gam * k * dm
        return k - br * k / (np.sinh(k * h) * np.cosh(k * h) + k * h)
    sig = 2 * np.pi * np.geomspace(0.03, 1.0, 20)
    assert np.any(k_ng(sig, 0.051, 0.3) < 0)
    for h in (0.06, 0.2, 1.0, 3.0):
        assert np.all(k_ng(sig, h, 0.5 * h) > 0)
