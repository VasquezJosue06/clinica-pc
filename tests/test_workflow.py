import re
import sqlite3
import tempfile
import unittest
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

    def receive(self, client, register_id):
        return self.post(client, "/recepcion", {
            "action": "admit", "registration": register_id, "rut": "12345678-5",
            "activity": "Mantención lógica", "technician": "2", "kind": "Notebook",
            "brand": "Demo", "model": "Equipo", "serial": f"SIM-{register_id}",
            "accessories": "Cargador", "diagnosis": "Inicio lento", "work": "Revisar inicio",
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
        with sqlite3.connect(backup) as restored:
            self.assertEqual(restored.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            self.assertEqual(restored.execute("SELECT status FROM orders").fetchone()[0], "Anulada")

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
