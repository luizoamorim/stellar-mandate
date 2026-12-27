# TASK-005 R3: manifestos traduzidos pelo mapa de sanitização

São cópias dos manifestos históricos fixados, com o SHA-256 original de cada arquivo sanitizado na R3
trocado pelo SHA-256 sanitizado do mapa (`integration-tests/expected/sanitization-r3.map`). Os
manifestos históricos continuam inalterados. Estes servem para `shasum -a 256 -c` direto:

| Arquivo | Origem | Conferir em | Linhas | Pelo mapa |
|---|---|---|---:|---:|
| `preserved-task-005.r3.sha256` | `integration-tests/expected/preserved-task-005.sha256` | raiz do repositório | 76 | 1 |
| `task-002-preserved.r3.sha256` | lista embutida em `scripts/reproduce-task-002.sh` | raiz do repositório | 32 | 4 |
| `reference-task-002-native-MANIFEST.r3.sha256` | `reference/task-002-native/MANIFEST.sha256` | `reference/task-002-native/` | 19 | 1 |
| `reviewed-tree.r3.sha256` | `evidence/task-002-remediation/reviewed-tree.sha256` | árvore da Fase 2 reconstruída por `reproduce-task-002.sh` | 41 | 4 |

Os scripts geram as mesmas cópias em cada execução (`*.r3.sha256` ao lado de cada `.check`).
