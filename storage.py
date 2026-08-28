"""Persistência simples em disco pra tabela de resultados — assim os dados
sobrevivem a um F5 do navegador ou a fechar e reabrir o app, que é o
comportamento esperado de uma ferramenta que vai sendo alimentada aos
poucos ao longo do tempo."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from extractor import COLUMNS, PICTOGRAM_COLUMNS

SAVE_PATH = Path(__file__).parent / "dados_salvos.csv"


def _empty_df() -> pd.DataFrame:
    dtypes = {col: "bool" if col in PICTOGRAM_COLUMNS else "string" for col in COLUMNS}
    return pd.DataFrame({col: pd.Series(dtype=dtype) for col, dtype in dtypes.items()})


def carregar() -> pd.DataFrame:
    """Lê o arquivo salvo do disco, se existir; senão devolve uma tabela vazia
    com os tipos de coluna certos (essencial pro st.data_editor não confundir
    os checkboxes de pictograma com texto)."""
    if not SAVE_PATH.exists():
        return _empty_df()
    df = pd.read_csv(SAVE_PATH, dtype=str, keep_default_na=False)
    for col in PICTOGRAM_COLUMNS:
        if col in df.columns:
            df[col] = df[col].map({"True": True, "False": False}).fillna(False)
    for col in COLUMNS:
        if col not in df.columns:
            df[col] = False if col in PICTOGRAM_COLUMNS else ""
    return df[COLUMNS]


def salvar(df: pd.DataFrame) -> None:
    df.to_csv(SAVE_PATH, index=False)


def limpar() -> None:
    SAVE_PATH.unlink(missing_ok=True)
