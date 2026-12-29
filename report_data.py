"""Read-only report snapshot. All values come from the app's actual solvers."""
from __future__ import annotations

from collections import defaultdict
from copy import deepcopy
from decimal import Decimal
import json
import math

import beam_stress_calculator as tube
import frame_workspace as workspace
from simple_analysis import cg_snapshot
from simple_report import _checks
from lug_engine import calculate as check_lug

LABELS = {"coil_cg": "Center of gravity", "tube_load": "Coil analysis",
          "shipping_frame": "Shipping frame analysis", "lifting_lug": "Pin and lug hole"}
CODES = dict(zip(LABELS, ("C", "T", "F", "L")))
METHODS = {"detailed": "Detailed", "simplified": "Simplified"}


def _tube(d):
    length = d["tube_length"]
    if None in (length, d["support_a"], d["support_b_offset"], d["tube_od"], d["tube_id"], d["young_modulus"]):
        raise ValueError("Complete the tube dimensions, supports and elastic modulus.")
    right = float(Decimal(str(length)) - Decimal(str(d["support_b_offset"])))
    b = tube.Beam(length, d["support_a"], right, d["tube_od"], d["tube_id"],
                  d["young_modulus"], d["allowable_stress"] or 0.)
    loads = []
    if d["tube_weight"]:
        loads.append(tube.Load("Tube self-weight", "uniform", -d["tube_weight"], 0., length))
    for ident in d["force_ids"]:
        k = f"force_{ident}_"
        point = d[k+"kind"] == "Point load"
        start, end = ((d[k+"position"], None) if point else
                      ((0., length) if d[k+"full"] else (d[k+"start"], d[k+"end"])))
        force = d[k+"magnitude"]
        if force is None or start is None or (not point and end is None):
            raise ValueError(f"Complete force {ident} and its location.")
        if d[k+"direction"] == "Downward":
            force = -force
        loads.append(tube.Load(f"Force {ident}", "point" if point else "uniform", force, start, end))
    s = tube.solve_beam(b, loads)
    tube._require_verified(s)
    if not s.loads:
        raise ValueError("Enter tube weight or an applied load before reporting a tube result.")
    m = tube.peak(s, "moment")
    v = tube.peak(s, "deflection")
    return dict(solution=s, stress=abs(m.value)/b.modulus, x=m.x, side=m.side,
                disp=abs(v.value), vx=v.x, limit=b.allowable or None)


def _design_key(m, method):
    # Group geometry only. Different section cuts and pin locations require different views.
    spec = {k: m[k] for k in ("beams", "pins", "blocks", "coils", "rods", "loads")}
    if method == "simplified":
        settings = m["analysis"]["simple"]
        spec["holes"] = {k: (x["holes"], x["selected"]) for k, x in settings["beams"].items()}
        spec["cuts"] = {k: x["radius"] for k, x in settings["seats"].items()}
    return json.dumps(spec, sort_keys=True, separators=(",", ":"))


def _isolated(value):
    m, plan, results = value
    for station in plan["stations"]:
        entries = [r for r in results if r["station"] == station["id"]]
        pins = station["pins"]
        checks = []
        for r in entries:
            for label, demand, limit, ratio, status, alert in _checks(plan, r):
                checks.append((r["beam"], r["mode"], label, demand, limit, ratio, status, alert))
        main = max(entries, key=lambda r: abs(r["peaks"]["stress"]["stress"]))
        peak = main["peaks"]["stress"]
        yield dict(method="simplified", model=m, plan=plan, st=station,
                   station=station["id"], entries=entries, checks=checks,
                   total=station["total"], coil=station["coil"], frame=station["frame"],
                   factor=plan["factor"], bid=main["beam"], mode=main["mode"],
                   x=peak["x"], stress=abs(peak["stress"]),
                   disp=max(abs(r["peaks"]["v"]["v"]) for r in entries),
                   pins=[("Left", pins["a"], pins["left"]), ("Right", pins["b"], pins["right"])] if pins else [],
                   warnings=list(plan["warnings"]))


def _detailed(sol, station):
    m = sol.model
    rows = sol.beam_results
    bid = max(rows, key=lambda k: abs(rows[k]["peak_stress"]["stress"]))
    peak = rows[bid]["peak_stress"]
    checks = []
    coupled = m["analysis"].get("coupled_bending")
    mode = ("Free lateral" if m["analysis"].get("free_lateral", True) else "Restrained") if coupled else "Planar"
    for key, label, kind, items in [
        ("beam", "Bending (psi)", "frame", [(i, r["peak_stress"]["stress"]) for i, r in rows.items()]),
        ("rod", "Rod tension (psi)", "rod", [(r["id"], r["stress"]) for r in sol.rods]),
    ]:
        limit = m["loading"].get("allowable_"+key) or None
        for ident, demand in items:
            demand = abs(demand)
            checks.append((ident, mode, label, demand, limit, demand/limit if limit else None,
                           ("PASS" if demand <= limit else "FAIL") if limit else "No limit",
                           " · above yield" if demand > m["materials"][kind]["Fy"] else ""))
    warnings = []
    if any(p["force"] < -1e-7 for p in sol.reactions):
        warnings.append("A signed support reaction is negative. Review the actual lift restraints.")
    if coupled and any(b["section_type"] == "Custom properties" for b in m["beams"]):
        warnings.append("Custom section stresses use a bounding rectangle. Verify the material outline.")
    return dict(method="detailed", model=m, solution=sol, station=station, checks=checks,
                total=sol.checks["total_downward"], coil=sol.checks["coil_load_per_frame"],
                factor=m["loading"]["factor"], bid=bid, mode=mode, x=peak["x"],
                stress=abs(peak["stress"]), disp=max(abs(r["peak_deflection"]["v"]) for r in rows.values()),
                pins=[(r["id"], r["x"], r["force"]) for r in sol.reactions], warnings=warnings)


def collect(project, method=None, progress=None):
    """Run saved inputs in isolation. Retain each failed case explicitly."""
    if not project["calculations"]:
        raise ValueError("Save at least one calculation to generate a report.")
    if method not in (None, "simplified", "detailed", "both"):
        raise ValueError("Unknown reporting method.")
    out = dict(name=project["name"], records=[], cg=[], tube=[], cases=[], lug=[],
               issues=[], notes=[], method=method, packages=[])
    counts = defaultdict(int)
    for index, row in enumerate(project["calculations"]):
        if progress:
            progress(index, row["name"])
        d, kind = deepcopy(row["inputs"]), row["kind"]
        counts[kind] += 1
        rec = dict(code=f"{CODES[kind]}{counts[kind]:02d}", kind=kind, name=row["name"], inputs=d)
        out["records"].append(rec)
        try:
            if kind == "coil_cg":
                weight, cg = cg_snapshot(d)
                out["cg"].append(dict(rec, weight=weight, cg=cg, length=d["cg_tube_length"]))
            elif kind == "tube_load":
                out["tube"].append(dict(rec, **_tube(d)))
            elif kind == "lifting_lug":
                out["lug"].append(dict(rec, result=check_lug(d)))
            else:
                paired = d.get("schema") == workspace.SCHEMA
                if paired:
                    allocation = workspace.allocation(d)
                    out["packages"].append(dict(rec, **allocation, a=d["package"]["a"], b=d["package"]["b"]))
                    result = workspace.solve_all(d, method=method)
                else:
                    result = {"Single": workspace.solve_single(d, method=method)}
                for station, pair in result.items():
                    for key, message in pair["errors"].items():
                        out["issues"].append((rec["code"], station, METHODS[key], message))
                    for key in workspace.selected_methods(d, method):
                        value = pair[key]
                        if value is None:
                            continue
                        cases = _isolated(value) if key=="simplified" else [_detailed(value, station)]
                        for item in cases:
                            item.update(rec, paired=paired, design=_design_key(item["model"], key))
                            item["ref"] = item["code"] + " / " + str(item["station"])
                            out["cases"].append(item)
        except (ValueError, KeyError, ArithmeticError, TypeError, RuntimeError, IndexError) as exc:
            msg = str(exc) or "Incomplete inputs."
            if isinstance(exc, (KeyError, TypeError)):
                msg = "Complete all required fields in this saved calculation."
            out["issues"].append((rec["code"], "—", LABELS[kind], msg))
    for f in out["packages"]:
        matches = [c["code"] for c in out["cg"] if all(math.isclose(f[k], c[k], abs_tol=1e-6, rel_tol=1e-8)
                                                       for k in ("weight", "cg"))]
        f["match"] = ", ".join(matches) or "—"
        if out["cg"] and not matches:
            out["notes"].append(f"{f['code']} has no matching weight and CG among the selected CG records. Check the saved package inputs.")
    pins = [(force, c, ident) for c in out["cases"] for ident, _, force in c["pins"]]
    out["largest_pin"] = max(pins, key=lambda x:x[0]) if pins else None
    if out["largest_pin"]:
        peak = out["largest_pin"][0]
        for lug in out["lug"]:
            load = lug["result"]["P"]
            if not math.isclose(load, peak, abs_tol=.005, rel_tol=1e-7):
                out["notes"].append(f"{lug['code']} uses {load:,.2f} lbf. The largest selected frame reaction is {peak:,.2f} lbf. Confirm which frame this independent hole check covers.")
    return out
