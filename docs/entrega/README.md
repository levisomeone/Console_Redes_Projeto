# Entrega final

| Item | Valor |
|---|---|
| Documento | [relatorio-final-console-redes.pdf](relatorio-final-console-redes.pdf) |
| Título | Relatório Final — Console Integrado de Serviços de Rede |
| Autor | Pedro Levi Pereira da Silva (IFCE, Engenharia de Software S4) |
| Disciplina | Redes de Computadores II / Administração de Servidores |
| Data | 09/12/2026 · 88 páginas |
| SHA-256 | `01709739cca4fdc1167434ff374dabd3c94b077f997efd8ca1edb63d37fc16b3` |

Conferir a integridade: `sha256sum relatorio-final-console-redes.pdf` (Linux) ou
`Get-FileHash relatorio-final-console-redes.pdf` (PowerShell).

## Apresentação

| Item | Valor |
|---|---|
| Documento | [apresentacao-console-redes.pdf](apresentacao-console-redes.pdf) |
| Conteúdo | 4 slides: evolução do projeto, tecnologia, rede (topologia, DNS e DHCP), VDI e Integridade & Drift |
| SHA-256 | `b67ebaaa308bc18575cbddd120f7c1401823046b6e5e696bf9c84009798222b9` |

## Versão de avaliação

| Item | Valor |
|---|---|
| Repositório | https://github.com/levisomeone/Console_Redes_Projeto |
| Tag | [`v1.0`](https://github.com/levisomeone/Console_Redes_Projeto/tree/v1.0): o commit apresentado (o hash aparece na página da tag ou com `git rev-parse v1.0^{commit}`) |

Para baixar exatamente essa versão: `git clone --branch v1.0 https://github.com/levisomeone/Console_Redes_Projeto`.

## Onde cada seção do relatório está no repositório

| Seção do relatório | No repositório |
|---|---|
| 2–3. Etapas 1 e 2 (rede, Apache, FTP, correio) | [infra/rede/](../../infra/rede/), [infra/servicos/](../../infra/servicos/), [infraestrutura.md](../infraestrutura.md) |
| 4. Etapa 3 (console Django) | [meu_projeto_django/](../../meu_projeto_django/), [arquitetura.md](../arquitetura.md) |
| 5.1–5.2 DNS (BIND 9) e DHCP (Kea) | [infra/bind9/](../../infra/bind9/), [infra/kea/](../../infra/kea/), `dns_manager/`, `dhcp_manager/` |
| 5.3 VDI | [vdi-backend/](../../vdi-backend/), [infra/windows/](../../infra/windows/), [docs/vdi/](../vdi/) |
| 5.4 Integridade, Drift e Evidências | [vdi-drift-service/](../../vdi-drift-service/) |
| 6. Arquitetura final | [arquitetura.md](../arquitetura.md) |
| 7. Implementação e procedimento | [README.md](../../README.md), [infra/setup_servidor.sh](../../infra/setup_servidor.sh), [operacao.md](../operacao.md) |
| 8. Testes (T-REDE … T-VDI-02) | [rastreabilidade.md](../rastreabilidade.md), [evidencias/](../evidencias/) |

## O que mudou depois do relatório (09/12 → 16/12/2026)

Mudanças feitas só na cópia do GitHub; o servidor do laboratório continua como estava na entrega.

- Senhas e `SECRET_KEY` saíram do código e passaram para o `.env` (modelo em `.env.example`); os botões de login rápido foram removidos.
- Parâmetros com os nomes da seção 7 do relatório: `MAIL_USER`/`MAIL_PASS` e `FTP_HOST=192.168.100.10` (pendência citada na seção 11).
- Aba SSH: o hostname passa por expressão regular e a senha do sudo não vai mais na linha de comando.
- Views duplicadas removidas (`login_personalizado_view`, `logs_tecnicos_view`); Leitor barrado em `/logs/` e nas APIs de log.
- `/labs/` e `/integridade/` exigem login e perfil Administrador no backend.
- `kea-dhcp4 -t` passa a rodar como o usuário da aplicação no grupo `_kea`, porque o AppArmor barra o teste com sudo.
- (17/12) Chave do servidor SSH conferida, perfis por grupo do Django, arquivos candidatos de DNS/DHCP numa pasta privada em vez do `/tmp`, restauração do DHCP validada, cookies `SameSite`/`Secure` e o roteiro das seis verificações do VDI em `vdi-backend/tests/`.

Diferenças conhecidas entre o texto do relatório e o ambiente: [operacao.md, seção 8](../operacao.md#8-diferenças-entre-o-servidor-e-o-repositório).
