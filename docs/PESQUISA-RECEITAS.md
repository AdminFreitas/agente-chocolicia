# Pesquisa de receitas — referência histórica

> **Documento arquivado.** Este texto descreve uma proposta antiga de pesquisa editorial e não faz parte do fluxo operacional ativo do agente Chocolícia. Não use seus gates, critérios de aprovação ou pendências para bloquear receitas, atrasar publicação ou exigir curadoria humana.

## Fluxo operacional vigente

A execução oficial de receitas ocorre por:

- Workflow: `.github/workflows/gerar-receitas.yml`.
- Ponto de entrada: `python rodar_conteudo.py --tipo receita --tema automatico --send --publish`.
- Seleção: o agente escolhe tema e subcategoria dentro da taxonomia aceita pelo site e consulta as receitas recentes para reduzir repetições.
- Publicação: o agente envia o conteúdo à API oficial de Production. O site autentica, verifica o contrato e a idempotência, armazena a imagem e persiste o registro.

As regras operacionais atuais estão em `docs/DECISOES-CANONICAS-CHOCOLICIA.md` e `docs/06-INTEGRACAO.md`.

## O que não é requisito do fluxo ativo

As propostas antigas abaixo não são gates da automação ativa e não podem ser reintroduzidas como condições de publicação:

- quantidade mínima fixa de fontes ou exigência de domínio/fonte previamente classificada como “de peso alto”;
- cruzamento manual de proporções ou curadoria humana de razões por família de receita;
- cadastro prévio de cada família em `config/razoes.json` ou uso de `agent_enabled=false` para desativar famílias;
- aprovação humana de ficha, pauta, receita ou publicação;
- rejeição de receitas por falta de entrada em uma base editorial manual de riscos;
- triagem de alergias individuais, perguntas sobre condições de saúde ou bloqueio pela presença de ingredientes culinários comuns.

O agente não deve inventar referências, quantidades ou fatos. Deve usar pesquisa e conhecimento culinário de forma responsável, produzir conteúdo original e apresentar ingredientes, quantidades e instruções com clareza. Não deve declarar que uma receita foi testada quando isso não ocorreu nem fazer diagnósticos, prescrições ou promessas terapêuticas.

## Proteções técnicas que permanecem obrigatórias

A publicação automática continua protegida por verificações executadas por código:

- autenticação e autorização da API;
- contrato, campos obrigatórios, tipos e limites do payload;
- idempotência para impedir registros duplicados;
- coerência culinária básica entre ingredientes, quantidades e preparo;
- integridade, formato, origem, licença e crédito da imagem;
- resposta de publicação e persistência verificáveis.

Essas verificações corrigem ou rejeitam falhas técnicas reais. Não equivalem a aprovação humana e não devem ser usadas para criar uma etapa de revisão individual.

## Histórico

O conteúdo detalhado das seções antigas sobre normalização manual, consenso de fontes, razões curadas, fichas aprovadas e gates editoriais foi preservado no histórico do Git. Ele não descreve o contrato nem o comportamento dos workflows ativos e não deve orientar sua execução.
