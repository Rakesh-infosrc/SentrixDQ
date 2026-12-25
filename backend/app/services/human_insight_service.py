
from typing import List, Dict, Any

class HumanInsightService:
    """
    Translates technical DQ rule results into human-readable insights.
    """
    
    # Mapping of expectation types to user-friendly messages
    RULE_TRANSLATIONS = {
        "expect_column_values_to_not_be_null": "Missing values found in {column}",
        "expect_column_values_to_be_unique": "Duplicate values detected in {column}",
        "expect_table_row_count_to_be_between": "Row count out of expected range",
        "expect_column_values_to_be_of_type": "Data type mismatch in {column}",
        "expect_column_to_exist": "Required column {column} is missing",
        "expect_column_values_to_match_regex": "Invalid format in {column}",
        "expect_column_values_to_be_in_set": "Unexpected values found in {column}",
        "expect_column_max_to_be_between": "Maximum value out of range in {column}",
        "expect_column_min_to_be_between": "Minimum value out of range in {column}",
        "expect_column_mean_to_be_between": "Average value out of range in {column}",
        "expect_column_median_to_be_between": "Median value out of range in {column}",
        "expect_column_values_to_not_be_in_set": "Forbidden values found in {column}",
        "expect_column_values_to_be_between": "Values out of bounds in {column}",
        "expect_column_proportion_of_unique_values_to_be_between": "Cardinality issue in {column}",
        "expect_table_columns_to_match_set": "Schema mismatch (column list changed)",
    }

    @classmethod
    def translate_failure(cls, rule_id: str, details: Dict[str, Any] = None) -> str:
        """
        Converts a rule_id (like expect_...) and details into a human sentence.
        """
        details = details or {}
        column = details.get("column") or details.get("columns") or "table"
        if isinstance(column, list):
            column = ", ".join(column[:2]) + ("..." if len(column) > 2 else "")

        # Try to find a translation
        # Strip potential r- prefix if it exists in rule_id
        clean_rule = rule_id
        if rule_id.startswith("r-"):
            # If it's a custom rule ID, we might need to look at expectation name in details
            clean_rule = details.get("expectation") or rule_id

        message = cls.RULE_TRANSLATIONS.get(clean_rule)
        if message:
            return message.format(column=column)
        
        # Fallback: Clean up the rule name
        display_name = clean_rule.replace("expect_column_values_to_", "").replace("expect_", "").replace("_", " ")
        return f"Issue with {display_name} in {column}"

    @classmethod
    def generate_rca_summary(cls, rule_results: List[Dict[str, Any]]) -> str:
        """
        Generates a consolidated RCA summary for a list of rule failures.
        """
        fails = [r for r in rule_results if r.get("status") in ["FAIL", "ERROR", "RuleStatus.FAIL", "RuleStatus.ERROR"]]
        if not fails:
            return "Stable"

        insights = []
        # Group similar failures to keep it concise
        seen_types = set()
        for f in fails:
            details = f.get("details") or {}
            # If details is a string (legacy), try to parse it
            if isinstance(details, str):
                try: 
                    import json
                    details = json.loads(details)
                except: details = {}
                
            rule_type = details.get("expectation") or f.get("rule_id", "")
            
            # Don't show the same type of error multiple times in a short summary
            if rule_type in seen_types: continue
            seen_types.add(rule_type)
            
            insights.append(cls.translate_failure(f.get("rule_id", ""), details))
            if len(insights) >= 3: break # Keep it to top 3 issues
            
        if not insights:
            return "Quality issues detected"
            
        summary = " | ".join(insights)
        if len(fails) > 3:
            summary += f" (+{len(fails) - 3} more)"
            
        return summary

human_insight_service = HumanInsightService()
