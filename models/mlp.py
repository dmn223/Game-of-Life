"""A small NumPy MLP for one-step Game of Life predictions."""

from __future__ import annotations

from pathlib import Path

import numpy as np


class GameOfLifeMLP:
    """100 -> 64 ReLU -> 100 sigmoid network, trained with binary cross-entropy."""

    INPUT_SIZE = 100
    HIDDEN_SIZE = 64
    OUTPUT_SIZE = 100

    def __init__(
        self,
        seed: int = 42,
        dropout_rate: float = 0.2,
        positive_weight: float = 1.0,
    ) -> None:
        if not 0.0 <= dropout_rate < 1.0:
            raise ValueError("dropout_rate must be in [0, 1)")
        if positive_weight <= 0:
            raise ValueError("positive_weight must be positive")
        self.dropout_rate = dropout_rate
        self.positive_weight = positive_weight
        rng = np.random.default_rng(seed)
        self.w1 = rng.normal(0.0, np.sqrt(2.0 / self.INPUT_SIZE),
                             (self.INPUT_SIZE, self.HIDDEN_SIZE))
        self.b1 = np.zeros(self.HIDDEN_SIZE)
        self.w2 = rng.normal(0.0, np.sqrt(2.0 / self.HIDDEN_SIZE),
                             (self.HIDDEN_SIZE, self.OUTPUT_SIZE))
        self.b2 = np.zeros(self.OUTPUT_SIZE)

    @staticmethod
    def _sigmoid(values: np.ndarray) -> np.ndarray:
        values = np.clip(values, -30.0, 30.0)
        return 1.0 / (1.0 + np.exp(-values))

    def _forward(
        self,
        inputs: np.ndarray,
        *,
        training: bool = False,
        rng: np.random.Generator | None = None,
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray | None]:
        hidden = np.maximum(0.0, inputs @ self.w1 + self.b1)
        dropout_mask = None
        if training and self.dropout_rate:
            if rng is None:
                raise ValueError("An RNG is required when applying dropout")
            dropout_mask = (rng.random(hidden.shape) >= self.dropout_rate) / (1.0 - self.dropout_rate)
            hidden = hidden * dropout_mask
        probabilities = self._sigmoid(hidden @ self.w2 + self.b2)
        return hidden, probabilities, dropout_mask

    def predict_proba(self, grids: np.ndarray) -> np.ndarray:
        """Return the 100 next-generation alive probabilities for each grid."""
        inputs = np.asarray(grids, dtype=np.float64).reshape(-1, self.INPUT_SIZE)
        if not np.isfinite(inputs).all() or np.any((inputs < 0) | (inputs > 1)):
            raise ValueError("Grids must contain finite values between 0 and 1")
        raw_probabilities = self._forward(inputs)[1]
        if self.positive_weight == 1.0:
            return raw_probabilities
        clipped = np.clip(raw_probabilities, 1e-7, 1.0 - 1e-7)
        logits = np.log(clipped) - np.log1p(-clipped)
        return self._sigmoid(logits - np.log(self.positive_weight))

    def predict_next(self, grid: np.ndarray) -> np.ndarray:
        """Predict one 10x10 generation, thresholding probabilities above 0.5."""
        values = np.asarray(grid)
        if values.size != self.INPUT_SIZE:
            raise ValueError("Expected a 10x10 grid (100 cells)")
        return (self.predict_proba(values.reshape(1, -1))[0] > 0.5).astype(np.uint8).reshape(10, 10)

    def predict_n(self, grid: np.ndarray, steps: int) -> np.ndarray:
        """Autoregressively predict ``steps`` generations from an initial grid."""
        if type(steps) is not int or steps < 0:
            raise ValueError("steps must be a non-negative integer")
        result = np.asarray(grid, dtype=np.uint8).reshape(10, 10).copy()
        for _ in range(steps):
            result = self.predict_next(result)
        return result

    def save(self, path: str | Path) -> None:
        """Save weights in a portable NumPy archive (no pickle required)."""
        destination = Path(path)
        destination.parent.mkdir(parents=True, exist_ok=True)
        np.savez(destination, w1=self.w1, b1=self.b1, w2=self.w2, b2=self.b2,
                 dropout_rate=self.dropout_rate, positive_weight=self.positive_weight)

    @classmethod
    def load(cls, path: str | Path) -> "GameOfLifeMLP":
        with np.load(path, allow_pickle=False) as archive:
            model = cls()
            model.w1 = archive["w1"].copy()
            model.b1 = archive["b1"].copy()
            model.w2 = archive["w2"].copy()
            model.b2 = archive["b2"].copy()
            if "dropout_rate" in archive:
                model.dropout_rate = float(archive["dropout_rate"])
            if "positive_weight" in archive:
                model.positive_weight = float(archive["positive_weight"])
        if model.w1.shape != (100, 64) or model.w2.shape != (64, 100):
            raise ValueError("Model file has incompatible layer dimensions")
        return model

    def fit(
        self,
        inputs: np.ndarray,
        targets: np.ndarray,
        validation: tuple[np.ndarray, np.ndarray],
        *,
        epochs: int = 200,
        batch_size: int = 256,
        learning_rate: float = 0.001,
        patience: int = 15,
        seed: int = 42,
        positive_weight: float | None = None,
    ) -> list[dict[str, float]]:
        """Train with mini-batch Adam and restore the best validation weights."""
        x = np.asarray(inputs, dtype=np.float64).reshape(-1, self.INPUT_SIZE)
        y = np.asarray(targets, dtype=np.float64).reshape(-1, self.OUTPUT_SIZE)
        val_x = np.asarray(validation[0], dtype=np.float64).reshape(-1, self.INPUT_SIZE)
        val_y = np.asarray(validation[1], dtype=np.float64).reshape(-1, self.OUTPUT_SIZE)
        if len(x) == 0 or len(x) != len(y) or len(val_x) == 0 or len(val_x) != len(val_y):
            raise ValueError("Training and validation inputs must be non-empty matching pairs")
        if epochs < 1 or batch_size < 1 or patience < 1:
            raise ValueError("epochs, batch_size, and patience must be positive")
        if positive_weight is None:
            positive_count = float(y.sum())
            negative_count = float(y.size - positive_count)
            positive_weight = min(10.0, negative_count / max(positive_count, 1.0))
        if positive_weight <= 0:
            raise ValueError("positive_weight must be positive")
        self.positive_weight = positive_weight

        params = [self.w1, self.b1, self.w2, self.b2]
        first_moments = [np.zeros_like(p) for p in params]
        second_moments = [np.zeros_like(p) for p in params]
        rng = np.random.default_rng(seed)
        history: list[dict[str, float]] = []
        best_loss = float("inf")
        best_params: list[np.ndarray] | None = None
        stale_epochs = 0
        update = 0

        for epoch in range(1, epochs + 1):
            order = rng.permutation(len(x))
            for start in range(0, len(x), batch_size):
                indices = order[start:start + batch_size]
                batch_x, batch_y = x[indices], y[indices]
                hidden, probabilities, dropout_mask = self._forward(
                    batch_x, training=True, rng=rng
                )
                batch_count = len(batch_x)
                dz2 = (
                    probabilities * (1.0 - batch_y + positive_weight * batch_y)
                    - positive_weight * batch_y
                ) / batch_count
                dw2 = hidden.T @ dz2
                db2 = dz2.sum(axis=0)
                dz1 = dz2 @ self.w2.T
                if dropout_mask is not None:
                    dz1 *= dropout_mask
                dz1 *= (batch_x @ self.w1 + self.b1) > 0
                dw1 = batch_x.T @ dz1
                db1 = dz1.sum(axis=0)
                gradients = [dw1, db1, dw2, db2]

                update += 1
                for index, (parameter, gradient) in enumerate(zip(params, gradients)):
                    first_moments[index] = 0.9 * first_moments[index] + 0.1 * gradient
                    second_moments[index] = 0.999 * second_moments[index] + 0.001 * gradient**2
                    corrected_m = first_moments[index] / (1.0 - 0.9**update)
                    corrected_v = second_moments[index] / (1.0 - 0.999**update)
                    parameter -= learning_rate * corrected_m / (np.sqrt(corrected_v) + 1e-8)

            val_loss = self.binary_cross_entropy(
                val_x, val_y, positive_weight=positive_weight
            )
            train_loss = self.binary_cross_entropy(
                x, y, positive_weight=positive_weight
            )
            history.append({"epoch": float(epoch), "train_loss": train_loss,
                            "validation_loss": val_loss})
            if val_loss < best_loss - 1e-7:
                best_loss = val_loss
                best_params = [p.copy() for p in params]
                stale_epochs = 0
            else:
                stale_epochs += 1
            if epoch == 1 or epoch % 10 == 0:
                print(f"Epoch {epoch:3d}: train BCE={train_loss:.5f}, validation BCE={val_loss:.5f}")
            if stale_epochs >= patience:
                break

        if best_params is not None:
            self.w1, self.b1, self.w2, self.b2 = best_params
        return history

    def binary_cross_entropy(
        self,
        inputs: np.ndarray,
        targets: np.ndarray,
        *,
        positive_weight: float = 1.0,
    ) -> float:
        values = np.asarray(inputs, dtype=np.float64).reshape(-1, self.INPUT_SIZE)
        probabilities = self._forward(values)[1]
        expected = np.asarray(targets, dtype=np.float64).reshape(-1, self.OUTPUT_SIZE)
        clipped = np.clip(probabilities, 1e-7, 1.0 - 1e-7)
        return float(-np.mean(
            positive_weight * expected * np.log(clipped)
            + (1.0 - expected) * np.log(1.0 - clipped)
        ))


class CellLocalMLP:
    """Shared 9 -> 16 -> 1 MLP applied independently to every grid cell."""

    INPUT_SIZE = 9
    HIDDEN_SIZE = 16
    GRID_SIZE = 10

    def __init__(
        self,
        seed: int = 42,
        dropout_rate: float = 0.2,
        positive_weight: float = 1.0,
    ) -> None:
        if not 0.0 <= dropout_rate < 1.0:
            raise ValueError("dropout_rate must be in [0, 1)")
        if positive_weight <= 0:
            raise ValueError("positive_weight must be positive")
        self.dropout_rate = dropout_rate
        self.positive_weight = positive_weight
        rng = np.random.default_rng(seed)
        self.w1 = rng.normal(0.0, np.sqrt(2.0 / self.INPUT_SIZE),
                             (self.INPUT_SIZE, self.HIDDEN_SIZE))
        self.b1 = np.zeros(self.HIDDEN_SIZE)
        self.w2 = rng.normal(0.0, np.sqrt(2.0 / self.HIDDEN_SIZE),
                             (self.HIDDEN_SIZE, 1))
        self.b2 = np.zeros(1)

    @staticmethod
    def _sigmoid(values: np.ndarray) -> np.ndarray:
        values = np.clip(values, -30.0, 30.0)
        return 1.0 / (1.0 + np.exp(-values))

    @classmethod
    def cell_patches(cls, grids: np.ndarray) -> np.ndarray:
        """Make one row-major 3x3 Moore neighborhood per cell (wrap edges)."""
        values = np.asarray(grids, dtype=np.float32)
        if values.size % (cls.GRID_SIZE * cls.GRID_SIZE):
            raise ValueError("Expected one or more 10x10 grids")
        batch = values.reshape(-1, cls.GRID_SIZE, cls.GRID_SIZE)
        patches = np.stack(
            [
                np.roll(np.roll(batch, dy, axis=1), dx, axis=2)
                for dy in (-1, 0, 1)
                for dx in (-1, 0, 1)
            ],
            axis=-1,
        )
        return patches.reshape(-1, cls.INPUT_SIZE)

    def _forward(
        self,
        inputs: np.ndarray,
        *,
        training: bool = False,
        rng: np.random.Generator | None = None,
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray | None]:
        preactivation = inputs @ self.w1 + self.b1
        hidden = np.maximum(0.0, preactivation)
        dropout_mask = None
        if training and self.dropout_rate:
            if rng is None:
                raise ValueError("An RNG is required when applying dropout")
            dropout_mask = (rng.random(hidden.shape) >= self.dropout_rate) / (1.0 - self.dropout_rate)
            hidden = hidden * dropout_mask
        probabilities = self._sigmoid(hidden @ self.w2 + self.b2)
        return preactivation, probabilities, dropout_mask

    def _calibrate(self, raw_probabilities: np.ndarray) -> np.ndarray:
        if self.positive_weight == 1.0:
            return raw_probabilities
        clipped = np.clip(raw_probabilities, 1e-7, 1.0 - 1e-7)
        logits = np.log(clipped) - np.log1p(-clipped)
        return self._sigmoid(logits - np.log(self.positive_weight))

    def predict_proba(self, grids: np.ndarray) -> np.ndarray:
        """Return one alive probability per cell, shaped like the input grid(s)."""
        values = np.asarray(grids, dtype=np.float32)
        if values.size % (self.GRID_SIZE * self.GRID_SIZE):
            raise ValueError("Expected one or more 10x10 grids")
        batch = values.reshape(-1, self.GRID_SIZE, self.GRID_SIZE)
        patches = self.cell_patches(batch)
        raw = self._forward(patches)[1].reshape(batch.shape)
        return self._calibrate(raw)

    def predict_next(self, grid: np.ndarray) -> np.ndarray:
        """Predict one 10x10 generation using the shared local network."""
        values = np.asarray(grid)
        if values.size != self.GRID_SIZE * self.GRID_SIZE:
            raise ValueError("Expected a 10x10 grid (100 cells)")
        return (self.predict_proba(values.reshape(1, 10, 10))[0] > 0.5).astype(np.uint8)

    def predict_n(self, grid: np.ndarray, steps: int) -> np.ndarray:
        """Autoregressively apply the local predictor for N generations."""
        if type(steps) is not int or steps < 0:
            raise ValueError("steps must be a non-negative integer")
        result = np.asarray(grid, dtype=np.uint8).reshape(10, 10).copy()
        for _ in range(steps):
            result = self.predict_next(result)
        return result

    def binary_cross_entropy(
        self,
        inputs: np.ndarray,
        targets: np.ndarray,
        *,
        positive_weight: float = 1.0,
    ) -> float:
        values = np.asarray(inputs, dtype=np.float32).reshape(-1, self.INPUT_SIZE)
        probabilities = self._forward(values)[1].reshape(-1)
        expected = np.asarray(targets, dtype=np.float32).reshape(-1)
        clipped = np.clip(probabilities, 1e-7, 1.0 - 1e-7)
        return float(-np.mean(
            positive_weight * expected * np.log(clipped)
            + (1.0 - expected) * np.log(1.0 - clipped)
        ))

    def fit(
        self,
        inputs: np.ndarray,
        targets: np.ndarray,
        validation: tuple[np.ndarray, np.ndarray],
        *,
        epochs: int = 300,
        batch_size: int = 8192,
        learning_rate: float = 0.001,
        patience: int = 20,
        seed: int = 42,
        positive_weight: float | None = None,
    ) -> list[dict[str, float]]:
        """Train with mini-batch Adam and restore the best validation weights."""
        x = np.asarray(inputs, dtype=np.float32).reshape(-1, self.INPUT_SIZE)
        y = np.asarray(targets, dtype=np.float32).reshape(-1)
        val_x = np.asarray(validation[0], dtype=np.float32).reshape(-1, self.INPUT_SIZE)
        val_y = np.asarray(validation[1], dtype=np.float32).reshape(-1)
        if len(x) == 0 or len(x) != len(y) or len(val_x) == 0 or len(val_x) != len(val_y):
            raise ValueError("Training and validation inputs must be non-empty matching pairs")
        if epochs < 1 or batch_size < 1 or patience < 1:
            raise ValueError("epochs, batch_size, and patience must be positive")
        if positive_weight is None:
            positive_count = float(y.sum())
            negative_count = float(y.size - positive_count)
            positive_weight = min(10.0, negative_count / max(positive_count, 1.0))
        if positive_weight <= 0:
            raise ValueError("positive_weight must be positive")
        self.positive_weight = positive_weight

        params = [self.w1, self.b1, self.w2, self.b2]
        first_moments = [np.zeros_like(p) for p in params]
        second_moments = [np.zeros_like(p) for p in params]
        rng = np.random.default_rng(seed)
        history: list[dict[str, float]] = []
        best_loss = float("inf")
        best_params: list[np.ndarray] | None = None
        stale_epochs = 0
        update = 0

        for epoch in range(1, epochs + 1):
            order = rng.permutation(len(x))
            for start in range(0, len(x), batch_size):
                indices = order[start:start + batch_size]
                batch_x, batch_y = x[indices], y[indices]
                preactivation, probabilities, dropout_mask = self._forward(
                    batch_x, training=True, rng=rng
                )
                batch_count = len(batch_x)
                dz2 = (
                    probabilities * (1.0 - batch_y[:, None]
                                     + positive_weight * batch_y[:, None])
                    - positive_weight * batch_y[:, None]
                ) / batch_count
                hidden = np.maximum(0.0, preactivation)
                if dropout_mask is not None:
                    hidden *= dropout_mask
                dw2 = hidden.T @ dz2
                db2 = dz2.sum(axis=0)
                dz1 = dz2 @ self.w2.T
                if dropout_mask is not None:
                    dz1 *= dropout_mask
                dz1 *= preactivation > 0
                dw1 = batch_x.T @ dz1
                db1 = dz1.sum(axis=0)
                gradients = [dw1, db1, dw2, db2]

                update += 1
                for index, (parameter, gradient) in enumerate(zip(params, gradients)):
                    first_moments[index] = 0.9 * first_moments[index] + 0.1 * gradient
                    second_moments[index] = 0.999 * second_moments[index] + 0.001 * gradient**2
                    corrected_m = first_moments[index] / (1.0 - 0.9**update)
                    corrected_v = second_moments[index] / (1.0 - 0.999**update)
                    parameter -= learning_rate * corrected_m / (np.sqrt(corrected_v) + 1e-8)

            val_loss = self.binary_cross_entropy(
                val_x, val_y, positive_weight=positive_weight
            )
            history.append({"epoch": float(epoch), "validation_loss": val_loss})
            if val_loss < best_loss - 1e-7:
                best_loss = val_loss
                best_params = [p.copy() for p in params]
                stale_epochs = 0
            else:
                stale_epochs += 1
            if epoch == 1 or epoch % 10 == 0:
                train_loss = self.binary_cross_entropy(
                    x, y, positive_weight=positive_weight
                )
                print(f"Epoch {epoch:3d}: train BCE={train_loss:.5f}, validation BCE={val_loss:.5f}")
            if stale_epochs >= patience:
                break

        if best_params is not None:
            self.w1, self.b1, self.w2, self.b2 = best_params
        return history

    def save(self, path: str | Path) -> None:
        destination = Path(path)
        destination.parent.mkdir(parents=True, exist_ok=True)
        np.savez(destination, w1=self.w1, b1=self.b1, w2=self.w2, b2=self.b2,
                 dropout_rate=self.dropout_rate, positive_weight=self.positive_weight)

    @classmethod
    def load(cls, path: str | Path) -> "CellLocalMLP":
        with np.load(path, allow_pickle=False) as archive:
            model = cls()
            model.w1 = archive["w1"].copy()
            model.b1 = archive["b1"].copy()
            model.w2 = archive["w2"].copy()
            model.b2 = archive["b2"].copy()
            if "dropout_rate" in archive:
                model.dropout_rate = float(archive["dropout_rate"])
            if "positive_weight" in archive:
                model.positive_weight = float(archive["positive_weight"])
        if model.w1.shape != (9, 16) or model.w2.shape != (16, 1):
            raise ValueError("Model file has incompatible layer dimensions")
        return model
