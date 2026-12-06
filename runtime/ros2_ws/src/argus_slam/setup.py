from setuptools import find_packages, setup

package_name = "argus_slam"

setup(
    name=package_name,
    version="0.1.0",
    packages=find_packages(exclude=["test"]),
    data_files=[
        ("share/ament_index/resource_index/packages", [f"resource/{package_name}"]),
        (f"share/{package_name}", ["package.xml"]),
    ],
    install_requires=["setuptools"],
    zip_safe=True,
    description="ARGUS SLAM adapters: common records/transport and the VINS-Fusion adapter",
    license="Proprietary",
    tests_require=["pytest"],
    entry_points={
        "console_scripts": [
            "vins_adapter = argus_slam.vins_fusion.node:main",
        ],
    },
)
