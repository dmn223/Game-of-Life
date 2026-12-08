"""Generează un dataset mic de generații Game of Life, fără biblioteci ML.

Rulare din proiect: python scripts/generate_dataset.py
"""

import csv
import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from models.spec import CellularAutomatonSpec
from simulation_engine.engine import Simulator


# Parametrii experimentului pot fi schimbați aici.
SIZE = 10
SIMULATIONS = 1000
STEPS = 10
BASE_SEED = 42
DENSITIES = (0.1, 0.2, 0.3, 0.4, 0.5)
OUTPUT_DIR = PROJECT_ROOT / "datasets" / "game_of_life"


def main():
    example = PROJECT_ROOT / "models" / "examples" / "game_of_life.json"
    spec = CellularAutomatonSpec.model_validate_json(example.read_text(encoding="utf-8"))
    spec.grid.width = SIZE
    spec.grid.height = SIZE
    alive_index = spec.get_state_index("alive")
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    # O simulare întreagă aparține unei singure categorii (70% / 15% / 15%).
    # Pentru 1000 simulări: 700 train, 150 validation, 150 test.
    train_end = int(SIMULATIONS * 0.70)
    validation_end = int(SIMULATIONS * 0.85)
    columns = ["simulation_id", "split", "seed", "density", "generation"]
    columns += [f"cell_{i}" for i in range(SIZE * SIZE)]
    columns += ["alive_count"]

    with (OUTPUT_DIR / "generations.csv").open("w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        writer.writerow(columns)
        for simulation_id in range(SIMULATIONS):
            split = "train" if simulation_id < train_end else (
                "validation" if simulation_id < validation_end else "test"
            )
            seed = BASE_SEED + simulation_id
            density = DENSITIES[simulation_id % len(DENSITIES)]
            simulator = Simulator(spec)
            simulator.grid.randomize(density=density, seed=seed)

            # Generația 0 este grila inițială; generațiile 1..10 sunt rezultatele.
            for generation in range(STEPS + 1):
                cells = simulator.grid.cells
                count = int((cells == alive_index).sum())
                writer.writerow(
                    [simulation_id, split, seed, density, generation]
                    + cells.ravel().tolist() + [count]
                )
                if generation < STEPS:
                    simulator.step()

    metadata = {
        "simulations": SIMULATIONS,
        "steps": STEPS,
        "base_seed": BASE_SEED,
        "densities": DENSITIES,
        "rows": SIMULATIONS * (STEPS + 1),
        "split_simulations": {
            "train": train_end,
            "validation": validation_end - train_end,
            "test": SIMULATIONS - validation_end,
        },
        "cell_order": "row-major: cell_0 is top-left, then left to right",
        "spec": spec.model_dump(mode="json"),
    }
    (OUTPUT_DIR / "metadata.json").write_text(
        json.dumps(metadata, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(f"Saved {metadata['rows']} generations to {OUTPUT_DIR}")


if __name__ == "__main__":
    main()
