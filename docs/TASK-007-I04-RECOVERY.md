# TASK-007 · I-04 · Política de recuperação de escritas incertas

Base `a0b10cd4a4a945e8f97e04feddb97af1d1cfe368`, branch local `fix/task-007-i04-recovery`. Responde a pendência do Codex B: §3 do parecer final da R3 e §4 do parecer pós-commit. Tudo aqui é offline. O plano continua com `network_writes_allowed=false`, e os uploads continuam com `blocked_by: I-04` até a coordenação decidir.

## 1. O que estava errado

O reconhecimento de uma escrita incerta (`--acknowledge-unknown`) era gravado pelo par (run, passo). Depois de reconhecer a tentativa 1 de `upload_executor`, uma tentativa 2 interrompida do mesmo passo ficava coberta pelo registro antigo, e `_other_runs_guard` devolvia lista vazia. Um reconhecimento valia, na prática, para tentativas que o operador nunca viu.

## 2. Identidade de uma tentativa

Um reconhecimento cobre **uma** tentativa, identificada por cinco campos:

| Campo | Origem |
| --- | --- |
| `run_id` | diretório do run |
| `step` | id do passo no plano |
| `attempt` | número da tentativa (`attempts_log[-1].attempt`) |
| `started_at` | início gravado antes de qualquer efeito |
| `tx_hash` | hash impresso pela CLI nessa tentativa, ou `null` se nada foi impresso |

A tentativa incerta de um passo é sempre a **última**, a mesma que `deploy reconcile` resolve. Qualquer diferença em qualquer campo é outra tentativa e exige novo reconhecimento: número novo, hash que aparece ou muda, início reescrito. Um passo `running` sem registro de tentativa, que só existe se o manifesto foi editado à mão, tem `attempt` nulo. Ele continua incerto e nunca é igual a uma tentativa real.

O manifesto grava cada reconhecimento com `binding: "attempt/v1"` e a lista `attempts` (passo, tentativa, início, hash, condição). Entradas antigas, só com `steps` e sem `binding`, **não cobrem nada**: são mantidas como histórico, e a próxima avaliação pede o reconhecimento de novo.

## 3. Fronteira da submissão

Toda tentativa de escrita grava o marcador `submission`, sempre de forma durável (troca atômica com fsync) **antes** de o estado mudar:

| Valor | Quando | O que prova |
| --- | --- | --- |
| `not_started` | gravado junto com a tentativa, depois das verificações de escrita | nenhum processo capaz de assinar ou enviar foi iniciado |
| `started` | gravado imediatamente **antes** de iniciar a CLI do Stellar | a partir daqui a tentativa pode ter sido enviada |

Uma tentativa de escrita sem marcador, vinda de manifesto anterior a esta rodada, conta como `started`. Se a gravação do `started` falhar, a CLI não é iniciada e o disco continua mostrando `not_started`, o que é verdade. A validação recusa um hash impresso junto com `not_started` e recusa o marcador em passos que não escrevem.

## 4. Interrupções

| Momento da interrupção | Estado no disco | Para outros runs | Ao retomar o próprio run |
| --- | --- | --- | --- |
| Antes do marcador `started` | `running`, `not_started` | não é incerta; com lock vivo é escrita em andamento | tentativa marcada `interrupted`, passo volta a `pending` e é repetido numa tentativa nova, passando por todas as travas de escrita (`rerun_after_presubmission_interrupt`) |
| Depois de `started`, sem hash gravado | `running`, `started`, hash nulo | incerta (`interrupted`), token `RUN/STEP#N@none` | passo vira `unknown`; sem hash não há como vincular resposta terminal. Saídas: abandono, ou reconhecimento pelos outros runs |
| Depois do hash gravado | `running` ou `unknown`, `started`, hash | incerta, token `RUN/STEP#N@<hash>` | passo vira `unknown`, e `deploy reconcile` exige resposta terminal desse hash |
| Processo vivo segurando o lock do run | qualquer `running` de escrita | escrita em andamento: recusa sem reconhecimento possível | — |

Nada é reenviado automaticamente depois de `started`, nem com `--retry-failed`.

## 5. Comprovação terminal e expiração

A comprovação terminal é a mesma da R1, sem mudança: `deploy reconcile` com a resposta de `getTransaction` do hash impresso na tentativa corrente.

- `SUCCESS` resolve como `succeeded`, conferindo todas as expectativas do passo.
- `FAILED` resolve como `failed_onchain`. Nova tentativa só com `--retry-failed` explícito.
- `not_submitted` continua exigindo janela de validade gravada **antes** do envio e uma resposta `NOT_FOUND` que a cubra. O caminho atual pela CLI não grava essa janela, então esse desfecho segue inalcançável (limite **I-04-W**, §9).

Um reconhecimento não expira por tempo. Ele expira por identidade: vale só para a tentativa que nomeia. Quando essa tentativa é resolvida por resposta terminal, o reconhecimento deixa de ser necessário e fica no manifesto como histórico. Uma nova tentativa do mesmo passo nunca herda reconhecimento.

A consulta `NOT_FOUND` de uma tentativa que terminou `unknown` fica registrada em `confirmation` com `ledger` nulo. O schema do manifesto não aceitava esse registro e passou a aceitar. O perfil estrito continua exigindo `SUCCESS` ou `FAILED` nos passos resolvidos.

## 6. Reconhecimento

`--acknowledge-unknown` vale em `deploy run` e `deploy resume` e aceita duas formas:

- **`RUN_ID`:** reconhece todas as tentativas incertas desse run **como estão agora**, cada uma gravada com a própria identidade. Não cobre uma tentativa nova de um passo que este run já reconheceu: nesse caso o comando exige o token da tentativa, para que um script que repete o mesmo `--acknowledge-unknown RUN_ID` não cubra tentativas novas sem que alguém as veja.
- **`RUN_ID/STEP#N[@TX_HASH|@none]`:** reconhece exatamente uma tentativa. A parte do hash é opcional na entrada, mas a identidade gravada inclui sempre hash e início. Um token que não corresponde a nenhuma tentativa incerta ainda não reconhecida é recusado: uma tentativa anterior não serve para uma posterior, e o hash precisa coincidir.

`mt7 deploy uncertain` lista, offline, as tentativas incertas de todos os runs da rede com os tokens. As mensagens de recusa também mostram o token de cada tentativa.

A avaliação acontece em três momentos:

1. ao criar um run;
2. ao retomar um run, quando o que já foi reconhecido por ele não é pedido de novo;
3. **antes de cada escrita**, sem aceitar reconhecimento novo. Uma tentativa incerta que apareça em outro run depois da abertura recusa a escrita (`NetworkWriteRefused`). A retomada reavalia e pede o reconhecimento explícito.

Um reconhecimento:

- não altera o run reconhecido, nem um byte do manifesto dele;
- não autoriza reenvio, nem no run reconhecido nem neste;
- não desocupa o namespace e não desfaz uma possível inclusão.

## 7. Abandono

`mt7 deploy abandon --run-id <id> --note "…"` registra `abandoned` no manifesto, com hora, nota, efeito e a lista de tentativas incertas naquele momento.

A partir daí:

- o run nunca mais retoma (`deploy resume` é recusado, com ou sem `--retry-failed`) e nunca mais escreve, porque a verificação de escrita também recusa um manifesto abandonado;
- o abandono é recusado enquanto um processo vivo segura o lock do run, e não pode ser repetido.

O abandono **não resolve nada**:

- as tentativas incertas continuam incertas para todos os outros runs e aparecem como `(abandoned)` nas mensagens;
- o namespace continua ocupado, porque mesmo deployer, rede e namespace dão os mesmos endereços;
- uma inclusão posterior da transação continua possível.

Reconciliar as tentativas de um run abandonado continua permitido. A reconciliação só registra fatos e, com resposta terminal, encerra a incerteza para os outros runs.

## 8. Sequência operacional

1. **Escrita interrompida ou exit 7:**
   - `mt7 deploy status --run-id <id>` mostra o estado, o hash e o marcador `submission`;
   - `mt7 deploy uncertain` lista as tentativas incertas da rede.
2. **Com hash:** consultar `getTransaction` desse hash e rodar `deploy reconcile` com a resposta terminal.
3. **Sem hash, ou sem resposta terminal:** decidir entre esperar e abandonar. Para seguir com outro run, usar outro namespace e reconhecer explicitamente cada tentativa (`--acknowledge-unknown RUN/STEP#N@…`).
4. **Retomada:** `deploy resume` reavalia tudo. Interrupção antes da submissão é repetida, e interrupção depois dela vira `unknown`.
5. **Nunca:**
   - editar o manifesto para trocar o estado;
   - reutilizar o namespace de um run com escrita incerta.

## 9. Limites que permanecem

- **I-04-W, janela de validade:** sem um caminho de submissão que fixe e grave a janela antes do envio, uma tentativa sem hash ou sem resposta terminal nunca pode ser declarada não enviada. A saída é o abandono com novo namespace. Resolver isso exige escolher e validar em rede um fluxo como construir, assinar e enviar, o que não cabe nesta rodada.
- **Lock local:** o lock de run é um arquivo com pid, válido nesta máquina e neste diretório de estado. Dois diretórios de estado, ou duas máquinas com o mesmo deployer, não se enxergam.
- **Manifestos são locais e editáveis:** a proteção vale para quem usa `mt7`. Edição manual não é detectada além das verificações de consistência.
- **A fonte RPC não é autenticada.** A resposta terminal é vinculada ao hash, não assinada pela rede.

## 10. O que não mudou

- **Travas de escrita:** as oito condições do `WriteGuard` estão iguais, e a nona (I-04) só acrescenta recusas.
- **`network_writes_allowed`:** continua `false`.
- **Plano:** `infra/testnet/deploy-plan.json` byte a byte, SHA-256 `ab28e538…`, 68 passos. Os uploads continuam com `blocked_by: I-01, I-04`.
- **Contratos e entrega:** artefatos `task-004` e `task-005`, ABI, namespaces (padrão `v2`, `v1` reservado), C-01 e os 22 vetores de entrega não foram tocados.
- **Schema do manifesto:** só ganhou campos opcionais e passou a aceitar a observação `NOT_FOUND`. Manifestos anteriores continuam válidos.
