# TASK-007 · Runbook Testnet (Mac e Linux) · revisão R1

Todos os comandos partem da raiz do worktree. Nada aqui instala ou atualiza ferramentas, e nada nesta fase escreve na rede.

## 1. Pré-requisitos (instalação manual)

| Ferramenta | Versão de referência | Observação |
| --- | --- | --- |
| Rust / Cargo | 1.100.1 (exata) | `--allow-version-drift` rebaixa a divergência para aviso, mas `configuration_validated` exige a versão exata |
| Target WASM | `wasm32v1-none` | `rustup target add wasm32v1-none` (manual) |
| Stellar CLI | `>= 28.0.0 < 29`, testada 28.1.0 | stellar-xdr 28.x |
| Python | `>= 3.9` | só biblioteca padrão; o `/usr/bin/python3` do macOS (3.9.6) serve |
| git, bash | qualquer recente | bash 3.2 do macOS é suportado |

**Contexto Git obrigatório.** Os runs e as evidências são vinculados a um commit. Uma cópia de reprodução precisa incluir os metadados Git com um HEAD válido. Sem eles, `deploy run` e `deploy resume` saem com código 2 ("not a git checkout"), e foi essa a causa das duas falhas que o Codex B reproduziu numa cópia sem `.git`.

## 2. Verificação local (sem rede)

```sh
scripts/testnet/mt7 preflight                 # seis indicadores de prontidão, legível
scripts/testnet/mt7 preflight --json          # schema mandate.testnet.preflight/v2
scripts/testnet/mt7 preflight --require contracts_built      # exit 4 enquanto A-01 estiver pendente
scripts/testnet/mt7 network                   # config pública validada (diretório privado mostrado como <private>)
scripts/testnet/mt7 identities                # plano de identidades (sem chaves)
scripts/testnet/mt7 deploy plan               # 68 passos e o que bloqueia cada um
scripts/testnet/mt7 deploy predict --run-id demo-1 --deployer-address GAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAWHF [--salt-namespace v2-scn-c]
#   mesmo namespace efetivo da criação e da retomada (N-01): run existente -> o gravado; novo -> explícito ou padrão do plano (v2);
#   v1 é reservado às instâncias de referência do pacote; um namespace já usado por outro run é recusado
scripts/testnet/mt7 scenarios show            # A–G com vetor final completo
scripts/testnet/mt7 schema check              # schemas commitados == gerados do código
scripts/testnet/mt7 artifacts check-set --set-id task-004   # bytes, módulo, ABI, construtores, protocolo, metadados
scripts/testnet/mt7 abi extract infra/testnet/artifacts/task-004/executor.wasm   # ABI direto do binário (sem CLI)
scripts/testnet/mt7 abi diff infra/testnet/artifacts/task-004/abi/executor.json NOVO.wasm   # p.ex. TASK-005
# pacote oficial (formato mandate-interface-package/1), fixado pelo SHA-256 do SHA256SUMS; a origem só é lida
scripts/testnet/mt7 artifacts import-package --set-id task-005 --package DIST/mandate-interfaces/v2 \
    --sums-sha256 3cd365e5b06815421fd3a67d3a493224a55d2d23a67861450a99c9eccfe9e81c --events-schema-version 1 \
    --task TASK-005 --source-document "docs/TASK-005-CONTRACT-INTERFACES.md"
scripts/testnet/mt7 artifacts check-set --set-id task-005
scripts/testnet/mt7 feed publish --out /tmp/feed.json --deliver-dir /tmp/entrega && scripts/testnet/mt7 feed check-delivery /tmp/entrega
# lista avulsa de hashes (formato artifacts.txt): só entra se bater com a lista publicada
scripts/testnet/mt7 artifacts import-set --set-id task-005 --source DIR_WASM --expected LISTA.txt --task TASK-005 --source-document "…"
scripts/testnet/mt7 feed publish --out /tmp/feed.json [--evidence-dir D --responses-dir R --run-id ID]   # projeção pública
scripts/testnet/mt7 feed validate --public --digest infra/testnet/public/feed.v1.json
tests/testnet/run.sh                          # 210 testes offline
```

Resultado esperado agora (Fase 2): `infrastructure_prepared` e `contracts_built` em "yes" (conjunto `task-004` integrado). Os bloqueios são `artifacts.*` (A-01), `plan.complete` e as travas de autorização. A árvore suja aparece como aviso de infraestrutura e como `auth.git_clean: fail`.

Ensaio do pipeline sem tocar no diretório privado real:

```sh
tmp="$(mktemp -d)"
export MT7_PRIVATE_DIR="$tmp/private"              # nunca o diretório real nesta fase
scripts/testnet/mt7 --state-dir "$tmp/state" deploy run --run-id ensaio   # exit 4: build_wasm blocked by A-01
scripts/testnet/mt7 --state-dir "$tmp/state" deploy status --run-id ensaio
scripts/testnet/mt7 --state-dir "$tmp/state" deploy validate --run-id ensaio
unset MT7_PRIVATE_DIR; rm -rf "$tmp"
```

Ferramentas avulsas:

```sh
scripts/testnet/mt7 contract-id --deployer G... --salt <64 hex>     # offline
scripts/testnet/mt7 artifacts register --role mandate_gate=path/gate.wasm --out reg.json
scripts/testnet/mt7 artifacts verify --registry reg.json
scripts/testnet/mt7 evidence validate arquivo.json [--allow-fixtures] [--error-map mapa.json]
scripts/testnet/mt7 evidence sanitize bruto.json limpo.json
scripts/testnet/mt7 feed build --out feed.json [--evidence-dir DIR] [--run-id ID ...] [--allow-fixtures]
scripts/testnet/mt7 feed validate feed.json [--allow-fixtures]
python3 -I -B tests/testnet/fixtures_gen.py --write        # regenera os exemplos SINTÉTICOS
scripts/testnet/mt7 schema write                           # regenera os JSON Schemas
```

Reprodução isolada no estilo do revisor:

```sh
T="$(mktemp -d)"; mkdir "$T/home" "$T/tmp"
RUST_BIN="$(dirname "$(rustup which rustc)")"
env -i HOME="$T/home" TMPDIR="$T/tmp" PATH="$RUST_BIN:/opt/homebrew/bin:/usr/bin:/bin" tests/testnet/run.sh
env -i HOME="$T/home" TMPDIR="$T/tmp" PATH="/usr/bin:/bin:$RUST_BIN:/opt/homebrew/bin" tests/testnet/run.sh   # Python 3.9 do sistema
```

O teste de preflight via wrapper é pulado, com o motivo, quando o toolchain de referência não está no PATH. Com `RUST_BIN` no PATH, não há skip.

## 3. Códigos de saída (`mt7 exit-codes`)

| Código | Significado |
| ---: | --- |
| 0 | ok |
| 1 | erro inesperado |
| 2 | erro de configuração ou uso (inclui diretório privado inválido e contexto Git ausente) |
| 3 | preflight: infraestrutura não preparada |
| 4 | bloqueado por dependência pendente, ou nível de prontidão exigido não atingido |
| 5 | manifesto inconsistente |
| 6 | comando externo falhou (código original registrado no manifesto) |
| 7 | reconciliação necessária: resultado de escrita em rede desconhecido |
| 8 | escrita em rede recusada pelas travas |
| 9 | evidência ou feed inválido |
| 10 | artefato ausente ou inválido |
| 130 | interrompido (Ctrl-C): retome com `deploy resume` |

## 4. Fase de rede: procedimento previsto (NÃO executar sem autorização específica)

Pré-condições: ABI do Claude A entregue (TASK-004), pendências A-01 a A-08 fechadas, revisão aprovada e autorização de rede explícita do coordenador.

1. Atualizar `deploy-plan.json` com pacotes, artefatos, construtores e invocações. É uma mudança revisada; `network_writes_allowed` continua `false`.
2. Atingir `configuration_validated` com `mt7 preflight --require configuration_validated`.
3. Se autorizado, rodar `mt7 preflight --online` (read-only) e registrar a versão do protocolo.
4. Criar o diretório privado e as identidades, manualmente:
   ```sh
   umask 077; mkdir -p "$HOME/.config/stellar-mandate/testnet/stellar"
   stellar keys generate mt7-deployer --config-dir "$HOME/.config/stellar-mandate/testnet/stellar"
   ```
   Fazer o mesmo para cada alias, sem `--secure-store` e sem `--fund`.
5. Fazer o funding só das identidades marcadas como `required`, via friendbot de Testnet.
6. Prever os IDs: `mt7 deploy predict --run-id <id> --deployer-address <G público do mt7-deployer> [--salt-namespace <ns>]`. Sem `--salt-namespace` vale o padrão do plano (`v2`). Cada cenário e cada repetição usam um namespace próprio (`v2-scn-c`, `v2-scn-c-r2`, …): mesmo deployer + rede + namespace = mesmos endereços, e o `run_id` sozinho não muda o salt. A previsão de um run já criado usa o namespace gravado no manifesto e informa `namespace_source`.
7. Destravar:
   - abrir um PR revisado com `network_writes_allowed=true`;
   - deixar a árvore limpa;
   - no **shell** (nunca em arquivo), exportar `MT7_ALLOW_NETWORK_WRITES=testnet`;
   - rodar `mt7 deploy run --run-id <id> --deployer-address <G> --salt-namespace <ns> --param live_until_ledger=<L+50000> --param mandate_expires=<ledger> --execute`.
8. Interrupção ou exit 7: consultar `getTransaction` pelo hash registrado (`mt7 deploy status`) e escolher um destes:
   - salvar o resultado sanitizado de `getTransaction` do hash **da tentativa corrente** em `resp.json`;
   - `mt7 deploy reconcile --run-id <id> --step <passo> --outcome succeeded --terminal-response resp.json [--output contract_id=C…] --note "…"`;
   - `--outcome failed_onchain --terminal-response resp.json --note "…"`;
   - `--outcome not_submitted --basis tx_expired_not_found --terminal-response resp.json --note "…"`: só aceito se a tentativa tiver a janela de validade gravada **antes** do envio e a resposta `NOT_FOUND` cobrir a janela (`oldestLedger` ≤ início, `latestLedger` > fim). O caminho atual pela CLI não grava essa janela (I-04), então hoje uma escrita incerta só se resolve por resposta terminal `SUCCESS`/`FAILED` que nomeie o hash impresso pela CLI. Sem ela o passo permanece `unknown` e nunca é reenviado automaticamente. `never_signed` não existe mais.
   - **Abandonar um run não desfaz nada.** A transação incerta pode já estar, ou ainda vir a ser, incluída. `mt7 deploy abandon --run-id <id> --note "…"` só impede que o run volte a retomar ou escrever. As tentativas incertas dele continuam incertas para os outros runs, e o namespace continua ocupado. Reconciliar o run abandonado continua permitido.
   - **Reconhecimento por tentativa (I-04).** Um run na mesma rede é recusado, na criação, na retomada e antes de cada escrita, enquanto outro run tiver tentativa incerta que ele não reconheceu. `--acknowledge-unknown <run>` reconhece as tentativas incertas desse run como estão agora. `--acknowledge-unknown <run>/<passo>#<n>@<hash|none>` reconhece exatamente uma. `mt7 deploy uncertain` lista os tokens. O manifesto grava run, passo, tentativa, início e hash (`acknowledged_unknown`, `binding: attempt/v1`). Uma tentativa nova do mesmo passo nunca herda o reconhecimento e exige o token dela. Reconhecer não reenvia nada nem altera o outro run. Política completa em [TASK-007-I04-RECOVERY.md](TASK-007-I04-RECOVERY.md).
   - **Run interrompido.** Uma escrita só é tratada como possivelmente enviada a partir do marcador `submission: started`, gravado antes de a CLI ser iniciada. Interrompida antes dele (`not_started`), ela não é incerta: ao retomar, a tentativa é marcada `interrupted` e o passo é repetido com todas as travas. Interrompida depois dele, conta como incerta para os outros runs e só vira `unknown` no próprio manifesto quando o run original é retomado (`mt7 deploy resume`); daí segue para `deploy reconcile`. Se o lock do run (`runs/<id>/.lock`) pertence a um processo vivo, a escrita está em andamento: outro run é recusado e não pode reconhecê-la; espere o fim. O lock é um arquivo com pid, válido só nesta máquina e neste diretório de estado.
   - A resposta precisa trazer `txHash` igual ao hash impresso pela CLI **nessa** tentativa; hash informado só pelo operador é recusado; uma resposta já usada por outra tentativa é recusada.
   - Depois de `not_submitted`, um novo envio exige `--retry-failed` explícito.
9. Gerar as evidências a partir da resposta terminal (`getTransaction`) e das leituras de contrato. Depois sanitizar, validar e rodar `mt7 feed build --run-id <id> ...`. Cada cenário usa um run próprio (D-05).
10. Fechar as travas novamente: `network_writes_allowed=false` e `unset MT7_ALLOW_NETWORK_WRITES`.

## 5. Notas de plataforma

- **macOS:** o wrapper roda em bash 3.2. `python3` pode ser o do sistema (3.9.6) ou o do Homebrew. As permissões 0700/0600 são verificadas com `lstat`, e symlinks são recusados.
- **Linux:** variáveis `XDG_*` de sessão são ignoradas no relatório; só `XDG_CONFIG_HOME`, `XDG_DATA_HOME`, `XDG_CACHE_HOME` e `RUST_LOG` são sinalizadas, e todas são removidas antes de chamar a CLI. `XDG_CONFIG_HOME/stellar` conta como diretório global. Evite `--secure-store`, que é estado global (keyutils/Secret Service).
- **HOME da CLI:** exceto em `contract build` (cargo/rustup precisam do HOME real), a CLI roda com `HOME=<private>/cli-home`. O build roda com `CARGO_NET_OFFLINE=true` e `--locked`, então falha se o cache não estiver pronto em vez de baixar crates.
- **Python isolado:** o wrapper usa `python3 -I -B`, que ignora `PYTHONPATH` e site-packages do usuário e não gera `.pyc` no repositório.
