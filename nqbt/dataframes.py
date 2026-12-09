"""Row iteration without ``DataFrame.iterrows`` -- ``nqbt/README.md`` § "dataframes.py"."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pandas as pd

if TYPE_CHECKING:
    from collections.abc import Hashable, Iterator

__all__ = ["rows"]


def rows(frame: pd.DataFrame) -> Iterator[tuple[Hashable, pd.Series]]:  # type: ignore[explicit-any]  # a row's dtype is the frame's
    """Yield each row's label and its values as a Series named by that label, as ``iterrows`` did.

    A row of mixed columns is an object Series of Python scalars, and a row of numeric columns
    takes their common dtype, so an integer reads back as a float beside a float column.
    """
    for label, values in zip(frame.index, frame.to_numpy(), strict=True):
        yield label, pd.Series(values, index=frame.columns, name=label)
