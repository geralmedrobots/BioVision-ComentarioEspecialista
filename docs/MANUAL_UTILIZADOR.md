# Manual do utilizador — BioVision

## Iniciar sessão e escolher fotografias

1. Inicie com `bv.bat` em Windows ou `run_biovision.sh` em Linux.
2. Na primeira execução, crie a conta de administração. Passe a iniciar
   sessão com a sua conta local nas execuções seguintes.
3. Selecione a pasta BioVision. A galeria apresenta miniaturas de fotografias
   PNG, JPG/JPEG, BMP, TIFF e WebP. Use a roda, as teclas de navegação ou o
   arrasto para percorrer a lista.
4. Abra a fotografia pretendida. Uma fotografia sem JSON pode iniciar uma
   anotação. Se a identidade mudou ou a associação ficou ambígua, a aplicação
   assinala o conflito e pede validação antes de disponibilizar o registo.

## Anotar e submeter

- Percorra as cinco categorias existentes. Desenhe cada região diretamente
  sobre a fotografia. Na categoria atual, use **Editar vértices** para
  selecionar e mover um ponto. Os controlos de inserção e remoção estão
  disponíveis no mesmo editor.
- Use **Ampliar** e **Reduzir** ou a roda para alterar o zoom. Arraste com o
  botão do meio para deslocar a vista. **Ajustar** ou a tecla `0` repõe a vista.
- **Anular** e **Refazer** atuam no histórico da categoria atual. Pode usar
  `Ctrl+Z` e `Ctrl+Y` com o editor focado.
- No formulário, selecione a região anatómica e preencha os campos e o
  comentário. **Alternar vista** muda o mapa anatómico apresentado.
- Use **Submeter Informação** e aguarde a conclusão da máscara. Se a aplicação
  indicar que a revisão foi guardada e que há eventos de auditoria pendentes,
  preserve os ficheiros da pasta e abra novamente o conjunto para recuperar a
  publicação. Se o aviso persistir, solicite apoio técnico.
- Se outra instância alterar o registo, reabra-o, confirme os dados e volte a
  aplicar as alterações necessárias.

## Contas, associações e cópias

O perfil de revisor tem acesso de leitura. A administração pode gerir contas,
confirmar uma reassociação manual e restaurar cópias. O gestor de cópias
permite consultar e verificar revisões disponíveis para o registo selecionado.
O restauro repõe o JSON e a máscara correspondentes.

Guarde os conjuntos e as cópias na localização aprovada pela organização.
Em caso de erro de integridade, mantenha presentes os ficheiros originais, o
journal, os ficheiros de auditoria e as cópias até à recuperação.
