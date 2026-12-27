// Sem este arquivo, o site segue o tema do aparelho. Ele só acrescenta o botão e lembra a escolha.
(() => {
  const folha = document.getElementById("escuro"), aparelho = matchMedia("(prefers-color-scheme:dark)");
  const ler = () => { try { return localStorage.getItem("tema"); } catch { return null; } };
  const aplicar = t => { folha.media = t === "escuro" ? "all" : t === "claro" ? "not all" : aparelho.media; };
  aplicar(ler());
  document.documentElement.classList.add("js");
  addEventListener("click", e => {
    if (!e.target.closest(".tema")) return;
    const escuro = !matchMedia(folha.media).matches;
    const t = escuro === aparelho.matches ? null : escuro ? "escuro" : "claro";
    aplicar(t);
    try { t ? localStorage.setItem("tema", t) : localStorage.removeItem("tema"); } catch {}
  });
  addEventListener("storage", () => aplicar(ler()));
  addEventListener("pageshow", () => aplicar(ler()));
})();
