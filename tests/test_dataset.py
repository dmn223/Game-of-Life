"""Verifică datele salvate și evoluția Conway printr-un calcul independent."""

import csv
import json

import numpy as np

from scripts import generate_dataset


def test_generated_dataset(tmp_path, monkeypatch):
    monkeypatch.setattr(generate_dataset, "OUTPUT_DIR", tmp_path)
    monkeypatch.setattr(generate_dataset, "SIMULATIONS", 20)
    generate_dataset.main()
    csv_path = tmp_path / "generations.csv"
    first_csv = csv_path.read_bytes()
    with csv_path.open(encoding="utf-8", newline="") as file:
        rows = list(csv.DictReader(file))

    assert len(rows) == 220
    previous = {}
    splits = {"train": set(), "validation": set(), "test": set()}
    for row in rows:
        simulation_id = int(row["simulation_id"])
        generation = int(row["generation"])
        splits[row["split"]].add(simulation_id)
        grid = np.array([int(row[f"cell_{i}"]) for i in range(100)]).reshape(10, 10)
        assert set(np.unique(grid)) <= {0, 1}
        assert int(row["alive_count"]) == int(grid.sum())
        if generation == 0:
            expected = np.random.default_rng(int(row["seed"])).random((10, 10))
            assert np.array_equal(grid, expected < float(row["density"]))
        else:
            old_generation, old = previous[simulation_id]
            assert generation == old_generation + 1
            neighbors = sum(
                np.roll(np.roll(old, dy, axis=0), dx, axis=1)
                for dy in (-1, 0, 1) for dx in (-1, 0, 1)
                if (dy, dx) != (0, 0)
            )
            expected = (neighbors == 3) | ((old == 1) & (neighbors == 2))
            assert np.array_equal(grid, expected)
        previous[simulation_id] = (generation, grid)

    assert [len(splits[key]) for key in ("train", "validation", "test")] == [14, 3, 3]
    assert splits["train"].isdisjoint(splits["validation"] | splits["test"])
    assert splits["validation"].isdisjoint(splits["test"])
    metadata = json.loads((tmp_path / "metadata.json").read_text(encoding="utf-8"))
    assert metadata["rows"] == len(rows)
    assert metadata["spec"]["grid"] == {"width": 10, "height": 10, "boundary": "wrap"}
    with np.load(tmp_path / "generations_100.npz", allow_pickle=False) as archive:
        states = archive["states"]
    assert states.shape == (20, 101, 10, 10)
    for row in rows:
        saved = states[int(row["simulation_id"]), int(row["generation"])].ravel()
        assert np.array_equal(saved, [int(row[f"cell_{i}"]) for i in range(100)])
    for n in range(100):
        old = states[:, n]
        neighbors = sum(
            np.roll(np.roll(old, dy, axis=1), dx, axis=2)
            for dy in (-1, 0, 1) for dx in (-1, 0, 1) if (dy, dx) != (0, 0)
        )
        expected = (neighbors == 3) | ((old == 1) & (neighbors == 2))
        assert np.array_equal(states[:, n + 1], expected)
    generate_dataset.main()
    assert csv_path.read_bytes() == first_csv
