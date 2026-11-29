"""Os arquivos dos frontends são gerados, e não editados à mão.

Antes disto, uma fase existia em duas cópias mantidas por disciplina manual.
A disciplina falhou: as cópias acumularam 395 linhas divergentes, e parte
delas era melhoria aplicada num lado e esquecida no outro — a fase ARTIFACT
tinha uma seção "Ferramentas" só no Claude Code, o orquestrador do OpenCode
nunca recebeu a numeração corrigida nem o `base_commit`.

O teste que faltava é este: gerar de novo e comparar. Sem ele, editar
`opencode/` ou `claude-code/` à mão volta a ser possível, e a divergência
volta a ser silenciosa.
"""

from __future__ import annotations

import re
import sys
import tomllib
from pathlib import Path
from unittest.mock import patch

import pytest
import yaml

from kata.skills import DOMAIN_SKILLS, OPTIONAL_PHASES, ORCHESTRATOR_SKILL, PHASE_SKILLS

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))

from build_skills import (  # noqa: E402 - depende do sys.path acima
    CAPABILITIES,
    FRONTENDS,
    REQUIRED_IDENTITY,
    REQUIRED_ROLES,
    _destino,
    _fontes,
    build,
    render,
    validate_frontends,
)


def test_gerados_estao_em_dia() -> None:
    """`make build-skills` não tem pendência. É o guarda contra o drift."""
    divergentes = build(check=True)
    assert divergentes == 0, (
        "arquivos de frontend divergem de phases/. "
        "Edite phases/ e rode `make build-skills` — não edite os gerados à mão."
    )


def test_build_denuncia_gerado_orfeo_no_check(tmp_path, monkeypatch) -> None:
    """K-24: gerado sem fonte em phases/ é denunciado no --check e removido
    no build — o --check só comparava o que existe, então uma skill morta
    passava e o instalador a linkava."""
    import build_skills as bs

    monkeypatch.setattr(bs, "REPO", tmp_path)
    fonte = tmp_path / "phases"
    fonte.mkdir()
    (fonte / "kata-fit.md").write_text("fonte\n", encoding="utf-8")
    monkeypatch.setattr(bs, "FONTE", fonte)
    dominios = tmp_path / "domains"
    dominios.mkdir()
    monkeypatch.setattr(bs, "DOMINIOS", dominios)
    for frontend in FRONTENDS:
        dest = tmp_path / bs.FRONTENDS[frontend]["fase"].format(slug="kata-fit")
        dest.parent.mkdir(parents=True)
        dest.write_text("gerado\n", encoding="utf-8")
        # Órfão: diretório de skill sem fonte
        orfao = tmp_path / bs.FRONTENDS[frontend]["fase"].format(slug="kata-morto")
        orfao.parent.mkdir(parents=True)
        orfao.write_text("orfao\n", encoding="utf-8")

    divergentes = bs.build(check=True)
    assert divergentes > 0, "órfão deveria ser denunciado no --check"

    bs.build(check=False)
    for frontend in FRONTENDS:
        orfao = tmp_path / bs.FRONTENDS[frontend]["fase"].format(slug="kata-morto")
        assert not orfao.exists(), "órfão deveria ter sido removido pelo build"


@pytest.mark.parametrize("frontend", sorted(FRONTENDS))
def test_todo_destino_existe(frontend: str) -> None:
    for caminho in _fontes():
        destino = _destino(caminho.stem, frontend)
        assert destino.is_file(), f"{destino} não foi gerado"


class TestEspelhoDeSubagente:
    """O `kata-advisor` sai de uma fonte (`agents/`) para cada host que o tem.

    Antes `opencode/agents/` era escrito à mão e só espelhado; um segundo host
    repetiria o corpo e reabriria a deriva que `phases/` existe para fechar. O
    espelho no wheel continua obrigatório: sem ele, `kata --install` entregava
    uma fase JUDGE que manda chamar o `kata-advisor` onde ele não existe.
    """

    def _prepara(self, tmp_path, monkeypatch):
        import build_skills as bs

        monkeypatch.setattr(bs, "REPO", tmp_path)
        fonte = tmp_path / "phases"
        fonte.mkdir()
        (fonte / "kata-fit.md").write_text("fonte\n", encoding="utf-8")
        monkeypatch.setattr(bs, "FONTE", fonte)
        dominios = tmp_path / "domains"
        dominios.mkdir()
        monkeypatch.setattr(bs, "DOMINIOS", dominios)
        agentes = tmp_path / "agents"
        agentes.mkdir()
        return bs, agentes

    def test_gera_um_advisor_por_host_e_o_espelho(self, tmp_path, monkeypatch) -> None:
        bs, agentes = self._prepara(tmp_path, monkeypatch)
        (agentes / "kata-advisor.md").write_text("# revisor\n", encoding="utf-8")

        bs.build(check=False)

        for host in ("opencode", "claude-code", "antigravity"):
            for raiz in (tmp_path, tmp_path / "src/kata/assets"):
                gerado = (raiz / host / "agents/kata-advisor.md").read_text(encoding="utf-8")
                assert gerado.startswith("---\n"), host
                assert gerado.endswith("# revisor\n"), host
        for raiz in (tmp_path, tmp_path / "src/kata/assets"):
            codex = tomllib.loads((raiz / "codex/agents/kata-advisor.toml").read_text("utf-8"))
            assert codex["developer_instructions"] == "# revisor\n"
        for host in ("pi", "tau"):
            assert not (tmp_path / host / "agents").exists(), host

    def test_divergencia_do_gerado_reprova_no_check(self, tmp_path, monkeypatch) -> None:
        bs, agentes = self._prepara(tmp_path, monkeypatch)
        (agentes / "kata-advisor.md").write_text("# novo\n", encoding="utf-8")
        bs.build(check=False)
        espelho = tmp_path / "src/kata/assets/claude-code/agents/kata-advisor.md"
        espelho.write_text("velho\n", encoding="utf-8")

        assert bs.build(check=True) > 0

    def test_subagente_sem_fonte_e_orfao(self, tmp_path, monkeypatch) -> None:
        bs, _agentes = self._prepara(tmp_path, monkeypatch)
        espelho = tmp_path / "src/kata/assets/opencode/agents/kata-velho.md"
        espelho.parent.mkdir(parents=True)
        espelho.write_text("orfao\n", encoding="utf-8")

        assert bs.build(check=True) > 0, "órfão deveria ser denunciado no --check"

        bs.build(check=False)
        assert not espelho.exists(), "órfão deveria ter sido removido pelo build"


class TestAdvisorDoClaudeCode:
    """O `kata-advisor` do Claude Code: só leitura, sem modelo, gatilho estreito."""

    @staticmethod
    def _frontmatter() -> dict:
        texto = (REPO / "claude-code/agents/kata-advisor.md").read_text(encoding="utf-8")
        return yaml.safe_load(texto.split("---\n")[1])

    def test_so_ferramentas_de_leitura(self) -> None:
        ferramentas = {f.strip() for f in self._frontmatter()["tools"].split(",")}
        assert ferramentas <= {"Read", "Grep", "Glob"}, ferramentas

    def test_nao_fixa_modelo(self) -> None:
        """1b58e09: o Estágio 2 não exige modelo; `advisor.model` vai na chamada."""
        assert "model" not in self._frontmatter()

    def test_descricao_nao_disputa_revisao_generica(self) -> None:
        """O host delega pela descrição: tem de amarrar o subagente ao JUDGE."""
        descricao = self._frontmatter()["description"]
        assert "kata-judge" in descricao
        assert "não use para revisão de código genérica" in descricao

    def test_corpo_identico_ao_do_opencode(self) -> None:
        corpos = {
            host: (REPO / f"{host}/agents/kata-advisor.md")
            .read_text(encoding="utf-8")
            .split("-->\n", 1)[1]
            for host in ("opencode", "claude-code")
        }
        assert corpos["opencode"] == corpos["claude-code"]


def test_capacidade_de_revisor_casa_com_os_subagentes_do_doctor() -> None:
    """O builder e o runtime não se importam: este teste os mantém de acordo.

    Host com `subagent_reviewer` recebe uma fase JUDGE que manda chamar o
    `kata-advisor`; o `--doctor` e o `--install` só cuidam dele onde
    `Frontend.subagentes` o lista. Divergir é instruir um host a chamar um
    subagente que ninguém instala — ou instalar um que nenhuma fase chama.
    """
    from kata.skills import FRONTENDS as FRONTENDS_RUNTIME

    com_capacidade = {n for n, s in FRONTENDS.items() if "subagent_reviewer" in s["capabilities"]}
    com_subagente = {
        f.nome
        for f in FRONTENDS_RUNTIME
        if any(s.startswith("kata-advisor.") for s in f.subagentes)
    }
    assert com_capacidade == com_subagente


def test_capacidade_sem_advisor_e_erro_de_build() -> None:
    spec = {**FRONTENDS["pi"], "capabilities": {"chat_ask", "subagent_reviewer"}}
    with patch.dict(FRONTENDS, {"pi": spec}):
        with pytest.raises(ValueError, match="andam juntos"):
            validate_frontends()


def test_uma_fonte_por_skill_instalavel() -> None:
    """Toda skill instalada tem fonte, e toda fonte vira skill instalada.

    Um diretório em `claude-code/skills/` sem fonte correspondente é um
    arquivo órfão que o instalador vai linkar e que ninguém mais atualiza.
    """
    fontes = {c.stem for c in _fontes()}
    for frontend, spec in FRONTENDS.items():
        raiz = REPO / spec["fase"].split("{slug}")[0]
        instaladas = {p.name for p in raiz.iterdir() if p.is_dir()}
        # As fases sempre viram diretório instalável. O orquestrador só no
        # Claude Code, onde ele também é uma skill; no OpenCode é um agente.
        esperadas = fontes - {"kata"}
        assert not instaladas - fontes, (
            f"{frontend}: skill sem fonte em phases/: {sorted(instaladas - fontes)}"
        )
        assert not esperadas - instaladas, (
            f"{frontend}: fonte sem skill gerada: {sorted(esperadas - instaladas)}"
        )


class TestTemplate:
    """A linguagem de template é mínima, mas erra alto quando erra."""

    def test_variavel_desconhecida_e_erro(self) -> None:
        """Variável com typo tem de estourar, não virar texto literal.

        `{{BSAH}}` sobrevivendo no output seria uma instrução quebrada
        entregue ao modelo, e ninguém veria.
        """
        with pytest.raises(ValueError, match="variável não declarada"):
            render("use {{BSAH}} aqui", "opencode")

    def test_frontend_desconhecido_em_bloco_e_erro(self) -> None:
        with pytest.raises(ValueError, match="frontend desconhecido"):
            render("<!--only:cursor-->\nx\n<!--/only-->\n", "opencode")

    def test_bloco_do_frontend_fica_e_o_outro_some(self) -> None:
        fonte = (
            "comum\n"
            "<!--only:opencode-->\nsó oc\n<!--/only-->\n"
            "<!--only:claude-code-->\nsó cc\n<!--/only-->\n"
        )
        assert render(fonte, "opencode") == "comum\nsó oc\n"
        assert render(fonte, "claude-code") == "comum\nsó cc\n"

    def test_bloco_aceita_mais_de_um_frontend(self) -> None:
        fonte = "<!--only:opencode, claude-code-->\nnos dois\n<!--/only-->\n"
        assert render(fonte, "opencode") == "nos dois\n"
        assert render(fonte, "claude-code") == "nos dois\n"

    def test_variaveis_sao_substituidas(self) -> None:
        assert render("rode {{RUN}}", "opencode") == "rode `bash`"
        assert render("rode {{RUN}}", "claude-code") == "rode `Bash`"

    def test_marcador_aberto_sem_fechamento_e_erro_de_build(self) -> None:
        """R10-3: `<!--only:...-->` sem `<!--/only-->` era texto literal na
        skill instalada, e o --check comparava gerado contra gerado — passando
        com o arquivo corrompido. Mesmo contrato de variável não declarada:
        erro de build, nunca literal."""
        fonte = "# titulo\n<!--only:opencode-->\nconteudo\n"
        with pytest.raises(ValueError, match="sem fechamento"):
            render(fonte, "opencode", "teste.md")
        with pytest.raises(ValueError, match="sem fechamento"):
            render(fonte, "claude-code", "teste.md")

    def test_marcador_sem_nomes_e_erro_de_build(self) -> None:
        """K-24: `<!--if:-->` com lista vazia passava no balanceamento (a
        contagem casa a substring `<!--if:`) e vazava literalmente para o
        gerado. Marcador sem nomes não tem significado — é typo, não
        conteúdo condicional."""
        fonte = "# titulo\n<!--if:-->\nconteudo\n<!--/if-->\n"
        with pytest.raises(ValueError, match="sem nomes"):
            render(fonte, "opencode", "teste.md")
        with pytest.raises(ValueError, match="sem nomes"):
            render(fonte, "claude-code", "teste.md")


def test_kata_agile_nao_disputa_o_gatilho_do_orquestrador() -> None:
    """A descrição é a superfície de seleção: quem escolhe a skill é o host.

    As 14 skills anteriores são escopadas por fase ("quando o agente @kata
    estiver na fase X") e não concorrem na porta de entrada. `kata-agile` é
    orquestrador alternativo e, anunciado como "use quando a tarefa é
    pequena", desviava da `@kata` uma tarefa grande sem o usuário escolher —
    e o gatilho de escalonamento só roda depois de a skill já ter sido
    escolhida.
    """
    fonte = (REPO / "phases" / "kata-agile.md").read_text(encoding="utf-8")
    frontmatter = fonte.split("---")[1]
    assert "pelo nome" in frontmatter, "a seleção tem de ser explícita"
    assert "ciclo completo `kata`" in frontmatter, "a descrição deve indicar o ciclo padrão"
    assert "Use quando a tarefa é pequena" not in frontmatter, (
        "a descrição voltou a anunciar gatilho genérico — é o @kata que decide a rota"
    )


@pytest.mark.parametrize(
    ("frontend", "invocacao"),
    [
        ("pi", "/skill:kata"),
        ("tau", "/skill:kata"),
        ("codex", "$kata"),
        ("antigravity", "/kata"),
    ],
)
def test_frontend_chat_distribui_skills_com_frontmatter_portavel(
    frontend: str, invocacao: str
) -> None:
    raiz = REPO / frontend / "skills"
    nomes = {ORCHESTRATOR_SKILL, *PHASE_SKILLS, *DOMAIN_SKILLS, *OPTIONAL_PHASES}
    assert {path.name for path in raiz.iterdir()} == nomes
    for nome in nomes:
        texto = (raiz / nome / "SKILL.md").read_text(encoding="utf-8")
        assert texto.startswith("---\n")
        metadata = yaml.safe_load(texto.split("---\n", 2)[1])
        assert metadata["name"] == nome
        assert 0 < len(metadata["description"]) <= 1024
        assert "AskUserQuestion" not in texto
    kata = (raiz / "kata" / "SKILL.md").read_text(encoding="utf-8")
    assert f"kata --doctor {frontend}" in kata
    assert f"{invocacao} --check-only" in kata
    if frontend == "codex":
        assert "$kata-agile" in kata
        assert "/skill:kata" not in kata
        assert "`exec_command`" in kata
        assert "`apply_patch`" in kata
    assert "índice de skills" in kata
    assert "encerre o turno" in kata


class TestFontes:
    """Invariantes das fontes em phases/."""

    def test_nenhum_marcador_sobra_no_gerado(self) -> None:
        """Marcador vazado vira `<!--if:...-->` visível na skill instalada."""
        for caminho in _fontes():
            for frontend in FRONTENDS:
                saida = render(caminho.read_text(encoding="utf-8"), frontend, str(caminho))
                for marcador in ("<!--only", "<!--if", "<!--ifnot", "<!--/"):
                    assert marcador not in saida, f"{caminho.stem}/{frontend}: {marcador}"
                assert "{{" not in saida, f"{caminho.stem}/{frontend}: variável não resolvida"

    @pytest.mark.parametrize("marcador", ["only", "if", "ifnot"])
    def test_blocos_estao_balanceados(self, marcador: str) -> None:
        abre = re.compile(rf"<!--{marcador}:")
        fecha = re.compile(rf"<!--/{marcador}-->")
        for caminho in _fontes():
            texto = caminho.read_text(encoding="utf-8")
            assert len(abre.findall(texto)) == len(fecha.findall(texto)), (
                f"{caminho.name}: <!--{marcador}:--> e <!--/{marcador}--> em número diferente"
            )

    def test_a_rota_question_nao_virou_nome_de_ferramenta(self) -> None:
        """`route: question` é valor de schema, igual nos dois frontends.

        A primeira derivação automática trocou a *rota* `question` pelo nome
        da *ferramenta* de perguntar, e o Claude Code passou a instruir
        `route: AskUserQuestion` — um valor que o CLI não reconhece.
        """
        enum = "code-loop | plan-first | question | research | inference"
        for caminho in _fontes():
            for frontend in FRONTENDS:
                saida = render(caminho.read_text(encoding="utf-8"), frontend, str(caminho))
                if "plan-first" not in saida:
                    continue
                assert enum in saida, (
                    f"{caminho.stem}/{frontend}: a lista de rotas foi corrompida — "
                    "`question` ali é valor de schema, não nome de ferramenta"
                )

    @pytest.mark.parametrize("frontend", sorted(FRONTENDS))
    def test_nenhuma_rota_virou_nome_de_ferramenta(self, frontend: str) -> None:
        proibidos = ("route: AskUserQuestion", "rota `AskUserQuestion`", "Se for `AskUserQuestion`")
        for caminho in _fontes():
            saida = render(caminho.read_text(encoding="utf-8"), frontend, str(caminho))
            for proibido in proibidos:
                assert proibido not in saida, f"{caminho.stem}/{frontend}: {proibido!r}"


class TestContratoDeFrontend:
    """Um frontend é definido por como ele chama cada papel do ciclo.

    Papéis, e não nomes de ferramenta: `RUN` é "executar um comando", não
    "bash". Enquanto a variável se chamava `BASH`, o contrato parecia
    amarrado a um shell específico — e o ponto do kata ser agnóstico é
    justamente não estar.
    """

    def test_frontends_declarados_satisfazem_o_contrato(self) -> None:
        validate_frontends()

    @pytest.mark.parametrize("frontend", sorted(FRONTENDS))
    def test_todo_papel_do_contrato_esta_declarado(self, frontend: str) -> None:
        assert set(FRONTENDS[frontend]["roles"]) == set(REQUIRED_ROLES)
        assert set(FRONTENDS[frontend]["identity"]) == set(REQUIRED_IDENTITY)

    def test_papel_faltando_e_erro(self) -> None:
        """Sem isto, a definição incompleta parece funcional até a fase que
        usa aquele papel ser renderizada."""
        with patch.dict(
            FRONTENDS["opencode"],
            {"roles": {k: v for k, v in FRONTENDS["opencode"]["roles"].items() if k != "SEARCH"}},
        ):
            with pytest.raises(ValueError, match="papéis não declarados.*SEARCH"):
                validate_frontends()

    def test_papel_fora_do_contrato_e_erro(self) -> None:
        with patch.dict(
            FRONTENDS["opencode"],
            {"roles": {**FRONTENDS["opencode"]["roles"], "TELEPATIA": "`mente`"}},
        ):
            with pytest.raises(ValueError, match="papéis fora do contrato.*TELEPATIA"):
                validate_frontends()

    def test_capacidade_desconhecida_e_erro(self) -> None:
        with patch.dict(FRONTENDS["opencode"], {"capabilities": {"voa"}}):
            with pytest.raises(ValueError, match="capacidades desconhecidas.*voa"):
                validate_frontends()

    def test_todo_papel_e_usado_por_alguma_fonte(self) -> None:
        """Papel que nenhuma fase usa é contrato cobrado à toa de quem for
        implementar um frontend novo."""
        texto = "".join(c.read_text(encoding="utf-8") for c in _fontes())
        nao_usados = sorted(p for p in REQUIRED_ROLES if f"{{{{{p}}}}}" not in texto)
        assert not nao_usados, f"papéis exigidos mas nunca usados: {nao_usados}"


class TestBlocosPorCapacidade:
    """O conteúdo condicional depende do que o host sabe fazer, não do nome dele."""

    def test_if_entra_so_com_a_capacidade(self) -> None:
        fonte = "<!--if:closed_choice_ask-->\nfechada\n<!--/if-->\n"
        assert render(fonte, "claude-code") == "fechada\n"
        assert render(fonte, "opencode") == ""

    def test_ifnot_e_o_complemento(self) -> None:
        fonte = "<!--ifnot:closed_choice_ask-->\naberta\n<!--/ifnot-->\n"
        assert render(fonte, "opencode") == "aberta\n"
        assert render(fonte, "claude-code") == ""

    def test_capacidade_com_typo_e_erro_e_nao_bloco_sumido(self) -> None:
        """Um typo aqui apagaria o bloco dos dois frontends em silêncio."""
        with pytest.raises(ValueError, match="capacidade desconhecida"):
            render("<!--if:closed_choise_ask-->\nx\n<!--/if-->\n", "opencode")

    def test_a_maioria_do_condicional_e_capacidade_e_nao_identidade(self) -> None:
        """`only:` é para identidade — frontmatter, título, invocação.

        Quando um bloco de capacidade era escrito como `only:<frontend>`, um
        terceiro host com a mesma forma tinha de ser adicionado a cada um
        deles à mão. É a duplicata que o item anterior removeu, voltando por
        outra porta.
        """
        texto = "".join(c.read_text(encoding="utf-8") for c in _fontes())
        por_identidade = texto.count("<!--only:")
        por_capacidade = texto.count("<!--if:") + texto.count("<!--ifnot:")
        assert por_capacidade > por_identidade, (
            f"{por_capacidade} blocos por capacidade vs {por_identidade} por identidade"
        )


def test_um_frontend_novo_e_so_uma_entrada_na_tabela() -> None:
    """A promessa do contrato, verificada: nenhuma fase precisa ser reescrita.

    Renderiza a árvore inteira para um host hipotético que não existe no
    repositório. Se alguma fonte tivesse acoplamento a um frontend real —
    uma variável só declarada lá, um `only:` sem contraparte — este teste
    quebraria, e é o único jeito de saber isso sem de fato portar o kata.
    """
    novo = {
        "roles": {p: f"`{p.lower()}`" for p in REQUIRED_ROLES},
        "identity": dict.fromkeys(REQUIRED_IDENTITY, "X"),
        "capabilities": set(CAPABILITIES),
        "orquestrador": "hipotetico/kata.md",
        "fase": "hipotetico/{slug}/SKILL.md",
        # Com todas as capacidades, inclusive `subagent_reviewer`, o host
        # declara também onde o `kata-advisor` dele mora.
        "advisor": {
            "frontmatter": "---\nname: kata-advisor\n---\n",
            "destino": "hipotetico/agents/kata-advisor.md",
        },
    }
    with patch.dict(FRONTENDS, {"hipotetico": novo}):
        validate_frontends()
        for caminho in _fontes():
            saida = render(caminho.read_text(encoding="utf-8"), "hipotetico", str(caminho))
            assert saida.strip(), f"{caminho.stem} rendeu vazio"
            assert "{{" not in saida
            assert "<!--only" not in saida and "<!--if" not in saida


def test_surgical_manda_gerar_antes_de_listar() -> None:
    """A18: editar `phases/` produz derivados para cada frontend e o wheel.

    Declarar só a fonte custa `scope_creep [high]` e um REFUTED sobre trabalho
    correto — aconteceu na task A17. A skill que lista arquivos precisa dizer
    que os derivados contam e que a lista sai do diff DEPOIS da geração.
    """
    fonte = (REPO / "phases" / "kata-surgical.md").read_text(encoding="utf-8")

    assert "make build-skills" in fonte, "a skill não manda gerar antes de listar"
    assert "git diff --name-only" in fonte
    for destino in (*[f"{frontend}/skills/" for frontend in FRONTENDS], "src/kata/assets/"):
        assert destino in fonte, f"a skill não nomeia o derivado {destino}"
    assert "scope_creep" in fonte, "a skill não diz o que acontece se faltar"


def test_comandos_das_skills_chamam_o_binario_kata() -> None:
    """R13-1: `python -m kata --…` quebra na instalação recomendada.

    Com `pipx install kata-dev` só o binário `kata` vai para o PATH; o
    interpretador do sistema não importa o pacote, e o gate de VERIFY/JUDGE
    da própria skill falhava com `No module named kata`. A forma de módulo
    fica só como fallback nomeado, sem flags.
    """
    fontes = [*(REPO / "phases").glob("*.md"), *(REPO / "domains").glob("*.md")]
    proibido = re.compile(r"\b(?:python3?|py) -m kata\s+--")
    for fonte in fontes:
        for n, linha in enumerate(fonte.read_text(encoding="utf-8").splitlines(), 1):
            assert not proibido.search(linha), f"{fonte.name}:{n} usa a forma de módulo: {linha}"
        # Quem manda rodar o CLI diz o que fazer quando o binário não está no PATH.
        texto = fonte.read_text(encoding="utf-8")
        if re.search(r"^kata --|`kata --(?:verify|check|task|judge|stamp|artifact)", texto, re.M):
            assert "não estiver no PATH" in texto, f"{fonte.name} não nomeia o fallback"


@pytest.mark.parametrize("frontend", list(FRONTENDS))
def test_judge_so_chama_o_advisor_onde_ele_e_instalado(frontend: str) -> None:
    """A fase JUDGE manda chamar o `kata-advisor` só no host que o recebe."""
    judge = _destino("kata-judge", frontend).read_text(encoding="utf-8")
    tem = "subagent_reviewer" in FRONTENDS[frontend]["capabilities"]

    assert ("Acione o subagente `kata-advisor`" in judge) is tem
    assert ("Não há subagente embarcado" in judge) is not tem
    if tem:
        # Sem shell no subagente, o diff tem de ir na chamada.
        assert "git diff <base_commit>" in judge


class TestAdvisorDoCodexEDoAntigravity:
    """Codex (TOML) e Antigravity (markdown): o formato que cada host lê."""

    def test_codex_e_toml_com_as_chaves_obrigatorias(self) -> None:
        texto = (REPO / "codex/agents/kata-advisor.toml").read_text(encoding="utf-8")
        agente = tomllib.loads(texto)
        assert set(agente) == {"name", "description", "developer_instructions"}
        assert agente["name"] == "kata-advisor"
        assert "kata-judge" in agente["description"]
        # O corpo é o mesmo dos outros hosts — só a embalagem muda.
        corpo_md = (REPO / "opencode/agents/kata-advisor.md").read_text(encoding="utf-8")
        assert agente["developer_instructions"] == corpo_md.split("-->\n\n", 1)[1]

    def test_codex_sem_modelo_fixo(self) -> None:
        agente = tomllib.loads((REPO / "codex/agents/kata-advisor.toml").read_text("utf-8"))
        assert "model" not in agente

    @staticmethod
    def _antigravity() -> dict:
        texto = (REPO / "antigravity/agents/kata-advisor.md").read_text(encoding="utf-8")
        return yaml.safe_load(texto.split("---\n")[1])

    def test_antigravity_so_le_arquivos(self) -> None:
        """Nome de ferramenta inexistente pode travar o subagente.

        `read_file` é o nome que uma sessão real do App mostrou; a documentação
        cita `view_file`/`grep_search`, que a sessão não tinha.
        """
        assert self._antigravity()["tools"] == ["read_file"]

    def test_antigravity_e_so_subagente_e_herda_o_modelo(self) -> None:
        fm = self._antigravity()
        assert fm["subagent"] is True
        assert fm["mainAgent"] is False
        assert fm["model"] == "inherit"
        assert "kata-judge" in fm["description"]

    def test_corpo_toml_com_delimitador_e_erro_de_build(self) -> None:
        import build_skills as bs

        delimitador = "'" * 3
        with pytest.raises(ValueError, match="delimitador"):
            bs._advisor_toml('name = "x"\n', f"texto {delimitador} quebrado\n", "agents/x.md")


def test_antigravity_usa_os_nomes_da_sessao_real() -> None:
    """As skills do Antigravity nomeiam as ferramentas que o agente do App tem.

    Uma sessão real (2026-11-29) mostrou `read_file`, `write_file`,
    `edit_file`, `run_command` e `invoke_subagent`, sem ferramenta de busca,
    glob ou listagem. Até a 0.16.0 as fases usavam nomes do SDK
    (`search_directory`, `find_file`, `create_file`), e a documentação do App
    cita outros (`view_file`, `grep_search`, `find_by_name`, `write_to_file`,
    `replace_file_content`) — nenhum deles existia na sessão.
    """
    ausentes = re.compile(
        r"`(search_directory|find_file|create_file|start_subagent|view_file|grep_search"
        r"|find_by_name|write_to_file|replace_file_content|list_dir)`"
    )
    for skill in (REPO / "antigravity").rglob("*.md"):
        achado = ausentes.search(skill.read_text(encoding="utf-8"))
        assert achado is None, f"{skill.relative_to(REPO)} cita {achado.group(0)}"
    papeis = FRONTENDS["antigravity"]["roles"]
    assert papeis["READ"] == "`read_file`"
    assert papeis["WRITE"] == "`write_file`"
    assert papeis["EDIT"] == "`edit_file`"
    assert papeis["SEARCH"].startswith("`run_command`")
    assert papeis["LIST_FILES"].startswith("`run_command`")
