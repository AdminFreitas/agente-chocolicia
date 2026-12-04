# Arquitetura do agente Chocolícia

## Objetivo

O agente Python pesquisa, escolhe pautas, gera, valida e publica automaticamente receitas e dicas culinárias. O site recebe o conteúdo pela API, persiste e apresenta as páginas ao público.

## Responsabilidades

**Agente Python**
- Escolher automaticamente pautas de receitas e dicas.
- Pesquisar e gerar conteúdo culinário.
- Corrigir automaticamente erros recuperáveis.
- Validar estrutura, coerência culinária, originalidade, SEO e contrato.
- Publicar automaticamente pela API oficial.
- Registrar resultados, retentar falhas transitórias e emitir alertas.

**Site Chocolícia**
- Autenticar as chamadas do agente.
- Validar o contrato da API e a idempotência.
- Persistir e exibir o conteúdo publicado.

Não existe revisão humana ou autorização individual por publicação. O agente não acessa diretamente o Neon do site.

## Fluxos

### Receitas

Ponto de entrada: `rodar_conteudo.py`. O workflow agendado deve escolher tema e subcategoria automaticamente, gerar a receita e enviá-la à API de Production com publicação habilitada.

### Dicas

Ponto de entrada: `python -m pipeline.gerar_dica`. O workflow agendado deve escolher o tópico automaticamente, gerar, validar e publicar em Production.

## Execução e ambientes

Os workflows de `.github/workflows/` devem operar em Production nos eventos `schedule`. `workflow_dispatch` é opcional e administrativo. Os agendamentos não podem depender de variáveis de ativação manual, aprovação, revisão ou autorização por conteúdo.

A publicação automática deve usar o modo de publicação real. Dry-run e rascunho são recursos de desenvolvimento/teste, não o comportamento do cron de Production.

## Ingredientes e alergias

Não existe triagem de alergias individuais, catálogo de alérgenos, bloqueio por ingrediente, questionário de saúde ou aviso médico genérico. O agente lista os ingredientes da receita. A decisão de consumo cabe ao leitor.

## Validações

Manter somente validações técnicas e culinárias objetivas: contrato, campos, quantidades, coerência dos passos, originalidade, SEO, imagem e integridade da publicação. Nenhuma validação pode exigir intervenção humana por conteúdo.
