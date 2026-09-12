"""
test_raw_parser.py

Example usage + correctness checks for RawParser, focused on the new
three-winding transformer support.

Part 1 loads the real Hawaii40 case end-to-end (all sections, 2-winding
transformers only) and runs the built-in validation report.

Part 2 builds a small synthetic v33 snippet containing one 3-winding
transformer (Hawaii40 doesn't have any) and checks:
    - a star-point bus was created
    - three legs (branches) were added, one per winding
    - the delta -> star impedance conversion is numerically correct,
      i.e. Z12 = Z1 + Z2, Z23 = Z2 + Z3, Z31 = Z3 + Z1 (after both
      sides are put on the same MVA base)
    - out-of-service 3-winding units are skipped
    - the resulting case still passes RawParser.validate()
"""

from core_power_system.utils.raw_parser import RawParser


# ===========================================================================
# PART 1 — REAL CASE, END TO END
# ===========================================================================

def example_load_real_case():
    print("\n" + "#" * 70)
    print("# PART 1 — real case")
    print("#" * 70)

    case = RawParser.load(r"../cases/IEEE 118 Bus.RAW")

    case.summary()
    ok = RawParser.validate(case)
    assert ok, "Hawaii40 case failed validation"

    # A couple of solver-facing sanity checks — these are the kinds of
    # things you'd normally do right after loading a case.
    Y = case.build_ybus()
    assert Y.shape == (case.n, case.n)
    print(f"Ybus built OK: shape={Y.shape}, "
          f"nnz off-diag ~ {int((abs(Y) > 1e-9).sum() - case.n)}")

    slack = case.slack_bus()
    print(f"Slack bus: {slack.bus_id} ({slack.name})")

    return case


# ===========================================================================
# PART 2 — SYNTHETIC 3-WINDING TRANSFORMER
# ===========================================================================

_SYNTHETIC_RAW = """0,    100.00, 33, 0, 0, 60.00       / synthetic 3-winding test case


    1,'BUS-1       ', 138.0000,3,   1,   1,   1,1.00000000,   0.000000, 1.10000, 0.90000, 1.10000, 0.90000
    2,'BUS-2       ',  69.0000,1,   1,   1,   1,1.00000000,   0.000000, 1.10000, 0.90000, 1.10000, 0.90000
    3,'BUS-3       ',  13.8000,1,   1,   1,   1,1.00000000,   0.000000, 1.10000, 0.90000, 1.10000, 0.90000
    4,'BUS-4       ',  13.8000,1,   1,   1,   1,1.00000000,   0.000000, 1.10000, 0.90000, 1.10000, 0.90000
0 / END OF BUS DATA, BEGIN LOAD DATA
    2,'1 ',1,   1,   1,  10.00,   5.00,   0.00,   0.00,   0.00,   0.00,1,1.0000,0
0 / END OF LOAD DATA, BEGIN FIXED SHUNT DATA
0 / END OF FIXED SHUNT DATA, BEGIN GENERATOR DATA
    1,'1 ',  50.000,   0.000, 999.00,-999.00,1.00000,     0, 100.00,0.00000E+0,2.00000E-1,0.00000E+0,0.00000E+0,1.00000,     1,   100.0,  200.00,    0.00,1,   100.0,1,1.0000
0 / END OF GENERATOR DATA, BEGIN BRANCH DATA
0 / END OF BRANCH DATA, BEGIN TRANSFORMER DATA
     1,     2,     3,'1 ',1,1,1,0.00000E-1,0.00000E-1,2,'T-1-2-3     ', 1,   1,1.0000,   0,1.0000,   0,1.0000,   0,1.0000,'            '
0.0010,0.0500, 100.00,0.0012,0.0600, 100.00,0.0008,0.0450, 100.00,1.00000,   0.000
1.000000,138.000,   0.000, 100.00, 100.00, 100.00, 0,     0,1.500000,0.510000,1.500000,0.510000, 33, 0, 0.00000, 0.00000,  0.000
1.000000, 69.000,   0.000, 100.00, 100.00, 100.00, 0,     0,1.500000,0.510000,1.500000,0.510000, 33, 0, 0.00000, 0.00000,  0.000
1.000000, 13.800,   0.000, 100.00, 100.00, 100.00, 0,     0,1.500000,0.510000,1.500000,0.510000, 33, 0, 0.00000, 0.00000,  0.000
     2,     3,     4,'1 ',1,1,1,0.00000E-1,0.00000E-1,2,'T-OUT       ', 0,   1,1.0000,   0,1.0000,   0,1.0000,   0,1.0000,'            '
0.0010,0.0500, 100.00,0.0012,0.0600, 100.00,0.0008,0.0450, 100.00,1.00000,   0.000
1.000000, 69.000,   0.000, 100.00, 100.00, 100.00, 0,     0,1.500000,0.510000,1.500000,0.510000, 33, 0, 0.00000, 0.00000,  0.000
1.000000, 13.800,   0.000, 100.00, 100.00, 100.00, 0,     0,1.500000,0.510000,1.500000,0.510000, 33, 0, 0.00000, 0.00000,  0.000
1.000000, 13.800,   0.000, 100.00, 100.00, 100.00, 0,     0,1.500000,0.510000,1.500000,0.510000, 33, 0, 0.00000, 0.00000,  0.000
0 / END OF TRANSFORMER DATA, BEGIN AREA DATA
0 / END OF AREA DATA, BEGIN TWO-TERMINAL DC DATA
0 / END OF TWO-TERMINAL DC DATA, BEGIN VOLTAGE SOURCE CONVERTER DATA
0 / END OF VOLTAGE SOURCE CONVERTER DATA, BEGIN IMPEDANCE CORRECTION DATA
0 / END OF IMPEDANCE CORRECTION DATA, BEGIN MULTI-TERMINAL DC DATA
0 / END OF MULTI-TERMINAL DC DATA, BEGIN MULTI-SECTION LINE DATA
0 / END OF MULTI-SECTION LINE DATA, BEGIN ZONE DATA
0 / END OF ZONE DATA, BEGIN INTER-AREA TRANSFER DATA
0 / END OF INTER-AREA TRANSFER DATA, BEGIN OWNER DATA
0 / END OF OWNER DATA, BEGIN FACTS CONTROL DEVICE DATA
0 / END OF FACTS CONTROL DEVICE DATA, BEGIN SWITCHED SHUNT DATA
0 / END OF SWITCHED SHUNT DATA, BEGIN GNE DEVICE DATA
0 / END OF GNE DEVICE DATA
0 / END OF INDUCTION MACHINE DATA
"""


def example_3winding_transformer():
    print("\n" + "#" * 70)
    print("# PART 2 — synthetic case with one in-service + one out-of-service")
    print("#          3-winding transformer")
    print("#" * 70)

    path = "../synthetic_3w.raw"
    with open(path, "w") as fh:
        fh.write(_SYNTHETIC_RAW)

    case = RawParser.load(path)
    case.summary()

    # ---- bus count: 4 real buses + 1 star bus for the in-service unit ----
    # (the out-of-service 3-winding unit must NOT create a star bus)
    assert case.bus_count() == 5, f"Expected 5 buses (4 real + 1 star), got {case.bus_count()}"
    print(f"Bus count OK: {case.bus_count()} (4 real + 1 star point)")

    star_buses = [b for b in case.buses.values() if b.name.startswith("STAR-")]
    assert len(star_buses) == 1, f"Expected exactly 1 star bus, got {len(star_buses)}"
    star = star_buses[0]
    print(f"Star bus created: id={star.bus_id}, name={star.name}, "
          f"vm={star.vm}, va={star.va}")

    # ---- branch count: 3 legs for the in-service transformer only ----
    tr3_branches = [br for br in case.branches.values() if br.name.startswith("Tr3-")]
    assert len(tr3_branches) == 3, f"Expected 3 star legs, got {len(tr3_branches)}"
    print(f"3-winding legs created: {len(tr3_branches)}")
    for br in tr3_branches:
        print(f"    {br.name}: {br.from_bus} -> {br.to_bus}, "
              f"r={br.r:.6f}, x={br.x:.6f}, tap={br.tap:.4f}")

    # ---- out-of-service unit must have added nothing ----
    assert not any("T-OUT" in br.name for br in case.branches.values())
    assert not any(b.name.startswith("STAR-2-3-4") for b in case.buses.values())
    print("Out-of-service 3-winding unit correctly skipped (no bus/branches added)")

    # ---- numerically verify the delta -> star conversion ----
    # Inputs from the RAW record (all already on 100 MVA, same as case base,
    # so no rescaling needed for this check):
    r12, x12 = 0.0010, 0.0500
    r23, x23 = 0.0012, 0.0600
    r31, x31 = 0.0008, 0.0450

    legs_by_bus = {br.from_bus: br for br in tr3_branches}
    r1, x1 = legs_by_bus[1].r, legs_by_bus[1].x
    r2, x2 = legs_by_bus[2].r, legs_by_bus[2].x
    r3, x3 = legs_by_bus[3].r, legs_by_bus[3].x

    assert abs((r1 + r2) - r12) < 1e-9, f"R1+R2 should equal R12: {r1+r2} vs {r12}"
    assert abs((x1 + x2) - x12) < 1e-9, f"X1+X2 should equal X12: {x1+x2} vs {x12}"
    assert abs((r2 + r3) - r23) < 1e-9, f"R2+R3 should equal R23: {r2+r3} vs {r23}"
    assert abs((x2 + x3) - x23) < 1e-9, f"X2+X3 should equal X23: {x2+x3} vs {x23}"
    assert abs((r3 + r1) - r31) < 1e-9, f"R3+R1 should equal R31: {r3+r1} vs {r31}"
    assert abs((x3 + x1) - x31) < 1e-9, f"X3+X1 should equal X31: {x3+x1} vs {x31}"
    print("Delta -> star conversion verified: "
          "Z12=Z1+Z2, Z23=Z2+Z3, Z31=Z3+Z1  ✓")

    # ---- taps: winding-1 (BUS-1, 138kV) got WINDV1/VMSTAR = 1.0/1.0 = 1.0 ----
    assert abs(legs_by_bus[1].tap - 1.0) < 1e-9
    assert abs(legs_by_bus[2].tap - 1.0) < 1e-9
    assert abs(legs_by_bus[3].tap - 1.0) < 1e-9
    print("Tap ratios OK (WINDVn / VMSTAR)")

    # ---- case still solves the usual checks ----
    ok = RawParser.validate(case)
    assert ok, "Synthetic 3-winding case failed validation"

    Y = case.build_ybus()
    assert Y.shape == (5, 5)
    print(f"Ybus built OK for 3-winding case: shape={Y.shape}")

    return case


if __name__ == "__main__":
    example_load_real_case()
    example_3winding_transformer()
    print("\nAll checks passed ✓")