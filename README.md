# PSALL

**Power System Analysis Lab Light (PSALL)** is a Python package for
power system analysis, optimization, electricity market simulation, and
small-signal stability analysis.


## Usage
PSALL package can be used in two equivalent ways.

### Programmatic API

Import Runner classes directly into Python.

```python
from psall.runners import DCPFRunner

runner = DCPFRunner("case.json")
runner.load()

results = runner.run()
```

### Command-Line Interface (CLI)

Run analyses directly from the terminal using the `psall` command.


```bash
psall run --case case.json --solver dcpf
```




The Python API and CLI both invoke the same underlying Runner classes. The
CLI is simply a thin wrapper around the programmatic API, so both interfaces
produce identical results.

The user is also able to use the modules inside the repo to 
to develop more diverse work flows. 

The backbone of PSALL are the Bus, Branch, and PowerSystemCase 
objects. 

The main object to run the code is PowerSystemCase. PowerSystemCase contains the 
Bus and Branch represenation of the network. The user can also import the .raw file based 
on PSSE v.33 and there is a RawParser object which converts the Raw file into PowerSystemCase object. 




---

## Prerequisites

Install the package

```bash
pip install -e .
```

The examples assume the following input files are available.

```
cases/
└── case20bus/
    ├── case20bus.json
    └── market20bus.json
```

- `case20bus.json` is generated using `case_serializer.case_to_json_file()`.
- `market20bus.json` is generated using `market_serializer.snapshot_to_json_file()`.

---

## Input Data

PSALL supports three methods for creating a network case.

### 1. Import a PSS®E RAW File

```
PSS/E .raw
      │
      ▼
RawParser.load()
      │
      ▼
PowerSystemCase
      │
      ▼
case_to_json_file()
      │
      ▼
case.json
```

The RAW parser currently supports (Case identification, Bus data, Load data, Generator data, Branch data, Two-winding transformer data).
Fixed shunt records are currently skipped. Three-winding transformers are not yet supported.

Example

```python
from core_power_system.utils.raw_parser import RawParser

case = RawParser.load("case.raw")
case.summary()
```

or

```python
from core_power_system.utils.raw_parser import RawParser
from core_power_system.utils.case_serializer import (
    case_to_json_file,
    validate_roundtrip,
)

case = RawParser.load("cases/raw.raw")

RawParser.validate(case)

case_to_json_file(case, CASE_PATH)

validate_roundtrip(case)
```

---

### 2. Build the Network in Python

```
Bus / Branch / PowerSystemCase
              │
              ▼
case_to_json_file()
              │
              ▼
case.json
```

Construct a network directly using PSALL's object-oriented data model, then
serialize it into the native JSON format.

```python
from cases.case20bus import case

case.validate()

case_to_json_file(case, CASE_PATH)

validate_roundtrip(case)
```

---

### 3. Load an Existing JSON Case

```
case.json
    │
    ▼
Runner
```

If a serialized network already exists, simply provide it to any Runner or
the command-line interface.

```python
runner = DCPFRunner("case.json")
runner.load()
```

---

## Market Participants

Market data is stored separately from the electrical network.

Since PSS®E RAW files do not contain generator offer curves or demand bids,
market participants are always created in Python and serialized using
`market_serializer`.

A market snapshot typically includes

- Generator Companies (GenCos)
- Load-Serving Entities (LSEs)
- Generator offer curves
- Demand bid curves

```python
snapshot_to_json_file(
    all_gencos=[...],
    all_lses=[...],
    path=MARKET_PATH,
)
```

---

# Power System Analysis

Once a `PowerSystemCase` has been created, it can be used as the common input to all power system analysis
modules provided by PSALL.

The `PowerSystemCase` object serves as the central data model of the package.
It contains the complete network representation, including buses, branches,
generators, transformers, loads, and all associated electrical parameters.


The following steady-state analysis modules are currently available:

- DC Power Flow (DCPF)
- DC Optimal Power Flow (DCOPF)
- Security-Constrained Economic Dispatch (SCED)

Each solver operates on the same `PowerSystemCase` object and returns the
computed operating point together with detailed summary reports.

---

## DC Power Flow (DCPF)

The DC Power Flow solver computes the steady-state operating point of the
network under the standard DC power flow assumptions. The solution includes

- Bus voltage angles
- Active power injections
- Branch power flows
- Network loading

Example

```python
from core_power_system.utils.raw_parser import RawParser
from software.core_power_system.solvers.dcpf_solver import DCPFSolver
from software.core_plot.graph_plot import GraphPlot

case = RawParser.load("network.raw")
RawParser.validate(case)

solver = DCPFSolver(case)
solver.solve()
solver.summary()

plot = GraphPlot(case)
plot.show_interactive()
plot.show()
plot.save("dcpf.pdf")
```

---

## DC Optimal Power Flow (DCOPF)

The DC Optimal Power Flow solver determines the minimum-cost generation
dispatch while satisfying

- Generator operating limits
- Power balance constraints
- Transmission line thermal limits

The solver computes the economically optimal dispatch together with the
resulting network operating point and Locational Marginal Prices (LMPs).

Example

```python
from software.core_power_system.solvers.dcopf_solver import DCOPFSolver

case = RawParser.load("network.raw")
RawParser.validate(case)

solver = DCOPFSolver(case)
solver.solve()
solver.summary()

plot = GraphPlot(case)
plot.show_interactive()
plot.show()
plot.save("dcopf.pdf")
```

---

## Security-Constrained Economic Dispatch (SCED)

The SCED solver performs optimal generator dispatch while satisfying network
constraints. Unlike the market-based formulation, this solver uses
generator quadratic cost functions defined directly in the network model
rather than market offer curves.

After solving the optimization problem, the generator dispatch can be written
back into the `PowerSystemCase`, allowing the updated operating point to be
used by subsequent analyses or visualization tools.

Example

```python
from software.core_power_system.solvers.sced_solver import SCEDSolver

case = RawParser.load("network.raw")
RawParser.validate(case)

solver = SCEDSolver(case)

solver.solve()

solver.update_case()

solver.summary()

plot = GraphPlot(case)
plot.show_interactive()
plot.show()
plot.save("sced.pdf")
```

---

# Electricity Market Simulation

In addition to traditional power system analysis, **PSALL** provides a comprehensive
electricity market simulation framework for studying wholesale electricity markets, 
economic dispatch, market clearing, congestion management, settlement, and financial 
transmission products.

Unlike conventional power flow and optimal power flow studies,
market simulations separate the **physical transmission network**
from the **economic market layer**. 
The transmission network is represented by a `PowerSystemCase`, 
while market behavior is modeled independently through market participant objects.

This separation enables the same transmission network to be reused across 
multiple market scenarios by simply changing participant offers, demand bids, 
or market assumptions, making it straightforward to evaluate different market 
conditions without modifying the underlying power system model.

---

## Market Architecture

```text
                    Physical Network
                 (PowerSystemCase)
                          │
                          ▼
              Network Constraints
   (Topology, PTDFs, Thermal Limits, N-1 Security)
                          │
                          ▼
                 Market Participants
        ┌─────────────────┴─────────────────┐
        │                                   │
        ▼                                   ▼
 Generator Companies                  Load-Serving Entities
     (Offer Curves)                      (Demand Bids)
        │                                   │
        └─────────────────┬─────────────────┘
                          ▼
                SCED-Econ Market Clearing
                          │
        ┌─────────────────┼─────────────────┐
        ▼                 ▼                 ▼
 Generator Dispatch  Demand Clearing  Power Flows
                          │
                          ▼
             Locational Marginal Prices
                          │
                          ▼
                 Market Settlement
                          │
        ┌─────────────────┼─────────────────┐
        ▼                 ▼                 ▼
 Generator         Consumer          Congestion
 Revenues          Payments             Rent
                          │
                          ▼
          Market Analytics & Financial Products
```

---

## Market Participants

Market behavior is represented through participant objects that encapsulate economic decisions independently of the transmission network.

### Generator Companies (GenCos)

Generator companies own one or more generating units and submit **multi-block supply offer curves** representing the quantity of energy offered at different prices.

The framework supports:

- Multiple generators per company
- Piecewise-linear offer curves
- Incremental production costs
- Baseload, intermediate, and peaking generation
- Strategic bidding studies

---

### Load-Serving Entities (LSEs)

Load-serving entities represent electricity consumers or retailers through **multi-block demand bid curves** describing their willingness to purchase energy at different prices.

The framework supports:

- Multiple load buses per participant
- Piecewise-linear demand bids
- Elastic demand modeling
- Demand response studies
- Consumer surplus analysis
- Load curtailment

---

### Financial Transmission Rights (FTRs)

Financial Transmission Rights (FTRs) provide a mechanism for studying congestion hedging strategies and transmission rights valuation.

PSALL supports:

- FTR portfolio construction
- Settlement using realized LMP differences
- Portfolio valuation
- Market opportunity analysis
- Congestion hedge evaluation

---

### Virtual Traders

Virtual traders participate using **INC** and **DEC** virtual bids to study arbitrage opportunities between day-ahead and real-time markets.

Capabilities include:

- Increment (INC) positions
- Decrement (DEC) positions
- Settlement calculations
- Profit and loss analysis
- Constraint-aware trading strategies

---


# Market Clearing

Market clearing is performed using the **SCED-Econ** solver.

SCED-Econ extends the traditional Security-Constrained Economic Dispatch (SCED) formulation by replacing quadratic generator production cost functions with market-based generator offer curves and demand bid curves while preserving the physical transmission network constraints.

The optimization simultaneously determines:

- Generator dispatch
- Cleared demand
- Power flows
- Bus voltage angles
- Locational Marginal Prices (LMPs)
- Transmission congestion

The solver can be executed in either:

- Base-case operation
- N-1 security-constrained operation

allowing users to investigate the economic effects of transmission security requirements on dispatch decisions and market prices.

---

# Market Settlement

Following market clearing, PSALL performs settlement for all market participants.

The settlement framework computes:

### Generator Settlement

- Cleared generation
- Generator revenues
- Production costs
- Operating margins
- Company-level summaries

### Consumer Settlement

- Cleared demand
- Consumer payments
- Consumer surplus
- Demand curtailment

### Market Settlement

- Total generation
- Total served demand
- Total curtailed demand
- Congestion rents
- Revenue adequacy

These calculations provide a complete accounting of market transactions following dispatch.

---

# Congestion Analysis

PSALL includes an extensive congestion analysis toolkit for understanding the interaction between network constraints and market outcomes.

Available analyses include:

- Branch loading reports
- Binding transmission constraints
- Shadow prices
- PTDF sensitivity analysis
- Critical bus identification
- Transaction impact analysis
- Injection sensitivity analysis
- Congested branch identification
- N-1 contingency ranking

These tools provide insight into how transmission constraints influence dispatch, congestion patterns, and nodal electricity prices.

---

# Financial Market Analysis

Using the market-clearing results, PSALL supports the simulation of several financial market participants.

Available analyses include:

- Financial Transmission Right (FTR) valuation
- Virtual trading settlement
- Congestion trading strategies
- Portfolio profit and loss
- Market opportunity identification

This allows users to study the interaction between physical transmission constraints and financial electricity markets within a unified simulation environment.

---

# Typical Workflow

```text
                PowerSystemCase
                       │
                       ▼
          Build Market Participants
                       │
        ┌──────────────┴──────────────┐
        ▼                             ▼
 Generator Offer Curves        Demand Bid Curves
        │                             │
        └──────────────┬──────────────┘
                       ▼
              SCED-Econ Market Clearing
                       │
                       ▼
         Locational Marginal Prices (LMPs)
                       │
                       ▼
              Market Settlement Engine
                       │
                       ▼
             Congestion & Market Analysis
                       │
                       ▼
         Financial Market Participant Analysis
                       │
                       ▼
          Reports, Visualization, JSON Export
```
