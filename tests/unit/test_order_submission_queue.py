"""Concurrent callers must not overlap the broker's submit/acceptance transaction."""

import asyncio
from pathlib import Path

import pytest
from test_order_execution import Broker, connected, journal, request, timing

from ebinex_sdk import EbinexClient, Order
from ebinex_sdk.exceptions import (
    OrderDeadlineError,
    OrderError,
    OrderSubmissionUnknownError,
    StorageError,
)


async def recorded(client: EbinexClient, count: int) -> None:
    async with asyncio.timeout(2):
        for _ in range(2000):
            if len(await journal(client)) >= count:
                return
            await asyncio.sleep(0.001)
    raise AssertionError("Expected synthetic journal count")


async def wait_sent(broker: Broker, count: int) -> None:
    async with asyncio.timeout(2):
        for _ in range(2000):
            if broker.orders_sent >= count:
                return
            await asyncio.sleep(0.001)
    raise AssertionError("Expected synthetic dispatch count")


@pytest.mark.asyncio
async def test_concurrent_callers_wait_for_previous_authoritative_acceptance(
    tmp_path: Path,
) -> None:
    client, broker, _ = await connected(tmp_path)
    broker.ack = False
    tasks = []
    try:
        tasks.append(asyncio.create_task(client.orders.place(request(), timing=timing())))
        await wait_sent(broker, 1)
        tasks.append(
            asyncio.create_task(
                client.orders.place(
                    request().model_copy(update={"symbol": "ETHUSDX"}),
                    timing=timing().model_copy(update={"signal_id": "synthetic-second"}),
                )
            )
        )
        await recorded(client, 2)
        await asyncio.sleep(0.03)
        assert broker.orders_sent == 1
        broker.message("/user/topic/execute", broker.rows[0])
        first = await tasks[0]
        await wait_sent(broker, 2)
        broker.message("/user/topic/execute", broker.rows[1])
        second = await tasks[1]
        assert first.id != second.id
        assert first.intended_entry_at == second.intended_entry_at == timing().entry_at
        assert broker.max_readers == 1
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await client.disconnect()


@pytest.mark.asyncio
async def test_ambiguous_submit_blocks_already_queued_calls_without_replay(tmp_path: Path) -> None:
    client, broker, _ = await connected(tmp_path)
    broker.ack, broker.hide_history = False, True
    try:
        results = await asyncio.gather(
            client.orders.place(request(), timing=timing()),
            client.orders.place(
                request().model_copy(update={"symbol": "ETHUSDX"}),
                timing=timing().model_copy(update={"signal_id": "synthetic-second"}),
            ),
            return_exceptions=True,
        )
        assert broker.orders_sent == 1
        assert sum(isinstance(result, OrderSubmissionUnknownError) for result in results) == 1
        assert all(isinstance(result, OrderError) for result in results)
        assert sorted(entry.state for entry in await journal(client)) == ["NOT_SENT", "UNKNOWN"]
        # A later independent signal is permitted; neither old identity is replayed.
        broker.ack = True
        third = await client.orders.place(
            request(), timing=timing().model_copy(update={"signal_id": "synthetic-third"})
        )
        assert isinstance(third, Order) and broker.orders_sent == 2
        for target, symbol in (
            (timing(), "BTCUSDX"),
            (timing().model_copy(update={"signal_id": "synthetic-second"}), "ETHUSDX"),
        ):
            with pytest.raises(OrderError):
                await client.orders.place(
                    request().model_copy(update={"symbol": symbol}), timing=target
                )
        assert broker.orders_sent == 2
    finally:
        await client.disconnect()


@pytest.mark.asyncio
@pytest.mark.parametrize("operation", ["read", "write"])
async def test_journal_failure_of_another_caller_stops_admitted_submit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, operation: str
) -> None:
    client, broker, _ = await connected(tmp_path)
    entered, release = asyncio.Event(), asyncio.Event()
    original_http = client._context.http.request

    async def blocked_http(method, path, **kwargs):
        if path == "/parameters":
            entered.set()
            await release.wait()
        return await original_http(method, path, **kwargs)

    monkeypatch.setattr(client._context.http, "request", blocked_http)
    store = client._context.journal_storage
    assert store is not None
    original_read, original_write = store.read_journal, store.write_journal

    async def read(binding, signal):
        if operation == "read" and signal == "synthetic-second":
            raise StorageError("synthetic private failure")
        return await original_read(binding, signal)

    async def write(binding, entry):
        if (
            operation == "write"
            and entry.signal_id == "synthetic-second"
            and entry.state == "INTENDED"
        ):
            raise StorageError("synthetic private failure")
        return await original_write(binding, entry)

    monkeypatch.setattr(store, "read_journal", read)
    monkeypatch.setattr(store, "write_journal", write)
    first = asyncio.create_task(client.orders.place(request(), timing=timing()))
    try:
        await asyncio.wait_for(entered.wait(), 1)
        with pytest.raises(StorageError):
            await client.orders.place(
                request(), timing=timing().model_copy(update={"signal_id": "synthetic-second"})
            )
        release.set()
        await asyncio.gather(first, return_exceptions=True)
        assert broker.orders_sent == 0
        assert not client.readiness.orders_ready
        with pytest.raises(StorageError):
            await client.orders.place(
                request(), timing=timing().model_copy(update={"signal_id": "synthetic-third"})
            )
        assert broker.orders_sent == 0
    finally:
        release.set()
        first.cancel()
        await asyncio.gather(first, return_exceptions=True)
        await client.disconnect()


@pytest.mark.asyncio
@pytest.mark.parametrize("stop", ["refuse", "cancel"])
async def test_not_sent_persistence_failure_blocks_waiting_submit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, stop: str
) -> None:
    client, broker, _ = await connected(tmp_path)
    entered, release = asyncio.Event(), asyncio.Event()
    original_ready = client.orders._execution._ready

    async def ready(deadline):
        if deadline.signal_id == timing().signal_id:
            entered.set()
            await release.wait()
            raise OrderError("synthetic pre-dispatch refusal")
        await original_ready(deadline)

    monkeypatch.setattr(client.orders._execution, "_ready", ready)
    store = client._context.journal_storage
    assert store is not None
    original_write = store.write_journal

    async def write(binding, entry):
        if entry.signal_id == timing().signal_id and entry.state == "NOT_SENT":
            raise StorageError("synthetic failure persisting NOT_SENT")
        await original_write(binding, entry)

    monkeypatch.setattr(store, "write_journal", write)
    tasks = [asyncio.create_task(client.orders.place(request(), timing=timing()))]
    try:
        await asyncio.wait_for(entered.wait(), 1)
        tasks.append(
            asyncio.create_task(
                client.orders.place(
                    request().model_copy(update={"symbol": "ETHUSDX"}),
                    timing=timing().model_copy(update={"signal_id": "synthetic-second"}),
                )
            )
        )
        await recorded(client, 2)
        if stop == "cancel":
            tasks[0].cancel()
        else:
            release.set()
        results = await asyncio.gather(*tasks, return_exceptions=True)
        assert isinstance(results[0], StorageError)
        assert broker.orders_sent == 0
        assert not client.readiness.orders_ready
        assert (await journal(client))[1].state == "NOT_SENT"
    finally:
        release.set()
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await client.disconnect()


@pytest.mark.asyncio
async def test_reconcile_journal_failure_blocks_submissions_but_allows_observation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, broker, _ = await connected(tmp_path)
    try:
        accepted = await client.orders.place(request(), timing=timing())
        store = client._context.journal_storage
        assert store is not None
        original_write = store.write_journal
        failing = True

        async def write(binding, entry):
            nonlocal failing
            if failing:
                failing = False
                raise StorageError("synthetic write failure during reconciliation")
            await original_write(binding, entry)

        monkeypatch.setattr(store, "write_journal", write)
        with pytest.raises(StorageError):
            await client.orders.reconcile(
                client_order_id=accepted.client_order_id, symbols=("BTCUSDX",)
            )
        with pytest.raises(StorageError):
            await client.orders.place(
                request(), timing=timing().model_copy(update={"signal_id": "synthetic-second"})
            )
        observed = await client.orders.reconcile(
            client_order_id=accepted.client_order_id, symbols=("BTCUSDX",)
        )
        assert observed.order is not None and observed.order.id == accepted.id
        assert await client.orders._execution.recover() is False
        assert not client.readiness.orders_ready
        assert broker.orders_sent == 1
    finally:
        await client.disconnect()


@pytest.mark.asyncio
async def test_queued_call_cannot_avoid_ambiguity_barrier_by_delayed_start(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, broker, _ = await connected(tmp_path)
    release, entered = asyncio.Event(), asyncio.Event()
    original_execute = client.orders._execution._execute

    async def delayed(*args, **kwargs):
        if args[1] == "synthetic-second":
            entered.set()
            await release.wait()
        return await original_execute(*args, **kwargs)

    monkeypatch.setattr(client.orders._execution, "_execute", delayed)
    broker.fail_send = True
    first = asyncio.create_task(client.orders.place(request(), timing=timing()))
    second = asyncio.create_task(
        client.orders.place(
            request(), timing=timing().model_copy(update={"signal_id": "synthetic-second"})
        )
    )
    try:
        await asyncio.wait_for(entered.wait(), 1)
        with pytest.raises(OrderSubmissionUnknownError):
            await first
        broker.fail_send = False
        release.set()
        with pytest.raises(OrderError):
            await second
        assert broker.orders_sent == 1
        entries = {entry.signal_id: entry for entry in await journal(client)}
        assert entries["synthetic-second"].state == "NOT_SENT"
    finally:
        release.set()
        first.cancel()
        second.cancel()
        await asyncio.gather(first, second, return_exceptions=True)
        await client.disconnect()


@pytest.mark.asyncio
@pytest.mark.parametrize("stop", ["deadline", "cancel"])
async def test_waiting_submit_keeps_deadline_and_not_sent_on_cancel(
    tmp_path: Path, stop: str
) -> None:
    client, broker, clock = await connected(tmp_path)
    broker.ack = False
    tasks = []
    try:
        tasks.append(asyncio.create_task(client.orders.place(request(), timing=timing())))
        await wait_sent(broker, 1)
        tasks.append(
            asyncio.create_task(
                client.orders.place(
                    request().model_copy(update={"symbol": "ETHUSDX"}),
                    timing=timing().model_copy(update={"signal_id": "synthetic-second"}),
                )
            )
        )
        await recorded(client, 2)
        if stop == "cancel":
            tasks[1].cancel()
            with pytest.raises(asyncio.CancelledError):
                await tasks[1]
        else:
            clock.advance(60)
        broker.message("/user/topic/execute", broker.rows[0])
        await tasks[0]
        if stop == "deadline":
            with pytest.raises(OrderDeadlineError):
                await tasks[1]
        assert broker.orders_sent == 1
        entries = {entry.signal_id: entry for entry in await journal(client)}
        assert entries["synthetic-second"].state == "NOT_SENT"
        assert entries["synthetic-second"].intended_entry_at == timing().entry_at
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await client.disconnect()
