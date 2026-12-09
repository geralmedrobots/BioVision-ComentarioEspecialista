# Relatório técnico — BioVision

**Data:** 03-12-2026  
**Âmbito:** revisão do código disponibilizado, das regressões automatizadas e das alterações descritas no `CHANGELOG.md`. Não é uma certificação clínica, regulamentar ou de segurança operacional.

## Estado da análise inicial

O projeto disponibilizado contém um módulo Python principal, um lançador `.bat` com um caminho absoluto de outra máquina e quatro imagens anatómicas. Não foram fornecidos ficheiros JSON de exemplo, dados de imagens clínicas, testes, documentação de auditoria anterior ou configuração Git. A compilação sintática original passou; a importação/execução funcional original não foi possível porque NumPy e OpenCV não estavam instalados no ambiente inicial.

## Problemas confirmados e alterações

| Problema observado | Alteração | Evidência / limite |
|---|---|---|
| `momento_captura` era lido de `aposito_combobox` | Agora lê `momento_captura_combobox` e valida escolhas | `enter_data()` e `services/clinical_validation.py` |
| Campos clínicos eram recolhidos mas não gravados | Persiste os campos autorizados com as chaves JSON históricas | `guardar_em_json()` |
| Listas ROI vazias eram ignoradas | Escreve as cinco categorias mesmo quando vazias | `guardar_em_json()` |
| Tipo de máscara dependia da igualdade de listas | Geração usa IDs explícitos `background`, `wound`, `necrotic`, `infected`, `healthy` | `services/mask_service.py` |
| Listas e arrays mutáveis eram atributos de classe | Estado de ROI/anatomia/máscaras é copiado por instância | `MainWindow.__init__()` |
| Escrita JSON podia truncar o original | Cópia `.bak`, temporário no mesmo diretório, `fsync` e `os.replace` | `services/json_repository.py` |
| Seleção de pasta cancelada e imagens em falta podiam falhar sem contexto | Trata cancelamento e indisponibilidade da imagem com mensagens | `setup_path()` e `roi_scene()` |
| Galeria não apresentava todas as imagens por ordem de seleção | Carrega miniaturas limitadas e mantém a imagem original apenas sob pedido | `regen_comentar()` |
| Desenho ROI não era ligado ao avançar para cada categoria | Eventos de desenho são ligados na cena correspondente | Métodos de navegação ROI |
| Galeria excluía fotos sem JSON e apenas procurava PNG | Mostra miniaturas clicáveis de todas as imagens suportadas | `regen_comentar()` e `services/image_service.py` |
| Fotos sem registo não podiam iniciar anotação | Aceita registo em memória vazio e cria JSON no primeiro envio | `roi_scene()` e `JsonRepository.save()` |
| Galeria limitava-se a seis colunas e não suportava arrasto vertical | Adapta as colunas à largura do canvas e desloca a lista por gesto de arrastar | `regen_comentar()`, `_layout_gallery_cards()` e handlers de pointer |
| Redimensionamento de máscaras categóricas podia interpolar cores | Usa vizinho mais próximo e valida dimensões e cores PNG | `services/mask_service.py`; testes de cores/paleta |
| Fotografias com extensões distintas mas o mesmo nome-base podiam partilhar JSON | Associa registos por nome completo da imagem e bloqueia JSON legado ambíguo | `services/image_service.py`; testes de colisão |
| Descodificação de miniaturas bloqueava cada ciclo da interface | Limita o trabalho de descodificação a dois workers e aplica resultados no thread Tk, descartando resultados antigos | `services/image_service.py`, `_drain_gallery_thumbnail_results()` e testes de eventos assíncronos |
| JSON e máscara eram gravados sem coordenação ou limpeza pós-commit podia parecer falha de gravação | Staging, journal, validação, bloqueios, fingerprints e recuperação/rollback; distingue saídas committed de limpeza pendente | `services/transaction_service.py`; testes de falha, recuperação e cleanup |
| Fotografias eram esticadas para 1280×720 e o ponteiro usava coordenadas de ecrã diretamente | Ajusta a imagem com proporção preservada e mapeia o ponteiro para a convenção ROI legada; ignora letterbox | `services/image_service.py`, `services/coordinate_service.py` e `ComentarioEspecialista.py`; testes geométricos e de imagem |
| Editor não permitia ampliar, deslocar ou recuperar facilmente alterações ROI; a troca de categoria podia dessincronizar a imagem ampliada e as ROI | Adiciona zoom ancorado no ponteiro, pan, ajuste à imagem e undo/redo por categoria para traços e limpeza; cada categoria redesenha a imagem com a transformação ativa | `ComentarioEspecialista.py`; testes de ancoragem do zoom, histórico ROI e transição de categoria |

## Avaliação ponderada (provisória)

O pedido identifica 12,85/20 como avaliação histórica, mas não inclui as pontuações por critério nem a evidência que a originou. A coluna “Original” abaixo é por isso uma estimativa estática independente e conservadora, não uma reprodução desse resultado. As pontuações são de 0 a 5 por critério, usando os pesos indicados; o total em 20 é a soma ponderada multiplicada por 4. A avaliação atual cobre apenas evidência verificável e não significa aprovação para produção.

| Critério | Peso | Original (estimativa estática /5) | Atual (estimativa limitada /5) | Evidência / problema pendente |
|---|---:|---:|---:|---|
| Qualidade do código Python | 15% | 2,0 | 2,5 | serviços com validação e tipos; módulo GUI continua monolítico |
| Arquitetura do software | 15% | 1,0 | 2,5 | serviços separados; MVC completo não implementado |
| Funcionalidades implementadas | 15% | 2,0 | 3,0 | persistência/categorias corrigidas; fluxos não validados na GUI |
| Design visual | 10% | 1,5 | 1,5 | interface Tkinter sem modernização visual |
| Experiência do utilizador | 10% | 1,5 | 2,0 | erros mais claros e galeria diferida; falta teste de usabilidade |
| Desempenho e otimização | 10% | 1,5 | 2,0 | evita pré-carregar todas as imagens; sem benchmark medido |
| Segurança | 5% | 1,0 | 2,0 | persistência atómica e sem telemetria; sem autenticação/encriptação |
| Estabilidade e fiabilidade | 10% | 1,5 | 3,0 | cópia de segurança e validação; recuperação não foi ensaiada na GUI |
| Testes e documentação | 5% | 0,5 | 2,5 | testes e documentação adicionados; resultados dependem da execução |
| Manutenção e escalabilidade | 5% | 1,5 | 2,5 | módulos testáveis e dependências declaradas; UI permanece acoplada |
| **Total ponderado** | **100%** | **6,0/20** | **9,6/20** | **Estimativa, não auditoria independente** |

Não se atribui a classificação-alvo 18/20: a interface, integração BioVision, compatibilidade com amostras antigas, cobertura crítica e requisitos operacionais não foram verificados.

## Compatibilidade funcional

As chaves JSON existentes são mantidas e as chaves desconhecidas não são removidas na gravação. As cores de máscara preexistentes foram mantidas. O editor apresenta a imagem sem distorção e converte as coordenadas do ponteiro para a convenção ROI 1280×720 já usada pelo JSON; as dimensões históricas da máscara (640×480) não foram alteradas. Não foram fornecidos ficheiros históricos que permitam provar compatibilidade empírica nem houve validação visual com imagens aprovadas BioVision. Não houve alteração intencional de critérios clínicos.

## Desempenho

Foi medido apenas o custo sintético da enumeração, ordenação e indexação de nomes de 10 a 5 000 entradas; metodologia e valores em [RELATORIO_DESEMPENHO.md](RELATORIO_DESEMPENHO.md). Não foram medidos arranque, miniaturas decodificadas, RAM total, CPU, geração de máscaras, gravação nem a interface completa. Não existe comparação v0.3.0/v0.4.0 nas mesmas condições e não se afirma aceleração end-to-end.

## Resultados dos controlos executados (03-12-2026)

- `python -m pytest -v --cov --cov-report=term-missing`: 99 testes e 12 subtestes aprovados; cobertura conjunta 55%, módulo principal 24%, serviços: validação 88%, coordenadas 94%, imagens 91%, repositório 86%, máscaras 98%, transações 88% e backups 89%.
- `pytest tests/test_gallery_scrolling.py -q`: 6 testes aprovados para roda/teclado, gesto de arrasto, toque sem arrasto e distribuição responsiva da galeria. A validação de arrasto é automatizada; não foi possível confirmar a interação física num ecrã tátil.
- `python -m ruff check .` e `python -m ruff format --check .`: aprovados.
- `python -m mypy .`: aprovado em 10 módulos; os corpos de funções ainda sem anotações são por omissão parcialmente ignorados.
- `python -m compileall -q ComentarioEspecialista.py services tests`: aprovado.
- `python -m pip install --dry-run --ignore-installed -r requirements-dev.lock`: dependências resolvidas sem conflito no Windows/Python 3.13.
- `pip-audit -r requirements.txt`: sem vulnerabilidades conhecidas nas dependências declaradas.
- `python -m build --wheel`: wheel v0.4.0 construído e instalado em diretório temporário para smoke test de importação.
- `BioVision-v0.4.0.zip`: arquivo de origem criado e verificado; caches, dados locais e artefactos de build foram excluídos.
- Bandit (`python -m bandit -lll -r services ComentarioEspecialista.py`): nenhuma ocorrência média/alta; o scan identifica ocorrências de baixa severidade que não são gateadas por `-lll`.
- `python -m pip_audit -r requirements.txt`: sem vulnerabilidades conhecidas.
- Teste de importação de `ComentarioEspecialista` e `services.backup_service`: aprovado.

Estes controlos não exercitam o fluxo visual completo da GUI nem substituem integração com amostras compatíveis BioVision. A cobertura global continua abaixo do alvo de 80%; a janela principal tem 24% de cobertura. O gate de 80% está configurado na CI e falha com o valor medido localmente.

## Limitações e preparação para produção

- UI Tkinter permanece monolítica e sem reformulação visual integral; o arrasto tátil usa eventos de ponteiro/rato, mas não foi testado num dispositivo tátil real.
- Editor inclui zoom/pan e undo/redo por categoria, mas ainda não permite edição individual de vértices nem foi validado visualmente em resoluções reais.
- Não foram fornecidos ficheiros JSON legados aprovados; os testes de integração novos usam registos sintéticos.
- A integração de coordenadas tem testes matemáticos e automatizados do mapeamento do editor, mas falta validação visual com dispositivos/resoluções reais; não foram testadas seleção anatómica, recuperação de encerramento inesperado nem operação prolongada com a GUI.
- A cobertura global conjunta medida é 55% (módulo principal 24%); o alvo de 80% ainda não foi atingido.
- O manifesto local mantém UUID e associação JSON/máscara através de reinícios e alterações de colisão; renomeações são reconhecidas quando o sistema operativo preserva a identidade do ficheiro. Não existe fluxo UI para reassociação manual.
- Backups versionados têm integridade e retenção, mas não são cifrados e ainda não há fluxo UI autenticado para restauro.
- Sem autenticação, autorização ou audit trail clínico.
- A CI está configurada para Windows e Ubuntu, mas não foi executada remotamente; o ambiente validado localmente é Windows/Python 3.13.
- A aplicação **não está validada para utilização clínica real nem para produção**. Exige validação clínica, operacional, de privacidade e regulamentar aplicável.
