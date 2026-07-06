"""
snapshot_market_runner.py
=========================
Single-interval economic dispatch snapshot for the 20-Bus case.

Workflow
--------
1.  Build GenCo / LSE participants with offer and bid curves
2.  Collect offers + bids via participant_offers helpers
3.  Run SCEDEconSolver (base case, then N-1)
4.  Full post-solve analysis via every available class method:
      - CongestionAnalyzer  (loading, binding, PTDF, contingencies)
      - FTRTrader           (portfolio valuation, market scan)
      - VirtualTrader       (INC/DEC positions, settlement)
      - Participant summaries
"""

from cases.case20bus import case

from core_power_system.market.participants.generator_company   import GeneratorCompany
from core_power_system.market.participants.load_serving_entity  import LoadServingEntity
from core_power_system.market.participants.ftr_trader           import FTRTrader
from core_power_system.market.participants.virtual_trader       import VirtualTrader
from core_power_system.market.participants.congestion_trader    import CongestionTrader
from core_power_system.market.participants.participant_offers   import (
    collect_generator_offers,
    collect_demand_bids,
)
from core_power_system.solvers.sced_econ_solver import SCEDEconSolver
from core_power_system.solvers.solver_state     import SolverState
from core_power_system.market.analysis.congestion_analyzer import CongestionAnalyzer

# ── helpers ──────────────────────────────────────────────────────────────────

def make_bid(pd_mw, high_price, low_price):
    return [
        (round(pd_mw * 0.70, 1), high_price),
        (round(pd_mw * 0.30, 1), low_price),
    ]

def hdr(title, width=68):
    print()
    print("=" * width)
    print(f"  {title}")
    print("=" * width)

def sub(title, width=68):
    print()
    print(f"  ── {title}")
    print("  " + "─" * (width - 4))

# =============================================================================
# STEP 0 — CASE
# =============================================================================

hdr("STEP 0 · CASE")
case.validate()
case.summary()

# =============================================================================
# STEP 1 — GENERATOR COMPANIES
# =============================================================================

hdr("STEP 1 · GENERATOR COMPANIES")

# ── GenCo-NW : buses 1, 5  (Zone A — cheap baseload) ──────────────────────
genco_nw = GeneratorCompany("GEN-NW", "GenCo-NorthWest")
genco_nw.add_generator(1)
genco_nw.add_generator(5)
genco_nw.set_offer_curve(1, blocks=[(120.0, 18.0), (120.0, 28.0), ( 80.0, 42.0)])
genco_nw.set_offer_curve(5, blocks=[(120.0, 20.0), (120.0, 30.0), ( 80.0, 45.0)])

# ── GenCo-NE : bus 9  (Zone B — mid-merit) ────────────────────────────────
genco_ne = GeneratorCompany("GEN-NE", "GenCo-NorthEast")
genco_ne.add_generator(9)
genco_ne.set_offer_curve(9, blocks=[(130.0, 25.0), (130.0, 38.0), ( 60.0, 55.0)])

# ── GenCo-SW : bus 14 (Zone C — mid-merit) ────────────────────────────────
genco_sw = GeneratorCompany("GEN-SW", "GenCo-SouthWest")
genco_sw.add_generator(14)
genco_sw.set_offer_curve(14, blocks=[(130.0, 27.0), (130.0, 40.0), ( 60.0, 58.0)])

# ── GenCo-SE : bus 17 (Zone D — peaker) ───────────────────────────────────
genco_se = GeneratorCompany("GEN-SE", "GenCo-SouthEast")
genco_se.add_generator(17)
genco_se.set_offer_curve(17, blocks=[(120.0, 32.0), (120.0, 48.0), ( 80.0, 65.0)])

all_gencos = [genco_nw, genco_ne, genco_sw, genco_se]

for g in all_gencos:
    buses_str = ", ".join(str(b) for b in g.generator_buses)
    total_mw  = sum(mw for bus_id in g.energy_offers
                    for mw, _ in g.energy_offers[bus_id])
    print(f"  {g.name:<20s}  buses={buses_str:<6}  capacity={total_mw:.0f} MW")

# =============================================================================
# STEP 2 — LOAD SERVING ENTITIES
# =============================================================================

hdr("STEP 2 · LOAD SERVING ENTITIES")

PD = 50.0

lse_a = LoadServingEntity("LSE-A", "LSE-ZoneA")
for bus_id, pd, hi, lo in [(2, PD, 80.0, 35.0), (3, PD, 75.0, 30.0), (4, 80.0, 85.0, 40.0)]:
    lse_a.add_load_bus(bus_id)
    lse_a.set_bid(bus_id, make_bid(pd, hi, lo))

lse_b = LoadServingEntity("LSE-B", "LSE-ZoneB")
for bus_id, pd, hi, lo in [(6, PD, 78.0, 32.0), (7, PD, 72.0, 28.0),
                             (8, PD, 76.0, 33.0), (10, 80.0, 82.0, 36.0)]:
    lse_b.add_load_bus(bus_id)
    lse_b.set_bid(bus_id, make_bid(pd, hi, lo))

lse_c = LoadServingEntity("LSE-C", "LSE-ZoneC")
for bus_id, pd, hi, lo in [(11, PD, 77.0, 31.0), (12, PD, 73.0, 29.0),
                             (13, PD, 79.0, 34.0), (15, 80.0, 83.0, 37.0)]:
    lse_c.add_load_bus(bus_id)
    lse_c.set_bid(bus_id, make_bid(pd, hi, lo))

lse_d = LoadServingEntity("LSE-D", "LSE-ZoneD")
for bus_id, pd, hi, lo in [(16, PD, 74.0, 30.0), (18, 80.0, 81.0, 35.0),
                             (19, 80.0, 84.0, 38.0), (20, PD, 70.0, 27.0)]:
    lse_d.add_load_bus(bus_id)
    lse_d.set_bid(bus_id, make_bid(pd, hi, lo))

all_lses = [lse_a, lse_b, lse_c, lse_d]

for l in all_lses:
    total_mw = sum(mw for bus_id in l.energy_bids
                   for mw, _ in l.energy_bids[bus_id])
    print(f"  {l.name:<20s}  buses={l.load_buses}  demand={total_mw:.0f} MW")

# =============================================================================
# STEP 3 — COLLECT OFFERS / BIDS  +  PRE-SOLVE CHECK
# =============================================================================

hdr("STEP 3 · MARKET PRE-CHECK")

generator_offers = collect_generator_offers(all_gencos)
demand_bids      = collect_demand_bids(all_lses)

total_offered_mw = sum(mw for blocks in generator_offers.values() for mw, _ in blocks)
total_bid_mw     = sum(mw for blocks in demand_bids.values()      for mw, _ in blocks)
inelastic_mw     = sum(bus.pd for bus in case.buses.values()
                        if bus.bus_id not in demand_bids)
clearable_mw     = total_bid_mw + inelastic_mw
headroom_mw      = total_offered_mw - clearable_mw

print(f"\n  {'Offered capacity':30s}: {total_offered_mw:>8.1f} MW")
print(f"  {'Elastic bid demand':30s}: {total_bid_mw:>8.1f} MW")
print(f"  {'Inelastic load':30s}: {inelastic_mw:>8.1f} MW")
print(f"  {'Total clearable demand':30s}: {clearable_mw:>8.1f} MW")
print(f"  {'Headroom':30s}: {headroom_mw:>+8.1f} MW")

sub("Generator offer curves")
print(f"  {'Bus':>4}  {'Blocks':>3}  {'Capacity (MW)':>14}  {'Price range ($/MWh)':>20}")
print(f"  {'-'*4}  {'-'*3}  {'-'*14}  {'-'*20}")
for bus_id, blocks in sorted(generator_offers.items()):
    cap    = sum(mw for mw, _ in blocks)
    prices = [p for _, p in blocks]
    print(f"  {bus_id:>4}  {len(blocks):>3}  {cap:>14.1f}  "
          f"  ${min(prices):.0f} – ${max(prices):.0f}")

sub("Demand bid curves")
print(f"  {'Bus':>4}  {'Blocks':>3}  {'Volume (MW)':>12}  {'Price range ($/MWh)':>20}")
print(f"  {'-'*4}  {'-'*3}  {'-'*12}  {'-'*20}")
for bus_id, blocks in sorted(demand_bids.items()):
    vol    = sum(mw for mw, _ in blocks)
    prices = [p for _, p in blocks]
    print(f"  {bus_id:>4}  {len(blocks):>3}  {vol:>12.1f}  "
          f"  ${min(prices):.0f} – ${max(prices):.0f}")

# =============================================================================
# STEP 4 — RUN SCED-ECON  (base case)
# =============================================================================

hdr("STEP 4 · SCEDEcon — BASE CASE")

solver = SCEDEconSolver(
    case             = case,
    generator_offers = generator_offers,
    demand_bids      = demand_bids,
    n1_security      = False,
)
solver.solve()
solver.summary()

# =============================================================================
# STEP 5 — LMP ANALYSIS
# =============================================================================

hdr("STEP 5 · LMP ANALYSIS")

lmps      = solver.lmps
lmp_vals  = list(lmps.values())
lmp_min   = min(lmp_vals)
lmp_max   = max(lmp_vals)
lmp_avg   = sum(lmp_vals) / len(lmp_vals)
lmp_spread = lmp_max - lmp_min

print(f"\n  Min LMP   : ${lmp_min:.4f}/MWh   (bus {min(lmps, key=lmps.get)})")
print(f"  Max LMP   : ${lmp_max:.4f}/MWh   (bus {max(lmps, key=lmps.get)})")
print(f"  Avg LMP   : ${lmp_avg:.4f}/MWh")
print(f"  Spread    : ${lmp_spread:.4f}/MWh")

if lmp_spread > 1.0:
    print(f"\n  ► Congestion present — nodal prices diverged ✓")
else:
    print(f"\n  ► No significant congestion — near-uniform pricing")

sub("Full nodal LMP table")
print(f"  {'Bus':>4}  {'Name':<16}  {'LMP ($/MWh)':>12}  {'PG (MW)':>9}  {'PD (MW)':>9}")
print(f"  {'-'*4}  {'-'*16}  {'-'*12}  {'-'*9}  {'-'*9}")
for bus_id in sorted(lmps):
    bus = case.buses[bus_id]
    pg  = solver.dispatch.get(bus_id, 0.0)
    pd  = solver.cleared_demand.get(bus_id, bus.pd)
    print(f"  {bus_id:>4}  {bus.name:<16}  {lmps[bus_id]:>12.4f}  "
          f"{pg:>9.2f}  {pd:>9.2f}")

# =============================================================================
# STEP 6 — GENERATOR SETTLEMENT
# =============================================================================

hdr("STEP 6 · GENERATOR SETTLEMENT")

print(f"\n  {'GenCo':<14}  {'Bus':>4}  {'PG (MW)':>9}  {'LMP':>8}  "
      f"{'Revenue ($/h)':>14}  {'MC ($/MWh)':>12}  {'Margin ($/h)':>13}")
print(f"  {'-'*14}  {'-'*4}  {'-'*9}  {'-'*8}  {'-'*14}  {'-'*12}  {'-'*13}")

total_gen_revenue = 0.0
for genco in all_gencos:
    for bus_id in genco.generator_buses:
        pg      = solver.dispatch.get(bus_id, 0.0)
        lmp     = lmps.get(bus_id, 0.0)
        revenue = solver.generator_revenue.get(bus_id, 0.0)
        mc      = solver.marginal_costs.get(bus_id, 0.0)

        # compute offer cost at dispatched level
        offer_cost = 0.0
        remaining  = pg
        for block_mw, block_price in generator_offers.get(bus_id, []):
            take        = min(block_mw, remaining)
            offer_cost += take * block_price
            remaining  -= take
            if remaining <= 0:
                break

        margin = revenue - offer_cost
        total_gen_revenue += revenue

        # write back revenue for later participant summary
        genco.settle_da_energy(bus_id, pg, lmp, hours=1.0)
        genco.add_production_cost(offer_cost)

        print(f"  {genco.name:<14}  {bus_id:>4}  {pg:>9.2f}  {lmp:>8.4f}  "
              f"{revenue:>14.2f}  {mc:>12.4f}  {margin:>+13.2f}")

print(f"\n  Total generator revenue : ${total_gen_revenue:,.2f}/h")

# =============================================================================
# STEP 7 — LOAD SETTLEMENT
# =============================================================================

hdr("STEP 7 · LOAD SETTLEMENT")

print(f"\n  {'LSE':<10}  {'Bus':>4}  {'Cleared':>9}  {'Curtailed':>10}  "
      f"{'LMP':>8}  {'Payment':>12}  {'Surplus':>12}")
print(f"  {'-'*10}  {'-'*4}  {'-'*9}  {'-'*10}  {'-'*8}  {'-'*12}  {'-'*12}")

total_load_payment = 0.0
for lse in all_lses:
    for bus_id in lse.load_buses:
        cleared   = solver.cleared_demand.get(bus_id, 0.0)
        curtailed = solver.curtailment.get(bus_id, 0.0)
        lmp       = lmps.get(bus_id, 0.0)
        payment   = cleared * lmp

        # consumer surplus = bid value − payment at LMP
        bid_blocks = lse.bid(bus_id) or []
        remaining  = cleared
        bid_value  = 0.0
        for mw, price in sorted(bid_blocks, key=lambda b: b[1], reverse=True):
            take       = min(mw, remaining)
            bid_value += take * price
            remaining -= take
            if remaining <= 0:
                break
        surplus = bid_value - payment

        total_load_payment += payment
        lse.settle_da_load(bus_id, cleared, lmp, hours=1.0)

        print(f"  {lse.name:<10}  {bus_id:>4}  {cleared:>9.2f}  {curtailed:>10.2f}  "
              f"{lmp:>8.4f}  {payment:>12.2f}  {surplus:>+12.2f}")

congestion_rent = max(0.0, total_load_payment - total_gen_revenue)
print(f"\n  Total load payment  : ${total_load_payment:,.2f}/h")
print(f"  Total gen revenue   : ${total_gen_revenue:,.2f}/h")
print(f"  Congestion rent     : ${congestion_rent:,.2f}/h")

# =============================================================================
# STEP 8 — CONGESTION ANALYSIS  (CongestionAnalyzer methods)
# =============================================================================

hdr("STEP 8 · CONGESTION ANALYSIS")

# Build SolverState so CongestionAnalyzer can read flows + duals
solver_state = SolverState(case=case, solver=solver)
ca = CongestionAnalyzer(solver_state)

# ── loading_report() ─────────────────────────────────────────────────────────
sub("Branch loading report — top 15")
print(f"\n  {'Branch':>7}  {'From':>5}→{'To':<5}  {'Flow (MW)':>10}  "
      f"{'Limit':>8}  {'Loading':>8}  {'Status'}")
print(f"  {'-'*7}  {'-'*11}  {'-'*10}  {'-'*8}  {'-'*8}  {'-'*10}")

for item in ca.top_constraints(15):
    flag = "◄ BINDING" if item["congested"] else ""
    print(f"  {item['branch_id']:>7}  {item['from']:>5}→{item['to']:<5}  "
          f"{item['flow']:>10.2f}  {item['limit']:>8.1f}  "
          f"{item['loading']*100:>7.1f}%  {flag}")

# ── binding_constraints() ────────────────────────────────────────────────────
sub("Binding constraints (shadow prices)")
binding = ca.binding_constraints()
if binding:
    print(f"\n  {'Branch':>7}  {'From→To':^11}  {'Flow':>8}  "
          f"{'μ+ ($/MWh/MW)':>14}  {'μ− ($/MWh/MW)':>14}")
    print(f"  {'-'*7}  {'-'*11}  {'-'*8}  {'-'*14}  {'-'*14}")
    for b in binding:
        print(f"  {b['branch_id']:>7}  {b['from']:>4}→{b['to']:<5}  "
              f"{b['flow']:>8.2f}  {b['mu_plus']:>14.6f}  {b['mu_minus']:>14.6f}")
else:
    print("\n  No binding constraints found.")

# ── congested_branches() ─────────────────────────────────────────────────────
congested_ids = ca.congested_branches(threshold=0.90)
print(f"\n  Branches ≥ 90% loaded : {congested_ids if congested_ids else 'none'}")

# ── critical_buses() per congested branch ────────────────────────────────────
if congested_ids:
    sub("Critical buses per congested branch (PTDF sensitivity)")
    for br_id in congested_ids[:3]:
        crit = ca.critical_buses(br_id, top_n=4)
        br   = case.branches[br_id]
        print(f"\n  Branch {br_id} ({br.from_bus}→{br.to_bus}):")
        for c in crit:
            print(f"    Bus {c['bus']:3d}  PTDF={c['ptdf']:+.4f}")

# ── transaction_impact() ─────────────────────────────────────────────────────
sub("Transaction impact — 100 MW  Bus 1 → Bus 14  (Zone A gen → Zone C load)")
impact = ca.transaction_impact(source_bus=1, sink_bus=14, mw=100.0)
branches = list(case.branches.values())
print(f"\n  {'Branch':>7}  {'From→To':^11}  {'ΔFlow (MW)':>12}  "
      f"{'Headroom':>10}  {'Risk'}")
print(f"  {'-'*7}  {'-'*11}  {'-'*12}  {'-'*10}  {'-'*10}")
for i, br in enumerate(branches):
    if abs(impact[i]) < 0.5:
        continue
    current_flow = solver.flows.get(br.branch_id, 0.0)
    headroom     = br.rateA - abs(current_flow)
    risk         = "⚠ TIGHT" if abs(impact[i]) > 0.5 * headroom else ""
    print(f"  {br.branch_id:>7}  {br.from_bus:>4}→{br.to_bus:<5}  "
          f"{impact[i]:>+12.2f}  {headroom:>10.2f}  {risk}")

# ── injection_impact() ───────────────────────────────────────────────────────
sub("Injection impact — +1 MW at Bus 9 (Zone B generator)")
inj = ca.injection_impact(bus_id=9, delta_mw=1.0)
print(f"\n  Showing branches with |PTDF| ≥ 0.05:")
for i, br in enumerate(branches):
    if abs(inj[i]) >= 0.05:
        print(f"  Branch {br.branch_id:3d} ({br.from_bus}→{br.to_bus}):  "
              f"ΔFlow = {inj[i]:+.4f} MW/MW")

# ── rank_contingencies() ─────────────────────────────────────────────────────
sub("N-1 contingency ranking — top 5 worst post-contingency loadings")
contingencies = ca.rank_contingencies()
print(f"\n  {'Outage':>7}  {'Worst post-outage loading':>26}")
print(f"  {'-'*7}  {'-'*26}")
for c in contingencies[:5]:
    print(f"  {c['outage']:>7}  {c['worst_loading']*100:>25.2f}%")

# =============================================================================
# STEP 9 — FTR TRADER
# =============================================================================

hdr("STEP 9 · FTR TRADER")

ftr_x = FTRTrader("FTR-001", "GridHedge Capital", capital=500_000.0)

# Buy FTRs on paths we expect to be congested (sink LMP > source LMP)
ftr_x.buy_ftr(source_bus=1,  sink_bus=14, mw=80.0,  clearing_price=640.0)
ftr_x.buy_ftr(source_bus=9,  sink_bus=17, mw=60.0,  clearing_price=420.0)
ftr_x.buy_ftr(source_bus=5,  sink_bus=20, mw=40.0,  clearing_price=200.0)

print(f"\n  FTR positions purchased:")
print(f"  {'Source':>7}  {'Sink':>5}  {'MW':>6}  {'Auction Price':>14}")
print(f"  {'-'*7}  {'-'*5}  {'-'*6}  {'-'*14}")
for pos in ftr_x.ftr_positions:
    print(f"  {pos['source']:>7}  {pos['sink']:>5}  {pos['mw']:>6.0f}  "
          f"${pos['auction_price']:>13.2f}")

# ── FTR settlement from actual LMP spread ────────────────────────────────────
sub("FTR settlement (actual LMP spreads from solve)")
total_ftr_pnl = 0.0
for pos in ftr_x.ftr_positions:
    lmp_src  = lmps.get(pos["source"], 0.0)
    lmp_sink = lmps.get(pos["sink"],   0.0)
    spread   = lmp_sink - lmp_src
    payout   = pos["mw"] * spread
    ftr_x.settle_ftr(payout, f"FTR {pos['source']}→{pos['sink']}")
    total_ftr_pnl += payout
    print(f"  {pos['source']:>2}→{pos['sink']:<2}  "
          f"spread=${spread:+.4f}  {pos['mw']:.0f} MW  "
          f"payout=${payout:+,.2f}")

print(f"\n  Net FTR PnL   : ${ftr_x.ftr_pnl:+,.2f}")
print(f"  Cash balance  : ${ftr_x.cash:,.2f}")

# ── portfolio_value() — needs a market model adapter ─────────────────────────
sub("FTR portfolio value via market model")

class _LMPMarketModel:
    """Thin adapter: uses actual solve LMPs."""
    def ftr_value(self, source, sink, mw):
        return mw * (lmps.get(sink, 0.0) - lmps.get(source, 0.0))
    def best_ftrs(self, mw=100, top_n=5):
        # rank all bus pairs by LMP spread
        pairs = []
        for s in case.buses:
            for t in case.buses:
                if s == t:
                    continue
                spread = lmps.get(t, 0.0) - lmps.get(s, 0.0)
                if spread > 0:
                    pairs.append({"source": s, "sink": t,
                                  "mw": mw, "value": mw * spread})
        pairs.sort(key=lambda x: x["value"], reverse=True)
        return pairs[:top_n]

mm = _LMPMarketModel()
pv = ftr_x.portfolio_value(mm)
print(f"\n  Total portfolio value : ${pv['total']:,.2f}")
for pos, val in zip(ftr_x.ftr_positions, pv["individual"]):
    print(f"  {pos['source']}→{pos['sink']}  {pos['mw']:.0f} MW  "
          f"value=${val:+,.2f}")

sub("Market scan — top 5 FTR opportunities from solve LMPs")
opps = ftr_x.scan_market(mm, top_n=5, mw=100)
print(f"\n  {'Source':>7}  {'Sink':>5}  {'MW':>6}  {'Value ($/h)':>12}")
print(f"  {'-'*7}  {'-'*5}  {'-'*6}  {'-'*12}")
for o in opps:
    print(f"  {o['source']:>7}  {o['sink']:>5}  {o['mw']:>6.0f}  ${o['value']:>11.2f}")

# =============================================================================
# STEP 10 — VIRTUAL TRADER
# =============================================================================

hdr("STEP 10 · VIRTUAL TRADER")

virt_z = VirtualTrader("VIRT-001", "ArbitrageDesk Alpha")

# Add constraint views to guide position selection
virt_z.add_constraint_view(line_id=7,  probability=0.85, direction= 1)
virt_z.add_constraint_view(line_id=8,  probability=0.70, direction= 1)
virt_z.add_constraint_view(line_id=17, probability=0.60, direction=-1)

# ── suggest_positions() from constraint views ─────────────────────────────────
suggestions = virt_z.suggest_positions(ca, mw=50.0)
print(f"\n  Suggested positions from constraint views:")
for s in suggestions:
    print(f"  {s['rationale']}")
    virt_z.add_inc(bus=s["inc_bus"], mw=s["mw"],
                   da_price=lmps.get(s["inc_bus"], 0.0),
                   rt_price=lmps.get(s["inc_bus"], 0.0) * 1.03)   # RT +3% assumption
    virt_z.add_dec(bus=s["dec_bus"], mw=s["mw"],
                   da_price=lmps.get(s["dec_bus"], 0.0),
                   rt_price=lmps.get(s["dec_bus"], 0.0) * 0.97)

# Additional manual positions: INC cheap zone A, DEC expensive zone D
virt_z.add_inc(bus=1,  mw=75.0,
               da_price=lmps[1],
               rt_price=lmps[1] * 1.05)  # expect RT > DA at cheap bus
virt_z.add_dec(bus=17, mw=75.0,
               da_price=lmps[17],
               rt_price=lmps[17] * 0.95) # expect RT < DA at peaker bus

# ── settle_virtuals() ────────────────────────────────────────────────────────
pnl = virt_z.settle_virtuals()

sub("Virtual trader settlement")
print(f"\n  {'Type':>4}  {'Bus':>4}  {'MW':>7}  {'DA ($/MWh)':>12}  "
      f"{'RT ($/MWh)':>12}  {'PnL ($/h)':>11}")
print(f"  {'-'*4}  {'-'*4}  {'-'*7}  {'-'*12}  {'-'*12}  {'-'*11}")
for pos in virt_z.virtual_positions:
    if pos["type"] == "INC":
        pos_pnl = pos["mw"] * (pos["da"] - pos["rt"])
    else:
        pos_pnl = pos["mw"] * (pos["rt"] - pos["da"])
    print(f"  {pos['type']:>4}  {pos['bus']:>4}  {pos['mw']:>7.1f}  "
          f"{pos['da']:>12.4f}  {pos['rt']:>12.4f}  {pos_pnl:>+11.2f}")

print(f"\n  Portfolio PnL : ${virt_z.profit():+,.2f}/h")
print(f"  Cash balance  : ${virt_z.cash:+,.2f}")

# ── rank_constraints() ───────────────────────────────────────────────────────
sub("Constraint ranking vs. trader views")
ranking = virt_z.rank_constraints(ca)
print(f"\n  {'Branch':>7}  {'Loading':>8}  {'View'}")
print(f"  {'-'*7}  {'-'*8}  {'-'*30}")
for br_id, loading in ranking[:8]:
    view = next((v for v in virt_z.constraint_views if v["line"] == br_id), None)
    view_str = (f"prob={view['probability']:.0%} dir={view['direction']:+d}"
                if view else "—")
    print(f"  {br_id:>7}  {loading*100:>7.1f}%  {view_str}")

# =============================================================================
# STEP 11 — CONGESTION TRADER
# =============================================================================

hdr("STEP 11 · CONGESTION TRADER")

cong_y = CongestionTrader("CONG-001", "ConstraintAlpha LLC")
cong_y.add_constraint_view(line_id=7,  probability=0.85, direction= 1)
cong_y.add_constraint_view(line_id=8,  probability=0.70, direction= 1)
cong_y.add_constraint_view(line_id=17, probability=0.60, direction=-1)
cong_y.add_constraint_view(line_id=27, probability=0.55, direction= 1)

# ── rank_constraints() ───────────────────────────────────────────────────────
sub("Constraint ranking with trader views")
ranking_c = cong_y.rank_constraints(ca)
print(f"\n  {'Branch':>7}  {'Loading':>8}  {'Trader view'}")
print(f"  {'-'*7}  {'-'*8}  {'-'*30}")
for br_id, loading in ranking_c[:8]:
    view = next((v for v in cong_y.constraint_views if v["line"] == br_id), None)
    tag  = (f"prob={view['probability']:.0%} dir={view['direction']:+d}"
            if view else "—")
    print(f"  {br_id:>7}  {loading*100:>7.1f}%  {tag}")

# ── find_best_buses() ─────────────────────────────────────────────────────────
sub("Best INC/DEC buses per trader view")
for view in cong_y.constraint_views:
    buses = cong_y.find_best_buses(ca, view["line"])
    if buses:
        print(f"\n  Line {view['line']:3d} (prob={view['probability']:.0%}):")
        for c in buses[:3]:
            print(f"    Bus {c['bus']:3d}  PTDF={c['ptdf']:+.4f}")

# Simulate one settled trade: trader was right about line 7
lmp_inc_bus = lmps.get(3,  0.0)
lmp_dec_bus = lmps.get(11, 0.0)
trade_pnl   = 50.0 * (lmp_dec_bus - lmp_inc_bus)
cong_y.settle_congestion_trade(trade_pnl, f"INC@3/DEC@11 line-7 congestion trade")

print(f"\n  Congestion trade PnL : ${cong_y.congestion_pnl:+,.2f}")
print(f"  Cash balance         : ${cong_y.cash:+,.2f}")

# =============================================================================
# STEP 12 — N-1 SECURITY RUN
# =============================================================================

hdr("STEP 12 · SCEDEcon — N-1 SECURITY")

solver_n1 = SCEDEconSolver(
    case             = case,
    generator_offers = generator_offers,
    demand_bids      = demand_bids,
    n1_security      = True,
)

try:
    solver_n1.solve()
    solver_n1.summary()

    lmps_n1    = solver_n1.lmps
    lmp_vals_n1 = list(lmps_n1.values())
    print(f"\n  N-1 LMP range  : ${min(lmp_vals_n1):.4f} – ${max(lmp_vals_n1):.4f}")
    print(f"  N-1 LMP spread : ${max(lmp_vals_n1)-min(lmp_vals_n1):.4f}")

    # Compare base vs N-1 dispatch
    sub("Dispatch comparison: Base vs N-1")
    print(f"\n  {'Bus':>4}  {'PG Base (MW)':>14}  {'PG N-1 (MW)':>13}  {'Δ (MW)':>9}")
    print(f"  {'-'*4}  {'-'*14}  {'-'*13}  {'-'*9}")
    for bus_id in sorted(generator_offers):
        pg_base = solver.dispatch.get(bus_id, 0.0)
        pg_n1   = solver_n1.dispatch.get(bus_id, 0.0)
        delta   = pg_n1 - pg_base
        flag    = " ◄" if abs(delta) > 1.0 else ""
        print(f"  {bus_id:>4}  {pg_base:>14.2f}  {pg_n1:>13.2f}  {delta:>+9.2f}{flag}")

except RuntimeError as e:
    print(f"\n  N-1 solve failed: {e}")
    print("  (Try widening inter-zonal limits in the case file.)")

# =============================================================================
# STEP 13 — PARTICIPANT SUMMARIES
# =============================================================================

hdr("STEP 13 · PARTICIPANT SUMMARIES")

for genco in all_gencos:
    genco.summary()

for lse in all_lses:
    lse.summary()

ftr_x.summary(market_model=mm)
virt_z.summary()
cong_y.summary(congestion_analyzer=ca)

# =============================================================================
# STEP 14 — MARKET TOTALS
# =============================================================================

hdr("STEP 14 · MARKET TOTALS")

total_pg       = sum(solver.dispatch.values())
total_cleared  = sum(solver.cleared_demand.values())
inelastic_load = sum(bus.pd for bus in case.buses.values()
                     if bus.bus_id not in solver.cleared_demand)
total_demand   = total_cleared + inelastic_load
total_curtailed = sum(solver.curtailment.values())

print(f"\n  {'Total dispatch':30s}: {total_pg:>10.2f} MW")
print(f"  {'Total cleared elastic demand':30s}: {total_cleared:>10.2f} MW")
print(f"  {'Total inelastic demand':30s}: {inelastic_load:>10.2f} MW")
print(f"  {'Total demand served':30s}: {total_demand:>10.2f} MW")
print(f"  {'Total curtailed demand':30s}: {total_curtailed:>10.2f} MW")
print(f"  {'Congestion rent':30s}: ${congestion_rent:>9.2f}/h")
print(f"  {'Revenue adequacy (CR≥0)':30s}: {'✓' if congestion_rent >= 0 else '✗'}")