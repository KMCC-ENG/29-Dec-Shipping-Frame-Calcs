"""Detailed frame results, shown after the shared design inspector."""

from __future__ import annotations

import csv
import io

import pandas as pd
import streamlit as st

from frame_calculations import render_calculations
from frame_engine import mesh_check
from frame_geometry import ModelError
from frame_models import model_json
from frame_visuals import chart_csv, force_csv, make_chart, num
from simple_report import _csv, _n, _percent, _show, _table


def _summary(s):
    peak = max(r["peak_stress"]["stress"] for r in s.beam_results.values())
    disp = max(abs(r["peak_deflection"]["v"]) for r in s.beam_results.values())
    rodmax = max((r["tension"] for r in s.rods), default=0.0)
    cols = st.columns(4)
    cols[0].metric("Peak nominal bending stress", num(peak, 1) + " psi")
    cols[1].metric("Max |vertical movement|", num(disp, 6) + " in")
    cols[2].metric("Maximum rod tension", num(rodmax, 2) + " lbf")
    cols[3].metric("Total applied frame load", num(s.checks["total_downward"], 2) + " lbf")

    m = s.model
    coupled = m["analysis"].get("coupled_bending", False)
    free = m["analysis"].get("free_lateral", True)
    if coupled:
        mode = "Free lateral bending" if free else "User-entered lateral constraints"
        st.caption(f"Coupled vertical and lateral bending · {mode}")
        st.caption(
            "Lateral movement is relative to each member’s end-to-end chord."
            if free else
            "Lateral movement follows the entered restraints. Remaining unloaded rigid-body modes "
            "use zero-reaction reference conditions. This movement can include end drift."
        )
        st.caption(
            "Rod and contact forces act vertically. The bending model excludes eccentric-load torsion."
        )
        manual = [b["id"] for b in m["beams"] if b["section_type"] == "Custom properties"]
        if manual:
            st.warning(
                "Manual stress envelope for " + ", ".join(manual)
                + " uses the corners of a bounding rectangle. The peak can lie outside the material. "
                "Draw the actual section to evaluate real fibres."
            )
    else:
        st.caption("Planar bending · Vertical-plane response assumed.")
    if peak > m["materials"]["frame"]["Fy"]:
        st.warning(
            "Calculated nominal bending stress exceeds the entered frame yield strength. "
            "This elastic model excludes plastic redistribution."
        )
    if any(r["stress"] > m["materials"]["rod"]["Fy"] for r in s.rods):
        st.warning("Calculated rod tensile stress exceeds the entered rod yield strength. "
                   "The rod model is linear elastic.")
    st.dataframe(pd.DataFrame([
        {
            "Beam": bid,
            "Name": r["beam"]["name"],
            "Peak nominal stress (psi)": r["peak_stress"]["stress"],
            "At x (in)": r["peak_stress"]["x"],
            "Peak |moment| (lbf·in)": abs(r["peak_moment"]["M"]),
            "Max |movement| (in)": abs(r["peak_deflection"]["v"]),
        }
        for bid, r in s.beam_results.items()
    ]), hide_index=True, width="stretch")
    if coupled:
        st.dataframe(pd.DataFrame([
            {
                "Beam": bid,
                "Max |lateral movement| (in)": abs(r["peak_lateral_deflection"]["w"]),
                "Peak |lateral moment| (lbf·in)": abs(r["peak_lateral_moment"]["lateral_M"]),
            }
            for bid, r in s.beam_results.items()
        ]), hide_index=True, width="stretch")


def _checks(s):
    loading = s.model["loading"]
    beam_limit = loading.get("allowable_beam") or None
    rod_limit = loading.get("allowable_rod") or None
    checks = [
        (bid, "Nominal bending", abs(r["peak_stress"]["stress"]), beam_limit)
        for bid, r in s.beam_results.items()
    ]
    checks.extend(
        (r["id"], "Rod tension", abs(r["stress"]), rod_limit) for r in s.rods
    )
    for part, check, value, limit in checks:
        ratio = value / limit if limit else None
        status = "No limit" if not limit else ("PASS" if value <= limit else "FAIL")
        yield part, check, value, limit, ratio, status


def _show_checks(checks):
    st.markdown("**Stress checks**")
    _show(_table(
        ("Member", "Check", "Demand (psi)", "Limit (psi)", "Use", "Status"),
        [
            [part, check, _n(value, 3), _n(limit), _percent(ratio), status]
            for part, check, value, limit, ratio, status in checks
        ],
    ))
    st.caption(
        "Each comparison covers only the listed nominal stress. Set optional allowables under Material. "
        "Local bearing, welds, cutout concentrations and lifting holes require separate checks."
    )


def _chart(s, quant, prefix):
    from shipping_frame_calculator import bound_checkbox

    ids = ["All beams", *s.beam_results]
    key = "sf_result_beam_" + quant
    if key in st.session_state and st.session_state[key] not in ids:
        del st.session_state[key]
    view = st.selectbox("Show beam", ids, persist_state="session", key=key)
    q = quant
    coupled = s.model["analysis"].get("coupled_bending", False)
    if coupled and quant in ("M", "V", "v"):
        direction = st.radio("Bending direction", ["Vertical", "Lateral"], horizontal=True,
                             persist_state="session", key="sf_direction_" + quant)
        if direction == "Lateral":
            q = {"M": "lateral_M", "V": "lateral_V", "v": "w"}[quant]
    if quant == "stress":
        surface = st.radio(
            "Stress display", ["Magnitude envelope", "Top surface", "Bottom surface"],
            horizontal=True, persist_state="session", key="sf_stress_display",
        )
        q = {"Magnitude envelope": "stress", "Top surface": "stress_top",
             "Bottom surface": "stress_bottom"}[surface]
        if coupled:
            st.caption("Top and bottom curves show the signed stress of greatest magnitude on each edge. "
                       "The magnitude envelope includes all outline vertices or the bounding corners "
                       "for a manual section.")
    labels = bound_checkbox("Label all detected extrema", value=False, persist_state="session",
                            key="sf_labels_" + quant)
    st.plotly_chart(
        make_chart(s, q, view, labels), width="stretch", key="sf_plot_" + quant,
        config={"displaylogo": False, "scrollZoom": True, "toImageButtonOptions": {
            "format": "png", "filename": prefix + q, "scale": 2,
        }},
    )
    st.caption("Labels identify critical values. Hover for other positions. "
               "Repeated x values show both faces of a jump.")


def _package(workspace, station):
    from frame_workspace import allocation

    p = workspace["package"]
    load = allocation(workspace)
    st.markdown(f"**Frame {station} · Longitudinal load distribution**")
    if p["include_water"]:
        st.write(
            f'Dry weight {_n(p["weight"])} lbf at X = {_n(p["cg"])} in, '
            f'water {_n(p["water"])} lbf at X = {_n(p["water_cg"])} in.'
        )
        st.latex(r"X_{cg}=\frac{W_d X_d + W_w X_w}{W_d+W_w}")
    st.write(
        f'Package weight {_n(load["weight"])} lbf at Xcg = {_n(load["cg"])} in. '
        f'Frame A at X = {_n(p["a"])} in and Frame B at X = {_n(p["b"])} in.'
    )
    st.latex(
        r"W_B=W\frac{X_{cg}-X_A}{X_B-X_A}"
        + fr'=({load["weight"]:.7g})\frac{{{load["cg"]:.7g}-({p["a"]:.7g})}}'
          fr'{{{p["b"]:.7g}-({p["a"]:.7g})}}={load["B"]:.7g}\ \mathrm{{lbf}}'
    )
    st.latex(fr'W_A=W-W_B={load["A"]:.7g}\ \mathrm{{lbf}}')
    st.caption(
        f'Frame {station} carries {_n(load[station])} lbf of the package before frame weight, '
        f'additional loads and the multiplier of {_n(p["factor"])}.'
    )


def _worksheet(s, digest, workspace, station):
    if workspace is not None:
        _package(workspace, station)
    render_calculations(s)
    # A shared design can still have two different load cases.
    key = (digest, station) if workspace is not None else digest
    if st.button("Check mesh with finer divisions", key="sf_mesh_check"):
        try:
            with st.spinner("Checking refinement…"):
                st.session_state.sf_mesh_result = (key, mesh_check(s))
        except ModelError as exc:
            st.session_state.pop("sf_mesh_result", None)
            st.error(str(exc))
    mesh = st.session_state.get("sf_mesh_result")
    if mesh and mesh[0] == key:
        st.dataframe(pd.DataFrame(mesh[1]), hide_index=True, width="stretch")


def _station_csv(raw, station):
    # Preserve the solver's numeric strings while adding the station to every row.
    rows = csv.reader(io.StringIO(raw))
    out = io.StringIO(newline="")
    writer = csv.writer(out)
    writer.writerow(["station", *next(rows)])
    for row in rows:
        writer.writerow([station, *row])
    return out.getvalue().encode("utf-8-sig")


def _downloads(m, s, workspace, station, checks):
    # Freeze CSVs before a tab or method switch can revoke a deferred download.
    st.divider()
    if workspace is None:
        controls = [
            ("Download chart data CSV", chart_csv(s), "shipping_frame_chart_data.csv",
             "text/csv", "sf_chart_csv"),
            ("Download forces CSV", force_csv(s), "shipping_frame_forces.csv",
             "text/csv", "sf_forces_csv"),
            ("Download frame JSON", model_json(m), "shipping_frame_design.json",
             "application/json", "sf_bottom_save"),
        ]
    else:
        prefix = f"detailed_frame_{station}_"
        controls = [
            ("Chart data CSV", _station_csv(chart_csv(s), station),
             prefix + "curves.csv", "text/csv", "sf_chart_csv"),
            ("Forces CSV", _station_csv(force_csv(s), station),
             prefix + "forces.csv", "text/csv", "sf_forces_csv"),
            ("Checks CSV", _csv([
                ["station", "member", "check", "demand_psi", "limit_psi", "utilization_ratio", "status"],
                *[[station, *row] for row in checks],
            ]).encode("utf-8-sig"), prefix + "checks.csv", "text/csv", "sf_checks_csv"),
            ("Workspace JSON", model_json(workspace), "shipping_frame_workspace.json",
             "application/json", "sf_bottom_save"),
        ]
    for col, (label, data, filename, mime, key) in zip(st.columns(len(controls)), controls):
        col.download_button(label, data, filename, mime, key=key, width="stretch", on_click="ignore")
    if workspace is not None:
        st.caption(f"CSV files cover Frame {station} in Detailed Frame Analysis. "
                   "Workspace JSON keeps both frame designs, the run choice and inputs for both methods.")


def render_results(m, s, digest, *, workspace=None, station=None):
    from shipping_frame_calculator import render_forces, result_tabs, tab_is_open

    suffix = f" · Frame {station}" if workspace is not None else ""
    st.subheader("Detailed frame results" + suffix)
    _summary(s)
    checks = list(_checks(s))
    _show_checks(checks)
    tabs = result_tabs()
    prefix = f"detailed_frame_{station}_" if workspace is not None else "frame_"
    for tab, quant in zip(tabs[:4], ("M", "V", "v", "stress")):
        if tab_is_open(tab):
            with tab:
                _chart(s, quant, prefix)
    if tab_is_open(tabs[4]):
        with tabs[4]:
            render_forces(s)
    if tab_is_open(tabs[5]):
        with tabs[5]:
            _worksheet(s, digest, workspace, station)
    _downloads(m, s, workspace, station, checks)
