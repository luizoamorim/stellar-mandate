# TASK-007 → TASK-010 · Contrato do feed `mandate.testnet.feed/v1` (para o Claude C)

Este documento é a única interface entre a infraestrutura de Testnet (Claude B) e o frontend (Claude C). Ele não pressupõe nada do worktree do frontend, que não foi acessado. O adaptador da TASK-010 consome **somente** este feed, nunca evidências brutas nem manifestos (C-08).

## 1. Artefatos de integração

| Arquivo | Para quê |
| --- | --- |
| `infra/testnet/schema/feed.v1.schema.json` | JSON Schema completo (draft 2020-12, `additionalProperties: false` em todos os objetos) |
| `infra/testnet/examples/feed.empty.json` | **feed vazio válido**: estado real atual, sem nenhuma evidência (`feed_kind: "empty"`) |
| `infra/testnet/examples/feed.fixture.json` | feed **sintético** (`feed_kind: "fixture"`) com todas as classes de evidência no cenário C e uma simulação local em B. Os dados são inventados: IDs `FIXTURE-*`, run `fixture-run-c`, deployer zero e hashes sem transação real. Os links do explorer apontam para hashes que **não existem** na rede |
| `scripts/testnet/mt7 feed validate ARQ [--allow-fixtures]` | validação estrutural e semântica; sai com código 9 se o feed for inválido |

Para regenerar os exemplos: `python3 -I -B tests/testnet/fixtures_gen.py --write`. Um teste garante que os arquivos commitados são iguais à saída do gerador.

## 1.1 Feed público (Fase 2)

- **O que o frontend deve consumir:** `infra/testnet/public/feed.v1.json`, com `projection: "public_confirmed"` e o `.sha256` ao lado. Hoje ele é **vazio** (`feed_kind: "empty"`), porque não há evidência real.
- **Como é gerado:** `mt7 feed publish`. Só entram `transaction_succeeded` e `transaction_failed` cuja resposta `getTransaction` guardada confere (digest, status, ledger e hash). O mapa de erros versionado é obrigatório.
- **O que é recalculado:** resumo, cobertura e estado são recalculados depois da seleção. Em C.5 e D.4, o vínculo com a ordem pré-assinada fica `null`, isto é, "não demonstrado publicamente".
- **Validação recomendada:** `mt7 feed validate --public --digest ARQ`. Ela exige a projeção pública, confere o digest e compara cada fato da especificação repetido no feed (parâmetros, títulos, perfil, `expected_final`, operação, ator, valor, destino, mandato, sequência e expectativas) com `scenarios.v1.json`.
- **Exemplo sintético da projeção:** `examples/feed.public.fixture.json`.

Campos opcionais acrescentados ao v1 (compatíveis):

- `projection`: `technical` ou `public_confirmed`;
- `scenarios[].profile`: `testnet` ou `local_only`; o cenário A é `local_only`;
- `deployments[].salt_namespace`;
- `deployments[].plan_sha256`.

## 2. Estrutura

```
schema_version      "mandate.testnet.feed/v1"
generated_at        UTC ISO-8601 (Z)
producer            "mt7/<versão>"
feed_kind           "empty" | "fixture" | "real"
provenance_summary  classes_present[], evidence_count, contains_network_evidence,
                    contains_onchain_transactions, contains_fixtures
network             {name: "testnet", passphrase_sha256}
deployments[]       {run_id, status, manifest_sha256, contracts{papel: {contract_id, wasm_hash, explorer_url}}}
actors[]            {role, display_name, address (null até identidades existirem), funding}   (8 papéis, inclusive relayer, D-03)
parameters          {initial_holder_balance, shared_allowance, mandate_cap, transfer_amount, amount_unit}  (strings)
scenarios[]
  id, title, gated, run_id (null sem evidência de rede), isolation (dedicated_run | shared_run | null)
  status            no_evidence | incomplete | pending | local_only | network_simulated | on_chain | mixed
  coverage          {executable_steps, executable_with_evidence, offchain_steps, offchain_with_evidence, onchain_steps}
  expectation       {matched, mismatched, unevaluated}
  expected_final    {holder_balance, allowance, recipients{papel: valor}, mandates{id: {consumed, sequence, revoked}}}
  steps[]
    n, operation, executable, actor, amount, recipient, mandate_id, sequence, order
    expected_result   accepted | rejected | signed_offchain      (EXPECTATIVA, não fato)
    expected_reason   categoria esperada da rejeição
    after[]           passos que precisam ter ocorrido antes (ex.: D.4 depois de D.2 e D.3)
    ordering_verified       true | false | null   (ledgers e validade da assinatura)
    order_binding_verified  true | false | null   (submit_presigned = mesma ordem pré-assinada)
    observed          null | {evidence_id, evidence_class, result, rejection_category, matches_expectation}
    evidence[]        tentativas, da mais recente para a mais antiga:
      evidence_id, evidence_class, attempt, actor, mandate_id, sequence, result,
      rejection_category, rejection_layer, matches_expectation (true|false|null),
      state_matches_model (true|false|null), tx_hash, ledger, submission_status,
      submission_tx_hash, signature_expiration_ledger, explorer_url, state_after, fixture
```

`deployments[].status` pode ser:

- `not_deployed`;
- `partial`;
- `deployed_unverified`: criados, mas bytes ou vínculos ainda não conferidos;
- `verified`: bytes e vínculos conferidos;
- `bootstrapped`: configuração, emissão, allowance e mandatos concluídos e lidos.

O status é calculado a partir dos passos do manifesto. A mera presença de IDs não basta.

## 3. Regras para quem consome

1. **Validar antes de exibir.** O frontend deve recusar `schema_version` desconhecida, feed que falha no schema e, em produção, `feed_kind` diferente de `real` e `empty`, ou `contains_fixtures=true`.
2. **Nunca derivar fatos de `expected_result`.** Passo com `observed: null` aparece como "sem evidência".
3. **Selo por classe do `observed`**, sempre visível. Todas as classes de evidência têm selo:

   | Classe | Selo sugerido | Mostrar hash/ledger/link? |
   | --- | --- | --- |
   | `local_simulation` | "Simulação local" | não |
   | `network_simulation` | "Simulação na Testnet (nada enviado)" | não |
   | `offchain_authorization` | "Assinada fora da rede" | não; mostrar `signature_expiration_ledger` |
   | `submission_rejected` | "Recusada antes da inclusão" | não; pode mostrar `submission_tx_hash` como referência, sem link |
   | `pending_or_unknown` | "Pendente / resultado desconhecido" | não; `submission_tx_hash` sem selo de ledger |
   | `transaction_succeeded` | "Confirmada no ledger" | sim: `tx_hash`, `ledger`, `explorer_url` |
   | `transaction_failed` | "Falhou no ledger" | sim |

4. **Separar a cobertura do sucesso.** `status=on_chain` só diz que **todos** os passos executáveis têm transação confirmada. Se o resultado bateu com a expectativa, quem diz é `expectation` (e, por passo, `matches_expectation`). `matches_expectation=false` precisa aparecer com destaque; `null` (resultado desconhecido) aparece como "não avaliado".
5. **Pré-assinatura não é execução.** Passos com `executable=false` (`presign_order`) entram na cobertura `offchain_*` e nunca recebem selo de ledger.
6. **Ordem temporal:** mostrar `ordering_verified=false` como alerta. Por exemplo, a revogação ter ocorrido depois da submissão invalidaria o cenário D. `null` significa "não comprovado".
7. **Valores:** strings decimais (i128-safe). Não converter para `Number` antes de formatar. Sequências são inteiros pequenos. `amount_unit` diz que as unidades são inteiras e que os decimais do token estão pendentes (A-03).
8. **Links:** aceitar só a forma canônica `https://stellar.expert/explorer/testnet/{tx|contract|account}/<id>`, com o id idêntico ao `tx_hash` ou `contract_id` do mesmo objeto (o validador já garante isso).
9. **Isolamento:** cada cenário com evidência de rede pertence a um único `run_id`. `shared_run` indica que o mesmo conjunto de instâncias foi reutilizado por outro cenário; mostre isso.

## 4. O que o validador garante

Por isso o frontend não precisa recalcular estes campos, mas pode exibi-los com confiança:

- schema completo, sem campos extras;
- `observed` é a evidência da **tentativa mais recente** e, dentro dela, da classe mais forte;
- `matches_expectation`, `ordering_verified`, `order_binding_verified`, `status`, `coverage`, `expectation`, `provenance_summary` e `feed_kind` são recalculados a partir dos fatos e precisam coincidir;
- classes sem inclusão nunca trazem `tx_hash`, `ledger` nem `explorer_url`;
- ator, mandato e sequência de cada evidência são os do passo;
- evidência de rede só existe com deployment `verified` ou `bootstrapped` do mesmo run, e com os mesmos contract IDs;
- nenhum segredo nem caminho pessoal aparece no feed.

As reproduções do Codex B (evidência de Ember associada a um passo de Nova; simulação marcada `rejected` com campos de transação e cenário `on_chain`) agora falham, e há testes de regressão em `tests/testnet/test_scenarios_feed.py`.

## 5. Entrega e versão (C-01, C-06) · atualizado na Fase 2 R1

### 5.1 Campos que o consumidor precisa tratar

| Campo | Valores | Regra para o frontend |
| --- | --- | --- |
| `projection` | `technical`, `public_confirmed` | Em produção, exibir **somente** `public_confirmed`. O feed técnico (com simulações, pendências e pré-assinaturas) nunca é público |
| `feed_kind` | `empty`, `fixture`, `real` | `empty` é um estado legítimo ("ainda não há confirmação real"). Recusar `fixture` em produção |
| `scenarios[].profile` | `testnet`, `local_only` | O cenário A é `local_only`: exibir como demonstração local, sem selo de rede |
| `deployments[].salt_namespace`, `plan_sha256` | — | Identificam o conjunto de instâncias e a versão do plano que o produziu (informativo) |
| digest | SHA-256 do arquivo | Verificar **antes** de exibir; um digest divergente invalida o feed inteiro |

O pacote de contratos é o **v2** (TASK-005); os eventos do Gate estão na versão **1** e o feed continua em **`mandate.testnet.feed/v1`**: os eventos entram na infraestrutura como prova adicional (reconciliação com as views), sem mudar o schema do feed.

### 5.2 C-01 aprovado: entrega atômica com ponteiro (Fase 2 R2)

A brief da coordenação chegou truncada no caminho ("Caminho aprovado para a a256>.json"). Adotei o caminho recomendado pelo Codex C (TASK-009 R4 / TASK-010 R1), relativo à raiz do site Mandate:

```
public/testnet/current.json                     ponteiro, trocado de forma atômica
public/testnet/feeds/feed.v1.<sha256>.json      bytes exatos, endereçados pelo SHA-256, nunca reescritos
```

No artefato, `web/public/testnet/` corresponde a `public/testnet/`. Se a aplicação ficar num subdiretório, o prefixo dela se preserva. Nesta rodada nada foi criado em `web/`.

**Ponteiro** (`mandate.testnet.feed-pointer/v1`), com exatamente os campos `schema`, `feed`, `sha256`, `bytes`, `feed_kind`, `projection` e `generated_at`. `feed` é exatamente `feeds/feed.v1.<sha256>.json` com o mesmo digest; `sha256` tem 64 hex minúsculos; `bytes` é um inteiro não booleano.

**Produtor** (`mt7 feed publish --out F --deliver-dir public/testnet`):

1. só entrega uma projeção pública válida (schema, fatos contra `scenarios.v1.json`, só classes terminais; fixtures apenas com `--allow-fixtures`);
2. calcula digest e tamanho sobre os **bytes exatos** gravados (o `.sha256` lateral também);
3. adquire o lock de escritor único, que fica **ao lado** do diretório servido (`.testnet.writer.lock`), para que o diretório não contenha arquivos ocultos;
4. grava o arquivo endereçado (temporário único, fsync, rename, fsync do diretório). Se já existir, compara byte a byte;
5. só então troca `current.json` pelo mesmo procedimento;
6. versões anteriores permanecem para clientes em trânsito e para reversão por troca de ponteiro.

**Consumidor** (o mesmo procedimento de `mt7 feed check-delivery DIR`; o leitor web deve chegar ao mesmo veredito):

1. ler `current.json` uma vez (`no-store`), como objeto com exatamente os campos acima;
2. aceitar só o caminho exato `feeds/feed.v1.<mesmo digest>.json`, um arquivo regular;
3. conferir **tamanho e SHA-256 sobre os bytes recebidos, antes de decodificar UTF-8**: CRLF, truncamento e BOM são divergências;
4. decodificar UTF-8 estrito e JSON (objeto);
5. exigir igualdade exata de `generated_at`, `feed_kind` e `projection` com o ponteiro, e `schema_version = mandate.testnet.feed/v1`;
6. validar a projeção pública (`requirePublic`, sem fixtures em produção);
7. qualquer falha: fechar ("Not available"), sem combinar versões nem mostrar dados antigos como atuais.

**Vetores compartilhados:** `infra/testnet/examples/delivery/`, com 22 diretórios no formato servido e `cases.json`, que traz o veredito em produção, o veredito com fixtures e a categoria do primeiro problema. Os casos são:

- os dois aceitos;
- CRLF, truncamento, digest com mesmo tamanho, JSON inválido, UTF-8 inválido e BOM;
- cada metadado isolado, mais o tipo de `generated_at`;
- ponteiro ausente, não-JSON, com campo extra, com escape de caminho, com nome e digest divergentes, com hex maiúsculo, com `bytes` booleano ou errado;
- feed ausente e projeção técnica.

Os bytes são exatos: o `.gitattributes` local marca `-text`. Gerados por `tests/testnet/fixtures_gen.py` e conferidos por `test_phase2_r2.DeliveryC01`.

**Ativação:** continua fora de escopo. `PUBLIC_DISPLAY=false` até haver evidência real revisada e decisão da coordenação. O SHA-256 confere o vínculo com o ponteiro; sozinho, não autentica a origem nem prova inclusão em ledger.

### 5.3 Projeção pública completa com pré-assinatura (correção Codex C, 25/12/2026)

- **Defeito:** quando todos os passos executáveis de um cenário com pré-assinatura (C, D) estavam confirmados, o produtor Python (`evidence._summarise`) lia `observed.evidence_class` do passo fora da rede, que a projeção pública remove de propósito, e lançava `TypeError`. O leitor JS tinha o defeito equivalente em `feed-v1.js:139`.
- **Correção no produtor:** as classes fora da rede são calculadas **só das observações presentes**. Na visão técnica continua valendo a exigência de cobertura (todos os passos, inclusive a pré-assinatura); na projeção pública só os executáveis contam para `on_chain`. Uma referência `observed` sem entrada correspondente passa a ser **recusa estruturada** ("references an evidence entry that does not exist"), sem exceção, e o validador nunca lança exceção diante de um documento válido no schema.
- **Regra para o leitor (Claude C):**
  - aplicar a mesma regra: ignorar passos fora da rede sem `observed` ao derivar o status público;
  - interromper os cálculos dependentes quando `observed` aponta para uma entrada inexistente e devolver recusa;
  - comparar objetos por estrutura, não por `JSON.stringify` (a ordem das chaves é irrelevante; o digest continua conferido sobre os bytes).
- **Fixtures sintéticas completas para interoperabilidade:** `examples/feed.complete.fixture.json` (técnico) e `examples/feed.public.complete.fixture.json` (projeção pública).
  - C e D estão completos: 5 executáveis confirmados cada, com runs e namespaces próprios, e a pré-assinatura C.3/D.2 está presente só no técnico.
  - No público, C e D ficam `on_chain`, a expectativa fica `5 / 0 / 1 não avaliada`, e `order_binding_verified` e `ordering_verified` ficam `null` onde dependeriam da pré-assinatura removida. Nenhuma prova é atribuída a ela.
  - D.5 mantém `ordering_verified=true`, porque depende só de D.4, que está confirmado.
  - Ambas são recusadas em produção (`contains_fixtures`), com lista de problemas.
- **Impacto no schema v1:** **nenhum**. `observed` já era anulável e o schema não mudou (`mt7 schema check`). A correção é de semântica do produtor e do leitor.

### 5.4 Política de versão

O v1 está estável a partir da R1 e aceita só campos opcionais novos. Uma nova classe, um novo resultado ou um novo status gera `feed/v2`.

## 6. Pontos a confirmar com o Claude C

C-01 (destino), C-02 (rótulos e nomes de exibição), C-04 (selos) e C-05 (mapeamento dos códigos do simulador do navegador para categorias). Nos quatro casos, a recomendação está em [TASK-007-DEPENDENCIES.md](TASK-007-DEPENDENCIES.md).
