# Decisões canônicas do projeto Chocolícia

Este documento prevalece sobre documentação histórica ou instruções conflitantes.

## Objetivo e responsabilidade

O repositório `agente-chocolicia` contém o agente responsável por escolher pautas, pesquisar, gerar, validar e publicar automaticamente receitas e dicas culinárias da Chocolícia.

**A autonomia é requisito funcional.** Os workflows agendados devem iniciar, gerar e publicar em Production sem disparo, autorização, aprovação ou revisão humana por conteúdo. Não existe etapa obrigatória de revisão humana, janela de veto, teste prático ou aprovação manual. O usuário administra o sistema; não opera cada publicação.

O backend recebe o conteúdo pela API, valida o contrato, persiste e apresenta. O agente não grava diretamente no banco Neon do site e o backend não gera conteúdo em paralelo.

## Escopo editorial

O agente produz receitas e dicas culinárias. Não produz notícias ou conteúdo de tecnologia.

## Ingredientes, alergias e saúde

A Chocolícia não é serviço médico ou nutricional. O agente não pergunta sobre alergias de leitores, não tenta inferir alergias, não faz triagem clínica, não mantém catálogo de alérgenos para bloquear receitas e não exige avisos médicos genéricos.

Ingredientes culinários usuais — inclusive leite, ovos, trigo, amendoim, castanhas, camarão e outros — podem ser utilizados normalmente. A mera presença de qualquer ingrediente não é motivo de rejeição. A lista de ingredientes e suas quantidades deve ser apresentada com clareza; a decisão de preparar e consumir cabe ao leitor.

Não fazer diagnósticos, prescrições, promessas de cura ou alegações terapêuticas. Isso não impede receitas culinárias comuns nem dicas de preparo.

## Validação automática permitida

A validação existe para qualidade e integridade, não para substituir a decisão do leitor ou uma aprovação humana. Deve verificar:
- JSON, campos obrigatórios e contrato da API;
- ingredientes, quantidades e unidades compreensíveis;
- coerência entre ingredientes e modo de preparo;
- sequência, tempos, temperaturas e rendimento culinariamente plausíveis;
- originalidade, SEO, imagem e metadados técnicos.

Não podem bloquear publicação:
- presença de ingrediente que possa causar alergia;
- ausência de informação sobre alergias do leitor;
- ausência de aprovação humana;
- falta de acionamento manual;
- classificação clínica ou tentativa de adivinhar condição de saúde do leitor.

A autenticação da API, a idempotência, os limites técnicos contra duplicação e a integridade do payload permanecem ativos. Essas proteções não são gates editoriais nem autorização humana.

## Arquitetura de execução

1. O agendamento inicia o agente automaticamente.
2. O agente escolhe a pauta sem exigir pauta manual.
3. O agente pesquisa e gera o conteúdo.
4. O próprio agente executa validação técnica automática e corrige erros recuperáveis.
5. O agente publica pela API oficial da Chocolícia.
6. O sistema registra o resultado e tenta novamente falhas transitórias.
7. O conteúdo publicado fica disponível no site.

O fluxo não pode terminar silenciosamente em rascunho, dry-run, pauta vazia ou condição manual. Se não conseguir publicar, deve registrar a etapa, o motivo e emitir alerta operacional.

## Provedores de IA

A ordem padrão de fallback é Gemini, Groq e OpenRouter. O agente utiliza provedores em nuvem com credenciais disponíveis. Ollama não é requisito operacional.

## Operação

Os workflows agendados em `.github/workflows/` são os responsáveis pela execução autônoma em Production. A publicação automática é o comportamento padrão. Gatilhos manuais são opcionais para administração e diagnóstico e não substituem nem condicionam os cron jobs.

Nenhuma documentação antiga pode impor Preview-only, dry-run obrigatório, rascunho obrigatório, aprovação humana, autorização individual ou proibição de publicação em Production. Ao encontrar uma instrução histórica conflitante, ela deve ser considerada obsoleta e corrigida.
