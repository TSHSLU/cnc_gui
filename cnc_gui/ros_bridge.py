"""
ROS side of the GUI: one node, spun by its own executor in its own thread (see main.py).

ROS callbacks never touch widgets. They emit the signals of Bridge, a QObject that lives in the
GUI thread, so Qt queues them into the GUI thread. Services are called with call_async; the reply
comes back through a done callback, so nothing ever blocks the GUI thread.

Used: /cnc/* of cnc_manager, /joint_states, /rosout, the node graph and the manager's
parameters (read only). Never the driver's topics: only cnc_manager talks to grbl_ros.
"""

import json
import threading
import time

from cnc_interfaces.srv import StringCommand
from geometry_msgs.msg import Vector3
from PySide2.QtCore import QObject, Signal
from rcl_interfaces.msg import Log
from rcl_interfaces.srv import GetParameters
from rclpy.node import Node
from rclpy.parameter import parameter_value_to_python
from sensor_msgs.msg import JointState
from std_msgs.msg import String
from std_srvs.srv import Trigger

from .latency_log import LatencyLog

SERVICES = {
    'home': (Trigger, '/cnc/home'),
    'unlock': (Trigger, '/cnc/unlock'),
    'probe': (Trigger, '/cnc/probe'),
    'pause': (Trigger, '/cnc/pause'),
    'resume': (Trigger, '/cnc/resume'),
    'stop': (Trigger, '/cnc/stop'),
    'send_gcode': (StringCommand, '/cnc/send_gcode'),
    'start_program': (StringCommand, '/cnc/start_program'),
}
PARAMETERS = ('jog_feed_mm_min', 'probe_max_mm', 'probe_plate_mm',
              'x_limits_mm', 'y_limits_mm', 'z_limits_mm')
LOG_SOURCES = {'cnc_manager', 'grbl_device', 'fake_grbl'}       # /rosout shown in the console
DRIVERS = {'grbl_device': 'MACHINE', 'fake_grbl': 'SIMULATOR'}  # node names from cnc.launch.py
CONT_PERIOD_S = 0.05    # continuous jog: one piece every 50 ms, like handwheel_node


class Bridge(QObject):
    """Signals from the ROS thread to the GUI thread."""

    status = Signal(object)                 # /cnc/status as dict
    position = Signal(float, float, float)  # /joint_states x, y, z (m)
    reply = Signal(int, str, bool, str)     # call id, command, success, message
    log = Signal(str, str)                  # kind ('resp' or 'err'), text
    driver = Signal(str)                    # 'MACHINE', 'SIMULATOR' or 'NONE'
    parameters = Signal(object)             # manager parameters as dict


class GuiNode(Node):
    """The GUI's ROS node: calls /cnc/* and forwards everything it receives to the Bridge."""

    def __init__(self, bridge):
        super().__init__('cnc_gui')
        self.bridge = bridge
        path = self.declare_parameter('latency_log', '').value
        self.latency = LatencyLog(path) if path else None
        self.call_id = 0

        self.cmd_clients = {name: self.create_client(srv_type, srv_name)
                            for name, (srv_type, srv_name) in SERVICES.items()}
        self.param_client = self.create_client(GetParameters, '/cnc_manager/get_parameters')
        self.jog_pub = self.create_publisher(Vector3, '/cnc/jog_step', 10)

        self.create_subscription(String, '/cnc/status', self.on_status, 10)
        self.create_subscription(JointState, '/joint_states', self.on_joints, 10)
        self.create_subscription(Log, '/rosout', self.on_rosout, 100)
        self.create_timer(1.0, self.check_driver)

        # Continuous jog: while a jog button is held, a 20 Hz timer sends pieces of the length
        # the manager's jog feed covers in 50 ms (handwheel_node does the same with the ring).
        # The lock makes sure no piece goes out after stop_cont() returned.
        self.cont_lock = threading.Lock()
        self.cont_dir = None        # unit vector (x, y, z) while jogging, else None
        self.cont_piece_m = 0.0     # set from jog_feed_mm_min
        self.create_timer(CONT_PERIOD_S, self.cont_tick)

    # ---------------------------------------------------------------- commands (GUI thread)

    def call(self, command, data=None):
        """Call a /cnc service without waiting; return the call id, or None if it is missing."""
        srv_type, srv_name = SERVICES[command]
        client = self.cmd_clients[command]
        if not client.service_is_ready():
            return None
        self.call_id += 1
        call_id = self.call_id
        request = srv_type.Request() if data is None else srv_type.Request(data=data)
        if self.latency:
            label = command if data is None else f'{command} {data}'
            self.latency.sent(call_id, label, srv_name, time.monotonic_ns())
        future = client.call_async(request)
        future.add_done_callback(lambda done: self.on_reply(done, call_id, command))
        return call_id

    def jog(self, x, y, z, label):
        """Publish one jog step (m); a refusal only shows in /cnc/status and /rosout."""
        self.call_id += 1
        if self.latency:
            self.latency.sent(self.call_id, label, '/cnc/jog_step', time.monotonic_ns(),
                              reply=False)
        self.jog_pub.publish(Vector3(x=x, y=y, z=z))

    def start_cont(self, direction, label):
        """Start a continuous jog in direction (unit vector); the first piece goes out now."""
        with self.cont_lock:
            self.cont_dir = direction
            self.call_id += 1
            if self.latency:
                self.latency.sent(self.call_id, label, '/cnc/jog_step', time.monotonic_ns(),
                                  reply=False)
            self.publish_piece()

    def stop_cont(self):
        """Stop sending pieces; return True if a continuous jog was running."""
        with self.cont_lock:
            running, self.cont_dir = self.cont_dir is not None, None
        return running

    def stop_now(self, timeout_s=1.0):
        """
        Call /cnc/stop and wait for the reply, at most timeout_s; only for closing the window.

        Waiting keeps the request from being lost with the node. The executor thread still
        spins at that point and sets the event.
        """
        client = self.cmd_clients['stop']
        if client.service_is_ready():
            done = threading.Event()
            client.call_async(Trigger.Request()).add_done_callback(lambda _: done.set())
            done.wait(timeout_s)

    def fetch_parameters(self):
        """Ask the manager for its parameters; return False if the service is not there yet."""
        if not self.param_client.service_is_ready():
            return False
        request = GetParameters.Request(names=list(PARAMETERS))
        self.param_client.call_async(request).add_done_callback(self.on_parameters)
        return True

    def gui_arrival(self, call_id):
        """Note for the latency log that a reply reached the GUI thread."""
        if self.latency:
            self.latency.gui(call_id, time.monotonic_ns())

    def close(self):
        """Write the rest of the latency log."""
        if self.latency:
            self.latency.close()

    # ---------------------------------------------------------------- callbacks (ROS thread)

    def on_reply(self, future, call_id, command):
        t = time.monotonic_ns()
        response = future.result()
        if self.latency:
            self.latency.reply(call_id, t, response.success, response.message)
        self.bridge.reply.emit(call_id, command, response.success, response.message)

    def on_status(self, msg):
        t = time.monotonic_ns()
        status = json.loads(msg.data)
        if self.latency:
            self.latency.status(status['state'], t)
        self.bridge.status.emit(status)

    def on_joints(self, msg):
        joints = dict(zip(msg.name, msg.position))
        if all(axis in joints for axis in 'xyz'):
            self.bridge.position.emit(joints['x'], joints['y'], joints['z'])

    def on_rosout(self, msg):
        if msg.name in LOG_SOURCES:
            kind = 'err' if msg.level >= ord(Log.WARN) else 'resp'
            self.bridge.log.emit(kind, f'[{msg.name}] {msg.msg}')

    def on_parameters(self, future):
        values = [parameter_value_to_python(value) for value in future.result().values]
        params = dict(zip(PARAMETERS, values))
        # mm/min -> m per 50 ms piece: 600 mm/min gives 0.5 mm, as on the handwheel ring
        self.cont_piece_m = params['jog_feed_mm_min'] / 60000.0 * CONT_PERIOD_S
        self.bridge.parameters.emit(params)

    def check_driver(self):
        """Tell from the node graph whether the simulator or the real driver runs (1 Hz)."""
        names = set(self.get_node_names())
        found = [label for node, label in DRIVERS.items() if node in names]
        self.bridge.driver.emit(' + '.join(found) or 'NONE')

    def cont_tick(self):
        with self.cont_lock:
            if self.cont_dir:
                self.publish_piece()

    def publish_piece(self):
        """Publish one continuous-jog piece (cont_lock held)."""
        x, y, z = (axis * self.cont_piece_m for axis in self.cont_dir)
        self.jog_pub.publish(Vector3(x=x, y=y, z=z))
