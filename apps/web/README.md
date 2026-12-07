# Painel SmartBird

Abra `index.html` por um servidor HTTP estático com raiz em `apps/web`. Em uma máquina com Python, execute `python -m http.server 8000 --directory apps/web` na raiz do repositório e acesse `http://localhost:8000/`. O painel carrega Paho MQTT e Font Awesome por CDN.

Para testar a interface, use o simulador no painel de diagnóstico. Para um teste integrado, selecione o equipamento e conecte-se ao broker via WSS com uma conta autorizada. Consulte o [protocolo](../../docs/protocolo-comunicacao.md) para conferir comandos, ACKs, respostas e telemetria. Em computadores compartilhados, deixe desmarcada a opção de lembrar o acesso.

Na Vercel, a raiz do projeto do painel é `apps/web`. A publicação serve os arquivos estáticos do diretório. Confira a página, os recursos e a conexão WSS no preview antes de promover o deploy.

O [guia do sistema web](../../docs/sistema-web.md) descreve o estado da sessão, o que é gravado por cada botão de configuração e como interpretar uma confirmação incompleta. O [manual do usuário](../../docs/manual-usuario.md) orienta a operação do equipamento.
