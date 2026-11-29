"""Testes para `kata --init-config` (kata.init_config + o modo no CLI)."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import pytest
import yaml

from kata import cli
from kata.config import load_verify_config
from kata.init_config import SemProposta, detecta, renderiza


def _node(raiz: Path, scripts: dict, lockfile: str | None = None) -> Path:
    (raiz / "package.json").write_text(json.dumps({"scripts": scripts}), encoding="utf-8")
    if lockfile:
        (raiz / lockfile).write_text("", encoding="utf-8")
    return raiz


def _carrega(raiz: Path, proposta) -> dict:
    """Escreve o render e o recarrega pelo config.py — o mesmo leitor do VERIFY."""
    (raiz / ".kata").mkdir(exist_ok=True)
    (raiz / ".kata" / "config.yaml").write_text(renderiza(proposta), encoding="utf-8")
    config = load_verify_config(raiz)
    return {
        "lint": config.lint,
        "typecheck": config.typecheck,
        "test": config.test,
        "coverage": config.coverage,
        "pattern": config.coverage_pattern,
        "profile": config.profile,
    }


class TestNode:
    def test_scripts_viram_papeis_pelo_gerenciador(self, tmp_path) -> None:
        _node(tmp_path, {"lint": "eslint .", "test": "vitest run", "coverage": "vitest run --c"})

        lido = _carrega(tmp_path, detecta(tmp_path))

        assert lido["profile"] == "declared"
        assert lido["lint"] == ["npm", "run", "lint"]
        assert lido["test"] == ["npm", "run", "test"]
        assert lido["coverage"] == ["npm", "run", "coverage"]
        assert lido["pattern"] == r"All files\s*\|\s*([\d.]+)"

    @pytest.mark.parametrize(
        ("lockfile", "pm"),
        [("pnpm-lock.yaml", "pnpm"), ("yarn.lock", "yarn"), ("bun.lockb", "bun"), (None, "npm")],
    )
    def test_lockfile_escolhe_o_gerenciador(self, tmp_path, lockfile, pm) -> None:
        _node(tmp_path, {"test": "jest"}, lockfile)
        assert detecta(tmp_path).comandos["test"] == [pm, "run", "test"]

    def test_placeholder_do_npm_init_nao_e_teste(self, tmp_path) -> None:
        placeholder = 'echo "Error: no test specified" && exit 1'
        _node(tmp_path, {"lint": "eslint .", "test": placeholder})

        proposta = detecta(tmp_path)

        assert "test" not in proposta.comandos
        assert any("test" in nota for nota in proposta.notas)

    @pytest.mark.parametrize("script", ["coverage", "test:coverage", "test:cov"])
    def test_script_de_coverage_reconhecido(self, tmp_path, script) -> None:
        _node(tmp_path, {"test": "vitest", script: "vitest --coverage"})
        assert detecta(tmp_path).comandos["coverage"] == ["npm", "run", script]

    def test_typecheck_quando_ha_script(self, tmp_path) -> None:
        _node(tmp_path, {"test": "vitest", "typecheck": "tsc --noEmit"})
        assert detecta(tmp_path).comandos["typecheck"] == ["npm", "run", "typecheck"]

    def test_nao_liga_coverage_runs_tests_sozinho(self, tmp_path) -> None:
        """Sem saber se o script aplica gate próprio, só o comentário explica a opção."""
        _node(tmp_path, {"test": "vitest", "coverage": "vitest --coverage"})
        texto = renderiza(detecta(tmp_path))
        configurado = yaml.safe_load(texto)["verify"]
        assert "coverage_runs_tests" not in configurado
        assert "coverage_runs_tests" in texto

    def test_sem_scripts_uteis_recusa(self, tmp_path) -> None:
        _node(tmp_path, {"start": "node index.js"})
        with pytest.raises(SemProposta, match="nada para declarar"):
            detecta(tmp_path)

    def test_package_json_ilegivel_recusa(self, tmp_path) -> None:
        (tmp_path / "package.json").write_text("{ quebrado", encoding="utf-8")
        with pytest.raises(SemProposta, match="ilegível"):
            detecta(tmp_path)


def test_go_declara_vet_e_test_sem_coverage(tmp_path) -> None:
    (tmp_path / "go.mod").write_text("module x\n", encoding="utf-8")

    lido = _carrega(tmp_path, detecta(tmp_path))

    assert lido["lint"] == ["go", "vet", "./..."]
    assert lido["test"] == ["go", "test", "-count=1", "./..."]
    assert lido["coverage"] is None


def test_rust_declara_so_o_teste(tmp_path) -> None:
    """O clippy é componente opcional: declarado e ausente reprovaria como REJEITADO."""
    (tmp_path / "Cargo.toml").write_text("[package]\n", encoding="utf-8")

    proposta = detecta(tmp_path)
    lido = _carrega(tmp_path, proposta)

    assert lido["test"] == ["cargo", "test"]
    assert lido["lint"] is None
    assert "clippy" in renderiza(proposta)  # só como comentário


def test_python_nao_tem_o_que_declarar(tmp_path) -> None:
    (tmp_path / "pyproject.toml").write_text("[project]\n", encoding="utf-8")
    assert detecta(tmp_path).comandos == {}


def test_poliglota_recusa_e_sugere_script(tmp_path) -> None:
    (tmp_path / "go.mod").write_text("module x\n", encoding="utf-8")
    _node(tmp_path, {"test": "jest"})
    with pytest.raises(SemProposta, match="poliglota"):
        detecta(tmp_path)


def test_stack_desconhecida_recusa(tmp_path) -> None:
    with pytest.raises(SemProposta, match="nenhum manifesto"):
        detecta(tmp_path)


def test_aspa_simples_no_argumento_e_escapada(tmp_path) -> None:
    from kata.init_config import Proposta

    proposta = Proposta(stack="X", comandos={"test": ["sh", "it's"]})
    assert _carrega(tmp_path, proposta)["test"] == ["sh", "it's"]


class TestModoNoCli:
    @staticmethod
    def _roda(raiz: Path, monkeypatch, capsys) -> tuple[int, str]:
        monkeypatch.chdir(raiz)
        with patch("sys.argv", ["kata", "--init-config"]):
            with pytest.raises(SystemExit) as exc:
                cli.main()
        return exc.value.code, capsys.readouterr().out

    def test_escreve_o_config_e_ele_carrega(self, tmp_path, monkeypatch, capsys) -> None:
        (tmp_path / "go.mod").write_text("module x\n", encoding="utf-8")

        code, out = self._roda(tmp_path, monkeypatch, capsys)

        assert code == 0
        assert "projeto Go" in out
        assert load_verify_config(tmp_path).test == ["go", "test", "-count=1", "./..."]

    def test_nao_sobrescreve_config_existente(self, tmp_path, monkeypatch, capsys) -> None:
        (tmp_path / "go.mod").write_text("module x\n", encoding="utf-8")
        (tmp_path / ".kata").mkdir()
        (tmp_path / ".kata" / "config.yaml").write_text("meu: config\n", encoding="utf-8")

        code, out = self._roda(tmp_path, monkeypatch, capsys)

        assert code == 1
        assert "já existe" in out
        assert (tmp_path / ".kata" / "config.yaml").read_text(encoding="utf-8") == "meu: config\n"

    def test_config_quebrado_nao_impede_o_modo(self, tmp_path, monkeypatch, capsys) -> None:
        """Roda antes de load_verify_config: o config quebrado só gera a recusa."""
        (tmp_path / ".kata").mkdir()
        (tmp_path / ".kata" / "config.yaml").write_text("verify: [quebrado\n", encoding="utf-8")

        code, out = self._roda(tmp_path, monkeypatch, capsys)

        assert code == 1
        assert "já existe" in out

    def test_python_nao_escreve_nada(self, tmp_path, monkeypatch, capsys) -> None:
        (tmp_path / "pyproject.toml").write_text("[project]\n", encoding="utf-8")

        code, out = self._roda(tmp_path, monkeypatch, capsys)

        assert code == 0
        assert "defaults" in out
        assert not (tmp_path / ".kata").exists()

    def test_desconhecido_sai_1_sem_criar_kata(self, tmp_path, monkeypatch, capsys) -> None:
        code, out = self._roda(tmp_path, monkeypatch, capsys)

        assert code == 1
        assert "nenhum manifesto" in out
        assert not (tmp_path / ".kata").exists()
