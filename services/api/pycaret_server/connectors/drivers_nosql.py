"""Drivers of the NoSQL connectors."""

from __future__ import annotations

from typing import Any


def build() -> dict[str, Any]:
    from pycaret_server.connectors.nosql.cassandra import CassandraDriver
    from pycaret_server.connectors.nosql.elastic import ElasticsearchDriver, OpenSearchDriver
    from pycaret_server.connectors.nosql.mongodb import MongoDriver
    from pycaret_server.connectors.nosql.redis_kv import RedisDriver

    return {
        "mongodb": MongoDriver(),
        "cassandra": CassandraDriver(),
        "elasticsearch": ElasticsearchDriver(),
        "opensearch": OpenSearchDriver(),
        "redis": RedisDriver(),
    }
