"""Camada de comunicacao com o robo UR16e via RTDE.

Encapsula a conexao e os comandos de movimento por velocidade
(speedL / speedJ) usados pela interface de "pressionar e segurar".
"""

import math

try:
    from rtde_control import RTDEControlInterface as RTDEControl
    from rtde_receive import RTDEReceiveInterface as RTDEReceive
    RTDE_AVAILABLE = True
except ImportError:  # pragma: no cover - ambiente sem ur_rtde
    RTDE_AVAILABLE = False


# Aceleracoes usadas nos movimentos por passo (valores conservadores)
ACC_LINEAR = 0.5      # m/s^2  -> usada no moveL
ACC_JOINT = 1.0       # rad/s^2 -> usada no moveJ
ACC_STOP = 2.0        # desaceleracao ao parar (stopL/stopJ)

# --- Ajustes contra o Protective Stop "C271A1: Runtime is too much behind" ---
# Frequencia menor que os 500 Hz padrao do e-Series: cada ciclo de controle
# tem mais folga (8 ms em vez de 2 ms), tolerando melhor o jitter do PC.
CONTROL_FREQUENCY = 125.0   # Hz
RECEIVE_FREQUENCY = 125.0   # Hz
# Prioridade de tempo real das threads de comunicacao do ur_rtde. Exige
# permissao no Linux (ver README); se nao for permitida, ha fallback sem ela.
RT_PRIORITY_CONTROL = 90
RT_PRIORITY_RECEIVE = 85


class RobotController:
    """Wrapper fino sobre as interfaces RTDE de controle e leitura."""

    def __init__(self):
        self.rtde_c = None
        self.rtde_r = None
        self.ip = None
        self.rt_active = False  # True se conectou com prioridade de tempo real

    # ------------------------------------------------------------------ #
    # Conexao
    # ------------------------------------------------------------------ #
    def connect(self, ip):
        """Conecta ao robo. Lanca excecao se falhar.

        Tenta primeiro com prioridade de tempo real (rt_priority); se o sistema
        nao permitir, reconecta sem ela e marca self.rt_active = False.
        """
        if not RTDE_AVAILABLE:
            raise RuntimeError(
                "Biblioteca ur_rtde nao encontrada. Instale com: pip install ur_rtde"
            )
        self.disconnect()

        flags = RTDEControl.FLAG_UPLOAD_SCRIPT
        try:
            self.rtde_c = RTDEControl(
                ip, CONTROL_FREQUENCY, flags, 50002, RT_PRIORITY_CONTROL
            )
            self.rtde_r = RTDEReceive(
                ip, RECEIVE_FREQUENCY, [], False, False, RT_PRIORITY_RECEIVE
            )
            self.rt_active = True
        except Exception:
            # Fallback: prioridade de tempo real provavelmente nao permitida.
            # Reconecta sem rt_priority (ainda com frequencia reduzida).
            self.disconnect()
            self.rtde_c = RTDEControl(ip, CONTROL_FREQUENCY, flags)
            self.rtde_r = RTDEReceive(ip, RECEIVE_FREQUENCY)
            self.rt_active = False

        self.ip = ip

    def is_connected(self):
        try:
            return (
                self.rtde_c is not None
                and self.rtde_r is not None
                and self.rtde_c.isConnected()
                and self.rtde_r.isConnected()
            )
        except Exception:
            return False

    def disconnect(self):
        """Para qualquer movimento e encerra a conexao de forma segura."""
        if self.rtde_c is not None:
            try:
                self.rtde_c.speedStop(ACC_STOP_LINEAR)
            except Exception:
                pass
            try:
                self.rtde_c.stopScript()
            except Exception:
                pass
            try:
                self.rtde_c.disconnect()
            except Exception:
                pass
        if self.rtde_r is not None:
            try:
                self.rtde_r.disconnect()
            except Exception:
                pass
        self.rtde_c = None
        self.rtde_r = None
        self.ip = None
        self.rt_active = False

    # ------------------------------------------------------------------ #
    # Leitura de estado
    # ------------------------------------------------------------------ #
    def get_pose(self):
        """Pose do TCP: [x, y, z, rx, ry, rz] (metros e rad). None se indisponivel."""
        if self.rtde_r is None:
            return None
        try:
            return self.rtde_r.getActualTCPPose()
        except Exception:
            return None

    def get_joints(self):
        """Angulos das 6 juntas em rad. None se indisponivel."""
        if self.rtde_r is None:
            return None
        try:
            return self.rtde_r.getActualQ()
        except Exception:
            return None

    # ------------------------------------------------------------------ #
    # Primitivas de movimento (bloqueantes)
    # ------------------------------------------------------------------ #
    def move_pose(self, pose, speed):
        """Move o TCP (linear) para a pose dada [x,y,z,rx,ry,rz] (m, rad)."""
        if self.rtde_c is None:
            return
        self.rtde_c.moveL(list(pose), speed, ACC_LINEAR)

    def move_joints(self, q, speed):
        """Move para a configuracao de juntas dada (6 valores em rad)."""
        if self.rtde_c is None:
            return
        self.rtde_c.moveJ(list(q), speed, ACC_JOINT)

    # ------------------------------------------------------------------ #
    # Movimento por passo (um clique = um incremento)
    # ------------------------------------------------------------------ #
    def step_cartesian(self, axis, delta, speed):
        """Move o TCP somando 'delta' no eixo indicado (0..5 = x,y,z,rx,ry,rz).

        delta em metros (eixos 0-2) ou rad (eixos 3-5). Bloqueante.
        """
        pose = self.get_pose()
        if pose is None:
            return
        target = list(pose)
        target[axis] += delta
        self.move_pose(target, speed)

    def step_joint(self, joint, delta, speed):
        """Move a junta indicada (0..5) somando 'delta' rad. Bloqueante."""
        joints = self.get_joints()
        if joints is None:
            return
        target = list(joints)
        target[joint] += delta
        self.move_joints(target, speed)

    # ------------------------------------------------------------------ #
    # Movimento absoluto (slider: vai para o valor escolhido)
    # ------------------------------------------------------------------ #
    def set_cartesian_axis(self, axis, value, speed):
        """Define o eixo indicado do TCP para 'value' (m ou rad), mantendo o resto."""
        pose = self.get_pose()
        if pose is None:
            return
        target = list(pose)
        target[axis] = value
        self.move_pose(target, speed)

    def set_joint(self, joint, value, speed):
        """Define a junta indicada para 'value' rad, mantendo as demais."""
        joints = self.get_joints()
        if joints is None:
            return
        target = list(joints)
        target[joint] = value
        self.move_joints(target, speed)

    def stop(self):
        """Para imediatamente qualquer movimento em andamento."""
        if self.rtde_c is None:
            return
        try:
            self.rtde_c.stopL(ACC_STOP)
        except Exception:
            pass
        try:
            self.rtde_c.stopJ(ACC_STOP)
        except Exception:
            pass
