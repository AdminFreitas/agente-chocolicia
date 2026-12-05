# agente-chocolicia

Agente autônomo responsável por pesquisar, gerar, validar e publicar receitas e dicas culinárias da Chocolícia.

## Responsabilidades

- O agente escolhe pautas, gera receitas e dicas e publica automaticamente pela API oficial.
- O site autentica, valida o contrato, armazena e apresenta o conteúdo.
- Não existe aprovação humana por publicação, disparo manual obrigatório, etapa de rascunho obrigatória ou autorização individual de conteúdo.
- O agente não acessa diretamente o banco Neon do site.

## Conteúdo e ingredientes

Receitas apresentam ingredientes, quantidades, unidades e modo de preparo. O agente não pergunta se o leitor tem alergia, não tenta adivinhar alergias, não faz triagem clínica, não mantém catálogo de alérgenos para bloquear receitas e não acrescenta avisos médicos genéricos. Ingredientes culinários comuns não são motivo para rejeitar uma receita.

A decisão de utilizar e consumir os ingredientes é do leitor. O agente não faz diagnóstico, prescrição ou recomendação médica.

A validação automática permanece limitada à integridade técnica, coerência culinária, quantidades, sequência do preparo, originalidade, SEO, imagem e contrato da API. Validações técnicas devem corrigir ou rejeitar apenas conteúdo realmente inválido; não podem introduzir aprovação humana ou bloqueios por alergias individuais.

## Execução autônoma

- Receitas: workflow `.github/workflows/gerar-receitas.yml`.
- Dicas: workflow `.github/workflows/gerar-dicas.yml`.
- Os eventos `schedule` do GitHub Actions executam diretamente o agente e publicam em Production, sem depender do Vercel Cron.
- Receitas: diariamente às 08h05 (`America/Sao_Paulo`). Dicas: diariamente às 09h05 (`America/Sao_Paulo`).
- `workflow_dispatch` é ferramenta administrativa opcional, nunca requisito para o funcionamento diário.
- O modo padrão dos workflows agendados é publicação real, não dry-run nem rascunho.
- Falhas transitórias devem ter retentativas automáticas e gerar alerta operacional; não devem exigir que o usuário repita o disparo.

## Provedores de IA

O serviço compartilhado utiliza provedores em nuvem com fallback na ordem Gemini, Groq e OpenRouter, conforme credenciais disponíveis. Ollama não é requisito operacional.

## Configuração e segurança operacional

Credenciais são fornecidas por GitHub Secrets e nunca registradas no repositório. A autenticação da API, a idempotência e a validação do contrato permanecem obrigatórias. Elas protegem a integração e não são aprovação humana.

## Desenvolvimento

Mudanças devem ser testadas antes da integração. Essa regra de engenharia não suspende nem condiciona a execução autônoma dos workflows já integrados em `main`.
