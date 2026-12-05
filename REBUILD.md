# Reconstrução do agente Chocolícia

Esta branch isola a reconstrução. A branch `main`, o repositório do site e o Neon Production não são modificados por este trabalho.

## Contratos confirmados no site

- Receitas: `POST /api/recipes`, Bearer `RECIPES_AGENT_TOKEN`, idempotência por `agentIdempotencyKey`, resposta nova HTTP 201 e replay idêntico HTTP 200.
- Dicas: `POST /api/tips`, Bearer `TIPS_AGENT_TOKEN` ou fallback legado `RECIPES_AGENT_TOKEN`, tópico ativo obrigatório em `topicSlug`, chave de idempotência obrigatória.
- Dicas publicadas precisam de `status=published`, metadados de validação automática, imagem licenciada e validada visualmente, bytes WebP verificados; o backend armazena a capa no Blob antes de gravar.
- Leitura pública de dicas exige também `reviewStatus=approved` e `publishedAt`; o backend marca esses campos quando aceita publicação automática validada.
- Nenhuma rota `/api/articles` faz parte do contrato.

## Sequência da reconstrução

1. Isolar o novo núcleo e validar os contratos localmente sem chamadas de produção.
2. Substituir a orquestração antiga por dois pipelines explícitos: receita e dica.
3. Manter geração com fallback gratuito Gemini → Groq → OpenRouter; esgotamento de provedores deve falhar com diagnóstico, nunca inventar sucesso.
4. Pesquisa opcional para receitas comuns e pautas de negócio; fonte técnica exigida apenas para afirmações sensíveis de segurança/conservação/validade.
5. Imagens: pesquisa pelo título, download seguro, conversão WebP, validação visual e metadados de licença; o corpo da dica não pode contaminar a consulta da capa.
6. Testes offline e CI antes de qualquer execução contra Production.
7. Manter apenas os dois workflows de produção quando a nova implementação estiver comprovada. A publicação em Production só ocorre depois da validação do fluxo completo.

## Regras de segurança

- Não acessar nem alterar diretamente o banco de produção.
- Não executar migrations, seeds, deletes ou reparos no banco durante a reconstrução.
- Não publicar drafts, mocks ou conteúdo de teste.
- Não considerar HTTP 200 sucesso sem confirmação explícita de replay idempotente.
- Nunca imprimir tokens ou valores de Secrets nos logs.
