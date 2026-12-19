"""IceFinder_v0 - offline packing plan (PHASE 1, pure python, no Fusion).

plan(params=None, raise_on_fail=True) -> dict

IceFinder_v0 = the base parts with the SAME outside (shell OD 77, depth 23.10, locked optical front,
drawer system, LiPo pack, USB-C at 150 deg, power slide switch at 265.6 deg, MODE on the rim at 194.5
deg). The XIAO, its glue pad / walls and the wired MODE cradle are replaced by a custom two-sided
"D-board" in the +t half, screwed to three M2 heat-set-insert bosses on the Lid.  Design intent: ../intent.md.

This is a GEOMETRIC plan (2.5-D: XY polygons + Z ranges). It is not a Fusion BRep check and not a print
test.  Every number carries a tag: [GT] measured fact, [D] designed here, [BASE] inherited from base
(00_contract/base_reference.json), [SUP] supplier drawing, [EST] estimate.
"""
import copy
import json
import math
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
import icefinder_v0_geom as G  # noqa: E402

RUN_ID = "icefinder_v0_phase1_packing"
FAMILY_DIR = os.path.dirname(_HERE)
REF_PATH = os.path.join(FAMILY_DIR, "00_contract", "base_reference.json")
with open(REF_PATH, "r", encoding="utf-8") as _f:
    REF_RAW = json.load(_f)


def _v(group, key):
    return REF_RAW[group][key]["value"]


# ----------------------------------------------------------------------------------------------
# Reference numbers (base) - single source = 00_contract/base_reference.json
# ----------------------------------------------------------------------------------------------
R_OD = _v("shell", "r_outer")                       # 38.50 [BASE]
R_BORE = _v("shell", "r_bore")                      # 33.86 [BASE]
Z_LID_FACE = _v("z_stack", "z_lid_face")            # -4.10 [BASE]
Z_LID_REAR = _v("z_stack", "z_lid_rear")            # -5.70 [BASE]
Z_BOARD_TOP_DATUM = _v("z_stack", "z_board_top_datum")  # 3.93 [BASE/GT XIAO]
Z_BRIDGE_BED = _v("z_stack", "z_bridge_bed")        # 7.00 [BASE]
Z_PIN_TIPS = _v("z_stack", "z_seat_pin_tips")       # 6.50 [BASE]
Z_POCKET_TOP = _v("z_stack", "z_pocket_top")        # 6.10 [BASE]
Z_LOBE = _v("z_stack", "z_lobe_feet")               # 4.00 [BASE]
Z_RING_REAR = _v("z_stack", "z_sleeve_ring_rear")   # 8.05 [BASE]
Z_STRIP0 = _v("z_stack", "z_ring_strip")[0]         # 8.85 [BASE]
Z_DIFFUSER = _v("z_stack", "z_diffuser")[0]         # 11.15 [BASE]
LIP = _v("lid", "lip")
LID_BOSSES = _v("lid", "bosses_base")
LID_RIB = _v("lid", "rib")
TONGUE = _v("lid", "usb_tongue")
GUIDE = _v("latch", "shell_guide")
BOLT = _v("latch", "bolt_A")
LOBES = _v("sleeve", "lobes")
RING = _v("sleeve", "ring")
SOCKETS = _v("sleeve", "sockets")
PLATE = _v("bridge", "plate")
LEG4 = [tuple(p) for p in _v("bridge", "leg4")]
WIRE_ARM = [tuple(p) for p in _v("bridge", "wire_arm")]
ARMS = _v("bridge", "arms")
PINS = _v("bridge", "seat3_pins")
CAV = _v("drawer", "cavity")
DBODY = _v("drawer", "body")
FLANGE = _v("drawer", "flange")
TAILB = _v("drawer", "tail_block")
SPRING = _v("drawer", "spring")
HOOKS = {k[5:]: _v("drawer", k) for k in ("hook_T-", "hook_T+", "hook_X_f", "hook_M-", "hook_M+")}
PACK = _v("battery", "pack")
USB_OPEN = _v("usb", "opening")
USB_NOSE_R = _v("usb", "nose_R")
PSW = _v("power_switch", "base_part")
LID_SCREWS = _v("shell", "lid_screws")
BTN_BASE = _v("button_base_look", "look")

# ----------------------------------------------------------------------------------------------
# Parts data (supplier drawings / r8.1 footprints).  [SUP] = manufacturer drawing, [R81] = r8.1 board
# footprint courtyard (pcb_audit/fp_table.md), [EST] = estimate.
# ----------------------------------------------------------------------------------------------
PARTS = {
    # ESP32-S3 modules: Espressif datasheets via parts_r9_notes.md [SUP]
    "MINI-1": {"body": (15.4, 20.5, 2.4), "tol": 0.2, "ant_len": 5.05, "pad_field": 14.0, "epad": {"pitch": 1.7, "pad": 1.2},
               "perim_pad_depth": 0.8,
               "tag": "[SUP] ESP32-S3-MINI-1 20.5+-0.2 x 15.4+-0.2 x 2.4+-0.15, PCB antenna strip 5.05 at one short end, LGA 65 pads (pad field 14 x 14, 3x3 EPAD 1.2 @1.7)"},
    "MINI-1U": {"body": (15.4, 15.4, 2.4), "tol": 0.2, "ant_len": 0.0, "pad_field": 14.0, "epad": {"pitch": 1.7, "pad": 1.2},
                "perim_pad_depth": 0.8, "tag": "[SUP] 15.4 x 15.4 x 2.4, MHF III (not U.FL)"},
    "WROOM-1": {"body": (18.0, 25.5, 3.1), "tol": 0.2, "ant_len": 6.2, "tag": "[SUP] 18 x 25.5 x 3.1, PCB antenna"},
    "WROOM-1U": {"body": (18.0, 19.2, 3.2), "tol": 0.2, "ant_len": 0.0, "tag": "[SUP] 18 x 19.2 x 3.2, MHF I (U.FL)"},
    # USB-C: GCT USB4110-GF-A [SUP]: full-SMD shell, body front flush with the board edge, CH 1.68
    "J1": {"part": "GCT USB4110-GF-A", "w": 8.94, "l": 7.35, "h": 3.26, "ch": 1.68,
           "crt_w": 11.4, "crt_l": 8.6, "pegs_s": 2.89, "pegs_behind_edge": 6.28, "peg_hole_d": 0.65, "peg_len": 0.63,
           "tabs_behind_edge": [[1.85, 3.85], [5.78, 7.78]], "tab_size": [2.18, 2.0],
           "tag": "[SUP] parts_r9_notes.md s.2; courtyard 11.4 x 8.6 [EST]"},
    "J1_HRO": {"part": "HRO TYPE-C-31-M-12 (r8.1)", "w": 8.94, "l": 7.35, "h": 3.26,
               "legs_s": 4.32, "legs_behind_edge": [2.07, 6.31], "leg_pad": [1.0, 2.0], "pegs_s": 2.89, "pegs_behind_edge": 5.79,
               "tag": "[SUP] plated slots + bottom annulus (rear legs 5.5..7.2 behind the edge)"},
    "MAX-M10S": {"crt": (11.8, 10.6), "h": 2.5, "tag": "[R81] courtyard; 9.7 x 10.1 x 2.5 body"},
    "MIA-M10Q": {"body": (4.5, 4.5, 1.0), "crt": (5.5, 5.5), "h": 1.0, "tag": "[EST] u-blox M10 SiP; availability NOT checked"},
    "W3011": {"body": (3.2, 1.6, 1.1), "keepout": (4.0, 4.25),
              "tag": "[SUP] Pulse W3011 GNSS chip antenna, keep-out 4.00 x 4.25 at a long board edge"},
    "U.FL": {"crt": (4.3, 5.0), "h": 1.25, "tag": "[R81]"},
    "B3U-1000P": {"crt": (4.8, 3.3), "h": 1.6, "tag": "[R81]"},
    "SKHHL": {"l_tip": 8.35, "axis_h": 4.0, "front": 2.70, "rear": 4.0, "w_bracket": 7.5, "w_tol": 0.2, "w_housing": 6.2,
              "h_housing": 7.1, "h_tabs": 7.4, "pin_len": 3.5, "stem_d": 3.5, "stem_d_alps": 3.0, "travel": 0.25,
              "contact_pitch": 4.5, "leg_pitch": 7.0, "leg_back": 2.5, "hole_contact": 1.0, "hole_leg": 1.3,
              "pad_contact": 1.75, "pad_leg": 1.9,  # leg pad 2.1 -> 1.9 [D] (annular ring 0.30) for the 179 scallop
              "tag": "[SUP] default HCTL TC-6615-9.5-260G (black, d3.5 collar, 2.55 N, front ~2.7); "
                     "ALPS SKHHLSA010 (red, d3.0, front 2.55) has the same footprint and also fits"},
    "PICOBLADE_53261": {"body": (7.65, 5.2, 3.4), "crt": (8.4, 9.0), "h": 3.4,
                        "tag": "[SUP] Molex 53261-0271 header 7.65 x 5.2 x 3.4; courtyard incl. the mated 51021 plug 9.0 deep [EST]"},
    "PH_S2B": {"body": (7.9, 6.0, 5.5), "crt": (8.7, 11.0), "h": 5.5,
               "tag": "[SUP] JST S2B-PH-SM4-TB 7.9 x 6.0 (+2.6 tails) x 5.5; courtyard incl. the PHR-2 plug [EST]"},
    "M2_PAN": {"head_d": 4.0, "head_h": 1.6, "len": 4.0, "tag": "[SUP] ISO 7045 / DIN 7985 M2x4: dk max 4.0, k max 1.6"},
    "INSERT_M2x3": {"od": 3.6, "len": 3.0, "hole_d": 3.2, "hole_depth": 4.0, "boss_od_min": 5.8,
                    "tag": "[SUP] M2 x 3 standard-type heat-set insert"},
    "NFC_COIL": {"part": "Abracon ANFCA-2515-A02", "size": (25.0, 15.0, 0.22), "L_uH": 1.8, "C18_pF": 22,
                 "fallback": "Molex 146236-0151 15 x 15 x 0.27 (2.10 uH, C18 12 pF)", "tag": "[SUP] incl. 70 um ferrite"},
    "GNSS_FLEX": {"part": "Molex 206560-0100", "size": (40.4, 15.4, 0.1), "tag": "[SUP] flex, U.FL 100 mm cable"},
    "POWER_SWITCH": {"part": "SOFNG SS-12D00-G3", "body": (8.8, 3.9, 3.5), "handle": 3.0,
                     "tag": "[SUP] the base off-board part in its Lid cradle ([GT] 8.5 x 4.0 x 7.4 incl. legs)"},
}

# Small-part courtyards from the r8.1 board (pcb_audit/fp_table.md), [R81].  (w, h, height)
SMALL_PARTS = {
    "U2 TP4056 ESOP-8": (7.39, 5.39, 1.55), "U3 AP2112K": (4.10, 3.39, 1.55), "U9 USBLC6": (4.09, 3.38, 1.55),
    "Q1 AO3401A": (3.84, 3.39, 1.20), "Q2 AO3401A": (3.84, 3.39, 1.20), "Q3 2N7002": (3.85, 3.39, 1.20),
    "Q4 2N7002": (3.84, 3.39, 1.20), "U5 LSM6DSV16X": (3.49, 2.99, 0.78),
    "U8 NT3H2111": (2.38, 2.38, 0.50),
    "C4 0805": (3.39, 1.95, 1.25), "C5 0805": (3.39, 1.95, 1.25), "C7 0805": (3.39, 1.95, 1.25),
    "C2 0603": (2.95, 1.45, 0.80),
}
for _i in range(13):
    SMALL_PARTS["C0402_%02d" % (_i + 1)] = (1.82, 0.90, 0.50)
for _i in range(20):
    SMALL_PARTS["R0402_%02d" % (_i + 1)] = (1.85, 0.94, 0.35)
for _i in range(8):
    SMALL_PARTS["TP%d probe pad d1.0" % (_i + 1)] = (2.0, 2.0, 0.0)

# ----------------------------------------------------------------------------------------------
# Default parameters [D]
# ----------------------------------------------------------------------------------------------
DEFAULTS = {
    # board
    "board_t": 1.6,                 # [D] board stack standard 4-layer kept (the SKHHL wants a 1.6 board)
    "board_top_z": Z_BOARD_TOP_DATUM,  # [BASE] 3.93 = XIAO/USB-C datum -> Z option (i)
    "edge_clear": 0.30,             # [D] board edge to plastic
    "crt_edge_clear": 0.05,         # [D] courtyard to board edge (pads >= 0.30: courtyards carry >= 0.25 margin)
    "chord_t": CAV["t"][1] + 0.30,  # 11.06 [D] drawer cavity edge + 0.30
    "usb_flat_r": USB_NOSE_R,       # 33.13 [D] GCT body front flush with the board edge at the base nose R 33.13
    "usb_flat_s": TONGUE["upper_s"] + 0.30,    # 4.95 [D]
    "tongue_upper_r_in": USB_NOSE_R + 0.30,    # 33.43 [D] Lid tongue upper block trimmed from R 32.71 (GCT front is flush)
    "scallop_r": LID_BOSSES["d"] / 2 + 0.30,   # 3.55 [D] stadium around the base Lid boss + lobe at 109 / 179
    "lobe212_r": LOBES["r"] + 0.30,            # 2.60 [D]
    "cut_clear": 0.30,              # [D] board to hook columns
    # controller
    "controller": "MINI-1",         # [D] ESP32-S3-MINI-1-N8 baseline (only pose: bottom, radial at 150, antenna at the chord)
    "controller_center_dt": (0.0, None),  # d, t (t None -> body flush to the chord line t 11.06)
    "ant_notch_margin": 0.5,        # [EST] board cut-out margin beside the 5.05 antenna strip
    "ant_notch_margin_pad_side": 0.25,  # [D] notch edge 0.25 past the strip toward the pads (pad field starts 0.725 past it)
    "ant_cu_keepout": 2.0,          # [EST] extra all-layer copper keep-out around the notch
    "usb": "GCT",                   # [D] GCT USB4110-GF-A required; "HRO" = r8.1 part (fails: plated legs under the module)
    # MODE switch (SKHHL, bottom side, 194.5 deg)
    "mode_deg": BTN_BASE["angle_deg"],  # 194.5 [BASE, placement kept]
    "mode_contact_R": 32.65,        # [D] contact-pin row radius -> tip R 41.00
    "mode_boss_face_R": 39.50,      # [D] boss on the rim, h 1.00 over the OD
    "mode_boss_w": 7.0,             # [D]
    "mode_tab_s": 3.45,             # [D] board tab half-width at the contacts
    "mode_tab_R": 34.00,            # [D] board tab outer radius (inside the shell pocket)
    "mode_holddown_gap": 0.05,      # [D] Lid recess floor to the bracket-tab tops
    "mode_backstop_gap": 0.05,      # [D] backstop rib to the housing rear
    "pin_trim": 1.0,                # [D] THT pins trimmed to <= 1.0 above the board top
    # mounting (B2 on the MODE spine, B1 beside the module near the USB, B3 at the mouth-side chord)
    "bosses_dt": None,              # None -> SUPPORT_DEFAULT_DT
    "boss_od": 5.8,                 # [SUP] insert min boss
    "head_keepout_d": 5.0,          # [D] the design intent
    "npth_d": 2.2,                  # [D] the design intent
    # NFC
    "nfc_option": "B",              # [D] ANFCA-2515 under the pack (option A: no 25 x 15 pose on the +t Lid face, see study)
    # battery connector
    "batt_conn": "PICOBLADE_53261",  # [D] PH does not fit (study); + 2 fallback solder pads
    # wires
    "channel_d": (-24.80, -21.65),  # [D] wire deck over hook columns T- / T+ (lobe 212 >= 0.3 / board >= 0.3)
}


def _P(params):
    p = copy.deepcopy(DEFAULTS)
    if params:
        for k, v in params.items():
            if k not in p:
                raise KeyError("unknown IceFinder_v0 param %r" % k)
            p[k] = v
    return p


# ----------------------------------------------------------------------------------------------
# Board outline (explicit boundary walk, CCW)
# ----------------------------------------------------------------------------------------------
def _rim_pts(a0, a1, R, step=1.0):
    """CCW rim arc in xy from angle a0 to a1 (deg, a1 > a0)."""
    return G.arc_pts(0, 0, R, a0, a1, step)


def _ang_s(deg, s, R):
    """Angle on a circle of radius R where the lateral offset from the ray deg equals s."""
    return deg + math.degrees(math.asin(s / R))


def board_outline(p):
    R = R_BORE - p["edge_clear"]                     # 33.56
    tc = p["chord_t"]
    cc = p["cut_clear"]
    xf, mp, tp = HOOKS["X_f"], HOOKS["M+"], HOOKS["T+"]
    xf_d0, xf_d1, xf_t = xf["d"][0] - cc, xf["d"][1] + cc, xf["t"][1] + cc       # 9.95, 14.55, 15.66
    mp_d0, mp_t = mp["d"][0] - cc, mp["t"][1] + cc                               # 21.35, 15.66
    tp_d1, tp_t = tp["d"][1] + cc, tp["t"][1] + cc                               # -21.35, 14.16
    feats = {}
    pts = []

    # --- antenna notch (open to the chord) for a PCB-antenna module on the 150-deg radial pose
    notch = None
    ctrl = PARTS[p["controller"]]
    if ctrl["ant_len"] > 0:
        w = ctrl["body"][0]
        dc = p["controller_center_dt"][0]
        m = p["ant_notch_margin"]
        notch = (dc - w / 2 - m, dc + w / 2 + m, tc, tc + ctrl["ant_len"] + p["ant_notch_margin_pad_side"])  # d0, d1, t0, t1
        feats["antenna_notch_dt"] = G.rnd(list(notch))

    # 1. chord from the T+ cut to the notch / X_f cut  (walking +d along t = tc)
    pts.append(G.dt2xy(tp_d1, tc))
    if notch:
        nd0, nd1, _, nt1 = notch
        pts += [G.dt2xy(nd0, tc), G.dt2xy(nd0, nt1)]
        if nd1 >= xf_d0 - 2.0:
            # merge with the X_f cut (the sliver between them is < 2 mm)
            pts += [G.dt2xy(nd1, nt1), G.dt2xy(nd1, xf_t) if nd1 < xf_d1 else G.dt2xy(nd1, nt1)]
            pts += [G.dt2xy(xf_d1, xf_t), G.dt2xy(xf_d1, tc)]
            feats["xf_merged_with_notch"] = True
        else:
            pts += [G.dt2xy(nd1, nt1), G.dt2xy(nd1, tc), G.dt2xy(xf_d0, tc), G.dt2xy(xf_d0, xf_t),
                    G.dt2xy(xf_d1, xf_t), G.dt2xy(xf_d1, tc)]
    else:
        pts += [G.dt2xy(xf_d0, tc), G.dt2xy(xf_d0, xf_t), G.dt2xy(xf_d1, xf_t), G.dt2xy(xf_d1, tc)]
    # 2. chord to the M+ cut, up to t = mp_t, out to the rim
    pts += [G.dt2xy(mp_d0, tc), G.dt2xy(mp_d0, mp_t)]
    phi0 = math.degrees(math.asin(mp_t / R))         # angle in the drawer frame
    a_start = 60.0 + phi0                            # ~87.8 deg
    # 3. rim to the 109 scallop
    sc_r = p["scallop_r"]

    def scallop(deg, a_from):
        """Stadium cut: circle r at R 30.95 + radial strip |s| <= r out to the rim (covers boss + lobe + web)."""
        c = G.pol(LID_BOSSES["R"], deg)
        a_in, a_out = _ang_s(deg, -sc_r, R), _ang_s(deg, sc_r, R)
        seg = _rim_pts(a_from, a_in, R)
        q_in = G.rs2xy(deg, LID_BOSSES["R"], -sc_r)
        q_out = G.rs2xy(deg, LID_BOSSES["R"], sc_r)
        b0 = math.degrees(math.atan2(q_in[1] - c[1], q_in[0] - c[0]))
        b1 = math.degrees(math.atan2(q_out[1] - c[1], q_out[0] - c[0]))
        while b1 > b0:  # clockwise around the scallop centre = around its inner side (concave)
            b1 -= 360.0
        arc = G.arc_pts(c[0], c[1], sc_r, b0, b1, 2.0)
        return seg + arc, a_out

    seg, a_cur = scallop(LID_BOSSES["deg"][1], a_start)   # 109
    pts += seg
    feats["scallop_109"] = {"center": G.rnd(G.pol(LID_BOSSES["R"], 109)), "r": sc_r}
    # 4. rim to the USB flat
    fs, fr = p["usb_flat_s"], p["usb_flat_r"]
    a_u0 = _ang_s(150.0, -fs, R)
    a_u1 = _ang_s(150.0, fs, R)
    pts += _rim_pts(a_cur, a_u0, R)[1:]
    pts += [G.rs2xy(150.0, fr, -fs), G.rs2xy(150.0, fr, fs)]
    feats["usb_flat"] = {"r": fr, "s_half": fs}
    # 5. rim to the 179 scallop
    seg, a_cur = scallop(LID_BOSSES["deg"][2], a_u1)
    pts += seg
    feats["scallop_179"] = {"center": G.rnd(G.pol(LID_BOSSES["R"], 179)), "r": sc_r}
    # 6. rim to the MODE tab
    md, ts, tR = p["mode_deg"], p["mode_tab_s"], p["mode_tab_R"]
    a_m0 = _ang_s(md, -ts, R)
    a_m1 = _ang_s(md, ts, R)
    pts += _rim_pts(a_cur, a_m0, R)[1:]
    pts += [G.rs2xy(md, tR, -ts), G.rs2xy(md, tR, ts)]
    feats["mode_tab"] = {"deg": md, "R_out": tR, "s_half": ts}
    # 7. rim to the 212 lobe stadium, around the lobe, along t = tp_t to the T+ cut corner
    lr = p["lobe212_r"]
    a_l0 = _ang_s(212.0, -lr, R)
    pts += _rim_pts(a_m1, a_l0, R)[1:]
    Lc = G.pol(LOBES["R"], 212.0)
    Ld, Lt = G.xy2dt(*Lc)
    pts.append(G.rs2xy(212.0, LOBES["R"], -lr))
    xs = G.circle_line_t(Ld, Lt, lr, tp_t)
    d_hit = max(xs)
    q_hit = G.dt2xy(d_hit, tp_t)
    q0 = G.rs2xy(212.0, LOBES["R"], -lr)
    b0 = math.degrees(math.atan2(q0[1] - Lc[1], q0[0] - Lc[0]))
    b1 = math.degrees(math.atan2(q_hit[1] - Lc[1], q_hit[0] - Lc[0]))
    while b1 > b0:
        b1 -= 360.0
    pts += G.arc_pts(Lc[0], Lc[1], lr, b0, b1, 4.0)[1:]
    pts.append(G.dt2xy(tp_d1, tp_t))
    feats["lobe212_cut"] = {"center": G.rnd(Lc), "r": lr}
    feats["cuts_dt"] = {"X_f": [xf_d0, xf_d1, xf_t], "M+": [mp_d0, mp_t], "T+": [tp_d1, tp_t]}
    # de-duplicate consecutive points
    clean = []
    for q in pts:
        if not clean or math.hypot(q[0] - clean[-1][0], q[1] - clean[-1][1]) > 1e-6:
            clean.append(q)
    if math.hypot(clean[0][0] - clean[-1][0], clean[0][1] - clean[-1][1]) < 1e-6:
        clean.pop()
    if G.area(clean) < 0:
        clean.reverse()
    return clean, feats


# ----------------------------------------------------------------------------------------------
# Z planes of the board
# ----------------------------------------------------------------------------------------------
def zplanes(p):
    zt = p["board_top_z"]
    zb = zt - p["board_t"]
    return {"top": zt, "bottom": zb}


# ----------------------------------------------------------------------------------------------
# Obstacles (base geometry that stays + IceFinder Lid/shell additions).  3-D = XY polygon + Z range.
# kind: plastic | metal | reserved (moving-part volume) | part (off-board part) | locked (frozen part)
# ----------------------------------------------------------------------------------------------
def _ob(name, poly, z0, z1, kind, group, note=""):
    return {"name": name, "poly": poly, "z": [z0, z1], "kind": kind, "group": group, "note": note}


def base_obstacles(p):
    obs = []
    zf = Z_LID_FACE
    # Lid features that stay
    obs.append(_ob("Lid rib (bolt guide)", G.annular_sector(LID_RIB["R"][0], LID_RIB["R"][1], *LID_RIB["deg"]),
                   LID_RIB["z"][0], LID_RIB["z"][1], "plastic", "lid"))
    for deg in LID_BOSSES["deg"]:
        obs.append(_ob("Lid boss base %d" % deg, G.circle(*G.pol(LID_BOSSES["R"], deg), LID_BOSSES["d"] / 2, 36),
                       LID_BOSSES["z"][0], LID_BOSSES["z"][1], "plastic", "lid", "carries the sleeve lobe"))
    tg = TONGUE
    obs.append(_ob("USB tongue wing", G.rs_box(150.0, tg["r_in"], R_OD, -tg["wing_s"], tg["wing_s"]), zf, tg["wing_z_top"], "plastic", "lid"))
    obs.append(_ob("USB tongue upper / plug stop (trimmed)", G.rs_box(150.0, p["tongue_upper_r_in"], tg["upper_r_out"], -tg["upper_s"], tg["upper_s"]), zf, tg["upper_z_top"], "plastic", "lid"))
    # latch in the bore
    obs.append(_ob("shell bolt guide (in bore)", G.annular_sector(GUIDE["R"][0], R_BORE, *GUIDE["deg"]), GUIDE["z"][0], GUIDE["z"][1], "plastic", "shell"))
    # drawer system
    obs.append(_ob("drawer band (Lid pocket cavity, reserved)", G.dt_box(CAV["d"][0], 33.0, CAV["t"][0], CAV["t"][1]), CAV["z"][0], CAV["z"][1], "reserved", "drawer"))
    obs.append(_ob("Lid tail block", G.dt_box(TAILB["d"][0], TAILB["d"][1], TAILB["t"][0], TAILB["t"][1]), zf, TAILB["z_top"], "plastic", "drawer"))
    for k, h in HOOKS.items():
        obs.append(_ob("hook column %s" % k, G.dt_box(h["d"][0], h["d"][1], h["t"][0], h["t"][1]), zf, h["z_top"], "plastic", "drawer"))
    sp = SPRING
    obs.append(_ob("drawer spring (steel)", G.dt_box(sp["d"][0], sp["d"][1], sp["t"] - sp["od"] / 2, sp["t"] + sp["od"] / 2),
                   sp["z"] - sp["od"] / 2, sp["z"] + sp["od"] / 2, "metal", "drawer"))
    # pack
    pk = PACK
    obs.append(_ob("LiPo pack 41.5x24.8x10.1", G.rect(pk["center"][0], pk["center"][1], pk["size"][0], pk["size"][1], pk["rot_deg"]),
                   pk["z"][0], pk["z"][1], "metal", "pack", "[GT] size; pouch = metal for RF/compass"))
    # power switch 265.6 (+ cradle) - off-board, wired
    a = PSW["angle_deg"]
    b, lg, cr = PSW["body"], PSW["legs"], PSW["cradle"]
    obs.append(_ob("power slide switch 265.6 (base part)", G.rs_box(a, b["d"][0], b["d"][1], -b["t_half"], b["t_half"]), b["z"][0], b["z"][1], "part", "switch"))
    obs.append(_ob("power switch legs", G.rs_box(a, lg["d"][0], lg["d"][1], -lg["t_half"], lg["t_half"]), lg["z"][0], lg["z"][1], "part", "switch"))
    obs.append(_ob("power switch Lid cradle", G.rs_box(a, cr["d"][0], cr["d"][1], -cr["t_half"], cr["t_half"]), cr["z"][0], cr["z"][1], "plastic", "switch"))
    # sleeve (locked): lobes, sockets
    for deg in LOBES["deg"]:
        c = G.pol(LOBES["R"], deg)
        obs.append(_ob("sleeve lobe %d" % deg, G.circle(c[0], c[1], LOBES["r"], 32), LOBES["z"][0], LOBES["z"][1], "locked", "sleeve"))
        obs.append(_ob("sleeve lobe web %d" % deg, G.rs_box(deg, LOBES["R"], LOBES["R_max"], -LOBES["r"], LOBES["r"]), LOBES["z"][0], LOBES["z"][1], "locked", "sleeve"))
    for deg in SOCKETS["deg"]:
        w = SOCKETS["w_EST"] / 2
        obs.append(_ob("sleeve socket %.1f" % deg, G.rs_box(deg, SOCKETS["R"][0], SOCKETS["R"][1], -w, w), SOCKETS["z"][0], 8.8, "locked", "sleeve"))
    # bridge (locked)
    obs.append(_ob("bridge plate (+ wire envelope)", [(PLATE["x"][0], PLATE["y"][0]), (PLATE["x"][1], PLATE["y"][0]),
                                                     (PLATE["x"][1], PLATE["y"][1]), (PLATE["x"][0], PLATE["y"][1])],
                   PLATE["z"][0], PLATE["z"][1], "locked", "bridge"))
    obs.append(_ob("bridge leg 4", LEG4, Z_BRIDGE_BED, 9.0, "locked", "bridge"))
    obs.append(_ob("bridge wire arm (to 315 seam)", WIRE_ARM, Z_BRIDGE_BED, 9.6, "locked", "bridge"))
    for deg in ARMS["deg"]:
        obs.append(_ob("bridge arm %d" % deg, G.rs_box(deg, 17.0, ARMS["R_end"], -ARMS["w"] / 2, ARMS["w"] / 2), Z_BRIDGE_BED, 9.0, "locked", "bridge"))
    for i, xy in enumerate(PINS["xy"]):
        obs.append(_ob("SEAT_3 pin %d" % i, G.circle(xy[0], xy[1], PINS["pad_d"] / 2, 32), PINS["z_tip"], 13.35, "locked", "seat"))
    # metal in the wall
    for deg in LID_SCREWS["angles_deg"]:
        obs.append(_ob("Lid screw M2x10 %.1f (steel)" % deg, G.circle(*G.pol(LID_SCREWS["R"], deg), 1.0, 16),
                       LID_SCREWS["z"][0], LID_SCREWS["z"][1], "metal", "screws"))
    return obs


def radial_limits(p):
    """Axisymmetric limits that are not polygons (checked by radius)."""
    return {
        "bore": {"R": R_BORE, "z": [Z_LID_FACE, 10.45], "note": "shell flange bore"},
        "lid_lip": {"R": [LIP["R"][0], LIP["R"][1]], "z": [Z_LID_FACE, LIP["z_top"]], "cut": {"deg": p["mode_deg"], "s_half": 4.15}},
        "sleeve_ring": {"R": [RING["R"][0], RING["R"][1]], "z": RING["z"]},
        "ring_strip": {"R": [28.91, 30.11], "z": [Z_STRIP0, 13.15]},
        "diffuser": {"z": Z_DIFFUSER},
        "lid_face": {"z": Z_LID_FACE},
    }


# ----------------------------------------------------------------------------------------------
# MODE switch (PCB-mounted right-angle tact SKHHL type, bottom side, radial press at 194.5 deg)
# ----------------------------------------------------------------------------------------------
def mode_switch(p):
    sk = PARTS["SKHHL"]
    deg = p["mode_deg"]
    Rc = p["mode_contact_R"]
    zp = zplanes(p)
    zt, zb = zp["top"], zp["bottom"]
    axis_z = zb - sk["axis_h"]                       # bottom-mounted: plunger axis 4.0 below the board
    tip_R = Rc + sk["l_tip"]
    R_rear, R_front = Rc - sk["rear"], Rc + sk["front"]
    s_env = sk["w_bracket"] / 2 + sk["w_tol"]        # 3.85
    z_housing = zb - sk["h_housing"]
    z_tabs = zb - sk["h_tabs"]
    stem_r = sk["stem_d"] / 2
    slot_w = sk["stem_d"] + 2 * 0.30                 # 4.10: HCTL stem d 3.5 (ALPS 3.0) + 0.30 per side
    pocket_R = R_front + 0.30
    pocket_s = s_env + 0.30
    pocket_ztop = zt + 0.30
    floor_z = z_tabs - p["mode_holddown_gap"]
    bs_face = R_rear - p["mode_backstop_gap"]
    bs = {"R": [bs_face - 3.0, bs_face], "s_half": 3.0, "z": [Z_LID_FACE, zb - 0.30]}
    bs_c = (max(Z_LID_FACE, z_housing) + min(bs["z"][1], zb)) / 2.0
    pins = []
    for s in (-sk["contact_pitch"] / 2, sk["contact_pitch"] / 2):
        pins.append({"kind": "contact", "R": Rc, "s": s, "hole": sk["hole_contact"], "pad": sk["pad_contact"]})
    for s in (-sk["leg_pitch"] / 2, sk["leg_pitch"] / 2):
        pins.append({"kind": "bracket", "R": Rc - sk["leg_back"], "s": s, "hole": sk["hole_leg"], "pad": sk["pad_leg"]})
    for q in pins:
        q["xy"] = G.rs2xy(deg, q["R"], q["s"])
    protr = sk["pin_len"] - p["board_t"]
    contact_h = min(bs["z"][1], zb) - max(Z_LID_FACE, z_housing)
    out = {
        "part": "ALPS SKHHLSA010 primary / HCTL TC-6615-9.5-260G second source [SUP]",
        "side": "bottom", "deg": deg, "contact_row_R": Rc, "tip_R": tip_R, "axis_z": axis_z,
        "housing": {"R": [R_rear, R_front], "s_half": s_env, "z": [z_tabs, zb], "z_housing_top": z_housing},
        "stem": {"R": [R_front, tip_R], "d": sk["stem_d"], "d_alps": sk["stem_d_alps"], "z": [axis_z - stem_r, axis_z + stem_r]},
        "travel": sk["travel"],
        "boss": {"R": [R_OD, p["mode_boss_face_R"]], "h": p["mode_boss_face_R"] - R_OD, "w": p["mode_boss_w"],
                 "z": [Z_LID_FACE, axis_z + 3.5], "chamfer": "45 deg x 0.4 on the face edge [D]"},
        "proud": tip_R - p["mode_boss_face_R"],
        "proud_of_od": tip_R - R_OD,
        "proud_pressed": tip_R - sk["travel"] - p["mode_boss_face_R"],
        "u_slot": {"w": slot_w, "R": [pocket_R, p["mode_boss_face_R"]], "z": [_v("shell", "z_cut_bottom"), axis_z + slot_w / 2],
                   "crown_z": axis_z + slot_w / 2, "rear_open": True, "stem_crown_gap": slot_w / 2 - stem_r},
        "shell_pocket": {"R": [R_BORE, pocket_R], "s_half": pocket_s, "z": [_v("shell", "z_cut_bottom"), pocket_ztop],
                         "wall_left": R_OD - pocket_R, "rear_open": True},
        "lid_recess": {"R": [R_rear - 0.30, pocket_R], "s_half": pocket_s, "floor_z": floor_z,
                       "depth": Z_LID_FACE - floor_z, "skin": floor_z - Z_LID_REAR,
                       "holddown_gap_tabs": p["mode_holddown_gap"], "gap_housing_top": z_housing - floor_z},
        "lid_lip_cut": {"s_half": pocket_s, "R": [LIP["R"][0] - 0.3, LIP["R"][1] + 0.05]},
        "backstop": bs,
        "backstop_centroid_z": bs_c,
        "press_offset_z": axis_z - bs_c,
        "pins": pins,
        "pin_protrusion_top": protr,
        "pin_trim_top": p["pin_trim"],
        "board_tab": {"R_out": p["mode_tab_R"], "s_half": p["mode_tab_s"],
                      "copper_to_edge_radial": p["mode_tab_R"] - (Rc + sk["pad_contact"] / 2),
                      "copper_to_edge_side": p["mode_tab_s"] - (sk["contact_pitch"] / 2 + sk["pad_contact"] / 2)},
        "load": {
            "op_force": "2.55 N (ALPS SKHHLSA010) / 2.55 +- 0.49 N (HCTL 260 gf) [SUP]",
            "press_N": [3.0, 10.0],
            "path": "finger -> stem tip (R %.2f) -> switch internal end stop after %.2f travel -> housing rear face (R %.2f) -> "
                    "printed backstop rib on the Lid (gap %.2f) -> Lid disc -> chassis; the solder joints only see the %.2f gap closure"
                    % (tip_R, sk["travel"], R_rear, p["mode_backstop_gap"], p["mode_backstop_gap"]),
            "backstop_contact_mm": [2 * 3.0, contact_h],
            "backstop_pressure_MPa_at_10N": 10.0 / (2 * 3.0 * contact_h),
            "moment_Nmm_at_10N": 10.0 * abs(axis_z - bs_c),
            "abuse": "NOT limited by the enclosure: the stem stands %.2f proud and bottoms on the switch's internal stop; "
                     "ALPS/HCTL publish no max static load (typ. 6x6 tact ~30-50 N [EST]). A printed collar 0.2 below the "
                     "pressed tip would stop overload but kills the 1.5 mm look (design call)." % (tip_R - p["mode_boss_face_R"]),
        },
        "assembly": "Lid + board (+ switch) + pack + drawer go into the shell along +Z as one chassis: housing in the rear-open "
                    "pocket, stem in the rear-open U-slot, board tab in the pocket; nothing hooks.",
        "polys": {
            "housing": G.rs_box(deg, R_rear, R_front, -s_env, s_env),
            "stem": G.rs_box(deg, R_front, tip_R, -stem_r, stem_r),
            "backstop": G.rs_box(deg, bs["R"][0], bs["R"][1], -bs["s_half"], bs["s_half"]),
            "pocket": G.rs_box(deg, R_BORE - 0.4, pocket_R, -pocket_s, pocket_s),
            "u_slot": G.rs_box(deg, pocket_R, p["mode_boss_face_R"] + 0.4, -slot_w / 2, slot_w / 2),
            "boss": G.rs_box(deg, R_OD - 0.4, p["mode_boss_face_R"], -p["mode_boss_w"] / 2, p["mode_boss_w"] / 2),
            "lid_recess": G.rs_box(deg, R_rear - 0.30, pocket_R, -pocket_s, pocket_s),
            "top_pads": G.rs_box(deg, Rc - sk["leg_back"] - sk["pad_leg"] / 2 - 0.25, Rc + sk["pad_contact"] / 2 + 0.25,
                                 -(sk["leg_pitch"] / 2 + sk["pad_leg"] / 2 + 0.25), sk["leg_pitch"] / 2 + sk["pad_leg"] / 2 + 0.25),
        },
    }
    return out


# ----------------------------------------------------------------------------------------------
# Board supports: three M2 heat-set-insert bosses on the Lid, M2 x 4 pan head from the Face side
# ----------------------------------------------------------------------------------------------
def supports(p):
    zp = zplanes(p)
    zt, zb = zp["top"], zp["bottom"]
    ins, scr = PARTS["INSERT_M2x3"], PARTS["M2_PAN"]
    out = []
    names = ["B2 MODE", "B1 USB", "B3 mouth"]
    for nm, (d, t) in zip(names, bosses_dt(p)):
        x, y = G.dt2xy(d, t)
        eng = scr["len"] - p["board_t"]
        out.append({
            "name": nm, "dt": [d, t], "xy": [x, y], "R": math.hypot(x, y), "deg": G.ang_of(x, y),
            "boss": {"d": p["boss_od"], "z": [Z_LID_FACE, zb], "solid_below_hole": (zb - ins["hole_depth"]) - Z_LID_FACE},
            "insert": {"part": "M2 x 3 standard-type heat-set insert (OD 3.6) [SUP]", "hole_d": ins["hole_d"], "hole_z": [zb - ins["hole_depth"], zb],
                       "insert_z": [zb - ins["len"], zb]},
            "npth_d": p["npth_d"], "head_keepout_d": p["head_keepout_d"], "boss_keepout_d": p["boss_od"] + 0.6,
            "screw": {"size": "M2 x 4 pan head (ISO 7045 / DIN 7985) [SUP]", "head_z": [zt, zt + scr["head_h"]],
                      "tip_z": zt - scr["len"], "engagement": eng,
                      "tip_above_insert_bottom": (zt - scr["len"]) - (zb - ins["len"]),
                      "tip_above_hole_bottom": (zt - scr["len"]) - (zb - ins["hole_depth"]),
                      "engagement_range_board_tol_0p16": [eng - 0.16, eng + 0.16]},
            "polys": {"boss": G.circle(x, y, p["boss_od"] / 2, 36), "head": G.circle(x, y, p["head_keepout_d"] / 2, 36),
                      "npth": G.circle(x, y, p["npth_d"] / 2, 24), "boss_keepout": G.circle(x, y, p["boss_od"] / 2 + 0.3, 36)},
        })
    a, b, c = [q["xy"] for q in out]
    tri = abs((b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])) / 2.0
    sides = [math.dist(a, b), math.dist(b, c), math.dist(c, a)]
    min_h = 2 * tri / max(sides)
    return out, {"triangle_area": tri, "sides": sides, "min_height": min_h}


# ----------------------------------------------------------------------------------------------
# Supports: default positions [D] (found by a scratch triangle-area search over the free cells,
# a scratch search script; frozen here, verified by the gates)
# ----------------------------------------------------------------------------------------------


def _spine_boss_dt(p):
    """B2 sits on the 194.5-deg MODE spine, touching the backstop rib (one Lid structure)."""
    ms_rear = p["mode_contact_R"] - PARTS["SKHHL"]["rear"] - p["mode_backstop_gap"] - 3.0   # backstop inner face R
    return G.xy2dt(*G.rs2xy(p["mode_deg"], ms_rear - p["boss_od"] / 2, 0.0))


def bosses_dt(p):
    if p["bosses_dt"]:
        return [tuple(q) for q in p["bosses_dt"]]
    return [tuple(_spine_boss_dt(p)), (11.55, 25.55), (18.60, 14.05)]


# ----------------------------------------------------------------------------------------------
# Big parts with explicit poses
# ----------------------------------------------------------------------------------------------
def _part(name, ref, side, poly, h, z_board, tag, kind="part", extra=None):
    z = [z_board, z_board + h] if side == "top" else [z_board - h, z_board]
    d = {"name": name, "ref": ref, "side": side, "poly": poly, "h": h, "z": z, "tag": tag, "kind": kind}
    if extra:
        d.update(extra)
    return d


def controller(p):
    ctrl = PARTS[p["controller"]]
    W, Lg, H = ctrl["body"]
    tc = p["chord_t"]
    dc, tcen = p["controller_center_dt"]
    t0 = tc if tcen is None else tcen - Lg / 2
    zb = zplanes(p)["bottom"]
    body = G.dt_box(dc - W / 2, dc + W / 2, t0, t0 + Lg)
    ant = G.dt_box(dc - W / 2, dc + W / 2, t0, t0 + ctrl["ant_len"]) if ctrl["ant_len"] > 0 else None
    pads_t0 = t0 + ctrl["ant_len"]
    field_c = (dc, pads_t0 + (Lg - ctrl["ant_len"]) / 2.0)
    out = _part("ESP32-S3-%s" % p["controller"], "U1", "bottom", body, H, zb, ctrl["tag"],
                extra={"antenna": ant, "pose": {"center_dt": [dc, t0 + Lg / 2], "axis_deg": 150.0,
                                                 "antenna_end": "inner (chord, t %.2f..%.2f)" % (t0, t0 + ctrl["ant_len"]) if ant else None,
                                                 "t_range": [t0, t0 + Lg]},
                       "crt": G.dt_box(dc - W / 2 - 0.25, dc + W / 2 + 0.25, pads_t0 - 0.25, t0 + Lg + 0.25),
                       "pad_field_center_dt": field_c})
    return out


def usb_c(p):
    j = PARTS["J1"]
    zt = zplanes(p)["top"]
    edge = p["usb_flat_r"]
    body = G.rs_box(150.0, edge - j["l"], edge, -j["w"] / 2, j["w"] / 2)
    crt = G.rs_box(150.0, edge - j["crt_l"], edge + 0.0, -j["crt_w"] / 2, j["crt_w"] / 2)
    pegs = [G.rs2xy(150.0, edge - j["pegs_behind_edge"], s) for s in (-j["pegs_s"], j["pegs_s"])]
    return _part("USB-C " + j["part"], "J1", "top", body, j["h"], zt, j["tag"],
                 extra={"crt": crt, "pegs_xy": pegs, "peg_hole_d": j["peg_hole_d"], "axis_z": zt + j["ch"],
                        "front_R": edge, "nose_R_v2": USB_NOSE_R})


def usb_hro_bottom_features(p):
    """r8.1 HRO TYPE-C-31-M-12: plated leg slots (bottom annulus) + peg holes, for the 'HRO' verdict."""
    j = PARTS["J1_HRO"]
    edge = p["usb_flat_r"] - 0.43   # HRO front protrudes ~0.43 beyond its board edge -> its edge sits 0.43 inside the nose
    feats = []
    for b in j["legs_behind_edge"]:
        for s in (-j["legs_s"], j["legs_s"]):
            c = G.rs2xy(150.0, edge - b, s)
            feats.append(G.rect(c[0], c[1], j["leg_pad"][1], j["leg_pad"][0], 150.0))
    for s in (-j["pegs_s"], j["pegs_s"]):
        c = G.rs2xy(150.0, edge - j["pegs_behind_edge"], s)
        feats.append(G.circle(c[0], c[1], 0.325, 16))
    return feats


def big_parts(p):
    """Explicit poses [D].  dt = drawer frame (d along 60 deg, t toward 150 deg)."""
    zp = zplanes(p)
    zt, zb = zp["top"], zp["bottom"]
    parts = []
    parts.append(controller(p))
    parts.append(usb_c(p))
    ms = mode_switch(p)
    parts.append(_part("MODE switch " + PARTS["SKHHL"]["tag"][6:40], "SW_MODE", "bottom", ms["polys"]["housing"],
                       PARTS["SKHHL"]["h_tabs"], zb, PARTS["SKHHL"]["tag"], extra={"crt": ms["polys"]["housing"]}))
    for i, q in enumerate(ms["pins"]):
        parts.append(_part("MODE switch THT %s pad d%.2f (top side, pin trimmed to %.1f)" % (q["kind"], q["pad"], p["pin_trim"]),
                           "SW_MODE.pad%d" % i, "top", G.circle(q["xy"][0], q["xy"][1], q["pad"] / 2 + 0.25, 24), p["pin_trim"], zt,
                           "[SUP] hole d%.1f; pad + 0.25 courtyard" % q["hole"], kind="pads",
                           extra={"copper": G.circle(q["xy"][0], q["xy"][1], q["pad"] / 2, 24)}))
    # GNSS: receiver + chip antenna at the top-loop-side corner (MAX-M10S does not fit: see verdicts)
    w3 = PARTS["W3011"]
    a_ant = 97.0
    Rr = R_BORE - p["edge_clear"]
    ko = G.rs_box(a_ant, Rr - w3["keepout"][1], Rr + 0.01, -w3["keepout"][0] / 2, w3["keepout"][0] / 2)
    parts.append(_part("GNSS chip antenna Pulse W3011 + keep-out", "ANT1", "top", ko, w3["body"][2], zt, w3["tag"],
                       extra={"crt": ko, "deg": a_ant, "body": G.rs_box(a_ant, Rr - 1.0 - w3["body"][1], Rr - 1.0, -w3["body"][0] / 2, w3["body"][0] / 2)}))
    return parts


# ----------------------------------------------------------------------------------------------
# Height zones per side (max part height above / below the board) [D] from the obstacle Z
# ----------------------------------------------------------------------------------------------
def height_zones(p):
    zp = zplanes(p)
    zt, zb = zp["top"], zp["bottom"]
    c = 0.30
    plate = [(PLATE["x"][0], PLATE["y"][0]), (PLATE["x"][1], PLATE["y"][0]), (PLATE["x"][1], PLATE["y"][1]), (PLATE["x"][0], PLATE["y"][1])]
    top = [
        {"name": "open LED chamber (default; below the LED emission planes)", "poly": None, "h": _v("z_stack", "z_old_top_inner_envelope") - zt,
         "note": "ceiling Z 8.80 = base plan.pcb top_inner envelope; real obstacle = diffuser Z 11.15"},
        {"name": "under the sleeve ring R >= 29.38", "poly": "annulus", "R0": RING["R"][0] - c, "h": Z_RING_REAR - c - zt},
        {"name": "under the bridge plate + wire envelope (+0.3)", "poly": plate, "grow": c, "h": Z_BRIDGE_BED - c - zt},
        {"name": "under bridge leg 4 (+0.3)", "poly": LEG4, "grow": c, "h": Z_BRIDGE_BED - c - zt},
        {"name": "under the bridge wire arm (+0.3)", "poly": WIRE_ARM, "grow": c, "h": Z_BRIDGE_BED - c - zt},
    ]
    for i, xy in enumerate(PINS["xy"]):
        top.append({"name": "under SEAT_3 pin %d (pad d5.4 + 0.3)" % i, "poly": G.circle(xy[0], xy[1], PINS["pad_d"] / 2 + c, 36),
                    "h": PINS["z_tip"] - c - zt})
    for deg in SOCKETS["deg"]:
        w = SOCKETS["w_EST"] / 2 + c
        top.append({"name": "under sleeve socket %.1f (+0.3)" % deg, "poly": G.rs_box(deg, SOCKETS["R"][0] - c, SOCKETS["R"][1] + c, -w, w),
                    "h": SOCKETS["z"][0] - c - zt})
    bot = [
        {"name": "Lid face (default)", "poly": None, "h": zb - (Z_LID_FACE + c)},
        {"name": "over the Lid lip R >= 32.21", "poly": "annulus", "R0": LIP["R"][0] - c, "h": zb - (LIP["z_top"] + c)},
        {"name": "over the Lid rib (+0.3)", "poly": G.annular_sector(LID_RIB["R"][0] - c, R_BORE, LID_RIB["deg"][0] - 0.6, LID_RIB["deg"][1] + 0.6),
         "h": zb - (LID_RIB["z"][1] + c)},
        {"name": "over the shell bolt guide (+0.3)", "poly": G.annular_sector(GUIDE["R"][0] - c, R_BORE, GUIDE["deg"][0] - 0.6, GUIDE["deg"][1] + 0.6),
         "h": zb - (GUIDE["z"][1] + c)},
        {"name": "over the USB tongue wing (+0.3)", "poly": G.rs_box(150.0, TONGUE["r_in"] - c, R_BORE, -TONGUE["wing_s"] - c, TONGUE["wing_s"] + c),
         "h": zb - (TONGUE["wing_z_top"] + c)},
    ]
    return {"top": top, "bottom": bot}


# ----------------------------------------------------------------------------------------------
# NFC coil, GNSS antenna, wires, light board reservation
# ----------------------------------------------------------------------------------------------
NFC_A_DT = (-3.0, 19.30)  # [D] coil centre on the +t Lid face (found by a scratch search)


def nfc(p):
    coil = PARTS["NFC_COIL"]
    L_, W_, T_ = coil["size"]
    if p["nfc_option"] == "A":
        x, y = G.dt2xy(*NFC_A_DT)
        poly = G.rect(x, y, L_, W_, 60.0)
        return {"option": "A", "part": coil["part"], "poly": poly, "z": [Z_LID_FACE, Z_LID_FACE + T_],
                "seat": "0.3 deep pocket in the Lid inner face (skin 1.3) so the coil + ferrite sit flush; ferrite side up (toward the board)",
                "to_board_ground_mm": zplanes(p)["bottom"] - (Z_LID_FACE + T_),
                "to_module_shield_mm": zplanes(p)["bottom"] - PARTS[p["controller"]]["body"][2] - (Z_LID_FACE + T_),
                "read_through": "Lid 1.6 PETG (1.3 at the pocket) from the rear",
                "lead": "2 x AWG32 / flex tail straight up 6.0 to the U8 coil pads on the board bottom, length ~10 [EST]",
                "pads_dt": [NFC_A_DT[0] + L_ / 2 + 1.5, NFC_A_DT[1]], "tag": coil["tag"]}
    pk = PACK
    poly = G.rect(pk["center"][0], pk["center"][1], L_, W_, pk["rot_deg"])
    return {"option": "B", "part": coil["part"], "poly": poly, "z": [Z_LID_FACE, Z_LID_FACE + T_],
            "seat": "replaces the 0.5 pack foam under the pack (0.28 foam left)", "to_pack_mm": 0.28,
            "lead": "2 wires up the pack tail-end face, over the wire deck, ~30 [EST]", "tag": coil["tag"]}


def gnss(p):
    return {
        "receiver": "u-blox MIA-M10Q 4.5 x 4.5 x 1.0 [EST] (MAX-M10S 9.7 x 10.1 x 2.5 has no pose: see verdicts)",
        "antenna": "Pulse W3011 GNSS chip antenna, 3.2 x 1.6 x 1.1, keep-out 4.00 x 4.25 at the rim edge at 97 deg "
                   "(top-loop side = sky side when worn); fed by a ~5 mm 50-ohm CPW trace; no coax, J3 U.FL deleted",
        "flex_option": "Molex 206560 (40.4 x 15.4 x 0.1) has no metal-free flat area >= 40 x 15 in the 77 mm pendant at base depth "
                       "(Lid face is under the board, the bore wall is <= 10 mm tall between the lobes, the pack top is metal)",
        "metal_distances_mm": None,
    }


def wires(p):
    d0, d1 = p["channel_d"]
    hm, hp = HOOKS["T-"], HOOKS["T+"]
    zt = hm["z_top"]
    deck = {"name": "wire deck (printed with the Lid on top of hook columns T- / T+)",
            "poly": G.dt_box(d0, d1, hm["t"][0], hp["t"][1]), "z": [zt, zt + 0.7],
            "span_over_band": [hm["t"][1], hp["t"][0]],
            "note": "bridges the 7.2 mm band gap between T- and T+ at Z 3.50 (drawer back plate never passes d %.2f)" % (DBODY["d"][0] - _v("drawer", "overtravel_in"))}
    bundle = [("pack lead +", 1.0), ("pack lead -", 1.0), ("switch wire 1", 0.7), ("switch wire 2", 0.7)]
    if p["nfc_option"] == "B":
        bundle += [("NFC lead A (AWG34)", 0.3), ("NFC lead B (AWG34)", 0.3)]
    layer1 = [b for b in bundle if b[1] >= 1.0]
    layer2 = [b for b in bundle if b[1] < 1.0]
    w1 = sum(b[1] for b in layer1) + 0.2 * (len(layer1) - 1)
    w2 = sum(b[1] for b in layer2) + 0.2 * (len(layer2) - 1)
    z_wire_top = deck["z"][1] + max(b[1] for b in layer1) + (max(b[1] for b in layer2) if layer2 else 0.0)
    env = {"name": "wire bundle envelope on the deck", "poly": G.dt_box(d0 + 0.1, d1 - 0.1, hm["t"][0], hp["t"][1] + 0.0),
           "z": [deck["z"][1], z_wire_top]}
    return {
        "deck": deck, "bundle_on_deck": env,
        "section": {"deck_w": d1 - d0, "layer1": layer1, "layer1_w": w1, "layer2": layer2, "layer2_w": w2, "z_top": z_wire_top,
                    "retention": "Kapton tape over the bundle + 2 printed tie slots [D]"},
        "routes": [
            {"wires": "pack leads 2 x d1.0", "from": "pack tail-end face (exit [GT needed]) at d -20.75", "via": "up beside T-, deck",
             "to": "J2 on the board top at the tail landing", "length_mm_EST": 30},
            {"wires": "power-switch wires 2 x d0.7", "from": "SS-12D00 pins at 265.6 deg R 27.1", "via": "along d -22.5 (pack tail end / cradle gap), deck",
             "to": "PAD_SW1/2 on the board top", "length_mm_EST": 40},
            {"wires": "LED feed 3 (7 reserved) x d0.6", "from": "J4 pads (board top, d 15.55)", "via": "up beside the bridge plate edge D-C (Z 7.0..9.6), over the plate along the "
             "centre-strip wire envelope, bridge wire arm (floor Z 7.80)", "to": "ring seam at 315 deg / centre strips", "length_mm_EST": 60},
            {"wires": "NFC coil leads 2", "from": "coil (option %s)" % p["nfc_option"], "via": "straight up 6 mm under the board" if p["nfc_option"] == "A" else "deck",
             "to": "coil pads", "length_mm_EST": 10 if p["nfc_option"] == "A" else 30},
            {"wires": "MODE", "from": "-", "via": "-", "to": "PCB-mounted switch: no wires", "length_mm_EST": 0},
        ],
    }


def light_board_reservation(p):
    return {"interface": "J4: 7 SMD wire pads 1.27 pitch on the board top (VLED, GND, LED_DATA GPIO6 + 4 reserved: mic/touch/spare) [D]",
            "route": "J4 -> beside the bridge plate D-C edge -> over the plate (wire envelope Z 9.6) -> bridge wire arm -> 315 deg seam",
            "note": "concept only; the light board itself is not designed here "}


# ----------------------------------------------------------------------------------------------
# Medium + small parts: deterministic anchored packing on a 0.1 mm raster (indicative poses)
# (name, (w, h, height), preferred side, anchor dt)
# ----------------------------------------------------------------------------------------------
MEDIUM_PARTS = [
    ("U4 GNSS MIA-M10Q [EST]", (5.5, 5.5, 1.0), "top", (15.0, 19.0)),
    ("J4 LED feed 7 SMD pads @1.27", (9.7, 2.3, 0.0), "top", (-9.0, 23.0)),
    ("SW_BOOT B3U-1000P", (4.8, 3.3, 1.6), "top", (-12.5, 13.0)),
    ("SW_RESET B3U-1000P", (4.8, 3.3, 1.6), "top", (-12.5, 16.5)),
    ("PAD_VBAT+ 1.5x2.5", (2.0, 3.0, 0.0), "top", (-19.5, 15.0)),
    ("PAD_VBAT- 1.5x2.5", (2.0, 3.0, 0.0), "top", (-19.5, 18.0)),
    ("PAD_SW1 1.2x2.0", (1.7, 2.5, 0.0), "top", (-17.0, 12.5)),
    ("PAD_SW2 1.2x2.0", (1.7, 2.5, 0.0), "top", (-17.0, 15.0)),
    ("D1 charge LED 0805", (3.35, 1.88, 1.10), "top", (-7.5, 23.0)),
    ("J5 NFC coil pads 2 x 1.0x1.8", (3.6, 2.4, 0.0), "top", (-19.0, 20.5)),
    ("U8 NT3H2111", (2.38, 2.38, 0.50), "top", (-16.0, 21.0)),
]
SMALL_SIDE = {"U9 USBLC6": "top", "U5 LSM6DSV16X": "top"}
SMALL_ANCHOR = {"U2 TP4056 ESOP-8": (-11.0, 21.0), "U3 AP2112K": (-9.0, 13.5), "U9 USBLC6": (-7.5, 21.5),
                "U5 LSM6DSV16X": (2.0, 21.0)}


def _anchor_xy(dt):
    return G.dt2xy(*dt)


def raster_model(p, parts, sup, ms, nf):
    import icefinder_v0_raster as RR  # numpy, lazy
    import numpy as np
    R = RR.Raster(-34.6, -18.6, 3.2, 34.8, 0.1)
    ol, feats = board_outline(p)
    board = R.poly_mask(ol)
    inner = R.erode(board, p["crt_edge_clear"])
    ko = np.zeros_like(board)
    if "antenna_notch_dt" in feats:
        nd0, nd1, nt0, nt1 = feats["antenna_notch_dt"]
        k = p["ant_cu_keepout"]
        ko = R.poly_mask(G.dt_box(nd0 - k, nd1 + k, nt0 - 5.0, nt1 + k)) & board
    zones = height_zones(p)
    rr = np.hypot(R.X, R.Y)
    hm = {}
    for side in ("top", "bottom"):
        lim = np.full(board.shape, zones[side][0]["h"])
        for z in zones[side][1:]:
            if z["poly"] == "annulus":
                m = rr >= z["R0"]
            else:
                m = R.poly_mask(z["poly"])
                if z.get("grow"):
                    m = R.dilate(m, z["grow"])
            lim = np.where(m, np.minimum(lim, z["h"]), lim)
        hm[side] = lim
    if nf["option"] == "A":
        m = R.dilate(R.poly_mask(nf["poly"]), 0.0)
        hm["bottom"] = np.where(m, np.minimum(hm["bottom"], zplanes(p)["bottom"] - (nf["z"][1] + 0.30)), hm["bottom"])
    occ = {"top": np.zeros_like(board), "bottom": np.zeros_like(board)}
    for q in parts:
        poly = q.get("crt") or q["poly"]
        occ[q["side"]] |= R.poly_mask(poly)
    occ["bottom"] |= R.dilate(R.poly_mask(ms["polys"]["housing"]), 0.25)
    occ["bottom"] |= R.dilate(R.poly_mask(ms["polys"]["backstop"]), 0.30)
    for s in sup:
        occ["top"] |= R.poly_mask(s["polys"]["head"])
        occ["bottom"] |= R.poly_mask(s["polys"]["boss_keepout"])
    return {"R": R, "np": np, "board": board, "inner": inner, "ko": ko, "hm": hm, "occ": occ, "outline": ol, "feats": feats}


def _place_rect(M, side, w, h, height, anchor_xy, angles=(60.0, 150.0)):
    R, np = M["R"], M["np"]
    bad = ~(M["inner"] & ~M["ko"] & ~M["occ"][side] & (M["hm"][side] >= height - 1e-9))
    best = None
    for ang in angles:
        cs = R.feasible_centres(bad, w + 0.1, h + 0.1, ang)
        if not cs:
            continue
        arr = np.array(cs)
        dd = np.hypot(arr[:, 0] - anchor_xy[0], arr[:, 1] - anchor_xy[1])
        i = int(np.argmin(dd))
        cand = (float(dd[i]), ang, float(arr[i, 0]), float(arr[i, 1]))
        if best is None or cand[0] < best[0] - 1e-9:
            best = cand
    if best is None:
        return None
    _, ang, x, y = best
    poly = G.rect(x, y, w, h, ang)
    M["occ"][side] |= R.poly_mask(poly)
    return {"xy": [x, y], "dt": list(G.xy2dt(x, y)), "rot_deg": ang, "poly": poly}


def compass_spot(M, sources, side="top", size=2.5):
    """Free cell (2.5 x 2.5 fits) that maximises the min distance to magnetic / current sources."""
    R, np = M["R"], M["np"]
    bad = ~(M["inner"] & ~M["ko"] & ~M["occ"][side])
    cs = []
    for ang in (60.0,):
        cs += R.feasible_centres(bad, size + 0.1, size + 0.1, ang)
    if not cs:
        return None, []
    arr = np.array(cs)[::3]
    best_d = np.full(len(arr), 1e9)
    for nm, poly in sources:
        dmin = np.full(len(arr), 1e9)
        n = len(poly)
        for k in range(n):
            ax, ay = poly[k]
            bx, by = poly[(k + 1) % n]
            dx, dy = bx - ax, by - ay
            L2 = dx * dx + dy * dy or 1e-12
            u = np.clip(((arr[:, 0] - ax) * dx + (arr[:, 1] - ay) * dy) / L2, 0, 1)
            dmin = np.minimum(dmin, np.hypot(arr[:, 0] - (ax + u * dx), arr[:, 1] - (ay + u * dy)))
        inside = np.zeros(len(arr), dtype=bool)
        for k in range(n):
            ax, ay = poly[k]
            bx, by = poly[(k + 1) % n]
            if ay == by:
                continue
            cond = (ay > arr[:, 1]) != (by > arr[:, 1])
            xc = ax + (arr[:, 1] - ay) * (bx - ax) / (by - ay)
            inside ^= cond & (arr[:, 0] < xc)
        dmin = np.where(inside, 0.0, dmin)
        best_d = np.minimum(best_d, dmin)
    i = int(np.argmax(best_d))
    x, y = float(arr[i, 0]), float(arr[i, 1])
    dists = []
    for nm, poly in sources:
        dists.append((nm, max(0.0, G.poly_dist([(x, y), (x + 1e-3, y), (x, y + 1e-3)], poly))))
    return (x, y), dists


def pack_parts(p, M, power_sources):
    placed, failed = [], []
    for nm, (w, h, ht), side, anc in MEDIUM_PARTS:
        r = _place_rect(M, side, w, h, ht, _anchor_xy(anc))
        if r is None:
            other = "bottom" if side == "top" else "top"
            r = _place_rect(M, other, w, h, ht, _anchor_xy(anc))
            side = other if r else side
        if r is None:
            failed.append(nm)
            continue
        r.update({"name": nm, "side": side, "crt": [w, h], "h": ht, "group": "medium"})
        placed.append(r)
    items = sorted(SMALL_PARTS.items(), key=lambda kv: -kv[1][0] * kv[1][1])
    for nm, (w, h, ht) in items:
        if nm in SMALL_SIDE:
            side = SMALL_SIDE[nm]
        elif nm.startswith("TP"):
            side = "bottom"
        else:  # balance: the side with more free courtyard area left
            side = "top" if M["R"].area(M["inner"] & ~M["ko"] & ~M["occ"]["top"]) >= M["R"].area(M["inner"] & ~M["ko"] & ~M["occ"]["bottom"]) else "bottom"
        anc = SMALL_ANCHOR.get(nm, (-12.0, 20.0) if side == "bottom" else (-2.0, 21.0))
        r = _place_rect(M, side, w, h, ht, _anchor_xy(anc))
        if r is None:
            other = "bottom" if side == "top" else "top"
            r = _place_rect(M, other, w, h, ht, _anchor_xy(anc))
            side = other if r else side
        if r is None:
            failed.append(nm)
            continue
        r.update({"name": nm, "side": side, "crt": [w, h], "h": ht, "group": "small"})
        placed.append(r)
    # compass last: farthest from magnetic / current sources
    pos, dists = compass_spot(M, power_sources + [(q["name"], q["poly"]) for q in placed
                                                  if q["name"][:2] in ("U2", "Q1", "Q2", "U3") or q["name"].startswith("PAD_VBAT")])
    if pos is None:
        failed.append("U6 LIS2MDL")
    else:
        poly = G.rect(pos[0], pos[1], 2.5, 2.5, 60.0)
        M["occ"]["top"] |= M["R"].poly_mask(poly)
        placed.append({"name": "U6 LIS2MDL compass", "side": "top", "xy": list(pos), "dt": list(G.xy2dt(*pos)), "rot_deg": 60.0,
                       "poly": poly, "crt": [2.5, 2.5], "h": 1.02, "group": "medium", "distances": dists})
    return placed, failed


# ----------------------------------------------------------------------------------------------
# 3-D clearance between prisms (XY polygon + Z range)
# ----------------------------------------------------------------------------------------------
def clearance3d(a_poly, a_z, b_poly, b_z, cap=3.0):
    gz = max(b_z[0] - a_z[1], a_z[0] - b_z[1])
    if gz >= cap:
        return gz
    dxy = G.poly_dist(a_poly, b_poly, cap=cap)
    if gz >= 0 and dxy > 0:
        return math.hypot(gz, dxy)
    if gz >= 0:
        return gz
    if dxy > 0:
        return dxy
    return min(gz, dxy)


def new_lid_features(p, sup, ms, nf, wr):
    obs = []
    for s in sup:
        obs.append(_ob("support boss " + s["name"], s["polys"]["boss"], Z_LID_FACE, s["boss"]["z"][1], "plastic", "lid_new"))
    obs.append(_ob("MODE backstop rib", ms["polys"]["backstop"], ms["backstop"]["z"][0], ms["backstop"]["z"][1], "plastic", "lid_new"))
    obs.append(_ob(wr["deck"]["name"], wr["deck"]["poly"], wr["deck"]["z"][0], wr["deck"]["z"][1], "plastic", "lid_new"))
    obs.append(_ob("wire bundle on the deck", wr["bundle_on_deck"]["poly"], wr["bundle_on_deck"]["z"][0], wr["bundle_on_deck"]["z"][1], "wire", "wires"))
    obs.append(_ob("NFC coil option " + nf["option"], nf["poly"], nf["z"][0], nf["z"][1], "metal", "nfc"))
    return obs


# ----------------------------------------------------------------------------------------------
# Controller verdicts (raster search for every module, both sides, every 5 deg)
# ----------------------------------------------------------------------------------------------
def module_verdicts(p, M, ms):
    """Every ESP32-S3 module, both sides, every 10 deg, on the notch-free D-board.
    The search object is the part that must sit on the board: the LGA pad field + 0.3 (MINI-1 / 1U: 14.6 sq) or the
    castellated body + 0.25 (WROOM).  strict = no J1 peg hole under it; relaxed = peg holes allowed (the land pattern
    then decides, see peg_to_pads).  A PCB-antenna module additionally needs its antenna end at an open edge: the only
    one long enough is the chord at the 150-deg radial (radial_fit_at_150)."""
    R, np = M["R"], M["np"]
    q = dict(p)
    q["controller"] = "MINI-1U"          # outline without the antenna notch
    ol, _ = board_outline(q)
    edge_ok = R.erode(R.poly_mask(ol), 0.30)
    bot_relaxed = ~edge_ok | R.dilate(R.poly_mask(ms["polys"]["housing"]), 0.3) | R.dilate(R.poly_mask(ms["polys"]["backstop"]), 0.3)
    jp = usb_c(p)
    bot_strict = bot_relaxed.copy()
    for c in jp["pegs_xy"]:
        bot_strict |= R.poly_mask(G.circle(c[0], c[1], PARTS["J1"]["peg_hole_d"] / 2 + 0.3, 16))
    top = ~edge_ok | R.poly_mask(jp["crt"]) | R.poly_mask(ms["polys"]["housing"])
    for xy in PINS["xy"]:
        top |= R.poly_mask(G.circle(xy[0], xy[1], PINS["pad_d"] / 2 + 0.3, 24))
    for deg in SOCKETS["deg"]:
        top |= R.poly_mask(G.rs_box(deg, SOCKETS["R"][0] - 0.3, SOCKETS["R"][1] + 0.3, -1.55, 1.55))
    room = p["usb_flat_r"] - p["chord_t"] - 0.3
    out = {"radial_room_at_150": {"from_t": p["chord_t"], "to_R": p["usb_flat_r"], "length": room}}
    for nm in ("WROOM-1", "WROOM-1U", "MINI-1", "MINI-1U"):
        W, Lg, H = PARTS[nm]["body"]
        if "pad_field" in PARTS[nm]:
            a_, b_ = PARTS[nm]["pad_field"] + 0.6, PARTS[nm]["pad_field"] + 0.6
        else:
            a_, b_ = W + 0.5, Lg - PARTS[nm]["ant_len"] + 0.5
        res = {"body": [W, Lg, H], "search_box": [a_, b_]}
        for side, bad in (("bottom_strict", bot_strict), ("bottom_relaxed", bot_relaxed), ("top", top)):
            n, ex = 0, None
            for ang in range(0, 180, 10):
                c = R.feasible_centres(bad, a_, b_, ang)
                if c:
                    n += len(c)
                    m = c[len(c) // 2]
                    ex = {"angle": ang, "center_dt": G.rnd(list(G.xy2dt(*m)))}
            res[side] = {"n": n, "example": ex}
        res["radial_fit_at_150"] = room - Lg
        out[nm] = res
    lo, hi = 5.0, 22.0
    while hi - lo > 0.1:
        m = (lo + hi) / 2
        if any(R.feasible_centres(bot_strict, m, m, a) for a in range(0, 90, 10)):
            lo = m
        else:
            hi = m
    out["largest_free_square_bottom_strict"] = lo
    return out


def peg_to_pads(p):
    """GCT peg holes (and HRO legs) vs the MINI-1 land pattern in the radial-150 pose."""
    u1 = controller(p)
    ctrl = PARTS[p["controller"]]
    fc_d, fc_t = u1["pad_field_center_dt"]
    half = ctrl.get("pad_field", 14.0) / 2.0
    dep = ctrl.get("perim_pad_depth", 0.8)
    pads = []
    # perimeter pad rows as 4 strips
    pads.append(G.dt_box(fc_d - half, fc_d + half, fc_t + half - dep, fc_t + half))
    pads.append(G.dt_box(fc_d - half, fc_d + half, fc_t - half, fc_t - half + dep))
    pads.append(G.dt_box(fc_d - half, fc_d - half + dep, fc_t - half, fc_t + half))
    pads.append(G.dt_box(fc_d + half - dep, fc_d + half, fc_t - half, fc_t + half))
    ep = ctrl.get("epad", {"pitch": 1.7, "pad": 1.2})
    for i in (-1, 0, 1):
        for j in (-1, 0, 1):
            cd, ct = fc_d + i * ep["pitch"], fc_t + j * ep["pitch"]
            pads.append(G.dt_box(cd - ep["pad"] / 2, cd + ep["pad"] / 2, ct - ep["pad"] / 2, ct + ep["pad"] / 2))
    gct = [G.circle(q[0], q[1], PARTS["J1"]["peg_hole_d"] / 2, 24) for q in usb_c(p)["pegs_xy"]]
    hro = usb_hro_bottom_features(p)
    d_gct = min(G.poly_dist(a, b) for a in gct for b in pads)
    d_hro = min(G.poly_dist(a, b) for a in hro for b in pads)
    return {"gct_peg_to_pad": d_gct, "hro_leg_or_peg_to_pad": d_hro, "pads": pads}


# ----------------------------------------------------------------------------------------------
# The plan
# ----------------------------------------------------------------------------------------------
def _gate(gates, name, value, limit, ok, note=""):
    gates.append({"name": name, "value": G.rnd(value, 3) if isinstance(value, float) else value, "limit": limit, "pass": bool(ok), "note": note})


def plan(params=None, raise_on_fail=True, verdicts=True):
    p = _P(params)
    zp = zplanes(p)
    zt, zb = zp["top"], zp["bottom"]
    gates = []
    ol, feats = board_outline(p)
    ms = mode_switch(p)
    sup, tri = supports(p)
    parts = big_parts(p)
    nf = nfc(p)
    wr = wires(p)
    bobs = base_obstacles(p)
    newlid = new_lid_features(p, sup, ms, nf, wr)
    board_obj = {"name": "D-board", "poly": ol, "z": [zb, zt]}

    # --- outline
    A = G.area(ol)
    _gate(gates, "outline.closed_simple_ccw", len(ol), ">= 3, simple, CCW", G.is_simple(ol) and A > 0)
    _gate(gates, "outline.area_mm2", A, ">= 600", A >= 600.0)
    rmax = max(math.hypot(*q) for q in ol)
    tabR = p["mode_tab_R"]
    rmax_ex_tab = max(math.hypot(*q) for q in ol if math.hypot(*q) < tabR - 1e-6)
    _gate(gates, "outline.R_max (excl. MODE tab)", rmax_ex_tab, "<= %.2f (bore - 0.30)" % (R_BORE - p["edge_clear"]), rmax_ex_tab <= R_BORE - p["edge_clear"] + 1e-6)
    _gate(gates, "outline.MODE tab inside the shell pocket", tabR, "<= pocket R %.2f - 0.30" % ms["shell_pocket"]["R"][1],
          tabR <= ms["shell_pocket"]["R"][1] - 0.30 + 1e-9 and p["mode_tab_s"] <= ms["shell_pocket"]["s_half"] - 0.30 + 1e-9)
    chord_min = min(G.xy2dt(*q)[1] for q in ol)
    _gate(gates, "outline.clear of the drawer band (t_min)", chord_min, ">= %.2f" % (CAV["t"][1] + 0.30), chord_min >= CAV["t"][1] + 0.30 - 1e-6)

    # --- board vs obstacles (base + new), expected contacts excluded
    rows = []
    expected = ("support boss",)
    for ob in bobs + newlid:
        if ob["name"].startswith(expected):
            continue
        c = clearance3d(ol, [zb, zt], ob["poly"], ob["z"])
        rows.append({"a": "D-board", "b": ob["name"], "kind": ob["kind"], "clearance": c})
    # --- big parts vs obstacles
    for q in parts:
        body = q["poly"]
        for ob in bobs + newlid:
            if q["ref"] == "SW_MODE" and ob["name"] == "MODE backstop rib":
                continue  # designed contact (gap %.2f), checked in mode gates
            c = clearance3d(body, q["z"], ob["poly"], ob["z"])
            rows.append({"a": q["ref"], "b": ob["name"], "kind": ob["kind"], "clearance": c})
    # --- same-side courtyard overlaps between big parts + boss keep-outs
    overl = []
    for i, a in enumerate(parts):
        for b in parts[i + 1:]:
            if a["side"] != b["side"] or a["ref"].split(".")[0] == b["ref"].split(".")[0]:
                continue
            d = G.poly_dist(a.get("crt") or a["poly"], b.get("crt") or b["poly"])
            if d < 0:
                overl.append((a["ref"], b["ref"], d))
        for s in sup:
            kz = s["polys"]["head"] if a["side"] == "top" else s["polys"]["boss_keepout"]
            d = G.poly_dist(a.get("crt") or a["poly"], kz)
            if d < 0 and not (a["ref"] == "SW_MODE" and s["name"].startswith("B2")):
                overl.append((a["ref"], s["name"], d))
    _gate(gates, "parts.big courtyards: no double booking (same side, incl. boss keep-outs)", len(overl), "0", not overl, str(overl[:4]))
    # --- parts inside the board (courtyard >= crt_edge_clear), edge parts declared
    edge_parts = {"J1": "front flush with the USB edge (GCT design)", "SW_MODE": "right-angle switch overhangs the tab edge by design",
                  "ANT1": "chip-antenna keep-out sits on the rim edge by design"}
    worst_in = []
    for q in parts:
        if q["ref"] in edge_parts or q["ref"] == "U1" or q["ref"].startswith("SW_MODE.pad"):
            continue
        c = G.inset_clearance(q.get("crt") or q["poly"], ol)
        worst_in.append((q["ref"], c))
    u1 = parts[0]
    fcd, fct = u1["pad_field_center_dt"]
    hf = PARTS[p["controller"]].get("pad_field", PARTS[p["controller"]]["body"][0]) / 2.0
    u1_field = G.dt_box(fcd - hf, fcd + hf, fct - hf, fct + hf)
    u1_field_edge = G.inset_clearance(u1_field, ol)
    _gate(gates, "controller.module pad field to board edge / notch", u1_field_edge, ">= 0.30", u1_field_edge >= 0.30)
    mode_cu = min(G.inset_clearance(q["copper"], ol) for q in parts if q["ref"].startswith("SW_MODE.pad"))
    _gate(gates, "mode.THT pad copper to board edge (179 scallop / tab)", mode_cu, ">= 0.25 [D; fab routed edge >= 0.20]", mode_cu >= 0.25)
    bad_in = [w for w in worst_in if w[1] < p["crt_edge_clear"] - 1e-6]
    _gate(gates, "parts.courtyards inside the board", min(w[1] for w in worst_in) if worst_in else 9.0, ">= %.2f" % p["crt_edge_clear"], not bad_in, str(bad_in))
    # --- antenna strip over the notch (no board under it)
    if u1.get("antenna"):
        ant_clear = -G.poly_dist(u1["antenna"], ol)  # positive if overlapping board
        ov = G.poly_dist(u1["antenna"], ol)
        nd = feats["antenna_notch_dt"]
        a_d0 = u1["pose"]["center_dt"][0] - PARTS[p["controller"]]["body"][0] / 2
        margin = a_d0 - nd[0]
        pad_side = nd[3] - (u1["pose"]["t_range"][0] + PARTS[p["controller"]]["ant_len"])
        _gate(gates, "controller.antenna strip over the board notch (side margin / pad-side margin)", [margin, pad_side], ">= 0.45 / >= 0.20",
              margin >= 0.45 and pad_side >= 0.20 and ov >= 0.0,
              "notch dt %s; Espressif wants >= 15 mm open beyond the non-feed end: here %.2f to the X_f column, then board" %
              (G.rnd(nd), feats["cuts_dt"]["X_f"][1] - (u1["pose"]["center_dt"][0] + PARTS[p["controller"]]["body"][0] / 2)))
    pp = peg_to_pads(p)
    _gate(gates, "usb.GCT peg holes to MINI-1 land pattern", pp["gct_peg_to_pad"], ">= 0.30", pp["gct_peg_to_pad"] >= 0.30,
          "holes d0.65 under the module, in its pad-free ring; HRO r8.1 legs/pegs would be %.2f (fail)" % pp["hro_leg_or_peg_to_pad"])
    j1 = parts[1]
    win = USB_OPEN
    _gate(gates, "usb.axis vs base window axis", abs(j1["axis_z"] - win["axis_z"]), "<= 0.20", abs(j1["axis_z"] - win["axis_z"]) <= 0.20)
    _gate(gates, "usb.top vs window top", win["window_z"][1] - j1["z"][1], ">= 0.30", win["window_z"][1] - j1["z"][1] >= 0.30)
    _gate(gates, "usb.top vs sleeve ring rear face", Z_RING_REAR - j1["z"][1], ">= 0.30", Z_RING_REAR - j1["z"][1] >= 0.30)
    _gate(gates, "usb.front R = base nose R", j1["front_R"], "== %.2f" % USB_NOSE_R, abs(j1["front_R"] - USB_NOSE_R) < 1e-6)
    tg_gap = p["tongue_upper_r_in"] - p["usb_flat_r"]
    _gate(gates, "usb.board edge to trimmed tongue upper block", tg_gap, ">= 0.30", tg_gap >= 0.30 - 1e-9)

    # --- height limits for big parts
    zones = height_zones(p)
    hbad = []
    for q in parts:
        zl = zones[q["side"]]
        lim = zl[0]["h"]
        for z in zl[1:]:
            if z["poly"] == "annulus":
                if max(math.hypot(*v) for v in q["poly"]) >= z["R0"]:
                    lim = min(lim, z["h"])
            else:
                poly = z["poly"]
                grow = z.get("grow", 0.0)
                if G.poly_dist(q["poly"], poly) < grow:
                    lim = min(lim, z["h"])
        q["h_limit"] = lim
        if q["ref"] in ("SW_MODE", "J1"):
            continue  # own gates (Lid recess / window)
        if q["h"] > lim + 1e-6:
            hbad.append((q["ref"], q["h"], lim))
    _gate(gates, "parts.heights within the side height map", len(hbad), "0", not hbad, str(hbad))

    # --- MODE switch gates
    _gate(gates, "mode.tip proud of the boss", ms["proud"], "1.50 +- 0.40", abs(ms["proud"] - 1.5) <= 0.40)
    _gate(gates, "mode.tip proud when pressed (0.25 travel)", ms["proud_pressed"], ">= 1.0", ms["proud_pressed"] >= 1.0)
    _gate(gates, "mode.shell wall left behind the pocket", ms["shell_pocket"]["wall_left"], ">= 2.0", ms["shell_pocket"]["wall_left"] >= 2.0)
    _gate(gates, "mode.Lid skin under the recess", ms["lid_recess"]["skin"], ">= 0.50", ms["lid_recess"]["skin"] >= 0.50)
    _gate(gates, "mode.stem to U-slot crown", ms["u_slot"]["stem_crown_gap"], ">= 0.25", ms["u_slot"]["stem_crown_gap"] >= 0.25)
    _gate(gates, "mode.copper to tab edge (radial / side)", min(ms["board_tab"]["copper_to_edge_radial"], ms["board_tab"]["copper_to_edge_side"]),
          ">= 0.30", min(ms["board_tab"]["copper_to_edge_radial"], ms["board_tab"]["copper_to_edge_side"]) >= 0.30 - 1e-9)
    _gate(gates, "mode.backstop gap to housing rear", p["mode_backstop_gap"], "0.00..0.10", 0.0 <= p["mode_backstop_gap"] <= 0.10)
    _gate(gates, "mode.backstop covers the plunger axis (Z span)", [ms["backstop"]["z"][0], ms["backstop"]["z"][1]], "contains axis Z %.2f" % ms["axis_z"],
          ms["backstop"]["z"][0] + 1.0 <= ms["axis_z"] <= ms["backstop"]["z"][1] - 1.0)
    sw_ok = (ms["housing"]["R"][1] + 0.30 <= ms["shell_pocket"]["R"][1] + 1e-9 and ms["housing"]["s_half"] + 0.30 <= ms["shell_pocket"]["s_half"] + 1e-9
             and ms["stem"]["d"] / 2 + 0.30 <= ms["u_slot"]["w"] / 2 + 1e-9)
    _gate(gates, "mode.assembly sweep (+Z): housing in pocket, stem in rear-open U-slot", sw_ok, "True", sw_ok)
    pin_top = zt + p["pin_trim"]
    pin_obs = min(clearance3d(G.circle(q["xy"][0], q["xy"][1], q["hole"] / 2, 12), [zt, pin_top], ob["poly"], ob["z"])
                  for q in ms["pins"] for ob in bobs if ob["z"][1] > zt)
    _gate(gates, "mode.trimmed THT pins clear above the board", pin_obs, ">= 0.30", pin_obs >= 0.30)

    # --- supports
    srows = []
    for s in sup:
        npth_edge = G.inset_clearance(s["polys"]["head"], ol)
        srows.append((s["name"], npth_edge))
        for ob in bobs:
            if ob["group"] in ("lid",) and ob["name"].startswith(("Lid boss base", "Lid rib")):
                continue  # same printed part (Lid): merging is allowed
            if ob["group"] == "drawer" and ob["name"].startswith("hook column"):
                continue  # Lid features too
            c = clearance3d(s["polys"]["boss"], s["boss"]["z"], ob["poly"], ob["z"])
            rows.append({"a": "boss " + s["name"], "b": ob["name"], "kind": ob["kind"], "clearance": c})
        hc = min(clearance3d(s["polys"]["head"], s["screw"]["head_z"], ob["poly"], ob["z"]) for ob in bobs)
        rows.append({"a": "screw head " + s["name"], "b": "(nearest base obstacle)", "kind": "plastic", "clearance": hc})
    _gate(gates, "supports.screw heads sit fully on the board", min(r[1] for r in srows), ">= 0.0", min(r[1] for r in srows) >= 0.0, str(G.rnd(srows)))
    _gate(gates, "supports.triangle area", tri["triangle_area"], ">= 150 mm2", tri["triangle_area"] >= 150.0)
    _gate(gates, "supports.not collinear (min triangle height)", tri["min_height"], ">= 8.0", tri["min_height"] >= 8.0)
    sc = sup[0]["screw"]
    _gate(gates, "supports.thread engagement (1.6 board)", sc["engagement"], ">= 2.0", sc["engagement"] >= 2.0)
    _gate(gates, "supports.screw tip above insert bottom", sc["tip_above_insert_bottom"], ">= 0.30", sc["tip_above_insert_bottom"] >= 0.30)
    _gate(gates, "supports.screw tip above hole bottom", sc["tip_above_hole_bottom"], ">= 1.0", sc["tip_above_hole_bottom"] >= 1.0)
    hd_top = sc["head_z"][1]
    _gate(gates, "supports.head top under the lowest ceiling (socket 6.0 / pins 6.5 / bridge 7.0)", SOCKETS["z"][0] - hd_top, ">= 0.30",
          SOCKETS["z"][0] - hd_top >= 0.30)
    _gate(gates, "supports.B2 on the MODE spine (touches the backstop rib)", G.poly_dist(sup[0]["polys"]["boss"], ms["polys"]["backstop"]), "<= 0.05",
          G.poly_dist(sup[0]["polys"]["boss"], ms["polys"]["backstop"]) <= 0.05)

    # --- wires / deck
    d_back = DBODY["d"][0] - _v("drawer", "overtravel_in")
    _gate(gates, "wires.deck behind the drawer back plate at max push-in", d_back - p["channel_d"][1], ">= 0.30", d_back - p["channel_d"][1] >= 0.30)
    _gate(gates, "wires.deck above tail tabs / spring", wr["deck"]["z"][0] - max(_v("drawer", "tail_tabs")["z_top"], SPRING["z"] + SPRING["od"] / 2),
          ">= 0.30", wr["deck"]["z"][0] - max(_v("drawer", "tail_tabs")["z_top"], SPRING["z"] + SPRING["od"] / 2) >= 0.30)
    _gate(gates, "wires.bundle top under the SEAT_3 pin tips", PINS["z_tip"] - wr["section"]["z_top"], ">= 0.30", PINS["z_tip"] - wr["section"]["z_top"] >= 0.30 - 1e-9)
    _gate(gates, "wires.bundle fits the deck width", wr["section"]["deck_w"] - max(wr["section"]["layer1_w"], wr["section"]["layer2_w"]), ">= 0.20",
          wr["section"]["deck_w"] - max(wr["section"]["layer1_w"], wr["section"]["layer2_w"]) >= 0.20)

    # --- NFC
    if nf["option"] == "A":
        nrows = []
        for ob in bobs + newlid:
            if ob["name"].startswith("NFC coil"):
                continue
            nrows.append(clearance3d(nf["poly"], nf["z"], ob["poly"], ob["z"]))
            rows.append({"a": "NFC coil A", "b": ob["name"], "kind": ob["kind"], "clearance": nrows[-1]})
        nrows.append(-1.0 if G.poly_dist(nf["poly"], G.circle(0, 0, LIP["R"][0] - 0.3, 180)) < 0 and
                     max(math.hypot(*v) for v in nf["poly"]) > LIP["R"][0] - 0.3 else 9.0)
        if "antenna_notch_dt" in feats:
            nd = feats["antenna_notch_dt"]
            kz = G.dt_box(nd[0] - p["ant_cu_keepout"], nd[1] + p["ant_cu_keepout"], nd[2] - 5.0, nd[3] + p["ant_cu_keepout"])
            nrows.append(G.poly_dist(nf["poly"], kz))
        _gate(gates, "nfc.coil A clear of Lid features / lip / antenna keep-out", min(nrows), ">= 0.30", min(nrows) >= 0.30)

    # --- raster: free areas, packing, verdicts
    rm = None
    try:
        rm = raster_model(p, parts, sup, ms, nf)
    except ImportError:
        rm = None
    packed, failed, budget, verd = [], [], {}, None
    if rm is not None:
        Rr = rm["R"]
        board_area = Rr.area(rm["board"])
        ko_area = Rr.area(rm["ko"])
        steel = [(o["name"], o["poly"]) for o in bobs if o["kind"] == "metal"]
        a2 = [("PCB screw " + s["name"] + " (A2 stainless / brass [D])", s["polys"]["head"]) for s in sup]
        steel += [("MODE switch bracket (steel)", ms["polys"]["housing"]), ("USB-C shell", j1["poly"])]
        packed, failed = pack_parts(p, rm, steel)
        for side in ("top", "bottom"):
            big = sum(G.area(q.get("crt") or q["poly"]) for q in parts if q["side"] == side)
            if side == "top":
                big += sum(G.area(s["polys"]["head"]) for s in sup)
            else:
                big += sum(G.area(s["polys"]["boss_keepout"]) for s in sup)
                big += G.area(ms["polys"]["backstop"])
            small = sum(q["crt"][0] * q["crt"][1] for q in packed if q["side"] == side)
            avail = board_area - ko_area
            free_after = Rr.area(rm["inner"] & ~rm["ko"] & ~rm["occ"][side])
            budget[side] = {"board_mm2": board_area, "antenna_keepout_mm2": ko_area, "available_mm2": avail,
                            "big_and_keepouts_mm2": big, "medium_small_mm2": small, "utilisation": (big + small) / avail,
                            "free_after_packing_mm2": free_after}
        _gate(gates, "area.all medium/small parts packed (indicative)", len(failed), "0", not failed, str(failed))
        for side in ("top", "bottom"):
            u = budget[side]["utilisation"]
            _gate(gates, "area.courtyard utilisation %s" % side, u, "<= 0.75 [D EST: dense limit, 4-layer fab std, 2-sided reflow]", u <= 0.75)
        um = (budget["top"]["utilisation"] + budget["bottom"]["utilisation"]) / 2.0
        budget["mean_utilisation"] = um
        budget["r81_reference"] = "r8.1: ~1290 mm2 of courtyards (U1 without its antenna rule area) on 2990 mm2, one side = 0.43"
        _gate(gates, "area.courtyard utilisation mean of both sides", um, "<= 0.72 [D EST]", um <= 0.72,
              "dense: > 0.65 means routing is NOT proven by this plan")
        if verdicts:
            verd = module_verdicts(p, rm, ms)
    comp = [q for q in packed if q["name"].startswith("U6")]
    if comp and rm is not None:
        dmin = min(d for _, d in comp[0]["distances"])
        cx, cy = comp[0]["xy"]
        comp[0]["distances_a2_screws"] = [(nm, max(0.0, G.poly_dist([(cx, cy), (cx + 1e-3, cy), (cx, cy + 1e-3)], poly))) for nm, poly in a2]
        _gate(gates, "compass.min distance to steel parts / power-path parts", dmin, ">= 5.0 (goal 10)", dmin >= 5.0,
              str(sorted(G.rnd(comp[0]["distances"]), key=lambda r: r[1])[:4]))

    worst = sorted([r for r in rows if r["clearance"] < 1.0], key=lambda r: r["clearance"])
    bad_rows = [r for r in rows if r["clearance"] < 0.30 - 0.005]  # 0.005 = arc polygonization tolerance
    _gate(gates, "clearance.min 3-D part/board/Lid-feature to plastic, metal, wires", min(r["clearance"] for r in rows), ">= 0.30",
          not bad_rows, str(G.rnd([(r["a"], r["b"], r["clearance"]) for r in bad_rows[:5]])))
    ok = all(g["pass"] for g in gates)
    out = {
        "run_id": RUN_ID, "status": "PHASE 1 pure-python packing plan; NOT a Fusion BRep check, NOT a print test",
        "frame": {"units": "mm", "origin": "pendant axis", "z": "+Z toward the Face", "angles": "deg CCW seen from the FRONT, 90 = top loop",
                  "drawer_frame": "x = 0.5 d - 0.86603 t, y = 0.86603 d + 0.5 t", "rear_view": "mirrored (code angle a at viewer angle 180 - a)"},
        "params": G.rnd(p),
        "z": {"board_top": zt, "board_bottom": zb, "board_t": p["board_t"], "lid_face": Z_LID_FACE, "lid_rear": Z_LID_REAR,
              "usb_axis": j1["axis_z"], "mode_axis": ms["axis_z"], "bridge_bed": Z_BRIDGE_BED, "pin_tips": PINS["z_tip"],
              "pocket_top": Z_POCKET_TOP, "lobe_feet": Z_LOBE, "ring_rear": Z_RING_REAR, "face_top": _v("z_stack", "z_face_top"),
              "depth_total": _v("z_stack", "depth_total")},
        "deltas_vs_base": deltas(p, ms, sup, wr, nf),
        "board": {"outline": G.rnd(ol), "area_mm2": A, "z": [zb, zt], "t": p["board_t"], "features": feats,
                  "holes": [{"name": s["name"], "kind": "NPTH", "d": p["npth_d"], "xy": G.rnd(s["xy"]), "head_keepout_d": p["head_keepout_d"],
                             "bottom_keepout_d": s["boss_keepout_d"]} for s in sup]
                           + [{"name": "J1 peg %d" % i, "kind": "NPTH", "d": PARTS["J1"]["peg_hole_d"], "xy": G.rnd(q)} for i, q in enumerate(j1["pegs_xy"])]
                           + [{"name": "SW_MODE %s %d" % (q["kind"], i), "kind": "PTH", "d": q["hole"], "xy": G.rnd(q["xy"])} for i, q in enumerate(ms["pins"])],
                  "edge_parts": {"USB-C J1": {"front_R": j1["front_R"], "deg": 150.0, "axis_z": j1["axis_z"], "pegs_xy": G.rnd(j1["pegs_xy"])},
                                 "MODE": {"contact_row_R": ms["contact_row_R"], "tip_R": ms["tip_R"], "deg": ms["deg"], "axis_z": ms["axis_z"]},
                                 "GNSS antenna": {"deg": 97.0, "keepout": PARTS["W3011"]["keepout"]}}},
        "parts": [{k: (G.rnd(v) if k in ("poly", "crt", "z", "antenna") else v) for k, v in q.items()} for q in parts],
        "packed": [{k: (G.rnd(v) if k in ("poly", "xy", "dt", "distances") else v) for k, v in q.items()} for q in packed],
        "packing_failed": failed,
        "height_zones": height_zones(p),
        "mode_switch": ms, "supports": {"bosses": sup, "triangle": tri}, "usb": j1, "peg_to_pads": {k: v for k, v in pp.items() if k != "pads"},
        "nfc": nf, "gnss": gnss(p), "wires": wr, "light_board": light_board_reservation(p),
        "area_budget": budget, "module_verdicts": verd,
        "clearances_below_1mm": G.rnd(worst), "gates": gates, "ok": ok,
        "n_gates": len(gates), "n_pass": sum(1 for g in gates if g["pass"]),
    }
    out["z_options"] = z_options(p)
    out["option_b"] = option_b(p)
    out["verdicts"] = verdict_summary(out)
    if raise_on_fail and not ok:
        raise AssertionError("IceFinder_v0 plan gates failed: %s" % [g["name"] for g in gates if not g["pass"]])
    return out


def deltas(p, ms, sup, wr, nf):
    return {
        "removed": [
            "XIAO ESP32-S3 mock + its Lid glue pad (150 deg, d 13..28, |t| <= 6, Z -4.10..2.83) [BASE plan.xiao.lid.pad]",
            "XIAO side walls (d 10.93..30.53, |t| 9.05..10.25, Z to 4.83) [BASE plan.xiao.lid.walls]",
            "wired MODE tact button, its Lid cradle (R 27.23..33.71, |s| <= 4.31, Z to 3.41), buttress, wire volume [BASE plan.shell.button24]",
            "base cap U-slot w 6.5 / stop step w 5.0 / boss R 38.5..40.835 at 194.5 (replaced, see added)",
        ],
        "added": [
            "Lid: 3 insert bosses d %.1f to Z %.2f (B2 merged with the MODE backstop rib), insert holes d 3.2 x 4.0" % (p["boss_od"], zplanes(p)["bottom"]),
            "Lid: MODE backstop rib R %.2f..%.2f |s| <= 3.0 Z -4.10..%.2f (gap %.2f to the housing rear)" % (ms["backstop"]["R"][0], ms["backstop"]["R"][1], ms["backstop"]["z"][1], p["mode_backstop_gap"]),
            "Lid: MODE recess R %.2f..%.2f |s| <= %.2f floor Z %.2f (depth %.2f, skin %.2f) = hold-down over the bracket tabs" % (
                ms["lid_recess"]["R"][0], ms["lid_recess"]["R"][1], ms["lid_recess"]["s_half"], ms["lid_recess"]["floor_z"], ms["lid_recess"]["depth"], ms["lid_recess"]["skin"]),
            "Lid: lip cut |s| <= %.2f at 194.5 (base: 3.75)" % ms["lid_lip_cut"]["s_half"],
            "Lid: wire deck over hook columns T- / T+ (d %.2f..%.2f, Z %.2f..%.2f)" % (p["channel_d"][0], p["channel_d"][1], wr["deck"]["z"][0], wr["deck"]["z"][1]),
            "Lid: NFC coil seat option %s (%s)" % (nf["option"], nf["seat"]),
            "Shell: MODE pocket R 33.86..%.2f |s| <= %.2f Z -5.10..%.2f (rear-open), U-slot w %.2f to crown Z %.2f, boss R 38.5..%.2f w %.1f" % (
                ms["shell_pocket"]["R"][1], ms["shell_pocket"]["s_half"], ms["shell_pocket"]["z"][1], ms["u_slot"]["w"], ms["u_slot"]["crown_z"], p["mode_boss_face_R"], p["mode_boss_w"]),
        ],
        "changed": [
            "Lid USB tongue upper block: inner face R 32.71 -> %.2f (the GCT front is flush with the board edge at the base nose R 33.13)" % p["tongue_upper_r_in"],
        ],
        "unchanged": ["shell OD / depth / Face lip / ledge / ring bore / bayonet", "Face, sleeve, bridge, seat 3, diffuser 3 (locked)",
                      "drawer, pocket, rail, tail block, bolt A, spring, hook columns T-, T+, X_f, M-, M+ (X_f not moved: see study)",
                      "pack pose", "power switch 265.6 + cradle", "USB window 150 deg", "base Lid bosses 28/109/179/332", "5 x M2x10 Lid screws"],
    }


# ----------------------------------------------------------------------------------------------
# Z options for the board (i) base datum + Lid recess, (ii) raised board, (iii) 1.2 board
# ----------------------------------------------------------------------------------------------
def z_options(p):
    sk = PARTS["SKHHL"]
    j = PARTS["J1"]
    rows = []
    for label, top, t in (("(i) top 3.93 (base datum), 1.6, Lid recess", Z_BOARD_TOP_DATUM, 1.6),
                          ("(ii) raised +0.30, 1.6", Z_BOARD_TOP_DATUM + 0.30, 1.6),
                          ("(ii) raised +0.60, 1.6", Z_BOARD_TOP_DATUM + 0.60, 1.6),
                          ("(iii) top 3.93, 1.2 board", Z_BOARD_TOP_DATUM, 1.2)):
        zb = top - t
        tabs = zb - sk["h_tabs"]
        floor = tabs - p["mode_holddown_gap"]
        usb_top = top + j["h"]
        rows.append({
            "option": label, "board": [zb, top], "mode_axis_z": zb - sk["axis_h"],
            "switch_tabs_z": tabs, "lid_recess_depth": max(0.0, Z_LID_FACE - floor), "lid_skin": floor - Z_LID_REAR,
            "usb_axis_z": top + j["ch"], "usb_axis_vs_window": top + j["ch"] - USB_OPEN["axis_z"],
            "usb_top_to_window_top": USB_OPEN["window_z"][1] - usb_top, "usb_top_to_ring": Z_RING_REAR - usb_top,
            "board_top_to_lobe_feet": Z_LOBE - top, "top_room_under_bridge": Z_BRIDGE_BED - 0.3 - top,
            "top_room_under_pins": PINS["z_tip"] - 0.3 - top, "top_room_under_socket": SOCKETS["z"][0] - 0.3 - top,
            "screw_head_to_socket": SOCKETS["z"][0] - (top + PARTS["M2_PAN"]["head_h"]),
            "notes": {"(i)": "keeps every base datum (USB window/tongue, lobe feet, top room); costs a 1.02 Lid recess, 0.58 skin",
                      "(ii)": "window top must grow; MIA/MAX room under the bridge shrinks; board overlaps the lobe-foot Z (scallops already clear them)",
                      "(iii)": "SKHHL datasheet: 'use 1.6 mm PCB'; stiffness x0.42; board stack-up/impedance redo"}[label.split()[0]],
        })
    return {"rows": rows, "chosen": "(i)", "why": "only option that keeps the USB window, the Lid tongue and all front datums; the Lid "
                                                  "skin under the local recess stays 0.58 (>= 0.5) and the recess floor IS the hold-down"}


def option_b(p):
    """Full 64.7 disc as an extra layer in front of drawer + pack (comparison only)."""
    zb = max(PACK["z"][1], Z_POCKET_TOP, HOOKS["X_f"]["z_top"]) + 0.30
    zt = zb + 1.6
    h_front = 3.3   # WROOM-1 3.1 + 0.2
    new_bed = zt + h_front + 0.30
    delta = new_bed - Z_BRIDGE_BED
    disc = math.pi * 32.35 ** 2
    scallops = 5 * math.pi * 3.55 ** 2 * 0.5 + 3 * math.pi * (PINS["pad_d"] / 2 + 0.3) ** 2
    return {"board_z": [zb, zt], "front_parts_h": h_front, "delta_depth": delta, "depth_total": _v("z_stack", "depth_total") + delta,
            "disc_area_mm2": disc - scallops, "usb_axis_bottom_mounted": zb - PARTS["J1"]["ch"],
            "mode_axis_bottom_mounted": zb - PARTS["SKHHL"]["axis_h"],
            "fits": "WROOM-1-N16R8 (PCB antenna at a rim notch), MAX-M10S, JST PH, r8.1-like density (~0.25)",
            "costs": "depth 23.10 -> %.2f (+%.1f %%); new longer shell; Lid bosses / sleeve lobes re-based; the locked front parts keep "
                     "their geometry but move +%.2f; pins of SEAT_3 / sockets need holes or clearance in the disc; wires to the board "
                     "still cross nothing (board spans everything)" % (_v("z_stack", "depth_total") + delta, 100 * delta / _v("z_stack", "depth_total"), delta)}


def verdict_summary(P):
    mv = P.get("module_verdicts") or {}
    pp = P["peg_to_pads"]
    return {
        "WROOM-1 (N16R8, PCB antenna)": "REFUTED: needs 25.5 radial vs %.2f available at 150 deg (the only deep slot); no other pose on either side "
                                        "(strict 0, top 0); its 18 x 6.2 antenna keep-out would also cut the D-board in two" % mv.get("radial_room_at_150", {}).get("length", float("nan")),
        "WROOM-1U (N16R8, U.FL)": "CONDITIONAL: only bottom, radial at 150 with the GCT peg holes under the module body (relaxed poses %d, strict 0); "
                                  "+ an external 2.4 GHz antenna with no free place, B1 must move; not chosen" % mv.get("WROOM-1U", {}).get("bottom_relaxed", {}).get("n", 0),
        "MINI-1 (N8, PCB antenna)": "CHOSEN (conditional): bottom, radial at 150, antenna strip over a chord notch; GCT peg holes d0.65 lie in the "
                                    "module's pad-free ring %.2f from the nearest pad; Espressif's >= 15 mm open beyond the non-feed end not met "
                                    "(6.85 to the X_f column) -> reduced range [EST]" % pp["gct_peg_to_pad"],
        "MINI-1U (N8, MHF III)": "FITS STRICTLY (pad field t 11.6..26.2 clears the pegs) but needs an external 2.4 GHz antenna + MHF III cable "
                                 "(no metal-free place for an FPC; a chip antenna would take board edge) -> fallback",
        "USB-C": "GCT USB4110-GF-A required (SMD shell; HRO r8.1 legs/pegs land on the module pads: %.2f)" % pp["hro_leg_or_peg_to_pad"],
        "largest strictly free square on the bottom (pegs avoided)": mv.get("largest_free_square_bottom_strict"),
    }


# ----------------------------------------------------------------------------------------------
# Contract identity (for manifests): sha256 of 00_contract/mechanical_interface.json
# ----------------------------------------------------------------------------------------------
CONTRACT_PATH = os.path.join(FAMILY_DIR, "00_contract", "mechanical_interface.json")


def contract_sha256(path=CONTRACT_PATH):
    import hashlib
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


# ----------------------------------------------------------------------------------------------
# Contract 0.3 (two boards): the plain-number CAD plan written by 00_contract/make_contract.py (make_contract_v03)
# ----------------------------------------------------------------------------------------------
PLAN03_PATH = os.path.join(FAMILY_DIR, "00_contract", "cad_plan_v03.json")


def load_plan_v03(path=PLAN03_PATH, contract_path=CONTRACT_PATH):
    """-> the 0.3 CAD plan dict.  Loud: the plan must be bound to the CURRENT contract (sha256), be version >= 0.3 and have
    all its pure gates passing."""
    import json
    with open(path, encoding="utf-8") as f:
        P3 = json.load(f)
    sha = contract_sha256(contract_path)
    if P3["contract_sha256"] != sha:
        raise ValueError("cad_plan_v03.json is bound to contract %s, the contract on disk is %s: re-run make_contract.py"
                         % (P3["contract_sha256"][:12], sha[:12]))
    if tuple(int(x) for x in P3["contract_version"].split(".")) < (0, 3):
        raise ValueError("contract version %s < 0.3" % P3["contract_version"])
    bad = [g for g in P3["gates"] if not g["ok"]]
    if bad:
        raise ValueError("cad_plan_v03 gates failing: %s" % bad)
    if P3.get("light") is None:
        raise ValueError("cad_plan_v03: light board section pending (%s)" % P3.get("pending"))
    return P3
