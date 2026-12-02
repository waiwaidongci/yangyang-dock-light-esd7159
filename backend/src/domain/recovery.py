"""Restore a batch under each candidate range assignment and rescreen it.

A meter that lost its range record still used exactly one range for the whole
batch, so every candidate range scales the measured lux of that meter's
observations by a known factor. The reference lux comes from the constant
fixture and is left untouched. Each combination of per-meter candidates is
judged by the original screening and release threshold.
"""
from itertools import product

from src.domain import algorithm, decision


MAX_COMBINATIONS = 64


def assignments(meters):
    """Yield one range assignment per candidate combination across meters."""
    keys = [meter["key"] for meter in meters]
    for picked in product(*(meter["candidates"] for meter in meters)):
        yield dict(zip(keys, picked))


def combination_count(meters):
    total = 1
    for meter in meters:
        total *= len(meter["candidates"])
    return total


def recover_rows(rows, meters, assignment):
    factors = {}
    for meter in meters:
        for observation_id in meter["observation_ids"]:
            factors[observation_id] = assignment[meter["key"]]["factor"]
    return [
        {**row, "measured_lux": row["measured_lux"] * factors[row["id"]]}
        for row in rows
    ]


def screen(rows, meters, params):
    """Run the original screening once per range combination.

    A lamp is cleared for early sign-out only when every combination judged
    it normal; a combination that cannot be evaluated clears nothing.
    """
    combinations = []
    cleared = {row["id"] for row in rows}
    all_pass = True
    for index, assignment in enumerate(assignments(meters)):
        entry = {
            "index": index,
            "assignment": {key: candidate["range"] for key, candidate in assignment.items()},
            "factors": {key: candidate["factor"] for key, candidate in assignment.items()},
        }
        try:
            result = algorithm.evaluate(recover_rows(rows, meters, assignment), params)
            handoff = decision.handoff(result)
        except ValueError as error:
            entry.update(eligible=False, failure=str(error)[:300])
            combinations.append(entry)
            all_pass = False
            cleared.clear()
            continue
        flagged = set(handoff["review_ids"])
        entry.update(eligible=handoff["eligible"], metrics=result["metrics"],
                     review_ids=sorted(flagged))
        combinations.append(entry)
        all_pass = all_pass and handoff["eligible"]
        cleared -= flagged
    return {"combinations": combinations, "all_pass": all_pass,
            "eligible_lamps": sorted(cleared)}
