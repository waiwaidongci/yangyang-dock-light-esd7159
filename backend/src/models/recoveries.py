from psycopg.types.json import Jsonb


def create(conn, recovery_id, dataset_id, actor_id, meters, parameters, outcome):
    conn.execute(
        """INSERT INTO range_recoveries(id,dataset_id,created_by,meters,parameters,combinations,all_pass,eligible_lamps)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s)""",
        (recovery_id, dataset_id, actor_id, Jsonb(meters), Jsonb(parameters),
         Jsonb(outcome["combinations"]), outcome["all_pass"], Jsonb(outcome["eligible_lamps"])),
    )
    return retrieve(conn, recovery_id)


def retrieve(conn, recovery_id, lock=False):
    statement = "SELECT * FROM range_recoveries WHERE id=%s"
    if lock:
        statement += " FOR UPDATE"
    return conn.execute(statement, (recovery_id,)).fetchone()


def for_dataset(conn, dataset_id, limit, offset):
    return conn.execute(
        "SELECT * FROM range_recoveries WHERE dataset_id=%s "
        "ORDER BY created_at DESC, id DESC LIMIT %s OFFSET %s",
        (dataset_id, limit, offset),
    ).fetchall()


def latest(conn, limit, offset):
    return conn.execute(
        "SELECT * FROM range_recoveries ORDER BY created_at DESC, id DESC LIMIT %s OFFSET %s",
        (limit, offset),
    ).fetchall()


def record_review(conn, recovery_id, state, note, actor_id):
    return conn.execute(
        """UPDATE range_recoveries SET state=%s, review_note=%s, reviewed_by=%s, reviewed_at=now()
        WHERE id=%s AND state='pending' RETURNING id""",
        (state, note, actor_id, recovery_id),
    ).fetchone()


def record_finalization(conn, recovery_id, combination_index, dataset_id, run_id):
    return conn.execute(
        """UPDATE range_recoveries SET finalized_combination=%s, recovered_dataset_id=%s, recovered_run_id=%s
        WHERE id=%s AND finalized_combination IS NULL RETURNING id""",
        (combination_index, dataset_id, run_id, recovery_id),
    ).fetchone()
