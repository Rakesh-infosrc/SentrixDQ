"""Firestore-like document API backed by Databricks Delta documents."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Iterator

from app.providers.databricks import kv_document_store as kv


class ServerTimestamp:
    pass


class DeleteField:
    pass


class ArrayUnion:
    def __init__(self, values: list[Any]) -> None:
        self.values = list(values)


class Increment:
    def __init__(self, n: int) -> None:
        self.n = int(n)


SERVER_TIMESTAMP = ServerTimestamp()
DELETE_FIELD = DeleteField()


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _resolve_value(value: Any) -> Any:
    if isinstance(value, ServerTimestamp):
        return _now_iso()
    if isinstance(value, dict):
        return {k: _resolve_value(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_resolve_value(v) for v in value]
    return value


def _apply_merge(existing: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    result = dict(existing)
    for key, value in patch.items():
        if isinstance(value, DeleteField):
            result.pop(key, None)
        elif isinstance(value, ArrayUnion):
            arr = result.get(key) if isinstance(result.get(key), list) else []
            for item in value.values:
                if not any(item == existing_item for existing_item in arr):
                    arr.append(item)
            result[key] = arr
        elif isinstance(value, Increment):
            result[key] = int(result.get(key, 0) or 0) + value.n
        elif isinstance(value, dict):
            current = result.get(key)
            result[key] = _apply_merge(current if isinstance(current, dict) else {}, value)
        else:
            result[key] = _resolve_value(value)
    return result


class DocumentReference:
    def __init__(self, namespace: str, doc_id: str, *, connection_id: str | None = None) -> None:
        self._namespace = namespace
        self._connection_id = connection_id
        self.id = doc_id

    def get(self) -> "DocumentSnapshot":
        data = kv.kv_get(self._namespace, self.id, connection_id=self._connection_id)
        return DocumentSnapshot(self.id, data, data is not None, self)

    def set(self, data: dict[str, Any], merge: bool = False) -> None:
        existing = kv.kv_get(self._namespace, self.id, connection_id=self._connection_id) or {}
        merged = _apply_merge(existing, data) if merge else _resolve_value(data)
        kv.kv_set(
            self._namespace,
            self.id,
            merged,
            table_fqn=merged.get("table_fqn"),
            connection_id=self._connection_id,
        )

    def update(self, data: dict[str, Any]) -> None:
        self.set(data, merge=True)

    def delete(self) -> None:
        kv.kv_delete(self._namespace, self.id, connection_id=self._connection_id)


class DocumentSnapshot:
    def __init__(
        self,
        doc_id: str,
        data: dict[str, Any] | None,
        exists: bool,
        ref: DocumentReference,
    ) -> None:
        self.id = doc_id
        self._data = data
        self.exists = exists
        self.reference = ref

    def to_dict(self) -> dict[str, Any] | None:
        return self._data


class WriteBatch:
    def __init__(self) -> None:
        self._writes: list[tuple[DocumentReference, dict[str, Any], bool]] = []

    def set(self, ref: DocumentReference, data: dict[str, Any], merge: bool = False) -> None:
        self._writes.append((ref, data, merge))

    def commit(self) -> None:
        for ref, data, merge in self._writes:
            ref.set(data, merge=merge)
        self._writes.clear()


class Query:
    def __init__(
        self,
        namespace: str,
        field: str,
        op: str,
        value: Any,
        *,
        connection_id: str | None = None,
    ) -> None:
        self._namespace = namespace
        self._field = field
        self._op = op
        self._value = value
        self._connection_id = connection_id
        self._limit = 100

    def limit(self, n: int) -> "Query":
        self._limit = int(n)
        return self

    def get(self) -> list[DocumentSnapshot]:
        if self._op == ">=":
            rows = kv.kv_query_prefix(
                self._namespace,
                self._field,
                str(self._value),
                limit=self._limit,
                connection_id=self._connection_id,
            )
            return [
                DocumentSnapshot(
                    doc_id,
                    data,
                    True,
                    DocumentReference(self._namespace, doc_id, connection_id=self._connection_id),
                )
                for doc_id, data in rows
            ]
        return []


class CollectionReference:
    def __init__(self, namespace: str, *, connection_id: str | None = None) -> None:
        self._namespace = namespace
        self._connection_id = connection_id

    def document(self, doc_id: str) -> DocumentReference:
        return DocumentReference(self._namespace, doc_id, connection_id=self._connection_id)

    def where(self, field: str, op: str, value: Any) -> Query:
        return Query(self._namespace, field, op, value, connection_id=self._connection_id)

    def stream(self) -> Iterator[DocumentSnapshot]:
        for doc_id, data in kv.kv_stream(self._namespace, connection_id=self._connection_id):
            yield DocumentSnapshot(
                doc_id,
                data,
                True,
                DocumentReference(self._namespace, doc_id, connection_id=self._connection_id),
            )


class FirestoreClientShim:
    def batch(self) -> WriteBatch:
        return WriteBatch()
