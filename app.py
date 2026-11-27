"""Aplicación web para la jornada académica Clínica del PC."""

import csv
import hmac
import io
import json
import os
import re
import secrets
import sqlite3
import tempfile
import time
from contextlib import closing, contextmanager
from datetime import datetime
from functools import wraps
from pathlib import Path
from threading import BoundedSemaphore, Lock
from zoneinfo import ZoneInfo

import click
from flask import Flask, abort, flash, g, redirect, render_template, request, send_file, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from checklist_files import MAX_CHECKLIST_FILE, checklist_pdf, import_items
from rbac import PERMISSIONS, USER_PERMISSIONS, initialize_roles, migrate_users, permissions, roles

ACTIVITIES = ("Mantención física", "Mantención lógica", "Formateo")
UNKNOWN_TYPE = "Por identificar"
DEVICE_TYPES = ("Notebook", "Computador de escritorio", "Otro", UNKNOWN_TYPE)
POWER_STATES = ("Enciende", "No enciende", "No se ha comprobado")
INTERNAL_SERIAL_PREFIX = "provisional:"
CONDITIONS = ("Funciona", "Funciona parcialmente", "No funciona")
FINAL_STATES = ("Operativo", "Operativo con observaciones", "Sin reparación", "Derivado")
NOTICE_VERSION = "piloto-1"
NOTICE = ("Use datos ficticios. En esta demostración se registran los datos para gestionar "
          "la recepción, el diagnóstico y la entrega. Usted puede elegir el canal de aviso. "
          "La encuesta es opcional y conserva únicamente resultados agregados.")
ZONE = ZoneInfo("America/Santiago")
ROLE_CODE = re.compile(r"[a-z][a-z0-9_-]{2,31}", re.ASCII)
USERNAME = re.compile(r"[a-z0-9_.-]{3,32}", re.ASCII)
RUT = re.compile(r"([0-9]{1,8}|[0-9]{1,2}(?:\.[0-9]{3}){1,2})-?([0-9Kk])", re.ASCII)
DUMMY_PASSWORD = generate_password_hash(secrets.token_urlsafe(32))
LOGIN_CHECKS = BoundedSemaphore(8)
LOGIN_ACCOUNT_LOCKS = tuple(Lock() for _ in range(64))
LOGIN_WINDOW_SECONDS = 600
LOGIN_FAILURE_LIMIT = 10


class InputError(ValueError):
    pass


def normal_rut(value):
    match = RUT.fullmatch(value.strip())
    if not match:
        raise InputError("Ingrese el RUT en un formato válido, por ejemplo 12.345.678-5 o 12345678-5.")
    body, digit = match.groups()
    body = str(int(body.replace(".", "")))
    checksum = 11 - sum(int(n) * (2 + i % 6) for i, n in enumerate(reversed(body))) % 11
    expected = "0" if checksum == 11 else "K" if checksum == 10 else str(checksum)
    if body == "0" or expected != digit.upper():
        raise InputError("Revise el dígito verificador del RUT.")
    return f"{body}-{expected}"


def field(name, label, maximum=200, optional=False):
    value = request.form.get(name, "").strip()
    if (not optional and not value) or len(value) > maximum or "\0" in value:
        raise InputError(f"Revise el campo «{label}» (máximo {maximum} caracteres).")
    return value


def choice(name, label, choices):
    value = field(name, label)
    if value not in choices:
        raise InputError(f"Seleccione una opción válida para «{label}».")
    return value


def identifier(name):
    value = field(name, name, 16)
    if not value.isascii() or not value.isdecimal() or int(value) < 1:
        raise InputError("Seleccione un registro válido.")
    return int(value)


def equipment_fields():
    kind = choice("kind", "Tipo", DEVICE_TYPES) if request.form.get("kind", "").strip() else UNKNOWN_TYPE
    brand = field("brand", "Marca", 80, optional=True)
    model = field("model", "Modelo", 80, optional=True)
    return kind, brand, model, equipment_serial()


def equipment_serial():
    serial = field("serial", "Serie", 80, optional=True)
    if serial.casefold() in {"no sé", "no se", "sin serie", "desconocido", "no disponible", "por identificar"}:
        return ""
    if serial.casefold().startswith(INTERNAL_SERIAL_PREFIX):
        raise InputError("Ingrese la serie del fabricante o deje el campo en blanco.")
    return serial


def create_app(config=None):
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_mapping(
        DATABASE=str(Path(app.instance_path) / "clinica.sqlite3"),
        SECRET_KEY=os.environ.get("CLINICA_SECRET_KEY"),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("CLINICA_HTTPS") == "1",
        PERMANENT_SESSION_LIFETIME=1800,
        MAX_CONTENT_LENGTH=96 * 1024,
        MAX_FORM_MEMORY_SIZE=96 * 1024,
        MAX_FORM_PARTS=100,
        TRUSTED_HOSTS=["127.0.0.1", "localhost"],
    )
    if config:
        app.config.update(config)
    Path(app.instance_path).mkdir(mode=0o700, parents=True, exist_ok=True)
    if not app.config["SECRET_KEY"]:
        # Explicit environment key takes precedence. The local file is ignored by Git.
        key_path = Path(app.instance_path) / "session.key"
        if not key_path.exists():
            descriptor, temp = tempfile.mkstemp(prefix=".session-", dir=key_path.parent)
            try:
                with os.fdopen(descriptor, "w") as key_file:
                    key_file.write(secrets.token_hex(32))
                try:
                    os.link(temp, key_path)
                except FileExistsError:
                    pass
            finally:
                os.unlink(temp)
        app.config["SECRET_KEY"] = key_path.read_text().strip()
        if not app.config["SECRET_KEY"]:
            raise RuntimeError("No se pudo cargar la clave local de sesión.")

    @app.teardown_appcontext
    def close_db(_error):
        if "db" in g:
            g.db.close()

    @app.before_request
    def load_session():
        if request.endpoint == "static":
            return
        if request.method == "POST":
            if request.endpoint == "settings" and request.mimetype == "multipart/form-data":
                request.max_content_length = MAX_CHECKLIST_FILE + 64 * 1024
            stored = session.get("csrf", "")
            received = request.form.get("csrf", "")
            if not stored or not hmac.compare_digest(stored.encode(), received.encode()):
                abort(400, "El formulario venció. Abra la página y vuelva a intentarlo.")
        else:
            session.setdefault("csrf", secrets.token_urlsafe(32))
        g.user = None
        g.permissions = frozenset()
        if session.get("user"):
            g.user = db().execute("SELECT * FROM users WHERE id=? AND active=1",
                                  (session["user"],)).fetchone()
            if g.user is None or session.get("credential") != credential_tag(g.user):
                session.pop("user", None)
                session.pop("credential", None)
                g.user = None
            else:
                g.permissions = permissions(db(), g.user["role"])

    @app.after_request
    def headers(response):
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'; "
            "object-src 'none'"
        )
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        if request.endpoint != "static":
            response.headers["Cache-Control"] = "no-store"
        if app.config["SESSION_COOKIE_SECURE"]:
            response.headers["Strict-Transport-Security"] = "max-age=31536000"
        return response

    @app.context_processor
    def template_values():
        return dict(roles=roles(db()) if g.get("user") else {}, can=can, activities=ACTIVITIES,
                    types=DEVICE_TYPES, power_states=POWER_STATES, conditions=CONDITIONS,
                    final_states=FINAL_STATES, notice=NOTICE)

    @app.template_filter("cancellation_label")
    def cancellation_label(value):
        return "Anulado" if value in ("cancel", "Anulada") else value

    @app.errorhandler(400)
    @app.errorhandler(403)
    @app.errorhandler(404)
    @app.errorhandler(413)
    @app.errorhandler(429)
    @app.errorhandler(500)
    def error_page(error):
        messages = {
            400: "Revise el formulario e inténtelo de nuevo.",
            403: "Su cuenta no tiene acceso a esta operación.",
            404: "La página o ficha solicitada no está disponible.",
            413: "El formulario supera el tamaño permitido.",
            429: "Se alcanzó el límite temporal. Intente nuevamente en unos minutos.",
            500: "No se pudo completar la operación. Inténtelo nuevamente.",
        }
        return render_template("error.html", message=messages[error.code]), error.code

    register_routes(app)
    register_commands(app)
    return app


def db():
    from flask import current_app
    if "db" not in g:
        g.db = sqlite3.connect(current_app.config["DATABASE"], isolation_level=None, timeout=8)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


@contextmanager
def transaction():
    conn = db()
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
        conn.commit()
    except BaseException:
        conn.rollback()
        raise


def can(*grants):
    return not g.get("permissions", frozenset()).isdisjoint(grants)


def access(*allowed):
    def decorate(view):
        @wraps(view)
        def checked(*args, **kwargs):
            if g.user is None:
                return redirect(url_for("login"))
            if allowed and not can(*allowed):
                abort(403)
            return view(*args, **kwargs)
        return checked
    return decorate


def audit(conn, action, entity, item):
    actor = g.get("user")
    conn.execute("INSERT INTO audit(actor_id,role,action,entity,entity_id) VALUES (?,?,?,?,?)",
                 (actor["id"] if actor else None, actor["role"] if actor else "propietario",
                  action, entity, item))


def credential_tag(user):
    from flask import current_app
    credential = f"{user['session_version']}:{user['password']}"
    return hmac.digest(current_app.secret_key.encode(), credential.encode(), "sha256").hex()


def increment_limit(conn, scope, window):
    conn.execute("""INSERT INTO limits VALUES(?,?,1) ON CONFLICT(scope,window)
                    DO UPDATE SET hits=hits+1""", (scope, window))


def throttle(namespace, limit, seconds=LOGIN_WINDOW_SECONDS):
    from flask import current_app
    address = request.remote_addr or "local"
    key = hmac.digest(current_app.secret_key.encode(), address.encode(), "sha256").hex()
    scope = f"{namespace}:{key}"
    window = int(time.time()) // seconds
    with transaction() as conn:
        conn.execute("DELETE FROM limits WHERE window < ?", (window - 2,))
        increment_limit(conn, scope, window)
        hits = conn.execute("SELECT hits FROM limits WHERE scope=? AND window=?",
                            (scope, window)).fetchone()["hits"]
    if hits > limit:
        abort(429)


def authenticate_login(name, password):
    from flask import current_app
    address = request.remote_addr or "local"
    key = hmac.digest(current_app.secret_key.encode(), f"{address}\0{name}".encode(), "sha256")
    scope = f"login:failed:{key.hex()}"
    # Serialize attempts for the same account and address within this process.
    with LOGIN_ACCOUNT_LOCKS[key[0] % len(LOGIN_ACCOUNT_LOCKS)]:
        window = int(time.time()) // LOGIN_WINDOW_SECONDS
        failures = db().execute("SELECT hits FROM limits WHERE scope=? AND window=?",
                                (scope, window)).fetchone()
        if failures and failures["hits"] >= LOGIN_FAILURE_LIMIT:
            abort(429)
        user = db().execute("SELECT * FROM users WHERE username=? AND active=1", (name,)).fetchone()
        with LOGIN_CHECKS:
            valid = check_password_hash(user["password"] if user else DUMMY_PASSWORD, password)
        if user and valid:
            if failures:
                with transaction() as conn:
                    conn.execute("DELETE FROM limits WHERE scope=? AND window=?", (scope, window))
            return user
        with transaction() as conn:
            increment_limit(conn, scope, window)
        return None


def get_order(order_id, conn=None):
    conn = db() if conn is None else conn
    row = conn.execute("""
        SELECT o.*, w.name AS owner, w.rut, r.phone_ok, r.email_ok, r.phone, r.email,
               r.stats_ok, r.power, r.issue, r.reported_accessories, r.notice_version, r.created AS registered_at,
               c.id AS effective_checklist_id, c.items, c.year, c.version, u.username AS technician_name
        FROM orders o JOIN devices d ON d.id=o.device_id JOIN owners w ON w.id=d.owner_id
        JOIN registrations r ON r.id=o.registration_id
        JOIN checklists c ON c.id=COALESCE(
            CASE WHEN o.stage=3 AND o.closed IS NULL AND o.checklist_result IS NULL THEN (
                SELECT id FROM checklists WHERE activity=o.activity AND year<=?
                ORDER BY year DESC,version DESC LIMIT 1
            ) END,
            o.checklist_id
        )
        JOIN users u ON u.id=o.technician WHERE o.id=?
    """, (datetime.now(ZONE).year, order_id)).fetchone()
    if row is None:
        abort(404)
    if not (can("view_all") or (can("view_assigned") and row["technician"] == g.user["id"])):
        abort(403)
    return row


def check_limits(conn):
    values = dict(conn.execute("SELECT key,value FROM settings"))
    cutoff = values["cutoff"]
    if cutoff and datetime.now(ZONE) >= datetime.fromisoformat(cutoff).replace(tzinfo=ZONE):
        raise InputError("La recepción está cerrada por horario.")
    maximum = int(values["capacity"])
    if maximum and conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0] >= maximum:
        raise InputError("Se alcanzó el tope de recepción.")


def register_routes(app):
    @app.get("/")
    def home():
        return render_template("home.html")

    @app.route("/inscripcion", methods=["GET", "POST"])
    def register():
        if request.method == "GET":
            return render_template("register.html")
        throttle("register", 90)
        try:
            rut = normal_rut(field("rut", "RUT", 16))
            name = field("name", "Nombre", 100)
            phone_ok, email_ok, stats_ok = (int(request.form.get(k) == "1")
                                              for k in ("phone_ok", "email_ok", "stats_ok"))
            if request.form.get("accept") != "1" or not (phone_ok or email_ok):
                raise InputError("Acepte el aviso y seleccione al menos un canal de contacto.")
            phone = field("phone", "Teléfono", 24, optional=not phone_ok) if phone_ok else ""
            email = field("email", "Correo", 150, optional=not email_ok).lower() if email_ok else ""
            if phone and not re.fullmatch(r"\+?[0-9][0-9 ()-]{6,22}", phone):
                raise InputError("Revise el número de teléfono.")
            if email and not re.fullmatch(r"[^\s@]+@[^\s@.]+(?:\.[^\s@.]+)+", email):
                raise InputError("Revise el correo electrónico.")
            kind, brand, model, serial = equipment_fields()
            power = (choice("power", "¿Enciende el equipo?", POWER_STATES)
                     if request.form.get("power") else POWER_STATES[-1])
            issue = field("issue", "Motivo de la visita", 500, optional=True)
            reported_accessories = field("reported_accessories", "Accesorios declarados", 300, optional=True)
            device_serial = serial or INTERNAL_SERIAL_PREFIX + secrets.token_hex(16)
            token = secrets.token_urlsafe(24)
            with transaction() as conn:
                conn.execute("INSERT OR IGNORE INTO owners(rut,name,phone,email) VALUES(?,?,?,?)",
                             (rut, name, phone, email))
                owner = conn.execute("SELECT id FROM owners WHERE rut=?", (rut,)).fetchone()["id"]
                conn.execute("""INSERT OR IGNORE INTO devices(owner_id,kind,brand,model,serial)
                                VALUES(?,?,?,?,?)""", (owner, kind, brand, model, device_serial))
                device = conn.execute("SELECT id FROM devices WHERE owner_id=? AND serial=?",
                                      (owner, device_serial)).fetchone()["id"]
                item = conn.execute("""
                    INSERT INTO registrations(token,device_id,phone,email,notice,notice_version,
                                              phone_ok,email_ok,stats_ok,power,issue,reported_accessories)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?,?)
                """, (token, device, phone, email, NOTICE, NOTICE_VERSION,
                      phone_ok, email_ok, stats_ok, power, issue, reported_accessories)).lastrowid
                audit(conn, "preinscripcion", "inscripcion", item)
        except InputError as exc:
            flash(str(exc), "error")
            return render_template("register.html"), 400
        return redirect(url_for("registered", token=token), 303)

    @app.get("/inscripcion/<token>/confirmacion")
    def registered(token):
        row = db().execute("SELECT id FROM registrations WHERE token=?", (token,)).fetchone()
        if row is None:
            abort(404)
        return render_template("registered.html", reference=f"PRE-{row['id']:05d}",
                               token=token)

    @app.route("/consulta", methods=["GET", "POST"])
    def lookup_equipment():
        if request.method == "GET":
            return render_template("lookup.html")
        throttle("equipment_lookup", 90)
        try:
            rut = normal_rut(field("rut", "RUT", 16))
            code = field("code", "Código de consulta", 64)
        except InputError as exc:
            flash(str(exc), "error")
            return render_template("lookup.html"), 400
        equipment = db().execute("""
            SELECT COALESCE(o.kind, d.kind) AS kind, COALESCE(o.brand, d.brand) AS brand,
                   COALESCE(o.model, d.model) AS model, o.folio, o.serial,
                   o.activity, o.accessories, o.final_state, o.stage, o.pickup, o.closed, o.survey_token,
                   COALESCE(o.status, CASE WHEN r.consumed=1 THEN 'Inscripción procesada'
                                           ELSE 'Pendiente de recepción' END) AS status
            FROM registrations r
            JOIN devices d ON d.id=r.device_id
            JOIN owners w ON w.id=d.owner_id
            LEFT JOIN orders o ON o.registration_id=r.id
            WHERE r.token=? AND w.rut=?
        """, (code, rut)).fetchone()
        if equipment is None:
            flash("Revise el RUT y el código de consulta del comprobante.", "error")
            return render_template("lookup.html"), 404
        return render_template("lookup.html", equipment=equipment)

    @app.route("/acceso", methods=["GET", "POST"])
    def login():
        if request.method == "POST" and request.remote_addr not in ("127.0.0.1", "::1"):
            demo_only = db().execute("SELECT 1 FROM settings WHERE key='local_demo_only'").fetchone()
            if demo_only:
                abort(403)
        if request.method == "GET":
            return render_template("login.html")
        name = request.form.get("username", "").strip().lower()
        password = request.form.get("password", "")
        throttle("login", 90)
        if len(password) > 128 or not USERNAME.fullmatch(name):
            flash("Usuario o contraseña incorrectos.", "error")
            return render_template("login.html"), 400
        user = authenticate_login(name, password)
        if user is None:
            flash("Usuario o contraseña incorrectos.", "error")
            return render_template("login.html"), 400
        session.clear()
        session["user"] = user["id"]
        session["credential"] = credential_tag(user)
        session["csrf"] = secrets.token_urlsafe(32)
        session.permanent = True
        g.user = user
        with transaction() as conn:
            audit(conn, "ingreso", "cuenta", user["id"])
        grants = permissions(db(), user["role"])
        target = next((endpoint for needed, endpoint in (
            ({"view_all", "view_assigned"}, "dashboard"), ({"manage_access"}, "manage_roles"),
            ({"audit"}, "audit_view"), ({"configure"}, "settings")
        ) if grants & needed), "account")
        return redirect(url_for(target), 303)

    @app.route("/cuenta", methods=["GET", "POST"])
    @access()
    def account():
        if request.method == "GET":
            return render_template("account.html")
        throttle("password", 15)
        current = request.form.get("current", "")
        new = request.form.get("new", "")
        if (not 12 <= len(new) <= 128 or new != request.form.get("confirm")
                or len(current) > 128 or not check_password_hash(g.user["password"], current)):
            flash("Revise la contraseña actual. La nueva debe coincidir en ambos campos y tener de 12 a 128 caracteres.", "error")
            return render_template("account.html"), 400
        password_hash = generate_password_hash(new)
        with transaction() as conn:
            updated = conn.execute("UPDATE users SET password=? WHERE id=? AND password=?",
                                   (password_hash, g.user["id"], g.user["password"])).rowcount
            if not updated:
                abort(403)
            audit(conn, "cambiar_contrasena", "cuenta", g.user["id"])
        session.clear()
        flash("Contraseña actualizada. Ingrese con la nueva contraseña.", "success")
        return redirect(url_for("login"), 303)

    @app.post("/salir")
    @access()
    def logout():
        session.clear()
        return redirect(url_for("home"), 303)

    @app.get("/panel")
    @access("view_all", "view_assigned")
    def dashboard():
        user = g.user
        query = """SELECT id,folio,kind,brand,model,stage,status,created
                   FROM orders"""
        params = ()
        if not can("view_all"):
            query += " WHERE technician=?"
            params = (user["id"],)
        rows = db().execute(query + " ORDER BY closed IS NULL DESC,id DESC LIMIT 100", params).fetchall()
        return render_template("dashboard.html", orders=rows)

    @app.route("/recepcion", methods=["GET", "POST"])
    @access("receive")
    def receive():
        candidates, rut = [], ""
        if request.method == "POST":
            try:
                rut = normal_rut(field("rut", "RUT", 16))
                candidates = db().execute("""
                    SELECT d.id,d.kind,d.brand,d.model,w.name,r.id AS registration_id,r.created,r.power,r.issue,r.reported_accessories,
                           CASE WHEN d.serial LIKE 'provisional:%' THEN '' ELSE d.serial END AS serial,
                           EXISTS(SELECT 1 FROM orders o WHERE o.device_id=d.id AND o.closed IS NULL) AS open
                    FROM devices d JOIN owners w ON w.id=d.owner_id JOIN registrations r ON r.device_id=d.id
                    WHERE w.rut=? AND r.consumed=0 AND r.id=(
                        SELECT MAX(p.id) FROM registrations p
                        WHERE p.device_id=d.id AND p.consumed=0
                    )
                    ORDER BY r.id DESC LIMIT 50
                """, (rut,)).fetchall()
                if request.form.get("action") == "admit":
                    return admit_order(rut)
                if not candidates:
                    flash("No hay preinscripciones pendientes para ese RUT.", "error")
            except InputError as exc:
                flash(str(exc), "error")
        technicians = eligible_technicians(db())
        return render_template("receive.html", candidates=candidates, rut=rut, technicians=technicians)

    @app.get("/fichas/<int:order_id>")
    @access("view_all", "view_assigned")
    def order_detail(order_id):
        order = get_order(order_id)
        notes = db().execute("""SELECT n.*, u.username FROM observations n JOIN users u ON n.author_id=u.id
                              WHERE n.order_id=? ORDER BY n.id""", (order_id,)).fetchall()
        events = db().execute("SELECT * FROM audit WHERE entity='ficha' AND entity_id=? ORDER BY id", (order_id,)).fetchall()
        technicians = eligible_technicians(db()) if can("supervise") else []
        return render_template("order.html", order=order, notes=notes, events_log=events,
                               items=json.loads(order["items"]), technicians=technicians,
                               checked=json.loads(order["checklist_result"] or "[]"))

    @app.post("/fichas/<int:order_id>/acciones")
    @access("work", "supervise")
    def update_order(order_id):
        try:
            with transaction() as conn:
                refresh_permissions(conn, "work", "supervise")
                order = get_order(order_id, conn)
                if order["closed"]:
                    raise InputError("La ficha ya está cerrada.")
                action = field("action", "Acción", 24)
                if action in ("assign", "cancel"):
                    if not can("supervise"):
                        abort(403)
                    if action == "assign":
                        technician = technician_id(conn)
                        conn.execute("UPDATE orders SET technician=? WHERE id=?", (technician, order_id))
                    else:
                        reason = field("reason", "Motivo", 600)
                        conn.execute("""UPDATE orders SET status='Anulada', cancel_reason=?,
                                        closed=CURRENT_TIMESTAMP WHERE id=?""", (reason, order_id))
                elif action == "record_serial":
                    if not (can("supervise") or (can("work") and order["technician"] == g.user["id"])):
                        abort(403)
                    record_serial(conn, order)
                else:
                    if not can("work") or order["technician"] != g.user["id"]:
                        abort(403)
                    advance(conn, order, action)
                audit(conn, action, "ficha", order_id)
            flash("Se guardó el cambio.", "success")
        except InputError as exc:
            flash(str(exc), "error")
        except sqlite3.IntegrityError:
            flash("No se pudo vincular la serie. El equipo puede tener otra ficha abierta.", "error")
        return redirect(url_for("order_detail", order_id=order_id), 303)

    @app.get("/fichas/<int:order_id>/comprobante")
    @access("receipt")
    def receipt(order_id):
        order = get_order(order_id)
        if order["stage"] != 9:
            abort(404)
        return render_template("receipt.html", order=order)

    @app.route("/encuesta/<token>", methods=["GET", "POST"])
    def survey(token):
        row = db().execute("SELECT id FROM orders WHERE survey_token=? AND stage=9", (token,)).fetchone()
        if row is None:
            abort(404)
        if request.method == "GET":
            return render_template("survey.html")
        try:
            score = int(choice("score", "Satisfacción", tuple(str(i) for i in range(1, 8))))
        except InputError as exc:
            flash(str(exc), "error")
            return render_template("survey.html"), 400
        with transaction() as conn:
            changed = conn.execute("UPDATE orders SET survey_token=NULL WHERE id=? AND survey_token=?",
                                   (row["id"], token)).rowcount
            if not changed:
                abort(404)
            conn.execute("""INSERT INTO surveys VALUES(?,1) ON CONFLICT(score)
                            DO UPDATE SET votes=votes+1""", (score,))
        return redirect(url_for("survey_done"), 303)

    @app.get("/encuesta/confirmacion")
    def survey_done():
        return render_template("survey_done.html")

    @app.route("/historial", methods=["GET", "POST"])
    @access("history")
    def history():
        filtered = request.method == "POST"
        try:
            serial = field("serial", "Serie o folio", 80) if filtered else None
        except InputError as exc:
            flash(str(exc), "error")
            return render_template("history.html", orders=[], filtered=True)
        query = "SELECT id,folio,kind,brand,model,status,created FROM orders"
        params = ()
        if filtered:
            query += " WHERE serial=? COLLATE NOCASE OR folio=? COLLATE NOCASE"
            params = (serial, serial)
        rows = db().execute(query + " ORDER BY id DESC", params).fetchall()
        if filtered and not rows:
            flash("No hay fichas con esa serie o folio.", "error")
        with transaction() as conn:
            audit(conn, "consulta_historial", "historial", 0)
        return render_template("history.html", orders=rows, filtered=filtered)

    @app.get("/auditoria")
    @access("audit")
    def audit_view():
        events = db().execute("""SELECT a.*, u.username FROM audit a LEFT JOIN users u ON a.actor_id=u.id
                                ORDER BY a.id DESC LIMIT 200""").fetchall()
        return render_template("audit.html", events=events)

    @app.route("/configuracion", methods=["GET", "POST"])
    @access("configure", "manage_access")
    def settings():
        if request.method == "POST":
            creating_account = request.form.get("action") == "account"
            try:
                username = update_settings()
                if creating_account:
                    flash(f"Cuenta {username} creada. Ya puede iniciar sesión.", "account-success")
                elif request.form.get("action") == "reactivate":
                    flash("Cuenta reactivada. Ya puede iniciar sesión.", "success")
                else:
                    flash("Configuración guardada.", "success")
            except InputError as exc:
                flash(str(exc), "account-error" if creating_account else "error")
            except sqlite3.IntegrityError:
                if creating_account:
                    flash("Ese nombre de usuario ya está en uso.", "account-error")
                else:
                    flash("Existe un registro con ese identificador.", "error")
            if creating_account:
                return redirect(url_for("settings", _anchor="crear-cuenta"), 303)
            return redirect(url_for("settings"), 303)
        return render_template("settings.html",
                               limits=dict(db().execute("SELECT key,value FROM settings")),
                               checklists=db().execute("SELECT * FROM checklists ORDER BY year DESC,id DESC").fetchall(),
                               users=db().execute("SELECT id,username,role,active FROM users ORDER BY username").fetchall()
                               if can("manage_access") else [],
                               surveys=db().execute("SELECT score,votes FROM surveys ORDER BY score").fetchall())

    @app.get("/configuracion/pautas/<int:checklist_id>/pdf")
    @access("configure")
    def download_checklist(checklist_id):
        checklist = db().execute("SELECT * FROM checklists WHERE id=?", (checklist_id,)).fetchone()
        if checklist is None:
            abort(404)
        logo_path = Path(app.static_folder) / "inacap-60-blanco.png"
        pdf = checklist_pdf(checklist, json.loads(checklist["items"]), logo_path)
        filename = f"pauta-{checklist['activity'].lower().replace(' ', '-')}-{checklist['year']}-v{checklist['version']}.pdf"
        return send_file(pdf, mimetype="application/pdf", as_attachment=True, download_name=filename)


    @app.route("/roles", methods=["GET", "POST"])
    @access("manage_access")
    def manage_roles():
        if request.method == "POST":
            try:
                with transaction() as conn:
                    refresh_permissions(conn, "manage_access")
                    update_roles(conn)
                flash("Accesos actualizados.", "success")
            except (InputError, sqlite3.IntegrityError) as exc:
                flash(str(exc) if isinstance(exc, InputError) else "El nombre o código del rol ya existe.", "error")
            return redirect(url_for("manage_roles"), 303)
        conn = db()
        return render_template("roles.html", catalog=PERMISSIONS,
                               grants={code: permissions(conn, code) for code in roles(conn)},
                               accounts=conn.execute("SELECT id,username,role FROM users WHERE active=1 ORDER BY username").fetchall())


def refresh_permissions(conn, *required):
    """Check current grants after acquiring the write lock."""
    actor = conn.execute("SELECT * FROM users WHERE id=? AND active=1",
                         (g.user["id"],)).fetchone()
    if actor is None:
        abort(403)
    grants = permissions(conn, actor["role"])
    if grants.isdisjoint(required):
        abort(403)
    g.user, g.permissions = actor, grants


def ensure_access_manager(conn):
    if conn.execute(USER_PERMISSIONS + " WHERE rp.permission='manage_access' AND u.active=1 LIMIT 1").fetchone() is None:
        raise InputError("Debe quedar al menos una cuenta activa con permiso para administrar accesos.")


def update_roles(conn):
    action = choice("action", "Acción", ("create", "edit", "assign"))
    role = field("role", "Código de rol", 32).lower()
    if not ROLE_CODE.fullmatch(role):
        raise InputError("Use un código de 3 a 32 caracteres que empiece con una letra.")
    existing = roles(conn)
    if action == "assign":
        if role not in existing:
            raise InputError("Seleccione un rol existente.")
        person = identifier("user")
        if person == g.user["id"]:
            raise InputError("Otra cuenta con permiso debe cambiar su rol.")
        if "work" not in permissions(conn, role):
            require_no_open_orders(conn, "technician=?", (person,))
        if not conn.execute("UPDATE users SET role=? WHERE id=? AND active=1", (role, person)).rowcount:
            raise InputError("Seleccione una cuenta activa.")
        ensure_access_manager(conn)
        audit(conn, f"asignar_rol:{role}", "cuenta", person)
        return

    grants = set(request.form.getlist("permission"))
    if grants.difference(PERMISSIONS):
        raise InputError("Uno de los permisos seleccionados no existe.")
    if grants.intersection({"work", "receive", "supervise", "receipt", "history", "owner_data"}):
        if not grants.intersection({"view_all", "view_assigned"}):
            raise InputError("Seleccione también un permiso de consulta de fichas.")
    if grants.intersection({"receive", "supervise", "history"}) and "view_all" not in grants:
        raise InputError("Recepción, supervisión e historial requieren consultar todas las fichas.")
    name = field("name", "Nombre del rol", 60)
    if action == "create":
        if role in existing:
            raise InputError("El código del rol ya existe.")
        conn.execute("INSERT INTO roles(code,name) VALUES (?,?)", (role, name))
    else:
        if role not in existing:
            raise InputError("El rol no existe.")
        previous = permissions(conn, role)
        if "manage_access" in previous and role == g.user["role"] and "manage_access" not in grants:
            raise InputError("Otra cuenta autorizada debe retirar el permiso de su rol.")
        if "work" in previous and "work" not in grants:
            require_no_open_orders(conn, "technician IN (SELECT id FROM users WHERE role=?)", (role,))
        conn.execute("UPDATE roles SET name=? WHERE code=?", (name, role))
        conn.execute("DELETE FROM role_permissions WHERE role=?", (role,))
    conn.executemany("INSERT INTO role_permissions(role,permission) VALUES (?,?)",
                     [(role, permission) for permission in sorted(grants)])
    ensure_access_manager(conn)
    audit(conn, f"{action}_rol:{role}", "rol", 0)


def require_no_open_orders(conn, condition, params):
    # The condition is supplied by internal callers. All values are bound parameters.
    if conn.execute("SELECT 1 FROM orders WHERE closed IS NULL AND " + condition, params).fetchone():
        raise InputError("Reasigne las fichas abiertas antes de retirar el acceso de técnico.")


def eligible_technicians(conn):
    return conn.execute(USER_PERMISSIONS + """
        WHERE rp.permission='work' AND u.active=1 ORDER BY u.username
    """).fetchall()


def technician_id(conn):
    person = identifier("technician")
    if conn.execute(USER_PERMISSIONS + " WHERE rp.permission='work' AND u.active=1 AND u.id=?", (person,)).fetchone() is None:
        raise InputError("Seleccione un técnico activo.")
    return person


def admit_order(rut):
    registration = identifier("registration")
    activity = choice("activity", "Actividad", ACTIVITIES)
    kind, brand, model, serial = equipment_fields()
    accessories = field("accessories", "Accesorios", 300)
    diagnosis = field("diagnosis", "Diagnóstico inicial", 700, optional=True) or "Pendiente de diagnóstico"
    work = field("work", "Trabajo a realizar", 700, optional=True) or "Por definir en evaluación técnica"
    try:
        with transaction() as conn:
            refresh_permissions(conn, "receive")
            entry = conn.execute("""
                SELECT r.*,w.rut,d.owner_id FROM registrations r JOIN devices d ON d.id=r.device_id
                JOIN owners w ON w.id=d.owner_id WHERE r.id=? AND w.rut=?
            """, (registration, rut)).fetchone()
            if entry is None:
                raise InputError("La preinscripción no corresponde al RUT seleccionado.")
            existing = conn.execute("SELECT id FROM orders WHERE registration_id=?", (registration,)).fetchone()
            if existing:
                return redirect(url_for("order_detail", order_id=existing["id"]), 303)
            if entry["consumed"]:
                raise InputError("Esta preinscripción ya no está disponible. Busque nuevamente el equipo.")
            check_limits(conn)
            technician = technician_id(conn)
            checklist = conn.execute("""SELECT id FROM checklists WHERE activity=? AND year<=?
                                      ORDER BY year DESC,version DESC LIMIT 1""",
                                     (activity, datetime.now(ZONE).year)).fetchone()
            if checklist is None:
                raise InputError("Configure la pauta de esta actividad antes de admitir el equipo.")
            device_id = resolve_device(conn, entry["device_id"], entry["owner_id"], serial)
            conn.execute("UPDATE devices SET kind=?,brand=?,model=? WHERE id=?",
                         (kind, brand, model, device_id))
            conn.execute("UPDATE registrations SET device_id=? WHERE id=?", (device_id, registration))
            folio = "PC-" + secrets.token_hex(5).upper()
            item = conn.execute("""
                INSERT INTO orders(folio,registration_id,device_id,technician,checklist_id,activity,
                                   kind,brand,model,serial,accessories,diagnosis,work)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)
            """, (folio, registration, device_id, technician, checklist["id"], activity,
                  kind, brand, model, serial, accessories, diagnosis, work)).lastrowid
            conn.execute("UPDATE registrations SET consumed=1 WHERE device_id=?", (device_id,))
            audit(conn, "recepcion", "ficha", item)
    except sqlite3.IntegrityError as exc:
        raise InputError("Ya existe una ficha abierta para el equipo o la serie pertenece a otro equipo del propietario.") from exc
    return redirect(url_for("order_detail", order_id=item), 303)


def resolve_device(conn, device_id, owner_id, serial):
    if not serial:
        return device_id
    match = conn.execute("SELECT id FROM devices WHERE owner_id=? AND serial=?",
                         (owner_id, serial)).fetchone()
    if match:
        return match["id"]
    previous = conn.execute("SELECT serial FROM devices WHERE id=?", (device_id,)).fetchone()["serial"]
    if previous.startswith(INTERNAL_SERIAL_PREFIX):
        conn.execute("UPDATE devices SET serial=? WHERE id=?", (serial, device_id))
        return device_id
    return conn.execute("""
        INSERT INTO devices(owner_id,kind,brand,model,serial)
        SELECT owner_id,kind,brand,model,? FROM devices WHERE id=?
    """, (serial, device_id)).lastrowid


def record_serial(conn, order):
    if order["serial"]:
        raise InputError("La ficha ya tiene una serie registrada.")
    serial = equipment_serial()
    if not serial:
        raise InputError("Ingrese la serie verificada del fabricante.")
    owner_id = conn.execute("SELECT owner_id FROM devices WHERE id=?", (order["device_id"],)).fetchone()[0]
    device_id = resolve_device(conn, order["device_id"], owner_id, serial)
    conn.execute("UPDATE orders SET device_id=?,serial=? WHERE id=?", (device_id, serial, order["id"]))
    conn.execute("UPDATE registrations SET device_id=? WHERE id=?", (device_id, order["registration_id"]))


def advance(conn, order, action):
    order_id, stage = order["id"], order["stage"]
    stages = {"initial": 2, "checklist": 3, "notes_done": 4, "final": 5,
              "contact": 6, "joint": 7, "close": 8}
    if action == "note":
        if not 3 <= stage <= 8:
            raise InputError("Complete la verificación inicial primero.")
        conn.execute("INSERT INTO observations(order_id,author_id,body,blocking) VALUES(?,?,?,?)",
                     (order_id, g.user["id"], field("note", "Observación", 1200),
                      int(request.form.get("blocking") == "1")))
        return
    if action == "resolve":
        changed = conn.execute("""
            UPDATE observations SET resolution=?,resolved_by=?,resolved_at=CURRENT_TIMESTAMP
            WHERE id=? AND order_id=? AND blocking=1 AND resolution IS NULL
        """, (field("resolution", "Resolución", 600), g.user["id"], identifier("observation"), order_id)).rowcount
        if not changed:
            raise InputError("La observación ya fue resuelta o no corresponde a esta ficha.")
        return
    if stages.get(action) != stage:
        raise InputError("El paso ya fue registrado o todavía no está disponible.")
    if action in ("initial", "final"):
        condition = choice("condition", "Funcionamiento", CONDITIONS)
        detail = field("details", "Detalle", 700)
        if action == "initial":
            conn.execute("UPDATE orders SET initial_condition=?,initial_details=? WHERE id=?",
                         (condition, detail, order_id))
            if request.form.get("together") == "1":
                audit(conn, "verificacion_con_propietario", "ficha", order_id)
        else:
            conn.execute("UPDATE orders SET final_condition=?,final_details=? WHERE id=?",
                         (condition, detail, order_id))
    elif action == "checklist":
        checklist_id = order["effective_checklist_id"]
        if request.form.get("checklist_id") != str(checklist_id):
            raise InputError("La pauta cambió o el formulario venció. Revise el checklist actual y vuelva a guardarlo.")
        results = [choice(f"item{i}", "Resultado de pauta", ("Realizado", "No aplica", "Pendiente"))
                   for i, _ in enumerate(json.loads(order["items"]))]
        if "Pendiente" in results:
            raise InputError("Resuelva los ítems pendientes antes de completar la pauta.")
        conn.execute("UPDATE orders SET checklist_id=?,checklist_result=? WHERE id=?",
                     (checklist_id, json.dumps(results), order_id))
    elif action == "contact":
        channel = choice("channel", "Canal", ("Teléfono", "Correo"))
        if (channel == "Teléfono" and not order["phone_ok"]) or (channel == "Correo" and not order["email_ok"]):
            raise InputError("Use un canal autorizado en la inscripción.")
        contact = choice("contact_result", "Resultado", ("Avisado", "Sin respuesta"))
        reference = field("contact_detail", "Registro de contacto", 300)
        conn.execute("UPDATE orders SET contact=? WHERE id=?", (f"{channel} · {contact} · {reference}", order_id))
        if contact == "Sin respuesta":
            return
        conn.execute("UPDATE orders SET status='Listo' WHERE id=?", (order_id,))
    elif action == "joint":
        pickup = choice("pickup", "Retiro", ("Propietario", "Tercero autorizado"))
        reference = ""
        if pickup == "Tercero autorizado":
            channel = choice("third_channel", "Canal de autorización", ("Teléfono", "WhatsApp"))
            if not order["phone_ok"]:
                raise InputError("La autorización de tercero requiere registrar un canal telefónico permitido.")
            reference = f"{channel} · {field('pickup_reference', 'Referencia de autorización', 300)}"
        result = field("joint_result", "Resultado de la prueba", 700)
        conn.execute("UPDATE orders SET joint_result=?,pickup=?,pickup_reference=? WHERE id=?",
                     (result, pickup, reference, order_id))
    elif action == "close":
        blocked = conn.execute("""SELECT 1 FROM observations WHERE order_id=? AND blocking=1
                                  AND resolution IS NULL""", (order_id,)).fetchone()
        if blocked:
            raise InputError("Resuelva las observaciones que bloquean el cierre.")
        final_state = choice("final_state", "Estado final", FINAL_STATES)
        token = secrets.token_urlsafe(24) if order["stats_ok"] else None
        conn.execute("""UPDATE orders SET final_state=?,status='Cerrada',survey_token=?,
                        closed=CURRENT_TIMESTAMP WHERE id=?""", (final_state, token, order_id))
    conn.execute("UPDATE orders SET stage=stage+1 WHERE id=?", (order_id,))


def validate_account(username, password, role):
    if not USERNAME.fullmatch(username) or not 12 <= len(password) <= 128 or role not in roles(db()):
        raise InputError("Revise el rol, el usuario (3 a 32 caracteres) y la contraseña (12 a 128 caracteres).")


def update_settings():
    action = field("action", "Acción", 24)
    if action == "account":
        if not can("manage_access"):
            abort(403)
        username = field("username", "Usuario", 32).lower()
        password = request.form.get("password", "")
        role = choice("role", "Rol", roles(db()))
        validate_account(username, password, role)
        password_hash = generate_password_hash(password)
        with transaction() as conn:
            refresh_permissions(conn, "manage_access")
            item = conn.execute("INSERT INTO users(username,password,role) VALUES(?,?,?)",
                                (username, password_hash, role)).lastrowid
            audit(conn, "crear_cuenta", "cuenta", item)
        return username
    if action == "checklist":
        if not can("configure"):
            abort(403)
        activity = choice("activity", "Actividad", ACTIVITIES)
        year = identifier("year")
        if not 2020 <= year <= 2100:
            raise InputError("Ingrese un año entre 2020 y 2100.")
        upload = request.files.get("checklist_file")
        if upload:
            try:
                lines = import_items(upload)
            except ValueError as exc:
                raise InputError(str(exc)) from exc
        else:
            lines = [line.strip() for line in field("items", "Ítems", 1800, optional=True).splitlines() if line.strip()]
        if not 1 <= len(lines) <= 24 or any(len(line) > 140 for line in lines):
            raise InputError("Ingrese entre 1 y 24 ítems de hasta 140 caracteres, uno por línea.")
        with transaction() as conn:
            refresh_permissions(conn, "configure")
            version = conn.execute("""SELECT COALESCE(MAX(version),0)+1 FROM checklists
                                      WHERE activity=? AND year=?""", (activity, year)).fetchone()[0]
            item = conn.execute("INSERT INTO checklists(activity,year,version,items) VALUES(?,?,?,?)",
                                (activity, year, version, json.dumps(lines, ensure_ascii=False))).lastrowid
            audit(conn, "publicar_pauta", "pauta", item)
        return
    if action == "limit":
        if not can("configure"):
            abort(403)
        cutoff = field("cutoff", "Horario de cierre", 24, optional=True)
        capacity = field("capacity", "Tope de recepción", 5)
        if not capacity.isascii() or not capacity.isdigit():
            raise InputError("Ingrese un tope de recepción numérico.")
        if cutoff:
            try:
                cutoff = datetime.strptime(cutoff, "%Y-%m-%dT%H:%M").isoformat(timespec="minutes")
            except ValueError as exc:
                raise InputError("Ingrese una fecha y hora válidas.") from exc
        with transaction() as conn:
            refresh_permissions(conn, "configure")
            conn.executemany("UPDATE settings SET value=? WHERE key=?", ((cutoff, "cutoff"), (capacity, "capacity")))
            audit(conn, "limite_recepcion", "configuracion", 0)
        return
    if action == "reactivate":
        if not can("manage_access"):
            abort(403)
        user_id = identifier("user")
        with transaction() as conn:
            refresh_permissions(conn, "manage_access")
            if not conn.execute("UPDATE users SET active=1 WHERE id=? AND active=0", (user_id,)).rowcount:
                raise InputError("La cuenta no está inactiva o no existe.")
            audit(conn, "reactivar_cuenta", "cuenta", user_id)
        return
    if action == "deactivate":
        if not can("manage_access"):
            abort(403)
        user_id = identifier("user")
        if user_id == g.user["id"]:
            raise InputError("No puede desactivar la cuenta que está usando.")
        with transaction() as conn:
            refresh_permissions(conn, "manage_access")
            if conn.execute("""SELECT 1 FROM orders WHERE technician=? AND closed IS NULL""",
                            (user_id,)).fetchone():
                raise InputError("Reasigne las fichas abiertas antes de desactivar la cuenta.")
            if not conn.execute("""UPDATE users SET active=0, session_version=session_version+1
                                   WHERE id=? AND active=1""", (user_id,)).rowcount:
                raise InputError("La cuenta ya está inactiva.")
            ensure_access_manager(conn)
            audit(conn, "desactivar_cuenta", "cuenta", user_id)
        return
    raise InputError("Acción desconocida.")


DEMO_TECHNICIANS = ("tecnico.demo", "tecnico2.demo", "tecnico3.demo", "tecnico4.demo", "tecnico5.demo")
DEMO_SHARED_OWNERS = {11: 1, 12: 2, 13: 1}
DEMO_DEVICES = (
    ("Notebook", "Lenovo", "IdeaPad 3 15ALC6", "Enciende", "Windows tarda varios minutos en iniciar", "Mantención lógica", "Cargador Lenovo de 65 W"),
    ("Computador de escritorio", "HP", "ProDesk 600 G5 SFF", "No enciende", "El botón de encendido no responde", "Mantención física", "Cable de alimentación"),
    ("Notebook", "Acer", "Aspire 5 A515-56", "Enciende", "El ventilador suena fuerte incluso en reposo", "Mantención física", "Cargador Acer"),
    ("Computador de escritorio", "Dell", "OptiPlex 7080 Micro", "Enciende", "Solicita reinstalar Windows después de respaldar sus archivos", "Formateo", "Adaptador Dell de 90 W"),
    ("Notebook", "ASUS", "VivoBook 15 X512DA", "Enciende", "Pantalla negra aunque el teclado se ilumina", "Mantención física", "Cargador ASUS"),
    ("Notebook", "HP", "Pavilion 14-dv0013la", "Enciende", "Se congela al abrir el navegador", "Mantención lógica", "Cargador y funda"),
    ("Computador de escritorio", "Lenovo", "ThinkCentre M720s", "Enciende", "Acumulación de polvo y temperatura elevada", "Mantención física", "Ninguno"),
    ("Notebook", "Dell", "Inspiron 15 3511", "Enciende", "Windows entra en un ciclo de reparación automática", "Formateo", "Cargador Dell"),
    ("Notebook", "Samsung", "Galaxy Book2 NP550XED", "No se ha comprobado", "Pierde la conexión a Wi-Fi al salir de suspensión", "Mantención lógica", "Bolso y cargador"),
    (UNKNOWN_TYPE, "", "", "No enciende", "Equipo sin datos técnicos identificados", "Mantención física", "Ninguno"),
    ("Notebook", "Lenovo", "ThinkPad T480", "Enciende", "El cargador USB-C se desconecta al moverlo", "Mantención física", "Cargador USB-C de 65 W"),
    ("Notebook", "HP", "Victus 15-fa1093dx", "Enciende", "Se apaga al ejecutar juegos", "Mantención física", "Cargador HP de 200 W"),
    ("Computador de escritorio", "Dell", "OptiPlex 5060 SFF", "Enciende", "Solicita preparar el equipo para uso familiar", "Formateo", "Cable de alimentación y teclado"),
    ("Notebook", "ASUS", "TUF Gaming F15 FX506LH", "Enciende", "El disco permanece al 100 % durante el inicio", "Mantención lógica", "Cargador ASUS de 150 W"),
    ("Notebook", "Acer", "Swift 3 SF314-511", "Enciende", "La batería se descarga al quedar en suspensión", "Mantención lógica", "Cargador Acer y funda"),
)


def seed_demo_orders(conn):
    pending = [(index, case) for index, case in enumerate(DEMO_DEVICES, start=1)
               if not conn.execute("SELECT 1 FROM orders WHERE folio=?", (f"PC-DEMO-{index:02}",)).fetchone()]
    if not pending:
        return 0
    technicians = {row["username"]: row["id"] for row in conn.execute(USER_PERMISSIONS + """
        WHERE rp.permission='work' AND u.active=1
    """)}
    reception = conn.execute("SELECT id,role FROM users WHERE username='recepcion.demo'").fetchone()
    for index, (kind, brand, model, power, issue, activity, accessories) in pending:
        folio = f"PC-DEMO-{index:02}"
        technician_name = DEMO_TECHNICIANS[(index - 1) % len(DEMO_TECHNICIANS)]
        if technician_name not in technicians:
            raise click.ClickException(f"La cuenta {technician_name} debe estar activa y tener permiso para trabajar fichas.")
        owner_index = DEMO_SHARED_OWNERS.get(index, index)
        name = f"Propietario ficticio {owner_index:02}"
        email = f"equipo{owner_index:02}@example.com"
        body = str(99900000 + owner_index)
        digit = (-sum(int(n) * (2 + i % 6) for i, n in enumerate(reversed(body)))) % 11
        rut = f"{body}-{'K' if digit == 10 else digit}"
        serial = f"SIM-DEMO-{index:02}" if brand else ""
        device_serial = serial or INTERNAL_SERIAL_PREFIX + secrets.token_hex(16)
        checklist = conn.execute("""SELECT id FROM checklists WHERE activity=? AND year<=?
                                    ORDER BY year DESC,version DESC LIMIT 1""",
                                 (activity, datetime.now(ZONE).year)).fetchone()
        if checklist is None:
            raise click.ClickException("Ejecute init-db para preparar las pautas iniciales.")
        if owner_index == index:
            if conn.execute("SELECT 1 FROM owners WHERE rut=?", (rut,)).fetchone():
                raise click.ClickException("Una identificación de prueba ya está ocupada. Use una base nueva de demostración.")
            owner_id = conn.execute("INSERT INTO owners(rut,name,phone,email) VALUES(?,?,'',?)",
                                    (rut, name, email)).lastrowid
        else:
            owner = conn.execute("""
                SELECT w.id, w.email FROM orders o JOIN devices d ON d.id=o.device_id
                JOIN owners w ON w.id=d.owner_id WHERE o.folio=? AND w.rut=?
            """, (f"PC-DEMO-{owner_index:02}", rut)).fetchone()
            if owner is None:
                raise click.ClickException("No se encontró el propietario de demostración asociado al equipo.")
            owner_id, email = owner["id"], owner["email"]
        device_id = conn.execute("INSERT INTO devices(owner_id,kind,brand,model,serial) VALUES(?,?,?,?,?)",
                                 (owner_id, kind, brand, model, device_serial)).lastrowid
        registration_id = conn.execute("""
            INSERT INTO registrations(token,device_id,phone,email,notice,notice_version,
                                      phone_ok,email_ok,stats_ok,consumed,power,issue)
            VALUES(?,?,'',?,?,?,0,1,1,1,?,?)
        """, (secrets.token_urlsafe(24), device_id, email, NOTICE, NOTICE_VERSION, power, issue)).lastrowid
        order_id = conn.execute("""
            INSERT INTO orders(folio,registration_id,device_id,technician,checklist_id,activity,
                               kind,brand,model,serial,accessories,diagnosis,work)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,'Pendiente de diagnóstico',?)
        """, (folio, registration_id, device_id, technicians[technician_name], checklist["id"], activity,
              kind, brand, model, serial, accessories, f"Evaluar el equipo: {issue}")).lastrowid
        conn.execute("INSERT INTO audit(actor_id,role,action,entity,entity_id) VALUES (?,?,?,?,?)",
                     (reception["id"], reception["role"], "recepcion_demo", "ficha", order_id))
    return len(pending)


def register_commands(app):
    @app.cli.command("init-db")
    def init_db():
        """Crea la base y las pautas iniciales sin borrar registros."""
        conn = db()
        conn.executescript(Path(__file__).with_name("schema.sql").read_text())
        conn.execute("PRAGMA journal_mode=WAL")
        os.chmod(app.config["DATABASE"], 0o600)
        with transaction() as conn:
            initialize_roles(conn)
            columns = {column["name"] for column in conn.execute("PRAGMA table_info(registrations)")}
            if "power" not in columns:
                conn.execute("ALTER TABLE registrations ADD COLUMN power TEXT NOT NULL DEFAULT 'No se ha comprobado'")
            if "issue" not in columns:
                conn.execute("ALTER TABLE registrations ADD COLUMN issue TEXT NOT NULL DEFAULT ''")
            if "reported_accessories" not in columns:
                conn.execute("ALTER TABLE registrations ADD COLUMN reported_accessories TEXT NOT NULL DEFAULT ''")
        migrate_users(conn)
        defaults = [
            ("Inspeccionar carcasa y puertos", "Limpiar superficies", "Verificar ventilación"),
            ("Revisar almacenamiento", "Revisar programas de inicio", "Verificar funcionamiento"),
            ("Confirmar autorización", "Verificar que existe respaldo acordado", "Comprobar arranque"),
        ]
        with transaction() as conn:
            user_columns = {column["name"] for column in conn.execute("PRAGMA table_info(users)")}
            if "session_version" not in user_columns:
                conn.execute("ALTER TABLE users ADD COLUMN session_version INTEGER NOT NULL DEFAULT 0")
            for activity, items in zip(ACTIVITIES, defaults):
                conn.execute("INSERT OR IGNORE INTO checklists(activity,year,version,items) VALUES(?,?,1,?)",
                             (activity, datetime.now(ZONE).year, json.dumps(items, ensure_ascii=False)))
        click.echo("Base de datos lista.")

    @app.cli.command("add-user")
    @click.argument("username")
    @click.argument("role")
    @click.password_option()
    def add_user(username, role, password):
        """Crea una cuenta individual mediante entrada oculta."""
        username = username.lower()
        try:
            validate_account(username, password, role)
            with transaction() as conn:
                item = conn.execute("INSERT INTO users(username,password,role) VALUES(?,?,?)",
                                    (username, generate_password_hash(password), role)).lastrowid
                conn.execute("INSERT INTO audit(role,action,entity,entity_id) VALUES(?,?,?,?)",
                             ("operacion", "crear_cuenta", "cuenta", item))
        except (InputError, sqlite3.IntegrityError) as exc:
            raise click.ClickException(str(exc) if isinstance(exc, InputError) else "El usuario ya existe.") from exc
        click.echo("Cuenta creada.")

    @app.cli.command("seed-demo")
    @click.option("--reset-passwords", is_flag=True, help="Actualiza las claves de una base de demostración existente.")
    def seed_demo(reset_passwords):
        """Crea las cuentas de prueba y quince recepciones ficticias."""
        if app.config["SESSION_COOKIE_SECURE"]:
            raise click.ClickException("Las cuentas de demostración son para el servidor local.")
        demo_accounts = (
            ("administracion.demo", "administrador", "DemoAdmin123"),
            ("recepcion.demo", "recepcion", "DemoRecepcion123"),
            *((username, "tecnico", f"DemoTecnico{123 + index}")
              for index, username in enumerate(DEMO_TECHNICIANS)),
            ("supervisor.demo", "supervisor", "DemoSupervisor123"),
            ("auditor.demo", "auditor", "DemoAuditor123"),
        )
        with transaction() as conn:
            existing = conn.execute("SELECT username FROM users").fetchall()
            known = {username for username, _, _ in demo_accounts}
            demo_database = conn.execute(
                "SELECT 1 FROM settings WHERE key='local_demo_only' AND value='1'"
            ).fetchone()
            if not demo_database and any(row["username"] not in known for row in existing):
                raise click.ClickException("Use una base destinada a la demostración.")
            if not existing and conn.execute("SELECT 1 FROM owners LIMIT 1").fetchone():
                raise click.ClickException("Use una base nueva para las cuentas de demostración.")
            if reset_passwords and not demo_database:
                raise click.ClickException("Use --reset-passwords en una base preparada con seed-demo.")
            for username, role, password in demo_accounts:
                account = conn.execute("SELECT id FROM users WHERE username=?", (username,)).fetchone()
                if account:
                    if reset_passwords:
                        conn.execute("UPDATE users SET password=? WHERE id=?",
                                     (generate_password_hash(password), account["id"]))
                        conn.execute("INSERT INTO audit(role,action,entity,entity_id) VALUES(?,?,?,?)",
                                     ("operacion", "actualizar_clave_demo", "cuenta", account["id"]))
                    continue
                if role not in roles(conn):
                    raise click.ClickException("Ejecute init-db para preparar los roles iniciales.")
                item = conn.execute("INSERT INTO users(username,password,role) VALUES(?,?,?)",
                                    (username, generate_password_hash(password), role)).lastrowid
                conn.execute("INSERT INTO audit(role,action,entity,entity_id) VALUES(?,?,?,?)",
                             ("operacion", "crear_cuenta_demo", "cuenta", item))
            conn.execute("INSERT OR IGNORE INTO settings VALUES ('local_demo_only','1')")
            created_orders = seed_demo_orders(conn)
        if reset_passwords:
            click.echo("Cuentas de demostración listas con las contraseñas actualizadas.")
        else:
            click.echo("Cuentas de demostración listas. Las cuentas existentes conservan su contraseña y rol.")
        click.echo(f"Recepciones de demostración listas (PC-DEMO-01 a PC-DEMO-15). Nuevas: {created_orders}.")

    @app.cli.command("import-users")
    @click.argument("file", type=click.File("r", encoding="utf-8-sig"))
    def import_users(file):
        """Importa usuarios en una transacción y entrega claves temporales por consola."""
        content = file.read(32769)
        if len(content) > 32768:
            raise click.ClickException("El CSV supera el tamaño permitido.")
        reader = csv.DictReader(io.StringIO(content))
        if reader.fieldnames != ["username", "role"]:
            raise click.ClickException("Formato CSV requerido: username,role")
        rows = list(reader)
        if not 1 <= len(rows) <= 100:
            raise click.ClickException("Incluya entre 1 y 100 cuentas.")
        credentials = []
        try:
            for row in rows:
                username = (row.get("username") or "").strip().lower()
                role = (row.get("role") or "").strip()
                password = secrets.token_urlsafe(18)
                validate_account(username, password, role)
                credentials.append((username, role, password, generate_password_hash(password)))
            with transaction() as conn:
                for username, role, _, password_hash in credentials:
                    item = conn.execute("INSERT INTO users(username,password,role) VALUES(?,?,?)",
                                        (username, password_hash, role)).lastrowid
                    conn.execute("INSERT INTO audit(role,action,entity,entity_id) VALUES(?,?,?,?)",
                                 ("operacion", "importar_cuenta", "cuenta", item))
        except (InputError, sqlite3.IntegrityError) as exc:
            raise click.ClickException("Revise usuarios y roles. La carga completa fue cancelada.") from exc
        click.echo("Cuentas de jornada. Entregue cada clave individualmente y manténgala fuera de Git.")
        for username, _, password, _ in credentials:
            click.echo(f"{username}: {password}")

    @app.cli.command("backup")
    @click.argument("output", type=click.Path(path_type=Path))
    def backup(output):
        """Genera una copia consistente, sin sobrescribir respaldos previos."""
        output = output.resolve()
        if output.exists() or output == Path(app.config["DATABASE"]).resolve():
            raise click.ClickException("Elija una ruta de respaldo nueva.")
        output.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        descriptor, temp = tempfile.mkstemp(prefix=".backup-", dir=output.parent)
        os.close(descriptor)
        try:
            with closing(sqlite3.connect(temp)) as target:
                db().backup(target)
                if target.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                    raise click.ClickException("La copia no supera la comprobación de integridad.")
            os.link(temp, output)
        finally:
            os.unlink(temp)
        click.echo(f"Respaldo consistente: {output}")
