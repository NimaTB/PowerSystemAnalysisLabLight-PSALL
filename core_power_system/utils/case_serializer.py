"""
case_serializer.py
==================
Bidirectional converter between PowerSystemCase and JSON.

    case_to_json(case)          →  dict  (serializable with json.dumps)
    case_to_json_file(case, p)  →  writes JSON file
    json_to_case(d)             →  PowerSystemCase
    json_file_to_case(p)        →  PowerSystemCase

JSON schema
-----------
{
  "meta": {
    "name":     str,
    "base_mva": float,
    "version":  "1.0"
  },
  "buses": [
    {
      "bus_id":   int,
      "idx":      int,
      "name":     str,
      "bus_type": "SLACK" | "PV" | "PQ",

      // voltage
      "vm": float,   "va": float,
      "vmin": float, "vmax": float,

      // power — steady state
      "pg": float,   "pd": float,
      "pg_min": float, "pg_max": float,
      "qg": float,   "qd": float,
      "qg_min": float, "qg_max": float,

      // shunt
      "gs": float, "bs": float,

      // cost (quadratic: c0 + c1·pg + c2·pg²)
      "cost_c0": float, "cost_c1": float, "cost_c2": float,

      // unit commitment
      "startup_cost": float, "shutdown_cost": float,

      // dynamics
      "xpd": float,

      // optional 2-D layout embedding
      "embed": [float, float] | null
    },
    ...
  ],
  "branches": [
    {
      "branch_id": int,
      "from_bus":  int,
      "to_bus":    int,
      "idx":       int,
      "name":      str,

      // impedance
      "r": float, "x": float, "b": float,

      // transformer
      "tap": float, "shift": float,

      // thermal limits [MW]
      "rateA":    float,
      "flow_max": float,
      "flow_min": float,

      // weight for graph algorithms
      "weight": float
    },
    ...
  ]
}
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Union


# ---------------------------------------------------------------------------
# Adjust these imports to match your actual package layout
# ---------------------------------------------------------------------------
from core_power_system.utils.bus            import Bus
from core_power_system.utils.branch         import Branch
from core_power_system.utils.power_system_case import PowerSystemCase


_SCHEMA_VERSION = "1.0"

# Fields written for every bus (order = column order in the JSON file)
_BUS_FIELDS = [
    "bus_id", "idx", "name", "bus_type",
    "vm", "va", "vmin", "vmax",
    "pg", "pd", "pg_min", "pg_max",
    "qg", "qd", "qg_min", "qg_max",
    "gs", "bs",
    "cost_c0", "cost_c1", "cost_c2",
    "startup_cost", "shutdown_cost",
    "xpd",
    # embed is handled separately
]

_BRANCH_FIELDS = [
    "branch_id", "from_bus", "to_bus", "idx", "name",
    "r", "x", "b",
    "tap", "shift",
    "rateA", "flow_max", "flow_min",
    "weight",
]


# ===========================================================================
# SERIALIZER  (case → JSON)
# ===========================================================================

def case_to_json(case: PowerSystemCase) -> dict:
    """
    Convert a PowerSystemCase to a JSON-serializable dict.

    Parameters
    ----------
    case : PowerSystemCase

    Returns
    -------
    dict  — pass to json.dumps() or json.dump()
    """
    buses    = []
    branches = []

    for bus in case.buses.values():
        record = {f: _get(bus, f) for f in _BUS_FIELDS}

        # embed: numpy array → list, or null
        emb = getattr(bus, "embed", None)
        if emb is not None and hasattr(emb, "__len__") and len(emb) >= 2:
            record["embed"] = [float(emb[0]), float(emb[1])]
        else:
            record["embed"] = None

        buses.append(record)

    for br in case.branches.values():
        branches.append({f: _get(br, f) for f in _BRANCH_FIELDS})

    return {
        "meta": {
            "name"    : case.name,
            "base_mva": float(case.base_mva),
            "version" : _SCHEMA_VERSION,
        },
        "buses"   : buses,
        "branches": branches,
    }


def case_to_json_file(
    case: PowerSystemCase,
    path: Union[str, Path],
    indent: int = 2,
) -> Path:
    """
    Serialize a PowerSystemCase and write it to *path*.

    Returns the resolved Path.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = case_to_json(case)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=indent)
    print(f"Case written to: {path}")
    return path


# ===========================================================================
# DESERIALIZER  (JSON → case)
# ===========================================================================

def json_to_case(data: dict) -> PowerSystemCase:
    """
    Reconstruct a PowerSystemCase from the dict produced by case_to_json().

    Parameters
    ----------
    data : dict

    Returns
    -------
    PowerSystemCase
    """
    meta     = data.get("meta", {})
    name     = meta.get("name",     "unnamed")
    base_mva = float(meta.get("base_mva", 100.0))

    case = PowerSystemCase(name=name, base_mva=base_mva)

    # ── buses ────────────────────────────────────────────────────────────────
    for rec in data.get("buses", []):
        bus_id = rec["bus_id"]
        bus    = Bus(
            bus_id = bus_id,
            idx    = rec.get("idx", bus_id - 1),
            name   = rec.get("name", str(bus_id)),
        )

        # set every field that exists in the record
        for field in _BUS_FIELDS:
            if field in ("bus_id", "idx", "name"):
                continue          # already set in constructor
            if field in rec:
                setattr(bus, field, rec[field])

        # embed
        emb = rec.get("embed")
        if emb is not None:
            bus.set_embedding(emb)

        case.add_bus(bus)

    # ── branches ─────────────────────────────────────────────────────────────
    for rec in data.get("branches", []):
        branch_id = rec["branch_id"]
        br = Branch(
            branch_id = branch_id,
            from_bus  = rec["from_bus"],
            to_bus    = rec["to_bus"],
            idx       = rec.get("idx", branch_id - 1),
            name      = rec.get("name", str(branch_id)),
        )

        for field in _BRANCH_FIELDS:
            if field in ("branch_id", "from_bus", "to_bus", "idx", "name"):
                continue
            if field in rec:
                setattr(br, field, rec[field])

        case.add_edge(br)

    return case


def json_file_to_case(path: Union[str, Path]) -> PowerSystemCase:
    """
    Load a JSON file and return a PowerSystemCase.

    Parameters
    ----------
    path : str or Path
    """
    with open(path, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    case = json_to_case(data)
    print(f"Loaded case '{case.name}'  "
          f"({case.bus_count()} buses, {case.branch_count()} branches)")
    return case


# ===========================================================================
# VALIDATION
# ===========================================================================

def validate_roundtrip(case: PowerSystemCase) -> bool:
    """
    Serialize → deserialize and check that all bus/branch fields
    survive the round-trip.  Prints a diff on any mismatch.

    Returns True if clean.
    """

    data      = case_to_json(case)
    case2     = json_to_case(data)
    ok        = True
    mismatches = []

    for bus_id, bus in case.buses.items():
        bus2 = case2.buses.get(bus_id)
        if bus2 is None:
            mismatches.append(f"Bus {bus_id} missing after round-trip")
            ok = False
            continue
        for field in _BUS_FIELDS:
            v1 = getattr(bus,  field, None)
            v2 = getattr(bus2, field, None)
            if isinstance(v1, float) and isinstance(v2, float):
                if abs(v1 - v2) > 1e-9:
                    mismatches.append(f"Bus {bus_id}.{field}: {v1} → {v2}")
                    ok = False
            elif v1 != v2:
                mismatches.append(f"Bus {bus_id}.{field}: {v1!r} → {v2!r}")
                ok = False

    for br_id, br in case.branches.items():
        br2 = case2.branches.get(br_id)
        if br2 is None:
            mismatches.append(f"Branch {br_id} missing after round-trip")
            ok = False
            continue
        for field in _BRANCH_FIELDS:
            v1 = getattr(br,  field, None)
            v2 = getattr(br2, field, None)
            if isinstance(v1, float) and isinstance(v2, float):
                if abs(v1 - v2) > 1e-9:
                    mismatches.append(f"Branch {br_id}.{field}: {v1} → {v2}")
                    ok = False
            elif v1 != v2:
                mismatches.append(f"Branch {br_id}.{field}: {v1!r} → {v2!r}")
                ok = False

    if ok:
        print("Round-trip validation passed ✓")
    else:
        print(f"Round-trip validation FAILED — {len(mismatches)} mismatch(es):")
        for m in mismatches[:20]:
            print(f"  {m}")
    return ok


# ===========================================================================
# INTERNAL HELPERS
# ===========================================================================

def _get(obj, field):
    """Get an attribute and coerce numpy scalars to plain Python types."""
    import numpy as np
    v = getattr(obj, field, None)
    if isinstance(v, (np.integer,)):
        return int(v)
    if isinstance(v, (np.floating,)):
        return float(v)
    return v


# ===========================================================================
# QUICK SELF-TEST
# ===========================================================================

if __name__ == "__main__":
    from cases.case20bus import case

    print(f"\nSerializing '{case.name}' ...")
    path = case_to_json_file(case, "cases/case20bus.json")

    print(f"\nDeserializing ...")
    case2 = json_file_to_case(path)
    case2.summary()

    print(f"\nValidating round-trip ...")
    validate_roundtrip(case)