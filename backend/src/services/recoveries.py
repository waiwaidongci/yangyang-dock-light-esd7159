from uuid import uuid4

from pydantic import ValidationError

from src.cache import wake_worker
from src.database import pool
from src.domain.contract import Parameters
from src.domain.decision import RULE
from src.domain.recovery import MAX_COMBINATIONS, combination_count, recover_rows, screen
from src.enums import RecoveryState, RunState, SignOutSource, Verdict
from src.errors import Problem
from src.models import audit, datasets, recoveries, reviews, runs, signouts
from src.schemas.datasets import DatasetInput
from src.schemas.runs import RunInput
from src.services.datasets import prepare


def resolve_meters(meters, rows):
    """Assign every observation to exactly one meter and validate candidates."""
    ids = [row["id"] for row in rows]
    available = set(ids)
    keys = [meter.key for meter in meters]
    if len(keys) != len(set(keys)):
        raise Problem(422, "meter_key_conflict", "Meter keys must be unique within a recovery.")
    coverage = {}
    if len(meters) == 1 and meters[0].observation_ids is None:
        coverage[keys[0]] = ids
    else:
        if any(meter.observation_ids is None for meter in meters):
            raise Problem(422, "meter_coverage", "Name the observations of every meter when more than one meter is used.")
        seen = set()
        for meter in meters:
            claimed = set(meter.observation_ids)
            if seen & claimed:
                raise Problem(422, "meter_overlap", "Each observation is measured by exactly one meter.")
            seen |= claimed
            coverage[meter.key] = sorted(claimed)
        if seen - available:
            raise Problem(422, "meter_coverage", "Some observations are not part of this batch.")
        if available - seen:
            raise Problem(422, "meter_coverage", "Every observation in the batch needs exactly one meter.")
    resolved = []
    for meter in meters:
        labels = [candidate.range for candidate in meter.candidates]
        if len(labels) != len(set(labels)):
            raise Problem(422, "range_label_conflict", "Range labels must be unique within a meter.")
        resolved.append({
            "key": meter.key,
            "observation_ids": coverage[meter.key],
            "candidates": [candidate.model_dump() for candidate in meter.candidates],
        })
    if combination_count(resolved) > MAX_COMBINATIONS:
        raise Problem(422, "combination_limit", f"At most {MAX_COMBINATIONS} range combinations per recovery.")
    return resolved


def create(data, actor_id):
    with pool.connection() as conn:
        dataset = datasets.retrieve(conn, data.dataset_id)
        if dataset is None:
            raise Problem(404, "dataset_missing", "Observation batch was not found.")
        meters = resolve_meters(data.meters, dataset["rows"])
        outcome = screen(dataset["rows"], meters, data.parameters)
        recovery = recoveries.create(conn, uuid4(), dataset["id"], actor_id, meters,
                                     data.parameters.model_dump(), outcome)
        audit.record(conn, actor_id, "recovery.created", recovery["id"],
                     {"dataset_id": str(dataset["id"]), "combinations": len(outcome["combinations"]),
                      "all_pass": outcome["all_pass"]})
        return recovery


def detail(recovery_id):
    with pool.connection() as conn:
        recovery = recoveries.retrieve(conn, recovery_id)
    if recovery is None:
        raise Problem(404, "recovery_missing", "Range recovery was not found.")
    return recovery


def list_recoveries(dataset_id, limit, offset):
    with pool.connection() as conn:
        if dataset_id is None:
            return recoveries.latest(conn, limit, offset)
        return recoveries.for_dataset(conn, dataset_id, limit, offset)


def review(recovery_id, actor_id, data):
    with pool.connection() as conn:
        recovery = recoveries.retrieve(conn, recovery_id, lock=True)
        if recovery is None:
            raise Problem(404, "recovery_missing", "Range recovery was not found.")
        state = RecoveryState.APPROVED if data.verdict == Verdict.APPROVE else RecoveryState.REJECTED
        if recovery["state"] != RecoveryState.PENDING:
            if recovery["state"] == state and recovery["review_note"] == data.note:
                return recovery
            raise Problem(409, "review_finalized", "This recovery already has a final review.")
        if data.verdict == Verdict.APPROVE and not recovery["all_pass"]:
            raise Problem(409, "gate_not_met", "At least one range combination missed the handoff rule.")
        recoveries.record_review(conn, recovery_id, state.value, data.note, actor_id)
        audit.record(conn, actor_id, "recovery.reviewed", recovery_id, {"verdict": data.verdict.value})
        return recoveries.retrieve(conn, recovery_id)


def early_evidence(recovery, dataset, lamp):
    """Snapshot the screening basis for one lamp at sign-out time."""
    combinations = []
    for combo in recovery["combinations"]:
        entry = {"assignment": combo["assignment"], "eligible": combo["eligible"]}
        if combo.get("failure") is not None:
            entry["failure"] = combo["failure"]
        else:
            entry["retained_fit_probability"] = combo["metrics"]["retained_fit_probability"]
            entry["lamp_flagged"] = lamp in combo["review_ids"]
        combinations.append(entry)
    return {
        "kind": SignOutSource.EARLY.value,
        "recovery_id": str(recovery["id"]),
        "dataset_id": str(recovery["dataset_id"]),
        "dataset_sha256": dataset["checksum"],
        "rule": RULE,
        "parameters": recovery["parameters"],
        "all_pass": recovery["all_pass"],
        "combinations": combinations,
    }


def sign_out(recovery_id, actor_id, data):
    with pool.connection() as conn:
        recovery = recoveries.retrieve(conn, recovery_id)
        if recovery is None:
            raise Problem(404, "recovery_missing", "Range recovery was not found.")
        if recovery["state"] != RecoveryState.APPROVED:
            raise Problem(409, "recovery_not_approved", "Early sign-out requires an approved range recovery.")
        eligible = set(recovery["eligible_lamps"])
        requested = list(dict.fromkeys(data.lamps)) if data.lamps is not None else list(recovery["eligible_lamps"])
        blocked = [lamp for lamp in requested if lamp not in eligible]
        if blocked:
            raise Problem(422, "lamp_not_cleared",
                          "Not cleared in every range combination: " + ", ".join(blocked[:10]))
        dataset = datasets.retrieve(conn, recovery["dataset_id"])
        issued, already = [], []
        for lamp in requested:
            receipt, created = signouts.issue(conn, dataset["id"], lamp, SignOutSource.EARLY.value,
                                              early_evidence(recovery, dataset, lamp), actor_id,
                                              recovery_id=recovery["id"])
            (issued if created else already).append(receipt)
        if issued:
            audit.record(conn, actor_id, "signout.issued", recovery["id"],
                         {"source": SignOutSource.EARLY.value, "lamps": [row["lamp_id"] for row in issued]})
        return {"recovery_id": recovery["id"], "dataset_id": dataset["id"],
                "issued": issued, "already_issued": already}


def finalize(recovery_id, actor_id, data):
    """Ratify one candidate combination and restart the batch through the original flow."""
    with pool.connection() as conn:
        recovery = recoveries.retrieve(conn, recovery_id, lock=True)
        if recovery is None:
            raise Problem(404, "recovery_missing", "Range recovery was not found.")
        if recovery["finalized_combination"] is not None:
            if recovery["finalized_combination"] == data.combination_index:
                return recovery
            raise Problem(409, "range_finalized", "A different combination is already final for this recovery.")
        combo = next((entry for entry in recovery["combinations"] if entry["index"] == data.combination_index), None)
        if combo is None:
            raise Problem(422, "combination_missing", "Choose one of the evaluated candidate combinations.")
        dataset = datasets.retrieve(conn, recovery["dataset_id"])
        assignment = {key: {"range": label, "factor": combo["factors"][key]}
                      for key, label in combo["assignment"].items()}
        rows = recover_rows(dataset["rows"], recovery["meters"], assignment)
        try:
            form = DatasetInput(name="recovered", rows=rows)
        except ValidationError:
            raise Problem(422, "recovered_out_of_contract",
                          "Recovered readings fall outside the observation contract.") from None
        rows, checksum = prepare(form)
        name = f"{dataset['name'][:60]}#recovered-{checksum[:12]}"
        item, created = datasets.insert(conn, name, checksum, rows, actor_id)
        if item["checksum"] != checksum:
            raise Problem(409, "dataset_name_conflict", "That name already identifies different observations.")
        conn.execute("UPDATE datasets SET source_recovery_id=%s WHERE id=%s AND source_recovery_id IS NULL",
                     (recovery_id, item["id"]))
        if created:
            audit.record(conn, actor_id, "dataset.ingested", item["id"], {"rows": len(rows), "checksum": checksum})
        run_input = RunInput(dataset_id=item["id"], parameters=Parameters.model_validate(recovery["parameters"]))
        run, run_created = runs.enqueue(conn, run_input, actor_id, f"recover:{recovery_id}")
        if run["dataset_id"] != item["id"]:
            raise Problem(409, "request_key_conflict", "Use a different idempotency key for this run.")
        if run_created:
            audit.record(conn, actor_id, "run.queued", run["id"], {"dataset_id": str(item["id"])})
        recoveries.record_finalization(conn, recovery_id, data.combination_index, item["id"], run["id"])
        audit.record(conn, actor_id, "recovery.finalized", recovery_id,
                     {"combination_index": data.combination_index,
                      "recovered_dataset_id": str(item["id"]), "run_id": str(run["id"])})
        result = recoveries.retrieve(conn, recovery_id)
    if run_created:
        wake_worker()
    return result


def issue_for_run(run_id, actor_id):
    """Issue the normal lamps of an approved recovered run, skipping prior sign-outs."""
    with pool.connection() as conn:
        run = runs.retrieve(conn, run_id)
        if run is None:
            raise Problem(404, "run_missing", "Run was not found.")
        if run["state"] != RunState.SUCCEEDED:
            raise Problem(409, "run_not_complete", "Issuance requires a successful run.")
        review = reviews.retrieve(conn, run_id)
        if review is None or review["verdict"] != Verdict.APPROVE:
            raise Problem(409, "release_not_approved", "Issuance requires reviewer approval.")
        dataset = datasets.retrieve(conn, run["dataset_id"])
        recovery_id = dataset["source_recovery_id"]
        if recovery_id is None:
            raise Problem(409, "not_recovered_batch", "Only runs over a range-recovered batch issue lamps.")
        recovery = recoveries.retrieve(conn, recovery_id)
        root = datasets.retrieve(conn, recovery["dataset_id"])
        report = run["report"]
        issued, already = [], []
        for record in report["artifact"]["records"]:
            if record["review"]:
                continue
            evidence = {
                "kind": SignOutSource.HANDOFF.value,
                "run_id": str(run["id"]),
                "recovery_id": str(recovery_id),
                "dataset_id": str(root["id"]),
                "recovered_dataset_id": str(dataset["id"]),
                "dataset_sha256": report["dataset_sha256"],
                "rule": RULE,
                "handoff": report["handoff"],
                "record": record,
            }
            receipt, created = signouts.issue(conn, root["id"], record["id"], SignOutSource.HANDOFF.value,
                                              evidence, actor_id, recovery_id=recovery_id, run_id=run["id"])
            (issued if created else already).append(receipt)
        if issued:
            audit.record(conn, actor_id, "signout.issued", run["id"],
                         {"source": SignOutSource.HANDOFF.value, "lamps": [row["lamp_id"] for row in issued]})
        return {"run_id": run["id"], "dataset_id": root["id"], "recovered_dataset_id": dataset["id"],
                "observations": report["observations"], "recheck_ids": report["handoff"]["review_ids"],
                "issued": issued, "already_issued": already}


def receipt(signout_id):
    with pool.connection() as conn:
        receipt = signouts.retrieve(conn, signout_id)
    if receipt is None:
        raise Problem(404, "signout_missing", "Sign-out receipt was not found.")
    return receipt


def list_sign_outs(recovery_id, limit, offset):
    with pool.connection() as conn:
        if recoveries.retrieve(conn, recovery_id) is None:
            raise Problem(404, "recovery_missing", "Range recovery was not found.")
        return signouts.for_recovery(conn, recovery_id, limit, offset)
