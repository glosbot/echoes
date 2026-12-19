"""Parts, explained: the owner's plain-language layer on the Schematics tab.

Short descriptions in plain words, one per part.
Input: <Design>/reports/component_explanations.json (schema echoes.pcb.component_explanations/1), validated by
review_report.part_explanations. Reading a card is navigation only, never an acknowledgement or a decision.
"""
import html

E = html.escape

CSS = """
.pe{margin-top:28px;border-top:1px solid var(--line);padding-top:18px}.pe h3{font-size:20px;margin:0 0 6px}
.pe-primer{border:1px solid var(--line);border-radius:10px;padding:12px 14px;margin:12px 0;background:var(--card)}
.pe-primer summary{cursor:pointer;font-weight:600}.pe-primer h4{margin:16px 0 8px;font-size:15px}
.pe-kinds,.pe-patterns{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:10px}
.pe-kinds article,.pe-patterns article{border:1px solid var(--line);border-radius:8px;padding:10px 12px}
.pe-kinds b,.pe-patterns b{color:var(--acc)}.pe-kinds ul{margin:6px 0 0;padding-left:18px;font-size:13px}.pe-kinds li{margin:3px 0}
.pe-patterns p{font-size:13px;margin:6px 0}.pe-svg{display:block;width:100%;max-width:230px;height:auto;margin:6px 0}
.pe-svg path,.pe-svg rect,.pe-svg circle{fill:none;stroke:var(--ink);stroke-width:1.6}.pe-svg .pe-dot{fill:var(--ink)}
.pe-svg text{fill:var(--mut);font:11px system-ui,sans-serif;stroke:none}
.pe-tools{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin:12px 0}
.pe-tools input,.pe-tools select,.pe-tools button,.pe-actions button{font:inherit;font-size:14px;border:1px solid var(--line);
border-radius:8px;padding:8px 10px;background:var(--card);color:var(--ink);cursor:pointer}
.pe-tools input{flex:1 1 220px;min-width:0;cursor:text}.pe-tools select{flex:0 1 auto;max-width:100%}
.pe-beginner-toggle[aria-pressed=true]{background:var(--acc2)!important;border-color:var(--acc)!important;font-weight:600}
#pe-count{font-size:12px;color:var(--mut)}
.pe-layout{display:grid;grid-template-columns:minmax(220px,330px) minmax(0,1fr);gap:16px;align-items:start}
.pe-list{max-height:72vh;overflow:auto;border:1px solid var(--line);border-radius:10px;padding:4px 6px;background:var(--card)}
.pe-list h5{margin:10px 4px 4px;font-size:12px;letter-spacing:.06em;text-transform:uppercase;color:var(--acc)}
.pe-list ul{list-style:none;margin:0;padding:0}.pe-list button{display:block;width:100%;text-align:left;font:inherit;font-size:13px;
border:0;border-radius:6px;padding:7px 8px;background:none;color:var(--ink);cursor:pointer}
.pe-list button b{display:inline-block;min-width:44px}.pe-list button:hover{background:var(--acc2)}
.pe-list button[aria-pressed=true]{background:var(--acc2);box-shadow:inset 3px 0 0 var(--acc)}
.pe-list [hidden]{display:none}.pe-card[hidden]{display:none}
.pe-card{border:1px solid var(--line);border-radius:10px;padding:16px;background:var(--card);position:sticky;top:64px}
.pe-card h4{margin:0;font-size:18px}.pe-head{display:flex;gap:12px;align-items:flex-start}
.pe-ref{font-weight:700;color:var(--card);background:var(--acc);border-radius:6px;padding:3px 8px;white-space:nowrap}
.pe-kind{margin:4px 0 0;font-size:12px;color:var(--mut)}.pe-body dl{margin:12px 0 0}
.pe-body dt{font-size:12px;font-weight:600;color:var(--acc);margin-top:10px}.pe-body dd{margin:2px 0 0;font-size:15px;line-height:1.5}
.pe-body .pe-adv dd{font-size:13px;color:var(--mut)}.pe-actions{display:flex;flex-wrap:wrap;gap:8px;margin-top:14px}
.pe-hint{color:var(--mut)}.pe-errors{border-left:3px solid var(--bad);padding:8px 14px;background:var(--card)}
.pe-beginner .pe-adv{display:none}.vw-card .pe-body dd{font-size:13px}.pe-in-viewer{margin-top:12px;font-weight:600;color:var(--acc)}
@media(max-width:700px){.pe-layout{grid-template-columns:1fr}.pe-list{max-height:42vh}.pe-card{position:static;padding:12px}
.pe-body dd{font-size:16px}.pe-kinds,.pe-patterns{grid-template-columns:1fr}}
"""

JS = r"""(function(){var root=document.getElementById("parts-explained");if(!root)return;
var K="echoes.dashboard.pe.beginner.v1",q=root.querySelector("#pe-search"),g=root.querySelector("#pe-group"),
count=root.querySelector("#pe-count"),hint=root.querySelector("#pe-hint"),
items=Array.from(root.querySelectorAll("[data-pe-ref]")),cards={};
Array.from(root.querySelectorAll("article.pe-card")).forEach(function(c){cards[c.dataset.ref]=c;});
function beginner(on,save){document.body.classList.toggle("pe-beginner",on);
Array.from(document.querySelectorAll(".pe-beginner-toggle")).forEach(function(b){b.setAttribute("aria-pressed",on?"true":"false");});
if(save)try{localStorage.setItem(K,on?"1":"0");}catch(e){}}
function select(ref,scroll){var c=cards[ref];if(!c)return;Object.keys(cards).forEach(function(r){cards[r].hidden=r!==ref;});
if(hint)hint.hidden=true;items.forEach(function(b){var on=b.dataset.peRef===ref;b.setAttribute("aria-pressed",on?"true":"false");});
if(scroll&&window.matchMedia&&window.matchMedia("(max-width:700px)").matches)c.scrollIntoView({block:"start"});}
function filter(){if(!q||!g)return;var text=(q.value||"").trim().toLowerCase(),grp=g.value,shown=0;
items.forEach(function(b){var ok=(!grp||b.dataset.group===grp)&&(!text||b.dataset.search.indexOf(text)>=0);
b.parentNode.hidden=!ok;if(ok)shown++;});
Array.from(root.querySelectorAll(".pe-list section")).forEach(function(s){s.hidden=!s.querySelector("li:not([hidden])");});
count.textContent=shown+" of "+items.length+" parts";}
items.forEach(function(b){b.addEventListener("click",function(){select(b.dataset.peRef,true);});});
if(q)q.addEventListener("input",filter);if(g)g.addEventListener("change",filter);
document.addEventListener("click",function(e){var b=e.target&&e.target.closest&&e.target.closest(".pe-beginner-toggle");
if(b)beginner(!document.body.classList.contains("pe-beginner"),true);});
document.addEventListener("echoes:part",function(e){select(e.detail,false);});
var saved=null;try{saved=localStorage.getItem(K);}catch(e){}beginner(saved==="1",false);filter();})();"""

FIELDS = (("what_it_does", "What it does", False), ("why_it_is_here", "Why it is here", False),
          ("analogy", "Think of it like", False), ("value_meaning", "What the number means", True),
          ("connected_to", "Where it connects", False), ("can_it_be_removed", "Could we remove it?", False),
          ("evidence", "Where this comes from", True))
REQUIRED = ("group", "plain_name", "what_it_does", "why_it_is_here", "value_meaning", "connected_to",
            "can_it_be_removed", "evidence")

KINDS = (
    ("Resistor (R)", ("Limits how much electric current can flow, like a narrow section of pipe.",
                      "Value in ohms (Ω): k = thousand, M = million. A bigger number lets less current through.",
                      "Used to set a current, hold a wire at a known level, or scale a voltage down.",
                      "It has no direction and never switches; it simply always resists.",
                      "Most here are tiny 0402 parts (1.0 × 0.5 mm); '1%' is how accurate the value is.")),
    ("Capacitor (C)", ("Stores a small amount of electric charge, like a tiny rechargeable tank.",
                       "Value in farads: µF (millionths) are the 'big' ones, nF (billionths) small, pF tiny.",
                       "Mostly used here to steady power: it hands out charge the instant a chip needs it.",
                       "With a resistor it also makes a delay or filters out noise.",
                       "The voltage printed with it (for example 25V) is the most it may ever see.")),
    ("Inductor (L)", ("A small coil of wire that stores energy in a magnetic field for a moment.",
                      "Value in henries: µH (millionths). The amps figure is how much current it handles.",
                      "Power converters switch it on and off very fast to raise or lower a voltage.",
                      "It resists sudden changes in current, like a flywheel resists changes in speed.",
                      "This board has two: L1 for the 3.3 V supply and L2 for the LED supply.")),
    ("Diode (D)", ("Lets current flow one way only, like a one-way valve.",
                   "On this board D1 and D2 are protection chips that each contain several diodes.",
                   "They do nothing in normal use and wake up only when a static spark arrives.",
                   "Then they steer the spark to ground before it reaches a sensitive chip.",
                   "An LED is a diode that glows; the LEDs themselves are on the external strip.")),
    ("Transistor (Q)", ("An electrically controlled switch: a small voltage on its control pin (the gate) opens or closes a path.",
                        "All transistors here are small MOSFETs. AO3400A (N-type) turns on when its gate is high.",
                        "AO3401A (P-type) turns on when its gate is low compared with its supply side.",
                        "Used to switch a measurement on only when needed, to flip a signal, or to let a 3.3 V pin control another voltage.",
                        "They have no ohm value; the part number says which kind.")),
    ("Regulator and other chips (U)", ("A regulator turns a changing input voltage (the battery) into a steady output voltage.",
                                       "U5 makes 3.3 V for the ESP32; U6 makes about 5 V for the LEDs.",
                                       "Both switch a coil very fast (switching converters), so they waste little battery.",
                                       "A resistor pair next to each (a feedback divider) tells it which voltage to make.",
                                       "Other U parts are specialists: charger, current limiters, comparators, level buffers, sensors, the ESP32.")),
)

SVGS = {
    "pull": '<svg class=pe-svg viewBox="0 0 230 130" role=img aria-label="Pull-up: a resistor from 3.3 volts to the chip pin, '
            'and a button from the pin to ground"><text x=4 y=12>3.3 V</text><path d="M40 16V28"/>'
            '<rect x=34 y=28 width=12 height=30 /><text x=52 y=47>10 kΩ pull-up</text><path d="M40 58V76H110"/>'
            '<circle class=pe-dot cx=40 cy=76 r=2.5 /><text x=114 y=80>chip pin (reads HIGH)</text>'
            '<path d="M40 76V86M40 106V114M40 86L52 102"/><circle cx=40 cy=86 r=2 /><circle cx=40 cy=106 r=2 />'
            '<text x=58 y=100>button</text><path d="M28 114H52M32 119H48M37 124H43"/><text x=58 y=124>ground: pressed = LOW</text></svg>',
    "decouple": '<svg class=pe-svg viewBox="0 0 230 130" role=img aria-label="Decoupling: a small capacitor from the supply to ground '
                'right beside the chip power pin"><path d="M6 20H200"/><text x=6 y=12>3.3 V supply wire</text>'
                '<path d="M160 20V46"/><rect x=130 y=46 width=70 height=46 /><text x=150 y=73>chip</text>'
                '<path d="M110 20V52M98 52H122M98 60H122M110 60V96"/><circle class=pe-dot cx=110 cy=20 r=2.5 />'
                '<text x=6 y=62>100 nF, as close</text><text x=6 y=76>to the pin as possible</text>'
                '<path d="M98 96H122M102 101H118M107 106H113"/><text x=6 y=122>the chip drinks from it instantly</text></svg>',
    "divider": '<svg class=pe-svg viewBox="0 0 230 140" role=img aria-label="Voltage divider: two resistors in series; the middle '
               'point is a fixed fraction of the input"><text x=4 y=12>battery 4.2 V</text><path d="M40 16V24"/>'
               '<rect x=34 y=24 width=12 height=30 /><text x=52 y=43>100 kΩ (top)</text><path d="M40 54V80M40 70H110"/>'
               '<circle class=pe-dot cx=40 cy=70 r=2.5 /><text x=114 y=74>2.1 V to the ESP32</text>'
               '<rect x=34 y=80 width=12 height=30 /><text x=52 y=99>100 kΩ (bottom)</text>'
               '<path d="M40 110V118M28 118H52M32 123H48M37 128H43"/></svg>',
}

PATTERNS = (
    ("pull", "Pull-up and pull-down resistors",
     "A chip input left unconnected 'floats' and reads random highs and lows. A pull-up resistor gently ties it to the "
     "supply so it reads HIGH, until a button or chip pulls it to ground (LOW). A pull-down does the opposite. The "
     "resistor is large, so overriding it wastes very little current.",
     "Examples: R17 (BOOT), R76 (MODE), R20 (keeps the LED boost off)."),
    ("decouple", "Decoupling (bypass) capacitors",
     "Chips draw current in very fast gulps. A small capacitor placed right at a chip's power pin supplies each gulp "
     "instantly so the supply wire does not wobble. Often a small fast 100 nF sits next to a bigger 10–22 µF reservoir.",
     "Examples: C11 and C10 at the ESP32, C28 and C27 at the GNSS receiver."),
    ("divider", "Voltage dividers",
     "Two resistors in series between a voltage and ground. The middle point sits at a fixed fraction: "
     "Vout = Vin × bottom ÷ (top + bottom). This lets the ESP32 measure voltages higher than it can accept, and tells "
     "power converters which voltage to make.",
     "Examples: R28/R29 halve the battery voltage; R14/R15 set 3.3 V."),
)


def primer(kinds=None, examples=None):
    """The primer. `kinds` ([[title, [rows]]]) and `examples` ({pattern key: text}) come from the design's
    component_explanations.json (primer_kinds / primer_examples) so the examples name the current build's parts;
    without them the built-in r7-era text is used (r8.0)."""
    kinds = kinds or KINDS
    examples = examples or {}
    out = ['<details class=pe-primer id=pe-primer open><summary>Read this first · %s kinds of part and three patterns</summary>'
           % ("six" if len(kinds) == 6 else str(len(kinds))),
           '<p class=sub>Every card below uses these words. Five lines per kind; the three patterns repeat all over the board.</p>',
           '<div class=pe-kinds>']
    for title, rows in kinds:
        out.append('<article><b>%s</b><ul>%s</ul></article>' % (E(title), ''.join('<li>%s</li>' % E(r) for r in rows)))
    out.append('</div><h4>Three patterns you will see again and again</h4><div class=pe-patterns>')
    for key, title, text, example in PATTERNS:
        example = examples.get(key) or example
        out.append('<article data-pattern="%s"><b>%s</b>%s<p>%s</p><p class=sub>%s</p></article>' %
                   (key, E(title), SVGS[key], E(text), E(example)))
    out.append('</div><p class=sub>Test pads (TP), connectors (J), switches (SW) and the thermistor (RT, a '
               'temperature-dependent resistor) are explained on their own cards.</p></details>')
    return ''.join(out)


def card(item, sheet):
    rows = []
    for key, label, advanced in FIELDS:
        text = str(item.get(key) or "").strip()
        if text:
            rows.append('<div%s><dt>%s</dt><dd>%s</dd></div>' % (' class=pe-adv' if advanced else '', label, E(text)))
    ref = E(item["ref"])
    show = ('<button type=button data-sheet="%d" data-part="%s">Show on the drawing</button>' % (sheet, ref)
            if sheet is not None else '')
    return ('<article class=pe-card id="pe-%s" data-ref="%s" hidden><div class=pe-head><span class=pe-ref>%s</span><div>'
            '<h4>%s</h4><p class=pe-kind>%s · %s · %s</p></div></div><div class=pe-body><dl>%s</dl></div>'
            '<div class=pe-actions><button type=button class=pe-beginner-toggle aria-pressed=false '
            'title="Hide the number and source lines">Beginner view</button>%s</div></article>') % (
        ref, ref, ref, E(item["plain_name"]), E(item.get("kind") or "Part"), E(str(item.get("value") or "")),
        E(item["group"]), ''.join(rows), show)


def section(res, sheet_for_ref=None):
    """Primer, then one card per part of the current build; missing or stale explanations switch the cards off loudly."""
    sheet_for_ref = sheet_for_ref or {}
    out = ['<section id=parts-explained class=pe aria-labelledby=pe-title><div class=eyebrow>For non-engineers</div>'
           '<h3 id=pe-title>Parts, explained</h3><p class=sub>One part at a time, in everyday words. Search or pick a group, '
           'then a part. Tapping a part in the full-screen drawing opens the same explanation. Reading a card records '
           'no acknowledgement.</p>', primer((res or {}).get("primer_kinds"), (res or {}).get("primer_examples"))]
    if not res or not res.get("exists"):
        out.append('<p class=schematic-empty>No plain-language part explanations yet '
                   '(reports/component_explanations.json).</p></section>')
        return ''.join(out)
    if res.get("errors"):
        out.append('<div class=pe-errors role=alert><b>Parts, explained is switched off until these are fixed:</b><ul>%s'
                   '</ul></div></section>' % ''.join('<li>%s</li>' % E(x) for x in res["errors"]))
        return ''.join(out)
    for notice in res.get("notices") or []:
        out.append('<p class=sub>Written against an earlier copy of a source file; some wording may need refreshing: %s</p>'
                   % E(notice))
    entries = res["entries"]
    groups = [g for g in dict.fromkeys(list(res.get("groups") or []) + [e["group"] for e in entries])
              if any(e["group"] == g for e in entries)]
    out.append('<div class=pe-tools><input type=search id=pe-search placeholder="Search: R17, BOOT, battery, pull-up…" '
               'aria-label="Search parts"><select id=pe-group aria-label="Show one group"><option value="">All groups</option>'
               '%s</select><button type=button class=pe-beginner-toggle aria-pressed=false title="Hide the number and '
               'source lines">Beginner view</button><span id=pe-count aria-live=polite>%d parts</span></div>'
               '<div class=pe-layout><nav class=pe-list aria-label="Parts by group">' %
               (''.join('<option>%s</option>' % E(g) for g in groups), len(entries)))
    for g in groups:
        out.append('<section><h5>%s</h5><ul>' % E(g))
        for it in (e for e in entries if e["group"] == g):
            search = ' '.join(str(it.get(k) or '') for k in
                              ("ref", "plain_name", "kind", "value", "group", "what_it_does")).lower()
            out.append('<li><button type=button data-pe-ref="%s" data-group="%s" data-search="%s" aria-pressed=false>'
                       '<b>%s</b> %s</button></li>' % (E(it["ref"]), E(g), E(search), E(it["ref"]), E(it["plain_name"])))
        out.append('</ul></section>')
    out.append('</nav><div class=pe-cards><p class="pe-card pe-hint" id=pe-hint>Pick a part on the list (or tap one in the '
               'full-screen drawing) to read what it does, why it is here and whether it could go.</p>')
    out.extend(card(it, sheet_for_ref.get(it["ref"])) for it in entries)
    out.append('</div></div></section>')
    return ''.join(out)
