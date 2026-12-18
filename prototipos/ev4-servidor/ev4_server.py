"""Serve the EV4 HTML and its shared demo data on a trusted local network."""
import argparse
from contextlib import closing
from datetime import datetime, timezone
from ipaddress import IPv4Address
from email.message import EmailMessage
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import smtplib
import ssl
import sqlite3
from threading import BoundedSemaphore, Event, Thread
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo

from reportlab.graphics import renderSVG
from reportlab.graphics.barcode.qr import QrCodeWidget
from reportlab.graphics.shapes import Drawing
from werkzeug.security import generate_password_hash

from ev4_access import (
    Access, AccessFieldError, SESSION_SECONDS, SUPERVISION_VIEW, assigned_to, can_read_all_cases, can_view, digest,
)
from rbac import DEMO_ACCOUNTS, initialize_roles

ROOT = Path(__file__).resolve().parent
DEMO_HTML = ROOT.parent / "ev4-autonomo" / "Clinica-PC-EV4.html"
SHARED_DEMO_ACCOUNTS = tuple(
    (username, role, f"EV4-Practica-Compartida-{index:02d}")
    for index, (username, role, _) in enumerate(
        (account for account in DEMO_ACCOUNTS if account[0] not in {"tecnico4.demo", "tecnico5.demo"}), 1
    )
)


def prepare_shared_demo(folder, demo_accounts=SHARED_DEMO_ACCOUNTS):
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    accounts = folder / "cuentas-ficticias.sqlite3"
    cases = folder / "fichas-ficticias.sqlite3"
    with closing(sqlite3.connect(accounts)) as db, db:
        db.executescript((ROOT / "schema.sql").read_text())
        db.execute("BEGIN IMMEDIATE")
        initialize_roles(db)
        if not db.execute("SELECT 1 FROM settings WHERE key='ev4_shared_demo_initialized'").fetchone():
            for username, role, password in demo_accounts:
                db.execute("INSERT INTO users (username,password,role) VALUES (?,?,?)",
                           (username, generate_password_hash(password), role))
            db.executemany("INSERT INTO settings VALUES (?, '1')",
                           [("local_demo_only",), ("ev4_shared_demo_initialized",)])
    return cases, accounts
EMAIL = re.compile(r"[^\s@,;<>]+@[^\s@,;<>]+")
LOOKUP_ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"
LEGACY_LOOKUP = re.compile(r"[A-Za-z0-9_-]{24}")


def registration_qr(url):
    size = 192
    drawing = Drawing(size, size)
    drawing.add(QrCodeWidget(url, barWidth=size, barHeight=size, barBorder=4))
    svg = renderSVG.drawToString(drawing)
    return svg[svg.index("<svg"):].encode()


def lookup_code(value):
    if not isinstance(value, str) or len(value) > 32:
        return None
    code = value.strip()
    if LEGACY_LOOKUP.fullmatch(code):
        return code
    compact = re.sub(r"[ -]", "", code).upper()
    if len(compact) == 8 and all(character in LOOKUP_ALPHABET for character in compact):
        return compact[:4] + "-" + compact[4:]
    return None


EQUIPMENT = {"Notebook", "Computador de escritorio", "Otro"}


def registration_data(value):
    if not isinstance(value, dict) or value.get("accept") is not True or value.get("allowEmail") is not True:
        return None
    fields = {"name": 120, "rut": 12, "phone": 25, "email": 150, "kind": 40}
    if any(not isinstance(value.get(key), str) or len(value[key]) > limit for key, limit in fields.items()):
        return None
    name, rut, phone, email, kind = (value[key].strip() for key in fields)
    digits = rut.replace(".", "").replace("-", "").upper()
    if not re.fullmatch(r"[1-9][0-9]{0,7}[0-9K]", digits):
        return None
    total = sum(int(digit) * (2 + index % 6) for index, digit in enumerate(reversed(digits[:-1])))
    if digits[-1] != "0123456789K"[(11 - total % 11) % 11]:
        return None
    canonical_rut = f"{int(digits[:-1]):,}".replace(",", ".") + "-" + digits[-1]
    if (not name or kind not in EQUIPMENT or not EMAIL.fullmatch(email)
            or phone and not re.fullmatch(r"(?:\+[0-9]{2} )?[0-9] [0-9]{4} [0-9]{4}", phone)):
        return None
    return {"owner": {"name": name, "rut": canonical_rut, "phone": phone, "email": email}, "kind": kind}


FOLIO = re.compile(r"PC-(?:D\d{3}|\d{4,})")


CHECKLIST_ANSWERS = {"Sí", "No", "N/A"}
FORMAT_REQUIREMENTS = {
    "Confirmar autorización explícita para formatear",
    "Verificar que el respaldo se puede abrir antes de continuar",
}

CHECKLIST_CATALOG = json.loads(DEMO_HTML.read_text(encoding="utf-8").split(
    '<script type="application/json" id="ev4-checklists">', 1)[1].split("</script>", 1)[0])
BASE_CHECKLISTS = [
    {"service": service, "year": 2026, "version": 1, "groups": groups}
    for service, groups in CHECKLIST_CATALOG.items()
]


def checklist_versions(data):
    return BASE_CHECKLISTS + data.get("publishedChecklists", [])


def select_checklists(data, services):
    year = datetime.now(ZoneInfo("America/Santiago")).year
    versions = checklist_versions(data)
    return {
        service: max((row for row in versions if row["service"] == service
                      and (row["year"] <= year or row in BASE_CHECKLISTS)),
                     key=lambda row: (row["year"], row["version"]))
        for service in services
    }


def admitted_count(data):
    return sum(record["stage"] >= 2 and not record.get("sample") for record in data["records"])


def admission_status(data):
    return {"capacity": data.get("admissionCapacity", 0), "admitted": admitted_count(data)}


def change_configuration(data, request):
    action = request.get("action")
    if action == "capacity":
        capacity = request.get("capacity")
        if type(capacity) is not int or not 0 <= capacity <= 99999:
            raise ValueError("Ingresa un tope entre 0 y 99999. El 0 indica sin tope.")
        data["admissionCapacity"] = capacity
        return None
    if action != "publish":
        raise ValueError("Operación de configuración inválida.")
    service, year, items = (request.get(key) for key in ("service", "year", "items"))
    if not isinstance(service, str) or service not in CHECKLIST_CATALOG or type(year) is not int or not 2026 <= year <= 2100:
        raise ValueError("Selecciona un servicio y un año entre 2026 y 2100.")
    if (not isinstance(items, list) or not 1 <= len(items) <= 50
            or not all(isinstance(item, str) and 0 < len(item.strip()) <= 200 for item in items)):
        raise ValueError("Ingresa de 1 a 50 ítems de hasta 200 caracteres.")
    items = [item.strip() for item in items]
    if len(set(items)) != len(items) or (service == "Formateo" and not FORMAT_REQUIREMENTS <= set(items)):
        raise ValueError("Evita ítems repetidos y conserva los requisitos de autorización y respaldo en Formateo.")
    version = max((row["version"] for row in checklist_versions(data)
                   if row["service"] == service and row["year"] == year), default=0) + 1
    groups = {"Pauta publicada": items}
    if service == "Formateo":
        groups = {"Autorización y respaldo": [item for item in items if item in FORMAT_REQUIREMENTS],
                  "Pauta publicada": [item for item in items if item not in FORMAT_REQUIREMENTS]}
    record = {"service": service, "year": year, "version": version, "groups": groups}
    data.setdefault("publishedChecklists", []).append(record)
    return record
FINAL_STATES = {"Operativo", "Operativo con observaciones", "Sin reparación", "Derivado"}


def has_text(value):
    return isinstance(value, str) and bool(value.strip())


def valid_rut(value):
    match = re.fullmatch(r"([1-9][0-9]{0,7})-([0-9K])", value.replace(".", ""))
    if not match:
        return False
    digits, check = match.groups()
    total = sum(int(digit) * (2 + index % 6) for index, digit in enumerate(reversed(digits)))
    return check == "0123456789K"[(11 - total % 11) % 11]


def stage_error(record, stage):
    if stage == 2 and not has_text(record.get("assignee")):
        return "Selecciona un técnico para confirmar la recepción."
    if stage == 3:
        initial = record.get("initial")
        services = record.get("services")
        if (not has_text(record.get("brand")) or not isinstance(services, list) or not services
                or not isinstance(initial, dict) or not has_text(initial.get("condition"))
                or not has_text(initial.get("detail"))):
            return "Completa la marca, los servicios y la verificación inicial."
    if stage == 4:
        results = record.get("results")
        if not isinstance(results, list) or not results or any(
                not isinstance(row, dict) or not has_text(row.get("item"))
                or not isinstance(row.get("state"), str) or row["state"] not in CHECKLIST_ANSWERS
                for row in results):
            return "Completa las respuestas del checklist antes de avanzar."
        if any(row["state"] == "No" for row in results):
            return "Resuelve los puntos marcados con No antes de avanzar."
        if "Formateo" in record.get("services", []):
            answered = {row["item"] for row in results if row.get("service") == "Formateo"}
            if not FORMAT_REQUIREMENTS.issubset(answered):
                return "Responde los puntos de autorización y respaldo del formateo."
    if stage in (5, 9) and any(
            not isinstance(item, dict) or (item.get("blocking") and not has_text(item.get("resolution")))
            for item in record["observations"]):
        return "Resuelve las observaciones bloqueantes antes de avanzar."
    if stage == 6:
        final = record.get("final")
        if not isinstance(final, dict) or not has_text(final.get("condition")) or not has_text(final.get("detail")):
            return "Registra la condición y el detalle de la verificación final."
    if stage == 7:
        contact = record.get("contact")
        if not isinstance(contact, dict):
            return "Registra el contacto antes de avanzar."
        channel_field = {"Teléfono": "phone", "Correo electrónico": "email"}
        channel = contact.get("channel")
        if (not isinstance(channel, str) or not has_text(record["owner"].get(channel_field.get(channel)))
                or contact.get("outcome") != "Avisado" or not has_text(contact.get("detail"))):
            return "Confirma el aviso por un canal autorizado antes de avanzar."
    if stage == 8:
        joint = record.get("joint")
        if (not isinstance(joint, dict) or joint.get("pickup") not in ("Propietario", "Tercero autorizado")
                or not has_text(joint.get("detail"))
                or (joint["pickup"] == "Tercero autorizado" and not has_text(joint.get("reference")))):
            return "Completa la prueba conjunta y, si corresponde, la autorización de retiro."
    if stage == 9:
        final_state = record.get("finalState")
        if not isinstance(final_state, str) or final_state not in FINAL_STATES or not has_text(record.get("closedAt")):
            return "Selecciona un estado final antes de cerrar la atención."
    return None


def transition_error(previous, current):
    old_records = {record["folio"]: record for record in previous["records"]} if previous else {}
    new_records = {record["folio"]: record for record in current["records"]}
    if previous:
        old_events = previous["events"]
        new_events = current["events"]
        if old_events and new_events[-len(old_events):] != old_events:
            return "La bitácora existente se conserva y solo admite nuevos eventos."
        if not old_records.keys() <= new_records.keys() or current["nextFolio"] < previous["nextFolio"]:
            return "Las fichas existentes y su numeración deben conservarse."
    for folio, record in new_records.items():
        stage = record["stage"]
        prior = old_records.get(folio)
        if prior is None:
            if not previous and record.get("sample") is True and folio.startswith("PC-D"):
                continue
            person = record["owner"]
            if (stage != 1 or folio.startswith("PC-D") or not valid_rut(person["rut"]) or
                    not has_text(person["name"]) or not EMAIL.fullmatch(person["email"])):
                return "Una inscripción nueva requiere un RUT válido, propietario y correo electrónico."
            continue
        if prior.get("survey") is not None and prior["survey"] != record.get("survey"):
            return "Esta encuesta ya fue respondida."
        old_stage = prior["stage"]
        if stage not in (old_stage, old_stage + 1):
            return "La ficha debe avanzar una etapa a la vez."
        if old_stage >= 4 and prior.get("results") != record.get("results"):
            return "Las respuestas de una pauta completada deben conservarse."
        if old_stage == 9 and any(prior.get(key) != record.get(key) for key in ("finalState", "closedAt")):
            return "El resultado de una atención cerrada debe conservarse."
        if stage != old_stage:
            error = stage_error(record, stage)
            if error:
                return error
    return None


WORK_FIELDS = {
    2: {"brand", "model", "serial", "accessories", "services", "initial"},
    3: {"results"},
    4: {"observations"},
    5: {"final"},
    6: {"contact"},
    7: {"joint"},
    8: {"finalState", "closedAt"},
}


def text_fields(value, fields):
    return isinstance(value, dict) and set(value) <= fields and all(
        isinstance(item, str) and len(item) <= 1000 for item in value.values()
    )


def valid_work_change(stage, changes):
    fields = set(changes)
    if fields - WORK_FIELDS[stage] - {"stage"}:
        return False
    if "stage" in changes:
        if type(changes["stage"]) is not int or changes["stage"] != stage + 1:
            return False
    elif stage not in (4, 6):
        return False
    for key, value in changes.items():
        if key == "stage":
            continue
        if key in {"initial", "final", "contact", "joint"}:
            names = {"initial": {"condition", "detail"}, "final": {"condition", "detail"},
                     "contact": {"channel", "outcome", "detail"}, "joint": {"pickup", "reference", "detail"}}[key]
            if key == "initial" and isinstance(value, dict):
                if type(value.get("together")) is not bool:
                    return False
                value = {name: item for name, item in value.items() if name != "together"}
            if not text_fields(value, names):
                return False
        elif key in {"results", "observations"}:
            if not isinstance(value, list) or len(value) > 200:
                return False
            for row in value:
                if key == "results":
                    if not text_fields(row, {"service", "item", "key", "state", "comment"}):
                        return False
                else:
                    if (not isinstance(row, dict) or type(row.get("blocking")) is not bool
                            or not text_fields({k: v for k, v in row.items() if k != "blocking"}, {"note", "resolution"})):
                        return False
        elif key == "services":
            if not isinstance(value, list) or not value or len(value) > 10 or not all(
                    isinstance(service, str) and 0 < len(service) <= 100 for service in value):
                return False
        elif not isinstance(value, str) or len(value) > 1000:
            return False
    return True


class DemoServer(ThreadingHTTPServer):
    request_queue_size = 128

    def __init__(self, address, database, lan_host=None, accounts=ROOT / "instance" / "clinica.sqlite3",
                 registration_origin=None, private_origin=None, shared_demo=False):
        self.access = Access(accounts, SHARED_DEMO_ACCOUNTS) if shared_demo else Access(accounts)
        self.cookie_name = "__Host-ev4_practica" if shared_demo else "ev4_session"
        self.lan_host = lan_host
        self.registration_origin = registration_origin
        self.registration_host = urlsplit(registration_origin).netloc if registration_origin else None
        self.private_origin = private_origin
        self.private_host = urlsplit(private_origin).netloc if private_origin else None
        self.workers = BoundedSemaphore(48)
        self.login_workers = BoundedSemaphore(4)
        self.html = DEMO_HTML.read_bytes()
        self.training_html = None
        if registration_origin:
            self.training_html = self.html.replace(
                b"const offlineDemo = location.protocol === 'file:';", b"const offlineDemo = true;", 1
            ).replace(b"clinica-pc-ev4-autonoma-v1", b"clinica-pc-ev4-practica-web-v1"
            ).replace(b"EV4-Ficticia-", b"EV4-Practica-Aislada-")
        if registration_origin or private_origin:
            start = self.html.index(b"function createOfflineDemo()")
            end = self.html.index(b"const offlineRequest =", start)
            self.html = self.html[:start] + b"function createOfflineDemo() { return null; }\n" + self.html[end:]
        if registration_origin:
            self.html = self.html.replace(b"const registrationOnly = false;", b"const registrationOnly = true;", 1)
        if shared_demo:
            self.html = self.html.replace(b"const publicSharedDemo = false;", b"const publicSharedDemo = true;", 1)
        database.parent.mkdir(parents=True, exist_ok=True)
        self.database = database
        self.mail_stop = Event()
        self.mail_host = os.getenv("EV4_SMTP_HOST")
        self.mail_from = os.getenv("EV4_SMTP_FROM")
        with closing(sqlite3.connect(database)) as db, db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("""CREATE TABLE IF NOT EXISTS snapshot(
                id INTEGER PRIMARY KEY CHECK(id = 1), revision INTEGER NOT NULL, data TEXT
            )""")
            db.execute("INSERT OR IGNORE INTO snapshot VALUES (1, 0, NULL)")
            db.execute("""CREATE TABLE IF NOT EXISTS lookup_codes(
                folio TEXT PRIMARY KEY, code_hash TEXT UNIQUE NOT NULL
            )""")
            db.execute("""CREATE TABLE IF NOT EXISTS survey_mail(
                folio TEXT NOT NULL, closed_at TEXT NOT NULL, recipient TEXT NOT NULL,
                sent INTEGER NOT NULL DEFAULT 0, retry_after INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (folio, closed_at)
            )""")
        super().__init__(address, Handler)

    def get_request(self):
        connection, address = super().get_request()
        connection.settimeout(12)
        return connection, address

    def process_request(self, request, address):
        if not self.workers.acquire(blocking=False):
            try:
                request.sendall(b"HTTP/1.1 503 Service Unavailable\r\n"
                                b"Retry-After: 1\r\nConnection: close\r\nContent-Length: 0\r\n\r\n")
            except OSError:
                pass
            finally:
                self.shutdown_request(request)
            return
        try:
            super().process_request(request, address)
        except BaseException:
            self.workers.release()
            raise

    def process_request_thread(self, request, address):
        try:
            super().process_request_thread(request, address)
        finally:
            self.workers.release()

    def start_mail(self):
        if self.mail_host and self.mail_from:
            port = int(os.getenv("EV4_SMTP_PORT", "587"))
            Thread(target=self.deliver_surveys, args=(port,), daemon=True).start()

    def server_close(self):
        self.mail_stop.set()
        super().server_close()

    def deliver_surveys(self, port):
        while not self.mail_stop.is_set():
            with closing(sqlite3.connect(self.database)) as db, db:
                item = db.execute("""SELECT folio, closed_at, recipient FROM survey_mail
                    WHERE sent = 0 AND retry_after <= unixepoch() ORDER BY rowid LIMIT 1""").fetchone()
            if not item:
                self.mail_stop.wait(5)
                continue
            folio, closed_at, recipient = item
            host, web_port = self.server_address
            origin = os.getenv("EV4_PUBLIC_URL", f"http://{'127.0.0.1' if self.lan_host else host}:{web_port}").rstrip("/")
            try:
                message = EmailMessage()
                message["From"] = self.mail_from
                message["To"] = recipient
                message["Subject"] = f"Clínica del PC · Encuesta de atención {folio}"
                message.set_content(
                    f"Tu atención {folio} está cerrada. Puedes responder la encuesta de satisfacción en:\n"
                    f"{origin}/#consulta\n\nIngresa el RUT y el código de consulta entregado en la inscripción."
                )
                with smtplib.SMTP(self.mail_host, port, timeout=10) as smtp:
                    smtp.starttls(context=ssl.create_default_context())
                    user = os.getenv("EV4_SMTP_USER")
                    if user:
                        smtp.login(user, os.environ["EV4_SMTP_PASSWORD"])
                    smtp.send_message(message)
            except (OSError, ValueError, KeyError, smtplib.SMTPException) as error:
                print(f"Encuesta {folio}: el envío se reintentará ({type(error).__name__}).", flush=True)
                with closing(sqlite3.connect(self.database)) as db, db:
                    db.execute("UPDATE survey_mail SET retry_after = unixepoch() + 300 WHERE folio = ? AND closed_at = ?",
                               (folio, closed_at))
            else:
                with closing(sqlite3.connect(self.database)) as db, db:
                    db.execute("UPDATE survey_mail SET sent = 1 WHERE folio = ? AND closed_at = ?", (folio, closed_at))

    def register(self, registration):
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            revision, raw = db.execute("SELECT revision, data FROM snapshot WHERE id = 1").fetchone()
            data = json.loads(raw) if raw else {"records": [], "events": [], "nextFolio": 1}
            folio = f"PC-{data['nextFolio']:04d}"
            data["nextFolio"] += 1
            data["records"].append({**registration, "folio": folio, "stage": 1, "observations": []})
            self.add_event(data, {"folio": folio}, "Propietario", "Inscripción confirmada", kind="registration")
            db.execute("UPDATE snapshot SET revision = ?, data = ? WHERE id = 1",
                       (revision + 1, json.dumps(data, ensure_ascii=False)))
            code = self.issue_code(db, folio)
        return {"folio": folio, "code": code}

    @staticmethod
    def issue_code(db, folio):
        while True:
            text = "".join(secrets.choice(LOOKUP_ALPHABET) for _ in range(8))
            code = text[:4] + "-" + text[4:]
            code_hash = digest(code)
            if not db.execute("SELECT 1 FROM lookup_codes WHERE code_hash=?", (code_hash,)).fetchone():
                break
        db.execute("""INSERT INTO lookup_codes VALUES (?,?) ON CONFLICT(folio)
                      DO UPDATE SET code_hash=excluded.code_hash""", (folio, code_hash))
        return code

    def manage_access(self, account, request):
        with closing(sqlite3.connect(self.database)) as db, db:
            # Take the same lock as a case update before changing who may work on it.
            db.execute("BEGIN IMMEDIATE")
            _, data = self.read_state(db)
            open_cases = [record for record in data["records"] if 2 <= record["stage"] < 9]
            self.access.manage(account, request, open_cases)

    def configuration(self, token, request=None):
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute("BEGIN IMMEDIATE" if request is not None else "BEGIN")
            current = self.access.current(token)
            if not current:
                return {"message": "Inicia sesión."}, 401
            if "configure" not in current["grants"]:
                return {"message": "Configuración no autorizada."}, 403
            revision, data = self.read_state(db)
            if request is not None:
                try:
                    change_configuration(data, request)
                except ValueError as error:
                    return {"message": str(error)}, 422
                self.write_state(db, revision, data)
            return {**admission_status(data), "checklists": checklist_versions(data)}, 200

    def reissue_code(self, folio, rut, actor):
        if not isinstance(rut, str) or len(rut) > 12 or not valid_rut(rut):
            return None
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            revision, data = self.read_state(db)
            record = next((row for row in data["records"] if row["folio"] == folio and not row.get("sample")
                           and row["owner"]["rut"].replace(".", "") == rut.replace(".", "")), None)
            if record is None:
                return None
            code = self.issue_code(db, folio)
            self.add_event(data, record, actor, "Código de consulta renovado")
            self.write_state(db, revision, data)
            email = record["owner"].get("email", "")
            name, _, domain = email.partition("@")
            masked_email = f"{name[:1]}•••@{domain}" if name and domain else ""
            return {"folio": folio, "code": code, "email": masked_email}

    @staticmethod
    def read_state(db):
        revision, raw = db.execute("SELECT revision, data FROM snapshot WHERE id = 1").fetchone()
        return revision, json.loads(raw) if raw else {"records": [], "events": [], "nextFolio": 1}

    @staticmethod
    def write_state(db, revision, data):
        db.execute("UPDATE snapshot SET revision=?, data=? WHERE id=1",
                   (revision + 1, json.dumps(data, ensure_ascii=False)))

    def panel(self, view, account):
        with closing(sqlite3.connect(self.database)) as db, db:
            revision, data = self.read_state(db)
        records = data["records"]
        if view == "recepcion":
            records = [{**{key: record[key] for key in ("folio", "stage", "owner", "kind")},
                        "caseRevision": record.get("caseRevision", 0)}
                       for record in records if record["stage"] == 1]
        elif view == "inscripciones":
            records = [{"folio": row["folio"], "stage": row["stage"], "kind": row["kind"],
                        "owner": self.project_owner(row["owner"], account["grants"], False)}
                       for row in records if row["stage"] == 1]
        elif view in {"fichas", "tecnico"}:
            records = self.panel_cases(records, account)
        elif view == "supervisor":
            records = [{**{key: record[key] for key in ("folio", "stage", "kind", "assignee", "finalState")
                           if key in record},
                        "caseRevision": record.get("caseRevision", 0)}
                       for record in records if record["stage"] >= 2 and has_text(record.get("assignee"))]
        else:
            records = [{"folio": record["folio"], "assignee": record.get("assignee"), "stage": record["stage"],
                        **{key: record[key] for key in ("closedAt", "finalState") if key in record}}
                       for record in records]
        payload = {"revision": revision, "data": {"records": records,
                   "events": data["events"] if view == "auditoria" else [], "nextFolio": 1},
                   "technicians": self.access.technicians() if view in {"recepcion", "supervisor", "auditoria"} else []}
        if view == "recepcion":
            payload["admissions"] = admission_status(data)
        return payload

    @staticmethod
    def project_owner(owner, grants, own_work):
        return {
            "name": owner["name"] if own_work or "owner_data" in grants else "",
            "rut": "•••••" + owner["rut"][-3:] if "owner_data" in grants else "",
            "phone": owner["phone"] if own_work else "",
            "email": owner["email"] if own_work else "",
        }

    def panel_cases(self, records, account):
        grants = account["grants"]
        all_cases = can_read_all_cases(account)
        supervision = SUPERVISION_VIEW <= grants
        fields = {"folio", "stage", "kind", "assignee", "observations", "brand",
                  "model", "serial", "accessories", "services", "initial", "results", "final", "checklistVersions",
                  "contact", "joint", "finalState", "closedAt"}
        if supervision:
            fields.add("survey")
        result = []
        for record in records:
            if record["stage"] < 2 or not has_text(record.get("assignee")):
                continue
            own_case = "view_assigned" in grants and assigned_to(record, account["username"])
            if not (all_cases or own_case):
                continue
            own_work = own_case and "work" in grants
            result.append({
                **{key: value for key, value in record.items() if key in fields},
                "caseRevision": record.get("caseRevision", 0),
                "owner": (
                    {key: record["owner"].get(key, "") for key in ("name", "rut", "phone", "email")}
                    if supervision and "owner_data" in grants
                    else self.project_owner(record["owner"], grants, own_work)
                ),
                "editable": own_work and 2 <= record["stage"] < 9,
            })
        return result

    def owner_action(self, request, save_survey=False):
        rut, code = request.get("rut"), lookup_code(request.get("code"))
        if not isinstance(rut, str) or len(rut) > 12 or not valid_rut(rut) or code is None:
            return {"message": "Revisa el RUT y el código de consulta."}, 404
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute("BEGIN IMMEDIATE" if save_survey else "BEGIN")
            match = db.execute("SELECT folio FROM lookup_codes WHERE code_hash=?", (digest(code),)).fetchone()
            revision, data = self.read_state(db)
            record = next((row for row in data["records"] if match and row["folio"] == match[0]
                           and hmac.compare_digest(row["owner"]["rut"].replace(".", "").encode(), rut.replace(".", "").encode())), None)
            if record is None:
                return {"message": "Revisa el RUT y el código de consulta."}, 404
            if save_survey:
                rating, comment = request.get("rating"), request.get("comment")
                if (record["stage"] != 9 or record.get("survey") is not None
                        or type(rating) is not int or not 1 <= rating <= 5
                        or not isinstance(comment, str) or len(comment) > 1000):
                    return {"message": "La encuesta no se puede guardar."}, 422
                record["survey"] = {"rating": rating, "comment": comment}
                self.add_event(data, record, "Propietario", "Encuesta de satisfacción respondida")
                self.write_state(db, revision, data)
            fields = {"folio", "stage", "kind"}
            if record["stage"] == 9:
                fields.update({"finalState", "closedAt", "brand", "model", "serial", "accessories",
                               "services", "assignee", "initial", "final", "survey"})
            result = {key: value for key, value in record.items() if key in fields}
            for key in ("initial", "final"):
                if key in result:
                    result[key] = {"condition": result[key].get("condition")}
            return result, 200

    @staticmethod
    def add_event(data, record, actor, action, **details):
        event = {"folio": record["folio"], "actor": actor, "action": action,
                 "time": datetime.now(timezone.utc).isoformat(), **details}
        if record.get("assignee"):
            event["assignee"] = record["assignee"]
        data["events"].insert(0, event)

    def update_case(self, folio, account, request):
        revision, changes = request.get("revision"), request.get("changes")
        case_revision = request.get("caseRevision")
        uses_case_revision = "caseRevision" in request
        supplied_revision = case_revision if uses_case_revision else revision
        if type(supplied_revision) is not int or not isinstance(changes, dict) or not changes:
            return {"message": "Cambios inválidos."}, 400
        username = account["username"]
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            current_account = self.access.account(username)
            if not current_account or self.access.credential(current_account) != self.access.credential(account):
                return {"message": "Inicia sesión nuevamente."}, 401
            grants = current_account["grants"]
            current_revision, data = self.read_state(db)
            record = next((row for row in data["records"] if row["folio"] == folio), None)
            if record is None:
                return {"message": "Ficha no disponible."}, 404
            stage = record["stage"]
            keys = set(changes)
            if stage == 1 and keys == {"assignee", "stage"} and type(changes["stage"]) is int and changes["stage"] == 2 and "receive" in grants:
                action = "Recepción confirmada"
            elif 2 <= stage < 9 and keys == {"assignee"} and "supervise" in grants:
                action = "Ficha reasignada"
            elif (2 <= stage < 9 and {"work", "view_assigned"} <= grants and assigned_to(record, username)
                  and valid_work_change(stage, changes)):
                action = "Etapa técnica registrada" if "stage" in changes else "Actualización técnica"
            else:
                return {"message": "Operación no autorizada para esta ficha."}, 403
            current_case_revision = record.get("caseRevision", 0)
            expected_revision = current_case_revision if uses_case_revision else current_revision
            if supplied_revision != expected_revision:
                return {"message": "Otra sesión modificó esta ficha. Revisa los datos actualizados antes de volver a guardar."}, 409
            if "assignee" in changes and changes["assignee"] not in self.access.technicians():
                return {"message": "Selecciona un técnico activo."}, 422
            if stage == 1 and not record.get("sample"):
                capacity = data.get("admissionCapacity", 0)
                if capacity and admitted_count(data) >= capacity:
                    return {"message": "Se alcanzó el tope de admisiones. La inscripción sigue pendiente."}, 422
            updated = {**record, **changes}
            if stage == 2 and updated["stage"] == 3:
                services = updated.get("services", [])
                if not services or any(service not in CHECKLIST_CATALOG for service in services):
                    return {"message": "Selecciona servicios vigentes."}, 422
                updated["checklistVersions"] = select_checklists(data, services)
            if stage == 3 and updated["stage"] == 4 and record.get("checklistVersions"):
                versions = record["checklistVersions"]
                expected = [(service, item) for service in record["services"]
                            for items in versions[service]["groups"].values() for item in items]
                observed = [(row.get("service"), row.get("item")) for row in updated.get("results", [])]
                if observed != expected:
                    return {"message": "Completa la pauta aplicada a esta ficha."}, 422
            if "closedAt" in changes:
                updated["closedAt"] = datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
            error = stage_error(updated, updated["stage"]) if updated["stage"] != stage else None
            if error:
                return {"message": error}, 422
            if stage == 8 and updated["stage"] == 9:
                email = record["owner"]["email"]
                if not record.get("sample") and EMAIL.fullmatch(email) and email.rsplit("@", 1)[1].lower() != "example.com":
                    db.execute("INSERT OR IGNORE INTO survey_mail(folio, closed_at, recipient) VALUES (?, ?, ?)",
                               (folio, updated["closedAt"], email))
            details = {}
            if action == "Ficha reasignada":
                action = f"Reasignación de {record['assignee']} a {updated['assignee']}"
                details = {"kind": "reassignment", "previousAssignee": record["assignee"]}
            elif action == "Recepción confirmada":
                action = f"Equipo recibido y derivado a {updated['assignee']}"
                details = {"kind": "opened"}
            elif updated["stage"] == 9:
                action = "Ficha cerrada"
                details = {"kind": "closed", "result": updated["finalState"]}
            elif updated["stage"] != stage:
                details = {"kind": "stage", "fromStage": stage, "toStage": updated["stage"]}
            elif "contact" in changes:
                action = "Intento de contacto registrado"
            elif "observations" in changes:
                action = "Observaciones actualizadas"
            updated["caseRevision"] = current_case_revision + 1
            record.update(updated)
            self.add_event(data, record, username, action, **details)
            self.write_state(db, current_revision, data)
        result = {"revision": current_revision + 1, "caseRevision": updated["caseRevision"]}
        if stage == 1 and updated["stage"] == 2:
            result["admissions"] = admission_status(data)
        if stage == 2 and updated["stage"] == 3:
            result["checklistVersions"] = updated["checklistVersions"]
        return result, 200



class Handler(BaseHTTPRequestHandler):
    def local_operator(self):
        if self.server.private_origin:
            return self.client_address[0] == "127.0.0.1" and self.headers.get("Host") == self.server.private_host
        return not self.server.registration_origin and self.client_address[0] == "127.0.0.1" and self.headers.get("Host") in {
            f"localhost:{self.server.server_port}", f"127.0.0.1:{self.server.server_port}"
        }

    def public_host(self):
        if self.server.registration_origin:
            return self.headers.get("Host") == self.server.registration_host
        return self.server.lan_host and self.headers.get("Host") == f"{self.server.lan_host}:{self.server.server_port}"

    def response(self, status, payload, content_type, include_body=True, cookie=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        if cookie is not None:
            self.send_header("Set-Cookie", cookie)
        self.end_headers()
        if include_body:
            self.wfile.write(payload)

    def json_response(self, status, data, include_body=True, cookie=None):
        self.response(status, json.dumps(data).encode(), "application/json", include_body, cookie)

    def token(self):
        return self.server.access.token(self.headers.get("Cookie"), self.server.cookie_name)

    def account(self):
        return self.server.access.current(self.token())

    def get(self, include_body):
        if not (self.local_operator() or self.public_host()):
            self.send_error(HTTPStatus.FORBIDDEN)
            return
        request = urlsplit(self.path)
        if request.path == "/practica" and self.server.training_html is not None:
            self.response(200, self.server.training_html, "text/html; charset=utf-8", include_body)
        elif request.path in ("/", "/Clinica-PC-EV4.html"):
            payload = self.server.html
            if self.public_host():
                payload = payload.replace(b"const publicRegistration = false;", b"const publicRegistration = true;", 1)
            elif self.server.lan_host:
                registration_url = f"http://{self.server.lan_host}:{self.server.server_port}/#inscripcion"
                declaration = f"const lanRegistrationUrl = {json.dumps(registration_url)};".encode()
                payload = payload.replace(b"const lanRegistrationUrl = '';", declaration, 1)
            self.response(200, payload, "text/html; charset=utf-8", include_body)
        elif request.path == "/qr-inscripcion.svg" and self.local_operator() and self.server.lan_host:
            registration_url = f"http://{self.server.lan_host}:{self.server.server_port}/#inscripcion"
            self.response(200, registration_qr(registration_url), "image/svg+xml; charset=utf-8", include_body)
        elif request.path == "/api/configuracion" and self.local_operator():
            result, status = self.server.configuration(self.token())
            self.json_response(status, result, include_body)
        elif request.path == "/api/access" and self.local_operator():
            account = self.account()
            if not account:
                self.json_response(401, {"message": "Inicia sesión."}, include_body)
            else:
                try:
                    self.json_response(200, self.server.access.directory(account), include_body)
                except PermissionError as error:
                    self.json_response(403, {"message": str(error)}, include_body)
        elif request.path == "/api/demo-accounts/revision" and self.local_operator():
            self.json_response(200, {"revision": self.server.access.demo_revision()}, include_body)
        elif request.path == "/api/demo-accounts" and self.local_operator():
            if not include_body:
                self.json_response(200, [], False)
            elif self.server.access.limited(("demo-accounts", self.client_address[0]), 60):
                self.json_response(429, {"message": "Espera un minuto para volver a consultar las cuentas."})
            else:
                self.json_response(200, self.server.access.demo_accounts())
        elif request.path == "/api/session" and self.local_operator():
            account = self.account()
            session = {"username": account["username"], "role": account["role"],
                       "grants": sorted(account["grants"])} if account else None
            self.json_response(200, session, include_body)
        elif request.path == "/api/panel" and self.local_operator():
            account = self.account()
            view = parse_qs(request.query).get("view", [""])[0]
            if not account:
                self.json_response(401, {"message": "Inicia sesión."}, include_body)
            elif not can_view(view, account):
                self.json_response(403, {"message": "Vista no autorizada."}, include_body)
            else:
                self.json_response(200, self.server.panel(view, account), include_body)
        else:
            self.send_error(HTTPStatus.NOT_FOUND)

    def do_GET(self):
        self.get(True)

    def do_HEAD(self):
        self.get(False)

    def body(self, limit):
        expected_origin = (self.server.registration_origin or self.server.private_origin
                           or f"http://{self.headers.get('Host')}")
        if self.headers.get("Origin") != expected_origin:
            self.json_response(403, {"message": "Origen no autorizado."})
            return None
        if self.headers.get_content_type() != "application/json":
            self.send_error(HTTPStatus.UNSUPPORTED_MEDIA_TYPE)
            return None
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= limit:
                self.send_error(HTTPStatus.REQUEST_ENTITY_TOO_LARGE)
                return None
            value = json.loads(self.rfile.read(length))
            if isinstance(value, dict):
                return value
        except (ValueError, UnicodeError, RecursionError):
            pass
        self.json_response(400, {"message": "Solicitud inválida."})
        return None

    def do_POST(self):
        path = urlsplit(self.path).path
        public_actions = {"/api/registration", "/api/owner/lookup", "/api/owner/survey"}
        if self.server.registration_origin:
            public_actions = {"/api/registration"}
        staff_actions = {"/api/login", "/api/logout", "/api/reissue-code", "/api/access", "/api/configuracion"}
        if not ((path in public_actions and (self.local_operator() or self.public_host()))
                or (path in staff_actions and self.local_operator())):
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        if path in public_actions and self.local_operator() and self.account():
            self.json_response(403, {"message": "Cierra la sesión del equipo para usar el acceso público."})
            return
        request = self.body(65536 if path == "/api/configuracion" else 4096)
        if request is None:
            return
        address = self.client_address[0]
        if path == "/api/configuracion":
            result, status = self.server.configuration(self.token(), request)
            self.json_response(status, result)
        elif path == "/api/login":
            name, password = request.get("username"), request.get("password")
            if (not isinstance(name, str) or not isinstance(password, str)
                    or not 1 <= len(name) <= 80 or not 1 <= len(password) <= 128):
                self.json_response(400, {"message": "Ingresa usuario y contraseña."})
                return
            name = name.strip().lower()
            if (self.server.access.limited(("login", address), 80)
                    or self.server.access.limited(("login-account", name), 16)):
                self.json_response(429, {"message": "Demasiados intentos. Espera un minuto."})
                return
            with self.server.login_workers:
                token = self.server.access.login(name, password, self.token())
            if not token:
                self.json_response(401, {"message": "Credenciales inválidas."})
                return
            cookie = f"{self.server.cookie_name}={token}; Path=/; HttpOnly; SameSite=Strict; Max-Age={SESSION_SECONDS}"
            if self.server.private_origin:
                cookie += "; Secure"
            self.json_response(200, {"message": "Sesión iniciada."}, cookie=cookie)
        elif path == "/api/logout":
            self.server.access.logout(self.token())
            cookie = f"{self.server.cookie_name}=; Path=/; HttpOnly; SameSite=Strict; Max-Age=0"
            if self.server.private_origin:
                cookie += "; Secure"
            self.json_response(200, {}, cookie=cookie)
        elif path == "/api/access":
            account = self.account()
            if not account:
                self.json_response(401, {"message": "Inicia sesión."})
            elif "manage_access" not in account["grants"]:
                self.json_response(403, {"message": "No tienes permiso para administrar accesos."})
            else:
                try:
                    self.server.manage_access(account, request)
                    self.json_response(200, {"message": "Acceso actualizado."})
                except PermissionError as error:
                    self.json_response(403, {"message": str(error)})
                except AccessFieldError as error:
                    self.json_response(422, {"message": str(error), "field": error.field})
                except (ValueError, sqlite3.IntegrityError) as error:
                    message = str(error) if isinstance(error, ValueError) else "El usuario o código de rol ya existe."
                    self.json_response(422, {"message": message})
        elif path == "/api/reissue-code":
            account = self.account()
            if not account or "receive" not in account["grants"]:
                self.json_response(403 if account else 401, {"message": "Operación no autorizada."})
                return
            result = self.server.reissue_code(request.get("folio"), request.get("rut"), account["username"])
            if result:
                self.json_response(200, result)
            else:
                self.json_response(404, {"message": "No se encontró una ficha para ese folio y RUT."})
        elif self.server.access.limited(("inscripcion" if path == "/api/registration" else "consulta", address),
                                        180 if self.server.registration_origin else 30):
            self.json_response(429, {"message": "Demasiadas solicitudes. Espera un minuto."})
        elif path == "/api/registration":
            data = registration_data(request)
            if data is None:
                self.json_response(422, {"message": "Revisa los datos y autorizaciones de inscripción."})
            else:
                self.json_response(201, self.server.register(data))
        else:
            result, status = self.server.owner_action(request, save_survey=path == "/api/owner/survey")
            self.json_response(status, result)

    def do_PUT(self):
        match = re.fullmatch(r"/api/cases/(PC-(?:D[0-9]{3}|[0-9]{4,}))", urlsplit(self.path).path)
        if not match or not self.local_operator():
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        account = self.account()
        if not account:
            self.json_response(401, {"message": "Inicia sesión."})
            return
        request = self.body(256 * 1024)
        if request is not None:
            result, status = self.server.update_case(match[1], account, request)
            self.json_response(status, result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=34399)
    parser.add_argument("--database", type=Path, default=ROOT / "instance" / "ev4-demo.sqlite3")
    parser.add_argument("--accounts", type=Path, default=ROOT / "instance" / "clinica.sqlite3")
    parser.add_argument("--lan-host", type=IPv4Address, help="IP local que publica solo el formulario de inscripción")
    origins = parser.add_mutually_exclusive_group()
    origins.add_argument("--registration-origin", help="Origen HTTPS del túnel de inscripción y práctica aislada")
    origins.add_argument("--private-origin", help="Origen HTTPS privado de Tailscale Serve para el flujo compartido")
    parser.add_argument("--shared-demo", type=Path, help="Carpeta aislada para la práctica pública compartida")
    parser.add_argument("--demo-local", type=Path, help="Carpeta para una base ficticia propia de EV4")
    options = parser.parse_args()
    if options.demo_local:
        if options.shared_demo or options.registration_origin or options.private_origin or options.host != "127.0.0.1":
            parser.error("--demo-local requiere acceso local o LAN y una base de demostración separada")
        local_accounts = tuple(account for account in DEMO_ACCOUNTS
                               if account[0] not in {"tecnico4.demo", "tecnico5.demo"})
        options.database, options.accounts = prepare_shared_demo(options.demo_local, local_accounts)
    if options.registration_origin or options.private_origin:
        origin = urlsplit(options.registration_origin or options.private_origin)
        if (origin.scheme != "https" or not re.fullmatch(r"[a-zA-Z0-9.-]+(?::[0-9]{1,5})?", origin.netloc)
                or origin.path or origin.query or origin.fragment
                or options.host != "127.0.0.1" or options.lan_host):
            parser.error("El origen HTTPS requiere un dominio sin ruta y un listener de loopback")
    if options.shared_demo:
        if not options.private_origin:
            parser.error("--shared-demo requiere un origen HTTPS configurado con --private-origin")
        options.database, options.accounts = prepare_shared_demo(options.shared_demo)
    # LAN mode listens on the local network while reserving the full demo for loopback.
    listen = "0.0.0.0" if options.lan_host else options.host
    with DemoServer((listen, options.port), options.database, options.lan_host, options.accounts,
                    options.registration_origin, options.private_origin, bool(options.shared_demo)) as server:
        host, port = server.server_address
        print(f"Inscripción: http://{options.lan_host or host}:{port}/#inscripcion", flush=True)
        if not (options.registration_origin or options.private_origin):
            server.start_mail()
        server.serve_forever()
