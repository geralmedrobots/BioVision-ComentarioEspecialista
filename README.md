# BioVision 0.6.0.dev1 — Comentário Especialista

Aplicação desktop Python para revisão e anotação especializada de imagens de feridas. A aplicação mantém o fluxo existente: seleção da pasta de imagens, galeria de miniaturas clicáveis, anotação nas cinco categorias ROI, localização anatómica, preenchimento dos campos clínicos e gravação do comentário no JSON associado.

Esta compilação de desenvolvimento integra a consolidação técnica. A evidência e os critérios pendentes constam em [Consolidação do BioVision](docs/CONSOLIDACAO_BIOVISION.md).

## Requisitos e instalação

- Python 3.12 ou 3.13.
- Tkinter disponível na instalação de Python.
- Dependências de execução fixadas em `requirements.txt`: Pillow 13.0.0, NumPy 2.5.5 e OpenCV 4.14.0.94.
- `requirements-dev.lock` fixa o ambiente de desenvolvimento Python 3.13 validado em Windows.
- No Windows, instale os requisitos na pasta do projeto:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.lock
.\.venv\Scripts\python.exe -m pip install --no-deps -e .
```

Inicie com `bv.bat` ou:

```powershell
python ComentarioEspecialista.py
```

Na primeira execução, crie explicitamente a conta de administração; não existe
palavra-passe predefinida. Nas execuções seguintes, inicie sessão com uma conta
local. Os hashes de palavra-passe usam scrypt e as contas ficam em
`%LOCALAPPDATA%\BioVision\accounts.json` no Windows ou em
`$XDG_DATA_HOME/BioVision/accounts.json` no Linux (por omissão,
`~/.local/share/BioVision/accounts.json`). O timeout absoluto predefinido é
15 minutos e pode ser configurado com `BIOVISION_SESSION_TIMEOUT_SECONDS`
(mínimo 60 segundos). A sessão bloqueia a interface e exige autenticação da
mesma conta para retomar o contexto clínico.

O histórico de autenticação offline fica em
`%LOCALAPPDATA%\BioVision\.biovision-auth-audit.jsonl` no Windows ou junto da
base de contas no Linux. Cada conjunto clínico tem também
`.biovision-audit.jsonl`, com eventos de sessão, gravações clínicas,
alterações de anotações, reassociações e cópias/restauros. Os ledgers usam
encadeamento SHA-256 e são verificados antes de serem utilizados; isto deteta
corrupção e alterações, mas não impede a substituição simultânea do ficheiro
por utilizadores com privilégios no sistema operativo. O ponto de controlo local também permite detetar truncamentos quando o ficheiro de controlo é preservado. Não são registadas
palavras-passe nem texto dos comentários no audit trail.

Em Linux, o lançador `run_biovision.sh` utiliza `.venv/bin/python` ou `python3`. Crie primeiro um ambiente virtual e instale `requirements.txt`; assegure que Tcl/Tk está instalado. O fluxo gráfico foi ensaiado em Windows com Python 3.13 e em Ubuntu 24.04 sobre WSL2 com Xvfb e Python 3.12. A distribuição Linux deve ser validada no ambiente de destino.

Selecione a pasta que contém as fotografias de feridas; a galeria mostra imagens PNG, JPG/JPEG, BMP, TIFF ou WebP, incluindo imagens sem JSON. As miniaturas são carregadas em grupos de 24 conforme necessário, com colunas responsivas. Toque/clique numa miniatura para iniciar ou continuar a anotação; arraste para percorrer em ecrãs táteis, ou utilize a roda, barra vertical e Page Up/Page Down/Home/End. Uma gravação só termina com confirmação depois de validar e guardar o JSON e a máscara combinada. Os nomes sem colisão mantêm a convenção histórica; quando várias fotografias partilham o nome base, cada uma recebe um JSON e uma máscara distintos. O índice oculto `.biovision-image-associations.json` preserva identificadores e associações entre reinícios, incluindo renomeações detetáveis pelo identificador de ficheiro do sistema operativo. Não elimine esse índice; quando uma associação não puder ser confirmada, a aplicação bloqueia a seleção em vez de atribuir silenciosamente um registo legado ambíguo. As imagens `_mixed_roi.png` geradas não aparecem como fotografias de entrada.

## Dados e compatibilidade

Os registos continuam em ficheiros JSON, sem migração de esquema. Os nomes de campos usados pela aplicação, incluindo `roi tecido intacto`, `roi da ferida`, `roi tecido necrotico`, `roi infetado`, `roi tecido sao` e `momento de captura`, são mantidos. Campos desconhecidos são preservados durante a gravação. Os cinco valores ROI são escritos também quando uma lista fica vazia, para que uma eliminação intencional persista. Máscaras combinadas mantêm 640×480, cores RGB e prioridade de sobreposição histórica; são redimensionadas com vizinho mais próximo para evitar cores categóricas inválidas.

Uma submissão clínica prepara o JSON, a cópia válida `.json.bak` e a máscara em ficheiros temporários, valida-os e regista um journal de recuperação antes das substituições. Os eventos de submissão são preparados na mesma transação e retomados na abertura se ficarem pendentes. Em falha, tenta restaurar os ficheiros anteriores; após encerramento inesperado, a próxima abertura da pasta tenta concluir a transação. As gravações BioVision usam bloqueio por ficheiro e comparação SHA-256 com a versão carregada para detetar alterações concorrentes. A recuperação bloqueia os ficheiros relacionados em ordem determinística durante validação, rollback e limpeza. Outros módulos que escrevam diretamente nos ficheiros não respeitam necessariamente esses bloqueios; a integração tem de ser validada com os respetivos componentes.

Antes de substituir um par JSON/máscara existente e válido, a aplicação guarda uma revisão versionada em `.biovision_backups/`, com identificador, data e SHA-256 de ambos os ficheiros. A retenção predefinida é de 20 revisões e 365 dias. O gestor gráfico `views/backup_view.py` lista cópias verificadas, cria revisões e permite restauro confirmado do par JSON/máscara; a operação de restauro exige permissão de administração também no serviço de persistência. A cópia não é cifrada: proteja a pasta clínica e as cópias através das ACLs e do volume cifrado aprovados pela organização.

## Arquitetura atual

`ComentarioEspecialista.py` compõe a janela e mantém o ponto de entrada. As
vistas de galeria, anotação clínica e diálogos estão em `views/`. Os
controladores coordenam a navegação, a sessão, o editor e a submissão. O estado
tipado, incluindo a identidade selecionada, a revisão e os polígonos, está em
`core/`. Os serviços validam, geram máscaras, coordenam transações e persistem
os formatos existentes. Consulte a [descrição da arquitetura](docs/ARQUITETURA.md).

## Testes

Execute os testes automatizados e a verificação de cobertura.

```powershell
python -m pytest -v
python -m pytest --cov --cov-report=term-missing --cov-fail-under=90
```

Em Ubuntu, execute o teste gráfico num ecrã ligado ou com Xvfb. A variável
`BIOVISION_EXIGIR_ECRA=1` transforma a indisponibilidade do ecrã numa falha de
teste. O ensaio usa uma pasta e contas sintéticas e valida a autenticação,
anotação, persistência, recuperação da associação e restauro. A cobertura global apurada foi de 90,03% em Windows e 90,06% em Ubuntu com Xvfb. Os resultados
medidos estão no [relatório de consolidação](docs/CONSOLIDACAO_BIOVISION.md).

## Segurança e limitações operacionais

Existe autenticação local offline com hash scrypt, provisionamento inicial explícito, timeout de sessão, perfis de administração/especialista/revisor e bloqueio após falhas repetidas. Os ledgers de auditoria registam sucessos/falhas de autenticação e operações clínicas/de administração suportadas; são append-only por convenção e encadeados por SHA-256, mas não são invioláveis contra administradores do sistema operativo. A submissão e o restauro versionado verificam a sessão no serviço e gravam os eventos de sucesso no mesmo journal que a revisão. A gestão de contas regista a intenção antes de aplicar alterações. A reassociação de imagens, a gestão de contas e o restauro de cópias também aplicam autorização nos serviços. Não existe encriptação em repouso nem integração de identidade corporativa; `JsonRepository` e `commit_files` continuam APIs genéricas que podem ser invocadas por outros módulos sem contexto de autorização. A implementação atual não estabelece uma fronteira de segurança completa contra código local ou utilizadores privilegiados do sistema operativo. Configure ACLs e encriptação do volume através da infraestrutura aprovada pela organização. Os backups versionados têm verificações de integridade, mas não são resistentes a um utilizador privilegiado que altere ficheiros e respetivos manifestos. Os logs técnicos não recebem comentários nem conteúdo clínico; não foi introduzido serviço externo nem telemetria.

Esta versão não constitui validação clínica, regulamentar ou operacional para produção. Antes de utilização clínica, valide-a com dados sintéticos e amostras legadas aprovadas, confirme as convenções de máscara e coordenadas com os consumidores BioVision, execute ensaios de interface/segurança e teste a recuperação em Windows e no ambiente de destino.
