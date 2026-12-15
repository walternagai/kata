# Replay da política de roteamento — v1

Gerado em `2026-12-15T02:36:46+00:00` a partir de `/home/walternagai/dev/ninja-apps`.

> **Sombra, não automação.** O replay lê tarefas concluídas e compara
> a recomendação com a rota observada. Não altera YAML nem executa
> checks. A faixa vem do git (arquivos + linhas de
> `base_commit..approved_commit`) quando a janela fecha; senão, do
> número de arquivos em `surgical.files`, sem linhas. O histórico não
> tem duração.

Tarefas lidas: **2546** — medidas no git: **1055**, por `surgical.files`: **1491**.

Avisos de leitura: 37 (ver JSON).

## Todas as tarefas

| Política | Tarefas | Concordância | Política mais longa | Política mais curta | Escalonamento perdido | Falso escalonamento | Aprovadas | Tentativas/tarefa | Fases/tarefa |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| policy-v1 | 1607 | 695 | 63 | 849 | 2 | 750 | 1506 | 0.84 | 0.09 |
| always-agile | 2139 | 1 | 81 | 2057 | 4 | 1941 | 2036 | 0.85 | 0.07 |
| always-full | 2139 | 2057 | 82 | 0 | 4 | 0 | 2036 | 0.85 | 0.07 |
| by-size | 2139 | 1214 | 54 | 871 | 2 | 772 | 2036 | 0.85 | 0.07 |

## Só tarefas medidas no git (arquivos + linhas reais)

| Política | Tarefas | Concordância | Política mais longa | Política mais curta | Escalonamento perdido | Falso escalonamento | Aprovadas | Tentativas/tarefa | Fases/tarefa |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| policy-v1 | 603 | 389 | 24 | 190 | 2 | 185 | 603 | 0.73 | 0.24 |
| always-agile | 976 | 1 | 26 | 949 | 2 | 935 | 975 | 0.72 | 0.15 |
| always-full | 976 | 949 | 27 | 0 | 2 | 0 | 975 | 0.72 | 0.15 |
| by-size | 976 | 763 | 23 | 190 | 2 | 185 | 975 | 0.72 | 0.15 |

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

- `ami/fix-git-diff-filter`: observado **full**, política **agile**, faixa S, status `approved` (false-escalation)
- `ami/fix-wikilink-em-tabela`: observado **full**, política **agile**, faixa S, status `approved` (false-escalation)
- `ami/r10-anchors-wikilink`: observado **full**, política **agile**, faixa S, status `approved` (false-escalation)
- `ami/r10-bootstrap-workspaces`: observado **full**, política **agile**, faixa S, status `approved` (false-escalation)
- `ami/r10-cache-pos-escrita`: observado **full**, política **agile**, faixa S, status `approved` (false-escalation)
- `ami/r10-diff-linhas-estado`: observado **full**, política **agile**, faixa S, status `approved` (false-escalation)
- `ami/r10-fix-cors-webview`: observado **full**, política **agile**, faixa S, status `approved` (false-escalation)
- `ami/r10-fix-csp-websocket`: observado **full**, política **agile**, faixa S, status `approved` (false-escalation)
- `ami/r10-jobmonitor-sintese`: observado **full**, política **agile**, faixa S, status `approved` (false-escalation)
- `ami/r10-limpar-target-versionado`: observado **full**, política **agile**, faixa S, status `approved` (false-escalation)

### Exemplos — always-agile

- `ami/anexos-svg-upload-hardening`: observado **full**, política **agile**, faixa M, status `approved` (false-escalation)
- `ami/api-auth-host-origin`: observado **full**, política **agile**, faixa M, status `approved` (false-escalation)
- `ami/app-empacotado-smoke`: observado **full**, política **agile**, faixa M, status `approved` (false-escalation)
- `ami/aprovacao-sintese-allowlist`: observado **full**, política **agile**, faixa XL, status `approved` (false-escalation)
- `ami/atualizar-readme`: observado **full**, política **agile**, faixa M, status `approved` (false-escalation)
- `ami/bootstrap-primeira-execucao`: observado **full**, política **agile**, faixa M, status `approved` (false-escalation)
- `ami/capacidades-do-modelo`: observado **full**, política **agile**, faixa M, status `approved` (false-escalation)
- `ami/citacao-e-entidade`: observado **full**, política **agile**, faixa M, status `approved` (false-escalation)
- `ami/cobertura-backend-90`: observado **full**, política **agile**, faixa L, status `approved` (false-escalation)
- `ami/code-review-r4`: observado **full**, política **agile**, faixa M, status `approved` (false-escalation)

### Exemplos — always-full

- `mawari/devops-ollama-container-status`: observado **trivial**, política **full**, faixa T, status `think-complete` (missed-escalation)
- `mawari/question-ci-red-trivy-action`: observado **trivial**, política **full**, faixa T, status `think-complete` (missed-escalation)
- `seiryu/kaname-health-card`: observado **trivial**, política **full**, faixa S, status `approved` (missed-escalation)
- `seiryu/metrics-export-csv`: observado **trivial**, política **full**, faixa S, status `approved` (missed-escalation)

### Exemplos — by-size

- `ami/fix-git-diff-filter`: observado **full**, política **agile**, faixa S, status `approved` (false-escalation)
- `ami/fix-wikilink-em-tabela`: observado **full**, política **agile**, faixa S, status `approved` (false-escalation)
- `ami/r10-anchors-wikilink`: observado **full**, política **agile**, faixa S, status `approved` (false-escalation)
- `ami/r10-bootstrap-workspaces`: observado **full**, política **agile**, faixa S, status `approved` (false-escalation)
- `ami/r10-cache-pos-escrita`: observado **full**, política **agile**, faixa S, status `approved` (false-escalation)
- `ami/r10-diff-linhas-estado`: observado **full**, política **agile**, faixa S, status `approved` (false-escalation)
- `ami/r10-fix-cors-webview`: observado **full**, política **agile**, faixa S, status `approved` (false-escalation)
- `ami/r10-fix-csp-websocket`: observado **full**, política **agile**, faixa S, status `approved` (false-escalation)
- `ami/r10-jobmonitor-sintese`: observado **full**, política **agile**, faixa S, status `approved` (false-escalation)
- `ami/r10-limpar-target-versionado`: observado **full**, política **agile**, faixa S, status `approved` (false-escalation)
