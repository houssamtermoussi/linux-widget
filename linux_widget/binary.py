"""Animation de flux binaire (0 et 1 qui défilent) pour le widget Binaire."""

from __future__ import annotations

import random
from dataclasses import dataclass, field


@dataclass
class _Column:
    head: float
    speed: float
    trail: int
    bits: list[str] = field(default_factory=list)


class BinaryRain:
    """Gère les colonnes de 0 et de 1 qui défilent vers le bas."""

    def __init__(self, seed: int | None = None) -> None:
        self._rng = random.Random(seed)
        self._cols: list[_Column] = []
        self._rows: int = 0

    def ensure_grid(self, cols: int, rows: int) -> None:
        cols = max(1, cols)
        rows = max(1, rows)
        if rows != self._rows:
            for col in self._cols:
                if len(col.bits) < rows:
                    col.bits.extend(self._rng.choice(("0", "1")) for _ in range(rows - len(col.bits)))
                elif len(col.bits) > rows:
                    del col.bits[rows:]
            self._rows = rows

        while len(self._cols) < cols:
            self._cols.append(self._make_column(rows, initial=True))
        if len(self._cols) > cols:
            del self._cols[cols:]

    def _make_column(self, rows: int, *, initial: bool) -> _Column:
        trail = self._rng.randint(max(4, rows // 3), max(6, int(rows * 0.85)))
        speed = self._rng.uniform(0.32, 0.85)
        if initial:
            head = self._rng.uniform(-trail, rows + trail * 0.5)
        else:
            head = self._rng.uniform(-trail * 0.8, -1.0)
        bits = [self._rng.choice(("0", "1")) for _ in range(rows)]
        return _Column(head=head, speed=speed, trail=trail, bits=bits)

    def step(self) -> None:
        rows = self._rows
        if rows <= 0:
            return
        rng = self._rng
        for idx, col in enumerate(self._cols):
            col.head += col.speed
            if col.head - col.trail > rows:
                self._cols[idx] = self._make_column(rows, initial=False)
                continue
            # Faire scintiller quelques bits dans la colonne.
            if rng.random() < 0.25:
                pos = rng.randrange(rows)
                col.bits[pos] = "1" if col.bits[pos] == "0" else "0"

    @property
    def columns(self) -> list[_Column]:
        return self._cols
