"""Extração de campos de uma FDS (Ficha de Dados de Segurança / SDS) em PDF.

Segue a estrutura padrão ABNT NBR 14725 / GHS de 16 seções. A extração é
"melhor esforço": cada FDS tem pequenas variações de texto entre
fabricantes, então o resultado deve sempre ser revisado antes de exportar.
"""

from __future__ import annotations

import re

import pdfplumber

# Os 9 pictogramas GHS oficiais (GHS01-GHS09), na ordem numérica padrão.
PICTOGRAM_COLUMNS = [
    "Explosivo",
    "Inflamável",
    "Oxidante",
    "Gás sob pressão",
    "Corrosivo",
    "Tóxico agudo",
    "Atenção",
    "Perigo à saúde",
    "Perigoso ao ambiente",
]

COLUMNS = [
    "Arquivo",
    "Nome do produto",
    "Fabricante",
    "Justificativa",
    "Estado físico",
    "CAS",
    "Palavra de advertência",
    "Frases de perigo (GHS)",
    *PICTOGRAM_COLUMNS,
]

# Os títulos das 16 seções são padronizados pela ABNT NBR 14725/GHS, mas a
# FORMATAÇÃO do cabeçalho varia muito entre fabricantes: "SEÇÃO 1: ...",
# "1. ...", "1 - ..." ou até sem número nenhum. Em vez de depender da palavra
# "Seção" (que não é usada por vários PDFs reais) ou de um número no início da
# linha (que também aparece em listas comuns tipo "1. Lave as mãos com
# água"), cada seção é localizada pelo próprio título oficial, ancorado ao
# início da linha — o número antes dele é só opcional.
_SECTION_KEYWORDS: dict[int, str] = {
    1: (
        r"(?:identifica[çc][ãa]o(?:\s+do\s+produto(?:\s+e\s+da\s+empresa)?)?"
        r"|informa[çc][õo]es\s+do\s+produto\s+e\s+da\s+empresa)(?!\s+de\s+perigos?)"
    ),
    2: r"identifica[çc][ãa]o\s+de\s+perigos?",  # alguns fabricantes escrevem no singular ("de perigo")
    3: r"composi[çc][ãa]o\s+e\s+informa[çc][õo]es",
    4: r"primeiros\s+socorros",
    5: r"medidas?\s+de\s+combate\s+a\s+inc[êe]ndio",
    6: r"medidas?\s+de\s+controle\s+para\s+derramamento|em\s+caso\s+de\s+vazamento",
    7: r"manuseio\s+e\s+armazenamento",
    8: r"controle\s+de\s+exposi[çc][ãa]o",
    9: r"propriedades\s+f[íi]sico",
    10: r"estabilidade\s+e\s+reatividade",
    11: r"informa[çc][õo]es?\s+toxicol[óo]gicas",
    12: r"informa[çc][õo]es?\s+ecol[óo]gicas",
    13: r"considera[çc][õo]es\s+sobre\s+(a\s+)?destina[çc][ãa]o",
    14: r"informa[çc][õo]es\s+sobre\s+transporte",
    15: r"informa[çc][õo]es\s+sobre\s+regulamenta",
    16: r"outras\s+informa[çc][õo]es",
}

def _numero_secao(num: int) -> str:
    """Prefixo numérico opcional antes do título — aceita 'SEÇÃO n', 'n.',
    'n)' etc., mas nunca casa com uma SUBseção tipo 'n.1' (o (?!\\.\\d) exclui
    o caso em que o número é seguido de ponto-e-outro-dígito, e o (?!\\d)
    exclui o número ser só o início de outro maior, tipo o '1' de '11')."""
    return rf"(?:se[çc][ãa]o\s*n?[ºo°]?\s*0?{num}\b|(?<!\d){num}(?!\.\d)(?!\d))"


_SECTION_PATTERNS: dict[int, re.Pattern[str]] = {
    num: re.compile(
        # Com número na frente (ex.: 'SEÇÃO 1', '1.'), o número já garante
        # que é um cabeçalho — basta achar o título logo depois.
        rf"^[ \t]*{_numero_secao(num)}\s*[.:)\-]?\s*(?:{keyword})"
        # Sem número na frente, o título tem que estar SOZINHO na linha —
        # senão tanto um cabeçalho de TABELA que repete a mesma palavra
        # (ex.: 'Identificação Nome químico/classificação') quanto um RÓTULO
        # de campo dentro da própria seção (ex.: 'Identificação do Produto:
        # DETERGENTE LIMPOL.') seriam confundidos com o início da seção.
        rf"|^[ \t]*(?:{keyword})[ \t]*$",
        re.IGNORECASE | re.MULTILINE,
    )
    for num, keyword in _SECTION_KEYWORDS.items()
}

# FISPQ era o nome do documento sob a norma antiga (ABNT NBR 14725:2009).
# Desde a revisão de 2023, o documento válido é a FDS (Ficha de Dados de
# Segurança). Se o cabeçalho do PDF ainda se identifica como FISPQ, é sinal
# de documento desatualizado — sinalizamos em vez de tentar extrair dele.
_FISPQ_RE = re.compile(
    r"\bfispq\b|informa[çc][õo]es de seguran[çc]a de produtos qu[íi]micos",
    re.IGNORECASE,
)

_PICTOGRAMA_NAO_APLICAVEL_RE = re.compile(
    r"pictogramas?\s*:?\s*n[ãa]o\s+aplic[áa]vel", re.IGNORECASE
)

_CAS_RE = re.compile(r"\b\d{2,7}-\d{2}-\d\b")
_H_CODE_RE = re.compile(r"\bH[234]\d{2}[a-zA-Z]{0,3}\b")

# O pictograma em si é sempre uma IMAGEM no PDF (o losango GHS), então quase
# nunca existe uma legenda em texto tipo "ponto de exclamação" pra procurar
# diretamente. Por isso a detecção usa como pista as CLASSIFICAÇÕES DE PERIGO
# e as FRASES H (que são texto de verdade) e mapeia pra qual pictograma o
# GHS associa a cada uma — o mesmo raciocínio que uma pessoa faria lendo a
# seção 2 na mão. Mais de um pode "acender" ao mesmo tempo, igual numa FDS
# real.
_PICTOGRAM_PATTERNS: dict[str, re.Pattern[str]] = {
    "Explosivo": re.compile(r"explosiv", re.IGNORECASE),
    "Inflamável": re.compile(r"\bchama\b|inflam[áa]vel|pirof[óo]rico|autorreativ", re.IGNORECASE),
    "Oxidante": re.compile(r"comburente|oxidante", re.IGNORECASE),
    "Gás sob pressão": re.compile(
        r"cilindro de g[áa]s|g[áa]s(es)? sob press[ãa]o|g[áa]s\s+comprimido|g[áa]s\s+liquefeito",
        re.IGNORECASE,
    ),
    "Corrosivo": re.compile(r"corros[ãa]o|corrosiv", re.IGNORECASE),
    "Tóxico agudo": re.compile(
        r"caveira|t[íi]bias cruzadas|toxicidade aguda,?\s*categoria\s*[123]\b", re.IGNORECASE
    ),
    "Atenção": re.compile(
        r"ponto de exclama[çc][ãa]o|irrita[çc][ãa]o|irritante|nocivo|"
        r"toxicidade aguda,?\s*categoria\s*4\b",
        re.IGNORECASE,
    ),
    "Perigo à saúde": re.compile(
        r"perigo [àa] sa[úu]de|sensibiliza[çc][ãa]o respirat|carcinog|mutag[êe]n|"
        r"t[óo]xic[ao] para a reprodu|[óo]rg[ãa]os-alvo espec[íi]fic[ao]s?.{0,40}categoria\s*[12]\b|"
        r"perigo de aspira[çc][ãa]o",
        re.IGNORECASE,
    ),
    "Perigoso ao ambiente": re.compile(
        r"perigoso (para|ao) o? ?(meio ambiente|ambiente aqu[áa]tico)|meio ambiente aqu[áa]tico",
        re.IGNORECASE,
    ),
}

_LABELS: dict[str, list[str]] = {
    "Nome do produto": [
        r"nome\s+comercial",
        r"nome\s+do\s+produto",
        r"identifica[çc][ãa]o\s+do\s+produto",
        r"identificador\s+do\s+produto",
        r"^produto\s*:",  # âncora no início da linha — evita casar "forma do produto", "código do produto" etc.
    ],
    "Fabricante": [
        r"nome\s+da\s+empresa",
        r"raz[ãa]o\s+social",
        r"fabricante\s*/?\s*fornecedor",
        r"fabricante",
        r"^empresa\s*:",  # âncora no início da linha — evita casar "nome da empresa" de novo
        r"fornecedor",
    ],
    "Estado físico": [
        r"estado\s+f[íi]sico",
    ],
    "Palavra de advertência": [
        r"palavra\s+de\s+advert[êe]ncia",
        r"palavra\s+sinal",  # termo usado por alguns fabricantes (ex.: BASF)
    ],
}


def extract_text(file) -> str:
    """Lê todas as páginas de um PDF (aceita path ou objeto tipo arquivo) e
    devolve o texto concatenado."""
    text_parts: list[str] = []
    with pdfplumber.open(file) as pdf:
        for page in pdf.pages:
            page_text = page.extract_text() or ""
            text_parts.append(page_text)
    return "\n".join(text_parts)


def split_sections(text: str) -> dict[int, str]:
    """Divide o texto da FDS nas 16 seções padrão, localizando o título
    oficial de cada uma (independente de vir como 'SEÇÃO n', 'n.' ou sem
    número). Quando o mesmo número aparece mais de uma vez (ex.: sumário),
    fica com a ocorrência de maior conteúdo."""
    all_matches: list[tuple[int, int, int]] = []  # (start, end_do_cabecalho, num)
    for num, pattern in _SECTION_PATTERNS.items():
        for m in pattern.finditer(text):
            all_matches.append((m.start(), m.end(), num))
    all_matches.sort(key=lambda t: t[0])

    sections: dict[int, str] = {}
    for i, (_, header_end, num) in enumerate(all_matches):
        end = all_matches[i + 1][0] if i + 1 < len(all_matches) else len(text)
        segment = text[header_end:end]
        if num not in sections or len(segment) > len(sections[num]):
            sections[num] = segment
    return sections


def _find_labeled_value(text: str, label_patterns: list[str]) -> str:
    """Procura cada padrão de rótulo, na ordem de prioridade da lista, em
    todo o texto antes de tentar o próximo — não o primeiro que aparecer
    por linha. Isso evita que um rótulo genérico (ex.: "Produto:") capture
    a resposta errada só porque apareceu mais cedo no PDF do que o rótulo
    mais específico (ex.: "Nome comercial:")."""
    lines = text.splitlines()
    for pattern in label_patterns:
        for i, line in enumerate(lines):
            m = re.search(pattern, line, re.IGNORECASE)
            if not m:
                continue
            same_line = line[m.end():].strip(" :.-\t")
            if same_line:
                return same_line
            for j in range(i + 1, min(i + 3, len(lines))):
                nxt = lines[j].strip(" :.-\t")
                if nxt:
                    return nxt
    return ""


def _extract_cas(text: str) -> str:
    matches = _CAS_RE.findall(text)
    seen: list[str] = []
    for m in matches:
        if m not in seen:
            seen.append(m)
    return "; ".join(seen[:5])


def _extract_hazard_phrases(section2_text: str) -> str:
    matches = _H_CODE_RE.findall(section2_text)
    seen: list[str] = []
    for m in matches:
        if m not in seen:
            seen.append(m)
    return "; ".join(seen)


def _extract_pictograms(section2_text: str) -> dict[str, bool]:
    return {
        nome: bool(padrao.search(section2_text))
        for nome, padrao in _PICTOGRAM_PATTERNS.items()
    }


def _extract_signal_word(section2_text: str) -> str:
    val = _find_labeled_value(section2_text, _LABELS["Palavra de advertência"])
    if val:
        m = re.search(r"perigo|aten[çc][ãa]o", val, re.IGNORECASE)
        if m:
            return m.group(0).capitalize()
        return val
    # fallback: a palavra de advertência de verdade sempre aparece SOZINHA
    # na linha (ex.: formato BASF "Palavra Sinal:\nPerigo"). Sem essa
    # exigência, uma frase comum tipo "não requer rotulagem de perigo"
    # (justamente dizendo que o produto NÃO tem perigo) seria confundida
    # com a palavra de advertência real.
    for linha in section2_text.splitlines():
        # aceita a linha ser só a palavra, ou as duas juntas (tabelas
        # bagunçadas às vezes juntam "PERIGO / ATENÇÃO" numa linha só,
        # quando o produto tem mais de uma classificação de perigo)
        m = re.fullmatch(
            r"\s*(PERIGO|ATEN[ÇC][ÃA]O)(?:\s*/\s*(?:PERIGO|ATEN[ÇC][ÃA]O))?\s*", linha, re.IGNORECASE
        )
        if m:
            return m.group(1).capitalize()
    return ""


def _is_fispq(text: str) -> bool:
    """O cabeçalho/título da FDS fica logo no começo do PDF — olhar só os
    primeiros ~2000 caracteres evita falso positivo em documentos novos que
    só citam "antiga FISPQ" de passagem numa nota de rodapé."""
    return bool(_FISPQ_RE.search(text[:2000]))


def _justificativa(
    is_fispq: bool, palavra_advertencia: str, pictogramas: dict[str, bool], frases_perigo: str
) -> str:
    """Explica por que a linha ficou sem alguns campos, pra não parecer que a
    extração falhou quando na verdade é o documento (ou o produto) que é
    assim mesmo."""
    if is_fispq:
        return (
            "Não é válido esse documento — é uma FISPQ (norma antiga, ABNT NBR 14725:2009). "
            "Solicite ao fornecedor a FDS atualizada (ABNT NBR 14725:2023)."
        )
    if not palavra_advertencia and not frases_perigo and not any(pictogramas.values()):
        return "Produto sem classificação de perigo pelo GHS (sem palavra de advertência/pictograma na FDS)"
    return ""


def parse_fds(file, filename: str) -> dict:
    """Extrai os campos de interesse de uma FDS em PDF.

    `file` pode ser um caminho, bytes ou objeto tipo arquivo aceito pelo
    pdfplumber (inclui o retorno de st.file_uploader).
    """
    text = extract_text(file)
    sections = split_sections(text)

    sec1 = sections.get(1, text[:2000])  # se não achar seção, usa o início do texto
    sec2 = sections.get(2, "")
    sec3 = sections.get(3, "")
    sec9 = sections.get(9, "")

    # Em alguns formatos (ex.: BASF) o nome do produto aparece no cabeçalho
    # do documento, antes até do título "Seção 1" — por isso, se não achar
    # dentro da seção 1, tenta também no começo do texto.
    nome_produto = _find_labeled_value(sec1, _LABELS["Nome do produto"]) or _find_labeled_value(
        text[:2000], _LABELS["Nome do produto"]
    )
    fabricante = _find_labeled_value(sec1, _LABELS["Fabricante"])
    estado_fisico = _find_labeled_value(sec9 or text, _LABELS["Estado físico"])
    cas = _extract_cas(sec3 or text)
    palavra_advertencia = _extract_signal_word(sec2)
    frases_perigo = _extract_hazard_phrases(sec2 or text)
    if _PICTOGRAMA_NAO_APLICAVEL_RE.search(sec2 or text):
        # a própria FDS diz "Pictograma: não aplicável" — não faz sentido
        # inferir pictogramas por classificação de perigo nesse caso (ex.:
        # toxicidade aguda categoria 5 tem frase H mas não exige pictograma)
        pictogramas = {nome: False for nome in PICTOGRAM_COLUMNS}
    else:
        pictogramas = _extract_pictograms(sec2 or text)
    justificativa = _justificativa(_is_fispq(text), palavra_advertencia, pictogramas, frases_perigo)

    return {
        "Arquivo": filename,
        "Nome do produto": nome_produto,
        "Fabricante": fabricante,
        "Justificativa": justificativa,
        "Estado físico": estado_fisico,
        "CAS": cas,
        "Palavra de advertência": palavra_advertencia,
        "Frases de perigo (GHS)": frases_perigo,
        **pictogramas,
    }
