import re
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from app import InputError, create_app, db, normal_rut
from werkzeug.security import generate_password_hash


class WorkflowTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.database = Path(self.folder.name) / "test.sqlite3"
        self.app = create_app({"TESTING": True, "DATABASE": str(self.database), "SECRET_KEY": "test-only"})
        self.runner = self.app.test_cli_runner()
        result = self.runner.invoke(args=["init-db"])
        self.assertEqual(result.exit_code, 0, result.output)
        self.password = "Demo-Password-2026"
        with self.app.app_context():
            hashed = generate_password_hash(self.password)
            db().executemany("INSERT INTO users(username, password, role) VALUES (?,?,?)", [
                ("recepcion", hashed, "recepcion"), ("tecnico", hashed, "tecnico"),
                ("segundo", hashed, "tecnico"), ("supervisor", hashed, "supervisor"),
                ("administrador", hashed, "administrador"), ("auditor", hashed, "auditor"),
            ])
        self.owner = self.app.test_client()
        self.owner.get("/")

    def post(self, client, path, payload):
        with client.session_transaction() as current:
            csrf = current["csrf"]
        return client.post(path, data={**payload, "csrf": csrf})

    def login(self, name):
        client = self.app.test_client()
        client.get("/acceso")
        result = self.post(client, "/acceso", {"username": name, "password": self.password})
        self.assertEqual(result.status_code, 303)
        return client

    def register(self, serial, **extra):
        values = {
            "rut": "12.345.678-5", "name": "Persona ficticia", "phone": "+56900000000",
            "phone_ok": "1", "stats_ok": "1", "accept": "1", "kind": "Notebook",
            "brand": "Demo", "model": "Equipo", "serial": serial,
        }
        return self.post(self.owner, "/inscripcion", {**values, **extra})

    def receive(self, client, register_id, **extra):
        return self.post(client, "/recepcion", {
            "action": "admit", "registration": register_id, "rut": "12345678-5",
            "activity": "Mantención lógica", "technician": "2", "kind": "Notebook",
            "brand": "Demo", "model": "Equipo", "serial": f"SIM-{register_id}",
            "accessories": "Cargador", "diagnosis": "Inicio lento", "work": "Revisar inicio",
            **extra,
        })

    def action(self, client, order_path, action, **data):
        return self.post(client, order_path + "/acciones", {"action": action, **data})

    def row(self, statement, params=()):
        with self.app.app_context():
            return db().execute(statement, params).fetchone()

    def test_complete_journey_roles_audit_and_survey(self):
        self.assertEqual(self.register("SIM-1", rut="12345678-4").status_code, 400)
        self.assertEqual(self.register("SIM-1", accept="0").status_code, 400)
        for serial in ("SIM-1", "SIM-2"):
            result = self.register(serial)
            self.assertEqual(result.status_code, 303)
            confirmation = self.owner.get(result.location)
            self.assertIn("Inscripción confirmada", confirmation.text)
            self.assertNotIn("Persona ficticia", confirmation.text)
        reception = self.login("recepcion")
        candidates = self.post(reception, "/recepcion", {"rut": "12345678-5"}).text
        self.assertIn("SIM-1", candidates)
        self.assertIn("SIM-2", candidates)
        self.assertEqual(self.row("SELECT COUNT(*) FROM owners")[0], 1)
        result = self.receive(reception, 1)
        self.assertEqual(result.status_code, 303)
        order_path = result.location
        self.assertEqual(self.receive(reception, 1).location, order_path)
        self.assertEqual(self.row("SELECT COUNT(*) FROM orders")[0], 1)
        self.assertEqual(self.owner.get(order_path).status_code, 302)
        self.assertEqual(self.owner.post("/inscripcion").status_code, 400)
        self.assertEqual(self.action(reception, order_path, "initial").status_code, 403)
        self.assertEqual(self.login("segundo").get(order_path).status_code, 403)
        self.assertEqual(reception.get("/auditoria").status_code, 403)
        tech = self.login("tecnico")
        self.assertIn("Verificación inicial", tech.get(order_path).text)
        self.action(tech, order_path, "close", final_state="Operativo")
        self.assertEqual(self.row("SELECT stage FROM orders")[0], 2)
        self.action(tech, order_path, "initial", condition="Funciona parcialmente", details="Inicio lento", together="1")
        self.assertIn("Pauta", tech.get(order_path).text)
        self.action(tech, order_path, "checklist", item0="Realizado", item1="Realizado", item2="No aplica")
        self.action(tech, order_path, "note", note="<texto técnico>", blocking="1")
        visible = tech.get(order_path).text
        self.assertIn("&lt;texto técnico&gt;", visible)
        self.action(tech, order_path, "notes_done")
        self.action(tech, order_path, "final", condition="Funciona", details="Arranque verificado")
        self.assertIn("+56900000000", tech.get(order_path).text)
        self.action(tech, order_path, "contact", channel="Correo", contact_result="Avisado", contact_detail="Contacto")
        self.assertEqual(self.row("SELECT stage FROM orders")[0], 6)
        self.action(tech, order_path, "contact", channel="Teléfono", contact_result="Sin respuesta", contact_detail="Intento")
        self.assertEqual(self.row("SELECT stage FROM orders")[0], 6)
        self.action(tech, order_path, "contact", channel="Teléfono", contact_result="Avisado", contact_detail="Aviso confirmado")
        self.action(tech, order_path, "joint", joint_result="Prueba completada", pickup="Tercero autorizado",
                    third_channel="Teléfono", pickup_reference="Autorización simulada")
        self.action(tech, order_path, "close", final_state="Operativo")
        self.assertEqual(self.row("SELECT stage FROM orders")[0], 8)
        self.action(tech, order_path, "resolve", observation="1", resolution="Revisión documentada")
        self.action(tech, order_path, "close", final_state="Operativo")
        stage, status, token = self.row("SELECT stage,status,survey_token FROM orders")
        self.assertEqual((stage, status), (9, "Cerrada"))
        self.assertIn("Operativo", tech.get(order_path + "/comprobante").text)
        survey = f"/encuesta/{token}"
        self.assertEqual(self.owner.get(survey).status_code, 200)
        self.assertEqual(self.post(self.owner, survey, {"score": "7"}).status_code, 303)
        self.assertEqual(self.post(self.owner, survey, {"score": "7"}).status_code, 404)
        self.assertEqual(self.row("SELECT votes FROM surveys WHERE score=7")[0], 1)
        auditor = self.login("auditor")
        timeline = auditor.get("/auditoria")
        self.assertIn("close", timeline.text)
        self.assertNotIn("+56900000000", timeline.text)
        self.assertIn("PC-", self.post(auditor, "/historial", {"serial": "sim-1"}).text)
        with self.app.app_context():
            with self.assertRaises(sqlite3.IntegrityError):
                db().execute("DELETE FROM audit")

    def test_operations_checklist_limit_reassignment_and_backup(self):
        manager = self.login("supervisor")
        admin = self.login("administrador")
        for serial in ("SIM-1", "SIM-2"):
            self.assertEqual(self.register(serial).status_code, 303)
        self.assertEqual(admin.get("/configuracion").status_code, 200)
        self.assertEqual(self.post(manager, "/configuracion", {
            "action": "checklist", "activity": "Mantención lógica", "year": "2020",
            "items": "Comprobar inicio\nRevisar registro"}).status_code, 303)
        self.assertEqual(self.row("SELECT COUNT(*) FROM checklists")[0], 4)
        self.post(manager, "/configuracion", {"action": "limit", "cutoff": "", "capacity": "1"})
        reception = self.login("recepcion")
        order_path = self.receive(reception, 1).location
        self.assertIn("Se alcanzó el tope", self.receive(reception, 2).text)
        self.action(manager, order_path, "assign", technician="3")
        self.assertEqual(self.login("tecnico").get(order_path).status_code, 403)
        self.assertEqual(self.login("segundo").get(order_path).status_code, 200)
        self.action(manager, order_path, "cancel", reason="Simulación de retiro anticipado")
        self.assertEqual(self.row("SELECT status FROM orders")[0], "Anulada")
        backup = Path(self.folder.name) / "backup.sqlite3"
        result = self.runner.invoke(args=["backup", str(backup)])
        self.assertEqual(result.exit_code, 0, result.output)
        with closing(sqlite3.connect(backup)) as restored:
            self.assertEqual(restored.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            self.assertEqual(restored.execute("SELECT status FROM orders").fetchone()[0], "Anulada")

    def test_dynamic_roles_enforce_changes_in_existing_sessions(self):
        admin = self.login("administrador")
        supervisor = self.login("supervisor")
        self.assertIn("Crear rol", admin.get("/roles").text)
        self.assertEqual(supervisor.get("/roles").status_code, 403)
        create = {"action": "create", "role": "inspector", "name": "Inspector",
                  "permission": ["view_all", "history"]}
        self.assertEqual(self.post(supervisor, "/roles", create).status_code, 403)
        self.assertEqual(self.post(admin, "/roles", create).status_code, 303)
        self.assertIn("Inspector", admin.get("/roles").text)
        existing_session = self.login("recepcion")
        self.post(admin, "/roles", {"action": "assign", "user": "1", "role": "inspector"})
        self.assertIn("Inspector", existing_session.get("/panel").text)
        self.assertEqual(existing_session.get("/recepcion").status_code, 403)
        self.assertEqual(existing_session.get("/historial").status_code, 200)
        invalid = self.post(admin, "/roles", {**create, "action": "edit", "permission": ["unknown"]})
        self.assertEqual(invalid.status_code, 303)
        self.assertIn("no existe", admin.get("/roles").text)
        self.assertEqual(existing_session.get("/historial").status_code, 200)
        self.post(admin, "/roles", {**create, "action": "edit", "permission": []})
        self.assertEqual(existing_session.get("/panel").status_code, 403)
        self.post(admin, "/roles", {"action": "edit", "role": "administrador",
                                    "name": "Administración", "permission": ["view_all"]})
        self.assertIn("Otra cuenta autorizada", admin.get("/roles").text)
        self.assertEqual(admin.get("/auditoria").status_code, 200)
        result = self.runner.invoke(args=["init-db"])
        self.assertEqual(result.exit_code, 0, result.output)
        self.assertEqual(existing_session.get("/historial").status_code, 403)
        self.post(admin, "/roles", {"action": "create", "role": "taller", "name": "Equipo taller",
                                    "permission": ["view_assigned", "work", "receipt"]})
        self.post(admin, "/roles", {"action": "assign", "user": "2", "role": "taller"})
        self.assertEqual(self.register("SIM-1").status_code, 303)
        order_response = self.receive(supervisor, 1)
        self.assertEqual(order_response.status_code, 303)
        self.assertEqual(self.login("tecnico").get(order_response.location).status_code, 200)
        self.post(admin, "/roles", {"action": "edit", "role": "taller", "name": "Equipo taller",
                                    "permission": ["view_assigned"]})
        self.assertIn("Reasigne las fichas", admin.get("/roles").text)

    def test_dynamic_worker_and_legacy_migration(self):
        legacy_path = Path(self.folder.name) / "legacy.sqlite3"
        schema = Path(__file__).resolve().parents[1].joinpath("schema.sql").read_text()
        legacy_schema = schema.replace("role TEXT NOT NULL REFERENCES roles(code),\n    active",
            "role TEXT NOT NULL CHECK(role IN ('recepcion','tecnico','supervisor','administrador','auditor')),\n    active")
        with closing(sqlite3.connect(legacy_path)) as legacy:
            legacy.executescript(legacy_schema)
            legacy.execute("INSERT INTO users VALUES (42,?,?,?,1)",
                           ("equipo.legacy", generate_password_hash(self.password), "administrador"))
            legacy.execute("INSERT INTO audit(actor_id,role,action,entity,entity_id) VALUES (42,'administrador','previo','cuenta',42)")
            legacy.commit()
        migrated = create_app({"TESTING": True, "DATABASE": str(legacy_path), "SECRET_KEY": "legacy"})
        result = migrated.test_cli_runner().invoke(args=["init-db"])
        self.assertEqual(result.exit_code, 0, result.output)
        with migrated.app_context():
            self.assertFalse(db().execute("PRAGMA foreign_key_check").fetchone())
            self.assertEqual(db().execute("SELECT actor_id FROM audit").fetchone()[0], 42)
        admin = migrated.test_client()
        admin.get("/acceso")
        self.assertEqual(self.post(admin, "/acceso", {"username": "equipo.legacy",
                                                       "password": self.password}).status_code, 303)
        self.post(admin, "/roles", {"action": "create", "role": "taller", "name": "Equipo taller",
                                    "permission": ["view_assigned", "work"]})
        result = migrated.test_cli_runner().invoke(args=["add-user", "taller.demo", "taller",
                                                          "--password", self.password])
        self.assertEqual(result.exit_code, 0, result.output)
        with migrated.app_context():
            self.assertEqual(db().execute("SELECT role FROM users WHERE username='taller.demo'").fetchone()[0],
                             "taller")

    def test_intake_without_equipment_data_or_power(self):
        common = {"kind": "", "brand": "", "model": "", "power": "No enciende"}
        first = self.register("", issue="No responde al botón", **common)
        second = self.register("No sé", issue="Sin imagen", **common)
        self.assertEqual((first.status_code, second.status_code), (303, 303))
        self.assertEqual(self.register("", power="desconocido").status_code, 400)
        self.assertEqual(self.register("provisional:manual").status_code, 400)
        self.assertEqual(self.row("SELECT COUNT(DISTINCT device_id) FROM registrations")[0], 2)
        reception = self.login("recepcion")
        candidates = self.post(reception, "/recepcion", {"rut": "12345678-5"})
        for text in ("PRE-00001", "PRE-00002", "No responde al botón", "Sin imagen"):
            self.assertIn(text, candidates.text)
        self.assertNotIn("provisional:", candidates.text)
        result = self.receive(reception, 1, kind="", brand="", model="", serial="", diagnosis="", work="")
        self.assertEqual(result.status_code, 303)
        self.assertIn("No disponible", reception.get(result.location).text)
        self.assertIn("Pendiente de diagnóstico", reception.get(result.location).text)
        identified = self.receive(reception, 2, serial="SERIE-RECUPERADA")
        self.assertEqual(identified.status_code, 303)
        self.assertIn("SERIE-RECUPERADA", reception.get(identified.location).text)
        first_folio, first_id = self.row("SELECT folio,device_id FROM orders ORDER BY id")
        auditor = self.login("auditor")
        self.assertIn(first_folio, self.post(auditor, "/historial", {"serial": first_folio.lower()}).text)
        tech = self.login("tecnico")
        self.action(tech, result.location, "initial", condition="No funciona", details="No enciende", together="1")
        self.assertEqual(self.row("SELECT stage FROM orders ORDER BY id")[0], 3)
        self.action(tech, result.location, "record_serial", serial="SERIE-RECUPERADA")
        self.assertIn("No disponible", tech.get(result.location).text)
        self.action(tech, result.location, "record_serial", serial="SERIE-TALLER")
        self.assertIn("SERIE-TALLER", tech.get(result.location).text)
        self.assertEqual(self.row("SELECT device_id FROM orders WHERE folio=?", (first_folio,))[0], first_id)
        self.assertIn(first_folio, self.post(auditor, "/historial", {"serial": "serie-taller"}).text)

    def test_seed_demo_creates_fifteen_distinct_receptions_without_resetting_progress(self):
        demo_path = Path(self.folder.name) / "demo.sqlite3"
        app = create_app({"TESTING": True, "DATABASE": str(demo_path), "SECRET_KEY": "demo-test"})
        runner = app.test_cli_runner()
        self.assertEqual(runner.invoke(args=["init-db"]).exit_code, 0)
        first_run = runner.invoke(args=["seed-demo"])
        self.assertEqual(first_run.exit_code, 0, first_run.output)
        with app.app_context():
            orders = db().execute("SELECT * FROM orders ORDER BY folio").fetchall()
            self.assertEqual([row["folio"] for row in orders],
                             [f"PC-DEMO-{index:02}" for index in range(1, 16)])
            self.assertEqual(len({row["device_id"] for row in orders}), 15)
            self.assertEqual({row["stage"] for row in orders}, {2})
            self.assertFalse(orders[9]["serial"])
            self.assertEqual(db().execute("SELECT COUNT(*) FROM registrations WHERE consumed=1").fetchone()[0], 15)
            self.assertEqual([row[0] for row in db().execute("SELECT COUNT(*) FROM orders GROUP BY technician")],
                             [3, 3, 3, 3, 3])
            self.assertEqual([row[0] for row in db().execute("""
                SELECT COUNT(*) FROM devices GROUP BY owner_id HAVING COUNT(*) > 1 ORDER BY COUNT(*) DESC
            """)], [3, 2])
            for owner in db().execute("SELECT rut FROM owners"):
                self.assertEqual(normal_rut(owner["rut"]), owner["rut"])
            db().execute("UPDATE orders SET stage=3, initial_condition='Funciona' WHERE folio='PC-DEMO-01'")
        second_run = runner.invoke(args=["seed-demo"])
        self.assertEqual(second_run.exit_code, 0, second_run.output)
        self.assertIn("Nuevas: 0", second_run.output)
        with app.app_context():
            self.assertEqual(db().execute("SELECT COUNT(*) FROM orders").fetchone()[0], 15)
            self.assertEqual(db().execute("SELECT stage FROM orders WHERE folio='PC-DEMO-01'").fetchone()[0], 3)
            self.assertFalse(db().execute("PRAGMA foreign_key_check").fetchone())

    def test_rut_validation_and_public_headers(self):
        self.assertEqual(normal_rut("12.345.678-5"), "12345678-5")
        for invalid in ("12345678-4", "0-0", "１-9", "12..345.678-5"):
            with self.subTest(invalid=invalid), self.assertRaises(InputError):
                normal_rut(invalid)
        result = self.owner.get("/")
        self.assertIn("frame-ancestors 'none'", result.headers["Content-Security-Policy"])
        self.assertEqual(result.headers["Cache-Control"], "no-store")


if __name__ == "__main__":
    unittest.main()
