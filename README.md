# Site de aulas

Site estático com as apostilas e os artigos de Diego Viana Gomes, montado com [Zola](https://www.getzola.org/).

## Publicar

Tudo fica no Obsidian, na pasta `Site`. A nota `Site.md` lista o que vai ao ar, em `# Aulas` e `# Artigos`.

- Apostila, abaixo de uma matéria (`###`): `- [[Site/Aulas/Matéria/arquivo.pdf|Título]] Descrição curta`
- Artigo, abaixo de uma área (`##`): `- [[nome da nota|Título]] 21/08/2025`

O texto do artigo é uma nota comum em `Site/Artigos`, e as figuras em SVG ficam em `Site/Artigos/figuras`.
O título e a data são opcionais. Sem eles, valem o nome da nota e o dia da publicação.

Rode `.\publicar.cmd --ver` para conferir no seu computador e `.\publicar.cmd` para publicar.

O comando recusa arquivos fora da pasta `Site`, apostilas que não sejam PDF ou `.tex`, artigos fora de `Site/Artigos` e qualquer caminho
com entregas, trabalhos, avaliações, e-mails ou bancas no nome. Propriedades e comentários `%%` das notas não vão ao ar.

## Pastas

- `templates/` e `static/estilo.css` aparência
- `content/contato.md` endereços da página Contato
- `public/` site pronto, que a Vercel serve sem montar nada

Requisitos: `uv`, `zola` e, para apostilas em `.tex`, `xelatex`.
