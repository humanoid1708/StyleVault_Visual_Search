
from app.assistant import ShoppingAssistant


def make(tiny_catalog, monkeypatch):
    monkeypatch.setenv("ASSISTANT_LLM", "off")
    return ShoppingAssistant(tiny_catalog)


def test_rule_based_intent(tiny_catalog, monkeypatch):
    a = make(tiny_catalog, monkeypatch)
    it = a.rule_intent("a blue shirt for men under 1200 and what goes with it")
    assert it["gender"] == "men" and it["color"] == "blue" and it["category"] == "Shirts"
    assert it["max_price"] == 1200 and it["complete_the_look"] is True


def test_women_is_not_parsed_as_men(tiny_catalog, monkeypatch):
    assert make(tiny_catalog, monkeypatch).rule_intent("jeans for women")["gender"] == "women"


class FakeEmbedder:
    def embed_text(self, texts):
        import numpy as np
        return np.repeat(np.ones((1, 8), np.float32) / np.sqrt(8), len(texts), 0)


def test_graph_runs_end_to_end_without_llm(tiny_catalog, monkeypatch):
    tiny_catalog.embedder = FakeEmbedder()
    out = make(tiny_catalog, monkeypatch).chat("blue shirt for men, complete the look")
    assert out["llm_used"] is False
    assert out["products"] and all(p["category"] == "Shirts" for p in out["products"])
    assert {p["role"] for p in out["outfit"]} <= {"Bottomwear", "Shoes"}
    assert "Blue Shirt" in out["reply"]
