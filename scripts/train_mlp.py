"""Train and evaluate the shared local Game of Life MLP."""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path
from typing import Any

import numpy as np
import torch
from torch import nn

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from models.mlp import CellLocalMLP

DATASET = PROJECT_ROOT / "datasets" / "game_of_life" / "generations.csv"
LOCAL_OUTPUT_MODEL = PROJECT_ROOT / "artifacts" / "game_of_life_local_mlp.pt"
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
    model: CellLocalMLP,
    simulations: list[dict[str, Any]],
    steps_to_evaluate: tuple[int, ...] = (1, 5, 10),
) -> dict[str, dict[str, float | int]]:
    """Evaluate autoregressive predictions against exact simulator states."""
    results: dict[str, dict[str, float | int]] = {}
    for steps in steps_to_evaluate:
        correct_cells = 0
        total_cells = 0
        absolute_count_error = 0
        true_positive = 0
        false_positive = 0
        false_negative = 0
        example_count = 0
        for simulation in simulations:
            generations = simulation["generations"]
            if steps not in generations:
                continue
            prediction = model.predict_n(generations[0], steps)
            expected = generations[steps].reshape(10, 10)
            correct_cells += int(np.count_nonzero(prediction == expected))
            total_cells += prediction.size
            absolute_count_error += abs(int(prediction.sum()) - int(expected.sum()))
            true_positive += int(np.count_nonzero((prediction == 1) & (expected == 1)))
            false_positive += int(np.count_nonzero((prediction == 1) & (expected == 0)))
            false_negative += int(np.count_nonzero((prediction == 0) & (expected == 1)))
            example_count += 1
        if not example_count:
            continue
        results[str(steps)] = {
            "simulations": example_count,
            "cell_accuracy_percent": round(100.0 * correct_cells / total_cells, 2),
            "alive_count_mae": round(absolute_count_error / example_count, 3),
            "alive_precision_percent": round(
                100.0 * true_positive / max(true_positive + false_positive, 1), 2
            ),
            "alive_recall_percent": round(
                100.0 * true_positive / max(true_positive + false_negative, 1), 2
            ),
            "alive_f1_percent": round(
                100.0 * 2 * true_positive
                / max(2 * true_positive + false_positive + false_negative, 1),
                2,
            ),
        }
    return results


def build_local_examples(
    pair_x: np.ndarray, pair_y: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    """Expand each grid pair into 100 shared 3x3-neighborhood examples."""
    patches = CellLocalMLP.cell_patches(pair_x)
    labels = np.asarray(pair_y, dtype=np.float32).reshape(-1)
    if len(patches) != len(labels):
        raise ValueError("Every local neighborhood must have one next-state label")
    return patches, labels


def train_model(
    model: CellLocalMLP,
    train_x: np.ndarray,
    train_y: np.ndarray,
    validation: tuple[np.ndarray, np.ndarray],
    *,
    epochs: int,
    batch_size: int,
    learning_rate: float,
    patience: int,
    seed: int,
) -> None:
    """Train with PyTorch Adam/BCE and restore the best validation weights."""
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    if device.type == "cpu":
        torch.set_num_threads(1)
    model.to(device)
    train_inputs = torch.as_tensor(train_x, dtype=torch.float32, device=device)
    train_targets = torch.as_tensor(train_y, dtype=torch.float32, device=device).reshape(-1, 1)
    validation_inputs = torch.as_tensor(
        validation[0], dtype=torch.float32, device=device
    )
    validation_targets = torch.as_tensor(
        validation[1], dtype=torch.float32, device=device
    ).reshape(-1, 1)
    pos_weight = torch.tensor([model.positive_weight], dtype=torch.float32, device=device)
    loss_function = nn.BCEWithLogitsLoss(pos_weight=pos_weight)
    optimizer = torch.optim.Adam(model.parameters(), lr=learning_rate)
    generator = torch.Generator(device=device).manual_seed(seed)
    best_loss = float("inf")
    best_state: dict[str, torch.Tensor] | None = None
    stale_epochs = 0

    for epoch in range(1, epochs + 1):
        model.train()
        order = torch.randperm(len(train_inputs), generator=generator, device=device)
        for start in range(0, len(train_inputs), batch_size):
            indices = order[start:start + batch_size]
            batch_inputs = train_inputs.index_select(0, indices)
            batch_targets = train_targets.index_select(0, indices)
            optimizer.zero_grad(set_to_none=True)
            loss = loss_function(model(batch_inputs), batch_targets)
            loss.backward()
            optimizer.step()

        model.eval()
        with torch.inference_mode():
            validation_loss = loss_function(
                model(validation_inputs), validation_targets
            ).item()
            if epoch == 1 or epoch % 10 == 0:
                train_loss = loss_function(
                    model(train_inputs), train_targets
                ).item()
        if validation_loss < best_loss - 1e-7:
            best_loss = validation_loss
            best_state = {
                name: value.detach().cpu().clone()
                for name, value in model.state_dict().items()
            }
            stale_epochs = 0
        else:
            stale_epochs += 1

        if epoch == 1 or epoch % 10 == 0:
            print(
                f"Epoch {epoch:3d}: train BCE={train_loss:.5f}, "
                f"validation BCE={validation_loss:.5f}"
            )
        if stale_epochs >= patience:
            break

    if best_state is not None:
        model.load_state_dict(best_state)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=DATASET)
    parser.add_argument("--output", type=Path, default=LOCAL_OUTPUT_MODEL)
    parser.add_argument("--epochs", type=int, default=300)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    pairs, simulations = load_consecutive_pairs(args.dataset)
    train_grids, train_targets = pairs["train"]
    validation_grids, validation_targets = pairs["validation"]
    train_x, train_y = build_local_examples(train_grids, train_targets)
    validation = build_local_examples(validation_grids, validation_targets)
    positive_weight = min(
        10.0,
        float(train_y.size - train_y.sum()) / max(float(train_y.sum()), 1.0),
    )
    model = CellLocalMLP(
        seed=args.seed,
        dropout_rate=0.2,
        positive_weight=positive_weight,
    )
    train_model(
        model,
        train_x,
        train_y,
        validation,
        epochs=args.epochs,
        batch_size=8192,
        learning_rate=0.001,
        patience=15,
        seed=args.seed,
    )
    model.save(args.output)
    model = CellLocalMLP.load(args.output)
    metrics = evaluate_rollouts(model, simulations["test"])
    print("MLP local 9-16-1 (held-out test, autoregressive):")
    for steps, values in metrics.items():
        print(
            f"  N={steps}: accuracy={values['cell_accuracy_percent']}%, "
            f"alive F1={values['alive_f1_percent']}%, "
            f"alive-count MAE={values['alive_count_mae']}"
        )


if __name__ == "__main__":
    main()
