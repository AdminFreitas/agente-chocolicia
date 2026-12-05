# Reconstrução do agente Chocolícia

A reconstrução está isolada em `rebuild/clean-agent-core` e no PR #41. A `main`, o repositório do site e o Neon Production não foram modificados.

## Contratos confirmados no site

- Receitas: `POST /api/recipes`, Bearer `RECIPES_AGENT_TOKEN`, idempotência por `agentIdempotencyKey`, resposta nova HTTP 201 e replay idêntico HTTP 200 com cabeçalho `Idempotent-Replay: true`.
- Dicas: `POST /api/tips`, Bearer `TIPS_AGENT_TOKEN` ou fallback legado `RECIPES_AGENT_TOKEN`, tópico ativo obrigatório em `topicSlug`, chave de idempotência obrigatória.
- Dicas publicadas precisam de `status=published`, metadados de validação automática, imagem licenciada e validada visualmente, bytes WebP verificados; o backend armazena a capa no Blob antes de gravar.
- Leitura pública de dicas exige também `reviewStatus=approved` e `publishedAt`; o backend define esses campos ao aceitar publicação automática validada. Isso não é uma etapa de aprovação humana.
- Nenhuma rota `/api/articles` faz parte do contrato.

## Implementação concluída nesta branch

- `chocolicia_agent/llm.py`: geração JSON com Gemini → Groq → OpenRouter, reparo de JSON malformado e fallback em falhas/rate limits.
- `chocolicia_agent/images.py`: busca em Pixabay/Pexels, consultas derivadas do título, download HTTPS com verificação de host/IP e redirecionamentos, conversão WebP, hash SHA-256 e validação visual por IA. Dicas não usam o corpo do texto para definir a busca da capa.
- `chocolicia_agent/pipeline.py`: pipelines independentes de receita e dica, pautas sazonais por categoria, tema editorial separado do slug da categoria, pesquisa técnica somente quando o tema ou conteúdo contém afirmações sensíveis, exigência de fontes confiáveis e citação no conteúdo técnico.
- `chocolicia_agent/contracts.py`: validação local dos campos, taxonomia, licença, autoria, WebP, hash, validação visual e publicação automática.
- `chocolicia_agent/site_client.py`: publicação autenticada e confirmação explícita de idempotência.
- `rodar_novo_agente.py`: entrada única utilizada pelos dois workflows.
- Os dois workflows foram direcionados para o núcleo novo, mantêm os horários 08:05 e 09:05 de Brasília (11:05 e 12:05 UTC) e bloqueiam execução fora da branch `main`.

## Testes

Última execução offline no GitHub Actions: **20 testes aprovados**, incluindo compilação de todos os módulos novos, contratos de receita/dica, hash de imagem, conversão WebP, rejeição de capas incompatíveis, fallback de IA, montagem de payloads, detecção de orientações técnicas sensíveis por campo e respostas HTTP 201/200 idempotente. Esses testes não acessaram o site Production nem o Neon. Depois deles, foi iniciada uma integração controlada para as duas publicações previamente autorizadas. O primeiro run terminou sem publicar: a receita foi bloqueada porque o conteúdo técnico não citou a URL da fonte no campo correspondente; a dica foi bloqueada porque os provedores de visão não conseguiram aprovar nenhuma capa. O segundo run foi disparado pelo evento de reabertura do PR e continua em execução sobre um commit anterior às últimas correções. Não iniciar outra integração até ele terminar e seu resultado ser verificado.

O workflow de teste foi temporário e removido após a execução. A branch mantém exatamente os dois workflows de produção.

## Pendências antes de substituir o agente

1. Aguardar o encerramento do segundo run legado e verificar se publicou algum dos dois conteúdos autorizados.
2. Depois, executar uma única integração controlada com o commit atual, sem duplicar a chamada de produção.
3. Confirmar que as capas reais passaram pela visão e foram armazenadas pelo backend no Blob.
4. Confirmar que os conteúdos publicados aparecem em `/receitas` e `/dicas`.
5. Só então integrar o PR #41 na `main` e observar a primeira execução agendada. A publicação automática não é considerada comprovada antes disso.

## Regras de segurança

- Não acessar nem alterar diretamente o banco de produção; toda escrita autorizada ocorre exclusivamente pela API oficial do site.
- Não executar migrations, seeds, deletes ou reparos no banco durante a reconstrução.
- Não publicar drafts, mocks ou conteúdo de teste.
- Não considerar HTTP 200 sucesso sem confirmação explícita de replay idempotente.
- Nunca imprimir tokens ou valores de Secrets nos logs.
- Não mesclar nem ativar o novo agente em Production antes do teste de integração controlado.
