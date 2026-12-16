# Brief — fork do livemcp: instalar do código atual e evoluir o que o live set precisa

Para uma sessão do Claude Code, aberta em `~/workspaces/music`. Roda **em paralelo** com outra sessão
que mexe na User Library (`tools/als/`, `docs/dados/`): **não escrever nada na User Library**
(nem commit, nem arquivo). Tudo desta sessão fica no fork.

Contexto do uso atual (leitura): `~/Music/Ableton/User Library/tools/als/docs/teste-macro-fracionaria.md`
(seção "livemcp: vale manter?") e `~/Music/Ableton/User Library/tools/resynth/` (`live.py` usa o socket
do Remote Script direto; `docs/experimento-baixo-1.md`, seção "Gravação pela API").

## Situação

- Upstream: https://github.com/alaarab/livemcp (MIT, um mantenedor, ativo; último commit 2026-11-26).
- Instalado hoje: PyPI 1.2.8 (março), com o contorno `uvx --with 'mcp[cli]<2' livemcp@1.2.8`; Remote
  Script em `/Applications/Ableton Live 12 Suite.app/Contents/App-Resources/MIDI Remote Scripts/LiveMCP`.
- O `main` do upstream já corrige o que esbarramos: migração para MCP 2 e a ordem de argumentos do
  `insert_clip_envelope_step`; também `enable_device` e `set_device_parameter` com índice 0.
- Uma issue foi aberta no upstream perguntando sobre PRs e releases (`livemcp-issue.md` ao lado deste
  brief). **Não abrir PR no upstream** até haver resposta; tudo fica no fork.

## Passos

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

## Regras

- Nada na User Library nem em `~/Music/LIVESet`. Live só com o set de teste; Control Surface `LiveMCP`
  ligado só durante a sessão.
- Código e commits do fork podem ser em inglês (é projeto de terceiro); `FORK.md` em português.
- Terminar com um resumo e **perguntas em aberto com opções objetivas** no fim do `FORK.md`, e parar.
