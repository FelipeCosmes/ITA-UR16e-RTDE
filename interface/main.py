"""Interface grafica para controlar o robo UR16e (Universal Robots) via RTDE.

Duas paginas:
  - Cartesiano: movimenta o TCP em X, Y, Z, RX, RY, RZ
  - Juntas: movimenta cada uma das 6 juntas (em graus)

Cada eixo/junta pode ser operado de dois modos (alternaveis por botao):
  - Botoes - / + : cada clique move um passo fixo (moveL / moveJ).
  - Slider      : arraste e solte para ir ao valor escolhido (absoluto).

Ha tambem um botao Home que leva as juntas para [90, -90, 90, -90, -90, 0] graus.

Os movimentos rodam numa thread separada para nao travar a interface; os
controles ficam desabilitados enquanto o robo se move.

Execute com:  python main.py
"""

import math
import sys

from PyQt5.QtCore import Qt, QThread, QTimer, pyqtSignal
from PyQt5.QtGui import QFont
from PyQt5.QtWidgets import (
    QApplication,
    QDoubleSpinBox,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSlider,
    QStyle,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from robot import RobotController


# Velocidade dos movimentos (com o slider de velocidade em 100%)
MAX_LINEAR_SPEED = 0.25    # m/s   -> moveL (cartesiano)
MAX_JOINT_SPEED = 0.80     # rad/s -> moveJ (juntas)

# Passos padrao (modo botoes)
DEFAULT_STEP_MM = 10.0     # passo linear (X, Y, Z)
DEFAULT_STEP_DEG = 5.0     # passo angular (RX, RY, RZ e juntas)

# Posicao "home" (juntas, em graus)
HOME_DEG = [90, -90, 90, -90, -90, 0]

CARTESIAN_AXES = ["X", "Y", "Z", "RX", "RY", "RZ"]
JOINT_NAMES = [f"Junta {i + 1}" for i in range(6)]

# Limites dos sliders (em unidades de exibicao: mm ou graus)
RANGE_LINEAR = (-1000, 1000)   # mm
RANGE_ANGULAR = (-180, 180)    # graus (RX/RY/RZ)
RANGE_JOINT = (-360, 360)      # graus (juntas)


class MoveWorker(QThread):
    """Executa um movimento bloqueante (moveL/moveJ) fora da thread da UI."""

    finished_move = pyqtSignal(bool, str)  # (sucesso, mensagem de erro)

    def __init__(self, fn):
        super().__init__()
        self._fn = fn

    def run(self):
        try:
            self._fn()
            self.finished_move.emit(True, "")
        except Exception as exc:  # noqa: BLE001
            self.finished_move.emit(False, str(exc))


class JogRow(QWidget):
    """Linha de um eixo/junta, alternavel entre botoes - / + e um slider."""

    def __init__(self, label, unit, vmin, vmax, on_step, on_set):
        super().__init__()
        self.unit = unit
        self._dragging = False
        self._on_set = on_set

        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)

        name = QLabel(label)
        name.setMinimumWidth(70)
        name.setFont(QFont("", 11, QFont.Bold))

        self.value_label = QLabel("--")
        self.value_label.setMinimumWidth(110)
        self.value_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.value_label.setStyleSheet("font-family: monospace; font-size: 13px;")

        layout.addWidget(name)
        layout.addWidget(self.value_label)
        layout.addStretch()

        # --- Modo botoes ---
        self.buttons_widget = QWidget()
        bl = QHBoxLayout(self.buttons_widget)
        bl.setContentsMargins(0, 0, 0, 0)
        self.btn_minus = QPushButton("−")  # minus sign
        self.btn_plus = QPushButton("+")
        for btn in (self.btn_minus, self.btn_plus):
            btn.setFixedSize(56, 40)
            btn.setFont(QFont("", 16, QFont.Bold))
        self.btn_minus.clicked.connect(lambda: on_step(-1))
        self.btn_plus.clicked.connect(lambda: on_step(+1))
        bl.addWidget(self.btn_minus)
        bl.addWidget(self.btn_plus)
        layout.addWidget(self.buttons_widget)

        # --- Modo slider ---
        self.slider_widget = QWidget()
        sl = QHBoxLayout(self.slider_widget)
        sl.setContentsMargins(0, 0, 0, 0)
        self.slider = QSlider(Qt.Horizontal)
        self.slider.setMinimum(int(vmin))
        self.slider.setMaximum(int(vmax))
        self.slider.setMinimumWidth(200)
        self.target_label = QLabel("")
        self.target_label.setMinimumWidth(95)
        self.target_label.setStyleSheet("font-family: monospace; color: #2471a3;")
        self.slider.sliderPressed.connect(lambda: setattr(self, "_dragging", True))
        self.slider.sliderReleased.connect(self._on_release)
        self.slider.valueChanged.connect(self._on_value_changed)
        sl.addWidget(self.slider)
        sl.addWidget(self.target_label)
        layout.addWidget(self.slider_widget)

        self.slider_widget.setVisible(False)  # comeca no modo botoes

    # -- formatacao --
    def _fmt(self, value):
        return f"{value:8.1f} mm" if self.unit == "mm" else f"{value:8.2f} °"

    # -- slider --
    def _on_release(self):
        self._dragging = False
        if self._on_set is not None:
            self._on_set(float(self.slider.value()))

    def _on_value_changed(self, value):
        self.target_label.setText(f"→ {self._fmt(float(value))}")

    # -- leitura periodica --
    def update_reading(self, value):
        self.value_label.setText(self._fmt(value))
        if not self._dragging:
            iv = max(self.slider.minimum(), min(self.slider.maximum(), int(round(value))))
            self.slider.blockSignals(True)
            self.slider.setValue(iv)
            self.slider.blockSignals(False)
            self.target_label.setText(f"→ {self._fmt(float(iv))}")

    def clear_reading(self):
        self.value_label.setText("--")

    # -- modo / habilitacao --
    def set_mode(self, slider_mode):
        self.buttons_widget.setVisible(not slider_mode)
        self.slider_widget.setVisible(slider_mode)

    def set_enabled(self, enabled):
        self.btn_minus.setEnabled(enabled)
        self.btn_plus.setEnabled(enabled)
        self.slider.setEnabled(enabled)


class MainWindow(QWidget):
    def __init__(self):
        super().__init__()
        self.robot = RobotController()
        self.busy = False           # True enquanto um movimento esta em curso
        self.worker = None
        self.slider_mode = False

        self.setWindowTitle("UR16e - Controle RTDE")
        self.setMinimumWidth(620)

        root = QVBoxLayout(self)
        root.addLayout(self._build_connection_bar())
        root.addWidget(self._build_params())
        root.addLayout(self._build_actions_bar())
        root.addWidget(self._build_tabs())
        root.addWidget(self._build_stop_button())

        self.all_rows = self.cartesian_rows + self.joint_rows

        # Atualizacao periodica das leituras (pose/juntas)
        self.timer = QTimer(self)
        self.timer.setInterval(200)  # 5 Hz
        self.timer.timeout.connect(self._update_readings)
        self.timer.start()

        self._set_controls_enabled(False)

    # ------------------------------------------------------------------ #
    # Barra de conexao
    # ------------------------------------------------------------------ #
    def _build_connection_bar(self):
        bar = QHBoxLayout()

        bar.addWidget(QLabel("IP do robo:"))
        self.ip_input = QLineEdit("169.254.206.123")
        self.ip_input.setMaximumWidth(160)
        bar.addWidget(self.ip_input)

        self.connect_btn = QPushButton("Conectar")
        self.connect_btn.clicked.connect(self._toggle_connection)
        bar.addWidget(self.connect_btn)

        self.status_label = QLabel("● Desconectado")
        self.status_label.setStyleSheet("color: #b00; font-weight: bold;")
        bar.addWidget(self.status_label)
        bar.addStretch()

        return bar

    # ------------------------------------------------------------------ #
    # Parametros: velocidade e tamanho do passo
    # ------------------------------------------------------------------ #
    def _build_params(self):
        box = QGroupBox("Parametros de movimento")
        layout = QHBoxLayout(box)

        layout.addWidget(QLabel("Velocidade:"))
        self.speed_slider = QSlider(Qt.Horizontal)
        self.speed_slider.setMinimum(1)
        self.speed_slider.setMaximum(100)
        self.speed_slider.setValue(20)  # comeca devagar, por seguranca
        self.speed_slider.setMaximumWidth(150)
        self.speed_slider.valueChanged.connect(self._update_speed_label)
        layout.addWidget(self.speed_slider)
        self.speed_value_label = QLabel()
        self.speed_value_label.setMinimumWidth(40)
        layout.addWidget(self.speed_value_label)

        layout.addStretch()

        layout.addWidget(QLabel("Passo X/Y/Z:"))
        self.step_mm = QDoubleSpinBox()
        self.step_mm.setRange(0.1, 100.0)
        self.step_mm.setSingleStep(1.0)
        self.step_mm.setValue(DEFAULT_STEP_MM)
        self.step_mm.setSuffix(" mm")
        layout.addWidget(self.step_mm)

        layout.addWidget(QLabel("Passo angular:"))
        self.step_deg = QDoubleSpinBox()
        self.step_deg.setRange(0.1, 45.0)
        self.step_deg.setSingleStep(1.0)
        self.step_deg.setValue(DEFAULT_STEP_DEG)
        self.step_deg.setSuffix(" °")
        layout.addWidget(self.step_deg)

        self._update_speed_label()
        return box

    def _update_speed_label(self):
        self.speed_value_label.setText(f"{self.speed_slider.value()}%")

    def _speed_fraction(self):
        return self.speed_slider.value() / 100.0

    # ------------------------------------------------------------------ #
    # Barra de acoes: Home + alternar modo
    # ------------------------------------------------------------------ #
    def _build_actions_bar(self):
        bar = QHBoxLayout()

        self.home_btn = QPushButton(" Home")
        self.home_btn.setIcon(self.style().standardIcon(QStyle.SP_DirHomeIcon))
        self.home_btn.setToolTip(
            "Move as juntas para " + str(HOME_DEG) + " graus"
        )
        self.home_btn.clicked.connect(self._go_home)
        bar.addWidget(self.home_btn)

        self.mode_btn = QPushButton("Usar slider")
        self.mode_btn.setToolTip("Alterna entre botoes - / + e sliders")
        self.mode_btn.clicked.connect(self._toggle_mode)
        bar.addWidget(self.mode_btn)

        bar.addStretch()
        return bar

    def _toggle_mode(self):
        self.slider_mode = not self.slider_mode
        for row in self.all_rows:
            row.set_mode(self.slider_mode)
        self.mode_btn.setText("Usar botoes" if self.slider_mode else "Usar slider")

    # ------------------------------------------------------------------ #
    # Abas (paginas)
    # ------------------------------------------------------------------ #
    def _build_tabs(self):
        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_cartesian_tab(), "Cartesiano (TCP)")
        self.tabs.addTab(self._build_joint_tab(), "Juntas (graus)")
        return self.tabs

    def _build_cartesian_tab(self):
        page = QWidget()
        layout = QVBoxLayout(page)

        hint = QLabel("X/Y/Z em mm; RX/RY/RZ em graus.")
        hint.setStyleSheet("color: #555;")
        layout.addWidget(hint)

        self.cartesian_rows = []
        for axis in range(6):
            if axis < 3:
                unit, (vmin, vmax) = "mm", RANGE_LINEAR
            else:
                unit, (vmin, vmax) = "°", RANGE_ANGULAR
            row = JogRow(
                CARTESIAN_AXES[axis], unit, vmin, vmax,
                on_step=lambda direction, a=axis: self._jog_cartesian(a, direction),
                on_set=lambda value, a=axis: self._set_cartesian(a, value),
            )
            self.cartesian_rows.append(row)
            layout.addWidget(row)
            if axis == 2:  # separador entre posicao e orientacao
                line = QFrame()
                line.setFrameShape(QFrame.HLine)
                line.setFrameShadow(QFrame.Sunken)
                layout.addWidget(line)

        layout.addStretch()
        return page

    def _build_joint_tab(self):
        page = QWidget()
        layout = QVBoxLayout(page)

        hint = QLabel("Valores em graus.")
        hint.setStyleSheet("color: #555;")
        layout.addWidget(hint)

        self.joint_rows = []
        vmin, vmax = RANGE_JOINT
        for j in range(6):
            row = JogRow(
                JOINT_NAMES[j], "°", vmin, vmax,
                on_step=lambda direction, jj=j: self._jog_joint(jj, direction),
                on_set=lambda value, jj=j: self._set_joint(jj, value),
            )
            self.joint_rows.append(row)
            layout.addWidget(row)

        layout.addStretch()
        return page

    # ------------------------------------------------------------------ #
    # Botao de parada
    # ------------------------------------------------------------------ #
    def _build_stop_button(self):
        self.stop_btn = QPushButton("PARAR")
        self.stop_btn.setFixedHeight(48)
        self.stop_btn.setFont(QFont("", 14, QFont.Bold))
        self.stop_btn.setStyleSheet(
            "background-color: #c0392b; color: white; border-radius: 6px;"
        )
        self.stop_btn.clicked.connect(self._stop)
        return self.stop_btn

    # ------------------------------------------------------------------ #
    # Conexao
    # ------------------------------------------------------------------ #
    def _toggle_connection(self):
        if self.robot.is_connected():
            self.robot.disconnect()
            self._on_disconnected()
            return

        ip = self.ip_input.text().strip()
        self.connect_btn.setEnabled(False)
        self.status_label.setText("● Conectando...")
        self.status_label.setStyleSheet("color: #d68910; font-weight: bold;")
        QApplication.processEvents()
        try:
            self.robot.connect(ip)
        except Exception as exc:
            self._on_disconnected()
            QMessageBox.critical(
                self, "Erro de conexao", f"Nao foi possivel conectar a {ip}:\n\n{exc}"
            )
            return

        rt_txt = "tempo real" if self.robot.rt_active else "sem prioridade RT"
        self.status_label.setText(f"● Conectado ({rt_txt})")
        self.status_label.setStyleSheet("color: #1e8449; font-weight: bold;")
        self.connect_btn.setText("Desconectar")
        self.connect_btn.setEnabled(True)
        self.ip_input.setEnabled(False)
        self._set_controls_enabled(True)

    def _on_disconnected(self):
        self.status_label.setText("● Desconectado")
        self.status_label.setStyleSheet("color: #b00; font-weight: bold;")
        self.connect_btn.setText("Conectar")
        self.connect_btn.setEnabled(True)
        self.ip_input.setEnabled(True)
        self._set_controls_enabled(False)

    def _set_controls_enabled(self, enabled):
        self.tabs.setEnabled(enabled)
        self.stop_btn.setEnabled(enabled)
        self.home_btn.setEnabled(enabled)
        self.mode_btn.setEnabled(enabled)

    def _set_jog_enabled(self, enabled):
        for row in self.all_rows:
            row.set_enabled(enabled)
        self.home_btn.setEnabled(enabled)

    # ------------------------------------------------------------------ #
    # Acoes de movimento
    # ------------------------------------------------------------------ #
    def _jog_cartesian(self, axis, direction):
        if self.busy or not self.robot.is_connected():
            return
        if axis < 3:
            delta = direction * (self.step_mm.value() / 1000.0)  # mm -> m
        else:
            delta = direction * math.radians(self.step_deg.value())  # graus -> rad
        speed = MAX_LINEAR_SPEED * self._speed_fraction()
        self._run_move(lambda: self.robot.step_cartesian(axis, delta, speed))

    def _jog_joint(self, joint, direction):
        if self.busy or not self.robot.is_connected():
            return
        delta = direction * math.radians(self.step_deg.value())  # graus -> rad
        speed = MAX_JOINT_SPEED * self._speed_fraction()
        self._run_move(lambda: self.robot.step_joint(joint, delta, speed))

    def _set_cartesian(self, axis, value_display):
        if self.busy or not self.robot.is_connected():
            return
        if axis < 3:
            value = value_display / 1000.0           # mm -> m
        else:
            value = math.radians(value_display)      # graus -> rad
        speed = MAX_LINEAR_SPEED * self._speed_fraction()
        self._run_move(lambda: self.robot.set_cartesian_axis(axis, value, speed))

    def _set_joint(self, joint, value_deg):
        if self.busy or not self.robot.is_connected():
            return
        value = math.radians(value_deg)              # graus -> rad
        speed = MAX_JOINT_SPEED * self._speed_fraction()
        self._run_move(lambda: self.robot.set_joint(joint, value, speed))

    def _go_home(self):
        if self.busy or not self.robot.is_connected():
            return
        q = [math.radians(x) for x in HOME_DEG]
        speed = MAX_JOINT_SPEED * self._speed_fraction()
        self._run_move(lambda: self.robot.move_joints(q, speed))

    def _run_move(self, fn):
        """Inicia o movimento numa thread e bloqueia novos cliques ate terminar."""
        self.busy = True
        self._set_jog_enabled(False)
        self.worker = MoveWorker(fn)
        self.worker.finished_move.connect(self._on_move_done)
        self.worker.start()

    def _on_move_done(self, ok, err):
        self.busy = False
        if self.robot.is_connected():
            self._set_jog_enabled(True)
        if not ok:
            QMessageBox.warning(self, "Erro no movimento", err)

    def _stop(self):
        self.robot.stop()

    # ------------------------------------------------------------------ #
    # Leituras periodicas
    # ------------------------------------------------------------------ #
    def _update_readings(self):
        if not self.robot.is_connected():
            for row in self.cartesian_rows + self.joint_rows:
                row.clear_reading()
            return

        pose = self.robot.get_pose()
        if pose is not None:
            for axis in range(3):
                self.cartesian_rows[axis].update_reading(pose[axis] * 1000.0)
            for axis in range(3, 6):
                self.cartesian_rows[axis].update_reading(math.degrees(pose[axis]))

        joints = self.robot.get_joints()
        if joints is not None:
            for j in range(6):
                self.joint_rows[j].update_reading(math.degrees(joints[j]))

    # ------------------------------------------------------------------ #
    # Encerramento seguro
    # ------------------------------------------------------------------ #
    def closeEvent(self, event):
        try:
            if self.worker is not None and self.worker.isRunning():
                self.robot.stop()
                self.worker.wait(2000)
            self.robot.disconnect()
        finally:
            super().closeEvent(event)


def main():
    app = QApplication(sys.argv)
    window = MainWindow()
    window.show()
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()
