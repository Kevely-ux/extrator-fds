"""Extração de campos de uma FDS usando a API Gemini, com saída estruturada.

Diferente do `extractor.py` (baseado em regex/rótulos), aqui o modelo lê o
texto da FDS e entende o CONTEÚDO, não depende de casar uma frase exata —
por isso lida melhor com formatos diferentes entre fabricantes, tabelas
bagunçadas, "não aplicável", seções com nomes ligeiramente diferentes etc.

Precisa de uma GEMINI_API_KEY (arquivo .env local, nunca commitada no git).
Se a chave não estiver configurada ou a chamada falhar, quem chama deve cair
de volta pro `extractor.py` (ver `parse_fds_com_fallback`).
"""

from __future__ import annotations

import json
import os

from dotenv import load_dotenv
from google import genai
from google.genai import types

from extractor import COLUMNS, PICTOGRAM_COLUMNS, extract_text
from extractor import parse_fds as parse_fds_regex

load_dotenv()

_MODEL = "gemini-3.6-flash"

_PROMPT = """Você é um especialista em Fichas de Dados de Segurança (FDS / SDS) no \
padrão ABNT NBR 14725 / GHS. Analise o texto extraído do PDF abaixo e devolva os \
campos pedidos em JSON.

Regras importantes:
- "nome_produto": o nome comercial do produto (Seção 1).
- "fabricante": nome da empresa fabricante/fornecedora (Seção 1).
- "estado_fisico": estado físico do produto (Seção 9), ex.: "Líquido", "Sólido", "Gás".
- "cas": número(s) CAS da substância/dos componentes principais (Seção 3), separados por "; ".
- "palavra_advertencia": "Perigo" ou "Atenção" — SÓ preencha se a FDS realmente \
classificar o produto como perigoso pelo GHS. Se a FDS disser que o produto NÃO é \
classificado como perigoso, ou não tiver palavra de advertência, deixe "".
- "frases_perigo": códigos H (ex.: "H314; H335"), separados por "; ". Vazio se não houver.
- "pictogramas": lista com os pictogramas GHS que REALMENTE se aplicam, escolhendo \
só entre estes 9 nomes exatos: {pictogramas}. Se a FDS disser "não aplicável" ou não \
houver pictograma, devolva lista vazia.
- "justificativa": preencha SÓ nestes dois casos, senão deixe "":
  1) se o documento for uma FISPQ (norma antiga, ABNT NBR 14725:2009) em vez de uma FDS \
atual — escreva algo como "Não é válido esse documento — é uma FISPQ (norma antiga). \
Solicite a FDS atualizada.";
  2) se o produto não tiver nenhuma classificação de perigo pelo GHS (sem palavra de \
advertência, frase de perigo nem pictograma) — explique que é um produto de baixo risco \
não classificado.

Se um campo não for encontrado no texto, devolva "" (ou lista vazia para pictogramas). \
Nunca invente informação que não está no texto.

--- TEXTO DA FDS ---
{texto}
"""

_RESPONSE_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "nome_produto": {"type": "STRING"},
        "fabricante": {"type": "STRING"},
        "estado_fisico": {"type": "STRING"},
        "cas": {"type": "STRING"},
        "palavra_advertencia": {"type": "STRING"},
        "frases_perigo": {"type": "STRING"},
        "pictogramas": {"type": "ARRAY", "items": {"type": "STRING"}},
        "justificativa": {"type": "STRING"},
    },
    "required": [
        "nome_produto",
        "fabricante",
        "estado_fisico",
        "cas",
        "palavra_advertencia",
        "frases_perigo",
        "pictogramas",
        "justificativa",
    ],
}


def _tem_api_key() -> bool:
    return bool(os.environ.get("GEMINI_API_KEY"))


def parse_fds_ai(file, filename: str) -> dict:
    """Extrai os campos de uma FDS via Gemini. Lança exceção se a chamada falhar
    — quem chama deve tratar e cair pro extrator por regex."""
    texto = extract_text(file)
    # limite generoso — o texto de uma FDS raramente passa disso, e evita
    # gastar tokens à toa em PDFs com muitas páginas de anexo/rótulo
    texto = texto[:40000]

    client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
    prompt = _PROMPT.format(pictogramas=", ".join(PICTOGRAM_COLUMNS), texto=texto)

    resposta = client.models.generate_content(
        model=_MODEL,
        contents=prompt,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=_RESPONSE_SCHEMA,
            temperature=0,
        ),
    )
    dados = json.loads(resposta.text)

    pictos_marcados = set(dados.get("pictogramas") or [])
    registro = {
        "Arquivo": filename,
        "Nome do produto": dados.get("nome_produto", "") or "",
        "Fabricante": dados.get("fabricante", "") or "",
        "Justificativa": dados.get("justificativa", "") or "",
        "Estado físico": dados.get("estado_fisico", "") or "",
        "CAS": dados.get("cas", "") or "",
        "Palavra de advertência": dados.get("palavra_advertencia", "") or "",
        "Frases de perigo (GHS)": dados.get("frases_perigo", "") or "",
    }
    for nome in PICTOGRAM_COLUMNS:
        registro[nome] = nome in pictos_marcados
    return registro


def parse_fds_com_fallback(file, filename: str) -> tuple[dict, str]:
    """Tenta extrair via Gemini; se não tiver chave configurada ou a chamada
    falhar (rede, cota, etc.), cai pro extrator por regex. Devolve o registro
    e uma string dizendo qual método foi usado ("ia" ou "regex")."""
    if _tem_api_key():
        try:
            return parse_fds_ai(file, filename), "ia"
        except Exception:
            pass
    if hasattr(file, "seek"):
        file.seek(0)
    return parse_fds_regex(file, filename), "regex"
