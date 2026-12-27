# RapidBot — bot UCI de xadrez para partidas rápidas contra o Stockfish

[![CI](https://github.com/luizfernando1096lf-art/Bot_xadrez/actions/workflows/ci.yml/badge.svg)](https://github.com/luizfernando1096lf-art/Bot_xadrez/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-blue.svg)

RapidBot é um bot de xadrez completo para **partidas rápidas (rapid)** no formato UCI.
Ele usa o **Stockfish 19 em força máxima** como mecanismo de busca, acrescenta um
**livro de aberturas próprio**, um **teto configurável de tempo por lance** e uma
**arena com relógio real** que grava PGNs e um resumo em JSON.

> ### Escopo e honestidade
> Não existe garantia de vitória contra o Stockfish 19 **em força total e com os
> mesmos recursos** — nem mesmo outro Stockfish em força total consegue isso de forma
> confiável. O que o projeto entrega é um bot que vence o Stockfish quando o
> adversário usa o **limitador oficial de força** (`UCI_LimitStrength`/`UCI_Elo`) ou
> uma configuração de recursos menor. A configuração padrão da arena é:
>
> - **RapidBot:** Stockfish 19 sem limitador, 8 threads, hash 512 MB, teto de 2 s/lance,
>   livro de aberturas ligado.
> - **Adversário:** Stockfish 19 com `UCI_Elo 2800`, 1 thread, hash 64 MB.
> - **Relógio:** `10+0` (10 minutos por lado, sem incremento).
>
> O RapidBot é um **bot construído sobre o Stockfish 19**, não um motor de busca
> original escrito do zero. Se o objetivo fosse vencer o Stockfish em força total e
> com igualdade de condições, nenhum código neste repositório poderia prometer isso.

## Resultados verificados

Partidas reais disputadas pela arena, com relógio e PGNs salvos em [`games/`](games/).
Nesta máquina (Ryzen 7 5700X, 8 núcleos/16 threads, 64 GB de RAM):

**Partidas 10+0 pela arena, configuração padrão, adversário `UCI_Elo 2800` (1 thread, 64 MB):**

| # | Cores do RapidBot | Resultado | Motivo | Lances | Tempo usado (RapidBot / Stockfish) | PGN |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | brancas | **1-0** | xeque-mate | 77 | 70,1 s / 593,0 s | [`g01`](games/20261225-161304_g01_10+0_vs_elo2800.pgn) |
| 2 | pretas | **0-1** | xeque-mate | 106 | 94,0 s / 599,0 s | [`g02`](games/20261225-161304_g02_10+0_vs_elo2800.pgn) |

**Placar: RapidBot 2 × 0 Stockfish (UCI_Elo 2800)** — duas vitórias por xeque-mate,
uma de brancas e uma de pretas. Resumo completo, configuração e tempos:
[`20261225-161304_summary.json`](games/20261225-161304_summary.json).

Comandos usados (os padrões da arena, com semente para aberturas reproduzíveis):

```powershell
python arena.py --games 2 --time-control 10+0 --seed 2026
```

A partida inteira levou cerca de 22 minutos em tempo real porque o Stockfish
adversário gastou quase todo o relógio de 10 minutos dele (o RapidBot usou 70 s e
94 s). Em 3+0, uma verificação anterior com teto de 1 s/lance também terminou em
vitória por xeque-mate (81 lances, 1-0). Contra `UCI_Elo 1320` a vitória é ainda mais
folgada. Esses resultados valem para as condições acima; veja
[Limitações e transparência](#limitações-e-transparência).

## Como funciona

1. `bot_uci.py` inicia o wrapper UCI (`chessbot/uci.py`), que sobe o Stockfish 19
   como backend já em força total (`UCI_LimitStrength=false`, `Skill Level=20`).
2. Em lances de abertura, o wrapper consulta primeiro um livro Polyglot opcional e
   depois o livro interno de 25 linhas (pesos sorteados). Se achar o lance, responde
   `bestmove` sem consultar o Stockfish; o relógio cobra apenas o tempo de resposta.
3. Fora do livro, o wrapper repassa `position` e `go` ao Stockfish. Em buscas com
   relógio, acrescenta `movetime min(Max Think Time, tempo_restante/2)` para não
   queimar minutos em posições tranquilas. Ainda assim, o relógio mandante é o da
   arena/GUI.
4. A arena (`arena.py`) controla o relógio dos dois lados, detecta estouro de tempo,
   lances ilegais, empates e xeque-mate, e grava cada partida com comentários
   `[%clk ...]` e um JSON com a configuração e o resultado.
5. O wrapper responde `stop`, `quit`, `isready` durante busca e `ponderhit`, então
   funciona como engine normal em GUIs UCI (Arena, CuteChess, Banksia, etc.).

## Instalação

Requisitos: Python 3.10+ e conexão com a internet apenas para baixar o Stockfish.

```powershell
git clone https://github.com/luizfernando1096lf-art/Bot_xadrez.git
cd Bot_xadrez
python -m pip install -r requirements.txt
python setup_engine.py
```

`setup_engine.py` baixa o Stockfish 19 (release oficial `sf_19`) para `engine/` e
confere o handshake UCI. Se já existir um executável válido, não baixa de novo; use
`python setup_engine.py --force` para substituí-lo. O binário do Stockfish não é
versionado no Git (tem ~100 MB); só o código e os arquivos de licença/autores ficam
no repositório, e o download é feito pelo script oficial do projeto.

No Windows, se o comando `python` não existir, use `py`; nos exemplos abaixo troque
`python` por `py` se necessário. Em Linux/macOS, use `python3`.

## Uso rápido

### Arena: partidas com relógio real

```powershell
# Padrão: 2 partidas 10+0, cores alternadas, adversário Stockfish UCI_Elo 2800
python arena.py

# Uma partida rápida de verificação (não é 10+0 de verdade, mas termina em ~15 s)
python arena.py --games 1 --time-control 0.5+0 --opponent-elo 1320 `
  --opponent-threads 4 --threads 4 --hash 32 --max-time 100 --opponent-hash 16

# Exigir vitória no placar (código de saída 1 se não vencer)
python arena.py --games 2 --time-control 10+0 --require-win
```

O padrão `10+0` é uma partida rápida de verdade e leva vários minutos em tempo real
porque o Stockfish adversário também usa o relógio dele. Cada partida gera:

- `games/<id>_g01_10+0_vs_elo2800.pgn` — PGN com relógios por lance;
- `games/<id>_summary.json` — configuração completa, resultado e tempos usados.

Saída típica da arena (resumida):

```text
==============================================================================
 RapidBot 1.0.0 vs Stockfish (UCI_Elo 2800, 1 thread)
 Ritmo: 10+0 | partidas: 2 | cores do bot: alternate
 RapidBot: 8 threads, hash 512 MB, teto 2000 ms/lance, livro=sim
==============================================================================
...
 RESULTADO: RapidBot 2 x 0 Stockfish | 0 empate(s) | placar do bot: 2/2
```

### Ajustar a força do adversário

| Objetivo | Comando |
| --- | --- |
| Adversário mais fraco (iniciante) | `python arena.py --opponent-elo 1320` |
| Intermediário | `python arena.py --opponent-elo 2000` |
| Padrão forte, mas vencível | `python arena.py --opponent-elo 2800` |
| Quase força total | `python arena.py --opponent-elo 3190` |
| Força total (sem limitador) | `python arena.py --opponent-full` |

`--opponent-elo` aceita de 1320 a 3190 (limites do Stockfish 19). Em
`--opponent-full`, o adversário joga sem `UCI_LimitStrength`; espere empates ou
derrotas com recursos iguais. A opção aceita `--opponent-threads` e
`--opponent-hash` para mudar os recursos dele.

Outros parâmetros da arena:

```text
--games N              número de partidas (padrão 2)
--time-control M+S     minutos + segundos de incremento (padrão 10+0)
--bot-color alternate|white|black
--threads N            threads do RapidBot (padrão: metade dos lógicos, máx. 16)
--hash MB              hash do RapidBot (padrão 512)
--max-time MS          teto por lance do RapidBot; 0 desliga (padrão 2000)
--no-book              desliga o livro do RapidBot
--book ARQUIVO.bin     livro Polyglot opcional
--seed N               semente para aberturas reproduzíveis
--out-dir PASTA        pasta de saída (padrão games/)
--quiet                não imprime os lances
--require-win          retorna 1 se o bot não tiver mais vitórias que derrotas
```

### Usar como engine em uma GUI UCI

Em Arena, CuteChess, Banksia, LucasChess etc., cadastre uma engine com:

- **Comando:** `C:\caminho\para\python.exe` (descubra com `python -c "import sys; print(sys.executable)"`)
- **Argumentos:** `C:\caminho\Bot_xadrez\bot_uci.py --engine C:\caminho\Bot_xadrez\engine\stockfish.exe --threads 8 --hash 512 --max-time 2000`
- **Protocolo:** UCI
- **Ritmo:** `10+0` (ou outro rapid de sua preferência)

O diretório de trabalho pode ser qualquer um: o script encontra o pacote `chessbot`
e o Stockfish em `engine/` a partir da própria localização. O RapidBot anuncia as
opções `Threads`, `Hash`, `Move Overhead`, `Max Think Time`, `OwnBook` e `BookFile`.
Ele **não** anuncia `UCI_LimitStrength`/`UCI_Elo`; opções desconhecidas são ignoradas
para que o próprio bot não seja enfraquecido por engano.

Para reproduzir a configuração padrão da arena numa GUI, configure a engine
adversária Stockfish com `UCI_LimitStrength=true`, `UCI_Elo=2800`, `Threads=1` e
`Hash=64`. Nem toda GUI expõe essas opções; nesse caso use `arena.py`.

## Livro de aberturas

- **Livro interno:** 25 linhas curtas e sólidas (italiana, dois cavalos, Ruy Lopez,
  escocesa, siciliana Najdorf/Dragão, Caro-Kann, francesa, Pirc, gambito da dama,
  catalã, Londres, índia do rei, Nimzo-índia, inglesa, reti, eslava, escandinava,
  etc.), com escolha ponderada e aleatória entre continuações.
- O livro só é usado enquanto a partida segue exatamente o prefixo de alguma linha.
  Assim que o adversário desvia, o Stockfish 19 em força total assume.
- Todas as linhas são validadas lance a lance na construção do livro; há testes que
  percorrem o livro com dezenas de sementes.
- **Polyglot opcional:** `--book caminho.bin` ou `setoption name BookFile value ...`.
  O livro externo tem prioridade; se não houver entrada para a posição, o livro
  interno é consultado como reserva. Entradas ilegais são descartadas.
- Em modo de análise (`go infinite`, `go depth`, `go nodes`, `go mate`, `go perft`,
  `go searchmoves`) o livro não é usado.

## Opções UCI do RapidBot

| Opção | Tipo | Padrão | Descrição |
| --- | --- | --- | --- |
| `Threads` | spin 1–1024 | metade dos lógicos, máx. 16 | threads do Stockfish backend |
| `Hash` | spin 16–33554432 | 512 | hash em MB |
| `Move Overhead` | spin 0–5000 | 30 | margem de segurança em ms |
| `Max Think Time` | spin 0–60000 | 2000 | teto de ms por lance; 0 desliga |
| `OwnBook` | check | true | usa livro interno/Polyglot |
| `BookFile` | string | vazio | caminho de livro Polyglot `.bin` |

### Como o teto de tempo é aplicado

Quando recebe um `go` com relógio (`wtime`/`btime`), sem `movetime`, `depth`,
`nodes`, `mate`, `perft`, `searchmoves`, `infinite` ou `ponder`, o wrapper envia ao
backend o mesmo `go` acrescido de `movetime min(Max Think Time, tempo_restante/2)`.
Se o relógio estiver em apuros (menos de 4× o `Move Overhead`), o Stockfish decide
sozinho. Isso mantém o bot forte em ritmo rápido sem deixá-lo pensar 15 segundos no
primeiro lance. Use `--max-time 0` (ou `Max Think Time=0`) para o gerenciamento de
tempo nativo do Stockfish.

## Testes

```powershell
python -m pip install -r requirements-dev.txt
python -m pytest -q
```

A suíte cobre configuração/relógio, validação do livro interno, livro Polyglot
sintético, extração dos arquivos do Stockfish, handshake UCI, opções, `stop`/`isready`
durante busca, teto de tempo, análise sem livro, placar/forfeit e uma partida curta
completa com PGN e JSON (marcada como `integration`). Na última execução local:
**44 testes passaram**. O workflow [`ci.yml`](.github/workflows/ci.yml) roda os
mesmos testes no GitHub Actions (Ubuntu + Python 3.13), baixando o Stockfish 19 pelo
`setup_engine.py`.

## Estrutura do projeto

```text
Bot_xadrez/
├── .github/workflows/ci.yml # CI: testes no GitHub Actions
├── bot_uci.py              # entrada UCI (engine para GUIs)
├── arena.py                # entrada da arena de partidas
├── setup_engine.py         # baixa/verifica o Stockfish 19 em engine/
├── chessbot/
│   ├── config.py           # configurações, TimeControl, localização do Stockfish
│   ├── engine.py           # cliente UCI via subprocesso/stdout
│   ├── book.py             # livro interno + leitura de Polyglot
│   ├── uci.py              # wrapper RapidBot (backend Stockfish + livro + teto)
│   └── arena.py            # relógio, regras, PGN, resumo JSON
├── engine/
│   ├── Stockfish-Copying.txt / Stockfish-AUTHORS  # avisos GPLv3 do Stockfish
│   └── stockfish.exe       # NÃO versionado; baixado por setup_engine.py
├── games/                  # PGNs e resumo da partida 2 x 0 verificada
├── tests/                  # pytest
├── LICENSE                 # MIT (código original do projeto)
├── THIRD_PARTY_NOTICES.md  # aviso sobre o Stockfish (GPLv3, processo separado)
├── requirements.txt
├── requirements-dev.txt    # dependências de teste (pytest)
└── pyproject.toml
```

## Limitações e transparência

- **Força total não é garantida.** Contra o Stockfish 19 sem limitador e com os
  mesmos recursos, o resultado realista é empate ou derrota; use `--opponent-full`
  apenas para medir isso.
- **O backend é o Stockfish 19.** O valor agregado está no wrapper UCI, no livro, no
  controle de tempo, na arena com relógio/PGN e nos testes. Não há rede neural nem
  busca própria implementada do zero.
- **A arena não aceita empates por acordo nem desistência.** Joga até xeque-mate,
  afogamento, material insuficiente, regras de repetição/50 lances ou estouro de
  tempo. Repetições tripla/50 lances são tratadas como empate automaticamente.
- **Relógio:** o tempo de inicialização dos processos não é cobrado do relógio; cada
  lance debita o tempo real de resposta medido por `perf_counter` (um lance de livro
  custa só esse tempo, normalmente frações de segundo), com folga de 20 ms para
  latência de sistema. A GUI, se usada, aplica o relógio dela.
- **Licenças:** o Stockfish é GPLv3 (arquivos de licença em `engine/`); o código
  Python original deste projeto é MIT (veja [`LICENSE`](LICENSE) e
  [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md)).

## Licença

O código original deste repositório (wrapper UCI, livro de aberturas, arena, scripts
e testes) está sob a **licença MIT** — veja [`LICENSE`](LICENSE).

O **Stockfish 19** é um projeto separado, licenciado sob **GPLv3**, e não é
redistribuído neste repositório: `setup_engine.py` baixa o executável do release
oficial e o RapidBot o executa como processo separado via UCI. Detalhes em
[`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md).
