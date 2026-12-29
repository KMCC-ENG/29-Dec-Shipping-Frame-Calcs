"""Run one or both methods on shared or independent frame designs."""
from copy import deepcopy
from hashlib import sha256
import json

import streamlit as st

from decimal_inputs import has_errors
from frame_workspace import new_workspace, sync_workspace, allocation, selected_methods, solve_all, solve_single
from simple_analysis import cg_snapshot
from simple_config import METHODS, METHOD_KEYS
import shipping_frame_calculator as ui


def _digest(data):
    return sha256(json.dumps(data, sort_keys=True, allow_nan=False).encode()).hexdigest()


def _station():
    return "B" if st.session_state.get("sf_ws_tabs") == "Frame B" else "A"


def _bind():
    """Re-seed widgets from the selected model, never reuse the other frame's IDs."""
    state = st.session_state
    epoch = state.get("sf_epoch", 0) + 1
    for key in list(state):
        if key.startswith("sf_") and not key.startswith("sf_ws_") and key not in (
            "sf_workspace", "sf_model_upload", "sf_project_recalculate",
        ):
            del state[key]
    state.sf_epoch = epoch
    state.sf_editor_open = False
    state.sf_ws_active = _station()
    w = state.sf_workspace
    state.sf_model = w[_station()] if w["B"] is not None else w["A"]


def _switch():
    state = st.session_state
    if has_errors():
        state.sf_ws_tabs = "Frame " + state.get("sf_ws_active", "A")
        return
    state.pop("sf_ws_pending", None)
    _bind()


def _mode_change():
    state = st.session_state
    w = state.sf_workspace
    if state.sf_ws_same:
        # Do not discard an independent B while asking for confirmation.
        state.sf_ws_same = False
        state.sf_ws_pending = "link"
    else:
        w["B"] = deepcopy(w["A"])
        sync_workspace(w)
        _bind()


def _confirm():
    state = st.session_state
    w = state.sf_workspace
    link = state.pop("sf_ws_pending") == "link"
    w["B"] = None if link else deepcopy(w["A"])
    state.sf_ws_same = link
    sync_workspace(w)
    _bind()


def _design_choice(w):
    state = st.session_state
    shared = w["B"] is None
    if "sf_ws_same" not in state:
        state.sf_ws_same = shared
    pending = state.get("sf_ws_pending")
    st.checkbox("Use same design for both frames", key="sf_ws_same",
                on_change=_mode_change, disabled=has_errors() or bool(pending),
                help="Clear to start Frame B as an independent copy of Frame A.")
    if shared:
        st.caption("Edits to either frame apply to both. Each carries its own share of the package.")
    elif pending:
        st.warning("Replace B with A and keep both linked?" if pending == "link"
                   else "Replace all of Frame B with a separate copy of Frame A?")
        a, b = st.columns(2)
        a.button("Replace B", key="sf_ws_replace", on_click=_confirm,
                 disabled=has_errors(), width="stretch")
        b.button("Cancel", key="sf_ws_cancel", on_click=state.pop,
                 args=("sf_ws_pending", None), width="stretch")
    else:
        st.button("Copy Frame A to Frame B", key="sf_ws_copy",
                  on_click=_request_copy, disabled=has_errors(), width="stretch")


def _request_copy():
    st.session_state.sf_ws_pending = "copy"


def _copy_package():
    state = st.session_state
    try:
        record = next(r for r in state.suite_project["calculations"]
                      if r["id"] == state.sf_ws_cg_source and r["kind"] == "coil_cg")
        weight, cg = cg_snapshot(record["inputs"])
    except (StopIteration, ValueError, TypeError, ArithmeticError, KeyError):
        state.sf_ws_message = "Complete the saved CG calculation before copying its values."
        return
    p = state.sf_workspace["package"]
    p.update(weight=weight, cg=cg, include_water=False)
    for key in ("weight", "cg", "include_water"):
        for suffix in ("", "__text", "__source"):
            state.pop("sf_ws_p_" + key + suffix, None)
    state.sf_ws_message = "Copied the total weight and CG. Separate water is off. Check the common datum."


def _package(w):
    p = w["package"]
    state = st.session_state

    def field(k, label, step=1., minimum=-1e14):
        p[k] = ui.ninput(label, p[k], "sf_ws_p_" + k, step=step, minimum=minimum, maximum=1e14)

    if "sf_ws_initial_expand" not in state:
        state.sf_ws_initial_expand = any(p[k] is None for k in ("weight", "cg", "a", "b"))
    with st.expander("Package and frame locations", expanded=state.sf_ws_initial_expand,
                     key="sf_ws_package_expander"):
        st.caption("Use one longitudinal datum for Xcg, A and B. Exclude both frames from package weight.")
        saved = {r["id"]: r["name"] for r in state.get("suite_project", {}).get("calculations", [])
                 if r["kind"] == "coil_cg"}
        if saved:
            with st.expander("Copy from a saved CG"):
                st.selectbox("Saved CG record", list(saved), format_func=saved.get, key="sf_ws_cg_source")
                st.button("Copy weight and Xcg", key="sf_ws_copy_cg", on_click=_copy_package)
                st.caption("Copies a snapshot. Future changes to the CG record stay separate.")
            if msg := state.pop("sf_ws_message", None):
                st.info(msg)
        a, b = st.columns(2)
        with a:
            field("weight", "Package weight (lbf)", 100., 0.)
            field("a", "Frame A · X (in)")
        with b:
            field("cg", "Package Xcg (in)")
            field("b", "Frame B · X (in)")
        p["include_water"] = ui.bound_checkbox("Add water separately", p["include_water"],
                                               "sf_ws_p_include_water", persist_state="session")
        if p["include_water"]:
            st.caption("Enter dry weight and dry Xcg above. Water enters the shared package weight once.")
            a, b = st.columns(2)
            with a:
                field("water", "Water (lbf)", 10., 0.)
            with b:
                field("water_cg", "Water Xcg (in)")
        field("factor", "Lifting / load multiplier", .1, .001)
    sync_workspace(w)


def _upgrade():
    state = st.session_state
    try:
        model = new_workspace(state.sf_model)
    except (ValueError, TypeError, KeyError, IndexError) as exc:
        state.sf_conversion_error = str(exc)
        return
    ui.replace_model(model)
    state.sf_ws_method = METHODS[1 if model["A"]["analysis"].get("method") == "simplified" else 0]
    state.sf_project_recalculate = True


def legacy_option(m):
    st.markdown("**Single design**")
    st.button("Use both frames", key="sf_make_pair", width="stretch",
              on_click=_upgrade, disabled=has_errors(),
              help="Use this design at A and B. Save As keeps the old calculation.")
    st.caption("The paired workspace uses one package CG and two locations in place of manual shares. "
               "Review frame weights and supports before saving.")
    if msg := st.session_state.pop("sf_conversion_error", None):
        st.error(msg)


def _run_selector(w):
    # This controls execution, independently of which result is being viewed.
    options = ["Detailed only", "Simplified only", "Both"]
    current = options[METHOD_KEYS.index(w.get("method", "both"))]
    choice = ui.choose(
        "Analysis method", options, current, "sf_ws_run",
        help="Use the selected method at both stations. Switching preserves all settings.",
    )
    if choice != current:
        w["method"] = METHOD_KEYS[options.index(choice)]
        st.session_state.pop("sf_ws_results", None)
        st.session_state.pop("sf_ws_hash", None)
        st.session_state.pop("sf_mesh_result", None)
        if choice != "Both":
            st.session_state.sf_ws_method = METHODS[options.index(choice)]
    return selected_methods(w)


def _view(methods, key):
    if len(methods) == 1:
        method = methods[0]
        st.caption(METHODS[METHOD_KEYS.index(method)] + " only · Change under Analysis.")
        return method
    choice = st.segmented_control(
        "Show results", METHODS, default=METHODS[0], key=key, required=True, width="stretch",
        help="Both methods are enabled. Switch the displayed result without recalculating.",
    )
    return "simplified" if choice == METHODS[1] else "detailed"


def _sidebar(w, station):
    state = st.session_state
    m = state.sf_model
    with st.sidebar:
        st.markdown("### Frame inputs")
        _package(w)
        _design_choice(w)
        st.markdown("**Shared design · A and B**" if w["B"] is None else f"**Editing Frame {station}**")
        run_button = st.empty()
        tabs = st.tabs(["Design", "Loading", "Material", "Analysis"])
        with tabs[3]:
            methods = _run_selector(w)
        with tabs[0]:
            bid = ui.design_panel(m)
        with tabs[1]:
            ui.loading_panel(m, workspace=True)
        with tabs[2]:
            ui.material_panel(m)
        sync_workspace(w)
        with tabs[3]:
            ui.analysis_panel(m, workspace=True)
            if "simplified" in methods:
                if "detailed" in methods:
                    st.divider()
                st.markdown("**Simplified beam settings**")
                from simple_ui import simplified_panel
                simplified_panel(m, workspace=True)
        sync_workspace(w)
        ui.finish_copy(m)
        run = "Both methods" if len(methods) == 2 else methods[0].title() + " only"
        calc = run_button.button("Calculate both frames · " + run, key="sf_calculate", type="primary",
                                 width="stretch", disabled=has_errors(),
                                 help="Calculate the selected analysis for Frame A and Frame B.")
        ui.saved_designs(w)
        # Keep workflows such as direct seat loads available without replacing edits.
        if (w["B"] is None and not m["beams"] and not has_errors()
                and {k: v for k, v in w.items() if k != "method"} == new_workspace()):
            from frame_models import default_model
            single = default_model()
            if "method" in w:
                single["analysis"]["method"] = w["method"]
            st.button("Start a single design", key="sf_ws_single",
                      on_click=ui.replace_model, args=(single,), width="stretch",
                      help="For a single frame, direct seat forces or manual frame shares.")
    return bid, calc


def _summary(results):
    """One comparison, with no overall pass inferred from bending alone."""
    import pandas as pd
    rows = []
    issues = []
    for station, pair in results.items():
        for method, title in (("detailed", "Detailed"), ("simplified", "Simplified")):
            result = pair[method]
            if result is None:
                if method not in pair["errors"]:
                    continue  # This solver was not selected.
                issues.append(f"Frame {station} · {title} — {pair['errors'][method]}")
                rows.append([station, title, "—", "—", "—", "Check inputs"])
                continue
            if method == "detailed":
                peak = max(q["peak_stress"]["stress"] for q in result.beam_results.values())
                limit = result.model["loading"].get("allowable_beam")
                total = result.checks["total_downward"]
            else:
                _, plan, values = result
                worst = max(values, key=lambda v: abs(v["peaks"]["stress"]["stress"]))
                peak = abs(worst["peaks"]["stress"]["stress"])
                limit = plan["limits"]["bending"]
                total = plan["stations"][0]["total"]
                title += " · " + worst["mode"]
            use = f"{100*peak/limit:.2f}%" if limit else "No limit"
            if limit and peak > limit:
                use += " · Over"
            rows.append([station, title, f"{total:,.2f}", f"{peak:,.2f}",
                         f"{limit:,.2f}" if limit else "—", use])
    st.markdown("#### Frame comparison")
    st.dataframe(pd.DataFrame(rows, columns=["Frame", "Analysis", "Total load (lbf)",
                                             "Peak bending (psi)", "Limit (psi)", "Bending use"]),
                 hide_index=True, width="stretch")
    st.caption("Peak bending is the largest value across the beams and bending modes calculated "
               "for each row. Open the relevant frame to review its individual checks.")
    if issues:
        with st.expander(f"Calculations requiring input ({len(issues)})", expanded=True):
            for issue in issues:
                st.write(issue)


def _results(w, station, method, calculate):
    state = st.session_state
    digest = _digest(w)
    if state.get("sf_ws_hash") != digest or calculate:
        state.pop("sf_ws_results", None)
        state.pop("sf_ws_hash", None)
    if calculate:
        bar = st.progress(0, text="Preparing frame calculations…")

        methods = selected_methods(w)
        count = 2 * len(methods)

        def update(s, kind):
            step = (len(methods) if s == "B" else 0) + methods.index(kind)
            bar.progress(step / count, text=f"Frame {s} · {kind} analysis ({step + 1}/{count})")

        try:
            state.sf_ws_results = solve_all(w, progress=update)
            state.sf_ws_hash = digest
        finally:
            bar.empty()
    results = state.get("sf_ws_results")
    if not results:
        st.info("Select Calculate both frames in the sidebar to update A and B.")
        return
    _summary(results)
    pair = results[station]
    if pair[method] is None:
        st.error(f"Frame {station} · {method} — {pair['errors'][method]}")
        return
    if method == "simplified":
        from simple_report import render_results
        render_results(*pair[method], workspace=w, station=station)
    else:
        from detailed_results import render_results
        s = pair[method]
        render_results(s.model, s, digest + station, workspace=w, station=station)


def render_workspace():
    state = st.session_state
    w = state.sf_workspace
    st.title("Shipping Frame Load Analyzer")
    for message in state.pop("sf_import_notices", []):
        st.warning(message)
    tabs = st.tabs(["Frame A", "Frame B"], key="sf_ws_tabs", on_change=_switch)
    station = _station()
    if state.get("sf_ws_active") != station:
        _bind()
    m = state.sf_model
    bid, calculate = _sidebar(w, station)
    calculate = state.pop("sf_project_recalculate", False) or calculate
    with tabs[station == "B"]:
        method = _view(selected_methods(w), "sf_ws_method")
        if has_errors():
            st.warning("Correct the highlighted fields before switching frames or calculating.")
            return
        try:
            loads = allocation(w)
        except ValueError as exc:
            loads = None
            st.info(str(exc))
        if loads:
            st.caption(f"Package {loads['weight']:,.2f} lbf · Xcg {loads['cg']:,.5f} in   |   "
                       f"Frame A {loads['A']:,.2f} lbf · Frame B {loads['B']:,.2f} lbf   "
                       "· Coil shares before frame weight and multiplier")
        ui.render_editor(m, bid)
        missing = ui.inspector(m, bid, method == "simplified")
        if has_errors():
            return
        if missing and method == "detailed":
            with st.expander("Incomplete detailed inputs"):
                for item in missing:
                    st.write(item)
        if loads is not None:
            _results(w, station, method, calculate)



def render_single_both(m, bid, calculate):
    """Single-design loads may differ by method, so never merge their results."""
    state = st.session_state
    method = _view(selected_methods(m), "sf_single_view")
    st.caption("Detailed follows Loading. Simplified uses its own allocation, frame weight and "
               "support settings. Check both load bases before comparing results.")
    ui.inspector(m, bid, method == "simplified")
    if has_errors():
        return
    digest = _digest(m)
    if state.get("sf_single_result_hash") != digest or calculate:
        state.pop("sf_single_result", None)
        state.pop("sf_single_result_hash", None)
    if not calculate and "sf_single_result" not in state:
        calculate = st.button("Calculate both methods", key="sf_main_calculate", type="primary")
        if not calculate:
            return
    if calculate:
        with st.spinner("Calculating detailed and simplified responses…"):
            state.sf_single_result = solve_single(m)
            state.sf_single_result_hash = digest
    pair = state.sf_single_result
    for key, message in pair["errors"].items():
        st.error(f"{METHODS[METHOD_KEYS.index(key)]} · {message}")
    if pair[method] is None:
        return
    # Keep the editable choice 'both' in single-design JSON downloads.
    if method == "simplified":
        from simple_report import render_results
        _, plan, results = pair[method]
        render_results(m, plan, results)
    else:
        from detailed_results import render_results
        render_results(m, pair[method], digest)
