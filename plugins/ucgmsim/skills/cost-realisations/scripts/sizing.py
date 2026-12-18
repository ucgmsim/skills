"""How big a realisation's low-frequency run is: the size measure the cost model is fitted on.

Pure standard library, so it runs anywhere; it reads only the realisation's
own JSON. The realisation must already have a `domain` section
(`size_realisations.py` generates one on a copy when it doesn't).

SW4 (the default solver)
    padded_points  grid points of the refined mesh with SW4's supergrid sponge
                   on every side and below, layer by layer
                   (as realtime_simulation_workflow/bin/size_domain.py counts them)
    steps          (duration + prefilter pre-roll) / dt, with
                   dt = K x CFL x finest spacing; K from SW4's logs:
                   1.0335e-4 s/m with topography, 1.1702e-4 s/m without
                   (topography_runs' NeSI 0.5 Hz logs, median of 81 runs each)
    point_steps    padded_points x steps

    These are predictions, not SW4's own counts: SW4 adds a curvilinear zone
    under topography and steep terrain shortens dt. The fitted cost per
    point-step absorbs the average of that, and its spread carries the rest,
    which is why the cautious figure is the 90th percentile.

EMOD3D
    nx, ny, nz, nt as create-e3d-par writes them: h = resolution (km),
    nz = depth/h + 1 (+1 more for the velocity model), dt = h / 20,
    nt = (duration + 3 / flo) / dt with flo = min_vs / (5 h).
"""

from __future__ import annotations

import math

#: Per-version SW4 defaults (ucgmsim/workflow default_parameters, read 2026-12-18,
#: v2026.12.4). Used only when the realisation has no `refinements`/`sw4` section.
#: Refinements have changed in place under one version name before (0.5 Hz deep
#: grid 400 -> 800 m), so prefer the realisation's own sections.
SW4_DEFAULTS = {
    "26.7.1Hz": {
        "refinements": [(100.0, 3000.0), (200.0, 25000.0)],
        "unbounded": 400.0,
        "supergrid_m": 12000.0,
        "cfl": 1.3,
        "fc2": 1.11647,
        "topography": True,
    },
    "26.7.0.5Hz": {
        "refinements": [(200.0, 3000.0), (400.0, 25000.0)],
        "unbounded": 800.0,
        "supergrid_m": 12000.0,
        "cfl": 1.3,
        "fc2": 0.558235,
        "topography": True,
    },
    "26.7.0.25Hz": {
        "refinements": [(400.0, 4800.0)],
        "unbounded": 800.0,
        "supergrid_m": 12000.0,
        "cfl": 1.3,
        "fc2": 0.279117,
        "topography": True,
    },
}
#: EMOD3D resolution (km) by defaults version, for realisations without a `resolution` section.
EMOD3D_RESOLUTION_KM = {"24.2.2.1": 0.1, "24.2.2.2": 0.2, "24.2.2.4": 0.4}

#: dt / (CFL x finest spacing), s/m, from SW4's logs (see the module docstring).
K_TOPO = 1.0335e-4
K_FLAT = 1.1702e-4
#: Pre-roll x fc2: ucgmsim/sw4#23 starts 4.5 s early at 1 Hz (fc2 1.116), 9 s at 0.5 Hz.
PREROLL_TIMES_FC2 = 5.024
SW4_DEFAULT_SUPERGRID_GP = 30
EARTH_RADIUS_KM = 6371.0


def _distance_km(a: dict, b: dict) -> float:
    lat1, lon1, lat2, lon2 = map(math.radians, (a["latitude"], a["longitude"], b["latitude"], b["longitude"]))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(h))


def domain_of(realisation: dict) -> tuple[float, float, float, float]:
    """Extent x, extent y, depth (km) and duration (s) of the realisation's domain."""
    domain = realisation.get("domain")
    if not domain or not isinstance(domain.get("domain"), list):
        raise ValueError("realisation has no domain section: run size_realisations.py, which generates one")
    corners = domain["domain"]
    return (
        _distance_km(corners[0], corners[1]),
        _distance_km(corners[1], corners[2]),
        float(domain["depth"]),
        float(domain["duration"]),
    )


def _command(commands: list[dict], name: str) -> dict | None:
    return next((c for c in commands if c.get("name") == name), None)


def sw4_settings(realisation: dict) -> dict:
    """Refinements, sponge, CFL, prefilter and topography: the realisation's own, else its defaults'."""
    version = realisation.get("metadata", {}).get("defaults_version", "")
    fallback = SW4_DEFAULTS.get(version)
    used_defaults = []
    if "refinements" in realisation:
        r = realisation["refinements"]
        refinements = [(float(x["resolution"]), float(x["bottom"])) for x in r["refinements"]]
        unbounded = float(r["unbounded_refinement_resolution"])
    elif fallback:
        refinements, unbounded = fallback["refinements"], fallback["unbounded"]
        used_defaults.append("refinements")
    else:
        raise ValueError(
            f"no refinements in the realisation and no SW4 defaults known for {version!r}: "
            "pass a realisation generated with SW4 defaults (26.7.*)"
        )
    commands = realisation.get("sw4", {}).get("commands")
    if commands is None:
        if not fallback:
            raise ValueError(f"no sw4 section and no SW4 defaults known for {version!r}")
        used_defaults.append("sw4")
        return {
            "refinements": refinements,
            "unbounded": unbounded,
            "supergrid_m": fallback["supergrid_m"],
            "supergrid_gp": None,
            "cfl": fallback["cfl"],
            "fc2": fallback["fc2"],
            "topography": fallback["topography"],
            "used_defaults": used_defaults,
        }
    supergrid = (_command(commands, "supergrid") or {}).get("parameters", {}) or {}
    developer = (_command(commands, "developer") or {}).get("parameters", {}) or {}
    prefilter = (_command(commands, "prefilter") or {}).get("parameters", {}) or {}
    return {
        "refinements": refinements,
        "unbounded": unbounded,
        "supergrid_m": supergrid.get("width"),
        "supergrid_gp": supergrid.get("gp"),
        "cfl": float(developer.get("cfl") or 1.3),
        "fc2": prefilter.get("fc2"),
        "topography": _command(commands, "topography") is not None,
        "used_defaults": used_defaults,
    }


def _layers_for_depth(refinements: list[tuple[float, float]], unbounded: float, depth_m: float):
    """workflow.realisations.Refinements.refinements_for_depth, on (resolution, bottom) pairs."""
    layers = []
    for resolution, bottom in refinements:
        layers.append([resolution, min(bottom, depth_m)])
        if bottom >= depth_m:
            break
    else:
        layers.append([unbounded, depth_m])
    if len(layers) >= 2:
        layers[-1][1] = max(layers[-2][1] + layers[-1][0] * 2, layers[-1][1])
    return layers


def sw4_size(realisation: dict, topography: bool | None = None) -> dict:
    """SW4's predicted padded grid points and time steps. `topography` overrides the realisation's."""
    x_km, y_km, depth_km, duration = domain_of(realisation)
    s = sw4_settings(realisation)
    return sw4_size_from(x_km, y_km, depth_km, duration, s, topography)


def sw4_size_from(
    x_km: float, y_km: float, depth_km: float, duration: float, s: dict, topography: bool | None = None
) -> dict:
    """sw4_size on a domain's extents and settings (as sw4_settings returns, or SW4_DEFAULTS[version])."""
    topo = s["topography"] if topography is None else topography
    coarsest = max(r for r, _ in _layers_for_depth(s["refinements"], s["unbounded"], depth_km * 1000))
    width_m = float(s["supergrid_m"]) if s.get("supergrid_m") is not None else float(
        s.get("supergrid_gp") or SW4_DEFAULT_SUPERGRID_GP
    ) * coarsest
    area_m2 = (x_km * 1000 + 2 * width_m) * (y_km * 1000 + 2 * width_m)
    points, top = 0.0, 0.0
    for resolution, bottom in _layers_for_depth(s["refinements"], s["unbounded"], depth_km * 1000 + width_m):
        points += (bottom - top) * area_m2 / resolution**3
        top = bottom
    finest = min([r for r, _ in s["refinements"]] + [s["unbounded"]])
    dt = (K_TOPO if topo else K_FLAT) * s["cfl"] * finest
    preroll = PREROLL_TIMES_FC2 / float(s["fc2"]) if s.get("fc2") else 0.0
    steps = (duration + preroll) / dt
    return {
        "extent_x_km": x_km,
        "extent_y_km": y_km,
        "depth_km": depth_km,
        "duration_s": duration,
        "finest_m": finest,
        "topography": topo,
        "padded_points": points,
        "steps": steps,
        "point_steps": points * steps,
        "used_defaults": "+".join(s.get("used_defaults", [])),
    }


def emod3d_size(realisation: dict, resolution_km: float | None = None) -> dict:
    """EMOD3D's grid and time steps, as create-e3d-par computes them.

    Resolution: `resolution_km`, else the realisation's `resolution` section, else
    its 24.2.2.x defaults, else the finest SW4 refinement (a 26.7 realisation costed
    for EMOD3D; the caller should say so)."""
    x_km, y_km, depth_km, duration = domain_of(realisation)
    source = "given"
    if resolution_km is None:
        if "resolution" in realisation:
            resolution_km, source = float(realisation["resolution"]["resolution"]), "realisation"
        else:
            version = realisation.get("metadata", {}).get("defaults_version", "")
            if version in EMOD3D_RESOLUTION_KM:
                resolution_km, source = EMOD3D_RESOLUTION_KM[version], "defaults"
            else:
                resolution_km = sw4_settings(realisation)["refinements"][0][0] / 1000
                source = "finest SW4 refinement"
    h = resolution_km
    nx, ny = int(x_km / h + 0.5), int(y_km / h + 0.5)
    nz = int(depth_km / h + 0.5) + 1
    min_vs = float(realisation.get("velocity_model", {}).get("min_vs", 0.5))
    flo = min_vs / (5 * h)
    dt = h / 20
    nt = int(round((duration + 3 / flo) / dt))
    return {
        "extent_x_km": x_km,
        "extent_y_km": y_km,
        "depth_km": depth_km,
        "duration_s": duration,
        "resolution_km": h,
        "resolution_source": source,
        "nx": nx,
        "ny": ny,
        "nz": nz,
        "nt": nt,
        "points": nx * ny * nz,
        "point_steps": nx * ny * nz * nt,
    }
