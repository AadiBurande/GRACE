"""
Configurable model roles (Phase 2): provider resolution with the API fallback
rule, provider request formats, JSON-validity accounting, the reranker, and
the evaluation guard against mixing models within one run.
"""

import importlib.util
import json
from pathlib import Path

import pytest
from pydantic import BaseModel, SecretStr

import app.llm.provider as prov
from app.config.settings import LLMProviderType, Settings, settings
from app.llm import stats
from app.llm.anthropic_provider import AnthropicProvider
from app.llm.ollama_provider import OllamaProvider
from app.llm.openai_compat_provider import OpenAICompatProvider


_API_REACHABLE = prov.api_reachable   # the cached function (tests may swap the module attribute)


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    _API_REACHABLE.cache_clear()
    stats.reset()
    yield
    _API_REACHABLE.cache_clear()


class TestResolution:
    def test_auto_without_key_is_local_ollama(self, monkeypatch):
        monkeypatch.setattr(settings, "llm_provider", LLMProviderType.AUTO)
        monkeypatch.setattr(settings, "anthropic_api_key", SecretStr(""))
        c = prov.resolve_role("llm")
        assert (c.provider, c.model) == ("ollama", settings.llm_model) and "no API key" in c.reason

    def test_auto_with_reachable_api_uses_the_api_model(self, monkeypatch):
        monkeypatch.setattr(settings, "llm_provider", LLMProviderType.AUTO)
        monkeypatch.setattr(prov, "api_reachable", lambda: True)
        c = prov.resolve_role("llm")
        assert (c.provider, c.vendor, c.model) == ("api", settings.api_vendor, settings.api_model)

    def test_api_requested_but_unreachable_falls_back_to_ollama(self, monkeypatch):
        monkeypatch.setattr(settings, "vision_provider", LLMProviderType.API)
        monkeypatch.setattr(settings, "anthropic_api_key", SecretStr("sk-test"))
        monkeypatch.setattr(prov, "api_reachable", lambda: False)
        c = prov.resolve_role("vision")
        assert c.provider == "ollama" and c.model == settings.vision_model and "did not answer" in c.reason

    def test_embeddings_never_switch_automatically(self, monkeypatch):
        monkeypatch.setattr(settings, "embed_provider", LLMProviderType.AUTO)
        monkeypatch.setattr(prov, "api_reachable", lambda: True)
        assert prov.resolve_role("embed").provider == "ollama"

    def test_llamacpp_role_uses_its_base_url(self, monkeypatch):
        monkeypatch.setattr(settings, "llm_provider", LLMProviderType.LLAMACPP)
        monkeypatch.setattr(settings, "llm_base_url", "http://localhost:8080/v1")
        c = prov.resolve_role("llm")
        assert (c.provider, c.base_url) == ("llamacpp", "http://localhost:8080/v1")
        assert isinstance(prov.get_llm_provider(), OpenAICompatProvider)

    def test_api_health_is_checked_once_per_process(self, monkeypatch):
        calls = []

        class R:
            status_code = 200

        monkeypatch.setattr(settings, "anthropic_api_key", SecretStr("sk-test"))
        monkeypatch.setattr(prov.httpx, "get", lambda *a, **k: calls.append(1) or R())
        assert prov.api_reachable() and prov.api_reachable()
        assert len(calls) == 1

    def test_fixed_judge_model(self, monkeypatch):
        monkeypatch.setattr(settings, "eval_judge_model", "qwen2.5:7b")
        monkeypatch.setattr(settings, "llm_model", "qwen3.5:4b")
        judge = prov.get_judge_provider()
        assert isinstance(judge, OllamaProvider) and judge.model == "qwen2.5:7b"

    def test_describe_models_logs_every_role(self, monkeypatch):
        monkeypatch.setattr(settings, "llm_provider", LLMProviderType.OLLAMA)
        monkeypatch.setattr(settings, "vision_provider", LLMProviderType.OLLAMA)
        monkeypatch.setattr(prov, "_ollama_details", lambda m: {"quantization": "Q4_K_M", "parameter_size": "4.7B"})
        cfg = prov.describe_models()
        assert {"llm", "vision", "embed", "rerank", "judge"} <= set(cfg)
        assert cfg["llm"]["quantization"] == "Q4_K_M" and cfg["llm"]["num_ctx"] == settings.llm_num_ctx
        assert cfg["embed"]["collection"] == settings.chroma_collection_name


def test_env_files_are_absolute_and_prefix_newlines_unescape():
    files = Settings.model_config["env_file"]
    assert all(Path(f).is_absolute() for f in files)
    s = Settings(embed_query_prefix="Instruct: retrieve\\nQuery: ")
    assert s.embed_query_prefix == "Instruct: retrieve\nQuery: "


class _Out(BaseModel):
    verdict: str


class _ScriptedLLM(OllamaProvider):
    def __init__(self, replies):
        super().__init__(model="m")
        self.replies = list(replies)

    async def generate(self, prompt, system_prompt=None, temperature=0.1, max_tokens=4096, **kwargs):
        assert kwargs.get("json_mode") is True
        return self.replies.pop(0)


class TestStructuredOutputAccounting:
    async def test_ok_repaired_retried_and_failed_are_counted(self):
        await _ScriptedLLM(['{"verdict": "a"}']).generate_structured("q", _Out)
        await _ScriptedLLM(['{"verdict": "a",']).generate_structured("q", _Out)        # repaired
        await _ScriptedLLM(["not json", '{"verdict": "a"}']).generate_structured("q", _Out)
        with pytest.raises(ValueError):
            await _ScriptedLLM(["nope", "still nope"]).generate_structured("q", _Out)
        s = stats.STATS
        assert (s.json_calls, s.json_ok_first_try, s.json_repaired, s.json_retried_ok, s.json_failed) == (4, 1, 1, 1, 1)
        rates = stats.summarize(stats.snapshot())
        assert rates["json_valid_first_try_rate"] == 0.25 and rates["json_valid_eventually_rate"] == 0.75


class _Resp:
    def __init__(self, payload, status=200):
        self._p, self.status_code = payload, status

    def raise_for_status(self):
        pass

    def json(self):
        return self._p


class TestOllama:
    async def test_think_switch_only_for_thinking_models_and_stats(self, monkeypatch):
        import app.llm.ollama_provider as op

        op._THINKING.clear()
        sent = []

        async def post(url, json):
            if url == "/api/show":
                return _Resp({"capabilities": ["completion", "thinking"] if json["model"] == "qwen3.5:4b" else ["completion"]})
            sent.append(json)
            return _Resp({"response": "<think>hmm</think>answer", "eval_count": 50, "eval_duration": 2_000_000_000,
                          "prompt_eval_count": 100, "prompt_eval_duration": 500_000_000})

        p = OllamaProvider(model="qwen3.5:4b", think=False)
        monkeypatch.setattr(p._client, "post", post)
        assert await p.generate("q") == "answer"
        assert sent[-1]["think"] is False and sent[-1]["options"]["num_ctx"] == p.num_ctx
        await p.generate("q", model="qwen2.5:7b")
        assert "think" not in sent[-1]
        assert stats.STATS.output_tokens == 100 and stats.summarize(stats.snapshot())["output_tokens_per_s"] == 25.0

    async def test_embeddings_load_with_the_configured_window(self, monkeypatch):
        """qwen3-embedding would otherwise load with 32768 tokens (6 GB) and push the LLM off the GPU."""
        sent = []

        async def post(url, json):
            sent.append(json)
            return _Resp({"embeddings": [[0.1]] * len(json["input"])})

        monkeypatch.setattr(settings, "embed_model", "qwen3-embedding:0.6b")
        monkeypatch.setattr(settings, "embed_num_ctx", 2048)
        embedder = prov.get_embedder()
        monkeypatch.setattr(embedder._client, "post", post)
        assert await embedder.embed(["a", "b"]) == [[0.1], [0.1]]
        assert sent[0]["model"] == "qwen3-embedding:0.6b" and sent[0]["options"] == {"num_ctx": 2048}
        assert prov.resolve_role("embed").num_ctx == 2048


class TestOpenAICompat:
    async def test_chat_payload_images_json_and_token_field(self, monkeypatch):
        sent = {}

        async def post(url, json):
            sent[url] = json
            return _Resp({"choices": [{"message": {"content": "ok"}}],
                          "timings": {"prompt_n": 10, "prompt_ms": 100, "predicted_n": 20, "predicted_ms": 1000}})

        p = OpenAICompatProvider(base_url="http://x/v1", model="m", vendor="llamacpp")
        monkeypatch.setattr(p._client, "post", post)
        assert await p.generate("q", system_prompt="s", images=["AAAA"], json_mode=True) == "ok"
        body = sent["/chat/completions"]
        assert body["messages"][0] == {"role": "system", "content": "s"}
        assert body["messages"][1]["content"][1]["image_url"]["url"].startswith("data:image/png;base64,AAAA")
        assert body["response_format"] == {"type": "json_object"} and body["max_tokens"] == 4096
        assert stats.STATS.output_tokens == 20 and stats.STATS.output_seconds == 1.0
        openai = OpenAICompatProvider(base_url="http://x/v1", model="m", vendor="openai")
        monkeypatch.setattr(openai._client, "post", post)
        await openai.generate("q")
        assert "max_completion_tokens" in sent["/chat/completions"]

    async def test_embeddings_keep_input_order_and_rerank_scores(self, monkeypatch):
        async def post(url, json):
            if url == "/embeddings":
                return _Resp({"data": [{"index": 1, "embedding": [2.0]}, {"index": 0, "embedding": [1.0]}]})
            return _Resp({"results": [{"index": 1, "relevance_score": 0.9}, {"index": 0, "relevance_score": 0.1}]})

        p = OpenAICompatProvider(base_url="http://x/v1", model="m")
        monkeypatch.setattr(p._client, "post", post)
        assert await p.embed(["a", "b"]) == [[1.0], [2.0]]
        assert await p.rerank("q", ["a", "b"]) == [0.1, 0.9]


class TestAnthropic:
    async def test_messages_request_with_image_and_usage(self):
        captured = {}

        class Block:
            type, text = "text", "chart says 5"

        class Msg:
            content = [Block()]

            class usage:
                input_tokens, output_tokens = 12, 3

        class Messages:
            async def create(self, **kw):
                captured.update(kw)
                return Msg()

        class Client:
            messages = Messages()

        p = AnthropicProvider(model="claude-test", client=Client())
        assert await p.generate("read it", system_prompt="sys", images=["QUJD"]) == "chart says 5"
        content = captured["messages"][0]["content"]
        assert content[0]["type"] == "image" and content[0]["source"]["data"] == "QUJD"
        assert content[1] == {"type": "text", "text": "read it"} and captured["system"] == "sys"
        assert stats.STATS.output_tokens == 3
        with pytest.raises(NotImplementedError):
            await p.embed(["x"])


class TestReranker:
    async def test_vector_tool_reranks_and_keeps_top_n(self, monkeypatch):
        import app.tools.vector_search_tool as vs

        class Coll:
            def query(self, query_embeddings, n_results, include, where=None):
                ids = [f"C{i}" for i in range(n_results)]
                return {"documents": [[f"text {i}." for i in range(n_results)]],
                        "metadatas": [[{"document_id": "DOC-NVDA-10-K-2026", "section": "Item 1", "page_start": 1,
                                        "page_end": 2, "parent_chunk_id": ""} for _ in ids]],
                        "distances": [[0.1 + i * 0.01 for i in range(n_results)]], "ids": [ids]}

        class Emb:
            async def embed(self, texts):
                return [[1.0] for _ in texts]

        async def scores(query, docs):
            return [i / len(docs) for i in range(len(docs))]     # reverses the embedding order

        monkeypatch.setattr(vs, "get_embedder", lambda: Emb())
        monkeypatch.setattr(vs.chroma_client, "get_or_create_collection", lambda *a, **k: Coll())
        monkeypatch.setattr(vs, "reranker_enabled", lambda: True)
        monkeypatch.setattr(vs, "rerank_scores", scores)
        monkeypatch.setattr(vs.settings, "retrieval_section_boost", False)
        monkeypatch.setattr(vs.settings, "retrieval_query_expansion", False)
        monkeypatch.setattr(vs.settings, "rerank_candidates", 20)
        monkeypatch.setattr(vs.settings, "rerank_top_n", 8)
        r = await vs.run_vector_search("Which firm audits NVIDIA?")
        ids = [ref.chunk_id for ref in r.source_refs]
        assert len(ids) == 8 and ids[0] == "C19" and ids[-1] == "C12"

    async def test_baseline_uses_the_same_rerank_stack(self, monkeypatch):
        """Fairness: mode A over-fetches RERANK_CANDIDATES and keeps the reranker's top k, like GRACE."""
        import app.evaluation.baseline as bl

        asked = {}

        class Coll:
            def query(self, query_embeddings, n_results, include):
                asked["n_results"] = n_results
                return {"documents": [[f"text {i}" for i in range(n_results)]],
                        "metadatas": [[{"document_id": f"D{i}"} for i in range(n_results)]]}

        class Emb:
            async def embed(self, texts):
                asked["query"] = texts[0]
                return [[1.0]]

        class LLM:
            async def generate(self, prompt, **kw):
                asked["prompt"] = prompt
                return "answer"

        async def scores(query, docs):
            return [i / len(docs) for i in range(len(docs))]

        monkeypatch.setattr(bl, "get_embedder", lambda: Emb())
        monkeypatch.setattr(bl, "get_llm_provider", lambda: LLM())
        monkeypatch.setattr(bl.chroma_client, "_client", object())
        monkeypatch.setattr(bl.chroma_client, "get_or_create_collection", lambda *a, **k: Coll())
        monkeypatch.setattr(bl, "reranker_enabled", lambda: True)
        monkeypatch.setattr(bl, "rerank_scores", scores)
        monkeypatch.setattr(bl.settings, "rerank_candidates", 20)
        monkeypatch.setattr(bl.settings, "embed_query_prefix", "search_query: ")
        r = await bl.answer_baseline("Who audits Intel?")
        assert asked["n_results"] == 20 and asked["query"] == "search_query: Who audits Intel?"
        assert r.contexts[0] == "text 19" and len(r.contexts) == bl.TOP_K and r.contexts[-1] == "text 12"

    def test_unit_scaling(self):
        from app.vector.reranker import _to_unit
        assert _to_unit([0.2, 0.9]) == [0.2, 0.9]
        assert all(0 < s < 1 for s in _to_unit([-3.0, 4.0]))


def _load_run_evaluation():
    path = Path(__file__).resolve().parents[3] / "scripts" / "run_evaluation.py"
    spec = importlib.util.spec_from_file_location("run_evaluation", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_resumed_run_refuses_a_different_model_configuration(tmp_path):
    rev = _load_run_evaluation()
    a = {"llm": {"provider": "ollama", "model": "qwen3.5:4b", "reason": "x"}, "embed": {"model": "nomic"}}
    rev._guard_model_config(tmp_path, a)
    rev._guard_model_config(tmp_path, {**a, "llm": {**a["llm"], "reason": "different wording"}})   # same models: ok
    with pytest.raises(SystemExit):
        rev._guard_model_config(tmp_path, {**a, "llm": {"provider": "ollama", "model": "qwen3.5:9b"}})
    assert json.loads((tmp_path / "model_config.json").read_text())["llm"]["model"] == "qwen3.5:4b"
