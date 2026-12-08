"""Antrenează MLP-ul local din dataset și îl verifică până la generația 100."""

import json
import sys
from pathlib import Path

import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from models.local_mlp import LocalGameOfLifeMLP, neighborhoods
from scripts.train_mlp import load_consecutive_pairs


def local_pairs(x, y):
    # Fiecare vecinătate distinctă are aceeași pondere: fără mii de grile goale duplicate.
    patches = neighborhoods(x.reshape(-1, 10, 10))
    unique, indices, inverse = np.unique(patches, axis=0, return_index=True, return_inverse=True)
    labels = y.reshape(-1, 1)[indices]
    if not np.array_equal(labels[inverse], y.reshape(-1, 1)):
        raise ValueError("Aceeași vecinătate are etichete contradictorii în dataset.")
    return unique, labels


def main():
    pairs, sequences = load_consecutive_pairs()
    x, y = local_pairs(*pairs["train"])
    validation = local_pairs(*pairs["validation"])
    if len(x) != 512:
        raise ValueError("Setul train trebuie să acopere toate cele 512 vecinătăți binare.")
    model = LocalGameOfLifeMLP(seed=42)
    history = model.fit(x, y, validation, epochs=3000, batch_size=512,
                        learning_rate=0.01, patience=200, positive_weight=1.0)
    local_accuracy = float(np.mean((model._forward(x)[1] > 0.5) == y))
    if local_accuracy != 1.0:
        raise RuntimeError("Regula locală nu este încă învățată exact; modelul nu este salvat.")

    # Testul nu participă la optimizare: evaluăm toate simulările, fără filtrul demo.
    with np.load(PROJECT_ROOT / "datasets/game_of_life/generations_100.npz", allow_pickle=False) as data:
        ids = [int(s["simulation_id"]) for s in sequences["test"]]
        expected = data["states"][ids]
    for i, sequence in enumerate(sequences["test"]):
        for n, grid in sequence["generations"].items():
            if not np.array_equal(expected[i, n].ravel(), grid):
                raise ValueError("Arhiva extinsă nu corespunde CSV-ului.")
    predicted = expected[:, 0].copy()
    metrics = {}
    for n in range(1, 101):
        predicted = model.predict_batch(predicted)
        actual = expected[:, n]
        tp = int(((predicted == 1) & (actual == 1)).sum())
        actual_alive = int(actual.sum())
        metrics[str(n)] = {
            "cell_accuracy_percent": float(100 * np.mean(predicted == actual)),
            "exact_grids": int(np.all(predicted == actual, axis=(1, 2)).sum()),
            "alive_recall": tp / actual_alive if actual_alive else None,
            "alive_count_mae": float(np.abs(predicted.sum(axis=(1, 2)).astype(int)
                                            - actual.sum(axis=(1, 2)).astype(int)).mean()),
        }
    output = PROJECT_ROOT / "artifacts/game_of_life_local64_mlp.npz"
    model.save(output)
    report = {
        "model": "Local MLP 9-64-1, ReLU/sigmoid, wrap, threshold 0.5",
        "seed": 42,
        "training_source": "CSV train generations 0..10 only; deduplicated local neighborhoods",
        "unique_training_neighborhoods": len(x),
        "validation_neighborhoods": len(validation[0]),
        "epochs": len(history),
        "local_accuracy_percent": local_accuracy * 100,
        "test_simulations": len(ids),
        "test_rollouts": metrics,
    }
    output.with_suffix(".json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"Saved: {output}")
    for n in (1, 10, 50, 90, 100):
        print(f"N={n}: {metrics[str(n)]}")


if __name__ == "__main__":
    main()
