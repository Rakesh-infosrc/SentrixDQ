import fnmatch
from typing import List

class AuthzService:
    @staticmethod
    def is_resource_allowed(
        allowed_scopes: List[str],
        platform: str,
        connection_id: str = None,
        connection_name: str = None,
        catalog: str = None,
        schema: str = None,
        table: str = None
    ) -> bool:
        """
        Check if a resource is allowed based on user scopes.
        Scopes can be:
        - "platform" (e.g. "snowflake") -> Grants everything on that platform
        - "platform:connection_id_or_name:catalog:schema:table" -> Precise or wildcard matching
        """
        import logging
        logger = logging.getLogger(__name__)
        logger.debug(f"Authz check: platform={platform}, conn_id={connection_id}, conn_name={connection_name}, catalog={catalog}, schema={schema}, table={table}")
        
        if not allowed_scopes:
            logger.debug("No allowed_scopes for user.")
            return False

        for scope in allowed_scopes:
            logger.debug(f"Checking scope: {scope}")
            # Type 1: Platform level (no colons)
            if ":" not in scope:
                if scope == platform:
                    return True
                continue

            # Type 2: Granular level
            parts = scope.split(":")
            # parts will be [platform, connection_id_or_name, catalog, schema, table]
            
            # Check platform
            if parts[0].lower() != platform.lower():
                continue

            # Match connection_id or connection_name
            if len(parts) > 1:
                s_conn = parts[1]
                match_id = AuthzService._match(s_conn, connection_id)
                match_name = AuthzService._match(s_conn, connection_name) if connection_name else False
                
                if not (match_id or match_name):
                    continue
            
            # Match catalog
            if len(parts) > 2:
                if not AuthzService._match(parts[2], catalog):
                    continue
            
            # Match schema
            if len(parts) > 3:
                if not AuthzService._match(parts[3], schema):
                    continue
            
            # Match table
            if len(parts) > 4:
                if not AuthzService._match(parts[4], table):
                    continue
            
            return True

        return False

    @staticmethod
    def _match(pattern: str, value: str | None) -> bool:
        if pattern == "*" or not pattern:
            return True
        if value is None:
            return False
        return fnmatch.fnmatch(value.lower(), pattern.lower())
