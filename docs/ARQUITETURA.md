# Arquitetura BioVision 0.6.0.dev1

## Antes da consolidação

A janela de 3 092 linhas construía a interface, coordenava navegação e sessão,
preparava a submissão e chamava diretamente a persistência. Já existiam
serviços, um controlador ROI, três diálogos separados e um modelo de estado.

```mermaid
flowchart LR
    L[ComentarioEspecialista.py] --> W[MainWindow]
    W --> V[Diálogos Tk]
    W --> C[Editor ROI]
    W --> S[Estado e serviços]
    S --> F[Registos, fotografias, máscaras e cópias]
```

## Depois da consolidação

O ponto de entrada compatível mantém `MainWindow`, associa as operações aos
componentes de apresentação e liga a sessão, o conjunto de imagens e o estado
tipado. A geometria anatómica vive numa configuração de leitura. As listas de
polígonos pertencem a `ApplicationState`. A máscara assíncrona recebe uma
cópia imutável dos dados necessários.

```mermaid
flowchart LR
    L[ComentarioEspecialista.py] --> W[Composição MainWindow]
    W --> V[Vistas Tk, galeria, formulário e diálogos]
    V --> C[Controladores de navegação, sessão, edição e submissão]
    C --> E[Estado, identidade, revisão e polígonos]
    C --> S[Serviços de autenticação, imagem, máscara e submissão]
    S --> T[Transações e repositório JSON]
    T --> F[JSON, PNG, cópia anterior e eventos pendentes]
    F --> A[Publicação idempotente no trilho de auditoria]
```

- `views/` mantém a apresentação e a interação Tk. `controllers/` orquestra
  os percursos existentes. As referências a componentes Tk estão tipadas em
  `WindowWidgets`.
- `services/clinical_submission.py` verifica a sessão e coordena as saídas
  validadas pelo journal. `services/audit_outbox.py` publica os eventos
  associados após a recuperação do journal.
- Os workers produzem dados de imagem ou bytes sem usar Tk. A janela processa
  as filas e decide se um resultado ainda pertence à seleção ou à submissão ativa.
- A janela ainda é o contrato comum entre vários controladores e vistas.
  A associação de métodos preserva as chamadas existentes e mantém alguns
  controladores dependentes dos widgets da janela.

- A vista fornece uma leitura tipada dos campos ao controlador clínico. A entrada legada e o formulário leem e preenchem os mesmos controlos, e a submissão consulta a seleção tipada para decidir se existe uma máscara associada.
