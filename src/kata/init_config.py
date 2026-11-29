"""`kata --init-config`: propõe `.kata/config.yaml` a partir do manifesto do projeto.

Projeto que não é Python precisava escrever o config à mão antes do primeiro
`--check-only` — o maior atrito de adoção que sobrou depois da 0.17.0. Aqui o
kata lê o manifesto (`package.json`, `go.mod`, `Cargo.toml`) e escreve só o que
a toolchain base garante: um comando declarado que não está instalado reprova
na primeira execução, que é justamente o atrito que se quer tirar.

Regras que não são óbvias:

- **Nada de comando composto.** O comando roda sem shell, e o config recusa
  `&&` como token (`config._reject_shell_operators`). Por isso Go e Rust saem
  sem coverage: o total exigiria dois comandos ou um shell.
- **Node só declara o papel cujo script existe.** O `test` placeholder do
  `npm init` (`echo "Error: no test specified" && exit 1`) não conta.
- **`coverage_runs_tests` nunca é ligado sozinho.** Não há como saber se o
  script de coverage aplica o próprio gate; o comentário no arquivo explica a
  opção.
- **Polyglota é recusado.** Um papel aceita um comando só; a saída é um script
  do repositório por papel, e isso é decisão do projeto.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

# Lockfile → gerenciador. A ordem importa quando há mais de um lockfile:
# o primeiro que existir decide.
_GERENCIADORES: tuple[tuple[str, str], ...] = (
    ("pnpm-lock.yaml", "pnpm"),
    ("yarn.lock", "yarn"),
    ("bun.lockb", "bun"),
    ("bun.lock", "bun"),
)

# Placeholder que o `npm init` grava em `scripts.test`.
_TEST_PLACEHOLDER = "no test specified"

# Scripts que costumam rodar a cobertura, na ordem de preferência.
_SCRIPTS_DE_COVERAGE: tuple[str, ...] = ("coverage", "test:coverage", "test:cov")

# Resumo em texto do istanbul (vitest, jest, c8, nyc): `All files | 85.5 | ...`.
_PADRAO_ISTANBUL = r"All files\s*\|\s*([\d.]+)"

_MANIFESTOS_PYTHON: tuple[str, ...] = ("pyproject.toml", "setup.py", "setup.cfg")


@dataclass
class Proposta:
    """O que o `--init-config` decidiu para um projeto."""

    stack: str
    # Papel → argv. Vazio quando não há o que declarar (Python, desconhecido).
    comandos: dict[str, list[str]] = field(default_factory=dict)
    coverage_pattern: str | None = None
    # Linhas de comentário que vão no topo do arquivo, explicando escolhas.
    notas: list[str] = field(default_factory=list)


class SemProposta(Exception):
    """O projeto não admite uma proposta automática (polyglota ou desconhecido)."""


def _gerenciador_node(raiz: Path) -> str:
    for lockfile, gerenciador in _GERENCIADORES:
        if (raiz / lockfile).is_file():
            return gerenciador
    return "npm"


def _proposta_node(raiz: Path) -> Proposta:
    try:
        dados = json.loads((raiz / "package.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SemProposta(f"package.json ilegível: {exc}") from exc
    scripts = dados.get("scripts") if isinstance(dados, dict) else None
    scripts = scripts if isinstance(scripts, dict) else {}
    pm = _gerenciador_node(raiz)
    proposta = Proposta(stack=f"Node ({pm})")

    def tem(nome: str) -> bool:
        valor = scripts.get(nome)
        return isinstance(valor, str) and bool(valor.strip())

    if tem("lint"):
        proposta.comandos["lint"] = [pm, "run", "lint"]
    if tem("typecheck"):
        proposta.comandos["typecheck"] = [pm, "run", "typecheck"]
    if tem("test") and _TEST_PLACEHOLDER not in scripts["test"]:
        proposta.comandos["test"] = [pm, "run", "test"]
    coverage = next((nome for nome in _SCRIPTS_DE_COVERAGE if tem(nome)), None)
    if coverage is not None:
        proposta.comandos["coverage"] = [pm, "run", coverage]
        proposta.coverage_pattern = _PADRAO_ISTANBUL
        proposta.notas += [
            f"coverage: o padrão lê o resumo em texto do istanbul do script `{coverage}`",
            "  (vitest/jest/c8/nyc com reporter `text`). Gate: verify.gate, senão 70.",
            "  Se o script já roda a suíte inteira e não aplica gate próprio, remova",
            "  `test` e acrescente `coverage_runs_tests: true`: a suíte roda uma vez só.",
        ]
    faltando = [p for p in ("lint", "test") if p not in proposta.comandos]
    if faltando:
        proposta.notas.append(
            f"sem script para {', '.join(faltando)} no package.json — papel não declarado"
        )
    if not proposta.comandos:
        raise SemProposta("package.json sem scripts de lint, test ou coverage — nada para declarar")
    return proposta


def _proposta_go() -> Proposta:
    return Proposta(
        stack="Go",
        comandos={"lint": ["go", "vet", "./..."], "test": ["go", "test", "-count=1", "./..."]},
        notas=[
            "coverage: não declarado — o total exige `go test -coverprofile` e",
            "  `go tool cover -func`, dois comandos; o kata roda um, sem shell.",
            "  Um script do repositório que imprima o total resolve.",
        ],
    )


def _proposta_rust() -> Proposta:
    return Proposta(
        stack="Rust",
        comandos={"test": ["cargo", "test"]},
        notas=[
            "lint: não declarado — o clippy é um componente opcional do rustup.",
            "  Com ele instalado: lint: [cargo, clippy, --all-targets, --, -D, warnings]",
            "coverage: não declarado — não há medidor de coverage na toolchain base.",
        ],
    )


def detecta(raiz: Path) -> Proposta:
    """Decide a proposta pelo manifesto. Python devolve proposta sem comandos."""
    stacks = {
        "node": (raiz / "package.json").is_file(),
        "go": (raiz / "go.mod").is_file(),
        "rust": (raiz / "Cargo.toml").is_file(),
    }
    achados = [nome for nome, presente in stacks.items() if presente]
    if len(achados) > 1:
        raise SemProposta(
            f"projeto poliglota ({', '.join(achados)}): cada papel aceita um comando só. "
            "Crie um script do repositório por papel (ex.: `scripts/test-all`) que rode "
            "as stacks e propague as falhas, e declare esse script em .kata/config.yaml"
        )
    if achados == ["node"]:
        return _proposta_node(raiz)
    if achados == ["go"]:
        return _proposta_go()
    if achados == ["rust"]:
        return _proposta_rust()
    if any((raiz / m).is_file() for m in _MANIFESTOS_PYTHON):
        return Proposta(stack="Python")
    raise SemProposta(
        "nenhum manifesto reconhecido (package.json, go.mod, Cargo.toml, pyproject.toml). "
        "Declare os comandos à mão — veja 'Projetos que não são Python' no README"
    )


def _yaml_str(valor: str) -> str:
    """Escalar YAML entre aspas simples: só a aspa simples precisa de escape."""
    return "'" + valor.replace("'", "''") + "'"


def renderiza(proposta: Proposta) -> str:
    """Texto do `.kata/config.yaml`, com comentários — por isso não é `yaml.dump`."""
    linhas = [
        f"# Gerado por `kata --init-config` para um projeto {proposta.stack}.",
        "# Os comandos rodam sem shell, exatamente como declarados. Revise e ajuste.",
    ]
    linhas += [f"# {nota}" for nota in proposta.notas]
    linhas += ["verify:", "  profile: declared"]
    for papel in ("lint", "typecheck", "test", "coverage"):
        argv = proposta.comandos.get(papel)
        if argv:
            linhas.append(f"  {papel}: [{', '.join(_yaml_str(a) for a in argv)}]")
    if proposta.coverage_pattern:
        linhas.append(f"  coverage_pattern: {_yaml_str(proposta.coverage_pattern)}")
    return "\n".join(linhas) + "\n"
