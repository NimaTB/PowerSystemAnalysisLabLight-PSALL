"""
End-to-end demonstration of psall functionality, using the
20-bus case + market JSON files as input.

This script shows TWO ways to use psall:

    PART A — Programmatic API  (import runners directly in Python)
             Use this inside Jupyter, your own scripts, or other tools.

    PART B — Terminal CLI      (the `psall` command, shown as comments
             you can copy-paste into your shell)
             Use this for quick one-off runs or CI pipelines.

Both paths call the exact same underlying runner classes — there is
no behavioural difference between them. The CLI is just a thin
argparse wrapper around what PART A does explicitly.

Prerequisites
-------------
    pip install -e .            (from your package root, once)
    cases/case20bus.json        (from case_serializer.case_to_json_file)
    cases/market20bus.json      (from market_serializer.participants_to_json_file)
"""

"""
Inputs:
============================================================================
psall have three input paths:
 (1) PSS/E .raw file           → RawParser.load()        → PowerSystemCase
                               → case_to_json_file()     → case.json
Reads the following record sections and maps them directly onto Bus, Branch, and PowerSystemCase objects:

    Section 0  — Case identification (header)
    Section 1  — Bus data
    Section 2  — Load data
    Section 3  — Fixed shunt data      (skipped — populate Bus.gs/bs if needed)
    Section 4  — Generator data
    Section 5  — Branch data
    Section 6  — Transformer data      (2-winding only; 3-winding raises NotImplementedError)
Usage
-----
    from raw_parser import RawParser

    case = RawParser.load("case.raw")
    case.summary()

 (2) Hand-built Python objects using Bus/Branch/PowerSystemCase → case_to_json_file()  → case.json

 (3) Existing case.json        → nothing to do, just point psall at it
 
 
Market Particpants: 
--------------
# Market participants always go through market_serializer, since there
# is no PSS/E equivalent for offer curves / demand bids — these are a
# psall-specific concept.
#
# All three serializer/parser modules ship with the installed package
# and are fully public — see the module docstring above for the
# packaging answer.

"""
from core_power_system.utils.raw_parser import RawParser
case = RawParser.load(r"path-to-the-raw-file")

import os

CASE_PATH   = "cases/case20bus/case20bus.json"
MARKET_PATH = "cases/case20bus/market20bus.json"
OUTPUT_DIR  = "outputs"

os.makedirs(OUTPUT_DIR, exist_ok=True)


def hdr(title, width=70):
    print()
    print("█" * width)
    print(f"  {title}")
    print("█" * width)


hdr("GENERATING case.json AND market.json (run once)")

if not (os.path.exists(CASE_PATH) and os.path.exists(MARKET_PATH)):

    print("\n  Case/market JSON files not found — generating them now.")
    print("  (Skip this block once the files exist on disk.)\n")

    # ---- Path 1: from a PSS/E .raw file ------------------------------------
    #
    #     from software.core_power_system.utils.raw_parser import RawParser
    #     from software.core_power_system.utils.case_serializer import (
    #         case_to_json_file, validate_roundtrip,
    #     )
    #
    #     case = RawParser.load("cases/oahu.raw")
    #     RawParser.validate(case)
    #     case_to_json_file(case, CASE_PATH)
    #     validate_roundtrip(case)

    # ---- Path 2: from hand-built Python objects ----------------------------
    from cases.case20bus import case
    from core_power_system.utils.case_serializer import (
        case_to_json_file,
        validate_roundtrip,
    )

    case.validate()
    case_to_json_file(case, CASE_PATH)
    validate_roundtrip(case)

    # ---- Market participants (always from Python objects → JSON) ----------
    from core_power_system.market.participants.generator_company import (
        GeneratorCompany,
    )
    from core_power_system.market.participants.load_serving_entity import (
        LoadServingEntity,
    )
    from core_power_system.utils.market_serializer import (
        snapshot_to_json_file,
        validate_roundtrip as validate_market_roundtrip,
    )

    def make_bid(pd_mw, hi, lo):
        return [(round(pd_mw * 0.70, 1), hi), (round(pd_mw * 0.30, 1), lo)]

    PD = 50.0

    genco_nw = GeneratorCompany("GEN-NW", "GenCo-NorthWest")
    genco_nw.add_generator(1); genco_nw.add_generator(5)
    genco_nw.set_offer_curve(1, [(120.0, 18.0), (120.0, 28.0), (80.0, 42.0)])
    genco_nw.set_offer_curve(5, [(120.0, 20.0), (120.0, 30.0), (80.0, 45.0)])

    genco_ne = GeneratorCompany("GEN-NE", "GenCo-NorthEast")
    genco_ne.add_generator(9)
    genco_ne.set_offer_curve(9, [(130.0, 25.0), (130.0, 38.0), (60.0, 55.0)])

    genco_sw = GeneratorCompany("GEN-SW", "GenCo-SouthWest")
    genco_sw.add_generator(14)
    genco_sw.set_offer_curve(14, [(130.0, 27.0), (130.0, 40.0), (60.0, 58.0)])

    genco_se = GeneratorCompany("GEN-SE", "GenCo-SouthEast")
    genco_se.add_generator(17)
    genco_se.set_offer_curve(17, [(120.0, 32.0), (120.0, 48.0), (80.0, 65.0)])

    lse_a = LoadServingEntity("LSE-A", "LSE-ZoneA")
    for bid, pd, hi, lo in [(2, PD, 80, 35), (3, PD, 75, 30), (4, 80, 85, 40)]:
        lse_a.add_load_bus(bid); lse_a.set_bid(bid, make_bid(pd, hi, lo))

    lse_b = LoadServingEntity("LSE-B", "LSE-ZoneB")
    for bid, pd, hi, lo in [(6, PD, 78, 32), (7, PD, 72, 28),
                              (8, PD, 76, 33), (10, 80, 82, 36)]:
        lse_b.add_load_bus(bid); lse_b.set_bid(bid, make_bid(pd, hi, lo))

    lse_c = LoadServingEntity("LSE-C", "LSE-ZoneC")
    for bid, pd, hi, lo in [(11, PD, 77, 31), (12, PD, 73, 29),
                              (13, PD, 79, 34), (15, 80, 83, 37)]:
        lse_c.add_load_bus(bid); lse_c.set_bid(bid, make_bid(pd, hi, lo))

    lse_d = LoadServingEntity("LSE-D", "LSE-ZoneD")
    for bid, pd, hi, lo in [(16, PD, 74, 30), (18, 80, 81, 35),
                              (19, 80, 84, 38), (20, PD, 70, 27)]:
        lse_d.add_load_bus(bid); lse_d.set_bid(bid, make_bid(pd, hi, lo))

    snapshot_to_json_file(
        all_gencos=[genco_nw, genco_ne, genco_sw, genco_se],
        all_lses=[lse_a, lse_b, lse_c, lse_d],
        path=MARKET_PATH,
        description="20-Bus market snapshot — auto-generated by example script",
    )

    print(f"\n  Generated: {CASE_PATH}")
    print(f"  Generated: {MARKET_PATH}")

else:
    print(f"\n  Found existing {CASE_PATH} and {MARKET_PATH} — skipping generation.")