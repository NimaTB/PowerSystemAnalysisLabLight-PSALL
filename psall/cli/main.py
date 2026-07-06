"""
psall/cli/main.py
=================
Entry point for the `psall` command.

    psall run --case cases/case20bus.json --solver dcpf
    psall run --case cases/case20bus.json --solver dcopf
    psall run --case cases/case20bus.json --solver sced
    psall run --case cases/case20bus.json --market cases/market.json --solver sced_econ
    psall run --case cases/case20bus.json --solver ssm
    psall run --case cases/case20bus.json --market cases/market.json --solver all

    # Verbosity
    psall run --case c.json --solver dcpf --quiet
    psall run --case c.json --solver dcpf --verbose
    psall run --case c.json --solver dcpf --log warning
    psall run --case c.json --solver sced_econ --quiet-market
    psall run --case c.json --solver sced_econ --verbose-solver --quiet-market

    # Solver options
    psall run --case c.json --solver dcpf --plot
    psall run --case c.json --solver sced_econ --n1
    psall run --case c.json --solver ssm --no-time-domain
    psall run --case c.json --solver ssm --disturbance 0.10 --t-end 30

    # SSM plotting
    psall run --case c.json --solver ssm --plot                   # static matplotlib
    psall run --case c.json --solver ssm --plot --interactive     # D3 browser, blocks until Ctrl-C
    psall run --case c.json --solver ssm --plot --save-plots      # static + save to gplots/
"""

import argparse
import sys

SOLVERS = ["dcpf", "dcopf", "sced", "sced_econ", "ssm", "all"]
_KNOWN_MODULES = ["solver", "market", "ssm", "io", "case", "plot"]


# ---------------------------------------------------------------------------
# PARSER
# ---------------------------------------------------------------------------

def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="psall",
        description="Power System Analyzer — run solvers from the command line",
    )
    sub = p.add_subparsers(dest="command", required=True)

    # ── psall run ─────────────────────────────────────────────────────────
    run = sub.add_parser("run", help="Run a power-system solver")

    run.add_argument(
        "--case", required=True, metavar="PATH",
        help="Path to the case JSON file",
    )
    run.add_argument(
        "--market", default=None, metavar="PATH",
        help="Path to market participants JSON (required for sced_econ)",
    )
    run.add_argument(
        "--solver", required=True, choices=SOLVERS, metavar="SOLVER",
        help=f"Solver: {', '.join(SOLVERS)}",
    )
    run.add_argument(
        "--output", default=None, metavar="PATH",
        help="Write JSON results to this file",
    )

    # global verbosity (mutually exclusive)
    verb = run.add_mutually_exclusive_group()
    verb.add_argument("--verbose", action="store_true", default=False,
                      help="Enable all output (default)")
    verb.add_argument("--quiet",   action="store_true", default=False,
                      help="Suppress INFO; show warnings/errors only")
    run.add_argument(
        "--log", default=None,
        choices=["debug", "info", "warning", "error", "quiet"],
        metavar="LEVEL",
        help="Log level: debug | info | warning | error | quiet",
    )

    # per-module verbosity overrides
    for mod in _KNOWN_MODULES:
        g = run.add_mutually_exclusive_group()
        g.add_argument(f"--verbose-{mod}", action="store_true", default=False,
                       help=f"Force verbose output for the {mod} module")
        g.add_argument(f"--quiet-{mod}",   action="store_true", default=False,
                       help=f"Suppress output from the {mod} module")

    # solver-specific
    run.add_argument("--plot",    action="store_true", default=False,
                     help="Produce plots. DCPF/DCOPF/SCED: interactive network "
                          "viewer. SSM: static matplotlib figures by default, "
                          "or the D3 browser view with --interactive.")
    run.add_argument("--interactive", action="store_true", default=False,
                     help="With --plot and --solver ssm, open the D3 browser "
                          "viewer (Angles / Frequencies / All States / "
                          "Eigenvalues / Participation tabs) instead of "
                          "static matplotlib figures.")
    run.add_argument("--save-plots", action="store_true", default=False,
                     help="With --plot --solver ssm (static mode only), save "
                          "each figure to gplots/.")
    run.add_argument("--n1",      action="store_true", default=False,
                     help="Enable N-1 security constraints (sced_econ)")
    run.add_argument("--no-time-domain", action="store_true", default=False,
                     help="Skip time-domain simulation in SSM. Note: ignored "
                          "if --plot --interactive is also set, since the "
                          "browser view needs simulation data.")
    run.add_argument("--disturbance", type=float, default=0.05, metavar="PU",
                     help="Step disturbance size for SSM (default: 0.05 pu)")
    run.add_argument("--t-end", type=float, default=20.0, metavar="SEC",
                     help="Simulation end time for SSM (default: 20 s)")

    # ── psall info ────────────────────────────────────────────────────────
    sub.add_parser("info", help="Show version and available solvers")

    return p


# ---------------------------------------------------------------------------
# MODULE FLAG HELPER
# ---------------------------------------------------------------------------

def _build_module_flags(args) -> dict:
    flags = {}
    for mod in _KNOWN_MODULES:
        v = getattr(args, f"verbose_{mod}", False)
        q = getattr(args, f"quiet_{mod}",   False)
        if v:
            flags[mod] = True
        elif q:
            flags[mod] = False
    return flags


# ---------------------------------------------------------------------------
# COMMAND HANDLERS
# ---------------------------------------------------------------------------

def _cmd_info(_args) -> None:
    from psall import __version__
    print()
    print(f"Power System Analyzer  v{__version__}")
    print(f"  Solvers  : {', '.join(SOLVERS)}")
    print(f"  Modules  : {', '.join(_KNOWN_MODULES)}")
    print()
    print("Usage:")
    print("  psall run --case <case.json> --solver <solver>")
    print("  psall run --case <case.json> --market <market.json> --solver sced_econ")
    print("  psall run --case <case.json> --market <market.json> --solver all")
    print("  psall run --case <case.json> --solver ssm --plot --interactive")
    print()


def _cmd_run(args) -> None:
    from psall.logging.logger import configure

    verbose   = not args.quiet
    level     = args.log
    mod_flags = _build_module_flags(args)

    log = configure(
        verbose = verbose,
        level   = level,
        modules = mod_flags or None,
    )

    log.section("PSA RUN")
    log.info(f"  Case   : {args.case}",   module="io")
    if args.market:
        log.info(f"  Market : {args.market}", module="io")
    log.info(f"  Solver : {args.solver}", module="io")

    solvers_to_run = (
        ["dcpf", "dcopf", "sced", "sced_econ", "ssm"]
        if args.solver == "all"
        else [args.solver]
    )

    # If SSM's interactive D3 viewer will run as part of a multi-solver
    # batch, it must NOT block internally (block=True would hang before
    # later solvers in the batch ever run). The CLI takes over blocking
    # at the very end instead, after every solver has had a chance to run.
    ssm_will_run_interactive = (
        "ssm" in solvers_to_run and args.plot and args.interactive
    )
    ssm_block_internally = (
        ssm_will_run_interactive and len(solvers_to_run) == 1
    )

    results = {}

    for solver_name in solvers_to_run:
        if solver_name == "sced_econ" and not args.market:
            log.warn("sced_econ requires --market <path>. Skipping.")
            continue

        runner = _build_runner(solver_name, args, log)
        runner.load()
        results[solver_name] = _run_solver(
            solver_name, runner, args,
            ssm_block_internally=ssm_block_internally,
        )

    if args.output and results:
        _write_output(results, args.output, log)

    log.section("DONE")

    # ── keep process alive for any live browser viewer ───────────────────
    # Triggered when:
    #   (a) --plot was used on dcpf/dcopf/sced (GraphPlot's HTTP server), or
    #   (b) SSM's interactive view ran as part of a --solver all batch,
    #       where it intentionally did NOT block internally above.
    network_plot_used = args.plot and args.solver in (
        "dcpf", "dcopf", "sced", "all",
    ) and not args.interactive   # GraphPlot path, not DynamicPlot

    ssm_needs_external_block = ssm_will_run_interactive and not ssm_block_internally

    if network_plot_used or ssm_needs_external_block:
        try:
            print("  Live viewer running — press Ctrl-C to quit.\n")
            import time
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            print("\n  Stopped.")


def _build_runner(solver_name: str, args, log):
    from psall.runners import (
        DCPFRunner, DCOPFRunner, SCEDRunner, SCEDEconRunner, SSMRunner,
    )
    if solver_name == "dcpf":
        return DCPFRunner(args.case, logger=log)
    if solver_name == "dcopf":
        return DCOPFRunner(args.case, logger=log)
    if solver_name == "sced":
        return SCEDRunner(args.case, logger=log)
    if solver_name == "sced_econ":
        return SCEDEconRunner(args.case, args.market, logger=log)
    if solver_name == "ssm":
        return SSMRunner(args.case, logger=log)
    raise ValueError(f"Unknown solver: {solver_name}")


def _run_solver(solver_name: str, runner, args, ssm_block_internally: bool = True) -> dict:
    if solver_name == "dcpf":
        return runner.run(show_plot=args.plot)
    if solver_name == "dcopf":
        return runner.run(show_plot=args.plot)
    if solver_name == "sced":
        return runner.run(show_plot=args.plot)
    if solver_name == "sced_econ":
        return runner.run(n1_security=args.n1)
    if solver_name == "ssm":
        return runner.run(
            run_time_domain      = not args.no_time_domain,
            disturbance_pu       = args.disturbance,
            t_end                = args.t_end,
            show_plot            = args.plot,
            interactive          = args.interactive,
            save_plots           = args.save_plots,
            block_on_interactive = ssm_block_internally,
        )
    raise ValueError(f"Unknown solver: {solver_name}")


def _write_output(results: dict, path: str, log) -> None:
    import json
    from pathlib import Path

    serialisable = {}
    for name, r in results.items():
        serialisable[name] = {
            k: v for k, v in r.items()
            if isinstance(v, (str, int, float, bool, list, dict, type(None)))
        }

    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w") as fh:
        json.dump(serialisable, fh, indent=2)
    log.info(f"\n  Results written to: {path}", module="io")


# ---------------------------------------------------------------------------
# ENTRY POINT
# ---------------------------------------------------------------------------

def main(argv=None) -> None:
    parser = _build_parser()
    args   = parser.parse_args(argv)
    try:
        if args.command == "info":
            _cmd_info(args)
        elif args.command == "run":
            _cmd_run(args)
    except KeyboardInterrupt:
        print("\nInterrupted.")
        sys.exit(1)
    except Exception as exc:
        print(f"\n[ERROR] {exc}", file=sys.stderr)
        raise


if __name__ == "__main__":
    main()