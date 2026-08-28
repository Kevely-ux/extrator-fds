import io

import pandas as pd
import streamlit as st

import storage
from ai_extractor import _tem_api_key, parse_fds_com_fallback
from extractor import COLUMNS, PICTOGRAM_COLUMNS

st.set_page_config(page_title="Extrator de FDS", page_icon=":material/experiment:", layout="wide")

st.title("Extrator de FDS")
st.caption(
    "Envie uma ou mais Fichas de Dados de Segurança em PDF. O app extrai os campos "
    "principais automaticamente — revise e corrija antes de exportar."
)
st.caption(
    "💾 A tabela é salva automaticamente em `dados_salvos.csv` — fechar o navegador ou dar F5 não perde nada."
)
if _tem_api_key():
    st.caption("✨ Extração via IA (Gemini) ativada — mais confiável com PDFs de formatos variados.")
else:
    st.caption(
        "⚠ Nenhuma GEMINI_API_KEY configurada — usando extração por regras (menos robusta a "
        "formatos variados de PDF)."
    )

if "linhas" not in st.session_state:
    st.session_state.linhas = storage.carregar()
if "uploader_key" not in st.session_state:
    st.session_state.uploader_key = 0

with st.container(border=True):
    arquivos = st.file_uploader(
        "Arquivos PDF da FDS",
        type=["pdf"],
        accept_multiple_files=True,
        key=f"uploader_{st.session_state.uploader_key}",
    )
    extrair = st.button(
        "Extrair informações", icon=":material/auto_awesome:", type="primary", disabled=not arquivos
    )

if extrair and arquivos:
    novas_linhas = []
    metodos_usados = []
    progresso = st.progress(0.0, text="Processando arquivos...")
    for i, arquivo in enumerate(arquivos):
        progresso.progress((i + 1) / len(arquivos), text=f"Lendo {arquivo.name}...")
        try:
            registro, metodo = parse_fds_com_fallback(arquivo, arquivo.name)
            metodos_usados.append(metodo)
        except Exception as e:
            registro = {col: (False if col in PICTOGRAM_COLUMNS else "") for col in COLUMNS}
            registro["Arquivo"] = arquivo.name
            registro["Nome do produto"] = f"⚠ erro ao ler o PDF: {e}"
        novas_linhas.append(registro)
    progresso.empty()

    novo_df = pd.DataFrame(novas_linhas, columns=COLUMNS)
    st.session_state.linhas = pd.concat([st.session_state.linhas, novo_df], ignore_index=True)
    storage.salvar(st.session_state.linhas)
    n_regras = metodos_usados.count("regex")
    aviso = f" ({n_regras} por regras, sem IA)" if n_regras else ""
    st.toast(f"{len(arquivos)} arquivo(s) processado(s){aviso}", icon=":material/check_circle:")
    # troca a key do uploader pra ele "esquecer" os arquivos já processados
    st.session_state.uploader_key += 1
    st.rerun()

st.subheader("Resultado")
st.caption("Revise e corrija os campos antes de exportar — a extração é automática, mas não é perfeita.")

_pictogram_config = {
    col: st.column_config.CheckboxColumn(col, width="small", pinned=False) for col in PICTOGRAM_COLUMNS
}

editado = st.data_editor(
    st.session_state.linhas,
    key="editor_fds",
    num_rows="dynamic",
    width="stretch",
    column_config={
        "Arquivo": st.column_config.TextColumn(width="medium"),
        "Nome do produto": st.column_config.TextColumn(width="medium"),
        "Fabricante": st.column_config.TextColumn(width="medium"),
        "Justificativa": st.column_config.TextColumn(width="large"),
        "Frases de perigo (GHS)": st.column_config.TextColumn(width="large"),
        **_pictogram_config,
    },
)
storage.salvar(editado)  # inclui as edições manuais feitas na tabela acima

with st.container(horizontal=True, horizontal_alignment="right"):
    if st.button("Limpar tudo", icon=":material/delete:"):
        storage.limpar()
        st.session_state.linhas = storage.carregar()
        st.rerun()

    excel_df = editado.copy()
    for col in PICTOGRAM_COLUMNS:
        excel_df[col] = excel_df[col].map({True: "X", False: ""})

    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        excel_df.to_excel(writer, index=False, sheet_name="FDS")
    buffer.seek(0)

    st.download_button(
        "Baixar Excel",
        data=buffer,
        file_name="fds_extraidas.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        icon=":material/download:",
        type="primary",
        disabled=editado.empty,
    )

with st.expander("Como funciona a extração"):
    st.markdown(
        """
A ferramenta procura pela estrutura padrão de uma FDS (ABNT NBR 14725 / GHS, 16 seções):

- **Nome do produto** e **Fabricante** — Seção 1 (Identificação)
- **Frases de perigo** e **Palavra de advertência** — Seção 2 (Identificação de perigos)
- **CAS** — Seção 3 (Composição)
- **Estado físico** — Seção 9 (Propriedades físico-químicas)
- **Os 9 pictogramas GHS** (uma coluna checkbox cada) — como o pictograma em si é sempre uma
  *imagem* no PDF, a ferramenta infere cada um pelas classificações de perigo e frases H da
  Seção 2 (o mesmo raciocínio que você faria lendo a seção na mão) — sempre confira contra o
  PDF original
- **Justificativa** — preenchida automaticamente só quando o produto **não tem nenhuma**
  palavra de advertência, frase de perigo nem pictograma na FDS; nesse caso é normal ele ter
  só CAS e estado físico preenchidos — não é uma falha da extração, é um produto de baixo risco
  não classificado pelo GHS

Sempre revise a tabela antes de baixar — variações de layout entre fabricantes podem confundir a extração.
"""
    )
