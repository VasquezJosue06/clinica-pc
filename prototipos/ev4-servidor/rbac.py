"""Catálogo de permisos y persistencia de roles de la Clínica."""

import re

ROLE_CODE = re.compile(r"[a-z][a-z0-9_-]{2,31}", re.ASCII)
USERNAME = re.compile(r"[a-z0-9_.-]{3,32}", re.ASCII)

PERMISSIONS = {
    "view_all": "Consultar todas las fichas",
    "view_assigned": "Consultar fichas asignadas",
    "receive": "Recibir dispositivos y emitir fichas",
    "work": "Trabajar en fichas propias y cerrar atenciones",
    "supervise": "Reasignar y anular fichas",
    "receipt": "Emitir comprobantes",
    "owner_data": "Ver nombre y RUT enmascarado del propietario",
    "history": "Consultar historial de equipos",
    "audit": "Consultar auditoría",
    "configure": "Configurar límites y pautas de jornada",
    "manage_access": "Administrar roles, permisos y cuentas",
}

INITIAL_ROLES = {
    "recepcion": ("Recepción", ("view_all", "receive", "receipt", "owner_data")),
    "tecnico": ("Técnico", ("view_assigned", "work", "receipt")),
    "supervisor": ("Supervisor", ("view_all", "supervise", "receipt",
                                   "owner_data", "history", "configure")),
    "administrador": ("Administración", ("view_all", "receive", "supervise", "receipt",
                                         "owner_data", "history", "configure", "audit", "manage_access")),
    "auditor": ("Auditoría", ("view_all", "history", "audit")),
}

DEMO_TECHNICIANS = ("tecnico.demo", "tecnico2.demo", "tecnico3.demo", "tecnico4.demo", "tecnico5.demo")
DEMO_ACCOUNTS = (
    ("administracion.demo", "administrador", "DemoAdmin123"),
    ("recepcion.demo", "recepcion", "DemoRecepcion123"),
    *((username, "tecnico", f"DemoTecnico{123 + index}")
      for index, username in enumerate(DEMO_TECHNICIANS)),
    ("supervisor.demo", "supervisor", "DemoSupervisor123"),
    ("auditor.demo", "auditor", "DemoAuditor123"),
)

USER_PERMISSIONS = """
    SELECT u.id,u.username,u.role FROM users u
    JOIN role_permissions rp ON rp.role=u.role
"""


def roles(conn):
    return dict(conn.execute("SELECT code, name FROM roles ORDER BY name,code"))


def permissions(conn, role):
    return frozenset(row[0] for row in conn.execute(
        "SELECT permission FROM role_permissions WHERE role=?", (role,)
    ))


def role_grant_error(grants):
    if grants.difference(PERMISSIONS):
        return "Uno de los permisos seleccionados no existe."
    if grants.intersection({"work", "receive", "supervise", "receipt", "history", "owner_data"}):
        if not grants.intersection({"view_all", "view_assigned"}):
            return "Seleccione también un permiso de consulta de fichas."
    if grants.intersection({"receive", "supervise", "history"}) and "view_all" not in grants:
        return "Recepción, supervisión e historial requieren consultar todas las fichas."
    return None


def initialize_roles(conn):
    # Record seeding once so an operator can change the initial roles afterwards.
    if conn.execute("SELECT 1 FROM settings WHERE key='rbac_initialized'").fetchone():
        return
    for code, (name, grants) in INITIAL_ROLES.items():
        conn.execute("INSERT INTO roles VALUES (?,?)", (code, name))
        conn.executemany("INSERT INTO role_permissions VALUES (?,?)",
                         [(code, grant) for grant in grants])
    conn.execute("INSERT INTO settings VALUES ('rbac_initialized','1')")


def migrate_users(conn):
    """Rebuild the original user table, preserving primary keys and references."""
    if any(row["table"] == "roles" for row in conn.execute("PRAGMA foreign_key_list(users)")):
        return
    conn.execute("PRAGMA foreign_keys=OFF")
    try:
        conn.execute("BEGIN IMMEDIATE")
        if not any(row["table"] == "roles" for row in conn.execute("PRAGMA foreign_key_list(users)")):
            conn.execute("""
                CREATE TABLE users_migrated (
                    id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL, password TEXT NOT NULL,
                    role TEXT NOT NULL REFERENCES roles(code),
                    active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0,1))
                )
            """)
            conn.execute("""INSERT INTO users_migrated(id,username,password,role,active)
                            SELECT id,username,password,role,active FROM users""")
            conn.execute("DROP TABLE users")
            conn.execute("ALTER TABLE users_migrated RENAME TO users")
            if conn.execute("PRAGMA foreign_key_check").fetchone():
                raise RuntimeError("La migración encontró referencias inválidas.")
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.execute("PRAGMA foreign_keys=ON")
