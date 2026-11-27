import json
import re
import sqlite3
import tempfile
import unittest
from contextlib import closing
from io import BytesIO
from pathlib import Path
from threading import Thread
from unittest.mock import patch
from urllib.request import ProxyHandler, build_opener

from app import InputError, create_app, db, normal_rut
from pypdf import PdfReader
from werkzeug.security import generate_password_hash
from werkzeug.serving import make_server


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
        lookup = {"rut": "12.345.678-5", "code": self.row("SELECT token FROM registrations WHERE id=1")[0]}
        self.owner.get("/consulta")
        public_order = self.post(self.owner, "/consulta", lookup).text
        self.assertIn("En trabajo", public_order)
        self.assertNotIn("Comprobante de atención", public_order)
        self.assertNotIn("+56900000000", public_order)
        self.assertEqual(self.post(self.owner, "/consulta", {**lookup, "code": "incorrecto"}).status_code, 404)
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
        old_id = self.row("SELECT checklist_id FROM orders")[0]
        manager = self.login("supervisor")
        checklist_year = self.row("SELECT year FROM checklists WHERE id=?", (old_id,))[0]
        new_checklist = {"action": "checklist", "activity": "Mantención lógica", "year": str(checklist_year),
                         "items": "Revisar arranque y almacenamiento"}
        self.assertEqual(self.post(manager, "/configuracion", new_checklist).status_code, 303)
        self.assertIn("Revisar arranque y almacenamiento", tech.get(order_path).text)
        self.action(tech, order_path, "checklist", checklist_id=str(old_id), item0="Realizado")
        self.assertEqual(self.row("SELECT stage FROM orders")[0], 3)
        new_id = self.row("SELECT id FROM checklists WHERE activity=? AND year=? AND version=2",
                          ("Mantención lógica", checklist_year))[0]
        self.action(tech, order_path, "checklist", checklist_id=str(new_id), item0="Realizado")
        self.assertEqual(self.row("SELECT checklist_id FROM orders")[0], new_id)
        self.assertEqual(self.post(manager, "/configuracion", {**new_checklist, "items": "Verificar nueva versión"}).status_code, 303)
        applied = tech.get(order_path).text
        self.assertIn("Revisar arranque y almacenamiento", applied)
        self.assertNotIn("Verificar nueva versión", applied)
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
        public_receipt = self.post(self.owner, "/consulta", lookup).text
        self.assertIn("Comprobante de atención", public_receipt)
        self.assertIn("Operativo", public_receipt)
        self.assertNotIn("Autorización simulada", public_receipt)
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
        self.assertIn("<td>Anulado</td>", manager.get(order_path).text)
        self.assertIn("Anulado · ficha", admin.get("/auditoria").text)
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
        legacy_schema = legacy_schema.replace(",\n    session_version INTEGER NOT NULL DEFAULT 0", "")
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
        first = self.register("", issue="No responde al botón", reported_accessories="Bolso", **common)
        second = self.register("No sé", issue="Sin imagen", **common)
        self.assertEqual((first.status_code, second.status_code), (303, 303))
        self.assertEqual(self.register("", power="desconocido").status_code, 400)
        self.assertEqual(self.register("provisional:manual").status_code, 400)
        self.assertEqual(self.row("SELECT COUNT(DISTINCT device_id) FROM registrations")[0], 2)
        reception = self.login("recepcion")
        candidates = self.post(reception, "/recepcion", {"rut": "12345678-5"})
        for text in ("PRE-00001", "PRE-00002", "No responde al botón", "Sin imagen", "Bolso"):
            self.assertIn(text, candidates.text)
        self.assertNotIn("provisional:", candidates.text)
        result = self.receive(reception, 1, kind="", brand="", model="", serial="", diagnosis="", work="")
        self.assertEqual(result.status_code, 303)
        self.assertIn("No disponible", reception.get(result.location).text)
        detail = reception.get(result.location).text
        self.assertIn("Pendiente de diagnóstico", detail)
        self.assertIn("Accesorios recibidos</dt><dd>Cargador", detail)
        self.assertIn("Accesorios declarados</dt><dd>Bolso", detail)
        self.assertIn("El técnico asignado", detail)
        self.assertNotIn("Ir al paso actual", detail)
        identified = self.receive(reception, 2, serial="SERIE-RECUPERADA")
        self.assertEqual(identified.status_code, 303)
        self.assertIn("SERIE-RECUPERADA", reception.get(identified.location).text)
        first_folio, first_id = self.row("SELECT folio,device_id FROM orders ORDER BY id")
        second_folio = self.row("SELECT folio FROM orders ORDER BY id DESC")[0]
        auditor = self.login("auditor")
        history = auditor.get("/historial").text
        self.assertIn(first_folio, history)
        self.assertIn(second_folio, history)
        self.assertLess(history.index(second_folio), history.index(first_folio))
        filtered = self.post(auditor, "/historial", {"serial": first_folio.lower()}).text
        self.assertIn(first_folio, filtered)
        self.assertNotIn(second_folio, filtered)
        tech = self.login("tecnico")
        self.assertIn("Ir al paso actual", tech.get(result.location).text)
        self.action(tech, result.location, "initial", condition="No funciona", details="No enciende")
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

    def test_http_server_serves_public_pages_and_assets(self):
        server = make_server("127.0.0.1", 0, self.app)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            base = f"http://127.0.0.1:{server.server_port}"
            browser = build_opener(ProxyHandler({}))
            for route, marker in (
                ("/", "Clínica del PC".encode()),
                ("/inscripcion", b"Inscriba su equipo"),
                ("/consulta", b"Consultar mi equipo"),
                ("/acceso", "Iniciar sesión".encode()),
                ("/static/style.css", b"--panel-radius"),
                ("/static/inacap-60-blanco.png", b"\x89PNG\r\n\x1a\n"),
                ("/static/acceso-campus.jpg", b"\xff\xd8"),
                ("/static/account-actions.js", b"showModal"),
            ):
                with self.subTest(route=route), browser.open(base + route, timeout=8) as response:
                    self.assertEqual(response.status, 200)
                    self.assertIn(marker, response.read())
        finally:
            server.shutdown()
            thread.join()
            server.server_close()

    def test_checklist_uploads_and_pdf_download_permissions(self):
        samples = Path(__file__).resolve().parents[1] / "pautas"
        supervisor, technician = self.login("supervisor"), self.login("tecnico")
        cases = (
            ("pauta-mantencion-fisica.pdf", "Mantención física", "Inspeccionar la carcasa"),
            ("pauta-mantencion-logica.docx", "Mantención lógica", "Registrar el tiempo"),
            ("pauta-formateo.xlsx", "Formateo", "Confirmar la autorización"),
        )
        for name, activity, first_item in cases:
            with self.subTest(name=name), (samples / name).open("rb") as upload:
                data = {"action": "checklist", "year": "2099", "activity": activity,
                        "checklist_file": (upload, name)}
                self.assertEqual(self.post(supervisor, "/configuracion", data).status_code, 303)
                checklist_id, items = self.row("SELECT id,items FROM checklists WHERE activity=? AND year=2099",
                                               (activity,))
                self.assertEqual(len(json.loads(items)), 5)
                path = f"/configuracion/pautas/{checklist_id}/pdf"
                self.assertIn(path, supervisor.get("/configuracion").text)
                self.assertEqual(technician.get(path).status_code, 403)
                with supervisor.get(path) as download:
                    self.assertEqual(download.mimetype, "application/pdf")
                    self.assertIn("attachment", download.headers["Content-Disposition"])
                    self.assertIn(first_item, PdfReader(BytesIO(download.data)).pages[0].extract_text())
        invalid = {"action": "checklist", "year": "2098", "activity": "Formateo",
                   "checklist_file": (BytesIO(b"formato invalido"), "pauta.docx")}
        self.assertEqual(self.post(supervisor, "/configuracion", invalid).status_code, 303)
        self.assertIn("No se pudo leer el archivo", supervisor.get("/configuracion").text)
        self.assertIsNone(self.row("SELECT id FROM checklists WHERE year=2098"))

    def test_account_activation_requires_permission(self):
        manager, supervisor = self.login("administrador"), self.login("supervisor")
        settings = "/configuracion"
        account = {"action": "account", "username": "prueba.cuenta", "password": self.password, "role": "recepcion"}
        self.assertEqual(self.post(manager, settings, account).status_code, 303)
        user_id = self.row("SELECT id FROM users WHERE username=?", (account["username"],))[0]
        old_session = self.login(account["username"])
        self.assertEqual(self.post(manager, settings, {"action": "deactivate", "user": user_id}).status_code, 303)
        self.assertIn("Reactivar prueba.cuenta", manager.get(settings).text)
        data = {"action": "reactivate", "user": user_id}
        self.assertEqual(self.post(supervisor, settings, data).status_code, 403)
        self.assertEqual(self.row("SELECT active FROM users WHERE id=?", (user_id,))[0], 0)
        self.assertEqual(self.post(manager, settings, data).status_code, 303)
        self.assertIn("Cuenta reactivada", manager.get(settings).text)
        self.assertEqual(old_session.get("/recepcion").status_code, 302)
        self.assertEqual(self.login(account["username"]).get("/recepcion").status_code, 200)
        self.assertIsNotNone(self.row("SELECT id FROM audit WHERE action='reactivar_cuenta' AND entity_id=?", (user_id,)))

    def test_login_capacity_from_shared_address_and_repeated_attempts(self):
        with self.app.app_context():
            hashed = self.row("SELECT password FROM users WHERE username='tecnico'")[0]
            db().executemany("INSERT INTO users(username,password,role) VALUES (?,?,'tecnico')",
                             [(f"taller-{index:02}", hashed) for index in range(45)])
        with patch("app.time.time", return_value=1795795200):
            for index in range(45):
                self.login(f"taller-{index:02}")
            for _ in range(12):
                self.login("taller-00")
            client = self.app.test_client()
            client.get("/acceso")
            for _ in range(9):
                self.assertEqual(self.post(client, "/acceso", {
                    "username": "taller-00", "password": "incorrecta"
                }).status_code, 400)
            self.login("taller-00")
            for _ in range(10):
                self.assertEqual(self.post(client, "/acceso", {
                    "username": "taller-00", "password": "incorrecta"
                }).status_code, 400)
            self.assertEqual(self.post(client, "/acceso", {
                "username": " TALLER-00 ", "password": "incorrecta"
            }).status_code, 429)
            for _ in range(12):
                self.assertEqual(self.post(client, "/acceso", {"username": "!"}).status_code, 400)
            self.assertEqual(self.post(client, "/acceso", {"username": "!"}).status_code, 429)
        with patch("app.time.time", return_value=1795795800):
            self.login("taller-00")


if __name__ == "__main__":
    unittest.main()
