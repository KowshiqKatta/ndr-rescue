import os
import sqlite3

from pathlib import Path
from contextlib import contextmanager


DB_PATH = Path(
    os.getenv("NDR_DB_PATH", "data/ndr_rescue.db")
)

DB_PATH.parent.mkdir(parents=True, exist_ok=True)


@contextmanager
def get_db():

    conn = sqlite3.connect(DB_PATH, timeout=10)

    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")

    try:
        yield conn
        conn.commit()

    except Exception:
        conn.rollback()
        raise

    finally:
        conn.close()


def init_database(quiet=False):

    with get_db() as conn:

        conn.executescript("""
            CREATE TABLE IF NOT EXISTS conversations (
                id TEXT PRIMARY KEY,
                tenant_scope TEXT NOT NULL,
                ndr_id TEXT NOT NULL,
                awb TEXT NOT NULL,
                language TEXT,
                brand TEXT NOT NULL DEFAULT '',
                state TEXT NOT NULL DEFAULT 'INITIATED',
                pending_action TEXT,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT DEFAULT CURRENT_TIMESTAMP,

                UNIQUE(tenant_scope, ndr_id)
            );

            CREATE TABLE IF NOT EXISTS messages (
                id TEXT PRIMARY KEY,
                conversation_id TEXT NOT NULL,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,

                FOREIGN KEY(conversation_id)
                    REFERENCES conversations(id)
            );

            CREATE TABLE IF NOT EXISTS actions (
                idempotency_key TEXT PRIMARY KEY,
                conversation_id TEXT NOT NULL,
                source_message_id TEXT NOT NULL,
                action_type TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                status TEXT DEFAULT 'PENDING'
                    CHECK (
                        status IN (
                            'PENDING',
                            'SUCCESS',
                            'FAILED',
                            'UNKNOWN'
                        )
                    ),
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT DEFAULT CURRENT_TIMESTAMP,

                FOREIGN KEY(conversation_id)
                    REFERENCES conversations(id),

                FOREIGN KEY(source_message_id)
                    REFERENCES messages(id),

                UNIQUE(
                    conversation_id,
                    source_message_id,
                    action_type
                )
            );

            CREATE TABLE IF NOT EXISTS timeline_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                conversation_id TEXT NOT NULL,
                event_type TEXT NOT NULL,
                details TEXT,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,

                FOREIGN KEY(conversation_id)
                    REFERENCES conversations(id)
            );

            CREATE TABLE IF NOT EXISTS shipment_optouts (
                tenant_scope TEXT NOT NULL,
                awb TEXT NOT NULL,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (tenant_scope, awb)
            );

            CREATE TABLE IF NOT EXISTS tenant_credentials (
                tenant_scope TEXT PRIMARY KEY,
                encrypted_api_key TEXT NOT NULL
            );
            
            INSERT OR IGNORE INTO shipment_optouts (tenant_scope, awb)
            SELECT tenant_scope, awb FROM conversations WHERE state = 'OPTED_OUT';
        """)

        # Preserve existing persistent volumes; brand was not stored in v1.
        columns = {r["name"] for r in conn.execute("PRAGMA table_info(conversations)")}
        if "brand" not in columns:
            conn.execute("ALTER TABLE conversations ADD COLUMN brand TEXT NOT NULL DEFAULT ''")

    if not quiet:
        print("Database initialised successfully.")


if __name__ == "__main__":
    init_database()