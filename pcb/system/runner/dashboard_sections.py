"""Conceptual dashboard views. Discussion notes never write engineering or approval records."""
import html
import json
import pathlib
import re

E = html.escape

CSS = """
.dash-intro{display:flex;justify-content:space-between;gap:16px;align-items:center}.eyebrow{font-size:11px;letter-spacing:.12em;text-transform:uppercase;color:var(--acc);font-weight:600}
.dash-intro h1{font-size:30px}.arch h2,.dq h2{font-size:22px;text-transform:none;letter-spacing:-.02em;color:var(--ink)}
.arch h3{margin:0 0 8px;font-size:16px}.arch p{margin:8px 0}.req-grid{display:grid;grid-template-columns:1fr 1fr;gap:12px}
.req-group{border:1px solid var(--line);border-radius:10px;padding:14px}.req-group h3{color:var(--acc)}
.req-row{padding:8px 0;border-top:1px solid var(--line);font-size:13px;display:grid;grid-template-columns:1fr auto;gap:8px}.req-row small{display:block;color:var(--mut)}
.ds{font-size:11px;border:1px solid var(--line);border-radius:5px;padding:2px 6px;align-self:start;white-space:nowrap;color:var(--mut)}
.ds.required{color:var(--acc);background:var(--acc2)}.ds.open{color:var(--warn)}
.ds.acc{color:#fff;background:var(--accd);border-color:var(--accd);font-weight:600}
.oacc{margin-top:8px;padding:8px 12px;border-left:3px solid var(--accd);border-radius:0 8px 8px 0;font-size:13px}
.vpend{font-size:11.5px;color:var(--mut);border:1px dashed var(--line);border-radius:5px;padding:1px 6px;margin-left:6px}
.step-nav{display:flex;gap:8px;flex-wrap:wrap;margin:16px 0}.step-nav button,.arch-toggle{border:1px solid var(--line);border-radius:8px;padding:10px 12px;background:var(--card);color:var(--ink);font:inherit;cursor:pointer}
.step-nav button[aria-pressed=true]{background:var(--acc);color:var(--card);border-color:var(--acc)}
.step-nav small{display:block;font-size:10px;opacity:.8}button:focus-visible,summary:focus-visible,a:focus-visible{outline:3px solid var(--info);outline-offset:3px}
.sketch-wrap{border:1px solid var(--line);border-radius:12px;background:var(--bg);padding:12px}.sketch-wrap svg{width:100%;height:auto;display:block;max-height:560px}
.sketch-wrap .box{fill:var(--card);stroke:var(--acc);stroke-width:1.6}.sketch-wrap .future{stroke-dasharray:6 5}.sketch-wrap text{fill:var(--ink);font-family:inherit;font-size:15px}.sketch-wrap .small{font-size:12px;fill:var(--mut)}
.sketch-wrap .wire{fill:none;stroke:var(--acc);stroke-width:2.5;stroke-linecap:round;stroke-linejoin:round}.sketch-wrap .data{stroke:var(--info);stroke-dasharray:5 4}.sketch-wrap .control{stroke:var(--warn);stroke-dasharray:2 5}
.sketch-tools{display:flex;justify-content:space-between;align-items:center;gap:12px;margin-bottom:8px}.sketch-tools span{font-size:12px;color:var(--mut)}
.arch-detail{display:grid;grid-template-columns:1fr 1fr;gap:20px;margin-top:18px}.arch-detail ul{padding-left:18px;margin:8px 0}.arch-detail li{margin:6px 0}
.arch-callout{border-left:3px solid var(--acc);padding:12px 16px;background:var(--acc2);border-radius:0 8px 8px 0}.arch details{margin-top:16px}.arch summary{cursor:pointer;font-weight:600}
.arch table{width:100%;font-size:12px}.arch th,.arch td{padding:10px;text-align:left;border-bottom:1px solid var(--line)}
.arch .research-card{padding:14px;border:1px solid var(--line);border-radius:10px}.research-card summary span{display:block;color:var(--mut);font-size:12px;font-weight:400;margin-top:5px}.research-card dl{display:grid;grid-template-columns:135px 1fr;gap:8px 14px;font-size:13px}.research-card dt{font-weight:600;color:var(--acc)}.research-card dd{margin:0}.arch .research-links{display:flex;gap:14px;flex-wrap:wrap;font-size:12px}.arch .nav-diagrams{display:grid;gap:16px;margin-top:18px}.arch .deferred{border-left-color:var(--warn)}
.arch .module-scale{width:100%;height:auto;max-height:210px}.module-scale rect{fill:var(--acc2);stroke:var(--acc);stroke-width:1.5}.module-scale text{fill:var(--ink);font:12px system-ui}
.dq article{border:1px solid var(--line);border-radius:10px;padding:18px;margin:12px 0}.dq article h3{font-size:18px;margin:7px 0}.dq .qmeta{display:flex;gap:8px;align-items:center;color:var(--mut);font-size:12px}.dq .qcols{display:grid;grid-template-columns:1fr 1fr;gap:20px}.dq .qcols b{font-size:12px;color:var(--acc)}.dq .qcols p{margin:5px 0}.dq details{margin-top:12px;font-size:12px;color:var(--mut)}.dq summary{cursor:pointer}.dq li{margin:8px 0}
.route-steps{display:grid;grid-template-columns:repeat(4,1fr);gap:10px}.route-steps article{padding:14px;border:1px solid var(--line);border-radius:8px}.route-steps b{display:block;margin:6px 0}.route-steps p{font-size:12px;color:var(--mut)}
.reply{margin-top:12px;border-top:1px dashed var(--line);padding-top:10px}.reply label{display:block;font-size:12px;font-weight:600;color:var(--acc)}.reply textarea{display:block;width:100%;box-sizing:border-box;min-height:64px;margin-top:4px;font:inherit;font-size:14px;padding:8px;border:1px solid var(--line);border-radius:8px;background:var(--card);color:var(--ink);resize:vertical}.reply .rbar{display:flex;gap:10px;align-items:center;margin-top:6px;font-size:12px;color:var(--mut)}.reply button,.replyall button{font:inherit;font-size:13px;padding:5px 10px;border:1px solid var(--line);border-radius:6px;background:var(--card);color:var(--ink);cursor:pointer}.replyall{border:1px solid var(--acc);background:var(--acc2);border-radius:10px;padding:12px 14px;margin:0 0 14px}.replyall button{border-color:var(--acc);font-weight:600}.replyall .rstate{margin-left:10px;font-size:13px;color:var(--acc);font-weight:600}.oans,.ofu{margin-top:10px;padding:8px 12px;border-radius:0 8px 8px 0;font-size:13px}.oans{border-left:3px solid var(--acc);background:var(--acc2)}.ofu{border-left:3px solid var(--info)}.oans p,.ofu p{margin:4px 0 0}.revrow{border-top:1px solid var(--line);padding:10px 0}.revrow h3{margin:0 0 4px}.revrow .rk{font-size:11px;border:1px solid var(--line);border-radius:5px;padding:1px 6px;margin-left:6px;color:var(--mut);font-weight:400}.revrow .rk.intent{color:var(--acc);border-color:var(--acc)}.revrow .rint{font-size:12.5px;color:var(--mut);margin:4px 0}
@media(max-width:700px){.req-grid,.arch-detail,.dq .qcols{grid-template-columns:1fr}.route-steps{grid-template-columns:1fr 1fr}.dash-intro{display:block}.step-nav button{flex:1 0 27%;font-size:12px}.req-row{font-size:12px}.arch h2{font-size:20px}}
"""

JS = """(function(){var root=document.getElementById('architecture');if(!root)return;
var buttons=Array.from(root.querySelectorAll('[data-arch-step]')),svg=root.querySelector('#architecture-sketch'),all=root.querySelector('#arch-overview');
if(!svg)return;var step=1,overview=false;
function draw(){root.querySelectorAll('[data-sketch-stage]').forEach(function(x){x.style.display=overview||Number(x.dataset.sketchStage)<=step?'':'none';});
root.querySelectorAll('[data-arch-detail]').forEach(function(x){x.hidden=Number(x.dataset.archDetail)!==step;});
buttons.forEach(function(b){b.setAttribute('aria-pressed',Number(b.dataset.archStep)===step?'true':'false');});
svg.setAttribute('viewBox',!overview&&step===1?'385 315 395 245':'0 0 960 640');
all.setAttribute('aria-pressed',overview?'true':'false');all.textContent=overview?'Show this step only':'Show the whole plan';
root.querySelector('#arch-stage-caption').textContent='Exploring step '+step+' of '+buttons.length+' · selections are for viewing only';}
buttons.forEach(function(b){b.addEventListener('click',function(){step=Number(b.dataset.archStep);draw();});});
all.addEventListener('click',function(){overview=!overview;draw();});draw();})();"""


def node(x, y, w, h, title, subtitle, stage, future=False):
    return ('<g data-sketch-stage="%d"><rect class="box%s" x="%d" y="%d" width="%d" height="%d" rx="12"/>'
            '<text x="%d" y="%d">%s</text><text class="small" x="%d" y="%d">%s</text></g>') % (
                stage, ' future' if future else '', x, y, w, h, x+14, y+33, E(title), x+14, y+57, E(subtitle))


def sketch(led=None, battery_label='Pack selection open'):
    gpio = str((led or {}).get('esp32_gpio', '?'))
    paths = [(2,'M190 95 H270',''), (3,'M190 280 H225 V120 H270',''),
             (3,'M450 95 H510',''), (3,'M585 140 V220',''), (3,'M585 305 V375',''),
             (4,'M660 95 H750',''), (4,'M840 140 V260',''),
             (4,'M700 435 H750','data'), (4,'M840 390 V355','data'),
             (2,'M30 95 H12 V530 H490 V500','data'), (2,'M410 430 H470','control'),
             (2,'M410 325 H440 V400 H470','control'),
             (2,'M300 140 V180 H205 V420 H200','control'),
             (5,'M585 500 V565','data')]
    s = ['<svg id="architecture-sketch" viewBox="0 0 960 640" role="img" aria-labelledby="arch-svg-title arch-svg-desc">',
         '<title id="arch-svg-title">Example conceptual connections</title>',
         '<desc id="arch-svg-desc">USB provides charging power and a separate data connection to the ESP32. Battery and charger feed a switched power path, with separate 3.3 volt and 5 volt supplies. Buttons control the ESP32; a data buffer connects it to external LEDs. GNSS and IMU follow in the second design pass. This is a functional sketch, not a wiring diagram.</desc>']
    for stage,path,kind in paths:
        s.append('<path data-sketch-stage="%d" class="wire %s" d="%s"/>' % (stage,kind,path))
    for args in [(470,375,230,125,'ESP32-S3','8 MB PSRAM minimum · 3.3 V',1),
                 (30,50,160,90,'USB-C','Charge + flash',2),
                 (235,390,175,90,'BOOT + RESET','Internal service buttons',2),
                 (235,285,175,80,'MODE · GPIO10','Exposed user button',2),
                 (30,235,160,90,'1S battery',battery_label,3),
                 (270,50,180,90,'Charging + safety','Temperature / protection',2),
                 (30,380,170,90,'Charge indicator','Visible · works with OFF',2),
                 (510,50,150,90,'Power switch','ON to flash',3),
                 (510,220,150,85,'3.3 V supply','For the ESP32',3),
                 (750,50,180,90,'5 V LED supply','Boost + protection',4),
                 (750,260,180,95,'External 65 LEDs','5V · GND · DATA (IO%s)' % gpio,4),
                 (750,390,180,85,'Data buffer','GPIO%s · 3.3 V → 5 V' % gpio,4),
                 (470,565,230,65,'GNSS + IMU','Second pass · first order',5,True)]:
        s.append(node(*args))
    s.append('<g data-sketch-stage="1"><text class="small" x="484" y="464">Runs patterns, USB and wireless</text></g>')
    s.append('<g data-sketch-stage="2"><text class="small" x="200" y="552">USB data (separate from charging power)</text></g>')
    s.append('<g data-sketch-stage="3"><text class="small" x="252" y="183">Battery charge / discharge path</text></g></svg>')
    return ''.join(s)


def part_choices(j, step):
    rows=(j or {}).get('steps',{}).get(str(step),[])
    if not rows:
        return ''
    out=['<h3 style="margin-top:20px">Parts planned for this step</h3><p class=sub>%s</p><div class=scroll><table><thead><tr><th>Job</th><th>Exact part / link</th><th>Current choice and notes</th></tr></thead><tbody>' % E(j['scope'])]
    for p in rows:
        label=p['mpn']+(' · '+p['supplier_pn'] if p.get('supplier_pn') else '')
        link='<a href="%s">%s</a>'%(E(p['url']),E(label)) if p['url'] else E(label)
        if p.get('datasheet'):
            link+='<br><a href="%s">Manufacturer datasheet</a>'%E(p['datasheet'])
        supply=p.get('availability',{}).get('summary','')
        out.append('<tr><td>%s</td><td>%s</td><td><b>%s</b><br>%s%s</td></tr>'%(E(p['role']),link,E(p['status']),E(p['note']),'<p class=sub>'+E(supply)+'</p>' if supply else ''))
    out.append('</tbody></table></div>')
    if step==2:
        out.append('<p class=sub>%s</p>'%E(j['button_selection']['implementation']))
    return ''.join(out)


def charging_indicator(j):
    if not j:
        return ''
    out=['<div id="charging-indicator"><h3 style="margin-top:20px">Charging light · small electrical addition</h3><div class=arch-callout><b>%s</b><p>%s</p></div><p>%s</p>'%(E(j['status']),E(j['purpose']),E(j['impact'])),
         '<div class=sketch-wrap><svg viewBox="0 0 880 140" role=img aria-label="Charger status pins through a status interface to an externally visible charging LED, independent of the ESP32">',
         '<path class="wire control" d="M240 65 H315 M565 65 H625"/>',
         '<rect class=box x=20 y=25 width=220 height=80 rx=10/><text x=36 y=57>BQ25185 charger</text><text class=small x=36 y=82>STAT1 + STAT2</text>',
         '<rect class=box x=315 y=25 width=250 height=80 rx=10/><text x=331 y=57>Status + power interface</text><text class=small x=331 y=82>Works while ESP32 is off</text>',
         '<rect class=box x=625 y=25 width=235 height=80 rx=10/><text x=641 y=57>Resistor + amber LED</text><text class=small x=641 y=82>Outside-visible indicator</text></svg></div>',
         '<p>%s</p><p>%s</p><details><summary>Electrical behavior and later CAD work</summary><p>%s</p><p>%s</p><p>%s</p><p><a href="%s">%s</a></p></details></div>'%(E(j['appearance']),E(j['circuit']),E(j['behavior']),E(j['budget']),E(j['cad']),E(j['source']),E(j['source_note']))]
    return ''.join(out)


def battery_fit(j):
    if not j:
        return ''
    out=['<div id="battery-cad-fit"><h3>Fit against the current rear CAD</h3><div class="arch-callout deferred"><b>%s · %s</b><p>%s</p></div><p>%s</p><p>%s</p>'%(E(j['cad_run']),E(j['status']),E(j['current']),E(j['owner_direction']),E(j['recommendation'])),
         '<div class=scroll><table><thead><tr><th>Battery</th><th>Body L × W × T (mm)</th><th>Estimated extra rear depth</th><th>Centered radial margin*</th><th>Trade-off</th></tr></thead><tbody>']
    for r in j['rows']:
        if j.get('selected_name') and r['name'] != j['selected_name']:
            continue
        out.append('<tr><td>%s</td><td>%g × %g × %g<br><small>%s</small></td><td>+%.1f mm</td><td>%.2f mm</td><td>%s</td></tr>'%(E(r['name']),r['length_mm'],r['width_mm'],r['thickness_mm'],E(r['confidence']),r['illustrative_extra_depth_mm'],r['centered_radial_margin_mm'],E(r['note'])))
    out.append('</tbody></table></div><p class=sub>*%s</p><details><summary>Fit checks and required parameter work</summary><p>%s</p><ul>%s</ul><p class=sub>Evidence: %s</p></details></div>'%(E(j['method']),E(j['source_mismatch']),''.join('<li>%s</li>'%E(x) for x in j['next_parameters']),'; '.join('<a href="%s">%s</a>'%(E('../../../'+s['path']),E(s['reason'])) for s in j['sources'])))
    return ''.join(out)


def battery_section(j):
    if not j:
        return ''
    if j.get('selection'):
        chosen=j['selection']
        c=next(c for c in j['candidates'] if c['variant']==chosen['variant'])
        out=['<div id="battery-shortlist"><h3>Selected battery · ordered separately</h3>',
             '<div class=arch-callout><b>%s</b><p>%s</p><p><a href="%s">Order page for this exact variant</a> · <a href="%s">Datasheet of this exact variant</a></p></div>' % (E(c['name']),E(chosen['note']),E(chosen['order_url']),E(chosen['datasheet'])),
             '<p>%s. %s</p><p>%s</p><p class=sub>%s</p><dl>' % (E(c['capacity']),E(c['size']),E(chosen['smallest_note']),E(chosen['source_note']))]
        for key,label in [('variant','Exact variant'),('voltage','Voltage'),('current','Current limits'),('temperature','Temperature sensor'),('connection','Connector / pin order'),('tradeoff','Fit still to complete')]:
            out.append('<dt><b>%s</b></dt><dd>%s</dd>'%(label,E(c[key])))
        out.append('</dl><p>%s</p><h3>What this means for the LEDs</h3><p>%s</p><details><summary>Implementation checks</summary><ul>%s</ul></details></div>'%(E(c['open']),E(j['power_note']),''.join('<li>%s</li>'%E(x) for x in j['next'])))
        return ''.join(out)
    if j.get('sourcing_hold'):
        return '<div id="battery-shortlist"><h3>Battery selection · open</h3><div class="arch-callout deferred"><p>%s</p></div><p>%s</p></div>' % (E(j['sourcing_hold']), E(j['power_note']))
    out = ['<div id="battery-shortlist"><h3>Battery shortlist · reputable suppliers</h3>',
           '<p class=sub>%s · checked %s. Stock and prices can change.</p>' % (E(j['status']), E(j['checked'])),
           '<div class=arch-callout><b>Suggested starting point</b><p>%s</p></div><p>%s</p>' % (E(j['recommendation']), E(j['reference'])),
           '<div class=scroll><table><thead><tr><th>Candidate</th><th>Capacity</th><th>Fit / size</th><th>Supply snapshot</th></tr></thead><tbody>']
    for c in j['candidates']:
        out.append('<tr><td><b>%s</b><br>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>' % tuple(E(c[k]) for k in ('name', 'verdict', 'capacity', 'size', 'stock')))
    out.append('</tbody></table></div><p class=sub>Open a candidate below for electrical limits, temperature sensing, exact variant and source links. PCM means the pack’s protection circuit; NTC means its temperature sensor.</p>')
    fields = [('variant','Exact variant'), ('voltage','Voltage'), ('current','Current limits'), ('temperature','Temperature'),
              ('connection','Connection'), ('protection','Protection'), ('evidence','Evidence'), ('tradeoff','Trade-off'), ('open','Still to verify')]
    for i,c in enumerate(j['candidates']):
        out.append('<details class=research-card%s><summary>%s<span>%s</span></summary><dl>' % (' open' if i==0 else '', E(c['name']), E(c['verdict'])))
        out.extend('<dt>%s</dt><dd>%s</dd>' % (label,E(c[key])) for key,label in fields)
        out.append('</dl><div class=research-links>')
        out.extend('<a href="%s">%s</a>' % (E(s['url']),E(s['name'])) for s in c['links'])
        out.append('</div></details>')
    out.append('<h3 style="margin-top:20px">What this means for the LEDs</h3><p>%s</p><details><summary>Checks before selecting a battery</summary><ul>%s</ul></details>' % (E(j['power_note']), ''.join('<li>%s</li>'%E(x) for x in j['next'])))
    out.append('<details><summary>Other suppliers screened</summary><ul>')
    out.extend('<li><a href="%s">%s</a> — %s</li>' % (E(c['url']),E(c['name']),E(c['reason'])) for c in j['screened'])
    out.append('</ul></details></div>')
    return ''.join(out)


def navigation_section(j):
    if not j:
        return ''
    out = ['<div id="navigation-plan"><div class="arch-callout deferred"><b>Reserved now · develop after the core</b><p>%s</p></div>' % E(j['sequence']),
           '<h3 style="margin-top:18px">Planned chips</h3><div class=scroll><table><thead><tr><th>Part</th><th>Job</th><th>Plan</th></tr></thead><tbody>']
    for c in j['chips']:
        out.append('<tr><td><b>%s · %s</b><br>%s</td><td>%s</td><td>%s</td></tr>' % tuple(E(c[k]) for k in ('ref','name','supplier_pn','role','status')))
    out.append('</tbody></table></div><p class=sub>%s</p>' % E(j['source_note']))
    out.append('''<div class=nav-diagrams><div><h3>Rough connection sketch</h3><div class=sketch-wrap>
<svg viewBox="0 0 960 470" role=img aria-labelledby="nav-connections-title nav-connections-desc">
<title id="nav-connections-title">Conceptual GNSS and motion-sensor connections</title>
<desc id="nav-connections-desc">3.3 volts powers the IMU and optional magnetometer and the GNSS backup. A TPS22917 switches the GNSS main supply. UART and pulse-per-second use a voltage interface between ESP32 and L96. Motion sensors share an I2C bus. Supporting components and individual pins are omitted.</desc>
<path class=wire d="M160 70 H235 M425 70 H700 M110 105 V145 H810 V115 M110 145 V365 H700"/>
<path class="wire data" d="M265 250 H395 M645 250 H820 V115 M200 285 V415 H785 V405 M510 415 V405"/>
<path class="wire control" d="M265 218 H330 V105"/>
<rect class=box x=30 y=35 width=130 height=70 rx=10/><text x=47 y=67>3.3 V rail</text><text class=small x=47 y=87>Core supply</text>
<rect class=box x=235 y=35 width=190 height=70 rx=10/><text x=250 y=67>U14 · TPS22917</text><text class=small x=250 y=87>GNSS power switch</text>
<rect class=box x=700 y=35 width=220 height=80 rx=10/><text x=715 y=67>U11 · L96-M33</text><text class=small x=715 y=89>GNSS + embedded antenna</text>
<text class=small x=466 y=60>Switched GNSS supply</text><text class=small x=440 y=139>Unswitched backup supply</text>
<rect class=box x=65 y=210 width=200 height=75 rx=10/><text x=82 y=244>ESP32-S3</text><text class=small x=82 y=266>Final GPIO map later</text>
<rect class=box x=395 y=210 width=250 height=75 rx=10/><text x=410 y=242>UART + PPS interface</text><text class=small x=410 y=265>ESP 3.3 V ↔ L96 2.8 V logic</text>
<text class=small x=275 y=195>Enable</text><text class=small x=665 y=240>Data / timing</text>
<rect class=box x=390 y=330 width=245 height=75 rx=10/><text x=404 y=360>U12 · LSM6DS3TR-C</text><text class=small x=404 y=384>Accelerometer + gyroscope</text>
<rect class="box future" x=700 y=330 width=220 height=75 rx=10/><text x=716 y=360>U13 · LIS2MDLTR</text><text class=small x=716 y=384>Optional heading sensor</text>
<text class=small x=225 y=443>I²C shared data bus · interrupt lines and support parts omitted</text>
<text class=small x=125 y=350>Sensor power</text>
</svg></div><p class=sub>Power is green; data is dashed blue; switch control is dotted amber. GNSS logic is 2.8 V even though its supply is 3.3 V. The existing UART/PPS interface needs review before simplification.</p></div>
<div><h3>Rough reserved placement</h3><div class=sketch-wrap>
<svg viewBox="0 0 900 470" role=img aria-labelledby="nav-placement-title nav-placement-desc">
<title id="nav-placement-title">Illustrative reserved regions, not PCB placement</title>
<desc id="nav-placement-desc">A circular outline contains separate edge regions for ESP32 and GNSS antennas, a central IMU region, a tentative magnetometer region and a lower power region. These are conceptual reservations only; no size, clearance or routing validation is implied.</desc>
<circle class="box future" cx=230 cy=230 r=195/>
<rect class="box future" x=90 y=110 width=130 height=75 rx=10/><text x=102 y=140>ESP32-S3</text><text class=small x=102 y=163>Antenna edge</text>
<rect class="box future" x=280 y=145 width=120 height=75 rx=10/><text x=291 y=176>L96-M33</text><text class=small x=291 y=197>Antenna region</text>
<rect class="box future" x=210 y=230 width=110 height=60 rx=10/><text x=225 y=255>IMU</text><text class=small x=225 y=275>Near center</text>
<rect class="box future" x=70 y=240 width=120 height=60 rx=10/><text x=80 y=265>Magnetometer</text><text class=small x=80 y=285>Optional</text>
<rect class="box future" x=135 y=330 width=170 height=60 rx=10/><text x=148 y=355>Power + LED rail</text><text class=small x=148 y=375>Inductors / high current</text>
<text x=480 y=102>Reservations only</text><text class=small x=480 y=132>Not to scale. No components moved.</text>
<text class=small x=480 y=185>Keep antenna regions clear of the battery,</text><text class=small x=480 y=206>metal and incompatible copper / components.</text>
<text class=small x=480 y=251>Check IMU orientation and mounting stiffness.</text>
<text class=small x=480 y=296>Keep the magnetometer away from inductors,</text><text class=small x=480 y=317>magnets and high-current LED wiring.</text>
<text class=small x=480 y=366>Battery, connectors and exact clearances</text><text class=small x=480 y=387>will determine the real arrangement.</text>
</svg></div></div></div>''')
    out.append('<details><summary>When this becomes active work</summary><ul>%s</ul></details></div>' % ''.join('<li>%s</li>' % E(x) for x in j['later_checks']))
    return ''.join(out)


def architecture(j):
    if not j:
        return '<section id=architecture class=arch><h2>System architecture</h2><p>No architecture notes yet. Start with requirements, then explain each component with a rough connection sketch.</p></section>'
    out=['<section id=architecture class=arch><div class=eyebrow>Design together · requirements first</div>']
    if j.get('approval'):
        a=j['approval']
        out.append('<div class=arch-callout><b>%s · %s</b><p>%s</p><p class=sub>%s</p></div>'%(E(a['status']),E(a['date']),E(a['summary']),E(a['scope'])))
    out.append('<h2>What this board needs to do</h2><p class=sub>Required means requested for the design, not built or tested. Open choices stay visible as we work through them.</p><div class=req-grid>')
    for group in j['requirements']:
        out.append('<div class=req-group><h3>%s</h3>' % E(group['group']))
        for r in group['items']:
            out.append('<div class=req-row><div><b>%s</b> %s<small>%s · %s</small></div><span class="ds %s">%s</span></div>' % (
                E(r['id']), E(r['text']), E(r['detail']), E(r['source']), 'required' if r['status']=='Required' else 'open', E(r['status'])))
        out.append('</div>')
    out.append('</div><hr><div class=eyebrow>Architecture discussion</div><h2>Explore the system, component by component</h2>'
               '<p>Explore one block at a time. The sketch grows as you move through the steps; exploring a step does not select parts.</p><div class=step-nav aria-label="Architecture steps">')
    for i,st in enumerate(j['steps'],1):
        out.append('<button type=button data-arch-step="%d" aria-pressed="%s">%02d · %s<small>%s</small></button>' % (
            i, 'true' if i==1 else 'false', i, E(st['name']), E(st.get('summary', 'Discussing now' if i==1 else 'Preview / discuss later'))))
    out.append('</div><div class=sketch-wrap><div class=sketch-tools><span id=arch-stage-caption>Conceptual sketch</span>'
               '<button type=button class=arch-toggle id=arch-overview aria-pressed=false>Show the whole plan</button></div>'+sketch(j.get('interfaces', {}).get('led'), j.get('battery_label','Pack selection open'))+
               '<p class=sub>Solid green = power · dashed blue = data · dotted amber = controls. Functional connections only; only selected GPIO labels are shown. Grounds, module pad numbers and support parts are omitted.</p></div>')
    for i,st in enumerate(j['steps'],1):
        out.append('<div data-arch-detail="%d"%s><div class=arch-detail><div><h3>%s</h3><p>%s</p><ul>%s</ul></div>'
                   '<div class=arch-callout><h3>Next engineering checks</h3><p>%s</p><p class=sub>%s</p></div></div>' % (
                       i,'' if i==1 else ' hidden',E(st['title']),E(st['purpose']),''.join('<li>%s</li>'%E(x) for x in st['facts']),E(st['question']),E(st['next'])))
        if i==1:
            out.append('<details open><summary>Selected ESP32 module</summary><p class=sub>Up to 240 MHz. Flash stores firmware and assets; PSRAM holds working data.</p><div class=scroll><table><thead><tr><th>Module</th><th>Flash / PSRAM</th><th>Body (mm)</th><th>Design notes</th></tr></thead><tbody>')
            for m in j['modules']:
                out.append('<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>' % tuple(E(m[k]) for k in ('name','memory','size','note')))
            out.append('</tbody></table></div><p class=sub>Reserve the manufacturer-required antenna clearance in addition to the module body.</p></details>')
        out.append(part_choices(j.get('part_choices'), i))
        if i==2:
            out.append(charging_indicator(j.get('charging_indicator')))
        if i==3:
            out.append(battery_fit(j.get('battery_fit')))
            out.append(battery_section(j.get('battery_research')))
        if i==5:
            out.append(navigation_section(j.get('navigation')))
        out.append('</div>')
    out.append('<details><summary>Sources and scope</summary><p class=sub>Architecture notes summarize our chat. Component proposals are separate from engineering checks and formal review records.</p><ul>')
    out.extend('<li><a href="%s">%s</a></li>'%(E(s['url']),E(s['name'])) for s in j['sources'])
    out.append('</ul></details></section>')
    return ''.join(out)


def manifest_questions(manifests, known):
    """Product choices a change manifest leaves open (`open_for_owner` items whose kind starts with "product"), newest
    manifest wins per id; ids already in owner_questions.json (`known`) are skipped: the registry's wording wins."""
    got = {}
    for m in manifests or []:
        for it in (m.get('open_for_owner') or []) if isinstance(m, dict) else []:
            if not isinstance(it, dict) or not it.get('id') or it['id'] in known:
                continue
            if not str(it.get('kind') or '').lower().startswith('product'):
                continue
            opts = []
            for o in it.get('options') or []:
                if isinstance(o, dict):
                    o = dict(o)
                    if not o.get('text'):
                        o['text'] = ('%s: %s' % (o['id'], o.get('title') or '')) if o.get('id') else str(o.get('title') or o)
                    opts.append(o)
                else:
                    opts.append({'text': str(o)})
            rec = it.get('recommendation') or it.get('manager_default')
            got[it['id']] = {'id': it['id'], 'title': it.get('title') or it['id'], 'kind': it.get('kind'),
                             'question': it.get('question') or '', 'waiting': True,
                             'dashboard': {'status': 'Waiting for you', 'title': it.get('title') or it['id'],
                                           'question': it.get('question') or '', 'why': it.get('why') or it.get('kind') or '',
                                           'next': ('Suggested: %s' % rec) if rec else 'Reply in chat with the id.',
                                           'options': opts, 'section': 'product',
                                           'source': 'change manifest %s' % m.get('_file', m.get('revision', '?'))}}
    return list(got.values())


def waiting_on_owner(it):
    """An owner question still waits on the owner: its explicit `waiting` flag when the manager sets one, else unless its
    kind says it is answered (owner_questions.json)."""
    if isinstance(it.get("waiting"), bool):
        return it["waiting"]
    return not str(it.get("kind") or "").strip().lower().startswith("answered")


def is_red(it):
    """A decision card the "Red" filter showsits kind is a limit shortfall or a safety item
    ("... (not electrical safety)" is not one)."""
    k = str(it.get('kind') or '').lower()
    return bool(re.search(r'limit shortfall|safety', k)) and not re.search(r'\bnot (?:electrical )?safety', k)


ACCEPTED_WORD = 'Error \u2013 accepted'   # 
_ERR_BLOCKS = re.compile(r'\bG8 row\b|\bsafety (?:item|register)\b', re.I)


def is_error_item(it):
    """An owner item about a failing limit or a safety item: a Red kind (is_red), or its `blocks` names a G8 row or a
    safety item / register (the exception and ruling items such as J1, D14b, D30, D26)."""
    return is_red(it) or bool(_ERR_BLOCKS.search(str(it.get('blocks') or '')))


def is_accepted(it):
    """The owner answered the item in his own words: not history, not waiting, a non-empty `answer`."""
    return isinstance(it, dict) and not is_history(it) and not waiting_on_owner(it) and \
        it.get('answer') not in (None, '', [], {})


def formal_record_ids(d):
    """Subject ids of the exception_accept owner records in <D>/reports/decisions/*.json (not validated here: only
    used to say "formal record pending" when none names the item)."""
    ids, p = set(), pathlib.Path(d) / 'reports' / 'decisions'
    for f in (sorted(p.glob('*.json')) if p.is_dir() else []):
        try:
            rec = json.loads(f.read_text(encoding='utf-8'))
        except (OSError, ValueError, UnicodeError):
            continue
        if isinstance(rec, dict) and rec.get('kind') == 'exception_accept':
            sid = ((rec.get('scope') or {}).get('subject') or {}).get('id')
            if sid:
                ids.add(str(sid))
    return ids


def has_formal_record(it, ids):
    """A record's subject id equals the item id or is named in its `blocks` (e.g. G8 row R14, S-09)."""
    txt = '%s %s' % (it.get('id'), it.get('blocks') or '')
    return any(re.search(r'(?<![\w-])%s(?![\w-])' % re.escape(i), txt) for i in ids or ())


def pending_note(it, ids):
    return '' if has_formal_record(it, ids) else ' <span class=vpend>formal record pending</span>'


def accepted_block(it, ids):
    """"Accepted by you <date>: <his literal answer>" under an accepted validation card."""
    when = it.get('answered')
    return '<div class=oacc><b>Accepted by you%s:</b> %s%s</div>' % (
        (' ' + E(_txt(when))) if when not in (None, '', True, False) else '', E(_txt(it.get('answer'))),
        pending_note(it, ids))


def _question_card(it, formal=()):
    d=it.get('dashboard')
    if not d:
        d={'status':'Waiting for you' if it.get('waiting',not str(it.get('kind','')).startswith('answered')) else 'Recorded in earlier discussion',
           'title':it['title'],'question':it['question'],'why':it.get('blocks',''),'next':it.get('numbers',''),'options':it.get('options',[])}
    hist=is_history(it)
    acc=not hist and is_error_item(it) and is_accepted(it)      #an accepted error is not Red
    d=dict(d)
    d.setdefault('status','Answered' if it.get('answer') else 'Waiting for you')
    d.setdefault('title',it.get('title') or it['id'])
    d.setdefault('question',it.get('question') or '')
    d.setdefault('why',it.get('blocks') or it.get('kind') or '')
    d.setdefault('next',it.get('follow_up') or '')
    stat='<span class="ds acc">%s</span>%s'%(E(ACCEPTED_WORD),pending_note(it,formal)) if acc else '<span class=ds>%s</span>'%E(d['status'])
    out=['<article id="question-%s" data-vf-wait=%d data-vf-red=%d data-vf-acc=%d><div class=qmeta><b>%s</b>%s</div><h3>%s</h3><p>%s</p><div class=qcols><div><b>Why it matters</b><p>%s</p></div><div><b>Next action</b><p>%s</p></div></div>' % (
        E(it['id']),0 if hist else int(waiting_on_owner(it)),0 if hist or acc else int(is_red(it)),int(acc),E(it['id']),stat,E(d['title']),E(d['question']),E(d['why']),E(d['next']))]
    if d.get('options'):
        out.append('<ul>'+''.join('<li>%s%s%s</li>'%('<b>Suggested:</b> ' if o.get('recommended') else '',E(o['text']),
                   ('<br><span class=sub>Consequence: %s</span>'%E(o['consequence'])) if o.get('consequence') else '') for o in d['options'])+'</ul>')
    if d.get('source'):
        out.append('<p class=sub>From %s.</p>'%E(d['source']))
    if it.get('dashboard') and it.get('question') and it.get('question')!=d.get('question'):
        out.append('<details><summary>Earlier wording and numbers · retained history</summary><p>%s</p><p>%s</p></details>'%(E(it['question']),E(it.get('numbers',''))))
    out.append(answer_block(it))
    out.append(reply_block('decision', it['id'], d['title'], d['question'], answer=answer_text(it)))
    out.append('</article>')
    return ''.join(out)


def _txt(v):
    return v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)


def answer_block(it):
    """The recorded answer of an owner_questions.json item`answer` as "Your answer (answered)" and
    `follow_up` as "Manager follow-up"; nothing when the fields are absent or empty."""
    if not isinstance(it, dict):
        return ''
    a, when, fu = it.get('answer'), it.get('answered'), it.get('follow_up')
    out = []
    if a not in (None, '', [], {}):
        out.append('<div class=oans><b>Your answer%s</b><p>%s</p></div>' % (
            ' (%s)' % E(_txt(when)) if when not in (None, '', True, False) else '', E(_txt(a))))
    if fu not in (None, '', [], {}):
        out.append('<div class=ofu><b>Manager follow-up</b><p>%s</p></div>' % E(_txt(fu)))
    return ''.join(out)


def answer_text(it):
    """The recorded answer of an owner_questions.json item as plain text for the copy buttons (same fields and rules as
    answer_block); '' when nothing is shown."""
    if not isinstance(it, dict):
        return ''
    a, when, fu = it.get('answer'), it.get('answered'), it.get('follow_up')
    out = []
    if a not in (None, '', [], {}):
        out.append('Your answer%s: %s' % (' (%s)' % _txt(when) if when not in (None, '', True, False) else '', _txt(a)))
    if fu not in (None, '', [], {}):
        out.append('Manager follow-up: %s' % _txt(fu))
    return ' / '.join(out)


def reply_block(kind, item_id, title, question, plain='', expected='', result='', answer=''):
    """"Your reply" under a decision or validation card. REPLIES_JS keeps the text per viewer in
    localStorage (try/catch; the page works without it) and builds the copy text from the data attributes (one builder,
    cardText, for the per-card "Copy question + all replies" and the top "Copy all"). The optional plain / expected /
    result / answer texts are emitted only when non-empty. The reply is a draft for the chat message, never a record."""
    key = re.sub(r'[^A-Za-z0-9_.:-]', '_', '%s:%s' % (kind, item_id))
    extra = ''.join(' data-reply-%s="%s"' % (n, E(str(v))) for n, v in (
        ('plain', plain), ('exp', expected), ('res', result), ('ans', answer)) if v not in (None, ''))
    return ('<div class=reply data-reply-id="%s" data-reply-key="%s" data-reply-title="%s" data-reply-q="%s"%s>'
            '<label>Your reply<textarea rows=3 placeholder="Type your answer; it stays in this browser until you copy it '
            'to the chat"></textarea></label><div class=rbar><button type=button data-reply-copy>Copy question + all '
            'replies</button><span class=rstate role=status aria-live=polite></span></div></div>' % (
                E(str(item_id)), E(key), E(str(title or '')), E(str(question or '')), extra))


REPLIES_JS = r"""(function(){var boxes=[].slice.call(document.querySelectorAll("[data-reply-id]"));if(!boxes.length)return;
var bar=document.querySelector("[role=tablist]"),D=(bar&&bar.getAttribute("data-design"))||"",K="echoes.reply.v1."+D+".";
function get(k){try{return window.localStorage.getItem(K+k)||"";}catch(e){return "";}}
function put(k,v){try{if(v)window.localStorage.setItem(K+k,v);else window.localStorage.removeItem(K+k);}catch(e){}}
function copy(text,done){function legacy(){var ok=false,t=document.createElement("textarea");t.value=text;
t.setAttribute("readonly","");t.style.position="fixed";t.style.top="-1000px";document.body.appendChild(t);t.select();
try{ok=document.execCommand("copy");}catch(e){ok=false;}document.body.removeChild(t);done(ok);}
try{if(navigator.clipboard&&window.isSecureContext){navigator.clipboard.writeText(text).then(function(){done(true);},legacy);return;}}catch(e){}
legacy();}
function flash(el,ok,what){if(!el)return;el.textContent=ok?what:"Copy failed: select the text and copy it by hand";
clearTimeout(el._t);el._t=setTimeout(function(){el.textContent="";},ok?2500:8000);}
function reply(b){var ta=b.querySelector("textarea");return ((ta&&ta.value)||get(b.getAttribute("data-reply-key"))).trim();}
function cardText(b,full){var a=function(n){return b.getAttribute("data-reply-"+n)||"";},v=reply(b),
out=["["+a("id")+"] "+a("title")];if(full){if(a("plain"))out.push("In plain words: "+a("plain"));
out.push("Question: "+a("q"));if(a("exp"))out.push("Expected: "+a("exp"));if(a("res"))out.push("Result: "+a("res"));
if(a("ans"))out.push("Recorded answer: "+a("ans"));}out.push("Reply: "+(v||"(none)"));return out;}
boxes.forEach(function(b){var ta=b.querySelector("textarea"),k=b.getAttribute("data-reply-key"),st=b.querySelector(".rstate");
ta.value=get(k);ta.addEventListener("input",function(){put(k,ta.value.trim()?ta.value:"");});
b.querySelector("[data-reply-copy]").addEventListener("click",function(){var out=cardText(b,true),n=0;out.push("","Other replies:");
boxes.forEach(function(o){if(o!==b&&reply(o)){n++;out=out.concat(cardText(o,false));}});if(!n)out.push("(none)");
copy(out.join("\n"),function(ok){flash(st,ok,"Copied this question + "+n+" other "+(n==1?"reply":"replies"));});});});
var all=document.getElementById("reply-copy-all");if(all)all.addEventListener("click",function(){
var out=[D+": questions and my replies ("+new Date().toISOString().slice(0,16).replace("T"," ")+")",""];
boxes.forEach(function(b){out=out.concat(cardText(b,true));out.push("");});
var n=boxes.filter(function(b){return reply(b);}).length;
copy(out.join("\n"),function(ok){flash(document.getElementById("reply-copy-state"),ok,"Copied "+boxes.length+
" items ("+n+" with a reply): paste it to the manager in chat");});});})();"""


def replies_bar():
    """The one "Copy all questions and my replies" button at the top of the decisions & validation tab."""
    return ('<div class=replyall id=replies><button type=button id=reply-copy-all>Copy all questions and my replies'
            '</button><span id=reply-copy-state class=rstate role=status aria-live=polite></span><p class=sub>Type a '
            'reply under any card below, then copy everything as plain text (id, title, question, your reply or '
            '"(none)") and paste it to the manager in chat. Replies stay in this browser only; they are drafts, never '
            'a record or an approval.</p></div>')


FILTERS = (("wait", "Needs my reply"), ("red", "Red"), ("acc", "Accepted errors"), ("all", "All"))


def filter_bar(waiting, design=""):
    """The filter bar at the top of the "Your decisions & validation" tabNeeds my reply (the
    default when an item waits, else All) / Red (current failures, accepted errors excluded) / Accepted errors / All
    over every decision and validation card (data-vf-wait / data-vf-red / data-vf-acc); FILTER_JS counts each button's
    cards (the Accepted errors count is amber), applies it and remembers the choice per viewer (localStorage in try/catch)."""
    default = "wait" if waiting else "all"
    return ('<div id=vfilter class=vfilter role=group aria-label="Show cards" data-default="%s" data-design="%s">%s'
            '<span class=vfn role=status aria-live=polite></span></div>' % (default, E(design), "".join(
                '<button type=button data-vf="%s" aria-pressed="%s">%s</button>' % (k, "true" if k == default else
                                                                                     "false", E(t))
                for k, t in FILTERS)))


FILTER_CSS = """
.vfilter{display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin:10px 0}
.vfilter button{font:inherit;font-size:13px;border:1px solid var(--line);border-radius:999px;padding:3px 12px;
background:var(--card);color:var(--ink);cursor:pointer} .vfilter button[aria-pressed="true"]{background:var(--acc);
color:#fff;border-color:var(--acc)} .vfilter .vfn{font-size:12px;color:var(--mut)} .vfhide{display:none!important}
.vfilter .vfc{font-size:11px;font-weight:600;margin-left:6px;opacity:.8} .vfilter [data-vf=acc] .vfc{color:var(--accd);opacity:1}
.vfilter [data-vf=acc][aria-pressed="true"] .vfc{color:#fff}
:root{--accd:#b3561a} @media (prefers-color-scheme:dark){:root:not([data-theme="light"]){--accd:#e0823f}}
:root[data-theme="dark"]{--accd:#e0823f}
"""

FILTER_JS = r"""(function(){var bar=document.getElementById("vfilter");if(!bar)return;
var panel=document.getElementById("panel-validation")||document;var K="echoes.dashboard.vfilter.v1."+(bar.getAttribute("data-design")||"");
var btns=[].slice.call(bar.querySelectorAll("[data-vf]")),out=bar.querySelector(".vfn");
function hit(el,m){return m=="all"||(m=="wait"&&el.getAttribute("data-vf-wait")=="1")||(m=="red"&&el.getAttribute("data-vf-red")=="1")||(m=="acc"&&el.getAttribute("data-vf-acc")=="1");}
var cards=[].slice.call(panel.querySelectorAll("[data-vf-wait]"));btns.forEach(function(b){var c=document.createElement("span");
c.className="vfc";c.textContent=cards.filter(function(el){return hit(el,b.getAttribute("data-vf"));}).length;b.appendChild(c);});
function apply(mode){var n=0;[].slice.call(panel.querySelectorAll("[data-vf-wait]")).forEach(function(el){
var show=hit(el,mode);el.classList.toggle("vfhide",!show);if(show)n++;});
btns.forEach(function(b){b.setAttribute("aria-pressed",b.getAttribute("data-vf")==mode?"true":"false");});
if(out)out.textContent=n+" shown";}
var mode=bar.getAttribute("data-default")||"all";try{var s=window.localStorage.getItem(K);if(s=="wait"||s=="red"||s=="acc"||s=="all")mode=s;}catch(e){}
btns.forEach(function(b){b.addEventListener("click",function(){var m=b.getAttribute("data-vf");apply(m);
try{window.localStorage.setItem(K,m);}catch(e){}});});apply(mode);})();"""


def is_history(it):
    return (it.get('dashboard') or {}).get('section') == 'history'


def questions(items, manifest_items=(), waiting=None, formal=()):
    """Decisions only you can make (top of the "Your decisions & validation" tab,the product choices first
    (owner_questions.json + open product items of the change manifests); items whose dashboard.section is "history"
    sit in one collapsed block below, wording preserved. `waiting` (count still waiting on the owner) adds a badge."""
    items=list(items or [])+list(manifest_items or [])
    active=[it for it in items if not is_history(it)]
    hist=[it for it in items if is_history(it)]
    badge=' <span class="tb r" title="%d waiting on you">%d waiting</span>'%(waiting,waiting) if waiting else ''
    out=['<section id=decide class=dq><h2>Decisions only you can make%s</h2><p>Only the product choices that are yours to make. One question at a time: read the choices and their consequences here, type your reply under the card, then use <b>Copy all questions and my replies</b> at the top and paste it to the manager in chat. The engineering checks follow below.</p><p class=sub>Electrical engineering choices are made by the manager under your delegation and shown in the Validation cards and Revisions, not here.</p>'%badge]
    out.extend(_question_card(it, formal) for it in active)
    if not active:
        out.append('<p class=muted>No product choice is waiting.</p>')
    if hist:
        out.append('<details class=qhist><summary>Earlier questions, not product choices now (%d) · retained history</summary>%s</details>'%(len(hist),''.join(_question_card(it, formal) for it in hist)))
    out.append('<p class=sub>Only your own message is ever recorded as a decision. Viewing this page records no approval.</p></section>')
    return ''.join(out)


def routing(j):
    out=['<section class=arch id=pcb-routing><div class=eyebrow>From circuit to physical board</div><h2>PCB and Routing</h2><p>Each round should show what moved, why, what the checks found and what you can review next.</p>']
    if not j:
        out.append('<p>No current layout progress report. Add a dated entry when evidence exists.</p>')
    else:
        out.append('<div class=arch-callout><b>%s</b><p>%s</p></div><div class=route-steps>'%(E(j['headline']),E(j['detail'])))
        for n,st in enumerate(j['steps'],1):
            out.append('<article><span class=ds>%s</span><b>%02d · %s</b><p>%s</p></article>'%(E(st['status']),n,E(st['title']),E(st['detail'])))
        out.append('</div><p class=sub>Updated %s · progress notes, not gate results.</p>'%E(j['updated']))
    out.append('<h3>Review material and earlier attempts</h3><p class=sub>The dated images below retain their original findings. Earlier layouts do not implement the architecture being discussed now.</p></section>')
    return ''.join(out)


_REV_RX = re.compile(r'^(r\d+(?:\.\d+)+)\b')


def _intent_line(r):
    bits = ['%s intent record' % E(r['revision'])]
    if r.get('title'):
        bits.append(E(r['title']))
    oo = r.get('open_for_owner')
    bits.append('%d item%s open for you' % (oo, '' if oo == 1 else 's') if isinstance(oo, int) else 'no open_for_owner list')
    src = ', '.join('<code>%s</code>' % E(x) for x in r.get('sources') or [])
    return '<p class=rint>%s%s</p>%s' % (' · '.join(bits), (' · from ' + src) if src else '',
                                          '<p class=rint>%s</p>' % E(r['summary']) if r.get('summary') else '')


def revision_rows(j, derived=()):
    """One list, newest date first: the ledger entries of dashboard_revisions.json plus one row per circuit revision
    derived from 00_intent (circuit_spec_r*.md "Revision" headers + change_manifest_r*.json), so an intent change never
    goes missing. A ledger entry with a `revision` field or a title starting with that revision
    claims the derived row (shown inside it, not twice). Each ledger event is retained: several events may refer to
    the same checkpoint tag without describing the same change."""
    entries = [dict(e) for e in ((j or {}).get('entries') or []) if isinstance(e, dict)]
    by_rev = {r['revision']: r for r in derived or []}
    rows = []
    for e in entries:
        m = _REV_RX.match(str(e.get('title') or ''))
        rev = str(e.get('revision') or '') or (m.group(1) if m else '')
        if rev and rev in by_rev:
            e['intent'] = by_rev.pop(rev)
        rows.append(e)
    rest = [dict(r, derived=True, intent=r) for r in by_rev.values()]
    rest.sort(key=lambda r: tuple(int(x) for x in re.findall(r'\d+', r['revision'])), reverse=True)
    return sorted(rest + rows, key=lambda r: str(r.get('date') or ''), reverse=True)


def revisions(j, derived=()):
    out=['<section class=arch id=revision-ledger><h2>Revisions</h2><p>A running ledger of design changes, design-intent changes and recoverable checkpoints: the entries of <code>reports/dashboard_revisions.json</code> merged with one row per circuit revision read from <code>00_intent/circuit_spec_r*.md</code> and <code>00_intent/change_manifest_r*.json</code>, newest first.</p>']
    if j and isinstance(j.get('checkpoint'), dict):
        out.append('<div class=arch-callout><b>Preservation checkpoint: %s</b><p>%s</p></div>'%(E(j['checkpoint'].get('status','?')),E(j['checkpoint'].get('note',''))))
    elif not j:
        out.append('<p>No checkpoint ledger has been recorded for this design.</p>')
    rows = revision_rows(j, derived)
    if not rows:
        out.append('<p class=muted>No revision recorded yet.</p>')
    for e in rows:
        if e.get('derived'):
            r = e['intent']
            out.append('<div class=revrow id="rev-%s"><h3>%s · %s<span class="rk intent">design intent</span></h3>%s<p class=sub>Derived from 00_intent; not a ledger entry, no Git tag recorded.</p></div>' % (
                E(re.sub(r'[^A-Za-z0-9_-]', '_', r['revision'])), E(str(r.get('date') or 'date unknown')), E(r['revision']), _intent_line(r)))
            continue
        out.append('<div class=revrow><h3>%s · %s</h3><p>%s</p>%s<p class=sub>Git tag: %s · commit: %s</p></div>'%(E(str(e.get('date') or '?')),E(str(e.get('title') or '')),E(str(e.get('detail') or '')),_intent_line(e['intent']) if e.get('intent') else '',E(e.get('tag') or 'not created'),E(e.get('commit') or 'not recorded')))
    out.append('<p class=sub>A Git tag names one committed state. Uncommitted files are not preserved by a tag. Before a circuit redesign, record the actual commit and tag and verify the intended files are included. A later restore should preserve current work first; this dashboard does not execute Git commands.</p></section>')
    return ''.join(out)


def exports():
    return '<section class=arch id=manufacturing-handoff><h2>Final step · BOM and the fab handoff</h2><p>Confirm the final part list, availability, cost and assembly choices, then review the generated fabrication package.</p><p class=sub>Final handoff: Gerbers, drill files, assembly BOM, component positions and the checks tied to that exact revision. No package is certified or uploaded by this dashboard. Parts availability is researched throughout the design; final export and order review come last.</p></section>'

# ------------------------------------------------------------------ markdown (simple layout,
# The `markdown` package is not in the circuit venv, so this is the minimal renderer the simple layout needs:
# headings, paragraphs, bullet / numbered lists, pipe tables, blockquotes, fenced code, horizontal rules, and inline
# bold, italic, code and links. Every character of the source is HTML-escaped; only these constructs become tags.
MD_CSS = """
.md h2{font-size:22px;text-transform:none;letter-spacing:-.02em;color:var(--ink);margin:18px 0 8px}.md>h2:first-child{margin-top:0}
.md h3{font-size:17px;margin:18px 0 6px}.md h4,.md h5,.md h6{font-size:14.5px;margin:14px 0 4px}
.md ul,.md ol{padding-left:22px;margin:8px 0}.md li{margin:5px 0}.md hr{border:0;border-top:1px solid var(--line);margin:18px 0}
.md blockquote{margin:10px 0;padding:8px 14px;border-left:3px solid var(--acc);background:var(--acc2);border-radius:0 8px 8px 0}
.md pre{background:var(--bg);border:1px solid var(--line);border-radius:8px;padding:10px 12px;overflow-x:auto;font-size:12.5px}
.md code{font-family:"IBM Plex Mono",Consolas,monospace;font-size:.92em;overflow-wrap:anywhere}.md pre code{overflow-wrap:normal}
.md .scroll{margin:10px 0}.md table{min-width:520px}.md th{color:var(--ink);font-weight:600;background:var(--bg)}
.md td,.md th{vertical-align:top}
.stepstat{display:inline-block;font-weight:600;border:1px solid var(--line);border-radius:8px;padding:6px 12px;background:var(--bg)}
.prompt details>summary{cursor:pointer;font-weight:600}.copybar{display:flex;gap:10px;align-items:center;margin:10px 0}
.copybar button{font:inherit;font-size:13px;padding:6px 12px;border:1px solid var(--acc);border-radius:6px;background:var(--acc2);color:var(--ink);font-weight:600;cursor:pointer}
.copybar .cst{font-size:13px;color:var(--acc)}
.design-state dl{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,230px),1fr));gap:12px;margin:0}
.design-state dt{font-size:12px;color:var(--mut);font-weight:600}.design-state dd{margin:3px 0 0;font-weight:600}
.design-state p{margin:10px 0 0;font-size:13px}.concept-diagram,.step-asset{margin:0 0 20px}
.simple-image{display:block;width:100%;height:auto;border:1px solid var(--line);border-radius:8px;background:#fff}
.concept-diagram figcaption,.step-asset figcaption{font-size:13px;margin:8px 0;color:var(--mut)}
.step-assets{margin-top:24px;border-top:1px solid var(--line)}.step-asset figcaption p{margin:4px 0}
"""

# "Copy prompt": the clipboard API, else a select + execCommand on the hidden source textarea (all in try/catch)
COPY_JS = r"""(function(){[].forEach.call(document.querySelectorAll("[data-copy-src]"),function(b){
var st=b.parentElement.querySelector(".cst");function say(t){if(st)st.textContent=t;}
b.addEventListener("click",function(){var src=document.getElementById(b.getAttribute("data-copy-src"));if(!src)return;
var t=src.value;function old(){try{src.hidden=false;src.select();var ok=document.execCommand("copy");src.hidden=true;
say(ok?"Copied":"Copy failed: select the text by hand");}catch(e){src.hidden=true;say("Copy failed: select the text by hand");}}
try{if(navigator.clipboard&&navigator.clipboard.writeText){navigator.clipboard.writeText(t).then(function(){say("Copied");},old);}
else old();}catch(e){old();}});});})();"""

_MD_CODE = re.compile(r'(`+)(.+?)\1')
_MD_LINK = re.compile(r'\[([^\]]+)\]\(([^)\s]+)\)')
_MD_BOLD = re.compile(r'\*\*(.+?)\*\*|__(.+?)__')
_MD_ITAL = re.compile(r'(?<![\w*])\*(?!\s)([^*]+?)(?<!\s)\*(?![\w*])')
_MD_SEP = re.compile(r'^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$')
_MD_LI = re.compile(r'^(\s*)([-*+]|\d+[.)])\s+(.*)$')


def _md_href(u):
    """Link targets: web, mailto, in-page and relative paths only (never javascript: or data:)."""
    u = u.strip()
    if re.match(r'^[a-zA-Z][a-zA-Z0-9+.-]*:', u) and not re.match(r'^(https?|mailto):', u, re.I):
        return None
    return u


def _md_emph(t):
    t = _MD_BOLD.sub(lambda m: '<b>%s</b>' % (m.group(1) or m.group(2)), t)
    return _MD_ITAL.sub(lambda m: '<i>%s</i>' % m.group(1), t)


def _md_text(s):
    """Text outside code spans: escaped, then links, bold and italic."""
    parts, i = [], 0
    for m in _MD_LINK.finditer(s):
        parts.append(_md_emph(E(s[i:m.start()])))
        h, label = _md_href(m.group(2)), _md_emph(E(m.group(1)))
        parts.append('<a href="%s">%s</a>' % (E(h), label) if h is not None else label)
        i = m.end()
    parts.append(_md_emph(E(s[i:])))
    return ''.join(parts)


def md_inline(s):
    """One line of markdown text -> HTML: code spans first (their content stays literal), then the rest."""
    out, i = [], 0
    for m in _MD_CODE.finditer(s):
        out.append(_md_text(s[i:m.start()]))
        out.append('<code>%s</code>' % E(m.group(2).strip() or m.group(2)))
        i = m.end()
    out.append(_md_text(s[i:]))
    return ''.join(out)


def _md_cells(line):
    """A pipe-table row -> cell texts; a `|` inside a code span or escaped as `\\|` stays in its cell."""
    s = line.strip()
    if s.startswith('|'):
        s = s[1:]
    if s.endswith('|') and not s.endswith('\\|'):
        s = s[:-1]
    cells, cur, tick, k = [], [], False, 0
    while k < len(s):
        c = s[k]
        if c == '\\' and k + 1 < len(s) and s[k + 1] == '|':
            cur.append('|')
            k += 2
            continue
        if c == '`':
            tick = not tick
        if c == '|' and not tick:
            cells.append(''.join(cur).strip())
            cur = []
        else:
            cur.append(c)
        k += 1
    cells.append(''.join(cur).strip())
    return cells


def md_table(rows):
    """Pipe-table rows (header first) -> the page's table, wrapped in.scroll (long tables scroll sideways)."""
    head, body = rows[0], rows[1:]
    n = len(head)
    th = ''.join('<th>%s</th>' % md_inline(c) for c in head)
    tb = ''.join('<tr>%s</tr>' % ''.join('<td>%s</td>' % md_inline(c) for c in (r + [''] * n)[:max(n, len(r))])
                 for r in body)
    return '<div class=scroll><table><thead><tr>%s</tr></thead><tbody>%s</tbody></table></div>' % (th, tb)


def _join_soft(para):
    """Soft line breaks join into one line; a line ending in a backslash keeps a <br>."""
    res, cur = [], []
    for x in para:
        cur.append(x.rstrip('\\').strip())
        if x.endswith('\\'):
            res.append(' '.join(cur))
            cur = []
    if cur:
        res.append(' '.join(cur))
    return res


def _md_list(lines, i, out):
    """A (possibly nested) bullet or numbered list starting at lines[i]; returns the index after it."""
    m = _MD_LI.match(lines[i])
    base = len(m.group(1))
    tag = 'ol' if m.group(2)[0].isdigit() else 'ul'
    start = int(re.match(r'\d+', m.group(2)).group(0)) if tag == 'ol' else 1
    items = []
    while i < len(lines):
        ln = lines[i]
        m = _MD_LI.match(ln)
        if m and len(m.group(1)) == base:
            if ('ol' if m.group(2)[0].isdigit() else 'ul') != tag:
                break
            items.append([m.group(3).strip(), ''])
            i += 1
        elif m and len(m.group(1)) > base and items:
            sub = []
            i = _md_list(lines, i, sub)
            items[-1][1] += ''.join(sub)
        elif ln.strip() and items and (len(ln) - len(ln.lstrip())) > base:
            items[-1][0] += ' ' + ln.strip()                 # an indented continuation line of the item
            i += 1
        else:
            break
    out.append('<%s%s>%s</%s>' % (tag, (' start=%d' % start) if tag == 'ol' and start != 1 else '',
                                  ''.join('<li>%s%s</li>' % (md_inline(t), sub) for t, sub in items), tag))
    return i


def markdown_html(text):
    """Markdown source -> HTML fragment (see the note above MD_CSS). `#` becomes <h2> (the page owns <h1>)."""
    lines = (text or '').replace('\r\n', '\n').replace('\r', '\n').split('\n')
    out, para, i = [], [], 0

    def flush():
        if para:
            out.append('<p>%s</p>' % '<br>'.join(md_inline(x) for x in _join_soft(para)))
            para.clear()
    while i < len(lines):
        ln = lines[i]
        st = ln.strip()
        m = re.match(r'^(#{1,6})\s+(.*?)(\s+#+)?\s*$', st)
        if st.startswith(('```', '~~~')):
            flush()
            fence, code = st[:3], []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith(fence):
                code.append(lines[i])
                i += 1
            out.append('<pre><code>%s</code></pre>' % E('\n'.join(code)))
            i += 1
        elif not st:
            flush()
            i += 1
        elif m:
            flush()
            lvl = min(len(m.group(1)) + 1, 6)
            out.append('<h%d>%s</h%d>' % (lvl, md_inline(m.group(2)), lvl))
            i += 1
        elif re.match(r'^(-{3,}|\*{3,}|_{3,})$', st.replace(' ', '')) and not para:
            out.append('<hr>')
            i += 1
        elif '|' in st and i + 1 < len(lines) and '|' in lines[i + 1] and _MD_SEP.match(lines[i + 1]):
            flush()
            rows = [_md_cells(st)]
            i += 2
            while i < len(lines) and lines[i].strip() and '|' in lines[i]:
                rows.append(_md_cells(lines[i]))
                i += 1
            out.append(md_table(rows))
        elif st.startswith('>'):
            flush()
            q = []
            while i < len(lines) and lines[i].strip().startswith('>'):
                q.append(re.sub(r'^\s*>\s?', '', lines[i]))
                i += 1
            out.append('<blockquote>%s</blockquote>' % markdown_html('\n'.join(q)))
        elif _MD_LI.match(ln) and not (para and ln[:1].isspace()):
            flush()
            i = _md_list(lines, i, out)
        else:
            para.append(st)
            i += 1
    flush()
    return ''.join(out)
