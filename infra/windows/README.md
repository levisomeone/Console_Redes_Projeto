# infra/windows — agente VDI do host

O `VBoxManage` só existe no host físico (Windows + VirtualBox); as VMs não conseguem chamá-lo. Por isso as operações sobre as instâncias VDI são feitas com `vdi_agent.py`, que o operador roda no Windows. O agente não abre porta e não é chamado pelo painel. Motivos: [ADR 0002](../../docs/adr/0002-agente-vdi-no-host.md).

## Requisitos

- Windows 10/11 com VirtualBox 7.2 (testado com 7.2.20) em `C:\Program Files\Oracle\VirtualBox`
- Python 3.12 ou superior (só biblioteca padrão, sem `pip install`)
- VM `vdi-base-linux` com o snapshot `base-vdi-pronta`

## Comandos

```powershell
cd infra\windows
python vdi_agent.py list                                  # instâncias do pool (nome, UUID, estado, RAM, CPUs)
python vdi_agent.py clone vdi-pool-op-1234abcd            # clone vinculado do snapshot base
python vdi_agent.py clone vdi-pool-op-1234abcd --full     # clone completo (disco próprio)
python vdi_agent.py configure vdi-pool-op-1234abcd 1vcpu-2gb   # perfil (VM desligada)
python vdi_agent.py start vdi-pool-op-1234abcd            # headless; --gui para abrir janela
python vdi_agent.py status vdi-pool-op-1234abcd
python vdi_agent.py stop vdi-pool-op-1234abcd
python vdi_agent.py delete vdi-pool-op-1234abcd --uuid <uuid>   # exclui só se o UUID conferir
```

Use o nome que o painel mostrou ao **Preparar** (`vdi-pool-<operation_id>`). O passo a passo completo, com a reconciliação no painel, está em [docs/operacao.md, 4.3](../../docs/operacao.md#43-labs-vdi).

## Proteções implementadas

| Proteção | Como funciona |
|---|---|
| VMs protegidas | `vdi-base-linux`, `Debianuse`, `Ubuntuuser` e `vdi-clone-01` nunca são alteradas nem excluídas |
| Nome validado | só aceita `vdi-pool-` + 1 a 32 caracteres `[a-zA-Z0-9_-]` |
| Perfis fechados | só `1vcpu-2gb` (1 vCPU, 2048 MB) e `2vcpu-4gb` (2 vCPU, 4096 MB), os mesmos do `vdi-backend` |
| Exclusão segura | `--uuid` confere o UUID antes de `unregistervm --delete` |
| Alteração de hardware | recusada com a VM ligada |
| Tempo limite | cada chamada ao `VBoxManage` tem timeout (15 a 60 s) |

## Ponto de atenção: rede dos clones

Clones vinculados herdam a configuração gravada **no snapshot**. Em 16/12/2026, `vdi-pool-01` e `vdi-clone-01` estavam na rede interna `intnet`, não na `lab` do servidor, e por isso não recebiam DHCP do Kea.

- **Corrigir as existentes:** rode `infra\virtualbox\configurar_vms.ps1 -Aplicar` com as VMs desligadas.
- **Novos clones:** depois do `clone`, rode `VBoxManage modifyvm <vm> --intnet2 lab`. A solução definitiva é refazer o snapshot da base com a placa 2 em `lab`.
