# /// script
# requires-python = ">=3.11"
# dependencies = ["pypdf>=5", "latex2mathml>=3.77"]
# ///
"""Monta o site a partir da nota UNILAVRAS/Site.md do Obsidian e publica.

  publicar            mostra o que mudou, pede confirmação e publica
  publicar --ver      monta e abre o site só neste computador
  publicar --montar   só monta, sem abrir e sem publicar
"""
import hashlib
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unicodedata
from pathlib import Path

RAIZ = Path(__file__).resolve().parent
VAULT = Path(os.environ.get("SITE_VAULT", "C:/DEV/Ultrabrain")).resolve()
PERMITIDA = VAULT / "UNILAVRAS"
NOTA = PERMITIDA / "Site.md"
DADOS = RAIZ / "data" / "apostilas.json"
PDFS = RAIZ / "static" / "pdf"
FONTES = RAIZ / "artigos"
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


def validar(alvo):
    """Devolve o caminho do arquivo, ou recusa se ele não puder ir ao ar."""
    p = (VAULT / alvo).resolve()
    if not p.is_relative_to(PERMITIDA):
        raise Erro(f"fora da pasta UNILAVRAS: {alvo}")
    rel = p.relative_to(PERMITIDA)
    for parte in rel.parts:
        for b in BLOQUEADOS:
            if b in sem_acento(parte):
                raise Erro(f'bloqueado, porque "{parte}" contém "{b}": {alvo}')
    if p.suffix.lower() not in (".pdf", ".tex"):
        raise Erro(f"só PDF ou .tex podem ser publicados: {alvo}")
    if not p.is_file():
        raise Erro(f"arquivo não encontrado: {alvo}")
    if p.stat().st_size > LIMITE_MB * 1024 * 1024:
        raise Erro(f"arquivo maior que {LIMITE_MB} MB: {alvo}")
    return p


def ler_nota():
    if not NOTA.is_file():
        raise Erro(f"não achei a nota {NOTA}")
    areas, materias, erros, vistos, ids = [], [], [], set(), set()
    for n, linha in enumerate(NOTA.read_text(encoding="utf-8").splitlines(), 1):
        if m := re.match(r"(##|###)\s+(.+)", linha):
            nome, s = m[2].strip(), slug(m[2])
            if s in ids:
                erros.append(f'linha {n}: nome repetido, "{nome}"')
            ids.add(s)
            if m[1] == "##":
                materias = []
                areas.append({"nome": nome, "id": s, "materias": materias})
            elif not areas:
                erros.append(f'linha {n}: a matéria "{nome}" precisa ficar abaixo de uma área, com ##')
            else:
                materias.append({"nome": nome, "id": s, "apostilas": []})
        elif re.match(r"\s*[-*]\s", linha):
            m = re.match(r"\s*[-*]\s+\[\[([^\]|]+)\|([^\]]+)\]\]\s*(.*)", linha)
            if not m or not materias:
                erros.append(f"linha {n}: use - [[caminho do arquivo|Título]] descrição, abaixo de uma matéria")
                continue
            try:
                p = validar(m[1].strip())
            except Erro as e:
                erros.append(f"linha {n}: {e}")
                continue
            s = slug(m[2])
            if s in vistos:
                erros.append(f'linha {n}: título repetido, "{m[2]}"')
            vistos.add(s)
            materias[-1]["apostilas"].append(
                {"titulo": m[2].strip(), "descricao": m[3].strip(), "slug": s,
                 "origem": p.relative_to(VAULT).as_posix(), "hash": sha(p.read_bytes())})
    if erros:
        raise Erro("a nota Site.md tem problemas:\n  " + "\n  ".join(erros))
    for a in areas:
        a["materias"] = [m for m in a["materias"] if m["apostilas"]]
    if not any(a["materias"] for a in areas):
        raise Erro("a nota Site.md não lista nenhuma apostila")
    return areas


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


def figura(nome, legenda, aviso):
    """Desenhos em SVG ficam em artigos/figuras e entram direto na página."""
    f = FONTES / "figuras" / Path(nome).name
    if f.suffix != ".svg" or not f.is_file():
        print(f"  aviso: figura não encontrada, {nome}")
        return f'\n\n<p class="falta">{aviso}</p>\n\n'
    svg = " ".join(f.read_text(encoding="utf-8").split())
    fim = f"<figcaption>{html.escape(legenda)}</figcaption>" if legenda else ""
    return f'\n\n<figure class="fig"><div>{svg}</div>{fim}</figure>\n\n'


def areas_de_artigos():
    _, fm, _ = (GERADOS / "_index.md").read_text(encoding="utf-8").split("+++", 2)
    return tomllib.loads(fm)["extra"]["areas"]


def ler_artigo(f):
    _, fm, md = f.read_text(encoding="utf-8").split("+++", 2)
    d = tomllib.loads(fm)
    pt = d["idioma"] == "pt-BR"
    if d.get("area") not in areas_de_artigos():
        raise Erro(f"o artigo {f.name} precisa de uma area entre: " + ", ".join(areas_de_artigos()))
    aviso = "Figura indisponível" if pt else "Figure unavailable"
    md = matematica(md)
    md = re.sub(r"!\[\[([^\]|]+)(?:\|([^\]]*))?\]\]", lambda m: figura(m[1].strip(), m[2] or "", aviso), md)
    # Os títulos do texto começam em h2, porque o h1 é o título da página.
    partes = re.split(r"(^```.*?^```[^\S\n]*$)", md, flags=re.S | re.M)
    niveis = sorted({len(x) for p in partes[::2] for x in re.findall(r"^(#{1,6}) ", p, flags=re.M)})
    for i in range(0, len(partes), 2):
        partes[i] = re.sub(r"^(#{1,6}) ", lambda m: "#" * min(6, niveis.index(len(m[1])) + 2) + " ", partes[i], flags=re.M)
    data = d["data"]
    cab = {"title": d["titulo"], "date": str(data)}
    linhas = [f"{k} = {json.dumps(v, ensure_ascii=False)}" for k, v in cab.items()]
    linhas += ["[extra]", f'area = "{d["area"]}"', f'idioma = "{d["idioma"]}"', f'quando = "{MESES[data.month - 1]} {data.year}"']
    return "+++\n" + "\n".join(linhas) + "\n+++\n" + "".join(partes)


def desenho(areas):
    """A árvore do site, só com nomes e ordem."""
    return [(a["nome"], [(m["nome"], [x["slug"] for x in m["apostilas"]]) for m in a["materias"]]) for a in areas]


def comparar(areas):
    novas, antes, velhas = todas(areas), {}, None
    if DADOS.exists():
        d = json.loads(DADOS.read_text(encoding="utf-8"))
        velhas = d.get("areas")
        antes = {a["slug"]: a for m in d.get("materias") or todas(velhas) for a in m["apostilas"]}
    agora = {a["slug"]: a for m in novas for a in m["apostilas"]}
    r = [("nova", a["titulo"]) for s, a in agora.items() if s not in antes]
    r += [("atualizada", a["titulo"]) for s, a in agora.items()
          if s in antes and any(a[k] != antes[s].get(k) for k in ("hash", "titulo", "descricao", "origem"))]
    r += [("retirada", a["titulo"]) for s, a in antes.items() if s not in agora]
    if not r and (velhas is None or desenho(velhas) != desenho(areas)):
        r.append(("reorganizada", "a ordem ou a divisão das matérias"))
    return r, antes


def montar(areas, antes):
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
    prontos = {f.name: ler_artigo(f) for f in sorted(FONTES.glob("*.md"))}
    for f in GERADOS.glob("*.md"):
        if f.name != "_index.md" and f.name not in prontos:
            f.unlink()
    for nome, texto in prontos.items():
        (GERADOS / nome).write_text(texto, encoding="utf-8", newline="\n")
    gravar(areas)
    r = subprocess.run([zola(), "build"], cwd=RAIZ, capture_output=True, encoding="utf-8", errors="replace")
    if r.returncode:
        raise Erro("o Zola falhou:\n" + r.stdout + r.stderr)


def gravar(areas):
    DADOS.parent.mkdir(exist_ok=True)
    DADOS.write_text(json.dumps({"areas": areas}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")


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
    areas = ler_nota()
    mudancas, antes = comparar(areas)
    print("No site:")
    for area in areas:
        print(f"  {area['nome']}" + ("" if area["materias"] else "  (sem apostilas)"))
        for m in area["materias"]:
            print(f"    {m['nome']}")
            for a in m["apostilas"]:
                print(f"      {a['titulo']}  <-  {a['origem']}")
    print("\nMudanças nas apostilas:" if mudancas else "\nNenhuma mudança nas apostilas.")
    for tipo, t in mudancas:
        print(f"  {tipo}: {t}")

    if not modo:
        ramo = git("branch", "--show-current")
        if ramo != RAMO:
            raise Erro(f'você está no ramo "{ramo}", e só o "{RAMO}" publica. Nada foi enviado.')
        soltos = git("status", "--porcelain", "--", "artigos", "templates", "static", "content", "zola.toml", "public", "data")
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
        montar(areas, antes)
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
    caminhos = ["artigos", "templates", "static", "content", "zola.toml", "public", "data"]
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
