import math

from app.services.metrics import bias, mape, wape


def test_wape_matches_hand_calculation():
    # |12-10| + |7-10| = 5 over actual 20 -> 25%
    assert wape([10, 10], [12, 7]) == 0.25


def test_mape_skips_zero_actuals():
    assert mape([0, 10], [5, 12]) == 0.2


def test_bias_sign():
    assert bias([10, 10], [12, 12]) == 0.2      # over-forecast is positive
    assert bias([10, 10], [8, 8]) == -0.2


def test_empty_actuals_return_nan():
    assert math.isnan(wape([0, 0], [1, 1]))
