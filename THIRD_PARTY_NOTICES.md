# Avisos de terceiros

## Stockfish 19

O RapidBot **não incorpora código-fonte do Stockfish**. O script `setup_engine.py`
baixa o executável oficial do Stockfish 19 e o wrapper UCI o executa como um
processo separado, comunicando-se pelo protocolo UCI via stdin/stdout.

- Projeto: <https://github.com/official-stockfish/Stockfish>
- Release usado: `sf_19`
- Licença do Stockfish: **GNU General Public License v3.0**
- Cópia da licença e autores distribuídos com o executável: `engine/Stockfish-Copying.txt`
  e `engine/Stockfish-AUTHORS`

O código original deste repositório (wrapper UCI, livro de aberturas, arena e testes)
é licenciado sob a licença MIT — veja [`LICENSE`](LICENSE).
