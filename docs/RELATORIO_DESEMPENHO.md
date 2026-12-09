# Relatório de desempenho — BioVision 0.6.0.dev0

## Ambiente e método

Ubuntu 24.04 em WSL2, kernel 6.18.58.1, AMD Ryzen 7 7800X3D, 16 processadores
lógicos e 15 559 MiB de memória visível no convidado. Python 3.12.3, Pillow
10.2.0, NumPy 1.26.4 e OpenCV 4.6.0 em ambas as execuções. São as versões
disponíveis no ambiente Ubuntu utilizado para o benchmark.

O [programa de medição](../tests/benchmark_biovision.py) gerou um JPEG
determinístico válido de 960 × 540 e 288 022 bytes. Criou ficheiros com o
mesmo conteúdo e nomes e identidades distintos. A descodificação foi
medida numa fotografia de cada coleção. A primeira associação tem uma
amostra por tamanho. As restantes operações têm cinco amostras, exceto
a verificação do trilho, com três. A criação dos conjuntos não conta para
as medições de latência. Os valores de CPU e os registos brutos estão nos
resultados [antes](benchmark-antes.json) e [depois](benchmark-depois.json).

## Imagens e persistência

| Operação | Antes (ms) | Depois (ms) |
|---|---:|---:|
| Importação dos módulos, uma amostra | 875,495 | 720,161 |
| Abertura e conversão RGB do JPEG | 5,989 | 5,125 |
| Renderização 4× num viewport de 1 920 × 1 080 | 438,334 | 32,398 |
| Geração e validação de máscara PNG | 5 226,531 | 82,218 |
| Transação isolada JSON/PNG | 45,565 | 45,495 |

| Fotografias | Índice antes (ms) | Índice depois (ms) | Associação antes (ms) | Associação depois (ms) | Miniatura antes (ms) | Miniatura depois (ms) |
|---:|---:|---:|---:|---:|---:|---:|
| 10 | 0,088 | 0,069 | 9,549 | 26,065 | 8,774 | 11,262 |
| 100 | 0,726 | 0,775 | 50,220 | 39,258 | 7,416 | 10,235 |
| 500 | 4,441 | 5,013 | 181,334 | 214,319 | 9,255 | 15,013 |
| 1 000 | 9,854 | 9,380 | 324,491 | 380,492 | 7,990 | 11,657 |
| 5 000 | 63,379 | 56,385 | 2 165,700 | 1 941,769 | 10,719 | 9,144 |

## Auditoria

| Eventos | Verificação antes (ms) | Verificação depois (ms) | Acrescentar antes (ms) | Acrescentar depois (ms) |
|---:|---:|---:|---:|---:|
| 100 | 1,410 | 14,048 | 10,736 | 13,923 |
| 1 000 | 15,670 | 21,899 | 26,470 | 15,812 |
| 10 000 | 161,329 | 141,627 | 144,750 | 18,105 |
| 100 000 | 1 418,602 | 1 428,401 | 1 458,830 | 18,568 |

O pico RSS total passou de 313 992 para 179 792 KiB. A versão atual retém
os identificadores verificados e lê o trilho linha a linha quando outra instância
altera o ficheiro. A escrita do ponto de controlo acrescenta custo constante
e a verificação completa continua a percorrer todos os eventos. A medição
de anexação usa uma única instância após verificação.

A importação de módulos e a geração de uma miniatura não medem o tempo
até à abertura da janela ou à primeira miniatura visível. A transação
isolada não mede a submissão clínica completa. A comparação não inclui
latência de interação Tk nem evolução de memória em sessões prolongadas.
