from glob import glob

from setuptools import find_packages, setup

package_name = "argus_executor"

setup(
    name=package_name,
    version="0.1.0",
    packages=find_packages(exclude=["test"]),
    data_files=[
        ("share/ament_index/resource_index/packages", [f"resource/{package_name}"]),
        (f"share/{package_name}", ["package.xml"]),
        (f"share/{package_name}/launch", glob("launch/*.launch.py")),
    ],
    install_requires=["setuptools"],
    zip_safe=True,
    description="ARGUS per-UAV executor: authorized commands, local journal, PX4 offboard",
    license="Proprietary",
    tests_require=["pytest"],
    entry_points={
        "console_scripts": [
            "executor = argus_executor.executor_node:main",
        ],
    },
)
