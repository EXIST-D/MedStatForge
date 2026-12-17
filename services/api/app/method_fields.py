"""Conservative bilingual extraction. Keep rules, evidence and review scope together."""
import re
from app.contracts.models import VariableRole

FIELDS = {
    "outcomes": r"(?:\bprimary (?:outcomes?|end ?points?)\s+(?:was|were|is|are|included|comprised|consisted of)|主要结局(?:指标|变量)?(?:为|是|包括|[:：]))\s*([^.;。\n；]{2,160})(?=[.;。\n；]|$)",
    "exposures": r"(?:\b(?:primary |main )?exposure(?: of interest)? (?:was|is|included)|主要暴露(?:变量|因素)?(?:为|是|包括|[:：]))\s*([^.;。\n；]{2,100})(?=[.;。\n；]|$)",
    "covariates": r"(?:\b(?:adjusted for|adjusting for|covariates (?:included|were))|(?:调整|校正)(?:了)?(?:的)?(?:协变量)?(?:为|包括|[:：])?)\s*([^.;。\n；]{2,140})(?=[.;。\n；]|$)",
    "population": r"(?:\b(?:participants|patients|individuals) (?:were eligible if|were recruited from|were aged|included)|研究对象(?:为|是|包括))\s*([^.;。\n；]{2,155})(?=[.;。\n；]|$)",
    "preprocessing": r"\b(?:log[- ]transformation|z[- ]score standardi[sz]ation|winsori[sz]ation|standardized to|normalised to)\b|数据标准化|对数转换|归一化处理",
    "descriptive_analysis": r"\b(?:mean\s*(?:and|with|±|\()\s*(?:standard deviation|SD)|median\s*(?:and|with|\()\s*(?:interquartile range|IQR)|frequencies and percentages)\b|均数[±和]标准差|中位数和四分位间距",
    "sensitivity_analysis": r"\b(?:performed|conducted|ran|carried out)\s+(?:several |a |multiple |additional )?sensitivity analys(?:is|es)\b|(?:进行|开展)(?:了)?敏感性分析",
    "reporting_limitations": r"(?:\b(?:limitation (?:is|was) that|limited by|limitations? (?:include|included))|局限性(?:为|包括|是))\s*([^.;。\n；]{3,180})(?=[.;。\n；]|$)",
    "imputation_count": r"\b(\d{1,4})\s+(?:multiply )?imput(?:ations|ed data ?sets)\b|插补\s*(\d{1,4})\s*次",
    "imputation_algorithm": r"\b(?:Markov chain Monte Carlo|fully conditional specification|multiple imputation by chained equations|predictive mean matching|mode imputation)\b",
}
ROLES = {"outcomes": "outcome", "exposures": "exposure", "covariates": "covariate"}


def extract_fields(chunks, methods, scope, make_field):
    leaves = [c for c in chunks if int(c.get("chunk_level", 3)) == 3]
    fields, variables, values = [], [], {}
    for name, pattern in FIELDS.items():
        found = {}
        for region, candidates in (("methods", methods), ("counter_search", leaves)):
            for row in candidates:
                if re.search("references|参考文献", row.get("section", ""), re.I):
                    continue
                text = str(row["text"])
                if name == "covariates":
                    for match in re.finditer(r"\b(\w+) was adjusted as (?:a )?covariate\b", text, re.I):
                        found.setdefault(match[1], []).append(row)
                for m in re.finditer(pattern, text, re.I):
                    if re.search(r"(?:not|no|without|未|没有)\s*(?:be |been )?$", text[max(0, m.start()-16):m.start()], re.I):
                        continue
                    value = next((v for v in m.groups() if v), m[0]).strip()
                    prefix = text[max(0, m.start()-45):m.start()]
                    if name == "outcomes" and re.search(r"(?:for|of|in|on) (?:the )?(?:two |2 )?$", prefix, re.I):
                        continue
                    if name in {"covariates", "outcomes", "population"} and re.match(
                            r"(?:obtained|measured|collected|assessed|recorded|estimated|defined|ascertained|evaluated|handled|analyzed|analysed|shown|in the|those used)\b",
                            value, re.I):
                        continue
                    if value.lower() in {"reported", "measured", "assessed", "defined", "recorded", "not reported"}:
                        continue
                    found.setdefault(value, []).append(row)
            if found:
                break
        if not found:
            continue
        candidates = list(found)
        if name == "covariates":
            candidates = list(dict.fromkeys(part.strip() for item in candidates for part in
                                re.split(r",\s*(?:and\s+)?|\s+and\s+|[，、和及]", item) if part.strip()))
        field = make_field(name, candidates, [row for hits in found.values() for row in hits],
                           scope={**scope, "source": region, "review_status": "needs_review"})
        if name in {"outcomes", "exposures", "imputation_count"} and len(found) > 1:
            field.status, field.warning = "conflicted", "存在多个候选值，请按结局、组别或分析范围核实。"
        elif region == "counter_search":
            field.status, field.warning = "inferred", "方法区外发现候选值，仅供核对，尚未采纳。"
        else:
            values[name] = candidates
            if name in ROLES:
                for item in candidates:
                    variables.append(VariableRole(name=item, role=ROLES[name],
                        evidence_type="extracted", evidence_refs=field.evidence_refs))
        fields.append(field)
    return fields, variables, values
