"""I/O de relatório e auditoria do CLI kata (S7-refactor).

Extraído de cli.py para dar um home aos blocos REPORT/AUDIT/DOCTOR sem mudar
comportamento: `_print_header`, `_print_judge_verdict`, `_format_*_line`,
`_AUDIT_RISKS`, `_AUDIT_CONTENT_KEY`, `_audit_task`, `_print_audit` e
`_print_doctor`. O cli.py re-exporta estes nomes (`from kata.report import
...`) para que os testes que patcham `kata.cli._print_header` etc. continuem
a funcionar.

`_step_report` fica no cli.py de propósito: ele depende de `_secao` e
`_detect_scratch_files`, que vivem no cli (e mover tudo criaria import
circular). O que este módulo contém é puro I/O, sem dependência do cli.
"""

from __future__ import annotations

import unicodedata
from typing import Any

from kata import __version__
from kata.judge import JudgeResult
from kata.sizing import effective_risk_flags, risk_requires_full, risk_waivers
from kata.skills import InstallStatus, doctor_domain, doctor_optional_phases
from kata.verify import ROLE_LABELS, consistency_failures


def _largura(texto: str) -> int:
    """Colunas que o texto ocupa no terminal: emoji e CJK valem duas (R13-9)."""
    return sum(
        0
        if unicodedata.combining(c) or c == "\ufe0f"
        else 2
        if unicodedata.east_asian_width(c) in ("W", "F")
        else 1
        for c in texto
    )


def _print_header(text: str) -> None:
    width = 60
    print()
    print("┌" + "─" * (width - 2) + "┐")
    for line in text.split("\n"):
        print(f"│ {line}{' ' * max(0, width - 3 - _largura(line))}│")
    print("└" + "─" * (width - 2) + "┘")
    print()


# As chaves de verificação são papéis, mas carregam nome de ferramenta Python
# por serem o mesmo vocabulário que o schema da tarefa persiste (`ruff_clean`,
# `tests_pass`). A tabela mora em `verify.ROLE_LABELS`: era aqui e no cli, e as
# duas divergiam (A7 da revisão estrutural).


def _print_judge_verdict(result: JudgeResult) -> None:
    """Imprime o veredito do juiz adversarial."""
    verdict_icon = {
        "VERIFIED": "✅",
        "VERIFIED WITH CAVEATS": "⚠️",
        "UNVERIFIABLE": "❓",
        "REFUTED": "❌",
    }
    icon = verdict_icon.get(result.verdict, "❓")
    print(f"\n{icon}  VEREDITO: {result.verdict}")
    print()

    if result.claims:
        print("  Claims verificadas:")
        for c in result.claims:
            print(f"    • {c}")
        print()

    if result.unverifiable_claims:
        print("  Claims aceitas sem verificação (não re-executáveis):")
        for c in result.unverifiable_claims:
            print(f"    • {c}")
        print()

    if result.frauds:
        print("  Fraudes encontradas:")
        for f in result.frauds:
            sev_icon = {"high": "🔴", "medium": "🟡", "low": "🟢"}
            print(f"    {sev_icon.get(f.severity, '⚪')} [{f.severity}] {f.type}")
            print(f"       {f.description}")
            if f.evidence:
                print(f"       → {f.evidence}")
        print()

    if result.blind_spots:
        print("  Pontos cegos (o juiz não conseguiu observar):")
        for b in result.blind_spots:
            print(f"    ❓ {b}")
        print()

    if result.caveats:
        print("  Ressalvas:")
        for c in result.caveats:
            print(f"    • {c}")
        print()

    if result.re_ran_checks:
        print("  Re-execução:")
        for check, ok in result.re_ran_checks.items():
            status = "✅" if ok else "❌"
            print(f"    {status} {ROLE_LABELS.get(check, check)}")
        print()

    print("─" * 58)
    print(f"\n{icon}  KATA JUDGE — {result.verdict}")
    print()


def _format_intent_line(intent: dict[str, Any]) -> str:
    """Formata a linha INTENT no formato fable."""
    code = intent.get("code_does", "")
    check = intent.get("check_expects", "")
    spec = intent.get("spec_says", "")
    if code or check or spec:
        return f"INTENT: code does {code}; check expects {check}; spec says {spec}"
    return ""


def _format_auth_line(auth: dict[str, Any]) -> str:
    """Formata a linha AUTH no formato fable."""
    if auth.get("authorized") and auth.get("quote"):
        return f'AUTH: user said "{auth["quote"]}"'
    return ""


def _format_pending_line(pending: dict[str, Any]) -> str:
    """Formata a linha PENDING no formato fable."""
    if pending.get("documented") and pending.get("action"):
        return f"PENDING: {pending['action']} - awaiting your authorization"
    return ""


def _format_twins_line(twins: dict[str, Any]) -> str:
    """Formata a linha TWINS no formato fable."""
    if twins.get("searched") and twins.get("pattern"):
        found = twins.get("result", "none")
        files = twins.get("files_count", 0)
        matches = twins.get("matches_count", 0)
        detail = f" ({files} file(s), {matches} occurrence(s))" if files else ""
        return f"TWINS: searched {twins['pattern']} - found {found}{detail}"
    return ""


# Risco concreto que cada fase faked/skipped cria, no estilo do
# `/fable-method audit` do The Fable Method: cada skip/fake nomeia o que
# deixou de ser observado e o que isso permite que aconteça.
_AUDIT_RISKS: dict[str, str] = {
    "fit": "rota e trivialidade não classificadas por humano — esforço pode ser "
    "desperdiçado em tarefa trivial ou mal roteada",
    "think": "assumptions nunca declaradas — qualquer solução pode atacar o problema errado",
    "simplify": "minimalidade afirmada sem ninguém confrontar o diff com o "
    "pedido — abstrações especulativas podem passar sem revisão",
    "surgical": "cada arquivo declarado necessário sem ninguém conferir — "
    "escopo extra pode entrar sem ser notado",
    "intent": "código, teste e spec podem discordar sem registro — "
    "comportamento muda sem intenção verificada",
    "verify": "sucesso afirmado sem evidência de execução — a tarefa pode "
    "estar aprovada sobre nada",
    "twins": "defeito corrigido sem busca de recorrência — o mesmo padrão "
    "pode se repetir em outros lugares",
    "preflight": "fase(s) executada(s) sem a skill correspondente — as "
    "instruções da fase não foram carregadas, e o que ficou registrado "
    "veio de improviso",
}

# Para cada fase com semântica answered/skipped, a chave cujo conteúdo real
# prova que a fase foi de fato respondida (não preenchida com default).
# simplify/surgical entram no mesmo contrato (R10-22): um bloco `answered:
# true` escrito à mão SEM as chaves de conteúdo é tão faked quanto um THINK
# com problem vazio.
_AUDIT_CONTENT_KEY: dict[str, str] = {
    "fit": "reason",
    "think": "problem",
    "intent": "code_does",
    "simplify": "minimum_code",
    "surgical": "files",
}


def _audit_task(data: dict[str, Any]) -> list[dict[str, str]]:
    """Gradua as fases da tarefa como followed / skipped / faked / degraded.

    Inspirado no `/fable-method audit` do Fable Method: cada passo é
    *followed* (observado), *skipped* (pulado com registro) ou *faked*
    (afirmado sem observação). Para cada skip/fake, nomeia o risco concreto
    que criou.

    - followed: fase com `answered: true` e conteúdo real (ex.: think.problem
      não vazio);
    - skipped: fase com `skipped: true` (documentado);
    - faked: fase com `answered: true` mas conteúdo default/vazio (o padrão
      do R7-1) OU verify afirmando sucesso sem evidência correspondente OU
      twins declarando defeito sem busca.

    Fases não iniciadas (nem answered nem skipped) ficam de fora: uma tarefa
    em andamento não tem skip/fake a auditar.
    """
    achados: list[dict[str, str]] = []

    # O CLI valida a estrutura antes de auditar. Em chamadas diretas,
    # preservamos a tolerância a topo ou seção que não seja um mapa: sem
    # seção legível não há o que graduar.
    if not isinstance(data, dict):
        return achados

    def bloco(nome: str) -> dict[str, Any]:
        secao = data.get(nome)
        return secao if isinstance(secao, dict) else {}

    # Preflight primeiro: se as instruções de uma fase não foram sequer
    # carregadas, o que as outras graduações leem foi escrito sem elas.
    faltando = bloco("preflight").get("skills_missing") or []
    if faltando:
        achados.append(
            {
                "fase": "preflight",
                "status": "degraded",
                "risco": f"{_AUDIT_RISKS['preflight']} — faltou: {', '.join(faltando)}",
            }
        )

    for fase in ("fit", "think", "intent"):
        secao = bloco(fase)
        if secao.get("skipped"):
            achados.append({"fase": fase, "status": "skipped", "risco": _AUDIT_RISKS[fase]})
            continue
        if not secao.get("answered"):
            continue
        if str(secao.get(_AUDIT_CONTENT_KEY[fase], "")).strip():
            achados.append({"fase": fase, "status": "followed", "risco": ""})
        else:
            achados.append({"fase": fase, "status": "faked", "risco": _AUDIT_RISKS[fase]})

    # P0-4: a rota curta não pode ter sido usada para uma mudança que a régua
    # já classificou como M/L/XL. Só é possível afirmar isso quando o FIT
    # gravou a faixa medida; tarefas antigas sem `fit.change.band` ficam de
    # fora, em vez de virarem falso positivo.
    fit = bloco("fit")
    change = fit.get("change") if isinstance(fit.get("change"), dict) else {}
    band = str(change.get("band") or "")
    cycle = str(fit.get("cycle") or "")
    flags = effective_risk_flags(change)
    riscos: list[str] = []
    if band in {"M", "L", "XL"} and cycle in {"trivial", "agile"}:
        riscos.append(
            f"escalonamento perdido: mudança faixa {band} roteada como {cycle}; "
            "a rota curta não cobre o tamanho medido"
        )
    if risk_requires_full(flags, cycle):
        riscos.append(
            f"risco estrutural ({', '.join(sorted(set(flags)))}) roteado como {cycle}; "
            "exige ciclo completo e AUTH/JUDGE quando aplicável"
        )
    recomendado = str(fit.get("recommended_cycle") or "")
    resultado = bloco("verify").get("success_criteria_met")
    sufixo = " (critério satisfeito)" if resultado is True else ""
    if recomendado and cycle:
        if (recomendado in {"full", "plan-first"} and cycle in {"trivial", "agile"}) or (
            recomendado == "agile" and cycle == "trivial"
        ):
            riscos.append(
                f"subdimensionamento: rota {cycle} abaixo da recomendação {recomendado}{sufixo}"
            )
    # Notas nomeiam uma decisão sem degradar a fase (nem mudar o exit code).
    notas: list[str] = []
    if recomendado and cycle:
        # R14-7: sobredimensionamento é custo, não risco. Como `degraded`, ele
        # fazia o `--audit` sair 1 para quem escolheu verificar MAIS — e, somado
        # à medição contra HEAD (R14-1), reprovava trabalho honesto no CI.
        if (recomendado == "trivial" and cycle in {"agile", "full"}) or (
            recomendado == "agile" and cycle == "full"
        ):
            notas.append(
                f"sobredimensionamento: rota {cycle} acima da recomendação {recomendado}{sufixo}"
            )
    # R14-5: a renúncia é decisão declarada, com motivo; o audit a nomeia.
    renuncias = risk_waivers(change.get("risk_waived"))
    notas.extend(f"risco {flag} renunciado: {motivo}" for flag, motivo in renuncias.items())
    if notas:
        nota = "; ".join(notas)
        if riscos:
            riscos.append(nota)
        else:
            for achado in achados:
                if achado["fase"] == "fit" and achado["status"] == "followed":
                    achado["risco"] = nota
    if riscos:
        risco = "; ".join(riscos)
        for achado in achados:
            if achado["fase"] == "fit" and achado["status"] == "followed":
                achado["status"] = "degraded"
                achado["risco"] = risco
                break
        else:
            achados.append({"fase": "fit", "status": "degraded", "risco": risco})

    for fase in ("simplify", "surgical"):
        secao = bloco(fase)
        if secao.get("skipped"):
            achados.append({"fase": fase, "status": "skipped", "risco": _AUDIT_RISKS[fase]})
            continue
        if not secao.get("answered"):
            continue
        if _AUDIT_CONTENT_KEY[fase] in secao:
            achados.append({"fase": fase, "status": "followed", "risco": ""})
        else:
            achados.append({"fase": fase, "status": "faked", "risco": _AUDIT_RISKS[fase]})

    verify = bloco("verify")
    consistencia = consistency_failures(data)
    evidencias = [
        verify.get(chave)
        for chave in ("ruff_clean", "typecheck_clean", "tests_pass", "coverage_pass")
    ]
    if consistencia:
        achados.append(
            {
                "fase": "verify",
                "status": "faked",
                "risco": _AUDIT_RISKS["verify"] + " — " + "; ".join(consistencia),
            }
        )
    elif verify.get("success_criteria_met") and not any(evidencias):
        achados.append({"fase": "verify", "status": "faked", "risco": _AUDIT_RISKS["verify"]})
    elif any(evidencias):
        achados.append({"fase": "verify", "status": "followed", "risco": ""})

    twins = bloco("twins")
    if twins.get("defect_fixed") and not twins.get("searched"):
        achados.append({"fase": "twins", "status": "faked", "risco": _AUDIT_RISKS["twins"]})
    elif twins.get("searched"):
        achados.append({"fase": "twins", "status": "followed", "risco": ""})

    return achados


def _print_audit(achados: list[dict[str, str]], phase_set: list[str] | None = None) -> None:
    """Imprime a graduação followed/skipped/faked/degraded com os riscos concretos."""
    icones = {"followed": "✅", "skipped": "⏭️", "faked": "❌", "degraded": "⚠️"}
    if isinstance(phase_set, list) and phase_set:
        print(f"  Fases: {' → '.join(str(fase) for fase in phase_set)}")
        print()
    if not achados:
        print("  (nenhuma fase iniciada — tarefa em andamento)")
        print()
        return
    for a in achados:
        print(f"  {icones.get(a['status'], '•')} {a['fase'].upper()}: {a['status']}")
        if a["risco"]:
            print(f"     ⚠ {a['risco']}")
    print()
    fakes = [a for a in achados if a["status"] == "faked"]
    skips = [a for a in achados if a["status"] == "skipped"]
    degradadas = [a for a in achados if a["status"] == "degraded"]
    if fakes or skips or degradadas:
        resumo = f"{len(fakes)} fake(s) e {len(skips)} skip(s)"
        if degradadas:
            resumo += f", {len(degradadas)} degradada(s)"
        print(f"  ⚠  Audit encontrou {resumo}.")
    else:
        print("  ✅  Audit limpo — todas as fases foram seguidas.")


def _print_doctor(estados: list[InstallStatus]) -> int:
    """Imprime o estado de instalação. Devolve o exit code.

    Instalação **parcial** é o que reprova, e não a ausente: quem nunca
    instalou um frontend não perde nada, mas quem tem 9 das 10 skills roda o
    ciclo inteiro e perde uma fase sem ser avisado — o orquestrador tenta
    carregar a que falta, falha, e o modelo improvisa a fase a partir do
    nome dela.

    O **modo** (link, cópia ou misto) é informativo, nunca reprova: os dois
    são válidos. O misto é o que merece nome, porque metade reflete o repo e
    metade não — o sintoma é uma skill que "não atualiza", e sem o modo
    escrito o diagnóstico começa do zero.
    """
    _MODO_LABEL = {
        "link": "link (fluxo dev — edita o repo e reflete)",
        "copia": "cópia (kata --install)",
        "misto": "MISTO — parte link, parte cópia",
    }
    parciais = 0
    desatualizados = 0
    for e in estados:
        modo = _MODO_LABEL.get(e.modo, "")
        if e.completo:
            detalhe = f" [{modo}]" if modo else ""
            print(f"  ✅ {e.frontend}: {len(e.instaladas)} skill(s) em {e.config_dir}{detalhe}")
            if e.modo == "misto":
                print(f"     {len(e.links)} link(s) e {len(e.copias)} cópia(s):")
                print(f"     · link:  {', '.join(e.links)}")
                print(f"     · cópia: {', '.join(e.copias)}")
                print("     Rode `kata --install <frontend>` para migrar os links")
                print("     para cópia (links do Kata são adotados, sem --force).")
        elif e.ausente:
            print(f"  •  {e.frontend}: não instalado ({e.config_dir})")
        else:
            parciais += 1
            print(f"  ❌ {e.frontend}: instalação PARCIAL em {e.config_dir}")
            faltando = list(e.faltando)
            if e.agente_esperado and not e.agente_instalado:
                faltando.append("agent/kata.md")
            print(f"     {len(e.instaladas)} instalada(s), faltando: {', '.join(faltando)}")
            if modo:
                print(f"     modo: {modo}")
        # A5: a versão que instalou fica no `.kata-managed`, e o doctor nunca
        # a lia. Cópia da 0.7.4 com o CLI 0.7.5 saía como "instalação
        # completa", e o agente rodava as instruções de fase da versão antiga.
        # Aviso, não reprovação: instalação pinada pode ser intencional, e o
        # exit 1 do doctor significa "parcial".
        if e.versao_desatualizada:
            desatualizados += 1
            antigas = ", ".join(v for v in e.versoes if v != __version__)
            print(f"     ⚠ skills gravadas por {antigas}; este kata é {__version__}")
            print(f"     Rode `kata --install {e.frontend}` para atualizar.")
    print()

    # Domain skills são opcionais: avisar, mas não reprovar.
    frontends = {e.frontend for e in estados}
    domain_missing = doctor_domain(frontends)
    domain_warnings = 0
    for frontend, faltando in domain_missing.items():
        if faltando:
            domain_warnings += 1
            print(f"  ℹ️  {frontend}: domain skills opcionais faltando: {', '.join(faltando)}")
    if domain_warnings:
        print("     Domain adapters só são necessárias quando a tarefa usa um")
        print("     domínio diferente de coding. Instale com `kata --install all`")
        print("     (ou `make reinstall` / `make reinstall-claude-code` no checkout).")
        print()

    # Skills de fase opcionais: avisar, nunca reprovar. O kata-agile é um
    # orquestrador ALTERNATIVO — sem ela, o ciclo completo continua inteiro.
    # Ao contrário do domain adapter, ela não é carregada por nenhuma fase:
    # quem não abre uma tarefa em ciclo curto nunca sente a falta.
    optional_warnings = 0
    for frontend, faltando in doctor_optional_phases(frontends).items():
        if faltando:
            optional_warnings += 1
            print(f"  ℹ️  {frontend}: skill de fase opcional faltando: {', '.join(faltando)}")
    if optional_warnings:
        print("     O kata-agile é o ciclo curto (FIT → THINK → DECLARE →")
        print("     VERIFY → REPORT); o ciclo completo não depende dele.")
        print("     Instale com `kata --install all` (ou `make reinstall` no checkout).")
        print()

    # Subagente opcional (advisor): avisar, nunca reprovar. Sem ele o JUDGE
    # roda só o Estágio 1, o mecânico — a revisão semântica é o extra.
    advisor_warnings = 0
    for e in estados:
        if e.ausente or not e.subagentes_faltando:
            continue
        advisor_warnings += 1
        print(f"  ℹ️  {e.frontend}: subagente opcional faltando: {', '.join(e.subagentes_faltando)}")
    if advisor_warnings:
        print("     Sem ele o JUDGE roda só a verificação mecânica (Estágio 1);")
        print("     a revisão semântica adversarial do Estágio 2 fica indisponível.")
        print("     Instale com `kata --install all`.")
        print()

    if parciais:
        print(f"  ⚠  {parciais} frontend(s) com instalação parcial.")
        print("     O ciclo vai tentar carregar a skill que falta, não conseguir,")
        print("     e improvisar a fase — que é o que o --audit chama de fase fingida.")
        print("     Rode `kata --install all` (ou `make reinstall` /")
        print("     `make reinstall-claude-code` no checkout).")
    elif all(e.ausente for e in estados):
        print("  ⚠  Nenhum frontend instalado. Rode `kata --install all` (ou")
        print("     `make install` / `make install-claude-code` no checkout).")
        print("     O CLI `kata` funciona sem isso.")
    elif desatualizados:
        print(f"  ⚠  Instalação completa, mas {desatualizados} frontend(s) com versão")
        print("     desatualizada — as skills em disco são de outra release.")
    else:
        print("  ✅  Instalação completa.")
    print()
    return 1 if parciais else 0
