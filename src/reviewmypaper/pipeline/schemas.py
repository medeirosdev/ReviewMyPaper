"""JSON schemas enforced on every CLI call (``--json-schema``)."""

from __future__ import annotations

from reviewmypaper.venues import Scale

EVIDENCE = {
    "type": "object",
    "properties": {
        "quote": {"type": "string", "description": "Verbatim excerpt (8-40 words) copied from the paper."},
        "section": {"type": "string"},
    },
    "required": ["quote", "section"],
}

POINT = {
    "type": "object",
    "properties": {
        "point": {"type": "string"},
        "severity": {"type": "string", "enum": ["major", "minor"]},
        "evidence": {"type": "array", "items": EVIDENCE},
        "suggestion": {"type": "string", "description": "Concrete, actionable fix."},
    },
    "required": ["point", "severity", "evidence", "suggestion"],
}

CONTRIBUTIONS = {
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "paper_type": {
            "type": "string",
            "enum": ["empirical", "theoretical", "systems", "dataset_benchmark", "survey", "position", "other"],
        },
        "contributions": {"type": "array", "items": {"type": "string"}},
        "claimed_novelty": {"type": "array", "items": {"type": "string"}},
        "search_queries": {
            "type": "array",
            "items": {"type": "string"},
            "description": "3-5 short keyword queries (4-8 words) to find the closest prior work.",
        },
        "field": {"type": "string"},
    },
    "required": ["summary", "paper_type", "contributions", "claimed_novelty", "search_queries", "field"],
}


def criterion_review(scale: Scale) -> dict:
    return {
        "type": "object",
        "properties": {
            "score": {"type": "integer", "minimum": scale.min, "maximum": scale.max},
            "justification": {"type": "string"},
            "strengths": {"type": "array", "items": POINT},
            "weaknesses": {"type": "array", "items": POINT},
            "questions": {"type": "array", "items": {"type": "string"}},
        },
        "required": ["score", "justification", "strengths", "weaknesses", "questions"],
    }


def reflection(scale: Scale) -> dict:
    s = criterion_review(scale)
    s = {**s, "properties": {**s["properties"], "changes": {"type": "string"}}}
    s["required"] = s["required"] + ["changes"]
    return s


def meta_review(overall: Scale, confidence: Scale) -> dict:
    return {
        "type": "object",
        "properties": {
            "summary": {"type": "string"},
            "strengths": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {"point": {"type": "string"}, "source_ids": {"type": "array", "items": {"type": "string"}}},
                    "required": ["point", "source_ids"],
                },
            },
            "weaknesses": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "point": {"type": "string"},
                        "severity": {"type": "string", "enum": ["major", "minor"]},
                        "source_ids": {"type": "array", "items": {"type": "string"}},
                        "suggestion": {"type": "string"},
                    },
                    "required": ["point", "severity", "source_ids", "suggestion"],
                },
            },
            "questions_for_authors": {"type": "array", "items": {"type": "string"}},
            "overall": {"type": "integer", "minimum": overall.min, "maximum": overall.max},
            "confidence": {"type": "integer", "minimum": confidence.min, "maximum": confidence.max},
            "decision_rationale": {"type": "string"},
            "checklist": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "item": {"type": "string"},
                        "status": {"type": "string", "enum": ["met", "partially", "not_met", "not_applicable"]},
                        "note": {"type": "string"},
                    },
                    "required": ["item", "status", "note"],
                },
            },
            "revision_plan": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "action": {"type": "string"},
                        "priority": {"type": "string", "enum": ["must", "should", "could"]},
                    },
                    "required": ["action", "priority"],
                },
            },
        },
        "required": [
            "summary", "strengths", "weaknesses", "questions_for_authors", "overall",
            "confidence", "decision_rationale", "checklist", "revision_plan",
        ],
    }


QUALITY = {
    "type": "object",
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "verdict": {"type": "string", "enum": ["keep", "rewrite", "drop"]},
                    "problems": {
                        "type": "array",
                        "items": {
                            "type": "string",
                            "enum": [
                                "vague", "not_actionable", "unsupported", "misunderstands_paper",
                                "unprofessional", "duplicate", "out_of_scope", "demands_different_study",
                            ],
                        },
                    },
                    "rewritten": {"type": "string", "description": "Improved text when verdict is rewrite, else empty."},
                },
                "required": ["id", "verdict", "problems", "rewritten"],
            },
        }
    },
    "required": ["items"],
}

CLAIMS = {
    "type": "object",
    "properties": {
        "claims": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "claim": {"type": "string"},
                    "quote": {"type": "string"},
                    "section": {"type": "string"},
                    "type": {
                        "type": "string",
                        "enum": ["empirical", "comparative", "novelty", "theoretical", "causal", "generalization", "background_fact"],
                    },
                    "support": {"type": "string", "enum": ["citation", "experiment", "proof", "argument", "none"]},
                    "support_detail": {"type": "string", "description": "Where the support is (table/figure/section/reference)."},
                    "status": {"type": "string", "enum": ["justified", "weak", "unjustified", "overclaim"]},
                    "suggestion": {"type": "string"},
                },
                "required": ["claim", "quote", "section", "type", "support", "support_detail", "status", "suggestion"],
            },
        }
    },
    "required": ["claims"],
}

COHERENCE = {
    "type": "object",
    "properties": {
        "readability": {"type": "integer", "minimum": 1, "maximum": 5},
        "verdict": {"type": "string"},
        "promises_not_delivered": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"promise": {"type": "string"}, "quote": {"type": "string"}, "section": {"type": "string"}, "issue": {"type": "string"}},
                "required": ["promise", "quote", "section", "issue"],
            },
        },
        "logical_gaps": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"issue": {"type": "string"}, "quote": {"type": "string"}, "section": {"type": "string"}, "suggestion": {"type": "string"}},
                "required": ["issue", "quote", "section", "suggestion"],
            },
        },
        "undefined_terms": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"term": {"type": "string"}, "quote": {"type": "string"}, "section": {"type": "string"}},
                "required": ["term", "quote", "section"],
            },
        },
        "terminology_inconsistencies": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"variants": {"type": "array", "items": {"type": "string"}}, "suggestion": {"type": "string"}},
                "required": ["variants", "suggestion"],
            },
        },
        "hard_passages": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"quote": {"type": "string"}, "section": {"type": "string"}, "problem": {"type": "string"}, "rewrite": {"type": "string"}},
                "required": ["quote", "section", "problem", "rewrite"],
            },
        },
    },
    "required": ["readability", "verdict", "promises_not_delivered", "logical_gaps", "undefined_terms", "terminology_inconsistencies", "hard_passages"],
}

DETECTION = {
    "type": "object",
    "properties": {
        "results": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "error_id": {"type": "string"},
                    "detected": {"type": "boolean"},
                    "matching_comment_ids": {"type": "array", "items": {"type": "string"}},
                    "rationale": {"type": "string"},
                },
                "required": ["error_id", "detected", "matching_comment_ids", "rationale"],
            },
        }
    },
    "required": ["results"],
}
