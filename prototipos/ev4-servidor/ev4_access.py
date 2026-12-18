"""EV4 sessions and permissions backed by the existing Clinic accounts."""
from contextlib import closing
from hashlib import sha256
from http.cookies import SimpleCookie, CookieError
import secrets
import sqlite3
from threading import Lock
import time

from werkzeug.security import check_password_hash, generate_password_hash

from rbac import (
    DEMO_ACCOUNTS, PERMISSIONS, ROLE_CODE, USERNAME, USER_PERMISSIONS, permissions,
    role_grant_error, roles,
)

SESSION_SECONDS = 12 * 3600
LEGACY_ASSIGNEES = {
    "Técnico 1": "tecnico.demo", "Técnico 2": "tecnico2.demo", "Técnico 3": "tecnico3.demo",
}
SUPERVISION_VIEW = frozenset({"supervise", "view_all"})
CASE_VIEWS = (frozenset({"view_assigned"}), SUPERVISION_VIEW)
VIEWS = {
    "recepcion": (frozenset({"receive"}),),
    "fichas": CASE_VIEWS,
    "tecnico": CASE_VIEWS,
    "inscripciones": (SUPERVISION_VIEW,),
    "supervisor": (frozenset({"supervise"}),),
    "auditoria": (frozenset({"audit"}),),
}


def can_view(view, account):
    if view == "inscripciones" and account["role"] == "administrador":
        return False
    if view in {"fichas", "tecnico"} and can_read_all_cases(account):
        return True
    return any(required <= account["grants"] for required in VIEWS.get(view, ()))


def can_read_all_cases(account):
    grants = account["grants"]
    return "view_all" in grants and (
        "supervise" in grants or account["role"] not in {"recepcion", "auditor", "administrador"}
    )


class AccessFieldError(ValueError):
    def __init__(self, field, message):
        super().__init__(message)
        self.field = field


def digest(value):
    return sha256(value.encode()).hexdigest()


def assigned_to(record, username):
    value = record.get("assignee")
    return LEGACY_ASSIGNEES.get(value, value) == username


class Access:
    def __init__(self, database, demo_accounts=DEMO_ACCOUNTS):
        self.uri = database.resolve().as_uri()
        self.read_uri = self.uri + "?mode=ro"
        self.sessions = {}
        self.limits = {}
        self.lock = Lock()
        self.demo_password_lock = Lock()
        self.verified_demo_passwords = {}
        self.sample_passwords = {username: password for username, _, password in demo_accounts}
        self.dummy = generate_password_hash(secrets.token_urlsafe(32))

    def account(self, username):
        with closing(sqlite3.connect(self.read_uri, uri=True)) as db, db:
            db.execute("BEGIN")
            db.row_factory = sqlite3.Row
            row = db.execute("SELECT * FROM users WHERE username=? AND active=1", (username,)).fetchone()
            if row is None or row["role"] in self.archived_roles(db):
                return None
            account = dict(row)
            account["grants"] = permissions(db, row["role"])
            return account

    @staticmethod
    def archived_roles(db):
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='ev4_archived_roles'").fetchone():
            return frozenset()
        return frozenset(row[0] for row in db.execute("SELECT role FROM ev4_archived_roles"))

    def directory(self, account):
        with closing(sqlite3.connect(self.read_uri, uri=True)) as db, db:
            db.execute("BEGIN")
            self.authorize_admin(db, account)
            archived = self.archived_roles(db)
            return {
                "permissions": PERMISSIONS,
                "demoOnly": self.demo_enabled(db),
                "roles": [{"code": code, "name": name, "grants": sorted(permissions(db, code)),
                           "archived": code in archived}
                          for code, name in roles(db).items()],
                "accounts": [{"id": user_id, "username": name, "role": role, "active": bool(active)}
                             for user_id, name, role, active in db.execute(
                                 "SELECT id,username,role,active FROM users ORDER BY username"
                             )],
                "currentUser": account["id"],
            }

    def authorize_admin(self, db, account):
        db.row_factory = sqlite3.Row
        row = db.execute("SELECT * FROM users WHERE id=? AND active=1", (account["id"],)).fetchone()
        current = dict(row) if row else None
        if (not current or self.credential(current) != self.credential(account)
                or current["role"] in self.archived_roles(db)
                or "manage_access" not in permissions(db, current["role"])):
            raise PermissionError("No tienes permiso para administrar accesos.")
        return current

    def manage(self, account, request, open_cases):
        action, raw_role = request.get("action"), request.get("role")
        role = raw_role.strip().lower() if isinstance(raw_role, str) else ""
        user_action = action in ("deactivate-account", "reactivate-account")
        if not user_action and not ROLE_CODE.fullmatch(role):
            raise AccessFieldError("role", "Usa entre 3 y 32 letras, números, guiones o guiones bajos. Empieza con una letra.")
        password_hash = None
        if action == "create-account":
            username, password = request.get("username"), request.get("password")
            username = username.strip().lower() if isinstance(username, str) else ""
            if not USERNAME.fullmatch(username):
                raise AccessFieldError("username", "Usa entre 3 y 32 letras, números, puntos, guiones o guiones bajos.")
            if not isinstance(password, str) or not 12 <= len(password) <= 128:
                raise AccessFieldError("password", "La contraseña debe tener como mínimo 12 caracteres y como máximo 128.")
            password_hash = generate_password_hash(password)

        with closing(sqlite3.connect(self.uri + "?mode=rw", uri=True)) as db, db:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("BEGIN IMMEDIATE")
            actor = self.authorize_admin(db, account)
            existing = roles(db)
            archived = self.archived_roles(db)
            if action in ("create-account", "assign-role", "edit-role", "archive-role"):
                if role not in existing or role in archived:
                    field = {"create-account": "account-role", "assign-role": "assign-role-code"}.get(action)
                    if field:
                        raise AccessFieldError(field, "Selecciona un rol vigente.")
                    raise ValueError("Selecciona un rol vigente.")
            if action == "create-account":
                if db.execute("SELECT 1 FROM users WHERE username=? COLLATE NOCASE", (username,)).fetchone():
                    raise AccessFieldError("username", "Este nombre de usuario ya existe.")
                target = db.execute("INSERT INTO users(username,password,role) VALUES (?,?,?)",
                                    (username, password_hash, role)).lastrowid
                event = ("crear_cuenta", "cuenta", target)
            elif action == "assign-role":
                target = request.get("user")
                if type(target) is not int or target == actor["id"]:
                    raise AccessFieldError("assign-user", "Selecciona otra cuenta.")
                user = db.execute("SELECT * FROM users WHERE id=?", (target,)).fetchone()
                if not user:
                    raise AccessFieldError("assign-user", "Selecciona una cuenta registrada.")
                if user["active"]:
                    self.protect_work(db, [user], permissions(db, role), open_cases)
                db.execute("UPDATE users SET role=? WHERE id=?", (role, target))
                event = (f"asignar_rol:{role}", "cuenta", target)
            elif user_action:
                target = request.get("user")
                if type(target) is not int or target == actor["id"]:
                    raise ValueError("Selecciona otra cuenta para cambiar su estado.")
                user = db.execute("SELECT * FROM users WHERE id=?", (target,)).fetchone()
                activate = action == "reactivate-account"
                if not user or bool(user["active"]) == activate:
                    raise ValueError("La cuenta no existe o ya está en ese estado.")
                if activate and user["role"] in archived:
                    raise ValueError("Asigna un rol vigente antes de reactivar la cuenta.")
                if not activate and any(assigned_to(record, user["username"]) for record in open_cases):
                    raise ValueError("Reasigna sus fichas abiertas de EV4 antes de desactivar la cuenta.")
                db.execute("UPDATE users SET active=?, session_version=session_version+1 WHERE id=?",
                           (int(activate), target))
                event = ("reactivar_cuenta" if activate else "desactivar_cuenta", "cuenta", target)
            elif action == "restore-role":
                if role not in archived:
                    raise ValueError("Selecciona un rol archivado.")
                db.execute("DELETE FROM ev4_archived_roles WHERE role=?", (role,))
                event = (f"restaurar_rol:{role}", "rol", 0)
            elif action == "archive-role":
                if db.execute("SELECT 1 FROM users WHERE role=? AND active=1 LIMIT 1", (role,)).fetchone():
                    raise ValueError("Reasigna las cuentas activas a otro rol antes de archivarlo.")
                db.execute("""CREATE TABLE IF NOT EXISTS ev4_archived_roles (
                    role TEXT PRIMARY KEY REFERENCES roles(code),
                    archived_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                )""")
                db.execute("INSERT INTO ev4_archived_roles(role) VALUES (?)", (role,))
                event = (f"archivar_rol:{role}", "rol", 0)
            elif action in {"create-role", "edit-role"}:
                name, values = request.get("name"), request.get("grants")
                name_field = "name" if action == "create-role" else f"name-{role}"
                if not isinstance(name, str) or not 1 <= len(name.strip()) <= 60:
                    raise AccessFieldError(name_field, "Ingresa un nombre de rol de hasta 60 caracteres.")
                name = name.strip()
                if action == "create-role" and role in existing:
                    raise AccessFieldError("role", "Este código de rol ya existe.")
                if any(code != role and label == name for code, label in existing.items()):
                    raise AccessFieldError(name_field, "Este nombre visible ya está en uso.")
                if not isinstance(values, list) or not all(isinstance(value, str) for value in values):
                    raise AccessFieldError("grant", "Selecciona permisos válidos.")
                grants = set(values)
                if error := role_grant_error(grants):
                    raise AccessFieldError("grant", error)
                if "work" in grants and "view_assigned" not in grants:
                    raise AccessFieldError("grant", "Para trabajar en fichas, habilita la consulta de fichas asignadas.")
                if action == "create-role":
                    db.execute("INSERT INTO roles(code,name) VALUES (?,?)", (role, name))
                else:
                    if role == actor["role"] and "manage_access" not in grants:
                        raise AccessFieldError("grant", "Otra cuenta autorizada debe retirar el permiso de tu rol.")
                    users = db.execute("SELECT * FROM users WHERE role=? AND active=1", (role,)).fetchall()
                    self.protect_work(db, users, grants, open_cases)
                    db.execute("UPDATE roles SET name=? WHERE code=?", (name, role))
                    db.execute("DELETE FROM role_permissions WHERE role=?", (role,))
                db.executemany("INSERT INTO role_permissions(role,permission) VALUES (?,?)",
                               [(role, grant) for grant in sorted(grants)])
                event = (f"{action.split('-')[0]}_rol:{role}", "rol", 0)
            else:
                raise ValueError("Selecciona una acción válida.")

            manager = db.execute(
                USER_PERMISSIONS + " WHERE rp.permission='manage_access' AND u.active=1 LIMIT 1"
            ).fetchone()
            if not manager:
                raise ValueError("Debe quedar al menos una cuenta activa con permiso para administrar accesos.")
            db.execute("INSERT INTO audit(actor_id,role,action,entity,entity_id) VALUES (?,?,?,?,?)",
                       (actor["id"], actor["role"], *event))
            db.execute("""INSERT INTO settings(key,value) VALUES ('ev4_access_revision','1')
                          ON CONFLICT(key) DO UPDATE SET value=CAST(settings.value AS INTEGER)+1""")

    def demo_revision(self):
        with closing(sqlite3.connect(self.read_uri, uri=True)) as db:
            if not self.demo_enabled(db):
                return None
            row = db.execute("SELECT value FROM settings WHERE key='ev4_access_revision'").fetchone()
            return int(row[0]) if row else 0

    @staticmethod
    def protect_work(db, users, grants, open_cases):
        for user in users:
            if "work" not in grants and db.execute(
                "SELECT 1 FROM orders WHERE closed IS NULL AND technician=? LIMIT 1", (user["id"],)
            ).fetchone():
                raise ValueError("Reasigna las fichas abiertas de EV3 antes de retirar el permiso de técnico.")
            if not {"work", "view_assigned"} <= grants and any(
                assigned_to(record, user["username"]) for record in open_cases
            ):
                raise ValueError("Reasigna las fichas abiertas de EV4 antes de retirar el permiso de técnico.")

    @staticmethod
    def demo_enabled(db):
        return db.execute(
            "SELECT 1 FROM settings WHERE key='local_demo_only' AND value='1'"
        ).fetchone() is not None

    def demo_accounts(self):
        with closing(sqlite3.connect(self.read_uri, uri=True)) as db:
            if not self.demo_enabled(db):
                return []
            archived = self.archived_roles(db)
            active = {name: (password, label) for name, password, role, label in db.execute("""
                SELECT u.username, u.password, u.role, r.name FROM users u
                JOIN roles r ON r.code=u.role WHERE u.active=1 ORDER BY u.username
            """) if role not in archived}
        result = []
        # Concurrent selectors share the expensive checks. Reread the accounts on every
        # request so changes to roles, activation and password hashes take effect.
        with self.demo_password_lock:
            for username, (password_hash, label) in active.items():
                entry = {"username": username, "role": label}
                sample_password = self.sample_passwords.get(username)
                if sample_password:
                    cached_hash, matches = self.verified_demo_passwords.get(username, (None, False))
                    if cached_hash != password_hash:
                        matches = check_password_hash(password_hash, sample_password)
                        self.verified_demo_passwords[username] = (password_hash, matches)
                    if matches:
                        entry["password"] = sample_password
                result.append(entry)
        return result

    def technicians(self):
        with closing(sqlite3.connect(self.read_uri, uri=True)) as db:
            archived = self.archived_roles(db)
            return [username for username, role in db.execute("""
                SELECT u.username, u.role FROM users u
                JOIN role_permissions assigned ON assigned.role=u.role AND assigned.permission='view_assigned'
                JOIN role_permissions work ON work.role=u.role AND work.permission='work'
                WHERE u.active=1 ORDER BY u.username
            """) if role not in archived]

    def limited(self, scope, limit, seconds=60):
        now = time.monotonic()
        with self.lock:
            self.limits = {key: value for key, value in self.limits.items() if value[0] > now}
            expires, count = self.limits.get(scope, (now + seconds, 0))
            if count >= limit:
                return True
            self.limits[scope] = (expires, count + 1)
            return False

    def login(self, username, password, previous_token):
        account = self.account(username)
        if not check_password_hash(account["password"] if account else self.dummy, password) or not account:
            return None
        token = secrets.token_urlsafe(32)
        now = time.monotonic()
        with self.lock:
            self.sessions = {key: value for key, value in self.sessions.items() if value[0] > now}
            self.sessions.pop(digest(previous_token), None)
            self.sessions[digest(token)] = (now + SESSION_SECONDS, username, self.credential(account))
        return token

    @staticmethod
    def credential(account):
        return digest(f"{account['id']}:{account.get('session_version', 0)}:{account['password']}")

    def current(self, token):
        with self.lock:
            session = self.sessions.get(digest(token))
        if session is None or session[0] <= time.monotonic():
            return None
        account = self.account(session[1])
        return account if account and self.credential(account) == session[2] else None

    def logout(self, token):
        with self.lock:
            self.sessions.pop(digest(token), None)

    @staticmethod
    def token(header, cookie_name="ev4_session"):
        try:
            morsel = SimpleCookie(header or "").get(cookie_name)
        except CookieError:
            return ""
        return morsel.value if morsel else ""
