"""Shared package loading and independent frame designs for stations A and B.

The package is the only source of longitudinal inputs. The existing solvers
consume copies of ordinary single-design models, with weight split before
self-weight, local loads and load factors are applied by each solver.
"""
from copy import deepcopy
from math import isfinite, isclose

from frame_models import default_model
from simple_config import DISTRIBUTIONS, METHOD_KEYS, PINS, SOURCES, STATIONS, new_config, sync

SCHEMA = "frame-workspace/1"
_FIELDS = {"weight", "cg", "a", "b", "factor", "include_water", "water", "water_cg"}


def selected_methods(data, method=None):
    """Return the active solver keys for either a paired or a single design.

    Phase 4 paired records always ran both methods, even if individual models
    had a preferred display method. Preserve that behaviour on first open.
    """
    if method is None:
        if data.get("schema") == SCHEMA:
            method = data.get("method", "both")
        else:
            method = data["analysis"].get("method", "detailed")
    if method not in METHOD_KEYS:
        raise ValueError("Choose Detailed only, Simplified only or Both.")
    return ("detailed", "simplified") if method == "both" else (method,)


def _check_package(p):
    if not isinstance(p, dict) or set(p) != _FIELDS or type(p["include_water"]) is not bool:
        raise ValueError("Invalid shared package inputs.")
    for key in _FIELDS - {"include_water"}:
        v = p[key]
        if v is None:
            continue  # A draft can be saved until all dimensions are known.
        if type(v) not in (int, float) or not -1e14 <= v <= 1e14 or not isfinite(v):
            raise ValueError(f"Invalid package value for {key}.")
        if key in ("weight", "water") and v < 0:
            raise ValueError("Package and water weights must be nonnegative.")
        if key == "factor" and v < 0.001:
            raise ValueError("The load multiplier must be at least 0.001.")


def _effective(p):
    """Return available totals while allowing incomplete input during editing."""
    w, x = p["weight"], p["cg"]
    if not p["include_water"]:
        return w, x
    water, wx = p["water"], p["water_cg"]
    if w is None or not water:
        return None, None
    total = w + water
    if x is None or wx is None:
        return total, None
    return total, (w * x + water * wx) / total


def allocation(w):
    """Unfactored coil reactions, including optional water and excluding frames."""
    p = w["package"]
    _check_package(p)
    if p["include_water"] and (not p["water"] or p["water_cg"] is None):
        raise ValueError("Enter a positive water weight and its CG, or disable separate water.")
    weight, cg = _effective(p)
    a, b = p["a"], p["b"]
    if None in (weight, cg, a, b):
        raise ValueError("Enter package weight, Xcg and both frame station locations.")
    if p["factor"] is None:
        raise ValueError("Enter the shared load multiplier.")
    if b <= a:
        raise ValueError("Station B must be to the right of station A.")
    if not a <= cg <= b:
        raise ValueError("The package CG must be between stations A and B for lift-only reactions.")
    # Match the longitudinal equilibrium calculation in station_weights().
    rb = weight * (cg - a) / (b - a)
    rb = min(weight, max(0.0, rb))  # handle floating-point rounding exactly at B
    return dict(weight=weight, cg=cg, A=weight - rb, B=rb)


def _apply_package(model, station, p, loads, *, sync_simple=True):
    lo, analysis = model["loading"], model["analysis"]
    weight, cg = _effective(p)
    shares = {"A": None, "B": None}
    if loads is not None:
        if weight:
            shares = {k: loads[k] / weight for k in ("A", "B")}
        else:
            # A zero-weight case may still have frame gravity and external loads.
            fraction = (cg - p["a"]) / (p["b"] - p["a"])
            shares = dict(A=1 - fraction, B=fraction)
    lo.update(frames=2, equal_frames=False, frame_share=shares[station],
              coil_weight=weight, factor=p["factor"])
    if not sync_simple:
        return
    if "simple" not in analysis:
        analysis["simple"] = new_config(model)
        if not lo["self_weight"]:
            analysis["simple"]["frame_weight"] = 0.0
    s = analysis["simple"]
    sync(model, s)
    # Both methods use the effective values above. A second water addition
    # in the isolated-beam solver would count the water twice.
    s.update(stations=STATIONS[1], cg=cg, include_water=False, water=0.0, water_cg=None,
             coordinates=[dict(X=p[k.lower()], share=shares[k]) for k in ("A", "B")])


def sync_workspace(w):
    """Refresh derived fields in place, even for an incomplete workspace."""
    p = w["package"]
    _check_package(p)
    try:
        loads = allocation(w)
    except ValueError:
        loads = None  # Never retain results or fractions from an earlier valid CG.
    for station in ("A", "B"):
        if w[station] is not None:
            _apply_package(w[station], station, p, loads)
    return w


def new_workspace(model=None):
    """Build an empty paired design, or copy a legacy design without editing it."""
    m = default_model() if model is None else deepcopy(model)
    lo = m["loading"]
    if model is None:
        lo["self_weight"] = True
        # Use the design lift lines by default even though no pins exist yet.
        m["analysis"]["simple"] = new_config(m)
        m["analysis"]["simple"]["pins"] = PINS[0]
    s = m["analysis"].get("simple", {})
    coords = s.get("coordinates", [])
    p = dict(
        weight=lo["coil_weight"], factor=lo["factor"], cg=s.get("cg"),
        a=coords[0]["X"] if coords else None,
        b=coords[1]["X"] if len(coords) > 1 else None,
        include_water=s.get("include_water", False),
        water=s.get("water", 0.0), water_cg=s.get("water_cg"),
    )
    return sync_workspace(dict(schema=SCHEMA, package=p, A=m, B=None))


def validate_workspace(w):
    """Validate the saved design envelope and each editor model before restore."""
    from calculation_data import _check_frame

    if (not isinstance(w, dict) or set(w) - {"method"} != {"schema", "package", "A", "B"}
            or w["schema"] != SCHEMA):
        raise ValueError("Invalid two-station workspace.")
    _check_package(w["package"])
    result = dict(schema=SCHEMA, package=deepcopy(w["package"]), B=None)
    if "method" in w:
        selected_methods(w)
        result["method"] = w["method"]
    for station in ("A", "B"):
        m = w[station]
        if station == "B" and m is None:
            continue
        if not isinstance(m, dict) or not isinstance(m.get("analysis"), dict):
            raise ValueError(f"Frame {station} needs a design.")
        if "simplified" in selected_methods(w) and not isinstance(m["analysis"].get("simple"), dict):
            raise ValueError(f"Frame {station} needs simplified analysis settings.")
        try:
            result[station] = _check_frame(m)
        except (TypeError, ValueError, KeyError, AttributeError, IndexError) as exc:
            raise ValueError(f"Frame {station} cannot be opened. {exc}") from exc
    return sync_workspace(result)


def _simplified(m, station, p, loads):
    from simple_analysis import build_plan, solve_plan

    s = m["analysis"]["simple"]
    if s["distribution"] == DISTRIBUTIONS[2]:
        raise ValueError("Direct seat forces bypass the shared CG. Choose equal seats or relative shares.")
    if s["weight_source"] == SOURCES[3]:
        raise ValueError("Keep frame weight separate from the package for two-station loading.")
    plan = build_plan(m, station_id=station)
    if not isclose(plan["stations"][0]["coil"], loads[station], abs_tol=1e-7, rel_tol=1e-10):
        raise ValueError("The simplified coil load does not match the shared package allocation.")
    if p["include_water"]:
        plan["notes"].insert(
            0, f'Package includes {p["weight"]:.9g} lbf at X = {p["cg"]:.9g} in and '
               f'{p["water"]:.9g} lbf of water at X = {p["water_cg"]:.9g} in. '
               f'Combined Xcg = {loads["cg"]:.9g} in.'
        )
    return m, plan, solve_plan(m, plan)


def _solve_case(design, methods, *, station=None, package=None, loads=None, progress=None):
    """Isolate each requested solve. A failure in one never discards its sibling."""
    from numpy.linalg import LinAlgError
    from shapely.errors import GEOSException

    case = dict(detailed=None, simplified=None, errors={})
    for key in methods:
        if progress is not None:
            progress(station, key)
        m = deepcopy(design)
        m["analysis"]["method"] = key
        try:
            if station is not None:
                _apply_package(m, station, package, loads, sync_simple=(key == "simplified"))
            if key == "simplified":
                if station is not None:
                    case[key] = _simplified(m, station, package, loads)
                else:
                    from simple_analysis import build_plan, solve_plan
                    if "simple" not in m["analysis"]:
                        raise ValueError("Set up Simplified Beam Analysis before calculating.")
                    plan = build_plan(m)
                    case[key] = (m, plan, solve_plan(m, plan))
            else:
                from frame_engine import solve_frame
                solution = solve_frame(m)
                if station is not None and not isclose(
                    solution.checks["coil_load_per_frame"], loads[station],
                    abs_tol=1e-7, rel_tol=1e-10,
                ):
                    raise ValueError("The detailed coil load does not match the shared package allocation.")
                case[key] = solution
        except (ValueError, KeyError, TypeError, IndexError, ArithmeticError,
                LinAlgError, GEOSException, RuntimeError) as exc:
            case["errors"][key] = str(exc) or "Could not solve this frame."
    return case


def solve_single(m, *, method=None):
    """Use a legacy single design's own independent loading settings."""
    return _solve_case(m, selected_methods(m, method))


def solve_all(w, progress=None, *, method=None):
    """Solve only requested methods at A and B. Shared input errors block both stations."""
    methods = selected_methods(w, method)
    loads = allocation(w)
    return {
        station: _solve_case(
            w[station] if w[station] is not None else w["A"], methods,
            station=station, package=w["package"], loads=loads, progress=progress,
        )
        for station in ("A", "B")
    }
