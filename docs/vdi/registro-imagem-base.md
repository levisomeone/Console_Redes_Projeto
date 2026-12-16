# Registo da Imagem-Base — Incremento 3

- **Nome da VM base:** `vdi-base-linux` (Debian 13 + XFCE + `xrdp`)
- **Versão / Snapshot de referência:** `base-vdi-pronta` (UUID `9d50d057-b3b4-4bef-b803-a6251cb2b8be`)
- **SHA-256 do disco base (`vdi-base-linux.vdi`):** `2C36DCE5DEE84E3876F5A1F573EBD114E4FAEACE18DAA7B56D738AE2E1F77B23`
- **Estado da base:** desligada (`poweroff`) e protegida contra alterações diretas de sessões
- **Identidade na 1.ª inicialização:** `/etc/machine-id` regenerado, chaves SSH próprias e `hostname` ajustado por instância (ex.: `vdi-pool-01`)
- **Política de persistência:** instâncias descartáveis por padrão; dados do utilizador ficam em `/home/<usuario>` durante a vida da instância (não são apagados no logout) e são removidos quando a instância é excluída
- **Regra de atualização:** novas versões da imagem-base aplicam-se apenas a **futuras** instâncias criadas a partir do novo snapshot
