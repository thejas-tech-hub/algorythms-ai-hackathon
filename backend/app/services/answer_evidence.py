"""Local rubric checks. These signals cannot certify arbitrary factual claims."""
from __future__ import annotations

import re

# Match complete assertions rather than the occurrence of related nouns. Keep
# negation and clause boundaries: "RAM does not retain data" is a correction.
_VOLATILE = re.compile(
    r"\b(?:ram|volatile memory|in[ -]memory (?:list|data|storage))\s+"
    r"(?:(?:will|can|always|still)\s+)*(?:retain|keep|preserve|store|survive|persist)\w*"
    r"\b(?:(?!\b(?:not|until|before|unless|without|but)\b)[^.;!?\n]){0,55}\b(?:power (?:loss|failure|outage)|power (?:is )?(?:off|lost)|"
    r"(?:reboot|restart|shutdown)s?)\b"
)
_MUTABILITY = re.compile(
    r"\b(lists?|tuples?)\s+(?:is|are)\s+(not\s+)?(im)?mutable\b"
)
MEMORY_ERROR = "Ordinary RAM loses its contents when power is removed."
TYPE_ERROR = "Python lists are mutable and tuples are immutable."


_PERSISTENCE = re.compile(
    r"\b(?:data|records?|state|values?) (?:held |stored |saved )?(?:only )?in (?:ordinary )?ram "
    r"(?:(?:will|can|always|still) )*(?:survives?|persists?) (?:a |an |after |across )*"
    r"(?:power loss|restart|reboot)\b"
)
_EXPLANATION = re.compile(
    r"\b(?:is|are|was|has|use|can|would|with|to|by|for|in|the|then|because|if|on|run|"
    r"install|create|add|select|configure|activate|verify|test|compare|store|keep|connect|"
    r"build|deploy|check|reduces?|isolates?|prevents?|avoids?|supports?|requires?)\b"
    r"|\w+\s*\([^)]*\)|\w+ -m "
)


def is_explanation(answer: str, prompt: str) -> bool:
    """Exclude bare terms and copied questions without demanding a long answer."""
    words = re.findall(r"\w+", answer.casefold())
    question = re.findall(r"\w+", prompt.casefold())
    if question and " ".join(question) in " ".join(words):
        return False
    return len(set(words)) >= 3 and bool(_EXPLANATION.search(answer.casefold()))


def check_claims(text: str) -> list[str]:
    """Flag known contradictions, leaving unrecognized claims unverified."""
    issues = []
    for clause in re.split(r"[.!?;\n]+", text.casefold()):
        if re.search(r"\b(?:false|incorrect|wrong|myth|mistake)\b", clause):
            continue
        if _VOLATILE.search(clause) or _PERSISTENCE.search(clause):
            issues.append(MEMORY_ERROR)
        for subject, negated, immutable in _MUTABILITY.findall(clause):
            if (subject.startswith("tuple")) != (bool(immutable) != bool(negated)):
                issues.append(TYPE_ERROR)
    return list(dict.fromkeys(issues))


# A reason needs an explanation following the connector. A keyword by
# itself, e.g. "trade-off", is not an explanation.
_REASON = re.compile(
    r"\b(?:because|therefore|so that|so|since|avoids?|prevents?|reduces?|"
    r"instead of|compared (?:to|with)|rather than|however|but|versus|"
    r"trade[ -]?offs?|if|when)\b[:, ]+(?:[\w'-]+\s+){2}[\w'-]+"
)
_EXAMPLE = re.compile(
    r"\b(?:for example|for instance|in practice|e\.g\.|such as|"
    r"first|then|verify|check|measure|simulate|run|test|deploy|"
    r"install|activate|configure|select|restart|implement|connect)\b"
)
_COMMAND = re.compile(r"\b(?:python3? -m|pip install|ollama (?:pull|run|list)|git (?:add|commit|push)|npm (?:run|create))\b")


def supporting_scores(text: str, has_match: bool) -> tuple[float, float]:
    """Bound credit for form when an answer has no relevant evidence."""
    reasons = len({m.group().split()[0] for m in _REASON.finditer(text)})
    examples = len(set(_EXAMPLE.findall(text)))
    concrete = bool(_COMMAND.search(text))
    reasoning = min(100, reasons * 40 + (20 if reasons and examples else 0))
    practical = min(100, 35 * examples + 45 * concrete)
    limit = 100 if has_match else 30
    return min(limit, reasoning), min(limit, practical)


def corrected_claims(answer: str) -> set[str]:
    """Require an explicit correction. A different good answer is insufficient."""
    text = answer.casefold()
    corrections = set()
    if re.search(
        r"\bram (?:is volatile|loses (?:its )?(?:data|contents|state)|"
        r"(?:does not|doesn't|cannot|can't) (?:retain|keep|preserve) (?:its )?(?:data|contents))\b",
        text,
    ):
        corrections.add(MEMORY_ERROR)
    if re.search(r"\blists? (?:is|are) mutable\b", text) and re.search(
        r"\btuples? (?:is|are) immutable\b", text
    ):
        corrections.add(TYPE_ERROR)
    return corrections.difference(check_claims(text))


def affirmative_steps(text: str) -> str:
    """Do not credit a procedure the candidate explicitly refuses to perform."""
    return re.sub(
        r"\b(?:not|never|don't|won't|wouldn't|didn't|cannot|can't|skip)\s+"
        r"(?:install|configure|create|activate|verify|test|connect|deploy|validate|download|check)\w*"
        r"\b[^.;!?\n]*",
        " ", text,
    )
