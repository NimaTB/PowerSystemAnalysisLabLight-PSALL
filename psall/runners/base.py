"""
psall/runners/base.py
=====================
BaseRunner — shared setup inherited by every solver runner.
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from psall.logging.logger import PSALLLogger, get_logger   # fixed: was psa.logging_psa


class BaseRunner:

    def __init__(
        self,
        case_path: str,
        market_path: Optional[str] = None,
        logger: Optional[PSALLLogger] = None,
    ):
        self.case_path   = Path(case_path)
        self.market_path = Path(market_path) if market_path else None
        self.log         = logger or get_logger()

        self.case         = None
        self.participants = {}
        self.all_gencos   = []
        self.all_lses     = []

    # ------------------------------------------------------------------ #
    # LOAD
    # ------------------------------------------------------------------ #

    def load(self) -> "BaseRunner":
        """Load case (and optionally market participants) from JSON."""
        from core_power_system.utils.case_serializer import json_file_to_case

        self.log.info(f"  Loading case : {self.case_path}", module="io")
        self.case = json_file_to_case(str(self.case_path))
        self.log.info(
            f"  Case loaded  : {self.case.name}  "
            f"({self.case.bus_count()} buses, {self.case.branch_count()} branches)",
            module="io",
        )

        if self.market_path:
            from core_power_system.utils.market_serializer import (
                json_file_to_participants,
            )
            from core_power_system.market.participants.generator_company import (
                GeneratorCompany,
            )
            from core_power_system.market.participants.load_serving_entity import (
                LoadServingEntity,
            )

            self.log.info(f"  Loading market: {self.market_path}", module="io")
            self.participants = json_file_to_participants(str(self.market_path))

            self.all_gencos = [
                p for p in self.participants.values()
                if isinstance(p, GeneratorCompany)
            ]
            self.all_lses = [
                p for p in self.participants.values()
                if isinstance(p, LoadServingEntity)
            ]
            self.log.info(
                f"  Participants : {len(self.all_gencos)} GenCos, "
                f"{len(self.all_lses)} LSEs",
                module="io",
            )

        return self

    # ------------------------------------------------------------------ #
    # MARKET HELPERS
    # ------------------------------------------------------------------ #

    def collect_offers_bids(self):
        from core_power_system.market.participants.participant_offers import (
            collect_generator_offers,
            collect_demand_bids,
        )
        return (
            collect_generator_offers(self.all_gencos),
            collect_demand_bids(self.all_lses),
        )

    def print_market_precheck(self, generator_offers, demand_bids) -> None:
        log = self.log
        log.section("MARKET PRE-CHECK", module="market")

        total_offered = sum(mw for b in generator_offers.values() for mw, _ in b)
        total_bid     = sum(mw for b in demand_bids.values()      for mw, _ in b)
        inelastic     = sum(
            bus.pd for bus in self.case.buses.values()
            if bus.bus_id not in demand_bids
        )
        clearable = total_bid + inelastic

        log.info(f"\n  {'Offered capacity':30s}: {total_offered:>8.1f} MW",  module="market")
        log.info(f"  {'Elastic bid demand':30s}: {total_bid:>8.1f} MW",      module="market")
        log.info(f"  {'Inelastic load':30s}: {inelastic:>8.1f} MW",          module="market")
        log.info(f"  {'Total clearable demand':30s}: {clearable:>8.1f} MW",  module="market")
        log.info(f"  {'Headroom':30s}: {total_offered - clearable:>+8.1f} MW", module="market")

        log.sub("Generator offer curves", module="market")
        log.info(
            f"  {'Bus':>4}  {'Blocks':>3}  {'Capacity (MW)':>14}  {'Price range':>20}",
            module="market",
        )
        log.rule(module="market")
        for bus_id, blocks in sorted(generator_offers.items()):
            cap    = sum(mw for mw, _ in blocks)
            prices = [p for _, p in blocks]
            log.info(
                f"  {bus_id:>4}  {len(blocks):>3}  {cap:>14.1f}  "
                f"  ${min(prices):.0f} – ${max(prices):.0f}",
                module="market",
            )

        log.sub("Demand bid curves", module="market")
        log.info(
            f"  {'Bus':>4}  {'Blocks':>3}  {'Volume (MW)':>12}  {'Price range':>20}",
            module="market",
        )
        log.rule(module="market")
        for bus_id, blocks in sorted(demand_bids.items()):
            vol    = sum(mw for mw, _ in blocks)
            prices = [p for _, p in blocks]
            log.info(
                f"  {bus_id:>4}  {len(blocks):>3}  {vol:>12.1f}  "
                f"  ${min(prices):.0f} – ${max(prices):.0f}",
                module="market",
            )

    # ------------------------------------------------------------------ #
    # INTERFACE
    # ------------------------------------------------------------------ #

    def run(self):
        raise NotImplementedError("Subclasses must implement run()")