from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Barrier, Thread
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from werkzeug.security import generate_password_hash

from ev4_server import DemoServer
from rbac import initialize_roles


PASSWORD = "EV4-only-fixture-2026"


def make_accounts(database):
    with closing(sqlite3.connect(database)) as db, db:
        db.executescript("""
            CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT);
            CREATE TABLE roles (code TEXT PRIMARY KEY, name TEXT);
            CREATE TABLE role_permissions (role TEXT, permission TEXT, PRIMARY KEY(role,permission));
            CREATE TABLE users (id INTEGER PRIMARY KEY, username TEXT UNIQUE, password TEXT,
                                role TEXT, active INTEGER DEFAULT 1, session_version INTEGER DEFAULT 0);
            CREATE TABLE orders (id INTEGER PRIMARY KEY, technician INTEGER, closed TEXT);
            CREATE TABLE audit (actor_id INTEGER,role TEXT,action TEXT,entity TEXT,entity_id INTEGER);
        """)
        initialize_roles(db)
        db.execute("INSERT INTO roles VALUES ('turno', 'Turno de prueba')")
        db.executemany("INSERT INTO role_permissions VALUES ('turno',?)", [("view_assigned",), ("work",)])
        db.execute("DELETE FROM role_permissions WHERE role='supervisor' AND permission='receive'")
        password_hash = generate_password_hash(PASSWORD)
        db.executemany("INSERT INTO users(username,password,role,active) VALUES (?,?,?,1)",
                       [(name, password_hash, role) for name, role in (
                           ("recepcion.qa", "recepcion"), ("turno.a", "turno"),
                           ("turno.b", "tecnico"), ("supervision.qa", "supervisor"),
                           ("auditoria.qa", "auditor"), ("admin.qa", "administrador"))])


class Ev4HttpAccessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        root = Path(cls.temp.name)
        cls.accounts = root / "accounts.sqlite3"
        make_accounts(cls.accounts)
        cls.server = DemoServer(("127.0.0.1", 0), root / "ev4.sqlite3", accounts=cls.accounts)
        cls.origin = f"http://127.0.0.1:{cls.server.server_port}"
        cls.thread = Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.addClassCleanup(cls.server.server_close)
        cls.addClassCleanup(cls.thread.join)
        cls.addClassCleanup(cls.server.shutdown)

    def setUp(self):
        # Each scenario starts with its own request budget.
        with self.server.access.lock:
            self.server.access.limits.clear()

    def request(self, path, expected, data=None, cookie=None, method=None, origin=None):
        headers = {"Origin": origin or self.origin}
        if cookie:
            headers["Cookie"] = cookie
        body = None
        if data is not None:
            headers["Content-Type"] = "application/json"
            body = json.dumps(data).encode()
        try:
            response = urlopen(Request(self.origin + path, data=body, headers=headers, method=method), timeout=5)
        except HTTPError as error:
            response = error
        with response:
            self.assertEqual(response.code, expected, path)
            result = json.load(response) if response.headers.get_content_type() == "application/json" else None
            return result, response.headers.get("Set-Cookie")

    def login(self, username):
        _, cookie = self.request("/api/login", 200, {"username": username, "password": PASSWORD})
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=Strict", cookie)
        return cookie.split(";", 1)[0]

    def enroll(self, kind="Notebook"):
        return self.request("/api/registration", 201, {
            "name": "Propietario ficticio EV4", "rut": "12.345.678-5",
            "phone": "", "email": "ev4@example.com", "kind": kind,
            "accept": True, "allowEmail": True,
        })[0]

    def panel(self, view, token):
        return self.request("/api/panel?view=" + view, 200, cookie=token)[0]

    def update(self, folio, revision, changes, cookie, expected=200, origin=None):
        return self.request("/api/cases/" + folio, expected, {
            "revision": revision, "changes": changes,
        }, cookie, "PUT", origin)

    def test_concurrent_updates_use_each_case_version(self):
        first, second, third = (self.enroll() for _ in range(3))
        receiver, tech_a, tech_b = (self.login(name) for name in ("recepcion.qa", "turno.a", "turno.b"))
        supervisor = self.login("supervision.qa")
        for entry, assignee in ((first, "turno.a"), (second, "turno.b")):
            self.update(entry["folio"], self.panel("recepcion", receiver)["revision"],
                        {"stage": 2, "assignee": assignee}, receiver)

        def case_version(view, session, entry):
            return next(row["caseRevision"] for row in self.panel(view, session)["data"]["records"]
                        if row["folio"] == entry["folio"])

        def put(entry, version, changes, session, expected=200):
            return self.request("/api/cases/" + entry["folio"], expected, {
                "caseRevision": version, "changes": changes,
            }, session, "PUT")[0]

        first_version = case_version("fichas", tech_a, first)
        second_version = case_version("fichas", tech_b, second)
        third_version = case_version("recepcion", receiver, third)
        technical = {"stage": 3, "brand": "Marca QA", "services": ["Mantención física"],
                     "initial": {"condition": "Funciona", "detail": "Prueba ficticia", "together": True}}
        gate = Barrier(3, timeout=5)

        def write(entry, version, changes, session):
            gate.wait()
            return put(entry, version, changes, session)

        with ThreadPoolExecutor(max_workers=3) as pool:
            jobs = [
                pool.submit(write, first, first_version, technical, tech_a),
                pool.submit(write, second, second_version, technical, tech_b),
                pool.submit(write, third, third_version, {"stage": 2, "assignee": "turno.b"}, receiver),
            ]
            self.assertEqual([job.result()["caseRevision"] for job in jobs],
                             [first_version + 1, second_version + 1, third_version + 1])
        cases = {row["folio"]: row for row in self.panel("supervisor", supervisor)["data"]["records"]}
        self.assertEqual([cases[entry["folio"]]["stage"] for entry in (first, second, third)], [3, 3, 2])
        self.assertEqual(cases[first["folio"]]["assignee"], "turno.a")
        put(first, first_version, {"assignee": "turno.b"}, supervisor, 409)
        current = case_version("supervisor", supervisor, first)
        put(first, current, {"assignee": "turno.b"}, supervisor)
        put(first, current + 1, {"stage": 4, "results": []}, tech_a, 403)

    def test_a01_permissions_follow_assignment_and_dynamic_role(self):
        first, second = self.enroll(), self.enroll("Computador de escritorio")
        self.request("/api/demo-state", 404)
        self.request("/api/panel?view=tecnico", 401)
        receiver, tech_a, tech_b = (self.login(name) for name in ("recepcion.qa", "turno.a", "turno.b"))
        supervisor, auditor = (self.login(name) for name in ("supervision.qa", "auditoria.qa"))
        self.request("/api/panel?view=auditoria", 403, cookie=receiver)
        for entry, username in ((first, "turno.a"), (second, "turno.b")):
            view = self.panel("recepcion", receiver)
            self.assertIn(username, view["technicians"])
            self.update(entry["folio"], view["revision"], {"assignee": username, "stage": 2}, receiver)
        view = self.panel("tecnico", tech_a)
        self.assertEqual([row["folio"] for row in view["data"]["records"]], [first["folio"]])
        change = {"stage": 3, "brand": "Marca QA", "services": ["Formateo"],
                  "initial": {"condition": "Funciona", "detail": "Prueba ficticia", "together": True}}
        self.update(second["folio"], view["revision"], change, tech_a, 403)
        self.update(first["folio"], view["revision"], change, auditor, 403)
        self.update(first["folio"], view["revision"], change, tech_a, 403, "http://otro.invalid")
        self.update(first["folio"], view["revision"], change, tech_a)
        view = self.panel("supervisor", supervisor)
        self.assertNotIn("owner", next(row for row in view["data"]["records"] if row["folio"] == first["folio"]))
        self.update(first["folio"], view["revision"], {"assignee": "turno.b"}, supervisor)
        self.assertEqual(self.panel("tecnico", tech_a)["data"]["records"], [])
        records_b = self.panel("tecnico", tech_b)["data"]["records"]
        self.assertIn(first["folio"], [row["folio"] for row in records_b])
        with closing(sqlite3.connect(self.accounts)) as db, db:
            db.execute("DELETE FROM role_permissions WHERE role='turno' AND permission='view_assigned'")
        try:
            self.request("/api/panel?view=tecnico", 403, cookie=tech_a)
        finally:
            with closing(sqlite3.connect(self.accounts)) as db, db:
                db.execute("INSERT INTO role_permissions VALUES ('turno','view_assigned')")
        audit = self.panel("auditoria", auditor)
        self.assertTrue(all(set(row) <= {"folio", "assignee", "stage", "closedAt", "finalState"}
                            for row in audit["data"]["records"]))
        history = [event for event in audit["data"]["events"] if event["folio"] == first["folio"]]
        self.assertTrue({"registration", "opened", "stage", "reassignment"} <= {event.get("kind") for event in history})
        transition = next(event for event in history if event.get("kind") == "stage")
        self.assertEqual((transition["fromStage"], transition["toStage"]), (2, 3))
        self.assertTrue(any(e["actor"] == "supervision.qa" and e["folio"] == first["folio"]
                            for e in audit["data"]["events"]))

    def test_a01_owner_requires_rut_and_independent_code(self):
        entry = self.enroll()
        data = {"rut": "12.345.678-5", "code": entry["code"]}
        self.assertRegex(entry["code"], r"^[A-Z2-9]{4}-[A-Z2-9]{4}$")
        self.request("/api/owner/lookup", 200, {**data, "code": entry["code"].lower().replace("-", " ")})
        self.request("/api/owner/lookup", 404, {"rut": data["rut"]})
        self.request("/api/owner/lookup", 404, {**data, "code": entry["folio"]})
        self.request("/api/owner/lookup", 404, {**data, "code": "X" * 24})
        self.request("/api/owner/lookup", 404, {**data, "rut": "11.111.111-1"})
        receipt, _ = self.request("/api/owner/lookup", 200, data)
        self.assertEqual(receipt, {"folio": entry["folio"], "stage": 1, "kind": "Notebook"})
        self.request("/api/owner/survey", 422, {**data, "rating": 5, "comment": "Antes del cierre"})
        receiver = self.login("recepcion.qa")
        renewed, _ = self.request("/api/reissue-code", 200, {
            "folio": entry["folio"], "rut": data["rut"],
        }, receiver)
        self.assertEqual(renewed["email"], "e•••@example.com")
        self.assertEqual(renewed["folio"], entry["folio"])
        self.request("/api/owner/lookup", 404, data)
        self.request("/api/owner/lookup", 200, {**data, "code": renewed["code"]})
        legacy = "Aa01234567890123456789_-"
        with closing(sqlite3.connect(self.server.database)) as db, db:
            db.execute("UPDATE lookup_codes SET code_hash=? WHERE folio=?",
                       (sha256(legacy.encode()).hexdigest(), entry["folio"]))
        self.request("/api/owner/lookup", 200, {**data, "code": legacy})
        with closing(sqlite3.connect(self.server.database)) as db, db:
            stored = db.execute("SELECT code_hash FROM lookup_codes WHERE folio=?", (entry["folio"],)).fetchone()[0]
        self.assertEqual(len(stored), 64)
        self.assertNotEqual(stored, renewed["code"])

    def test_supervisor_reads_pending_registrations_and_assigned_cases_without_editing(self):
        first, second = self.enroll(), self.enroll("Computador de escritorio")
        supervisor, receiver, technician = (
            self.login(username) for username in ("supervision.qa", "recepcion.qa", "turno.a")
        )
        administrator = self.login("admin.qa")
        self.request("/api/panel?view=inscripciones", 403, cookie=administrator)
        self.request("/api/panel?view=recepcion", 200, cookie=administrator)
        self.request("/api/panel?view=fichas", 200, cookie=administrator)
        registrations = self.panel("inscripciones", supervisor)
        listed = {row["folio"]: row for row in registrations["data"]["records"]}
        self.assertIn(first["folio"], listed)
        self.assertTrue(listed[first["folio"]]["owner"]["rut"].startswith("•••••"))
        self.assertEqual(listed[first["folio"]]["owner"]["email"], "")
        self.request("/api/panel?view=recepcion", 403, cookie=supervisor)
        self.request("/api/panel?view=inscripciones", 403, cookie=technician)
        self.update(first["folio"], registrations["revision"],
                    {"stage": 2, "assignee": "turno.a"}, supervisor, 403)
        self.request("/api/reissue-code", 403, {"folio": first["folio"], "rut": "12.345.678-5"}, supervisor)
        receiving = self.panel("recepcion", receiver)
        self.update(first["folio"], receiving["revision"], {"stage": 2, "assignee": "turno.a"}, receiver)
        assigned = self.panel("fichas", technician)
        self.assertEqual([row["folio"] for row in assigned["data"]["records"]], [first["folio"]])
        self.assertTrue(assigned["data"]["records"][0]["editable"])
        change = {"stage": 3, "brand": "Marca QA", "services": ["Formateo"],
                  "initial": {"condition": "Funciona", "detail": "Registro técnico", "together": True}}
        self.update(first["folio"], assigned["revision"], change, technician)
        pending = self.panel("inscripciones", supervisor)["data"]["records"]
        pending_folios = {row["folio"] for row in pending}
        self.assertNotIn(first["folio"], pending_folios)
        self.assertIn(second["folio"], pending_folios)
        self.assertTrue(all(row["stage"] == 1 for row in pending))
        supervised = self.panel("fichas", supervisor)
        cases = {row["folio"]: row for row in supervised["data"]["records"]}
        self.assertNotIn(second["folio"], cases)
        self.assertTrue(all(row["stage"] >= 2 and row["assignee"] for row in cases.values()))
        self.assertEqual(cases[first["folio"]]["initial"]["detail"], "Registro técnico")
        self.assertEqual(cases[first["folio"]]["owner"]["rut"], "12.345.678-5")
        self.assertEqual(cases[first["folio"]]["owner"]["email"], "ev4@example.com")
        self.assertNotIn("code", cases[first["folio"]])
        self.assertFalse(cases[first["folio"]]["editable"])
        self.update(first["folio"], supervised["revision"], {"stage": 4, "results": []}, supervisor, 403)
        self.update(first["folio"], supervised["revision"], {"assignee": "turno.b"}, supervisor)

    def test_staff_session_cannot_use_public_registration_or_owner_actions(self):
        token = self.login("recepcion.qa")
        for path in ("/api/registration", "/api/owner/lookup", "/api/owner/survey"):
            self.request(path, 403, {}, token)
        self.request("/api/logout", 200, {}, token)
        self.assertIn("folio", self.enroll())

    def test_dynamic_access_administration(self):
        self.request("/api/access", 401)
        ordinary = self.login("auditoria.qa")
        self.request("/api/access", 403, cookie=ordinary)
        self.request("/api/access", 403, {"action": "create-role", "role": "no-permitido"}, ordinary)
        admin = self.login("admin.qa")
        role = {"action": "create-role", "role": "apoyo_qa", "name": "Apoyo QA",
                "grants": ["view_assigned", "work", "receipt"]}
        self.request("/api/access", 200, role, admin)
        self.request("/api/access", 422, role, admin)
        self.request("/api/access", 200, {"action": "create-account", "username": "apoyo.qa",
                                         "password": PASSWORD, "role": "apoyo_qa"}, admin)
        directory, _ = self.request("/api/access", 200, cookie=admin)
        new_user = next(user for user in directory["accounts"] if user["username"] == "apoyo.qa")
        self.assertEqual(set(new_user), {"id", "username", "role", "active"})
        worker = self.login("apoyo.qa")
        case = self.enroll()
        receiver = self.login("recepcion.qa")
        view = self.panel("recepcion", receiver)
        self.update(case["folio"], view["revision"], {"assignee": "apoyo.qa", "stage": 2}, receiver)
        self.request("/api/panel?view=tecnico", 200, cookie=worker)
        changed_role = {**role, "action": "edit-role", "grants": ["audit"]}
        self.request("/api/access", 422, changed_role, admin)
        self.request("/api/access", 422, {"action": "assign-role", "user": new_user["id"], "role": "auditor"}, admin)
        supervisor = self.login("supervision.qa")
        active = self.panel("supervisor", supervisor)
        self.update(case["folio"], active["revision"], {"assignee": "turno.b"}, supervisor)
        self.request("/api/access", 200, changed_role, admin)
        self.request("/api/panel?view=tecnico", 403, cookie=worker)
        self.request("/api/panel?view=auditoria", 200, cookie=worker)
        self.request("/api/access", 200, {"action": "assign-role", "user": new_user["id"], "role": "recepcion"}, admin)
        self.request("/api/panel?view=recepcion", 200, cookie=worker)
        self.request("/api/panel?view=auditoria", 403, cookie=worker)
        self.request("/api/access", 422, {"action": "edit-role", "role": "administrador",
                                         "name": "Administración", "grants": ["audit"]}, admin)
        with closing(sqlite3.connect(self.accounts)) as db, db:
            actions = {row[0] for row in db.execute("SELECT action FROM audit")}
        self.assertTrue({"create_rol:apoyo_qa", "crear_cuenta", "edit_rol:apoyo_qa", "asignar_rol:recepcion"} <= actions)

    def test_account_lifecycle_and_role_archive(self):
        admin = self.login("admin.qa")
        auditor = self.login("auditoria.qa")
        role = {"action": "create-role", "role": "archivo_qa", "name": "Archivo QA",
                "grants": ["view_assigned", "work"]}
        self.request("/api/access", 200, role, admin)
        create = {"action": "create-account", "username": "archivo.qa", "password": PASSWORD, "role": "archivo_qa"}
        self.request("/api/access", 200, create, admin)
        directory, _ = self.request("/api/access", 200, cookie=admin)
        subject = next(user["id"] for user in directory["accounts"] if user["username"] == "archivo.qa")
        disable = {"action": "deactivate-account", "user": subject}
        enable = {"action": "reactivate-account", "user": subject}
        archive = {"action": "archive-role", "role": "archivo_qa"}
        session = self.login("archivo.qa")
        self.request("/api/access", 403, disable, auditor)
        self.request("/api/access", 422, archive, admin)
        self.request("/api/access", 422, {**disable, "user": directory["currentUser"]}, admin)
        case = self.enroll()
        receiver = self.login("recepcion.qa")
        view = self.panel("recepcion", receiver)
        self.update(case["folio"], view["revision"], {"assignee": "archivo.qa", "stage": 2}, receiver)
        self.request("/api/access", 422, disable, admin)
        supervisor = self.login("supervision.qa")
        view = self.panel("supervisor", supervisor)
        self.update(case["folio"], view["revision"], {"assignee": "turno.b"}, supervisor)
        self.request("/api/access", 200, disable, admin)
        self.request("/api/panel?view=tecnico", 401, cookie=session)
        self.request("/api/login", 401, {"username": "archivo.qa", "password": PASSWORD})
        self.request("/api/access", 200, enable, admin)
        self.request("/api/panel?view=tecnico", 401, cookie=session)
        self.request("/api/panel?view=tecnico", 200, cookie=self.login("archivo.qa"))
        self.request("/api/access", 200, disable, admin)
        self.request("/api/access", 200, archive, admin)
        directory, _ = self.request("/api/access", 200, cookie=admin)
        self.assertTrue(next(item for item in directory["roles"] if item["code"] == "archivo_qa")["archived"])
        self.request("/api/access", 422, {**create, "username": "otro.qa"}, admin)
        self.request("/api/access", 422, {**role, "action": "edit-role"}, admin)
        self.request("/api/access", 422, {"action": "assign-role", "user": subject, "role": "archivo_qa"}, admin)
        self.request("/api/access", 422, enable, admin)
        self.request("/api/access", 200, {"action": "assign-role", "user": subject, "role": "auditor"}, admin)
        self.request("/api/access", 200, enable, admin)
        self.request("/api/panel?view=auditoria", 200, cookie=self.login("archivo.qa"))
        self.request("/api/access", 403, {"action": "restore-role", "role": "archivo_qa"}, auditor)
        self.request("/api/access", 200, {"action": "restore-role", "role": "archivo_qa"}, admin)
        directory, _ = self.request("/api/access", 200, cookie=admin)
        restored = next(item for item in directory["roles"] if item["code"] == "archivo_qa")
        self.assertFalse(restored["archived"])
        self.assertEqual(restored["grants"], ["view_assigned", "work"])
        self.request("/api/access", 200, {**create, "username": "restaurado.qa"}, admin)
        self.request("/api/access", 200, {"action": "assign-role", "user": subject, "role": "archivo_qa"}, admin)
        self.request("/api/access", 422, {"action": "restore-role", "role": "archivo_qa"}, admin)

    def test_a07_login_logout_and_credential_revocation(self):
        self.request("/api/login", 401, {"username": "auditoria.qa", "password": "incorrecta"})
        token = self.login("auditoria.qa")
        self.request("/api/panel?view=auditoria", 200, cookie=token)
        self.request("/api/logout", 200, {}, token)
        self.request("/api/panel?view=auditoria", 401, cookie=token)
        token = self.login("auditoria.qa")
        with closing(sqlite3.connect(self.accounts)) as db, db:
            db.execute("UPDATE users SET session_version=session_version+1 WHERE username='auditoria.qa'")
        self.request("/api/panel?view=auditoria", 401, cookie=token)


if __name__ == "__main__":
    unittest.main()
