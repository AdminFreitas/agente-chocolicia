# Integração entre o agente e o site Chocolícia

## Princípio

O agente gera e valida receitas e dicas. O site autentica, persiste e apresenta o conteúdo. O agente não acessa diretamente o banco Neon do site.

O escopo do agente é **somente receitas e dicas**. Artigos, técnicas e matérias não fazem parte do projeto.

## Receitas

O ponto de entrada operacional é `rodar_conteudo.py`. O envio ocorre por `POST /api/recipes`, autenticado com Bearer igual a `RECIPES_AGENT_TOKEN` no site.

O payload precisa seguir `shared/recipes.ts` (`recipeInputSchema`) no repositório `AdminFreitas/chocolicia`. Campos críticos:
- `category`: uma das categorias definidas pelo site; o agente deriva a categoria a partir de `subcategorySlug`.
- `coverImageUrl`: URL pública HTTPS da imagem.
- `coverImageAlt`, `ingredients`, `steps`, `prepTimeMin`, `servings` e `difficulty`.
- `agentIdempotencyKey`: chave SHA-256 obrigatória pelo handler e enviada no corpo JSON. O cabeçalho `Idempotency-Key` é redundante; o servidor usa o campo JSON.
- `generationMeta`: inclui `run_id`, `topic_slug`, versão de prompt e proveniência da capa.

O endpoint não seleciona schema por `X-Contract-Version`; o servidor valida diretamente `recipeInputSchema`. O cliente não deve tratar o cabeçalho de versão como mecanismo de compatibilidade.

### Imagens

O site atual não oferece `POST /api/uploads`. O procedimento `catalog.upload` é uma mutation tRPC protegida por `adminProcedure`, não uma rota de upload autenticada pelo token do agente.

Até existir uma rota própria de upload para o agente, o fluxo de receitas aceita somente imagem stock com URL HTTPS pública e proveniência verificada. A URL é enviada em `coverImageUrl`; os créditos ficam em `generationMeta.cover`. Imagem gerada em bytes não pode ser enviada ao site por este contrato.

## Dicas

O fluxo de dicas é iniciado por `python -m pipeline.gerar_dica`. O agente envia para `POST /api/tips`, autenticado por Bearer igual a `TIPS_AGENT_TOKEN` ou ao token compartilhado `RECIPES_AGENT_TOKEN`.

O payload contém `title`, `excerpt`, `content`, `tipType`, `topicSlug`, `status`, `reviewStatus`, `generationMeta` e `agentIdempotencyKey`. A chave é enviada no corpo JSON. O status padrão é `draft`; a publicação exige seleção explícita no workflow Preview.

## Execução segura

Os workflows de receitas e dicas são manuais e fixados no Preview. Os padrões são `dry_run=true` e `publish=false`. Não há workflow legado de publicação direta em Production.

O agente chama somente a API do site; não utiliza conexão direta ao Neon nem publica conteúdo por commits no repositório do site.

## Validação

Testes unitários validam o formato local dos payloads e a montagem das requisições, mas não comprovam persistência real no Neon nem publicação pública. Essa comprovação exige execução autorizada no Preview, primeiro com uma dica em rascunho e depois com uma receita em rascunho, verificando resposta da API, registro persistido e replay idempotente.
