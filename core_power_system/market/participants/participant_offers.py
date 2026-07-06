"""
participant_offers.py

Small helper functions that flatten GeneratorCompany.energy_offers
and LoadServingEntity.energy_bids (per-participant, per-bus block
data) into the single {bus_id -> [(mw, price), ...]} dicts that
SCEDEconSolver expects as its generator_offers / demand_bids inputs.

This is intentionally a standalone function rather than a method on
MarketSimulation, so it can be called directly with any collection
of participants (e.g. for testing) without needing a full
MarketSimulation instance.
"""


def collect_generator_offers(generator_companies):
    """
    Flatten every GeneratorCompany's energy_offers into a single
    { bus_id -> [(mw, price), ...] } dict, as SCEDEconSolver expects.

    Parameters
    ----------
    generator_companies : iterable[GeneratorCompany]

    Returns
    -------
    dict
        { bus_id -> [(mw, price), ...] }

    Raises
    ------
    ValueError
        If two different GeneratorCompany objects both register an
        offer for the same bus_id -- a bus can only be owned by one
        generator company's offer in a single solve, since offer
        blocks are merged per-bus, not per-company.
    """

    offers = {}

    for genco in generator_companies:

        for bus_id, blocks in genco.energy_offers.items():

            if bus_id in offers:
                raise ValueError(
                    f"Bus {bus_id} has offer blocks registered by "
                    f"more than one GeneratorCompany -- each "
                    f"generator bus must be owned by exactly one "
                    f"company's offer curve."
                )

            offers[bus_id] = list(blocks)

    return offers


def collect_demand_bids(load_serving_entities):
    """
    Flatten every LoadServingEntity's energy_bids into a single
    { bus_id -> [(mw, price), ...] } dict, as SCEDEconSolver expects.

    Parameters
    ----------
    load_serving_entities : iterable[LoadServingEntity]

    Returns
    -------
    dict
        { bus_id -> [(mw, price), ...] }

    Raises
    ------
    ValueError
        If two different LoadServingEntity objects both register a
        bid for the same bus_id.
    """

    bids = {}

    for lse in load_serving_entities:

        for bus_id, blocks in lse.energy_bids.items():

            if bus_id in bids:
                raise ValueError(
                    f"Bus {bus_id} has bid blocks registered by "
                    f"more than one LoadServingEntity -- each "
                    f"demand bus must be owned by exactly one "
                    f"LSE's bid curve."
                )

            bids[bus_id] = list(blocks)

    return bids