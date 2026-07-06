"""
market_serializer.py
====================
Bidirectional JSON serializer for all market participant classes.

    participants_to_json(participants)      →  dict
    participants_to_json_file(parts, path)  →  writes file
    json_to_participants(data)              →  dict of participant objects
    json_file_to_participants(path)         →  dict of participant objects

Supported participant types
---------------------------
    GeneratorCompany    type tag: "genco"
    LoadServingEntity   type tag: "lse"
    FTRTrader           type tag: "ftr"
    VirtualTrader       type tag: "virtual"
    CongestionTrader    type tag: "congestion"

JSON schema
-----------
{
  "meta": {
    "version": "1.0",
    "description": str   (optional)
  },
  "participants": [
    {
      // ── shared base (MarketParticipant) ──────────────────
      "type":           "genco" | "lse" | "ftr" | "virtual" | "congestion",
      "participant_id": str,
      "name":           str,

      // financial state (optional — omit for fresh participants)
      "cash":          float,
      "realized_pnl":  float,
      "ledger": [ {"amount": float, "description": str}, ... ],

      // ── GeneratorCompany ─────────────────────────────────
      "generator_buses": [int, ...],
      "energy_offers": {
        "<bus_id>": [ [mw, price], ... ],
        ...
      },
      "da_revenue":      float,
      "rt_revenue":      float,
      "energy_revenue":  float,
      "production_cost": float,
      "energy_mwh":      float,

      // ── LoadServingEntity ─────────────────────────────────
      "load_buses": [int, ...],
      "energy_bids": {
        "<bus_id>": [ [mw, price], ... ],
        ...
      },
      "da_cost":     float,
      "rt_cost":     float,
      "energy_cost": float,
      "energy_mwh":  float,

      // ── FTRTrader ─────────────────────────────────────────
      "capital":       float,    // initial capital (for new instances)
      "ftr_pnl":       float,
      "ftr_positions": [
        {"source": int, "sink": int, "mw": float, "auction_price": float},
        ...
      ],

      // ── VirtualTrader ─────────────────────────────────────
      "virtual_pnl": float,
      "virtual_positions": [
        {"type": "INC"|"DEC", "bus": int, "mw": float,
         "da": float, "rt": float},
        ...
      ],
      "constraint_views": [
        {"line": int, "probability": float, "direction": int},
        ...
      ],

      // ── CongestionTrader ──────────────────────────────────
      "congestion_pnl":   float,
      "constraint_views": [ ... ]   // same shape as VirtualTrader
    },
    ...
  ]
}

Usage
-----
    from market_serializer import (
        participants_to_json_file,
        json_file_to_participants,
        validate_roundtrip,
    )

    # Save
    parts = {
        "GEN-NW": genco_nw, "LSE-A": lse_a,
        "FTR-001": ftr_x,   "VIRT-001": virt_z,
        "CONG-001": cong_y,
    }
    participants_to_json_file(parts, "market/participants.json")

    # Load
    parts2 = json_file_to_participants("market/participants.json")
    genco  = parts2["GEN-NW"]    # GeneratorCompany instance
    lse    = parts2["LSE-A"]     # LoadServingEntity instance

    # Round-trip check
    validate_roundtrip(parts)
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, Union

# ---------------------------------------------------------------------------
# Adjust these imports to match your package layout
# ---------------------------------------------------------------------------
from core_power_system.market.participants.generator_company    import GeneratorCompany
from core_power_system.market.participants.load_serving_entity  import LoadServingEntity
from core_power_system.market.participants.ftr_trader           import FTRTrader
from core_power_system.market.participants.virtual_trader       import VirtualTrader
from core_power_system.market.participants.congestion_trader    import CongestionTrader

_SCHEMA_VERSION = "1.0"

# Maps each class to its JSON type tag and back
_CLASS_TO_TAG: dict = {
    GeneratorCompany : "genco",
    LoadServingEntity: "lse",
    FTRTrader        : "ftr",
    VirtualTrader    : "virtual",
    CongestionTrader : "congestion",
}
_TAG_TO_CLASS: dict = {v: k for k, v in _CLASS_TO_TAG.items()}


# ===========================================================================
# SERIALIZER  (participants → JSON)
# ===========================================================================

def participants_to_json(
    participants: Dict[str, object],
    description: str = "",
) -> dict:
    """
    Serialize a dict of participant objects to a JSON-safe dict.

    Parameters
    ----------
    participants : {participant_id: participant_object, ...}
    description  : optional string stored in meta

    Returns
    -------
    dict
    """
    records = []
    for pid, p in participants.items():
        tag = _CLASS_TO_TAG.get(type(p))
        if tag is None:
            raise TypeError(
                f"Unsupported participant type: {type(p).__name__}. "
                f"Supported: {list(_CLASS_TO_TAG.keys())}"
            )
        records.append(_serialize(p, tag))

    return {
        "meta": {
            "version"    : _SCHEMA_VERSION,
            "description": description,
            "count"      : len(records),
        },
        "participants": records,
    }


def participants_to_json_file(
    participants: Dict[str, object],
    path: Union[str, Path],
    description: str = "",
    indent: int = 2,
) -> Path:
    """Serialize participants and write to *path*. Returns the resolved Path."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = participants_to_json(participants, description)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=indent)
    print(f"Participants written to: {path}  "
          f"({len(participants)} participant(s))")
    return path


# ===========================================================================
# DESERIALIZER  (JSON → participants)
# ===========================================================================

def json_to_participants(data: dict) -> Dict[str, object]:
    """
    Reconstruct participant objects from the dict produced by
    participants_to_json().

    Returns
    -------
    dict  {participant_id: participant_object}
    """
    result = {}
    for rec in data.get("participants", []):
        p = _deserialize(rec)
        result[p.participant_id] = p
    return result


def json_file_to_participants(path: Union[str, Path]) -> Dict[str, object]:
    """Load a JSON file and return a dict of participant objects."""
    with open(path, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    participants = json_to_participants(data)
    print(f"Loaded {len(participants)} participant(s) from: {path}")
    for pid, p in participants.items():
        print(f"  {pid:<12}  {type(p).__name__:<20}  {p.name}")
    return participants


# ===========================================================================
# INTERNAL SERIALIZATION HELPERS
# ===========================================================================

def _serialize(p, tag: str) -> dict:
    """Dispatch to the correct per-type serializer."""
    base = _serialize_base(p, tag)
    if tag == "genco":
        base.update(_serialize_genco(p))
    elif tag == "lse":
        base.update(_serialize_lse(p))
    elif tag == "ftr":
        base.update(_serialize_ftr(p))
    elif tag == "virtual":
        base.update(_serialize_virtual(p))
    elif tag == "congestion":
        base.update(_serialize_congestion(p))
    return base


def _serialize_base(p, tag: str) -> dict:
    """Fields shared by all MarketParticipant subclasses."""
    return {
        "type"          : tag,
        "participant_id": p.participant_id,
        "name"          : p.name,
        "cash"          : round(float(p.cash), 6),
        "realized_pnl"  : round(float(p.realized_pnl), 6),
        "unrealized_pnl": round(float(getattr(p, "unrealized_pnl", 0.0)), 6),
        "ledger"        : [
            {"amount": round(float(e["amount"]), 6),
             "description": e.get("description", "")}
            for e in p.ledger
        ],
    }


def _serialize_genco(p: GeneratorCompany) -> dict:
    return {
        "generator_buses": list(p.generator_buses),
        "energy_offers"  : {
            str(bus_id): [[round(float(mw), 6), round(float(price), 6)]
                          for mw, price in blocks]
            for bus_id, blocks in p.energy_offers.items()
        },
        "da_revenue"    : round(float(p.da_revenue), 6),
        "rt_revenue"    : round(float(p.rt_revenue), 6),
        "energy_revenue": round(float(p.energy_revenue), 6),
        "production_cost": round(float(p.production_cost), 6),
        "energy_mwh"    : round(float(p.energy_mwh), 6),
    }


def _serialize_lse(p: LoadServingEntity) -> dict:
    return {
        "load_buses" : list(p.load_buses),
        "energy_bids": {
            str(bus_id): [[round(float(mw), 6), round(float(price), 6)]
                          for mw, price in blocks]
            for bus_id, blocks in p.energy_bids.items()
        },
        "da_cost"    : round(float(p.da_cost), 6),
        "rt_cost"    : round(float(p.rt_cost), 6),
        "energy_cost": round(float(p.energy_cost), 6),
        "energy_mwh" : round(float(p.energy_mwh), 6),
    }


def _serialize_ftr(p: FTRTrader) -> dict:
    return {
        "ftr_pnl"      : round(float(p.ftr_pnl), 6),
        "ftr_positions": [
            {
                "source"       : pos["source"],
                "sink"         : pos["sink"],
                "mw"           : round(float(pos["mw"]), 6),
                "auction_price": round(float(pos.get("auction_price", 0.0)), 6),
            }
            for pos in p.ftr_positions
        ],
    }


def _serialize_virtual(p: VirtualTrader) -> dict:
    return {
        "virtual_pnl"      : round(float(p.virtual_pnl), 6),
        "virtual_positions": [
            {
                "type": pos["type"],
                "bus" : pos["bus"],
                "mw"  : round(float(pos["mw"]), 6),
                "da"  : round(float(pos.get("da", 0.0)), 6),
                "rt"  : round(float(pos.get("rt", 0.0)), 6),
            }
            for pos in p.virtual_positions
        ],
        "constraint_views": _serialize_constraint_views(p),
    }


def _serialize_congestion(p: CongestionTrader) -> dict:
    return {
        "congestion_pnl"  : round(float(p.congestion_pnl), 6),
        "constraint_views": _serialize_constraint_views(p),
    }


def _serialize_constraint_views(p) -> list:
    return [
        {
            "line"       : v["line"],
            "probability": round(float(v["probability"]), 6),
            "direction"  : int(v["direction"]),
        }
        for v in getattr(p, "constraint_views", [])
    ]


# ===========================================================================
# INTERNAL DESERIALIZATION HELPERS
# ===========================================================================

def _deserialize(rec: dict):
    """Dispatch to the correct per-type deserializer."""
    tag = rec.get("type")
    cls = _TAG_TO_CLASS.get(tag)
    if cls is None:
        raise ValueError(
            f"Unknown participant type tag: {tag!r}. "
            f"Expected one of {list(_TAG_TO_CLASS)}"
        )
    if tag == "genco":
        return _deserialize_genco(rec)
    if tag == "lse":
        return _deserialize_lse(rec)
    if tag == "ftr":
        return _deserialize_ftr(rec)
    if tag == "virtual":
        return _deserialize_virtual(rec)
    if tag == "congestion":
        return _deserialize_congestion(rec)


def _restore_base(p, rec: dict):
    """Restore shared MarketParticipant state onto an already-constructed object."""
    p.cash           = float(rec.get("cash",           0.0))
    p.realized_pnl   = float(rec.get("realized_pnl",   0.0))
    p.unrealized_pnl = float(rec.get("unrealized_pnl", 0.0))
    p.ledger         = [
        {"amount": float(e["amount"]), "description": e.get("description", "")}
        for e in rec.get("ledger", [])
    ]


def _deserialize_genco(rec: dict) -> GeneratorCompany:
    p = GeneratorCompany(
        participant_id=rec["participant_id"],
        name=rec["name"],
    )
    _restore_base(p, rec)

    for bus_id in rec.get("generator_buses", []):
        p.add_generator(int(bus_id))

    for bus_id_str, blocks in rec.get("energy_offers", {}).items():
        p.set_offer_curve(
            int(bus_id_str),
            blocks=[(float(mw), float(price)) for mw, price in blocks],
        )

    p.da_revenue      = float(rec.get("da_revenue",     0.0))
    p.rt_revenue      = float(rec.get("rt_revenue",     0.0))
    p.energy_revenue  = float(rec.get("energy_revenue", 0.0))
    p.production_cost = float(rec.get("production_cost",0.0))
    p.energy_mwh      = float(rec.get("energy_mwh",     0.0))
    return p


def _deserialize_lse(rec: dict) -> LoadServingEntity:
    p = LoadServingEntity(
        participant_id=rec["participant_id"],
        name=rec["name"],
    )
    _restore_base(p, rec)

    for bus_id in rec.get("load_buses", []):
        p.add_load_bus(int(bus_id))

    for bus_id_str, blocks in rec.get("energy_bids", {}).items():
        p.set_bid(
            int(bus_id_str),
            blocks=[(float(mw), float(price)) for mw, price in blocks],
        )

    p.da_cost    = float(rec.get("da_cost",    0.0))
    p.rt_cost    = float(rec.get("rt_cost",    0.0))
    p.energy_cost= float(rec.get("energy_cost",0.0))
    p.energy_mwh = float(rec.get("energy_mwh", 0.0))
    return p


def _deserialize_ftr(rec: dict) -> FTRTrader:
    # Reconstruct with cash from the record (not initial capital),
    # so we pass capital=0 and then restore the actual cash via _restore_base.
    p = FTRTrader(
        participant_id=rec["participant_id"],
        name=rec["name"],
        capital=0.0,
    )
    _restore_base(p, rec)

    p.ftr_pnl = float(rec.get("ftr_pnl", 0.0))

    for pos in rec.get("ftr_positions", []):
        p.ftr_positions.append({
            "source"       : int(pos["source"]),
            "sink"         : int(pos["sink"]),
            "mw"           : float(pos["mw"]),
            "auction_price": float(pos.get("auction_price", 0.0)),
        })
    return p


def _deserialize_virtual(rec: dict) -> VirtualTrader:
    p = VirtualTrader(
        participant_id=rec["participant_id"],
        name=rec["name"],
    )
    _restore_base(p, rec)

    p.virtual_pnl = float(rec.get("virtual_pnl", 0.0))

    for pos in rec.get("virtual_positions", []):
        p.virtual_positions.append({
            "type": pos["type"],
            "bus" : int(pos["bus"]),
            "mw"  : float(pos["mw"]),
            "da"  : float(pos.get("da", 0.0)),
            "rt"  : float(pos.get("rt", 0.0)),
        })

    for v in rec.get("constraint_views", []):
        p.add_constraint_view(
            line_id    =int(v["line"]),
            probability=float(v["probability"]),
            direction  =int(v.get("direction", 1)),
        )
    return p


def _deserialize_congestion(rec: dict) -> CongestionTrader:
    p = CongestionTrader(
        participant_id=rec["participant_id"],
        name=rec["name"],
    )
    _restore_base(p, rec)

    p.congestion_pnl = float(rec.get("congestion_pnl", 0.0))

    for v in rec.get("constraint_views", []):
        p.add_constraint_view(
            line_id    =int(v["line"]),
            probability=float(v["probability"]),
            direction  =int(v.get("direction", 1)),
        )
    return p


# ===========================================================================
# ROUND-TRIP VALIDATION
# ===========================================================================

def validate_roundtrip(participants: Dict[str, object]) -> bool:
    """
    Serialize → deserialize and check all key fields survive intact.
    Prints a diff on any mismatch. Returns True if clean.
    """
    data   = participants_to_json(participants)
    parts2 = json_to_participants(data)
    ok     = True
    errors = []

    for pid, p in participants.items():
        p2 = parts2.get(pid)
        if p2 is None:
            errors.append(f"{pid}: missing after round-trip")
            ok = False
            continue

        tag = _CLASS_TO_TAG.get(type(p), "?")

        def chk(field, v1, v2):
            nonlocal ok
            if isinstance(v1, float) and isinstance(v2, float):
                if abs(v1 - v2) > 1e-5:
                    errors.append(f"{pid}.{field}: {v1} → {v2}")
                    ok = False
            elif v1 != v2:
                errors.append(f"{pid}.{field}: {v1!r} → {v2!r}")
                ok = False

        # base fields
        chk("participant_id", p.participant_id, p2.participant_id)
        chk("name",           p.name,           p2.name)
        chk("cash",           p.cash,           p2.cash)
        chk("realized_pnl",   p.realized_pnl,   p2.realized_pnl)

        if tag == "genco":
            chk("generator_buses",  p.generator_buses,  p2.generator_buses)
            chk("da_revenue",       p.da_revenue,       p2.da_revenue)
            chk("energy_revenue",   p.energy_revenue,   p2.energy_revenue)
            chk("production_cost",  p.production_cost,  p2.production_cost)
            for bus_id in p.energy_offers:
                chk(f"offer[{bus_id}]",
                    p.energy_offers[bus_id],
                    p2.energy_offers.get(bus_id))

        elif tag == "lse":
            chk("load_buses",  p.load_buses,  p2.load_buses)
            chk("da_cost",     p.da_cost,     p2.da_cost)
            chk("energy_cost", p.energy_cost, p2.energy_cost)
            for bus_id in p.energy_bids:
                chk(f"bid[{bus_id}]",
                    p.energy_bids[bus_id],
                    p2.energy_bids.get(bus_id))

        elif tag == "ftr":
            chk("ftr_pnl",        p.ftr_pnl,        p2.ftr_pnl)
            chk("ftr_positions",   p.ftr_positions,   p2.ftr_positions)

        elif tag == "virtual":
            chk("virtual_pnl",       p.virtual_pnl,       p2.virtual_pnl)
            chk("virtual_positions", p.virtual_positions, p2.virtual_positions)
            chk("constraint_views",  p.constraint_views,  p2.constraint_views)

        elif tag == "congestion":
            chk("congestion_pnl",   p.congestion_pnl,   p2.congestion_pnl)
            chk("constraint_views", p.constraint_views, p2.constraint_views)

    if ok:
        print(f"Round-trip validation passed ✓  ({len(participants)} participants)")
    else:
        print(f"Round-trip validation FAILED — {len(errors)} error(s):")
        for e in errors[:20]:
            print(f"  {e}")
    return ok


# ===========================================================================
# CONVENIENCE: build snapshot participants → JSON in one call
# ===========================================================================

def snapshot_to_json_file(
    all_gencos: list,
    all_lses:   list,
    ftr_traders:        list = (),
    virtual_traders:    list = (),
    congestion_traders: list = (),
    path: Union[str, Path] = "market/snapshot_participants.json",
    description: str = "Market snapshot participants",
) -> Path:
    """
    Convenience wrapper: collect all participant lists into a single
    dict keyed by participant_id and write to JSON.

    Parameters
    ----------
    all_gencos           : list[GeneratorCompany]
    all_lses             : list[LoadServingEntity]
    ftr_traders          : list[FTRTrader]
    virtual_traders      : list[VirtualTrader]
    congestion_traders   : list[CongestionTrader]
    path                 : output file path
    description          : metadata string

    Returns
    -------
    Path to the written file
    """
    parts = {}
    for p in (*all_gencos, *all_lses,
               *ftr_traders, *virtual_traders, *congestion_traders):
        if p.participant_id in parts:
            raise ValueError(
                f"Duplicate participant_id: {p.participant_id!r}"
            )
        parts[p.participant_id] = p

    return participants_to_json_file(parts, path, description)