"""Train/evaluate the small one-step Game of Life MLP."""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path
from typing import Any

import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from models.mlp import GameOfLifeMLP

DATASET = PROJECT_ROOT / "datasets" / "game_of_life" / "generations.csv"
OUTPUT_MODEL = PROJECT_ROOT / "artifacts" / "game_of_life_mlp.npz"
OUTPUT_REPORT = PROJECT_ROOT / "artifacts" / "game_of_life_mlp_report.json"
CELL_COLUMNS = [f"cell_{index}" for index in range(100)]


def load_consecutive_pairs(path: Path = DATASET) -> tuple[dict[str, tuple[np.ndarray, np.ndarray]], dict[str, list[dict[str, Any]]]]:
    """Build generation t -> t+1 pairs while keeping each simulation's split."""
    simulations: dict[str, dict[str, Any]] = {}
    with path.open("r", newline="", encoding="utf-8") as file:
        for row in csv.DictReader(file):
            simulation_id = row["simulation_id"]
            split = row["split"]
            record = simulations.setdefault(simulation_id, {"split": split, "generations": {}})
            if record["split"] != split:
                raise ValueError(f"Simulation {simulation_id} appears in multiple dataset splits")
            generation = int(row["generation"])
            if generation in record["generations"]:
                raise ValueError(f"Duplicate generation {generation} in simulation {simulation_id}")
            grid = np.fromiter((int(row[column]) for column in CELL_COLUMNS), dtype=np.uint8)
            record["generations"][generation] = grid

    pairs_x: dict[str, list[np.ndarray]] = {"train": [], "validation": [], "test": []}
    pairs_y: dict[str, list[np.ndarray]] = {"train": [], "validation": [], "test": []}
    sequences: dict[str, list[dict[str, Any]]] = {"train": [], "validation": [], "test": []}
    for simulation_id, record in simulations.items():
        generations = record["generations"]
        ordered = sorted(generations)
        if not ordered or ordered[0] != 0 or ordered != list(range(ordered[-1] + 1)):
            raise ValueError(f"Simulation {simulation_id} has missing or non-consecutive generations")
        split = record["split"]
        if split not in pairs_x:
            raise ValueError(f"Unknown split {split!r} in simulation {simulation_id}")
        for generation in ordered[:-1]:
            pairs_x[split].append(generations[generation])
            pairs_y[split].append(generations[generation + 1])
        sequences[split].append({
            "simulation_id": simulation_id,
            "generations": generations,
        })

    pairs = {
        split: (
            np.asarray(pairs_x[split], dtype=np.float32),
            np.asarray(pairs_y[split], dtype=np.float32),
        )
        for split in pairs_x
    }
    if not pairs["train"][0].size or not pairs["validation"][0].size or not pairs["test"][0].size:
        raise ValueError("Dataset must contain train, validation, and test simulations")
    return pairs, sequences


def evaluate_rollouts(
    model: GameOfLifeMLP,
    simulations: list[dict[str, Any]],
    steps_to_evaluate: tuple[int, ...] = (1, 5, 10),
) -> dict[str, dict[str, float | int]]:
    """Compare autoregressive predictions with simulator states at N=1,5,10."""
    results: dict[str, dict[str, float | int]] = {}
    for steps in steps_to_evaluate:
        correct_cells = 0
        zero_correct_cells = 0
        total_cells = 0
        absolute_count_error = 0
        zero_absolute_count_error = 0
        example_count = 0
        for simulation in simulations:
            generations = simulation["generations"]
            if steps not in generations:
                continue
            prediction = model.predict_n(generations[0], steps)
            expected = generations[steps].reshape(10, 10)
            correct_cells += int(np.count_nonzero(prediction == expected))
            zero_correct_cells += int(np.count_nonzero(expected == 0))
            total_cells += prediction.size
            absolute_count_error += abs(int(prediction.sum()) - int(expected.sum()))
            zero_absolute_count_error += int(expected.sum())
            example_count += 1
        if not example_count:
            continue
        results[str(steps)] = {
            "simulations": example_count,
            "cell_accuracy_percent": round(100.0 * correct_cells / total_cells, 2),
            "alive_count_mae": round(absolute_count_error / example_count, 3),
            "all_dead_accuracy_percent": round(100.0 * zero_correct_cells / total_cells, 2),
            "all_dead_alive_count_mae": round(
                zero_absolute_count_error / example_count, 3
            ),
        }
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=DATASET)
    parser.add_argument("--output", type=Path, default=OUTPUT_MODEL)
    parser.add_argument("--epochs", type=int, default=1000)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    pairs, simulations = load_consecutive_pairs(args.dataset)
    train_x, train_y = pairs["train"]
    validation = pairs["validation"]
    model = GameOfLifeMLP(seed=args.seed, dropout_rate=0.2)
    positive_weight = min(
        10.0,
        float(train_y.size - train_y.sum()) / max(float(train_y.sum()), 1.0),
    )
    history = model.fit(
        train_x,
        train_y,
        validation,
        epochs=args.epochs,
        batch_size=256,
        learning_rate=0.001,
        patience=15,
        seed=args.seed,
        positive_weight=positive_weight,
    )
    model.save(args.output)
    metrics = evaluate_rollouts(model, simulations["test"])
    report_path = args.output.with_name("game_of_life_mlp_report.json")
    report = {
        "model": "MLP 100-64-100, ReLU hidden layer, sigmoid outputs, dropout 0.2, weighted BCE",
        "positive_class_weight": round(positive_weight, 4),
        "training_pairs": int(len(train_x)),
        "validation_pairs": int(len(validation[0])),
        "test_simulations": int(len(simulations["test"])),
        "epochs_trained": len(history),
        "best_validation_weighted_binary_cross_entropy": min(
            item["validation_loss"] for item in history
        ),
        "test_autoregressive_metrics": metrics,
    }
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"Saved model: {args.output}")
    print(f"Saved report: {report_path}")
    print("Held-out test metrics (autoregressive predictions):")
    for steps, values in metrics.items():
        print(
            f"  N={steps}: cell accuracy={values['cell_accuracy_percent']}%, "
            f"alive-count MAE={values['alive_count_mae']} "
            f"(all-dead baseline MAE={values['all_dead_alive_count_mae']})"
        )


if __name__ == "__main__":
    main()
