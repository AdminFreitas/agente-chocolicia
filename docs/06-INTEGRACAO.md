# Integração entre o agente e o site Chocolícia

## Princípio

O agente escolhe pautas, pesquisa, gera, valida e publica receitas e dicas de forma autônoma. O site autentica o agente, valida o contrato, persiste e apresenta o conteúdo. O agente nunca acessa diretamente o banco Neon do site.

Não existe revisão humana, aprovação manual, pergunta ao usuário ou disparo individual obrigatório por publicação. O usuário administra a operação; os workflows agendados executam o trabalho.

## Receitas

O ponto de entrada utilizado pelo workflow agendado é `rodar_conteudo.py`, executado com `--tipo receita --tema automatico --send --publish`. O script escolhe tema e subcategoria a partir da taxonomia, consulta receitas recentes e gera o texto diretamente por `services.llm_service`, usando o prompt `PROMPT_BASE`/`prompt_for` de `integration/content.py`. Não chama `agente_receitas/agents/pesquisador.py`, nem os agentes planejador, analista, editor, revisor ou SEO do pipeline alternativo. Depois da geração, busca/valida a capa e envia para `POST /api/recipes`.

A API autentica com Bearer igual a `RECIPES_AGENT_TOKEN` no site. O handler autenticado publica diretamente em Production, define `status=published` e `publishedAt`, valida o contrato e a chave de idempotência, armazena a capa no Vercel Blob e persiste a receita.

Campos importantes do contrato `shared/recipes.ts`:
- `category` e `subcategorySlug`: categorias e subcategorias aceitas pelo site.
- `coverImageUrl` e `coverImageDataBase64`: capa HTTPS e bytes usados para armazenamento permanente.
- `coverImageAlt`, `ingredients`, `steps`, `prepTimeMin`, `servings` e `difficulty`.
- `agentIdempotencyKey`: chave obrigatória para impedir duplicação.
- `generationMeta`: proveniência da imagem e metadados da geração.

A receita só é bloqueada por falha técnica real do contrato, falha de geração, imagem inválida/licença não comprovada ou erro de persistência. Ingredientes culinários comuns não são bloqueados por alergias individuais. O agente não pergunta nem tenta inferir condições médicas do leitor.

### Imagens

O workflow busca automaticamente imagens stock nos provedores configurados. A capa passa por validação do arquivo, formato, domínio, licença, autoria e crédito e é armazenada de forma permanente no Vercel Blob pelo endpoint oficial do site.

## Dicas

O ponto de entrada é `python -m pipeline.gerar_dica`. O workflow chama `--assunto automatico --target producao --publish`. O pipeline escolhe um tópico/ângulo, gera o texto por `services.llm_service`, constrói consultas de capa com `build_tip_image_queries`, valida o conteúdo e a imagem e envia para `POST /api/tips`. Embora o workflow possa definir variáveis Tavily, esse caminho de execução não chama o mecanismo Tavily; a presença da variável não comprova pesquisa externa.

O site autentica por Bearer com `TIPS_AGENT_TOKEN` ou o token compartilhado `RECIPES_AGENT_TOKEN`. Para publicação automática, o agente envia `status=published`, `generationMeta.editorial.automated_validation=passed` e `publication_mode=automatic`. A API então define `reviewStatus=approved` como estado técnico automático de compatibilidade e grava `publishedAt`; não existe aprovação humana.

A publicação só é impedida por falha objetiva de contrato, conteúdo estruturalmente inválido, imagem sem proveniência/licença verificável, autenticação ou persistência.

## Execução autônoma em Production

Os workflows ativos sao disparados diretamente pelo GitHub Actions, sem depender do Vercel Cron ou de um token de disparo externo:
- `.github/workflows/gerar-receitas.yml`: todos os dias, as 08:05 em `America/Sao_Paulo` (`5 8 * * *`).
- `.github/workflows/gerar-dicas.yml`: todos os dias, as 09:05 em `America/Sao_Paulo` (`5 9 * * *`).

O evento `schedule` e o mecanismo autonomo principal. `workflow_dispatch` permanece habilitado para execucao manual e diagnostico, mas nao e requisito para a rotina diaria. O GitHub pode atrasar o inicio de agendamentos em periodos de alta demanda; os horarios acima sao os horarios-alvo. As credenciais sao fornecidas por GitHub Actions Secrets e as configuracoes nao secretas por Actions Variables.

`dry-run`, rascunho e Preview são recursos de desenvolvimento/teste. Não são o modo padrão dos agendamentos de Production.

## Proteções técnicas

Permanecem obrigatórios:
- autenticação do agente pela API;
- validação estrutural e do contrato;
- integridade de ingredientes, quantidades e passos culinários;
- idempotência contra duplicatas;
- validação de imagem, licença, autoria e crédito;
- confirmação de resposta da API e registro do resultado.

Essas proteções são automáticas e não dependem de autorização humana por publicação.

## Diagnóstico e aceite

Teste unitário, PR integrada, workflow ativo ou deploy pronto não comprovam publicação. O aceite operacional de cada fluxo exige, separadamente:
1. execução real com evento `schedule`;
2. workflow concluído com sucesso;
3. resposta de criação/publicação da API;
4. novo conteúdo em Production no Neon;
5. conteúdo visível em `/receitas` ou `/dicas`.

Uma falha deve gerar registro com a etapa e o erro, permitir nova tentativa automática quando transitória e alertar o responsável. Não deve exigir que o usuário volte a disparar o agente.
