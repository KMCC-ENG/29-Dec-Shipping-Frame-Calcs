"""Project PDF, rendered from the selected saved calculations on the Streamlit host."""
from __future__ import annotations

from collections import defaultdict
from datetime import date

import beam_stress_calculator as tube
import frame_visuals as fv
import lug_visuals
import lug_engine
import simple_report
import simple_plots
from simple_analysis import sections
from simple_config import DISTRIBUTIONS, PINS, SOURCES
from report_data import collect, LABELS, METHODS
from report_equations import groups
from report_layout import (Report, LOCK, number as n, percent, NAVY, INK, BLUE, MUTED, TEAL,
                           AMBER, RED, PALETTE, WIDTH)

SUMMARY = 'Results summary'
CG, TUBE, FRAME, LUG = LABELS.values()


def _max(items, key):
    return max(items, key=lambda item:item[key])


def _stress_status(t):
    return ('PASS' if t['stress']<=t['limit'] else 'FAIL') if t['limit'] else 'No limit'


def _check(case, label):
    return max((q for q in case['checks'] if q[2]==label), key=lambda q:q[3] or 0, default=None)


def _ref(c):
    return f'{c["name"]} · Station {c["station"]}' if c['station']!='Single' else c['name']


def _peak_beams(c):
    # Some beams are mirror images. Do not imply that only the first governs.
    peaks = [bid for bid, _, point, _ in _leaders(c)
             if abs(abs(point['stress']) - c['stress']) < .005]
    return ', '.join(peaks)


def _summary(r,d):
    count=len(d['records'])
    r.start(SUMMARY,'Engineering calculation report',f'{count} saved record'+('s' if count!=1 else ''))
    r.para(d['name'],12,NAVY)
    for i,sec in enumerate(r.sections[1:]):
        w=WIDTH/(len(r.sections)-1)
        r.text(40+i*w,r.y+9,f'{i+2:02d}   '+sec,9.3,'Bold',TEAL,width=w-6)
        r.jump(sec,40+i*w,r.y-3,w,18)
    r.y+=23
    if d['issues']:
        r.note('Incomplete report',f'{len(d["issues"])} calculation or solver entries need attention. Rankings cover only solved cases. See the list in this summary.',RED)
    if d['cases']:
        f=_max(d['cases'],'stress')
        r.para(f'{_ref(f)} has the highest calculated frame bending stress at {n(f["stress"],1)} psi on {_peak_beams(f)} ({METHODS[f["method"]].lower()} analysis).')
        ratios=[(c,_check(c,'Bending (psi)')[5]) for c in d['cases']]
        ratios=sorted([(c,u) for c,u in ratios if u is not None],key=lambda x:-x[1])
        if ratios:
            chosen=ratios[:6]
            r.sub('Frame bending utilization','HIGHEST RATIOS   /   LIMIT AT 100%',minimum=40+len(chosen)*16)
            scale=max(1.04,max(u for c,u in chosen)*1.03)
            for c,u in chosen:
                y=r.y
                r.text(40,y+10,c['ref']+'   '+METHODS[c['method']],9.15,'Bold',NAVY,width=130)
                r.box(176,y+2,328,8,'#E9F0F4')
                col=RED if u>1 else TEAL if c['method']=='simplified' else BLUE
                r.box(176,y+2,328*u/scale,8,col)
                r.line(176+328/scale,y,176+328/scale,y+12,NAVY,.8)
                r.text(572,y+10,percent(u),9.35,'Bold',col,'r')
                r.y+=16
            r.y+=4
        rows=[]
        for code in dict.fromkeys(c['code'] for c in d['cases']):
            a=[c for c in d['cases'] if c['code']==code]
            f=_max(a,'stress')
            pins=[p[2] for c in a for p in c['pins']]
            rows.append([code,f['name'],f['station'],METHODS[f['method']],n(f['stress'],1),
                         n(max(pins)) if pins else '—'])
        r.table([('ID',41),('Saved frame',182),('Station',53),('Method',78),('Bending|psi',73),('Peak pin|lbf',76)],rows,
                left=(0,1),strong=(4,),title='Governing frame results',tag='MAXIMUM OVER SOLVED CASES')
        r.para('Station and method identify peak bending. Pin loads are independent maxima.',9.5,MUTED)
    elif d['cg']:
        r.table([('Saved calculation',280),('Weight, lbf',125),('CG, in',125)],
                [[k['name'],n(k['weight']),n(k['cg'],3)]for k in d['cg']],title='Center of gravity',strong=(2,))
    r.sub('Findings and scope',minimum=85)
    if d['cg']:
        a=_max(d['cg'],'weight')
        r.note('Center of gravity', f'The heaviest selected case is {a["name"]} at {n(a["weight"])} lbf. Its CG is {n(a["cg"],3)} in from the left end.',BLUE)
    if d['tube']:
        f=_max(d['tube'],'stress');v=_max(d['tube'],'disp')
        failed=[t['code'] for t in d['tube'] if _stress_status(t)=='FAIL']
        missing=sum(not t['limit'] for t in d['tube'])
        msg=f'Peak bending is {n(f["stress"],1)} psi on {f["name"]}. Maximum movement is {n(v["disp"],5)} in on {v["name"]}.'
        if failed:msg+=' Above the bending limit in '+', '.join(failed)+'.'
        elif missing<len(d['tube']):msg+=' All tube cases with a bending limit pass that comparison.'
        if missing==len(d['tube']):msg+=' No tube bending limits were supplied.'
        elif missing:msg+=f' No bending limit was supplied for {missing} of the tube cases.'
        r.note('Coil analysis',msg,RED if failed else BLUE)
    if d['cases']:
        fails=[(c,q)for c in d['cases']for q in c['checks'] if q[6]=='FAIL']
        open_checks=sorted({q[2].split(' (')[0].lower()for c in d['cases']for q in c['checks'] if q[6] not in ('PASS','FAIL')})
        if fails:
            c,q=max(fails,key=lambda z:z[1][5])
            msg=f'{len(fails)} comparisons exceed a limit. Highest utilization is {percent(q[5])} for {q[2]} on {c["ref"]}, {q[0]} ({METHODS[c["method"]]}).'
        else:
            msg='All comparisons with a defined limit pass.' if any(q[6]=='PASS' for c in d['cases']for q in c['checks']) else 'No completed frame limit checks.'
        if open_checks:msg+=' Further review is needed for '+', '.join(open_checks)+'.'
        if any(q[7] for c in d['cases']for q in c['checks']):msg+=' Some demands exceed the entered yield strength.'
        r.note('Shipping frame',msg,RED if fails else AMBER if open_checks else TEAL)
    if d['lug']:
        f=max(d['lug'],key=lambda z:z['result']['critical']['utilPct'])
        g=f['result']['critical'];stat=[v['result']['status']for v in d['lug']]
        status='FAIL' if 'FAIL' in stat else 'REVIEW' if 'REVIEW' in stat else 'PASS'
        r.note('Pin and lug hole   /   '+status,
               f'Highest local use is {percent(g["utilPct"]/100)} for {lug_engine.CHECKS[g["gov"]].lower()} on {f["name"]}. '
               +('Review the open items in the pin section.' if status=='REVIEW' else 'See the individual hole and member checks.'),
               {'PASS':TEAL,'REVIEW':AMBER,'FAIL':RED}[status])
    if d['issues']:
        names={q['code']:q['name'] for q in d['records']}
        r.table([('Record',163),('Case',94),('Reason results were withheld',275)],
                [[code+'   '+names[code],stage+' / '+method,msg]for code,stage,method,msg in d['issues']],
                left=(0,1,2),title='Unresolved inputs and calculations',size=9.1)
    for message in d['notes']:r.note('Check independent inputs',message,AMBER)
    if d['cases'] or d['lug']:
        r.para('Static analysis only. Dynamic lifting, rigging design and weld capacity require separate verification. This report does not authorize lifting.',9.65,MUTED)
    else:
        r.para('The results cover the selected inputs only. Review all assumptions and acceptance criteria before use.',9.65,MUTED)


def _cg(r,d):
    cases=d['cg']
    if not cases:return
    r.start(CG,'Center of gravity by calculation','Distance from the left end')
    r.para('Each saved case uses its own weight and coordinate inputs. Positions are in inches from the left end.')
    r.table([('ID',39),('Saved calculation',228),('Length|in',72),('Weight|lbf',91),('CG|in',82)],
            [[x['code'],x['name'],n(x['length'],3),n(x['weight']),n(x['cg'],4)]for x in cases],left=(0,1),strong=(4,))
    lo=min(0,min(k['cg']for k in cases)); hi=max(max(k['length'],k['cg'])for k in cases)
    sx=lambda a:128+358*(a-lo)/(hi-lo)
    r.sub('CG and support positions' if d['packages'] else 'CG positions','COMMON SCALE   /   in',minimum=58)
    for a in cases:
        matches=[f for f in d['packages']if a['code'] in f['match'].split(', ')]
        r.need(23);y=r.y+10
        r.text(40,y+3,a['code'],9.8,'Bold',NAVY)
        r.line(sx(0),y,sx(a['length']),y,'#B8CCDA',2)
        if len(matches)==1 and lo<=matches[0]['a']<matches[0]['b']<=hi:
            f=matches[0];r.line(sx(f['a']),y,sx(f['b']),y,BLUE,1.5)
            for key in ['a','b']:
                x=sx(f[key]);r.line(x,y-5,x,y+5,BLUE,1.4)
        x=sx(a['cg'])
        r.c.setFillColorRGB(0,.47,.44);r.c.circle(x,792-y,3.8,fill=1,stroke=0)
        r.text(572,y+3,n(a['cg'],3)+' in',9.5,'Bold',TEAL,'r')
        r.y+=20
    r.y+=6
    r.equations(groups('cg',options={'models':[a['inputs']for a in cases]}))
    if d['packages']:
        _package_table(r,d['packages'])


def _package_table(r,rows):
    r.table([('Frame',56),('CG match',75),('Weight|lbf',81),('CG|in',61),('A at X|in',62),('B at X|in',62),('A load|lbf',74),('B load|lbf',74)],
            [[p['code'],p['match'],n(p['weight']),n(p['cg'],3),n(p['a'],3),n(p['b'],3),n(p['A']),n(p['B'])]for p in rows],
            left=(0,1),title='Package distribution by frame record',tag='BEFORE FRAME WEIGHT')
    r.para('Matches use weight and CG position. Loads exclude frame weight and the load multiplier.',9.5,MUTED)


def _tube(r,d):
    a=d['tube']
    if not a:return
    r.start(TUBE,'Straight tube response',f'{len(a)} saved cases')
    r.para('Each row represents one tube on two fixed supports. Reactions are positive upward. Stress and movement are absolute peaks, which can occur at different positions.')
    r.table([('ID',36),('Saved tube',156),('A reaction|lbf',69),('B reaction|lbf',69),('Bending|psi',64),('At x|in',60),('Movement|in',72)],
            [[q['code'],q['name'],n(q['solution'].ra),n(q['solution'].rb),n(q['stress'],1),n(q['x'],3),n(q['disp'],5)]for q in a],left=(0,1),strong=(4,),size=9.3)
    if any(q['limit'] for q in a):
        r.table([('Case',68),('Bending, psi',115),('Limit, psi',115),('Use',92),('Bending check',142)],
                [[q['code'],n(q['stress']),n(q['limit']),percent(q['stress']/q['limit'] if q['limit'] else None),_stress_status(q)] for q in a],
                title='Tube bending limits',strong=(4,))
    else:r.para('No tube bending limits were supplied. Deflection is reported for review.',9.7,AMBER)
    for key,quantity,title,unit in [('stress','stress','Bending stress magnitude','psi'),('disp','deflection','Vertical deflection','in')]:
        q=_max(a,key);s=q['solution']
        points=[(float(x),float(v)*(-1 if key=='disp' else 1))for xs,ys in tube.samples(s,quantity) for x,v in zip(xs,ys)]
        r.need(148)
        pos=q['x'] if key=='stress' else q['vx']
        r.text(572,r.y+9,f'{q["code"]}   /   {n(q[key],5 if key=="disp" else 1)} {unit} at x = {n(pos,3)} in',9.3,'Bold',TEAL,'r')
        r.chart(40,r.y,532,137,title+'  /  '+unit,[points],down=(key=='disp'))
        r.y+=142
    r.para('The horizontal axes show inches from the left tube end. Downward movement is positive on the deflection plot. The fixed-support equations use upward-positive displacement.',9.45,MUTED)
    r.start(TUBE,'Tube calculations','Fixed supports')
    r.equations(groups('tube',options={'models':[x['inputs'] for x in a]}))
    specs=defaultdict(list)
    for t in a:
        b=t['solution'].beam
        specs[(b.length,b.a,b.b,b.od,b.id,b.young)].append(t['code'])
    r.table([('Cases',128),('Length|in',64),('A|in',60),('B|in',60),('OD|in',61),('ID|in',61),('E|psi',85)],
            [[', '.join(keys)]+[n(v,5 if j in (3,4) else 3 if j<5 else 0)for j,v in enumerate(s)]for s,keys in specs.items()],
            title='Geometry and material inputs',tag='TUBE DATUM',size=9.05)


def _ratios(cases):
    # Envelope each check per station. Failed and incomplete subchecks remain visible.
    output=[]
    for c in cases:
        kinds=defaultdict(list)
        for q in c['checks']:
            kinds[q[2],q[6]].append(q)
        for (label,status),rows in kinds.items():
            q=max(rows,key=lambda x:(x[5] if x[5] is not None else -1,x[3] or 0))
            member,mode,_,value,limit,use,status,alert=q
            yield_note=any(t[7] for t in rows)
            compare=(label,status if not yield_note else status+' / above yield',limit)
            output.append((compare,c,member,mode,value,use))
    return output


def _checks_table(r,cases):
    grouped=defaultdict(list)
    for key,*data in _ratios(cases):grouped[key].append(data)
    rows=[]
    for (label,status,limit),entries in grouped.items():
        c,member,mode,value,use=max(entries,key=lambda z:z[3] or 0)
        places=5 if '(in)' in label else 2
        rows.append([label,c['ref']+' · '+member if value is not None else '—',mode if value is not None else '—',
                     n(value,places),n(limit,places),percent(use),status])
    r.table([('Check',114),('Peak location',77),('Model',70),('Demand',73),('Limit',75),('Use',56),('Result',75)],rows,
            left=(0,1,2),title='Governing comparisons',tag='BY LIMIT AND STATUS',size=9.1)
    flags=[]
    for c in cases:
        for q in c['checks']:
            if q[6]=='FAIL' or q[7]:
                flags.append([c['ref'],q[0],q[1],q[2],n(q[3],5 if '(in)' in q[2] else 2),percent(q[5]),q[6]+q[7]])
    if flags:
        r.table([('Case',70),('Part',46),('Model',74),('Check',120),('Demand',72),('Use',63),('Result',92)],flags,
                left=(0,1,2,3),size=9.0,title='Exceeded limits or yield strengths')
    warnings=defaultdict(list)
    for c in cases:
        for t in dict.fromkeys(c['warnings']):
            warnings[t].append(c['ref'])
    for msg,codes in warnings.items():
        r.note('Review the following cases',', '.join(codes)+'. '+msg,AMBER)


def _case_results(r,cases):
    method=cases[0]['method'];simple=method=='simplified'
    r.start(FRAME,METHODS[method]+' frame results',f'{len(cases)} station cases')
    peak=_max(cases,'stress')
    r.para(f'{_ref(peak)} governs bending on {_peak_beams(peak)}. Each row reports the highest demand across the analyzed members. For tied stresses the table identifies one beam.')
    rows=[]
    for k in cases:
        big=max(k['pins'],key=lambda pin:pin[2],default=None)
        bending=_check(k,'Bending (psi)')
        rows.append([k['ref'],k['bid'],n(k['total']),n(big[2]) if big else '—',n(k['stress'],1),
                     percent(bending[5]),n(k['disp'],5),bending[6]])
    r.table([('Case',62),('Beam',42),('Total|lbf',72),('Max pin|lbf',72),('Bending|psi',75),('Use|bending',63),
             ('Movement|in',71),('Bending|check',73)],rows,left=(0,),strong=(4,),size=9.1)
    if simple:
        r.table([('Case',62),('Package|lbf',76),('Frame|lbf',68),('Factor',49),('Left pin|lbf',78),('Right pin|lbf',78),
                 ('Planar|psi',64),('Free lateral|psi',70)],
                [[k['ref'],n(k['coil']),n(k['frame']),n(k['factor']),n(k['pins'][0][2]) if k['pins']else '—',
                  n(k['pins'][1][2]) if k['pins']else '—']+
                 [n(max((abs(z['peaks']['stress']['stress'])for z in k['entries'] if z['mode']==mode),default=None),1)
                   for mode in ('Planar','Free lateral')] for k in cases],
                 title='Station loads and bending models',tag='PEAK STRESS MAGNITUDES',size=9.05)
        r.para('Package and added frame weights precede the load multiplier. The total includes any separate forces. Whole-frame pin reactions use the lift lines, independently of the beam supports.',9.45,MUTED)
    else:
        r.table([('Case',77),('Support',77),('Beam',74),('x, in',83),('Reaction, lbf',105),('Movement, in',116)],
                [[c['ref'],p['id'],p['beam'],n(p['x'],4),n(p['force']),n(p['v'],6)]for c in cases for p in c['solution'].reactions],
                title='Support reactions',tag='UPWARD POSITIVE')
    _checks_table(r,cases)
    if simple:
        extra=[]
        for c in cases:
            for z in c['entries']:
                q=z['torsion']
                if q['internal'] is not None or q['applied'] is not None:
                    row=[c['ref'],z['beam'],n(q['applied']),n(q['internal']),n(q['stress']),n(q['limit']),q['status']]
                    if row not in extra:extra.append(row)
        if extra:
            r.table([('Case',72),('Beam',49),('Applied|lbf·in',83),('Internal|lbf·in',80),('Shear|psi',80),('Limit|psi',75),('Status',93)],
                    extra,title='Eccentric loading')
        if any(z['torsion']['status']=='Unverified' for c in cases for z in c['entries']):
            r.para('Unverified torsion indicates missing load offsets, restraint or section information. A bending check does not cover torsional stress.',9.7,AMBER)
    else:
        r.para('This model checks nominal bending and, where applicable, rod tension. Eccentric-load torsion, local bearing and weld strength require separate review.',9.7,AMBER)


def _leaders(c):
    """One series per member, retaining the mode governing its bending stress."""
    if c['method']=='simplified':
        members=defaultdict(list)
        for q in c['entries']:members[q['beam']].append(q)
        for bid,solutions in members.items():
            z=max(solutions,key=lambda t:abs(t['peaks']['stress']['stress']))
            yield bid,z['mode'],z['peaks']['stress'],z['rows']
    else:
        for bid,q in c['solution'].beam_results.items():
            yield bid,c['mode'],q['peak_stress'],q['samples']


def _layout(r,c,related):
    m=c['model']
    r.start(FRAME,'Frame schematic',METHODS[c['method']]+'   /   '+c['ref'])
    r.para('Design used by '+', '.join(t['ref']for t in related)+'. The inspection line marks the peak bending section for '+c['ref']+'.')
    r.need(185)
    try:
        image=fv.frame_svg(m,inspect_x=c['x'],inspect_beam=c['bid'])
    except (ValueError,KeyError,TypeError,ArithmeticError):
        image=None
    if not r.svg(image,180):
        r.note('Schematic unavailable','The saved design does not contain enough geometry to draw the frame.',AMBER)
    simple=c['method']=='simplified'
    if simple:
        settings=m['analysis']['simple']
        active=[s for s in settings['seats'].values() if s['active']]
        source=settings['weight_source']
        distribution=dict(zip(DISTRIBUTIONS,('equal shares','relative shares','direct forces')))
        weights=dict(zip(SOURCES,('entered separately','calculated from the geometry','taken from beam loads',
                                  'included in the package','included in the seat forces')))
        pins=dict(zip(PINS,('Lift lines follow the design pins.','Lift lines were entered separately.',
                            'Lift lines are unverified.')))
        seats='seat' if len(active)==1 else 'seats'
        r.para(f'{c["ref"]} uses {len(active)} active {seats} with {distribution[settings["distribution"]]}. '
               f'Frame weight is {weights[source]}. {pins[settings["pins"]]} See the force diagrams for the applied loads.',9.75,MUTED)
    else:
        sw='included' if m['loading']['self_weight'] else 'excluded'
        r.para(f'Detailed model with {c["mode"].lower()} bending. Automatic self-weight is {sw}. The schematic shows the saved design and support positions.',9.75,MUTED)
    ids={x[0]for x in _leaders(c)}
    rows=[]
    for b in m['beams']:
        rows.append([b['id'],b['name'],b['section_type'],n(b['length'],3),'Analyzed' if b['id'] in ids else 'Excluded'])
    r.table([('ID',48),('Beam name',206),('Section',127),('Length, in',75),('Bending',80)],rows,
            left=(0,1,2),size=9.1,title='Frame members')
    gallery=[]
    for bid,mode,peak,series in _leaders(c):
        beam=next(b for b in m['beams'] if b['id']==bid)
        if beam['section_type']=='Custom properties':
            continue
        x=peak['x']
        try:
            if simple:
                sec,g=sections(m,bid).at(x,side={'left':-1,'right':1}.get(peak.get('side'),0))
            else:
                geo=c['solution'].geometry
                # Match the element face used in the detailed worksheet at a step.
                a,b=peak['element_start'],peak['element_end']
                inset=min((b-a)/4,1e-8)
                probe=min(max(x,a+inset),b-inset)
                sec,g=geo.props(bid,probe),geo.section(bid,probe)
            if g is None or g.is_empty:raise ValueError('Empty outline')
            gallery.append((bid,n(x,4),fv.section_svg(g,sec,f'{bid} · x = {n(x,4)} in',color=fv.beam_color(m,bid))))
        except (ArithmeticError,ValueError,KeyError,TypeError):
            r.para(f'{bid} at x = {n(x,4)} in has no renderable section view.',9.6,AMBER)
    if gallery:
        columns=4 if len(gallery)==4 else 3
        for i in range(0,len(gallery),columns):
            row=gallery[i:i+columns]
            r.sub('Remaining sections at peak bending','AT THE INDIVIDUAL BEAM PEAKS',minimum=185)
            w=WIDTH/len(row)
            for j,(bid,x,svg) in enumerate(row):
                r.svg(svg,139,w-5,40+j*w,False)
                r.text(40+(j+.5)*w,r.y+150,bid+'   /   x = '+x+' in',9.4,'Bold',NAVY,'c')
            r.y+=160
    if any(b['section_type']=='Custom properties'for b in m['beams'] if b['id'] in ids):
        r.para('A section defined by properties alone has no drawable material outline.',9.6,MUTED)
    if any(len(b.get('components',[]))>1 for b in m['beams']if b['id'] in ids):
        r.para('Overlapping components along a built-up member share curvature. Verify the connections needed for composite action separately.',9.7,MUTED)


def _detailed_forces(c):
    """Use the same external actions as the app, grouping coincident arrows for print."""
    beams=c['model']['beams']
    forces=defaultdict(float)
    for action in fv.external_forces(c['solution']):
        if action['kind']!='Lifting reaction':
            forces[action['x'],action['F']>0]-=action['F']
    reactions=defaultdict(float)
    for _,x,v in c['pins']:
        reactions[x]+=v
    return simple_plots.fbd('Whole frame · external resultants', min(b['x']for b in beams),
                            max(b['x']+b['length']for b in beams),
                            [(x,x,v)for (x,_),v in forces.items()],list(reactions.items()))


def _response(r,c):
    simple=c['method']=='simplified'
    entries=list(_leaders(c))
    r.start(FRAME,'Beam response',METHODS[c['method']]+'   /   '+c['ref'])
    r.para(_ref(c)+'. Shown for the highest bending stress among the cases with this design. Each beam uses its governing bending model.')
    rows=[]
    for bid,mode,peak,series in entries:
        vals=[max(abs(z[q]) for z in series)for q in ('M','V','stress','v')]
        rows.append([bid,mode,n(peak['x'],4),n(vals[0]),n(vals[1]),n(vals[2]),n(vals[3],5)])
    r.table([('Beam',53),('Bending model',93),('Stress x|in',71),('Moment|lbf·in',84),('Shear|lbf',68),('Stress|psi',80),('Movement|in',83)],
            rows,left=(0,1),strong=(5,),title='Peak response magnitudes',size=9.1)
    for k in range(0,len(entries),6):
        lines=entries[k:k+6]
        r.need(275)
        for j,(bid,mode,_,_) in enumerate(lines):
            r.text(40+j*(WIDTH/len(lines)),r.y+9,bid,9.5,'Bold',PALETTE[j])
        r.y+=20
        for j,(key,title) in enumerate((('M','Bending moment  /  lbf·in'),('V','Shear force  /  lbf'),
                                        ('stress','Bending stress  /  psi'),('v','Vertical deflection  /  in'))):
            series=[[(s['x'],s[key]) for s in item[3]] for item in lines]
            r.chart(40+(j%2)*274,r.y+117*(j//2),258,112,title,series,down=key=='v' and simple)
        r.y+=236
    r.para('Horizontal axes use the common frame datum x in inches. Positive movement is '+('downward.' if simple else 'upward.'),9.5,MUTED)
    height=154 if simple else 136
    r.sub('Whole-frame forces','LOADS AND SUPPORT REACTIONS',minimum=height+25)
    r.svg(simple_report._diagram(c['st']) if simple else _detailed_forces(c),height)


def _forces(r,c):
    simple=c['method']=='simplified'
    r.start(FRAME,'Member forces',METHODS[c['method']]+'   /   '+c['ref'])
    if simple:
        beams=[q for q in c['st']['beams'] if q['selected']]
        r.para('The effective supports define each beam span. Lift-line reactions, where available, refer to the whole frame. A uniform load appears at its resultant position in the force diagram.')
        r.table([('Beam',60),('Left x|in',83),('Right x|in',82),('Left reaction|lbf',99),('Right reaction|lbf',104),('Forces|count',78)],
                [[b['id'],n(b['a'],4),n(b['b'],4),n(b['left']),n(b['right']),str(len(b['forces']))]for b in beams],
                title='Effective support reactions')
        for b in beams:r.svg(simple_report._diagram(c['st'],b),112)
        rows=[[b['id'],q['id'],n(q['x'],4),n(q['end'],4),n(q['force'],3),n(q.get('offset'),4)]
              for b in c['st']['beams']for q in b['forces']]
        r.table([('Member',71),('Load',78),('Start x, in',90),('End x, in',90),('Force, lbf',105),('Offset, in',98)],
                rows,title='Applied loads',tag='DOWNWARD POSITIVE   /   TOTAL FORCES',size=9.1)
    else:
        sol=c['solution']
        r.para('The diagrams show resultant forces on the solved members. Distributed loading and bearing retain their actual distribution in the calculation.')
        for bid in sol.beam_results:
            r.svg(fv.member_fbd(sol,bid),120 if len(sol.beam_results)==4 else 150)
        r.start(FRAME,'External forces and rods' if sol.rods else 'External forces',
                METHODS[c['method']]+'   /   '+c['ref'])
        r.para('The whole-frame diagram combines reactions at the same position and groups coincident loads by direction. The table lists the individual forces. Upward forces are positive.')
        r.table([('Source',132),('Action',196),('Position x, in',95),('Force, lbf',109)],
                [[p['kind'],p['label'],n(p['x'],4),n(p['F'],3)] for p in fv.external_forces(sol)],
                left=(0,1),title='External force resultants',tag='INCLUDES THE LOAD MULTIPLIER')
        if sol.rods:
            r.table([('Rod',65),('At x, in',80),('Tension, lbf',97),('Stress, psi',108),('Extension, in',110)],
                    [[z['id'],n(z['x'],3),n(z['tension']),n(z['stress']),n(z['extension'],6)]for z in sol.rods],
                    title='Threaded rod response')


def _frames(r,d):
    if not d['cases']:return
    for method in ('simplified','detailed'):
        cases=[c for c in d['cases']if c['method']==method]
        if not cases:continue
        _case_results(r,cases)
        if d['packages'] and not d['cg'] and (method=='simplified' or not any(c['method']=='simplified'for c in d['cases'])):
            _package_table(r,d['packages'])
        sets=defaultdict(list)
        for c in cases:sets[c['design']].append(c)
        for related in sets.values():
            c=_max(related,'stress')
            _layout(r,c,related)
            _response(r,c)
            _forces(r,c)
        options=dict(models=[c['model']for c in cases],station_cg=any(c['paired'] for c in cases),
                     water=any(c['paired'] and c['inputs']['package']['include_water']for c in cases))
        if method=='simplified':
            options['torsion_results']=[(c['model']['analysis']['simple']['beams'][z['beam']]['torsion'],z['torsion'])
                                        for c in cases for z in c['entries']]
        r.start(FRAME,METHODS[method]+' frame calculations','Symbolic method')
        r.equations(groups(method,options=options))


def _lugs(r,d):
    for c in d['lug']:
        s=c['result'];m=c['inputs'];g=s['critical']
        r.start(LUG,'Pin and lug-hole capacity',c['code']+'   /   '+m['kind'])
        r.para(f'{c["name"]}. The hole carries {n(s["P"])} lbf. The governing local limit is {lug_engine.CHECKS[g["gov"]].lower()} at a pin diameter of {n(g["Dp"],4)} in.')
        r.svg(lug_visuals.lug_svg(m,s['cases'][0]),208)
        r.table([('Hole Ø|in',84),('Plate t|in',72),('Loaded R|in',85),('Side b|in',74),('Plate yield|psi',87),('Tensile|psi',82),('Pin yield|psi',85)],
                [[n(s['cases'][0][k],5) for k in ('Dh','t','R','be')]+
                 [n(m[k],0) for k in ('Fy','Fu','FyPin')]],left=())
        header=[('Limit state',168)]
        for i,case in enumerate(s['cases']):
            header.extend([(n(case['Dp'],4)+' in|allowable, lbf',102),('Use|%',66)])
        rows=[[label]+[v for case in s['cases'] for v in (n(case[key]),percent(s['P']/case[key]))]
              for key,label in lug_engine.CHECKS.items()]
        r.table(header,rows,title='Local allowable loads',tag='LOCAL CHECK   /   '+s['local_status'])
        if s['combined']:
            z=s['combined']
            r.para(f'Combined equivalent stress is {n(z["vm"])} psi against {n(z["allow"])} psi. Utilization is {percent(z["utilPct"]/100)}.')
        if m['member']=='stresses' and m['interaction'] is not None:
            r.para('Entered member interaction is '+percent(m['interaction']/100)+'.')
        r.note('Overall lug assessment   /   '+s['status'],' '.join(s['reasons']) or 'The supplied local and member checks meet their respective limits.',
               {'FAIL':RED,'REVIEW':AMBER,'PASS':TEAL}[s['status']])
        r.para('Double-plane shear refers to the plate beside the hole. Pin shear, pin bending and weld strength are outside the local hole calculation.',9.6,MUTED)
    if d['lug']:
        r.start(LUG,'Pin-hole calculations','Local limit states')
        r.equations(groups('lug',options={'models':[q['inputs']for q in d['lug']]}))


def render(data, report_date=None):
    sections=[SUMMARY]+[section for section,key in [(CG,'cg'),(TUBE,'tube'),(FRAME,'cases'),(LUG,'lug')]if data[key]]
    with LOCK:
        r=Report(data['name'],(report_date or date.today()).strftime('%d %b %Y').upper(),sections)
        _summary(r,data)
        _cg(r,data)
        _tube(r,data)
        _frames(r,data)
        _lugs(r,data)
        return r.finish()


def generate_pdf(project,method=None,progress=None):
    return render(collect(project,method,progress))
