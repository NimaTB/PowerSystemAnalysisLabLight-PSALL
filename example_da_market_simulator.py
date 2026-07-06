# ==========================================================
# MARKET SIMULATION RUNNER — 20-Bus Case
# ==========================================================

import numpy as np

from cases.case20bus import case

from core_power_system.market.market_simulation import MarketSimulation
from core_power_system.market.participants.generator_company  import GeneratorCompany
from core_power_system.market.participants.load_serving_entity import LoadServingEntity
from core_power_system.market.participants.ftr_trader          import FTRTrader
from core_power_system.market.participants.virtual_trader      import VirtualTrader

# ==========================================================
# STEP 0 — VALIDATE CASE
# ==========================================================

case.validate()
case.summary()

# ==========================================================
# STEP 1 — LOAD SHAPE  (24-hour daily curve)
# ==========================================================
#
# Morning ramp (6am peak) + evening peak (7pm).
# Applied uniformly to every bus — tune per-bus later.
cnst_hours = 24
cnst_hours_interval = 2     # 30-min RT intervals

hours = np.arange(cnst_hours)

# -----------------------------
# Day-ahead hourly profile
# -----------------------------
da_curve = (
    0.85
    + 0.40 * np.sin(np.pi * (hours - 6) / 12)
    + 0.30 * np.sin(np.pi * (hours - 19) / 5)
).clip(0.5, 1.5)

da_load_shape = {
    bus_id: da_curve
    for bus_id in case.buses
}

# -----------------------------
# Real-time profile
# -----------------------------
rt_intervals = cnst_hours * cnst_hours_interval

# Expand hourly DA → RT resolution
rt_curve = np.repeat(da_curve, cnst_hours_interval)

# Add smooth random noise (±2%)
rng = np.random.default_rng(seed=42)

noise = rng.normal(
    loc=0.0,
    scale=0.02,
    size=rt_intervals,
)

# Optional smoothing to avoid jumpiness
noise = np.convolve(
    noise,
    [0.25, 0.5, 0.25],
    mode="same"
)

rt_curve = (rt_curve * (1 + noise)).clip(0.5, 1.05)

rt_load_shape = {
    bus_id: rt_curve
    for bus_id in case.buses
}

# ==========================================================
# STEP 2 — MARKET SIMULATION OBJECT
# ==========================================================

sim = MarketSimulation(
    case                  = case,
    hours                 = cnst_hours,
    rt_intervals_per_hour = cnst_hours_interval,
    da_load_shape         = da_load_shape,
    rt_load_shape         = rt_load_shape,
)

# ==========================================================
# STEP 3 — GENERATOR COMPANIES
# ==========================================================
# Generator buses in this case: 1, 5, 9, 14, 17
# Each carries 0.5×PD = 25 MW inelastic load (NOT in bids).

PD   = 50.0
PD_G = 25.0

# --- GenCo-NW: buses 1, 5 (Zone A, cheap baseload) ---
genco_nw = GeneratorCompany("GEN-NW", "GenCo-NorthWest")
genco_nw.add_generator(1)
genco_nw.add_generator(5)

genco_nw.set_offer_curve(1, blocks=[
    (120.0, 18.0),
    (120.0, 28.0),
    ( 80.0, 42.0),
])
genco_nw.set_offer_curve(5, blocks=[
    (120.0, 20.0),
    (120.0, 30.0),
    ( 80.0, 45.0),
])

# --- GenCo-NE: bus 9 (Zone B, mid-merit) ---
genco_ne = GeneratorCompany("GEN-NE", "GenCo-NorthEast")
genco_ne.add_generator(9)

genco_ne.set_offer_curve(9, blocks=[
    (130.0, 25.0),
    (130.0, 38.0),
    ( 60.0, 55.0),
])

# --- GenCo-SW: bus 14 (Zone C, mid-merit) ---
genco_sw = GeneratorCompany("GEN-SW", "GenCo-SouthWest")
genco_sw.add_generator(14)

genco_sw.set_offer_curve(14, blocks=[
    (130.0, 27.0),
    (130.0, 40.0),
    ( 60.0, 58.0),
])

# --- GenCo-SE: bus 17 (Zone D, peaker) ---
genco_se = GeneratorCompany("GEN-SE", "GenCo-SouthEast")
genco_se.add_generator(17)

genco_se.set_offer_curve(17, blocks=[
    (120.0, 32.0),
    (120.0, 48.0),
    ( 80.0, 65.0),
])

# ==========================================================
# STEP 4 — LOAD SERVING ENTITIES
# ==========================================================
# PQ load buses: 2-4, 6-8, 10-13, 15-16, 18-20
# Buses 4,10,15,18,19 have pd=80; rest have pd=50.

def make_bid(pd_mw, high_price, low_price):
    return [
        (round(pd_mw * 0.70, 1), high_price),
        (round(pd_mw * 0.30, 1), low_price),
    ]

# --- LSE-ZoneA: buses 2, 3, 4 ---
lse_a = LoadServingEntity("LSE-A", "LSE-ZoneA")
lse_a.add_load_bus(2)
lse_a.add_load_bus(3)
lse_a.add_load_bus(4)
lse_a.set_bid(2, blocks=make_bid(PD,   high_price=80.0, low_price=35.0))
lse_a.set_bid(3, blocks=make_bid(PD,   high_price=75.0, low_price=30.0))
lse_a.set_bid(4, blocks=make_bid(80.0, high_price=85.0, low_price=40.0))

# --- LSE-ZoneB: buses 6, 7, 8, 10 ---
lse_b = LoadServingEntity("LSE-B", "LSE-ZoneB")
lse_b.add_load_bus(6)
lse_b.add_load_bus(7)
lse_b.add_load_bus(8)
lse_b.add_load_bus(10)
lse_b.set_bid(6,  blocks=make_bid(PD,   high_price=78.0, low_price=32.0))
lse_b.set_bid(7,  blocks=make_bid(PD,   high_price=72.0, low_price=28.0))
lse_b.set_bid(8,  blocks=make_bid(PD,   high_price=76.0, low_price=33.0))
lse_b.set_bid(10, blocks=make_bid(80.0, high_price=82.0, low_price=36.0))

# --- LSE-ZoneC: buses 11, 12, 13, 15 ---
lse_c = LoadServingEntity("LSE-C", "LSE-ZoneC")
lse_c.add_load_bus(11)
lse_c.add_load_bus(12)
lse_c.add_load_bus(13)
lse_c.add_load_bus(15)
lse_c.set_bid(11, blocks=make_bid(PD,   high_price=77.0, low_price=31.0))
lse_c.set_bid(12, blocks=make_bid(PD,   high_price=73.0, low_price=29.0))
lse_c.set_bid(13, blocks=make_bid(PD,   high_price=79.0, low_price=34.0))
lse_c.set_bid(15, blocks=make_bid(80.0, high_price=83.0, low_price=37.0))

# --- LSE-ZoneD: buses 16, 18, 19, 20 ---
lse_d = LoadServingEntity("LSE-D", "LSE-ZoneD")
lse_d.add_load_bus(16)
lse_d.add_load_bus(18)
lse_d.add_load_bus(19)
lse_d.add_load_bus(20)
lse_d.set_bid(16, blocks=make_bid(PD,   high_price=74.0, low_price=30.0))
lse_d.set_bid(18, blocks=make_bid(80.0, high_price=81.0, low_price=35.0))
lse_d.set_bid(19, blocks=make_bid(80.0, high_price=84.0, low_price=38.0))
lse_d.set_bid(20, blocks=make_bid(PD,   high_price=70.0, low_price=27.0))

# ==========================================================
# STEP 5 — FTR TRADER
# ==========================================================
#
# FTR-X holds rights on two paths expected to be congested:
#   Bus 1  → Bus 14  (Zone A gen → Zone C load)
#   Bus 9  → Bus 17  (Zone B gen → Zone D load)

ftr_x = FTRTrader("FTR-001", "FTR Desk Alpha", capital=500_000.0)
ftr_x.buy_ftr(source_bus=18,  sink_bus=1, mw=80.0,  clearing_price=640.0)
ftr_x.buy_ftr(source_bus=19,  sink_bus=9, mw=60.0,  clearing_price=420.0)
ftr_x.buy_ftr(source_bus=20,  sink_bus=5, mw=40.0,  clearing_price=200.0)


# ==========================================================
# STEP 7 — VIRTUAL TRADER
# ==========================================================
#
# Virt-Z is betting that Bus 1 (cheap gen zone) will be cheaper
# in DA than RT, and Bus 17 (peaker zone) will be expensive in DA.
#
# INC @ Bus 1  : sell DA cheap, buy back RT → profit if DA < RT
# DEC @ Bus 17 : buy DA dear,  sell in RT   → profit if RT > DA
# AFTER:
virt_y = VirtualTrader("VIRT-001", "ConstraintAlpha LLC")

# All the same methods work — add_constraint_view is now on VirtualTrader
virt_y.add_constraint_view(line_id=7,  probability=0.85, direction= 1)
virt_y.add_constraint_view(line_id=8,  probability=0.70, direction= 1)
virt_y.add_constraint_view(line_id=17, probability=0.60, direction=-1)
virt_y.add_constraint_view(line_id=27, probability=0.55, direction= 1)

# ==========================================================
# STEP 8 — REGISTER ALL PARTICIPANTS
# ==========================================================
#
# Order matters only for participant_id bookkeeping —
# offers/bids are rebuilt automatically after each add_participant().

for genco in [genco_nw, genco_ne, genco_sw, genco_se]:
    sim.add_participant(genco)

for lse in [lse_a, lse_b, lse_c, lse_d]:
    sim.add_participant(lse)

sim.add_participant(ftr_x)
sim.add_participant(virt_y)


# Quick pre-run check
print("\n" + "=" * 60)
print("PRE-RUN CHECK")
print("=" * 60)
print(f"Generator offer buses : {sorted(sim.generator_offers.keys())}")
print(f"Demand bid buses      : {sorted(sim.demand_bids.keys())}")
print(f"Participants          : {len(sim.participants)}")

total_offer_mw = sum(
    sum(mw for mw, _ in blocks)
    for blocks in sim.generator_offers.values()
)
total_bid_mw = sum(
    sum(mw for mw, _ in blocks)
    for blocks in sim.demand_bids.values()
)
inelastic_mw = sum(
    bus.pd for bus in case.buses.values()
    if bus.bus_id not in sim.demand_bids
)

print(f"Total offered MW      : {total_offer_mw:.1f}")
print(f"Total bid MW          : {total_bid_mw:.1f}")
print(f"Inelastic load MW     : {inelastic_mw:.1f}")
print(f"Total clearable load  : {total_bid_mw + inelastic_mw:.1f}")
print(f"Headroom MW           : {total_offer_mw - (total_bid_mw + inelastic_mw):+.1f}")

# ==========================================================
# STEP 9 — RUN SCUC
# ==========================================================

sim.run_scuc()

if sim.scuc_state is not None:
    sim.scuc_state.summary()

# ==========================================================
# STEP 10 — RUN DA MARKET
# ==========================================================

da_results = sim.run_day_ahead()

print("\n" + "=" * 60)
print("DA RESULTS SNAPSHOT (hours 0, 6, 12, 18)")
print("=" * 60)

for hour in [0, 6, 12, 18]:
    if hour not in da_results:
        continue
    state = da_results[hour]
    lmps  = list(state.lmps.values())
    pg    = sum(state.pg.values()) if isinstance(state.pg, dict) else 0.0
    print(
        f"  Hour {hour:2d} | "
        f"Gen={pg:7.1f} MW | "
        f"LMP min={min(lmps):6.2f}  "
        f"max={max(lmps):6.2f}  "
        f"spread={max(lmps)-min(lmps):5.2f}"
    )

# ==========================================================
# STEP 11 — RUN RT MARKET
# ==========================================================

rt_results = sim.run_real_time()

print("\n" + "=" * 60)
print(f"RT RESULTS: {len(rt_results)} intervals solved")
print("=" * 60)

rt_lmp_spreads = []
for interval, state in rt_results.items():
    lmps = list(state.lmps.values())
    rt_lmp_spreads.append(max(lmps) - min(lmps))

if rt_lmp_spreads:
    print(f"  Avg LMP spread across intervals : {np.mean(rt_lmp_spreads):.4f} $/MWh")
    print(f"  Max LMP spread                  : {max(rt_lmp_spreads):.4f} $/MWh")



# Congestion-informed position suggestions (new method)
ca = sim.congestion_analyzer()
suggestions = virt_y.suggest_positions(ca, mw=50.0)

print("\nSuggested positions from constraint views:")
for s in suggestions:
    print(f"  {s['rationale']}")
    # actually add them
    virt_y.add_inc(bus=s["inc_bus"], mw=s["mw"])
    virt_y.add_dec(bus=s["dec_bus"], mw=s["mw"])


# ==========================================================
# STEP 12 — SETTLEMENT
# ==========================================================

settlement = sim.run_settlement()
settlement.summary()

# ==========================================================
# STEP 13 — FTR SETTLEMENT
# ==========================================================

print("\n" + "=" * 60)
print("FTR SETTLEMENT")
print("=" * 60)

for pos in ftr_x.ftr_positions:
    # Average DA spread over all hours for this path
    spreads = [
        sim.timeline.get_da_lmp(h, pos["sink"])
        - sim.timeline.get_da_lmp(h, pos["source"])
        for h in sim.timeline.da_lmps
    ]
    avg_spread = float(np.mean(spreads)) if spreads else 0.0
    payout     = pos["mw"] * avg_spread * len(sim.timeline.da_lmps)
    ftr_x.settle_ftr(payout, f"FTR {pos['source']}→{pos['sink']} hour avg")

    print(
        f"  {pos['source']:2d} → {pos['sink']:2d} | "
        f"{pos['mw']:.0f} MW | "
        f"avg spread={avg_spread:7.4f} $/MWh | "
        f"payout={payout:10.2f} $"
    )

print(f"\n  FTR-X total PnL : {ftr_x.ftr_pnl:,.2f}")
print(f"  FTR-X cash      : {ftr_x.cash:,.2f}")

# ==========================================================
# STEP 14 — CONGESTION ANALYSIS
# ==========================================================

print("\n" + "=" * 60)
print("CONGESTION ANALYSIS  (last DA hour)")
print("=" * 60)

ca = sim.congestion_analyzer()

print("\nTop 10 constrained branches:")
print(f"  {'Branch':>7}  {'From':>5}  {'To':>5}  {'Flow':>10}  {'Limit':>8}  {'Load%':>8}")
print(f"  {'-'*7}  {'-'*5}  {'-'*5}  {'-'*10}  {'-'*8}  {'-'*8}")

for item in ca.top_constraints(10):
    print(
        f"  {item['branch_id']:7d}  "
        f"{item['from']:5d}  "
        f"{item['to']:5d}  "
        f"{item['flow']:10.2f}  "
        f"{item['limit']:8.1f}  "
        f"{item['loading']*100:7.1f}%"
    )

binding = ca.binding_constraints()
if binding:
    print(f"\n  Binding constraints: {len(binding)}")
    for b in binding:
        print(
            f"  Branch {b['branch_id']:2d} "
            f"{b['from']}→{b['to']} | "
            f"flow={b['flow']:.2f} | "
            f"mu+={b['mu_plus']:.4f}  mu-={b['mu_minus']:.4f}"
        )



# Congestion trader ranks constraints against their views
print("\nCongestion trader constraint ranking:")
ranking = virt_y.rank_constraints(ca)
for branch_id, loading in ranking[:5]:
    match = next(
        (v for v in virt_y.constraint_views if v["line"] == branch_id),
        None,
    )
    view_str = (
        f"view: prob={match['probability']:.0%} dir={match['direction']:+d}"
        if match else "no view"
    )
    print(f"  Branch {branch_id:3d} : {loading*100:6.2f}%  | {view_str}")



# ==========================================================
# STEP 15 — FTR ANALYSIS
# ==========================================================

print("\n" + "=" * 60)
print("FTR ANALYSIS")
print("=" * 60)

fa = sim.ftr_analyzer()

print("\nTop 5 long FTR paths:")
print(f"  {'Source':>8}  {'Sink':>6}  {'MW':>6}  {'Value($)':>12}")
print(f"  {'-'*8}  {'-'*6}  {'-'*6}  {'-'*12}")
for path in fa.best_longs(mw=100, top_n=5):
    print(
        f"  {path['source']:8d}  "
        f"{path['sink']:6d}  "
        f"{path['mw']:6.0f}  "
        f"{path['value']:12.2f}"
    )

print("\nTop 5 short FTR paths:")
for path in fa.best_shorts(mw=100, top_n=5):
    print(
        f"  {path['source']:8d}  "
        f"{path['sink']:6d}  "
        f"{path['mw']:6.0f}  "
        f"{path['value']:12.2f}"
    )

# Evaluate FTR-X's portfolio
portfolio_val = fa.portfolio_value(ftr_x.ftr_positions)
print(f"\nFTR-X portfolio value : {portfolio_val['total']:,.2f}")
for pos in portfolio_val["positions"]:
    print(
        f"  {pos['source']} → {pos['sink']} | "
        f"{pos['mw']:.0f} MW | "
        f"value={pos['value']:,.2f}"
    )

# ==========================================================
# STEP 16 — MARKET MODEL
# ==========================================================

print("\n" + "=" * 60)
print("MARKET MODEL")
print("=" * 60)

mm = sim.market_model()
mm.summary()

print(f"\nEnergy price (slack bus LMP) : {mm.energy_price():.4f} $/MWh")
print(f"Congestion revenue           : {mm.congestion_revenue():.2f} $/h")

congestion_comp = mm.congestion_component()
nonzero = {k: v for k, v in congestion_comp.items() if abs(v) > 0.01}
if nonzero:
    print(f"\nBuses with nonzero congestion component:")
    for bus_id, comp in sorted(nonzero.items(), key=lambda x: abs(x[1]), reverse=True):
        print(f"  Bus {bus_id:2d} : {comp:+.4f} $/MWh")

# ==========================================================
# STEP 17 — VIRTUAL TRADER ANALYSIS
# ==========================================================

print("\n" + "=" * 60)
print("VIRTUAL TRADER ANALYSIS")
print("=" * 60)

va = sim.virtual_analyzer()
for pid, info in va.items():
    print(f"\n  {info['name']} ({pid})")
    print(f"    Virtual PnL : {info['pnl']:,.2f}")
    print(f"    Cash        : {info['cash']:,.2f}")
    print(f"    Positions   : {len(info['positions'])}")
    for pos in info["positions"]:
        print(
            f"      {pos['type']:3s} Bus {pos['bus']:2d} "
            f"{pos['mw']:.0f} MW | "
            f"DA={pos['da']:.4f}  RT={pos['rt']:.4f}"
        )

# ==========================================================
# STEP 18 — TIMELINE SUMMARY
# ==========================================================

sim.timeline.summary()

# ==========================================================
# STEP 19 — FULL MARKET SUMMARY
# ==========================================================

sim.summary()

# ==========================================================
# STEP 20 — TIMELINE EXPORT
# ==========================================================

print("\n" + "=" * 60)
print("TIMELINE EXPORT (spot check)")
print("=" * 60)

td = sim.timeline.to_dict()

print(f"  DA hours in timeline      : {len(td['da_lmps'])}")
print(f"  RT intervals in timeline  : {len(td['rt_lmps'])}")
print(f"  SCUC cost                 : {td['scuc_cost']:,.2f}")
print(f"  Congestion rent keys      : {sorted(td['congestion_rent'].keys())[:5]}")

# spot-check a single DA hour
hour0_lmps = td["da_lmps"].get(0, {})
if hour0_lmps:
    print(f"\n  Hour-0 LMPs (first 5 buses):")
    for bus_id in sorted(hour0_lmps)[:5]:
        print(f"    Bus {bus_id:2d} : {hour0_lmps[bus_id]:.4f}")