"""Verificări independente ale modelului local salvat și ale marginilor wrap."""

from pathlib import Path

import numpy as np
import pytest

from models.local_mlp import LocalGameOfLifeMLP

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def model():
    return LocalGameOfLifeMLP.load(ROOT / "artifacts/game_of_life_local64_mlp.npz")


def test_all_512_neighborhoods(model):
    patches = ((np.arange(512)[:, None] >> np.arange(9)) & 1)
    grids = np.zeros((512, 10, 10), dtype=np.uint8)
    grids[:, 3:6, 3:6] = patches.reshape(-1, 3, 3)
    count = patches.sum(axis=1) - patches[:, 4]
    expected = (count == 3) | ((patches[:, 4] == 1) & (count == 2))
    assert np.array_equal(model.predict_batch(grids)[:, 4, 4], expected)


def test_wrap_and_save_load(model, tmp_path):
    grid = np.zeros((10, 10), dtype=np.uint8)
    grid[0, [9, 0, 1]] = 1
    expected = np.zeros_like(grid)
    expected[[9, 0, 1], 0] = 1
    assert np.array_equal(model.predict_n(grid, 1), expected)
    assert np.array_equal(model.predict_n(grid, 100), grid)
    path = tmp_path / "model.npz"
    model.save(path)
    assert np.array_equal(LocalGameOfLifeMLP.load(path).predict_next(grid), expected)


def test_all_test_rollouts_to_100(model):
    import csv
    with (ROOT / "datasets/game_of_life/generations.csv").open() as file:
        ids = sorted({int(row["simulation_id"]) for row in csv.DictReader(file) if row["split"] == "test"})
    with np.load(ROOT / "datasets/game_of_life/generations_100.npz", allow_pickle=False) as data:
        actual = data["states"][ids]
    predicted = actual[:, 0].copy()
    for n in range(1, 101):
        predicted = model.predict_batch(predicted)
        assert np.array_equal(predicted, actual[:, n]), f"Divergence at N={n}"


def test_invalid_input_and_zero_steps(model):
    grid = np.zeros((10, 10), dtype=np.uint8)
    assert np.array_equal(model.predict_n(grid, 0), grid)
    for n in (-1, 1.5, True):
        with pytest.raises(ValueError):
            model.predict_n(grid, n)
    with pytest.raises(ValueError):
        model.predict_n(np.full((10, 10), 0.5), 1)
