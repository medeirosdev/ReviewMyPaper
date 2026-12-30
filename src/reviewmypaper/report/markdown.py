"""Render review / semantic results as Markdown (English or Portuguese headings).

Layout goals: scannable at a glance (summary table first), one heading per
weakness, evidence and fixes visually separated, no emoji.
"""

from __future__ import annotations

import re

T = {
    "en": {
        "review": "Pre-submission review", "glance": "At a glance", "venue": "Venue", "rec": "Recommendation",
        "conf": "Reviewer confidence", "implied": "criteria-implied", "summary": "Summary", "contrib": "Claimed contributions",
        "scores": "Scores by criterion", "crit": "Criterion", "median": "Median", "values": "Per reviewer",
        "agree": "Agreement", "strengths": "Strengths", "weaknesses": "Weaknesses", "questions": "Questions for the authors",
        "rationale": "Decision rationale", "checklist": "Checklist", "plan": "Revision plan", "item": "Item", "note": "Note",
        "semantic": "Semantic analysis", "justif": "Claim justification", "readab": "Human readability",
        "claims_tbl": "Claims that need work", "fix": "Fix", "coh": "Coherence", "promises": "Promises not delivered",
        "gaps": "Logical gaps", "undef": "Undefined terms", "termi": "Inconsistent terminology",
        "hard": "Hard-to-read passages", "rewrite": "Suggested rewrite", "metrics": "Readability metrics", "lint": "LaTeX lint",
        "strong": "Strong statements without citation, figure or table support", "long": "Longest sentences",
        "acr": "Acronyms used before or without definition", "security": "Security warnings",
        "related": "Related work retrieved", "appendix": "Appendix",
        "unverified": "Discarded comments (quotes not found in the paper)", "usage": "Run statistics",
        "grounding": "Evidence grounding", "evidence": "Evidence", "suggestion": "Suggested fix",
        "accept": "above the acceptance threshold", "reject": "below the acceptance threshold", "audit": "Quality audit",
        "issues": "Issues", "major": "major", "minor": "minor", "corrections": "Corrections after verification",
        "contents": "Contents", "status": "Status", "where": "Where",
        "disclaimer": "Automated feedback to improve a paper before submission. It is not a substitute for peer review.",
        "comments_verified": "comments quote the paper verbatim",
    },
    "pt": {
        "review": "Revisão pré-submissão", "glance": "Resumo rápido", "venue": "Venue", "rec": "Recomendação",
        "conf": "Confiança do revisor", "implied": "implícita pelos critérios", "summary": "Resumo", "contrib": "Contribuições alegadas",
        "scores": "Notas por critério", "crit": "Critério", "median": "Mediana", "values": "Por revisor",
        "agree": "Concordância", "strengths": "Pontos fortes", "weaknesses": "Pontos fracos", "questions": "Perguntas aos autores",
        "rationale": "Justificativa da decisão", "checklist": "Checklist", "plan": "Plano de revisão", "item": "Item", "note": "Observação",
        "semantic": "Análise semântica", "justif": "Justificativa das afirmações", "readab": "Legibilidade humana",
        "claims_tbl": "Afirmações que precisam de ajuste", "fix": "Correção", "coh": "Coerência", "promises": "Promessas não cumpridas",
        "gaps": "Lacunas lógicas", "undef": "Termos não definidos", "termi": "Terminologia inconsistente",
        "hard": "Trechos difíceis de ler", "rewrite": "Reescrita sugerida", "metrics": "Métricas de legibilidade", "lint": "Lint do LaTeX",
        "strong": "Afirmações fortes sem citação, figura ou tabela", "long": "Frases mais longas",
        "acr": "Siglas usadas antes ou sem definição", "security": "Alertas de segurança",
        "related": "Trabalhos relacionados encontrados", "appendix": "Apêndice",
        "unverified": "Comentários descartados (citações não encontradas no artigo)", "usage": "Estatísticas da execução",
        "grounding": "Ancoragem em evidências", "evidence": "Evidência", "suggestion": "Correção sugerida",
        "accept": "acima do limiar de aceite", "reject": "abaixo do limiar de aceite", "audit": "Auditoria de qualidade",
        "issues": "Problemas", "major": "graves", "minor": "menores", "corrections": "Correções após verificação",
        "contents": "Conteúdo", "status": "Status", "where": "Onde",
        "disclaimer": "Feedback automatizado para melhorar o artigo antes da submissão. Não substitui a revisão por pares.",
        "comments_verified": "comentários citam o artigo literalmente",
    },
}
STATUS = {"met": "Met", "partially": "Partially", "not_met": "Not met", "not_applicable": "N/A"}
_GROUNDED = re.compile(r"\s*(Grounded in|Based on|Evidence from)\s[^:]{0,200}:\s*[\"“].*$", re.S)


def _clean(text: str) -> str:
    """Drop the inline 'Grounded in X: "quote"' tail; evidence is rendered separately."""
    return _GROUNDED.sub("", text or "").strip()


def _split_title(text: str) -> tuple[str, str]:
    """Split off the first sentence (the claim) from the supporting detail."""
    m = re.match(r"(.{20,}?[.;])\s+(?=[A-Z(])", text)
    if m:
        return m.group(1).rstrip(".;"), text[m.end():].strip()
    return text.rstrip("."), ""


def _tex(s: str) -> str:
    """Light cleanup of LaTeX left in quotes: '$', 'vs.\\ ', '\\%'."""
    s = re.sub(r"\\([ %&_#])", r"\1", s)
    return s.replace("$", "").replace("--", "–")


def _ev(e: dict) -> str:
    where = e.get("location") or e.get("section") or ""
    return f"> {'`' + where + '` ' if where else ''}{_tex(e['quote'])}"


def _anchor(s: str) -> str:
    return re.sub(r"[^\w -]", "", s.lower()).strip().replace(" ", "-")


def render_review(res: dict) -> str:
    lang = res.get("output_language", "en")
    t = T.get(lang, T["en"])
    m, v = res["meta"], res["venue"]
    labels = {int(k): s for k, s in (v.get("overall_labels") or {}).items()}
    ov = m["overall"]
    side = t["accept"] if ov >= v["accept_threshold"] else t["reject"]
    majors = sum(1 for w in m["weaknesses"] if w["severity"] == "major")
    minors = len(m["weaknesses"]) - majors
    sem = res.get("semantic") or {}
    g = res.get("grounding", {})
    generic = v["overall_name"].lower() in ("recommendation", "overall", "recomendação", "avaliação geral")
    rec_name = t["rec"] if generic else f"{t['rec']} ({v['overall_name']})"

    L = [f"# {t['review']}", "", f"**{res['paper']['title'] or res['paper']['source']}**", ""]
    L += [f"## {t['glance']}", "", "| | |", "|---|---|", f"| {t['venue']} | {v['name']} |"]
    L.append(f"| {rec_name} | **{ov}: {labels.get(ov, '')}** ({side}; {t['implied']}: {res.get('criteria_implied_overall')}) |")
    L.append(f"| {t['conf']} | {m['confidence']} |")
    L.append(f"| {t['issues']} | {majors} {t['major']}, {minors} {t['minor']} |")
    if sem.get("scores"):
        L.append(f"| {t['justif']} | {sem['scores']['justification']} / 100 |")
        L.append(f"| {t['readab']} | {sem['scores']['human_readability']} / 100 |")
    L += [f"| {t['grounding']} | {g.get('verified', 0)} / {g.get('total', 0)} {t['comments_verified']} |", ""]
    if res.get("corrections"):
        L += [f"> **{t['corrections']}.** " + " ".join(c["note"] for c in res["corrections"]), ""]
    if res.get("security"):
        L += [f"> **{t['security']}:** " + "; ".join(f"{s['kind']}: {s['detail']}" for s in res["security"][:5]), ""]

    toc = [t["summary"], t["scores"], t["strengths"], t["weaknesses"], t["questions"], t["rationale"], t["checklist"], t["plan"]]
    if sem:
        toc.append(t["semantic"])
    L += [f"**{t['contents']}:** " + " · ".join(f"[{s}](#{_anchor(s)})" for s in toc), ""]

    L += [f"## {t['summary']}", "", m["summary"], ""]
    if res["contributions"].get("contributions"):
        L += [f"**{t['contrib']}**", ""] + [f"1. {c}" for c in res["contributions"]["contributions"]] + [""]

    L += [f"## {t['scores']}", "", f"| {t['crit']} | {t['median']} | {t['values']} | {t['agree']} |", "|---|:-:|:-:|---|"]
    for s in res["scores"].values():
        agree = "high" if s["stdev"] <= 0.5 else ("medium" if s["stdev"] <= 1 else "low")
        L.append(f"| {s['name']} | **{s['median']:g}** / {s['scale'][1]} | {', '.join(str(x) for x in s['values'])} | {agree} (σ = {s['stdev']:g}) |")
    L.append("")

    L += [f"## {t['strengths']}", ""]
    for i, p in enumerate(m["strengths"], 1):
        title, body = _split_title(_clean(p["point"]))
        L += [f"**S{i}. {title}.**" + (f" {body}" if body else ""), ""]
        L += [_ev(e) for e in p.get("evidence", [])[:1]] + [""]

    L += [f"## {t['weaknesses']}", ""]
    for i, p in enumerate(m["weaknesses"], 1):
        title, body = _split_title(_clean(p["point"]))
        crit = f" · {', '.join(p['criteria'])}" if p.get("criteria") else ""
        L += [f"### W{i} · {'Major' if p['severity'] == 'major' else 'Minor'}{crit}", "", f"**{title}.**" + (f" {body}" if body else ""), ""]
        evs = p.get("evidence", [])[:2]
        if evs:
            quoted = []
            for e in evs:
                quoted += [_ev(e), ">"]
            L += [f"**{t['evidence']}**", ""] + quoted[:-1] + [""]
        if p.get("suggestion"):
            L += [f"**{t['suggestion']}:** {p['suggestion']}", ""]

    if m.get("questions_for_authors"):
        L += [f"## {t['questions']}", ""] + [f"{i}. {q}" for i, q in enumerate(m["questions_for_authors"], 1)] + [""]
    L += [f"## {t['rationale']}", "", m["decision_rationale"], ""]
    if m.get("checklist"):
        L += [f"## {t['checklist']}", "", f"| {t['status']} | {t['item']} | {t['note']} |", "|---|---|---|"]
        L += [f"| **{STATUS.get(c['status'], c['status'])}** | {c['item']} | {c['note'].replace('|', '/')} |" for c in m["checklist"]] + [""]
    if m.get("revision_plan"):
        L += [f"## {t['plan']}", ""]
        n = 0
        for pr in ("must", "should", "could"):
            items = [a for a in m["revision_plan"] if a["priority"] == pr]
            if items:
                L += [f"**{pr.capitalize()}**", ""]
                for a in items:
                    n += 1
                    L.append(f"{n}. {a['action']}")
                L.append("")
    if sem:
        L.append(render_semantic(sem, lang, heading_level=2))

    L += [f"## {t['appendix']}", ""]
    if res.get("related_work"):
        L += [f"<details><summary>{t['related']} ({len(res['related_work'])})</summary>", ""]
        L += [f"- [{r['title']}]({r['url']}) ({r['year']})" for r in res["related_work"]] + ["", "</details>", ""]
    if res.get("unverified_comments"):
        L += [f"<details><summary>{t['unverified']} ({len(res['unverified_comments'])})</summary>", ""]
        L += [f"- ({u['criterion']}, {u['kind']}) {u['point']}" for u in res["unverified_comments"]] + ["", "</details>", ""]
    changed = [a for a in res.get("quality_audit", []) if a["verdict"] != "keep"]
    if changed:
        L += [f"<details><summary>{t['audit']} ({len(changed)})</summary>", ""]
        L += [f"- {a['id']} **{a['verdict']}** ({', '.join(a['problems'])}): {a['original'][:160]}" for a in changed] + ["", "</details>", ""]
    if res.get("corrections"):
        L += [f"<details><summary>{t['corrections']} ({len(res['corrections'])})</summary>", ""]
        for c in res["corrections"]:
            L.append(f"- {c['note']}")
            if c.get("removed"):
                L.append(f"  > {c['removed'][:500]}")
        L += ["", "</details>", ""]
    L.append(f"**{t['usage']}:** {res['seconds']:.0f} s")
    for b, u in res["usage"].items():
        cost = f", ${u['cost_usd']:.2f}" if u.get("cost_usd") else ""
        L.append(f"- {b}: {u['calls']} calls ({u['failures']} retries), {u['input_tokens']:,} input / {u['output_tokens']:,} output tokens{cost}")
    if res.get("failures"):
        L.append(f"- failures: {len(res['failures'])} (see review.json)")
    L += ["", "---", "", f"*{t['disclaimer']} Generated by [ReviewMyPaper](https://github.com/medeirosdev/ReviewMyPaper).*", ""]
    return "\n".join(L)


def render_semantic(sem: dict, lang: str = "en", heading_level: int = 1) -> str:
    t = T.get(lang, T["en"])
    h = "#" * heading_level
    L = [f"{h} {t['semantic']}", ""]
    sc = sem.get("scores")
    if sc:
        cc = sem.get("claim_counts", {})
        L += ["| | |", "|---|---|",
              f"| {t['justif']} | **{sc['justification']} / 100** |",
              f"| {t['readab']} | **{sc['human_readability']} / 100** |",
              "| Claims | " + ", ".join(f"{cc.get(k, 0)} {k}" for k in ("justified", "weak", "unjustified", "overclaim")) + " |", ""]
        bad = [c for c in sem.get("claims", []) if c["status"] != "justified"]
        if bad:
            L += [f"{h}# {t['claims_tbl']}", ""]
            for status in ("overclaim", "unjustified", "weak"):
                group = [c for c in bad if c["status"] == status]
                if group:
                    L += [f"**{status.capitalize()} ({len(group)})**", ""]
                    for c in group:
                        L += [f"- `{c.get('location') or c['section']}` *{c['type']}*: \"{c['quote']}\"", f"  - {t['fix']}: {c['suggestion']}"]
                    L.append("")
        coh = sem.get("coherence", {})
        L += [f"{h}# {t['coh']}", "", coh.get("verdict", ""), ""]
        for key, title in (("promises_not_delivered", t["promises"]), ("logical_gaps", t["gaps"])):
            if coh.get(key):
                L += [f"**{title}**", ""]
                for x in coh[key]:
                    fix = f" {t['fix']}: {x['suggestion']}" if x.get("suggestion") else ""
                    L.append(f"- `{x.get('location') or x.get('section', '')}` {x.get('issue') or x.get('promise')}{fix}")
                L.append("")
        if coh.get("undefined_terms"):
            L += [f"**{t['undef']}:** " + ", ".join(f"`{u['term']}`" for u in coh["undefined_terms"]), ""]
        if coh.get("terminology_inconsistencies"):
            L += [f"**{t['termi']}**", ""] + [f"- {' / '.join(x['variants'])}: {x['suggestion']}" for x in coh["terminology_inconsistencies"]] + [""]
        if coh.get("hard_passages"):
            L += [f"**{t['hard']}**", ""]
            for x in coh["hard_passages"]:
                L += [f"- `{x.get('location') or x.get('section', '')}` {x['problem']}", "",
                      f"  > {x['quote']}", "  >", f"  > *{t['rewrite']}:* {x['rewrite']}", ""]
    r = sem["readability"]
    L += [f"{h}# {t['metrics']}", "", "| Metric | Value |", "|---|---|",
          f"| Flesch Reading Ease ({'Martins et al., PT' if r['language'] == 'pt' else 'EN'}) | {r['flesch']} ({r['flesch_band']}) |",
          f"| Words per sentence | {r['avg_sentence_words']} |",
          f"| Passive-voice ratio | {r['passive_ratio']} |",
          f"| Hedge words per 1,000 words | {r['hedge_per_1k']} |",
          f"| Size | {r['words']:,} words, {r['sentences']:,} sentences |", ""]
    if r["unsupported_strong_claims"]:
        L += [f"**{t['strong']}** ({len(r['unsupported_strong_claims'])})", ""]
        L += [f"- *{f['section']}*, \"{f['detail']}\": {f['text']}" for f in r["unsupported_strong_claims"][:12]] + [""]
    if r["long_sentences"]:
        L += [f"**{t['long']}**", ""] + [f"- *{f['section']}*, {f['detail']}: {f['text'][:220]}…" for f in r["long_sentences"][:6]] + [""]
    if r["acronyms_undefined"]:
        L += [f"**{t['acr']}:** " + ", ".join(f"`{f['detail']}`" for f in r["acronyms_undefined"][:20]), ""]
    if sem.get("latex_lint"):
        L += [f"{h}# {t['lint']}", "", f"| Severity | {t['where']} | Issue |", "|---|---|---|"]
        for i in sem["latex_lint"][:40]:
            where = f"`{i['location']}`" if i.get("location") else ""
            L.append(f"| {i['severity']} | {where} | {i['kind']}: {i['detail'].replace('|', '/')} |")
        L.append("")
    return "\n".join(L)
