# Consolidação técnica do BioVision

## Linha de base

Cópia recuperável anterior às alterações: `BioVision-base-20261204-092940.zip`,
na pasta Documents. SHA-256:
`6D6B7B04A69F9A0CE20A411672BF4E7812111260C5D175ADE6C43A6BDA048BCB`.
A listagem do ZIP devolveu 73 entradas. A pasta de trabalho não tem histórico Git.

Windows, Python 3.13.7: 215 testes e 89 subtestes aprovados, 1 teste POSIX
ignorado, 63% de cobertura global (4 061 instruções, 1 504 por cobrir) e 27%
em `ComentarioEspecialista.py`. Ubuntu 24.04 em WSL2, Python 3.12 e pytest
7.4.4: 216 testes aprovados. O pytest do Ubuntu não contabiliza os subtestes
da mesma forma que a versão 9.2.0 usada no Windows.

### Inventário funcional de partida

| Área | Capacidades e contratos observados no código e nos testes |
|---|---|
| Galeria | Seleção de pasta local, enumeração multiformato, miniaturas assíncronas, navegação por roda, teclado e arrasto, estado de revisão |
| Identidade | Manifesto local, deteção de substituição, sinalização de ambiguidades, reassociação e restauro da associação anterior |
| Editor | Cinco categorias ROI, polígonos manuais, edição individual de vértices, zoom, deslocação, anular/refazer e viewport responsivo |
| Formulário | Seleção anatómica, campos clínicos e comentário do especialista |
| Persistência | JSON com chaves históricas, coordenadas ROI 1280 × 720, máscara PNG categórica 640 × 480, processamento assíncrono da máscara, transação coordenada, deteção de conflito e recuperação |
| Segurança | Autenticação local, contas de administrador, especialista e revisor, gestão de sessão, auditoria encadeada, cópias versionadas e restauro |

```mermaid
flowchart LR
    Entry[ComentarioEspecialista.py] --> Window[MainWindow]
    Window --> ROI[Controlador ROI]
    Window --> Dialogs[Autenticação, contas e restauro]
    Window --> Auth[Serviço de autenticação]
    Window --> Services[Validação, imagens, máscaras, auditoria e transações]
    Services --> Files[JSON, PNG, manifesto, journal, cópias e auditoria]
    Window --> State[ApplicationState]
```

A avaliação histórica recalculada com os pesos fornecidos é **15,10/20**.

## Desenvolvimento e evidência

| Sprint | Alteração entregue | Evidência |
|---|---|---|
| 1 — Estabilidade | Geometria dos cartões durante o arranque, janela de autenticação visível com a raiz oculta e inicialização de imagens Tk | Erro original reproduzido em Xvfb a 1280 × 720. A correção parcial ainda produzia `BadAlloc` a 2560 × 1440. A correção combinada passou nas cinco resoluções |
| 2 — Arquitetura | Janela de composição, vistas e controladores por responsabilidade, estado de identidade, revisão e polígonos tipado | Regressões existentes preservadas. Diagramas em [Arquitetura](ARQUITETURA.md) |
| 3 — Segurança e integridade | Autorização da revisão no serviço, permissões POSIX, eventos pendentes na transação, ponto de controlo do trilho e atualização de testes | Recusa de sessão terminada e revisor, retomada de publicação interrompida, concorrência, truncamento e injeção de `ENOSPC` e `EACCES` |
| 4 — Interface | Estilos comuns, ações clínicas lado a lado, pré-visualização com o contentor correto, seleção anatómica dimensionada e perfis apresentados em português | Ensaio Tk com submissão, edição de vértices, navegação ROI, restauro e contas. Capturas em `capturas/` |
| 5 — Desempenho | Renderização da área útil do viewport, verificação de paleta de custo linear, cancelamento de miniaturas em fila e índice de auditoria em memória | Medições antes/depois em Ubuntu. Ver [Desempenho](RELATORIO_DESEMPENHO.md) |
| 6 — Distribuição | Suite de integração, cobertura de 85%, CI de Windows e Ubuntu configurada, metadados centralizados, pacote e instalação limpa | Relatórios locais e artefactos abaixo. Execução remota do GitHub Actions pendente |

### Causa do arranque gráfico

O cartão de galeria era medido antes de o Tk calcular a sua geometria.
Uma largura ainda igual a 1 gerava dezenas de colunas uniformes.
Até chegar a miniatura, o Tk interpretava a largura e a altura dos botões
em unidades de texto. O pedido de largura do conteúdo podia provocar uma
alocação excessiva de pixmap no X11. Um traço X11 mostrou um pixmap de
21 448 × 257 durante a inicialização transitória. A introdução isolada de uma
imagem provisória ainda deixou a largura inicial de 1 por resolver.
A galeria utiliza agora uma imagem provisória e uma largura inicial coerente
para o cálculo das colunas. O diálogo de login só fica transitório quando a
janela anfitriã está visível.

A validação usou os modos Xvfb 1280 × 720, 1366 × 768, 1920 × 1080,
2560 × 1440 e 3840 × 2160 no Ubuntu 24.04 em WSL2. Também se executou o
fluxo em Windows 11 Home com Tk nativo, numa janela de 1280 × 720. A interação
tátil física, o Linux fora de WSL2 e a matriz de DPI física não foram testados.

### Inventário final e compatibilidade

| Área | Comparação com a linha de base | Verificação |
|---|---|---|
| Galeria, formatos, identificação e reassociação | Capacidades preservadas | Enumeração multiformato, substituição de fotografia, reassociação manual e reversão em dados sintéticos |
| Cinco ROI, polígonos, vértices, zoom, deslocação, anular/refazer e localização | Capacidades preservadas | Eventos Tk reais, testes de coordenadas e confirmação das categorias e do RGB da máscara |
| Campos clínicos, comentário e persistência | Capacidades preservadas | JSON reaberto, chaves históricas, campo desconhecido e idade legada textual validados. PNG 640 × 480 e prioridade histórica verificadas |
| Workers, controlo de concorrência, transações e recuperação | Capacidades preservadas | Testes de concorrência, cancelamento e resultados obsoletos. Simulações de permissões e disco cheio preservaram a revisão anterior |
| Autenticação, perfis, sessão, auditoria, cópias e restauro | Capacidades preservadas | Contas e sessões sintéticas, auditoria transacional da submissão, testes de recuperação e restauro de pares confirmados |
| Utilização local, navegação tátil e viewport | Capacidades preservadas | Operação local e eventos de arrasto. Ensaio físico tátil pendente |

O inventário não identificou funções de utilizador adicionadas ou retiradas.
A caixa de saída, o ponto de controlo e os testes são internos. A
compatibilidade foi verificada com artefactos sintéticos segundo os contratos
existentes. Falta a validação com amostras BioVision legadas aprovadas.

### Capturas reais

As imagens foram captadas em sessões Tk com dados integralmente sintéticos.
Na linha de base, foi possível registar a [autenticação](capturas/antes/autenticacao.png)
e a [galeria vazia](capturas/antes/galeria-vazia.png) em Xvfb. A galeria
povoada da linha de base apresentou a falha gráfica. A captura final inclui
o [login](capturas/depois/autenticacao.png), a [galeria](capturas/depois/galeria.png),
o [editor](capturas/depois/editor.png), o [formulário e a anatomia](capturas/depois/formulario.png),
a [reassociação](capturas/depois/reassociacao.png), as [contas](capturas/depois/contas.png)
e as [cópias](capturas/depois/copias.png). Não existe uma coleção inicial
equivalente de todos os ecrãs.

## Matriz de fecho B601–B614

| ID | Causa e componentes | Correção e ensaio executado | Limite | Estado |
|---|---|---|---|---|
| B601 | `views/gallery_view.py`, `_create_gallery_card` e `_layout_gallery_cards`. Medição provisória e unidades de texto causavam pedidos X11 excessivos | Geometria inicial definida. `test_desktop_workflow.py` passou nos cinco modos Xvfb e em Tk Windows | Linux fora de WSL2 e DPI físico pendentes | Resolvido e validado |
| B602 | Persistência clínica dependia do controlo da janela. `clinical_controller.guardar_em_json`, `clinical_submission.commit_clinical_revision`, `backup_service.restore_revision_backup` | Serviço exige sessão e permissões antes e durante a submissão. Testes recusaram revisor e sessão terminada. Restauro volta a verificar a autorização na transação | Escritas diretas através do sistema operativo ficam fora da fronteira. O repositório e o motor de transações são componentes de confiança | Parcialmente resolvido |
| B603 | Ficheiros temporários da transação herdavam permissões gerais. `transaction_service.commit_files`, `json_repository.restore_from_backup`, `backup_service.create_revision_backup` | Ficheiros temporários criados com modo POSIX restrito. Integridade e permissões POSIX verificadas nas regressões | ACLs, cifragem, dados já existentes e originais dependem da implantação | Parcialmente resolvido |
| B604 | Eventos de sucesso gravados após a revisão, sem recuperação. `clinical_submission`, `audit_outbox.deliver_submission_events`, `AuditService.record_event` | Eventos de submissão no mesmo journal e publicação por UUID. Um teste interrompeu a publicação, reiniciou o serviço e confirmou dois eventos sem duplicados | Restauro, gestão de contas e gravações internas sem extensão JSON têm auditoria separada. Falha física de energia não ensaiada | Parcialmente resolvido |
| B605 | A janela acumulava 3 092 linhas e coordenava a apresentação e a persistência | Extração de vistas, controladores e serviço de submissão. `ApplicationState` guarda os polígonos. Regressões e integração Tk aprovadas | Vistas e controladores ainda partilham o contrato da janela | Resolvido e validado |
| B606 | Formulário e mapa anatómico tinham dimensões fixas e ações parcialmente visíveis. `clinical_view.setup_form_scene`, `regen_form_scene`, `redraw_canvas`, `theme.configure_theme` | Ações visíveis, escala anatómica, pré-visualização no contentor correto, textos de conta e estilos. Integração e capturas reais confirmam o fluxo | Falta avaliação independente, DPI físico e comparação visual inicial de todos os ecrãs | Parcialmente resolvido |
| B607 | Cobertura inicial de 63%, janela de 27%. `tests/test_desktop_workflow.py`, `test_clinical_submission.py`, `test_audit_service.py` | Gate global de 85% atingido em Windows. Relatório [por módulo](cobertura.json) | Metas individuais de alguns controladores, vistas e da publicação de eventos pendentes por atingir | Parcialmente resolvido |
| B608 | `AuditService.record_event` relia o historial antes de cada evento | Reutiliza a cabeça verificada quando o ficheiro se mantém estável. Benchmark até 100 000 eventos mostrou redução do custo de anexação em históricos longos | A verificação lê o trilho linha a linha. Uma mudança por outra instância invalida o índice local | Parcialmente resolvido |
| B609 | Cadeia SHA-256 sem referência persistente de comprimento. `AuditService._check_checkpoint` e `verify` | Ponto de controlo deteta redução da cadeia após reinício. Testes de truncamento, corrupção, duplicados por reenvio e concorrência aprovados | Administração do sistema pode substituir também o ponto de controlo. Ficheiros antigos recebem a primeira referência após a primeira verificação | Parcialmente resolvido |
| B610 | A CI analisava só `services/` e o ficheiro de entrada. `.github/workflows/quality.yml` | Bandit abrange todos os módulos de produção. Execução local resultou em zero achados médios e altos, com um achado baixo registado | Execução remota pendente | Implementado, aguarda validação ambiental |
| B611 | README e metadados ainda indicavam a versão antiga. `core/version.py`, `pyproject.toml`, README e CHANGELOG | Fonte única `0.6.0.dev0`. Importação e metadados do wheel verificados. Os dois lançadores chamam a entrada compatível | Compilação de desenvolvimento, sem publicação de release | Resolvido e validado |
| B612 | A pasta incluía caches, compilações e ZIP anteriores | ZIP com seleção explícita de fontes, testes, documentos, recursos e configuração. Verificação por inventário e extração | Artefactos anteriores conservados fora do ZIP de entrega | Resolvido e validado |
| B613 | Havia ensaios com widgets simulados sem um fluxo Tk real | Dois ensaios de integração exercitam arranque, autenticação incorreta e correta, edição, localização, submissão, JSON, PNG, auditoria, reabertura e restauro. Inclui gestão de contas e reassociação | Falta toque físico e instalação Linux independente | Resolvido e validado |
| B614 | O benchmark anterior media essencialmente nomes de ficheiros | Comparação no mesmo ambiente com JPEG válidos de 10 a 5 000 e trilhos de 100 a 100 000 eventos. Medidos indexação, descodificação, viewport, máscara, transação, CPU e pico RSS | Não mede tempo até à primeira miniatura visível, latência ponta a ponta ou evolução de memória em sessões longas | Parcialmente resolvido |

## Avaliação ponderada

A pontuação é uma autoavaliação da evidência de engenharia. Segue os pesos
e a escala do pedido. A referência recalculada é 15,10/20.

| Critério | Peso | Referência | Atual | Evidência e limite |
|---|---:|---:|---:|---|
| Qualidade Python | 15% | 16 | 17,5 | Ruff e mypy aprovados. Vistas legadas retêm ciclos de vida e tratamento de eventos complexos |
| Arquitetura | 15% | 14 | 17 | Janela reduzida para cerca de 500 linhas, estado e submissão separados. Contrato Tk ainda partilhado |
| Funcionalidade | 15% | 17 | 18 | Inventário preservado e fluxo integrado com dados sintéticos. Falta validação com conjuntos homologados |
| Interface visual | 10% | 11 | 15 | Estilos e layout clínico revistos, com capturas reais. Falta avaliação visual externa abrangente |
| Experiência de utilização | 10% | 16 | 17 | Navegação, edição de pontos, formulário e restauro executados. Toque físico por validar |
| Desempenho | 10% | 16 | 17,5 | Ganhos em máscara, zoom e anexação de históricos longos. A verificação completa continua linear. Os históricos curtos e outras operações apresentam resultados mistos |
| Segurança | 5% | 14 | 16 | Autorização no serviço, auditoria recuperável e análise de dependências. Falta validação da implantação |
| Estabilidade | 10% | 15 | 17,5 | Arranque e integração nos ambientes ensaiados, falhas de persistência e concorrência testadas. Corte físico de energia por validar |
| Testes e documentação | 5% | 17 | 17,5 | Cobertura global acima de 85%, relatórios e integração Tk. Metas individuais ainda em falta |
| Manutenção e escalabilidade | 5% | 14 | 17 | Diminuição do acoplamento com persistência e configuração central. Galeria ainda conserva os cartões já carregados |
| **Total** | **100%** | **15,10** | **17,10** | **Meta de 18/20 por atingir** |

A compilação de desenvolvimento continua sujeita a validação clínica,
operacional, de segurança e regulamentar independente antes de uma
decisão de produção.

## Resultados finais dos controlos

| Controlo | Resultado observado |
|---|---|
| Windows 11 Home, build 26300, Python 3.13.7 e pytest 9.2.0 | 241 testes e 92 subtestes aprovados. Um teste de modos POSIX ignorado. Cobertura global **85,58%** |
| Ubuntu 24.04 em WSL2, Python 3.12.3, pytest 7.4.4 e Xvfb | 242 testes aprovados, incluindo o teste de modos POSIX. Cobertura global **85,62%** |
| Integração gráfica a 1280 × 720, 1366 × 768, 1920 × 1080, 2560 × 1440 e 3840 × 2160 | Dois ensaios aprovados em cada modo Xvfb |
| Ruff, verificação de formatação e mypy | Aprovados |
| Bandit | Gate de severidade média e alta aprovado. A análise integral reportou uma ocorrência baixa documentada |
| `pip-audit` | Sem vulnerabilidades conhecidas nos requisitos de execução e de desenvolvimento auditados |
| `python -m build` | Distribuição de código e wheel construídos. Foi efetuada instalação em ambiente Windows limpo e verificação dos quatro recursos |
| GitHub Actions | Ficheiro de workflow atualizado. A execução local foi equivalente aos controlos, com versões Ubuntu disponíveis no ambiente. Sem execução remota validada |

A cobertura por módulo está disponível para [Windows](cobertura.json) e
[Ubuntu](cobertura-ubuntu.json). Em Windows, a validação clínica e as
transformações atingiram 100%, a identificação de imagem 95%, as máscaras
96%, o motor transacional 97%, as cópias 92% e o estado de aplicação 99%.
Autenticação e serviço de auditoria atingiram 96%. A publicação de eventos pendentes (82%), vários controladores (45–69%) e a vista
do formulário (70%) continuam abaixo das metas individuais. O módulo principal
atingiu 88% de cobertura.

O ZIP de fontes exclui ambientes virtuais, caches, artefactos de compilação,
arquivos anteriores, o atalho local e dados de trabalho. O ZIP inicial permite
recuperar o código anterior. A ausência de histórico Git impediu commits por
sprint. O pacote mantém os lançadores existentes e a compilação usa a versão
`0.6.0.dev0`.

## Seguimento P1/P2 — BioVision 0.6.0.dev1

O editor ROI agrupa as ações num painel lateral com dimensões e foco de
teclado consistentes. A fotografia ocupa o espaço restante. Foram verificadas
a visibilidade, a altura dos botões e a correspondência entre o canvas e a
transformação durante o redimensionamento. Os sete pares de texto e fundo
avaliados superaram o critério de contraste de 4,5:1. O menor resultado foi
5,66:1 nos botões em realce. A avaliação não incluiu leitores de ecrã nem
testes de acessibilidade com utilizadores. [Captura do editor](capturas/depois/editor.png)

A vista passou a ler, carregar e limpar os campos num único sítio. O
controlador consome os valores sem consultar entradas Tk individualmente.
A máscara depende da seleção tipada, e não de uma segunda variável com
o nome da fotografia. O carregamento legado distingue localizações
históricas desconhecidas de dados de localização malformados.

O restauro versionado inclui o evento de sucesso na mesma transação que
o JSON e a máscara. O teste interrompeu a publicação, reiniciou o serviço
e confirmou um único evento com o identificador da cópia preservado. A
criação de cópias nos fluxos gráficos e na submissão volta a verificar a
permissão no serviço. Os testes POSIX verificaram modo 0700 no diretório
da revisão e 0600 nos três ficheiros da cópia. As ações de conta registam
a intenção antes da alteração e ficam bloqueadas se a primeira escrita de
auditoria falhar. A publicação final das alterações de conta, associação,
criação de cópia e restauro legado continua separada da persistência.
Não foram alteradas nem verificadas as ACLs do ambiente clínico.
[Segurança](RELATORIO_SEGURANCA.md)

| Ensaio local | Resultado |
|---|---|
| Windows 11, Python 3.13.7 | 283 testes e 92 subtestes aprovados, 2 testes POSIX ignorados, **90,03%** de cobertura |
| Ubuntu 24.04 em WSL2, Python 3.12.3, Xvfb | 285 testes aprovados, **90,06%** de cobertura |
| Controlador de sessão | 97% em Windows e 96% em Ubuntu |
| Submissão clínica | 84% em Windows e 83% em Ubuntu |
| Navegação da anotação | 74% em Windows e 73% em Ubuntu |
| Repetição gráfica em cinco resoluções | 15 ciclos de arranque, 30 ensaios aprovados em 89,45 segundos |
| Ruff, formatação, mypy e Bandit | Controlos aprovados. Um achado Bandit de severidade baixa permanece documentado |

[Relatório de cobertura Windows](cobertura.json) e
[relatório de cobertura Ubuntu](cobertura-ubuntu.json).

O workflow Windows/Ubuntu passa a exigir 90%. Os controlos foram executados
nos ambientes locais indicados. A pasta de trabalho não tem repositório
Git nem destino remoto identificado, pelo que o GitHub Actions não foi
executado. Foram usados conjuntos sintéticos para a validação de contratos
legados. A compatibilidade com conjuntos históricos aprovados depende da
disponibilização desses conjuntos.
