import numpy as np

from src.metrics import average_precision_at_k, ndcg_at_k, precision_at_k


def test_precision():
    assert precision_at_k(np.array([1, 0, 1, 1]), 4) == 0.75


def test_ap_perfect_and_late_hit():
    assert average_precision_at_k(np.array([1, 1, 1]), n_relevant=3, k=3) == 1.0
    # one relevant item found at rank 2 -> AP = (1/2) / 1
    assert average_precision_at_k(np.array([0, 1, 0]), n_relevant=1, k=3) == 0.5


def test_ndcg_perfect_is_one_and_order_matters():
    assert ndcg_at_k(np.array([2, 2, 1]), n_grade2=2, n_grade1=1, k=3) == 1.0
    worse = ndcg_at_k(np.array([1, 2, 2]), n_grade2=2, n_grade1=1, k=3)
    assert 0 < worse < 1


def test_ndcg_no_relevant_items():
    assert ndcg_at_k(np.array([0, 0]), 0, 0, k=2) == 0.0
