# 📹 EduCam — Sistema de Monitoramento IP

**Central de monitoramento de câmeras IP desenvolvida em Python, com processamento local e interface gráfica desktop.**

O EduCam surgiu com o objetivo de conectar, controlar e gerenciar câmeras de segurança IP sem depender exclusivamente dos aplicativos originais dos fabricantes.

O projeto utiliza protocolos RTSP e ONVIF para comunicação com dispositivos conectados à rede local.

## 🚀 Funcionalidades

- Monitoramento de câmeras em tempo real
- Visualização simultânea de até 16 câmeras
- Descoberta automática de dispositivos ONVIF
- Suporte a conexões RTSP via TCP e UDP
- Controle de movimentação PTZ
- Captura de imagens
- Gravação de vídeos em MP4
- Detecção de movimento
- Rastreamento experimental de movimento
- Mapa de calor
- Histórico de eventos
- Biblioteca de gravações
- Exportação de trechos de vídeo
- Controle de armazenamento
- Máscaras de privacidade
- Notificações via Telegram e WhatsApp
- Temas claro e escuro
- Reconexão automática
- Modos de transmissão com diferentes opções de desempenho

## 🛠️ Tecnologias utilizadas

| Tecnologia | Finalidade |
|------------|------------|
| Python | Desenvolvimento principal |
| OpenCV | Processamento de imagens e vídeos |
| Tkinter | Interface gráfica |
| Pillow | Manipulação de imagens |
| NumPy | Processamento de dados |
| FFmpeg | Transmissão e gravação de vídeos |
| SQLite | Armazenamento de eventos |
| RTSP | Comunicação de vídeo |
| ONVIF | Controle de câmeras IP |
| Threading | Processamento simultâneo |

## 🧠 Arquitetura

```mermaid
flowchart LR
    A[Câmeras IP] -->|RTSP| B[Engine de vídeo]
    B --> C[Interface gráfica]
    B --> D[Detecção de movimento]
    B --> E[Gravação FFmpeg]
    D --> F[Histórico de eventos]
    D --> G[Notificações]
    C -->|ONVIF| A
```

## 📁 Estrutura do projeto

```text
EduCam/
├── educam.py
├── engine.py
├── onvif.py
├── core.py
├── services.py
├── requirements.txt
├── test_core.py
├── test_v2.py
├── INICIAR.bat
├── DEMONSTRACAO.bat
└── README.md
```

## ⚙️ Instalação

### Requisitos

- Windows 10 ou 11
- Python 3.12
- Câmera IP compatível com RTSP
- Computador e câmera conectados à mesma rede local

### Instalar dependências

```bash
pip install -r requirements.txt
```

### Executar o projeto

```bash
python educam.py
```

Também é possível executar diretamente pelo arquivo `INICIAR.bat`.

## 🖥️ Modo demonstração

O EduCam possui um modo de demonstração que permite testar a interface sem possuir uma câmera física.

```bash
python educam.py --demo
```

## 📡 Protocolos de comunicação

O sistema utiliza:

- **RTSP:** transmissão de vídeo pela rede.
- **ONVIF:** descoberta, configuração e controle de câmeras compatíveis.
- **TCP e UDP:** alternativas de transporte de vídeo.

A compatibilidade depende do fabricante, modelo e firmware de cada dispositivo.

## 🔒 Segurança e privacidade

O EduCam foi desenvolvido com foco no monitoramento local.

- Gravações armazenadas no computador.
- Senhas das câmeras não armazenadas permanentemente.
- Máscaras de privacidade.
- Notificações externas opcionais.
- Não depende obrigatoriamente de armazenamento em nuvem.

Não é recomendado expor as portas RTSP e ONVIF diretamente na internet.

## 🧪 Testes

```bash
python -m unittest -v test_core test_v2
```

O projeto inclui testes automatizados para configurações, comunicação simulada, gravações e serviços locais.

## 📈 Próximas melhorias

- [ ] Ampliação da compatibilidade com câmeras IP
- [ ] Redução da latência das transmissões
- [ ] Melhorias no gerenciamento simultâneo de câmeras
- [ ] Otimização do desempenho
- [ ] Desenvolvimento de instalador para Windows

## 📌 Status do projeto

🚧 **Em desenvolvimento — Versão 2.0**

Algumas funcionalidades dependem dos recursos disponibilizados por cada câmera. O rastreamento atual utiliza movimento genérico, sem reconhecimento facial ou classificação de pessoas e objetos. A gravação de vídeo é sem áudio.

## 👨‍💻 Desenvolvedor

**Eduardo Machado Ferla**

Estudante de Análise e Desenvolvimento de Sistemas (ADS).

Projeto desenvolvido com o objetivo de aplicar conhecimentos de programação, redes de computadores, protocolos de comunicação, visão computacional e desenvolvimento de software.

---

**EduCam — Monitoramento local e controle de câmeras IP.**
