"""
Entry point: ros2 run cnc_gui gui [--ros-args -p latency_log:=/path/file.csv].

Two threads: Qt in the main thread, rclpy in its own thread with an executor that spins all the
time (no QTimer calling spin_once, which would add up to one timer period of latency).
Closing the window, or Ctrl+C, stops a continuous jog, then the executor, node and context.
cnc_manager and the rest of the stack keep running.
"""

from pathlib import Path
import signal
import sys
import threading

from PySide2.QtGui import QFont
from PySide2.QtWidgets import QApplication
import rclpy
from rclpy.executors import ExternalShutdownException, SingleThreadedExecutor
from rclpy.signals import SignalHandlerOptions
from rclpy.utilities import remove_ros_args

from .measure import Measure
from .ros_bridge import Bridge, GuiNode
from .window import MainWindow


def main():
    # No rclpy signal handlers: Ctrl+C closes the window, which shuts ROS down in order.
    rclpy.init(args=sys.argv, signal_handler_options=SignalHandlerOptions.NO)
    app = QApplication(remove_ros_args(sys.argv))
    app.setFont(QFont('DejaVu Sans', 10))
    app.setStyleSheet(Path(__file__).with_name('style.qss').read_text(encoding='utf-8'))

    bridge = Bridge()
    node = GuiNode(bridge)
    executor = SingleThreadedExecutor()
    executor.add_node(node)
    ros_thread = threading.Thread(target=spin, args=(executor,), daemon=True)
    ros_thread.start()

    window = MainWindow(node, bridge)
    window.show()
    test = node.declare_parameter('measure', '').value     # L1, L2 or L3 (branch benchmark)
    count = node.declare_parameter('measure_count', 0).value
    start_x = node.declare_parameter('measure_start_x', 50.0).value
    measure = Measure(window, bridge, test, count, start_x) if test else None  # noqa: F841
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: window.close_now())
    app.exec_()

    executor.shutdown()
    ros_thread.join(timeout=2.0)
    node.close()
    node.destroy_node()
    rclpy.try_shutdown()


def spin(executor):
    """Spin until the executor is shut down (ROS thread)."""
    try:
        executor.spin()
    except ExternalShutdownException:
        pass


if __name__ == '__main__':
    main()
