"""Gallery entries of the NoSQL connectors (document, wide-column, search, key-value).

The schema of every one of them is inferred from a sample of documents (``sample_size``):
fields that never appear in the sample are missing from the preview, and the import has the
union of the fields it read.
"""

from __future__ import annotations

from pycaret_server.connectors.spec import ConnectorSpec, Field

_CAPS = frozenset({"browse", "describe", "incremental"})
_NOTE = "The schema is inferred from a sample of documents."

_FILTER = Field("filter", "textarea", placeholder='{"status": "active"}')
_PROJECTION = Field("projection", placeholder="id, name, created_at")

SPECS: tuple[ConnectorSpec, ...] = (
    ConnectorSpec(
        "mongodb", "MongoDB", "nosql", "MDB",
        module="pymongo", package="pymongo", extra="mongodb", license="Apache-2.0",
        fields=(
            Field("host", required=True, placeholder="mongo.example.com"),
            Field("port", "number", placeholder="27017"),
            Field("srv", "bool"),
            Field("database", required=True),
            Field("user"),
            Field("auth_source", placeholder="admin", advanced=True),
            Field("tls", "bool", advanced=True),
            Field("sample_size", "number", placeholder="200", advanced=True),
        ),
        options=(_FILTER, _PROJECTION),
        capabilities=_CAPS, docs="nosql", note=_NOTE,
    ),
    ConnectorSpec(
        "cassandra", "Apache Cassandra", "nosql", "CAS",
        module="cassandra", package="cassandra-driver", extra="cassandra", license="Apache-2.0",
        fields=(
            Field("host", required=True, placeholder="cassandra.example.com"),
            Field("port", "number", placeholder="9042"),
            Field("keyspace", required=True),
            Field("user"),
            Field("local_datacenter", placeholder="datacenter1", advanced=True),
            Field("allow_filtering", "bool", advanced=True),
        ),
        capabilities=_CAPS, docs="nosql",
        note="Tables are read whole; an incremental key must be indexed or allow filtering.",
    ),
    ConnectorSpec(
        "elasticsearch", "Elasticsearch", "nosql", "ES",
        fields=(
            Field("host", required=True, placeholder="search.example.com"),
            Field("port", "number", placeholder="9200"),
            Field("scheme", "select", options=("https", "http"), default="https"),
            Field("verify_tls", "bool", default="true", advanced=True),
            Field("include_hidden", "bool", advanced=True),
            Field("sample_size", "number", placeholder="200", advanced=True),
        ),
        options=(Field("filter", "textarea", placeholder='{"match": {"status": "open"}}'), _PROJECTION),
        secret="token", secret_optional=True, capabilities=_CAPS, docs="nosql",
        note="Secret: an API key (base64 id:key) or user:password. " + _NOTE,
    ),
    ConnectorSpec(
        "opensearch", "OpenSearch", "nosql", "OS",
        fields=(
            Field("host", required=True, placeholder="search.example.com"),
            Field("port", "number", placeholder="9200"),
            Field("scheme", "select", options=("https", "http"), default="https"),
            Field("verify_tls", "bool", default="true", advanced=True),
            Field("include_hidden", "bool", advanced=True),
            Field("sample_size", "number", placeholder="200", advanced=True),
        ),
        options=(Field("filter", "textarea", placeholder='{"match": {"status": "open"}}'), _PROJECTION),
        secret="token", secret_optional=True, capabilities=_CAPS, docs="nosql",
        note="Secret: user:password (or a bearer token). " + _NOTE,
    ),
    ConnectorSpec(
        "redis", "Redis", "nosql", "RDS",
        module="redis", package="redis", extra="redis", license="MIT",
        fields=(
            Field("host", required=True, placeholder="redis.example.com"),
            Field("port", "number", placeholder="6379"),
            Field("db", "number", placeholder="0"),
            Field("user"),
            Field("tls", "bool", advanced=True),
        ),
        options=(Field("key_pattern", placeholder="user:*"),),
        secret_optional=True, capabilities=frozenset({"browse", "describe"}), docs="nosql",
        note="Keys become rows (SCAN, never KEYS). " + _NOTE,
    ),
)
