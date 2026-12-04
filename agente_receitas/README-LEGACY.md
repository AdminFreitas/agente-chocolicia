# Referência histórica — pipeline alternativo de receitas

> **Este documento descreve uma implementação alternativa antiga e não é o runbook da automação ativa. Não siga os passos de ativação manual abaixo para operar a Chocolícia.**

A automação efetivamente agendada em Production usa:
- Receitas: `.github/workflows/gerar-receitas.yml` → `python rodar_conteudo.py`.
- Dicas: `.github/workflows/gerar-dicas.yml` → `python -m pipeline.gerar_dica`.

Esses workflows iniciam por `schedule`, escolhem/geram o conteúdo e publicam automaticamente em Production. Não exigem `workflow_dispatch`, aprovação humana, pergunta sobre alergias ou autorização individual.

## Por que este código está separado

O pacote `agente_receitas/` contém uma implementação alternativa que foi criada para um contrato de API diferente, com interfaces de taxonomia, catálogo, cobertura, histórico e publicação próprias. Algumas dessas interfaces não correspondem ao contrato ativo do site.

O CLI `agente_receitas/cli.py` e o runtime em `agente_receitas/runtime_adapters/` não são chamados pelos workflows agendados atuais. Não substituir os pontos de entrada ativos por esse CLI sem antes atualizar e validar toda a integração.

## Regras de operação

- Não adicionar cron neste pipeline alternativo.
- Não introduzir condições manuais ou novas variáveis de autorização nos workflows ativos.
- Não utilizar este documento para justificar Preview-only, dry-run obrigatório ou revisão humana.
- Manter autenticação da API, idempotência e validação estrutural nas integrações.

O histórico de implementação pode ser consultado nos commits antigos do Git, mas as regras operacionais válidas estão em `docs/DECISOES-CANONICAS-CHOCOLICIA.md` e `docs/06-INTEGRACAO.md`.
