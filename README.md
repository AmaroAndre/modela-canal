# Modela Canal

Aplicativo para Windows que ajuda a produzir e programar vídeos de canais do YouTube. Código aberto (licença MIT).

Versão do código: 1.0.257

## Pastas
- `app/` - código em Python e a tela (`app/web`)
- `instalador/` - scripts para gerar o instalador e o pacote leve
- `Iniciar_Modela.pyw` - ponto de entrada

## Conta Google
O arquivo `app/cliente_google.json` **não** vem no repositório. Cadastre o seu próprio app no Google Cloud (OAuth, tipo "app para computador") e salve o arquivo com esse nome.

## Observação
Os scripts de `instalador/` usam o caminho `C:\agente-video\Modela_Canal`; ajuste para a sua pasta.

## Terceiros
O modelo `app/modelos/face_detection_yunet_2023mar.onnx` é do OpenCV Zoo (YuNet) e segue a licença do projeto original.
