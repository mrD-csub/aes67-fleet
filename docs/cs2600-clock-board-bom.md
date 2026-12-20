# CS2600 clock board: BOM and vendors

Status: draft, 2026-12-19. Nothing ordered or laid out. Companion to
`media-clock-cs2600-pulse.md` (the design). Pin numbers, I2C address and the
crystal rules come from Cirrus DS1346F1. Prices are single-unit list prices
from distributor search results: check stock and price before ordering.

## What the board does

A small breakout (about 25 x 30 mm) that sits between the node's 40-pin header
and the Adafruit PCM5122 board:

- takes 3.3 V, I2C and the 1 kHz PTP pulse (GPIO17) from the Pi;
- makes 24.576 MHz MCK, 3.072 MHz BCK and 48 kHz WSEL from a CS2600 with its
  own crystal;
- sends MCK/BCK/WSEL to the DAC, and BCK/WSEL back to the Pi (Pi as I2S clock
  consumer);
- brings the CS2600's unlock status out to an LED and a Pi GPIO, so fleetmon
  can report lock.

Pi to DAC data (GPIO21 to DIN), DAC power and the DAC's audio out stay wired as
they are now.

## Circuit decisions (from the datasheet)

| Pin | Name | Connection |
|---|---|---|
| 1 | VDD | 3.3 V through ferrite FB1; 1 uF + 0.1 uF at the pin (datasheet Fig. 2-1), 10 uF bulk |
| 2, pad | GND | Ground plane right under the chip; exposed pad soldered, with vias |
| 3 | CONFIG1 | GND (selects Software Control Mode) |
| 4 | AUX1_OUT | Status output, set to PLL unlock: LED D1 + J1 pin 10 (to a Pi GPIO) |
| 5 | CLK_IN | From GPIO17 through 33 ohm; 100 k pull-down so it never floats |
| 6 | FSYNC_OUT | 48 kHz: 33 ohm to DAC WSEL, separate 33 ohm to Pi GPIO19 |
| 7 | BCLK_OUT | 3.072 MHz: 33 ohm to DAC BCK, separate 33 ohm to Pi GPIO18 |
| 8 | CLK_OUT | 24.576 MHz: 33 ohm to DAC MCK; U.FL footprint (not fitted) for a scope |
| 9, 10 | XTAL_OUT, XTAL_IN | 24.576 MHz crystal, 2 x 15 pF C0G to ground |
| 11 | I2C_ADDR | 0 ohm to GND: I2C address 0x50 write, **0x28 (7-bit)** |
| 12 | SPI_SDO/AUX2_OUT | J1 test pin, not fitted (spare status output) |
| 13, 14 | SCL, SDA | Pi GPIO3, GPIO2. 4.7 k pull-ups footprinted but **not fitted**: the Pi already has 1.8 k pull-ups |
| 15, 16 | VDD_OTP, VLDO_OTP | Shorted with a short, wide trace (datasheet Option A, OTP programming at 3.3 V), so OTP can hold the boot config later |

**Crystal.** NDK NX3225SA 24.576 MHz, CL 8 pF, ESR 50 ohm. The datasheet names
this family as compatible. Load caps: datasheet says 2 x CL = 16 pF each; use
15 pF to allow for board stray. Gain margin with this crystal is about 60
(datasheet needs >5; 26 mS transconductance at 3.3 V, C0 about 1.5 pF assumed).
A 24.576 MHz crystal (not 12.288) keeps the crystal in the 48 kHz family, so
Synthesizer Mode at boot gives exactly 48 kHz before the pulses lock. Its
+-15 ppm accuracy only matters at boot and in holdover; once locked, PTP sets the
frequency.

**Output wiring.** One output feeds two loads (DAC and Pi) through a separate
33 ohm resistor per load, placed next to the CS2600. Keep each lead short (under
about 10 cm) with a ground wire beside it; the connector pin order below
interleaves grounds. If edges ring on the bench, fit a buffer (74LVC2G34) in v2.

## Footprint (CS2600 QFN-16)

From DS1346F1 Figure 10-1, page 67. All dimensions in mm, min / nom / max.

| Dimension | Symbol | Min | Nom | Max |
|---|---|---|---|---|
| Body size | D x E | | 3.00 x 3.00 (basic) | |
| Lead pitch | e | | 0.50 (basic) | |
| Lead width | b | 0.20 | 0.25 | 0.30 |
| Lead length | L | 0.30 | 0.40 | 0.50 |
| Exposed pad | J x K | 1.60 | 1.70 | 1.80 |
| Total thickness | A | 0.70 | 0.75 | 0.80 |
| Stand-off | A1 | 0 | 0.035 | 0.05 |

- 4 leads per side; pin 1 is marked by a dot on top and a chamfered corner
  on the exposed pad. Pins run counter-clockwise from the top view: 1-4 down
  the left, 5-8 along the bottom, 9-12 up the right, 13-16 along the top.
- Step-cut ("half-cut") leads: the solder fillet shows on the package side,
  so joints can be inspected by eye.
- **The datasheet gives no recommended land pattern.** Use KiCad's
  `Package_DFN_QFN:QFN-16-1EP_3x3mm_P0.5mm_EP1.7x1.7mm_ThermalVias`
  (checked against Figure 10-1 on 12-19, below).
- **Pad clearance on the package:** at nominal sizes the gap between a lead's
  inner end and the exposed pad is 0.25 mm; at worst case (L max, pad max) it
  is only 0.10 mm. Keep the exposed-pad land at 1.7 mm. Don't enlarge it.

**KiCad footprint check** (library master, fetched 12-19; all mm, measured
from the package centre)

| Item | KiCad footprint | Package (Fig. 10-1) | Result |
|---|---|---|---|
| Pin numbering | 1-4 down the left, 5-8 bottom, 9-12 right, 13-16 top; pin 1 top-left | Same, from the top view | Matches |
| Pitch | 0.50 | 0.50 | Matches |
| Lead pad width | 0.25 | Lead 0.20-0.30 | Matches nominal; leaves a 0.25 gap between pads |
| Lead pad span | 1.05 to 1.875 (0.825 long) | Lead 1.00-1.20 to 1.50 (body edge) | Covers the lead at every tolerance; 0.375 toe outside the body for the fillet on the step-cut leads |
| Lead pad to centre pad | 0.20 copper gap | | Fine for any fab (JLCPCB minimum 0.1) |
| Centre pad copper | 1.70 x 1.70, square | 1.60-1.80, pin-1 corner chamfered | Matches nominal; square copper under a chamfered pad is normal |
| Centre pad paste | 4 windows of 0.69 x 0.69, about 66% coverage | | Good (usual target 50-80%) |
| Vias (ThermalVias variant) | 4 x 0.2 mm drill, 0.5 mm pad, at +-0.6 | | They sit inside the paste windows |
| Courtyard | +-2.13 | | Fine |

**Verdict:** the footprint matches the drawing. One thing to handle: the
thermal-via variant puts its 4 vias inside the paste windows, so solder will
run down them unless the fab fills and caps them (via-in-pad; an extra-cost
option on 4-layer boards at most fabs). Alternative if capping costs too much:
the plain footprint (`..._EP1.7x1.7mm`, no vias), with the centre pad tied to
pin 2 (GND, next to it) by a short trace, and ground vias just outside the
package. That's enough for a 4 mA chip, but the direct vias give a shorter
ground return, which is better for clock jitter.

## Connectors

**J1, to the Pi header (1x10, 0.1")**

| J1 | Signal | Pi header pin |
|---|---|---|
| 1 | 3V3 | 1 |
| 2 | GND | 6 |
| 3 | SDA | 3 (GPIO2) |
| 4 | SCL | 5 (GPIO3) |
| 5 | PULSE in | 11 (GPIO17) |
| 6 | GND | 9 |
| 7 | BCLK out | 12 (GPIO18, PCM_CLK) |
| 8 | GND | 14 |
| 9 | FSYNC out | 35 (GPIO19, PCM_FS) |
| 10 | UNLOCK out | 13 (GPIO27): check it is free on every node |

**J2, to the PCM5122 board (1x6, 0.1")**

| J2 | Signal | DAC pad |
|---|---|---|
| 1 | MCK | MCK |
| 2 | GND | GND |
| 3 | BCK | BCK |
| 4 | GND | GND |
| 5 | WSEL | WSEL |
| 6 | GND | GND |

## BOM (one board)

| Ref | Qty | Part | Manufacturer P/N | Package | Est. unit $ |
|---|---|---|---|---|---|
| U1 | 1 | CS2600 clock synthesizer/multiplier, commercial | Cirrus Logic **CS2600-CN** (tray) | QFN-16, 3 x 3 mm, EP 1.7 mm | 9.28 (DigiKey, qty 1) |
| Y1 | 1 | Crystal 24.576 MHz, 8 pF, +-15 ppm, 50 ohm | NDK **CS14523-24.576M** (was NX3225SA-24.576MHz-STD-CSR-1) | 3.2 x 2.5 mm | ~1 |
| C1, C2 | 2 | 15 pF C0G 50 V | Murata GRM1555C1H150JA01D | 0402 | 0.10 |
| C3 | 1 | 0.1 uF X7R 16 V | Murata GRM155R71C104KA88D | 0402 | 0.10 |
| C4 | 1 | 1 uF X7R 16 V | Murata GRM188R71C105KA12D | 0603 | 0.10 |
| C5 | 1 | 10 uF X5R 10 V | Murata GRM188R61A106KE69D | 0603 | 0.15 |
| FB1 | 1 | Ferrite bead 220 ohm @ 100 MHz | Murata BLM18PG221SN1D | 0603 | 0.10 |
| R1-R6 | 6 | 33 ohm 1% (CLK_IN, MCK, 2x BCK, 2x FSYNC) | Yageo RC0402FR-0733RL | 0402 | 0.02 |
| R7 | 1 | 100 k 1% (CLK_IN pull-down) | Yageo RC0402FR-07100KL | 0402 | 0.02 |
| R8 | 1 | 0 ohm (I2C_ADDR to GND, address 0x28) | Yageo RC0402JR-070RL | 0402 | 0.02 |
| R9 | 1 | 1 k (LED) | Yageo RC0402FR-071KL | 0402 | 0.02 |
| R10, R11 | 2 | 4.7 k I2C pull-ups, **not fitted** | Yageo RC0402FR-074K7L | 0402 | (0) |
| D1 | 1 | LED red, "UNLOCK" | Lite-On LTST-C191KRKT | 0603 | 0.30 |
| J1 | 1 | Header 1x10 male, 0.1" (cut from 1x40) | Sullins PRPC040SAAN-RC | THT | 0.30 |
| J2 | 1 | Header 1x6 male, 0.1" (cut from 1x40) | Sullins PRPC040SAAN-RC | THT | (same strip) |
| J3 | 1 | U.FL on CLK_OUT, **not fitted** | Hirose U.FL-R-SMT-1(10) | SMT | (0) |
| TP1-TP4 | 4 | Test points: CLK_OUT, BCLK, FSYNC, CLK_IN | Keystone 5015 | SMT | 0.40 |
| PCB | 1 | 4-layer, 1.6 mm, ENIG, about 25 x 30 mm | (fab, below) | | 1-3 |

**Parts per board: about $14-15** (fitted parts plus PCB), before assembly
and shipping. The CS2600 is about two thirds of it.

**Order quantities for the fleet.** Six nodes (A, bCM, C, D, E, F) plus a bench
board and spares: build **10 boards**. Buy 12 CS2600 and 12 crystals (rework
spares); buy passives in 50s or 100s (cheaper than 10s at most distributors).
Rough total: parts about $150, PCBs about $20-40, plus assembly (below).

Also needed per node, not on this board: about 8 female-female jumper wires
(the current Dupont style), or two small ribbon cables made to length.

## Vendors

**Chips and parts**

| Vendor | Use for | Notes |
|---|---|---|
| DigiKey | Everything on the BOM | CS2600-CN in stock (about 450 shown), $9.28 at 1, $5.51 at 1,470. Main source. |
| Mouser | Second source for all parts | Carries Cirrus; check CS2600-CN stock there if DigiKey runs short. |
| Avnet | Not for this order | Lists CS2600-CNR (tape and reel) at 5,000 minimum and 126-week lead time. |

Order **CS2600-CN** (tray, sold singly). Not -CNR (reel), and not -DN/-DNR (the
automotive grade, fine but not needed).

**PCB fabrication and assembly**

| Vendor | Good for | Notes |
|---|---|---|
| JLCPCB | Cheapest 4-layer boards and assembly | CS2600 is unlikely to be in their parts library: use their global sourcing, or send the chips in (consigned parts). |
| PCBWay | Turnkey assembly | Will buy parts from DigiKey/Mouser for you; simplest one-order route for a QFN plus crystal. |
| OSH Park | US-made bare boards, hand assembly | 4-layer service, ENIG, slower; order a stencil from OSH Stencils. |
| Aisler | EU-made boards and stencils | Option if ordering from Europe. |

**Assembly route.** The QFN's exposed pad has to be soldered, which rules out a
plain iron. Either have the fab assemble the boards (recommended for 10), or
hand-build with a stainless stencil, solder paste (for example Chip Quik
SMD291AX10T5) and a hot plate or hot air.

## Before ordering

- **CS2600 footprint:** checked 12-19 against the Section 10 drawing (see
  "Footprint" below). Standard 3 x 3 mm QFN-16 with a 1.7 mm pad.
- **VDD_OTP/VLDO_OTP:** confirm from Fig. 2-1 whether the OTP regulator needs
  its own capacitor; add a not-fitted 0.1 uF footprint to be safe.
- **AUX1 polarity:** confirm the unlock output is active-high (then the LED
  lights when unlocked), and its drive level, in the register map.
- **GPIO27** free on every node (J1 pin 10).
- **Phase alignment:** the datasheet says the CS2600 restores phase by
  stretching one FSYNC period. With the Pi as clock consumer that could cost a
  glitch: check when it triggers, or disable the automatic trigger after lock.
- **One board first.** Order the PCBs and parts for 10, but have one board
  assembled and through bench-plan steps 2-4 before assembling the rest.

## Sources

- Cirrus Logic CS2600 datasheet DS1346F1 (pins, Figs. 2-1/2-2, Tables 3-1,
  3-4, 4-5, 12-1; crystal selection 5.1).
- DigiKey CS2600-CN: https://www.digikey.com.mx/en/products/detail/cirrus-logic-inc/CS2600-CN/26858318
- Avnet CS2600-CNR: https://www.avnet.com/americas/product/cirrus-logic/cs2600-cnr/evolve-119944008/
- DigiKey NDK CS14523-24.576M: https://www.digikey.ca/en/products/detail/ndk-nihon-dempa-kogyo-co-ltd/CS14523-24-576M/1128835
- NDK NX3225SA standard spec: https://mm.digikey.com/Volume0/opasdata/d220001/medias/docus/5736/STD-CSR-1.pdf
- Adafruit PCM5122 guide (MCK optional, pads): https://learn.adafruit.com/adafruit-pcm5122-i2s-dac?view=all
