# ADR 0001 — Três módulos, um processo: `vdi-backend` e `vdi-drift-service` como bibliotecas do Django

**Status:** aceita (registra a arquitetura em uso) · **Data:** 16/12/2026

## Contexto

Além das abas de serviços (DNS, DHCP, FTP, e-mail, SSH, logs), o console ganhou duas áreas com regras próprias:

- **Labs (VDI):** admissão com cota, capacidade, idempotência e auditoria;
- **Integridade:** baseline de hashes, detecção de drift e pacotes de evidência.

Essa lógica precisa poder ser testada e evoluída separada das views. O ambiente, porém, é uma única VM com 2 GB de RAM, operada por uma pessoa.

## Decisão

Separar o código em três pastas e manter **um único processo**:

- `meu_projeto_django`: interface, autenticação, perfis e integrações com o sistema;
- `vdi-backend`: `admission.py` e `provisioner.py`, só com biblioteca padrão e banco próprio `vdi_lab.db`;
- `vdi-drift-service`: `drift_core.py` e `drift_service.py`, só com biblioteca padrão, banco próprio `drift.db` e pasta `evidence/`.

O Django importa os dois módulos acrescentando as pastas ao `sys.path` (`VDI_BACKEND_DIR` e `VDI_DRIFT_DIR` no `.env`).

## Consequências

- **Um só venv e um só programa** para subir (`runserver`). Não há portas internas, tokens entre serviços nem ordem de subida entre processos.
- **Módulos independentes do Django.** Dá para testá-los e usá-los pela linha de comando (`python drift_core.py` cria a baseline; `init_db.py` cria o banco).
- **Bancos separados.** Cada módulo tem o seu SQLite: apagar um não afeta os outros.
- **Custo: uma falha derruba tudo.** Um erro não tratado num módulo afeta o processo do painel, e não existe execução em segundo plano: a verificação de drift só roda quando alguém clica.
- **Custo: imports frágeis.** Dependem de caminho no `sys.path`; um caminho errado vira `ModuleNotFoundError` na aba.

## Alternativas consideradas

- **Três serviços HTTP com systemd** (API local para VDI e drift). Isola falhas e permite verificação periódica. Em troca, traz portas, tokens, três `.env` e ordem de subida, um peso desproporcional para uma VM de laboratório.
- **Apps Django** (`python manage.py startapp`). Seria o caminho mais idiomático, mas prenderia a lógica ao Django e aos models. Fica como evolução se os módulos passarem a usar o ORM.
- **Fila de tarefas (Celery + Redis).** Resolve operações longas e periódicas, mas é pesado demais para o ambiente.
