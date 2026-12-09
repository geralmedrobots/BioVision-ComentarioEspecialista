# BioVision v0.4.0 — fecho técnico e matriz de defeitos

**Data de execução:** 03-12-2026  
**Ambiente medido:** Windows 11, Python 3.13.7.  
**Âmbito:** alterações desta entrega e validação automatizada local. Este documento não certifica uso clínico, regulamentar ou produção.

## Resultados verificados

- `python -m pytest -v --cov --cov-report=term-missing`: 99 testes e 12 subtestes aprovados.
- Cobertura de código de produção: 55%; `ComentarioEspecialista.py`: 24%.
- Cobertura dos serviços: validação 88%, coordenadas 94%, imagens 91%, repositório JSON 86%, máscaras 98%, transações 88% e backups 89%.
- `ruff check .`, `ruff format --check .`, `mypy .`, `compileall` e teste de importação: aprovados.
- `pip-audit -r requirements.txt`: sem vulnerabilidades conhecidas.
- Bandit para severidade média/alta: sem ocorrências. A análise completa identifica apenas ocorrências de baixa severidade; não equivale a uma auditoria de segurança independente.
- Wheel v0.4.0 compilado, instalado em diretório temporário e importado; ZIP de origem criado e validado. Nenhum destes artefactos demonstra execução clínica.
- A cobertura mínima de 80% está configurada como bloqueio de CI, mas **não é satisfeita localmente**: o valor medido é 55%. O workflow não foi executado remotamente nesta entrega.

## Matriz V01–V15

| ID | Defeito | Ficheiros alterados | Solução e evidência | Teste / resultado | Estado |
|---|---|---|---|---|---|
| V01 | Identificação estável da imagem | `services/image_service.py`, `ComentarioEspecialista.py` | Índice por nome-base e manifesto local persistente com UUID, fotografia e destinos JSON/máscara; associações são migradas quando o identificador do ficheiro confirma uma renomeação. Colisões sem associação prévia e JSON legado ambíguo continuam bloqueados para revisão. | Testes de adição/remoção de colisão, reinício, renomeação e prevenção de transferência de registo; aprovados. Não foi executada a matriz completa de extensões, Unicode e colisões legadas. | Parcialmente resolvido |
| V02 | Rollback fora de bloqueios exclusivos | `services/transaction_service.py` | Recuperação bloqueia JSON, máscara e backup, por ordem determinística, ao validar, avançar, restaurar e limpar. | Recuperação em processo separado aguarda bloqueio; aprovado. Interrupção do processo em cada etapa não foi ensaiada. | Parcialmente resolvido |
| V03 | Restauro JSON/máscara não coordenado | `services/backup_service.py`, `services/transaction_service.py` | Backups por revisão têm UUID, timestamp e hashes independentes para JSON e PNG; restauro usa transação coordenada. Não existe identificador de revisão associado ao estado ativo fora do manifesto de backup. | Backup, integridade, corrupção e restauro JSON/PNG; aprovados. | Parcialmente resolvido |
| V04 | Recuperação concorrente com gravação | `services/transaction_service.py`, `tests/test_transaction_service.py` | Bloqueios ordenados partilhados entre commit e recuperação; comparação otimista impede gravação obsoleta. | Processos simultâneos: uma gravação aceita e a outra recebe conflito; recuperação bloqueada por outra instância; aprovados. | Parcialmente resolvido |
| V05 | Autenticação/autorização inexistente | — | Não foi implementada. Sem sistema confiável externo nem requisitos de provisionamento de contas, uma autenticação improvisada seria insegura. | Não implementado. | Não resolvido |
| V06 | Audit trail clínico inexistente | — | Não foi implementado. A identidade do especialista depende de autenticação, que continua ausente. | Não implementado. | Não resolvido |
| V07 | Proteção de dados armazenados | `README.md` | Documentada a fronteira: operação local, ACLs e volume cifrado da organização; backups não são cifrados nem resistentes a utilizador privilegiado. | Revisão documental; sem teste de permissões/cifragem. | Parcialmente resolvido |
| V08 | `MainWindow` monolítica | — | Continua em `ComentarioEspecialista.py`; separações de serviços existentes foram preservadas, sem migração ampla arriscada neste ciclo. | Módulo continua com mais de 2 mil linhas. | Não resolvido |
| V09 | Edição de vértices ROI | — | Não foi implementada; desenho, zoom/pan, undo/redo e limpeza existentes permanecem. | Sem teste de seleção/arrasto de vértice. | Não resolvido |
| V10 | Editor fixo 1280×720 | — | A transformação preserva proporções, mas o canvas de anotação continua com dimensão fixa. | Testes geométricos anteriores não substituem teste de resize da janela. | Não resolvido |
| V11 | Geração síncrona de máscaras | — | A composição/exportação continua no fluxo de interface; não foi introduzido worker de máscara. | Sem benchmark de latência GUI. | Não resolvido |
| V12 | Backups versionados incompletos | `services/backup_service.py`, `ComentarioEspecialista.py` | Backups JSON/PNG com SHA-256, retenção por quantidade/idade e restauro transacional. Criação automática quando existe par válido; sem ecrã autenticado de restauro. | Criação, hash, retenção, corrupção, path traversal e restauro; aprovados. | Parcialmente resolvido |
| V13 | Pesquisa quadrática de colisões | `services/image_service.py`, `ComentarioEspecialista.py` | `PhotoIndex` agrupa nomes-base uma vez e fornece lookup por chave; a ordenação da galeria continua O(n log n). | Teste do índice com extensões e maiúsculas; aprovado. Medição sintética abaixo. | Resolvido e testado |
| V14 | Cobertura insuficiente | `tests/`, `pyproject.toml` | Adicionados testes de backup, estabilidade de associação e multiprocessos; a cobertura subiu face aos 49% históricos, mas não chega a 80%. | 99 testes + 12 subtestes; 55% global. | Não resolvido |
| V15 | Gate de cobertura ausente | `.github/workflows/quality.yml`, `pyproject.toml` | CI Windows/Ubuntu inclui execução de testes, cobertura mínima 80%, Ruff, mypy, Bandit, pip-audit, build e import smoke test. | A cobertura local é 55%, logo o gate falha; execução remota não verificada. | Parcialmente resolvido |

## Avaliação técnica provisória

A pontuação histórica de 14,15/20 recalcula exatamente com os pesos fornecidos. A avaliação atual abaixo é uma **autoavaliação provisória**, não uma auditoria independente. Não se atribui a meta de 18–19/20 porque autenticação, audit trail, arquitetura MVC, interface responsiva, edição de vértices e cobertura de 80% permanecem em falta.

| Critério | Peso | v0.3.0 | v0.4.0 provisório | Fundamentação e limitações |
|---|---:|---:|---:|---|
| Qualidade Python | 15% | 15 | 15,5 | Índice de imagens, backup tipado e recuperação; `MainWindow` mantém responsabilidades extensas. |
| Arquitetura | 15% | 13 | 13,5 | Serviços de imagem, transação e backup independentes; sem controladores/modelos completos. |
| Funcionalidade | 15% | 16 | 16,5 | Backups versionados e prevenção de conflito; sem login, restore UI ou edição de vértices. |
| Design visual | 10% | 11 | 11 | Sem remodelação visual ou ensaio de ecrã. |
| Experiência de utilização | 10% | 16 | 16,5 | Recuperação/conflitos mais seguros; falta autenticação e fluxo visual de restauro. |
| Desempenho | 10% | 15 | 15,5 | Lookup de colisão indexado; falta benchmark da aplicação/miniaturas/máscara. |
| Segurança | 5% | 9 | 9 | `pip-audit` sem vulnerabilidades conhecidas; sem autenticação, cifragem ou auditoria clínica. |
| Estabilidade | 10% | 14 | 15,5 | Locks processuais e restore transacional; sem ensaio de encerramento em cada fase. |
| Testes/documentação | 5% | 17 | 17,5 | 99 + 12, relatórios e regressões multiprocessing; cobertura global 55%, gate remoto por validar. |
| Manutenção/escalabilidade | 5% | 13 | 13,5 | Index e serviços adicionais; módulo principal ainda monolítico. |
| **Total ponderado** | **100%** | **14,15/20** | **14,68/20** | **Estimativa limitada; não certifica produção.** |

## Limites e requisitos externos

- Não há identidade autenticada do especialista, audit trail clínico ou gestão de papéis.
- Backups e fotografias ficam em armazenamento local sem cifragem implementada; ACLs e proteção do volume são responsabilidade da instalação.
- `restore_revision_backup()` é uma API de serviço, não uma ação de UI protegida por autenticação.
- Um JSON legado ambíguo é bloqueado, não migrado automaticamente. O manifesto guarda UUIDs locais; a deteção de renomeação depende da identidade de ficheiro disponibilizada pelo sistema operativo e não há fluxo UI de reassociação manual.
- A interface não foi visualmente validada, redimensionada nem ensaiada em hardware tátil; o objetivo clínico e os formatos existentes foram preservados.
- A cobertura global (55%) fica abaixo do gate CI configurado (80%). O CI remoto não foi executado.
- Não foram produzidos executável Windows, capturas de ecrã reais nem benchmark end-to-end.
- Sem Git, não foi possível criar branch ou commits. `BioVision-v0.3.0-backup.zip` preserva o arquivo anterior ao v0.4.0.
- A aplicação **não está validada para produção clínica, conformidade regulamentar ou utilização com dados reais**.
