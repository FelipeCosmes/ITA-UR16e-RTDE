# ITA-UR16e-RTDE

Controle do robô colaborativo **Universal Robots UR16e** usando a interface
**RTDE** (Real-Time Data Exchange) através da biblioteca Python
[`ur_rtde`](https://sdurobotics.gitlab.io/ur_rtde/).

*Introdução à Engenharia* — ITA.

## Conteúdo

| Arquivo | Descrição |
|---------|-----------|
| `comandos-basicos.ipynb` | Notebook com os comandos básicos de RTDE (ler pose/juntas, `moveL`, `moveJ`, `moveUntilContact`). |
| `interface/` | Interface gráfica (PyQt5) para movimentar o robô interativamente. |

## Instalação

Requer Python 3.8+.

```bash
pip install -r requirements.txt
```

Isso instala o `ur_rtde` e o `PyQt5`.

## Interface gráfica

A aplicação tem duas páginas. Cada eixo/junta pode ser operado em **dois
modos**, alternáveis pelo botão **"Usar slider" / "Usar botões"**:

- **Botões `−` / `+`** (passo discreto): cada clique move um incremento fixo
  (`moveL`/`moveJ`).
- **Slider** (absoluto): arraste e **solte** para o robô ir até o valor
  escolhido.

O movimento roda numa thread separada para não travar a interface, e os
controles ficam desabilitados enquanto o robô se move.

- **Cartesiano (TCP):** **X, Y, Z** (posição) e **RX, RY, RZ** (orientação).
- **Juntas (graus):** cada uma das 6 juntas.

Recursos:

- Campo de **IP** e botão **Conectar / Desconectar**.
- Botão **Home** (ícone de casa): leva as juntas para
  `[90, -90, 90, -90, -90, 0]` graus.
- Botão para **alternar botões ⇄ slider**.
- **Slider de velocidade** (começa em 20% por segurança).
- **Passo configurável** (modo botões): linear (X/Y/Z) em mm — padrão
  **10 mm** — e angular (RX/RY/RZ e juntas) em graus — padrão **5°**.
- Leitura da **pose** e dos **ângulos das juntas** em tempo real.
- Botão **PARAR** sempre visível, que interrompe o movimento imediatamente.

### Como executar

```bash
cd interface
python main.py
```

1. Verifique se está no modo Remote Control no Teach Pedant
2. Confira o IP do robô (padrão: `169.254.206.123`) e clique **Conectar**.
3. Ajuste a velocidade e o tamanho do passo.
4. Escolha a aba (Cartesiano ou Juntas) e **clique** nos botões `−` / `+`
   (cada clique = um passo).

## Segurança

> ⚠️ O robô se move de verdade. Antes de usar:
> - Mantenha a **parada de emergência** física ao alcance.
> - Comece com a velocidade baixa.
> - Garanta que a área ao redor do robô esteja livre.
>
> Ao soltar o botão, fechar a janela ou clicar em **PARAR**, o movimento é
> interrompido automaticamente.

## Configuração de rede

O UR16e e o computador precisam estar na mesma rede. O IP padrão
(`169.254.x.x`) é um endereço *link-local*, típico de uma conexão Ethernet
direta entre o PC e o robô. Ajuste o IP conforme a configuração do robô
