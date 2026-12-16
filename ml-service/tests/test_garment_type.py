import numpy as np

from src.garment_type import TypeGuess, infer_type, type_mask, type_similarity


def codes():
    return {"category": np.array([0, 0, 1, 2]), "sub_category": np.array([0, 0, 0, 1]),
            "master_category": np.array([0, 0, 0, 1])}


def test_infer_type_weighted_vote():
    g = infer_type(np.array([0.9, 0.8, 0.1]), np.array([0, 1, 3]), codes())
    assert g.category == 0 and g.sub_category == 0
    assert g.confidence > 0.9


def test_hierarchical_similarity():
    sim = type_similarity(TypeGuess(0, 0, 0, 1.0), codes(), slice(None))
    assert list(sim) == [1.0, 1.0, 0.6, 0.0]


def test_low_confidence_disables_hard_filter():
    c = codes()
    assert type_mask(TypeGuess(0, 0, 0, 0.9), c, slice(None)).tolist() == [True, True, True, False]
    assert type_mask(TypeGuess(0, 0, 0, 0.3), c, slice(None)).all()
