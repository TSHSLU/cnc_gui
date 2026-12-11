from setuptools import setup

package_name = 'cnc_gui'

setup(
    name=package_name,
    version='0.1.0',
    packages=[package_name],
    # style.qss is read next to the modules (with --symlink-install straight from src)
    package_data={package_name: ['style.qss']},
    data_files=[
        ('share/ament_index/resource_index/packages', ['resource/' + package_name]),
        ('share/' + package_name, ['package.xml']),
    ],
    install_requires=['setuptools'],
    zip_safe=True,
    maintainer='timo',
    maintainer_email='timo.schaffner@stud.hslu.ch',
    description='PySide2 operator GUI for the CNC manager; uses only the /cnc/* interface',
    license='MIT',
    extras_require={'test': ['pytest']},
    entry_points={
        'console_scripts': [
            'gui = cnc_gui.main:main',
        ],
    },
)
