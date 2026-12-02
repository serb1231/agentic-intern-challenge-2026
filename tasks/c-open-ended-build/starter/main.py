"""Command-line entry point.

Examples
--------
  python main.py                                  # coverage policy (default)
  python main.py --policy fairness
  python main.py --policy all                     # run all three and compare
  python main.py --mentors data/m.json --startups data/s.json -v
  python main.py --priority Driftloop,s1                    # multipliers 2, 1.5
  python main.py --priority Driftloop,s1 --priority-weights 3,2
"""
from __future__ import annotations

import argparse
import logging
import sys
from fractions import Fraction

from loader import DataValidationError, load_data
from matching import POLICIES, MatchResult, match, resolve_priorities


def _ordinal(r: int) -> str:
    return {1: "1st", 2: "2nd", 3: "3rd"}.get(r, f"{r}th")


def _fmt_mult(m: Fraction) -> str:
    return f"x{float(m):g}"


def _csv(value: str) -> list[str]:
    return [part.strip() for part in value.split(",") if part.strip()]


def _weights(value: str) -> list[Fraction]:
    try:
        return [Fraction(part) for part in _csv(value)]
    except (ValueError, ZeroDivisionError):
        raise argparse.ArgumentTypeError(f"not a comma-separated list of numbers: {value!r}")


def print_result(result: MatchResult) -> None:
    show_mult = any(a.multiplier != 1 for a in result.assignments)
    print(f"\n=== Policy: {result.policy} ===")
    print(f"    {POLICIES[result.policy]}\n")
    prio_head, prio_rule = (f" {'Priority':>8}", f" {'-' * 8}") if show_mult else ("", "")
    print(f"  {'Startup':<20}{prio_head} {'Mentor':<22} Choice")
    print(f"  {'-' * 20}{prio_rule} {'-' * 22} ------")
    for a in result.assignments:
        mentor = a.mentor.name if a.mentor else "-- unmatched --"
        choice = _ordinal(a.rank) if a.rank else ""
        prio = f" {(_fmt_mult(a.multiplier) if a.multiplier != 1 else ''):>8}" if show_mult else ""
        print(f"  {a.startup.name:<20}{prio} {mentor:<22} {choice}")

    counts = ", ".join(f"{_ordinal(r)}: {c}" for r, c in result.rank_counts.items())
    worst = _ordinal(result.worst_rank) if result.worst_rank else "n/a"
    print(f"\n  Matched {len(result.matched)}/{len(result.assignments)}  |  {counts}"
          f"  |  total rank {result.total_rank}  |  worst {worst}")


def print_comparison(results: list[MatchResult]) -> None:
    k = results[0].num_preferences
    header = f"  {'Policy':<14} {'Matched':>8} " + " ".join(f"{_ordinal(r):>5}" for r in range(1, k + 1))
    header += f" {'Sum':>5} {'Worst':>6}"
    print("\n=== Comparison ===\n" + header)
    for res in results:
        counts = " ".join(f"{res.rank_counts[r]:>5}" for r in range(1, k + 1))
        worst = _ordinal(res.worst_rank) if res.worst_rank else "n/a"
        print(f"  {res.policy:<14} {len(res.matched):>4}/{len(res.assignments):<3} "
              f"{counts} {res.total_rank:>5} {worst:>6}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Match startups with mentors.")
    parser.add_argument("--mentors", default="mentors.json", help="path to mentors.json")
    parser.add_argument("--startups", default="startups.json", help="path to startups.json")
    parser.add_argument(
        "--policy",
        choices=[*POLICIES, "all"],
        default="coverage",
        help="matching policy (default: coverage); 'all' runs every policy and compares them",
    )
    parser.add_argument(
        "--priority",
        type=_csv,
        default=[],
        help="comma-separated startup ids or names to prioritise, most important first "
             "(default multipliers 2, 1.5, 1.25, ...)",
    )
    parser.add_argument(
        "--priority-weights",
        type=_weights,
        default=None,
        help="custom comma-separated multipliers, one per --priority startup (e.g. 3,2,1.5)",
    )
    parser.add_argument("-v", "--verbose", action="store_true", help="also list the loaded data")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(levelname)-7s %(message)s")
    log = logging.getLogger("main")

    try:
        mentors, startups = load_data(args.mentors, args.startups)
    except DataValidationError as e:
        log.error("%s", e)
        return 1

    capacity = sum(m.monthly_capacity for m in mentors)
    log.info("Loaded %d mentors (total capacity %d) and %d startups",
             len(mentors), capacity, len(startups))
    for m in mentors:
        log.debug("  %s  %-20s %-15s capacity %d", m.id, m.name, m.expertise, m.monthly_capacity)
    for s in startups:
        log.debug("  %s  %-20s prefers %s", s.id, s.name, " > ".join(s.preferred_mentor_ids))
    if capacity < len(startups):
        log.warning("Total capacity (%d) is below the number of startups (%d): "
                    "at least %d startup(s) will be unmatched.",
                    capacity, len(startups), len(startups) - capacity)

    if args.priority_weights is not None and not args.priority:
        log.error("--priority-weights needs a --priority list")
        return 1
    try:
        multipliers = resolve_priorities(startups, args.priority, args.priority_weights)
    except ValueError as e:
        log.error("%s", e)
        return 1
    if multipliers:
        names = {s.id: s.name for s in startups}
        log.info("Priorities: %s", ", ".join(
            f"{names[sid]} {_fmt_mult(m)}" for sid, m in multipliers.items()))

    policies = list(POLICIES) if args.policy == "all" else [args.policy]
    results = [match(mentors, startups, p, multipliers) for p in policies]
    for res in results:
        print_result(res)
    if len(results) > 1:
        print_comparison(results)
    return 0


if __name__ == "__main__":
    sys.exit(main())