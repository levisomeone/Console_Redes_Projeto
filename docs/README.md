# Documentação do Console Redes

| Documento | Para quem | Conteúdo |
|---|---|---|
| [arquitetura.md](arquitetura.md) | quem vai entender ou alterar o código | componentes, módulos, integrações com o sistema, dados, fluxos (DNS, DHCP, VDI, integridade), fronteiras de confiança |
| [infraestrutura.md](infraestrutura.md) | quem vai montar ou recriar o ambiente | host, VMs, redes do VirtualBox, endereçamento, nomes DNS, serviços do Debian, portas, privilégios, achados da revisão |
| [operacao.md](operacao.md) | quem opera o ambiente | subir e parar, logs, rotinas por aba, diagnóstico, backup e restauração, pontos de segurança, diferenças servidor × repositório |
| [rastreabilidade.md](rastreabilidade.md) | professor e avaliação | matriz requisito → implementação → verificação; onde cada evento fica gravado; configuração e versão |
| [adr/](adr/) | quem quer saber *por quê* | decisões de arquitetura com alternativas |
| [vdi/](vdi/) | operação do VDI | política e registro da imagem-base |
| [evidencias/](evidencias/README.md) | avaliação | saídas de teste e capturas, por requisito |
| [entrega/](entrega/README.md) | avaliação | documento final entregue |

## Decisões de arquitetura (ADR)

| Nº | Título |
|---|---|
| [0001](adr/0001-tres-modulos.md) | Três módulos, um processo: `vdi-backend` e `vdi-drift-service` como bibliotecas do Django |
| [0002](adr/0002-agente-vdi-no-host.md) | `VBoxManage` só no host, por um agente de linha de comando com lista de proteção |
| [0003](adr/0003-privilegios-sudoers.md) | Privilégio mínimo: `sudo -n` com comandos e argumentos fixos |

## Convenções

- Os comandos dizem onde rodam: **servidor** (Debian, pelo terminal do VS Code Remote-SSH ou `ssh`) ou **Windows** (PowerShell).
- Endereços, portas e nomes seguem o plano de [infraestrutura.md](infraestrutura.md#4-plano-de-endereçamento). Os valores que mudam entre instalações vêm de `meu_projeto_django/.env`.
- Datas: DD/MM/AAAA no texto e AAAAMMDD em nomes de arquivo.
- Diagramas em Mermaid (o GitHub os desenha direto na página).

Relatório final da disciplina: [entrega/relatorio-final-console-redes.pdf](entrega/relatorio-final-console-redes.pdf) (detalhes em [entrega/README.md](entrega/README.md)).
