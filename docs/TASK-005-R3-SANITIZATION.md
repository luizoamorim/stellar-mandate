# TASK-005 R3: sanitização da versão distribuível

Estado: **aplicada** (26/12/2026), base `97a9c6a`, branch `feat/task-002-router-atomicity`. Decisão da coordenação: preparar uma versão sanitizada e distribuível do conjunto candidato, sem commit nem push.

Este documento não reproduz nenhum conteúdo removido. Ele registra:
- as categorias e os marcadores neutros usados;
- a correspondência entre cada original e sua versão sanitizada, por SHA-256;
- como a integridade das evidências históricas continua sendo verificada.

## 1. Preservação privada dos originais

Os 20 originais foram copiados, antes de qualquer alteração, para um diretório privado, `<diretório-privado>`:
- fica fora do repositório e de qualquer worktree versionada (nenhum `git rev-parse` encontra repositório nele ou acima dele);
- tem permissões `700` nos diretórios e `600` nos arquivos;
- **não é distribuído**.

| Conteúdo privado | Itens | SHA-256 |
|---|---:|---|
| `originals/<caminho no repositório>`: os 20 arquivos exatamente como estavam | 20 | `ORIGINALS.sha256` = `bbeae030b83fbb4528b3b44f61e379bfdf9e4d55d7da1c1b39601e40134f96b6` |
| `rules.json`: as 21 regras com os literais removidos | 1 | `188f13188fd9e33a63e3a7ae34dfb5c4101ceeb93258ff32d91d1a75c9e4c5fd` (também no cabeçalho do mapa) |
| `pre-r3-inputs/`: scripts, README e `task004-to-task005.diff` como estavam antes da R3. Não são conteúdo privado; ficam como registro do estado R1/R2. | 9 | `PRE-R3-INPUTS.sha256` = `08f7daaa566835081e8e44af6bc917684b9d57446e3fc4bc753be14ab3a162ff` |

O commit base `97a9c6a` foi varrido com as mesmas categorias: zero ocorrências. Nenhum dos 20 originais está no histórico Git, porque nunca foram commitados.

## 2. Regras e marcadores

As regras são substituições literais, aplicadas em ordem por `scripts/lib/sanitize_apply.py` (determinístico, sem outra mudança de bytes). Só o marcador de destino é público.

| Regra | Categoria | Marcador neutro | Ocorrências |
|---|---|---|---:|
| A1 | sessão local (diretório temporário da sessão) | `<scratch>` | 1 |
| A2 | caminho pessoal (raiz do repositório) | `<repo>` | 15 |
| A3 | caminho pessoal (diretório do usuário; reserva) | `<home>` | 0 |
| S1 | sessão local (menção ao diretório temporário) | "num diretório temporário" | 1 |
| N1–N4 | relatório privado (nomes de arquivo dos pareceres) | `<parecer:TASK-002-fase-2>`, `<parecer:TASK-002-004>`, `<parecer:TASK-004-R1-TASK-005>`, `<parecer:TASK-005-R1-final>` | 1, 1, 1, 2 |
| N5 | relatório privado (plano da TASK-004) | `<plano:TASK-004>` | 1 |
| P1–P3 | nome próprio de terceiro, autor do pedido original | "pedido original" | 2, 1, 1 |
| E1, E2 | metadado interno (rótulo do agente revisor, em inglês) | "independent review", "the independent reviewer" | 1, 2 |
| G1, G2 | metadado interno (rótulo do agente de infraestrutura) | "a infraestrutura (TASK-007)" | 1, 1 |
| G3 | metadado interno (rótulo do agente revisor) | "revisor independente" | 12 |
| G4 | metadado interno (rótulo do agente planejador) | "planejamento" | 1 |
| O1–O3 | organizações e projetos privados alheios ao Mandate | "outros projetos" | 1, 1, 2 |

Os SHA-256 dos pareceres e do plano continuam nos documentos: dão rastreabilidade sem expor conteúdo.

Ficam mantidos:
- a autoria e as licenças de terceiros (`web/OFL.txt`, crates do Cargo);
- os nomes públicos (Stellar, Soroban, OpenZeppelin, SDF);
- o branch, o commit base e os nomes de raiz de execução (`target/runs/<prefixo>-<UTC>-<pid>-<aleatório>`, relativos ao repositório).

## 3. Correspondência por arquivo

O mapa distribuível é `integration-tests/expected/sanitization-r3.map`, com SHA-256 original, SHA-256 sanitizado e caminho. A coluna "Fixado em" lista os manifestos que fixam o original e que os scripts conferem.

| Arquivo | Original | Sanitizado | Regras | Fixado em |
|---|---|---|---|---|
| `dist/mandate-interfaces/README.md` | `00a1f3d77239…` | `eaacfbc65cec…` | E1=1 | registro R1 `package-readmes.sha256` (não conferido) |
| `dist/mandate-interfaces/v1/README.md` | `00f8b71a7d56…` | `9e46818fbef3…` | E2=1 | idem |
| `docs/TASK-002-DESIGN-ADDENDUM.md` | `8b9812df3fa5…` | `c0065afb81ad…` | P1=1 P2=1 P3=1 G3=3 | lista preservada da TASK-002, árvore revisada (41) |
| `docs/TASK-002-DESIGN.md` | `e2eaec41b628…` | `1c0b7f94dbdd…` | A1=1 S1=1 G3=1 | idem |
| `docs/TASK-002-PHASE2-REPORT.md` | `b53c872315f5…` | `f46fc3dc2f17…` | G3=1 O1=1 | idem |
| `docs/TASK-002-REMEDIATION.md` | `4aa814d0ebe2…` | `4587f602a648…` | N1=1 G3=2 | — |
| `docs/TASK-002-SPIKE-REPORT.md` | `6ef4af146f96…` | `8cc67a7c2775…` | P1=1 G3=1 | lista preservada da TASK-002, árvore revisada (41) |
| `docs/TASK-004-IMPLEMENTATION.md` | `d03efb603e76…` | `4f514e0040a0…` | N5=1 G2=1 G3=1 G4=1 O2=1 | — |
| `docs/TASK-004-REMEDIATION.md` | `cfc3d52cf318…` | `5bbab1cc0d61…` | N2=1 | — |
| `docs/TASK-005-IMPLEMENTATION.md` | `162928420f88…` | `d4675d9b18df…` | G1=1 G3=2 O3=1 | — |
| `docs/TASK-005-INDEXER-REQUIREMENTS-FOR-TASK-007.md` | `f271af385487…` | `035ea13bb13d…` | G3=1 | — |
| `docs/TASK-005-R1-REMEDIATION.md` | `5ce5d88835d5…` | `f186c918a5fa…` | N3=1 N4=1 O3=1 | — |
| `docs/TASK-005-R2-COMMIT-CANDIDATE.md` | `e7265e70a2dc…` | `e2253e2acd8f…` | N4=1 | manifestos R2 (substituídos pela R3) |
| `evidence/task-004-r1/commands.txt` | `bcd2ed75f81d…` | `081acf4e84e7…` | A2=2 | — |
| `evidence/task-004/summary.txt` | `07082943b270…` | `64fe0f3b05bb…` | A2=2 | — |
| `evidence/task-005-r1/commands.txt` | `9744d44cfa57…` | `f8858bea6db6…` | A2=4 | — |
| `evidence/task-005-r1/task004-reconstructed/commands.txt` | `bdb8d5b5dc0d…` | `1bff25adf75d…` | A2=1 | — |
| `evidence/task-005-r1/task004-reconstructed/evidence/commands.txt` | `d0dab7348351…` | `af986cf83bf3…` | A2=2 | — |
| `evidence/task-005/commands.txt` | `5617a2a613b9…` | `598c93db6a2b…` | A2=4 | `preserved-task-005.sha256` (76) |
| `reference/task-002-native/README.md` | `6cbdd58c0a2f…` | `17c1b2ea6a09…` | E2=1 | `reference/task-002-native/MANIFEST.sha256` |

O conteúdo técnico não mudou: resultados, testes, contratos, ABI, Wasm, pacotes e dependências. As substituições atingem só texto de prosa e argumentos de comando registrados.

## 4. Integridade das evidências históricas

**Os manifestos históricos não foram reescritos.** Ficam byte a byte como revisados:
- `MANIFEST.sha256` da referência;
- a lista preservada embutida em `reproduce-task-002.sh`;
- `reviewed-tree.sha256`;
- `preserved-task-005.sha256`;
- os `preserved.expected` da Fase 2 e da remediação;
- os scripts históricos.

Os scripts passaram a conferi-los com `check_pinned` (`scripts/lib/evidence.sh`). É o mesmo `shasum -a 256 -c`, com uma única exceção: um arquivo sanitizado só é aceito com o SHA-256 sanitizado **exato** do mapa, e só onde o manifesto fixa o seu SHA-256 **original**. Qualquer outra divergência continua falhando.

| Verificação | Total | Pelo mapa |
|---|---:|---:|
| `reference/task-002-native/MANIFEST.sha256` | 19 | 1 |
| Lista preservada da TASK-002 (`reproduce-task-002.sh`) | 32 | 4 |
| Árvore revisada da Fase 2 (`reviewed-tree.sha256`) | 41 | 4 |
| `integration-tests/expected/preserved-task-005.sha256` (inclui o pacote v2) | 76 | 1 |

Cada execução grava a cópia traduzida ao lado da verificação (`*.r3.sha256`). Cópias para `shasum -a 256 -c` direto estão em `evidence/task-005-r3/manifests/`.

Os pacotes v1 e v2 não foram tocados. A v2 mantém `SHA256SUMS` = `3cd365e5b06815421fd3a67d3a493224a55d2d23a67861450a99c9eccfe9e81c`.

## 5. Verificação offline da correspondência

```
scripts/verify-sanitization.sh <diretório-privado>
```

O script não acessa rede, não escreve na árvore e não imprime conteúdo dos originais. Para cada linha do mapa, confere:
1. o original privado tem o SHA-256 original;
2. as regras privadas (com o SHA-256 do cabeçalho do mapa) o transformam exatamente no SHA-256 sanitizado;
3. o arquivo da árvore tem esse SHA-256.

Resultado na árvore e na cópia limpa: **20 de 20**.

## 6. Erratas e notas da R3

- `evidence/task-005-r1/task004-to-task005.diff` foi **regenerado**, porque os scripts mudaram na R3.
  - Tinha 19 arquivos (SHA-256 `c2c62f62…`, guardado em `pre-r3-inputs/`); agora tem 23 (`f311451f…`). Entraram `scripts/lib/evidence.sh`, `scripts/lib/sanitize_apply.py`, `scripts/verify-sanitization.sh` e o mapa.
  - Os documentos da R1 e da R2 que citam "19 arquivos" descrevem a árvore R1. Não foram reeditados: isso quebraria a correspondência do mapa.
- `evidence/task-005-r1/task004-reconstructed/evidence/versions.txt` (execução R1) atribui `97a9c6a` e o branch à árvore TASK-004 **reconstruída**, que nunca foi commitada. É o defeito corrigido na R3 (§5.1 da R2). O arquivo histórico ficou como estava. Na R3, a execução interna roda com Git confinado e registra `commit_base` vazio; `tree-identity.txt` identifica a reconstrução pelo conteúdo.
- Os manifestos da R2 (`evidence/task-005-r2/`) descrevem o conjunto **antes** da sanitização e ficam como registro dessa rodada. O candidato atual é descrito por `evidence/task-005-r3/`.
- `evidence/task-005-r1/package-readmes.sha256` e `run-manifest.txt` (R1) registram os READMEs dos pacotes antes da sanitização. A próxima execução os registra sanitizados.
