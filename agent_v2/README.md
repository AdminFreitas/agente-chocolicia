# Chocolícia Agent v2 — reconstrução limpa

Esta pasta é uma implementação nova e isolada. O agente legado permanece intacto fora dela; os workflows atuais não são alterados nesta fase.

## Objetivo operacional

Executar dois fluxos independentes:
- **Receitas:** selecionar pauta inédita, gerar receita, obter capa licenciada, validar arquivo e correspondência visual, publicar em `POST /api/recipes`.
- **Dicas:** selecionar tópico e ângulo, gerar dica, obter capa licenciada, validar arquivo e correspondência visual, publicar em `POST /api/tips`.

A publicação é automática em Production. Não há revisão humana, etapa obrigatória de rascunho ou disparo manual por conteúdo.

## Limites de responsabilidade

- O agente não acessa o Neon diretamente.
- O site continua responsável por autenticação, validação final, persistência, armazenamento permanente no Vercel Blob e apresentação.
- O agente envia o conteúdo e os bytes WebP da capa à API oficial.
- `RECIPES_AGENT_TOKEN` é o Bearer compartilhado dos endpoints de publicação.
- Nenhuma credencial é gravada no repositório.

## Contratos verificados no site `AdminFreitas/chocolicia`

### Receitas — `POST /api/recipes`

Campos centrais: `title`, `excerpt`, `category`, `subcategorySlug`, `coverImageUrl`, `coverImageDataBase64`, `coverImageAlt`, `ingredients`, `steps`, `prepTimeMin`, `cookTimeMin`, `servings`, `difficulty`, `status="published"`, `generationMeta` e `agentIdempotencyKey`.

O site exige imagem WebP em base64, proveniência verificável, licença/autoria/crédito, dimensões mínimas de 1280 px em paisagem, SHA-256 e validação visual efetiva com confiança mínima de 0,8, sem pessoas, texto ou logotipos. A API armazena a imagem no Blob e grava a receita.

### Dicas — `POST /api/tips`

Campos centrais: `title`, `content`, `topicSlug`, `coverImageUrl`, `coverImageDataBase64`, `coverImageAlt`, `status="published"`, `generationMeta.editorial.automated_validation="passed"`, `generationMeta.editorial.publication_mode="automatic"` e `agentIdempotencyKey`.

A API exige os mesmos comprovantes de proveniência, arquivo e visão para a capa, além dos bytes para armazenamento permanente. O estado legado `reviewStatus="approved"` é definido pelo backend como compatibilidade técnica; não é aprovação humana.

## Arquitetura da v2

1. Configuração e validação de ambiente.
2. Cliente de IA com fallback Gemini → Groq → OpenRouter e retentativas apenas para falhas transitórias.
3. Seleção editorial baseada no histórico público da API.
4. Geração estruturada e validação do conteúdo.
5. Busca de imagens por título/tema principal, nunca pelo texto inteiro da dica.
6. Verificação de licença, arquivo, dimensões, conversão WebP, SHA-256 e correspondência visual.
7. Publicação idempotente na API do site.
8. Registro estruturado do resultado e código de saída explícito.

## Política de pesquisa

Pesquisa editorial é apoio, não bloqueio universal. Receitas comuns e receitas de datas comemorativas podem ser geradas sem fonte oficial. Orientações específicas sobre conservação, validade, armazenamento e segurança alimentar exigem fonte técnica confiável. Dicas de negócios, vendas e decoração não exigem fonte técnica de segurança alimentar.

## Fases

- [x] Isolar a reconstrução em branch sem alterar `main`, workflows ativos ou banco Production.
- [x] Implementar cliente de IA, retentativas e parsing estruturado.
- [x] Implementar seleção editorial e histórico.
- [x] Implementar provedores de imagem, licença, conversão WebP e visão.
- [x] Implementar os dois construtores/publicadores conforme os contratos do site.
- [x] Criar testes unitários e de contrato sem publicar dados (CI executado com sucesso; novas alterações seguem em validação).
- [ ] Integrar workflows somente após testes locais/CI.
- [ ] Comprovar publicação real em Production e visibilidade no site.

**Estado:** fundação em construção. Não está habilitada para publicação e não deve ser tratada como agente operacional ainda.
