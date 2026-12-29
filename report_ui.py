"""Project-home controls. The report is ephemeral and scoped to this open session."""
from __future__ import annotations

import hashlib

import streamlit as st

import projects
from report_data import LABELS

CHOICES = {"Use saved methods": None, "Simplified only": "simplified",
           "Detailed only": "detailed", "Both": "both"}


def clear_report():
    for k in list(st.session_state):
        if k.startswith("pdf_"):
            del st.session_state[k]


def toolbar(project):
    available=bool(project['calculations'])
    return st.button("Generate PDF report", key="pdf_generate", icon=":material/picture_as_pdf:",
                     disabled=not available,
                     help="Recalculate the selected saved inputs and prepare a single PDF." if available else
                          "Save at least one calculation in this project first.")


def panel(project, generate):
    if not project["calculations"]:
        clear_output()
        return
    state=st.session_state
    records=project['calculations']
    chosen=records
    selection={q['id']:LABELS[q['kind']]+"  /  "+q['name'] for q in records}
    with st.expander("PDF report settings",icon=":material/tune:"):
        all_cases=st.checkbox("Include all saved calculations",value=True,key="pdf_all")
        if not all_cases:
            key='pdf_ids'
            if key in state and not set(state[key]).issubset(selection):
                state[key]=[i for i in state[key] if i in selection]
            ids=st.multiselect("Calculations to include",list(selection),format_func=selection.get,
                               key=key,placeholder="Choose one or more saved calculations")
            chosen=[q for q in records if q['id'] in ids]
        method=None
        if any(row["kind"]=="shipping_frame" for row in chosen):
            choice=st.radio("Frame methods in this PDF", list(CHOICES),horizontal=True,key="pdf_method")
            method=CHOICES[choice]
        st.caption("The report uses saved inputs. A method override applies only to this PDF. "
                   "Each calculator keeps its own data. Check the case names, package weights and pin loads.")
    selected=dict(project,calculations=chosen)
    token=(hashlib.sha256(projects.encode(project)).digest(),tuple(v['id']for v in chosen),method)
    if state.get('pdf_signature')!=token:
        clear_output()
    if generate:
        clear_output()
        if not chosen:
            st.warning("Choose at least one calculation in PDF report settings.")
            return
        bar=st.progress(0.,text="Preparing project report…")
        try:
            from report_data import collect
            from project_report import render
            def progress(index,name):
                bar.progress(index/(len(chosen)+1),text=f"Calculating saved case {index+1} of {len(chosen)}…")
            snapshot=collect(selected,method,progress)
            bar.progress(.96,text="Laying out the report and diagrams…")
            data=render(snapshot)
            state.pdf_bytes=data
            state.pdf_incomplete=len(snapshot['issues'])
            state.pdf_review=len(snapshot['notes'])
            state.pdf_signature=token
        except Exception as exc:
            st.error('Could not generate the PDF. '+str(exc))
        finally:
            bar.empty()
    if state.get("pdf_bytes"):
        with st.container(border=True):
            with st.container(horizontal=True,vertical_alignment="center"):
                st.write(f"**Project PDF**  ·  {len(chosen)} saved calculation{'s' if len(chosen)!=1 else ''}")
                st.space("stretch")
                st.download_button("Download PDF",data=state.pdf_bytes,
                                   file_name=projects.filename(project).removesuffix('.project.json')+'_Report.pdf',
                                   mime='application/pdf',type="primary",key="pdf_download",
                                   icon=":material/download:",on_click="ignore")
            if state.pdf_incomplete:
                st.warning("Incomplete report. Some cases could not be solved. See the unresolved inputs in the summary.")
            if state.pdf_review:
                st.warning("Independent inputs need review. See the CG or pin load comparisons in the summary.")


def clear_output():
    for k in ("pdf_signature","pdf_incomplete","pdf_review","pdf_bytes"):
        st.session_state.pop(k,None)
