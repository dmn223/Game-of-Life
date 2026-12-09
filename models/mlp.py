"""PyTorch MLP that predicts the next state of one Game of Life cell."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import torch
from torch import nn


class CellLocalMLP(nn.Module):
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
        super().__init__()
        if not 0.0 <= dropout_rate < 1.0:
            raise ValueError("dropout_rate must be in [0, 1)")
        if positive_weight <= 0:
            raise ValueError("positive_weight must be positive")
        torch.manual_seed(seed)
        self.dropout_rate = dropout_rate
        self.positive_weight = positive_weight
        self.network = nn.Sequential(
            nn.Linear(self.INPUT_SIZE, self.HIDDEN_SIZE),
            nn.ReLU(),
            nn.Dropout(dropout_rate),
            nn.Linear(self.HIDDEN_SIZE, 1),
        )

    def forward(self, inputs: torch.Tensor) -> torch.Tensor:
        """Return logits for the next state of each center cell."""
        return self.network(inputs)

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

    def predict_proba(self, grids: np.ndarray) -> np.ndarray:
        """Return calibrated alive probabilities shaped like the input grid(s)."""
        values = np.asarray(grids, dtype=np.float32)
        if values.size % (self.GRID_SIZE * self.GRID_SIZE):
            raise ValueError("Expected one or more 10x10 grids")
        batch = values.reshape(-1, self.GRID_SIZE, self.GRID_SIZE)
        patches = self.cell_patches(batch)
        device = next(self.parameters()).device
        inputs = torch.as_tensor(patches, dtype=torch.float32, device=device)
        self.eval()
        with torch.inference_mode():
            logits = self(inputs).reshape(batch.shape)
            if self.positive_weight != 1.0:
                logits = logits - math.log(self.positive_weight)
            probabilities = torch.sigmoid(logits)
        return probabilities.cpu().numpy()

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

    def save(self, path: str | Path) -> None:
        """Save a CPU state dict and the small amount of inference metadata."""
        destination = Path(path)
        destination.parent.mkdir(parents=True, exist_ok=True)
        checkpoint = {
            "state_dict": {
                name: value.detach().cpu()
                for name, value in self.state_dict().items()
            },
            "dropout_rate": self.dropout_rate,
            "positive_weight": self.positive_weight,
        }
        torch.save(checkpoint, destination)

    @classmethod
    def load(cls, path: str | Path) -> "CellLocalMLP":
        checkpoint = torch.load(path, map_location="cpu", weights_only=True)
        model = cls(
            dropout_rate=float(checkpoint["dropout_rate"]),
            positive_weight=float(checkpoint["positive_weight"]),
        )
        model.load_state_dict(checkpoint["state_dict"])
        model.eval()
        return model
