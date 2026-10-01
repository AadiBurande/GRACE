"""
Neo4j client — real connection to the graph database.

Provides connection pooling, query execution, health checks,
and schema introspection. All Cypher queries go through this
client — never create direct driver instances elsewhere.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from neo4j import AsyncGraphDatabase, AsyncDriver, AsyncSession
from neo4j.exceptions import ServiceUnavailable, AuthError

from app.config.settings import settings
from app.utils.logging import get_logger

logger = get_logger(__name__)


class Neo4jClient:
    """Async Neo4j client with connection pooling and health checks."""

    def __init__(self) -> None:
        self._driver: Optional[AsyncDriver] = None
        self.uri = settings.neo4j_uri
        self.user = settings.neo4j_user
        self.password = settings.neo4j_password

    async def connect(self) -> None:
        """Establish connection to Neo4j."""
        logger.info("neo4j_connecting", uri=self.uri, user=self.user)
        try:
            self._driver = AsyncGraphDatabase.driver(
                self.uri,
                auth=(self.user, self.password),
                max_connection_pool_size=50,
                connection_timeout=10,
            )
            # Verify connectivity
            await self._driver.verify_connectivity()
            logger.info("neo4j_connected", uri=self.uri)
        except AuthError:
            logger.error("neo4j_auth_error", uri=self.uri, user=self.user)
            raise
        except ServiceUnavailable:
            logger.error("neo4j_unavailable", uri=self.uri)
            raise

    async def close(self) -> None:
        """Close the Neo4j driver connection."""
        if self._driver:
            await self._driver.close()
            self._driver = None
            logger.info("neo4j_disconnected")

    @property
    def driver(self) -> AsyncDriver:
        if self._driver is None:
            raise RuntimeError(
                "Neo4j client not connected. Call connect() first "
                "or ensure FastAPI lifespan has started."
            )
        return self._driver

    async def execute_read(
        self,
        query: str,
        parameters: Optional[Dict[str, Any]] = None,
    ) -> List[Dict[str, Any]]:
        """Execute a read-only Cypher query.

        Args:
            query: Cypher query string
            parameters: Query parameters

        Returns:
            List of result records as dicts
        """
        async with self.driver.session() as session:
            result = await session.run(query, parameters or {})
            records = await result.data()
            return records

    async def execute_write(
        self,
        query: str,
        parameters: Optional[Dict[str, Any]] = None,
    ) -> List[Dict[str, Any]]:
        """Execute a write Cypher query within a transaction.

        Args:
            query: Cypher query string
            parameters: Query parameters

        Returns:
            List of result records as dicts
        """
        async with self.driver.session() as session:
            result = await session.run(query, parameters or {})
            records = await result.data()
            return records

    async def health_check(self) -> Dict[str, Any]:
        """Check Neo4j connectivity and return status."""
        try:
            if self._driver is None:
                return {
                    "status": "disconnected",
                    "uri": self.uri,
                    "error": "Driver not initialized",
                }

            await self._driver.verify_connectivity()

            # Get basic DB info
            records = await self.execute_read(
                "CALL dbms.components() YIELD name, versions RETURN name, versions"
            )
            db_info = records[0] if records else {}

            # Count nodes and relationships
            counts = await self.execute_read(
                "MATCH (n) RETURN count(n) as node_count"
            )
            node_count = counts[0].get("node_count", 0) if counts else 0

            rel_counts = await self.execute_read(
                "MATCH ()-[r]->() RETURN count(r) as rel_count"
            )
            rel_count = rel_counts[0].get("rel_count", 0) if rel_counts else 0

            return {
                "status": "healthy",
                "uri": self.uri,
                "database": db_info.get("name", "neo4j"),
                "versions": db_info.get("versions", []),
                "node_count": node_count,
                "relationship_count": rel_count,
            }

        except ServiceUnavailable:
            return {
                "status": "unreachable",
                "uri": self.uri,
                "error": "Neo4j service unavailable. Is Docker running?",
            }
        except Exception as e:
            return {
                "status": "error",
                "uri": self.uri,
                "error": str(e),
            }

    async def get_schema(self) -> Dict[str, Any]:
        """Fetch the live graph schema for query decomposition.

        Returns node labels, relationship types, properties, and
        actual connection patterns currently in the database.
        """
        schema: Dict[str, Any] = {
            "node_labels": [],
            "relationship_types": [],
            "node_properties": {},
            "relationship_properties": {},
            "connection_patterns": [],
            "relationship_coverage": {},
        }

        try:
            # Node labels
            labels = await self.execute_read("CALL db.labels()")
            schema["node_labels"] = [r.get("label", "") for r in labels]

            # Relationship types
            rel_types = await self.execute_read("CALL db.relationshipTypes()")
            schema["relationship_types"] = [r.get("relationshipType", "") for r in rel_types]

            # Node properties — group by label
            try:
                node_props = await self.execute_read(
                    "CALL db.schema.nodeTypeProperties() "
                    "YIELD nodeLabels, propertyName"
                )
                node_properties: Dict[str, set] = {}
                for r in node_props:
                    prop = r.get("propertyName", "")
                    if not prop:
                        continue
                    for label in (r.get("nodeLabels") or []):
                        node_properties.setdefault(label, set()).add(prop)
                schema["node_properties"] = {
                    k: sorted(v) for k, v in node_properties.items()
                }
            except Exception as e:
                logger.warning("neo4j_node_props_fetch_error", error=str(e))

            # Relationship properties — group by type
            try:
                rel_props = await self.execute_read(
                    "CALL db.schema.relTypeProperties() "
                    "YIELD relType, propertyName"
                )
                rel_properties: Dict[str, set] = {}
                for r in rel_props:
                    prop = r.get("propertyName", "")
                    rel_type = (r.get("relType") or "").lstrip(":")
                    if not prop or not rel_type:
                        continue
                    rel_properties.setdefault(rel_type, set()).add(prop)
                schema["relationship_properties"] = {
                    k: sorted(v) for k, v in rel_properties.items()
                }
            except Exception as e:
                logger.warning("neo4j_rel_props_fetch_error", error=str(e))

            # Connection patterns (actual patterns in the DB)
            patterns = await self.execute_read(
                """
                MATCH (a)-[r]->(b)
                WITH labels(a) AS from_labels, type(r) AS rel_type, labels(b) AS to_labels
                RETURN DISTINCT from_labels, rel_type, to_labels
                LIMIT 100
                """
            )
            schema["connection_patterns"] = [
                {
                    "from": r.get("from_labels", []),
                    "relationship": r.get("rel_type", ""),
                    "to": r.get("to_labels", []),
                }
                for r in patterns
            ]

            # Coverage: which canonical companies (Company nodes with a ticker) each
            # relationship actually reaches. A type can exist in the schema yet hold
            # data for only a few companies.
            try:
                coverage = await self.execute_read(
                    """
                    MATCH (c:Company)-[r]->()
                    WHERE c.ticker IS NOT NULL
                    RETURN type(r) AS rel_type, collect(DISTINCT c.ticker) AS tickers
                    """
                )
                schema["relationship_coverage"] = {
                    r["rel_type"]: sorted(r.get("tickers") or []) for r in coverage if r.get("rel_type")
                }
            except Exception as e:
                logger.warning("neo4j_coverage_fetch_error", error=str(e))

        except Exception as e:
            logger.warning("neo4j_schema_fetch_error", error=str(e))

        return schema


# Module-level singleton
neo4j_client = Neo4jClient()
