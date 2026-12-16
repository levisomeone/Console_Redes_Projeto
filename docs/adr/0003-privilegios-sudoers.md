# ADR 0003 — Privilégio mínimo: `sudo -n` com comandos e argumentos fixos

**Status:** aceita · **Data:** 16/12/2026

## Contexto

O painel roda como usuário comum, mas precisa:

- gravar as zonas em `/etc/bind/` e o `/etc/kea/kea-dhcp4.conf`, que pertencem ao root;
- validar essas configurações e recarregar ou reiniciar os serviços;
- ler o `kea-dhcp4.conf`, as concessões e os logs.

Hoje convivem dois modelos no código:

- **DNS e DHCP** (`bind_service.py`, `kea_service.py`): `sudo -n`, sem senha, com o comando completo.
- **SSH e Logs** (`core/views.py`): SSH com senha no próprio servidor e `echo <senha> | sudo -S`.

## Decisão

O modelo oficial é o primeiro:

- **Escrita sempre por candidato.** O painel grava um arquivo candidato em `/tmp`, valida (`named-checkzone`, `kea-dhcp4 -t`) e instala no destino com `install -o root -g <grupo> -m <modo>`, que define dono e permissão de uma vez.
- **sudoers com comandos exatos.** `/etc/sudoers.d/console-redes` ([modelo](../../infra/sudoers/console-redes.example)) lista cada comando com caminho absoluto e argumentos fixos. O único curinga é o nome do backup usado na volta automática da zona DNS.
- **Backup antes de cada gravação.** Se a validação posterior falhar, o arquivo anterior volta sozinho.
- **Instalação validada.** O `setup_servidor.sh --sudoers` substitui os marcadores, valida com `visudo -cf` e só então instala.

As abas SSH e Logs devem migrar para esse modelo ([operacao.md, seção 7](../operacao.md#7-segurança-pontos-a-corrigir)).

## Consequências

- **Sem shell de root.** Uma falha no código do painel não dá shell de root: só os comandos listados rodam sem senha.
- **Registro automático.** O `sudo` registra cada comando executado (`journalctl _COMM=sudo`), o que alimenta a [rastreabilidade](../rastreabilidade.md).
- **Custo de manutenção.** Comando novo, ou comando com argumentos diferentes, exige alterar o modelo e reinstalar com `--sudoers`.
- **Caminhos exatos.** Os caminhos precisam corresponder à distribuição. As regras antigas do servidor apontavam `named-check*` para `/usr/sbin` (Debian 13 usa `/usr/bin`) e por isso a aba DNS parou de validar.
- **AppArmor.** Ele impede o root de ler o `kea-dhcp4.conf` durante o `kea-dhcp4 -t`; a validação do Kea precisa rodar como `_kea` ([infraestrutura.md, achado 7](../infraestrutura.md#9-achados-da-revisão)).

## Alternativas consideradas

- **Painel como root.** Simples, mas qualquer falha vira comprometimento total.
- **`NOPASSWD` com comandos sem argumentos ou com curingas** (`install`, `systemctl *`). É o que existia no servidor e equivale a root na prática.
- **ACL de grupo para gravar direto nos arquivos.** Dispensa o `install`, mas deixa o arquivo vivo editável sem validação prévia.
- **Script auxiliar único chamado via sudo**, que valida e aplica. É mais restritivo e fica como evolução se as operações crescerem.
