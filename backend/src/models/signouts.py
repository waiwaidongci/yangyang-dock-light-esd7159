from uuid import uuid4

from psycopg.types.json import Jsonb


RECEIPT = """s.id, s.dataset_id, s.lamp_id, s.source, s.recovery_id, s.run_id, s.evidence,
             s.created_at, u.username AS issued_by"""


def retrieve(conn, signout_id):
    return conn.execute(
        f"SELECT {RECEIPT} FROM sign_outs s JOIN users u ON u.id=s.created_by WHERE s.id=%s",
        (signout_id,),
    ).fetchone()


def issue(conn, dataset_id, lamp_id, source, evidence, actor_id, recovery_id=None, run_id=None):
    """Issue a lamp once per batch; a conflict returns the original receipt."""
    created = conn.execute(
        """INSERT INTO sign_outs(id,dataset_id,lamp_id,source,recovery_id,run_id,evidence,created_by)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT(dataset_id,lamp_id) DO NOTHING RETURNING id""",
        (uuid4(), dataset_id, lamp_id, source, recovery_id, run_id, Jsonb(evidence), actor_id),
    ).fetchone()
    if created:
        return retrieve(conn, created["id"]), True
    existing = conn.execute(
        "SELECT id FROM sign_outs WHERE dataset_id=%s AND lamp_id=%s", (dataset_id, lamp_id),
    ).fetchone()
    return retrieve(conn, existing["id"]), False


def for_dataset(conn, dataset_id, limit, offset):
    return conn.execute(
        f"""SELECT {RECEIPT} FROM sign_outs s JOIN users u ON u.id=s.created_by
        WHERE s.dataset_id=%s ORDER BY s.created_at, s.id LIMIT %s OFFSET %s""",
        (dataset_id, limit, offset),
    ).fetchall()


def for_recovery(conn, recovery_id, limit, offset):
    return conn.execute(
        f"""SELECT {RECEIPT} FROM sign_outs s JOIN users u ON u.id=s.created_by
        WHERE s.recovery_id=%s ORDER BY s.created_at, s.id LIMIT %s OFFSET %s""",
        (recovery_id, limit, offset),
    ).fetchall()
