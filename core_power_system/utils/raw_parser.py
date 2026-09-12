"""
raw_parser.py

PSS/E RAW v33 parser.

Reads the following record sections and maps them directly onto
Bus, Branch, and PowerSystemCase objects:

    Section 0  — Case identification (header)
    Section 1  — Bus data
    Section 2  — Load data
    Section 3  — Fixed shunt data      (skipped — populate Bus.gs/bs if needed)
    Section 4  — Generator data
    Section 5  — Branch data
    Section 6  — Transformer data      (2-winding, and 3-winding via star equivalent)

Sections not used by your solvers (DC lines, FACTS, switched shunts,
inter-area transfer, etc.) are skipped silently.

Usage
-----
    from raw_parser import RawParser

    case = RawParser.load("oahu.raw")
    case.summary()

Notes on v33 format
-------------------
- Records are comma-delimited (v30 was fixed-width).
- Each section ends with a sentinel line starting with "0 /".
- Comments after "/" on any line are ignored.
- The header (line 0) contains: ic, sbase, rev, xfrrat, nxfrat, basfrq.
- Bus type codes:  1=PQ, 2=PV, 3=SLACK (reference), 4=isolated.
- Generator status: field 15 (0-based col 14) — 1=in-service, 0=out.
- Branch status:    field 13 (0-based col 12), element 0 — 1=in, 0=out.
- Transformer winding data is on line 3 of each transformer record.
- Two-winding transformer records span 4 lines (ID, impedance, winding 1,
  winding 2). Three-winding transformer records span 5 lines (ID,
  impedance, winding 1, winding 2, winding 3) and are distinguished by
  a non-zero third bus number (K) on the ID line.

References
----------
PSS/E 33.0 Program Application Guide, Volume II, Chapter 5.
"""

import re
from pathlib import Path
from typing import List, Optional, Tuple

# ---------------------------------------------------------------------------
# Import your project objects.
# Adjust these paths to match your actual package layout.
# ---------------------------------------------------------------------------
from core_power_system.utils.bus            import Bus
from core_power_system.utils.branch         import Branch
from core_power_system.utils.power_system_case import PowerSystemCase


# ===========================================================================
# HELPERS
# ===========================================================================

def _strip_comment(line: str) -> str:
    """Remove everything from the first '/' onward, then strip whitespace."""
    return line.split("/")[0].strip()


def _fields(line: str) -> List[str]:
    """
    Split a cleaned RAW record into fields.

    Handles both comma-delimited (v30+) and the quoted bus-name strings
    like  '1 '  or  'ALOHA138    '.  Quoted tokens are returned with
    their quotes stripped and interior whitespace preserved.
    """
    # Replace quoted strings with a placeholder so commas inside names
    # don't confuse the splitter, then put them back.
    tokens = []
    # Regex: quoted string OR non-comma run
    for m in re.finditer(r"'([^']*)'|([^,]+)", line):
        if m.group(1) is not None:
            tokens.append(m.group(1).strip())   # quoted — strip padding
        else:
            tokens.append(m.group(2).strip())
    return tokens


def _int(s: str) -> int:
    return int(s.strip())


def _float(s: str) -> float:
    return float(s.strip())


# PSS/E bus-type → bus_type string
_BUS_TYPE = {
    1: "PQ",
    2: "PV",
    3: "SLACK",
    4: "PQ",    # isolated — treat as PQ with zero injection
}


# ===========================================================================
# SECTION READER
# ===========================================================================

class _SectionReader:
    """
    Iterates over lines belonging to one RAW section.

    A section ends when a line (after comment stripping) starts with "0"
    followed by optional whitespace, or is exactly "0".
    """

    def __init__(self, lines: List[str], start: int):
        self._lines = lines
        self._pos   = start

    def __iter__(self):
        return self

    def __next__(self) -> Tuple[str, int]:
        """Return (stripped_line, line_index) for the next data record."""
        while self._pos < len(self._lines):
            raw  = self._lines[self._pos]
            line = _strip_comment(raw)
            idx  = self._pos
            self._pos += 1

            if not line:
                continue                          # blank

            # Sentinel: "0 / END OF …" or bare "0"
            if re.match(r"^0\b", line):
                raise StopIteration

            return line, idx

        raise StopIteration

    @property
    def pos(self) -> int:
        """Current line index (next line to read)."""
        return self._pos

    def advance_to_sentinel(self):
        """Skip forward until the sentinel '0 /…' line is consumed."""
        while self._pos < len(self._lines):
            raw  = self._lines[self._pos]
            line = _strip_comment(raw)
            self._pos += 1
            if re.match(r"^0\b", line):
                return

    def peek_raw(self) -> Optional[str]:
        """Return the next raw line without advancing."""
        if self._pos < len(self._lines):
            return self._lines[self._pos]
        return None


# ===========================================================================
# PARSER
# ===========================================================================

class RawParser:
    """
    PSS/E RAW v33 parser.

    All public interaction is through the class method::

        case = RawParser.load(path)

    The returned ``PowerSystemCase`` is fully populated and ready
    to pass to the solvers.
    """

    # -----------------------------------------------------------------------
    # PUBLIC ENTRY POINT
    # -----------------------------------------------------------------------

    @classmethod
    def load(cls, path: str) -> PowerSystemCase:
        """
        Parse a PSS/E v33 .raw file and return a populated PowerSystemCase.

        Parameters
        ----------
        path : str or Path
            Path to the .raw file.

        Returns
        -------
        PowerSystemCase
        """
        parser = cls(path)
        return parser._parse()

    # -----------------------------------------------------------------------
    # INTERNAL
    # -----------------------------------------------------------------------

    def __init__(self, path: str):
        self._path  = Path(path)
        self._lines: List[str] = []
        self._pos   = 0          # current line pointer
        self._case: Optional[PowerSystemCase] = None

        # Counters for auto-generating branch_ids
        self._branch_count = 0

        # Counter / base id for fictitious star-point buses created for
        # three-winding transformers. The base is computed lazily once
        # all real buses have been parsed, so it can be placed safely
        # above every real bus id in the case.
        self._star_bus_count   = 0
        self._star_bus_id_base: Optional[int] = None

    # -----------------------------------------------------------------------

    def _parse(self) -> PowerSystemCase:
        with open(self._path, "r", encoding="utf-8", errors="replace") as fh:
            self._lines = fh.readlines()

        self._pos = 0
        self._parse_header()
        self._parse_buses()
        self._parse_loads()
        self._parse_fixed_shunts()
        self._parse_generators()
        self._parse_branches()
        self._parse_transformers()
        # Remaining sections skipped

        self._post_process()
        return self._case

    # -----------------------------------------------------------------------
    # HEADER  (line 0)
    # -----------------------------------------------------------------------

    def _parse_header(self):
        """
        v33 header format:
            ic, sbase, rev, xfrrat, nxfrat, basfrq  / comment

        Example:
            0,    100.00, 33, 0, 0, 60.00       / October 26, 2023 ...
        """
        line = _strip_comment(self._lines[self._pos])
        self._pos += 1

        f = _fields(line)
        # f[0] = ic (0=new case), f[1] = sbase MVA, f[2] = rev
        sbase = _float(f[1]) if len(f) > 1 else 100.0
        name  = self._path.stem

        self._case = PowerSystemCase(name=name, base_mva=sbase)

    # -----------------------------------------------------------------------
    # BUSES
    # -----------------------------------------------------------------------

    def _parse_buses(self):
        """
        v33 bus record (comma-delimited, one line):

            I, 'NAME', BASKV, IDE, AREA, ZONE, OWNER, VM, VA,
            NVHI, NVLO, EVHI, EVLO

        Fields used:
            I     — bus number (integer ID)
            NAME  — bus name (up to 12 chars, quoted)
            BASKV — base kV
            IDE   — bus type (1=PQ, 2=PV, 3=slack, 4=isolated)
            VM    — per-unit voltage magnitude
            VA    — voltage angle [degrees]
            NVHI  — normal voltage high limit [pu]
            NVLO  — normal voltage low limit  [pu]
        """
        reader = _SectionReader(self._lines, self._pos)

        for line, _ in reader:
            f = _fields(line)

            bus_id   = _int(f[0])
            name     = f[1] if len(f) > 1 else str(bus_id)
            ide      = _int(f[3]) if len(f) > 3 else 1
            vm       = _float(f[7])  if len(f) > 7  else 1.0
            va       = _float(f[8])  if len(f) > 8  else 0.0
            nvhi     = _float(f[9])  if len(f) > 9  else 1.10
            nvlo     = _float(f[10]) if len(f) > 10 else 0.90

            bus          = Bus(bus_id=bus_id, idx=bus_id - 1, name=name)
            bus.bus_type = _BUS_TYPE.get(ide, "PQ")
            bus.vm       = vm
            bus.va       = va
            bus.vmax     = nvhi
            bus.vmin     = nvlo

            self._case.add_bus(bus)

        self._pos = reader.pos

    # -----------------------------------------------------------------------
    # LOADS
    # -----------------------------------------------------------------------

    def _parse_loads(self):
        """
        v33 load record:

            I, ID, STATUS, AREA, ZONE, PL, QL, IP, IQ, YP, YQ, OWNER, SCALE, INTRPT

        Fields used:
            I      — bus number
            STATUS — 1=in-service
            PL     — active load [MW]
            QL     — reactive load [MVAR]

        Multiple loads at the same bus are summed into Bus.pd / Bus.qd.
        Only constant-power component (PL, QL) is used; ZIP components
        (IP, IQ, YP, YQ) are ignored — extend here if needed.
        """
        reader = _SectionReader(self._lines, self._pos)

        for line, _ in reader:
            f = _fields(line)

            bus_id = _int(f[0])
            status = _int(f[2]) if len(f) > 2 else 1
            pl     = _float(f[5]) if len(f) > 5 else 0.0
            ql     = _float(f[6]) if len(f) > 6 else 0.0

            if status != 1:
                continue    # out-of-service load

            if bus_id not in self._case.buses:
                raise ValueError(
                    f"Load record references unknown bus {bus_id}"
                )

            bus      = self._case.buses[bus_id]
            bus.pd  += pl
            bus.qd  += ql

        self._pos = reader.pos

    # -----------------------------------------------------------------------
    # FIXED SHUNTS  (skip — add to Bus.gs/bs if needed)
    # -----------------------------------------------------------------------

    def _parse_fixed_shunts(self):
        """
        v33 fixed shunt record:
            I, ID, STATUS, GL, BL

        Currently stored in Bus.gs / Bus.bs.
        """
        reader = _SectionReader(self._lines, self._pos)

        for line, _ in reader:
            f = _fields(line)

            bus_id = _int(f[0])
            status = _int(f[2]) if len(f) > 2 else 1
            gl     = _float(f[3]) if len(f) > 3 else 0.0
            bl     = _float(f[4]) if len(f) > 4 else 0.0

            if status != 1:
                continue

            if bus_id in self._case.buses:
                self._case.buses[bus_id].gs += gl
                self._case.buses[bus_id].bs += bl

        self._pos = reader.pos

    # -----------------------------------------------------------------------
    # GENERATORS
    # -----------------------------------------------------------------------

    def _parse_generators(self):
        """
        v33 generator record (one line):

            I, ID, PG, QG, QT, QB, VS, IREG, MBASE,
            ZR, ZX, RT, XT, GTAP, STAT, RMPCT, PT, PB, ...

        Fields used:
            I    — bus number
            PG   — active power output [MW]
            QG   — reactive power output [MVAR]
            QT   — max reactive [MVAR]
            QB   — min reactive [MVAR]
            VS   — voltage setpoint [pu]
            STAT — status (1=in-service)
            PT   — max active power [MW]   (Pmax)
            PB   — min active power [MW]   (Pmin)
            ZX   — subtransient/transient reactance [pu on MBASE]

        Multiple generators at the same bus are summed into Bus.pg,
        and the bus is promoted to PV (or kept SLACK).

        ZX (field index 9, 0-based) is stored as Bus.xpd.  If multiple
        generators share a bus the last one written wins — a simplification
        acceptable for the classical machine model which treats each
        generator bus as a single equivalent machine.
        """
        reader = _SectionReader(self._lines, self._pos)

        for line, _ in reader:
            f = _fields(line)

            bus_id = _int(f[0])
            pg     = _float(f[2])  if len(f) > 2  else 0.0
            qg     = _float(f[3])  if len(f) > 3  else 0.0
            qt     = _float(f[4])  if len(f) > 4  else 999.0
            qb     = _float(f[5])  if len(f) > 5  else -999.0
            vs     = _float(f[6])  if len(f) > 6  else 1.0
            stat   = _int(f[14])   if len(f) > 14 else 1
            pt     = _float(f[16]) if len(f) > 16 else 9999.0
            pb     = _float(f[17]) if len(f) > 17 else 0.0
            zx     = _float(f[9])  if len(f) > 9  else 0.2

            if stat != 1:
                continue    # out-of-service generator

            if bus_id not in self._case.buses:
                raise ValueError(
                    f"Generator record references unknown bus {bus_id}"
                )

            bus = self._case.buses[bus_id]

            # Accumulate generation (multiple units at same bus)
            bus.pg     += pg
            bus.qg     += qg
            bus.pg_max += pt
            bus.pg_min  = min(bus.pg_min + pb, bus.pg_max)
            bus.qg_max  = max(bus.qg_max, qt)
            bus.qg_min  = min(bus.qg_min, qb)
            bus.vm      = vs        # voltage setpoint from generator

            # Transient reactance — last generator at bus wins
            if abs(zx) > 1e-6:
                bus.xpd = zx

            # Promote bus type if not already SLACK
            if bus.bus_type == "PQ":
                bus.bus_type = "PV"

        self._pos = reader.pos

    # -----------------------------------------------------------------------
    # BRANCHES
    # -----------------------------------------------------------------------

    def _parse_branches(self):
        """
        v33 branch record (one line):

            I, J, CKT, R, X, B, RATEA, RATEB, RATEC,
            GI, BI, GJ, BJ, ST, MET, LEN, O1, F1, ...

        Fields used:
            I     — from-bus number
            J     — to-bus number
            CKT   — circuit identifier (string, used in branch name)
            R     — resistance [pu]
            X     — reactance [pu]
            B     — total charging susceptance [pu]
            RATEA — thermal rating A [MVA]
            ST    — status (field index 13; element 0 = 1 in-service)

        Parallel circuits (same I-J pair, different CKT) become
        separate Branch objects with unique branch_ids.
        """
        reader = _SectionReader(self._lines, self._pos)

        for line, _ in reader:
            f = _fields(line)

            from_bus = _int(f[0])
            to_bus   = _int(f[1])
            ckt      = f[2] if len(f) > 2 else "1"
            r        = _float(f[3]) if len(f) > 3 else 0.0
            x        = _float(f[4]) if len(f) > 4 else 0.01
            b        = _float(f[5]) if len(f) > 5 else 0.0
            ratea    = _float(f[6]) if len(f) > 6 else 9999.0

            # Status: field 13, but it appears as "1,1" in the raw —
            # the parser will have split this into f[13]="1" f[14]="1".
            # The first element is the in/out status flag.
            st = _int(f[13]) if len(f) > 13 else 1

            if st != 1:
                continue    # out-of-service branch

            self._branch_count += 1
            branch_id = self._branch_count
            name      = f"Br-{from_bus}-{to_bus}-{ckt}"

            br          = Branch(branch_id=branch_id, from_bus=from_bus,
                                 to_bus=to_bus, idx=branch_id - 1, name=name)
            br.r        = r
            br.x        = x if abs(x) > 1e-8 else 1e-4   # guard zero reactance
            br.b        = b
            br.rateA    = ratea
            br.flow_max =  ratea
            br.flow_min = -ratea
            br.weight   = 1.0 / br.x

            self._case.add_edge(br)

        self._pos = reader.pos

    # -----------------------------------------------------------------------
    # TRANSFORMERS
    # -----------------------------------------------------------------------

    def _parse_transformers(self):
        """
        v33 two-winding transformer record — 4 lines per transformer:

        Line 1  (identification):
            I, J, K, CKT, CW, CZ, CM, MAG1, MAG2, NMETR, 'NAME', STAT, ...

        Line 2  (impedance):
            R1-2, X1-2, SBASE1-2

        Line 3  (winding 1 data):
            WINDV1, NOMV1, ANG1, RATA1, RATB1, RATC1, COD1, CONT1,
            RMA1, RMI1, VMA1, VMI1, NTP1, TAB1, CR1, CX1, CNXA1

        Line 4  (winding 2 data):
            WINDV2, NOMV2

        For two-winding transformers K=0.
        Three-winding transformers (K≠0) span 5 lines instead of 4
        (an extra winding-3 data line) and are handled by
        ``_parse_3w_transformer`` — see that method's docstring for the
        modelling approach.

        The two-winding transformer is modelled as a Branch with:
            r    = R1-2  (series resistance, pu on SBASE1-2)
            x    = X1-2  (series reactance)
            b    = 0     (magnetising admittance neglected unless MAG1/MAG2)
            tap  = WINDV1 / WINDV2   (off-nominal turns ratio)
            shift= ANG1  [degrees]   (phase shift)
            rateA= RATA1
        """
        reader = _SectionReader(self._lines, self._pos)

        # Place fictitious star-point buses (for 3-winding transformers)
        # safely above every real bus id already parsed into the case.
        if self._star_bus_id_base is None:
            self._star_bus_id_base = max(self._case.buses.keys(), default=0) + 900000

        while True:
            # ── line 1: identification ──────────────────────────────────────
            try:
                line1, _ = next(reader)
            except StopIteration:
                break

            f1 = _fields(line1)

            from_bus = _int(f1[0])
            to_bus   = _int(f1[1])
            k        = _int(f1[2]) if len(f1) > 2 else 0
            ckt      = f1[3]       if len(f1) > 3 else "1"
            stat     = _int(f1[11]) if len(f1) > 11 else 1

            if k != 0:
                # Three-winding transformer — handled separately since it
                # spans 5 lines and is modelled with a star-point bus.
                self._parse_3w_transformer(f1, reader)
                continue

            # ── line 2: impedance ───────────────────────────────────────────
            line2_raw = self._lines[reader.pos]
            reader._pos += 1
            line2 = _strip_comment(line2_raw)
            f2    = _fields(line2)

            r12    = _float(f2[0]) if len(f2) > 0 else 0.0
            x12    = _float(f2[1]) if len(f2) > 1 else 0.01

            # ── line 3: winding 1 ───────────────────────────────────────────
            line3_raw = self._lines[reader.pos]
            reader._pos += 1
            line3 = _strip_comment(line3_raw)
            f3    = _fields(line3)

            windv1 = _float(f3[0]) if len(f3) > 0 else 1.0
            ang1   = _float(f3[2]) if len(f3) > 2 else 0.0
            rata1  = _float(f3[3]) if len(f3) > 3 else 9999.0

            # ── line 4: winding 2 ───────────────────────────────────────────
            line4_raw = self._lines[reader.pos]
            reader._pos += 1
            line4 = _strip_comment(line4_raw)
            f4    = _fields(line4)

            windv2 = _float(f4[0]) if len(f4) > 0 else 1.0

            if stat != 1:
                continue    # out-of-service transformer

            tap = windv1 / windv2 if abs(windv2) > 1e-8 else 1.0

            self._branch_count += 1
            branch_id = self._branch_count
            name      = f"Tr-{from_bus}-{to_bus}-{ckt}"

            br          = Branch(branch_id=branch_id, from_bus=from_bus,
                                 to_bus=to_bus, idx=branch_id - 1, name=name)
            br.r        = r12
            br.x        = x12 if abs(x12) > 1e-8 else 1e-4
            br.b        = 0.0
            br.tap      = tap
            br.shift    = ang1
            br.rateA    = rata1
            br.flow_max =  rata1
            br.flow_min = -rata1
            br.weight   = 1.0 / br.x

            self._case.add_edge(br)

        self._pos = reader.pos

    # -----------------------------------------------------------------------
    # THREE-WINDING TRANSFORMERS
    # -----------------------------------------------------------------------

    def _parse_3w_transformer(self, f1: List[str], reader: "_SectionReader"):
        """
        Parse a three-winding transformer record.

        ``f1`` is the already-parsed field list of line 1 (the ID line);
        ``reader`` is positioned right after line 1, so this method reads
        the remaining 4 lines of the record directly off ``self._lines``.

        v33 three-winding transformer record layout:

        Line 1  (identification):
            I, J, K, CKT, CW, CZ, CM, MAG1, MAG2, NMETR, 'NAME', STAT,
            O1, F1, O2, F2, O3, F3, O4, F4, 'VECGRP'

        Line 2  (impedances, star-point voltage/angle):
            R1-2, X1-2, SBASE1-2, R2-3, X2-3, SBASE2-3,
            R3-1, X3-1, SBASE3-1, VMSTAR, ANSTAR

        Line 3  (winding 1 data):
            WINDV1, NOMV1, ANG1, RATA1, RATB1, RATC1, COD1, CONT1, ...

        Line 4  (winding 2 data):
            WINDV2, NOMV2, ANG2, RATA2, RATB2, RATC2, COD2, CONT2, ...

        Line 5  (winding 3 data):
            WINDV3, NOMV3, ANG3, RATA3, RATB3, RATC3, COD3, CONT3, ...

        Modelling
        ---------
        The unit is represented with the standard star ("T") equivalent:
        a fictitious internal bus is created at the star point, and three
        two-winding branches connect buses I, J, K to it. The star-leg
        impedances are obtained from the three measured inter-winding
        impedances (each converted onto the case's system MVA base,
        assuming nominal voltage bases) via the usual delta -> star
        conversion:

            Z1 = 0.5 * (Z12 + Z31 - Z23)
            Z2 = 0.5 * (Z12 + Z23 - Z31)
            Z3 = 0.5 * (Z23 + Z31 - Z12)

        Since Z12 = Z1 + Z2, Z23 = Z2 + Z3, Z31 = Z3 + Z1 is a linear
        system, R and X can be solved independently with the same
        formulas. Each leg's tap ratio is WINDVn / VMSTAR (the star bus
        is nominally 1.0 pu, so this reduces to WINDVn when VMSTAR is
        left at its default of 1.0), and each leg's phase shift is that
        winding's ANGn.

        The star-point bus is given a synthetic id, offset well above
        every real bus id in the case (see ``self._star_bus_id_base``),
        to avoid collisions.
        """
        from_bus  = _int(f1[0])
        to_bus    = _int(f1[1])
        third_bus = _int(f1[2])
        ckt       = f1[3]       if len(f1) > 3  else "1"
        stat      = _int(f1[11]) if len(f1) > 11 else 1

        # ── line 2: impedances ──────────────────────────────────────────────
        line2 = _strip_comment(self._lines[reader.pos]); reader._pos += 1
        f2 = _fields(line2)

        r12     = _float(f2[0]) if len(f2) > 0 else 0.0
        x12     = _float(f2[1]) if len(f2) > 1 else 0.01
        sbase12 = _float(f2[2]) if len(f2) > 2 else self._case.base_mva
        r23     = _float(f2[3]) if len(f2) > 3 else 0.0
        x23     = _float(f2[4]) if len(f2) > 4 else 0.01
        sbase23 = _float(f2[5]) if len(f2) > 5 else self._case.base_mva
        r31     = _float(f2[6]) if len(f2) > 6 else 0.0
        x31     = _float(f2[7]) if len(f2) > 7 else 0.01
        sbase31 = _float(f2[8]) if len(f2) > 8 else self._case.base_mva
        vmstar  = _float(f2[9])  if len(f2) > 9  else 1.0
        anstar  = _float(f2[10]) if len(f2) > 10 else 0.0

        # ── line 3: winding 1 ───────────────────────────────────────────────
        line3 = _strip_comment(self._lines[reader.pos]); reader._pos += 1
        f3 = _fields(line3)
        windv1 = _float(f3[0]) if len(f3) > 0 else 1.0
        ang1   = _float(f3[2]) if len(f3) > 2 else 0.0
        rata1  = _float(f3[3]) if len(f3) > 3 else 9999.0

        # ── line 4: winding 2 ───────────────────────────────────────────────
        line4 = _strip_comment(self._lines[reader.pos]); reader._pos += 1
        f4 = _fields(line4)
        windv2 = _float(f4[0]) if len(f4) > 0 else 1.0
        ang2   = _float(f4[2]) if len(f4) > 2 else 0.0
        rata2  = _float(f4[3]) if len(f4) > 3 else 9999.0

        # ── line 5: winding 3 ───────────────────────────────────────────────
        line5 = _strip_comment(self._lines[reader.pos]); reader._pos += 1
        f5 = _fields(line5)
        windv3 = _float(f5[0]) if len(f5) > 0 else 1.0
        ang3   = _float(f5[2]) if len(f5) > 2 else 0.0
        rata3  = _float(f5[3]) if len(f5) > 3 else 9999.0

        if stat != 1:
            return    # whole unit out of service — nothing to add

        for bus_id in (from_bus, to_bus, third_bus):
            if bus_id not in self._case.buses:
                raise ValueError(
                    f"3-winding transformer record references unknown bus {bus_id}"
                )

        # ── convert each inter-winding impedance onto the system MVA base ──
        sbase_sys = self._case.base_mva

        def _to_system_base(r, x, sbase_given):
            sbase_given = sbase_given if sbase_given > 1e-8 else sbase_sys
            scale = sbase_sys / sbase_given
            return r * scale, x * scale

        r12, x12 = _to_system_base(r12, x12, sbase12)
        r23, x23 = _to_system_base(r23, x23, sbase23)
        r31, x31 = _to_system_base(r31, x31, sbase31)

        # ── delta -> star conversion for the three legs ─────────────────────
        r1 = 0.5 * (r12 + r31 - r23)
        x1 = 0.5 * (x12 + x31 - x23)
        r2 = 0.5 * (r12 + r23 - r31)
        x2 = 0.5 * (x12 + x23 - x31)
        r3 = 0.5 * (r23 + r31 - r12)
        x3 = 0.5 * (x23 + x31 - x12)

        # ── fictitious star-point bus ────────────────────────────────────────
        self._star_bus_count += 1
        star_id  = self._star_bus_id_base + self._star_bus_count
        star_bus = Bus(bus_id=star_id, idx=len(self._case.buses),
                        name=f"STAR-{from_bus}-{to_bus}-{third_bus}")
        star_bus.bus_type = "PQ"
        star_bus.vm   = vmstar
        star_bus.va   = anstar
        star_bus.vmax = 1.5
        star_bus.vmin = 0.5
        self._case.add_bus(star_bus)

        # ── one branch per winding, from real bus -> star bus ───────────────
        legs = [
            (from_bus,  r1, x1, windv1, ang1, rata1),
            (to_bus,    r2, x2, windv2, ang2, rata2),
            (third_bus, r3, x3, windv3, ang3, rata3),
        ]

        for bus_id, r, x, windv, ang, rate in legs:
            self._branch_count += 1
            branch_id = self._branch_count
            name      = f"Tr3-{from_bus}-{to_bus}-{third_bus}-{ckt}-leg{bus_id}"

            br          = Branch(branch_id=branch_id, from_bus=bus_id,
                                 to_bus=star_id, idx=branch_id - 1, name=name)
            br.r        = r
            br.x        = x if abs(x) > 1e-8 else 1e-4
            br.b        = 0.0
            br.tap      = windv / vmstar if abs(vmstar) > 1e-8 else windv
            br.shift    = ang
            br.rateA    = rate
            br.flow_max =  rate
            br.flow_min = -rate
            br.weight   = 1.0 / br.x

            self._case.add_edge(br)

    # -----------------------------------------------------------------------
    # POST-PROCESSING
    # -----------------------------------------------------------------------

    def _post_process(self):
        """
        Assign sequential idx values and identify the slack bus.

        In a v33 file the slack bus has IDE=3.  Your solvers expect
        exactly one SLACK bus.  If none is found, bus with the highest
        Pg is promoted.
        """
        # Re-index buses 0..N-1 in insertion order
        for new_idx, bus in enumerate(self._case.buses.values()):
            bus.idx = new_idx

        # Re-index branches
        for new_idx, br in enumerate(self._case.branches.values()):
            br.idx = new_idx

        # Verify exactly one SLACK
        slacks = [b for b in self._case.buses.values() if b.bus_type == "SLACK"]
        if len(slacks) == 0:
            # Promote the highest-Pg generator bus
            gen_buses = [b for b in self._case.buses.values() if b.pg > 0]
            if gen_buses:
                fallback = max(gen_buses, key=lambda b: b.pg)
                fallback.bus_type = "SLACK"
        elif len(slacks) > 1:
            # Keep the first; demote the rest to PV
            for bus in slacks[1:]:
                bus.bus_type = "PV"

    # -----------------------------------------------------------------------
    # VALIDATION REPORT
    # -----------------------------------------------------------------------

    @staticmethod
    def validate(case: PowerSystemCase) -> bool:
        """
        Run basic sanity checks on a parsed case and print a report.

        Returns True if all checks pass.
        """
        ok = True
        errors = []

        # 1. Exactly one slack
        slacks = [b for b in case.buses.values() if b.bus_type == "SLACK"]
        if len(slacks) != 1:
            errors.append(f"Expected 1 SLACK bus, found {len(slacks)}")
            ok = False

        # 2. All branch endpoints exist
        for br in case.branches.values():
            if br.from_bus not in case.buses:
                errors.append(f"Branch {br.branch_id}: from_bus {br.from_bus} not in buses")
                ok = False
            if br.to_bus not in case.buses:
                errors.append(f"Branch {br.branch_id}: to_bus {br.to_bus} not in buses")
                ok = False

        # 3. No zero reactance
        for br in case.branches.values():
            if abs(br.x) < 1e-8:
                errors.append(f"Branch {br.branch_id} ({br.from_bus}→{br.to_bus}): x≈0")
                ok = False

        # 4. Load/generation balance (rough)
        total_load = sum(b.pd for b in case.buses.values())
        total_gen  = sum(b.pg for b in case.buses.values())

        print()
        print("=" * 55)
        print(f"RAW PARSER VALIDATION — {case.name}")
        print("=" * 55)
        print(f"  Buses      : {case.bus_count()}")
        print(f"  Branches   : {case.branch_count()}")
        print(f"  SLACK buses: {len(slacks)}")
        print(f"  PV buses   : {sum(1 for b in case.buses.values() if b.bus_type == 'PV')}")
        print(f"  PQ buses   : {sum(1 for b in case.buses.values() if b.bus_type == 'PQ')}")
        print(f"  Total load : {total_load:.1f} MW")
        print(f"  Total gen  : {total_gen:.1f} MW")
        print(f"  Base MVA   : {case.base_mva}")

        if errors:
            print(f"\n  ERRORS ({len(errors)}):")
            for e in errors:
                print(f"    ✗ {e}")
        else:
            print("\n  All checks passed ✓")

        return ok