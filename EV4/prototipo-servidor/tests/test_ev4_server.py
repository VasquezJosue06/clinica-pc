import unittest

from ev4_server import FORMAT_REQUIREMENTS, stage_error, transition_error


class Ev4StageTests(unittest.TestCase):
    def setUp(self):
        self.record = {
            "folio": "PC-0001",
            "stage": 3,
            "services": ["Formateo"],
            "owner": {"phone": "", "email": "prueba@example.com"},
            "observations": [],
        }

    def test_formatting_accepts_yes_and_not_applicable_but_rejects_no(self):
        authorization, backup = sorted(FORMAT_REQUIREMENTS)
        self.record["results"] = [
            {"service": "Formateo", "item": authorization, "state": "Sí"},
            {"service": "Formateo", "item": backup, "state": "N/A"},
        ]
        self.assertIsNone(stage_error(self.record, 4))
        self.record["results"][0]["state"] = "N/A"
        self.assertIsNone(stage_error(self.record, 4))
        self.record["results"][0]["state"] = "No"
        self.assertIn("marcados con No", stage_error(self.record, 4))

    def test_non_formatting_checklist_also_rejects_no(self):
        self.record["services"] = ["Mantención física"]
        self.record["results"] = [{"item": "Comprobar encendido", "state": "No"}]
        self.assertIn("marcados con No", stage_error(self.record, 4))
        self.record["results"][0]["state"] = "N/A"
        self.assertIsNone(stage_error(self.record, 4))

    def test_contact_must_have_succeeded_on_an_authorized_channel(self):
        self.record["contact"] = {"channel": "Teléfono", "outcome": "Avisado", "detail": "Prueba"}
        self.assertIn("canal autorizado", stage_error(self.record, 7))
        self.record["contact"].update(channel="Correo electrónico", outcome="Sin respuesta")
        self.assertIn("canal autorizado", stage_error(self.record, 7))
        self.record["contact"]["outcome"] = "Avisado"
        self.assertIsNone(stage_error(self.record, 7))

    def test_transition_rejects_skipped_stages_and_preserves_audit_history(self):
        event = {"folio": "PC-0001", "actor": "Recepción", "action": "Ficha derivada"}
        previous = {"records": [self.record], "events": [event], "nextFolio": 2}
        skipped = {**previous, "records": [{**self.record, "stage": 5}]}
        self.assertIn("una etapa a la vez", transition_error(previous, skipped))
        self.assertIn("bitácora", transition_error(previous, {**previous, "events": []}))
        extra_event = {"folio": "PC-0001", "actor": "Supervisor", "action": "Ficha reasignada"}
        self.assertIsNone(transition_error(previous, {**previous, "events": [extra_event, event]}))


if __name__ == "__main__":
    unittest.main()
