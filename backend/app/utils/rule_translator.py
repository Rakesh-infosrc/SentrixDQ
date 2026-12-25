def translate_rule_id(rule_id: str, expectation: str = None) -> str:
    """
    Translates technical Great Expectations or internal rule IDs into 
    human-readable business terms.
    """
    if not rule_id and not expectation:
        return "Unknown Rule"
        
    # Check common Great Expectations patterns
    exp = (expectation or rule_id).lower()
    
    if "not_be_null" in exp or "not_null" in exp:
        return "Missing Values (Nulls)"
    if "to_be_unique" in exp or "unique" in exp:
        return "Duplicate Records"
    if "to_be_between" in exp:
        return "Out of Range Values"
    if "to_match_regex" in exp:
        return "Invalid Format"
    if "column_to_exist" in exp:
        return "Missing Column"
    if "row_count" in exp:
        return "Unexpected Row Count"
    if "freshness" in exp:
        return "Data Latency (Freshness)"
    
    # Clean up custom rule IDs (e.g. r-9074 -> Custom SQL Rule)
    if rule_id.startswith("r-") or rule_id.startswith("cust-"):
        return "Custom Validation"
        
    # Fallback: prettify the string
    return (expectation or rule_id).replace("expect_", "").replace("_to_", " ").replace("_", " ").title()

def generate_table_summary(rule_results: list) -> str:
    """
    Analyzes all failed rules and creates a concise human-readable summary.
    """
    failed_rules = [r for r in rule_results if str(r.get("status", "")).upper() in ("FAIL", "ERROR")]
    
    if not failed_rules:
        return "All data quality checks passed."
        
    # Categorize failures
    categories = set()
    for r in failed_rules:
        categories.add(translate_rule_id(r.get("rule_id"), r.get("expectation")))
        
    cat_list = list(categories)
    if len(cat_list) == 1:
        return f"Issue detected: {cat_list[0]}."
    elif len(cat_list) <= 3:
        return f"Issues detected: {', '.join(cat_list[:-1])} and {cat_list[-1]}."
    else:
        return f"Multiple issues detected: {', '.join(cat_list[:2])} and {len(cat_list)-2} others."
