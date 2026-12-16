import numpy as np

from src.config import Weights


def test_similar_excludes_self_and_prefers_same_type_and_colour(tiny_catalog):
    res = tiny_catalog.search_vectors(tiny_catalog.stored_vectors(0), 3, exclude_rows=[0], known_type_row=0, hard_filter=True)
    ids = [r["p_id"] for r in res.results]
    assert 1 not in ids
    assert ids[0] == 2                       # the other blue shirt
    assert set(ids) <= {2, 3}                # hard filter keeps Topwear only


def test_inferred_type_for_unlabelled_query(tiny_catalog):
    q = tiny_catalog.stored_vectors(3)       # jeans vectors, but no known label passed
    res = tiny_catalog.search_vectors(q, k=2, exclude_rows=[3], hard_filter=True)
    assert res.inferred_type["sub_category"] == "Bottomwear"
    assert [r["p_id"] for r in res.results] == [5]


def test_metadata_filters(tiny_catalog):
    q = tiny_catalog.stored_vectors(0)
    res = tiny_catalog.search_vectors(q, k=6, weights=Weights(1, 0, 0, 0), use_type=False,
                                      hard_filter=False, filters={"gender": "women"})
    assert {r["p_id"] for r in res.results} == {3, 5, 6}  # Women + Unisex (by design)
    res = tiny_catalog.search_vectors(q, k=6, weights=Weights(1, 0, 0, 0), use_type=False,
                                      hard_filter=False, filters={"max_price": 1000})
    assert {r["p_id"] for r in res.results} == {1, 3}


def test_score_components_are_returned(tiny_catalog):
    w = Weights(0.4, 0.2, 0.1, 0.3)
    r = tiny_catalog.search_vectors(tiny_catalog.stored_vectors(0), 1, exclude_rows=[0], weights=w).results[0]
    assert set(r["components"]) == {"clip", "color", "pattern", "type"}
    c = r["components"]
    assert np.isclose(r["score"], w.clip * c["clip"] + w.color * c["color"] + w.pattern * c["pattern"] + w.type * c["type"], atol=1e-3)


def test_zero_weight_component_is_skipped(tiny_catalog):
    r = tiny_catalog.search_vectors(tiny_catalog.stored_vectors(0), 1, exclude_rows=[0],
                                    weights=Weights(0.5, 0.5, 0.0, 0.0)).results[0]
    assert r["components"]["pattern"] is None
