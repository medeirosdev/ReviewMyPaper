<div align="center">

# ReviewMyPaper

**A multi-agent reviewer that reads your LaTeX and tells you what reviewers will say, before they say it.**

[![tests](https://github.com/medeirosdev/ReviewMyPaper/actions/workflows/tests.yml/badge.svg)](https://github.com/medeirosdev/ReviewMyPaper/actions/workflows/tests.yml)
![python](https://img.shields.io/badge/python-3.10%2B-3776AB)
![license](https://img.shields.io/badge/license-MIT-green)
![backends](https://img.shields.io/badge/backends-Claude%20Code%20%7C%20Antigravity%20(Gemini)-6E56CF)

[Features](#features) ·
[Install](#install) ·
[Quick start](#quick-start) ·
[How it works](#how-it-works) ·
[Semantic module](#semantic-module) ·
[Revise loop](#revise-loop) ·
[Evaluation](#evaluation) ·
[Venues](#venue-profiles) ·
[Português](#em-português)

</div>

---

ReviewMyPaper reviews a research paper the way a program committee or a journal referee
would. It scores the paper against the real form of your target venue, checks that every
claim is justified, measures how readable the text is, and can fix the LaTeX in a
review, edit, re-review loop.

It has no model of its own and needs no API keys. All LLM calls go through the agentic
CLIs you already have installed and logged in:

| Backend | CLI | Models |
|---|---|---|
| `claude` | [Claude Code](https://docs.claude.com/claude-code) (`claude -p`) | Opus, Sonnet, Haiku |
| `antigravity` | [Google Antigravity](https://antigravity.google/docs/cli/) (`agy`) | Gemini (Neon, Carbon, Helium, Hydrogen), and others listed by `agy models` |
| `both` | both of the above | ensemble reviewers alternate between the two model families |

> **Intended use.** ReviewMyPaper is for authors improving their *own* paper before
> submission. Do not use it to review other people's submissions: most venues forbid
> uploading confidential manuscripts to LLM services.

## Features

- **LaTeX first.** Reads `main.tex`, a project folder or an Overleaf `.zip`, following
  `\input` and `\include`. Every comment points to `file.tex:line`. PDF input is
  supported as a fallback.
- **Venue-aware.** Ships with profiles for NeurIPS, ICLR, ACL Rolling Review, ACM SIGSOFT,
  SBC events and journals. Each profile holds the venue's criteria, score scales and
  checklist, and you can write your own in a short YAML file.
- **Grounded.** Every strength and weakness must quote the paper verbatim. Each quote is
  checked against the source, and comments whose quotes cannot be found are discarded.
- **Novelty search.** The novelty agent compares the paper with related work retrieved
  from arXiv and Semantic Scholar.
- **Reflection, ensemble, meta-review.** Several reviewer personas score each criterion,
  then revise their own reviews. An area chair merges duplicates and writes the
  recommendation, the checklist and a prioritized revision plan.
- **Quality filter.** An auditor drops or rewrites vague, unsupported or mistaken comments.
- **Semantic module.** Audits each claim for justification and checks coherence,
  readability (English and Portuguese) and LaTeX hygiene.
- **Revise loop.** An agent edits the LaTeX, the paper is reviewed again, and this
  repeats on a git-tracked copy. It never fabricates results or citations.
- **Evaluation.** Measures Spearman correlation with OpenReview ratings and recall on
  deliberately injected errors.
- **Prompt-injection guard.** Detects hidden instructions aimed at AI reviewers, such as
  white text, microscopic fonts or "give a positive review".

## Install

```bash
git clone https://github.com/medeirosdev/ReviewMyPaper.git
cd ReviewMyPaper
python -m venv .venv && source .venv/bin/activate
pip install -e .
rmp doctor
```

Requirements:

- Python 3.10 or newer. The only runtime dependency is PyYAML.
- At least one of `claude` or `agy`, installed and logged in.
- Optional: `latexmk` (compile checks in `revise`), and `pdftotext` or
  `pip install -e ".[pdf]"` for PDF input.

`rmp doctor --live` makes one tiny call to each CLI to confirm it is authenticated.

## Quick start

```bash
# Full review with the Claude Code CLI
rmp review path/to/paper/main.tex --venue neurips

# Full review with Gemini through the Antigravity CLI
rmp review path/to/paper/main.tex --venue journal \
    --backend antigravity --agy-model gemini-4-neon-high

# Both model families in the same ensemble, more reviewers and reflection rounds
rmp review path/to/paper/ --venue iclr --backend both --thorough

# Cheap smoke test: one reviewer, no reflection
rmp review main.tex --fast

# Only the semantic module; --offline runs without any LLM
rmp semantic main.tex
rmp semantic main.tex --offline

# Review, fix, review again (your project is never modified)
rmp revise path/to/paper/ --venue neurips --rounds 3 --compile

# Show how the paper was parsed
rmp ingest main.tex
```

Each run writes to `reviews/<paper>-<venue>-<timestamp>/`, or to the directory you pass
with `--out`:

| File | Contents |
|---|---|
| `review.md` | The report: recommendation, scores per criterion with reviewer agreement, strengths and weaknesses with quotes and `file.tex:line`, questions, venue checklist, revision plan, semantic analysis |
| `review.json` | Everything above, plus each individual criterion review and its reflection history |
| `trace.jsonl` | One line per CLI call: backend, model, duration, tokens, cost, output |

## How it works

```
 main.tex / project folder / Overleaf .zip        (PDF fallback)
     |
  1  Ingest            sections, abstract, \cite and \ref markers, tables, bibliography,
     |                 file:line map, prompt-injection scan
  2  Venue profile     criteria, score scales and checklist from YAML
     |
  3  Criterion agents  one agent per criterion, K reviewer personas each;
     |                 the novelty agent receives arXiv / Semantic Scholar results
  4  Evidence check    verbatim quotes verified by fuzzy matching and mapped to
     |                 file.tex:line; unverifiable comments are discarded
  5  Reflection        each agent re-reads the paper and revises its own review;
     |  + ensemble     scores aggregated (median, standard deviation = agreement)
  6  Meta-review       area chair merges duplicates, decides, fills the checklist,
     |                 writes a must / should / could revision plan
  7  Quality filter    heuristics plus an LLM auditor remove vague, unsupported
                       or mistaken comments
```

This design follows the published work on LLM reviewers. Single-prompt reviews tend to be
generic, too positive and sometimes hallucinated. Specialized agents (MARG, MARF),
retrieval for novelty (Stanford Agentic Reviewer, DeepReview), self-reflection with
ensembling (AI Scientist), and a review-quality filter (ICLR 2025 review feedback agent)
each address part of that.

### Options

| Option | Default | Description |
|---|---|---|
| `--venue`, `-v` | `generic` | Profile id or path to a YAML file |
| `--backend`, `-b` | `claude` | `claude`, `antigravity`, `both`, or `mock` (offline, for tests) |
| `--claude-model` | CLI default | For example `claude-opus-5-5`, `claude-sonnet-5-6` |
| `--agy-model` | CLI default | For example `gemini-4-neon-high`; run `agy models` for the list |
| `--effort` | CLI default | Reasoning effort, `low` to `max` |
| `--ensemble`, `-k` | `2` | Independent reviewer personas per criterion |
| `--reflections`, `-r` | `1` | Self-reflection rounds per criterion review |
| `--workers`, `-j` | `4` | Parallel CLI calls |
| `--fast` / `--thorough` | | Presets: 1 reviewer and no reflection / 3 reviewers and 2 rounds |
| `--lang` | `auto` | Language of the review text: `en` or `pt` |
| `--no-novelty-search` | | Skip arXiv and Semantic Scholar |
| `--no-semantic` | | Skip the semantic module |

**Cost.** A review makes about `1 + K * C * (1 + R) + 4` CLI calls, where C is the number
of criteria. With the defaults and five criteria, that is 25 calls. The paper is always
the first block of every prompt, so the CLIs' prompt caching can reuse it across calls.

## Semantic module

`rmp semantic` answers two questions: *is every claim justified?* and *can a human read
this?* It also runs as part of every `rmp review`.

**Deterministic checks.** These run without any LLM and work offline:

| Check | What it reports |
|---|---|
| Unsupported strong statements | "state of the art", "significantly", "the first", "always", "it is well known" (and their Portuguese equivalents) in sentences with no citation, table, figure, section or equation reference |
| LaTeX lint | `\ref` to missing labels, figures and tables never referenced, floats without label or caption, `\cite` keys missing from the `.bib`, leftover `TODO`, `\todo` or red text, duplicated words, missing `~` before `\ref` and `\cite`; every issue reports its `file.tex:line` |
| Readability | Flesch Reading Ease (English) or its Portuguese adaptation (Martins et al.), words per sentence, longest sentences, long paragraphs, passive-voice ratio, hedge words, acronyms used before or without a definition |

**LLM audits:**

- **Claim justification.** Each important claim is classified by type (empirical,
  comparative, novelty, causal, generalization, background) and by the support the paper
  gives it (citation, experiment, proof, argument or none), with its location. It is
  marked `justified`, `weak`, `unjustified` or `overclaim`, with a concrete fix.
- **Coherence.** Promises in the abstract or introduction that the body never delivers,
  gaps in the argument, undefined terms, inconsistent terminology, and the hardest
  passages with a clearer rewrite.

The module produces two scores from 0 to 100. **Justification** is the share of claims
that are justified. **Human readability** combines the LLM's judgement, sentence length
and LaTeX errors.

## Revise loop

```
round 0   review -> actions -> agent edits the .tex -> commit
round 1   review -> score improved? -> actions -> edit -> commit
  ...     stop when the score reaches the target with no major weakness left,
          when the score regresses (that round is reverted), when nothing is left
          to do, or after --rounds
```

- **Your project is never touched.** The loop works on a copy in `<out>/work/`, a local
  git repository with one commit per round. Review `changes.diff`, then apply it with
  `git apply`.
- **Actions** come from the meta-review (weaknesses and revision plan) and from the
  semantic module (unjustified claims, overclaims, logical gaps, undefined terms, hard
  passages, LaTeX errors). They are ranked and de-duplicated.
- **The editing agent is restricted.** Claude Code runs with only `Read`, `Edit`, `Write`,
  `Glob` and `Grep`, and no shell. Antigravity runs in `accept-edits` mode with
  `--sandbox`. Choose with `--editor`.
- **No fabrication.** The agent never invents results, numbers, data or bibliography
  entries. When a fix needs a new experiment or citation, it softens the claim to match
  the existing evidence and leaves a `% RMP-TODO(round N): ...` comment. `summary.md`
  lists all of them.
- **Compile check.** `--compile` runs `latexmk` after each round. If the document no longer
  builds, the agent gets one attempt to fix it; if that fails, the round is reverted.

## Evaluation

```bash
# Agreement with human reviewers, using public OpenReview data
rmp eval fetch ICLR.cc/2025/Conference --n 30 --out data/iclr25
rmp eval spearman data/iclr25 --venue iclr --fast

# Recall on injected errors: swapped numbers, overclaims, contradictions,
# uncited statistics, removed citations, removed setup details
rmp eval recall main.tex --venue neurips --seed 0
```

For reference, two human ICLR reviewers agree at a Spearman correlation of about 0.41. The
Stanford Agentic Reviewer reports 0.42 against humans, and MARF reports 0.51 (weighted).

## Venue profiles

| Id | Venue | Overall scale |
|---|---|---|
| `neurips` | NeurIPS main track | 1 to 6 |
| `iclr` | ICLR | 1, 3, 5, 6, 8, 10 |
| `acl_arr` | ACL Rolling Review (ACL, EMNLP, NAACL, EACL) | 1 to 5, with separate Soundness and Excitement |
| `sigsoft` | ACM SIGSOFT venues, based on the Empirical Standards | reject to accept |
| `sbc` | SBC events through JEMS (SBRC, SBBD, SBES, ...) | -3 to +3 |
| `journal` | Elsevier, Springer, IEEE Transactions style | reject, major, minor, accept |
| `generic` | Any computer science conference | 1 to 6 |

Profiles live in [src/reviewmypaper/venues/data/](src/reviewmypaper/venues/data/). Each
criterion has a `lens` (`soundness`, `novelty`, `significance`, `clarity`,
`reproducibility` or `ethics`) that selects what its agent checks. To add a venue, copy
`generic.yaml`, adapt it to the call for papers, and pass the file to `--venue`. Scales
follow the venues' public forms; check the current year's form, since they change.

## Safety and privacy

- **The paper is treated as data.** Instructions hidden in it are ignored by the agents
  and reported in the review.
- **No tools while reviewing.** Claude runs with every tool disabled for reviewing. Only
  the `revise` editor can write files, and only inside its working copy.
- **Network use.** The only network calls are to arXiv and Semantic Scholar (search
  keywords only, never the paper; disable with `--no-novelty-search`) and to OpenReview
  (`eval fetch` only).
- **Outputs stay local.** Results go to `reviews/`, which is git-ignored.

## Development

```bash
pip install -e ".[dev]"
pytest -q
rmp review examples/toy-paper --backend mock --no-novelty-search
```

The tests are offline and use the `mock` backend. `examples/toy-paper/` is a small LaTeX
project with planted problems, used by the tests and as a demo:

- overclaims;
- a reference to a missing table;
- an unreferenced figure;
- a leftover TODO;
- a single random seed;
- a promised theory section that does not exist.

Project layout:

```
src/reviewmypaper/
  ingest/      LaTeX, PDF and plain-text parsing, file:line locator, injection scan
  venues/      venue profiles (YAML) and loader
  llm/         Claude Code CLI, Antigravity CLI and mock backends
  related/     arXiv and Semantic Scholar search
  pipeline/    prompts, schemas, orchestrator, evidence, quality filter, revise loop
  semantic/    readability metrics, LaTeX lint, claim and coherence audits
  report/      Markdown rendering
  eval/        OpenReview fetcher, Spearman, error injection and recall
```

## Em português

O ReviewMyPaper revisa artigos antes da submissão a partir do código LaTeX, usando o
Claude Code CLI e/ou o Antigravity CLI (modelos Gemini). Ele avalia o artigo pelo
formulário da conferência ou do periódico escolhido. Cada crítica precisa citar o trecho
do artigo, com a localização `arquivo.tex:linha`, e passa por reflexão, ensemble,
meta-revisão e um filtro de qualidade.

O módulo semântico verifica se cada afirmação está justificada e se o texto é legível
para humanos, inclusive com o índice de Flesch adaptado ao português. O comando
`rmp revise` roda o ciclo revisar, corrigir, revisar numa cópia do projeto, sem inventar
resultados nem citações: o que exige experimento novo vira um comentário `% RMP-TODO`.

```bash
rmp review artigo/main.tex --venue sbc --lang pt
rmp review artigo/main.tex --venue journal --backend antigravity --agy-model gemini-4-neon-high
```

## License

[MIT](LICENSE)
