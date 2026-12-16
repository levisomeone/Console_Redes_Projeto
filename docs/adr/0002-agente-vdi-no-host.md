# ADR 0002 — `VBoxManage` só no host, por um agente de linha de comando com lista de proteção

**Status:** aceita · **Data:** 16/12/2026

## Contexto

As instâncias VDI são VMs do VirtualBox, que roda no host Windows. O servidor Debian é uma dessas VMs e não tem acesso ao `VBoxManage`. Um comando errado (`unregistervm --delete` na VM errada) apaga o servidor ou a imagem-base.

## Decisão

Toda operação sobre o VirtualBox passa por `infra/windows/vdi_agent.py`, executado **à mão pelo operador** no host. O agente:

- aceita só nomes `vdi-pool-[a-zA-Z0-9_-]{1,32}`;
- recusa VMs protegidas (`vdi-base-linux`, `Debianuse`, `Ubuntuuser`, `vdi-clone-01`);
- aceita só os perfis `1vcpu-2gb` e `2vcpu-4gb`;
- exige o UUID para excluir e recusa alterar o hardware com a VM ligada;
- aplica tempo limite em cada chamada ao `VBoxManage`.

O painel (`vdi-backend`) não chama o agente. Ele decide **se** a VM pode existir (cota, capacidade, dono) e qual é o nome dela. O operador cria a VM com esse nome. Depois, a ação **Reconciliar** alinha o estado registrado com as VMs ligadas.

## Consequências

- **Sem acesso ao host.** O servidor não guarda credenciais do Windows nem fala com o hipervisor.
- **Regras auditáveis.** As proteções ficam num único arquivo, fácil de conferir.
- **Nada exposto na rede.** O agente não abre porta.
- **Custo: passo manual.** O estado do painel e o do VirtualBox podem divergir até a reconciliação.
- **Custo: transições sem botão.** `provisioning → starting → ready` existem no `provisioner.py`, mas a página ainda não as chama ([operacao.md, 4.3](../operacao.md#43-labs-vdi)).

## Alternativas consideradas

- **Agente HTTP no host chamado pelo backend** (rede host-only `192.168.56.1`). Automatiza o fluxo, mas exige token, regra de firewall no Windows e tratamento de falhas de rede. É a evolução natural, reaproveitando as mesmas validações.
- **SSH do Debian para o Windows.** Exigiria servidor OpenSSH e credenciais do host guardadas no servidor.
- **API web do VirtualBox (`vboxwebsrv`).** Expõe o hipervisor inteiro, sem as restrições acima.
