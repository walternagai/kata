# Replay da política de roteamento — v1

Gerado em `2026-12-10T19:02:54+00:00` a partir de `/home/walternagai/dev/ninja-apps`.

> **Sombra, não automação.** O replay lê tarefas concluídas e compara
> a recomendação com a rota observada. Não altera YAML nem executa
> checks. A faixa é inferida pelo número de arquivos declarados, não
> por linhas de diff; o histórico não tem duração.

Tarefas lidas: **2524**.

Avisos de leitura: 37 (ver JSON).

| Política | Tarefas | Concordância | Política mais longa | Política mais curta | Escalonamento perdido | Falso escalonamento | Aprovadas | Tentativas/tarefa | Fases/tarefa |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| policy-v1 | 1744 | 541 | 63 | 1140 | 2 | 1039 | 1641 | 0.83 | 0.00 |
| always-agile | 2121 | 1 | 82 | 2038 | 4 | 1921 | 2017 | 0.85 | 0.00 |
| always-full | 2121 | 2038 | 83 | 0 | 4 | 0 | 2017 | 0.85 | 0.00 |
| by-size | 2121 | 911 | 47 | 1163 | 1 | 1062 | 2017 | 0.85 | 0.00 |

## Leitura

- **Escalonamento perdido:** a política recomendaria uma rota mais
  longa e a rota observada falhou. É candidato, não prova: o
  histórico não permite saber se a rota longa teria passado.
- **Falso escalonamento:** a política recomendaria uma rota mais
  curta e a rota observada foi aprovada. É custo potencial, não
  prova de que a rota curta teria o mesmo resultado.
- `policy-v1` é a recomendação de `fit.recommended_cycle`;
  `by-size` é o controle trivial/agile/full só pela faixa.
- Tarefas com rota `plan-first`, `question`, `research` ou
  `inference` ficam fora da comparação de rank.

### Exemplos — policy-v1

- `ami/anexos-svg-upload-hardening`: observado **full**, política **agile**, faixa S, status `approved` (false-escalation)
- `ami/app-empacotado-smoke`: observado **full**, política **agile**, faixa T, status `approved` (false-escalation)
- `ami/aprovacao-sintese-allowlist`: observado **full**, política **agile**, faixa S, status `approved` (false-escalation)
- `ami/atualizar-readme`: observado **full**, política **agile**, faixa T, status `approved` (false-escalation)
- `ami/cobertura-backend-90`: observado **full**, política **agile**, faixa S, status `approved` (false-escalation)
- `ami/code-review-r4`: observado **full**, política **agile**, faixa T, status `approved` (false-escalation)
- `ami/csp-imagens-tauri`: observado **full**, política **agile**, faixa S, status `approved` (false-escalation)
- `ami/csv-export-injection`: observado **full**, política **agile**, faixa S, status `approved` (false-escalation)
- `ami/deps-audit`: observado **full**, política **agile**, faixa S, status `approved` (false-escalation)
- `ami/deps-rust`: observado **full**, política **agile**, faixa S, status `approved` (false-escalation)

### Exemplos — always-agile

- `ami/anexos-svg-upload-hardening`: observado **full**, política **agile**, faixa S, status `approved` (false-escalation)
- `ami/api-auth-host-origin`: observado **full**, política **agile**, faixa M, status `approved` (false-escalation)
- `ami/app-empacotado-smoke`: observado **full**, política **agile**, faixa T, status `approved` (false-escalation)
- `ami/aprovacao-sintese-allowlist`: observado **full**, política **agile**, faixa S, status `approved` (false-escalation)
- `ami/atualizar-readme`: observado **full**, política **agile**, faixa T, status `approved` (false-escalation)
- `ami/bootstrap-primeira-execucao`: observado **full**, política **agile**, faixa M, status `approved` (false-escalation)
- `ami/capacidades-do-modelo`: observado **full**, política **agile**, faixa M, status `approved` (false-escalation)
- `ami/citacao-e-entidade`: observado **full**, política **agile**, faixa M, status `approved` (false-escalation)
- `ami/cobertura-backend-90`: observado **full**, política **agile**, faixa S, status `approved` (false-escalation)
- `ami/code-review-r4`: observado **full**, política **agile**, faixa T, status `approved` (false-escalation)

### Exemplos — always-full

- `mawari/devops-ollama-container-status`: observado **trivial**, política **full**, faixa T, status `think-complete` (missed-escalation)
- `mawari/question-ci-red-trivy-action`: observado **trivial**, política **full**, faixa T, status `think-complete` (missed-escalation)
- `seiryu/kaname-health-card`: observado **trivial**, política **full**, faixa T, status `approved` (missed-escalation)
- `seiryu/metrics-export-csv`: observado **trivial**, política **full**, faixa S, status `approved` (missed-escalation)

### Exemplos — by-size

- `ami/anexos-svg-upload-hardening`: observado **full**, política **agile**, faixa S, status `approved` (false-escalation)
- `ami/app-empacotado-smoke`: observado **full**, política **trivial**, faixa T, status `approved` (false-escalation)
- `ami/aprovacao-sintese-allowlist`: observado **full**, política **agile**, faixa S, status `approved` (false-escalation)
- `ami/atualizar-readme`: observado **full**, política **trivial**, faixa T, status `approved` (false-escalation)
- `ami/cobertura-backend-90`: observado **full**, política **agile**, faixa S, status `approved` (false-escalation)
- `ami/code-review-r4`: observado **full**, política **trivial**, faixa T, status `approved` (false-escalation)
- `ami/csp-imagens-tauri`: observado **full**, política **agile**, faixa S, status `approved` (false-escalation)
- `ami/csv-export-injection`: observado **full**, política **agile**, faixa S, status `approved` (false-escalation)
- `ami/deps-audit`: observado **full**, política **agile**, faixa S, status `approved` (false-escalation)
- `ami/deps-rust`: observado **full**, política **agile**, faixa S, status `approved` (false-escalation)
