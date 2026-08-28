# Extrator de FDS

Ferramenta que lê Fichas de Dados de Segurança (FDS) em PDF e extrai automaticamente os
campos usados numa matriz de conformidade — nome do produto, fabricante, estado físico, CAS,
palavra de advertência, frases de perigo (GHS) e os 9 pictogramas GHS — pronta pra exportar em
Excel.

Segue a estrutura padrão ABNT NBR 14725 / GHS de 16 seções. A extração é "melhor esforço":
cada fabricante tem pequenas variações de texto, então sempre revise o resultado antes de
exportar.

## Rodando localmente

```bash
pip install -r requirements.txt
streamlit run streamlit_app.py
```
