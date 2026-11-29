"""Testes de kata.config — os comandos de verificação do projeto alvo.

Config quebrada tem de ser erro nomeado, nunca default silencioso: cair no
ruff calado faria o kata reportar sucesso de uma verificação que o projeto
nunca pediu.
"""

from __future__ import annotations

import json

import pytest

from kata.config import (
    DEFAULT_COVERAGE_PATTERN,
    DEFAULT_GATE,
    AdvisorConfig,
    ConfigError,
    VerifyConfig,
    config_path,
    load_advisor_config,
    load_verify_config,
)


def _escreve(tmp_path, conteudo: str, nome: str = "config.yaml"):
    kata = tmp_path / ".kata"
    kata.mkdir(exist_ok=True)
    (kata / nome).write_text(conteudo, encoding="utf-8")
    return tmp_path


class TestDefaults:
    """Sem arquivo, o comportamento anterior é reproduzido intacto."""

    def test_sem_arquivo_devolve_defaults(self, tmp_path) -> None:
        cfg = load_verify_config(cwd=tmp_path)
        assert cfg == VerifyConfig()
        assert cfg.lint is None and cfg.test is None and cfg.coverage is None
        assert cfg.gate is None
        assert cfg.coverage_pattern == DEFAULT_COVERAGE_PATTERN
        assert cfg.customizado is False

    def test_sem_arquivo_nao_ha_caminho(self, tmp_path) -> None:
        assert config_path(cwd=tmp_path) is None

    def test_arquivo_vazio_devolve_defaults(self, tmp_path) -> None:
        _escreve(tmp_path, "")
        assert load_verify_config(cwd=tmp_path) == VerifyConfig()

    def test_sem_secao_verify_devolve_defaults(self, tmp_path) -> None:
        _escreve(tmp_path, "advisor:\n  enabled: false\n")
        assert load_verify_config(cwd=tmp_path) == VerifyConfig()

    def test_gate_default_e_setenta(self) -> None:
        assert DEFAULT_GATE == 70.0


@pytest.mark.parametrize("profile", ["declared", "auto", "null"])
def test_perfil_invalido_ou_sem_comandos(tmp_path, profile: str) -> None:
    _escreve(tmp_path, f"verify:\n  profile: {profile}\n  gate: 80\n")
    with pytest.raises(ConfigError, match=r"verify\.profile"):
        load_verify_config(cwd=tmp_path)


def test_perfil_python_explicito_preserva_defaults(tmp_path) -> None:
    _escreve(tmp_path, "verify:\n  profile: python\n")
    assert load_verify_config(cwd=tmp_path) == VerifyConfig()


def test_test_files_sao_caminhos_exatos_e_nao_comandos(tmp_path) -> None:
    config = "verify:\n  test_files: ['checks/smoke api.sh', spec/soma.exs]\n"
    _escreve(tmp_path, config)
    cfg = load_verify_config(cwd=tmp_path)
    assert cfg.test_files == ("checks/smoke api.sh", "spec/soma.exs")
    assert not cfg.customizado
    _escreve(tmp_path, config + "  profile: declared\n")
    with pytest.raises(ConfigError, match="exige ao menos um comando"):
        load_verify_config(cwd=tmp_path)


@pytest.mark.parametrize(
    "valor", ['"check.sh"', "null", "[42]", "['']", "[/abs.sh]", "[../fora.sh]", "[a/../b]", "[a/]"]
)
def test_test_files_rejeita_caminhos_invalidos(tmp_path, valor: str) -> None:
    _escreve(tmp_path, f"verify:\n  test_files: {valor}\n")
    with pytest.raises(ConfigError, match=r"verify\.test_files"):
        load_verify_config(cwd=tmp_path)


class TestComandos:
    """Cada papel aceita string ou lista, e um papel omitido cai no default."""

    def test_string_e_dividida_como_o_shell(self, tmp_path) -> None:
        _escreve(tmp_path, "verify:\n  lint: npx eslint src tests\n")
        cfg = load_verify_config(cwd=tmp_path)
        assert cfg.lint == ["npx", "eslint", "src", "tests"]
        assert cfg.customizado is True

    def test_string_respeita_aspas(self, tmp_path) -> None:
        _escreve(tmp_path, "verify:\n  test: npm test -- --reporter 'dot compact'\n")
        cfg = load_verify_config(cwd=tmp_path)
        assert cfg.test == ["npm", "test", "--", "--reporter", "dot compact"]

    def test_aspas_nao_fechadas_vira_config_error(self, tmp_path) -> None:
        """K-09: aspas não fechadas ("npx eslint 'src) levantavam ValueError
        do shlex e escapavam do `except ConfigError` do main — traceback.
        Config ilegível é erro nomeado, nunca traceback."""
        _escreve(tmp_path, 'verify:\n  lint: "npx eslint \'src"\n')
        with pytest.raises(ConfigError, match="comando inválido"):
            load_verify_config(cwd=tmp_path)

    def test_lista_e_usada_como_veio(self, tmp_path) -> None:
        _escreve(tmp_path, 'verify:\n  test: ["go", "test", "./..."]\n')
        assert load_verify_config(cwd=tmp_path).test == ["go", "test", "./..."]

    def test_papel_omitido_continua_none(self, tmp_path) -> None:
        _escreve(tmp_path, "verify:\n  lint: go vet ./...\n")
        cfg = load_verify_config(cwd=tmp_path)
        assert cfg.lint == ["go", "vet", "./..."]
        assert cfg.test is None
        assert cfg.coverage is None

    def test_coverage_pattern_e_gate(self, tmp_path) -> None:
        _escreve(
            tmp_path,
            "verify:\n"
            "  coverage: npx vitest run --coverage\n"
            "  coverage_pattern: 'All files\\s+\\|\\s+([\\d.]+)'\n"
            "  gate: 85\n",
        )
        cfg = load_verify_config(cwd=tmp_path)
        assert cfg.coverage == ["npx", "vitest", "run", "--coverage"]
        assert cfg.coverage_pattern == r"All files\s+\|\s+([\d.]+)"
        assert cfg.gate == 85.0

    def test_json_e_aceito(self, tmp_path) -> None:
        _escreve(
            tmp_path,
            json.dumps({"verify": {"lint": ["cargo", "clippy"]}}),
            nome="config.json",
        )
        assert load_verify_config(cwd=tmp_path).lint == ["cargo", "clippy"]

    def test_yml_tambem_e_encontrado(self, tmp_path) -> None:
        _escreve(tmp_path, "verify:\n  lint: shellcheck src\n", nome="config.yml")
        assert load_verify_config(cwd=tmp_path).lint == ["shellcheck", "src"]

    def test_config_path_aponta_o_arquivo(self, tmp_path) -> None:
        _escreve(tmp_path, "verify: {}\n")
        caminho = config_path(cwd=tmp_path)
        assert caminho is not None and caminho.name == "config.yaml"


class TestErros:
    """Config presente porém inválida aborta com mensagem, e não vira default."""

    def test_comando_vazio_em_string(self, tmp_path) -> None:
        _escreve(tmp_path, "verify:\n  lint: ''\n")
        with pytest.raises(ConfigError, match="lint: comando vazio"):
            load_verify_config(cwd=tmp_path)

    def test_comando_vazio_em_lista(self, tmp_path) -> None:
        _escreve(tmp_path, "verify:\n  test: []\n")
        with pytest.raises(ConfigError, match="test: comando vazio"):
            load_verify_config(cwd=tmp_path)

    def test_lista_com_nao_string(self, tmp_path) -> None:
        _escreve(tmp_path, "verify:\n  test: [pytest, 3]\n")
        with pytest.raises(ConfigError, match="só strings"):
            load_verify_config(cwd=tmp_path)

    def test_tipo_errado_no_comando(self, tmp_path) -> None:
        _escreve(tmp_path, "verify:\n  lint: {cmd: x}\n")
        with pytest.raises(ConfigError, match="esperava string ou lista"):
            load_verify_config(cwd=tmp_path)

    def test_topo_nao_e_mapa(self, tmp_path) -> None:
        _escreve(tmp_path, "- um\n- dois\n")
        with pytest.raises(ConfigError, match="esperava um mapa no topo"):
            load_verify_config(cwd=tmp_path)

    def test_verify_nao_e_mapa(self, tmp_path) -> None:
        _escreve(tmp_path, "verify: [1, 2]\n")
        with pytest.raises(ConfigError, match="`verify` deve ser um mapa"):
            load_verify_config(cwd=tmp_path)

    @pytest.mark.parametrize("valor", ["false", "[]", "''"])
    def test_verify_tipo_vazio_nao_cai_em_default(self, tmp_path, valor) -> None:
        _escreve(tmp_path, f"verify: {valor}\n")
        with pytest.raises(ConfigError, match="`verify` deve ser um mapa"):
            load_verify_config(cwd=tmp_path)

    def test_gate_nao_numerico(self, tmp_path) -> None:
        _escreve(tmp_path, "verify:\n  gate: muito\n")
        with pytest.raises(ConfigError, match="`verify.gate` deve ser número"):
            load_verify_config(cwd=tmp_path)

    @pytest.mark.parametrize("gate", [-1, 101])
    def test_gate_fora_do_intervalo_reprova(self, tmp_path, gate) -> None:
        _escreve(tmp_path, f"verify:\n  gate: {gate}\n")
        with pytest.raises(ConfigError, match="entre 0 e 100"):
            load_verify_config(cwd=tmp_path)

    def test_gate_nan_reprova(self, tmp_path) -> None:
        """NaN passa da checagem de tipo (é float) e cai na de finitude —
        mensagem própria, não o match alternativo que aceitaria o erro errado
        (R10-28)."""
        _escreve(tmp_path, "verify:\n  gate: .nan\n")
        with pytest.raises(ConfigError, match="entre 0 e 100"):
            load_verify_config(cwd=tmp_path)

    def test_pattern_nao_string(self, tmp_path) -> None:
        _escreve(tmp_path, "verify:\n  coverage_pattern: 42\n")
        with pytest.raises(ConfigError, match="coverage_pattern` deve ser string"):
            load_verify_config(cwd=tmp_path)

    def test_pattern_invalido_reprova_no_carregamento(self, tmp_path) -> None:
        _escreve(tmp_path, "verify:\n  coverage_pattern: '['\n")
        with pytest.raises(ConfigError, match="coverage_pattern.*inválido"):
            load_verify_config(cwd=tmp_path)

    def test_pattern_sem_grupo_de_captura_reprova_no_carregamento(self, tmp_path) -> None:
        """R10-1: regex válida sem grupo casaria sem conseguir medir — erro
        nomeado no carregamento, não crash em tempo de verificação."""
        _escreve(tmp_path, "verify:\n  coverage_pattern: 'coverage:\\s+\\d+%'\n")
        with pytest.raises(ConfigError, match="grupo de captura"):
            load_verify_config(cwd=tmp_path)

    def test_verify_nulo_e_tratado_como_secao_ausente(self, tmp_path) -> None:
        """`verify:` (YAML null) é ausência explícita, não config quebrada —
        cai nos defaults como sem arquivo (R10-31). false/[]/'' reprovam
        porque são valores, não ausência."""
        _escreve(tmp_path, "verify:\n")
        cfg = load_verify_config(cwd=tmp_path)
        assert cfg.coverage_pattern == DEFAULT_COVERAGE_PATTERN
        assert cfg.gate is None
        assert cfg.customizado is False

    def test_yaml_ilegivel(self, tmp_path) -> None:
        _escreve(tmp_path, "verify:\n  lint: [nao\n    fecha\n")
        with pytest.raises(ConfigError, match="não foi possível ler"):
            load_verify_config(cwd=tmp_path)

    def test_json_ilegivel(self, tmp_path) -> None:
        _escreve(tmp_path, "{nao é json}", nome="config.json")
        with pytest.raises(ConfigError, match="não foi possível ler"):
            load_verify_config(cwd=tmp_path)


class TestSemPyYAML:
    """Sem PyYAML o kata cai em JSON, como já faz para os arquivos de tarefa."""

    def test_yaml_lido_como_json_quando_falta_pyyaml(self, tmp_path, monkeypatch) -> None:
        monkeypatch.setattr("kata.config._HAS_YAML", False)
        _escreve(tmp_path, json.dumps({"verify": {"lint": "go vet ./..."}}))
        assert load_verify_config(cwd=tmp_path).lint == ["go", "vet", "./..."]


class TestAdvisorConfig:
    """Testes de configuração do subagente advisor em .kata/config.yaml."""

    def test_sem_arquivo_devolve_defaults(self, tmp_path) -> None:
        cfg = load_advisor_config(cwd=tmp_path)
        assert cfg == AdvisorConfig()
        assert cfg.enabled is True
        assert cfg.model is None
        assert cfg.effort is None
        assert cfg.skip_trivial is True

    def test_sem_secao_advisor_devolve_defaults(self, tmp_path) -> None:
        _escreve(tmp_path, "verify:\n  gate: 80\n")
        cfg = load_advisor_config(cwd=tmp_path)
        assert cfg == AdvisorConfig()

    def test_advisor_completo_declarado(self, tmp_path) -> None:
        _escreve(
            tmp_path,
            "advisor:\n"
            "  enabled: true\n"
            "  model: anthropic/claude-opus-4#high\n"
            "  effort: high\n"
            "  skip_trivial: false\n",
        )
        cfg = load_advisor_config(cwd=tmp_path)
        assert cfg.enabled is True
        assert cfg.model == "anthropic/claude-opus-4#high"
        assert cfg.effort == "high"
        assert cfg.skip_trivial is False

    def test_advisor_enabled_strings_auto_always_never(self, tmp_path) -> None:
        _escreve(tmp_path, "advisor:\n  enabled: auto\n")
        assert load_advisor_config(cwd=tmp_path).enabled is True

        _escreve(tmp_path, "advisor:\n  enabled: never\n")
        assert load_advisor_config(cwd=tmp_path).enabled is False

    def test_advisor_nao_mapa_vira_config_error(self, tmp_path) -> None:
        _escreve(tmp_path, "advisor: 'simples string'\n")
        with pytest.raises(ConfigError, match="`advisor` deve ser um mapa"):
            load_advisor_config(cwd=tmp_path)

    def test_advisor_enabled_invalido_vira_config_error(self, tmp_path) -> None:
        _escreve(tmp_path, "advisor:\n  enabled: 123\n")
        with pytest.raises(ConfigError, match="`advisor.enabled` deve ser booleano"):
            load_advisor_config(cwd=tmp_path)

    def test_advisor_model_invalido_vira_config_error(self, tmp_path) -> None:
        _escreve(tmp_path, "advisor:\n  model: 999\n")
        with pytest.raises(ConfigError, match="`advisor.model` deve ser string"):
            load_advisor_config(cwd=tmp_path)

    def test_advisor_effort_invalido_vira_config_error(self, tmp_path) -> None:
        _escreve(tmp_path, "advisor:\n  effort: [lista]\n")
        with pytest.raises(ConfigError, match="`advisor.effort` deve ser string"):
            load_advisor_config(cwd=tmp_path)

    def test_advisor_skip_trivial_invalido_vira_config_error(self, tmp_path) -> None:
        _escreve(tmp_path, "advisor:\n  skip_trivial: 'nao'\n")
        with pytest.raises(ConfigError, match="`advisor.skip_trivial` deve ser booleano"):
            load_advisor_config(cwd=tmp_path)


class TestTypecheck:
    """O papel de tipos não tem default — e não pode sumir em silêncio.

    S1: antes deste papel, `verify.typecheck` era lido, descartado e o VERIFY
    aprovava sem nunca ter rodado o typechecker. O projeto achava que tinha um
    gate de tipos; o arquivo de tarefa dizia "aprovado".
    """

    def test_typecheck_declarado(self, tmp_path) -> None:
        _escreve(tmp_path, "verify:\n  typecheck: npx tsc --noEmit\n")
        cfg = load_verify_config(cwd=tmp_path)
        assert cfg.typecheck == ["npx", "tsc", "--noEmit"]
        # Declarar um papel não declara os outros: lint continua no default.
        assert cfg.lint is None

    def test_typecheck_omitido_nao_tem_default(self, tmp_path) -> None:
        """Não existe verificador de tipos universal: omitido, não roda."""
        _escreve(tmp_path, "verify:\n  lint: go vet ./...\n")
        assert load_verify_config(cwd=tmp_path).typecheck is None

    def test_chave_desconhecida_vira_config_error(self, tmp_path) -> None:
        _escreve(tmp_path, "verify:\n  typechek: npx tsc --noEmit\n")
        with pytest.raises(ConfigError, match="desconhecida"):
            load_verify_config(cwd=tmp_path)

    def test_lista_de_papeis_conhecidos_aparece_no_erro(self, tmp_path) -> None:
        _escreve(tmp_path, "verify:\n  format: cargo fmt --check\n")
        with pytest.raises(ConfigError, match="typecheck"):
            load_verify_config(cwd=tmp_path)


class TestSemShell:
    """O comando roda sem shell: operador solto é erro, não encadeamento.

    S2: `npm run check && npm run test:db` chegava ao npm como seis argumentos
    e o npm os repassava ao script — exit 0 com o tier 2 nunca executado. O
    verde escondia a metade, e o JUDGE reexecutava o mesmo comando quebrado.
    """

    @pytest.mark.parametrize("operador", ["&&", "||", "|", ";", ">", ">>", "<", "<<"])
    def test_operador_solto_reprova(self, tmp_path, operador: str) -> None:
        _escreve(tmp_path, f'verify:\n  test: "npm run check {operador} npm run test:db"\n')
        with pytest.raises(ConfigError, match="não é interpretado"):
            load_verify_config(cwd=tmp_path)

    def test_operador_em_lista_tambem_reprova(self, tmp_path) -> None:
        _escreve(tmp_path, 'verify:\n  test: ["npm", "run", "check", "&&", "npm", "test"]\n')
        with pytest.raises(ConfigError, match="não é interpretado"):
            load_verify_config(cwd=tmp_path)

    def test_shell_explicito_e_aceito(self, tmp_path) -> None:
        """Quem interpreta o `&&` é o bash, não o kata — e isso é explícito."""
        _escreve(tmp_path, 'verify:\n  test: bash -c "npm run check && npm run test:db"\n')
        cfg = load_verify_config(cwd=tmp_path)
        assert cfg.test == ["bash", "-c", "npm run check && npm run test:db"]


class TestTopoDesconhecido:
    """A1 da revisão estrutural: o nível de cima do config também é fechado.

    `veirfy:` (typo) caía em `dados.get("verify") → None` e o projeto rodava
    nos defaults Python com `customizado=False`, sem aviso. O erro de chave
    desconhecida dentro de `verify` tornava isso mais provável: a correção
    intuitiva de quem o lê é mover a chave para fora.
    """

    def test_typo_no_topo_reprova(self, tmp_path) -> None:
        _escreve(tmp_path, 'veirfy:\n  lint: "npx eslint src"\n')
        with pytest.raises(ConfigError, match="desconhecida.*no topo"):
            load_verify_config(cwd=tmp_path)

    def test_chave_movida_para_fora_de_verify_reprova(self, tmp_path) -> None:
        """O caminho que o erro de 2026-10-28 sugeria: mover a chave para o
        topo calava o erro e descartava o comando."""
        _escreve(tmp_path, "verify:\n  gate: 38\ntypecheck: npx tsc --noEmit\n")
        with pytest.raises(ConfigError, match="topo: typecheck"):
            load_verify_config(cwd=tmp_path)

    def test_erro_lista_as_chaves_conhecidas(self, tmp_path) -> None:
        _escreve(tmp_path, "config:\n  x: 1\n")
        with pytest.raises(ConfigError, match="conhecidas: advisor, verify"):
            load_verify_config(cwd=tmp_path)

    def test_config_so_com_advisor_continua_valido(self, tmp_path) -> None:
        """Fechar o topo não pode quebrar quem só configura o advisor: sem
        `verify`, os defaults Python continuam valendo (comportamento
        anterior preservado)."""
        _escreve(tmp_path, "advisor:\n  enabled: false\n  effort: high\n")
        assert load_verify_config(cwd=tmp_path) == VerifyConfig()
        assert load_advisor_config(cwd=tmp_path).enabled is False

    def test_verify_e_advisor_juntos_carregam(self, tmp_path) -> None:
        _escreve(
            tmp_path,
            "verify:\n  gate: 38\nadvisor:\n  model: anthropic/claude-opus-4\n",
        )
        assert load_verify_config(cwd=tmp_path).gate == 38.0
        assert load_advisor_config(cwd=tmp_path).model == "anthropic/claude-opus-4"

    def test_typo_dentro_de_advisor_reprova(self, tmp_path) -> None:
        """TWIN CHECK da mesma task: `enabld: false` era engolido e o advisor
        continuava ligado — a revisão semântica que o usuário desligou seguia
        rodando, e a que ele configurou com typo no `model` caía no default."""
        _escreve(tmp_path, "advisor:\n  enabld: false\n")
        with pytest.raises(ConfigError, match="desconhecida.*advisor"):
            load_advisor_config(cwd=tmp_path)

    def test_advisor_valido_continua_carregando(self, tmp_path) -> None:
        _escreve(tmp_path, "advisor:\n  enabled: false\n  effort: max\n")
        cfg2 = load_advisor_config(cwd=tmp_path)
        assert cfg2.enabled is False
        assert cfg2.effort == "max"


class TestCoverageRunsTests:
    """R13-3: `verify.coverage_runs_tests` — uma fonte só para `tests_pass`."""

    def test_lido_como_bool(self, tmp_path) -> None:
        _escreve(tmp_path, "verify:\n  coverage: npm run cov\n  coverage_runs_tests: true\n")
        assert load_verify_config(cwd=tmp_path).coverage_runs_tests is True

    def test_default_e_falso(self, tmp_path) -> None:
        _escreve(tmp_path, "verify:\n  coverage: npm run cov\n")
        assert load_verify_config(cwd=tmp_path).coverage_runs_tests is False

    def test_com_test_declarado_e_erro(self, tmp_path) -> None:
        _escreve(
            tmp_path,
            "verify:\n  test: npm test\n  coverage: npm run cov\n  coverage_runs_tests: true\n",
        )
        with pytest.raises(ConfigError, match="dispensa `verify.test`"):
            load_verify_config(cwd=tmp_path)

    def test_sem_coverage_e_erro(self, tmp_path) -> None:
        _escreve(tmp_path, "verify:\n  lint: npx eslint\n  coverage_runs_tests: true\n")
        with pytest.raises(ConfigError, match="exige `verify.coverage`"):
            load_verify_config(cwd=tmp_path)

    def test_nao_bool_e_erro(self, tmp_path) -> None:
        _escreve(tmp_path, "verify:\n  coverage: npm run cov\n  coverage_runs_tests: 'sim'\n")
        with pytest.raises(ConfigError, match="true ou false"):
            load_verify_config(cwd=tmp_path)
