"""
example_full_walkthrough.py
============================
End-to-end demonstration of every psall functionality, using the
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

If you don't have these JSON files yet, see STEP 0 below — it shows
how to generate them from your existing Python case/market objects,
and also how raw_parser fits in if you're starting from a PSS/E .raw
file instead of hand-built Python objects.
"""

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


# =============================================================================
# STEP 0 — WHERE DO case20bus.json / market20bus.json COME FROM?
# =============================================================================
#
# You have three input paths into psall, depending on what you start with:
#
#   (1) PSS/E .raw file           → RawParser.load()        → PowerSystemCase
#                                  → case_to_json_file()     → case.json
#
#   (2) Hand-built Python objects → case_to_json_file()      → case.json
#       (Bus/Branch/PowerSystemCase, like your case20bus.py)
#
#   (3) Existing case.json        → nothing to do, just point psall at it
#
# Market participants always go through market_serializer, since there
# is no PSS/E equivalent for offer curves / demand bids — these are a
# psall-specific concept.
#
# All three serializer/parser modules ship with the installed package
# and are fully public — see the module docstring above for the
# packaging answer.

hdr("STEP 0 — GENERATING case.json AND market.json (run once)")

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


# =============================================================================
# PART A — PROGRAMMATIC API
# =============================================================================

hdr("PART A — PROGRAMMATIC API (import runners directly)")

from psall.logging.logger import configure

# ── A.1 — DCPF ───────────────────────────────────────────────────────────────

hdr("A.1 — DC Power Flow", width=60)

from psall.runners import DCPFRunner

log = configure(verbose=True)   # global default logger for this run

dcpf = DCPFRunner(CASE_PATH, logger=log)
dcpf.load()
dcpf_result = dcpf.run(show_plot=False)   # set True to open interactive network plot
print(f"\n  → dcpf_result keys: {list(dcpf_result.keys())}")


# ── A.2 — DCOPF (quadratic gen cost) ─────────────────────────────────────────

hdr("A.2 — DC Optimal Power Flow", width=60)

from psall.runners import DCOPFRunner

dcopf = DCOPFRunner(CASE_PATH, logger=log)
dcopf.load()
dcopf_result = dcopf.run(show_plot=False)
print(f"\n  → dcopf_result keys: {list(dcopf_result.keys())}")
print(f"  → LMP at bus 1: ${dcopf_result['lmps'].get(1, 0.0):.4f}/MWh")


# ── A.3 — SCED (quadratic gen cost) ──────────────────────────────────────────

hdr("A.3 — Security-Constrained Economic Dispatch (quadratic)", width=60)

from psall.runners import SCEDRunner

sced = SCEDRunner(CASE_PATH, logger=log)
sced.load()
sced_result = sced.run(show_plot=False)
print(f"\n  → sced_result keys: {list(sced_result.keys())}")


# ── A.4 — SCED-Econ (offer curves / demand bids) ─────────────────────────────

hdr("A.4 — SCED-Econ (offer / bid curves)", width=60)

from psall.runners import SCEDEconRunner

sced_econ = SCEDEconRunner(CASE_PATH, MARKET_PATH, logger=log)
sced_econ.load()
sced_econ_result = sced_econ.run(n1_security=False)
print(f"\n  → sced_econ_result keys: {list(sced_econ_result.keys())}")
print(f"  → Congestion rent: ${sced_econ_result['congestion_rent']:,.2f}/h")

# Optional: re-run with N-1 security
hdr("A.4b — SCED-Econ with N-1 security", width=60)
sced_econ_n1 = SCEDEconRunner(CASE_PATH, MARKET_PATH, logger=log)
sced_econ_n1.load()
try:
    sced_econ_n1_result = sced_econ_n1.run(n1_security=True)
    print(f"\n  → N-1 congestion rent: ${sced_econ_n1_result['congestion_rent']:,.2f}/h")
except RuntimeError as e:
    print(f"\n  N-1 solve failed: {e}")
    print("  (This can happen if thermal limits are too tight for N-1 feasibility.)")


# ── A.5 — Small Signal Stability ─────────────────────────────────────────────

hdr("A.5 — Small Signal Stability Analysis", width=60)

from psall.runners import SSMRunner

ssm_runner = SSMRunner(CASE_PATH, logger=log)
ssm_runner.load()

# Static plots (matplotlib) — uncomment to actually open figures
ssm_result = ssm_runner.run(
    run_time_domain=True,
    disturbance_pu=0.05,
    t_end=20.0,
    show_plot=False,        # set True for matplotlib figures
    interactive=False,      # set True (with show_plot=True) for D3 browser view
    save_plots=False,       # set True to save figures to gplots/
)
print(f"\n  → System stable: {ssm_result['stable']}")
print(f"  → Number of eigenvalues: {len(ssm_result['eigvals'])}")

# To see the interactive D3 browser view with zoom/pan, uncomment:
#
#     ssm_runner2 = SSMRunner(CASE_PATH, logger=log)
#     ssm_runner2.load()
#     ssm_runner2.run(
#         show_plot=True,
#         interactive=True,
#         block_on_interactive=True,   # keeps process alive until Ctrl-C
#     )


# ── A.6 — JSON output / round-trip ───────────────────────────────────────────

hdr("A.6 — Writing results to JSON", width=60)

import json

def strip_non_serializable(d):
    return {
        k: v for k, v in d.items()
        if isinstance(v, (str, int, float, bool, list, dict, type(None)))
    }

all_results = {
    "dcpf"     : strip_non_serializable(dcpf_result),
    "dcopf"    : strip_non_serializable(dcopf_result),
    "sced"     : strip_non_serializable(sced_result),
    "sced_econ": strip_non_serializable(sced_econ_result),
    "ssm"      : strip_non_serializable(ssm_result),
}

output_path = os.path.join(OUTPUT_DIR, "all_results.json")
with open(output_path, "w") as fh:
    json.dump(all_results, fh, indent=2, default=str)
print(f"\n  Results written to: {output_path}")


# =============================================================================
# PART B — TERMINAL CLI  (copy-paste these into your shell)
# =============================================================================

hdr("PART B — TERMINAL CLI EQUIVALENTS")

print("""
  All of PART A above can also be run directly from the terminal once
  the package is installed (`pip install -e .` from the package root).
  Every call below produces identical output to its PART A counterpart.

  # ── Basic solver runs ──────────────────────────────────────────────
  psall run --case cases/case20bus/case20bus.json --solver dcpf
  psall run --case cases/case20bus/case20bus.json --solver dcopf
  psall run --case cases/case20bus/case20bus.json --solver sced

  psall run --case cases/case20bus/case20bus.json \\
            --market cases/case20bus/market20bus.json \\
            --solver sced_econ

  psall run --case cases/case20bus/case20bus.json \\
            --market cases/case20bus/market20bus.json \\
            --solver sced_econ --n1

  psall run --case cases/case20bus/case20bus.json --solver ssm

  # ── Run everything at once ─────────────────────────────────────────
  psall run --case cases/case20bus/case20bus.json \\
            --market cases/case20bus/market20bus.json \\
            --solver all

  # ── Plotting ────────────────────────────────────────────────────────
  psall run --case cases/case20bus/case20bus.json --solver dcpf --plot
  psall run --case cases/case20bus/case20bus.json --solver ssm  --plot
  psall run --case cases/case20bus/case20bus.json --solver ssm  --plot --interactive
  psall run --case cases/case20bus/case20bus.json --solver ssm  --plot --save-plots

  # ── Verbosity control ──────────────────────────────────────────────
  psall run --case cases/case20bus/case20bus.json --solver dcpf --quiet
  psall run --case cases/case20bus/case20bus.json --solver dcpf --log warning
  psall run --case cases/case20bus/case20bus.json \\
            --market cases/case20bus/market20bus.json \\
            --solver sced_econ --verbose-solver --quiet-market

  # ── Save results to JSON ───────────────────────────────────────────
  psall run --case cases/case20bus/case20bus.json --solver dcopf \\
            --output outputs/dcopf_result.json

  # ── Info ────────────────────────────────────────────────────────────
  psall info
""")

hdr("WALKTHROUGH COMPLETE")
print(f"""
  Summary:
    DCPF      : solved, {dcpf.case.bus_count()} buses
    DCOPF     : solved, LMP spread computed
    SCED      : solved (quadratic cost)
    SCED-Econ : solved (offer/bid curves), congestion rent = ${sced_econ_result['congestion_rent']:,.2f}/h
    SSM       : stable = {ssm_result['stable']}

  Results JSON : {output_path}

  Next steps:
    - Try --plot --interactive on the ssm solver to see the D3 browser view
    - Try raw_parser.RawParser.load() with your own .raw file (see STEP 0)
    - Build your own market scenarios with market_serializer
""")