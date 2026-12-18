PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS roles (code TEXT PRIMARY KEY, name TEXT UNIQUE NOT NULL);
CREATE TABLE IF NOT EXISTS role_permissions (
    role TEXT NOT NULL REFERENCES roles(code) ON DELETE CASCADE,
    permission TEXT NOT NULL, PRIMARY KEY(role,permission)
);
CREATE INDEX IF NOT EXISTS role_permissions_by_permission ON role_permissions(permission,role);

CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL, password TEXT NOT NULL,
    role TEXT NOT NULL REFERENCES roles(code),
    active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0,1)),
    session_version INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS owners (
    id INTEGER PRIMARY KEY, rut TEXT UNIQUE NOT NULL, name TEXT NOT NULL,
    phone TEXT NOT NULL, email TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS devices (
    id INTEGER PRIMARY KEY, owner_id INTEGER NOT NULL REFERENCES owners(id),
    kind TEXT NOT NULL, brand TEXT NOT NULL, model TEXT NOT NULL, serial TEXT NOT NULL COLLATE NOCASE,
    UNIQUE(owner_id, serial)
);
CREATE INDEX IF NOT EXISTS devices_serial ON devices(serial);
CREATE TABLE IF NOT EXISTS registrations (
    id INTEGER PRIMARY KEY, token TEXT UNIQUE NOT NULL, device_id INTEGER NOT NULL REFERENCES devices(id),
    phone TEXT NOT NULL, email TEXT NOT NULL, notice TEXT NOT NULL, notice_version TEXT NOT NULL,
    phone_ok INTEGER NOT NULL, email_ok INTEGER NOT NULL, stats_ok INTEGER NOT NULL,
    created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, consumed INTEGER NOT NULL DEFAULT 0,
    power TEXT NOT NULL DEFAULT 'No se ha comprobado', issue TEXT NOT NULL DEFAULT '',
    reported_accessories TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS registrations_device ON registrations(device_id,consumed,id);
CREATE TABLE IF NOT EXISTS checklists (
    id INTEGER PRIMARY KEY, activity TEXT NOT NULL, year INTEGER NOT NULL,
    version INTEGER NOT NULL, items TEXT NOT NULL, UNIQUE(activity,year,version)
);
CREATE TABLE IF NOT EXISTS orders (
    id INTEGER PRIMARY KEY, folio TEXT UNIQUE NOT NULL,
    registration_id INTEGER UNIQUE NOT NULL REFERENCES registrations(id),
    device_id INTEGER NOT NULL REFERENCES devices(id),
    technician INTEGER NOT NULL REFERENCES users(id),
    checklist_id INTEGER NOT NULL REFERENCES checklists(id),
    stage INTEGER NOT NULL DEFAULT 2 CHECK(stage BETWEEN 2 AND 9),
    status TEXT NOT NULL DEFAULT 'En trabajo', activity TEXT NOT NULL,
    kind TEXT NOT NULL, brand TEXT NOT NULL, model TEXT NOT NULL, serial TEXT NOT NULL,
    accessories TEXT NOT NULL, diagnosis TEXT NOT NULL, work TEXT NOT NULL,
    initial_condition TEXT, final_condition TEXT, initial_details TEXT, final_details TEXT,
    checklist_result TEXT, contact TEXT, joint_result TEXT, pickup TEXT, pickup_reference TEXT,
    final_state TEXT, cancel_reason TEXT, survey_token TEXT UNIQUE,
    created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, closed TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS one_open_order ON orders(device_id) WHERE closed IS NULL;
CREATE INDEX IF NOT EXISTS orders_serial ON orders(serial);
CREATE TABLE IF NOT EXISTS observations (
    id INTEGER PRIMARY KEY, order_id INTEGER NOT NULL REFERENCES orders(id),
    author_id INTEGER NOT NULL REFERENCES users(id), body TEXT NOT NULL,
    blocking INTEGER NOT NULL CHECK(blocking IN (0,1)), resolution TEXT,
    resolved_by INTEGER REFERENCES users(id), resolved_at TEXT,
    created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS audit (
    id INTEGER PRIMARY KEY, actor_id INTEGER REFERENCES users(id), role TEXT NOT NULL, action TEXT NOT NULL,
    entity TEXT NOT NULL, entity_id INTEGER NOT NULL, created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TRIGGER IF NOT EXISTS audit_no_update BEFORE UPDATE ON audit
BEGIN SELECT RAISE(ABORT, 'El historial admite solo inserciones'); END;
CREATE TRIGGER IF NOT EXISTS audit_no_delete BEFORE DELETE ON audit
BEGIN SELECT RAISE(ABORT, 'El historial admite solo inserciones'); END;
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS limits (scope TEXT NOT NULL, window INTEGER NOT NULL, hits INTEGER NOT NULL,
    PRIMARY KEY(scope,window));
CREATE TABLE IF NOT EXISTS surveys (score INTEGER PRIMARY KEY CHECK(score BETWEEN 1 AND 7), votes INTEGER NOT NULL);
INSERT OR IGNORE INTO settings VALUES ('cutoff','');
INSERT OR IGNORE INTO settings VALUES ('capacity','0');
