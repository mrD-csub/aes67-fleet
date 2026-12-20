#!/usr/bin/env python3
"""Generate the CS2600 clock board schematic (KiCad 9) from the BOM.

Every pin gets a short wire stub ending in a net label or a power symbol, so
connectivity is by name. Usage: gen.py <stock symbols dir> <output dir>
"""
import os, re, sys, uuid as _uuid

SYMDIR, OUT = sys.argv[1], sys.argv[2]
PROJ = "cs2600-clock"
NS = _uuid.UUID("6c1f3b7e-2d4a-4f1e-9a51-cs2600000000".replace("cs", "00"))
_n = [0]
def U():
    _n[0] += 1
    return str(_uuid.uuid5(NS, str(_n[0])))
ROOT = U()

def g(v):  # snap to the 1.27 mm grid, format
    v = round(round(v / 1.27) * 1.27, 4)
    return ("%.4f" % v).rstrip("0").rstrip(".") if v != int(v) else str(int(v))

# ---------------------------------------------------------------- symbols
def extract(lib, name):
    t = open(os.path.join(SYMDIR, lib + ".kicad_sym")).read()
    m = re.search(r'\n\t\(symbol "%s"\n' % re.escape(name), t)
    i = m.start() + 1; d = 0
    for j in range(i, len(t)):
        if t[j] == "(": d += 1
        elif t[j] == ")":
            d -= 1
            if d == 0: return t[i:j + 1]

CS2600_PINS = [  # (number, name, type, side, slot)
    ("1", "VDD", "power_in", "L", 0), ("15", "VDD_OTP", "power_in", "L", 1),
    ("16", "VLDO_OTP/CONFIG6", "power_out", "L", 2),
    ("11", "I2C_ADDR/~{SPI_CS}/CONFIG2", "input", "L", 4), ("13", "I2C_SCL/CONFIG3", "input", "L", 5),
    ("14", "I2C_SDA/CONFIG4", "bidirectional", "L", 6), ("5", "CLK_IN", "input", "L", 7),
    ("10", "XTAL_IN/REF_CLK_IN", "passive", "L", 8), ("9", "XTAL_OUT", "passive", "L", 9),
    ("8", "CLK_OUT", "output", "R", 0), ("7", "BCLK_OUT", "output", "R", 2),
    ("6", "FSYNC_OUT", "output", "R", 4), ("4", "AUX1_OUT", "output", "R", 7),
    ("12", "SPI_SDO/AUX2_OUT/CONFIG5", "bidirectional", "R", 9),
    ("3", "CONFIG1", "input", "B", 0), ("2", "GND", "power_in", "B", 1), ("17", "EP", "power_in", "B", 2),
]
def cs2600_symbol():
    f = '(effects (font (size 1.27 1.27)))'
    h = '(effects (font (size 1.27 1.27)) (hide yes))'
    pins = []
    for num, name, typ, side, slot in CS2600_PINS:
        if side == "L": x, y, a = -27.94, 11.43 - 2.54 * slot, 0
        elif side == "R": x, y, a = 27.94, 11.43 - 2.54 * slot, 180
        else: x, y, a = -5.08 + 5.08 * slot, -26.67, 90
        pins.append('(pin %s line (at %s %s %d) (length 2.54) (name "%s" %s) (number "%s" %s))'
                    % (typ, g(x), g(y), a, name, f, num, f))
    return ('(symbol "%s:CS2600" (pin_names (offset 1.016)) (exclude_from_sim no) (in_bom yes) (on_board yes)\n'
            ' (property "Reference" "U" (at -25.4 16.51 0) (effects (font (size 1.27 1.27)) (justify left)))\n'
            ' (property "Value" "CS2600" (at 17.78 16.51 0) (effects (font (size 1.27 1.27)) (justify left)))\n'
            ' (property "Footprint" "Package_DFN_QFN:QFN-16-1EP_3x3mm_P0.5mm_EP1.7x1.7mm_ThermalVias" (at 0 0 0) %s)\n'
            ' (property "Datasheet" "https://www.cirrus.com/products/cs2600/" (at 0 0 0) %s)\n'
            ' (property "Description" "Clock synthesizer and multiplier, fractional-N PLL + FLL, CLK/BCLK/FSYNC outputs, I2C/SPI, QFN-16 3x3 mm" (at 0 0 0) %s)\n'
            ' (property "ki_keywords" "PLL clock audio synthesizer multiplier jitter" (at 0 0 0) %s)\n'
            ' (symbol "CS2600_0_1" (rectangle (start -25.4 13.97) (end 25.4 -24.13) (stroke (width 0.254) (type default)) (fill (type background))))\n'
            ' (symbol "CS2600_1_1"\n  %s)\n (embedded_fonts no))'
            % (PROJ, h, h, h, h, "\n  ".join(pins)))

STOCK = {  # lib_id -> (lib, name)
    "Device:R": ("Device", "R"), "Device:C": ("Device", "C"),
    "Device:FerriteBead": ("Device", "FerriteBead"), "Device:LED": ("Device", "LED"),
    "Device:Crystal_GND24": ("Device", "Crystal_GND24"),
    "Connector_Generic:Conn_01x10": ("Connector_Generic", "Conn_01x10"),
    "Connector_Generic:Conn_01x06": ("Connector_Generic", "Conn_01x06"),
    "Connector:TestPoint": ("Connector", "TestPoint"),
    "Connector:Conn_Coaxial": ("Connector", "Conn_Coaxial"),
    "power:+3V3": ("power", "+3V3"), "power:GND": ("power", "GND"),
    "power:PWR_FLAG": ("power", "PWR_FLAG"),
}
LIBSYM = {}; PINS = {}
def pins_of(text):
    out = {}
    for m in re.finditer(r'\(pin (\w+) \w+\s*\(at ([-\d.]+) ([-\d.]+) (\d+)\).*?\(number "([^"]*)"', text, re.S):
        out[m.group(5)] = (float(m.group(2)), float(m.group(3)), int(m.group(4)), m.group(1))
    return out
for lid, (lib, name) in STOCK.items():
    t = extract(lib, name)
    t = t.replace('(symbol "%s"' % name, '(symbol "%s"' % lid, 1)
    LIBSYM[lid] = t; PINS[lid] = pins_of(t)
LIBSYM[PROJ + ":CS2600"] = cs2600_symbol(); PINS[PROJ + ":CS2600"] = pins_of(LIBSYM[PROJ + ":CS2600"])

# ---------------------------------------------------------------- items
items = []; pwr = [0]
OUTV = {0: (-1, 0), 90: (0, 1), 180: (1, 0), 270: (0, -1)}  # lib pin angle -> outward (sch x, y)
# power symbol rotation so its glyph points away from the pin
ROT = {"GND": {(0, 1): 0, (-1, 0): 270, (1, 0): 90, (0, -1): 180},
       "+3V3": {(0, -1): 0, (-1, 0): 90, (1, 0): 270, (0, 1): 180}}

def W(x1, y1, x2, y2):
    items.append('(wire (pts (xy %s %s) (xy %s %s)) (stroke (width 0) (type default)) (uuid %s))' % (g(x1), g(y1), g(x2), g(y2), U()))

def place(lid, ref, value, x, y, fp="", props=None, dnp=False, pinmap=None, stub=2.54, hide_val=False, rot=0, vdir=(0, 1), pstub=None):
    """Place a symbol and hang a stub + label/power symbol on each pin (pins only for rot 0)."""
    pr = []
    def P(k, v, dx, dy, hide=False, just="", ang=0):
        e = '(effects (font (size 1.27 1.27))%s%s)' % (" (justify %s)" % just if just else "", " (hide yes)" if hide else "")
        pr.append('(property "%s" "%s" (at %s %s %d) %s)' % (k, v, g(x + dx), g(y + dy), ang, e))
    power = lid.startswith("power:")
    if lid == PROJ + ":CS2600":
        P("Reference", ref, -25.4, -16.51, just="left"); P("Value", value, 17.78, -16.51, just="left")
    elif power:
        P("Reference", ref, 0, 0, hide=True)
        vx, vy = vdir; d = 3.81 if lid == "power:PWR_FLAG" else ((8.89 if lid == "power:+3V3" else 6.35) if vx else 5.08)
        just = {(1, 0): "left", (-1, 0): "right"}.get(vdir, "")
        P("Value", value, vx * d, vy * d, just=just, ang=90 if rot in (90, 270) else 0)
    elif lid in ("Device:R", "Device:C", "Device:FerriteBead"):
        P("Reference", ref, 2.54, -1.27, just="left"); P("Value", value, 2.54, 1.27, just="left", hide=hide_val)
    elif lid.startswith("Connector_Generic"):
        n = 10 if "01x10" in lid else 6
        P("Reference", ref, 0, -2.54 * (n // 2) - 2.54); P("Value", value, 0, 2.54 * (n - n // 2) + 2.54)
    elif lid == "Device:Crystal_GND24":
        P("Reference", ref, 3.81, -6.35, just="left"); P("Value", value, 0, 5.08, hide=True)
    elif lid == "Connector:TestPoint":
        P("Reference", ref, 1.27, -4.064, just="left"); P("Value", value, 1.27, -2.286, just="left", hide=True)
    else:
        P("Reference", ref, 0, -5.08); P("Value", value, 0, 5.08, hide=hide_val)
    P("Footprint", fp, 0, 0, hide=True); P("Datasheet", "~", 0, 0, hide=True)
    for k, v in (props or {}).items(): P(k, v, 0, 0, hide=True)
    pins = "".join('(pin "%s" (uuid %s))' % (n, U()) for n in PINS[lid])
    items.append('(symbol (lib_id "%s") (at %s %s %d) (unit 1) (exclude_from_sim no) (in_bom %s) (on_board yes) (dnp %s) (uuid %s)\n %s\n %s\n (instances (project "%s" (path "/%s" (reference "%s") (unit 1)))))'
                 % (lid, g(x), g(y), rot, "no" if power else "yes", "yes" if dnp else "no", U(), "\n ".join(pr), pins, PROJ, ROOT, ref))
    for num, net in (pinmap or {}).items():
        px, py, a, _ = PINS[lid][num]
        sx, sy = x + px, y - py
        ox, oy = OUTV[a]
        L = pstub if (pstub and net in ("GND", "+3V3")) else stub
        ex, ey = sx + ox * L, sy + oy * L
        W(sx, sy, ex, ey)
        if net in ("GND", "+3V3"): power_sym(net, ex, ey, (ox, oy))
        else: label(net, ex, ey, (ox, oy))

def power_sym(net, x, y, d):
    pwr[0] += 1
    place("power:" + net, "#PWR%02d" % pwr[0], net, x, y, rot=ROT[net][d], vdir=d)

def label(net, x, y, d):
    ang, just = {(1, 0): (0, "left"), (-1, 0): (180, "right"), (0, 1): (270, "right"), (0, -1): (90, "left")}[d]
    items.append('(label "%s" (at %s %s %d) (fields_autoplaced yes) (effects (font (size 1.27 1.27)) (justify %s bottom)) (uuid %s))' % (net, g(x), g(y), ang, just, U()))

def text(s, x, y, size=1.27, bold=False):
    s = s.replace('"', '\\"').replace("\n", "\\n")
    items.append('(text "%s" (exclude_from_sim no) (at %s %s 0) (effects (font (size %s %s)%s) (justify left bottom)) (uuid %s))' % (s, g(x), g(y), size, size, " (bold yes)" if bold else "", U()))

def flag(net, x, y):
    """PWR_FLAG at (x, y), wire 5.08 right, then the net there."""
    pwr[0] += 1
    place("power:PWR_FLAG", "#FLG%02d" % pwr[0], "PWR_FLAG", x, y, vdir=(0, -1))
    W(x, y, x + 5.08, y)
    if net in ("GND", "+3V3"): power_sym(net, x + 5.08, y, (1, 0))
    else: label(net, x + 5.08, y, (1, 0))

R0402 = "Resistor_SMD:R_0402_1005Metric"; C0402 = "Capacitor_SMD:C_0402_1005Metric"; C0603 = "Capacitor_SMD:C_0603_1608Metric"
def R(ref, val, x, y, a, b, mpn, dnp=False): place("Device:R", ref, val, x, y, R0402, {"MPN": mpn}, dnp, {"1": a, "2": b})
def C(ref, val, x, y, a, b, mpn, fp=C0402, dnp=False): place("Device:C", ref, val, x, y, fp, {"MPN": mpn}, dnp, {"1": a, "2": b})
def H(s, x, y): text(s, x, y, 1.524, True)

# ---- CS2600 (centre)
UX, UY = 190.5, 116.84
place(PROJ + ":CS2600", "U1", "CS2600-CN", UX, UY, "Package_DFN_QFN:QFN-16-1EP_3x3mm_P0.5mm_EP1.7x1.7mm_ThermalVias",
      {"MPN": "Cirrus Logic CS2600-CN"}, stub=5.08, pinmap={
    "1": "VDD_CS", "15": "OTP_LDO", "16": "OTP_LDO", "3": "GND", "11": "I2C_ADDR", "13": "SCL", "14": "SDA",
    "5": "CLK_IN", "10": "XTAL_IN", "9": "XTAL_OUT", "8": "MCLK", "7": "BCLK", "6": "FSYNC", "4": "UNLOCK",
    "12": "AUX2", "2": "GND", "17": "GND"})
H("CS2600 clock synthesizer/multiplier", 157.48, 92.71)
text("Software Control Mode (CONFIG1 = GND). I2C address 0x28 (7-bit): I2C_ADDR 0 ohm to GND.\nAUX1 set to PLL-unlock status by register. VDD_OTP tied to VLDO_OTP (OTP Option A, 3.3 V).\nEP (pin 17) to the ground plane with 4 vias.",
     157.48, 165.1)

# ---- power
H("Power: 3.3 V from the Pi header", 20.32, 25.4)
place("Device:FerriteBead", "FB1", "220R@100MHz", 30.48, 40.64, "Inductor_SMD:L_0603_1608Metric", {"MPN": "Murata BLM18PG221SN1D"}, pinmap={"1": "+3V3", "2": "VDD_CS"})
C("C5", "10u", 55.88, 40.64, "VDD_CS", "GND", "Murata GRM188R61A106KE69D", C0603)
C("C4", "1u", 71.12, 40.64, "VDD_CS", "GND", "Murata GRM188R71C105KA12D", C0603)
C("C3", "100n", 86.36, 40.64, "VDD_CS", "GND", "Murata GRM155R71C104KA88D")
C("C6", "100n", 101.6, 40.64, "OTP_LDO", "GND", "Murata GRM155R71C104KA88D", dnp=True)
text("C3, C4 next to U1 pin 1. C6 not fitted (OTP regulator: check DS1346F1 Fig. 2-1).", 20.32, 60.96)
H("Power flags", 121.92, 25.4)
flag("+3V3", 124.46, 33.02); flag("VDD_CS", 124.46, 43.18); flag("GND", 124.46, 53.34)

# ---- crystal
H("Reference crystal 24.576 MHz", 20.32, 78.74)
place("Device:Crystal_GND24", "Y1", "24.576MHz 8pF", 50.8, 96.52, "Crystal:Crystal_SMD_3225-4Pin_3.2x2.5mm",
      {"MPN": "NDK CS14523-24.576M (NX3225SA)"}, pinmap={"1": "XTAL_IN", "3": "XTAL_OUT", "2": "GND", "4": "GND"}, stub=5.08, hide_val=True)
text("24.576 MHz, CL 8 pF", 58.42, 90.17)
C("C1", "15p C0G", 30.48, 114.3, "XTAL_IN", "GND", "Murata GRM1555C1H150JA01D")
C("C2", "15p C0G", 71.12, 114.3, "XTAL_OUT", "GND", "Murata GRM1555C1H150JA01D")
text("Load caps 2 x CL (16 pF) less stray. Keep Y1, C1, C2 tight to U1 pins 9/10.", 20.32, 132.08)

# ---- CLK_IN and address
H("PTP pulse input, I2C address", 20.32, 148.59)
R("R1", "33", 30.48, 162.56, "PULSE", "CLK_IN", "Yageo RC0402FR-0733RL")
R("R7", "100k", 50.8, 162.56, "CLK_IN", "GND", "Yageo RC0402FR-07100KL")
R("R8", "0", 71.12, 162.56, "I2C_ADDR", "GND", "Yageo RC0402JR-070RL")
text("PULSE: GPIO17, 1 kHz, rising edge on each whole ms of PTP time.", 20.32, 180.34)

# ---- I2C pull-ups (not fitted)
H("I2C pull-ups (not fitted: the Pi has 1.8 k)", 20.32, 198.12)
R("R10", "4k7", 30.48, 213.36, "+3V3", "SDA", "Yageo RC0402FR-074K7L", dnp=True)
R("R11", "4k7", 50.8, 213.36, "+3V3", "SCL", "Yageo RC0402FR-074K7L", dnp=True)

# ---- outputs
H("Clock outputs: one 33 ohm source resistor per load, placed at U1", 266.7, 25.4)
for i, (ref, a, b) in enumerate([("R2", "MCLK", "MCK_DAC"), ("R3", "BCLK", "BCK_DAC"), ("R4", "BCLK", "BCK_PI"), ("R5", "FSYNC", "WS_DAC"), ("R6", "FSYNC", "FS_PI")]):
    R(ref, "33", 274.32 + 20.32 * i, 40.64, a, b, "Yageo RC0402FR-0733RL")
place("Connector:Conn_Coaxial", "J3", "U.FL", 398.78, 40.64, "Connector_Coaxial:U.FL_Hirose_U.FL-R-SMT-1_Vertical",
      {"MPN": "Hirose U.FL-R-SMT-1(10)"}, dnp=True, pinmap={"1": "MCK_DAC", "2": "GND"}, stub=5.08)
text("MCLK 24.576 MHz, BCLK 3.072 MHz, FSYNC 48 kHz. J3 not fitted (scope probe on MCK).", 266.7, 60.96)

# ---- status LED
H("Unlock status", 266.7, 78.74)
R("R9", "1k", 274.32, 93.98, "UNLOCK", "LED_A", "Yageo RC0402FR-071KL")
place("Device:LED", "D1", "red", 304.8, 93.98, "LED_SMD:LED_0603_1608Metric", {"MPN": "Lite-On LTST-C191KRKT"},
      pinmap={"2": "LED_A", "1": "GND"}, stub=5.08)
text("Lit when unlocked, if AUX1 is active high (check the register map).", 266.7, 111.76)

# ---- test points
H("Test points", 266.7, 127.0)
for i, net in enumerate(["MCLK", "BCLK", "FSYNC", "CLK_IN", "AUX2"]):
    place("Connector:TestPoint", "TP%d" % (i + 1), net, 274.32 + 20.32 * i, 139.7, "TestPoint:TestPoint_Keystone_5015_Micro_Mini",
          {"MPN": "Keystone 5015"}, pinmap={"1": net})

# ---- connectors
H("J1: to the Pi 40-pin header", 266.7, 165.1)
J1 = {"1": "+3V3", "2": "GND", "3": "SDA", "4": "SCL", "5": "PULSE", "6": "GND", "7": "BCK_PI", "8": "GND", "9": "FS_PI", "10": "UNLOCK"}
place("Connector_Generic:Conn_01x10", "J1", "Pi", 292.1, 185.42, "Connector_PinHeader_2.54mm:PinHeader_1x10_P2.54mm_Vertical",
      {"MPN": "Sullins PRPC040SAAN-RC (cut)"}, pinmap=J1, stub=2.54, pstub=15.24)
text("J1 1 = Pi pin 1 (3V3)\nJ1 2 = Pi pin 6 (GND)\nJ1 3 = Pi pin 3 (GPIO2 SDA)\nJ1 4 = Pi pin 5 (GPIO3 SCL)\nJ1 5 = Pi pin 11 (GPIO17)\nJ1 6 = Pi pin 9 (GND)\nJ1 7 = Pi pin 12 (GPIO18 PCM_CLK)\nJ1 8 = Pi pin 14 (GND)\nJ1 9 = Pi pin 35 (GPIO19 PCM_FS)\nJ1 10 = Pi pin 13 (GPIO27, check free)", 304.8, 177.8)
H("J2: to the PCM5122 board", 266.7, 220.98)
J2 = {"1": "MCK_DAC", "2": "GND", "3": "BCK_DAC", "4": "GND", "5": "WS_DAC", "6": "GND"}
place("Connector_Generic:Conn_01x06", "J2", "DAC", 292.1, 236.22, "Connector_PinHeader_2.54mm:PinHeader_1x06_P2.54mm_Vertical",
      {"MPN": "Sullins PRPC040SAAN-RC (cut)"}, pinmap=J2, stub=2.54, pstub=15.24)
text("DAC pads: MCK, GND, BCK, GND, WSEL, GND", 304.8, 233.68)

# ---------------------------------------------------------------- write
os.makedirs(OUT, exist_ok=True)
title = ('(title_block (title "CS2600 PTP media clock board") (date "2026-12-20") (rev "0.1")\n'
         ' (comment 1 "Draft, not reviewed. See fleet docs/cs2600-clock-board-bom.md"))')
sch = ('(kicad_sch (version 20250114) (generator "eeschema") (generator_version "9.0") (uuid %s) (paper "A3")\n%s\n'
       '(lib_symbols\n%s)\n%s\n(sheet_instances (path "/" (page "1")))\n(embedded_fonts no))\n'
       % (ROOT, title, "\n".join(LIBSYM.values()), "\n".join(items)))
open(os.path.join(OUT, PROJ + ".kicad_sch"), "w").write(sch)
lib = LIBSYM[PROJ + ":CS2600"].replace('(symbol "%s:CS2600"' % PROJ, '(symbol "CS2600"', 1)
open(os.path.join(OUT, PROJ + ".kicad_sym"), "w").write('(kicad_symbol_lib (version 20241209) (generator "kicad_symbol_editor") (generator_version "9.0")\n%s)\n' % lib)
open(os.path.join(OUT, "sym-lib-table"), "w").write('(sym_lib_table (version 7)\n  (lib (name "%s")(type "KiCad")(uri "${KIPRJMOD}/%s.kicad_sym")(options "")(descr "CS2600 symbol"))\n)\n' % (PROJ, PROJ))
open(os.path.join(OUT, PROJ + ".kicad_pro"), "w").write('{\n  "meta": {\n    "filename": "%s.kicad_pro",\n    "version": 3\n  },\n  "sheets": [\n    [\n      "%s",\n      "Root"\n    ]\n  ]\n}\n' % (PROJ, ROOT))
print("symbols:", sum(1 for i in items if i.startswith("(symbol")), "wires:", sum(1 for i in items if i.startswith("(wire")), "labels:", sum(1 for i in items if i.startswith("(label")))
