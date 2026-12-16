"""
AI shopping assistant — a LangGraph workflow grounded in the retrieval engine.

    understand ──► retrieve ──► (wants outfit?) ──► complete_look ──► respond
                                      └───────────── no ─────────────┘

  understand    : Claude turns the free-text request into a structured intent
                  (search phrase + gender / colour / category / budget filters) using
                  structured outputs (JSON-schema constrained), so parsing never fails.
  retrieve      : CLIP text->image search + metadata filters over the 44k catalog.
  complete_look : for the top item, fetch complementary pieces (topwear -> bottomwear + shoes...)
                  with the same engine — the LLM never invents products.
  respond       : Claude writes a short reply that may ONLY reference the retrieved items
                  (grounding: product names/prices are passed in, ids are returned to the UI).

The LLM is optional: without credentials (or on any API error / refusal) each LLM node falls
back to a deterministic rule-based implementation, so the feature always works in a demo.

Config: ANTHROPIC_API_KEY (or `ant auth login`), ASSISTANT_MODEL (default claude-opus-5-5),
        ASSISTANT_LLM=auto|on|off.
"""

from __future__ import annotations

import json
import logging
import os
import re
from pathlib import Path
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from src.retrieval import HybridSearcher

log = logging.getLogger("assistant")

MODEL = os.environ.get("ASSISTANT_MODEL", "claude-opus-5-5")

INTENT_SCHEMA = {
    "type": "object",
    "properties": {
        "search_query": {"type": "string", "description": "short visual description to search for, e.g. 'navy blue slim fit formal shirt'"},
        "gender": {"anyOf": [{"type": "string", "enum": ["men", "women", "boys", "girls", "kids", "unisex"]}, {"type": "null"}]},
        "color": {"anyOf": [{"type": "string"}, {"type": "null"}]},
        "category": {"anyOf": [{"type": "string"}, {"type": "null"}]},
        "max_price": {"anyOf": [{"type": "integer"}, {"type": "null"}]},
        "complete_the_look": {"type": "boolean"},
    },
    "required": ["search_query", "gender", "color", "category", "max_price", "complete_the_look"],
    "additionalProperties": False,
}

# Which sub-categories complete an outfit, keyed by the anchor item's sub_category
COMPLEMENTS = {
    "Topwear": ["Bottomwear", "Shoes"],
    "Bottomwear": ["Topwear", "Shoes"],
    "Dress": ["Sandal", "Bags"],
    "Saree": ["Jewellery", "Sandal"],
    "Shoes": ["Topwear", "Bottomwear"],
    "Sandal": ["Dress", "Bags"],
    "Flip Flops": ["Topwear", "Bottomwear"],
    "Watches": ["Topwear", "Shoes"],
    "Bags": ["Dress", "Sandal"],
    "Innerwear": ["Loungewear and Nightwear"],
    "Loungewear and Nightwear": ["Flip Flops"],
}
DEFAULT_COMPLEMENTS = ["Shoes", "Bags"]
OUTFIT_WORDS = re.compile(r"\b(outfit|complete (the|my) look|goes? with|pair(ed)? with|match(es|ing)?|wear with|style (it|this))\b", re.I)


class State(TypedDict, total=False):
    message: str
    history: list[dict]
    intent: dict
    products: list[dict]
    outfit: list[dict]
    reply: str
    llm_used: bool


def _llm_enabled() -> bool:
    mode = os.environ.get("ASSISTANT_LLM", "auto").lower()
    if mode in ("on", "off"):
        return mode == "on"
    return bool(
        os.environ.get("ANTHROPIC_API_KEY")
        or os.environ.get("ANTHROPIC_AUTH_TOKEN")
        or os.environ.get("ANTHROPIC_PROFILE")
        or (Path.home() / ".config" / "anthropic").exists()
    )


class ShoppingAssistant:
    def __init__(self, searcher: HybridSearcher, client=None):
        self.s = searcher
        meta = searcher.cat.meta
        self.colors = sorted({c.lower() for c in meta["primary_color"].unique() if c}, key=len, reverse=True)
        self.categories = sorted({c for c in meta["category"].unique() if c}, key=len, reverse=True)
        self.llm_enabled = client is not None or _llm_enabled()
        self.client = client
        if self.llm_enabled and self.client is None:
            import anthropic

            self.client = anthropic.Anthropic()
        self.graph = self._build_graph()

    # ------------------------------------------------------------------ graph
    def _build_graph(self):
        g = StateGraph(State)
        g.add_node("understand", self.understand)
        g.add_node("retrieve", self.retrieve)
        g.add_node("complete_look", self.complete_look)
        g.add_node("respond", self.respond)
        g.add_edge(START, "understand")
        g.add_edge("understand", "retrieve")
        g.add_conditional_edges(
            "retrieve",
            lambda st: "complete_look" if st["intent"].get("complete_the_look") and st["products"] else "respond",
            {"complete_look": "complete_look", "respond": "respond"},
        )
        g.add_edge("complete_look", "respond")
        g.add_edge("respond", END)
        return g.compile()

    def chat(self, message: str, history: list[dict] | None = None) -> dict:
        out = self.graph.invoke({"message": message, "history": history or [], "llm_used": False})
        return {
            "reply": out["reply"],
            "intent": out["intent"],
            "products": out["products"],
            "outfit": out.get("outfit", []),
            "llm_used": out["llm_used"],
        }

    # ------------------------------------------------------------------ LLM helper
    def _call(self, system: str, messages: list[dict], output_schema: dict | None = None) -> str | None:
        """One Claude call; returns text or None (caller falls back to rules)."""
        if not self.llm_enabled:
            return None
        import anthropic

        kwargs = {"output_config": {"effort": "low"}}
        if output_schema:
            kwargs["output_config"]["format"] = {"type": "json_schema", "schema": output_schema}
        try:
            resp = self.client.beta.messages.create(
                model=MODEL,
                max_tokens=4000,
                system=system,
                messages=messages,
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",  # on a safety-classifier decline, re-run on a fallback model
                **kwargs,
            )
        except anthropic.RateLimitError:
            log.warning("assistant: rate limited, using rule-based fallback")
            return None
        except anthropic.APIStatusError as e:
            log.warning("assistant: API error %s, using rule-based fallback", e.status_code)
            return None
        except anthropic.APIConnectionError:
            log.warning("assistant: network error, using rule-based fallback")
            return None
        if resp.stop_reason == "refusal":
            return None
        return next((b.text for b in resp.content if b.type == "text"), None)

    # ------------------------------------------------------------------ nodes
    def understand(self, st: State) -> dict:
        convo = [{"role": h["role"], "content": h["content"]} for h in st["history"][-6:]]
        convo.append({"role": "user", "content": st["message"]})
        text = self._call(
            "You convert a shopper's message into search filters for a fashion catalog "
            "(Indian e-commerce, prices in INR). Use earlier turns for context, e.g. 'cheaper ones' "
            "refers to the previous request. Leave a filter null unless the shopper implies it. "
            f"category, when set, must be one of: {', '.join(self.categories)}. "
            "Set complete_the_look true when they ask for an outfit or what goes with an item.",
            convo,
            INTENT_SCHEMA,
        )
        if text:
            try:
                intent = json.loads(text)
                if intent.get("category") not in self.categories:
                    intent["category"] = None
                return {"intent": intent, "llm_used": True}
            except json.JSONDecodeError:
                pass
        return {"intent": self.rule_intent(st["message"])}

    def rule_intent(self, msg: str) -> dict:
        low = msg.lower()
        gender = next((g for g, pat in [("women", r"\b(women|woman|ladies|female|her)\b"),
                                        ("men", r"\b(men|man|male|guys?|him)\b"),
                                        ("girls", r"\bgirls?\b"), ("boys", r"\bboys?\b"),
                                        ("kids", r"\bkids?|child(ren)?\b")]
                       if re.search(pat, low)), None)
        color = next((c for c in self.colors if re.search(rf"\b{re.escape(c)}\b", low)), None)
        category = next((c for c in self.categories
                         if re.search(rf"\b{re.escape(c.lower().rstrip('s'))}s?\b", low)), None)
        price = re.search(r"(?:under|below|less than|within|upto|up to|max)\s*(?:rs\.?|inr|₹)?\s*(\d{3,6})", low)
        return {
            "search_query": msg.strip()[:120],
            "gender": gender,
            "color": color,
            "category": category,
            "max_price": int(price.group(1)) if price else None,
            "complete_the_look": bool(OUTFIT_WORDS.search(msg)),
        }

    def _hydrate(self, results: list[dict]) -> list[dict]:
        out = []
        for r in results:
            p = self.s.product(r["p_id"]) or {}
            out.append({"p_id": r["p_id"], "score": r["score"], "name": p.get("product_name"),
                        "category": p.get("category"), "sub_category": p.get("sub_category"),
                        "color": p.get("primary_color"), "gender": p.get("gender"), "price": p.get("price")})
        return out

    def retrieve(self, st: State) -> dict:
        it = st["intent"]
        filters = {k: it.get(k) for k in ("gender", "color", "category", "max_price") if it.get(k)}
        res = self.s.search_text(it["search_query"], k=8, filters=filters or None)
        if not res.results and filters:  # over-constrained: relax colour, then everything
            relaxed = {k: v for k, v in filters.items() if k != "color"}
            res = self.s.search_text(it["search_query"], k=8, filters=relaxed or None)
        return {"products": self._hydrate(res.results)}

    def complete_look(self, st: State) -> dict:
        anchor = st["products"][0]
        gender = st["intent"].get("gender") or (anchor["gender"] or "").lower() or None
        outfit = []
        for sub in COMPLEMENTS.get(anchor["sub_category"], DEFAULT_COMPLEMENTS):
            query = f"{sub.lower()} that pairs well with a {anchor['color'] or ''} {anchor['category']}".strip()
            filters = {"sub_category": sub, **({"gender": gender} if gender else {})}
            res = self.s.search_text(query, k=2, filters=filters)
            for p in self._hydrate(res.results):
                outfit.append({**p, "role": sub})
        return {"outfit": outfit}

    def respond(self, st: State) -> dict:
        items = st["products"][:5]
        outfit = st.get("outfit", [])
        if not items:
            return {"reply": "I couldn't find anything matching that. Try describing the item differently "
                             "or removing a filter like colour or budget."}

        def line(p):
            return f"- {p['name']} ({p['color']}, ₹{p['price']})"

        context = "Top matches:\n" + "\n".join(line(p) for p in items)
        if outfit:
            context += "\n\nTo complete the look:\n" + "\n".join(f"{line(p)} [{p['role']}]" for p in outfit)
        text = self._call(
            "You are StyleVault's shopping assistant. Reply in at most 90 words, friendly and concrete. "
            "Mention ONLY products from the list provided, by name, and never invent products, prices, "
            "sizes, stock or delivery details. The product cards are shown below your reply, so don't "
            "repeat every item — highlight two or three and say why they fit.",
            [{"role": "user", "content": f"Shopper: {st['message']}\n\n{context}"}],
        )
        if text:
            return {"reply": text.strip(), "llm_used": True}
        it = st["intent"]
        bits = [b for b in (it.get("color"), it.get("category") or "styles") if b]
        reply = f"Here are {len(items)} {' '.join(bits)} picks"
        if it.get("gender"):
            reply += f" for {it['gender']}"
        if it.get("max_price"):
            reply += f" under ₹{it['max_price']}"
        reply += f". Top pick: {items[0]['name']} at ₹{items[0]['price']}."
        if outfit:
            reply += " I've also added pieces to complete the look: " + ", ".join(p["name"] for p in outfit[:3]) + "."
        return {"reply": reply}
