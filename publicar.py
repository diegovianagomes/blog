# /// script
# requires-python = ">=3.11"
# dependencies = ["pypdf>=5", "latex2mathml>=3.77"]
# ///
"""Monta o site a partir da nota Site/Site.md do Obsidian e publica.

  publicar            mostra o que mudou, pede confirmação e publica
  publicar --ver      monta e abre o site só neste computador
  publicar --montar   só monta, sem abrir e sem publicar
"""
import datetime
import hashlib
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
from pathlib import Path

RAIZ = Path(__file__).resolve().parent
VAULT = Path(os.environ.get("SITE_VAULT", "C:/DEV/Ultrabrain")).resolve()
PERMITIDA = VAULT / "Site"
NOTA = PERMITIDA / "Site.md"
FONTES = PERMITIDA / "Artigos"
DADOS = RAIZ / "data" / "apostilas.json"
PDFS = RAIZ / "static" / "pdf"
GERADOS = RAIZ / "content" / "artigos"
RAMO = "master"
# Nada que passe por uma pasta ou arquivo com estes trechos no nome é publicado.
BLOQUEADOS = ("trabalho", "entrega", "avaliac", "prova", "email", "banca", "horas", "enade", "projecao")
LIMITE_MB = 50
MESES = "jan. fev. mar. abr. maio jun. jul. ago. set. out. nov. dez.".split()


class Erro(Exception):
    pass


def sem_acento(t):
    return "".join(c for c in unicodedata.normalize("NFKD", t) if not unicodedata.combining(c)).lower()


def slug(t):
    return re.sub(r"[^a-z0-9]+", "-", sem_acento(t)).strip("-")


def sha(b):
    return hashlib.sha256(b).hexdigest()


def validar(alvo, artigo=False):
    """Devolve o caminho do arquivo, ou recusa se ele não puder ir ao ar."""
    p = (VAULT / alvo).resolve()
    if not p.is_relative_to(PERMITIDA):
        raise Erro(f"fora da pasta Site: {alvo}")
    rel = p.relative_to(PERMITIDA)
    for parte in rel.parts:
        for b in BLOQUEADOS:
            if b in sem_acento(parte):
                raise Erro(f'bloqueado, porque "{parte}" contém "{b}": {alvo}')
    if artigo:
        # As notas de alunos também são .md, então artigo só sai desta pasta.
        if p.parent != FONTES.resolve() or p.suffix.lower() != ".md":
            raise Erro(f"artigo precisa ser uma nota da pasta Site/Artigos: {alvo}")
    elif p.suffix.lower() not in (".pdf", ".tex"):
        raise Erro(f"só PDF ou .tex podem ser publicados: {alvo}")
    if not p.is_file():
        raise Erro(f"arquivo não encontrado: {alvo}")
    if p.stat().st_size > LIMITE_MB * 1024 * 1024:
        raise Erro(f"arquivo maior que {LIMITE_MB} MB: {alvo}")
    return p


def ler_nota():
    """Devolve as áreas de Aulas e as áreas de Artigos, na ordem da nota."""
    if not NOTA.is_file():
        raise Erro(f"não achei a nota {NOTA}")
    aulas, artigos, erros, vistos, ids = [], [], [], set(), set()
    parte, materias = None, []
    for n, linha in enumerate(NOTA.read_text(encoding="utf-8-sig").splitlines(), 1):
        try:
            if m := re.match(r"(#{1,3})\s+(.+)", linha):
                nome = m[2].strip()
                s = slug(nome)
                if m[1] == "#":
                    if s not in ("aulas", "artigos"):
                        raise Erro(f'título "{nome}" desconhecido, use # Aulas ou # Artigos')
                    parte, materias = s, []
                    continue
                if not parte:
                    raise Erro(f'"{nome}" precisa ficar abaixo de # Aulas ou de # Artigos')
                if (parte, s) in ids:
                    raise Erro(f'nome repetido, "{nome}"')
                ids.add((parte, s))
                if m[1] == "##":
                    materias = []
                    if parte == "aulas":
                        aulas.append({"nome": nome, "id": s, "materias": materias})
                    else:
                        artigos.append({"nome": nome, "artigos": []})
                elif parte == "artigos":
                    raise Erro(f'"{nome}" usa ###, mas em Artigos só existe área, com ##')
                elif not aulas:
                    raise Erro(f'a matéria "{nome}" precisa ficar abaixo de uma área, com ##')
                else:
                    materias.append({"nome": nome, "id": s, "apostilas": []})
            elif re.match(r"\s*[-*]\s", linha):
                item = ler_linha_artigo(linha, artigos) if parte == "artigos" else ler_linha_apostila(linha, materias)
                if (parte, item["slug"]) in vistos:
                    raise Erro(f'repetido, "{item["titulo"]}"')
                vistos.add((parte, item["slug"]))
        except Erro as e:
            erros.append(f"linha {n}: {e}")
    if erros:
        raise Erro("a nota Site.md tem problemas:\n  " + "\n  ".join(erros))
    for a in aulas:
        a["materias"] = [m for m in a["materias"] if m["apostilas"]]
    if not any(a["materias"] for a in aulas):
        raise Erro("a nota Site.md não lista nenhuma apostila")
    if not any(a["artigos"] for a in artigos):
        raise Erro("a nota Site.md não lista nenhum artigo")
    return aulas, artigos


def ler_linha_apostila(linha, materias):
    m = re.match(r"\s*[-*]\s+\[\[([^\]|]+)\|([^\]]+)\]\]\s*(.*)", linha)
    if not m or not materias:
        raise Erro("use - [[caminho do arquivo|Título]] descrição, abaixo de uma matéria")
    p = validar(m[1].strip())
    item = {"titulo": m[2].strip(), "descricao": m[3].strip(), "slug": slug(m[2]),
            "origem": p.relative_to(VAULT).as_posix(), "hash": sha(p.read_bytes())}
    materias[-1]["apostilas"].append(item)
    return item


def ler_linha_artigo(linha, areas):
    m = re.match(r"\s*[-*]\s+\[\[([^\]|]+)(?:\|([^\]]+))?\]\]\s*(.*?)\s*$", linha)
    if not m or not areas:
        raise Erro("use - [[nome da nota|Título]] dia/mês/ano, abaixo de uma área")
    alvo = m[1].strip().removesuffix(".md") + ".md"
    # O Obsidian escreve só o nome da nota quando ele não se repete.
    p = validar(alvo if "/" in alvo else (FONTES / alvo).relative_to(VAULT).as_posix(), artigo=True)
    data = None
    if m[3]:
        try:
            data = datetime.datetime.strptime(m[3], "%d/%m/%Y").date().isoformat()
        except ValueError:
            raise Erro(f'data "{m[3]}" inválida, use dia/mês/ano, como 21/08/2025') from None
    item = {"titulo": (m[2] or p.stem).strip(), "slug": slug(p.stem), "data": data,
            "origem": p.relative_to(VAULT).as_posix(), "hash": sha(p.read_bytes())}
    areas[-1]["artigos"].append(item)
    return item


def todas(areas):
    return [m for a in areas for m in a["materias"]]


def compilar(tex, destino):
    if not shutil.which("xelatex"):
        raise Erro("xelatex não encontrado, e ele é necessário para apostilas em .tex")
    with tempfile.TemporaryDirectory() as d:
        shutil.copy(tex, Path(d) / "a.tex")
        for _ in range(2):
            subprocess.run(["xelatex", "-no-shell-escape", "-interaction=nonstopmode", "a.tex"],
                           cwd=d, capture_output=True, timeout=180)
        pdf = Path(d) / "a.pdf"
        log = Path(d) / "a.log"
        falhas = [x for x in log.read_text(encoding="utf-8", errors="replace").splitlines() if x.startswith("!")] if log.exists() else []
        if not pdf.exists() or falhas:
            raise Erro(f"o LaTeX falhou em {tex.name}: {falhas[:1] or 'sem PDF'}")
        shutil.copy(pdf, destino)


def ler_pdf(caminho):
    from pypdf import PdfReader
    r = PdfReader(caminho)
    caps = []
    for o in r.outline:
        if isinstance(o, list):
            continue
        t = re.sub(r"^(Capítulo|Parte) \d+ \| ", "", o.title)
        if t != "Sumário":
            caps.append({"titulo": t, "pagina": r.get_destination_page_number(o) + 1})
    return len(r.pages), caps


def matematica(md):
    """Troca $...$ e $$...$$ por MathML, sem tocar em código."""
    from latex2mathml.converter import convert

    def fora(t):
        t = re.sub(r"\$\$(.+?)\$\$", lambda m: "\n\n<div>" + convert(m[1].strip(), display="block").replace("\n", "") + "</div>\n\n", t, flags=re.S)
        return re.sub(r"\$(?!\s)([^$\n]+?)(?<!\s)\$", lambda m: convert(m[1]).replace("\n", ""), t)

    partes = re.split(r"(^```.*?^```[^\S\n]*$|`[^`\n]+`)", md, flags=re.S | re.M)
    return "".join(p if i % 2 else fora(p) for i, p in enumerate(partes))


def figura(nome, legenda):
    """Desenhos em SVG ficam em Site/Artigos/figuras e entram direto na página."""
    f = FONTES / "figuras" / Path(nome).name
    if f.suffix != ".svg" or not f.is_file():
        raise Erro(f'a figura "{nome}" não pode ir ao ar. Use um desenho .svg da pasta Site/Artigos/figuras')
    svg = " ".join(f.read_text(encoding="utf-8").split()).replace(' xmlns="http://www.w3.org/2000/svg"', "")
    fim = f"<figcaption>{html.escape(legenda)}</figcaption>" if legenda else ""
    return f'\n\n<figure class="fig"><div>{svg}</div>{fim}</figure>\n\n'


def idioma(texto):
    p = re.findall(r"[a-zà-ú]+", texto.lower())
    pt = sum(x in ("de", "que", "uma", "para", "com", "não", "os", "em", "do", "da") for x in p)
    en = sum(x in ("the", "of", "and", "to", "is", "that", "in", "with", "for", "this") for x in p)
    return "en" if en > pt else "pt-BR"


def ler_artigo(a, area):
    md = (VAULT / a["origem"]).read_text(encoding="utf-8-sig")
    # Propriedades e comentários %% do Obsidian são privados e ficam fora do site.
    md = re.sub(r"\A---\n.*?\n---(\n|\Z)", "", md, flags=re.S)
    partes = re.split(r"(^```.*?^```[^\S\n]*$|`[^`\n]+`)", md, flags=re.S | re.M)
    for i in range(0, len(partes), 2):
        partes[i] = re.sub(r"%%.*?%%", "", partes[i], flags=re.S)
        partes[i] = re.sub(r"(?<!!)\[\[(?:[^\]|]*\|)?([^\]|]+)\]\]", r"\1", partes[i])
    a["idioma"] = idioma(" ".join(partes[::2]))
    md = matematica("".join(partes))
    try:
        md = re.sub(r"!\[\[([^\]|]+)(?:\|([^\]]*))?\]\]", lambda m: figura(m[1].strip(), m[2] or ""), md)
    except Erro as e:
        raise Erro(f'no artigo "{a["titulo"]}", {e}') from None
    # Os títulos do texto começam em h2, porque o h1 é o título da página.
    partes = re.split(r"(^```.*?^```[^\S\n]*$)", md, flags=re.S | re.M)
    niveis = sorted({len(x) for p in partes[::2] for x in re.findall(r"^(#{1,6}) ", p, flags=re.M)})
    for i in range(0, len(partes), 2):
        partes[i] = re.sub(r"^(#{1,6}) ", lambda m: "#" * min(6, niveis.index(len(m[1])) + 2) + " ", partes[i], flags=re.M)
    data = datetime.date.fromisoformat(a["data"])
    extra = {"area": area, "idioma": a["idioma"], "quando": f"{MESES[data.month - 1]} {data.year}"}
    linhas = [f"{k} = {json.dumps(v, ensure_ascii=False)}" for k, v in (("title", a["titulo"]), ("date", a["data"]))]
    linhas += ["[extra]"] + [f"{k} = {json.dumps(v, ensure_ascii=False)}" for k, v in extra.items()]
    return "+++\n" + "\n".join(linhas) + "\n+++\n" + "".join(partes)


def desenho(areas, artigos):
    """A árvore do site, só com nomes e ordem."""
    return ([(a["nome"], [(m["nome"], [x["slug"] for x in m["apostilas"]]) for m in a["materias"]]) for a in areas],
            [(a["nome"], [x["slug"] for x in a["artigos"]]) for a in artigos])


def comparar(areas, artigos):
    d = json.loads(DADOS.read_text(encoding="utf-8")) if DADOS.exists() else {"areas": []}
    velhos = d.get("artigos", [])
    antes = {a["slug"]: a for m in todas(d["areas"]) for a in m["apostilas"]}
    antes_art = {a["slug"]: a for x in velhos for a in x["artigos"]}
    # Artigo sem data na nota fica com o dia em que foi publicado pela primeira vez.
    for x in artigos:
        for a in x["artigos"]:
            a["data"] = a["data"] or antes_art.get(a["slug"], {}).get("data") or datetime.date.today().isoformat()

    def diferenca(tipo, agora, antes, campos):
        r = [(f"{tipo}, entrou", a["titulo"]) for s, a in agora.items() if s not in antes]
        r += [(f"{tipo}, mudou", a["titulo"]) for s, a in agora.items()
              if s in antes and any(a[k] != antes[s].get(k) for k in campos)]
        return r + [(f"{tipo}, saiu", a["titulo"]) for s, a in antes.items() if s not in agora]

    r = diferenca("apostila", {a["slug"]: a for m in todas(areas) for a in m["apostilas"]}, antes, ("hash", "titulo", "descricao", "origem"))
    r += diferenca("artigo", {a["slug"]: a for x in artigos for a in x["artigos"]}, antes_art, ("hash", "titulo", "data", "origem"))
    if not r and desenho(d["areas"], velhos) != desenho(areas, artigos):
        r.append(("reorganizado", "a ordem ou a divisão do site"))
    return r, antes


def montar(areas, artigos, antes):
    materias = todas(areas)
    PDFS.mkdir(parents=True, exist_ok=True)
    for m in materias:
        for a in m["apostilas"]:
            destino, velho = PDFS / f"{a['slug']}.pdf", antes.get(a["slug"], {})
            origem = validar(a["origem"])
            if not destino.exists() or velho.get("hash") != a["hash"]:
                if origem.suffix.lower() == ".tex":
                    print(f"  gerando o PDF de {a['titulo']}")
                    compilar(origem, destino)
                else:
                    shutil.copyfile(origem, destino)
            try:
                a["paginas"], a["capitulos"] = ler_pdf(destino)
            except Exception as e:
                destino.unlink(missing_ok=True)
                raise Erro(f"não consegui ler o PDF de {a['titulo']}. O arquivo pode estar corrompido ({e})") from e
    usados = {f"{a['slug']}.pdf" for m in materias for a in m["apostilas"]}
    for f in PDFS.glob("*.pdf"):
        if f.name not in usados:
            f.unlink()
    prontos = {f"{a['slug']}.md": ler_artigo(a, x["nome"]) for x in artigos for a in x["artigos"]}
    for f in GERADOS.glob("*.md"):
        if f.name != "_index.md" and f.name not in prontos:
            f.unlink()
    for nome, texto in prontos.items():
        (GERADOS / nome).write_text(texto, encoding="utf-8", newline="\n")
    gravar(areas, artigos)
    r = subprocess.run([zola(), "build"], cwd=RAIZ, capture_output=True, encoding="utf-8", errors="replace")
    if r.returncode:
        raise Erro("o Zola falhou:\n" + r.stdout + r.stderr)


def gravar(areas, artigos):
    DADOS.parent.mkdir(exist_ok=True)
    DADOS.write_text(json.dumps({"areas": areas, "artigos": artigos}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")


def zola():
    z = shutil.which("zola") or str(Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft/WinGet/Links/zola.exe")
    if not Path(z).exists():
        raise Erro("Zola não encontrado. Instale com: winget install getzola.zola")
    return z


def git(*a, ok=True):
    r = subprocess.run(["git", *a], cwd=RAIZ, capture_output=True, encoding="utf-8", errors="replace")
    if ok and r.returncode:
        raise Erro(f"git {a[0]} falhou:\n{r.stderr.strip()}")
    return r.stdout.strip()


def main():
    for s in (sys.stdout, sys.stderr):
        s.reconfigure(encoding="utf-8")
    modo = sys.argv[1] if len(sys.argv) > 1 else ""
    if modo not in ("", "--ver", "--montar"):
        print(__doc__)
        return 2
    areas, artigos = ler_nota()
    mudancas, antes = comparar(areas, artigos)
    print("Aulas")
    for area in areas:
        print(f"  {area['nome']}" + ("" if area["materias"] else "  (sem apostilas)"))
        for m in area["materias"]:
            print(f"    {m['nome']}")
            for a in m["apostilas"]:
                print(f"      {a['titulo']}  <-  {a['origem']}")
    print("\nArtigos")
    for x in artigos:
        print(f"  {x['nome']}" + ("" if x["artigos"] else "  (sem artigos)"))
        for a in x["artigos"]:
            print(f"    {a['titulo']}  <-  {a['origem']}")
    print("\nO que mudou:" if mudancas else "\nNada mudou na nota nem nos arquivos.")
    for tipo, t in mudancas:
        print(f"  {tipo}: {t}")

    if not modo:
        ramo = git("branch", "--show-current")
        if ramo != RAMO:
            raise Erro(f'você está no ramo "{ramo}", e só o "{RAMO}" publica. Nada foi enviado.')
        soltos = git("status", "--porcelain", "--", "templates", "static", "content", "zola.toml", "public", "data")
        if soltos:
            print("\nOutras mudanças no site:\n" + soltos)
        elif not mudancas:
            print("Nada para publicar.")
            return 0
        if input("\nPublicar para os alunos? [s/N] ").strip().lower() not in ("s", "sim"):
            print("Nada foi publicado.")
            return 0

    # O modelo lê data/apostilas.json, então ele precisa existir antes do Zola rodar.
    anterior = DADOS.read_bytes() if DADOS.exists() else None
    try:
        montar(areas, artigos, antes)
    except BaseException:
        if anterior is None:
            DADOS.unlink(missing_ok=True)
        else:
            DADOS.write_bytes(anterior)
        raise
    print("\nSite montado em", RAIZ / "public")
    if modo == "--ver":
        subprocess.run([zola(), "serve", "--open"], cwd=RAIZ)
    if modo:
        return 0
    caminhos = ["templates", "static", "content", "zola.toml", "public", "data"]
    git("add", "--", *caminhos)
    git("commit", "-m", "Atualiza o site", "--", *caminhos)
    git("push", "origin", RAMO)
    print("Enviado. A Vercel atualiza o site em seguida.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Erro as e:
        print(f"\nParei: {e}", file=sys.stderr)
        sys.exit(1)
