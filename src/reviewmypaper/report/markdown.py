"""Render review / semantic results as Markdown (English or Portuguese headings)."""

from __future__ import annotations

T = {
    "en": {
        "review": "Pre-submission review", "venue": "Venue", "rec": "Recommendation", "conf": "Confidence",
        "implied": "criteria-implied", "summary": "Summary", "contrib": "Claimed contributions",
        "scores": "Scores by criterion", "crit": "Criterion", "median": "Median", "values": "Reviewers",
        "agree": "Agreement", "strengths": "Strengths", "weaknesses": "Weaknesses", "questions": "Questions for the authors",
        "rationale": "Decision rationale", "checklist": "Venue checklist", "plan": "Revision plan",
        "semantic": "Semantic analysis: justification & human readability", "justif": "Claim justification",
        "readab": "Human readability", "claims_tbl": "Claims that need work", "status": "Status", "fix": "Fix",
        "coh": "Coherence", "promises": "Promises not delivered", "gaps": "Logical gaps", "undef": "Undefined terms",
        "termi": "Inconsistent terminology", "hard": "Hard-to-read passages", "metrics": "Metrics", "lint": "LaTeX lint",
        "strong": "Strong statements without citation/figure/table support", "long": "Longest sentences",
        "security": "Security warnings", "related": "Related work retrieved", "appendix": "Appendix",
        "unverified": "Discarded comments (quotes not found in the paper)", "usage": "Run statistics",
        "grounding": "Evidence grounding", "suggestion": "Suggestion", "accept": "above acceptance threshold",
        "reject": "below acceptance threshold", "audit": "Quality audit",
    },
    "pt": {
        "review": "Revisão pré-submissão", "venue": "Venue", "rec": "Recomendação", "conf": "Confiança",
        "implied": "implícita pelos critérios", "summary": "Resumo", "contrib": "Contribuições alegadas",
        "scores": "Notas por critério", "crit": "Critério", "median": "Mediana", "values": "Revisores",
        "agree": "Concordância", "strengths": "Pontos fortes", "weaknesses": "Pontos fracos", "questions": "Perguntas aos autores",
        "rationale": "Justificativa da decisão", "checklist": "Checklist da venue", "plan": "Plano de revisão",
        "semantic": "Análise semântica: justificativa e legibilidade humana", "justif": "Justificativa das afirmações",
        "readab": "Legibilidade humana", "claims_tbl": "Afirmações que precisam de ajuste", "status": "Status", "fix": "Correção",
        "coh": "Coerência", "promises": "Promessas não cumpridas", "gaps": "Lacunas lógicas", "undef": "Termos não definidos",
        "termi": "Terminologia inconsistente", "hard": "Trechos difíceis de ler", "metrics": "Métricas", "lint": "Lint do LaTeX",
        "strong": "Afirmações fortes sem citação/figura/tabela", "long": "Frases mais longas",
        "security": "Alertas de segurança", "related": "Trabalhos relacionados encontrados", "appendix": "Apêndice",
        "unverified": "Comentários descartados (citações não encontradas no artigo)", "usage": "Estatísticas da execução",
        "grounding": "Ancoragem em evidências", "suggestion": "Sugestão", "accept": "acima do limiar de aceite",
        "reject": "abaixo do limiar de aceite", "audit": "Auditoria de qualidade",
    },
}
ICON = {"met": "✅", "partially": "🟡", "not_met": "❌", "not_applicable": "➖", "justified": "✅", "weak": "🟡", "unjustified": "❌", "overclaim": "⚠️"}


def _ev(e: dict) -> str:
    loc = f" — `{e['location']}`" if e.get("location") else (f" — {e.get('section')}" if e.get("section") else "")
    return f'  > "{e["quote"]}"{loc}'


def render_review(res: dict) -> str:
    lang = res.get("output_language", "en")
    t = T.get(lang, T["en"])
    m, v = res["meta"], res["venue"]
    labels = {int(k): s for k, s in (v.get("overall_labels") or {}).items()}
    ov = m["overall"]
    side = t["accept"] if ov >= v["accept_threshold"] else t["reject"]
    L = [f"# {t['review']}: {res['paper']['title'] or res['paper']['source']}", ""]
    L.append(f"**{t['venue']}:** {v['name']}  ")
    L.append(f"**{t['rec']} ({v['overall_name']}):** **{ov}** — {labels.get(ov, '')} ({side}; {t['implied']}: {res.get('criteria_implied_overall')})  ")
    L.append(f"**{t['conf']}:** {m['confidence']}  ")
    g = res.get("grounding", {})
    L.append(f"**{t['grounding']}:** {g.get('verified', 0)}/{g.get('total', 0)}")
    if res.get("security"):
        L += ["", f"> ⚠️ **{t['security']}:** {len(res['security'])} — " + "; ".join(f"{s['kind']}: {s['detail']}" for s in res["security"][:5])]
    L += ["", f"## {t['summary']}", m["summary"], ""]
    if res["contributions"].get("contributions"):
        L += [f"**{t['contrib']}:**"] + [f"- {c}" for c in res["contributions"]["contributions"]] + [""]

    L += [f"## {t['scores']}", "", f"| {t['crit']} | {t['median']} | {t['values']} | {t['agree']} |", "|---|---|---|---|"]
    for s in res["scores"].values():
        agree = "high" if s["stdev"] <= 0.5 else ("medium" if s["stdev"] <= 1 else "LOW")
        L.append(f"| {s['name']} | **{s['median']:g}** / {s['scale'][1]} | {s['values']} | {agree} (σ={s['stdev']}) |")
    L.append("")

    L += [f"## {t['strengths']}"]
    for p in m["strengths"]:
        L.append(f"- {p['point']}" + (f" _(×{p['support']})_" if p.get("support", 0) > 1 else ""))
        L += [_ev(e) for e in p.get("evidence", [])[:1]]
    L += ["", f"## {t['weaknesses']}"]
    for i, p in enumerate(m["weaknesses"], 1):
        tag = "🔴 MAJOR" if p["severity"] == "major" else "🟠 minor"
        crit = f" [{', '.join(p.get('criteria', []))}]" if p.get("criteria") else ""
        L.append(f"{i}. **{tag}**{crit} {p['point']}")
        L += [_ev(e) for e in p.get("evidence", [])[:2]]
        if p.get("suggestion"):
            L.append(f"  - 💡 _{t['suggestion']}:_ {p['suggestion']}")
    if m.get("questions_for_authors"):
        L += ["", f"## {t['questions']}"] + [f"- {q}" for q in m["questions_for_authors"]]
    L += ["", f"## {t['rationale']}", m["decision_rationale"], ""]
    if m.get("checklist"):
        L += [f"## {t['checklist']}"] + [f"- {ICON.get(c['status'], '')} {c['item']} — {c['note']}" for c in m["checklist"]] + [""]
    if m.get("revision_plan"):
        L += [f"## {t['plan']}"]
        for pr in ("must", "should", "could"):
            L += [f"- **[{pr.upper()}]** {a['action']}" for a in m["revision_plan"] if a["priority"] == pr]
        L.append("")
    if res.get("semantic"):
        L.append(render_semantic(res["semantic"], lang, heading_level=2))

    L += [f"## {t['appendix']}", ""]
    if res.get("related_work"):
        L += [f"<details><summary>{t['related']} ({len(res['related_work'])})</summary>", ""]
        L += [f"- [{r['title']}]({r['url']}) ({r['year']})" for r in res["related_work"]] + ["", "</details>", ""]
    if res.get("unverified_comments"):
        L += [f"<details><summary>{t['unverified']} ({len(res['unverified_comments'])})</summary>", ""]
        L += [f"- ({u['criterion']}, {u['kind']}) {u['point']}" for u in res["unverified_comments"]] + ["", "</details>", ""]
    if res.get("quality_audit"):
        changed = [a for a in res["quality_audit"] if a["verdict"] != "keep"]
        if changed:
            L += [f"<details><summary>{t['audit']} ({len(changed)})</summary>", ""]
            L += [f"- {a['id']} **{a['verdict']}** ({', '.join(a['problems'])}): {a['original'][:160]}" for a in changed] + ["", "</details>", ""]
    L += [f"**{t['usage']}:** {res['seconds']}s"]
    for b, u in res["usage"].items():
        cost = f", ${u['cost_usd']:.2f}" if u.get("cost_usd") else ""
        L.append(f"- {b}: {u['calls']} calls ({u['failures']} retries/failures), {u['input_tokens']:,} in / {u['output_tokens']:,} out tokens{cost}")
    if res.get("failures"):
        L.append(f"- failures: {len(res['failures'])} (see review.json)")
    L += ["", "_Generated by [ReviewMyPaper](https://github.com/medeirosdev/ReviewMyPaper). This is automated feedback to improve a paper before submission, not a substitute for peer review._"]
    return "\n".join(L)


def render_semantic(sem: dict, lang: str = "en", heading_level: int = 1) -> str:
    t = T.get(lang, T["en"])
    h = "#" * heading_level
    L = [f"{h} {t['semantic']}", ""]
    sc = sem.get("scores")
    if sc:
        L += [f"**{t['justif']}:** {sc['justification']}/100  ", f"**{t['readab']}:** {sc['human_readability']}/100", ""]
        cc = sem.get("claim_counts", {})
        L.append(" · ".join(f"{ICON[k]} {k}: {cc.get(k, 0)}" for k in ("justified", "weak", "unjustified", "overclaim")))
        L.append("")
        bad = [c for c in sem.get("claims", []) if c["status"] != "justified"]
        if bad:
            L += [f"{h}# {t['claims_tbl']}", ""]
            for c in bad:
                loc = f" `{c['location']}`" if c.get("location") else f" ({c['section']})"
                L.append(f"- {ICON[c['status']]} **{c['status']}** [{c['type']}]{loc}: \"{c['quote']}\"")
                L.append(f"  - {t['fix']}: {c['suggestion']}")
            L.append("")
        coh = sem.get("coherence", {})
        L += [f"{h}# {t['coh']}", "", coh.get("verdict", ""), ""]
        for key, title in (("promises_not_delivered", t["promises"]), ("logical_gaps", t["gaps"])):
            if coh.get(key):
                L += [f"**{title}**"]
                for x in coh[key]:
                    loc = f" `{x['location']}`" if x.get("location") else f" ({x.get('section', '')})"
                    L.append(f"- {x.get('issue') or x.get('promise')}{loc}" + (f" — {x['suggestion']}" if x.get("suggestion") else ""))
                L.append("")
        if coh.get("undefined_terms"):
            L += [f"**{t['undef']}:** " + ", ".join(f"`{u['term']}`" for u in coh["undefined_terms"]), ""]
        if coh.get("terminology_inconsistencies"):
            L += [f"**{t['termi']}**"] + [f"- {' / '.join(x['variants'])} → {x['suggestion']}" for x in coh["terminology_inconsistencies"]] + [""]
        if coh.get("hard_passages"):
            L += [f"**{t['hard']}**"]
            for x in coh["hard_passages"]:
                loc = f" `{x['location']}`" if x.get("location") else ""
                L += [f"- {x['problem']}{loc}", f"  > {x['quote']}", f"  ✏️ {x['rewrite']}"]
            L.append("")
    r = sem["readability"]
    L += [f"{h}# {t['metrics']}", "",
          f"- Flesch ({'Martins et al. PT' if r['language'] == 'pt' else 'EN'}): **{r['flesch']}** — {r['flesch_band']}",
          f"- words / sentence: {r['avg_sentence_words']} · passive ratio: {r['passive_ratio']} · hedges per 1k words: {r['hedge_per_1k']}",
          f"- {r['words']:,} words, {r['sentences']:,} sentences", ""]
    if r["unsupported_strong_claims"]:
        L += [f"**{t['strong']}** ({len(r['unsupported_strong_claims'])})"] + [f"- ({f['section']}) _{f['detail']}_: {f['text']}" for f in r["unsupported_strong_claims"][:12]] + [""]
    if r["long_sentences"]:
        L += [f"**{t['long']}**"] + [f"- ({f['section']}, {f['detail']}) {f['text'][:200]}…" for f in r["long_sentences"][:6]] + [""]
    if r["acronyms_undefined"]:
        L += ["**Acronyms**: " + ", ".join(f"`{f['detail']}`" for f in r["acronyms_undefined"][:20]), ""]
    if sem.get("latex_lint"):
        L += [f"{h}# {t['lint']}", ""]
        for i in sem["latex_lint"][:40]:
            icon = {"error": "❌", "warning": "⚠️", "info": "ℹ️"}[i["severity"]]
            loc = f" `{i['location']}`" if i.get("location") else ""
            L.append(f"- {icon} {i['kind']}{loc}: {i['detail']}")
        L.append("")
    return "\n".join(L)
