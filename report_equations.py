"""Symbolic methods for the saved models represented in a project report.

The solver modules are authoritative for every substitution and comparison.
These templates only describe their operations. All mathtext is literal, never
interpolated from the project, so names and notes cannot change the formulas.
"""
from __future__ import annotations

from simple_config import DISTRIBUTIONS, PINS, SOURCES, STATIONS


def _cg(models, options):
    uniform = not models or any(
        m.get("cg_tube_weight")
        or any(m.get(f"cg_weight_{i}_kind") == "Uniform weight" for i in m.get("cg_weight_ids", ()))
        for m in models
    )
    intro = "Each weight W acts at its position X measured from the left end."
    if uniform:
        intro += " Use the midpoint for a uniform component."
    return [(
        "Longitudinal center of gravity",
        intro + " Divide the first moment by the total weight for each saved case.",
        [(r"X_i=\dfrac{X_{i,1}+X_{i,2}}{2},\qquad " if uniform else "")
         + r"W=\sum_i W_i,\qquad X_{\mathrm{CG}}=\dfrac{\sum_i W_i X_i}{W}"],
    )]


def _tube(models, options):
    # A load spanning an end contributes both an end action and an inboard portion.
    uniform = not models or any(m.get("tube_weight") for m in models)
    outboard = False
    for m in models:
        length = m.get("tube_length")
        for i in m.get("force_ids", ()):
            p = f"force_{i}_"
            if not m.get(p + "magnitude") or length is None:
                continue
            if m.get(p + "kind") == "Uniform load":
                a, b = (0, length) if m[p + "full"] else (m[p + "start"], m[p + "end"])
                if a is None or b is None:
                    continue
                uniform |= b > 0 and a < length
                outboard |= a < 0 or b > length
            else:
                x = m.get(p + "position")
                outboard |= x is not None and not 0 <= x <= length
    intro = "D and d are the outside and inside diameters. Upward forces and deflections are positive."
    if uniform:
        intro += " Spread each uniform force F over its own interval and add overlapping intensities."
    rows = [(
        "Tube section and load convention", intro,
        [r"I=\dfrac{\pi}{64}(D^4-d^4),\qquad S=\dfrac{I}{D/2}"
         + (r",\qquad q_i=\dfrac{F_i}{x_{i,2}-x_{i,1}}" if uniform else "")],
    )]
    if outboard:
        rows.append((
            "End forces and couples",
            "Transfer just the outboard portion to the adjacent tube end e. Its centroid sets the lever arm. A counterclockwise external couple is positive.",
            [r"F_e=F,\qquad C_e=F(\bar{x}-x_e),\qquad x_e\in\{0,L\}"],
        ))
    rows.append((
        "Equilibrium and internal actions",
        "Include clamp reactions in the signed point forces P and couples C. Balance all loads, then sum only the actions left of a cut. Check both faces of each jump.",
        [r"\sum_j P_j" + (r"+\int_0^L q(s)\,ds" if uniform else "")
         + r"=0,\qquad \sum_j(P_jx_j+C_j)" + (r"+\int_0^L s q(s)\,ds" if uniform else "") + "=0",
         r"V=\sum_{x_j<x}P_j" + (r"+\int_0^x q(s)\,ds" if uniform else "")
         + r",\quad M=\sum_{x_j<x}[P_j(x-x_j)-C_j]" + (r"+\int_0^x q(s)(x-s)\,ds" if uniform else "")],
    ))
    rows.append((
        "Fixed supports and peak response",
        "Integrate bending curvature using elastic modulus E. At clamps a and b, displacement and rotation vanish. Search all intervals and end sections for peak magnitudes.",
        [r"EI\,v^{\prime\prime}(x)=M(x),\qquad v(a)=v^{\prime}(a)=v(b)=v^{\prime}(b)=0",
         r"\sigma_{\max}=\max_x\dfrac{|M(x)|}{S},\qquad \delta_{\max}=\max_x|v(x)|"
         + (r",\qquad U_b=\dfrac{\sigma_{\max}}{F_b}" if any(m.get("allowable_stress") for m in models) else "")],
    ))
    return rows


def _stations(options, configs=()):
    rows = []
    split = [s for s in configs if s["distribution"] != DISTRIBUTIONS[2]]
    if options.get("water") or any(s["include_water"] for s in split):
        rows.append((
            "Separate water addition",
            "For cases with an explicit water entry, combine dry and water weights and their first moments before splitting the package load. Count fluid already included in a saved weight only once.",
            [r"W=W_d+W_w,\qquad X_{\mathrm{CG}}=\dfrac{W_d X_d+W_w X_w}{W}"],
        ))
    if options.get("station_cg") or any(s["stations"] == STATIONS[1] for s in split):
        rows.append((
            "Package reactions from the center of gravity",
            "Balance weight W at the package CG between stations at positions X before adding frame weight.",
            [r"Q_A=W\,\dfrac{X_B-X_{\mathrm{CG}}}{X_B-X_A},\qquad "
             r"Q_B=W\,\dfrac{X_{\mathrm{CG}}-X_A}{X_B-X_A}"],
        ))
    if any(s["stations"] != STATIONS[1] for s in split):
        rows.append((
            "Frame shares",
            "Multiply package weight W by the frame share f. Equal sharing uses the reciprocal of the frame count. A specified share alone cannot establish moment balance.",
            [r"Q_s=f_s W"],
        ))
    return rows


def _weight(rods):
    return (r"W_F=\sum_j \gamma_j\int A_j(x)\,dx"
            + (r"+\sum_r\gamma_r\dfrac{\pi d_r^2}{4}L_r" if rods else ""))


def _seat_loads(models, configs):
    active = [s for s in configs if any(q["active"] for q in s["seats"].values())]
    dist = {s["distribution"] for s in active}
    rows = []
    if any(s["weight_source"] == SOURCES[1] for s in configs):
        rods = any(m.get("rods") for m in models if m["analysis"]["simple"]["weight_source"] == SOURCES[1])
        rows.append((
            "Automatic frame weight",
            "Integrate net beam area along each member and multiply volume by weight density."
            + (" Each rod contributes its nominal cylindrical volume times its weight density." if rods else ""),
            [_weight(rods)],
        ))
    terms = []
    if DISTRIBUTIONS[0] in dist:
        terms.append(r"P_{i,\mathrm{equal}}=\dfrac{\lambda(Q_s+W_F)}{n}")
    if DISTRIBUTIONS[1] in dist:
        terms.append(r"P_{i,\mathrm{relative}}=\lambda(Q_s+W_F)\dfrac{w_i}{\sum_j w_j}")
    if DISTRIBUTIONS[2] in dist:
        terms.append(r"P_{i,\mathrm{direct}}=\lambda\left(F_i+\dfrac{W_F}{n}\right)")
    # The common automatic-weight case fits on a single calculation line.
    if len(terms) == 1 and rows and all(s["weight_source"] == SOURCES[1] for s in configs):
        if DISTRIBUTIONS[2] in dist:
            allocation = "Direct seat loads F replace the package shares."
        elif DISTRIBUTIONS[1] in dist:
            allocation = "Use the relative share w of each seat."
        else:
            allocation = "Share the station and frame loads equally over n active seats."
        return [(
            "Automatic weight and seat loads",
            "Use weight density times modeled volume. " + allocation
            + " Apply the load multiplier once, including to additional loads.",
            [rows[0][2][0] + r",\qquad " + terms[0]],
        )]
    if terms:
        note = ("Direct forces F replace the package share. " if DISTRIBUTIONS[2] in dist else "")
        rows.append((
            "Forces at active seats",
            note + "Use the active seat count n or relative weights w. Set separate frame weight to zero if counted. Apply the load multiplier once, including to extra loads.",
            [r",\quad ".join(terms[:2])] + terms[2:],
        ))
    return rows


def _simple_actions(models, configs):
    uniform = any(
        q["kind"] == "Uniform" and s["extra"][q["id"]]["role"] == "Additional" and q.get("value")
        for m, s in zip(models, configs) for q in m.get("loads", ())
    )
    rows = []
    if any(s["pins"] != PINS[2] for s in configs):
        rows.append((
            "Physical lift lines",
            "Use all downward load resultants P at their centroids, including those on unselected beams.",
            [r"R_R=\dfrac{\sum_i P_i(\bar{x}_i-x_L)}{x_R-x_L},\qquad R_L=\sum_i P_i-R_R,\qquad "
             r"R_{\max}=\max(R_L,R_R)"],
        ))
    rows.append((
        "Simply supported beam reactions",
        "For each beam with supports a and b, take downward loads P and upward reactions as positive.",
        [r"R_b=\dfrac{\sum_i P_i(\bar{x}_i-a)}{b-a},\qquad R_a=\sum_i P_i-R_b"],
    ))
    rows.append((
        "Shear and bending moment",
        "At section x, use signed point forces F including reactions, positive upward. Evaluate both sides of each load jump."
        + (" The uniform intensity q is positive downward." if uniform else " Positive moment gives sagging."),
        [r"V(x)=\sum_{x_j<x}F_j" + (r"-\int_{x_0}^{x}q(s)\,ds" if uniform else ""),
         r"M(x)=\sum_{x_j<x}F_j(x-x_j)" + (r"-\int_{x_0}^{x}q(s)(x-s)\,ds" if uniform else "")],
    ))
    return rows


def _simple_response(models, configs):
    rows = []
    free = any(s["free"] for s in configs)
    active = [(m, s, b, s["beams"][b["id"]]) for m, s in zip(models, configs)
              for b in m["beams"] if s["beams"][b["id"]]["selected"]]
    automatic = [b for m, s, b, cfg in active if b["section_type"] != "Custom properties"]
    cut = any(
        cfg["holes"] or (b.get("auto_cut", True) and any(
            s["seats"][coil["id"]].get("radius") != 0 for coil in m["coils"]))
        for m, s, b, cfg in active if b["section_type"] != "Custom properties"
    )
    if cut:
        holes = any(cfg["holes"] for m, s, b, cfg in active)
        rows.append((
            "Circular cutouts",
            "Remove the material between the chord limits where a circular opening intersects the section."
            + (" Local web holes affect only the specified wall depth." if holes else ""),
            [r"y_{\pm}=y_0\pm\sqrt{r^2-(x-x_0)^2},\qquad |x-x_0|\leq r"],
        ))
    if automatic or not models:
        rows.append((
            "Remaining section properties",
            "Integrate over the remaining outline. Y is vertical and Z lateral, both measured from the centroid."
            + (" Use entered properties for manual sections." if len(active) > len(automatic) else ""),
            [r"A=\int_\Omega dA,\quad (\bar y,\bar z)=\dfrac{1}{A}\int_\Omega(y,z)\,dA,\quad "
             r"Y=y-\bar y,\quad Z=z-\bar z",
             r"I_{zz}=\int_\Omega Y^2\,dA" + (
                 r",\qquad I_{yy}=\int_\Omega Z^2\,dA,\qquad I_{yz}=\int_\Omega YZ\,dA" if free else "")],
        ))
    if free:
        rows.append((
            "Planar and free lateral bending",
            "Planar bending suppresses lateral curvature. Free lateral bending allows it under zero lateral moment. The fiber farthest from the neutral axis in the effective coordinate controls bending.",
            [r"k_{\mathrm{planar}}=0,\qquad k_{\mathrm{free}}=\dfrac{I_{yz}}{I_{yy}},\qquad "
             r"I_{\mathrm{eff}}=I_{zz}-k I_{yz}",
             r"S=\dfrac{I_{\mathrm{eff}}}{\max|Y-kZ|},\qquad \sigma_{b}(x)=\dfrac{|M(x)|}{S(x)},"
             r"\qquad |\tau_{\mathrm{avg}}|=\dfrac{|V(x)|}{A(x)}"],
        ))
    else:
        rows.append((
            "Planar bending and average shear",
            "Use the larger of the upper and lower fiber distances from the horizontal centroidal axis. Evaluate stress with the local section properties at every cut.",
            [r"S=\dfrac{I_{zz}}{\max(c_t,c_b)},\qquad \sigma_b(x)=\dfrac{|M(x)|}{S(x)},"
             r"\qquad |\tau_{\mathrm{avg}}|=\dfrac{|V(x)|}{A(x)}"],
        ))
    iy = r"I_{\mathrm{eff}}" if free else "I_{zz}"
    nominal = any(s["bending"] is None for s in configs)
    rows.append((
        "Elastic deflection and stress checks",
        "Downward v is positive. Integrate curvature with modulus E and local inertia. Both supports permit rotation."
        + (" Use yield divided by the design factor unless a bending limit is entered." if nominal
           else " Compare peak stresses to the entered bending and shear limits."),
        [r"v^{\prime\prime}(x)=-\dfrac{M(x)}{E " + iy
         + r"(x)},\qquad v(a)=v(b)=0,\qquad \delta_{\max}=\max_x|v(x)|",
         (r"F_b=\dfrac{F_y}{N_d},\qquad " if nominal else "")
         + r"U_b=\dfrac{\max_x \sigma_b(x)}{F_b},\qquad "
         r"U_v=\dfrac{\max_x|\tau_{\mathrm{avg}}|}{F_v}"
         + (r",\qquad U_\delta=\dfrac{\delta_{\max}}{\delta_{\mathrm{lim}}}"
            if any(s["deflection"] for s in configs) else "")],
    ))
    return rows


def _torsion(options):
    pairs = list(options.get("torsion_results", ()))
    if not any(result.get("applied") is not None for cfg, result in pairs):
        return []
    rows = [(
        "Eccentric loading",
        "Each offset e is signed from the shear center. The applied torque sum alone does not establish the peak internal torque T. Use the selected restraint or supplied internal torque.",
        [r"T_{\mathrm{applied}}=\sum_i P_i e_i"],
    )]
    types = {cfg["model"] for cfg, result in pairs if result.get("stress") is not None}
    if "Open angle" in types:
        estimate = any(cfg.get("J") is None and cfg["model"] == "Open angle"
                       and r.get("stress") is not None for cfg, r in pairs)
        rows.append((
            "Open angle sensitivity",
            "This thin-strip approximation gives a sensitivity estimate only. Use the local thickness t and the supplied or estimated torsion constant J.",
            [(r"J\approx\dfrac{t^3\sum b}{3},\qquad " if estimate else "")
             + r"\tau_T\approx\dfrac{|T|t}{J}"],
        ))
    if "Closed cell" in types:
        rows.append((
            "Closed cell shear flow",
            "For a confirmed intact thin-walled cell, divide shear flow by minimum wall thickness. The enclosed area is measured along the wall midline.",
            [r"q_T=\dfrac{|T|}{2A_m},\qquad \tau_T=\dfrac{q_T}{t_{\min}}"],
        ))
    return rows


def _simplified(models, options):
    configs = [m["analysis"]["simple"] for m in models]
    return (_stations(options, configs) + _seat_loads(models, configs)
            + _simple_actions(models, configs) + _simple_response(models, configs)
            + _torsion(options))


def _detailed(models, options):
    rows = _stations(options)
    rods = any(m.get("rods") for m in models)
    coils = any(m.get("coils") for m in models)
    weight = any(m["loading"]["self_weight"] for m in models)
    coupled = any(m["analysis"].get("coupled_bending") for m in models)
    planar = not models or any(not m["analysis"].get("coupled_bending") for m in models)
    shear = any(m["analysis"].get("timoshenko", True) for m in models)
    equal = any(m["loading"]["equal_reactions"] for m in models)
    loads = []
    if coils:
        loads.append(r"Q_s=f_s W,\qquad W_i=Q_s\dfrac{w_i}{\sum_j w_j}")
    if weight:
        loads.append(_weight(rods))
    if loads:
        rows.append((
            "Frame load components",
            ("The frame share f sets the coil weight at the station. Weights w set relative coil shares. " if coils else "")
            + ("When enabled, self-weight uses weight density times the modeled net volume." if weight else ""),
            [r",\quad ".join(loads)],
        ))
    rows.append((
        "Applied loads and support equilibrium",
        "Apply the load factor once. Use downward resultants P at their centroids and upward reactions R."
        + (" Equal reactions require moment balance." if equal else ""),
        [r"\sum_j R_j=\sum_i P_i,\qquad \sum_j R_j x_j=\sum_i P_i\bar{x}_i"
         + (r",\qquad R_{\mathrm{equal}}=\dfrac{\sum_iP_i}{n}" if equal else "")],
    ))
    bearing = coils or any(m.get("blocks") for m in models)
    if bearing or rods:
        contact = []
        if bearing:
            contact.append(r"g\geq 0,\qquad N\geq 0,\qquad gN=0"
                           + (r",\qquad C_i-H_i=\lambda W_i" if coils else ""))
        if rods:
            contact.append(r"A_t=\dfrac{\pi}{4}\left(d-\dfrac{0.9743}{n}\right)^2,\quad "
                           r"T=\dfrac{E_r A_t}{L_r}\max(\Delta L,0),\quad \sigma_r=\dfrac{T}{A_t}")
        rows.append((
            "Contact and rod forces" if len(contact) == 2 else "Threaded rods" if rods else "Contact forces",
            ("A gap g permits no compression N. " if bearing else "")
            + ("Lower and upper bearing forces C and H balance the factored coil weight. " if coils else "")
            + ("Rods carry tension only. Here n is the number of threads per inch." if rods else ""),
            contact,
        ))
    stress = []
    if planar:
        stress.append(r"\kappa_v=\dfrac{M_v}{EI_{zz}},\qquad \sigma_b=-\dfrac{M_v Y}{I_{zz}}")
    if coupled:
        stress.append(r"\kappa_v=\dfrac{I_{yy}M_v-I_{yz}M_w}{E(I_{zz}I_{yy}-I_{yz}^2)},\quad "
                      r"\sigma_b=-\dfrac{(I_{yy}M_v-I_{yz}M_w)Y+(I_{zz}M_w-I_{yz}M_v)Z}"
                      r"{I_{zz}I_{yy}-I_{yz}^2}")
    rows.append((
        "Nominal bending at the remaining section",
        "Use net properties and centroidal coordinates."
        + (" Coupled bending uses both moments." if coupled else ""),
        stress,
    ))
    rows.append((
        "Member deflection",
        "Integrate curvature from the element reference. Vertical displacement is positive upward."
        + (" Include the shear term only where enabled, using effective shear area." if shear else ""),
        [r"v=v_0+\theta_0\ell+\int_0^\ell(\ell-s)\kappa_v(s)\,ds"
         + (r"-\int_0^\ell\dfrac{V_v(s)}{GA_{sv}(s)}\,ds,\quad G=\dfrac{E}{2(1+\nu)}" if shear else "")],
    ))
    return rows


def _lug(models, options):
    rows = []
    modes = {m.get("load_mode") for m in models}
    split = []
    if "equal" in modes:
        split.append(r"P_{\mathrm{equal}}=\dfrac{W}{2}")
    if "offset" in modes:
        split.append(r"R_L=W\dfrac{L-x}{L},\quad R_R=W\dfrac{x}{L},\quad P=\max(R_L,R_R)")
    if split:
        rows.append((
            "Load per hole",
            "Apply the selected split to the frame resultant W."
            + (" For an offset resultant, measure x from the left support over span L." if "offset" in modes else "")
            + (" Direct entries already represent one hole." if "direct" in modes else ""),
            split,
        ))
    desc = "Use the entered side ligament b."
    if any(m.get("kind") == "angle" for m in models):
        desc = "For an angle, b is the end distance less half the hole diameter H."
    shape = "H and d are the hole and pin diameters. R is the distance from hole center to the loaded edge."
    shape += (" At each shear plane, z is the edge drop below the full height."
              if any(m.get("profile") in ("arc", "corners") for m in models)
              else " The flat edge has zero drop at both shear planes.")
    edge = r"-z_j" if any(m.get("profile") in ("arc", "corners") for m in models) else ""
    rows.extend([
        (
            "Hole geometry and shear planes",
            shape,
            [r"a=R-\dfrac{H}{2},\quad \rho=\dfrac{d}{H},\quad \phi=55^{\circ}\rho,\quad "
             r"x_s=\dfrac{d}{2}\sin\phi,\quad y_s=\dfrac{H}{2}-d\sin^2\left(\dfrac{\phi}{2}\right)",
             r"L_{j}=R-y_s" + edge + r",\qquad A_v=t(L_{\mathrm{left}}+L_{\mathrm{right}})"],
        ),
        (
            "Effective width and fit",
            desc + " Use plate yield and ultimate strengths and design factor N. C equals one for a pin-to-hole ratio above 0.90.",
            [r"b_{\mathrm{eff}}=\min\left(b,4t,0.60\,\dfrac{F_u}{F_y}\sqrt{bH}\right),\qquad "
             r"K=\dfrac{F_u}{1.20N}",
             r"C=1-0.275\sqrt{1-\rho^2}\qquad (\rho\leq 0.90)"],
        ),
        (
            "Tension and single-plane fracture",
            "Use the effective ligament on both sides for net tension. For single-plane fracture, combine the loaded edge ligament a with the side ligament b.",
            [r"P_t=2CK\,t\,b_{\mathrm{eff}}", r"P_b=CKt\left(1.13\,a+\dfrac{0.92\,b}{1+b/H}\right)"],
        ),
        (
            "Double-plane shear, bearing and utilization",
            "Bearing uses the lower yield strength of the plate and pin. Divide the load P by the smallest local capacity. A ratio no greater than one passes the local comparison.",
            [r"P_v=0.70K A_v,\qquad P_{\mathrm{br}}=\dfrac{1.25\min(F_y,F_{y,\mathrm{pin}})}{N}\,d\,t",
             r"P_{\mathrm{allow}}=\min(P_t,P_b,P_v,P_{\mathrm{br}}),\qquad U=\dfrac{P}{P_{\mathrm{allow}}}"],
        ),
    ])
    if any(m.get("member") == "stresses" and all(m.get(k) is not None for k in ("sx", "sy", "tau", "lx", "ly", "lt"))
           for m in models):
        rows.append((
            "Combined stresses at the hole",
            "Sum signed member and local stresses at the same point. Compare the plane-stress equivalent with yield divided by the design factor. Member interaction is a separate input.",
            [r"\sigma_{\mathrm{eq}}=\sqrt{\sigma_x^2-\sigma_x\sigma_y+\sigma_y^2+3\tau_{xy}^2},\qquad "
             r"U_{\mathrm{eq}}=\dfrac{\sigma_{\mathrm{eq}}}{F_y/N}"],
        ))
    return rows


def groups(kind, *, options=None):
    """Return (heading, explanation, [mathtext, ...]) blocks in calculation order.

    options['models'] contains the corresponding saved inputs, or the actual
    station models for frame analyses. Optional flags station_cg and water
    preserve facts from the package before station-specific preprocessing.
    torsion_results is an iterable of (config, solver result) pairs.
    """
    options = options or {}
    builder = {"cg": _cg, "tube": _tube, "simplified": _simplified,
               "detailed": _detailed, "lug": _lug}[kind]
    return builder(list(options.get("models", ())), options)
