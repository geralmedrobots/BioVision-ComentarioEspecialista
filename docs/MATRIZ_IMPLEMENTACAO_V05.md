# BioVision v0.5.0 — matriz de implementação

## Baseline verificada

- Ambiente: Windows 11 Home, Python 3.13.7; Pillow 13.0.0, NumPy 2.5.5,
  OpenCV 4.14.0.94, pytest 9.2.0, Ruff 0.17.6 e mypy 2.4.1.
- Execução inicial antes de alterações: 99 testes e 12 subtestes aprovados;
  cobertura global 55% e `ComentarioEspecialista.py` 24%.
- A falha de rename descrita na auditoria independente não se reproduziu no
  Windows disponível. Associações históricas v1 podem conter `st_ctime_ns`,
  que é mutável em renomeações POSIX; a identidade v2 usa identidade do
  ficheiro mais SHA-256 e a migração legada não exige esse timestamp.
- Não existe repositório Git nesta pasta. `BioVision-v0.4.0-backup.zip` foi
  copiado de `BioVision-v0.4.0.zip`; ambos têm SHA-256
  `E7DA60737FD0C5D5ED23D48003997035698B21E00972395F306FDCF5D8C4002B` e
  passaram na verificação ZIP.
- Linux não está disponível para validação nesta sessão. O ZIP de backup é
  recuperável, mas não equivale a uma branch Git.
- Revalidação mais recente: **215 testes aprovados, 1 teste POSIX ignorado em
  Windows e 89 subtestes aprovados**,
  Ruff e verificação de formatação sem erros; mypy sem erros nos 22 ficheiros
  analisados. A cobertura
  medida é 63% global, 27% em `ComentarioEspecialista.py`, 25% em
  `views/account_view.py`, 32% em `views/login_view.py`, 94% em
  `security/auth_service.py`, 86% em `services/audit_service.py`, 95% em
  `services/image_service.py`, 96% em `services/transaction_service.py`,
  100% em `services/clinical_validation.py` e
  `services/coordinate_service.py`, 95% em `services/mask_service.py`,
  95% em `services/mask_worker.py`, 92% em `controllers/roi_editor.py` e 51%
  em `views/backup_view.py`; continua
  abaixo da meta global obrigatória e não representa validação gráfica.
- O scan Bandit completo terminou com um finding LOW, confiança
  MEDIUM, associado à abertura do Teclado Virtual local via `os.startfile` em
  `ComentarioEspecialista.py:1319`; não encontrou findings MEDIUM/HIGH.
  `pip-audit -r requirements.txt` e `pip-audit -r requirements-dev.lock`
  não encontraram vulnerabilidades conhecidas após atualizar o `certifi`
  vulnerável no lock de desenvolvimento.

## Matriz

| ID | Problema e ficheiros-alvo | Implementação / testes / critério de aceitação | Estado inicial |
|---|---|---|---|
| BV501 | Identidade de rename; `services/image_service.py` | UUID persistente, identidade de ficheiro e fingerprint; testes de rename, reinício, extensões, Unicode e par JSON/máscara. Sem reatribuição ambígua. | Em curso; cobertura do serviço em 95% e regressões Windows passam, Linux pendente |
| BV502 | Substituição com mesmo nome; `services/image_service.py`, gravação GUI | Fingerprint validado na resolução e antes da submissão; testes de substituição, inclusive mesmo tamanho/data e duas instâncias. | Em curso; substituição e validação na gravação testadas; corrida entre processos ao criar identidade é serializada e o processo obsoleto recebe conflito; Linux e substituição durante gravação ainda pendentes |
| BV503 | Reassociação manual; `services/image_service.py`, diálogo da galeria | Diálogo com associação ao registo existente ou novo registo independente; preservar ficheiros e exigir confirmação explícita. | Em curso; fluxo principal e testes de identidade passam, autorização no serviço e eventos de início/resultado integrados; validação GUI ainda pendente |
| BV504 | Recuperação concorrente; `services/transaction_service.py` | Injeção de falhas/multiprocessos em preparação, replace, rollback e restore; JSON e máscara coerentes. | Em curso; crash de processo validado em preparação, replace, rollback e restore; recovery confere fingerprints de backups antes do rollback e bloqueia backups corrompidos sem alterar o par; recovery concorrente com submissão é testado |
| BV505 | Janela monolítica; `ComentarioEspecialista.py`, `views/`, `controllers/` | Separação funcional apresentação/coordenação sem migração textual; regressões GUI e de fluxo. | Em curso; editor ROI extraído para controller, janela ainda com 2.865 linhas |
| BV506 | Estado duplicado; `core/application_state.py` e integração GUI | Estado tipado e transições testáveis; testar alterações, submissão e reset de registo. | Em curso; modelo e dirty-state integrados, cobertura de transições incompleta |
| BV507 | Qualidade e contratos; fontes Python | Tipagem, exceções e logging úteis, sem regressões; Ruff/mypy/testes. | Em curso; Ruff e mypy aprovados, arquitetura/typing pendentes |
| BV508 | Identidade local; `security/`, interface de sessão | Provisionamento sem senha padrão, hash forte, sessão/timeout e testes. | Em curso; login e provisionamento iniciais, hashes scrypt, perfis, bloqueio após 5 falhas, gestão local de contas e timeout configurável implementados; eventos de autenticação e gestão de contas no audit trail; validação da interface em execução pendente |
| BV509 | Autorização nas operações; serviços e controladores | Verificações no backend para edição, restore, reassociação e gestão; testes de negação. | Em curso; serviços de restauro e reassociação verificam permissões, gravação GUI exige perfil de especialista e revisor é só de leitura; APIs genéricas de persistência ainda permitem chamadas sem contexto autorizado |
| BV510 | Audit trail; serviço/repositório | Eventos clínicos sem comentários em logs técnicos; integridade e testes de escrita/verificação. | Em curso; ledger encadeado validado no arranque, gravação/submissão clínica, alterações de campos, comentários, ROI, negações de autorização, recuperação, reassociação, autenticação e gestão de contas/cópias integradas; validação operacional completa ainda pendente |
| BV511 | Proteção local; storage/configuração | Permissões temporárias e deployment; sem cifragem incompatível com JSON legado. | Pendente |
| BV512 | Restore gráfico; views/controllers e backup service | Lista validada e restore autenticado transacional; teste de fluxo completo. | Em curso; diálogo lista revisões íntegras, cria cópias e restaura JSON+máscara transacionalmente com confirmação e cópia prévia; autorização administrativa no serviço e testes automatizados de controlo, GUI real pendente |
| BV513 | Redesign gráfico; views/estilos | Layout clínico e navegação real em PT-PT; validar telas e screenshots executadas. | Pendente |
| BV514 | Edição de vértices; `services/polygon_editor.py`, `controllers/roi_editor.py` | Selecionar/mover/inserir/remover vértices e undo/redo; testes geométricos e interação. | Implementado; serviço e controlador (92% de cobertura) testados com widgets simulados, validação gráfica real pendente |
| BV515 | Canvas responsivo; editor ROI | Viewport derivado do tamanho real, proporção e coordenadas preservadas; testes de redimensionamento. | Em curso; viewport acompanha resize, testes dos cinco tamanhos alvo passam; screenshot real e scaling ainda pendentes |
| BV516 | Máscaras fora do thread UI | Snapshot imutável, worker cancelável e recusa de resultado obsoleto; testes de ordenação. | Em curso; geração e validação PNG fora do thread Tk, fila de resultados, prevenção de duplicados, validação de revisão/estado antes do commit, cancelamento cooperativo e encerramento seguro; validação visual/performance pendente |
| BV517 | Cobertura; código de produção | Cobertura significativa >=80%, sem excluir módulos de produção; pytest com threshold. | Pendente |
| BV518 | Windows/Linux | Matriz executada nas duas plataformas; não alegar plataforma sem execução real. | Pendente |
| BV519 | Quality gates | Testes, cobertura, lint, tipos, segurança, dependências, build e smoke test. | Em curso; testes, Ruff/format, mypy, Bandit, pip-audit das dependências declaradas, wheel v0.4.0 e import smoke passam; cobertura atual 63% não satisfaz o limite CI de 80%, matriz GitHub Actions não executada |
| BV520 | Distribuição | Instalação reprodutível, launchers e artefactos testados em ambiente limpo. | Pendente |

O estado só avança para “Implementado” ou “Testado e validado” quando há código
funcional e evidência executada para o critério correspondente. Bloqueios de
plataforma devem ser reportados explicitamente.

## Evidência incremental

- BV514: `services/polygon_editor.py` implementa seleção por tolerância,
  arrasto, inserção na aresta mais próxima, remoção com limite mínimo de três
  vértices e preservação do formato legado de coordenadas. Os controlos foram
  ligados ao editor Tkinter e as alterações passam pelo histórico undo/redo e
  pela validação de máscara antes de serem aceites.
- A apresentação e interação do editor foram extraídas de
  `ComentarioEspecialista.py` para `controllers/roi_editor.py` como parte de
  BV505. A extração reduziu temporariamente a janela de 2.232 para 2.043
  linhas; alterações posteriores elevaram-na para 2.865 linhas. A
  refatorização do restante monólito continua pendente. Foi acrescentado
  `views/backup_view.py`, mantendo a camada gráfica de cópias separada.
- BV503: conflitos por substituição com o mesmo nome mostram fotografia atual,
  UUID da associação, JSON/máscara disponíveis e motivo detetado. A pessoa
  utilizadora pode cancelar, ligar explicitamente ao registo anterior ou criar
  uma associação independente; esta última atribui caminhos novos e mantém os
  ficheiros anteriores sem os alterar. O serviço relê o manifesto e valida a
  identidade antes/depois da mudança e agora exige autorização para
  reassociar. A janela regista início e resultado da reassociação e distingue
  falha de registo pós-operação; validação gráfica continua pendente.
- BV502: teste multiprocesso sincroniza duas instâncias após ambas observarem
  o manifesto sem associação; apenas uma identidade persistente é criada e a
  outra operação recebe conflito explícito, sem sobrescrever o primeiro UUID.
- BV516: `services/mask_worker.py` aceita apenas snapshots ROI congelados,
  gera e valida PNG no executor dedicado e entrega resultados por fila; a GUI
  processa-os no ciclo Tk, verifica revisão, identidade da fotografia e estado
  do formulário antes do commit, bloqueia submissões duplicadas, oferece
  cancelamento cooperativo e impede encerramento enquanto há um trabalho ativo.
  Testes validam imutabilidade, cores/dimensões, erros, cancelamento, fila,
  estado obsoleto e ligação de submissão. A validação de frame-rate e screenshot
  em execução continuam pendentes.
- BV504: testes com processos filhos terminados intencionalmente cobrem
  preparação, após substituição do JSON, durante rollback e durante restauro
  de backup. Após reinício, a recuperação confirma o par JSON/máscara coerente;
  na corrupção de ficheiro temporário, o rollback é validado embora a operação
  reporte a falha que originou a recuperação. Uma gravação concorrente que
  encontre um journal pendente é agora recusada com erro explícito, evitando
  substituir a transação em recuperação; o teste multiprocesso confirma os
  resultados permitidos em ambos os ordenamentos. Os journals novos guardam
  SHA-256 das cópias anteriores e verificam todas antes de iniciar rollback;
  um backup danificado mantém journal e saídas intactos. Journals legados sem
  esse campo continuam recuperáveis, embora não ofereçam essa verificação
  adicional. Testes também cobrem journal malformado e rollback da criação
  inicial de JSON sem apagar a máscara anterior. Cobertura focalizada do serviço:
  96%. Validação Linux e alguns cenários de falha de filesystem continuam
  pendentes.
- BV515: a janela de anotação usa as dimensões reais do canvas, recalcula o
  viewport ao redimensionar e preserva zoom/pan proporcional e coordenadas
  ROI legadas. Testes automatizados cobrem 1280×720, 1366×768, 1920×1080,
  2560×1440 e 3840×2160; não substituem validação visual em ecrã nem escalas
  DPI.
- Regressões de geometria: 7 testes do serviço cobrem seleção, movimento,
  inserção em aresta aberta/fechada, remoção, auto-interseção e limites da
  imagem; 2 testes adicionais exercitam eventos do editor e undo/redo com
  widgets simulados. Testes adicionais cobrem zoom/pan, resize e letterboxing,
  renderização, histórico, edição de vértices, validação e controlo de acesso;
  `controllers/roi_editor.py` atingiu 92% de cobertura com widgets simulados. A
  validação geométrica verifica apenas as arestas alteradas para evitar
  processamento quadrático durante o arrasto. A validação do manifesto de
  associações agora valida o histórico tipado e verifica invariantes (incluindo
  IDs de registo duplicados) antes de substituir o ficheiro persistente. Dois
  testes de regressão cobrem fingerprint inválido no histórico e rejeição de
  associações duplicadas sem alterar o manifesto. Testes adicionais rejeitam
  estruturas inválidas no manifesto e no histórico, confirmam que uma falha de
  replace mantém o índice anterior e detetam alteração concorrente durante o
  cálculo do fingerprint. Cobertura focalizada de `image_service.py`: 95%.
  Suíte completa atual:
  215 testes aprovados, 1 teste POSIX ignorado em Windows e 89 subtestes
  aprovados, cobertura global de 63%;
  `python -m ruff check ComentarioEspecialista.py controllers core services views security tests`
  e `python -m mypy ComentarioEspecialista.py controllers core services security views` aprovados.
- A edição gráfica ainda precisa de teste em execução real e capturas de ecrã;
  esta implementação não é considerada validação visual.
- Quality gates locais: Ruff lint e formatação, mypy (22 ficheiros), Bandit,
  pip-audit das dependências de execução e desenvolvimento, construção do wheel
  e import smoke foram executados; os testes globais passaram com 215 testes,
  1 skip e 89 subtestes. A cobertura global de 63% não atinge o limite de 80%
  configurado no workflow. Bandit reportou um finding LOW de confiança MEDIUM
  em `os.startfile`; as dependências declaradas não têm vulnerabilidades
  conhecidas após a atualização do lock de desenvolvimento. O wheel construído continua
  identificado como v0.4.0, não é uma distribuição v0.5.0, e a matriz GitHub
  Actions/Linux não foi executada.
- BV512: `views/backup_view.py` fornece diálogo operacional no editor para
  atualizar a lista de revisões que passam verificação de integridade, criar
  nova revisão, confirmar o restauro do JSON e máscara correspondentes e
  regressar à galeria após sucesso. Antes do restauro, tenta criar uma cópia
  da revisão atual quando o par presente é válido; o serviço restaura os dois
  artefactos através de transação. As alterações não guardadas exigem decisão
  do utilizador antes de abrir o diálogo. A operação de restauro exige uma
  sessão administrativa verificada também em `restore_revision_backup`; a
  reassociação de imagens tem verificação equivalente no serviço. A validação
  funcional usa widgets simulados e não substitui teste gráfico em execução.
- BV510 (incremento): `services/audit_service.py` mantém eventos JSONL
  encadeados por SHA-256 e falha de forma explícita perante corrupção. A
  janela verifica a cadeia antes de abrir o conjunto clínico; submissões
  registam início, resultado, criação/modificação de campos e comentários,
  alterações ROI e falhas. Login regista falhas, sucessos e provisionamento no
  ledger local da instalação; a gestão de contas regista operações sem
  palavras-passe. Reassociação/restauro de associações e o gestor de cópias
  registam início e resultado, incluindo negações de acesso; falhas da
  auditoria não são apresentadas como operações
  clínicas bem-sucedidas. Os testes cobrem escrita/verificação do ledger,
  eventos clínicos, negação de autorização e reassociação; a suite completa
  passou com 215 testes, 1 teste POSIX ignorado em Windows e 89 subtestes.
  Integração visual real continua por validar.
