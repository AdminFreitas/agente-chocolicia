from datetime import datetime, timezone

from scripts.ja_publicado_hoje import publicado_hoje

AGORA = datetime(2026, 12, 5, 11, 5, tzinfo=timezone.utc)  # 08:05 em Brasília


def test_receita_publicada_hoje():
    assert publicado_hoje({"items": [{"publishedAt": "2026-12-05T10:00:00.000Z"}]}, AGORA)


def test_dica_vem_aninhada_em_tip():
    assert publicado_hoje({"items": [{"tip": {"publishedAt": "2026-12-05T10:00:00.000Z"}}]}, AGORA)


def test_data_e_comparada_no_fuso_de_brasilia():
    # 00:07 UTC do dia 5 ainda é dia 4 em Brasília.
    assert not publicado_hoje({"items": [{"publishedAt": "2026-12-05T00:07:17.000Z"}]}, AGORA)


def test_sem_publicacoes():
    assert not publicado_hoje({"items": []}, AGORA)


def test_main_bloqueia_publicacao_quando_historico_indisponivel(tmp_path, monkeypatch):
    import scripts.ja_publicado_hoje as guard
    from unittest.mock import patch
    output = tmp_path / "github-output.txt"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    monkeypatch.setattr("sys.argv", ["ja_publicado_hoje.py", "dica"])
    monkeypatch.setattr(guard.time, "sleep", lambda _seconds: None)
    with patch.object(guard, "consultar", side_effect=RuntimeError("site indisponivel")):
        assert guard.main() == 1
    recorded = output.read_text(encoding="utf-8")
    assert "pular=true\n" in recorded
    assert "verificacao=erro\n" in recorded


def test_main_prossegue_somente_apos_confirmar_historico(tmp_path, monkeypatch):
    import scripts.ja_publicado_hoje as guard
    from unittest.mock import patch
    output = tmp_path / "github-output.txt"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    monkeypatch.setattr("sys.argv", ["ja_publicado_hoje.py", "dica"])
    with patch.object(guard, "consultar", return_value={"items": []}):
        assert guard.main() == 0
    recorded = output.read_text(encoding="utf-8")
    assert "pular=false\n" in recorded
    assert "verificacao=ok\n" in recorded
