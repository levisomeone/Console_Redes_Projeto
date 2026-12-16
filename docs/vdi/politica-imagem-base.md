# Política da Imagem-Base e Instâncias VDI (`vdi-base-linux`)

- **Imagem-base:** `vdi-base-linux` (Debian 13 + XFCE + `xrdp`), snapshot de referência `base-vdi-pronta`.
- **Proteção da base:** permanece desligada (`poweroff`) e não sofre alterações diretas de sessões de alunos/usuários; atualizações de imagem geram nova versão/snapshot apenas para **futuras** instâncias.
- **Identidade na 1ª inicialização:**
  - `machine-id`: regenerado automaticamente via `systemd-machine-id-setup` se estiver vazio/zerado.
  - Chaves SSH do host: geradas na primeira inicialização se não existirem (`/etc/ssh/ssh_host_*`).
  - `hostname`: definido de forma única conforme o nome da instância provisionada (ex.: `vdi-pool-01`).
  - Credenciais: cada instância/sessão usa credenciais próprias de laboratório (sem segredos ou dados pessoais gravados na base).
- **Persistência e dados do usuário:**
  - **Modelo:** instâncias **descartáveis** por padrão (ao excluir a VM, o disco do clone é removido e os recursos voltam ao pool).
  - **Destino dos dados:** durante a vida da instância, arquivos ficam em `/home/<usuario>` e **não são apagados no logout** ou reinício da sessão; se o usuário precisar guardar algo importante fora da sessão descartável, deve salvar em pasta/compartilhamento externo definido pelo laboratório antes da exclusão da VM.
