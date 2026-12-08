"""Predicție interactivă cu modelul salvat, fără reantrenare."""

import csv
import random
import sys
from pathlib import Path

import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from models.local_mlp import LocalGameOfLifeMLP


def load_initial_grid():
    """Alege aleatoriu o simulare de test cu evoluție dinamică."""
    path = PROJECT_ROOT / "datasets/game_of_life/generations.csv"
    simulations = {}
    with path.open(encoding="utf-8", newline="") as file:
        for row in csv.DictReader(file):
            if row["split"] == "test":
                grid = np.array([int(row[f"cell_{i}"]) for i in range(100)], dtype=np.uint8)
                simulations.setdefault(row["simulation_id"], {})[int(row["generation"])] = grid

    candidates = []
    for simulation_id, generations in simulations.items():
        if not all(n in generations for n in range(11)):
            continue
        initial = generations[0]
        # Evită exemplele aproape goale sau care devin imediat stabile.
        distinct_grids = len({generations[n].tobytes() for n in range(11)})
        if initial.sum() >= 25 and generations[10].sum() >= 10 and distinct_grids >= 8:
            candidates.append((simulation_id, initial.reshape(10, 10)))
    if not candidates:
        raise ValueError("Nu există simulări de test care îndeplinesc criteriile de selecție.")
    return random.choice(candidates)


def show_grid(grid):
    for row in grid:
        print(" ".join("1" if cell else "." for cell in row))


def load_correct_grid(simulation_id, steps, initial):
    """Încarcă referința exactă, verificând corespondența configurației inițiale."""
    path = PROJECT_ROOT / "datasets/game_of_life/generations_100.npz"
    with np.load(path, allow_pickle=False) as archive:
        states = archive["states"]
        index = int(simulation_id)
        if not np.array_equal(states[index, 0], initial):
            raise ValueError("CSV-ul și arhiva nu corespund. Regenerează datasetul.")
        return states[index, steps].copy()


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    model_path = PROJECT_ROOT / "artifacts/game_of_life_local64_mlp.npz"
    if not model_path.exists():
        print("Modelul lipsește. Rulează mai întâi: python scripts/train_local_mlp.py")
        return 1
    model = LocalGameOfLifeMLP.load(model_path)
    print("Model: MLP local 9-64-1, Game of Life, grilă 10x10 cu margini wrap.")
    simulation_id, initial = load_initial_grid()
    print("Selecție aleatorie: minimum 25 celule vii inițial, 10 la generația 10 și 8 grile distincte.")
    print(f"Grila inițială: simularea {simulation_id} din setul de test (1 = vie, . = moartă).")
    show_grid(initial)
    print(f"Celule vii inițial: {int(initial.sum())}")

    while True:
        try:
            steps = int(input("Introdu N (număr întreg >= 0): "))
            if steps < 0:
                raise ValueError
            break
        except ValueError:
            print("Valoare invalidă. Introdu un număr întreg mai mare sau egal cu 0.")

    print(f"\nCalculez predicția pentru N = {steps}...", flush=True)
    prediction = model.predict_n(initial, steps)
    print(f"Grila prezisă după {steps} iterații:")
    show_grid(prediction)
    print(f"Număr prezis de celule vii: {int(prediction.sum())}")
    if steps <= 100:
        try:
            correct = load_correct_grid(simulation_id, steps, initial)
        except FileNotFoundError:
            print("Referința lipsește. Rulează: python scripts/generate_dataset.py")
            return 1
        print(f"\nGrila corectă după {steps} iterații (simulator exact):")
        show_grid(correct)
        print(f"Număr real de celule vii: {int(correct.sum())}")
        print(f"Acuratețea celulelor pentru acest exemplu: {100 * np.mean(prediction == correct):.2f}%")
        print(f"Eroare absolută la numărare: {abs(int(prediction.sum()) - int(correct.sum()))}")
    else:
        print("Grila corectă este disponibilă în dataset doar pentru N între 0 și 100.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (KeyboardInterrupt, EOFError):
        print("\nPredicție anulată.")
