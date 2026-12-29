"""Related texts sent together: one request, one charge, consistent terms."""

import json

import httpx
import pytest

from nativ import (
    AsyncNativ, InsufficientCreditsError, Nativ, NativError, ValidationError,
)

from tests.conftest import API_KEY, BASE_URL


def answer(request: httpx.Request) -> httpx.Response:
    """Stand in for the API: translate a list of texts by adding "fr:"."""
    texts = json.loads(json.loads(request.content)["text"])
    return httpx.Response(200, json={
        "translated_text": json.dumps([f"fr:{text}" for text in texts]),
        "metadata": {"word_count": 9, "cost": 100},
        "segment_details": [
            {"translated_text": "", "tm_match": {"score": 90, "match_type": "fuzzy"} if i == 0 else None}
            for i, _ in enumerate(texts)
        ],
    })


def test_related_texts_go_in_one_request(httpx_mock):
    httpx_mock.add_callback(answer)
    with Nativ(api_key=API_KEY, base_url=BASE_URL) as client:
        results = client.translate_batch(
            ["Sign up", "Log in"], "French", target_language_code="fr",
            context="Login page", formality="formal", shared_context=True,
        )
    assert [r.translated_text for r in results] == ["fr:Sign up", "fr:Log in"]
    assert results[0].tm_match.score == 90 and results[1].tm_match is None
    assert sum(r.metadata.cost for r in results) == 100
    sent = [json.loads(request.content) for request in httpx_mock.get_requests()]
    assert len(sent) == 1
    assert json.loads(sent[0]["text"]) == ["Sign up", "Log in"]
    assert sent[0]["context"] == "Login page" and sent[0]["formality"] == "formal"
    assert sent[0]["language_code"] == "fr"


@pytest.mark.parametrize("shared", [True, False])
def test_a_limit_and_a_glossary_apply_to_every_text(httpx_mock, shared):
    def reply(request):
        if shared:
            return answer(request)
        return httpx.Response(200, json={"translated_text": "Jetzt sparen", "metadata": {}})

    httpx_mock.add_callback(reply, is_reusable=True)
    with Nativ(api_key=API_KEY, base_url=BASE_URL) as client:
        client.translate_batch(
            ["Save now", "Free delivery"], "German", max_characters=30,
            glossary="term,translation\ndelivery,Versand", shared_context=shared,
        )
    sent = [json.loads(request.content) for request in httpx_mock.get_requests()]
    assert len(sent) == (1 if shared else 2)
    for body in sent:
        assert body["max_characters"] == 30
        assert body["glossary"] == "term,translation\ndelivery,Versand"


def test_long_lists_are_split_and_keep_their_order(httpx_mock):
    httpx_mock.add_callback(answer, is_reusable=True)
    texts = [f"Text {n}" for n in range(1100)]
    with Nativ(api_key=API_KEY, base_url=BASE_URL) as client:
        results = client.translate_batch(texts, "French", shared_context=True)
    assert [r.translated_text for r in results] == [f"fr:{text}" for text in texts]
    sent = [json.loads(request.content) for request in httpx_mock.get_requests()]
    assert [len(json.loads(body["text"])) for body in sent] == [500, 500, 100]
    assert not any("context_list" in body for body in sent)


def test_long_texts_stay_within_the_text_limit(httpx_mock):
    httpx_mock.add_callback(answer, is_reusable=True)
    with Nativ(api_key=API_KEY, base_url=BASE_URL) as client:
        client.translate_batch(["x" * 20_000] * 5, "French", shared_context=True)
    sent = [json.loads(request.content)["text"] for request in httpx_mock.get_requests()]
    assert [len(json.loads(text)) for text in sent] == [2, 2, 1]
    assert max(map(len, sent)) <= 50_000


def _notes_sent(httpx_mock):
    return [json.loads(request.content).get("context_list") for request in httpx_mock.get_requests()]


def test_notes_stay_with_their_texts(httpx_mock):
    httpx_mock.add_callback(answer, is_reusable=True)
    texts = [f"Text {n}" for n in range(501)]
    notes = [None if n == 7 else f"screen{n}.title" for n in range(501)]
    with Nativ(api_key=API_KEY, base_url=BASE_URL) as client:
        client.translate_batch(texts, "French", shared_context=True, context_list=notes)
    assert _notes_sent(httpx_mock) == [notes[:500], notes[500:]]


@pytest.mark.anyio
async def test_the_async_client_sends_notes_too(httpx_mock):
    httpx_mock.add_callback(answer)
    async with AsyncNativ(api_key=API_KEY, base_url=BASE_URL) as client:
        await client.translate_batch(["Open", "Save"], "French", shared_context=True, context_list=["door.state", None])
        with pytest.raises(ValidationError, match="shared_context=True"):
            await client.translate_batch(["Open"], "French", context_list=["door.state"])
    assert _notes_sent(httpx_mock) == [["door.state", None]]


def test_notes_that_do_not_fit_the_texts_are_refused_before_paying(httpx_mock):
    with Nativ(api_key=API_KEY, base_url=BASE_URL) as client:
        with pytest.raises(ValidationError, match="3 notes for 2 texts"):
            client.translate_batch(["Open", "Save"], "French", shared_context=True, context_list=["a", "b", "c"])
        with pytest.raises(ValidationError, match="shared_context=True"):
            client.translate_batch(["Open"], "French", context_list=["door.state"])
    assert httpx_mock.get_requests() == []


async def _async_batch(texts):
    async with AsyncNativ(api_key=API_KEY, base_url=BASE_URL) as client:
        return await client.translate_batch(texts, "French", shared_context=True)


@pytest.mark.anyio
async def test_async_client_does_the_same(httpx_mock):
    httpx_mock.add_callback(answer)
    results = await _async_batch(["Hello", "Bye"])
    assert [r.translated_text for r in results] == ["fr:Hello", "fr:Bye"]
    assert len(httpx_mock.get_requests()) == 1


@pytest.mark.parametrize("translated", ['["one"]', '["one", ""]', "not json", '["one", 2]'])
def test_an_incomplete_answer_is_never_returned(httpx_mock, translated):
    httpx_mock.add_response(json={"translated_text": translated, "metadata": {}})
    with Nativ(api_key=API_KEY, base_url=BASE_URL) as client:
        with pytest.raises(NativError, match="incomplete"):
            client.translate_batch(["a", "b"], "French", shared_context=True)


def test_texts_are_sent_one_by_one_unless_asked(httpx_mock):
    httpx_mock.add_response(json={"translated_text": "x", "metadata": {}}, is_reusable=True)
    with Nativ(api_key=API_KEY, base_url=BASE_URL) as client:
        client.translate_batch(["a", "b"], "French")
    assert len(httpx_mock.get_requests()) == 2


def test_errors_say_what_to_do_next(httpx_mock):
    httpx_mock.add_response(status_code=402, json={"detail": "Insufficient credits"})
    with Nativ(api_key=API_KEY, base_url=BASE_URL) as client:
        with pytest.raises(InsufficientCreditsError) as caught:
            client.translate("Hello", "French")
    assert str(caught.value) == "Insufficient credits"
    assert "run out of credits" in caught.value.hint
    if hasattr(caught.value, "__notes__"):
        assert caught.value.__notes__ == [caught.value.hint]


def test_field_errors_name_the_field(httpx_mock):
    httpx_mock.add_response(status_code=422, json={"detail": [
        {"loc": ["body", "language"], "msg": "Field required", "input": {"text": "secret"}},
    ]})
    with Nativ(api_key=API_KEY, base_url=BASE_URL) as client:
        with pytest.raises(ValidationError) as caught:
            client.translate("Hello", "French")
    assert str(caught.value) == "language: Field required"


def test_a_missing_key_does_not_repeat_itself(monkeypatch):
    monkeypatch.delenv("NATIV_API_KEY", raising=False)
    with pytest.raises(NativError) as caught:
        Nativ()
    assert "NATIV_API_KEY" in str(caught.value) and caught.value.hint == ""
