# Relatório de segurança — BioVision 0.6.0.dev1

## Controlos exercitados

- A submissão, a reassociação e o restauro versionado fazem verificações no
  serviço. A submissão verifica a data de validade da sessão, o estado atual
  da conta, as permissões e a revisão esperada. Os testes recusaram uma sessão
  terminada e um perfil de revisor sem criar ficheiros clínicos.
- O serviço de autenticação conserva scrypt, salt individual, comparação de
  hashes, bloqueio após falhas e invalidação de sessões. Os testes exercitam
  provisionamento, alteração de perfil e palavra-passe, e desativação. Contas com palavras-passe iguais receberam salts e hashes distintos. Uma falha de escrita simulada preservou a base anterior.
- Novos ficheiros temporários da transação usam modo POSIX `0600`. Os
  diretórios privados de cópias usam `0700` quando criados e as cópias
  temporárias de um registo corrompido conservam o modo restrito inicial.
  Diretórios existentes e ficheiros fotográficos requerem proteção no
  ambiente de instalação. No Windows, os modos POSIX não configuram ACLs.
- O trilho mantém o JSONL e a cadeia SHA-256. A publicação é idempotente por
  UUID e o ponto de controlo local permite detetar remoção do fim da cadeia
  após reiniciar. A preparação da submissão grava os eventos junto do JSON e
  da máscara. O ensaio interrompeu a publicação após o primeiro evento e
  confirmou a conclusão sem duplicados numa instância nova. Os testes também recusaram um identificador reutilizado para outra revisão, um ponto de controlo inválido e um evento final interrompido. A verificação integral lê linha a linha.

## Análise executada

- Bandit em `controllers`, `core`, `security`, `services`, `views`,
  `assets` e `ComentarioEspecialista.py`. Nenhuma ocorrência média ou alta.
  A análise integral assinalou a ocorrência baixa B606 em
  `os.startfile` no lançador do teclado virtual local. O destino é um
  caminho constante de sistema, utilizado apenas em Windows. A ocorrência
  continua visível no [resultado integral](analise-estatica.json).
- `pip-audit` sobre `requirements.txt` e `requirements-dev.lock`.
  A execução devolveu ausência de vulnerabilidades conhecidas nos requisitos
  auditados. A análise não inclui as dependências do sistema Ubuntu nem os
  controlos do anfitrião.

## Fronteiras e limitações

A proteção contra acesso direto a fotografias, JSON, máscaras, contas,
cópias, configuração e trilhos depende das contas do sistema operativo,
das ACLs e do volume. A aplicação não configura ACLs de implantação nem
encripta os formatos existentes. Um utilizador com privilégios para alterar
simultaneamente o trilho, o ponto de controlo e os ficheiros pode reescrever
o histórico. O repositório JSON e o motor de transações são componentes de
infraestrutura de confiança. O restauro versionado também publica o evento através da caixa de saída.
Um teste interrompeu a publicação depois de restaurar o par e confirmou a
recuperação sem duplicados. As cópias são criadas com verificação de
permissão no serviço dos fluxos gráficos e na submissão. Os testes POSIX
verificaram diretórios de revisão com modo 0700 e JSON, PNG e manifesto
com modo 0600. A criação de cópias e a gestão de contas registam a intenção
antes da alteração. A conclusão destas operações, a reassociação e o
restauro legado de JSON ainda têm auditoria separada. 
Falhas físicas de energia e armazenamento,
ACLs institucionais e proteção contra utilizadores privilegiados exigem
validação externa.
