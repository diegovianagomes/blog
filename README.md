# Site de aulas

Site estático com as apostilas e os artigos de Diego Viana Gomes, montado com [Zola](https://www.getzola.org/).

## Publicar uma apostila

1. No Obsidian, abra a nota `UNILAVRAS/Site.md` e acrescente uma linha na matéria (`##` é a área, `###` é a matéria):
   `- [[UNILAVRAS/Pasta/arquivo.pdf|Título]] Descrição curta`
2. Nesta pasta, rode `.\publicar.cmd --ver` para conferir o site no seu computador.
3. Rode `.\publicar.cmd`, confira a lista e responda `s`.

Só vai ao ar o que está na nota. O comando recusa arquivos fora de `UNILAVRAS`, arquivos que não sejam PDF ou `.tex`
e qualquer caminho com entregas, trabalhos, avaliações, e-mails ou bancas no nome.

## Escrever um artigo

Crie um arquivo em `artigos/`, seguindo o cabeçalho dos que já existem. As áreas ficam em `content/artigos/_index.md`,
e as figuras em SVG ficam em `artigos/figuras/`, chamadas no texto com `![[nome.svg|Legenda]]`. Fórmulas entre `$` funcionam.

## Pastas

- `artigos/` textos dos artigos
- `templates/` e `static/estilo.css` aparência
- `content/contato.md` endereços da página Contato
- `public/` site pronto, que a Vercel serve sem montar nada

Requisitos: `uv`, `zola` e, para apostilas em `.tex`, `xelatex`.
