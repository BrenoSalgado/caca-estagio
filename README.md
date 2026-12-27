# Caça-estágio

Um agente que lê vagas de estágio em TI, confere cada uma no site da empresa e risca as que não prestam. Quando uma vale, ele deixa sua apresentação escrita. Quem envia é você.

![Painel com 24 vagas reais: quatro circuladas com "Vale!" e as outras com o motivo anotado em vermelho](imagens/painel.png)

Na primeira caçada, em 27/12/2026, ele leu 24 anúncios em 67 segundos. O site da empresa abriu em 17. Desses, 4 já tinham fechado e 1 era banco de talentos.

## Rodar

Precisa de Python (testei no 3.12) e do Claude Code instalado e logado. Não tem nada para instalar com pip.

| Comando | O que faz |
|---|---|
| `python cacar.py` | Abre o painel em http://localhost:8766 |
| `python cacar.py --agora` | Caça no terminal e mostra o resumo |
| `python cacar.py --todo-dia 08:00` | O Windows passa a caçar sozinho todo dia, mesmo fora da tomada. Se o computador estava desligado na hora, ele caça quando ligar. Para desligar, use `nunca`. Se mudar a pasta de lugar, rode de novo |

## O que o código não deixa o modelo fazer

- Citar um trecho que não está na página.
- Dizer que a vaga vale se o site da empresa não mostrou a vaga.
- Dizer que a vaga fechou só porque a página veio vazia ou com erro.
- Eliminar uma vaga por um dado seu que ele não sabe. Ele pergunta.
- Pôr na apresentação uma habilidade que não está no seu perfil.
- Errar a conta da jornada por esquecer o almoço.
- Enviar candidatura. Essa ação não existe.

Cada trava devolve o motivo, e o modelo tenta de novo. Está tudo em [ferramentas.py](caca/ferramentas.py).

## Quanto ele acerta

São 30 vagas fictícias com uma pegadinha cada, guardadas para o fim.

| Quem decide | Certas | Aprovou vaga ruim | Custo de mil vagas |
|---|---|---|---|
| Claude, só com o anúncio | 20 de 90 | 57 | US$ 0,80 |
| Palavras-chave, sem IA | 19 de 30 | 9 | zero |
| Claude, com anúncio e site | 79 de 90 | 9 | US$ 0,70 |
| **O agente** | **87 de 90** | **3** | **US$ 0,95** |

Os 3 erros foram a mesma vaga, que pedia diploma. Corrigi a regra e ele passou a acertar 90 de 90, mas aí a prova já não era novidade. O número que vale é 87.

A prova também serve de alarme. Numa mudança das travas o resultado caiu para 88, e foi assim que apareceu um conserto malfeito.

Para repetir: `python avaliar.py --parte prova --repetir 3`. Os resultados ficam em `avaliacoes/`. Os testes das travas rodam com `python -m unittest discover testes`.

## Limites

- As vagas da prova são inventadas e foram escritas com a ajuda da mesma IA. O número serve para comparar os quatro, não para prometer 97% na vida real.
- Só lê duas fontes: o eu.dev.br e 8 repositórios de vagas do GitHub, dos últimos 45 dias, até 24 vagas por caçada.
- Em 7 das 24 vagas o site da empresa não abriu para ele. Ele respeita o robots.txt e não força bloqueio.
- Não volta às vagas que já decidiu. Uma que valia ontem pode ter fechado hoje.
- O custo está a preço de API. Com um plano do Claude, sai do limite do plano.

## Seus dados

Perfil, vagas e decisões ficam em `dados/`, no seu computador, e o `.gitignore` impede que subam para o GitHub. O modelo recebe o texto das vagas e o seu perfil, que não pede nome, e-mail nem telefone.
