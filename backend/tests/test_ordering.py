from types import SimpleNamespace

import numpy as np

from app.services.ordering import forecast_order


def _ctx():
    # one item using 1 unit of one ingredient; lead 2 days, case of 10, shelf life 7
    return SimpleNamespace(lead=np.array([2]), bom=np.array([[1.0]]), case=np.array([10.0]),
                           shelf=np.array([7]), cost=np.array([1.0]))


def test_orders_cover_forecast_rounded_up_to_cases():
    fcube = np.full((20, 1, 1), 5.0)          # 5 units a day
    sigma = np.zeros((1, 1))                  # no uncertainty -> no safety stock
    o = forecast_order(_ctx(), fcube, sigma, [], 0, 0, d=0, cover=3)
    assert o["need"] == 15 and o["qty"] == 20 and o["cases"] == 2


def test_stock_that_spoils_before_delivery_is_not_counted():
    fcube = np.full((20, 1, 1), 5.0)
    sigma = np.zeros((1, 1))
    spoils_early = [[100.0, 2]]               # gone before the delivery on day 2
    o = forecast_order(_ctx(), fcube, sigma, spoils_early, 0, 0, d=0, cover=3)
    assert o["qty"] == 20


def test_good_stock_reduces_the_order():
    fcube = np.full((20, 1, 1), 5.0)
    sigma = np.zeros((1, 1))
    o = forecast_order(_ctx(), fcube, sigma, [[100.0, 30]], 0, 0, d=0, cover=3)
    assert o["qty"] == 0
