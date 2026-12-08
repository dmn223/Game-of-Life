"""MLP local: 9 celule -> 64 neuroni -> starea următoare a celulei centrale."""

import numpy as np

from models.mlp import GameOfLifeMLP


def neighborhoods(grids):
    """Vecinătăți 3x3 cu margini wrap, în ordinea rândurilor (centrul = 4)."""
    grids = np.asarray(grids)
    if grids.shape[-2:] != (10, 10) or not np.isin(grids, [0, 1]).all():
        raise ValueError("Sunt necesare grile binare de 10x10.")
    grids = grids.reshape(-1, 10, 10)
    return np.stack([
        np.roll(np.roll(grids, -dy, axis=1), -dx, axis=2)
        for dy in (-1, 0, 1) for dx in (-1, 0, 1)
    ], axis=-1).reshape(-1, 9)


class LocalGameOfLifeMLP(GameOfLifeMLP):
    """Reutilizează antrenarea Adam; inferența folosește doar ponderile învățate."""

    INPUT_SIZE = 9
    HIDDEN_SIZE = 64
    OUTPUT_SIZE = 1

    def __init__(self, seed=42):
        super().__init__(seed=seed, dropout_rate=0.0, positive_weight=1.0)

    def predict_batch(self, grids):
        patches = neighborhoods(grids)
        probabilities = self._forward(patches)[1]
        return (probabilities > 0.5).astype(np.uint8).reshape(-1, 10, 10)

    def predict_next(self, grid):
        values = np.asarray(grid)
        if values.shape != (10, 10):
            raise ValueError("Grila trebuie să aibă forma 10x10.")
        return self.predict_batch(values)[0]

    def predict_n(self, grid, steps):
        if type(steps) is not int or steps < 0:
            raise ValueError("N trebuie să fie un întreg nenegativ.")
        values = np.asarray(grid)
        neighborhoods(values)  # validează și cazul N=0, înainte de conversie
        if values.shape != (10, 10):
            raise ValueError("Grila trebuie să aibă forma 10x10.")
        result = values.astype(np.uint8, copy=True)
        for _ in range(steps):
            result = self.predict_next(result)
        return result

    @classmethod
    def load(cls, path):
        model = cls()
        with np.load(path, allow_pickle=False) as archive:
            for name, shape in (("w1", (9, 64)), ("b1", (64,)), ("w2", (64, 1)), ("b2", (1,))):
                value = archive[name]
                if value.shape != shape or not np.isfinite(value).all():
                    raise ValueError(f"Ponderi locale invalide: {name}")
                setattr(model, name, value.copy())
            if float(archive["positive_weight"]) != 1.0:
                raise ValueError("Modelul local necesită positive_weight=1.")
        return model
