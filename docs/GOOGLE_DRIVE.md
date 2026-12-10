# Ensaio do Google Drive

Instale as dependências opcionais na pasta do projeto.

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[drive]"
.\.venv\Scripts\python.exe scripts/test_google_drive.py --credenciais "C:\caminho\cliente.json"
```

Utilize uma conta de teste autorizada no projeto biovision-cloud. O navegador regressa a um porto temporário no endereço de loopback. O ensaio cria uma pasta nova BioVision_API_Test e deixa nela dois ficheiros sintéticos para inspeção. Cada execução cria uma pasta independente. A autorização do ensaio dura apenas durante o processo.

O âmbito drive.file permite trabalhar com objetos criados pela aplicação ou expressamente autorizados para ela. A seleção de uma pasta não concede acesso automático aos ficheiros que já contém. O ensaio não requer o âmbito drive. Se o consentimento externo estiver em modo de teste, pode ser necessário voltar a autenticar a conta periodicamente.

O serviço reutilizável de autenticação guarda o token de renovação no cofre do sistema, associado ao cliente OAuth e ao utilizador local. Desligar elimina a credencial guardada. Para revogar a autorização na Google, remova o acesso nas definições de segurança da conta.

A galeria e a submissão clínica desta versão continuam locais. A autorização do ensaio não configura um conjunto clínico remoto.

## Ligação automática na aplicação

Ao abrir o BioVision com bv.bat, inicie sessão e selecione a pasta de trabalho. A aplicação procura um único ficheiro client_secret_*.json junto de ComentarioEspecialista.py. Para indicar outro caminho, defina BIOVISION_GOOGLE_CREDENTIALS. A ligação decorre em segundo plano. Na primeira utilização por conta clínica, autorize o acesso no navegador. Nos arranques seguintes, a aplicação tenta renovar a autorização guardada no cofre do sistema. O título da janela indica o resultado da ligação. Os ficheiros clínicos continuam a ser guardados na pasta local.
O ficheiro [oauth-desktop.exemplo.json](oauth-desktop.exemplo.json) ilustra o formato. Em cada instalação, utilize o JSON original transferido da Google.
