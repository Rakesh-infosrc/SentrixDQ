import re
from typing import Any

class SQLSafetyValidator:
    """
    Enterprise-grade SQL safety validation engine operating under Zero-Trust principles.
    Enforces strict read-only SELECT query constraints.
    """

    # Prohibited keywords and patterns
    PROHIBITED_PATTERNS = [
        # DDL (Data Definition Language)
        r"\bCREATE\b", r"\bALTER\b", r"\bDROP\b", r"\bTRUNCATE\b", r"\bRENAME\b", r"\bCOMMENT\b",
        # DML (Data Manipulation Language)
        r"\bINSERT\b", r"\bUPDATE\b", r"\bDELETE\b", r"\bMERGE\b", r"\bUPSERT\b", r"\bREPLACE\b",
        # Transaction Statements
        r"\bCOMMIT\b", r"\bROLLBACK\b", r"\bSAVEPOINT\b", r"\bSET TRANSACTION\b",
        # Privilege Escalation
        r"\bGRANT\b", r"\bREVOKE\b",
        # Procedural Execution / Dangerous Functions
        r"\bEXEC\b", r"\bEXECUTE\b", r"\bCALL\b", r"\bPROCEDURE\b", r"\bFUNCTION\b", r"\bTRIGGER\b",
        # Multiple Statements
        r";\s*\w+",
        # Potential SQL Injection fragments
        r"--", r"\/\*", r"\*\/"
    ]

    @classmethod
    def validate(cls, sql: str) -> dict[str, Any]:
        """
        Validates the SQL query against safety principles.
        Returns a rejection dictionary if invalid, or None if valid.
        """
        if not sql:
            return {"status": "rejected", "reason": "SQL query is empty."}

        clean_sql = sql.strip().upper()

        # 1. Must be a SELECT or WITH statement
        if not (clean_sql.startswith("SELECT") or clean_sql.startswith("WITH")):
            return {
                "status": "rejected",
                "reason": "Only read-only SELECT queries are allowed."
            }

        # 2. Check for prohibited patterns/keywords
        for pattern in cls.PROHIBITED_PATTERNS:
            # We use word boundary \b to avoid matching sub-strings (like 'CREATING' if that were allowed)
            # but we allow 'SELECT' and 'WITH' (which are checked above)
            if re.search(pattern, clean_sql, re.IGNORECASE):
                # Special check for semicolon: it's okay at the very end
                if pattern == r";\s*\w+" and clean_sql.rstrip(";").count(";") == 0:
                    continue
                
                return {
                    "status": "rejected",
                    "reason": "Prohibited SQL keyword or pattern detected. Only read-only SELECT queries are allowed."
                }

        # 3. If it's a WITH clause, ensure the final operation is SELECT
        if clean_sql.startswith("WITH"):
            # Very basic check: does it eventually SELECT? 
            # (More advanced parsing would be better, but this follows the prompt's rules)
            if "SELECT" not in clean_sql:
                return {
                    "status": "rejected",
                    "reason": "WITH clause must terminate with a SELECT statement."
                }

        return {"status": "passed"}

    @classmethod
    def is_safe(cls, sql: str) -> bool:
        """Helper to return boolean safety status."""
        result = cls.validate(sql)
        return result.get("status") == "passed"
