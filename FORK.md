# FORK.md: diário do fork `ahofty/livemcp`

Fork de [alaarab/livemcp](https://github.com/alaarab/livemcp), criado em 2026-12-16 a partir do commit
`608409f`. O brief original está no fim deste arquivo. Nenhum PR foi aberto no upstream.

## Estado em 2026-12-16

- **Instalado:** commit `97cd82472f841815cb3e6f8d00d101651b9940b8`, Remote Script e servidor MCP.
- **Nada foi testado no Live ainda.** O processo do Live estava aberto desde a véspera e mantém o script
  1.2.8 na memória; trocar de set não recarrega o código. É preciso reiniciar o Live.
- **Testes sem Live:** 125 passam em Python 3.10, 3.11 e 3.14, com `ruff` e `ty` limpos. Os 8 testes que
  precisam do Live foram pulados.
- A CI do GitHub não rodou nos PRs do fork; os testes foram executados localmente.

## O que mudou em relação ao upstream

| PR | Mudança | Por quê |
|---|---|---|
| [#1](https://github.com/ahofty/livemcp/pull/1) | `find_clips`: regex no nome dos clips, em todas as tracks e cenas | antes, um `get_track_info` por track |
| #1 | `get_session_metadata` devolve o `file_path` do set | os testes com Live recusam outro set |
| [#2](https://github.com/ahofty/livemcp/pull/2) | `loop_only` em `get_notes_from_clip` e `get_notes_extended` | a leitura padrão vai de 0 à duração do loop e perde notas |
| [#3](https://github.com/ahofty/livemcp/pull/3) | `chain_path` em `get_device_parameters`, `set_device_parameter`, `get_device_display_values` e `get_rack_chains` | alcançar devices dentro de racks |
| #3 | `get_rack_chains` lista os devices de cada chain | descobrir o `chain_path` |
| [#4](https://github.com/ahofty/livemcp/pull/4) | `record_track_to_slot` | empacota a gravação descoberta no resynth |

Detalhes de uso:

- **`find_clips`** ignora maiúsculas por padrão. Devolve `scene_number` (a partir de 1) e `clip_index`
  (a partir de 0, o que as outras ferramentas recebem).
- **`loop_only`**: os tempos continuam relativos ao clip, não ao loop. Notas entre o start marker e um
  loop que começa depois dele ficam de fora.
- **`chain_path`** alterna chain e device: `[2, 0]` é o primeiro device da terceira chain. Comandos como
  `delete_device` recusam o parâmetro, para não apagar o rack inteiro. Envelopes de clip continuam só
  no primeiro nível da track.
- **`record_track_to_slot`** exige o transporte parado e o slot vazio. Rearma as outras tracks no fim, mas
  deixa a track de gravação com a entrada nova e o monitor em Off. A gravação começa no próximo ponto
  da quantização global; com ela em `None`, pode começar fora do compasso. Funciona como ferramenta MCP;
  pelo socket só existe a preparação (`prepare_slot_recording`).

## Instalar, atualizar e voltar

O servidor MCP está registrado em escopo local no projeto da User Library (a configuração fica em
`~/.claude.json`). O Remote Script fica dentro do app do Live, e uma atualização do Live pode apagá-lo.

Instalar ou atualizar, sempre com o hash completo de um commit já enviado ao fork:

```bash
SHA=97cd82472f841815cb3e6f8d00d101651b9940b8
SRC="git+https://github.com/ahofty/livemcp@$SHA"
uvx --from "$SRC" livemcp --install          # Remote Script; depois, reiniciar o Live
uvx --from "$SRC" livemcp --install-status   # deve mostrar "in_sync": true
cd "$HOME/Music/Ableton/User Library"
claude mcp remove livemcp -s local
claude mcp add livemcp -s local -- uvx --from "$SRC" livemcp
```

Voltar ao PyPI 1.2.8 (reiniciar o Live depois):

```bash
uvx --with 'mcp[cli]<2' livemcp@1.2.8 --install
cd "$HOME/Music/Ableton/User Library"
claude mcp remove livemcp -s local
claude mcp add livemcp -s local -- uvx --with 'mcp[cli]<2' livemcp@1.2.8
```

Remover tudo: `uvx --from "$SRC" livemcp --uninstall` e `claude mcp remove livemcp -s local`.

Não usar `--install-max-bridge`: ele grava um device em `_Debug`, na User Library.

## Conferências do passo 2

- **Contorno `mcp[cli]<2`: não é mais necessário.** O fork instala com `mcp` 2.3.0 e o Claude Code conecta.
- **Bug da envelope: corrigido no código.** `insert_clip_envelope_step` agora chama
  `insert_step(início, duração, valor)`. Falta confirmar no Live. O contorno antigo (`value` = duração,
  `curve` = valor) passa a gravar errado: usar `value` e `length`.
- **`tools/resynth`: compatível, por leitura do código.** Os oito comandos que o `live.py` usa são idênticos
  aos da 1.2.8. No `loop.py`, `replace_all_notes` é idêntico e `set_device_parameter` só passou a aceitar
  o índice 0.

## Testes com o Live

Com o Live reiniciado, o set de teste aberto e o transporte parado:

```bash
LIVEMCP_RUN_LIVE_TESTS=1 \
LIVEMCP_TEST_SET="$HOME/tmp-als/teste-resynth/teste-resynth Project/teste-resynth.als" \
  uv run pytest tests/live/test_live_fork.py -v
```

Eles criam e apagam tracks próprias e falham, sem escrever nada, se o set aberto for outro. Não salvar o
set depois.

## Investigação: zonas do chain selector

**A Live API não expõe `BranchSelectorRange`.** Conferido na documentação do Live Object Model e nas
descrições da API Python contidas no binário do Live 12.3.8:

- `Chain` oferece nome, cor, mute, solo, mixer e devices, sem nenhuma zona (selector, tecla ou velocity).
- `RackDevice.chain_selector` é só o parâmetro, com o valor atual. `DrumChain.in_note` é uma nota, não uma zona.
- No binário, `BranchSelectorRange` aparece entre os nomes do formato do arquivo, não entre os da API.

Para ler zonas, o caminho continua sendo o XML do `.als` (`als_transplant.py`).

## Investigação: autenticação do socket

Hoje qualquer processo local pode enviar comandos à porta 9877. Dá para autenticar sem quebrar clientes:

- O servidor só lê `id`, `type` e `params` e ignora outras chaves. Um campo `token` opcional pode, então,
  ser enviado por clientes novos também a servidores antigos.
- O Remote Script criaria o token em um arquivo legível só pelo usuário (modo 0600). Sem a exigência
  ligada, o `live.py` continua como está; com ela ligada, basta acrescentar o campo.
- **Limite:** um programa rodando com o mesmo usuário consegue ler o arquivo. O token protege contra
  outros usuários e contra o navegador, não contra código local malicioso.

## Perguntas em aberto

1. **Teste no Live.** (a) Você reinicia o Live com o set de teste e eu rodo os testes; (b) você autoriza que eu
   reinicie; (c) fica para depois. Recomendo (a).
2. **Autenticação do socket.** (a) Token opcional, desligado por padrão; (b) token obrigatório, com ajuste no
   `live.py`; (c) não fazer. Recomendo (a).
3. **CI no fork.** (a) Você confere a aba Actions e habilita os workflows, se estiverem bloqueados;
   (b) seguimos só com testes locais. Recomendo (a).
4. **Envelopes em devices dentro de chains.** (a) Estender `chain_path` aos comandos de envelope;
   (b) deixar como está até haver um caso real. Recomendo (b).

---

## Brief original — fork do livemcp: instalar do código atual e evoluir o que o live set precisa

Para uma sessão do Claude Code, aberta em `~/workspaces/music`. Roda **em paralelo** com outra sessão
que mexe na User Library (`tools/als/`, `docs/dados/`): **não escrever nada na User Library**
(nem commit, nem arquivo). Tudo desta sessão fica no fork.

Contexto do uso atual (leitura): `~/Music/Ableton/User Library/tools/als/docs/teste-macro-fracionaria.md`
(seção "livemcp: vale manter?") e `~/Music/Ableton/User Library/tools/resynth/` (`live.py` usa o socket
do Remote Script direto; `docs/experimento-baixo-1.md`, seção "Gravação pela API").

### Situação

- Upstream: https://github.com/alaarab/livemcp (MIT, um mantenedor, ativo; último commit 2026-11-26).
- Instalado hoje: PyPI 1.2.8 (março), com o contorno `uvx --with 'mcp[cli]<2' livemcp@1.2.8`; Remote
  Script em `/Applications/Ableton Live 12 Suite.app/Contents/App-Resources/MIDI Remote Scripts/LiveMCP`.
- O `main` do upstream já corrige o que esbarramos: migração para MCP 2 e a ordem de argumentos do
  `insert_clip_envelope_step`; também `enable_device` e `set_device_parameter` com índice 0.
- Uma issue foi aberta no upstream perguntando sobre PRs e releases (`livemcp-issue.md` ao lado deste
  brief). **Não abrir PR no upstream** até haver resposta; tudo fica no fork.

### Passos

1. **Fork:** `gh repo fork alaarab/livemcp --clone` dentro de `~/workspaces/music` (conta `ahofty`;
   se o `gh` não estiver autenticado, peça ao Alexandre). Mover este brief para o fork como
   `FORK.md` (é o diário do fork: o que mudou, por quê, estado). Commitar.
2. **Instalar a partir do fork, em commit fixo**, no lugar do PyPI: Remote Script atualizado (`--install`)
   e servidor MCP registrado no Claude Code em escopo local apontando para o fork. Documentar em
   `FORK.md` como instalar, atualizar e voltar à versão anterior.
   - Conferir que o contorno `mcp[cli]<2` não é mais necessário e que o bug da envelope sumiu
     (com o **set de teste** `~/tmp-als/teste-resynth/`, nunca o set real).
   - `tools/resynth/live.py` chama o Remote Script pelo socket: confirmar que os comandos que ele usa
     continuam iguais (só leitura do código; se algo mudou, anotar em `FORK.md`, não corrigir lá).
3. **Funcionalidades novas**, uma branch e um PR **no fork** por item, com testes (o projeto tem suíte;
   testes que precisam do Live são opt-in e usam só o set de teste):
   1. `find_clips`: busca por regex no nome dos clips em todas as tracks/cenas; retorna track (índice e
      nome), cena (índice **1-based** e nome), nome do clip, MIDI/áudio, comprimento, loop.
   2. Leitura de notas respeitando o loop (`loop_start`/`loop_end`), como opção, sem mudar o padrão atual.
   3. `record_track_to_slot`: empacota a sequência de gravação descoberta no resynth (armar só a track
      de gravação, rota de entrada pela track de origem `Post Mixer`, monitor Off, disparar o clip de
      origem e `trigger_record` com a cena selecionada); devolve o caminho do arquivo gravado.
   4. Endereçar devices dentro de chains de rack (caminho track → device → chain → device…), ao menos
      para `get_device_parameters`/`set_device_parameter`, e listar os devices de cada chain em
      `get_rack_chains`.
   5. **Só investigar e reportar** (sem implementar): se a Live API expõe as zonas do chain selector
      (`BranchSelectorRange`) e um jeito de autenticar o socket local sem quebrar clientes.
4. Ao fim de cada item: mesclar no `main` do fork, reinstalar o commit novo e anotar em `FORK.md`.

### Regras

- Nada na User Library nem em `~/Music/LIVESet`. Live só com o set de teste; Control Surface `LiveMCP`
  ligado só durante a sessão.
- Código e commits do fork podem ser em inglês (é projeto de terceiro); `FORK.md` em português.
- Terminar com um resumo e **perguntas em aberto com opções objetivas** no fim do `FORK.md`, e parar.
