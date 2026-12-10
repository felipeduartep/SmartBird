# Painel SmartBird

Para testar localmente, execute `python -m http.server 8000 --bind 127.0.0.1 --directory apps/web` na raiz do repositório e acesse `http://localhost:8000/`. O painel serve o cliente Paho MQTT junto com seus arquivos e carrega Font Awesome por CDN.

## Acesso à gaiola

Em **Configurações avançadas**, informe o host, a porta WSS, o caminho MQTT e o ID da gaiola. Use a conta autorizada no broker selecionado. O navegador autentica via MQTT sobre WSS. O formulário permanece bloqueado enquanto o painel ou o cliente MQTT estiver indisponível.

**Lembrar configurações da gaiola neste dispositivo** grava somente o host, a porta, o caminho e o ID da gaiola na chave `smartbird.connection.v2`. O painel mantém usuário e senha em memória para a sessão e suas reconexões. Desmarcar a opção ou sair apaga a preferência. Ao carregar a atualização, cada navegador remove a chave antiga `smartbird.connection.v1` se o armazenamento estiver acessível. Se uma credencial foi salva em dispositivo compartilhado ou houver suspeita de exposição, peça ao responsável a rotação da senha no broker.

## Permissões no EMQX

Use contas distintas para operadores e equipamentos. Em cada broker, aplique negação por padrão e permita operações apenas para a identidade autenticada e o tópico exato de cada gaiola autorizada. Substitua `<deviceId>` em cada regra pelo ID atribuído à conta. [Autorização no EMQX Cloud](https://docs.emqx.com/en/cloud/latest/deployments/authz_overview.html)

| Identidade | Pode assinar | Pode publicar |
| --- | --- | --- |
| Consulta, se usada | `smartbird/<deviceId>/status` da gaiola autorizada | Nenhum tópico |
| Operador | `smartbird/<deviceId>/status` das gaiolas atribuídas | `smartbird/<deviceId>/comandos` das mesmas gaiolas |
| ESP de uma gaiola | `smartbird/<deviceId>/comandos` da própria gaiola | `smartbird/<deviceId>/status` da própria gaiola |

A conta de consulta pode receber o status publicado. O painel envia até as consultas, como `get_status`, ao tópico `comandos`. Permitir que a conta de consulta publique ali também lhe dá acesso a ações de escrita. [Protocolo de comunicação](../../docs/protocolo-comunicacao.md)

## Publicação e testes

Na Vercel, configure `apps/web` como raiz do projeto. No preview HTTPS, confirme o carregamento da página e dos recursos, a diretiva `form-action 'none'` e a conexão WSS. Para verificar assinatura, comandos, ACKs, respostas e permissões por gaiola, use um broker de homologação isolado do equipamento físico. O simulador em **Diagnóstico** permite testar a interface depois de entrar no painel.

O [guia do sistema web](../../docs/sistema-web.md) descreve o estado da sessão, o que é gravado por cada botão de configuração e como interpretar uma confirmação incompleta. O [manual do usuário](../../docs/manual-usuario.md) orienta a operação do equipamento.
