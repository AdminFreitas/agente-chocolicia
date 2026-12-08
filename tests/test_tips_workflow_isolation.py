from pathlib import Path
import unittest


class TipsWorkflowIsolationTests(unittest.TestCase):
    def test_historical_cover_repair_is_opt_in_only(self):
        workflow = (Path(__file__).resolve().parents[1] / ".github" / "workflows" / "gerar-dicas.yml").read_text(encoding="utf-8")
        repair = workflow.split("- name: Migrar capas antigas de dicas para Vercel Blob", 1)[1].split("- name:", 1)[0]
        self.assertIn("inputs.corrigir_capas_historicas == true", repair)
        self.assertIn("continue-on-error: true", repair)

    def test_failed_historical_repair_does_not_gate_tip_publication(self):
        workflow = (Path(__file__).resolve().parents[1] / ".github" / "workflows" / "gerar-dicas.yml").read_text(encoding="utf-8")
        generator = workflow.split("- name: Gerar e publicar dica em Production", 1)[1].split("- name:", 1)[0]
        self.assertIn("if: steps.hoje.outputs.pular != 'true'", generator)
        self.assertIn("inputs.corrigir_capas_historicas == true", generator)
        self.assertNotIn("steps.reparar_capas", generator)


if __name__ == "__main__":
    unittest.main()
