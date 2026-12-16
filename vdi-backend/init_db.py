import sqlite3

conn = sqlite3.connect("vdi_lab.db")
cur = conn.cursor()

cur.executescript("""
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS user_quotas (
    owner TEXT PRIMARY KEY,
    max_instances INTEGER NOT NULL DEFAULT 1,
    max_vcpus INTEGER NOT NULL DEFAULT 2,
    max_memory_mb INTEGER NOT NULL DEFAULT 4096
);

CREATE TABLE IF NOT EXISTS reservations (
    operation_id TEXT PRIMARY KEY,
    owner TEXT NOT NULL,
    image_version TEXT NOT NULL,
    profile TEXT NOT NULL,
    vcpus INTEGER NOT NULL,
    memory_mb INTEGER NOT NULL,
    status TEXT NOT NULL,
    vm_name TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

INSERT OR IGNORE INTO user_quotas (owner, max_instances, max_vcpus, max_memory_mb)
VALUES
    ('aluno1', 1, 2, 2048),
    ('aluno2', 1, 2, 4096);
""")

conn.commit()
conn.close()
print("[OK] Banco vdi_lab.db inicializado.")
