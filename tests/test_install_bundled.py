"""Testes do install empacotado (`kata --install`, sem clone do repo).

Os instaladores shell criam symlinks para o checkout; quem instala via
`pipx install kata-dev` não tem checkout — o `kata.install` copia o gerado
embarcado em `src/kata/assets/`. Cada teste usa um CONFIG_DIR temporário.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from kata import install as bundled

REPO = Path(__file__).resolve().parent.parent


def _skills_embarcadas(frontend: str) -> list[str]:
    raiz = bundled.bundled_root() / frontend / "skills"
    return sorted(p.name for p in raiz.iterdir() if p.is_dir())


def test_assets_embarcados_espelham_o_repo() -> None:
    """O build gera nos dois destinos com conteúdo idêntico."""
    for rel in (
        "opencode/skills/kata-fit/SKILL.md",
        "claude-code/skills/kata-fit/SKILL.md",
        "opencode/agent/kata.md",
        "opencode/agents/kata-advisor.md",
        "claude-code/skills/kata/SKILL.md",
        "pi/skills/kata/SKILL.md",
        "tau/skills/kata/SKILL.md",
        "codex/skills/kata/SKILL.md",
        "antigravity/skills/kata/SKILL.md",
    ):
        assert (bundled.bundled_root() / rel).is_file(), f"asset ausente: {rel}"
        assert (bundled.bundled_root() / rel).read_bytes() == (REPO / rel).read_bytes()


def test_install_opencode_copia_skills_agente_e_subagente(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("OPENCODE_CONFIG_DIR", str(tmp_path))
    report = bundled.install_frontend("opencode")

    assert report.ok, report.recusadas or report.erros
    assert sorted(report.instaladas) == sorted(
        [*_skills_embarcadas("opencode"), "agent/kata.md", "agents/kata-advisor.md"]
    )
    for nome in _skills_embarcadas("opencode"):
        destino = tmp_path / "skills" / nome
        assert (destino / "SKILL.md").is_file()
        assert (destino / bundled.MARKER).is_file()
    assert (tmp_path / "agent" / "kata.md").is_file()
    assert (tmp_path / "agent" / bundled.AGENT_MARKER).is_file()
    assert (tmp_path / "agents" / "kata-advisor.md").is_file()
    assert (tmp_path / "agents" / bundled.ADVISOR_MARKER).is_file()


def test_install_claude_code_instala_o_advisor_sem_agente(tmp_path, monkeypatch) -> None:
    """No Claude Code o orquestrador é skill; o `kata-advisor` vai para `agents/`."""
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path))
    report = bundled.install_frontend("claude-code")

    assert report.ok, report.recusadas or report.erros
    assert "agent/kata.md" not in report.instaladas
    assert not (tmp_path / "agent").exists()
    assert "agents/kata-advisor.md" in report.instaladas
    instalado = (tmp_path / "agents" / "kata-advisor.md").read_text(encoding="utf-8")
    assert "name: kata-advisor" in instalado


def test_advisor_do_claude_code_recusado_nao_aborta_as_skills(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path))
    (tmp_path / "agents").mkdir()
    (tmp_path / "agents" / "kata-advisor.md").write_text("do usuário\n", encoding="utf-8")

    report = bundled.install_frontend("claude-code")

    assert any("kata-advisor.md" in r for r in report.recusadas)
    assert "kata-fit" in report.instaladas
    assert (tmp_path / "agents" / "kata-advisor.md").read_text(encoding="utf-8") == "do usuário\n"


def test_uninstall_claude_code_remove_o_advisor(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path))
    assert bundled.install_frontend("claude-code").ok

    report = bundled.uninstall_frontend("claude-code")

    assert "agents/kata-advisor.md" in report.removidas
    assert not (tmp_path / "agents" / "kata-advisor.md").exists()


def test_install_e_idempotente(tmp_path, monkeypatch) -> None:
    """Reinstalar por cima do nosso conteúdo é upgrade, não erro."""
    monkeypatch.setenv("OPENCODE_CONFIG_DIR", str(tmp_path))
    assert bundled.install_frontend("opencode").ok
    segundo = bundled.install_frontend("opencode")
    assert segundo.ok, segundo.recusadas or segundo.erros
    assert not segundo.backups


def test_recusa_personalizacao_sem_force(tmp_path, monkeypatch) -> None:
    """Diretório do usuário nunca é apagado sem --force."""
    monkeypatch.setenv("OPENCODE_CONFIG_DIR", str(tmp_path))
    alvo = tmp_path / "skills" / "kata-fit"
    alvo.mkdir(parents=True)
    (alvo / "SKILL.md").write_text("customização do usuário", encoding="utf-8")

    report = bundled.install_frontend("opencode")

    assert not report.ok
    assert (alvo / "SKILL.md").read_text(encoding="utf-8") == "customização do usuário"
    assert not (alvo / bundled.MARKER).exists()


def test_force_guarda_backup_e_instala(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("OPENCODE_CONFIG_DIR", str(tmp_path))
    alvo = tmp_path / "skills" / "kata-fit"
    alvo.mkdir(parents=True)
    (alvo / "SKILL.md").write_text("customização do usuário", encoding="utf-8")

    report = bundled.install_frontend("opencode", force=True)

    assert report.ok, report.recusadas or report.erros
    assert report.backups == [str(tmp_path / "skills" / "kata-fit.bak")]
    assert (tmp_path / "skills" / "kata-fit.bak" / "SKILL.md").read_text(
        encoding="utf-8"
    ) == "customização do usuário"
    assert (alvo / bundled.MARKER).is_file()


def test_uninstall_remove_so_o_que_criou(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("OPENCODE_CONFIG_DIR", str(tmp_path))
    estranho = tmp_path / "skills" / "minha-skill"
    estranho.mkdir(parents=True)
    (estranho / "SKILL.md").write_text("do usuário", encoding="utf-8")

    assert bundled.install_frontend("opencode").ok
    report = bundled.uninstall_frontend("opencode")

    assert report.ok
    assert (estranho / "SKILL.md").read_text(encoding="utf-8") == "do usuário"
    assert not (tmp_path / "skills" / "kata-fit").exists()
    assert not (tmp_path / "agent" / "kata.md").exists()
    assert not (tmp_path / "agents" / "kata-advisor.md").exists()
    assert not (tmp_path / "agents" / bundled.ADVISOR_MARKER).exists()


def test_uninstall_em_frontend_nunca_instalado_nao_quebra(tmp_path, monkeypatch) -> None:
    """Sem skills/ e sem agent/ não há o que varrer — e nada pode explodir."""
    monkeypatch.setenv("OPENCODE_CONFIG_DIR", str(tmp_path))

    report = bundled.uninstall_frontend("opencode")

    assert report.ok
    assert report.removidas == []


@pytest.mark.parametrize("disponiveis", [(), ("pi",), ("tau",), ("codex",), ("pi", "tau", "codex")])
def test_run_install_all_e_uninstall(tmp_path, monkeypatch, disponiveis) -> None:
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.setenv("OPENCODE_CONFIG_DIR", str(tmp_path / "oc"))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "cc"))
    monkeypatch.setenv("PI_CODING_AGENT_DIR", str(tmp_path / "pi-config"))
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "codex-config"))
    # O config dir do Antigravity não existe neste teste: sem `agy` no PATH,
    # o frontend fica de fora do `all`, como os demais opcionais.
    monkeypatch.setenv("ANTIGRAVITY_CONFIG_DIR", str(tmp_path / "antigravity-config"))
    monkeypatch.setattr(
        shutil, "which", lambda comando: comando if comando in disponiveis else None
    )

    reports, code = bundled.run_install("all")
    assert code == 0
    assert [r.frontend for r in reports] == ["opencode", "claude-code", *disponiveis]
    for nome, pasta in (("pi", "pi-config"), ("tau", ".tau"), ("codex", "codex-config")):
        skills = tmp_path / pasta / "skills"
        if nome in disponiveis:
            assert sorted(p.name for p in skills.iterdir()) == _skills_embarcadas(nome)
            assert (skills / "kata" / bundled.MARKER).is_file()
            if nome == "codex":
                assert (skills.parent / "agents" / "kata-advisor.toml").is_file()
            else:
                assert not (skills.parent / "agents").exists()
        else:
            assert not skills.parent.exists()

    # Mesmo se desinstalou o harness primeiro, pode limpar os arquivos do Kata.
    monkeypatch.setattr(shutil, "which", lambda comando: None)
    reports, code = bundled.run_uninstall("all")
    assert code == 0
    assert [r.frontend for r in reports] == [
        "opencode",
        "claude-code",
        "pi",
        "tau",
        "codex",
        "antigravity",
    ]
    for pasta in ("oc", "cc", "pi-config", ".tau", "codex-config", "antigravity-config"):
        assert not (tmp_path / pasta / "skills" / "kata-fit").exists()


@pytest.mark.parametrize("nome", ["pi", "tau", "codex"])
def test_install_explicito_sem_harness_nao_cria_destino(tmp_path, monkeypatch, nome) -> None:
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.delenv("PI_CODING_AGENT_DIR", raising=False)
    monkeypatch.delenv("CODEX_HOME", raising=False)
    monkeypatch.setattr(shutil, "which", lambda comando: None)
    reports, code = bundled.run_install(nome)
    assert code == 1
    assert reports[0].erros == [f"executável '{nome}' não encontrado no PATH"]
    assert not list(tmp_path.iterdir())


def test_antigravity_e_detectado_pelo_config_dir_sem_agy(tmp_path, monkeypatch) -> None:
    """O App instala em `~/.gemini/config` sem colocar `agy` no PATH.

    Sem esta segunda prova de presença, `kata --install antigravity` falharia
    justamente no caso de uso do App — o binário só existe no CLI.
    """
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    config = tmp_path / "gemini" / "config"
    config.mkdir(parents=True)
    monkeypatch.setenv("ANTIGRAVITY_CONFIG_DIR", str(config))
    monkeypatch.setattr(shutil, "which", lambda comando: None)

    reports, code = bundled.run_install("antigravity")

    assert code == 0
    assert reports[0].ok, reports[0].erros or reports[0].recusadas
    skills = config / "skills"
    assert (skills / "kata" / "SKILL.md").is_file()
    assert sorted(p.name for p in skills.iterdir()) == _skills_embarcadas("antigravity")


def test_antigravity_sem_config_dir_nem_agy_recusa_com_mensagem_completa(
    tmp_path, monkeypatch
) -> None:
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    destino = tmp_path / "nada"
    monkeypatch.setenv("ANTIGRAVITY_CONFIG_DIR", str(destino))
    monkeypatch.setattr(shutil, "which", lambda comando: None)

    reports, code = bundled.run_install("antigravity")

    assert code == 1
    assert reports[0].erros == [
        f"executável 'agy' não encontrado no PATH e config dir ausente: {destino}"
    ]
    assert not destino.exists()


def test_frontend_desconhecido_e_erro() -> None:
    with pytest.raises(ValueError, match="frontend desconhecido"):
        bundled.install_frontend("cursor")


def _link_para_o_asset(destino: Path, rel: str) -> None:
    """Cria um symlink como o `make install` cria: apontando para o asset."""
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.symlink_to(bundled.bundled_root() / rel, target_is_directory=True)


class TestAdotaLinkDoInstaladorShell:
    """`kata --install` adota o symlink que o próprio projeto criou.

    Sem isto, migrar do fluxo dev (`make install`) para o do wheel deixava
    instalação MISTA: o link era recusado ("não foi criado pelo Kata", exit 1)
    e as demais skills entravam como cópia. O link é nosso quando o alvo tem
    o mesmo conteúdo do embarcado — o mesmo critério do agente.
    """

    def test_adota_link_de_skill_sem_force(self, tmp_path, monkeypatch) -> None:
        monkeypatch.setenv("OPENCODE_CONFIG_DIR", str(tmp_path))
        _link_para_o_asset(tmp_path / "skills" / "kata-fit", "opencode/skills/kata-fit")

        report = bundled.install_frontend("opencode")

        assert report.ok, report.recusadas or report.erros
        assert not report.backups, "link adotado não vira .bak"
        destino = tmp_path / "skills" / "kata-fit"
        assert not destino.is_symlink()
        assert (destino / "SKILL.md").is_file()
        assert (destino / bundled.MARKER).is_file()

    def test_adota_link_do_agente_sem_force(self, tmp_path, monkeypatch) -> None:
        monkeypatch.setenv("OPENCODE_CONFIG_DIR", str(tmp_path))
        _link_para_o_asset(tmp_path / "agent" / "kata.md", "opencode/agent/kata.md")

        report = bundled.install_frontend("opencode")

        assert report.ok, report.recusadas or report.erros
        assert not (tmp_path / "agent" / "kata.md").is_symlink()
        assert (tmp_path / "agent" / bundled.AGENT_MARKER).is_file()

    def test_nao_adota_link_de_terceiro(self, tmp_path, monkeypatch) -> None:
        """Link para conteúdo DIFERENTE é do usuário — recusa, não adoção."""
        monkeypatch.setenv("OPENCODE_CONFIG_DIR", str(tmp_path))
        externo = tmp_path / "externo" / "kata-fit"
        externo.mkdir(parents=True)
        (externo / "SKILL.md").write_text("skill de outra origem", encoding="utf-8")
        alvo = tmp_path / "skills" / "kata-fit"
        alvo.parent.mkdir(parents=True)
        alvo.symlink_to(externo, target_is_directory=True)

        report = bundled.install_frontend("opencode")

        assert not report.ok
        assert alvo.is_symlink()
        assert (alvo / "SKILL.md").read_text(encoding="utf-8") == "skill de outra origem"

    def test_links_do_checkout_editado_nao_sao_adotados(self, tmp_path, monkeypatch) -> None:
        """Edição local no checkout diverge do asset: não é nosso, é do dev."""
        monkeypatch.setenv("OPENCODE_CONFIG_DIR", str(tmp_path))
        clone = tmp_path / "checkout" / "kata-fit"
        shutil.copytree(bundled.bundled_root() / "opencode/skills/kata-fit", clone)
        with (clone / "SKILL.md").open("a", encoding="utf-8") as f:
            f.write("\nedição local do dev\n")
        alvo = tmp_path / "skills" / "kata-fit"
        alvo.parent.mkdir(parents=True)
        alvo.symlink_to(clone, target_is_directory=True)

        report = bundled.install_frontend("opencode")

        assert not report.ok
        assert alvo.is_symlink()

    def test_adota_link_do_subagente_sem_force(self, tmp_path, monkeypatch) -> None:
        """`make install` linka agents/kata-advisor.md; o --install o adota."""
        monkeypatch.setenv("OPENCODE_CONFIG_DIR", str(tmp_path))
        alvo = tmp_path / "agents" / "kata-advisor.md"
        alvo.parent.mkdir(parents=True)
        alvo.symlink_to(bundled.bundled_root() / "opencode/agents/kata-advisor.md")

        report = bundled.install_frontend("opencode")

        assert report.ok, report.recusadas or report.erros
        assert not report.backups, "link adotado não vira .bak"
        assert not alvo.is_symlink()
        assert (tmp_path / "agents" / bundled.ADVISOR_MARKER).is_file()


class TestSubagenteAdvisor:
    """O subagente é opcional: a recusa dele não pode derrubar o resto.

    Sem o agente orquestrador o ciclo não existe, então a recusa dele
    interrompe. Sem o `kata-advisor` o JUDGE degrada para o Estágio 1, que
    continua válido — interromper a instalação por causa dele trocaria uma
    degradação honesta por um frontend quebrado.
    """

    def test_recusa_do_advisor_nao_interrompe_as_skills(self, tmp_path, monkeypatch) -> None:
        monkeypatch.setenv("OPENCODE_CONFIG_DIR", str(tmp_path))
        alvo = tmp_path / "agents" / "kata-advisor.md"
        alvo.parent.mkdir(parents=True)
        alvo.write_text("meu revisor", encoding="utf-8")

        report = bundled.install_frontend("opencode")

        assert not report.ok  # a recusa é reportada, exit 1
        assert alvo.read_text(encoding="utf-8") == "meu revisor"
        assert not (tmp_path / "agents" / bundled.ADVISOR_MARKER).exists()
        # o resto entrou mesmo assim
        assert (tmp_path / "agent" / "kata.md").is_file()
        assert (tmp_path / "skills" / "kata-fit" / "SKILL.md").is_file()

    def test_force_guarda_backup_do_advisor(self, tmp_path, monkeypatch) -> None:
        monkeypatch.setenv("OPENCODE_CONFIG_DIR", str(tmp_path))
        alvo = tmp_path / "agents" / "kata-advisor.md"
        alvo.parent.mkdir(parents=True)
        alvo.write_text("meu revisor", encoding="utf-8")

        report = bundled.install_frontend("opencode", force=True)

        assert report.ok, report.recusadas or report.erros
        assert report.backups == [str(tmp_path / "agents" / "kata-advisor.md.bak")]
        assert (tmp_path / "agents" / "kata-advisor.md.bak").read_text(
            encoding="utf-8"
        ) == "meu revisor"
        assert (tmp_path / "agents" / bundled.ADVISOR_MARKER).is_file()

    def test_uninstall_preserva_advisor_de_terceiro(self, tmp_path, monkeypatch) -> None:
        monkeypatch.setenv("OPENCODE_CONFIG_DIR", str(tmp_path))
        assert bundled.install_frontend("opencode").ok
        (tmp_path / "agents" / bundled.ADVISOR_MARKER).unlink()
        alvo = tmp_path / "agents" / "kata-advisor.md"
        alvo.write_text("revisor do usuário", encoding="utf-8")

        report = bundled.uninstall_frontend("opencode")

        assert report.ok
        assert alvo.read_text(encoding="utf-8") == "revisor do usuário"
        assert "agents/kata-advisor.md" not in report.removidas


class TestUninstallLimpaBakDeLink:
    """O `--force` antigo (única via de migrar link) deixava `kata-*.bak` que
    era symlink para o checkout, e o uninstall não o removia — ficava para
    sempre. Só o `.bak` de link NOSSO é removido; o do usuário é preservado.
    """

    def test_remove_bak_que_e_link_nosso(self, tmp_path, monkeypatch) -> None:
        monkeypatch.setenv("OPENCODE_CONFIG_DIR", str(tmp_path))
        assert bundled.install_frontend("opencode").ok
        _link_para_o_asset(tmp_path / "skills" / "kata-fit.bak", "opencode/skills/kata-fit")

        report = bundled.uninstall_frontend("opencode")

        assert not (tmp_path / "skills" / "kata-fit.bak").is_symlink()
        assert "kata-fit.bak" in report.removidas

    def test_preserva_bak_de_conteudo_do_usuario(self, tmp_path, monkeypatch) -> None:
        monkeypatch.setenv("OPENCODE_CONFIG_DIR", str(tmp_path))
        assert bundled.install_frontend("opencode").ok
        bak = tmp_path / "skills" / "kata-fit.bak"
        bak.mkdir(parents=True)
        (bak / "NOTAS.md").write_text("ajuste do usuário", encoding="utf-8")

        bundled.uninstall_frontend("opencode")

        assert (bak / "NOTAS.md").read_text(encoding="utf-8") == "ajuste do usuário"

    def test_remove_bak_de_link_do_agente(self, tmp_path, monkeypatch) -> None:
        """O `--force` também fazia `.bak` do arquivo do agente — mesmo caso."""
        monkeypatch.setenv("OPENCODE_CONFIG_DIR", str(tmp_path))
        assert bundled.install_frontend("opencode").ok
        bak = tmp_path / "agent" / "kata.md.bak"
        bak.symlink_to(bundled.bundled_root() / "opencode/agent/kata.md")

        report = bundled.uninstall_frontend("opencode")

        assert not bak.is_symlink()
        assert "kata.md.bak" in report.removidas

    def test_preserva_bak_de_terceiro(self, tmp_path, monkeypatch) -> None:
        """Link para conteúdo que não é o nosso: preservado."""
        monkeypatch.setenv("OPENCODE_CONFIG_DIR", str(tmp_path))
        assert bundled.install_frontend("opencode").ok
        externo = tmp_path / "externo"
        externo.mkdir()
        (externo / "SKILL.md").write_text("de outra origem", encoding="utf-8")
        bak = tmp_path / "skills" / "kata-fit.bak"
        bak.symlink_to(externo, target_is_directory=True)

        bundled.uninstall_frontend("opencode")

        assert bak.is_symlink()

    def test_bak_apontando_para_tipo_diferente_e_preservado(self, tmp_path, monkeypatch) -> None:
        """Link para ARQUIVO onde a origem é diretório de skill não casa."""
        monkeypatch.setenv("OPENCODE_CONFIG_DIR", str(tmp_path))
        assert bundled.install_frontend("opencode").ok
        arquivo = tmp_path / "externo.md"
        arquivo.write_text("conteúdo de arquivo", encoding="utf-8")
        bak = tmp_path / "skills" / "kata-fit.bak"
        bak.symlink_to(arquivo)

        report = bundled.uninstall_frontend("opencode")

        assert bak.is_symlink()
        assert "kata-fit.bak" not in report.removidas


def test_marcador_guarda_hashes(tmp_path, monkeypatch) -> None:
    """O marcador novo não é só 'existe': guarda hashes do conteúdo instalado."""
    import json

    monkeypatch.setenv("OPENCODE_CONFIG_DIR", str(tmp_path))
    assert bundled.install_frontend("opencode").ok
    marker = tmp_path / "skills" / "kata-fit" / bundled.MARKER
    payload = json.loads(marker.read_text(encoding="utf-8"))
    assert payload["kind"] == "dir"
    assert "SKILL.md" in payload["files"]


def test_reinstala_recusa_drift_em_skill_gerenciada(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("OPENCODE_CONFIG_DIR", str(tmp_path))
    assert bundled.install_frontend("opencode").ok
    skill = tmp_path / "skills" / "kata-fit" / "SKILL.md"
    skill.write_text("edição do usuário", encoding="utf-8")

    report = bundled.install_frontend("opencode")

    assert not report.ok
    assert skill.read_text(encoding="utf-8") == "edição do usuário"
    assert not (tmp_path / "skills" / "kata-fit.bak").exists()


def test_reinstala_com_force_faz_backup_de_drift(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("OPENCODE_CONFIG_DIR", str(tmp_path))
    assert bundled.install_frontend("opencode").ok
    skill = tmp_path / "skills" / "kata-fit" / "SKILL.md"
    skill.write_text("edição do usuário", encoding="utf-8")

    report = bundled.install_frontend("opencode", force=True)

    assert report.ok, report.recusadas or report.erros
    backup = tmp_path / "skills" / "kata-fit.bak" / "SKILL.md"
    assert backup.read_text(encoding="utf-8") == "edição do usuário"
    assert skill.read_text(encoding="utf-8") != "edição do usuário"


def test_uninstall_preserva_drift_em_skill_gerenciada(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("OPENCODE_CONFIG_DIR", str(tmp_path))
    assert bundled.install_frontend("opencode").ok
    extra = tmp_path / "skills" / "kata-fit" / "CUSTOM.md"
    extra.write_text("arquivo do usuário", encoding="utf-8")

    report = bundled.uninstall_frontend("opencode")

    assert report.ok
    assert extra.read_text(encoding="utf-8") == "arquivo do usuário"
    assert any("kata-fit" in msg for msg in report.preservadas)
    assert not (tmp_path / "skills" / "kata-artifact").exists()


def test_reinstala_recusa_drift_no_agente(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("OPENCODE_CONFIG_DIR", str(tmp_path))
    assert bundled.install_frontend("opencode").ok
    agent = tmp_path / "agent" / "kata.md"
    agent.write_text("edição do usuário", encoding="utf-8")

    report = bundled.install_frontend("opencode")

    assert not report.ok
    assert agent.read_text(encoding="utf-8") == "edição do usuário"


def test_uninstall_preserva_drift_no_agente(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("OPENCODE_CONFIG_DIR", str(tmp_path))
    assert bundled.install_frontend("opencode").ok
    agent = tmp_path / "agent" / "kata.md"
    agent.write_text("edição do usuário", encoding="utf-8")

    report = bundled.uninstall_frontend("opencode")

    assert report.ok
    assert agent.read_text(encoding="utf-8") == "edição do usuário"
    assert any("kata.md" in msg for msg in report.preservadas)


def test_force_backup_do_agente_com_drift(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("OPENCODE_CONFIG_DIR", str(tmp_path))
    assert bundled.install_frontend("opencode").ok
    agent = tmp_path / "agent" / "kata.md"
    agent.write_text("edição do usuário", encoding="utf-8")

    report = bundled.install_frontend("opencode", force=True)

    assert report.ok, report.recusadas or report.erros
    backup = tmp_path / "agent" / "kata.md.bak"
    assert backup.read_text(encoding="utf-8") == "edição do usuário"
    assert agent.read_text(encoding="utf-8") != "edição do usuário"


@pytest.mark.parametrize(
    ("nome", "env", "arquivo"),
    [
        ("codex", "CODEX_HOME", "kata-advisor.toml"),
        ("antigravity", "ANTIGRAVITY_CONFIG_DIR", "kata-advisor.md"),
    ],
)
def test_install_poe_o_advisor_no_formato_do_host(
    tmp_path, monkeypatch, nome: str, env: str, arquivo: str
) -> None:
    """Codex lê TOML, Antigravity markdown; os dois em `agents/` do config dir."""
    monkeypatch.setenv(env, str(tmp_path))
    monkeypatch.setattr(shutil, "which", lambda comando: comando)

    report = bundled.install_frontend(nome)

    assert report.ok, report.recusadas or report.erros
    assert f"agents/{arquivo}" in report.instaladas
    assert (tmp_path / "agents" / arquivo).is_file()

    removido = bundled.uninstall_frontend(nome)
    assert f"agents/{arquivo}" in removido.removidas
    assert not (tmp_path / "agents" / arquivo).exists()
