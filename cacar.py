"""Comece por aqui.

    python cacar.py                     abre o painel no navegador
    python cacar.py --agora             caça no terminal e mostra o resumo
    python cacar.py --todo-dia 08:00    o Windows passa a caçar sozinho todo dia (nunca = desliga)
"""
import argparse
import os
import re
import socket
import subprocess
import sys
import threading
import webbrowser
from pathlib import Path

from caca.cacada import POR_CACADA, Cacada
from caca.ferramentas import DECISOES
from caca.memoria import Memoria
from caca.modelo import Claude
from caca.painel import servidor

AQUI = Path(__file__).resolve().parent


def agendar(hora):
    """Registra a caçada no Agendador de Tarefas. Se o computador estava desligado na hora, roda quando ligar.

    Sem as duas opções de bateria, o Windows não roda a tarefa com o notebook fora da tomada, e não avisa.
    """
    if hora == "nunca":
        comando = "Unregister-ScheduledTask -TaskName 'Caca-estagio' -Confirm:$false"
    elif re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", hora):
        programa, roteiro, pasta = (str(p).replace("'", "''") for p in (Path(sys.executable).with_name("pythonw.exe"), AQUI / "cacar.py", AQUI))
        comando = (f"Register-ScheduledTask -Force -TaskName 'Caca-estagio' "
                   f"-Action (New-ScheduledTaskAction -Execute '{programa}' -Argument '\"{roteiro}\" --agora' -WorkingDirectory '{pasta}') "
                   f"-Trigger (New-ScheduledTaskTrigger -Daily -At {hora}) "
                   "-Settings (New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries)")
    else:
        sys.exit("Use a hora assim: 08:00. Para desligar: nunca")
    r = subprocess.run(["powershell", "-NoProfile", "-Command", "$ErrorActionPreference='Stop'; " + comando + " | Out-Null"])
    print("Não deu certo." if r.returncode else "Desligado." if hora == "nunca" else f"Pronto. Vou caçar todo dia às {hora}.")


def resumo(cacada):
    vagas = cacada.memoria.vagas()
    ultima = max((v["rodada"] for v in vagas), default=0)
    for decisao, sentido in DECISOES.items():
        for v in vagas:
            if v["rodada"] == ultima and v["conclusao"] and v["conclusao"]["decisao"] == decisao:
                print(f"\n[{decisao}] {v['titulo']} | {v['empresa']}\n  {v['conclusao']['motivo']}\n  {v['oficial'] or v['link']}")
    print("\n" + ("\n".join(cacada.avisos) or "Pronto. Para ver e responder: python cacar.py"))


def ja_aberto(porta):
    with socket.socket() as s:
        s.settimeout(0.4)
        return s.connect_ex(("127.0.0.1", porta)) == 0


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--agora", action="store_true", help="caça no terminal, sem painel")
    p.add_argument("--todo-dia", metavar="HORA", help="caça sozinho todo dia nesta hora, ou nunca para desligar")
    p.add_argument("--modelo", choices=["pequeno", "grande"], default="pequeno")
    p.add_argument("--limite", type=int, default=POR_CACADA, help="máximo de vagas por caçada")
    p.add_argument("--porta", type=int, default=8766)
    a = p.parse_args()
    if sys.stdout:
        sys.stdout.reconfigure(encoding="utf-8")
    if a.todo_dia:
        return agendar(a.todo_dia)
    endereco = f"http://localhost:{a.porta}"
    if not a.agora and ja_aberto(a.porta):
        print(f"O painel já está aberto em {endereco}")
        return webbrowser.open(endereco)
    (AQUI / "dados").mkdir(exist_ok=True)
    memoria = Memoria(AQUI / "dados" / "caca.db")
    memoria.arrumar()
    cacada = Cacada(memoria, AQUI / "dados" / "perfil.json", Claude(a.modelo), limite=a.limite)
    if a.agora:
        cacada.cacar()
        return resumo(cacada)
    painel = servidor(cacada, a.porta)
    print(f"Painel aberto em {endereco}\nPara fechar: Ctrl+C")
    if not os.environ.get("CACA_SEM_NAVEGADOR"):
        threading.Timer(0.5, webbrowser.open, [endereco]).start()
    try:
        painel.serve_forever()
    except KeyboardInterrupt:
        cacada.parar()


if __name__ == "__main__":
    main()
