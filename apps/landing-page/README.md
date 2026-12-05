# Landing page SmartBird

A página apresenta o protótipo e encaminha o visitante ao painel publicado. Sirva esta pasta por HTTP. Por exemplo, a partir da raiz do repositório, execute `python -m http.server 8001 --directory apps/landing-page` e abra `http://localhost:8001/`.

Mantenha HTML, CSS, JavaScript e imagens juntos ao publicar. Na Vercel, configure a raiz do projeto da landing como `apps/landing-page`. No preview, confira a imagem do canário, a navegação e os links **Abrir painel** e **Acessar o painel**. As três fontes locais declaradas em `landing.css` estão ausentes no acervo do protótipo e o navegador usa as fontes alternativas.

O painel é publicado separadamente. Para conferir a integração depois de alterar um link público, abra o destino no preview da landing e verifique se chega ao login do painel. Consulte a [visão do sistema web](../../docs/sistema-web.md) e o [README do painel](../web/README.md).
