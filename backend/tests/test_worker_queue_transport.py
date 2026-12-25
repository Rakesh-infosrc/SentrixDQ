"""Wave 2C — worker queue transport smoke tests."""

from __future__ import annotations

import inspect
from unittest.mock import MagicMock, patch

import pytest

WORKER_MODULES = [
    "app.workers.snapshot_worker",
    "app.workers.lineage_refresh_worker",
    "app.workers.column_lineage_refresh_worker",
    "app.workers.incremental_lineage_worker",
    "app.workers.cache_warmup_worker",
]


def test_workers_do_not_import_pubsub_sdk():
    for mod_name in WORKER_MODULES:
        mod = __import__(mod_name, fromlist=["*"])
        source = inspect.getsource(mod)
        assert "google.cloud" not in source, f"{mod_name} still imports google.cloud"
        assert "pubsub_v1" not in source, f"{mod_name} still imports pubsub_v1"


def test_queue_message_ack_nack_delegates():
    from app.platform.interfaces.queue import QueueMessage

    acked = []
    nacked = []

    msg = QueueMessage(
        message_id="m1",
        body=b"{}",
        attributes={"k": "v"},
        delivery_attempt=2,
        _ack_fn=lambda: acked.append(True),
        _nack_fn=lambda: nacked.append(True),
    )
    assert msg.data == b"{}"
    msg.ack()
    msg.nack()
    assert acked and nacked


def test_gcp_queue_adapter_subscribe_passes_handler_without_auto_ack():
    from app.platform.interfaces.queue import QueueMessage
    from app.providers.gcp.queue_adapter import GcpQueueAdapter

    adapter = GcpQueueAdapter()
    received: list[QueueMessage] = []

    native = MagicMock()
    native.message_id = "mid-1"
    native.data = b'{"type":"test"}'
    native.attributes = {"trace": "1"}
    native.delivery_attempt = 1
    native.ack_id = "ack-1"

    streaming_future = MagicMock()
    streaming_future.result.side_effect = KeyboardInterrupt

    mock_subscriber = MagicMock()
    mock_subscriber.subscription_path.return_value = "projects/p/subscriptions/s"
    mock_subscriber.subscribe.side_effect = lambda _path, callback, flow_control: (
        callback(native) or streaming_future
    )

    with patch.object(adapter, "_subscriber_client", return_value=mock_subscriber), patch(
        "app.providers.gcp.queue_adapter.signal.signal"
    ):
        def handler(msg: QueueMessage) -> None:
            received.append(msg)
            # Handler owns ack — adapter must not auto-ack

        adapter.subscribe("sub-id", handler, worker_name="test_worker")

    assert len(received) == 1
    assert received[0].message_id == "mid-1"
    assert received[0].body == b'{"type":"test"}'
    native.ack.assert_not_called()
    native.nack.assert_not_called()


def test_pull_and_acknowledge_batch():
    from app.providers.gcp.queue_adapter import GcpQueueAdapter

    adapter = GcpQueueAdapter()
    rm = MagicMock()
    rm.ack_id = "ack-99"
    rm.message.message_id = "m99"
    rm.message.data = b"{}"
    rm.message.attributes = {}
    rm.message.delivery_attempt = None

    response = MagicMock()
    response.received_messages = [rm]

    mock_subscriber = MagicMock()
    mock_subscriber.subscription_path.return_value = "projects/p/subscriptions/s"
    mock_subscriber.pull.return_value = response

    with patch.object(adapter, "_subscriber_client", return_value=mock_subscriber):
        messages = adapter.pull("sub", max_messages=1, timeout_sec=1.0)
        assert len(messages) == 1
        assert messages[0].ack_id == "ack-99"
        adapter.acknowledge("sub", ["ack-99"])

    mock_subscriber.acknowledge.assert_called_once()
