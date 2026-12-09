# Histórico de alterações

## 2026-12-04 — BioVision 0.6.0.dev1

- Agrupados os controlos ROI e uniformizados os estilos de ação e foco. Os ensaios verificam contraste, dimensões e visibilidade dos botões.
- Auditoria transacional no restauro versionado. A criação de cópias valida a permissão no serviço e utiliza modo POSIX restrito para os ficheiros.
- A gestão de contas regista a intenção antes de modificar a base de contas.
- Reduzido o acoplamento de leitura de campos e removido o estado duplicado do nome da fotografia ativa.
- Cobertura global de 90% atingida em Windows e Ubuntu com Xvfb. Atualizado o limite no workflow de CI.

## 2026-12-04 — BioVision 0.6.0.dev0

- Corrigidos os cálculos de geometria transitórios da galeria e a visibilidade do login.
- Separadas as vistas, a navegação, a sessão e a submissão. O estado tipado guarda a seleção, a revisão e os polígonos.
- Verificações no serviço de submissão, temporários POSIX restritos e eventos recuperáveis com o par clínico. O ponto de controlo deteta truncamento do trilho. A verificação lê linha a linha e os ensaios validam falhas de escrita e reutilização de identificadores.
- Formulário e ações ajustados a ecrãs menores, mapa anatómico dimensionado, estilos comuns e perfis apresentados em português.
- Renderização limitada à área visível, validação de cores com histograma e cancelamento de miniaturas em fila.
- Cobertura global de 85% em Windows e integração gráfica nos modos Xvfb. Metadados centralizados e instalação do wheel num ambiente limpo.
- Compilação de desenvolvimento. Evidência, matriz e critérios pendentes em [Consolidação do BioVision](docs/CONSOLIDACAO_BIOVISION.md).


## 2026-12-03 — BioVision v0.4.0: identidade de imagens, recuperação bloqueada e backups versionados

- **Ficheiros:** `services/image_service.py`, `services/transaction_service.py`, `services/backup_service.py`, `ComentarioEspecialista.py`, `tests/`, `pyproject.toml`, `.github/workflows/quality.yml`, `README.md`, `docs/`.
- **Problemas tratados:** um registo específico de uma fotografia podia deixar de ser escolhido depois de desaparecer uma colisão; a recuperação libertava os bloqueios antes de concluir um rollback; faltava retenção de revisões coordenadas JSON/máscara.
- **Alterações:** registos específicos da imagem têm precedência estável; a galeria cria um índice de nomes-base numa passagem; recuperação bloqueia JSON, máscara e backup em ordem determinística durante validação, substituição, rollback e cleanup; criado serviço de backups com hashes JSON/PNG, retenção configurável e restauro transacional. O envio cria automaticamente uma cópia da revisão anterior quando o par existente é íntegro.
- **Testes adicionados:** colisão removida, índice de nomes-base, contenção interprocesso em recuperação, gravações multiprocessing com deteção de conflito e cópia/retenção/corrupção/restauro de revisões.
- **Validação:** 93 testes e 12 subtestes aprovados, cobertura global 52%, Ruff, mypy e compilação aprovados; `pip-audit` sem vulnerabilidades conhecidas. O gate de 80% está configurado, mas não satisfeito.
- **Limitações:** UUID persistente para renomeações não está implementado; não há autenticação, autorização, audit trail clínico nem cifragem. Restauro de backup existe no serviço, mas ainda não tem fluxo de interface autenticado. A meta de 80% de cobertura e a modernização/refatorização integral permanecem por cumprir.

## 2026-12-03 — Ferramentas de zoom, deslocamento e histórico ROI

- **Ficheiros:** `ComentarioEspecialista.py`, `tests/test_coordinate_service.py`, `README.md`, `docs/RELATORIO_TECNICO.md`.
- **Problema resolvido:** o editor não disponibilizava zoom, deslocamento nem anulação/refação de alterações ROI, apesar de a transformação geométrica já suportar essas operações.
- **Funcionalidade afetada:** anotação manual das cinco categorias ROI.
- **Justificação técnica:** ligados controlos de ampliar/reduzir/ajustar, zoom pela roda do rato, deslocamento com botão do meio, atalhos de teclado e histórico por categoria. O zoom mantém o ponto sob o ponteiro e a vista transformada persiste ao alternar categorias; as alterações a cada traço e à limpeza podem ser anuladas/refeitas sem alterar o formato legado das coordenadas.
- **Testes executados:** `python -m pytest -v --cov=ComentarioEspecialista --cov=services --cov-report=term-missing` — 83 testes e 12 subtestes aprovados, cobertura conjunta 49%; Ruff, mypy e compilação aprovados.
- **Limitações:** não inclui edição individual de vértices nem validação visual em dispositivo tátil; zoom máximo limitado a 4×.

## 2026-12-03 — Integridade de transações, coordenadas e proporção das imagens

- **Ficheiros:** `ComentarioEspecialista.py`, `services/`, `tests/`, `.github/workflows/quality.yml`, `docs/`, `README.md`.
- **Problemas resolvidos:** imagens com o mesmo nome-base podiam partilhar registos; JSON e máscara podiam divergir durante uma gravação interrompida; journals de recuperação rejeitavam caminhos absolutos válidos; cleanup falhava quando um alvo ainda não tinha cópia anterior ou podia apresentar um commit concluído como falha de gravação.
- **Funcionalidades afetadas:** associação imagem/JSON/máscara, submissão clínica, recuperação no arranque, deteção de alterações concorrentes, proporções/coordenadas ROI e fluidez de carregamento da galeria.
- **Justificação técnica:** associação explícita por fotografia, bloqueio de registos legados ambíguos, staging e journal com rollback/recuperação, fingerprints e bloqueios por ficheiro, validação de máscaras e mapeamento reversível de coordenadas. O editor ajusta fotografias ao canvas sem distorção e mantém coordenadas ROI históricas 1280×720. Falhas de limpeza pós-commit são comunicadas como dados já guardados com recuperação pendente. A galeria descodifica miniaturas em até dois workers e só atualiza widgets no thread Tk.
- **Testes executados:** 79 testes e 12 subtestes aprovados; cobertura global 48% (módulo principal 20%; serviços aproximadamente 91%); `ruff check`, `ruff format --check`, `mypy services`, compilação, `pip-audit -r requirements.txt`, Bandit e construção do wheel aprovados. Bandit reportou um aviso B606 de baixo risco no arranque do teclado virtual Windows.
- **Compatibilidade:** mantém as chaves JSON, cores RGB e prioridade histórica das máscaras; colisões passam a ter nomes de registo distintos e JSON legado ambíguo é bloqueado em vez de atribuído automaticamente.
- **Limitações:** autenticação, autorização, cifragem, auditoria clínica, virtualização completa, benchmarks e validação visual/clínica não foram concluídos. A cobertura não atinge o alvo global do projeto. Sem `.git`, não foi criada branch nem commit.

## 2026-12-03 — Galeria responsiva e gesto de deslocamento

- **Ficheiros:** `ComentarioEspecialista.py`, `tests/test_gallery_scrolling.py`, `README.md`.
- **Problema resolvido:** a galeria limitava-se a seis colunas, deixando espaço vazio em ecrãs largos, e não permitia deslocamento por gesto de arrastar.
- **Funcionalidade afetada:** apresentação e navegação entre fotografias.
- **Justificação técnica:** cartões reorganizados conforme a largura do canvas; arrastar verticalmente desloca a galeria e o toque/clique sem arrasto continua a selecionar uma fotografia.
- **Testes executados:** `python -m pytest -q` — 29 testes e 5 subtestes aprovados; `ruff check .` e `mypy services` aprovados.
- **Compatibilidade:** mantém a navegação por roda, barra e teclado, bem como a seleção e o fluxo de anotação.

## 2026-12-03 — Navegação da galeria por scroll

- **Ficheiros:** `ComentarioEspecialista.py`, `tests/test_gallery_scrolling.py`, `README.md`.
- **Problema resolvido:** a roda do rato não percorria a lista das miniaturas, e a barra vertical era estreita no ecrã tátil/de alta resolução.
- **Funcionalidade afetada:** navegação entre fotografias disponíveis.
- **Justificação técnica:** adicionada navegação com roda do rato, barra vertical alargada e teclas Page Up/Page Down/Home/End. A galeria também passou a reorganizar os cartões pela largura disponível e a aceitar arrasto vertical.
- **Testes executados:** testes unitários dos eventos de scroll e navegação por teclado, complementados pelos testes responsivos e de arrasto.
- **Compatibilidade:** seleção de fotografias e fluxo de anotação permanecem inalterados.

## 2026-12-02 — Galeria de fotografias clicáveis

- **Ficheiros:** `ComentarioEspecialista.py`, `services/image_service.py`, `services/json_repository.py`, `tests/`, `README.md`.
- **Problema resolvido:** a galeria só listava imagens PNG que já tivessem JSON e campo de comentário, pelo que fotografias recém-capturadas ou sem anotação não apareciam.
- **Funcionalidade afetada:** descoberta de fotografias e início/continuação do fluxo de anotação.
- **Justificação técnica:** lista diretamente imagens suportadas na pasta e mostra miniaturas clicáveis numa galeria com scroll; registos novos são criados atomicamente no primeiro envio do formulário, sem criar informação clínica fictícia.
- **Testes executados:** 23 testes aprovados; cobertura global dos serviços 89%, incluindo listagem de imagens (100%) e criação de registo novo; `ruff`, `mypy` e `pip-audit` aprovados.
- **Compatibilidade:** mantém nomes JSON e comportamento de edição de registos existentes; ignora apenas PNG derivados com sufixo `_mixed_roi`.
- **Impacto:** permite selecionar e anotar fotografias novas; a captura continua a pertencer ao componente de aquisição BioVision, não a esta aplicação.

## 2026-12-02 — Correções P0 e serviços de suporte

- **Ficheiros:** `ComentarioEspecialista.py`, `bv.bat`, `assets/__init__.py`, `services/`, `tests/`, `requirements.txt`, `pyproject.toml`, `README.md`, `docs/`.
- **Problemas resolvidos:** campo de momento de captura lia o apósito; campos clínicos editáveis não eram gravados; listas ROI vazias não persistiam; categoria da máscara era inferida por igualdade entre listas; estados anatómicos e máscaras eram partilhados entre instâncias.
- **Funcionalidades afetadas:** formulário clínico, gravação JSON, máscaras e galeria.
- **Justificação técnica:** validação sem interface, identificadores explícitos de ROI e gravação temporária com cópia de segurança, mantendo as chaves JSON existentes e preservando campos desconhecidos.
- **Testes executados:** `pytest --cov=services --cov-report=term-missing` — 19 aprovados, cobertura global dos serviços 88% (validação 88%, repositório 87%, máscaras 91%); `ruff check .` e `mypy services` aprovados; `pip-audit -r requirements.txt` sem vulnerabilidades conhecidas. Bandit reporta uma ocorrência baixa B606 no arranque do teclado virtual via caminho fixo do Windows; sem input controlável pelo utilizador. Não foram usados dados reais de pacientes.
- **Compatibilidade:** sem migração de esquema; gravação passa a incluir listas ROI vazias para representar remoções intencionais. Foi preservada uma cópia do módulo original no diretório de artefactos da sessão, fora da distribuição do projeto.
- **Limitações:** sem branch Git porque a pasta de trabalho não contém `.git`; UI comercial, auditoria clínica/regulamentar e medições de desempenho não foram concluídas.
