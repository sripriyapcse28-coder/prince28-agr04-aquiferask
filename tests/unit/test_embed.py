import httpx
import pytest

from aquiferask.ingest.embed import (
    ApiEmbedder,
    EmbeddingError,
    FakeEmbedder,
    TokenPace,
    cosine,
    fit,
)


def test_fit_normalizes_vector():
    result = fit([3.0, 4.0], 2)

    assert result == pytest.approx([0.6, 0.8])


def test_fit_truncates_vector():
    result = fit([3.0, 4.0, 100.0], 2)

    assert result == pytest.approx([0.6, 0.8])


def test_fit_rejects_short_vector():
    with pytest.raises(EmbeddingError):
        fit([1.0, 2.0], 3)


def test_cosine_similarity():
    assert cosine([1.0, 0.0], [1.0, 0.0]) == pytest.approx(1.0)
    assert cosine([1.0, 0.0], [0.0, 1.0]) == pytest.approx(0.0)


@pytest.mark.asyncio
async def test_fake_embedder_is_deterministic():
    embedder = FakeEmbedder(dims=8)

    first = await embedder.embed(["groundwater data"])
    second = await embedder.embed(["groundwater data"])

    assert first == second
    assert len(first[0]) == 8
    assert len(embedder.texts) == 2


@pytest.mark.asyncio
async def test_fake_embedder_returns_normalized_vectors():
    embedder = FakeEmbedder(dims=8)

    vectors = await embedder.embed(["water quality"])

    assert sum(value * value for value in vectors[0]) == pytest.approx(1.0)


@pytest.mark.asyncio
async def test_api_embedder_sorts_results_by_index():
    def handler(request):
        return httpx.Response(
            200,
            json={
                "data": [
                    {"index": 1, "embedding": [0.0, 1.0]},
                    {"index": 0, "embedding": [1.0, 0.0]},
                ]
            },
        )

    client = httpx.AsyncClient(
        transport=httpx.MockTransport(handler),
        base_url="https://test.example",
    )

    embedder = ApiEmbedder(
        "https://test.example",
        "test-key",
        "test-model",
        2,
        client=client,
    )

    try:
        vectors = await embedder.embed(["first", "second"])

        assert vectors[0] == pytest.approx([1.0, 0.0])
        assert vectors[1] == pytest.approx([0.0, 1.0])
        assert embedder.requests == 1
    finally:
        await embedder.aclose()


@pytest.mark.asyncio
async def test_api_embedder_retries_rate_limit():
    attempts = 0
    waits = []

    async def fake_sleep(seconds):
        waits.append(seconds)

    def handler(request):
        nonlocal attempts
        attempts += 1

        if attempts == 1:
            return httpx.Response(429, text="Rate limited")

        return httpx.Response(
            200,
            json={"data": [{"index": 0, "embedding": [1.0, 0.0]}]},
        )

    client = httpx.AsyncClient(
        transport=httpx.MockTransport(handler),
        base_url="https://test.example",
    )

    embedder = ApiEmbedder(
        "https://test.example",
        "test-key",
        "test-model",
        2,
        client=client,
        sleep=fake_sleep,
    )

    try:
        vectors = await embedder.embed(["water"])

        assert len(vectors) == 1
        assert attempts == 2
        assert waits == [2.0]
    finally:
        await embedder.aclose()


@pytest.mark.asyncio
async def test_api_embedder_splits_batch_after_bad_request():
    batch_sizes = []

    def handler(request):
        body = request.read()
        import json

        inputs = json.loads(body)["input"]
        batch_sizes.append(len(inputs))

        if len(inputs) > 1:
            return httpx.Response(400, text="Batch too large")

        return httpx.Response(
            200,
            json={"data": [{"index": 0, "embedding": [1.0, 0.0]}]},
        )

    client = httpx.AsyncClient(
        transport=httpx.MockTransport(handler),
        base_url="https://test.example",
    )

    embedder = ApiEmbedder(
        "https://test.example",
        "test-key",
        "test-model",
        2,
        batch=2,
        client=client,
    )

    try:
        vectors = await embedder.embed(["first", "second"])

        assert len(vectors) == 2
        assert batch_sizes == [2, 1, 1]
        assert embedder.batch == 1
    finally:
        await embedder.aclose()


@pytest.mark.asyncio
async def test_token_pace_waits_when_rate_limit_would_be_exceeded():
    current_time = 0.0
    waits = []

    def clock():
        return current_time

    async def fake_sleep(seconds):
        waits.append(seconds)

    pace = TokenPace(
        per_minute=60000,
        clock=clock,
        sleep=fake_sleep,
    )

    await pace.wait(100)
    await pace.wait(100)

    assert waits == pytest.approx([0.1])


@pytest.mark.asyncio
async def test_api_embedder_does_not_retry_non_retryable_error():
    attempts = 0

    def handler(request):
        nonlocal attempts
        attempts += 1
        return httpx.Response(401, text="Invalid API key")

    client = httpx.AsyncClient(
        transport=httpx.MockTransport(handler),
        base_url="https://test.example",
    )

    embedder = ApiEmbedder(
        "https://test.example",
        "test-key",
        "test-model",
        2,
        client=client,
    )

    try:
        with pytest.raises(EmbeddingError) as error:
            await embedder.embed(["water"])

        assert error.value.status == 401
        assert attempts == 1
        assert embedder.requests == 1
    finally:
        await embedder.aclose()
