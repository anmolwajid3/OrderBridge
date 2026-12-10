"""Combine the rule-based reader and the AI reader.

* Fixed-format fields (numbers, codes, dates): both readers must agree.
  If they disagree we keep the rule value and flag the order for review.
* Free-text fields: the rule value is preferred when it exists (it is a
  literal copy of the PDF); otherwise the AI value is used.
* Fields only the AI can produce (short title, manufacturer): AI value.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field


def normalize(value: str) -> str:
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.sub(r"[\s\-\.,:/]+", "", text).lower()


def same(a: str, b: str) -> bool:
    na, nb = normalize(a), normalize(b)
    if na == nb:
        return True
    # "HSM GmbH + Co. KG" vs "HSM GmbH + Co KG Frickingen" -> containment is fine for names
    return bool(na) and bool(nb) and (na in nb or nb in na) and min(len(na), len(nb)) >= 6


@dataclass
class MergeResult:
    fields: dict[str, str] = field(default_factory=dict)
    sources: dict[str, str] = field(default_factory=dict)  # field -> "rules" | "ai" | "both"
    disagreements: list[dict] = field(default_factory=list)
    ai_only: list[str] = field(default_factory=list)


def merge(
    rule_fields: dict[str, str],
    ai_fields: dict[str, str] | None,
    fixed: list[str],
    free: list[str],
    ai_owned: list[str],
    critical: list[str],
) -> MergeResult:
    res = MergeResult()
    ai = {k: str(v).strip() for k, v in (ai_fields or {}).items() if isinstance(v, (str, int, float)) and str(v).strip()}

    for name in set(rule_fields) | set(ai):
        if name in ai_owned:
            continue
        r = (rule_fields.get(name) or "").strip()
        a = ai.get(name, "")
        if r and a:
            res.fields[name] = r
            res.sources[name] = "both" if same(r, a) else "rules"
            if name in fixed and not same(r, a):
                res.disagreements.append({"field": name, "rules": r, "ai": a})
        elif r:
            res.fields[name] = r
            res.sources[name] = "rules"
        elif a and (name in fixed or name in free or name in critical):
            res.fields[name] = a
            res.sources[name] = "ai"
            if name in critical:
                res.ai_only.append(name)

    for name in ai_owned:
        if ai.get(name):
            res.fields[name] = ai[name]
            res.sources[name] = "ai"
    return res
