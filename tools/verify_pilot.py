"""Run the 45-session pilot against a disposable local database."""

import concurrent.futures
from collections import Counter, defaultdict
from datetime import datetime
import http.client
import json
import math
from pathlib import Path
import platform
from contextlib import closing
from tempfile import TemporaryDirectory
import re
import sqlite3
from threading import Barrier, Thread
import time
from urllib.parse import urlencode

from werkzeug.serving import WSGIRequestHandler, make_server
from app import create_app, ZONE

def run_pilot(root):
    source = root / 'carga.sqlite3'
    assert not source.exists()
    app = create_app({'DATABASE': str(source), 'SECRET_KEY': 'piloto-controlado', 'SESSION_COOKIE_SECURE': False})
    runner = app.test_cli_runner()
    for args in (['init-db'], ['seed-demo']):
        result = runner.invoke(args=args)
        assert result.exit_code == 0, result.output

    class QuietHandler(WSGIRequestHandler):
        def log(self, type, message, *args):
            pass

    server = make_server('127.0.0.1', 0, app, threaded=True, request_handler=QuietHandler)
    worker = Thread(target=server.serve_forever, daemon=True)
    worker.start()

    def csrf(text):
        return re.search(r'name="csrf" value="([^"]+)"', text)[1]

    class Session:
        def __init__(self, username=None, password=None):
            self.cookie = ''
            self.http = http.client.HTTPConnection('127.0.0.1', server.server_port, timeout=12)
            route = '/acceso' if username else '/inscripcion'
            _, body, _ = self.request(route)
            self.csrf = csrf(body)
            if username:
                status, _, _ = self.request('/acceso', {'username': username, 'password': password})
                assert status == 303, (username, status)
                status, body, _ = self.request('/cuenta')
                assert status == 200, (username, status)
                self.csrf = csrf(body)

        def request(self, route, form=None):
            headers = {'Cookie': self.cookie}
            method, payload = 'GET', None
            if form is not None:
                method = 'POST'
                payload = urlencode({'csrf': self.csrf, **form})
                headers['Content-Type'] = 'application/x-www-form-urlencoded'
            start = time.perf_counter()
            self.http.request(method, route, body=payload, headers=headers)
            response = self.http.getresponse()
            cookie = response.getheader('Set-Cookie')
            if cookie:
                self.cookie = cookie.split(';', 1)[0]
            body = response.read().decode()
            return response.status, body, (time.perf_counter() - start) * 1000

    with closing(sqlite3.connect(source)) as db, db:
        tech_orders = dict(db.execute("SELECT u.username, min(o.id) FROM orders o JOIN users u ON u.id=o.technician GROUP BY u.username"))
        demo_rut, = db.execute('SELECT rut FROM owners ORDER BY id LIMIT 1').fetchone()

    clients = []
    for i in range(45):
        if i < 18:
            clients.append(('Inscripción', Session(), None))
        elif i < 27:
            clients.append(('Recepción', Session('recepcion.demo', 'DemoRecepcion123'), None))
        elif i < 39:
            index = (i-27) % 5
            user = 'tecnico.demo' if index == 0 else f'tecnico{index+1}.demo'
            clients.append(('Técnico', Session(user, f'DemoTecnico{123+index}'), tech_orders[user]))
        else:
            clients.append(('Historial', Session('auditor.demo','DemoAuditor123'), None))
    assert len({client.csrf for _,client,_ in clients}) == 45

    samples = defaultdict(list)
    status_counts = Counter()
    rounds = []
    for repetition in range(3):
        gate = Barrier(45)
        def run(index):
            role, client, order = clients[index]
            serial = f'CARGA-{repetition:02}-{index:02}'
            registration = {'rut': '12.345.678-5', 'name': 'Persona ficticia de carga',
                            'email': 'carga@example.com', 'email_ok': '1', 'accept': '1', 'kind': 'Notebook',
                            'brand': 'Lenovo', 'model': 'ThinkPad', 'serial': serial}
            plans = {
                'Inscripción': [('/inscripcion', None, 200),('/inscripcion',registration,303),('/',None,200)],
                'Recepción': [('/recepcion', {'rut':demo_rut}, 200),('/panel',None,200),('/recepcion',None,200)],
                'Técnico': [(f'/fichas/{order}',None,200),('/panel',None,200),(f'/fichas/{order}',None,200)],
                'Historial': [('/historial',None,200),('/historial',{'serial':'PC-DEMO-01'},200),('/panel',None,200)],
            }
            measurements = []
            for route, form, expected in plans[role]:
                gate.wait(timeout=15)
                status, body, elapsed = client.request(route, form)
                measurements.append((role, status, expected, elapsed))
                if status == 200 and route == '/historial':
                    assert 'PC-DEMO-01' in body
            return measurements
        started = time.perf_counter()
        with concurrent.futures.ThreadPoolExecutor(max_workers=45) as pool:
            sets = list(pool.map(run, range(45)))
        elapsed = time.perf_counter() - started
        rounds.append(round(elapsed, 3))
        for group in sets:
            for role, status, expected, duration in group:
                status_counts[status] += 1
                assert status == expected, (role, status, expected)
                samples[role].append(duration)
        assert len(sets) == 45
    # Separate synchronized bursts for lookup and for sign-in with distinct accounts.
    with closing(sqlite3.connect(source)) as db, db:
        demo_code, demo_lookup_rut = db.execute(
            "SELECT r.token,w.rut FROM registrations r JOIN devices d ON d.id=r.device_id JOIN owners w ON w.id=d.owner_id ORDER BY r.id LIMIT 1"
        ).fetchone()
        password_hash, = db.execute("SELECT password FROM users WHERE username='recepcion.demo'").fetchone()
        db.executemany("INSERT INTO users(username,password,role) VALUES (?,?,'recepcion')",
                       [(f"prueba-acceso-{i:02}", password_hash) for i in range(45)])
    gate = Barrier(45)
    def lookup_burst(i):
        client = clients[i][1]
        gate.wait(timeout=15)
        status, body, duration = client.request('/consulta', {'rut': demo_lookup_rut, 'code': demo_code})
        assert status == 200 and 'PC-DEMO-01' in body
        return duration
    with concurrent.futures.ThreadPoolExecutor(max_workers=45) as pool:
        lookup_samples = list(pool.map(lookup_burst, range(45)))
    gate = Barrier(45)
    def login_burst(i):
        client = Session()
        gate.wait(timeout=15)
        status, _, duration = client.request('/acceso', {'username':f'prueba-acceso-{i:02}', 'password':'DemoRecepcion123'})
        assert status == 303, (i, status)
        client.http.close()
        return duration
    with concurrent.futures.ThreadPoolExecutor(max_workers=45) as pool:
        login_samples = list(pool.map(login_burst, range(45)))
    abuse = Session()
    invalid = [abuse.request('/acceso', {'username':'prueba-acceso-00','password':'incorrecta'})[0] for _ in range(11)]
    assert invalid == [400] * 10 + [429], invalid
    abuse.http.close()
    for _, client, _ in clients:
        client.http.close()
    server.shutdown()
    server.server_close()

    def stats(values):
        sorted_values = sorted(values)
        return {'requests': len(values), 'p95_ms': round(sorted_values[math.ceil(.95*len(values))-1],1),
                'max_ms': round(max(values),1), 'min_ms':round(min(values),1)}

    with closing(sqlite3.connect(source)) as db, db:
        columns = db.execute("SELECT COUNT(*),COUNT(DISTINCT serial) FROM devices WHERE serial LIKE 'CARGA-%'").fetchone()
    assert columns == (54, 54), columns

    backup = root / 'respaldo.sqlite3'
    restored = root / 'restaurada.sqlite3'
    started = time.perf_counter()
    result = runner.invoke(args=['backup', str(backup)])
    backup_time = time.perf_counter()-started
    assert result.exit_code == 0, result.output
    with closing(sqlite3.connect(source)) as db, db:
        db.execute("INSERT INTO settings VALUES ('transaccion_posterior','perdida_simulada')")
    started = time.perf_counter()
    with closing(sqlite3.connect(backup.resolve().as_uri() + '?mode=ro', uri=True)) as previous, closing(sqlite3.connect(restored)) as recovery:
        previous.backup(recovery)
        assert recovery.execute("PRAGMA integrity_check").fetchone()[0] == 'ok'
        assert recovery.execute("PRAGMA foreign_key_check").fetchall() == []
        counts = {name: recovery.execute(f'SELECT COUNT(*) FROM {name}').fetchone()[0]
                  for name in ('users','devices','registrations','orders','audit')}
        assert recovery.execute("SELECT 1 FROM settings WHERE key='transaccion_posterior'").fetchone() is None
    recovered = create_app({'DATABASE': str(restored), 'SECRET_KEY': 'restauracion-controlada'})
    with recovered.test_client() as client:
        token=csrf(client.get('/acceso').text)
        assert client.post('/acceso', data={'csrf':token,'username':'auditor.demo','password':'DemoAuditor123'}).status_code == 303
        history=client.get('/historial')
        assert history.status_code == 200 and 'PC-DEMO-01' in history.text and 'PC-DEMO-15' in history.text
    restore_elapsed = time.perf_counter() - started

    output = {'fecha':datetime.now(ZONE).isoformat(timespec='seconds'),
              'entorno':platform.platform(), 'python':platform.python_version(),
              'sesiones':45, 'rondas':3, 'segundos_por_ronda':rounds,
              'total':stats([v for group in samples.values() for v in group]),
              'por_flujo':{k:stats(v) for k,v in samples.items()}, 'http':dict(status_counts),
              'inscripciones_nuevas': columns[0],
              'consulta_rafaga':stats(lookup_samples), 'login_rafaga':stats(login_samples),
              'intentos_repetidos':dict(Counter(invalid)),
              'respaldo': {'bytes':backup.stat().st_size,'creacion_ms':round(backup_time*1000,1),
                           'restauracion_y_verificacion_ms':round(restore_elapsed*1000,1),
                           'registros':counts,'transaccion_posterior_ausente':True}}
    print(json.dumps(output,ensure_ascii=False,indent=2))


if __name__ == "__main__":
    with TemporaryDirectory(prefix="clinica-piloto-") as folder:
        run_pilot(Path(folder))
